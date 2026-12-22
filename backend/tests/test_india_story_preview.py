"""Publisher-specific editorial preview gates; never contact any real source in tests."""
from datetime import date
import importlib.util
from pathlib import Path

import pytest

spec = importlib.util.spec_from_file_location("india_story_preview", Path(__file__).resolve().parents[2] / "scripts" / "india_story_preview.py")
preview = importlib.util.module_from_spec(spec)
spec.loader.exec_module(preview)


def test_sebi_document_and_public_interest_signal_required():
    valid = ('<item><title>Cautionary Notice about unregulated platforms</title><pubDate>21 Dec, 2026 +0530</pubDate>'
             '<link>https://www.sebi.gov.in/media-and-notifications/press-releases/dec-2026/cautionary-notice_106391.html</link></item>')
    unsafe = valid.replace("www.sebi.gov.in/", "www.sebi.gov.in.example.test/")
    enforcement = valid.replace("media-and-notifications/press-releases", "enforcement/orders")
    routine = valid.replace("Cautionary Notice about unregulated platforms", "New office inauguration")
    output = preview.sebi_leads(("<rss><channel>" + valid + unsafe + enforcement + routine + "</channel></rss>").encode())
    assert len(output) == 1 and output[0]["publisher_date"] == "2026-12-21"
    assert output[0]["status"] == "research lead; not verified"
    with pytest.raises(ValueError):
        preview.sebi_leads(b'<!DOCTYPE rss [<!ENTITY boom "noise">]><rss/>')


def test_isro_dates_and_domain_and_shortlist_bounds():
    good = "<tr><td>December 04, 2026</td><td><a href='Update_on_GSLV_F18_NVS_03.html'>Update on NVS-03 Mission</a></td></tr>"
    other = good.replace("Update_on_GSLV_F18_NVS_03.html", "https://example.test/ISRO_EN/launch.html")
    stale = good.replace("December 04", "October 04").replace("GSLV_F18", "old")
    routine = good.replace("Update on NVS-03 Mission", "Meeting opens")
    leads = preview.isro_leads(("<table>" + good + other + stale + routine + "</table>").encode())
    assert len(leads) == 2
    assert preview.shortlist(leads + leads, date(2026,12,22)) == [leads[0]]
    assert preview.shortlist(leads, date(2026,11,22)) == []
    assert leads[0]["url"].startswith("https://www.isro.gov.in/ISRO_EN/")


def test_prs_is_monthly_context_and_unknown_fetch_is_disallowed():
    result = preview.prs_context(b"<a href='/policy/monthly-policy-review/november-2026'>November 2026</a>")
    assert result["period"] == "november-2026" and "not a dated news item" in result["status"]
    assert preview.prs_context(b"<a href='https://elsewhere.example/policy/monthly-policy-review/november-2026'>x</a>") is None
    with pytest.raises(KeyError):
        preview.fetch("https://localhost/")
