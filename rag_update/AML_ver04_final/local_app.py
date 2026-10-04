"""로컬에서 배포 화면(netlify/)과 API(render_api.py)를 한 주소로 띄운다.

배포 사이트와 같은 화면 파일을 그대로 쓰므로 로컬 화면이 배포 화면과 똑같다.
실행 모드(Mock/실제)와 키는 로컬 ``.env``를 따른다.

    run_local.ps1 (Windows) / ./run_local.sh (macOS·Linux)
    또는: python -m uvicorn local_app:create_app --factory --port 8000

화면은 같은 주소의 API를 부르므로(``/config.js``가 API 주소를 비움) CORS 설정이
필요 없다. 배포 서버(EC2)는 이 파일을 쓰지 않고 ``render_api:app``을 그대로 띄운다.
"""

from __future__ import annotations

import mimetypes
from pathlib import Path

from fastapi import FastAPI
from fastapi.responses import Response
from fastapi.staticfiles import StaticFiles

BASE_DIR = Path(__file__).resolve().parent
FRONTEND_DIR = BASE_DIR / "netlify"

# Windows는 레지스트리 설정에 따라 .js를 text/plain으로 내보내 모듈 스크립트가 막히므로
# 화면 파일 형식을 직접 지정한다.
for _type, _ext in (("application/javascript", ".js"), ("text/css", ".css"), ("font/ttf", ".ttf")):
    mimetypes.add_type(_type, _ext)

LOCAL_CONFIG_JS = 'window.FIXAR_API_BASE = "";\n'


class _NoCacheStaticFiles(StaticFiles):
    """화면 파일을 쓸 때마다 바뀌었는지 확인하게 한다(배포 사이트의 ``netlify/_headers``와 같음).

    캐시 지시가 없으면 브라우저가 예전 ``app.js``를 확인 없이 계속 써서, ``git pull`` 뒤에도
    화면이 바뀌지 않는다. 바뀌지 않은 파일은 304로 빠르게 응답한다.
    """

    async def get_response(self, path, scope):
        response = await super().get_response(path, scope)
        response.headers["Cache-Control"] = "no-cache"
        return response


def mount_frontend(app: FastAPI, frontend_dir: Path = FRONTEND_DIR) -> FastAPI:
    """API 경로 뒤에 화면 파일을 붙인다. ``/api/...``는 먼저 등록된 API가 받는다."""

    # 배포 API의 루트(``/``)는 상태 JSON을 돌려주므로, 로컬에서는 빼고 화면(index.html)을 연다.
    app.router.routes = [r for r in app.router.routes if getattr(r, "path", None) != "/"]

    @app.get("/config.js", include_in_schema=False)
    def local_config() -> Response:
        # 배포용 config.js는 AWS 주소를 가리키므로, 로컬에서는 같은 주소의 API를 쓰게 한다.
        return Response(LOCAL_CONFIG_JS, media_type="application/javascript", headers={"Cache-Control": "no-store"})

    app.mount("/", _NoCacheStaticFiles(directory=frontend_dir, html=True), name="frontend")
    return app


def create_app() -> FastAPI:
    """``.env``를 환경변수로 읽은 뒤 API를 불러와 화면을 붙인다(uvicorn --factory용).

    ``render_api``는 관리자 암호 등 일부 값을 환경변수에서 바로 읽으므로, 불러오기 전에
    ``.env``를 올려 둔다. 이미 있는 환경변수는 덮어쓰지 않는다.
    """

    from dotenv import load_dotenv

    load_dotenv(BASE_DIR / ".env")
    import render_api

    return mount_frontend(render_api.app)
