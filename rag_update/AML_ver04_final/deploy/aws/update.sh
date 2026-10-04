#!/usr/bin/env bash
# master에 머지된 최신 코드로 EC2의 FIXAR API를 갱신한다.
#   bash /opt/fixar/app/deploy/aws/update.sh
# Render의 자동 배포와 같은 일(코드 받기 → 패키지 설치 → 마스터 데이터 동기화 → 재시작)을 한다.
set -euo pipefail

APP=/opt/fixar/app
VENV=/opt/fixar/venv
ENV_FILE=/etc/fixar/fixar.env

say() { printf '\n\033[1;32m==> %s\033[0m\n' "$*"; }

say "코드 받기"
sudo -u fixar -H git -C "$APP" pull --ff-only
sudo -u fixar -H git -C "$APP" log -1 --oneline

say "패키지 설치"
sudo -u fixar -H "$VENV/bin/pip" install -q -r "$APP/requirements-render.txt"

# 개인정보 암호화 키가 없으면 만든다(암호화를 넣기 전에 설치한 서버).
if ! sudo grep -q "^PII_ENCRYPTION_KEY=." "$ENV_FILE"; then
  sudo sed -i '/^PII_ENCRYPTION_KEY=/d' "$ENV_FILE"
  echo "PII_ENCRYPTION_KEY='$(python3.11 -c 'import secrets; print(secrets.token_urlsafe(48))')'" | sudo tee -a "$ENV_FILE" >/dev/null
  say "개인정보 암호화 키(PII_ENCRYPTION_KEY)를 만들었습니다. 잃으면 개인정보를 되살릴 수 없으니 따로 보관하세요."
fi

say "마스터 데이터 동기화 (평문으로 남은 개인정보 암호화 포함)"
sudo systemd-run --quiet --wait --pipe --collect --uid=fixar --gid=fixar \
  -p EnvironmentFile="$ENV_FILE" -p WorkingDirectory="$APP" "$VENV/bin/python" -m database.seed

say "재시작"
sudo install -m 644 "$APP/deploy/aws/fixar-api.service" /etc/systemd/system/fixar-api.service
sudo systemctl daemon-reload
sudo systemctl restart fixar-api
for ((i = 0; i < 120; i += 5)); do
  if curl -fsS --max-time 5 http://127.0.0.1:8000/api/health >/dev/null 2>&1; then
    say "완료 - API 정상"
    exit 0
  fi
  sleep 5
done
echo "API가 켜지지 않았습니다. 로그: sudo journalctl -u fixar-api -n 100"
exit 1
