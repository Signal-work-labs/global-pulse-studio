"""Editor-initiated Wikimedia Commons still-image search and licensed staging."""
from __future__ import annotations

import asyncio
import io
import re
from html.parser import HTMLParser
from urllib.parse import urlsplit

import httpx

from app.services.details import USER_AGENT

API = "https://commons.wikimedia.org/w/api.php"
MAX_BYTES = 12 * 1024 * 1024
MAX_PIXELS = 32_000_000
EXT = {"image/jpeg": ("JPEG", "jpg"), "image/png": ("PNG", "png"), "image/webp": ("WEBP", "webp")}
LICENSES = {"cc0": ("CC0", "https://creativecommons.org/publicdomain/zero/1.0/"),
            "pd": ("Public domain", "https://creativecommons.org/publicdomain/mark/1.0/")}
for version in ("2.0", "2.5", "3.0", "4.0"):
    LICENSES[f"cc-by-{version}"] = (f"CC BY {version}", f"https://creativecommons.org/licenses/by/{version}/")


class CandidateError(ValueError):
    pass


class PlainText(HTMLParser):
    def __init__(self):
        super().__init__()
        self.parts = []

    def handle_data(self, data):
        self.parts.append(data)


def _text(value):
    parser = PlainText()
    parser.feed(str(value or "")[:4096])
    parser.close()
    return " ".join(" ".join(parser.parts).split())


def _wiki_file(value):
    if not isinstance(value, str):
        return None
    url = urlsplit(value)
    if (url.scheme == "https" and url.netloc == "upload.wikimedia.org"
            and url.path.startswith("/wikipedia/commons/") and not url.fragment):
        # Commons sometimes appends attribution/tracking parameters. Do not forward them.
        return url._replace(query="").geturl()
    return None


def _candidate(page):
    pageid = page.get("pageid")
    title = page.get("title", "")
    info = (page.get("imageinfo") or [{}])[0]
    meta = info.get("extmetadata") or {}
    def field(key):
        return (meta.get(key) or {}).get("value") or ""

    license_row = LICENSES.get(field("License").lower())
    download_url = _wiki_file(info.get("url"))
    if not license_row or field("Restrictions") or not download_url:
        return None
    if type(pageid) is not int or pageid < 1 or not title.startswith("File:") or len(title) > 256:
        return None
    w, h, size = info.get("width"), info.get("height"), info.get("size")
    if (info.get("mime") not in EXT or any(type(v) is not int or v < 1 for v in (w, h, size))
            or w * h > MAX_PIXELS or size > MAX_BYTES or max(w, h) < 640):
        return None
    license_name, license_url = license_row
    # Do not reinterpret jurisdiction-specific CC licenses or nonstandard license URLs.
    reported = field("LicenseUrl").replace("http://", "https://", 1).rstrip("/")
    reported = re.sub(r"/deed(?:\.[a-zA-Z-]+)?$", "", reported)
    if field("License").lower() != "pd" and reported != license_url.rstrip("/"):
        return None
    author = _text(field("Attribution") or field("Artist") or field("Credit"))
    if not author and field("License").lower() != "pd":
        return None
    page_url = f"https://commons.wikimedia.org/?curid={pageid}"
    credit = " · ".join(filter(None, (author, license_name, page_url, license_url)))
    if len(credit) > 256:
        return None
    thumb = info.get("thumburl")
    return {"title": title, "description": _text(field("ImageDescription"))[:240],
            "page_url": page_url, "preview_url": _wiki_file(thumb),
            "license": license_name, "license_url": license_url, "credit": credit,
            "url": download_url, "mime": info["mime"]}


def _client():
    return httpx.AsyncClient(timeout=9, headers={"User-Agent": USER_AGENT}, follow_redirects=False)


async def _query(client, params):
    response = await client.get(API, params={
        "action": "query", "format": "json", "formatversion": 2, "prop": "imageinfo",
        "iiprop": "url|size|mime|extmetadata", "iiurlwidth": 320,
        "iiextmetadatafilter": "Attribution|Artist|Credit|License|LicenseUrl|Restrictions|ImageDescription",
        **params,
    })
    response.raise_for_status()
    data = response.json()
    if "error" in data:
        raise CandidateError("Wikimedia could not complete that search.")
    pages = sorted(data.get("query", {}).get("pages", []), key=lambda p: p.get("index", 0))
    return [result for page in pages if (result := _candidate(page))]


async def search(query):
    if not query.strip():
        return []
    async with _client() as client:
        rows = await _query(client, {"generator": "search", "gsrnamespace": 6, "gsrlimit": 24,
                                     "gsrsearch": query.strip()})
    return [{k: v for k, v in row.items() if k not in {"url", "mime"}} for row in rows[:8]]


def _verify(body, mime):
    from PIL import Image

    try:
        with Image.open(io.BytesIO(body), formats=[EXT[mime][0]]) as image:
            if (image.format != EXT[mime][0] or image.width * image.height > MAX_PIXELS
                    or getattr(image, "is_animated", False)):
                raise CandidateError("This file is not a supported still image.")
            image.verify()
    except (OSError, SyntaxError, Image.DecompressionBombError) as exc:
        raise CandidateError("This file could not be read as a still image.") from exc


async def fetch_still(title):
    async with _client() as client:
        rows = await _query(client, {"titles": title})
        if len(rows) != 1:
            raise CandidateError("This file no longer meets the image or license requirements.")
        row = rows[0]
        async with client.stream("GET", row["url"]) as response:
            response.raise_for_status()
            chunks = bytearray()
            async for chunk in response.aiter_bytes(65536):
                if len(chunks) + len(chunk) > MAX_BYTES:
                    raise CandidateError("This image is too large to stage.")
                chunks.extend(chunk)
        body = bytes(chunks)
        await asyncio.to_thread(_verify, body, row["mime"])
        return row, body, EXT[row["mime"]][1]
