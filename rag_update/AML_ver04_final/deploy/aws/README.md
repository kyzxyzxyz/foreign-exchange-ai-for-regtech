# AWS 이전 가이드 (Render → EC2 + RDS)

Render 무료 플랜의 세 가지 문제를 없애려고 API 서버와 DB를 AWS로 옮깁니다.

| Render 무료 플랜 | AWS |
|---|---|
| 15분 동안 요청이 없으면 잠들어 첫 요청이 1분 걸림 | EC2가 계속 켜져 있음 |
| 무료 PostgreSQL이 30일 뒤 만료 | RDS PostgreSQL, 저장 데이터 암호화(KMS) 기본 적용 |
| 고정 IP가 없어 법령 API에 IP 512개 등록 | 탄력적 IP 1개만 등록 |

화면(Netlify)은 그대로 두고, 화면이 부르는 API 주소만 바꿉니다.

## 구성

```
브라우저 ─HTTPS─▶ Netlify (화면)
        └HTTPS─▶ EC2 (탄력적 IP, DuckDNS 주소)
                   ├ Caddy: Let's Encrypt 인증서 자동 발급·갱신, 443 → 127.0.0.1:8000
                   └ fixar-api (uvicorn render_api:app, systemd)
                        └─SSL─▶ RDS PostgreSQL (외부 접속 차단, EC2에서만)
```

- 리전: 아시아 태평양(서울) `ap-northeast-2`
- EC2: Amazon Linux 2023, `t3.micro`(메모리 1GB, 스왑 2GB 추가), 디스크 20GB
- RDS: PostgreSQL, `db.t4g.micro`, 20GB, 단일 AZ, 퍼블릭 액세스 없음
- HTTPS: 도메인이 없어 무료 DuckDNS 주소(예: `fixar-api.duckdns.org`)를 씁니다.
  DuckDNS는 Let's Encrypt 발급 한도를 주소마다 따로 받습니다. CloudFront는 응답 대기
  시간이 기본 60초라 최대 2분 걸리는 OCR에 맞지 않아 쓰지 않습니다.

예상 비용(서울, 월): EC2 약 $9.5 + 탄력적 IP 약 $3.6 + RDS 약 $18 + 저장 공간 약 $4
≈ **$35**. 무료 플랜 크레딧(최대 $200)에서 차감되고, 무료 플랜에서는 청구되지 않습니다.

## 준비물

