# This Source Code Form is subject to the terms of the Mozilla Public
# License, v. 2.0. If a copy of the MPL was not distributed with this
# file, You can obtain one at https://mozilla.org/MPL/2.0/.

"""Admin uploads store only listed types, decided on the sniffed content, never on the uploaded name.

Pictures: ``PIM_ALLOWED_PICTURE_MIME_TYPES`` (sniffed MIME type). Product files:
``PIM_ALLOWED_FILE_EXTENSIONS`` (the extension the file would be stored with).
"""

import io

import pytest
from django.core.files.uploadedfile import SimpleUploadedFile
from PIL import Image

from django_pim.models import Files, Picture

PICTURE_URL = "/api/pim/admin/pictures/upload/"
FILE_URL = "/api/pim/admin/files/upload/"
SVG = b'<?xml version="1.0"?><svg xmlns="http://www.w3.org/2000/svg" width="1" height="1"><rect/></svg>'
HTML = b"<!DOCTYPE html><html><head><title>t</title></head><body><p>text</p></body></html>"
PDF = b"%PDF-1.4\n1 0 obj<<>>endobj\ntrailer<<>>\n%%EOF\n"


def _image(fmt: str) -> bytes:
    buffer = io.BytesIO()
    Image.new("RGB", (8, 8), color="teal").save(buffer, format=fmt)
    return buffer.getvalue()


def _upload(name: str, content: bytes, content_type: str = "image/jpeg") -> SimpleUploadedFile:
    return SimpleUploadedFile(name, content, content_type=content_type)


@pytest.mark.django_db
@pytest.mark.parametrize(("fmt", "extension"), [("JPEG", ".jpg"), ("PNG", ".png"), ("WEBP", ".webp")])
def test_picture_upload_accepts_listed_types(authenticated_client, fmt, extension):
    response = authenticated_client.post(
        PICTURE_URL, {"image": _upload(f"p{extension}", _image(fmt))}, format="multipart"
    )

    assert response.status_code == 201
    assert Picture.objects.get(pk=response.json()["pk"]).image.name.endswith(extension)


@pytest.mark.django_db
@pytest.mark.parametrize(("content", "mime_type"), [(SVG, "image/svg+xml"), (HTML, "text/html")])
def test_picture_upload_refuses_unlisted_type_named_jpg(authenticated_client, content, mime_type):
    response = authenticated_client.post(PICTURE_URL, {"image": _upload("photo.jpg", content)}, format="multipart")

    assert response.status_code == 400
    assert mime_type in str(response.json())
    assert "image/jpeg" in str(response.json())
    assert not Picture.objects.exists()


@pytest.mark.django_db
def test_product_picture_upload_and_link_refuses_unlisted_type(authenticated_client):
    from tests.factories import ChannelFactory, ProductFactory, RealProductFactory

    channel = ChannelFactory(idx="allowlist-channel")
    ProductFactory(shop=channel, real_product=RealProductFactory(sku="ALLOW-1"))

    response = authenticated_client.post(
        "/api/pim/admin/allowlist-channel/products/ALLOW-1/pictures/",
        {"image": _upload("photo.jpg", SVG)},
        format="multipart",
    )

    assert response.status_code == 400
    assert not Picture.objects.exists()


@pytest.mark.django_db
def test_picture_refusal_precedes_deduplication(authenticated_client, monkeypatch):
    monkeypatch.setattr("django_pim.settings.PIM_ALLOWED_PICTURE_MIME_TYPES", frozenset({"image/svg+xml"}))
    first = authenticated_client.post(PICTURE_URL, {"image": _upload("a.svg", SVG)}, format="multipart")
    monkeypatch.setattr("django_pim.settings.PIM_ALLOWED_PICTURE_MIME_TYPES", frozenset({"image/png"}))

    second = authenticated_client.post(PICTURE_URL, {"image": _upload("a.svg", SVG)}, format="multipart")

    assert first.status_code == 201
    assert second.status_code == 400


@pytest.mark.django_db
def test_overridden_picture_setting_admits_extra_type(authenticated_client, monkeypatch):
    monkeypatch.setattr(
        "django_pim.settings.PIM_ALLOWED_PICTURE_MIME_TYPES", frozenset({"image/jpeg", "image/svg+xml"})
    )

    response = authenticated_client.post(PICTURE_URL, {"image": _upload("logo.svg", SVG)}, format="multipart")

    assert response.status_code == 201
    assert Picture.objects.get(pk=response.json()["pk"]).image.name.endswith(".svg")


@pytest.mark.django_db
def test_file_upload_accepts_pdf(authenticated_client):
    response = authenticated_client.post(
        FILE_URL, {"file": _upload("manual.pdf", PDF, "application/pdf")}, format="multipart"
    )

    assert response.status_code == 201
    assert Files.objects.get(pk=response.json()["pk"]).file.name.endswith(".pdf")


@pytest.mark.django_db
@pytest.mark.parametrize(("content", "extension"), [(SVG, "svg"), (HTML, "html")])
def test_file_upload_refuses_unlisted_type_named_pdf(authenticated_client, content, extension):
    response = authenticated_client.post(
        FILE_URL, {"file": _upload("manual.pdf", content, "application/pdf")}, format="multipart"
    )

    assert response.status_code == 400
    assert f"'{extension}'" in str(response.json())
    assert "pdf" in str(response.json())
    assert not Files.objects.exists()


@pytest.mark.django_db
def test_overridden_file_setting_admits_extra_type(authenticated_client, monkeypatch):
    monkeypatch.setattr("django_pim.settings.PIM_ALLOWED_FILE_EXTENSIONS", frozenset({"pdf", "html"}))

    response = authenticated_client.post(
        FILE_URL, {"file": _upload("page.html", HTML, "text/html")}, format="multipart"
    )

    assert response.status_code == 201
    assert Files.objects.get(pk=response.json()["pk"]).file.name.endswith(".html")
