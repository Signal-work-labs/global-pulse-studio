"""Detail checks (quotes, Wikidata roles, IMF/World Bank figures) and the web archive, with outside services faked."""
import httpx
import pytest
from httpx import AsyncClient

from app.models.project import Claim, Script
from app.services import details

SOURCES = [{"id": "S1", "title": "Speech", "outlet": "Wire", "url": "https://w.example/1", "text": "He said “We will not bow to pressure” on Monday."}]


def test_quotes_found_word_for_word_ignoring_quote_style():
    rows = details.check_quotes('He said "we will not bow to pressure." Then "a new era" and "hi".', SOURCES)
    assert [(r["quote"], r["found_in"] and r["found_in"]["id"]) for r in rows] == [
        ("we will not bow to pressure.", "S1"), ("a new era", None),  # "hi" is too short to be a quote
    ]


def test_single_quotes_keep_apostrophes_inside():
    text = "Hegseth said, 'We haven't pulled anything from Ukraine' and Trump's aides' view was 'no comment at all'."
    assert details.quoted_passages(text) == ["We haven't pulled anything from Ukraine", "no comment at all"]


def test_people_and_percent_parsing():
    text = "Iranian President Masoud Pezeshkian met US Treasury Secretary Scott Bessent; inflation hit seventy-five percent."
    assert details.titled_people(text) == [("Iranian President", "Masoud Pezeshkian"), ("Treasury Secretary", "Scott Bessent")]
    assert details.text_percent(text) == 75.0
    assert details.text_percent("up 3.5% on the year") == 3.5
    assert details.text_percent("no figures") is None


def test_roles_current_and_title_match():
    claims = {"P39": [
        {"mainsnak": {"datavalue": {"value": {"id": "Q1"}}}, "qualifiers": {"P580": [{"datavalue": {"value": {"time": "+2024-07-28T00:00:00Z"}}}]}},
        {"mainsnak": {"datavalue": {"value": {"id": "Q2"}}}, "qualifiers": {"P582": [{"datavalue": {"value": {"time": "+2020-01-01T00:00:00Z"}}}]}},
        {"rank": "deprecated", "mainsnak": {"datavalue": {"value": {"id": "Q3"}}}},
    ]}
    roles = details.roles_from_claims(claims, "2026-12-10")
    assert [(r["id"], r["current"]) for r in roles] == [("Q1", True), ("Q2", False)]
    roles[0]["label"], roles[1]["label"] = "President of Iran", "Member of Parliament"
    assert details.title_matches("Iranian President", roles) is True
    assert details.title_matches("Foreign Minister", roles) is False
    assert details.title_matches("President", []) is None


def _fake_services(fail_wikidata=False):
    def handler(request: httpx.Request) -> httpx.Response:
        host, params = request.url.host, request.url.params
        if host == "www.wikidata.org":
            if fail_wikidata:
                return httpx.Response(403)
            if params["action"] == "wbsearchentities":
                return httpx.Response(200, json={"search": [{"id": "Q9"}, {"id": "Q10"}]})
            if params["props"] == "claims|labels":
                human = {"P31": [{"mainsnak": {"datavalue": {"value": {"id": "Q5"}}}}],
                         "P39": [{"mainsnak": {"datavalue": {"value": {"id": "Q1"}}}}]}
                return httpx.Response(200, json={"entities": {"Q9": {"id": "Q9", "claims": {"P31": []}}, "Q10": {"id": "Q10", "claims": human, "labels": {"en": {"value": "Masoud Pezeshkian"}}}}})
            return httpx.Response(200, json={"entities": {"Q1": {"labels": {"en": {"value": "President of Iran"}}}}})
        if host == "www.imf.org":
            return httpx.Response(200, json={"values": {"PCPIPCH": {"IRN": {"2024": 32.5, "2025": 50.6, "2026": 78.6, "2027": 40.0}}}})
        if request.url.path == "/v2/country":
            return httpx.Response(200, json=[{}, [{"id": "IRN", "name": "Iran, Islamic Rep.", "region": {"id": "MEA"}},
                                                  {"id": "WLD", "name": "World", "region": {"id": "NA"}}]])
        return httpx.Response(200, json=[{}, [{"date": "2025", "value": 42.17}, {"date": "2024", "value": 32.46}]])
    return handler


