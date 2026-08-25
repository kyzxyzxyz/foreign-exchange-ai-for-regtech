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
from pathlib import Path

from sqlalchemy import delete, insert, select

from config.settings import get_settings
from database.connection import get_session, init_db
from database.models import ReasonCode, SwiftSanctionMaster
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
                        is_active=_to_bool(row["is_active"]),
                    )
                )
                count += 1
        logger.info("사유코드 %d건 적재 완료", count)
        return count


def seed_swift_master(reset: bool = False, chunk_size: int = 5000) -> int:
    """SWIFT 마스터 CSV를 적재한다.

    실제 SWIFT/BIC 데이터(``swift-bic-codes-allinone``, 2019년 스냅샷 기준
    약 10만여 건, 국가 232개국)까지 포함해 건수가 크므로, ORM
    ``session.add()`` 1건씩이 아니라 ``chunk_size`` 단위로 묶어
    ``session.execute(insert(...), rows)`` 벌크 삽입한다.
    """

    settings = get_settings()
    csv_path = Path(settings.data_dir) / "swift_sanction_master.csv"
    if not csv_path.exists():
        logger.warning("SWIFT 마스터 CSV가 없습니다: %s", csv_path)
        return 0

    with get_session() as session:
        if reset:
            session.execute(delete(SwiftSanctionMaster))
        else:
            existing = session.execute(select(SwiftSanctionMaster.id).limit(1)).first()
            if existing:
                logger.info("swift_sanction_master 테이블에 이미 데이터가 있어 건너뜁니다.")
                return 0

        count = 0
        buffer: list[dict] = []
        with csv_path.open(encoding="utf-8") as f:
            for row in csv.DictReader(f):
                buffer.append(
                    {
                        "swift_code": row["swift_code"].strip(),
                        "bank_name": row["bank_name"].strip(),
                        "country_code": row["country_code"].strip(),
                        "is_sanctioned": _to_bool(row["is_sanctioned"]),
                        "sanction_reason": row["sanction_reason"].strip() or None,
                        "estimated_days": row["estimated_days"].strip() or None,
                        "handling_note": row["handling_note"].strip() or None,
                    }
                )
                if len(buffer) >= chunk_size:
                    session.execute(insert(SwiftSanctionMaster), buffer)
                    count += len(buffer)
                    buffer.clear()
            if buffer:
                session.execute(insert(SwiftSanctionMaster), buffer)
                count += len(buffer)

        logger.info("SWIFT 마스터 %d건 적재 완료", count)
        return count


def run(reset: bool = False) -> None:
    init_db()
    n_reason = seed_reason_codes(reset=reset)
    n_swift = seed_swift_master(reset=reset)
    logger.info("Seed 완료: reason_codes=%d, swift_sanction_master=%d", n_reason, n_swift)


def main() -> None:
    parser = argparse.ArgumentParser(description="Mock 데이터 시딩")
    parser.add_argument(
        "--reset", action="store_true", help="기존 데이터를 삭제하고 다시 적재"
    )
    args = parser.parse_args()
    run(reset=args.reset)


if __name__ == "__main__":
    main()
