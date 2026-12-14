import io

import pytest
from PIL import Image

from app.services import commons_images
from test_recording_kit import _project


def _page():
    fields = {
        "Artist": "<a href='...'>NASA</a>", "License": "cc-by-4.0",
        "LicenseUrl": "https://creativecommons.org/licenses/by/4.0/deed.en",
        "ImageDescription": "<p>Public fixture</p>",
    }
    return {"title": "File:Public fixture.jpg", "pageid": 42, "imageinfo": [{
        "url": "https://upload.wikimedia.org/wikipedia/commons/f/ff/Public_fixture.jpg",
        "mime": "image/jpeg", "width": 960, "height": 720, "size": 20000,
        "extmetadata": {name: {"value": value} for name, value in fields.items()},
    }]}


def test_metadata_preserves_credit_and_license_links():
    page = _page()
    page["imageinfo"][0]["url"] += "?utm_source=commons.wikimedia.org"
    row = commons_images._candidate(page)
    assert row and "?" not in row["url"]
    assert row["description"] == "Public fixture"
    assert row["credit"] == ("NASA · CC BY 4.0 · https://commons.wikimedia.org/?curid=42"
                             " · https://creativecommons.org/licenses/by/4.0/")


@pytest.mark.parametrize("key,value", [
    ("License", "cc-by-sa-4.0"), ("License", "cc-by-nc-4.0"), ("Restrictions", "personality"),
    ("Artist", ""), ("LicenseUrl", "https://example.net"),
])
def test_excludes_unsupported_or_missing_reuse_metadata(key, value):
    page = _page()
    page["imageinfo"][0]["extmetadata"][key] = {"value": value}
    assert commons_images._candidate(page) is None


@pytest.mark.parametrize("url", ["http://upload.wikimedia.org/wikipedia/commons/a.jpg",
                                 "https://upload.wikimedia.org.example/wikipedia/commons/a.jpg",
                                 "https://upload.wikimedia.org@127.0.0.1/wikipedia/commons/a.jpg",
                                 "https://upload.wikimedia.org/elsewhere/a.jpg"])
def test_only_known_commons_media_host_and_path(url):
    page = _page()
    page["imageinfo"][0]["url"] = url
    assert commons_images._candidate(page) is None


@pytest.mark.asyncio
async def test_editor_can_stage_verified_image_and_keeps_full_credit(client, db_session, tmp_path, monkeypatch):
    route = (await _project(client, db_session, tmp_path)).replace("/production-package/recording-kit", "/assets/commons")
    row = commons_images._candidate(_page())
    output = io.BytesIO()
    Image.new("RGB", (960, 720)).save(output, format="JPEG")
    body = output.getvalue()
    commons_images._verify(body, "image/jpeg")
    with pytest.raises(commons_images.CandidateError):
        commons_images._verify(body, "image/png")

    async def search(terms):
        assert terms == "public archive"
        return [dict(row, url=None)]

    async def fetch(title):
        assert title == row["title"]
        return row, body, "jpg"

    monkeypatch.setattr(commons_images, "search", search)
    monkeypatch.setattr(commons_images, "fetch_still", fetch)
    result = await client.get(route, params={"q": "public archive"})
    assert result.status_code == 200
    assert result.json()[0]["page_url"] == row["page_url"]
    assert (await client.post(route, json={"title": row["title"], "shot_number": 99})).status_code == 404
    assert (await client.post(route, json={"title": "https://example.com/a.jpg", "shot_number": 1})).status_code == 422
    result = await client.post(route, json={"title": row["title"], "shot_number": 1})
    assert result.status_code == 200, result.text
    assert result.json()["source_credit"] == row["credit"]
    assert result.json()["caption"] == "Public fixture.jpg"
