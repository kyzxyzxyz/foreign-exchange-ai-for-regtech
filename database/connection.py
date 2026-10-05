"""SQLAlchemy 엔진 / 세션 관리.

프로토타입은 SQLite를 기본으로 사용하지만, ``DATABASE_URL`` 환경변수만
바꾸면 PostgreSQL 등으로 쉽게 전환할 수 있도록 연결 문자열을 config에서만
다룬다 (모델/서비스 코드는 특정 DB 방언에 의존하지 않는다).
"""

from __future__ import annotations

import logging
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator

from sqlalchemy import create_engine, inspect, text
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

from config.settings import get_settings

logger = logging.getLogger(__name__)


class Base(DeclarativeBase):
    """모든 ORM 모델의 공통 Base."""


def _normalize_database_url(url: str) -> str:
    """드라이버가 지정되지 않은 PostgreSQL 주소에 psycopg2 드라이버를 명시한다.

    SQLAlchemy 2.1부터 ``postgresql://``의 기본 드라이버가 psycopg2에서
    psycopg(3)로 바뀌었다. Render가 주는 연결 문자열은 드라이버 없이
    ``postgresql://``로 오는데, 배포 의존성에는 ``psycopg2-binary``만 있어
    ``No module named 'psycopg'``로 빌드(시딩)가 실패했다. 설치된 psycopg2를
    쓰도록 드라이버를 명시한다. Heroku 계열의 옛 ``postgres://`` 표기도 같이
    처리한다. ``postgresql+psycopg://``처럼 이미 드라이버가 있으면 그대로 둔다.
    """

    for prefix in ("postgresql://", "postgres://"):
        if url.startswith(prefix):
            return "postgresql+psycopg2://" + url[len(prefix) :]
    return url


def _make_engine():
    settings = get_settings()
    database_url = _normalize_database_url(settings.database_url)

    # SQLite 파일 사용 시 상위 디렉토리(data/)가 없으면 생성한다.
    if database_url.startswith("sqlite:///"):
        db_path = database_url.replace("sqlite:///", "", 1)
        Path(db_path).resolve().parent.mkdir(parents=True, exist_ok=True)
        connect_args = {"check_same_thread": False}
        return create_engine(database_url, connect_args=connect_args, future=True)

    # PostgreSQL(Render·AWS RDS)은 서버가 오래 떠 있으면 쉬던 연결이 끊길 수 있어,
    # 꺼내 쓸 때마다 살아 있는지 확인하고 30분이 지난 연결은 새로 맺는다.
    return create_engine(database_url, future=True, pool_pre_ping=True, pool_recycle=1800)


engine = _make_engine()
SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False, future=True)


def init_db() -> None:
    """등록된 모든 모델을 기반으로 테이블을 생성한다 (없는 테이블만 생성)."""

    # 모델을 import 해야 Base.metadata 에 테이블이 등록된다.
    from database import models  # noqa: F401

    Base.metadata.create_all(bind=engine)
    _ensure_new_columns()
    _ensure_pii_columns()
    encrypt_existing_rows()


