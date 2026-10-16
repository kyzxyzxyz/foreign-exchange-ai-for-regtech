"""1순위 API 키가 지금도 유효한지 확인한다(화면의 실행 환경 표시용).

키가 설정돼 있어도 만료되면 호출이 실패한다. ``fallback.recent``는 실제 호출이 있어야 실패를 알 수 있어,
서버를 막 켰거나 아직 요청이 없을 때는 만료를 모른다. 그래서 토큰을 쓰지 않는(과금되지 않는) 요청으로 키를
확인한다.

- Claude(OCR): ``messages.count_tokens``. 토큰 수만 세고 답을 만들지 않는다. SSAFY GMS도 이 경로를 그대로
  넘기며, 만료된 키에는 401("Invalid or expired GMS key")을 돌려준다(GMS는 모델 목록 경로를 넘기지 않음).
- Ollama Cloud(LLM): ``POST /api/me``. 계정 정보만 돌려주고, 잘못된 키에는 401을 돌려준다(모델 목록
  ``/api/tags``는 키가 틀려도 200이라 확인에 쓸 수 없음).

판단은 보수적으로 한다. 200이면 유효(True), 401·403이면 인증 실패(False), 그 밖의 응답·네트워크 오류는
모름(None)이다. 모름이면 화면은 예전처럼 키 유무로 표시한다. 결과는 10분간 기억하고, 처리 결과(대체 순서)에는
쓰지 않는다.
"""

from __future__ import annotations

import hashlib
import time
from collections.abc import Callable

import anthropic
import httpx

from config.settings import get_settings
from utils.logging import get_logger

logger = get_logger(__name__)

_TTL_SECONDS = 600
_TIMEOUT_SECONDS = 4.0
_AUTH_FAILED = {401, 403}

# 이름 → (확인 시각, 결과, 확인한 키의 지문)
_cache: dict[str, tuple[float, bool | None, str]] = {}


def _fingerprint(key: str) -> str:
    return hashlib.sha256(key.encode()).hexdigest()[:12]


def _cached(name: str, key: str, check: Callable[[], bool | None]) -> tuple[bool | None, float]:
    """``(결과, 확인 시각)``. 같은 키를 10분 안에 다시 확인하지 않는다."""

    fingerprint = _fingerprint(key)
    hit = _cache.get(name)
    now = time.time()
    if hit and hit[2] == fingerprint and now - hit[0] < _TTL_SECONDS:
        return hit[1], hit[0]
    try:
        result = check()
    except Exception as exc:  # noqa: BLE001 - 확인 실패는 '모름'으로 둔다
        logger.info("%s 키 확인을 하지 못했습니다(표시는 키 유무 기준): %s", name, type(exc).__name__)
        result = None
    if result is False:
        logger.warning("%s 키 인증에 실패했습니다. 키가 만료됐거나 잘못됐을 수 있습니다.", name)
    _cache[name] = (now, result, fingerprint)
    return result, now


def claude_key() -> tuple[bool | None, float]:
    """Claude(OCR) 키 확인 결과와 확인 시각. 키가 없으면 ``(None, 0)``."""

    s = get_settings()
    key = (s.claude_ocr_api_key or "").strip()
    if not key:
        return None, 0.0

    def check() -> bool | None:
        credentials = {"auth_token": key} if s.claude_ocr_auth_header == "bearer" else {"api_key": key}
        client = anthropic.Anthropic(
            **credentials, base_url=(s.claude_ocr_base_url or "").strip() or None,
            timeout=_TIMEOUT_SECONDS, max_retries=0,
        )
        try:
            client.messages.count_tokens(model=s.claude_ocr_model, messages=[{"role": "user", "content": "ping"}])
        except (anthropic.AuthenticationError, anthropic.PermissionDeniedError):
            return False
        except anthropic.APIStatusError as exc:
            return False if exc.status_code in _AUTH_FAILED else None
        return True

    return _cached("Claude", key, check)


def ollama_cloud_key() -> tuple[bool | None, float]:
    """Ollama Cloud(LLM) 키 확인 결과와 확인 시각. 키가 없으면 ``(None, 0)``."""

    s = get_settings()
    key = (s.ollama_api_key or "").strip()
    if not key:
        return None, 0.0

    def check() -> bool | None:
        response = httpx.post(
            f"{s.ollama_base_url.rstrip('/')}/api/me",
            headers={"Authorization": f"Bearer {key}"}, timeout=_TIMEOUT_SECONDS,
        )
        if response.status_code in _AUTH_FAILED:
            return False
        return True if response.status_code == 200 else None

    return _cached("Ollama Cloud", key, check)
