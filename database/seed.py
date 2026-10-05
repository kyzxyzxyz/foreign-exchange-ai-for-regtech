"""Mock 데이터 시딩 스크립트.

``data/reason_codes.csv`` 와 ``data/swift_sanction_master.csv`` 를 읽어
DB에 적재한다. 이미 데이터가 있는 테이블은 건드리지 않아 반복 실행해도
안전하다 (재적재하려면 ``--reset`` 옵션 사용).

실행:
    python -m database.seed
    python -m database.seed --reset
"""

from __future__ import annotations

import argparse
import csv
from datetime import date
from pathlib import Path

from sqlalchemy import delete, insert, select

from config.settings import get_settings
from database.connection import get_session, init_db
from database.models import ReasonCode, RegisteredCustomerMaster, SwiftSanctionMaster
from utils.logging import get_logger

logger = get_logger(__name__)


def _split_list(value: str) -> list[str]:
    return [v.strip() for v in value.split("|") if v.strip()]


def _to_bool(value: str) -> bool:
    return value.strip().lower() in {"true", "1", "yes", "y"}


def seed_reason_codes(reset: bool = False) -> int:
    settings = get_settings()
    csv_path = Path(settings.data_dir) / "reason_codes.csv"
    if not csv_path.exists():
        logger.warning("사유코드 CSV가 없습니다: %s", csv_path)
        return 0

    with get_session() as session:
        if reset:
            session.execute(delete(ReasonCode))
        else:
            existing = session.execute(select(ReasonCode.id).limit(1)).first()
            if existing:
                logger.info("reason_codes 테이블에 이미 데이터가 있어 건너뜁니다.")
                return 0

        count = 0
        with csv_path.open(encoding="utf-8") as f:
            for row in csv.DictReader(f):
                session.add(
                    ReasonCode(
                        code=row["code"],
                        name=row["name"],
                        category=row["category"],
                        description=row["description"],
                        keywords=_split_list(row["keywords"]),
                        required_documents=_split_list(row["required_documents"]),
                        regulation_tags=_split_list(row["regulation_tags"]),
                        customer_scope=_customer_scope(row),
                        is_active=_to_bool(row["is_active"]),
                    )
                )
                count += 1
        logger.info("사유코드 %d건 적재 완료", count)
        return count


def _customer_scope(row: dict[str, str]) -> str:
    value = (row.get("customer_scope") or "").strip().upper()
    return value if value in {"ALL", "INDIVIDUAL", "CORPORATE"} else "ALL"


def fill_reason_customer_scope() -> int:
    """이미 적재된 사유코드 중 적용 고객이 비어 있는 것(41.133에서 새로 생긴 칸)을 CSV 값으로 채운다.

    관리자 화면에서 정한 값은 비어 있지 않으므로 건드리지 않는다. CSV에 없는 사유코드는 공통으로 둔다.
    """

    csv_path = Path(get_settings().data_dir) / "reason_codes.csv"
    scopes: dict[str, str] = {}
    if csv_path.exists():
        with csv_path.open(encoding="utf-8") as f:
            scopes = {row["code"]: _customer_scope(row) for row in csv.DictReader(f)}
    filled = 0
    with get_session() as session:
        for row in session.execute(select(ReasonCode).where(ReasonCode.customer_scope.is_(None))).scalars():
            row.customer_scope = scopes.get(row.code, "ALL")
            filled += 1
    if filled:
        logger.info("사유코드 적용 고객 %d건을 채웠습니다.", filled)
    return filled


_REASON_FIELDS = ("name", "category", "description", "keywords", "required_documents", "regulation_tags")


def _reason_row_values(row: dict[str, str]) -> dict[str, object]:
    return {
        "name": row["name"],
        "category": row["category"],
        "description": row["description"],
        "keywords": _split_list(row["keywords"]),
        "required_documents": _split_list(row["required_documents"]),
        "regulation_tags": _split_list(row["regulation_tags"]),
    }


def _read_reason_csv(path: Path) -> dict[str, dict[str, object]]:
    if not path.exists():
        return {}
    with path.open(encoding="utf-8") as f:
        return {row["code"]: _reason_row_values(row) for row in csv.DictReader(f)}


def upgrade_reason_codes() -> int:
    """이미 적재된 사유코드를 고친 예시 데이터로 맞춘다.

    ``reason_codes_previous.csv``(고치기 전 예시 데이터)와 DB 값이 완전히 같은 사유코드만
    ``reason_codes.csv`` 값으로 바꾼다. 관리자 화면에서 고친 사유코드는 이전 예시와 달라서
    건드리지 않는다. 한 번 바뀐 뒤에는 이전 예시와 달라지므로 다시 실행해도 아무것도 하지 않는다.
    """

    data_dir = Path(get_settings().data_dir)
    previous = _read_reason_csv(data_dir / "reason_codes_previous.csv")
    current = _read_reason_csv(data_dir / "reason_codes.csv")
    if not previous or not current:
        return 0

    updated = kept = 0
    with get_session() as session:
        for row in session.execute(select(ReasonCode)).scalars():
            old, new = previous.get(row.code), current.get(row.code)
            if old is None or new is None or old == new:
                continue
            values = {field: getattr(row, field) for field in _REASON_FIELDS}
            if values == new:
                continue
            if values != old:
                kept += 1  # 관리자가 고친 사유코드
                continue
            for field, value in new.items():
                setattr(row, field, value)
            updated += 1
    if updated or kept:
        logger.info("사유코드 예시 데이터 갱신: %d건 변경, 관리자가 고친 %d건 유지", updated, kept)
    return updated


