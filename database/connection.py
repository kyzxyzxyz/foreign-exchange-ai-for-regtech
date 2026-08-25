"""SQLAlchemy 엔진 / 세션 관리.

프로토타입은 SQLite를 기본으로 사용하지만, ``DATABASE_URL`` 환경변수만
바꾸면 PostgreSQL 등으로 쉽게 전환할 수 있도록 연결 문자열을 config에서만
다룬다 (모델/서비스 코드는 특정 DB 방언에 의존하지 않는다).
"""

from __future__ import annotations

from contextlib import contextmanager
from pathlib import Path
from typing import Iterator

from sqlalchemy import create_engine
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

from config.settings import get_settings


class Base(DeclarativeBase):
    """모든 ORM 모델의 공통 Base."""


def _make_engine():
    settings = get_settings()

    # SQLite 파일 사용 시 상위 디렉토리(data/)가 없으면 생성한다.
    if settings.database_url.startswith("sqlite:///"):
        db_path = settings.database_url.replace("sqlite:///", "", 1)
        Path(db_path).resolve().parent.mkdir(parents=True, exist_ok=True)
        connect_args = {"check_same_thread": False}
    else:
        connect_args = {}

    return create_engine(settings.database_url, connect_args=connect_args, future=True)


engine = _make_engine()
SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False, future=True)


def init_db() -> None:
    """등록된 모든 모델을 기반으로 테이블을 생성한다 (없는 테이블만 생성)."""

    # 모델을 import 해야 Base.metadata 에 테이블이 등록된다.
    from database import models  # noqa: F401

    Base.metadata.create_all(bind=engine)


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
