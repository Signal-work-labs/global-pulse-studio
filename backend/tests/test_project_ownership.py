"""Project access for separate creators and explicitly shared workspaces."""
import pytest
from sqlalchemy import create_engine, inspect, text

import app.models  # noqa: F401  (registers every table on Base.metadata)
from app import auth
from app.config import settings
from app.database import Base, upgrade_schema
from app.models.project import Project


@pytest.fixture
def sign_in(client, monkeypatch):
    monkeypatch.setattr(settings, "AUTH_ALLOWED_EMAILS", ["editor@example.com", "mate@example.com", "boss@example.com"])
    monkeypatch.setattr(settings, "ADMIN_EMAILS", ["Boss@Example.com"])

    async def switch(email):
        client.cookies.clear()
        client.cookies.set(auth.SESSION_COOKIE, await auth.issue_session(email, 60))
    return switch


@pytest.mark.asyncio
async def test_teammate_can_edit_but_not_delete(client, sign_in, monkeypatch):
    monkeypatch.setattr(settings, "SHARED_PROJECTS", True)
    await sign_in("editor@example.com")
    created = (await client.post("/api/projects", json={"title": "Hormuz", "owner_email": "mate@example.com"})).json()
    assert created["owner_email"] == "editor@example.com"  # never taken from the request body
    url = f"/api/projects/{created['id']}"

    await sign_in("mate@example.com")
    assert [p["id"] for p in (await client.get("/api/projects")).json()] == [created["id"]]
    edited = (await client.patch(url, json={"title": "Edited", "owner_email": "mate@example.com"})).json()
    assert (edited["title"], edited["owner_email"]) == ("Edited", "editor@example.com")
    assert (await client.delete(url)).status_code == 403
    assert (await client.get(url)).status_code == 200

    await sign_in("editor@example.com")
    assert (await client.delete(url)).status_code == 204  # creator, no script yet: a failed setup can be rolled back


@pytest.mark.asyncio
async def test_admin_deletes_any_project_including_ownerless(client, db_session, sign_in):
    await sign_in("editor@example.com")
    owned = (await client.post("/api/projects", json={"title": "Owned"})).json()["id"]
    db_session.add(Project(id="old", title="Old", working_slug="old"))
    await db_session.commit()
    assert (await client.delete("/api/projects/old")).status_code == 404

    await sign_in("boss@example.com")
    assert (await client.get("/api/auth/me")).json()["is_admin"] is True
    for pid in (owned, "old"):
        assert (await client.delete(f"/api/projects/{pid}")).status_code == 204


def test_existing_projects_survive_the_new_column(tmp_path):
    engine = create_engine(f"sqlite:///{tmp_path / 'old.db'}")
    Base.metadata.create_all(engine)
    with engine.begin() as conn:
        conn.execute(text("ALTER TABLE projects DROP COLUMN owner_email"))
        conn.execute(text("INSERT INTO projects (id, title, working_slug, target_duration_mins, status, created_at, updated_at) "
                          "VALUES ('old', 'Old', 'old', 15, 'concept', '2026-01-01', '2026-01-01')"))
        upgrade_schema(conn)
    assert "owner_email" in {c["name"] for c in inspect(engine).get_columns("projects")}
    with engine.connect() as conn:
        assert conn.execute(text("SELECT id, owner_email FROM projects")).all() == [("old", None)]


@pytest.mark.asyncio
async def test_only_admins_delete_scripted_projects_facts_images_and_feeds(client, db_session, sign_in):
    from app.models.project import Claim, MediaAsset, Script
    from app.models.source import Source

    await sign_in("editor@example.com")
    pid = (await client.post("/api/projects", json={"title": "Scripted"})).json()["id"]
    db_session.add_all([
        Script(id="s1", project_id=pid, model="test"),
        Claim(id="c1", project_id=pid, text="A fact"),
        MediaAsset(id="m1", project_id=pid, shot_number=1, filename="x.png", content_type="image/png", file_path="/nonexistent/x.png"),
        Source(id="feed", name="Feed", feed_url="https://feed.example/rss"),
    ])
    await db_session.commit()
    urls = [f"/api/projects/{pid}/claims/c1", f"/api/projects/{pid}/assets/m1", "/api/radar/sources/feed", f"/api/projects/{pid}"]
    for url in urls:
        res = await client.delete(url)
        assert res.status_code == 403, url
        assert "admin" in res.json()["detail"]
    await sign_in("boss@example.com")
    for url in urls:
        assert (await client.delete(url)).status_code == 204, url

@pytest.mark.asyncio
async def test_private_projects_are_inaccessible_to_another_allowed_account(client, sign_in, monkeypatch):
    monkeypatch.setattr(settings, "SHARED_PROJECTS", False)
    await sign_in("editor@example.com")
    project = (await client.post("/api/projects", json={"title": "Private draft"})).json()
    url = f"/api/projects/{project['id']}"
    assert (await client.get(url)).status_code == 200
    await sign_in("mate@example.com")
    assert (await client.get("/api/projects")).json() == []
    assert (await client.get("/api/projects/overview")).json() == []
    for suffix in ("", "/script", "/claims", "/assets", "/export"):
        assert (await client.get(url + suffix)).status_code == 404
    assert (await client.patch(url, json={"title": "Not allowed"})).status_code == 404
    await sign_in("boss@example.com")
    assert (await client.get(url)).status_code == 200


@pytest.mark.asyncio
async def test_editorial_brief_private_and_does_not_change_claim_or_verification(client, sign_in):
    await sign_in("editor@example.com")
    pid = (await client.post("/api/projects", json={"title": "Research draft"})).json()["id"]
    project = f"/api/projects/{pid}"
    assert (await client.post(project + "/claims", json={"text": "A press release asserts a date."})).status_code == 201
    notes = {"angle": "What changed?", "source_notes": "The release names a start date.",
             "unknowns": "No independent confirmation.", "next_check": "Read the implementation circular."}
    saved = await client.patch(project, json={"editorial_brief": notes})
    assert saved.status_code == 200 and saved.json()["editorial_brief"] == notes
    assert (await client.get(project)).json()["editorial_brief"] == notes
    assert (await client.get(project + "/claims")).json()[0]["status"] == "unverified"
    assert (await client.get(project)).json()["status"] == "concept"
    for invalid in ({"unknowns": "x" * 1001}, {"verified": True}):
        assert (await client.patch(project, json={"editorial_brief": invalid})).status_code == 422
    await sign_in("mate@example.com")
    assert (await client.get(project)).status_code == 404
    assert (await client.patch(project, json={"editorial_brief": notes})).status_code == 404
    await sign_in("editor@example.com")
    assert (await client.patch(project, json={"title": "Edited title"})).json()["editorial_brief"] == notes
