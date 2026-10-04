#!/usr/bin/env bash
# FIXAR API를 AWS EC2(Amazon Linux 2023)에 처음 설치한다.
# deploy/aws/README.md 5단계에서 실행한다:  bash ~/fixar-src/deploy/aws/setup.sh
# 다시 실행해도 된다. 이미 있는 사용자·스왑·환경변수 파일·Caddy는 건너뛰거나 갱신한다.
set -euo pipefail

REPO_SSH=${REPO_SSH:-git@github.com:kyzxyzxyz/foreign-exchange-ai-for-regtech.git}
BRANCH=${BRANCH:-master}
DEPLOY_KEY=${DEPLOY_KEY:-$HOME/.ssh/fixar_deploy}
BASE=/opt/fixar
APP=$BASE/app
VENV=$BASE/venv
ENV_FILE=/etc/fixar/fixar.env

say() { printf '\n\033[1;32m==> %s\033[0m\n' "$*"; }
warn() { printf '\033[1;33m[주의] %s\033[0m\n' "$*"; }
die() { printf '\033[1;31m[중단] %s\033[0m\n' "$*"; exit 1; }

[ -f "$DEPLOY_KEY" ] || die "배포 키($DEPLOY_KEY)가 없습니다. README 4단계를 먼저 하세요."
grep -q "Amazon Linux" /etc/os-release || warn "Amazon Linux 2023 기준 스크립트입니다."

as_fixar() { sudo -u fixar -H "$@"; }
# 서비스와 같은 환경변수 파일·사용자로 명령을 실행한다(시딩, DB 연결 확인).
run_with_env() {
  sudo systemd-run --quiet --wait --pipe --collect --uid=fixar --gid=fixar \
    -p EnvironmentFile="$ENV_FILE" -p WorkingDirectory="$APP" "$@"
}
wait_health() {  # wait_health URL 초
  local url=$1 limit=$2 i
  for ((i = 0; i < limit; i += 5)); do
    curl -fsS --max-time 5 "$url" >/dev/null 2>&1 && return 0
    sleep 5
  done
  return 1
}

say "1/8 패키지 설치"
sudo dnf install -y -q python3.11 python3.11-pip git >/dev/null

say "2/8 스왑 2GB (메모리 1GB 서버에서 패키지 설치·법령 색인용)"
if ! swapon --show | grep -q /swapfile; then
  sudo dd if=/dev/zero of=/swapfile bs=1M count=2048 status=none
  sudo chmod 600 /swapfile
  sudo mkswap /swapfile >/dev/null
  sudo swapon /swapfile
  grep -q '^/swapfile' /etc/fstab || echo '/swapfile none swap defaults 0 0' | sudo tee -a /etc/fstab >/dev/null
fi

say "3/8 서비스 사용자(fixar)와 소스 받기"
id fixar &>/dev/null || sudo useradd --system --home-dir "$BASE" --create-home --shell /sbin/nologin fixar
# Amazon Linux는 홈 폴더를 750으로 만들어 ec2-user가 스크립트·견본 파일을 읽지 못한다.
# 읽기만 열고, 배포 키가 든 .ssh는 아래에서 700으로 따로 잠근다.
sudo chmod 755 "$BASE"
sudo install -d -o fixar -g fixar -m 700 "$BASE/.ssh"
sudo install -d -o fixar -g fixar -m 755 "$BASE/.cache"
sudo install -o fixar -g fixar -m 600 "$DEPLOY_KEY" "$BASE/.ssh/id_ed25519"
as_fixar bash -c "ssh-keyscan -t ed25519 github.com 2>/dev/null > ~/.ssh/known_hosts"
if [ -d "$APP/.git" ]; then
  as_fixar git -C "$APP" pull --ff-only
else
  as_fixar git clone --branch "$BRANCH" "$REPO_SSH" "$APP"
fi
as_fixar mkdir -p "$APP/data"

say "4/8 Python 가상환경과 패키지 설치 (몇 분 걸립니다)"
[ -d "$VENV" ] || as_fixar python3.11 -m venv "$VENV"
as_fixar "$VENV/bin/pip" install -q --upgrade pip
as_fixar "$VENV/bin/pip" install -q -r "$APP/requirements-render.txt"