- AWS 계정(무료 플랜). 가입 후 오른쪽 위 리전을 **아시아 태평양(서울)**으로 바꿉니다.
- [DuckDNS](https://www.duckdns.org) 계정(GitHub·Google로 로그인)
- Render 대시보드(fixar-api > Environment)의 환경변수 값. 5단계에서 복사해 붙여 넣습니다.
  키 값은 서버 터미널에만 입력하고 채팅·코드·문서에는 넣지 않습니다.

## 1. EC2 만들기

EC2 > 인스턴스 > **인스턴스 시작**

1. 이름: `fixar-api`
2. AMI: **Amazon Linux 2023** (64비트 x86)
3. 인스턴스 유형: **t3.micro**
4. 키 페어: **키 페어 없이 계속 진행** (브라우저의 EC2 Instance Connect로 접속합니다)
5. 네트워크 설정 > 편집 > 보안 그룹 생성(`fixar-api-sg`)
   - 인바운드 규칙: **HTTP(80)**, **HTTPS(443)** 소스 `0.0.0.0/0`
   - **SSH(22)**: 소스 유형 "사용자 지정"에서 `com.amazonaws.ap-northeast-2.ec2-instance-connect`
     (EC2 Instance Connect 접두사 목록)를 고릅니다. 내 PC에서 SSH를 쓸 일이 없으므로
     인터넷 전체(`0.0.0.0/0`)로 열지 않습니다.
6. 스토리지: **20GiB gp3**
7. 인스턴스 시작

## 2. 탄력적 IP 연결

EC2 > 네트워크 및 보안 > **탄력적 IP** > 탄력적 IP 주소 할당 > 할당 →
작업 > 탄력적 IP 주소 연결 > 인스턴스 `fixar-api` 선택 > 연결.
이 IP(예: `3.38.x.x`)를 메모해 둡니다.

- **DuckDNS**: 원하는 이름(예: `fixar-api`)으로 subdomain을 만들고 current ip에 이 IP를
  넣어 update ip를 누릅니다.
- **국가법령정보 공동활용**: open.law.go.kr 마이페이지 > OPEN API 신청 > 신청 내역 > 수정의
  "서버장비의 IP주소"에 이 IP를 추가합니다.

## 3. RDS PostgreSQL 만들기 (10분쯤 걸림)

RDS > 데이터베이스 > **데이터베이스 생성**

1. 표준 생성, 엔진 **PostgreSQL**(기본 버전)
2. 템플릿: **프리 티어**(보이지 않으면 개발/테스트), 배포: **단일 AZ**
3. DB 인스턴스 식별자 `fixar-db`, 마스터 사용자 이름 `fixar`,
   자격 증명 관리 **자체 관리** > 마스터 암호 입력(메모해 둡니다)
4. 인스턴스 클래스 **db.t4g.micro**, 스토리지 **20GiB gp3**, 스토리지 자동 조정 끔
5. 연결: **EC2 컴퓨팅 리소스에 연결** > `fixar-api` 선택
   (EC2에서만 접속하도록 보안 그룹이 자동으로 만들어집니다), 퍼블릭 액세스 **아니요**
6. 추가 구성 > **초기 데이터베이스 이름 `fixar`** (꼭 입력. 비워 두면 DB가 만들어지지 않습니다)
7. 암호화 활성화(기본값 그대로), 백업 보존 1일
8. 생성 후 상태가 "사용 가능"이 되면 연결 및 보안 탭의 **엔드포인트**를 메모합니다.

## 4. 서버 접속과 GitHub 배포 키 (저장소가 비공개라 필요)

EC2 > 인스턴스 > `fixar-api` > **연결** > EC2 Instance Connect > 연결. 브라우저에 터미널이
열리면 아래를 붙여 넣습니다.

```bash
sudo dnf install -y -q git
ssh-keygen -t ed25519 -N "" -f ~/.ssh/fixar_deploy -C fixar-ec2
cat ~/.ssh/fixar_deploy.pub
```

마지막 줄에 나온 `ssh-ed25519 ...` 한 줄을 복사해 GitHub 저장소 > Settings > **Deploy keys**
> Add deploy key에 넣습니다(제목 `fixar-ec2`, **Allow write access는 체크하지 않음**).
읽기 전용이라 이 서버는 코드를 받기만 할 수 있습니다.

```bash
GIT_SSH_COMMAND="ssh -i ~/.ssh/fixar_deploy -o StrictHostKeyChecking=accept-new" \
  git clone git@github.com:kyzxyzxyz/foreign-exchange-ai-for-regtech.git ~/fixar-src
```

## 5. 설치 스크립트 실행 (10~15분)

```bash
bash ~/fixar-src/deploy/aws/setup.sh
```

스크립트가 차례로 묻는 값을 넣습니다.

| 질문 | 넣을 값 |
|---|---|
| RDS 엔드포인트·사용자·암호·DB 이름 | 3단계에서 메모한 값 (사용자·DB 이름은 Enter면 `fixar`) |
| `OLLAMA_API_KEY` ~ `ADMIN_PASSWORD` | Render 대시보드 fixar-api > Environment의 같은 이름 값 |
| `CLAUDE_OCR_BASE_URL` | Render 값 그대로(GMS 키면 GMS 주소, Anthropic 키면 Enter) |
| `FRONTEND_ORIGINS` | Enter(`https://fixar-fx-regtech.netlify.app`) |
| DuckDNS 주소 | 2단계에서 만든 주소(예: `fixar-api.duckdns.org`) |

스크립트가 하는 일:

1. Python 3.11·git 설치, 스왑 2GB 추가
2. 서비스 전용 사용자 `fixar`를 만들고 저장소를 `/opt/fixar/app`에 받음
3. 가상환경(`/opt/fixar/venv`)에 `requirements-render.txt` 설치
4. 환경변수를 `/etc/fixar/fixar.env`(root:fixar, 640)에 저장. `ADMIN_TOKEN_SECRET`과 개인정보 암호화 키
   `PII_ENCRYPTION_KEY`는 자동 생성
5. DB 연결 확인과 마스터 데이터 적재(`python -m database.seed`). 개인정보 컬럼은 암호화해 저장
6. `fixar-api` 서비스 시작(내부 `127.0.0.1:8000`, 쓰기는 `data/`만 허용)
7. Caddy 설치, Let's Encrypt 인증서 발급, `https://<DuckDNS 주소>/api/health` 확인

마지막에 `완료: https://.../api/health`가 나오면 성공입니다. 이 주소를 알려주시면 다음 단계의
화면 변경을 PR로 올립니다.

## 6. 화면을 AWS API로 전환

DuckDNS 주소가 정해지면 아래 두 곳을 바꾸는 PR을 올립니다. 머지한 뒤 Netlify에서 수동 배포합니다.

- `netlify/config.js`: `window.FIXAR_API_BASE = "https://<DuckDNS 주소>"`
- `netlify/_headers`: CSP `connect-src`에 새 주소 추가

배포 사이트에서 신청서 하나로 ①~⑥을 끝까지 진행해 확인합니다.

## 7. Render 정리

AWS에서 문제가 없으면 Render의 fixar-api 서비스와 fixar-db를 **Suspend**(일시 중지)합니다.
문제가 생기면 다시 켜고 `netlify/config.js`를 되돌리면 됩니다. 발표가 끝나면 삭제해도 됩니다.
국가법령정보 API의 Render IP 대역 등록도 그때 지웁니다.

## 코드 갱신

master에 머지한 뒤 EC2 Instance Connect로 접속해 실행합니다(Render의 자동 배포 대신).

```bash
bash /opt/fixar/app/deploy/aws/update.sh
```

**처리 순서(API → 로컬 Ollama → Mock)로 바뀌기 전에 설치한 서버**는 실행 모드를 `auto`로 바꿉니다.
예전 값(`LLM_MODE=live`, `OCR_MODE=claude`)도 `auto`로 읽지만, `RAG_MODE=api`는 "API만 사용"이라
API가 안 될 때 PDF로 대체하지 않습니다.

```bash
sudo sed -i -E 's/^(LLM|OCR|RAG)_MODE=.*/\1_MODE=auto/' /etc/fixar/fixar.env && sudo systemctl restart fixar-api
```

## 운영 명령

| 할 일 | 명령 |
|---|---|
| API 로그 | `sudo journalctl -u fixar-api -n 100 -f` |
| HTTPS·인증서 로그 | `sudo journalctl -u caddy -n 50` |
| 환경변수 고치기 | `sudo nano /etc/fixar/fixar.env` 후 `sudo systemctl restart fixar-api` |
| 재시작 | `sudo systemctl restart fixar-api` |
| 암호화 키 보관 | `sudo grep ^PII_ENCRYPTION_KEY /etc/fixar/fixar.env` 로 본 값을 비밀번호 관리자 등에 보관 |

`PII_ENCRYPTION_KEY`를 잃거나 바꾸면 DB에 암호화된 고객명·식별번호·계좌번호를 되살릴 수 없습니다
(화면에 "(복호화 실패)"로 나옵니다). EC2를 새로 만들 때는 이 값을 그대로 옮겨 넣습니다.
암호화를 넣기 전에 설치한 서버는 `update.sh`가 키를 만들고, 평문으로 남은 개인정보를 암호문으로 바꿉니다.

## 비용 관리와 정리

- AWS Budgets에서 월 예산 알림(예: $10)을 만들어 둡니다. 무료 플랜 추가 크레딧 과제이기도 합니다.
- 무료 플랜은 6개월이 지나거나 크레딧을 다 쓰면 계정이 닫힙니다. 대회가 끝나면 EC2 종료,
  RDS 삭제, 탄력적 IP 릴리스를 해 두면 남는 비용이 없습니다.
- DB를 비우고 새로 시작하려면 RDS를 지우고 3단계로 다시 만든 뒤
  `sudo nano /etc/fixar/fixar.env`의 `DATABASE_URL` 엔드포인트를 바꾸고 `update.sh`를 실행합니다.
  새 DB는 비어 있으므로 `PII_ENCRYPTION_KEY`는 그대로 둬도, 새로 바꿔도 됩니다.
