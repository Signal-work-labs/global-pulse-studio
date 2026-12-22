"""Exercise the private queue through HTTP and a separately opened worker session."""
import hashlib
import io
import json
import time
import zipfile

import pytest
from sqlalchemy import select, update

from app.config import settings
from app.models.project import RenderJob, Script
from app.routers import render_jobs
from conftest import TestingSessionLocal
from test_project_ownership import sign_in  # noqa: F401


@pytest.mark.asyncio
async def test_private_background_kit_lifecycle(client, db_session, sign_in, monkeypatch):
    monkeypatch.setattr(settings, "SHARED_PROJECTS", True)
    monkeypatch.setattr(render_jobs, "AsyncSessionLocal", TestingSessionLocal)
    await sign_in("editor@example.com")
    pid = (await client.post("/api/projects", json={"title": "Export test"})).json()["id"]
    db_session.add(Script(id="queue-script", project_id=pid, model="fixture", content={
        "title": "Test",
        "acts": [{"beats": [{"kind": "analysis", "narration": "An example scene.", "citations": []}]}],
    }))
    await db_session.commit()
    url = f"/api/projects/{pid}/render-jobs"
    assert (await client.post(url, json={})).status_code == 409
    cut = {"format": "short", "order": None, "holds": {}, "excluded": [], "takes": [], "fingerprint":
           hashlib.sha256(b'[[1,"analysis","An example scene."]]').hexdigest()}
    saved = f"/api/projects/{pid}/edit-session/timeline"
    async def write_cut():
        assert (await client.put(saved, json={"script_id": "queue-script", "data": cut})).status_code == 200

    await write_cut()
    first = await client.post(url, json={})
    assert first.status_code == 202, first.text
    entry = first.json()
    assert (entry["status"], entry["kind"], entry["format"]) == ("queued", "rough", "short")
    assert (await client.post(url, json={})).json()["id"] == entry["id"]
    asset = f"{url}/{entry['id']}/file"
    assert (await client.get(asset)).status_code == 404

    seen = []
    def bundle(plan, language, takes, *, max_output, post_drafts):
        seen.append((plan["format"], takes, max_output))
        stream = io.BytesIO()
        with zipfile.ZipFile(stream, "w") as out:
            out.writestr("caption-guide.srt", "fixture captions")
            out.writestr("silent-short.mp4", b"synthetic test blob")
        return stream.getvalue()
    monkeypatch.setattr(render_jobs.recording_kit, "render_zip", bundle)
    assert await render_jobs.run_one(render_jobs.storage())
    result = await client.get(asset)
    assert result.status_code == 200
    assert result.headers["cache-control"] == "no-store"
    with zipfile.ZipFile(io.BytesIO(result.content)) as z:
        assert z.namelist() == ["caption-guide.srt", "silent-short.mp4"]
    assert seen == [("short", None, render_jobs.MAX_OUTPUT)]
    assert (await client.get(url)).json()[0]["status"] == "ready"
    assert (await client.post(f"{url}/{entry['id']}/retry", json={})).status_code == 409

    for other in ("mate@example.com", "boss@example.com"):
        await sign_in(other)
        assert (await client.get(url)).status_code == 404
        assert (await client.get(asset)).status_code == 404
        assert (await client.post(url, json={})).status_code == 404
    await sign_in("editor@example.com")

    cut["format"] = "long"
    await write_cut()
    second = (await client.post(url, json={})).json()
    assert second["id"] != entry["id"] and second["format"] == "long"
    cut["holds"] = {"1": 60}
    await write_cut()
    assert await render_jobs.run_one(render_jobs.storage())
    async with TestingSessionLocal() as fresh:
        stale = await fresh.get(RenderJob, second["id"])
        assert stale.status == "failed" and "changed" in stale.error
    assert (await client.post(f"{url}/{second['id']}/retry", json={})).status_code == 409

    current = (await client.post(url, json={})).json()
    def fails(*args, **kwargs):
        raise OSError("must not reveal local path")
    monkeypatch.setattr(render_jobs.recording_kit, "render_zip", fails)
    assert await render_jobs.run_one(render_jobs.storage())
    assert (await client.post(f"{url}/{current['id']}/retry", json={})).status_code == 202
    assert await render_jobs.run_one(render_jobs.storage())
    assert (await client.post(f"{url}/{current['id']}/retry", json={})).status_code == 409
    assert all("local path" not in str(job.get("error")) for job in (await client.get(url)).json())

    async with TestingSessionLocal() as fresh:
        await fresh.execute(update(RenderJob).where(RenderJob.id == entry["id"]).values(expires_at=int(time.time()) - 1))
        await fresh.commit()
        await render_jobs.cleanup(render_jobs.storage(), fresh)
        assert await fresh.scalar(select(RenderJob.id).where(RenderJob.id == entry["id"])) is None
    assert (await client.get(asset)).status_code == 404
    assert not (render_jobs.storage() / (entry["id"] + ".zip")).exists()
