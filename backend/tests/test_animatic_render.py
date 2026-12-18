"""Tests for Phase 4: Watchable Draft Animatic (Pillow cards, ffmpeg MP4 assembly, API endpoints)."""
import io
import math
import shutil
import subprocess
import tempfile
import wave
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import pytest
from httpx import AsyncClient
from PIL import Image

from app.models.project import Script
from app.services import render
from app.services.production import build_production_package
from app.services.scriptwriter import NEEDS_SOURCE


def _dummy_wav(duration_seconds: float = 1.0, sample_rate: int = 24000) -> bytes:
    """Generate minimal valid mono PCM WAV bytes for audio muxing tests."""
    buf = io.BytesIO()
    num_frames = int(duration_seconds * sample_rate)
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sample_rate)
        wf.writeframes(b"\x00\x00" * num_frames)
    return buf.getvalue()


def _sample_script(project_id: str = "proj_animatic"):
    """Script with one normal beat, one blocked [NEEDS SOURCE] beat, and one analysis beat with citations."""
    return SimpleNamespace(
        project_id=project_id,
        content={
            "title": "Strait of Hormuz Crisis",
            "logline": "A strategic maritime chokepoint on the brink.",
            "acts": [
                {
                    "title": "Cold Open",
                    "timecode": "00:00–01:00",
                    "beats": [
                        {
                            "kind": "fact",
                            "narration": "A commercial tanker was intercepted inside the strait on Thursday morning.",
                            "citations": ["S1"],
                            "broll": "Satellite imagery of the strait entrance",
                        },
                        {
                            "kind": "fact",
                            "narration": f"{NEEDS_SOURCE} Patrol boats fired warning flares across the bow.",
                            "citations": ["S2"],
                            "broll": None,
                        },
                    ],
                },
                {
                    "title": "Escalation",
                    "timecode": "01:00–02:00",
                    "beats": [
                        {
                            "kind": "analysis",
                            "narration": "Roughly twenty percent of global petroleum flows through this narrow maritime corridor.",
                            "citations": ["S1", "S3"],
                            "broll": "3D bathymetric chart of shipping channels",
                        },
                    ],
                },
            ],
            "open_questions": [],
        },
        sources=[
            {"id": "S1", "kind": "article", "outlet": "Reuters", "title": "Tanker intercepted in Hormuz", "governance_type": "commercial_wire"},
            {"id": "S2", "kind": "article", "outlet": "IRNA", "title": "Patrol operation statement", "governance_type": "state_controlled"},
        ],
    )


def test_toolchain_status():
    status = render.toolchain_status()
    assert isinstance(status["available"], bool)
    assert "ffmpeg" in status
    assert "pillow" in status
    assert isinstance(status["missing"], list)

    with patch("shutil.which", return_value=None):
        mock_status = render.toolchain_status()
        assert not mock_status["available"]
        assert "ffmpeg" in mock_status["missing"]


def test_renderable_shots_filtering():
    script = _sample_script()
    pkg = build_production_package(script)
    shots = render.renderable_shots(pkg)
    # The blocked NEEDS SOURCE beat must be excluded from renderable shots
    assert len(shots) == 2
    assert all(s["included_in_timeline"] for s in shots)
    assert all(s["duration_seconds"] > 0 for s in shots)
    assert all(NEEDS_SOURCE not in s["narration"] for s in shots)


def test_text_helpers_and_broll_detection():
    assert render._clean_text(f"  {NEEDS_SOURCE}  Hello   world  ") == "Hello world"
    assert render.shoot_has_broll({"broll": "Satellite footage"}) is True
    assert render.shoot_has_broll({"broll": None}) is False
    assert render.shoot_has_broll({"broll": ""}) is False
    assert render.shot_has_broll({"broll": "Map"}) is True

    # Unknown citation
    assert render._citation_label({"id": "X99", "found": False}) == "X99 (unknown)"
    # State-controlled citation gets asterisk
    assert "*" in render._citation_label({"id": "S2", "found": True, "outlet": "IRNA", "governance_type": "state_controlled"})


def test_plan_segments_draws_title_lines_and_sources():
    pkg = build_production_package(_sample_script())
    with tempfile.TemporaryDirectory(prefix="gps-test-cards-") as tmp:
        segments = render.plan_segments(pkg, Path(tmp))
        assert [s["kind"] for s in segments] == ["title", "shot", "shot", "end"]
        assert [s["shot_number"] for s in segments[1:3]] == [1, 3]  # the blocked line is left out
        for seg in segments:
            with Image.open(seg["background"]) as img:
                assert img.size == (1920, 1080)
            for path, _, _ in seg["overlays"]:
                with Image.open(path) as img:
                    assert img.mode == "RGBA"
        # No staged image: the B-roll cue is shown, without zoom. Silent lines keep the word-count length.
        assert segments[1]["zoom"] is False
        assert segments[1]["frames"] == math.ceil(pkg["shots"][0]["duration_seconds"] * render.FPS)