@pytest.fixture
def fake_web(monkeypatch):
    def use(handler):
        real = httpx.AsyncClient
        monkeypatch.setattr(details, "client", lambda: real(transport=httpx.MockTransport(handler)))
        monkeypatch.setattr(details, "_countries", {})
        monkeypatch.setattr(details, "_names", {})
    return use


@pytest.mark.asyncio
async def test_check_details_people_and_stats(fake_web, monkeypatch):
    from datetime import datetime, timezone
    class FixtureClock(datetime):
        @classmethod
        def now(cls, tz=None):
            return datetime(2026, 12, 10, tzinfo=timezone.utc)
    monkeypatch.setattr(details, "datetime", FixtureClock)
    fake_web(_fake_services())
    text = "Iranian President Masoud Pezeshkian said inflation in Iran reached seventy-five percent. Iran agreed."
    result = await details.check_details(text, SOURCES)
    person = result["people"][0]
    assert (person["label"], person["matches"], person["wikidata_url"]) == ("Masoud Pezeshkian", True, "https://www.wikidata.org/wiki/Q10")
    stat = result["stats"][0]
    assert (stat["indicator"], stat["country"], stat["text_figure"], stat["close"]) == ("Inflation", "Iran", 75.0, True)
    # Years after this one are left out; this year's IMF figure is marked as an estimate.
    years = [(v["source"], v["year"], v["estimate"]) for v in stat["values"]]
    assert ("IMF", 2027, False) not in years and ("IMF", 2027, True) not in years
    assert ("IMF", 2026, True) in years
    assert result["errors"] == []


@pytest.mark.asyncio
async def test_check_details_reports_outside_failures_without_raising(fake_web):
    fake_web(_fake_services(fail_wikidata=True))
    result = await details.check_details("President Masoud Pezeshkian spoke.", SOURCES)
    assert result["people"] == [] and result["errors"] == ["Wikidata could not be reached for Masoud Pezeshkian."]


@pytest.mark.asyncio
async def test_archive_saves_with_keys_else_uses_latest_copy(fake_web, monkeypatch):
    calls = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append((request.method, request.url.path))
        if request.url.path == "/save":
            assert request.headers["Authorization"] == "LOW a:b"
            return httpx.Response(200, json={"job_id": "j1"})
        if request.url.path == "/save/status/j1":
            return httpx.Response(200, json={"status": "success", "timestamp": "20261210", "original_url": "https://x.example/a"})
        return httpx.Response(200, json=[["timestamp", "original"], ["20250101", "https://x.example/a"]])

    fake_web(handler)
    monkeypatch.setattr(details.asyncio, "sleep", lambda _: _noop())
    assert await details.archive_page("https://x.example/a", "a:b") == {"archive_url": "https://web.archive.org/web/20261210/https://x.example/a", "saved": True}
    assert await details.archive_page("https://x.example/a") == {"archive_url": "https://web.archive.org/web/20250101/https://x.example/a", "saved": False}
    assert ("POST", "/save") in calls


async def _noop():
    return None


@pytest.mark.asyncio
async def test_line_details_checks_quotes_against_cited_sources(client: AsyncClient, db_session):
    pid = (await client.post("/api/projects", json={"title": "Quotes"})).json()["id"]
    db_session.add(Script(id="scr_q", project_id=pid, model="test", stats={}, sources=SOURCES + [{"id": "S2", "title": "Other", "text": "a new era"}], content={
        "acts": [{"beats": [{"kind": "fact", "narration": 'He said "we will not bow to pressure" and "a new era".', "citations": ["S1"]}]}],
    }))
    await db_session.commit()
    res = await client.post(f"/api/projects/{pid}/script/lines/0/0/details")
    assert res.status_code == 200
    # "a new era" is in S2, but the line doesn't cite S2.
    assert [q["found_in"] and q["found_in"]["id"] for q in res.json()["quotes"]] == ["S1", None]
    assert (await client.post(f"/api/projects/{pid}/script/lines/0/5/details")).status_code == 404


