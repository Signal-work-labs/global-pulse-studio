import io
import json
import shutil
import subprocess
import zipfile
from pathlib import Path

import pytest
from PIL import Image

from app.models.project import Script, MediaAsset
from app.services import recording_kit


def _package():
    first = {"shot_number": 1, "included_in_timeline": True, "narration": "A verified example.",
             "kind": "fact", "duration_seconds": 1.01, "citations": [{"id": "S1", "found": True, "url": "https://example.com/report"}]}
    second = {**first, "shot_number": 2, "narration": "This is the second line.", "duration_seconds": 1.441}
    content = {"acts": [{"beats": [{}, {}]}]}
    return {"title": "Test story", "shots": [first, second]}, content


def test_range_restarts_at_zero_and_uses_one_frame_plan():
    package, content = _package()
    plan = recording_kit.make_plan(package, content, 1, 2)
    assert [s["start"] for s in plan["scenes"]] == [0, 31]
    assert plan["pending"] == [1, 2]
    assert plan["credits_start"] == 75
    read, srt, desc = recording_kit._documents(plan, [1])
    assert "00:00:01.033–00:00:02.500 · Shot 2" in read
    assert "00:00:01,033 --> 00:00:02,500" in srt
    assert "https://example.com/report" in desc
    assert "title card used): 1" in read
    second_only = recording_kit.make_plan(package, content, 2, 2)
    assert second_only["scenes"][0]["start"] == 0
    assert second_only["scenes"][0]["shot"]["shot_number"] == 2


@pytest.mark.parametrize("problem", ["blocked", "no_citations", "contradicted", "unresolved_citation"])
def test_unresolved_selected_shots_are_not_silently_exported(problem):
    p, c = _package()
    second = p["shots"][1]
    if problem == "blocked":
        second["included_in_timeline"] = False
    if problem == "no_citations":
        second["citations"] = []
    if problem == "contradicted":
        c["acts"][0]["beats"][1]["support"] = {"verdict": "contradicted"}
    if problem == "unresolved_citation":
        second["citations"] = [{"id": "S9", "found": False}]
    with pytest.raises(recording_kit.KitError, match="shots before exporting: 2"):
        recording_kit.make_plan(p, c, 1, 2)
    assert len(recording_kit.make_plan(p, c, 1, 1)["scenes"]) == 1


def test_three_minute_limit_includes_credits():
    p, c = _package()
    p["shots"][0]["duration_seconds"] = 175
    assert recording_kit.make_plan(p, c, 1, 1)["total"] == 5400
    p["shots"][0]["duration_seconds"] = 175.01
    with pytest.raises(recording_kit.KitError, match="3 minutes"):
        recording_kit.make_plan(p, c, 1, 1)


async def _project(client, db_session, tmp_path):
    response = await client.post("/api/projects", json={"title": "Voiceover workflow"})
    assert response.status_code == 201
    pid = response.json()["id"]
    db_session.add(Script(id="test-short", project_id=pid, model="fixture", sources=[
        {"id": "S1", "kind": "article", "title": "Public example", "outlet": "Example", "url": "https://example.com/report"},
    ], content={"title": "Voiceover workflow", "acts": [{"title": "The story", "beats": [
        {"kind": "fact", "narration": "Read this line now.", "citations": ["S1"], "support": {"verdict": "supported"}},
        {"kind": "analysis", "narration": "Read the second line.", "citations": []},
    ]}]}))
    path = tmp_path / "asset.png"
    Image.new("RGB", (640, 480), "steelblue").save(path)
    db_session.add(MediaAsset(id="asset-1", project_id=pid, shot_number=1, filename="asset.png",
                              content_type="image/png", file_path=str(path), source_credit="Example image credit"))
    await db_session.commit()
    return f"/api/projects/{pid}/production-package/recording-kit"


