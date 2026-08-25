<#
.SYNOPSIS
    FIXAR(ForeIgn eXchange AI for RegTech) - 원클릭 셋업 스크립트.

.DESCRIPTION
    다음을 순서대로 처리한다:
      1. 가상환경(project/) 생성 (없으면)
      2. requirements.txt 설치 (Python 패키지: Streamlit/PaddleOCR 등)
      3. .env 생성 (없으면 .env.example 복사)
      4. 로컬 Ollama 설치 확인 - 없으면 설치 여부를 물어보고, 동의 시 공식
         설치 스크립트 실행 (Ollama는 Python 패키지가 아니라 시스템
         프로그램이라 requirements.txt로는 설치할 수 없다)
      5. 임베딩 모델(.env의 OLLAMA_EMBED_MODEL, 기본 bge-m3) pull
      6. DB 초기화 + Mock 데이터(사유코드 100건/SWIFT 마스터) 시딩

.PARAMETER SkipOllama
    Ollama 설치/모델 pull 단계를 건너뛴다 (Python 쪽만 셋업).

.PARAMETER Yes
    확인 프롬프트 없이 진행한다 (Ollama 설치 여부도 자동으로 "예"로 처리).

.EXAMPLE
    .\setup.ps1
    .\setup.ps1 -SkipOllama
    .\setup.ps1 -Yes
#>

param(
    [switch]$SkipOllama,
    [switch]$Yes
)

$ErrorActionPreference = "Stop"
# 한글이 콘솔에서 깨지지 않도록 UTF-8 출력 인코딩을 강제한다
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8
$OutputEncoding = [System.Text.Encoding]::UTF8

$ProjectRoot = $PSScriptRoot
Set-Location $ProjectRoot

function Write-Step($msg) {
    Write-Host ""
    Write-Host "==> $msg" -ForegroundColor Cyan
}

function Confirm-Action($prompt) {
    if ($Yes) { return $true }
    $answer = Read-Host "$prompt (y/N)"
    return $answer -match '^[Yy]'
}

# ---------------------------------------------------------------------------
# 1. 가상환경 (project/)
# ---------------------------------------------------------------------------
Write-Step "가상환경 확인 (project/)"
$venvPython = Join-Path $ProjectRoot "project\Scripts\python.exe"
if (-not (Test-Path $venvPython)) {
    Write-Host "project/ 가상환경이 없어 새로 만듭니다..."
    python -m venv project
} else {
    Write-Host "이미 존재합니다: $venvPython"
}

# ---------------------------------------------------------------------------
# 2. Python 의존성 설치
# ---------------------------------------------------------------------------
Write-Step "Python 패키지 설치 (requirements.txt) - PaddleOCR 포함, 시간이 걸릴 수 있습니다"
& $venvPython -m pip install --upgrade pip -q
& $venvPython -m pip install -r requirements.txt
if ($LASTEXITCODE -ne 0) { throw "pip install 실패 (exit $LASTEXITCODE)" }

# ---------------------------------------------------------------------------
# 3. .env
# ---------------------------------------------------------------------------
Write-Step ".env 확인"
$envPath = Join-Path $ProjectRoot ".env"
$envExamplePath = Join-Path $ProjectRoot ".env.example"
if (-not (Test-Path $envPath)) {
    Copy-Item $envExamplePath $envPath
    Write-Host ".env.example을 복사해 .env를 만들었습니다. 필요하면 값을 직접 채워주세요."
} else {
    Write-Host "이미 존재합니다: $envPath (건드리지 않음)"
}

# ---------------------------------------------------------------------------
# 4. 로컬 Ollama 설치 확인 (임베딩용 - 사유코드/RAG 검색)
# ---------------------------------------------------------------------------
if (-not $SkipOllama) {
    Write-Step "로컬 Ollama 확인 (임베딩 - 사유코드/RAG 검색에 사용)"
    $ollamaCmd = Get-Command ollama -ErrorAction SilentlyContinue

    if ($ollamaCmd) {
        Write-Host "이미 설치되어 있습니다: $($ollamaCmd.Source)"
    } else {
        Write-Host "Ollama가 설치되어 있지 않습니다."
        Write-Host "(Ollama는 Python 패키지가 아니라 백그라운드 서비스가 딸린 시스템 프로그램이라,"
        Write-Host " requirements.txt/pip로는 설치할 수 없어 별도로 공식 설치 스크립트를 실행합니다.)"
        if (Confirm-Action "지금 Ollama를 설치할까요? (공식 설치 스크립트 실행, 시스템 변경 발생)") {
            Write-Host "Ollama 공식 설치 스크립트를 실행합니다..."
            Invoke-Expression (Invoke-RestMethod -Uri "https://ollama.com/install.ps1")
            $ollamaCmd = Get-Command ollama -ErrorAction SilentlyContinue
        } else {
            Write-Host "Ollama 설치를 건너뜁니다. 임베딩은 자동으로 경량 해시 기반 폴백을 사용합니다 (검색 품질만 낮아짐, 앱은 정상 동작)." -ForegroundColor Yellow
        }
    }

    # ---------------------------------------------------------------------------
    # 5. 임베딩 모델 pull (.env의 OLLAMA_EMBED_MODEL, 기본 bge-m3)
    # ---------------------------------------------------------------------------
    if (Get-Command ollama -ErrorAction SilentlyContinue) {
        $embedModel = "bge-m3"
        if (Test-Path $envPath) {
            $line = Select-String -Path $envPath -Pattern '^OLLAMA_EMBED_MODEL=' -ErrorAction SilentlyContinue
            if ($line) { $embedModel = ($line.Line -split '=', 2)[1].Trim() }
        }
        if ($embedModel) {
            Write-Step "임베딩 모델 pull: $embedModel (이미 받았으면 바로 넘어감)"
            ollama pull $embedModel
        }
    }
} else {
    Write-Host "`n(-SkipOllama 지정됨 - Ollama 설치/모델 pull 단계 건너뜀)" -ForegroundColor Yellow
}

# ---------------------------------------------------------------------------
# 6. DB 초기화 + Mock 데이터 시딩
# ---------------------------------------------------------------------------
Write-Step "DB 초기화 + Mock 데이터 시딩 (사유코드 100건 + SWIFT 마스터)"
& $venvPython -m database.seed

# ---------------------------------------------------------------------------
Write-Step "셋업 완료"
Write-Host "다음 명령으로 앱을 실행하세요:" -ForegroundColor Green
Write-Host "  .\project\Scripts\streamlit.exe run app.py`n"
