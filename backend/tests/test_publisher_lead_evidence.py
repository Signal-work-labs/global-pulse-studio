"""Regressions for attaching the official publisher source to a private project."""
import hashlib

import pytest

from app.config import settings
from test_project_ownership import sign_in  # noqa: F401
from test_research_inbox import LEAD, ROOT, TOKEN


@pytest.mark.asyncio
async def test_attach_original_publisher_evidence_is_private_idempotent_and_not_a_verdict(client, sign_in, monkeypatch):
    import httpx
    from app.routers import projects
    from app.services import scriptwriter
    from app.config import settings

    monkeypatch.setattr(settings, "RBI_INBOX_OWNER_EMAIL", "editor@example.com")
    monkeypatch.setattr(settings, "RBI_INBOX_TOKEN_SHA256", hashlib.sha256(TOKEN.encode()).hexdigest())
    monkeypatch.setattr(settings, "SHARED_PROJECTS", True)
    key = {"Authorization": "Bearer " + TOKEN}
    assert (await client.post(ROOT + "/ingest", json={"leads": [LEAD]}, headers=key)).status_code == 201
    await sign_in("editor@example.com")
    lead = (await client.get(ROOT)).json()["items"][0]
    project = (await client.post(ROOT + "/" + lead["id"] + "/draft")).json()["project_id"]
    path = f"/api/projects/{project}/sources/publisher-lead"
    fetched = []
    text = "This fictional public statement describes a procedure from the original institution. " * 8

    async def read(http, url):
        assert url == lead["url"]
        for hook in http.event_hooks["request"]:
            await hook(httpx.Request("GET", url))
            with pytest.raises(ValueError):
                await hook(httpx.Request("GET", "https://example.org/not-the-publication"))
            with pytest.raises(ValueError):
                await hook(httpx.Request("GET", url.replace("1234", "9999")))
        fetched.append(url)
        return text

    monkeypatch.setattr(projects, "fetch_page_text", read)
    for other in ("mate@example.com", "boss@example.com"):
        await sign_in(other)
        assert (await client.post(path)).status_code == 404
    assert not fetched
    await sign_in("editor@example.com")
    first = await client.post(path, json={"url":"https://example.org/ignored"})
    assert first.status_code == 200, first.text
    report = first.json()
    assert report["title"] == LEAD["title"] and report["url"] == lead["url"]
    assert report["published_at"] == LEAD["publisher_date"]
    assert report["publisher_kind"] == "official" and report["words"] > 0 and "text" not in report
    assert (await client.post(path)).json() == report
    assert fetched == [lead["url"]]
    assert (await client.get(f"/api/projects/{project}/sources")).json() == [report]
    assert (await client.get(f"/api/projects/{project}/claims")).json() == []
    assert (await client.get(ROOT)).json()["items"][0]["reviewed_at"] is None
    raw = scriptwriter.extra_source(1, {**report, "text": text})
    assert "not independent verification" in scriptwriter.build_prompt("Title", None, 3, [raw], [])
    assert "not independent verification" in scriptwriter.build_extend_prompt({"acts":[]}, [raw], 200)
    assert "not independent verification" in scriptwriter.build_suggest_prompt({"narration":"A statement."}, [raw])


@pytest.mark.asyncio
async def test_failed_publisher_read_keeps_notes_and_creates_no_report(client, sign_in, monkeypatch):
    from app.routers import projects
    monkeypatch.setattr(settings, "RBI_INBOX_OWNER_EMAIL", "editor@example.com")
    monkeypatch.setattr(settings, "RBI_INBOX_TOKEN_SHA256", hashlib.sha256(TOKEN.encode()).hexdigest())
    key = {"Authorization": "Bearer " + TOKEN}
    await client.post(ROOT + "/ingest", json={"leads": [LEAD]}, headers=key)
    await sign_in("editor@example.com")
    lead = (await client.get(ROOT)).json()["items"][0]
    project = (await client.post(ROOT + "/" + lead["id"] + "/draft")).json()["project_id"]
    base = f"/api/projects/{project}"
    await client.patch(base, json={"editorial_brief":{"angle":"Keep this angle","source_notes":"","unknowns":"","next_check":""}})

    async def bad_page(*_):
        raise ValueError("blocked or unreadable")
    monkeypatch.setattr(projects, "fetch_page_text", bad_page)
    result = await client.post(base + "/sources/publisher-lead")
    assert result.status_code == 422
    assert (await client.get(base + "/sources")).json() == []
    assert (await client.get(base)).json()["editorial_brief"]["angle"] == "Keep this angle"

    async def short_page(*_):
        return "Only a title"
    monkeypatch.setattr(projects, "fetch_page_text", short_page)
    assert (await client.post(base + "/sources/publisher-lead")).status_code == 422
    assert (await client.get(base + "/sources")).json() == []
