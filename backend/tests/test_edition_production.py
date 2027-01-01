"""Edition timeline API: private, exact source revision, independent scene order and takes."""
import base64
import io
import json
import shutil
import subprocess
import wave
import zipfile
from copy import deepcopy

import pytest

from app import auth
from app.config import settings
from app.models.project import EditSession, MediaAsset
from app.routers.edition_production import fingerprint
from app.services import production, recording_kit
from test_content_desk import story, payload, BASE  # noqa: F401


async def ready(client, story, fmt, ids):
    pid, _ = story
    root = f"{BASE}/projects/{pid}"
    token = (await client.get(root)).json()["script_token"]
    result = await client.put(root+"/"+fmt, json=payload(token, line_ids=ids, title=fmt, stage="ready", reviewed=True))
    assert result.status_code == 200, result.text
    route = root+"/"+fmt+"/production"
    result = await client.get(route)
    assert result.status_code == 200, result.text
    assert result.headers["cache-control"] == "no-store"
    return route, result.json()


def take(number=1):
    b = io.BytesIO()
    with wave.open(b, "wb") as f:
        f.setparams((1, 2, 8000, 0, "NONE", "not compressed"))
        f.writeframes(bytes(16000))
    return {"shot_number": number, "original_seconds": 1, "seconds": 1,
            "original": base64.b64encode(b.getvalue()).decode(), "edited": None}


def cut(context, fmt, **kwargs):
    return {"script_id": context["script_id"], "data": {
        "format": fmt, "order": [s["shot_number"] for s in context["package"]["shots"]],
        "excluded": [], "holds": {}, "takes": [], "fingerprint": fingerprint(context["package"]["shots"]), **kwargs}}


@pytest.mark.asyncio
async def test_independent_cuts_and_explicit_recording_reuse(client, story, db_session):
    pid, script = story
    short, s = await ready(client, story, "short", [1,0])
    reel, r = await ready(client, story, "reel", [0])
    doc, d = await ready(client, story, "documentary", [0,1])
    assert [x["shot_number"] for x in s["package"]["shots"]] == [2,1]
    assert [x["shot_number"] for x in r["package"]["shots"]] == [1]
    assert s["package"]["title"] == "short"
    assert len({s["token"],r["token"],d["token"]}) == 3
    short_draft = cut(s,"short",order=[1,2],holds={"1":90},takes=[take()])
    assert (await client.put(short+"/draft",params={"token":s["token"]},json=short_draft)).status_code == 200
    assert (await client.get(short+"/draft",params={"token":s["token"]})).json() == short_draft
    assert (await client.get(reel+"/draft",params={"token":r["token"]})).json() is None
    assert (await client.get(doc+"/draft",params={"token":d["token"]})).json() is None
    reused = await client.get(reel+"/reuse",params={"token":r["token"],"source":"short"})
    assert reused.status_code == 200 and reused.json() == [take()]
    reel_draft = cut(r,"short",takes=reused.json(),holds={"1":120})
    assert (await client.put(reel+"/draft",params={"token":r["token"]},json=reel_draft)).status_code == 200
    assert (await client.get(short+"/draft",params={"token":s["token"]})).json() == short_draft
    assert (await client.put(reel+"/draft",params={"token":r["token"]},json=cut(r,"long"))).status_code == 409
    assert (await client.put(reel+"/draft",params={"token":r["token"]},json=cut(r,"short",takes=[take(2)]))).status_code == 422
    # Existing story edit session is separate and can be copied, never overwritten.
    full = (await client.get(f"/api/projects/{pid}/production-package")).json()
    db_session.add(EditSession(script_id=script.id,panel="timeline",data={**cut(s,"short")["data"],
                   "order": None,"fingerprint":fingerprint(full["shots"]),"takes":[take(1),take(2)]}))
    await db_session.commit()
    assert (await client.get(reel+"/reuse",params={"token":r["token"],"source":"story"})).json() == [take(1)]
    assert (await client.get(f"/api/projects/{pid}/edit-session/timeline",params={"script_id":script.id})).json()["data"]["takes"] == [take(1),take(2)]


@pytest.mark.asyncio
async def test_render_plan_formats_and_fail_closed(client, story, db_session, monkeypatch):
    short,s=await ready(client,story,"short",[1,0])
    doc,d=await ready(client,story,"documentary",[0])
    seen=[]
    def fake_render(plan, language, takes):
        seen.append(plan)
        return b"synthetic zip"
    monkeypatch.setattr(recording_kit,"render_zip",fake_render)
    for route, c, selection, fmt, limit in [(short,s,[[2,60],[1,None]],"short",60),(doc,d,[[1,None]],"long",900)]:
        result=await client.post(route+"/render",params={"token":c["token"],"cut":json.dumps(selection)})
        assert result.status_code==200,result.text
        assert result.headers["cache-control"]=="no-store"
        assert seen[-1]["format"]==fmt and seen[-1]["max_seconds"]==limit
        assert [x["shot"]["shot_number"] for x in seen[-1]["scenes"]]==[x[0] for x in selection]
        assert seen[-1]["sources"][0]["url"]=="https://example.com/ferry"
    assert (await client.post(short+"/render",params={"token":s["token"],"cut":"[[3,null]]"})).status_code==422
    assert (await client.post(short+"/render",params={"token":s["token"],"cut":"[[1,1800]]"})).status_code==422
    assert (await client.post(short+"/render",params={"token":d["token"],"cut":"[[1,null]]"})).status_code==409
    assert len(seen)==2
    _,script=story
    script.sources=[{**script.sources[0],"watch":{"status":"changed"}},script.sources[1]]
    await db_session.commit()
    assert (await client.get(short)).status_code==409
    assert (await client.post(short+"/render",params={"token":s["token"],"cut":"[[1,null]]"})).status_code==409