@pytest.mark.asyncio
async def test_recording_kit_real_route_downloads_portrait_and_matching_cues(client, db_session, tmp_path):
    if not shutil.which("ffmpeg") or not shutil.which("ffprobe"):
        pytest.skip("ffmpeg and ffprobe are required for the render check")
    route = await _project(client, db_session, tmp_path)
    assert (await client.post(route + "?first_shot=2&last_shot=1")).status_code == 422
    result = await client.post(route)
    assert result.status_code == 200, result.text[:200]
    assert result.headers["content-type"] == "application/zip"
    assert result.headers["cache-control"] == "no-store"
    with zipfile.ZipFile(io.BytesIO(result.content)) as archive:
        assert set(archive.namelist()) == {"silent-short.mp4", "recording-script.txt", "caption-guide.srt", "youtube-description.txt"}
        assert "00:00:00.000–00:00:01.600 · Shot 1" in archive.read("recording-script.txt").decode()
        assert "Read the second line." in archive.read("recording-script.txt").decode()
        assert archive.getinfo("caption-guide.srt").compress_type == zipfile.ZIP_STORED
        assert "00:00:01,600 -->" in archive.read("caption-guide.srt").decode()
        assert "Example image credit" in archive.read("youtube-description.txt").decode()
        assert "/asset.png" not in archive.read("youtube-description.txt").decode()
        video = tmp_path / "short.mp4"
        video.write_bytes(archive.read("silent-short.mp4"))
    result = subprocess.run(["ffprobe", "-v", "error", "-show_streams", "-show_format", "-of", "json", str(video)],
                            capture_output=True, text=True, check=True)
    probe = json.loads(result.stdout)
    assert [(s["codec_type"], s.get("width"), s.get("height")) for s in probe["streams"]] == [("video", 1080, 1920)]
    assert int(probe["streams"][0]["nb_frames"]) == 246
    assert float(probe["format"]["duration"]) == pytest.approx(8.2, abs=.034)


@pytest.mark.asyncio
async def test_recording_kit_respects_sign_in(client, db_session, tmp_path):
    route = await _project(client, db_session, tmp_path)
    client.cookies.clear()
    assert (await client.post(route)).status_code == 401


def _wav(seconds: float, amplitude: int = 3000) -> bytes:
    import math
    import struct
    import wave

    rate = 48_000
    data = io.BytesIO()
    with wave.open(data, "wb") as f:
        f.setparams((1, 2, rate, 0, "NONE", "not compressed"))
        f.writeframes(b"".join(struct.pack("<h", int(amplitude * math.sin(2 * math.pi * 440 * i / rate)))
                               for i in range(round(seconds * rate))))
    return data.getvalue()


@pytest.mark.asyncio
async def test_narrated_kit_preserves_audio_and_updates_video_cues(client, db_session, tmp_path):
    if not shutil.which("ffmpeg") or not shutil.which("ffprobe"):
        pytest.skip("ffmpeg and ffprobe required")
    route = await _project(client, db_session, tmp_path)
    wave = tmp_path / "short.wav"
    wave.write_bytes(_wav(0.6))
    m4a = tmp_path / "voicememo.m4a"
    subprocess.run(["ffmpeg", "-v", "error", "-i", str(wave), "-c:a", "aac", str(m4a)], check=True)
    # Reverse multipart order: slot numbers, not upload order or filenames, drive the mix.
    result = await client.post(route, files=[
        ("2", ("take.m4a", m4a.read_bytes(), "audio/mp4")),
        ("1", ("take.wav", _wav(2.25), "audio/wav")),
    ])
    assert result.status_code == 200, result.text[:200]
    assert result.headers["cache-control"] == "no-store"
    with zipfile.ZipFile(io.BytesIO(result.content)) as archive:
        assert set(archive.namelist()) == {"narrated-short.mp4", "recording-script.txt", "caption-guide.srt", "youtube-description.txt"}
        read = archive.read("recording-script.txt").decode()
        assert "00:00:02.267–00:00:03.867 · Shot 2" in read
        assert "not a transcription" in read
        srt = archive.read("caption-guide.srt").decode()
        assert "00:00:00,000 --> 00:00:02,250" in srt
        assert "00:00:02,267 --> 00:00:02,8" in srt
        video = tmp_path / "narrated.mp4"
        video.write_bytes(archive.read("narrated-short.mp4"))
    probe = subprocess.run(["ffprobe", "-v", "error", "-show_streams", "-of", "json", str(video)],
                           capture_output=True, text=True, check=True)
    v, a = json.loads(probe.stdout)["streams"]
    assert (v["codec_type"], v["width"], v["height"], int(v["nb_frames"])) == ("video", 1080, 1920, 266)
    assert (a["codec_type"], a["codec_name"]) == ("audio", "aac")
    decoded = subprocess.run(["ffmpeg", "-v", "error", "-i", str(video), "-map", "0:a",
                              "-f", "s16le", "pipe:1"], capture_output=True, check=True).stdout
    import struct

    def peak(lo, hi):
        return max(abs(sample) for sample, in struct.iter_unpack("<h", decoded[round(lo * 48_000)*2:round(hi * 48_000)*2]))

    assert peak(0.1, 0.5) > 1000
    assert peak(2.4, 2.65) > 1000
    assert peak(3.2, 8.7) < 5


