#!/usr/bin/env bash
# 배포 화면(netlify/)과 API를 로컬에서 한 주소로 띄운다(macOS·Linux).
# 배포 사이트와 같은 화면을 http://127.0.0.1:8000 에서 연다. 실행 모드와 키는 .env를 따른다.
# 처음이면 ./setup.sh를 먼저 실행한다. 끝내려면 Ctrl+C. 포트 변경: PORT=8001 ./run_local.sh
set -euo pipefail
cd "$(dirname "$0")"

PORT=${PORT:-8000}
PYTHON=fixar/bin/python
if [ ! -x "$PYTHON" ]; then
  echo "fixar 가상환경이 없습니다. 먼저 ./setup.sh --skip-ollama 를 실행하세요." >&2
  exit 1
fi

URL="http://127.0.0.1:$PORT"
echo
echo "FIXAR 로컬 화면: $URL  (끝내려면 Ctrl+C)"
# 서버가 뜰 시간을 두고 브라우저를 연다.
( sleep 4; { command -v open >/dev/null && open "$URL"; } || { command -v xdg-open >/dev/null && xdg-open "$URL"; } || true ) >/dev/null 2>&1 &

exec "$PYTHON" -m uvicorn local_app:create_app --factory --host 127.0.0.1 --port "$PORT"
