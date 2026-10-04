<#
.SYNOPSIS
    FIXAR(ForeIgn eXchange AI for RegTech) - 원클릭 셋업 스크립트.

.DESCRIPTION
    다음을 순서대로 처리한다:
      1. 가상환경(fixar/) 생성 (없으면)
      2. requirements.txt 설치 (Python 패키지: Streamlit 등)
      3. .env 생성 (없으면 .env.example 복사)
      4. 로컬 대체(Ollama) - API가 안 될 때 이 PC에서 대신 처리하는 2순위.
         설치할지 한 번 물어보고, 동의하면 Ollama와 모델 3개(qwen2.5, qwen2.5vl,
         bge-m3, 약 12GB)를 받는다. 이미 설치돼 있으면 없는 모델만 물어본다.
      5. DB 초기화 + 마스터 데이터(사유코드 100건/SWIFT/등록 고객) 시딩

.PARAMETER SkipOllama
    로컬 대체(Ollama) 단계를 묻지 않고 건너뛴다.

.PARAMETER Yes
    묻지 않고 모두 "예"로 진행한다(Ollama·모델 설치 포함).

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
# 1. 가상환경 (fixar/)
# ---------------------------------------------------------------------------
Write-Step "가상환경 확인 (fixar/)"
$venvPython = Join-Path $ProjectRoot "fixar\Scripts\python.exe"
if (-not (Test-Path $venvPython)) {
    Write-Host "fixar/ 가상환경이 없어 새로 만듭니다..."
    python -m venv fixar
} else {
    Write-Host "이미 존재합니다: $venvPython"
}

# ---------------------------------------------------------------------------
# 2. Python 의존성 설치
# ---------------------------------------------------------------------------
Write-Step "Python 패키지 설치 (requirements.txt), 시간이 걸릴 수 있습니다"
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
# 4. 로컬 대체(Ollama) - API가 안 될 때 이 PC에서 대신 처리하는 2순위
#    (1순위 API -> 2순위 로컬 Ollama -> 3순위 Mock). 설치하지 않아도 앱은 동작한다.
# ---------------------------------------------------------------------------
function Get-EnvValue($key, $default) {
    if (Test-Path $envPath) {
        $line = Select-String -Path $envPath -Pattern "^$key=" -ErrorAction SilentlyContinue
        if ($line) {
            $value = ($line.Line -split '=', 2)[1].Trim()
            if ($value) { return $value }
        }
    }
    return $default
}

function Update-PathFromRegistry {
    # 설치 직후에는 현재 창의 PATH에 ollama가 아직 없을 수 있어 다시 읽는다.
    $env:Path = [Environment]::GetEnvironmentVariable("Path", "Machine") + ";" + [Environment]::GetEnvironmentVariable("Path", "User")
}

function Start-OllamaServer {
    try {
        Invoke-RestMethod -Uri "http://localhost:11434/api/version" -TimeoutSec 3 | Out-Null
    } catch {
        Write-Host "로컬 Ollama 서버가 응답하지 않아 백그라운드로 띄웁니다 (ollama serve)..."
        Start-Process ollama -ArgumentList "serve" -WindowStyle Hidden
        Start-Sleep -Seconds 3
    }
}

function Get-MissingModels($models) {
    $installed = (ollama list 2>$null) -join "`n"
    return @($models | Where-Object { $installed -notmatch "(?m)^$([regex]::Escape($_))(:|\s)" })
}

function Install-Models($models) {
    foreach ($model in $models) {
        Write-Step "로컬 모델 받기: $model"
        ollama pull $model
        if ($LASTEXITCODE -ne 0) {
            Write-Host "모델 받기 실패: $model (네트워크/디스크 용량을 확인하세요). 이 기능은 API 또는 Mock으로 처리합니다." -ForegroundColor Yellow
        }
    }
}

if (-not $SkipOllama) {
    Write-Step "로컬 대체(Ollama) 확인"
    $localModels = @(
        (Get-EnvValue "LOCAL_LLM_MODEL" "qwen2.5"),
        (Get-EnvValue "LOCAL_VISION_MODEL" "qwen2.5vl"),
        (Get-EnvValue "LOCAL_EMBED_MODEL" "bge-m3")
    )
    $ollamaCmd = Get-Command ollama -ErrorAction SilentlyContinue

    if ($ollamaCmd) {
        Write-Host "Ollama가 설치되어 있습니다: $($ollamaCmd.Source)"
        Start-OllamaServer
        $missing = Get-MissingModels $localModels
        if ($missing.Count -eq 0) {
            Write-Host "로컬 모델이 모두 준비되어 있습니다: $($localModels -join ', ')"
        } elseif (Confirm-Action "없는 로컬 모델 $($missing.Count)개($($missing -join ', '))를 받을까요?") {
            Install-Models $missing
        } else {
            Write-Host "로컬 모델 받기를 건너뜁니다. 없는 모델의 기능은 API가 안 될 때 Mock(최후 수단)으로 처리합니다." -ForegroundColor Yellow
        }
    } else {
        Write-Host "Ollama가 설치되어 있지 않습니다. API가 안 될 때 이 PC에서 대신 처리하려면 필요합니다."
        Write-Host "(Ollama는 pip 패키지가 아니라 시스템 프로그램이라 공식 설치 프로그램을 따로 실행합니다.)"
        if (Confirm-Action "로컬 대체(Ollama)를 설치할까요? Ollama와 모델 3개($($localModels -join ', '), 약 12GB)를 받습니다.") {
            Write-Host "Ollama 공식 설치 스크립트를 실행합니다..."
            Invoke-Expression (Invoke-RestMethod -Uri "https://ollama.com/install.ps1")
            Update-PathFromRegistry
            if (Get-Command ollama -ErrorAction SilentlyContinue) {
                Start-OllamaServer
                Install-Models $localModels
            } else {
                Write-Host "설치 후 ollama 명령을 찾지 못했습니다. PowerShell을 새로 열고 setup.ps1을 다시 실행하세요." -ForegroundColor Yellow
            }
        } else {
            Write-Host "로컬 대체 설치를 건너뜁니다. API가 안 될 때는 Mock(최후 수단)으로 처리합니다. 나중에 setup을 다시 실행하면 다시 물어봅니다." -ForegroundColor Yellow
        }
    }
} else {
    Write-Host "`n(-SkipOllama 지정됨 - 로컬 대체(Ollama) 단계를 건너뜁니다)" -ForegroundColor Yellow
}

# ---------------------------------------------------------------------------
# 5. DB 초기화 + 마스터 데이터 시딩
# ---------------------------------------------------------------------------
Write-Step "DB 초기화 + 마스터 데이터 시딩 (사유코드 100건 + SWIFT + 등록 고객)"
& $venvPython -m database.seed

# ---------------------------------------------------------------------------
Write-Step "셋업 완료"
Write-Host "다음 명령으로 앱을 실행하세요:" -ForegroundColor Green
Write-Host "  배포 화면과 같은 화면: powershell -ExecutionPolicy Bypass -File .\run_local.ps1  (http://127.0.0.1:8000)"
Write-Host "  Streamlit 화면:        .\fixar\Scripts\streamlit.exe run app.py  (http://localhost:8501)`n"
