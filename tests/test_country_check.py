"""수취 국가: 전체 국가 목록, 필수 입력, ⑤ 국가 단위 제재·수취은행 국가 불일치 경고."""

from __future__ import annotations

from fastapi.testclient import TestClient

import render_api
from services.swift.country_check import country_warnings, sanctioned_countries
from utils.countries import countries, country_label, is_known_country
from tests.test_cumulative import REGISTERED_ID, isolated_db  # noqa: F401  (pytest fixture)


def test_country_list_has_every_iso_country_with_major_ones_first():
    rows = countries()
    assert len(rows) == 249
    assert len({row["code"] for row in rows}) == 249
    major = [row for row in rows if row["major"]]
    assert rows[: len(major)] == major and rows[0]["code"] == "US"
    assert is_known_country("kp") and is_known_country("AE") and not is_known_country("ZZ")
    assert country_label("HK") == "홍콩 (HK)"
    assert country_label("ZZ") == "ZZ" and country_label(None) == "-"


def test_no_warning_when_country_matches_and_is_not_sanctioned():
    assert country_warnings("US", "US") == []
    assert country_warnings(None, "US") == []


def test_mismatch_and_sanctioned_countries_are_warned():
    assert set(sanctioned_countries()) >= {"KP", "IR"}

    mismatch = country_warnings("US", "DE")
    assert mismatch == [
        "수취 국가와 수취은행 국가가 다릅니다 — 수취 국가 미국(US), 수취은행 국가 독일(DE). 수취인 정보와 수취은행을 확인하세요."
    ]

    recipient_sanctioned = country_warnings("ir", "IR")
    assert len(recipient_sanctioned) == 1 and "수취 국가가 국가 단위 제재 대상입니다 — 이란(IR)" in recipient_sanctioned[0]

    # 수취 국가는 미국인데 은행이 북한에 있으면 은행 국가 제재와 불일치를 함께 알린다.
    bank_sanctioned = country_warnings("US", "KP")
    assert len(bank_sanctioned) == 2
    assert "수취은행 국가가 국가 단위 제재 대상입니다 — 북한(KP)" in bank_sanctioned[0]


def _confirm_body(country):
    recipient = {"recipient_type": "INDIVIDUAL"}
    if country is not None:
        recipient["recipient_country"] = country
    return {
        "customer_profile": {"customer_type": "INDIVIDUAL", "residence_status": "RESIDENT",
                             "name_ko": "누계고객", "identification_no": REGISTERED_ID},
        "transaction_request": {"raw_transaction_purpose": "해외 유학비", "remittance_currency": "USD",
                                "remittance_amount": "1000", "recipient_info": recipient},
    }


def test_api_requires_known_recipient_country(isolated_db):  # noqa: F811
    client = TestClient(render_api.app)

    missing = client.post("/api/transactions/confirm", json=_confirm_body(None))
    assert missing.status_code == 422 and "수취 국가를 선택" in missing.json()["detail"]
    unknown = client.post("/api/transactions/confirm", json=_confirm_body("ZZ"))
    assert unknown.status_code == 422

    saved = client.post("/api/transactions/confirm", json=_confirm_body("us"))
    assert saved.status_code == 200, saved.text


def test_api_countries_and_swift_country_warnings(isolated_db):  # noqa: F811
    client = TestClient(render_api.app)

    rows = client.get("/api/countries").json()
    assert len(rows) == 249 and rows[0] == {"code": "US", "name": "미국", "major": True}

    same = client.get("/api/swift/BKTRUS33XXX", params={"country": "US"}).json()
    assert same["country_warnings"] == [] and same["country_name"] == "미국"
    sanctioned = client.get("/api/swift/BKTRUS33XXX", params={"country": "KP"}).json()
    assert len(sanctioned["country_warnings"]) == 2
    # 국가 없이 조회해도(예전 화면) 그대로 동작한다.
    assert client.get("/api/swift/BKTRUS33XXX").json()["country_warnings"] == []
