"""Only the supported still-image decoders may parse user-supplied files."""
import io

import pytest
from fastapi import HTTPException
from PIL import Image, TiffImagePlugin

from app.routers.projects import _checked_image
from app.services import commons_images, recording_kit, render


def image_bytes(fmt):
    stream = io.BytesIO()
    Image.new("RGB", (16, 16), "navy").save(stream, format=fmt)
    return stream.getvalue()


@pytest.mark.parametrize(("fmt", "mime"), [
    ("JPEG", "image/jpeg"), ("PNG", "image/png"), ("WEBP", "image/webp"),
])
def test_supported_decoders_accept_normal_images(fmt, mime, tmp_path):
    body = image_bytes(fmt)
    assert _checked_image(body, mime) == (16, 16)
    commons_images._verify(body, mime)
    path = tmp_path / "asset"
    path.write_bytes(body)
    assert render._cover(path) is not None
    assert recording_kit._staged_visual({"media_asset": {"file_path": str(path)}}, (16, 16)) is not None


def test_spoofed_tiff_never_reaches_tiff_decoder(monkeypatch, tmp_path):
    body = image_bytes("TIFF")
    path = tmp_path / "pretend.png"
    path.write_bytes(body)

    def unexpected(*args, **kwargs):
        pytest.fail("Unexpected TIFF decoder dispatch")

    monkeypatch.setattr(TiffImagePlugin.TiffImageFile, "_open", unexpected)
    with pytest.raises(HTTPException) as exc:
        _checked_image(body, "image/png")
    assert exc.value.status_code == 422
    with pytest.raises(commons_images.CandidateError):
        commons_images._verify(body, "image/png")
    assert render._cover(path) is None
    assert recording_kit._staged_visual({"media_asset": {"file_path": str(path)}}, (16, 16)) is None
