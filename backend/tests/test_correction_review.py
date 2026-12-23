"""Corrections must not be mistaken for current factual support."""
from types import SimpleNamespace

import pytest

from app.models.project import Script
from app.routers.projects import _script_markdown
from app.services import production, recording_kit, scriptwriter, watch


def sample():
    sources = [
        {"id": "S1", "kind": "article", "outlet": "Example", "published_at": "2026-12-23", "title": "Changed report", "url": "https://a.example", "watch": {"status": "changed"}},
        {"id": "S2", "kind": "article", "outlet": "Example", "published_at": "2026-12-23", "title": "Other report", "url": "https://b.example"},
    ]
    content = {"title": "Test", "acts": [{"title": "Chapter", "beats": [
        {"kind": "fact", "narration": "Traffic fell.", "citations": ["S1"], "support": {"verdict": "supported"}},
        {"kind": "fact", "narration": "Costs rose.", "citations": ["S2"], "support": {"verdict": "supported"}},
    ]}]}
    stats = scriptwriter.verify_script(content, sources, 3)
    stats["support"] = scriptwriter.support_summary(content)
    return SimpleNamespace(project_id="test", content=content, sources=sources, stats=stats, model="test")


def test_changed_report_keeps_line_open_and_export_is_honest():
    script = sample()
    assert scriptwriter.open_lines(script.content, script.sources) == 1
    md = "\n".join(_script_markdown(script))
    assert "citation-reference checks (not proof of factual accuracy)" in md
    assert "prior support is historical" in md
    assert "verified against sources" not in md
    package = production.build_production_package(script)
    changed = scriptwriter.changed_source_ids(script.sources)
    with pytest.raises(recording_kit.KitError, match="Review these shots"):
        recording_kit.make_plan(package, script.content, 1, 2, changed_sources=changed)
    assert len(recording_kit.make_plan(package, script.content, 2, 2, changed_sources=changed)["scenes"]) == 1


def test_unreachable_does_not_erase_known_correction():
    script = sample()
    revised = watch.apply(script.sources, {"S1": {"status": "unreachable"}}, {"S1": "https://a.example"})
    assert scriptwriter.changed_source_ids(revised) == {"S1"}
    revised = watch.apply(revised, {"S1": {"status": "unchanged"}}, {"S1": "https://a.example"})
    assert not scriptwriter.changed_source_ids(revised)


@pytest.mark.asyncio
async def test_readiness_and_recording_endpoint_reject_stale_check(client, db_session):
    pid = (await client.post("/api/projects", json={"title": "Correction test"})).json()["id"]
    script = sample()
    db_session.add(Script(id="correction_review", project_id=pid, content=script.content, sources=script.sources,
                          stats=script.stats, model=script.model))
    await db_session.commit()
    ready = (await client.get(f"/api/projects/{pid}/readiness")).json()
    assert ready["script_lines_open"] == 1
    assert not ready["script_support_checked"]
    assert any("changed or missing reports" in w for w in ready["warnings"])
    overview = (await client.get("/api/projects/overview")).json()
    assert next(row for row in overview if row["id"] == pid)["script_lines_open"] == 1
    response = await client.post(f"/api/projects/{pid}/production-package/recording-kit")
    assert response.status_code == 422
    assert "Review these shots" in response.json()["detail"]