@pytest.mark.asyncio
async def test_voiceover_errors_do_not_break_silent_export(client, db_session, tmp_path, monkeypatch):
    route = await _project(client, db_session, tmp_path)
    wrong = await client.post(route, files={"2": ("take.wav", b"audio", "audio/wav")})
    assert wrong.status_code == 422
    assert "each selected shot" in wrong.json()["detail"]
    single = route + "?last_shot=1"
    if shutil.which("ffmpeg"):
        corrupt = await client.post(single, files={"1": ("take.wav", b"RIFF1234WAVE", "audio/wav")})
        assert corrupt.status_code == 422
        assert "Shot 1" in corrupt.json()["detail"]
    empty = await client.post(single, files={"1": ("take.wav", b"", "audio/wav")})
    assert empty.status_code == 422
    monkeypatch.setattr(recording_kit, "MAX_TAKE_BYTES", 3)
    oversized = await client.post(single, files={"1": ("take.wav", b"audio", "audio/wav")})
    assert oversized.status_code == 413
    monkeypatch.setattr(recording_kit, "MAX_UPLOAD_BYTES", 64)
    over_total = await client.post(single, files={"1": ("take.wav", b"0" * 70_000, "audio/wav")})
    assert over_total.status_code == 413
    monkeypatch.setattr(recording_kit, "render_zip", lambda plan, lang, takes: b"zip")
    assert (await client.post(single)).status_code == 200


@pytest.mark.parametrize("wide", [False, True])
def test_picture_first_layout_keeps_both_edges_and_has_honest_missing_state(tmp_path, wide):
    image = Image.new("RGB", (1200, 600), "red")
    image.paste("blue", (600, 0, 1200, 600))
    path = tmp_path / "evidence.png"
    image.save(path)
    scene = {"start": 0, "shot": {"shot_number": 1, "media_asset": {
        "file_path": str(path), "source_credit": "Example credit",
    }}}
    frame, present = recording_kit._scene_frame("Test story", scene, wide, "en")
    assert present
    assert frame.size == ((1920, 1080) if wide else (1080, 1920))
    # Each outer edge of the artwork is intact. The area below stays clear for credits/captions.
    y = 518 if wide else 874
    assert frame.getpixel((180 if wide else 72, y)) == (255, 0, 0)
    assert frame.getpixel((1739 if wide else 935, y)) == (0, 0, 255)
    assert not recording_kit._scene_frame("Test story", {"start": 0, "shot": {}}, wide, "en")[1]


def test_voice_leveling_preserves_pcm_length_and_balances_takes():
    from struct import pack, unpack

    quiet = [2048, -2048] * 2048
    loud = [10000, -10000] * 2048
    for values in (quiet, loud):
        audio = pack(f"<{len(values)}h", *values)
        out = recording_kit._level_take(audio)
        assert len(out) == len(audio)
        levels = unpack(f"<{len(values)}h", out)
        assert levels[0] == levels[-1] == 0
        assert abs(levels[1024]) == pytest.approx(3277, abs=1)
    assert recording_kit._level_take(bytes(8192)) == bytes(8192)


def test_voiceover_cannot_extend_past_short_limit(tmp_path, monkeypatch):
    p, c = _package()
    plan = recording_kit.make_plan(p, c, 1, 1)
    monkeypatch.setattr(recording_kit, "MAX_SECONDS", 6)
    monkeypatch.setattr(recording_kit, "_decode_take", lambda *_: bytes(recording_kit.BYTES_PER_FRAME * 40))
    with pytest.raises(recording_kit.KitError, match="shot 1.*exceeds"):
        recording_kit._assemble_voiceover("ffmpeg", plan, {1: b"take"}, tmp_path / "mix.pcm")


