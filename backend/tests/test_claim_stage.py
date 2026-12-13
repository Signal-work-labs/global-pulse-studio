"""Stage evidence must support the actual milestone, not just name the project."""
import pytest

from app.models.project import Script
from app.services import claim_stage

APPROVAL = "has approved the Sagarmala 2.0 Scheme with a total budgetary outlay of Rs.8,872.85 crore"
SOURCES = {"W1": {"id": "W1", "kind": "article", "title": "Cabinet decision", "text": f"The Union Cabinet {APPROVAL} over ten years.",
                  "url": "https://www.pib.gov.in/PressReleasePage.aspx?PRID=2347430&lang=1&reg=3"}}


def _line(stage="approved", narration="The Cabinet approved the Sagarmala 2.0 outlay.", quote=APPROVAL):
    return {"kind": "fact", "narration": narration, "citations": ["W1"],
            "claim_stage": {"stage": stage, "source_id": "W1", "quote": quote}}


def test_exact_approval_is_not_completion():
    assert claim_stage.issue(_line(), SOURCES) is None
    assert "does not clearly state" in claim_stage.issue(_line("completed", "Sagarmala 2.0 was completed."), SOURCES)
    assert "differ" in claim_stage.issue(_line(narration="Sagarmala 2.0 was completed."), SOURCES)
    assert "exact" in claim_stage.issue(_line(quote="The Cabinet approved and spent the funds."), SOURCES)
    assert "choose a cited report" in claim_stage.issue({**_line(), "citations": []}, SOURCES)
    assert "changed or disappeared" in claim_stage.issue(_line(), {"W1": {**SOURCES["W1"], "watch": {"status": "changed"}}})


@pytest.mark.parametrize("sentence", [
    "The bridge has not been completed.",
    "The bridge will be completed next year.",
    "The bridge could have been completed if funding had arrived.",
    "If completed, the bridge would reduce commuting time.",
])
def test_future_or_negated_completion_is_not_evidence(sentence):
    beat = _line("completed", "The bridge was completed.", sentence)
    assert "does not clearly state" in claim_stage.issue(beat, {"W1": {**SOURCES["W1"], "text": sentence}})


def test_pasting_partial_quote_does_not_drop_qualifier():
    beat = _line("completed", "The bridge was completed.", "have been completed after the inspection")
    source = {"W1": {**SOURCES["W1"], "text": "The bridge may have been completed after the inspection."}}
    assert claim_stage.issue(beat, source)


@pytest.mark.asyncio
async def test_save_stage_warns_and_blocks_export_until_evidence_matches(client, db_session):
    pid = (await client.post("/api/projects", json={"title": "Sagarmala 2.0"})).json()["id"]
    starting = {"kind": "fact", "narration": "Sagarmala 2.0 was completed.", "citations": ["W1"]}
    db_session.add(Script(id="stage-test", project_id=pid, content={"title": "Sagarmala", "acts": [{"beats": [starting]}]},
                          sources=list(SOURCES.values()), model="fixture", stats={}))
    await db_session.commit()
    route = f"/api/projects/{pid}"
    path = route + "/script/lines/0/0"
    result = await client.patch(path, json={**_line("completed", starting["narration"]), "expected": starting})
    assert result.status_code == 200, result.text
    saved = result.json()["content"]["acts"][0]["beats"][0]
    assert "does not clearly state" in saved["issues"][0]
    package = (await client.get(route + "/production-package")).json()
    assert package["shots"][0]["included_in_timeline"] is False
    export = await client.post(route + "/production-package/recording-kit")
    assert export.status_code == 422
    assert "1" in export.json()["detail"]
    assert (await client.patch(path, json={**_line(), "expected": {**starting, "claim_stage": None}})).status_code == 409
    fixed = await client.patch(path, json={**_line(), "expected": saved})
    assert fixed.status_code == 200, fixed.text
    assert fixed.json()["content"]["acts"][0]["beats"][0]["issues"] == []
    package = (await client.get(route + "/production-package")).json()
    assert package["shots"][0]["included_in_timeline"] is True
    # Older editors may omit the new field; an edit must invalidate the old passage, not remove the stage guard.
    current = fixed.json()["content"]["acts"][0]["beats"][0]
    changed = {**starting, "narration": "The Cabinet approved another Sagarmala outlay.", "expected": current}
    fresh = await client.patch(path, json=changed)
    assert fresh.status_code == 200
    saved = fresh.json()["content"]["acts"][0]["beats"][0]
    assert saved["claim_stage"] == {"stage": "approved", "source_id": "", "quote": ""}
    assert saved["issues"]