def test_plan_segments_empty_or_blocked_raises():
    pkg = {"shots": [{"included_in_timeline": False, "duration_seconds": None}]}
    with pytest.raises(render.NothingToRender):
        with tempfile.TemporaryDirectory() as tmp:
            render.plan_segments(pkg, Path(tmp))


def test_lines_last_as_long_as_their_voice_and_captions_follow_it():
    pkg = build_production_package(_sample_script())
    audio = {1: _dummy_wav(3.0), 3: _dummy_wav(1.5)}
    with tempfile.TemporaryDirectory() as tmp:
        segments = render.plan_segments(pkg, Path(tmp), beat_audio=audio)
    shots = segments[1:3]
    assert [s["frames"] for s in shots] == [math.ceil((3.0 + render.PAUSE_SECONDS) * 30), math.ceil((1.5 + render.PAUSE_SECONDS) * 30)]
    assert shots[0]["captions"][-1][2] == pytest.approx(3.0)  # captions end with the voice, not the pause
    track = render.narration_track(segments)
    total_frames = sum(s["frames"] for s in segments)
    assert render.wav_seconds(track) == pytest.approx(total_frames / 30, abs=1e-3)  # audio and video stay in step
    srt = render.subtitles(segments)
    assert srt.startswith(f"1\n{render._clock(render.TITLE_SECONDS)} --> ")  # first caption follows the opener


def test_captions_split_long_lines_at_sentences_and_keep_hindi_stops():
    long = "First sentence is short. " + " ".join(["word"] * 80) + ". Last one."
    chunks = render.caption_chunks(long)
    assert all(c.count("\n") <= 1 for c in chunks) and len(chunks) >= 3
    assert chunks[0].startswith("First sentence is short.")
    assert render.caption_chunks("पहला वाक्य। दूसरा वाक्य।") == ["पहला वाक्य। दूसरा वाक्य।"]  # fits in one caption
    times = render.chunk_times(["aa", "aaaa"], 3.0)
    assert times == [(0.0, 1.0), (1.0, 3.0)]


def test_hindi_is_refused_without_text_layout():
    script = _sample_script()
    script.content["acts"][0]["beats"][0]["narration"] = "होर्मुज़ जलडमरूमध्य में एक टैंकर रोका गया।"
    pkg = build_production_package(script)
    status = dict(render.toolchain_status(), hindi_text=False, available=True, missing=[])
    with patch.object(render, "toolchain_status", return_value=status):
        with pytest.raises(render.RenderUnavailable) as exc:
            render.render_animatic(pkg)
    assert "FriBiDi" in str(exc.value)


def test_render_animatic_silent_offline():
    if not shutil.which("ffmpeg"):
        pytest.skip("ffmpeg not available on host")

    script = _sample_script()
    pkg = build_production_package(script)

    result = render.render_animatic(pkg)
    assert result["narration_mode"] == "silent"
    assert result["width"] == 1920
    assert result["height"] == 1080
    assert result["fps"] == 30
    assert result["shots"] == 2
    assert result["duration_seconds"] > 0
    assert len(result["video"]) > 1000
    # MP4 file begins with standard ftyp box signature within first 16 bytes
    assert b"ftyp" in result["video"][:32]


def test_render_animatic_with_audio_track():
    if not shutil.which("ffmpeg"):
        pytest.skip("ffmpeg not available on host")

    script = _sample_script()
    pkg = build_production_package(script)
    result = render.render_animatic(pkg, beat_audio={1: _dummy_wav(2.0), 3: _dummy_wav(1.0)})
    assert result["narration_mode"] == "tts"
    assert b"ftyp" in result["video"][:32]
    expected = sum(render._frames(t) for t in (render.TITLE_SECONDS, 2.4, 1.4, render.END_MIN_SECONDS)) / render.FPS
    assert result["duration_seconds"] == pytest.approx(expected, abs=0.01)
    with tempfile.NamedTemporaryFile(suffix=".mp4") as f:
        f.write(result["video"]); f.flush()
        probe = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "stream=codec_type:format=duration", "-of", "csv=p=0", f.name], capture_output=True, text=True).stdout.split()
    assert {"video", "audio", "subtitle"} <= set(probe)
    assert float(probe[-1]) == pytest.approx(expected, abs=0.1)


def test_render_hindi_when_text_layout_is_available():
    if not shutil.which("ffmpeg") or not render.toolchain_status()["hindi_text"]:
        pytest.skip("ffmpeg or FriBiDi not available on host")
    script = _sample_script()
    script.content["title"] = "होर्मुज़ संकट"
    script.content["acts"][0]["beats"][0]["narration"] = "होर्मुज़ जलडमरूमध्य में गुरुवार सुबह एक टैंकर रोका गया।"
    result = render.render_animatic(build_production_package(script), language="hi")
    assert b"ftyp" in result["video"][:32]