def test_long_format_has_separate_duration_and_scene_limits():
    p, c = _package()
    p["shots"][0]["duration_seconds"] = 895
    assert recording_kit.make_plan(p, c, 1, 1, "long")["total"] == 27000
    with pytest.raises(recording_kit.KitError, match="3 minutes"):
        recording_kit.make_plan(p, c, 1, 1)
    p["shots"][0]["duration_seconds"] += .04
    with pytest.raises(recording_kit.KitError, match="15 minutes"):
        recording_kit.make_plan(p, c, 1, 1, "long")

    p["shots"] = [{**p["shots"][1], "shot_number": n} for n in range(1, 82)]
    c["acts"][0]["beats"] = [{} for _ in p["shots"]]
    assert len(recording_kit.make_plan(p, c, 1, 80, "long")["scenes"]) == 80
    with pytest.raises(recording_kit.KitError, match="80 shots"):
        recording_kit.make_plan(p, c, 1, 81, "long")
    with pytest.raises(recording_kit.KitError, match="24 shots"):
        recording_kit.make_plan(p, c, 1, 25)


@pytest.mark.asyncio
async def test_widescreen_recording_kit_renders_narration(client, db_session, tmp_path):
    if not shutil.which("ffmpeg") or not shutil.which("ffprobe"):
        pytest.skip("ffmpeg and ffprobe required")
    route = await _project(client, db_session, tmp_path)
    assert (await client.post(route + "?format=square")).status_code == 422
    result = await client.post(route + "?format=long", files={
        "1": ("take.wav", _wav(2.25), "audio/wav"),
        "2": ("take.wav", _wav(1.2), "audio/wav"),
    })
    assert result.status_code == 200, result.text[:200]
    assert "narrated-long-youtube-kit.zip" in result.headers["content-disposition"]
    with zipfile.ZipFile(io.BytesIO(result.content)) as archive:
        assert "00:00:02.267" in archive.read("recording-script.txt").decode()
        video = tmp_path / "narrated-long.mp4"
        video.write_bytes(archive.read(video.name))
    probe = subprocess.run(["ffprobe", "-v", "error", "-show_streams", "-of", "json", str(video)],
                           capture_output=True, text=True, check=True)
    v, a = json.loads(probe.stdout)["streams"]
    assert (v["width"], v["height"], v["nb_frames"], a["codec_name"]) == (1920, 1080, "266", "aac")


@pytest.mark.parametrize("cut", ['{}', '[]', '[[1,29]]', '[[true,30]]', '[[1,30.0]]',
                                  '[[1,null],[1,30]]', '[[3,null]]'])
def test_edited_cut_rejects_bad_order_or_timing(cut):
    package, content = _package()
    with pytest.raises(recording_kit.KitError):
        recording_kit.make_plan(package, content, 1, None, cut=cut)


def test_edits_keep_sources_and_review_attached_to_original_scene():
    package, content = _package()
    package["shots"][1]["citations"] = [{"id": "S2", "found": True}]
    content["acts"][0]["beats"][0]["support"] = {"verdict": "contradicted"}
    plan = recording_kit.make_plan(package, content, 1, None, cut='[[2,93]]')
    assert plan["credits_start"] == 93
    assert [s["id"] for s in plan["sources"]] == ["S2"]
    with pytest.raises(recording_kit.KitError, match="shots before exporting: 1"):
        recording_kit.make_plan(package, content, 1, None, cut='[[2,93],[1,null]]')


@pytest.mark.asyncio
async def test_edited_video_renders_in_new_order_and_uses_only_the_uploaded_take(client, db_session, tmp_path):
    if not shutil.which("ffmpeg") or not shutil.which("ffprobe"):
        pytest.skip("ffmpeg and ffprobe required")
    route = await _project(client, db_session, tmp_path)
    result = await client.post(route, params={"format": "long", "cut": "[[2,90],[1,60]]"},
                               files={"1": ("take.wav", _wav(2.25), "audio/wav")})
    assert result.status_code == 200, result.text[:200]
    with zipfile.ZipFile(io.BytesIO(result.content)) as archive:
        read = archive.read("recording-script.txt").decode()
        assert "00:00:00.000–00:00:03.000 · Shot 2" in read
        assert "00:00:03.000–00:00:05.267 · Shot 1" in read
        assert "No voiceover was added for these scenes: 2" in read
        captions = archive.read("caption-guide.srt").decode()
        assert "00:00:03,000 --> 00:00:05,250" in captions
        assert "Read the second line." not in captions
        video = tmp_path / "reordered.mp4"
        video.write_bytes(archive.read("narrated-long.mp4"))
    embedded = subprocess.run(["ffmpeg", "-v", "error", "-i", str(video), "-map", "0:s:0", "-f", "srt", "pipe:1"],
                              capture_output=True, text=True, check=True).stdout
    assert "00:00:03,000 --> 00:00:05,250" in embedded
    assert "Read this line now." in embedded
    assert "Read the second line." not in embedded
    decoded = subprocess.run(["ffmpeg", "-v", "error", "-i", str(video), "-map", "0:a", "-f", "s16le", "pipe:1"],
                             capture_output=True, check=True).stdout
    import struct
    def peak(lo, hi):
        return max(abs(s) for s, in struct.iter_unpack("<h", decoded[round(lo * 48_000)*2:round(hi * 48_000)*2]))
    assert peak(0.1, 2.9) < 5
    assert peak(3.1, 4.9) > 1000
    assert peak(5.4, 10.2) < 5