say "5/8 환경변수 ($ENV_FILE)"
if sudo test -f "$ENV_FILE"; then
  echo "이미 있어 그대로 씁니다. 값을 고치려면: sudo nano $ENV_FILE 후 sudo systemctl restart fixar-api"
else
  echo "Render 대시보드(fixar-api > Environment)의 값을 복사해 붙여 넣으세요."
  echo "입력한 값은 화면에 보이지 않을 수 있습니다. 비워 둘 항목은 Enter만 누르세요."
  tmp=$(mktemp)
  cp "$APP/deploy/aws/fixar.env.example" "$tmp"
  set_var() {  # set_var 키 값 - 견본의 '키=' 줄을 값으로 바꾼다.
    # systemd가 $·\ 같은 문자를 해석하지 않도록 값을 작은따옴표로 감싼다.
    python3.11 - "$tmp" "$1" "$2" <<'PY'
import sys
path, key, value = sys.argv[1:]
if "'" in value or "\n" in value:
    sys.exit(f"{key}: 작은따옴표나 줄바꿈이 든 값은 넣을 수 없습니다. 설치 후 sudo nano로 직접 넣으세요.")
line = f"{key}='{value}'" if value else f"{key}="
lines = open(path, encoding="utf-8").read().splitlines()
lines = [line if old.startswith(f"{key}=") else old for old in lines]
open(path, "w", encoding="utf-8").write("\n".join(lines) + "\n")
PY
  }
  ask() {  # ask 키 설명 [secret] [기본값]
    local key=$1 prompt=$2 secret=${3:-} default=${4:-} value
    if [ "$secret" = secret ]; then read -rsp "  $prompt: " value; echo; else read -rp "  $prompt${default:+ [$default]}: " value; fi
    set_var "$key" "${value:-$default}"
  }

  read -rp "  RDS 엔드포인트 (예: fixar-db.xxxx.ap-northeast-2.rds.amazonaws.com): " rds_host
  read -rp "  RDS 마스터 사용자 이름 [fixar]: " rds_user
  read -rsp "  RDS 마스터 암호: " rds_password; echo
  read -rp "  RDS 초기 데이터베이스 이름 [fixar]: " rds_db
  database_url=$(python3.11 -c 'import sys, urllib.parse as u; h, us, pw, db = sys.argv[1:]; q = lambda v: u.quote(v, safe=str()); print("postgresql://%s:%s@%s:5432/%s?sslmode=require" % (q(us), q(pw), h, db))' \
    "$rds_host" "${rds_user:-fixar}" "$rds_password" "${rds_db:-fixar}")
  set_var DATABASE_URL "$database_url"
  unset rds_password database_url

  ask OLLAMA_API_KEY "OLLAMA_API_KEY" secret
  ask CLOUDFLARE_EMBED_ACCOUNT_ID "CLOUDFLARE_EMBED_ACCOUNT_ID"
  ask CLOUDFLARE_EMBED_API_TOKEN "CLOUDFLARE_EMBED_API_TOKEN" secret
  ask CLAUDE_OCR_API_KEY "CLAUDE_OCR_API_KEY" secret
  ask CLAUDE_OCR_BASE_URL "CLAUDE_OCR_BASE_URL (Anthropic 키면 Enter)"
  ask LAW_API_KEY "LAW_API_KEY" secret
  ask BOK_ECOS_API_KEY "BOK_ECOS_API_KEY" secret
  ask ADMIN_PASSWORD "ADMIN_PASSWORD (관리자 수정 화면 암호)" secret
  ask FRONTEND_ORIGINS "FRONTEND_ORIGINS" "" "https://fixar-fx-regtech.netlify.app"
  set_var ADMIN_TOKEN_SECRET "$(python3.11 -c 'import secrets; print(secrets.token_urlsafe(48))')"
  set_var PII_ENCRYPTION_KEY "$(python3.11 -c 'import secrets; print(secrets.token_urlsafe(48))')"

  sudo install -d -o root -g fixar -m 750 /etc/fixar
  sudo install -o root -g fixar -m 640 "$tmp" "$ENV_FILE"
  rm -f "$tmp"
fi

