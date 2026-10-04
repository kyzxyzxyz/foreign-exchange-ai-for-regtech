"""개인정보 컬럼 암호화(애플리케이션 단).

고객명·식별번호·계좌번호·수취인명·OCR 정정 기록을 DB에 AES-256-GCM 암호문으로
저장하고, 앱이 읽을 때 복호화한다. DB 파일이나 백업이 유출돼도 키 없이는 읽을 수 없다.

- 키: 환경변수 ``PII_ENCRYPTION_KEY``(32자 이상 임의 문자열). 서버 환경변수에만 두고
  저장소·DB에는 넣지 않는다. 키를 잃으면 암호화된 값을 되살릴 수 없으므로 따로 보관한다.
  로컬 SQLite에서는 키가 없으면 ``data/.pii_key``를 만들어 쓴다. PostgreSQL(배포)에서는
  키가 없으면 시작하지 않는다 - 서버 디스크가 초기화되면 임시 키와 함께 데이터를 잃기 때문이다.
- 암호화 키와 검색용 색인 키는 이 값에서 HKDF로 따로 만든다.
- 암호문 형식: ``enc:v1:`` + base64url(nonce 12바이트 + 암호문 + 인증 태그).
  같은 값도 매번 다른 암호문이 되므로, 같은 식별번호를 찾을 때는 HMAC 색인
  (``blind_index``)으로 비교한다.
- ``enc:v1:``로 시작하지 않는 값은 암호화 전에 저장된 평문으로 보고 그대로 돌려준다.
  기존 DB는 시작할 때 ``encrypt_existing_rows``가 암호문으로 바꾼다.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import logging
import os
import secrets
from functools import lru_cache
from pathlib import Path

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF
from sqlalchemy import JSON, Text
from sqlalchemy.types import TypeDecorator

from config.settings import get_settings

logger = logging.getLogger(__name__)

PREFIX = "enc:v1:"
DECRYPT_FAILED = "(복호화 실패)"
_MIN_KEY_LENGTH = 32
_NONCE_BYTES = 12


def _local_key_file() -> Path:
    return Path(get_settings().data_dir) / ".pii_key"


def _load_master_secret() -> bytes:
    configured = (get_settings().pii_encryption_key or "").strip()
    if configured:
        if len(configured) < _MIN_KEY_LENGTH:
            raise ValueError(f"PII_ENCRYPTION_KEY는 {_MIN_KEY_LENGTH}자 이상이어야 합니다.")
        return configured.encode("utf-8")

    settings = get_settings()
    if not settings.database_url.startswith("sqlite"):
        raise RuntimeError(
            "PII_ENCRYPTION_KEY 환경변수가 없습니다. 배포 DB의 개인정보를 암호화하려면 32자 이상 "
            "임의 문자열을 넣으세요(예: python -c \"import secrets; print(secrets.token_urlsafe(48))\")."
        )
    path = _local_key_file()
    if not path.exists():
        path.parent.mkdir(parents=True, exist_ok=True)
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(secrets.token_urlsafe(48))
        logger.warning(
            "PII_ENCRYPTION_KEY가 없어 로컬 개발용 키 파일(%s)을 만들었습니다. "
            "배포 서버에서는 환경변수로 키를 넣으세요.", path,
        )
    return path.read_text(encoding="utf-8").strip().encode("utf-8")


def _derive(secret: bytes, purpose: bytes) -> bytes:
    return HKDF(algorithm=hashes.SHA256(), length=32, salt=None, info=purpose).derive(secret)


@lru_cache(maxsize=1)
def _keys() -> tuple[AESGCM, bytes]:
    secret = _load_master_secret()
    return AESGCM(_derive(secret, b"fixar-pii-aes-256-gcm-v1")), _derive(secret, b"fixar-pii-blind-index-v1")


def reset_key_cache() -> None:
    """키 설정을 바꾼 뒤(테스트 등) 다시 읽게 한다."""

    _keys.cache_clear()


def is_encrypted(value: object) -> bool:
    return isinstance(value, str) and value.startswith(PREFIX)


def encrypt(value: str | None) -> str | None:
    """평문을 ``enc:v1:...`` 암호문으로 바꾼다. None·빈 문자열·이미 암호문인 값은 그대로 둔다."""

    if not value or is_encrypted(value):
        return value
    aes, _ = _keys()
    nonce = secrets.token_bytes(_NONCE_BYTES)
    sealed = aes.encrypt(nonce, value.encode("utf-8"), None)
    return PREFIX + base64.urlsafe_b64encode(nonce + sealed).decode("ascii")


def decrypt(value: str | None) -> str | None:
    """암호문이면 복호화하고, 암호화 전 평문이면 그대로 돌려준다.

    키가 바뀌었거나 값이 손상돼 풀 수 없으면 화면이 멈추지 않도록 ``DECRYPT_FAILED``를
    돌려주고 경고를 남긴다(값 자체는 로그에 남기지 않는다).
    """

    if not is_encrypted(value):
        return value
    aes, _ = _keys()
    try:
        raw = base64.urlsafe_b64decode(value[len(PREFIX):].encode("ascii"))
        return aes.decrypt(raw[:_NONCE_BYTES], raw[_NONCE_BYTES:], None).decode("utf-8")
    except (InvalidTag, ValueError):
        logger.warning("개인정보 복호화에 실패했습니다. PII_ENCRYPTION_KEY가 저장할 때와 같은지 확인하세요.")
        return DECRYPT_FAILED


def blind_index(value: str | None) -> str | None:
    """같은 값인지 비교하는 검색용 색인(HMAC-SHA256). 앞뒤 공백은 무시한다."""

    normalized = (value or "").strip()
    if not normalized:
        return None
    _, index_key = _keys()
    return hmac.new(index_key, normalized.encode("utf-8"), hashlib.sha256).hexdigest()


def mask_identifier(value: str | None, keep: int = 2) -> str:
    """로그용 마스킹. 뒤 ``keep``자리만 남긴다(예: ``800101-1234567`` -> ``************67``)."""

    text = (value or "").strip()
    if not text:
        return "-"
    return "*" * max(len(text) - keep, 0) + text[-keep:]


class EncryptedText(TypeDecorator):
    """문자열을 암호화해 TEXT 컬럼에 저장한다.

    같은 값도 매번 암호문이 달라지므로 이 컬럼으로 ``==``·``LIKE`` 검색이나 정렬을 하면
    안 된다. 같은 값 찾기는 ``blind_index`` 컬럼으로, 부분 검색·정렬은 읽은 뒤 파이썬에서 한다.
    """

    impl = Text
    cache_ok = True

    def process_bind_param(self, value, dialect):
        return encrypt(value)

    def process_result_value(self, value, dialect):
        return decrypt(value)


class EncryptedJSON(TypeDecorator):
    """dict·list를 JSON 문자열로 바꿔 암호화하고, JSON 컬럼에 문자열 값으로 저장한다.

    컬럼 형식은 JSON 그대로라 기존 DB의 컬럼을 바꾸지 않아도 된다.
    """

    impl = JSON
    cache_ok = True

    def process_bind_param(self, value, dialect):
        if value is None:
            return None
        return encrypt(json.dumps(value, ensure_ascii=False))

    def process_result_value(self, value, dialect):
        if not is_encrypted(value):
            return value
        plain = decrypt(value)
        if plain == DECRYPT_FAILED:
            return {}
        return json.loads(plain)
