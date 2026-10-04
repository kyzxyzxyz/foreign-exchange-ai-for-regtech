"""개인정보 컬럼 암호화(database/encryption.py)와 기존 평문 DB 전환."""

import logging
from datetime import date
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text

import render_api
from config.settings import get_settings
from database import connection, encryption
from database.encryption import (
    DECRYPT_FAILED,
    PREFIX,
    blind_index,
    decrypt,
    encrypt,
    mask_identifier,
)
from database.models import (
    CustomerProfile,
    RegisteredCustomerMaster,
    TransactionRequest,
    TransactionStatus,
)
from services.system_lookup import mock_service, processed
from services.system_lookup.mock_service import MockSystemLookupService
from tests.conftest import make_isolated_get_session

KEY_A = "test-key-A-" + "a" * 40
KEY_B = "test-key-B-" + "b" * 40
IDENT = "800101-1234567"
ACCOUNT = "123-456789-01234"


@pytest.fixture
def use_key():
    """테스트 동안 PII_ENCRYPTION_KEY를 바꾸고, 끝나면 원래 키로 되돌린다."""

    settings = get_settings()
    original = settings.pii_encryption_key

    def _use(key):
        settings.pii_encryption_key = key
        encryption.reset_key_cache()

    _use(KEY_A)
    yield _use
    settings.pii_encryption_key = original
    encryption.reset_key_cache()


def _registered(**overrides):
    values = dict(
        identification_no=IDENT, name_ko="홍길동", name_eng="HONG GILDONG", account_number=ACCOUNT,
        customer_type="INDIVIDUAL", residence_status="RESIDENT", credit_rating=2,
        annual_remittance_limit_usd=Decimal("100000"), annual_accumulated_usd=Decimal("1000"),
        designated_bank_status="SELF", is_bank_designated=True, is_delinquent_borrower=False,
        registered_since=date(2021, 1, 1),
    )
    values.update(overrides)
    return RegisteredCustomerMaster(**values)


# --- 암호화 함수 -------------------------------------------------------------------


def test_encrypt_round_trip_and_random_nonce(use_key):
    first, second = encrypt(IDENT), encrypt(IDENT)
    assert first.startswith(PREFIX) and IDENT not in first
    assert first != second  # 같은 값도 매번 다른 암호문
    assert decrypt(first) == decrypt(second) == IDENT


def test_empty_and_legacy_values_pass_through(use_key):
    assert encrypt(None) is None and encrypt("") == ""
    assert decrypt(None) is None
    assert decrypt("홍길동") == "홍길동"  # 암호화 전에 저장된 평문
    sealed = encrypt("홍길동")
    assert encrypt(sealed) == sealed  # 두 번 암호화하지 않는다


def test_wrong_key_does_not_crash(use_key):
    sealed = encrypt(IDENT)
    use_key(KEY_B)
    assert decrypt(sealed) == DECRYPT_FAILED


def test_short_key_is_rejected(use_key):
    use_key("too-short")
    with pytest.raises(ValueError):
        encrypt(IDENT)


def test_deployed_database_requires_key(use_key, monkeypatch):
    """PostgreSQL에서는 임시 키 파일을 만들지 않고 멈춘다(디스크 초기화로 키를 잃지 않게)."""

    monkeypatch.setattr(get_settings(), "database_url", "postgresql://user@host/db")
    use_key(None)
    with pytest.raises(RuntimeError, match="PII_ENCRYPTION_KEY"):
        encrypt(IDENT)


def test_blind_index_is_stable_and_keyed(use_key):
    assert blind_index(IDENT) == blind_index(f"  {IDENT} ")
    assert blind_index(IDENT) != blind_index("800101-1234568")
    assert blind_index("") is None and blind_index(None) is None
    before = blind_index(IDENT)
    use_key(KEY_B)
    assert blind_index(IDENT) != before  # 키 없이 식별번호를 대입해 맞춰 볼 수 없다


def test_mask_identifier():
    assert mask_identifier(IDENT) == "*" * 12 + "67"
    assert mask_identifier(None) == "-"


