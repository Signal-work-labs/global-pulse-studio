"""Correction watch: re-read the reports a script cites and flag ones that changed or disappeared since it was written.

Each script source keeps the text the script was written from. A report counts as changed when a sentence of that
text is no longer on the page, or a correction note has appeared. Only full-text sources are compared (a feed
summary never matches the page word for word); any source can still be found gone (HTTP 404 or 410).
"""
import asyncio
import logging
import re
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

import httpx

from app.services.fulltext import fetch_page_text, web_client
from app.services.verifier import _normalize

logger = logging.getLogger(__name__)

MIN_WORDS = 8  # shorter sentences are often captions, bylines or datelines that move around
CORRECTION_RE = re.compile(
    r"\b(correction|corrected|an earlier version of this|this (?:article|story) has been updated|retract\w*|editor'?s note|clarification)\b",
    re.IGNORECASE,
)


def sentences(text: str) -> List[str]:
    parts = re.split(r"(?<=[.!?])\s+|\n+", text or "")
    return [p.strip() for p in parts if len(p.split()) >= MIN_WORDS]


def _latin(text: str) -> bool:
    """Mostly Latin letters? Used to tell an English article from, say, a Hindi banner on it."""
    letters = [c for c in text if c.isalpha()]
    return sum(c.isascii() for c in letters) * 2 >= len(letters)


def compare(old_text: str, new_text: str) -> Dict[str, Any]:
    """{status, removed, correction}: sentences of the old text missing from the new one, and a new correction note."""
    new_norm, old_norm = _normalize(new_text), _normalize(old_text)
    article_latin = _latin(old_text)
    # The stored text is cut at a length limit, so its last sentence may be partial: don't count it. Sentences in
    # another script than the article (translation notices, language menus) are page furniture, not reporting.
    removed = [s for s in sentences(old_text)[:-1] if _latin(s) == article_latin and _normalize(s) not in new_norm]
    correction = next((s for s in sentences(new_text) if CORRECTION_RE.search(s) and _normalize(s) not in old_norm), None)
    return {"status": "changed" if removed or correction else "unchanged", "removed": removed[:3], "correction": correction}


def watched(source: Dict[str, Any]) -> bool:
    return source.get("kind") == "article" and str(source.get("url") or "").startswith(("http://", "https://"))


async def check_source(client: httpx.AsyncClient, source: Dict[str, Any], now: str) -> Dict[str, Any]:
    """The watch result for one source. Unreachable pages (timeouts, paywalls) are not counted as changes."""
    try:
        text = await fetch_page_text(client, source["url"])
    except httpx.HTTPStatusError as exc:
        gone = exc.response.status_code in (404, 410)
        return {"checked_at": now, "status": "gone" if gone else "unreachable", "removed": [], "correction": None}
    except Exception:  # network errors, non-HTML, nothing readable
        return {"checked_at": now, "status": "unreachable", "removed": [], "correction": None}
    if not source.get("full_text"):
        return {"checked_at": now, "status": "unchanged", "removed": [], "correction": None}
    return {"checked_at": now, **compare(source.get("text") or "", text)}


async def watch_sources(sources: List[Dict[str, Any]]) -> Dict[str, Dict[str, Any]]:
    """Watch results keyed by source id, for every watchable source."""
    now = datetime.now(timezone.utc).isoformat(timespec="seconds")
    limit = asyncio.Semaphore(4)
    targets = [s for s in sources if watched(s)]
    async with web_client() as client:
        async def one(s: Dict[str, Any]):
            async with limit:
                return s["id"], await check_source(client, s, now)
        return dict(await asyncio.gather(*(one(s) for s in targets)))


def apply(sources: List[Dict[str, Any]], results: Dict[str, Dict[str, Any]], urls: Dict[str, str]) -> List[Dict[str, Any]]:
    """Sources with their watch results; a result is dropped if the source's link changed while the watch ran."""
    updated = []
    for source in sources:
        result = results.get(source["id"])
        previous = source.get("watch") or {}
        if result and source.get("url") == urls.get(source["id"]):
            # An outage cannot erase a previously observed correction or removal.
            if result["status"] != "unreachable" or previous.get("status") not in ("changed", "gone"):
                source = {**source, "watch": result}
        updated.append(source)
    return updated


def changed_count(sources: Optional[List[Dict[str, Any]]]) -> int:
    return sum(1 for s in sources or [] if (s.get("watch") or {}).get("status") in ("changed", "gone"))
