"""Read-only editorial shortlist from selected public India sources.

Run with the backend dependencies installed and curl on PATH. No login,
publication, fetching user-provided URLs, or n8n/Studio mutations.
"""
from __future__ import annotations
import argparse
from datetime import date, datetime, timedelta, timezone
import json
import re
import subprocess
from urllib.parse import urljoin, urlsplit
import xml.etree.ElementTree as ET

from bs4 import BeautifulSoup

SEBI = "https://www.sebi.gov.in/sebirss.xml"
ISRO = "https://www.isro.gov.in/ISRO_EN/Archives.html"
PRS = "https://prsindia.org/policy/monthly-policy-review"
SOURCES = {SEBI: 64 * 1024, ISRO: 2 * 1024 * 1024, PRS: 128 * 1024}
ISSUER = "Primary publisher, not independent corroboration. Research lead, not verified."
SEBI_LINK = re.compile(r"/(?:media-and-notifications/press-releases|legal/circulars)/[a-z]{3}-20\d{2}/[a-z0-9-]+_\d+\.html")
ISRO_LINK = re.compile(r"/ISRO_EN/[A-Za-z0-9_-]+\.html")
PRS_LINK = re.compile(r"/policy/monthly-policy-review/(?:january|february|march|april|may|june|july|august|september|october|november|december)-20\d{2}")


def fetch(url: str) -> bytes:
    limit = SOURCES[url]  # exact allowlist; no redirect following, content-type guess, or arbitrary followup fetch
    r = subprocess.run(["curl", "--fail", "--silent", "--show-error", "--proto", "=https", "--connect-timeout", "4",
                        "--max-time", "10", "--max-filesize", str(limit), url], capture_output=True, timeout=12, check=True)
    if not r.stdout or len(r.stdout) > limit:
        raise ValueError("Source empty or outside size limit")
    return r.stdout


def link(base, value, host, pattern):
    joined = urlsplit(urljoin(base, value))
    if joined.scheme == "https" and joined.netloc == host and not joined.query and pattern.fullmatch(joined.path):
        return f"https://{joined.netloc}{joined.path}"
    return None


def short(value):
    return " ".join(value.split())[:300]


def date_of(value, formats):
    for form in formats:
        try:
            return datetime.strptime(value.strip(), form).date()
        except ValueError:
            pass
    return None


def lead(title, url, day, source, topic, reason, next_check):
    return dict(headline=short(title), url=url, publisher_date=day.isoformat(), source=source, topic=topic,
                why_cover=reason, verify_next=next_check, status="research lead; not verified")


def sebi_leads(raw):
    if re.search(rb"<!DOCTYPE|<!ENTITY", raw, re.I):
        raise ValueError("Unexpected XML declarations")
    root = ET.fromstring(raw)
    out = []
    for node in root.findall("./channel/item")[:40]:
        title, raw_url, raw_date = [(node.findtext(k) or "").strip() for k in ("title","link","pubDate")]
        url = link(SEBI, raw_url, "www.sebi.gov.in", SEBI_LINK)
        day = date_of(raw_date, ("%d %b, %Y %z",))
        if not url or not day or not title:
            continue
        if re.search(r"cautionary notice|investor protection|unregulated platforms",title,re.I):
            out.append(lead(title,url,day,"SEBI","Investing & consumer protection",
                            "An investor-facing warning gives viewers a practical decision to explain.",
                            "Read the full notice and verify exactly which products and registrations it covers."))
        elif re.search(r"advertisement code|investor disclosure|mutual fund|investor grievance",title,re.I):
            out.append(lead(title,url,day,"SEBI","Market policy",
                            "A named rule may change what users see or can do; compare before and after.",
                            "Read the circular and confirm effective date, scope and whether it is final."))
    return out


def isro_leads(raw):
    out = []
    for row in BeautifulSoup(raw, "html.parser").find_all("tr", limit=75):
        cells = row.find_all("td", recursive=False)
        if len(cells) != 2 or not (a := cells[1].find("a", href=True)):
            continue
        title = short(a.get_text(" ", strip=True))
        day = date_of(cells[0].get_text(" ", strip=True), ("%B %d, %Y", "%b %d,%Y", "%b %d, %Y"))
        url = link(ISRO, a["href"], "www.isro.gov.in", ISRO_LINK)
        if not url or not day:
            continue
        if re.search(r"NVS-03|NavIC|SAR data|Aditya-L1|Gaganyaan", title, re.I) and re.search(
            r"update|test|data|restor|reveal|operat|deploy|placed", title, re.I
        ):
            out.append(lead(title,url,day,"ISRO","Space & public infrastructure",
                            "A documented mission or data milestone can anchor a visual explainer.",
                            "Check the mission page, separate launch/test/operational milestones and clear visual rights."))
    return out


def prs_context(raw):
    soup = BeautifulSoup(raw, "html.parser")
    for a in soup.find_all("a", href=True):
        url = link(PRS, a["href"], "prsindia.org", PRS_LINK)
        if url:
            return {"source":"PRS Legislative Research","url":url,"period":url.rsplit("/",1)[1],
                    "status":"monthly research context; not a dated news item or official parliamentary record",
                    "verify_next":"Follow references to the relevant Bill, Gazette notice or Parliament record."}
    return None


def shortlist(rows, today):
    selected, seen, per_source = [], set(), {}
    for row in sorted(rows, key=lambda r: (r["publisher_date"], r["headline"]), reverse=True):
        if not today - timedelta(days=35) <= date.fromisoformat(row["publisher_date"]) <= today:
            continue
        if row["url"] in seen or per_source.get(row["source"], 0) >= 2 or len(selected) >= 4:
            continue
        per_source[row["source"]] = per_source.get(row["source"], 0) + 1
        selected.append(row)
        seen.add(row["url"])
    return selected


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--inbox", action="store_true", help="Print the public inbox JSON body only; never send it.")
    args = cli.parse_args()
    sources, rows, context = {}, [], None
    for url, parser in [(SEBI,sebi_leads),(ISRO,isro_leads),(PRS,prs_context)]:
        try:
            parsed = parser(fetch(url))
            sources[url] = {"status":"parsed", "candidates":len(parsed) if isinstance(parsed,list) else int(bool(parsed))}
            if isinstance(parsed,list):
                rows.extend(parsed)
            else:
                context = parsed
        except (subprocess.SubprocessError, ValueError, ET.ParseError) as exc:
            sources[url] = {"status":"unavailable","error":type(exc).__name__}
    today = datetime.now(timezone(timedelta(hours=5, minutes=30))).date()
    picks = shortlist(rows,today)
    if args.inbox:
        leads = []
        for row in picks:
            source = "isro-update" if row["source"] == "ISRO" else (
                "sebi-circular" if "/legal/circulars/" in row["url"] else "sebi-press-release")
            leads.append({"title":row["headline"],"url":row["url"],"source":source,
                          "publisher_date":row["publisher_date"]})
        print(json.dumps({"leads": leads}, ensure_ascii=False))
        return
    print(json.dumps({"checked_on_ist":today.isoformat(),"scope":ISSUER,"sources":sources,
                      "story_leads":picks,"policy_context":context},ensure_ascii=False,indent=2))

if __name__ == "__main__":
    main()
