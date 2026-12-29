"""Owner-only editions and deliberate human publishing, using fictional sources."""
from copy import deepcopy

import pytest
import pytest_asyncio
from sqlalchemy import select

from app import auth
from app.config import settings
from app.models.project import Script
from app.models.content_desk import ContentEdition
from app.routers.content_desk import script_choices

BASE = "/api/content-desk"


@pytest_asyncio.fixture
async def story(client, db_session):
    res = await client.post("/api/projects", json={"title": "Fictional ferry opening"})
    assert res.status_code == 201
    pid = res.json()["id"]
    source = {"id": "S1", "kind": "article", "title": "Fictional report", "url": "https://example.com/ferry", "text": "A ferry opened. It has a timetable."}
    def line(text, verdict="supported", citations=None):
        return {"kind": "fact", "narration": text, "citations": citations if citations is not None else ["S1"],
                "issues": [], "support": {"verdict": verdict}}
    script = Script(id="s-desk", project_id=pid, model="fixture", sources=[source, {"id":"C1", "kind":"claim", "status":"confirmed", "text":"Ledger claim"}],
                    content={"language":"en","acts":[{"title":"Opening", "beats":[
                        line("The ferry opened."), line("It has a timetable."), line("A rumor.", "not_checked"),
                        line("A ledger claim.",citations=["C1"]), line("A citation is missing.",citations=["S999"]),
                    ]}]})
    db_session.add(script)
    await db_session.commit()
    return pid, script


def payload(token, **overrides):
    return {"revision":0,"title":"Opening day","notes":"Keep the opening simple.","stage":"draft",
            "planned_on":"2027-01-04","line_ids":[1,0],"script_token":token,**overrides}


@pytest.mark.asyncio
async def test_independent_formats_calendar_playbook_and_manual_metrics(client, story, db_session):
    pid, script = story
    url = f"{BASE}/projects/{pid}"
    detail = (await client.get(url)).json()
    token = detail["script_token"]
    assert [x["eligible"] for x in detail["choices"]] == [True, True, False, False, False]
    res = await client.put(BASE+"/playbook",json={"revision":0,"audience":"Indian technology audience","tone":"Calm and factual","hooks":"Start with a question","language":"hi"})
    assert res.status_code == 200, res.text
    assert (await client.get(BASE+"/playbook")).json()["language"] == "hi"
    assert (await client.put(BASE+"/playbook",json={"revision":0,"tone":"stale"})).status_code == 409
    short = await client.put(url+"/short",json=payload(token,stage="ready",reviewed=True))
    assert short.status_code == 200, short.text
    assert short.json()["revision"] == 1
    assert [x["narration"] for x in short.json()["lines"]] == ["It has a timetable.","The ferry opened."]
    export = await client.get(url+"/short/export")
    assert export.status_code == 200
    assert export.text.index("It has a timetable.") < export.text.index("The ferry opened.")
    assert "https://example.com/ferry" in export.text and "A rumor." not in export.text
    for fmt in ["documentary","reel"]:
        assert (await client.put(url+"/"+fmt,json=payload(token,title=fmt,line_ids=[0]))).status_code == 200
    assert (await client.get(url+"/reel/export")).status_code == 409
    detail = (await client.get(url)).json()
    assert detail["editions"]["short"]["line_ids"] == [1,0]
    assert detail["editions"]["reel"]["line_ids"] == [0]
    assert len((await client.get(BASE)).json()["entries"]) == 3
    assert (await client.put(url+"/short",json=payload(token))).status_code == 409
    publication = payload(token,revision=1,stage="published",published_on="2027-01-04",reviewed=True)
    res = await client.put(url+"/short",json=publication)
    assert res.status_code == 200, res.text
    res = await client.put(url+"/short",json={**publication,"revision":2,"metrics":{
        "observed_on":"2027-01-05","views":122,"likes":12,"comments":2,"retention":77.5,"takeaway":"Keep this opening."}})
    assert res.status_code == 200, res.text
    assert res.json()["metrics"]["views"] == 122
    assert (await client.put(url+"/short",json={**publication,"revision":3,"title":"Changed history"})).status_code == 409
    assert (await client.get(BASE)).headers["cache-control"] == "no-store"
    # Preserve an already published historical edition when a cited report changes.
    script.sources = [{**script.sources[0],"watch":{"status":"gone"}},script.sources[1]]
    await db_session.commit()
    assert (await client.get(url+"/short/export")).status_code == 409
    stale_metrics = {**publication,"revision":3,"metrics":{"observed_on":"2027-01-07","views":200}}
    updated = await client.put(url+"/short",json=stale_metrics)
    assert updated.status_code == 200, updated.text
    assert updated.json()["stale"] and updated.json()["metrics"]["views"] == 200
    for invalid in ({"observed_on":"2027-01-03","views":1},
                    {"observed_on":"2027-01-07","views":-1},
                    {"observed_on":"2027-01-07","views":1,"retention":101}):
        assert (await client.put(url+"/short",json={**stale_metrics,"revision":4,"metrics":invalid})).status_code == 422


