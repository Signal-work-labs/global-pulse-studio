"""Scoped service auth and separate browser review authorization."""
import hashlib

import pytest

from app.config import settings
from test_project_ownership import sign_in  # noqa: F401

ROOT = "/api/research-inbox/rbi"
TOKEN = "X" * 43
LEAD = {"title": "Official RBI release", "url": "https://www.rbi.org.in/scripts/BS_PressReleaseDisplay.aspx?prid=1234",
        "source": "RBI Press Releases", "publisher_date": "Mon, 21 Dec 2026 19:50:00", "published_at": None}


@pytest.mark.asyncio
async def test_service_ingest_and_private_review(client, sign_in, monkeypatch):
    key = {"Authorization": "Bearer " + TOKEN}
    assert (await client.post(ROOT + "/ingest", json={"leads": [LEAD]}, headers=key)).status_code == 404
    monkeypatch.setattr(settings, "RBI_INBOX_OWNER_EMAIL", "editor@example.com")
    monkeypatch.setattr(settings, "RBI_INBOX_TOKEN_SHA256", hashlib.sha256(TOKEN.encode()).hexdigest())
    await sign_in("editor@example.com")
    assert (await client.post(ROOT + "/ingest", json={"leads": [LEAD]})).status_code == 401
    client.cookies.clear()
    assert (await client.get(ROOT, headers=key)).status_code == 401
    assert (await client.post(ROOT + "/ingest", json={"leads": [LEAD]}, headers={"Authorization": "Bearer " + "Y"*43})).status_code == 401
    first = await client.post(ROOT + "/ingest", json={"leads": [LEAD]}, headers=key)
    assert first.status_code == 201 and first.json() == {"inserted": 1, "duplicates": 0}
    duplicate = {**LEAD, "title": "Changed title", "url": "https://rbi.org.in/Scripts/BS_PRESSRELEASEDISPLAY.aspx?PRID=1234#page"}
    assert (await client.post(ROOT + "/ingest", json={"leads": [duplicate, duplicate]}, headers=key)).json() == {
        "inserted": 0, "duplicates": 2}
    await sign_in("editor@example.com")
    result = await client.get(ROOT)
    assert result.headers["cache-control"] == "no-store"
    row = result.json()["items"][0]
    assert row["title"] == LEAD["title"]
    assert row["publisher_date"] == LEAD["publisher_date"] and row["published_at"] is None
    assert row["url"] == "https://www.rbi.org.in/Scripts/BS_PressReleaseDisplay.aspx?prid=1234"
    review = ROOT + "/" + row["id"]
    for other in ("mate@example.com", "boss@example.com"):
        await sign_in(other)
        assert (await client.get(ROOT)).status_code == 404
        assert (await client.patch(review, json={"reviewed": True})).status_code == 404
    client.cookies.clear()
    assert (await client.patch(review, json={"reviewed": True}, headers=key)).status_code == 401
    await sign_in("editor@example.com")
    assert (await client.patch(review, json={"reviewed": True})).json()["reviewed_at"]
    assert (await client.get(ROOT)).json()["items"] == []
    assert (await client.post(ROOT + "/ingest", json={"leads": [LEAD]}, headers=key)).status_code == 200
    assert (await client.get(ROOT, params={"status": "reviewed"})).json()["items"][0]["id"] == row["id"]
    assert (await client.patch(review, json={"reviewed": False})).json()["reviewed_at"] is None


@pytest.mark.asyncio
async def test_fixed_rbi_paths_and_payload_caps(client, monkeypatch):
    from app.routers import research_inbox
    key = {"Authorization": "Bearer " + TOKEN}
    monkeypatch.setattr(settings, "RBI_INBOX_OWNER_EMAIL", "editor@example.com")
    monkeypatch.setattr(settings, "RBI_INBOX_TOKEN_SHA256", hashlib.sha256(TOKEN.encode()).hexdigest())
    for url in ("http://rbi.org.in/Scripts/BS_PressReleaseDisplay.aspx?prid=1234",
                "https://rbi.org.in@evil.test/Scripts/BS_PressReleaseDisplay.aspx?prid=1234",
                "https://www.rbi.org.in.evil.test/Scripts/BS_PressReleaseDisplay.aspx?prid=1234",
                "https://www.rbi.org.in/Scripts/BS_PressReleaseDisplay.aspx?prid=1234&prid=9",
                "https://www.rbi.org.in/Scripts/BS_PressReleaseDisplay.aspx?prid=1234&url=https://localhost",
                "https://www.rbi.org.in/some-other-route"):
        r = await client.post(ROOT + "/ingest", json={"leads": [LEAD, {**LEAD, "url": url}]}, headers=key)
        assert r.status_code == 422, r.text
    notification = {**LEAD, "url": "https://www.rbi.org.in/scripts/NotificationUser.aspx?Mode=0&Id=12",
                    "source": "RBI Notifications"}
    assert (await client.post(ROOT + "/ingest", json={"leads": [notification]}, headers=key)).status_code == 201
    assert (await client.post(ROOT + "/ingest", json={"leads": [{**notification, "published_at": "2026-12-21T19:50:00"}]},
                             headers=key)).status_code == 422
    assert (await client.post(ROOT + "/ingest", json={"leads": [LEAD] * 51}, headers=key)).status_code == 422
    monkeypatch.setattr(research_inbox, "MAX_BODY", 30)
    assert (await client.post(ROOT + "/ingest", json={"leads": [LEAD]}, headers=key)).status_code == 413