# --- ORM 저장 ---------------------------------------------------------------------


@pytest.fixture
def isolated_db(tmp_path, monkeypatch, use_key):
    get_session = make_isolated_get_session(tmp_path)
    for module in (render_api, processed, mock_service):
        monkeypatch.setattr(module, "get_session", get_session)
    return get_session


def _raw(get_session, sql):
    with get_session() as session:
        return session.execute(text(sql)).all()


def test_pii_columns_are_stored_encrypted(isolated_db):
    with isolated_db() as session:
        session.add(_registered())
        customer = CustomerProfile(customer_type="INDIVIDUAL", residence_status="RESIDENT",
                                   name_ko="홍길동", identification_no=IDENT, account_number=ACCOUNT)
        session.add(customer)
        session.flush()
        session.add(TransactionRequest(customer_id=customer.id, recipient_name="JOHN SMITH",
                                       ocr_corrections={"고객명(한글)": {"ocr": "홍길똥", "confirmed": "홍길동"}}))

    stored = " ".join(str(v) for row in _raw(isolated_db, "SELECT * FROM registered_customer_master") for v in row)
    stored += " ".join(str(v) for row in _raw(isolated_db, "SELECT * FROM customer_profile") for v in row)
    stored += " ".join(str(v) for row in _raw(isolated_db, "SELECT * FROM transaction_request") for v in row)
    for plain in (IDENT, ACCOUNT, "홍길동", "HONG GILDONG", "JOHN SMITH", "홍길똥"):
        assert plain not in stored
    assert stored.count(PREFIX) == 9

    with isolated_db() as session:
        master = session.query(RegisteredCustomerMaster).one()
        assert (master.identification_no, master.name_ko, master.account_number) == (IDENT, "홍길동", ACCOUNT)
        assert master.identification_no_hash == blind_index(IDENT)
        assert master.account_number_hash == blind_index(ACCOUNT)
        row = session.query(TransactionRequest).one()
        assert row.recipient_name == "JOHN SMITH"
        assert row.ocr_corrections["고객명(한글)"]["confirmed"] == "홍길동"
        assert row.customer.identification_no == IDENT


def test_registered_lookup_uses_blind_index(isolated_db, caplog):
    with isolated_db() as session:
        session.add(_registered())
    with caplog.at_level(logging.INFO):
        result = MockSystemLookupService().get_customer_data(identification_no=f" {IDENT} ", account_number=None)
    assert result.is_registered_customer and result.credit_rating == 2
    assert IDENT not in caplog.text  # 로그에는 마스킹한 식별번호만


def test_customers_api_searches_decrypted_values(isolated_db):
    with isolated_db() as session:
        session.add(_registered())
        session.add(_registered(identification_no="900202-2000002", name_ko="김영희", name_eng=None,
                                account_number="999-000000-00001"))
    client = TestClient(render_api.app)
    names = lambda q: [r["name_ko"] for r in client.get("/api/customers", params={"q": q}).json()]
    assert names("") == ["김영희", "홍길동"]  # 이름순 정렬
    assert names("hong") == ["홍길동"]
    assert names("900202") == ["김영희"]


def test_admin_duplicate_check_uses_blind_index(isolated_db):
    with isolated_db() as session:
        session.add(_registered())
    render_api.app.dependency_overrides[render_api.require_admin] = lambda: None
    try:
        payload = {
            "identification_no": IDENT, "name_ko": "중복", "name_eng": None, "account_number": "555-555555-55555",
            "customer_type": "INDIVIDUAL", "residence_status": "RESIDENT", "credit_rating": 3,
            "annual_remittance_limit_usd": "50000", "annual_accumulated_usd": "0",
            "designated_bank_status": "NONE", "designated_purpose": None, "is_delinquent_borrower": False,
        }
        response = TestClient(render_api.app).post("/api/admin/customers", json=payload)
    finally:
        render_api.app.dependency_overrides.clear()
    assert response.status_code == 409