def test_render_animatic_unavailable_raises():
    script = _sample_script()
    pkg = build_production_package(script)
    with patch.object(render, "toolchain_status", return_value={"available": False, "missing": ["ffmpeg"]}):
        with pytest.raises(render.RenderUnavailable) as exc:
            render.render_animatic(pkg)
        assert "ffmpeg" in str(exc.value)


def test_render_animatic_nothing_to_render_zero_duration():
    pkg = {"shots": [{"included_in_timeline": True, "duration_seconds": 0.0}]}
    with patch.object(render, "toolchain_status", return_value={"available": True, "missing": []}):
        with pytest.raises(render.NothingToRender):
            render.render_animatic(pkg)


# ============================================================================
# API Endpoint Integration Tests
# ============================================================================

async def _seed_project(client: AsyncClient, db_session, script_obj, *, project_title="Animatic Test"):
    project = (await client.post("/api/projects", json={"title": project_title})).json()
    db_session.add(Script(
        id=f"scr_{project['id']}",
        project_id=project["id"],
        content=script_obj.content,
        sources=script_obj.sources,
        stats={},
        model="test",
    ))
    await db_session.commit()
    return project


@pytest.mark.asyncio
async def test_animatic_endpoint_404(client: AsyncClient):
    res = await client.post("/api/projects/proj_nonexistent/production-package/animatic")
    assert res.status_code == 404


@pytest.mark.asyncio
async def test_animatic_endpoint_404_no_script(client: AsyncClient):
    project = (await client.post("/api/projects", json={"title": "Scriptless"})).json()
    res = await client.post(f"/api/projects/{project['id']}/production-package/animatic")
    assert res.status_code == 404
    assert "No narration script yet" in res.json()["detail"]


@pytest.mark.asyncio
async def test_production_package_includes_toolchain_info(client: AsyncClient, db_session):
    script = _sample_script()
    project = await _seed_project(client, db_session, script)
    pid = project["id"]

    res = await client.get(f"/api/projects/{pid}/production-package")
    assert res.status_code == 200
    data = res.json()
    assert "render_toolchain" in data
    assert "available" in data["render_toolchain"]


@pytest.mark.asyncio
async def test_animatic_endpoint_503_when_toolchain_missing(client: AsyncClient, db_session):
    script = _sample_script()
    project = await _seed_project(client, db_session, script)
    pid = project["id"]

    with patch("app.services.render.toolchain_status", return_value={"available": False, "missing": ["ffmpeg", "Pillow"]}):
        res = await client.post(f"/api/projects/{pid}/production-package/animatic")
        assert res.status_code == 503
        assert "Render toolchain missing" in res.json()["detail"]


@pytest.mark.asyncio
async def test_animatic_endpoint_409_when_all_beats_blocked(client: AsyncClient, db_session):
    blocked_script = SimpleNamespace(
        project_id="blocked_all",
        content={
            "title": "Blocked Script",
            "acts": [{
                "title": "Act 1",
                "beats": [
                    {"kind": "fact", "narration": f"{NEEDS_SOURCE} Uncited fact", "citations": []}
                ],
            }],
        },
        sources=[],
    )
    project = await _seed_project(client, db_session, blocked_script, project_title="All Blocked")
    pid = project["id"]

    with patch("app.services.render.toolchain_status", return_value={"available": True}):
        res = await client.post(f"/api/projects/{pid}/production-package/animatic")
    assert res.status_code == 409
    assert "Nothing to render" in res.json()["detail"]


@pytest.mark.asyncio
async def test_animatic_endpoint_success_silent(client: AsyncClient, db_session):
    if not shutil.which("ffmpeg"):
        pytest.skip("ffmpeg not available on host")

    script = _sample_script()
    project = await _seed_project(client, db_session, script)
    pid = project["id"]

    res = await client.post(f"/api/projects/{pid}/production-package/animatic")
    assert res.status_code == 200
    assert res.headers["content-type"].startswith("video/mp4")
    assert "inline; filename=" in res.headers["content-disposition"]
    assert len(res.content) > 1000
    assert b"ftyp" in res.content[:32]


@pytest.mark.asyncio
async def test_animatic_endpoint_attachment_download(client: AsyncClient, db_session):
    if not shutil.which("ffmpeg"):
        pytest.skip("ffmpeg not available on host")

    script = _sample_script()
    project = await _seed_project(client, db_session, script)
    pid = project["id"]

    res = await client.post(f"/api/projects/{pid}/production-package/animatic?download=true")
    assert res.status_code == 200
    assert "attachment; filename=" in res.headers["content-disposition"]


