"""② 원본 미리보기: PDF는 OCR 응답에 첫 페이지 이미지를 함께 보낸다(브라우저 PDF 뷰어가 막혀도 보이도록)."""

from __future__ import annotations

import base64
import io
from pathlib import Path

from fastapi.testclient import TestClient
from PIL import Image

import render_api
from services.ocr._common import pdf_preview_data_url

EXAMPLE_PDF = Path("data/forms/하나은행_외화송금신청서_3-09-0131_예시2.pdf")
PREFIX = "data:image/jpeg;base64,"


def _decode(data_url: str) -> Image.Image:
    assert data_url.startswith(PREFIX)
    return Image.open(io.BytesIO(base64.b64decode(data_url[len(PREFIX):])))


def test_pdf_first_page_becomes_jpeg_preview():
    image = _decode(pdf_preview_data_url(EXAMPLE_PDF))

    assert image.format == "JPEG"
    assert max(image.size) == 1400


def test_broken_pdf_gives_no_preview_instead_of_error(tmp_path):
    broken = tmp_path / "broken.pdf"
    broken.write_bytes(b"%PDF-1.4 not really a pdf")

    assert pdf_preview_data_url(broken) is None


def test_ocr_api_returns_preview_only_for_pdf():
    client = TestClient(render_api.app)

    with EXAMPLE_PDF.open("rb") as pdf:
        response = client.post("/api/ocr", files={"file": (EXAMPLE_PDF.name, pdf, "application/pdf")})
    assert response.status_code == 200, response.text
    body = response.json()
    assert _decode(body["preview_image"]).format == "JPEG"
    assert body["customer_profile"] and body["transaction_request"]

    png = io.BytesIO()
    Image.new("RGB", (40, 40), "white").save(png, format="PNG")
    response = client.post("/api/ocr", files={"file": ("예시2.png", png.getvalue(), "image/png")})
    assert response.status_code == 200, response.text
    assert response.json()["preview_image"] is None