def _ensure_new_columns() -> None:
    """이미 만들어진 기존 DB 파일에 새로 추가된 컬럼이 없으면 보강한다.

    이 프로젝트는 Alembic 같은 마이그레이션 도구 없이 ``create_all``만
    쓰는데, ``create_all``은 없는 "테이블"만 만들 뿐 이미 있는 테이블에
    "컬럼"을 추가해주지는 않는다. 그래서 모델에 컬럼을 새로 추가하면,
    이미 만들어져 있던 기존 DB 파일(예: 처리 로그에 남아있는 과거 완료
    거래)에서는 그 컬럼이 없어 저장 시 "no such column" 오류가 난다.
    여기서 없는 컬럼만 ``ALTER TABLE ... ADD COLUMN``으로 최소한으로
    보강해, 기존 데이터를 지우지 않고 새 컬럼을 쓸 수 있게 한다.
    """

    inspector = inspect(engine)
    table_names = inspector.get_table_names()

    if "transaction_request" in table_names:
        existing_columns = {c["name"] for c in inspector.get_columns("transaction_request")}
        if "ocr_corrections" not in existing_columns:
            with engine.begin() as conn:
                conn.execute(text("ALTER TABLE transaction_request ADD COLUMN ocr_corrections JSON"))
        # 처리 완료한 무증빙 송금을 다음 조회의 연간 누계에 더하려고 추가한 컬럼.
        # reason_code_manual: 검색 후보에 없어 은행원이 직접 찾아 고른 사유코드인지.
        for column, sql_type in (
            ("cumulative_usd", "NUMERIC(18, 2)"), ("small_amount_exception", "BOOLEAN"), ("reason_code_manual", "BOOLEAN"),
        ):
            if column not in existing_columns:
                with engine.begin() as conn:
                    conn.execute(text(f"ALTER TABLE transaction_request ADD COLUMN {column} {sql_type}"))

    # 사유코드의 적용 고객(41.133). 값은 seed가 CSV에서 채우고, 비어 있으면 공통으로 본다.
    if "reason_codes" in table_names:
        existing_columns = {c["name"] for c in inspector.get_columns("reason_codes")}
        if "customer_scope" not in existing_columns:
            with engine.begin() as conn:
                conn.execute(text("ALTER TABLE reason_codes ADD COLUMN customer_scope VARCHAR(20)"))

    # designated_bank_status("SELF"=당행 지정/"OTHER"=타행 지정/"NONE"=미지정) -
    # 기존 불리언 is_bank_designated를 대체하는 3단계 컬럼. 기존 행은 당행/타행을
    # 구분할 수 없어 True -> "SELF", False -> "NONE"으로 보수적으로 채운다
    # (registered_customer_master는 이후 Mock 데이터를 새로 재시딩하므로
    # 대부분 실제 3단계 값으로 덮어써진다).
    for table in ("registered_customer_master", "system_lookup_data"):
        if table not in table_names:
            continue
        existing_columns = {c["name"] for c in inspector.get_columns(table)}
        if "designated_bank_status" not in existing_columns:
            with engine.begin() as conn:
                conn.execute(text(f"ALTER TABLE {table} ADD COLUMN designated_bank_status VARCHAR(10)"))
                conn.execute(
                    text(
                        f"UPDATE {table} SET designated_bank_status = "
                        "CASE WHEN is_bank_designated THEN 'SELF' ELSE 'NONE' END"
                    )
                )

    # account_number(당행/하나은행 계좌번호, 보내는분 정보) - 기존 행은 실제
    # 계좌번호를 알 수 없어 NULL로 둔다. registered_customer_master는
    # Mock 데이터라 이후 ``database.seed --reset``으로 재시딩하면 실제
    # 값으로 채워진다.
    if "registered_customer_master" in table_names:
        existing_columns = {c["name"] for c in inspector.get_columns("registered_customer_master")}
        if "account_number" not in existing_columns:
            with engine.begin() as conn:
                conn.execute(text("ALTER TABLE registered_customer_master ADD COLUMN account_number VARCHAR(20)"))


# 암호화해 저장하는 개인정보 컬럼(database/encryption.py). JSON 컬럼(ocr_corrections)은
# 암호문을 JSON 문자열 값으로 넣으므로 형식을 바꾸지 않는다.
PII_TEXT_COLUMNS = {
    "customer_profile": ("name_ko", "name_eng", "identification_no", "account_number"),
    "registered_customer_master": ("identification_no", "name_ko", "name_eng", "account_number"),
    "transaction_request": ("recipient_name",),
}
PII_JSON_COLUMNS = {"transaction_request": ("ocr_corrections",)}
BLIND_INDEX_COLUMNS = {"registered_customer_master": ("identification_no", "account_number")}


