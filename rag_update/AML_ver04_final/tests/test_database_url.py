"""DATABASE_URL 정규화 테스트.

SQLAlchemy 2.1부터 ``postgresql://``의 기본 드라이버가 psycopg(3)로 바뀌어
psycopg2만 설치된 Render 배포가 실패했던 회귀를 막는다.
"""

from __future__ import annotations

import pytest

from database.connection import _normalize_database_url


@pytest.mark.parametrize(
    ("url", "expected"),
    [
        ("postgresql://u:p@host:5432/db", "postgresql+psycopg2://u:p@host:5432/db"),
        ("postgres://u:p@host:5432/db", "postgresql+psycopg2://u:p@host:5432/db"),
        ("postgresql+psycopg2://u:p@host/db", "postgresql+psycopg2://u:p@host/db"),
        ("postgresql+psycopg://u:p@host/db", "postgresql+psycopg://u:p@host/db"),
        ("sqlite:///./data/fx_remittance.db", "sqlite:///./data/fx_remittance.db"),
    ],
)
def test_normalize_database_url(url, expected):
    assert _normalize_database_url(url) == expected


def test_render_style_url_uses_installed_psycopg2_driver():
    """Render 연결 문자열로 엔진을 만들 때 psycopg2 드라이버를 쓴다(실제 접속은 하지 않음)."""

    pytest.importorskip("psycopg2")
    from sqlalchemy import create_engine

    engine = create_engine(_normalize_database_url("postgresql://u:p@localhost:5432/db"))
    assert engine.dialect.driver == "psycopg2"