@pytest.mark.asyncio
async def test_archive_records_copy_on_facts_and_sources(client: AsyncClient, db_session, monkeypatch):
    pid = (await client.post("/api/projects", json={"title": "Archive"})).json()["id"]
    link = "https://w.example/1"
    db_session.add(Claim(id="c1", project_id=pid, text="t", evidence=[{"url": link, "label": "x"}, {"url": "https://other.example", "label": "y"}]))
    db_session.add(Script(id="scr_a", project_id=pid, model="test", stats={}, sources=SOURCES, content={"acts": []}))
    await db_session.commit()

    async def fake_archive(url, keys=""):
        return {"archive_url": f"https://web.archive.org/web/1/{url}", "saved": False}

    monkeypatch.setattr(details, "archive_page", fake_archive)
    res = await client.post(f"/api/projects/{pid}/archive", json={"url": link})
    assert res.status_code == 200 and res.json()["archive_url"].endswith(link)
    claim = (await client.get(f"/api/projects/{pid}/claims")).json()[0]
    assert [e.get("archive_url") for e in claim["evidence"]][0].endswith(link)
    assert claim["evidence"][1].get("archive_url") in (None, "https://web.archive.org/web/*/https://other.example/")
    script = (await client.get(f"/api/projects/{pid}/script")).json()
    assert script["sources"][0]["archive_url"].endswith(link)

    async def nothing(url, keys=""):
        return {"archive_url": None, "saved": False}

    monkeypatch.setattr(details, "archive_page", nothing)
    assert (await client.post(f"/api/projects/{pid}/archive", json={"url": link})).status_code == 422
    assert (await client.post(f"/api/projects/{pid}/archive", json={"url": "javascript:alert(1)"})).status_code == 422


@pytest.mark.asyncio
async def test_script_check_adds_detail_warnings_and_weakens_misquotes(client: AsyncClient, db_session, monkeypatch):
    from app.services import verifier
    pid = (await client.post("/api/projects", json={"title": "Check"})).json()["id"]
    db_session.add(Script(id="scr_c", project_id=pid, model="test", stats={}, sources=SOURCES, content={"acts": [{"beats": [
        {"kind": "fact", "narration": 'He said "we will not bow to pressure".', "citations": ["S1"]},
        {"kind": "fact", "narration": 'He said "we will never negotiate again".', "citations": ["S1"]},
    ]}]}))
    await db_session.commit()

    async def fake_generate(system, prompt, schema, **kw):
        quote = {"source_id": "S1", "quote": "We will not bow to pressure"}
        return {"results": [{"statement_id": f"L1.{i}", "verdict": "supported", "explanation": "ok", "quotes": [quote]} for i in (1, 2)]}, "m"

    monkeypatch.setattr(verifier.gemini, "generate_json", fake_generate)
    beats = (await client.post(f"/api/projects/{pid}/script/check")).json()["content"]["acts"][0]["beats"]
    assert beats[0]["support"]["verdict"] == "supported" and "detail_warnings" not in beats[0]["support"]
    assert beats[1]["support"]["verdict"] == "partly_supported"
    assert beats[1]["support"]["detail_warnings"] == ["Quote not found word for word in the cited sources: “we will never negotiate again”"]


def test_warnings_for_title_and_figure_mismatches():
    result = {"quotes": [], "people": [
        {"name": "A B", "title": "Foreign Minister", "matches": False, "roles": [{"label": "President of X", "current": True}]},
        {"name": "C D", "title": "President", "matches": None, "roles": []},
    ], "stats": [{"indicator": "Inflation", "country": "Iran", "unit": "%", "text_figure": 10.0, "close": False,
                  "values": [{"source": "IMF", "year": 2026, "value": 78.6, "estimate": True}]}]}
    assert details.warnings(result) == [
        "Wikidata lists no current “Minister” role for A B (current: President of X).",
        "Inflation in Iran: the line says 10%; official figures are 78.6% (IMF 2026 est.).",
    ]