@pytest.mark.asyncio
async def test_animatic_endpoint_with_tts_audio(client: AsyncClient, db_session):
    if not shutil.which("ffmpeg"):
        pytest.skip("ffmpeg not available on host")

    script = _sample_script()
    project = await _seed_project(client, db_session, script)
    pid = project["id"]
    fake_wav = _dummy_wav(duration_seconds=2.0)

    with patch("app.services.gemini.request_audio", return_value=fake_wav) as tts:
        res = await client.post(f"/api/projects/{pid}/production-package/animatic?with_audio=true")
        assert res.status_code == 200
        assert res.headers["content-type"].startswith("video/mp4")
        assert len(res.content) > 1000
        assert tts.call_count == 2  # one call per line that made the timeline
        assert (await client.post(f"/api/projects/{pid}/production-package/animatic?with_audio=true")).status_code == 200
        assert tts.call_count == 2  # unchanged lines come from the cache


def test_documentary_captions_leave_uncaptioned_artwork_visible():
    shot = {"act_index": 2, "act_title": "Rush hour", "citations": []}
    overlay = render._overlay(shot, "Short caption.", render.LABELS["en"], "Illustration • sample")
    assert overlay.getpixel((render.WIDTH // 2, render.HEIGHT - 150))[3] > 200
    assert overlay.getpixel((200, render.HEIGHT - 150))[3] == 0
    assert overlay.getpixel((render.WIDTH // 2, render.HEIGHT // 2))[3] == 0
    credit = overlay.crop((render.MARGIN - 4, 1010, 900, 1070))
    assert credit.getchannel("A").getbbox() is not None


def test_staged_maps_keep_their_own_chrome_and_do_not_zoom(tmp_path):
    pkg = build_production_package(_sample_script())
    image = tmp_path / "map.png"
    Image.new("RGB", (1920, 1080), "#375251").save(image)
    pkg["shots"][0]["media_asset"] = {"file_path": str(image), "source_credit": render.MAP_CREDIT}
    segments = render.plan_segments(pkg, tmp_path)
    assert not segments[1]["zoom"]
    with Image.open(segments[1]["overlays"][0][0]) as overlay:
        assert overlay.crop((0, 0, 1920, 110)).getchannel("A").getbbox() is None
    pkg["shots"][0]["media_asset"]["source_credit"] = "AI-generated illustration, not real footage"
    segments = render.plan_segments(pkg, tmp_path)
    assert segments[1]["zoom"]
    with Image.open(segments[1]["overlays"][0][0]) as overlay:
        assert overlay.crop((render.MARGIN - 4, 1010, 1000, 1070)).getchannel("A").getbbox() is not None


def test_opener_uses_only_renderable_art_with_credit(tmp_path):
    asset = tmp_path / "staged-image.png"
    Image.new("RGB", (1920, 1080), "#527975").save(asset)
    pkg = build_production_package(_sample_script())
    staged = {"file_path": str(asset), "source_credit": "Illustration • sample"}
    pkg["shots"][1]["media_asset"] = staged  # blocked beat artwork must not leak into the opener
    shots = render.renderable_shots(pkg)
    assert render._opening_art(shots) == (None, "")
    pkg["shots"][0]["media_asset"] = {"file_path": str(tmp_path / "not-there.png")}
    pkg["shots"][2]["media_asset"] = staged
    art, credit = render._opening_art(shots)
    assert credit == staged["source_credit"]
    card = render._title_card(pkg, render.LABELS["en"], art, credit)
    assert card.getpixel((1450, 500)) == (82, 121, 117)
    assert card.crop((965, 860, 1500, 930)).getcolors() != [(37450, render.GRAPHITE)]


def test_opening_map_uses_contain_not_crop_and_slates_are_paced(tmp_path):
    asset = tmp_path / "map.png"
    Image.new("RGB", (1920, 1080), "#527975").save(asset)
    pkg = build_production_package(_sample_script())
    pkg["shots"][0]["media_asset"] = {"file_path": str(asset), "source_credit": render.MAP_CREDIT}
    segments = render.plan_segments(pkg, tmp_path)
    with Image.open(segments[0]["background"]) as card:
        assert card.getpixel((1450, 500)) == (82, 121, 117)
        assert card.getpixel((1450, 265)) == render.BLACK  # preserve the full map rather than crop to the panel
    assert segments[0]["frames"] == render._frames(2.6)
    assert segments[-1]["frames"] == render._frames(render.END_MIN_SECONDS)
    pkg["shots"][0]["citations"] = [{"id": f"S{i}", "found": True} for i in range(20)]
    assert render.plan_segments(pkg, tmp_path)[-1]["frames"] == render._frames(render.END_MAX_SECONDS)
