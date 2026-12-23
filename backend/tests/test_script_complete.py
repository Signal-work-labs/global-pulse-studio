"""Finishing a script: more reports, a longer script, partial checks and suggested fixes."""
import pytest

import app.routers.projects as projects
from app.services import scriptwriter, verifier
from test_script_edit import edit, line, script  # noqa: F401  (script is a fixture)

PAGE = "Officials said traffic through the strait fell by 40 percent in March. " * 5


def test_extra_reports_are_numbered_after_articles_and_prompt_splits_length():
    sources = scriptwriter.build_sources([], [], [{"url": "https://a.org/x", "title": "X", "outlet": "a.org", "text": "body"}])
    assert [s["id"] for s in sources] == ["W1"] and sources[0]["kind"] == "article"
    assert scriptwriter.next_extra_id([{"id": "S1"}, {"id": "W1"}, {"id": "W4"}]) == 5
    prompt = scriptwriter.build_prompt("T", None, 12, sources, [])
    assert "about 360 words of narration each" in prompt  # 12 min x 150 wpm / 5 acts


def test_apply_additions_inserts_in_place_and_keeps_existing_lines():
    content = {"acts": [{"beats": [line(narration="a"), line(narration="b")]}, {"beats": [line(narration="c")]}]}
    content["acts"][0]["beats"][1]["support"] = {"verdict": "supported"}
    added = scriptwriter.apply_additions(content, [
        {"act": 1, "after": 1, "beats": [{"kind": "fact", "narration": "a2", "citations": ["S1"]}]},
        {"act": 1, "after": 2, "beats": [{"kind": "joke", "narration": "b2", "citations": []}]},
        {"act": 2, "after": 0, "beats": [{"kind": "fact", "narration": " ", "citations": []}]},  # empty: dropped
        {"act": 9, "after": 0, "beats": [{"kind": "fact", "narration": "x", "citations": []}]},  # no such act
    ])
    assert added == 2
    assert [b["narration"] for b in content["acts"][0]["beats"]] == ["a", "a2", "b", "b2"]
    assert content["acts"][0]["beats"][2]["support"] == {"verdict": "supported"}
    assert content["acts"][0]["beats"][3]["kind"] == "analysis"
    assert [b["narration"] for b in content["acts"][1]["beats"]] == ["c"]


@pytest.fixture
def fake_page(monkeypatch):
    async def fetch(client, url):
        if "paywall" in url:
            raise ValueError("no article text found")
        return PAGE
    monkeypatch.setattr(projects, "fetch_page_text", fetch)


@pytest.mark.asyncio
async def test_add_report_joins_the_script_and_can_be_cited(client, script, fake_page):
    res = await client.post(f"/api/projects/{script}/sources", json={"url": "https://news.example.org/a", "title": "Strait traffic"})
    assert res.status_code == 201
    assert res.json()["id"] == "W1" and res.json()["words"] > 0 and "text" not in res.json()
    assert (await client.post(f"/api/projects/{script}/sources", json={"url": "https://news.example.org/a"})).status_code == 409
    assert (await client.post(f"/api/projects/{script}/sources", json={"url": "https://paywall.example.org/b"})).status_code == 422
    assert (await client.post(f"/api/projects/{script}/sources", json={"url": "javascript:alert(1)"})).status_code == 422

    body = (await client.get(f"/api/projects/{script}/script")).json()
    assert [s["id"] for s in body["sources"]] == ["S1", "W1"]
    listed = (await client.get(f"/api/projects/{script}/sources")).json()
    assert [(s["id"], s["outlet"]) for s in listed] == [("W1", "news.example.org")]

    # Citing the new report through the normal edit clears the gap marker's issue.
    gap = line(narration=f"Traffic fell 40 percent. {scriptwriter.NEEDS_SOURCE}", citations=[])
    assert (await edit(client, script, gap, line())).status_code == 200
    fixed = (await edit(client, script, line(narration="Traffic fell 40 percent.", citations=["W1"]), gap)).json()
    assert fixed["content"]["acts"][0]["beats"][0]["issues"] == []


