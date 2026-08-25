#!/usr/bin/env bash
#
# FIXAR(ForeIgn eXchange AI for RegTech) - 원클릭 셋업 스크립트 (macOS/Linux 전용).
#
# setup.ps1(Windows)과 동일한 절차를 macOS/Linux에서 수행합니다:
#   1. 가상환경(project/) 생성 (없으면)
#   2. requirements.txt 설치 (Python 패키지: Streamlit/PaddleOCR 등)
#   3. .env 생성 (없으면 .env.example 복사)
#   4. 로컬 Ollama 설치 확인 - 없으면 설치 여부를 물어보고, 동의 시 공식
#      설치 스크립트 실행 (Ollama는 Python 패키지가 아니라 시스템
#      프로그램이라 requirements.txt로는 설치할 수 없습니다)
#   5. 임베딩 모델(.env의 OLLAMA_EMBED_MODEL, 기본 bge-m3) pull
#   6. DB 초기화 + Mock 데이터(사유코드 100건/SWIFT 마스터) 시딩
#
# 사용법:
#   ./setup.sh
#   ./setup.sh --skip-ollama   # Ollama 설치/모델 pull 단계를 건너뜁니다 (Python 쪽만 셋업)
#   ./setup.sh --yes           # 확인 프롬프트 없이 진행합니다 (Ollama 설치 여부도 자동 "예")
#
# 파이썬 버전: 이 저장소는 특정 Python 버전을 고정하지 않습니다 - 아래
# `python3` 명령이 PATH에서 찾는 버전을 그대로 사용해 project/ 가상환경을
# 만듭니다. macOS/Linux에 Python 3.10 이상이 설치되어 있는지 미리
# 확인해주세요 (`python3 --version`).

set -euo pipefail

SKIP_OLLAMA=false
YES=false
for arg in "$@"; do
    case "$arg" in
        --skip-ollama) SKIP_OLLAMA=true ;;
        --yes|-y) YES=true ;;
        *)
            echo "알 수 없는 옵션: $arg (사용 가능: --skip-ollama, --yes)" >&2
            exit 1
            ;;
    esac
done

PROJECT_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$PROJECT_ROOT"

CYAN='\033[0;36m'
YELLOW='\033[1;33m'
GREEN='\033[0;32m'
NC='\033[0m'

step() {
    echo ""
    echo -e "${CYAN}==> $1${NC}"
}

confirm() {
    if [ "$YES" = true ]; then
        return 0
    fi
    read -r -p "$1 (y/N) " answer
    [[ "$answer" =~ ^[Yy]$ ]]
}

# ---------------------------------------------------------------------------
# 1. 가상환경 (project/)
# ---------------------------------------------------------------------------
step "가상환경 확인 (project/)"
VENV_PYTHON="$PROJECT_ROOT/project/bin/python"
if [ ! -f "$VENV_PYTHON" ]; then
    echo "project/ 가상환경이 없어 새로 만듭니다 (python3 $(python3 --version 2>&1 | awk '{print $2}'))..."
    python3 -m venv project
else
    echo "이미 존재합니다: $VENV_PYTHON ($("$VENV_PYTHON" --version 2>&1))"
fi

# ---------------------------------------------------------------------------
# 2. Python 의존성 설치
# ---------------------------------------------------------------------------
step "Python 패키지 설치 (requirements.txt) - PaddleOCR 포함, 시간이 걸릴 수 있습니다"
"$VENV_PYTHON" -m pip install --upgrade pip -q
"$VENV_PYTHON" -m pip install -r requirements.txt

# ---------------------------------------------------------------------------
# 3. .env
# ---------------------------------------------------------------------------
step ".env 확인"
ENV_PATH="$PROJECT_ROOT/.env"
ENV_EXAMPLE_PATH="$PROJECT_ROOT/.env.example"
if [ ! -f "$ENV_PATH" ]; then
    cp "$ENV_EXAMPLE_PATH" "$ENV_PATH"
    echo ".env.example을 복사해 .env를 만들었습니다. 필요하면 값을 직접 채워주세요."
else
    echo "이미 존재합니다: $ENV_PATH (건드리지 않음)"
fi

# ---------------------------------------------------------------------------
# 4. 로컬 Ollama 설치 확인 (임베딩용 - 사유코드/RAG 검색)
# ---------------------------------------------------------------------------
if [ "$SKIP_OLLAMA" = false ]; then
    step "로컬 Ollama 확인 (임베딩 - 사유코드/RAG 검색에 사용)"
    if command -v ollama >/dev/null 2>&1; then
        echo "이미 설치되어 있습니다: $(command -v ollama)"
    else
        echo "Ollama가 설치되어 있지 않습니다."
        echo "(Ollama는 Python 패키지가 아니라 백그라운드 서비스가 딸린 시스템 프로그램이라,"
        echo " requirements.txt/pip로는 설치할 수 없어 별도로 공식 설치 스크립트를 실행합니다.)"
        if confirm "지금 Ollama를 설치할까요? (공식 설치 스크립트 실행, 시스템 변경 발생)"; then
            echo "Ollama 공식 설치 스크립트를 실행합니다..."
            curl -fsSL https://ollama.com/install.sh | sh
        else
            echo -e "${YELLOW}Ollama 설치를 건너뜁니다. 임베딩은 자동으로 경량 해시 기반 폴백을 사용합니다 (검색 품질만 낮아짐, 앱은 정상 동작).${NC}"
        fi
    fi

    # -----------------------------------------------------------------------
    # 5. 임베딩 모델 pull (.env의 OLLAMA_EMBED_MODEL, 기본 bge-m3)
    # -----------------------------------------------------------------------
    if command -v ollama >/dev/null 2>&1; then
        EMBED_MODEL="bge-m3"
        if [ -f "$ENV_PATH" ]; then
            line="$(grep '^OLLAMA_EMBED_MODEL=' "$ENV_PATH" || true)"
            if [ -n "$line" ]; then
                EMBED_MODEL="${line#OLLAMA_EMBED_MODEL=}"
            fi
        fi
        if [ -n "$EMBED_MODEL" ]; then
            step "임베딩 모델 pull: $EMBED_MODEL (이미 받았으면 바로 넘어감)"
            # macOS/Linux는 백그라운드 서비스로 `ollama serve`가 떠 있어야
            # pull이 됩니다. 로컬에 아직 안 떠 있으면 잠깐 띄웁니다.
            if ! curl -fsS http://localhost:11434/api/version >/dev/null 2>&1; then
                echo "로컬 Ollama 서버가 응답하지 않아 백그라운드로 띄웁니다 (ollama serve)..."
                nohup ollama serve >/tmp/ollama_serve.log 2>&1 &
                sleep 2
            fi
            ollama pull "$EMBED_MODEL"
        fi
    fi
else
    echo -e "\n${YELLOW}(--skip-ollama 지정됨 - Ollama 설치/모델 pull 단계 건너뜀)${NC}"
fi

# ---------------------------------------------------------------------------
# 6. DB 초기화 + Mock 데이터 시딩
# ---------------------------------------------------------------------------
step "DB 초기화 + Mock 데이터 시딩 (사유코드 100건 + SWIFT 마스터)"
"$VENV_PYTHON" -m database.seed

# ---------------------------------------------------------------------------
step "셋업 완료"
echo -e "${GREEN}다음 명령으로 앱을 실행하세요:${NC}"
echo "  project/bin/streamlit run app.py"
echo ""