def test_processed_cumulative_matches_encrypted_identification(isolated_db):
    with isolated_db() as session:
        customer = CustomerProfile(customer_type="INDIVIDUAL", residence_status="RESIDENT", identification_no=IDENT)
        session.add(customer)
        session.flush()
        session.add(TransactionRequest(customer_id=customer.id, status=TransactionStatus.COMPLETED,
                                       cumulative_usd=Decimal("3000")))
    assert processed.processed_remittances(IDENT, None).cumulative_usd == Decimal("3000")


# --- 암호화 전에 만든 DB 전환 ---------------------------------------------------------


def test_existing_plaintext_rows_are_encrypted(tmp_path, monkeypatch, use_key):
    db_engine = create_engine(f"sqlite:///{tmp_path / 'legacy.db'}")
    from database import models  # noqa: F401

    connection.Base.metadata.create_all(bind=db_engine)
    with db_engine.begin() as conn:
        # 암호화 전 스키마: 색인 컬럼이 없고 값이 평문이다.
        for column in ("identification_no_hash", "account_number_hash"):
            conn.execute(text(f"DROP INDEX ix_registered_customer_master_{column}"))
            conn.execute(text(f"ALTER TABLE registered_customer_master DROP COLUMN {column}"))
        conn.execute(text(
            "INSERT INTO registered_customer_master (id, identification_no, name_ko, account_number, customer_type,"
            " residence_status, credit_rating, annual_remittance_limit_usd, annual_accumulated_usd,"
            " designated_bank_status, is_bank_designated, is_delinquent_borrower, registered_since)"
            f" VALUES (1, '{IDENT}', '홍길동', '{ACCOUNT}', 'INDIVIDUAL', 'RESIDENT', 2, 100000, 0, 'SELF', 1, 0, '2021-01-01')"
        ))
        conn.execute(text(
            "INSERT INTO customer_profile (id, customer_type, residence_status, name_ko, identification_no, created_at)"
            f" VALUES (1, 'INDIVIDUAL', 'RESIDENT', '홍길동', '{IDENT}', '2026-01-01')"
        ))
        conn.execute(text(
            "INSERT INTO transaction_request (id, customer_id, recipient_name, status, ocr_corrections, created_at, updated_at)"
            " VALUES (1, 1, 'JOHN SMITH', 'COMPLETED', '{\"고객명(한글)\": {\"ocr\": \"홍길똥\", \"confirmed\": \"홍길동\"}}',"
            " '2026-01-01', '2026-01-01')"
        ))

    from contextlib import contextmanager

    from sqlalchemy.orm import sessionmaker

    factory = sessionmaker(bind=db_engine, future=True)

    @contextmanager
    def get_session():
        session = factory()
        try:
            yield session
            session.commit()
        finally:
            session.close()

    monkeypatch.setattr(connection, "engine", db_engine)
    monkeypatch.setattr(connection, "get_session", get_session)

    connection._ensure_pii_columns()
    assert connection.encrypt_existing_rows() == 3
    assert connection.encrypt_existing_rows() == 0  # 두 번째 실행은 바꿀 것이 없다

    with db_engine.connect() as conn:
        master = conn.execute(text(
            "SELECT identification_no, name_ko, account_number, identification_no_hash, account_number_hash"
            " FROM registered_customer_master")).one()
        profile = conn.execute(text("SELECT name_ko, identification_no FROM customer_profile")).one()
        tx = conn.execute(text("SELECT recipient_name, ocr_corrections FROM transaction_request")).one()
    assert all(str(v).startswith(PREFIX) for v in (*master[:3], *profile, tx[0]))
    assert tx[1].startswith('"' + PREFIX)
    assert master[3] == blind_index(IDENT) and master[4] == blind_index(ACCOUNT)

    with get_session() as session:
        row = session.get(TransactionRequest, 1)
        assert row.recipient_name == "JOHN SMITH"
        assert row.ocr_corrections["고객명(한글)"]["ocr"] == "홍길똥"
        assert row.customer.name_ko == "홍길동"
