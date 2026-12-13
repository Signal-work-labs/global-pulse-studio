"""Conservative phrase and excerpt checks for manually tagged infrastructure claims."""
import re

STAGES = {
    "announced": r"announc(?:ed|es|ement)\b|unveiled\b",
    "approved": r"approv(?:ed|es|al)\b|sanction(?:ed|s)\b",
    "awarded": r"award(?:ed|s)\b|letter of award\b",
    "completed": r"complet(?:ed|es)\b|commissioned\b|opened to traffic\b",
}
UNCERTAIN = re.compile(r"\b(?:no|not|never|pending|proposed|would|could|might|may|will|if|target|expected|scheduled|planned|due to)\b", re.I)


def normalize(value):
    return " ".join(value.split()).casefold()


def stages_in(text):
    return {stage for stage, pattern in STAGES.items() if re.search(r"\b(?:" + pattern + ")", text, re.I)}


def issue(beat, sources):
    mark = beat.get("claim_stage")
    if not mark or beat.get("kind") != "fact":
        return None
    stage = mark["stage"]
    wording = stages_in(beat.get("narration") or "")
    if wording and wording != {stage}:
        return "Infrastructure stage: the narration and the selected stage differ. Split multiple milestones into separate lines."
    source_id = mark.get("source_id")
    source = sources.get(source_id)
    if not source or source_id not in (beat.get("citations") or []) or source.get("kind") != "article":
        return f"Infrastructure stage ({stage}): choose a cited report and paste the passage that shows this stage."
    if (source.get("watch") or {}).get("status") in {"changed", "gone"}:
        return f"Infrastructure stage ({stage}): the report changed or disappeared. Check the updated report or use another source."
    excerpt = normalize(mark.get("quote") or "")
    body = normalize(source.get("text") or "")
    if len(excerpt) < 16 or excerpt not in body:
        return f"Infrastructure stage ({stage}): paste the exact supporting passage from the report body."
    # Inspect surrounding sentence as well; selecting only “has been completed” must not
    # strip an adjacent qualifier (“is not expected to have been completed”).
    parts = re.split(r"(?<=[.!?।])\s+", body)
    if not any(excerpt in part and stages_in(excerpt) == {stage} and not UNCERTAIN.search(part)
               for part in parts):
        return f"Infrastructure stage ({stage}): the excerpt does not clearly state this stage. Use a sentence that states it directly."
    return None