# 개인정보 암호화를 넣기 전에 만든 환경변수 파일이면 키를 추가한다.
if ! sudo grep -q "^PII_ENCRYPTION_KEY=." "$ENV_FILE"; then
  sudo sed -i '/^PII_ENCRYPTION_KEY=/d' "$ENV_FILE"
  echo "PII_ENCRYPTION_KEY='$(python3.11 -c 'import secrets; print(secrets.token_urlsafe(48))')'" | sudo tee -a "$ENV_FILE" >/dev/null
  warn "개인정보 암호화 키(PII_ENCRYPTION_KEY)를 만들었습니다. 잃으면 개인정보를 되살릴 수 없으니 따로 보관하세요."
fi

say "6/8 DB 연결 확인과 마스터 데이터 적재"
run_with_env "$VENV/bin/python" -m database.seed \
  || die "DB에 연결하지 못했습니다. RDS 엔드포인트·암호와 보안 그룹(EC2 연결)을 확인한 뒤 sudo nano $ENV_FILE 로 고치고 다시 실행하세요."

say "7/8 API 서비스 시작 (fixar-api)"
sudo install -m 644 "$APP/deploy/aws/fixar-api.service" /etc/systemd/system/fixar-api.service
sudo systemctl daemon-reload
sudo systemctl enable --now fixar-api
sudo systemctl restart fixar-api
wait_health http://127.0.0.1:8000/api/health 120 \
  || die "API가 켜지지 않았습니다. 로그: sudo journalctl -u fixar-api -n 100"
echo "API 정상 (내부 http://127.0.0.1:8000)"

say "8/8 HTTPS (Caddy + Let's Encrypt)"
current_domain=$(sudo sed -n '/^[a-z0-9.-]* {$/{s/ {$//p;q}' /etc/caddy/Caddyfile 2>/dev/null || true)
read -rp "  DuckDNS 주소 (예: fixar-api.duckdns.org)${current_domain:+ [$current_domain]}: " domain
domain=${domain:-$current_domain}
[ -n "$domain" ] || die "주소가 없습니다."
public_ip=$(curl -fsS --max-time 5 https://checkip.amazonaws.com || true)
resolved_ip=$(getent ahostsv4 "$domain" | awk 'NR==1 {print $1}')
if [ "$public_ip" != "$resolved_ip" ]; then
  warn "$domain 이 $resolved_ip 를 가리킵니다. 이 서버의 공인 IP는 $public_ip 입니다."
  warn "DuckDNS에서 IP를 $public_ip(탄력적 IP)로 맞춘 뒤 1~2분 기다렸다 다시 실행하세요."
  exit 1
fi
if [ ! -x /usr/local/bin/caddy ]; then
  case "$(uname -m)" in x86_64) arch=amd64 ;; aarch64) arch=arm64 ;; *) die "지원하지 않는 CPU: $(uname -m)" ;; esac
  curl -fsSL "https://caddyserver.com/api/download?os=linux&arch=$arch" -o /tmp/caddy
  sudo install -m 755 /tmp/caddy /usr/local/bin/caddy
  rm -f /tmp/caddy
fi
id caddy &>/dev/null || sudo useradd --system --home-dir /var/lib/caddy --create-home --shell /sbin/nologin caddy
sudo install -d -m 755 /etc/caddy
sed "s/__DOMAIN__/$domain/" "$APP/deploy/aws/Caddyfile.template" | sudo tee /etc/caddy/Caddyfile >/dev/null
sudo install -m 644 "$APP/deploy/aws/caddy.service" /etc/systemd/system/caddy.service
sudo systemctl daemon-reload
sudo systemctl enable --now caddy
sudo systemctl reload caddy 2>/dev/null || sudo systemctl restart caddy
wait_health "https://$domain/api/health" 120 \
  || die "HTTPS 확인에 실패했습니다. 보안 그룹의 80·443 포트와 로그(sudo journalctl -u caddy -n 50)를 확인하세요."

say "완료: https://$domain/api/health"
echo "다음 단계: 이 주소를 알려주시면 Netlify 화면이 이 API를 쓰도록 바꿉니다(README 6단계)."
echo "코드 갱신: bash $APP/deploy/aws/update.sh"
