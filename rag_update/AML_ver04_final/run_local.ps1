<#
.SYNOPSIS
    배포 화면(netlify/)과 API를 로컬에서 한 주소로 띄운다(Windows).

.DESCRIPTION
    배포 사이트와 같은 화면을 http://127.0.0.1:8000 에서 연다. 실행 모드와 키는 .env를 따른다.
    처음이면 setup.ps1을 먼저 실행한다. 끝내려면 이 창에서 Ctrl+C를 누른다.

.EXAMPLE
    powershell -ExecutionPolicy Bypass -File .\run_local.ps1
    powershell -ExecutionPolicy Bypass -File .\run_local.ps1 -Port 8001
#>

param(
    [int]$Port = 8000
)

$ErrorActionPreference = "Stop"
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8
Set-Location $PSScriptRoot

$python = Join-Path $PSScriptRoot "fixar\Scripts\python.exe"
if (-not (Test-Path $python)) {
    Write-Host "fixar 가상환경이 없습니다. 먼저 설치하세요:" -ForegroundColor Yellow
    Write-Host "  powershell -ExecutionPolicy Bypass -File .\setup.ps1 -SkipOllama"
    exit 1
}

$url = "http://127.0.0.1:$Port"
Write-Host ""
Write-Host "FIXAR 로컬 화면: $url  (끝내려면 Ctrl+C)" -ForegroundColor Cyan
# 서버가 뜰 시간을 두고 브라우저를 연다.
Start-Job -ScriptBlock { param($u) Start-Sleep -Seconds 4; Start-Process $u } -ArgumentList $url | Out-Null

& $python -m uvicorn local_app:create_app --factory --host 127.0.0.1 --port $Port