def _ensure_pii_columns() -> None:
    """암호화 전에 만든 DB를 암호문을 담을 수 있게 고친다.

    - PostgreSQL의 VARCHAR(50) 같은 길이 제한은 암호문(약 70자 이상)이 넘으므로 TEXT로 바꾼다.
      SQLite는 길이를 검사하지 않아 바꿀 필요가 없다.
    - 고객 마스터에 식별번호·계좌번호 HMAC 색인 컬럼과 고유 인덱스를 추가한다.
    """

    inspector = inspect(engine)
    table_names = set(inspector.get_table_names())

    if engine.dialect.name == "postgresql":
        for table, columns in PII_TEXT_COLUMNS.items():
            if table not in table_names:
                continue
            types = {c["name"]: c["type"] for c in inspector.get_columns(table)}
            for column in columns:
                if getattr(types.get(column), "length", None) is not None:
                    with engine.begin() as conn:
                        conn.execute(text(f"ALTER TABLE {table} ALTER COLUMN {column} TYPE TEXT"))

    for table, sources in BLIND_INDEX_COLUMNS.items():
        if table not in table_names:
            continue
        existing_columns = {c["name"] for c in inspector.get_columns(table)}
        for source in sources:
            column = f"{source}_hash"
            with engine.begin() as conn:
                if column not in existing_columns:
                    conn.execute(text(f"ALTER TABLE {table} ADD COLUMN {column} VARCHAR(64)"))
                conn.execute(text(f"CREATE UNIQUE INDEX IF NOT EXISTS ix_{table}_{column} ON {table} ({column})"))


def _is_encrypted_json(value: object) -> bool:
    """JSON 컬럼 원본 값이 이미 암호문인지. SQLite는 JSON 텍스트, PostgreSQL은 파싱된 값을 준다."""

    from database.encryption import PREFIX

    return isinstance(value, str) and value.lstrip('"').startswith(PREFIX)


def encrypt_existing_rows() -> int:
    """암호화 전에 평문으로 저장된 개인정보를 암호문으로 바꾸고 HMAC 색인을 채운다.

    시작할 때마다 돌지만, 바꿀 행이 없으면 원본 값만 훑고 끝난다. 바꾼 행 수를 돌려준다.
    """

    from sqlalchemy.orm.attributes import flag_modified

    from database import models
    from database.encryption import is_encrypted

    model_by_table = {m.__tablename__: m for m in (models.CustomerProfile, models.RegisteredCustomerMaster, models.TransactionRequest)}
    table_names = set(inspect(engine).get_table_names())
    pending: dict[str, dict[int, set[str]]] = {}

    with engine.connect() as conn:
        for table, columns in PII_TEXT_COLUMNS.items():
            if table not in table_names:
                continue
            for column in columns:
                for row_id, value in conn.execute(text(f"SELECT id, {column} FROM {table} WHERE {column} IS NOT NULL")):
                    if value and not is_encrypted(value):
                        pending.setdefault(table, {}).setdefault(row_id, set()).add(column)
        for table, columns in PII_JSON_COLUMNS.items():
            if table not in table_names:
                continue
            for column in columns:
                for row_id, value in conn.execute(text(f"SELECT id, {column} FROM {table} WHERE {column} IS NOT NULL")):
                    if value not in (None, "null") and not _is_encrypted_json(value):
                        pending.setdefault(table, {}).setdefault(row_id, set()).add(column)
        for table, sources in BLIND_INDEX_COLUMNS.items():
            if table not in table_names:
                continue
            for source in sources:
                for (row_id,) in conn.execute(
                    text(f"SELECT id FROM {table} WHERE {source} IS NOT NULL AND {source}_hash IS NULL")
                ):
                    pending.setdefault(table, {}).setdefault(row_id, set()).add(source)

    if not pending:
        return 0

    changed = 0
    with get_session() as session:
        for table, rows in pending.items():
            model = model_by_table[table]
            for row_id, columns in rows.items():
                obj = session.get(model, row_id)
                if obj is None:
                    continue
                for column in columns:
                    if column in BLIND_INDEX_COLUMNS.get(table, ()):
                        # 같은 값을 다시 넣으면 @validates가 색인을 채우고, 값은 암호문으로 저장된다.
                        setattr(obj, column, getattr(obj, column))
                    flag_modified(obj, column)
                changed += 1
    logger.info("개인정보 암호화: 평문으로 남아 있던 %d행을 암호문으로 바꿨습니다.", changed)
    return changed


@contextmanager
def get_session() -> Iterator[Session]:
    """with 문으로 사용하는 세션 컨텍스트 매니저.

    사용 예::

        with get_session() as session:
            session.add(obj)
    """

    session = SessionLocal()
    try:
        yield session
        session.commit()
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()