def seed_swift_master(reset: bool = False, chunk_size: int = 5000) -> int:
    """SWIFT 마스터 CSV(수기 큐레이션 31건)를 적재한다.

    이미 데이터가 있으면 건너뛰지 않고 CSV 기준으로 맞춘다 - 은행명·제재 여부 같은 값을
    고쳤을 때 배포 DB(PostgreSQL, 빌드 때마다 이 함수가 실행됨)에도 반영되게 하기 위해서다.
    CSV에 있는 코드는 값을 갱신하거나 새로 넣고, CSV에 없는 기존 행은 건드리지 않는다.

    한때는 공개 저장소(``swift-bic-codes-allinone``, 2019년 스냅샷 기준
    약 10만여 건)를 함께 적재했지만 제재 스크리닝이 안 된 데이터라 제거했다
    (README "3. DB 초기화 / 재적재" 참고). 지금은 건수가 적지만, 나중에
    실제 데이터를 다시 붙일 가능성을 감안해 ORM ``session.add()`` 1건씩이
    아니라 ``chunk_size`` 단위로 묶어 ``session.execute(insert(...), rows)``
    벌크 삽입하는 방식은 그대로 유지한다.
    """

    settings = get_settings()
    csv_path = Path(settings.data_dir) / "swift_sanction_master.csv"
    if not csv_path.exists():
        logger.warning("SWIFT 마스터 CSV가 없습니다: %s", csv_path)
        return 0

    with get_session() as session:
        if reset:
            session.execute(delete(SwiftSanctionMaster))
            existing_rows: dict[str, SwiftSanctionMaster] = {}
        else:
            existing_rows = {
                row.swift_code: row
                for row in session.execute(select(SwiftSanctionMaster)).scalars().all()
            }

        count = 0
        updated = 0
        buffer: list[dict] = []
        with csv_path.open(encoding="utf-8") as f:
            for row in csv.DictReader(f):
                values = {
                    "swift_code": row["swift_code"].strip(),
                    "bank_name": row["bank_name"].strip(),
                    "country_code": row["country_code"].strip(),
                    "is_sanctioned": _to_bool(row["is_sanctioned"]),
                    "sanction_reason": row["sanction_reason"].strip() or None,
                    "estimated_days": row["estimated_days"].strip() or None,
                    "handling_note": row["handling_note"].strip() or None,
                }
                current = existing_rows.get(values["swift_code"])
                if current is not None:
                    if any(getattr(current, key) != value for key, value in values.items()):
                        for key, value in values.items():
                            setattr(current, key, value)
                        updated += 1
                    continue
                buffer.append(values)
                if len(buffer) >= chunk_size:
                    session.execute(insert(SwiftSanctionMaster), buffer)
                    count += len(buffer)
                    buffer.clear()
            if buffer:
                session.execute(insert(SwiftSanctionMaster), buffer)
                count += len(buffer)

        logger.info("SWIFT 마스터 %d건 새로 적재, %d건 CSV 기준으로 갱신", count, updated)
        return count


def seed_registered_customers(reset: bool = False) -> int:
    """당행 등록 고객 마스터 CSV(``data/generate_registered_customers.py``로 생성)를 적재한다."""

    settings = get_settings()
    csv_path = Path(settings.data_dir) / "registered_customers.csv"
    if not csv_path.exists():
        logger.warning("등록 고객 마스터 CSV가 없습니다: %s", csv_path)
        return 0

    with get_session() as session:
        if reset:
            session.execute(delete(RegisteredCustomerMaster))
        else:
            existing = session.execute(select(RegisteredCustomerMaster.id).limit(1)).first()
            if existing:
                logger.info("registered_customer_master 테이블에 이미 데이터가 있어 건너뜁니다.")
                return 0

        count = 0
        with csv_path.open(encoding="utf-8") as f:
            for row in csv.DictReader(f):
                session.add(
                    RegisteredCustomerMaster(
                        identification_no=row["identification_no"].strip(),
                        name_ko=row["name_ko"].strip(),
                        name_eng=row["name_eng"].strip() or None,
                        account_number=row["account_number"].strip(),
                        customer_type=row["customer_type"].strip(),
                        residence_status=row["residence_status"].strip(),
                        credit_rating=int(row["credit_rating"]),
                        annual_remittance_limit_usd=row["annual_remittance_limit_usd"],
                        annual_accumulated_usd=row["annual_accumulated_usd"],
                        designated_bank_status=row["designated_bank_status"].strip(),
                        is_bank_designated=_to_bool(row["is_bank_designated"]),
                        designated_purpose=row["designated_purpose"].strip() or None,
                        is_delinquent_borrower=_to_bool(row["is_delinquent_borrower"]),
                        registered_since=date.fromisoformat(row["registered_since"].strip()),
                    )
                )
                count += 1
        logger.info("등록 고객 마스터 %d건 적재 완료", count)
        return count


def run(reset: bool = False) -> None:
    init_db()
    n_reason = seed_reason_codes(reset=reset)
    upgrade_reason_codes()
    fill_reason_customer_scope()
    n_swift = seed_swift_master(reset=reset)
    n_customers = seed_registered_customers(reset=reset)
    logger.info(
        "Seed 완료: reason_codes=%d, swift_sanction_master=%d, registered_customer_master=%d",
        n_reason, n_swift, n_customers,
    )


def main() -> None:
    parser = argparse.ArgumentParser(description="Mock 데이터 시딩")
    parser.add_argument(
        "--reset", action="store_true", help="기존 데이터를 삭제하고 다시 적재"
    )
    args = parser.parse_args()
    run(reset=args.reset)


if __name__ == "__main__":
    main()