@pytest.mark.asyncio
async def test_extend_adds_lines_and_keeps_checks(client, script, monkeypatch):
    async def fake(system, prompt, schema, **kw):
        assert "A1.L2" in prompt and "target is" in prompt
        return {"additions": [{"act": 1, "after": 1, "beats": [{"kind": "fact", "narration": "Ships waited.", "citations": ["S1"]}]}]}, "m"
    monkeypatch.setattr(projects.gemini, "generate_json", fake)
    body = (await client.post(f"/api/projects/{script}/script/extend")).json()
    beats = body["content"]["acts"][0]["beats"]
    assert [b["narration"] for b in beats] == ["Traffic fell.", "Ships waited.", "Costs rose.", "Why it matters."]
    assert beats[0]["support"]["verdict"] == "supported" and "support" not in beats[1]
    assert body["stats"]["beats"] == 4

    async def nothing(system, prompt, schema, **kw):
        return {"additions": []}, "m"
    monkeypatch.setattr(projects.gemini, "generate_json", nothing)
    assert (await client.post(f"/api/projects/{script}/script/extend")).status_code == 422


@pytest.mark.asyncio
async def test_check_only_unchecked_keeps_old_verdicts(client, script, monkeypatch):
    assert (await edit(client, script, line(narration="Traffic fell. Costs rose."), line())).status_code == 200
    seen = []

    async def fake(system, prompt, schema, **kw):
        seen.append(prompt)
        return {"results": [{"statement_id": "L1.1", "verdict": "supported", "explanation": "",
                             "quotes": [{"source_id": "S1", "quote": "Traffic fell. Costs rose."}]}]}, "m"
    monkeypatch.setattr(verifier.gemini, "generate_json", fake)
    body = (await client.post(f"/api/projects/{script}/script/check?only_unchecked=true")).json()
    assert "L1.1" in seen[0] and "L1.2" not in seen[0]
    beats = body["content"]["acts"][0]["beats"]
    assert beats[0]["support"]["verdict"] == "supported" and beats[1]["support"]["verdict"] == "supported"
    res = await client.post(f"/api/projects/{script}/script/check?only_unchecked=true")
    assert res.status_code == 422 and "already" in res.json()["detail"]


@pytest.mark.asyncio
async def test_suggest_fix_returns_wording_or_reason(client, script, monkeypatch):
    async def fake(system, prompt, schema, **kw):
        assert "LINE: Traffic fell." in prompt and "[S1]" in prompt
        return {"narration": "Traffic fell, one report says.", "reason": "Attributed it."}, "m"
    monkeypatch.setattr(projects.gemini, "generate_json", fake)
    res = (await client.post(f"/api/projects/{script}/script/lines/0/0/suggest")).json()
    assert res == {"narration": "Traffic fell, one report says.", "reason": "Attributed it."}
    assert (await client.post(f"/api/projects/{script}/script/lines/0/2/suggest")).status_code == 422  # analysis line, no source
    assert (await client.post(f"/api/projects/{script}/script/lines/0/9/suggest")).status_code == 404

    async def unsupported(system, prompt, schema, **kw):
        return {"narration": None, "reason": "No source says this."}, "m"
    monkeypatch.setattr(projects.gemini, "generate_json", unsupported)
    assert (await client.post(f"/api/projects/{script}/script/lines/0/0/suggest")).json()["narration"] is None


@pytest.mark.asyncio
async def test_new_endpoints_need_sign_in(client, script):
    client.cookies.clear()
    for method, path in [("get", "sources"), ("post", "sources"), ("post", "sources/find"), ("post", "script/extend"), ("post", "script/lines/0/0/suggest")]:
        assert (await getattr(client, method)(f"/api/projects/{script}/{path}")).status_code == 401, path


@pytest.mark.asyncio
async def test_report_save_preserves_an_attachment_added_during_fetch(client, script, db_session, monkeypatch):
    from app.models.project import Project

    async def read(client, url):
        row = await db_session.get(Project, script, populate_existing=True)
        row.extra_sources = [{"url": "https://example.org/first", "title": "Concurrent report", "outlet": "example.org", "text": PAGE}]
        await db_session.commit()
        return PAGE

    monkeypatch.setattr(projects, "fetch_page_text", read)
    result = await client.post(f"/api/projects/{script}/sources", json={"url":"https://example.org/second"})
    assert result.status_code == 201, result.text
    stored = (await client.get(f"/api/projects/{script}/sources")).json()
    assert [r["url"] for r in stored] == ["https://example.org/first", "https://example.org/second"]