@pytest.mark.parametrize("frames", [30, 65, 71, 72, 94, 120, 27000])
def test_picture_beats_never_shift_a_scene(frames):
    opening = recording_kit._picture_beats(frames, opening=True, chapter=True, visual=True)
    assert sum(n for _, n in opening) == frames
    assert ("hook" in [kind for kind, _ in opening]) is (frames >= 72)
    no_asset = recording_kit._picture_beats(frames, opening=True, chapter=True, visual=False)
    assert sum(n for _, n in no_asset) == frames
    assert "hook" not in [kind for kind, _ in no_asset]
    assert recording_kit._picture_beats(frames, opening=False, chapter=False, visual=True) == [("picture", frames)]


@pytest.mark.parametrize("format,size", [("short", (1080, 1920)), ("long", (1920, 1080))])
def test_rendered_cold_open_and_act_titles_keep_voice_and_caption_cues(tmp_path, format, size):
    if not shutil.which("ffmpeg") or not shutil.which("ffprobe"):
        pytest.skip("ffmpeg and ffprobe required")
    media = tmp_path / "image.png"
    Image.new("RGB", (1200, 800), "#7799aa").save(media)
    package, content = _package()
    package["title"] = "A fictional archive story"
    package["shots"][0].update(act_index=1, act_title="Act I: The photograph",
                                media_asset={"file_path": str(media), "source_credit": "Fictional archive"})
    package["shots"][1].update(act_index=2, act_title="The record behind it")
    plan = recording_kit.make_plan(package, content, 1, None, format, cut="[[1,120],[2,90]]")
    zip_data = recording_kit.render_zip(plan, "en", {1: _wav(2.5), 2: _wav(1.5)})
    with zipfile.ZipFile(io.BytesIO(zip_data)) as archive:
        script = archive.read("recording-script.txt").decode()
        assert "00:00:00.000 · The photograph" in script
        assert "00:00:04.000 · The record behind it" in script
        assert "00:00:04,000 --> 00:00:05,500" in archive.read("caption-guide.srt").decode()
        video = tmp_path / "clip.mp4"
        video.write_bytes(archive.read(f"narrated-{format}.mp4"))
    probe = subprocess.run(["ffprobe", "-v", "error", "-show_streams", "-of", "json", str(video)],
                           capture_output=True, text=True, check=True)
    v, audio, subs = json.loads(probe.stdout)["streams"]
    assert (v["width"], v["height"]) == size
    assert int(v["nb_frames"]) == plan["total"]
    assert audio["codec_name"] == "aac"
    assert subs["codec_name"] == "mov_text"

    def frame(second):
        decoded = subprocess.run(["ffmpeg", "-v", "error", "-ss", str(second), "-i", str(video), "-frames:v", "1",
                                  "-f", "image2pipe", "-c:v", "png", "pipe:1"], capture_output=True, check=True).stdout
        return Image.open(io.BytesIO(decoded)).convert("RGB")

    # Check actual encoded frames, not only the planned cues: photo, title flash, first chapter, then scene two.
    x = 142 if format == "long" else 118
    hook_y = 369 if format == "long" else 585
    chapter_y = 602 if format == "long" else 992
    def is_accent(pixel):
        r, g, b = pixel
        return r > 190 and g < 175 and b < 140
    assert not is_accent(frame(.1).getpixel((x, hook_y)))
    assert is_accent(frame(.65).getpixel((x, hook_y)))
    assert is_accent(frame(1.5).getpixel((x, chapter_y)))
    assert is_accent(frame(4.2).getpixel((x, chapter_y)))
