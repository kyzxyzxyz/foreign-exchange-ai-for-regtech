"""pytest 공용 fixture.

프로토타입은 SQLite 파일 DB를 그대로 사용하며, 테스트 세션 시작 시 테이블
생성과 Mock 데이터(사유코드/SWIFT) 시딩을 보장한다.
"""

from __future__ import annotations

import contextlib
import os

# 테스트는 외부 API·로컬 Ollama 없이 항상 같은 결과가 나오도록 Mock(3순위)으로 고정한다.
# 개발 PC의 .env에 실제 키나 auto 모드가 있어도 환경변수가 .env보다 우선한다.
# 대체 순서(API → 로컬 → Mock) 자체는 test_fallback.py가 설정을 바꿔 가며 확인한다.
for _mode in ("LLM_MODE", "OCR_MODE", "EMBED_MODE", "RAG_MODE"):
    os.environ[_mode] = "mock"

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from database.connection import Base
from database.seed import run as seed_run


@pytest.fixture(scope="session", autouse=True)
def _seeded_database():
    seed_run(reset=False)
    yield


@pytest.fixture(autouse=True)
def _fresh_embedding_probe():
    """테스트마다 설정을 바꿔 끼우므로 기억해 둔 임베딩·로컬 Ollama 연결 확인 결과를 비운다."""

    from services import local_ollama
    from services.embedding_client import reset_backend_cache

    reset_backend_cache()
    local_ollama.reset_cache()
    yield
    reset_backend_cache()
    local_ollama.reset_cache()


@pytest.fixture(autouse=True)
def _no_real_key_check(monkeypatch):
    """실행 환경 표시의 API 키 확인이 테스트 중 실제 외부 API를 부르지 않게 한다('모름'으로 둔다)."""

    from services import key_check

    monkeypatch.setattr(key_check, "_cache", {})
    real = {"claude": key_check.claude_key, "ollama": key_check.ollama_cloud_key}
    monkeypatch.setattr(key_check, "claude_key", lambda: (None, 0.0))
    monkeypatch.setattr(key_check, "ollama_cloud_key", lambda: (None, 0.0))
    return real


def make_isolated_get_session(tmp_path):
    """테스트 전용 격리 SQLite DB에 바인딩된 ``get_session`` 대체 함수를 만든다.

    RagRetriever.build_index() 처럼 SQL 테이블을 삭제/재적재하는 로직을
    테스트할 때, 실제 개발용 DB(data/fx_remittance.db)를 건드리지 않도록
    ``monkeypatch.setattr(<module>, "get_session", make_isolated_get_session(tmp_path))``
    형태로 사용한다.
    """

    db_path = tmp_path / "isolated_test.db"
    engine = create_engine(f"sqlite:///{db_path}", connect_args={"check_same_thread": False})

    from database import models  # noqa: F401  - 모델을 등록해야 create_all이 테이블을 만든다

    Base.metadata.create_all(bind=engine)
    isolated_session_factory = sessionmaker(bind=engine, autoflush=False, autocommit=False, future=True)

    @contextlib.contextmanager
    def _get_session():
        session = isolated_session_factory()
        try:
            yield session
            session.commit()
        except Exception:
            session.rollback()
            raise
        finally:
            session.close()

    return _get_session
