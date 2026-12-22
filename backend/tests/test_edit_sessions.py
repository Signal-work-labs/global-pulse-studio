"""Draft persistence and privacy through the public API boundary."""
import base64
import io
import wave

import pytest

from app.config import settings
from sqlalchemy import delete

from app.models.project import EditSession, Script
from test_project_ownership import sign_in  # noqa: F401


@pytest.mark.asyncio
async def test_owner_can_resume_both_drafts_after_relogin(client, db_session, sign_in, monkeypatch):
    monkeypatch.setattr(settings, "SHARED_PROJECTS", True)
    await sign_in("editor@example.com")
    project = (await client.post("/api/projects", json={"title": "Private cut"})).json()
    db_session.add(Script(id="draft-script", project_id=project["id"],
                          content={"acts": [{"beats": [{}, {}]}]}, model="test"))
    await db_session.commit()
    root = f"/api/projects/{project['id']}/edit-session"
    url = root + "/timeline"
    query = {"script_id": "draft-script"}
    assert (await client.get(url, params=query)).json() is None

    audio = io.BytesIO()
    with wave.open(audio, "wb") as f:
        f.setparams((1, 2, 8000, 0, "NONE", "not compressed"))
        f.writeframes(bytes(2 * 8000))
    wav = base64.b64encode(audio.getvalue()).decode()
    take = {"shot_number": 2, "original_seconds": 1, "seconds": 1, "original": wav, "edited": None}
    cut = {"format": "long", "order": [2, 1], "excluded": [1], "holds": {"2": 52},
           "takes": [take], "fingerprint": "a" * 64}
    post_url = root + "/post"
    post = {"platform": "youtube-long", "editions": {p: {"title": p, "description": "Copy", "tags": "#one"}
            for p in ("youtube", "youtube-long", "instagram")}, "credits": "Private source", "ai_narration": False}
    for path, data in ((url, cut), (post_url, post)):
        response = await client.put(path, json={**query, "data": data})
        assert response.status_code == 200, response.text
        for other in ("mate@example.com", "boss@example.com"):
            await sign_in(other)
            assert (await client.get(path, params=query)).status_code == 404
            assert (await client.put(path, json={**query, "data": data})).status_code == 404
        await sign_in("editor@example.com")
        response = await client.get(path, params=query)
        assert response.headers["cache-control"] == "no-store"
        assert response.json() == {**query, "data": data}
    assert (await client.put(url, json={**query, "data": {**cut, "takes": [{**take, "original": "!!!!"}]}})).status_code == 422
    assert (await client.put(url, json={**query, "data": {**cut, "takes": [{**take, "original_seconds": 2}]}})).status_code == 422
    assert (await client.put(url, json={**query, "data": {**cut, "order": [1, 1]}})).status_code == 422
    assert (await client.get(url, params={"script_id": "other-script"})).status_code == 409
    from app.routers import edit_sessions
    with monkeypatch.context() as limits:
        limits.setattr(edit_sessions, "MAX_AUDIO", 100)
        assert (await client.put(url, json={**query, "data": cut})).status_code == 413
    monkeypatch.setattr(edit_sessions, "MAX_BODY", 128)
    assert (await client.put(url, json={**query, "data": cut})).status_code == 413
    assert (await client.get(url, params=query)).json() == {**query, "data": cut}
    client.cookies.clear()
    assert (await client.get(url, params=query)).status_code == 401
    await sign_in("editor@example.com")
    await db_session.execute(delete(Script).where(Script.id == "draft-script"))
    await db_session.commit()
    db_session.expunge_all()
    for panel in ("timeline", "post"):
        assert await db_session.get(EditSession, ("draft-script", panel)) is None
