#!/usr/bin/env bash
#
# FIXAR(ForeIgn eXchange AI for RegTech) - 원클릭 셋업 스크립트 (macOS/Linux 전용).
#
# setup.ps1(Windows)과 동일한 절차를 macOS/Linux에서 수행합니다:
#   1. 가상환경(fixar/) 생성 (없으면)
#   2. requirements.txt 설치 (Python 패키지: Streamlit 등)
#   3. .env 생성 (없으면 .env.example 복사)
#   4. 로컬 대체(Ollama) - API가 안 될 때 이 PC에서 대신 처리하는 2순위.
#      설치할지 한 번 물어보고, 동의하면 Ollama와 모델 3개(qwen2.5, qwen2.5vl,
#      bge-m3, 약 12GB)를 받습니다. 이미 설치돼 있으면 없는 모델만 물어봅니다.
#   5. DB 초기화 + 마스터 데이터(사유코드 100건/SWIFT/등록 고객) 시딩
#
# 사용법:
#   ./setup.sh
#   ./setup.sh --skip-ollama   # 로컬 대체(Ollama) 단계를 묻지 않고 건너뜁니다
#   ./setup.sh --yes           # 묻지 않고 모두 "예"로 진행합니다(Ollama·모델 설치 포함)
#
# 파이썬 버전: 이 저장소는 특정 Python 버전을 고정하지 않습니다 - 아래
# `python3` 명령이 PATH에서 찾는 버전을 그대로 사용해 fixar/ 가상환경을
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
# 1. 가상환경 (fixar/)
# ---------------------------------------------------------------------------
step "가상환경 확인 (fixar/)"
VENV_PYTHON="$PROJECT_ROOT/fixar/bin/python"
if [ ! -f "$VENV_PYTHON" ]; then
    echo "fixar/ 가상환경이 없어 새로 만듭니다 (python3 $(python3 --version 2>&1 | awk '{print $2}'))..."
    python3 -m venv fixar
else
    echo "이미 존재합니다: $VENV_PYTHON ($("$VENV_PYTHON" --version 2>&1))"
fi

# ---------------------------------------------------------------------------
# 2. Python 의존성 설치
# ---------------------------------------------------------------------------
step "Python 패키지 설치 (requirements.txt), 시간이 걸릴 수 있습니다"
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
# 4. 로컬 대체(Ollama) - API가 안 될 때 이 PC에서 대신 처리하는 2순위
#    (1순위 API → 2순위 로컬 Ollama → 3순위 Mock). 설치하지 않아도 앱은 동작합니다.
# ---------------------------------------------------------------------------
env_value() {
    local key="$1" default="$2"
    local line
    line="$(grep "^${key}=" "$ENV_PATH" 2>/dev/null || true)"
    line="${line#${key}=}"
    if [ -n "$line" ]; then echo "$line"; else echo "$default"; fi
}

ensure_ollama_server() {
    # macOS/Linux는 `ollama serve`가 떠 있어야 pull이 됩니다. 안 떠 있으면 잠깐 띄웁니다.
    if ! curl -fsS http://localhost:11434/api/version >/dev/null 2>&1; then
        echo "로컬 Ollama 서버가 응답하지 않아 백그라운드로 띄웁니다 (ollama serve)..."
        nohup ollama serve >/tmp/ollama_serve.log 2>&1 &
        sleep 3
    fi
}

pull_models() {
    for model in "$@"; do
        step "로컬 모델 받기: $model"
        if ! ollama pull "$model"; then
            echo -e "${YELLOW}모델 받기 실패: $model (네트워크/디스크 용량을 확인하세요). 이 기능은 API 또는 Mock으로 처리합니다.${NC}"
        fi
    done
}

if [ "$SKIP_OLLAMA" = false ]; then
    step "로컬 대체(Ollama) 확인"
    LOCAL_MODELS=(
        "$(env_value LOCAL_LLM_MODEL qwen2.5)"
        "$(env_value LOCAL_VISION_MODEL qwen2.5vl)"
        "$(env_value LOCAL_EMBED_MODEL bge-m3)"
    )
    if command -v ollama >/dev/null 2>&1; then
        echo "Ollama가 설치되어 있습니다: $(command -v ollama)"
        ensure_ollama_server
        INSTALLED="$(ollama list 2>/dev/null || true)"
        MISSING=()
        for model in "${LOCAL_MODELS[@]}"; do
            if ! grep -qE "^${model//./\\.}(:|[[:space:]])" <<<"$INSTALLED"; then MISSING+=("$model"); fi
        done
        if [ ${#MISSING[@]} -eq 0 ]; then
            echo "로컬 모델이 모두 준비되어 있습니다: ${LOCAL_MODELS[*]}"
        elif confirm "없는 로컬 모델 ${#MISSING[@]}개(${MISSING[*]})를 받을까요?"; then
            pull_models "${MISSING[@]}"
        else
            echo -e "${YELLOW}로컬 모델 받기를 건너뜁니다. 없는 모델의 기능은 API가 안 될 때 Mock(최후 수단)으로 처리합니다.${NC}"
        fi
    else
        echo "Ollama가 설치되어 있지 않습니다. API가 안 될 때 이 PC에서 대신 처리하려면 필요합니다."
        echo "(Ollama는 pip 패키지가 아니라 시스템 프로그램이라 공식 설치 스크립트를 따로 실행합니다.)"
        if confirm "로컬 대체(Ollama)를 설치할까요? Ollama와 모델 3개(${LOCAL_MODELS[*]}, 약 12GB)를 받습니다."; then
            echo "Ollama 공식 설치 스크립트를 실행합니다..."
            curl -fsSL https://ollama.com/install.sh | sh
            if command -v ollama >/dev/null 2>&1; then
                ensure_ollama_server
                pull_models "${LOCAL_MODELS[@]}"
            else
                echo -e "${YELLOW}설치 후 ollama 명령을 찾지 못했습니다. 터미널을 새로 열고 ./setup.sh를 다시 실행하세요.${NC}"
            fi
        else
            echo -e "${YELLOW}로컬 대체 설치를 건너뜁니다. API가 안 될 때는 Mock(최후 수단)으로 처리합니다. 나중에 setup을 다시 실행하면 다시 물어봅니다.${NC}"
        fi
    fi
else
    echo -e "\n${YELLOW}(--skip-ollama 지정됨 - 로컬 대체(Ollama) 단계를 건너뜁니다)${NC}"
fi

# ---------------------------------------------------------------------------
# 5. DB 초기화 + 마스터 데이터 시딩
# ---------------------------------------------------------------------------
step "DB 초기화 + 마스터 데이터 시딩 (사유코드 100건 + SWIFT + 등록 고객)"
"$VENV_PYTHON" -m database.seed

# ---------------------------------------------------------------------------
step "셋업 완료"
echo -e "${GREEN}다음 명령으로 앱을 실행하세요:${NC}"
echo "  배포 화면과 같은 화면: ./run_local.sh  (http://127.0.0.1:8000)"
echo "  Streamlit 화면:        fixar/bin/streamlit run app.py  (http://localhost:8501)"
echo ""