@pytest.mark.asyncio
async def test_review_gates_and_correction_invalidation(client, story, db_session):
    pid, script = story
    url = f"{BASE}/projects/{pid}"
    token = (await client.get(url)).json()["script_token"]
    for ids in ([2], [3], [4], [999], [0,0], [-1]):
        assert (await client.put(url+"/short",json=payload(token,line_ids=ids))).status_code == 422
    for extra in ({"stage":"ready"},{"stage":"published","published_on":"2027-01-04","reviewed":True},
                  {"line_ids":[0],"script_token":"a"*64},{"owner_email":"other@example.com"}):
        result = await client.put(url+"/short",json=payload(token,**extra))
        assert result.status_code in (409,422), result.text
    assert (await client.put(url+"/short",json=payload(token,stage="ready",reviewed=True))).status_code == 200
    # Routine checks of an unchanged report do not reset review. Actual corrections do.
    script.sources = [{**script.sources[0],"watch":{"status":"unchanged","checked_at":"later"}},script.sources[1]]
    await db_session.commit()
    assert (await client.get(url)).json()["script_token"] == token
    script.sources = [{**script.sources[0],"watch":{"status":"changed"}},script.sources[1]]
    await db_session.commit()
    detail = (await client.get(url)).json()
    assert detail["editions"]["short"]["stale"] and not detail["choices"][0]["eligible"]
    assert (await client.get(url+"/short/export")).status_code == 409
    assert (await client.put(url+"/short",json=payload(token,revision=1,stage="published",published_on="2027-01-04",reviewed=True))).status_code == 409


@pytest.mark.asyncio
async def test_anonymous_other_account_and_admin_cannot_read_or_write(client, story, monkeypatch):
    pid, _ = story
    url=f"{BASE}/projects/{pid}"
    token=(await client.get(url)).json()["script_token"]
    assert (await client.put(url+"/short",json=payload(token))).status_code == 200
    assert (await client.put(BASE+"/playbook",json={"revision":0,"audience":"Secret audience"})).status_code == 200
    monkeypatch.setattr(settings,"AUTH_ALLOWED_EMAILS",["editor@example.com","mate@example.com","boss@example.com"])
    monkeypatch.setattr(settings,"ADMIN_EMAILS",["boss@example.com"])
    monkeypatch.setattr(settings,"SHARED_PROJECTS",True)
    for email in ["mate@example.com","boss@example.com"]:
        client.cookies.clear()
        client.cookies.set(auth.SESSION_COOKIE,await auth.issue_session(email,60))
        assert (await client.get(BASE)).json() == {"projects":[],"entries":[]}
        assert (await client.get(BASE+"/playbook")).json()["audience"] == ""
        for suffix in ["","/short/export"]:
            assert (await client.get(url+suffix)).status_code == 404
        assert (await client.put(url+"/short",json=payload(token))).status_code == 404
    client.cookies.clear()
    for endpoint in [BASE,BASE+"/playbook",url,url+"/short/export"]:
        assert (await client.get(endpoint)).status_code == 401
    assert (await client.put(url+"/short",json=payload(token))).status_code == 401


@pytest.mark.asyncio
async def test_limits_and_deleted_project_cleanup(client, story, db_session, as_admin):
    pid, script=story
    url=f"{BASE}/projects/{pid}"
    content=deepcopy(script.content)
    content["acts"][0]["beats"][0]["narration"]="word "*131
    script.content=content
    await db_session.commit()
    token=(await client.get(url)).json()["script_token"]
    assert (await client.put(url+"/short",json=payload(token,line_ids=[0],stage="ready",reviewed=True))).status_code == 422
    assert (await client.put(url+"/short",json=payload(token,line_ids=[0]))).status_code == 200
    assert (await client.put(url+"/documentary",json=payload(token,line_ids=[0],stage="ready",reviewed=True))).status_code == 200
    assert (await client.delete("/api/projects/"+pid)).status_code == 204
    assert not (await db_session.scalars(select(ContentEdition).where(ContentEdition.project_id==pid))).all()


def test_invalid_source_urls_and_support_warnings():
    script=Script(id="test",project_id="test",model="fixture",
                  sources=[{"id":"S1","kind":"article","url":"javascript:alert(1)"}],
                  content={"acts":[{"beats":[{"kind":"fact","narration":"A claim","citations":["S1"],"support":{"verdict":"supported"}}]}]})
    assert not script_choices(script)[1][0]["eligible"]
    script.sources=[{"id":"S1","kind":"article","url":"https://example.com"}]
    script.content["acts"][0]["beats"][0]["support"]["numerical_warning"]="Check number"
    assert not script_choices(script)[1][0]["eligible"]
