"""로컬 실행(local_app.py): 배포 화면 파일과 API를 한 주소로 내보낸다."""

from fastapi import FastAPI
from fastapi.testclient import TestClient

from local_app import FRONTEND_DIR, LOCAL_CONFIG_JS, mount_frontend


def _client() -> TestClient:
    app = FastAPI()

    @app.get("/")
    def root():  # 배포 API처럼 루트가 상태 JSON을 돌려줘도 로컬에서는 화면이 열려야 한다.
        return {"service": "FIXAR API"}

    @app.get("/api/health")
    def health():
        return {"status": "ok"}

    return TestClient(mount_frontend(app))


def test_serves_deployed_frontend_files():
    client = _client()
    index = client.get("/")
    assert index.status_code == 200
    # read_text는 CRLF를 LF로 바꿔 읽으므로, 줄바꿈과 관계없이 실제 파일 바이트 그대로 비교한다.
    assert index.content == (FRONTEND_DIR / "index.html").read_bytes()
    script = client.get("/js/app.js")
    assert script.status_code == 200
    assert script.headers["content-type"].startswith("application/javascript")  # 모듈 스크립트가 막히지 않게
    assert client.get("/css/style.css").headers["content-type"].startswith("text/css")


def test_frontend_files_are_revalidated():
    """git pull 뒤에도 예전 app.js를 쓰지 않도록 화면 파일은 매번 바뀌었는지 확인하게 한다."""

    client = _client()
    for path in ("/", "/js/app.js", "/css/style.css"):
        assert client.get(path).headers["cache-control"] == "no-cache"


def test_config_points_to_same_origin_api():
    client = _client()
    config = client.get("/config.js")
    assert config.text == LOCAL_CONFIG_JS  # 배포용 AWS 주소가 아니라 같은 주소의 API
    assert "duckdns" not in config.text


def test_api_routes_take_precedence_over_frontend():
    assert _client().get("/api/health").json() == {"status": "ok"}