@pytest.mark.asyncio
async def test_india_inbox_separate_scope_valid_dates_and_source_filters(client, sign_in, monkeypatch):
    itoken = "Y" * 43
    monkeypatch.setattr(settings, "RBI_INBOX_OWNER_EMAIL", "editor@example.com")
    monkeypatch.setattr(settings, "RBI_INBOX_TOKEN_SHA256", hashlib.sha256(TOKEN.encode()).hexdigest())
    monkeypatch.setattr(settings, "INDIA_INBOX_TOKEN_SHA256", hashlib.sha256(itoken.encode()).hexdigest())
    rbi = {"Authorization": "Bearer " + TOKEN}
    india = {"Authorization": "Bearer " + itoken}
    new = ROOT + "/india/ingest"
    sebi = {"title": "SEBI example", "url": "https://www.sebi.gov.in/legal/circulars/dec-2026/common-code_106360.html",
            "source": "sebi-circular", "publisher_date": "2026-12-18"}
    isro = {"title": "ISRO example", "url": "https://www.isro.gov.in/ISRO_EN/Update_on_GSLV_F18_NVS_03.html",
            "source": "isro-update", "publisher_date": "2026-12-04"}
    assert (await client.post(new, json={"leads": [sebi]}, headers=rbi)).status_code == 401
    assert (await client.post(ROOT + "/ingest", json={"leads": [LEAD]}, headers=india)).status_code == 401
    assert (await client.post(ROOT + "/ingest", json={"leads": [sebi]}, headers=rbi)).status_code == 422
    assert (await client.post(new, json={"leads": [LEAD]}, headers=india)).status_code == 422
    for row in ({**sebi, "publisher_date": "2026-02-30"}, {**isro, "publisher_date": "Dec 04, 2026"},
                {**isro, "url": "https://www.isro.gov.in/ISRO_EN/Archives.html"},
                {**sebi, "url": sebi["url"] + "?redirect=https://example.com"},
                {**sebi, "url": sebi["url"].replace("www.sebi.gov.in", "www.sebi.gov.in@example.com")}):
        assert (await client.post(new, json={"leads": [row]}, headers=india)).status_code == 422
    assert (await client.post(ROOT + "/ingest", json={"leads": [LEAD]}, headers=rbi)).status_code == 201
    assert (await client.post(new, json={"leads": [sebi, isro]}, headers=india)).json()["inserted"] == 2
    await sign_in("editor@example.com")
    for filter_value, count in (("all",3), ("rbi",1), ("sebi",1), ("isro",1)):
        items = (await client.get(ROOT, params={"source": filter_value})).json()["items"]
        assert len(items) == count
    row = (await client.get(ROOT, params={"source":"sebi"})).json()["items"][0]
    await client.patch(ROOT + "/" + row["id"], json={"reviewed":True})
    assert (await client.post(new, json={"leads": [{**sebi, "url": sebi["url"] + "#ref"}]}, headers=india)).json()["inserted"] == 0
    assert (await client.get(ROOT, params={"source":"sebi","status":"reviewed"})).json()["items"][0]["id"] == row["id"]
    await sign_in("mate@example.com")
    assert (await client.get(ROOT, params={"source":"sebi"})).status_code == 404


@pytest.mark.asyncio
async def test_owner_private_draft_preserves_original_and_review_state(client, sign_in, monkeypatch):
    monkeypatch.setattr(settings, "RBI_INBOX_OWNER_EMAIL", "editor@example.com")
    monkeypatch.setattr(settings, "RBI_INBOX_TOKEN_SHA256", hashlib.sha256(TOKEN.encode()).hexdigest())
    monkeypatch.setattr(settings, "SHARED_PROJECTS", True)
    key = {"Authorization": "Bearer " + TOKEN}
    assert (await client.post(ROOT + "/ingest", json={"leads": [LEAD]}, headers=key)).status_code == 201
    await sign_in("editor@example.com")
    lead = (await client.get(ROOT)).json()["items"][0]
    draft = ROOT + "/" + lead["id"] + "/draft"
    made = await client.post(draft, json={})
    assert made.status_code == 201, made.text
    assert made.headers["cache-control"] == "no-store"
    project_id = made.json()["project_id"]
    path = "/api/projects/" + project_id
    detail = (await client.get(path)).json()
    assert detail["status"] == "concept"
    assert detail["lead_provenance"] == {key: lead[key] for key in
                                         ("title", "url", "publisher_date", "published_at", "source")}
    assert (await client.get(path + "/claims")).json() == []
    assert (await client.get(ROOT)).json()["items"][0]["reviewed_at"] is None
    assert (await client.patch(path, json={"title": "Working headline"})).status_code == 200
    retried = await client.post(draft, json={"title": "Ignored client data"})
    assert retried.status_code == 200 and retried.json() == made.json()
    assert (await client.get(path)).json()["title"] == "Working headline"
    assert len((await client.get("/api/projects")).json()) == 1
    for other in ("mate@example.com", "boss@example.com"):
        await sign_in(other)
        assert (await client.post(draft)).status_code == 404
        assert (await client.get(path)).status_code == 404
        assert (await client.get("/api/projects")).json() == []
    client.cookies.clear()
    assert (await client.post(draft, headers=key)).status_code == 401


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