@pytest.mark.asyncio
async def test_owner_only_even_shared_admin_and_review_required(client, story, monkeypatch):
    pid,_=story
    root=f"{BASE}/projects/{pid}"
    assert (await client.get(root+"/short/production")).status_code==409
    route,c=await ready(client,story,"short",[0])
    monkeypatch.setattr(settings,"AUTH_ALLOWED_EMAILS",["editor@example.com","other@example.com"])
    monkeypatch.setattr(settings,"ADMIN_EMAILS",["other@example.com"])
    monkeypatch.setattr(settings,"SHARED_PROJECTS",True)
    for email,code in [("other@example.com",404),(None,401)]:
        client.cookies.clear()
        if email:client.cookies.set(auth.SESSION_COOKIE,await auth.issue_session(email,60))
        assert (await client.get(route)).status_code==code
        assert (await client.get(route+"/draft",params={"token":c["token"]})).status_code==code
        assert (await client.put(route+"/draft",params={"token":c["token"]},json=cut(c,"short"))).status_code==code
        assert (await client.get(route+"/reuse",params={"token":c["token"],"source":"story"})).status_code==code
        assert (await client.post(route+"/render",params={"token":c["token"],"cut":"[[1,null]]"})).status_code==code


@pytest.mark.asyncio
async def test_actual_edition_videos_have_distinct_aspects_and_citations(client, story, db_session, tmp_path):
    if not shutil.which("ffmpeg") or not shutil.which("ffprobe"):
        pytest.skip("ffmpeg required for real video check")
    from PIL import Image
    pid,_=story
    image=tmp_path/"fictional.png"
    Image.new("RGB",(640,480),"steelblue").save(image)
    db_session.add(MediaAsset(id="edition-still",project_id=pid,shot_number=1,filename="fictional.png",
                             content_type="image/png",file_path=str(image),source_credit="Fictional test original"))
    await db_session.commit()
    for fmt,dimensions,filename in [("short",(1080,1920),"silent-short.mp4"),("documentary",(1920,1080),"silent-long.mp4")]:
        route,c=await ready(client,story,fmt,[0])
        res=await client.post(route+"/render",params={"token":c["token"],"cut":"[[1,30]]"})
        assert res.status_code==200,res.text[:150]
        with zipfile.ZipFile(io.BytesIO(res.content)) as z:
            assert "https://example.com/ferry" in z.read("youtube-description.txt").decode()
            assert "Fictional test original" in z.read("youtube-description.txt").decode()
            assert "The ferry opened." in z.read("caption-guide.srt").decode()
            video=tmp_path/filename;video.write_bytes(z.read(filename))
        probe=json.loads(subprocess.check_output(["ffprobe","-v","error","-show_streams","-show_format","-of","json",str(video)]))
        stream=probe["streams"][0]
        assert (stream["width"],stream["height"])==dimensions
        assert float(probe["format"]["duration"])==pytest.approx(6,abs=.04)


def test_decoded_voiceover_cannot_exceed_edition_duration(monkeypatch,tmp_path):
    monkeypatch.setattr(recording_kit,"_decode_take",lambda *a: bytes(56*recording_kit.SAMPLE_RATE*2))
    plan={"format":"short","max_seconds":60,"edited":True,"scenes":[{"shot":{"shot_number":1},"frames":30}]}
    with pytest.raises(recording_kit.KitError,match="exceeds 1 minute"):
        recording_kit._assemble_voiceover("fixture",plan,{1:b"fixture"},tmp_path/"voice.pcm")

@pytest.mark.asyncio
async def test_shared_visual_revision_invalidates_render_but_preserves_take(client, story, db_session, tmp_path):
    pid,_=story
    route,c=await ready(client,story,"short",[0])
    saved=cut(c,"short",takes=[take()])
    assert (await client.put(route+"/draft",params={"token":c["token"]},json=saved)).status_code==200
    from PIL import Image
    image=tmp_path/"shared.png";Image.new("RGB",(64,64),"blue").save(image)
    db_session.add(MediaAsset(id="shared-visual",project_id=pid,shot_number=1,filename="shared.png",
                             content_type="image/png",file_path=str(image),source_credit="Fictional original"))
    await db_session.commit()
    fresh=(await client.get(route)).json()
    assert fresh["token"]!=c["token"]
    asset=fresh["package"]["shots"][0]["media_asset"]
    assert asset["source_credit"]=="Fictional original" and "file_path" not in asset
    assert (await client.post(route+"/render",params={"token":c["token"],"cut":"[[1,null]]"})).status_code==409
    assert (await client.get(route+"/draft",params={"token":fresh["token"]})).json()==saved
