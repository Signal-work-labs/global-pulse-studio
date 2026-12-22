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
