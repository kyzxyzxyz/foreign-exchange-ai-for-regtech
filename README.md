# FIXAR (ForeIgn eXchange AI for RegTech) - 외환거래 업무 지원 AI 시스템 (프로토타입)

은행 창구 직원의 외화송금 업무를 지원하는 AI 프로토타입입니다.

고객이 손으로 작성한 외화송금신청서를 Vision 모델 OCR로 구조화하고, 은행원이
결과를 확인·수정한 뒤, LLM 거래 문맥 분석 → 사유코드 검색 → 외국환거래 법령
원문 기반 RAG(필요서류·지급절차 판정) → SWIFT/제재 DB 조회까지 이어지는 업무
흐름을 지원합니다.

| 구분 | 화면 | 서버 | DB |
|---|---|---|---|
| **배포판** | Netlify (`netlify/`, HTML/CSS/JS) | Render (`render_api.py`, FastAPI) | PostgreSQL |
| **로컬 프로토타입** | Streamlit (`app.py`, `frontend/`) | 같은 프로세스 | SQLite |

두 화면은 `services/`, `rag/`, `schemas/`, `database/`를 그대로 공유하므로 기능과
업무 흐름이 같습니다. 배포판은 OCR에 Claude Vision, LLM에 Ollama Cloud, 임베딩에
Cloudflare Workers AI, 법령 원문에 국가법령정보 공동활용 API, 환율에 한국은행
ECOS를 씁니다.

설계 명세와 개발 이력은 [`fx-trade-assistant-ai_prompt.md`](fx-trade-assistant-ai_prompt.md)를
참고하세요. 모델 선정 근거와 실측 비교도 그 문서에 있습니다.

> 이 시스템은 은행원의 업무를 **지원**하는 도구입니다. AI가 법률적 최종
> 판단이나 실제 송금 승인 여부를 자동으로 결정하지 않으며, 모든 최종 확인은
> 은행원이 수행합니다.

---

## 1. 빠른 시작 (API Key / Ollama 없이도 동작)

기본값(`LLM_MODE=mock`, `OCR_MODE=mock`, `RAG_MODE=mock`)만으로 API 키나 Ollama
없이 전체 업무 흐름(OCR → 분석 → 사유코드 → 법령 → SWIFT → 요약)을 처음부터
끝까지 시연할 수 있습니다. Python 3.10 이상이 필요합니다(로컬 3.13, Render 3.11에서
확인).

### 원클릭 셋업 (권장)

```powershell
powershell -ExecutionPolicy Bypass -File .\setup.ps1   # Windows
```

```bash
chmod +x setup.sh && ./setup.sh                        # macOS/Linux
```

스크립트는 `fixar/` 가상환경 생성 → `requirements.txt` 설치 → `.env` 생성 →
로컬 Ollama 설치 확인 → 임베딩 모델(`bge-m3`) 받기 → DB 초기화까지 한 번에
처리합니다. `.env`가 `LLM_MODE=live`면 LLM 모델을, `OCR_MODE=vision`이면 Vision
모델도 받습니다. 이미 설치된 것은 건너뛰므로 다시 실행해도 됩니다.

- Ollama 설치 건너뛰기: `.\setup.ps1 -SkipOllama` / `./setup.sh --skip-ollama`
- 확인 질문 없이 진행: `.\setup.ps1 -Yes` / `./setup.sh --yes`

Ollama는 pip 패키지가 아니라 시스템 프로그램이라 스크립트가 공식 설치 스크립트를
따로 실행합니다. Ollama가 없어도 Mock 모드는 정상 동작합니다.

### 실행

로컬 화면은 두 가지입니다. 업무 흐름과 판정은 같고 화면 모양만 다릅니다.

**배포 화면과 같은 화면 (권장)**: 배포 사이트(Netlify)의 화면 파일(`netlify/`)과 API(`render_api.py`)를
한 주소로 띄웁니다(`local_app.py`). 배포 사이트와 모양이 똑같고, 실행 모드와 키는 로컬 `.env`를 따릅니다.

```powershell
powershell -ExecutionPolicy Bypass -File .\run_local.ps1   # Windows
```

```bash
./run_local.sh                                              # macOS/Linux
```

브라우저가 `http://127.0.0.1:8000`으로 열립니다. 끝내려면 창에서 Ctrl+C를 누릅니다.
포트를 바꾸려면 `-Port 8001` / `PORT=8001 ./run_local.sh`를 씁니다.

**Streamlit 화면**:

```powershell
.\fixar\Scripts\streamlit.exe run app.py   # Windows
```

```bash
fixar/bin/streamlit run app.py             # macOS/Linux
```

브라우저에서 `http://localhost:8501`로 접속합니다. 두 화면은 같은 로컬 DB(`data/fx_remittance.db`)를 씁니다.

### 수동 설치

```bash
python -m venv fixar
fixar\Scripts\activate          # Windows (macOS/Linux: source fixar/bin/activate)
pip install -r requirements.txt
copy .env.example .env          # macOS/Linux: cp .env.example .env
python -m database.seed         # 사유코드·SWIFT·등록 고객 마스터 적재
streamlit run app.py
```

Windows PowerShell 실행 정책 때문에 `activate`가 막히면 위 "실행"처럼 가상환경의
실행 파일을 직접 호출하세요.

### Mock OCR 시나리오

`OCR_MODE=mock`에서는 업로드 파일명에 들어 있는 키워드로 시나리오가 정해집니다.

| 파일명 키워드 | 시나리오 |
|---|---|
| (키워드 없음) | 해외부동산 취득 (홍길동) |
| `study` / `유학` | 해외유학비 (김유학) |
| `trade` / `무역` | 물품수입대금 (중국 거래처) |
| `sanction` / `제재` | 제재 데이터 등재 은행 케이스 (러시아) |

### 저장소에 포함되지 않는 것

| 항목 | 이유 | 없을 때 |
|---|---|---|
| `.env` | API 키 등 민감정보 | `.env.example` 기본값(Mock)으로 정상 실행 |
| `fixar/` | 가상환경 | 셋업 스크립트나 수동 설치로 생성 |

하나체(Hana2) 폰트는 `static/fonts/`와 `netlify/fonts/`에 포함되어 있습니다.
개인·기업 모두 상업적 용도로 무료 사용할 수 있고, 수정·재판매 없이 그대로
배포하는 것은 허용됩니다.

로컬에서 실제 모델을 쓰려면 `.env`에서 모드를 바꾸고 해당 키를 채웁니다(2절).

---

## 2. 실행 모드와 외부 API (.env)

모든 설정은 `.env`(배포판은 Render 환경변수)로 바꾸며, 서로 독립적이라 섞어 쓸 수
있습니다(예: OCR은 Mock, LLM은 실제 모델). 이 절의 표는 두 가지 값을 구분합니다.

- **기본값**: 코드와 `.env.example`에 들어 있는 값입니다. API 키 없이 바로 실행되도록
  외부 API를 쓰지 않습니다.
- **배포판**: Render 배포 서버에 실제로 설정된 값(`render.yaml`)입니다.

| 기능 | 설정 | 기본값 | 배포판 | 자세히 |
|---|---|---|---|---|
| LLM 거래 문맥 분석 | `LLM_MODE` | `mock` (규칙 기반) | `live` (Ollama Cloud `gpt-oss:120b-cloud`) | 2.1 |
| 신청서 OCR | `OCR_MODE` | `mock` (파일명 시나리오) | `claude` (Claude Vision `claude-opus-4-8`) | 2.2 |
| 사유코드·법령 임베딩 | `LLM_MODE`와 Cloudflare 키로 결정 | 해시 임베딩 | Cloudflare Workers AI `@cf/baai/bge-m3` | 2.3 |
| 법령 원문 | `RAG_MODE` | `mock` (샘플 규정) | `api` (국가법령정보 공동활용 API) | 2.4 |
| 미화 환산 | `BOK_ECOS_API_KEY` | 비움 (은행원이 USD 환산액 입력) | 설정 (한국은행 ECOS 자동 환산) | 2.5 |

> **주의**: `.env`에 `KEY=값  # 설명`처럼 값과 같은 줄에 주석을 달지 마세요.
> `python-dotenv`가 주석까지 값으로 읽어서, 그 값이 HTTP 헤더에 들어가면
> `UnicodeEncodeError`가 납니다. 설명은 값 윗줄에 따로 적으세요.

### 2.1 LLM 거래 문맥 분석 (LLM_MODE)

| 설정 | 방식 | 쓰는 곳 |
|---|---|---|
| `LLM_MODE=mock` | 송금 목적의 키워드를 규칙으로 매칭 | 기본값. 키 없이 시연 |
| `LLM_MODE=live` + Ollama Cloud | `gpt-oss:120b-cloud` | **배포판**. 로컬에서도 키만 넣으면 사용 |
| `LLM_MODE=live` + 로컬 Ollama | `llama3.1` 등 | 로컬 개발(키 없이 무료) |

```dotenv
LLM_MODE=live
# Ollama Cloud (배포판과 같음). 키는 ollama.com에서 발급
OLLAMA_BASE_URL=https://ollama.com
OLLAMA_MODEL=gpt-oss:120b-cloud
OLLAMA_API_KEY=발급받은_키
# 로컬 Ollama로 무료로 쓰려면 위 세 줄 대신
# OLLAMA_BASE_URL=http://localhost:11434
# OLLAMA_MODEL=llama3.1
# OLLAMA_API_KEY=
```

- LLM·Vision·임베딩은 접속 정보(`OLLAMA_*` / `OLLAMA_VISION_*` / `OLLAMA_EMBED_*`)가
  서로 독립입니다. Ollama Cloud는 Vision·임베딩 모델을 제공하지 않아서 Vision과
  임베딩의 접속 주소는 로컬 Ollama(`http://localhost:11434`)가 기본입니다.
- `LLM_MODE=live`로 바꾸면 임베딩도 실제 모델을 시도합니다(2.3).

### 2.2 신청서 OCR (OCR_MODE)

| 설정 | 방식 | 쓰는 곳 |
|---|---|---|
| `OCR_MODE=mock` | 파일명 키워드로 고정 시나리오 반환(1절 "Mock OCR 시나리오") | 기본값. 설치 없이 시연 |
| `OCR_MODE=vision` | 로컬 Ollama Vision `qwen2.5vl` | 로컬 개발. 배포 서버에서는 로컬 Ollama를 띄울 수 없어 동작하지 않음 |
| `OCR_MODE=claude` | Anthropic Claude Vision `claude-opus-4-8` | **배포판** |

- 모든 모드가 JPG·PNG·PDF를 받습니다. PDF는 첫 페이지만 인식합니다.
- 프롬프트·JSON 파싱·스키마 정규화는 `services/ocr/_common.py`를 공유하므로
  모드에 따라 달라지는 것은 모델 호출부뿐입니다.
- 인식이 틀리거나 빈 필드는 ② OCR 결과 확인 화면에서 은행원이 고칩니다.
- 실측에서는 로컬 `qwen2.5vl`이 가장 정확했습니다. 실제 운영에서는 고객
  개인정보가 외부 API로 나가지 않도록 자체 호스팅 Vision 모델을 검토해야
  합니다. 모델 선정 근거는 프롬프트 md 8절을 참고하세요.

**`vision` 설정**: `ollama pull qwen2.5vl` 후 `OCR_MODE=vision`으로 바꿉니다. 이미지
토큰이 컨텍스트를 넘어 `exceed_context_size_error`가 나면 `OLLAMA_VISION_NUM_CTX`
(기본 `8192`)를 올립니다.

**`claude` 설정**: 키와 접속 주소만 바꾸면 코드 수정 없이 전환됩니다.

| 설정 | 기본값 | 배포판 |
|---|---|---|
| `CLAUDE_OCR_API_KEY` | 비움 | SSAFY GMS 키 (제출 시 본인 Anthropic 키로 교체) |
| `CLAUDE_OCR_BASE_URL` | 비움 (`https://api.anthropic.com`) | `https://gms.ssafy.io/gmsapi/api.anthropic.com` (Anthropic 키로 바꿀 때 비움) |
| `CLAUDE_OCR_AUTH_HEADER` | `x-api-key` | `x-api-key` |
| `CLAUDE_OCR_MODEL` | `claude-opus-4-8` | `claude-opus-4-8` |

- `CLAUDE_OCR_AUTH_HEADER`는 키를 담아 보낼 헤더입니다. Anthropic과 GMS는
  `x-api-key`이고, `Authorization: Bearer <키>`만 받는 프록시라면 `bearer`로 바꿉니다.
- 긴 변이 1800px 또는 3.5MB를 넘는 사진은 보내기 전에 JPEG로 축소합니다.
- 구현: `services/ocr/claude_ocr.py`

### 2.3 사유코드·법령 임베딩

별도 모드 변수 없이 `LLM_MODE`와 설정된 키에 따라 `services/embedding_client.py`가
아래 순서로 연결에 성공한 첫 백엔드를 씁니다.

| 순서 | 백엔드 | 조건 | 쓰는 곳 |
|---|---|---|---|
| 1 | 로컬 Ollama `bge-m3` | `LLM_MODE=live`, 로컬 Ollama에 `bge-m3`가 있음 | 로컬 개발 |
| 2 | Cloudflare Workers AI `@cf/baai/bge-m3` | `LLM_MODE=live`, `CLOUDFLARE_EMBED_*` 설정 | **배포판** |
| 3 | 해시 임베딩 | `LLM_MODE=mock`이거나 위가 모두 실패 | 기본값 |

- 로컬 Ollama: `ollama pull bge-m3`. 원클릭 셋업이 자동으로 받습니다.
- Cloudflare: `CLOUDFLARE_EMBED_ACCOUNT_ID`와 Workers AI 권한이 있는
  `CLOUDFLARE_EMBED_API_TOKEN`을 넣습니다
  ([API Tokens](https://dash.cloudflare.com/profile/api-tokens)). 로컬과 같은 모델이라
  벡터 공간이 같습니다.
- 해시 임베딩은 검색은 동작하지만 의미 검색만큼 정확하지 않습니다.
- 백엔드마다 벡터 공간이 달라 ChromaDB 컬렉션을 따로 씁니다. 실제로 쓰이는
  백엔드는 사이드바의 RAG 표시(`/api/config`)에 나옵니다.
- 배포 서버에는 임베딩용 Ollama가 없어 1번이 항상 실패하고 2번으로 넘어갑니다. 이때
  로그에 "Ollama 임베딩 연결 확인에 실패하여 Cloudflare Workers AI 임베딩을
  시도합니다" 경고가 남는 것은 정상입니다.
- 어느 백엔드에 연결됐는지는 5분간 기억해 두고 재사용합니다. 그 사이 실제 임베딩 호출이
  실패하면 바로 다시 확인합니다. 그래서 위 경고도 5분에 한 번 정도 나옵니다.

### 2.4 법령 원문 (RAG_MODE)

| 설정 | 원문 | 쓰는 곳 |
|---|---|---|
| `RAG_MODE=mock` | `rag/sample_regulations.py`의 샘플 규정. 실제 법령이 아니라서 ④ 관련 법령의 조문 제목 뒤에 "· 샘플 데이터"를 붙이고, 목록 아래에 시연용 예시라는 안내를 띄움 | 기본값. 키 없이 시연 |
| `RAG_MODE=pdf` | `data/regulations/`의 국가법령정보센터 PDF | 로컬 개발(선택) |
| `RAG_MODE=api` | 국가법령정보 공동활용 API의 최신 원문 | **배포판**, 권장 |

**`api` 설정**

```dotenv
RAG_MODE=api
LAW_API_KEY=발급받은_OC_값
```

> **IP 화이트리스트 등록이 필요합니다.** [open.law.go.kr](https://open.law.go.kr)
> 마이페이지 > OPEN API 신청 > 신청 내역 > 수정의 "서버장비의 IP주소"에 등록한 IP의
> 요청만 허용합니다. 등록되지 않은 IP로 호출하면 "사용자 정보 검증에 실패하였습니다"
> 오류가 납니다. CIDR 표기(`/24`)는 지원하지 않아 IP를 하나씩 등록해야 합니다.
>
> - **로컬**: 개발 PC의 공인 IP(`curl ifconfig.me`) 하나를 등록합니다.
> - **Render**: 무료 플랜은 고정 IP가 없고 리전 공유 대역(서비스 화면 Connect >
>   Outbound IP Addresses, 예: `74.220.48.0/24`, `74.220.56.0/24`)에서 요청마다
>   다른 IP로 나갑니다. 대역의 IP 512개를 모두 등록해야 안정적으로 동작합니다.

- 외국환거래법·시행령·외국환거래규정과 각 법령의 별표·별지 서식을 동기화합니다.
  검색할 때마다 API를 부르지 않고 `data/law_api_cache/`의 스냅샷(24시간마다 갱신)을
  색인해 검색합니다. API 장애 시에는 마지막 정상 스냅샷을 씁니다.

  | 법령 | 조문 | 별표·서식 |
  |---|---|---|
  | 외국환거래법 | 37 | 0 |
  | 외국환거래법 시행령 | 66 | 5 |
  | 외국환거래규정 | 208 | 52 (전체 60건 중 내용이 "삭제"뿐인 8건 제외) |

- 서식 본문을 주는 API는 없어서 서식 파일을 내려받아 읽습니다. 외국환거래규정
  서식은 옛 HWP(5.0 바이너리) 파일이라 `olefile`로 본문을 읽고, "〈첨부서류〉"
  목록을 뽑아 필요서류에 덧붙입니다(예: 별지 제9-12호 → 부동산매매계약서,
  부동산감정서).
- 원문의 짝이 맞지 않는 개정 표시(`<… 개정〉`)는 바로잡은 뒤 정리하고, 법률·시행령의
  장 제목("제1장 총칙")은 조문으로 저장하지 않습니다.
- 필요서류는 규정 조문과 그 조문이 직접 참조하는 공식 서식에서만 추출합니다.
  추출에 실패해도 사유코드 CSV의 예시 서류로 대체하지 않습니다.
- 자세한 검색 설계는 [`rag/RAG_API_GENERALIZED_V6.md`](rag/RAG_API_GENERALIZED_V6.md)를
  참고하세요.

**`pdf` 설정**: [국가법령정보센터](https://www.law.go.kr)에서 받은 외국환거래법령 PDF를
`data/regulations/`에 넣고 `RAG_MODE=pdf`로 바꾸면 다음 색인 때 PDF를 읽어
색인합니다([`data/regulations/README.md`](data/regulations/README.md) 참고).

### 2.5 미화 환산 (BOK_ECOS_API_KEY)

무증빙 송금 한도(거주자 연간 누계 미화 100,000불·누계 초과 후 건당 5,000불, 비거주자·외국인거주자
연간 50,000불)는 미화 기준이라, ④
지급절차 판정에서 송금 통화가 USD가 아니면 미화로 환산해야 합니다.

| 설정 | 방식 | 쓰는 곳 |
|---|---|---|
| `BOK_ECOS_API_KEY` 비움 | 자동 환산 없음. 은행원이 'USD 환산액 직접 입력' 칸에 입력 | 기본값 |
| `BOK_ECOS_API_KEY` 설정 | [한국은행 ECOS Open API](https://ecos.bok.or.kr/api) "주요국 통화의 대원화환율"(통계표 `731Y001`, 일별 매매기준율)로 자동 환산 | **배포판** |

```dotenv
BOK_ECOS_API_KEY=발급받은_인증키
```

- 환산식: `USD 환산액 = 송금액 × (원/해당통화) ÷ (원/미국달러)`. 원/일본엔처럼
  100단위로 고시하는 통화는 100으로 나눕니다.
- 주말·공휴일에는 값이 없으므로 최근 14일 중 가장 최근 값을 쓰고, 기준일을
  화면에 보여줍니다. 같은 날에는 서버 메모리 캐시를 씁니다.
- "EUR", "유로", "엔화", "USD $"처럼 적혀 있어도 ISO 코드로 바꿔 찾습니다.
- 키가 있어도 환산에 실패하면 사유를 보여주고 은행원이 직접 입력합니다. 직접 입력한
  값은 자동 환산보다 우선합니다. 인증키는 오류 메시지와 로그에서 가립니다.
- 환산 결과는 참고용입니다. 창구 적용 환율은 은행원이 확인합니다.
- 구현: `services/fx_rate.py`

---

## 3. DB 초기화 / 재적재

로컬은 SQLite(`data/fx_remittance.db`), 배포판은 `DATABASE_URL`의 PostgreSQL을
씁니다. 테이블은 앱 시작 시 자동으로 만들어지고, 마스터 데이터는 아래 명령으로
적재합니다. 사유코드·등록 고객은 이미 있으면 건너뛰고, SWIFT 마스터는 CSV 기준으로
값을 맞춥니다(은행명·제재 여부를 고치면 배포 DB에도 다음 빌드 때 반영).

```bash
python -m database.seed            # 최초 1회
python -m database.seed --reset    # 지우고 CSV에서 다시 적재
```

| 데이터 | 파일 | 내용 |
|---|---|---|
| 사유코드 | `data/reason_codes.csv` | 약 100건. `data/generate_reason_codes.py`로 만든 시연용 데이터 |
| SWIFT/제재 | `data/swift_sanction_master.csv` | 31건 수기 큐레이션(정상 25, 제재 6: 러시아·이란·북한·쿠바) |
| 등록 고객 | `data/registered_customers.csv` | 100건. `data/generate_registered_customers.py`로 생성 |
| 지정목적코드 | `services/designated_purpose_codes.py` | 3자리 코드 100가지. 시연용으로 임의 정의 |

- **등록 고객 마스터**: ② 확정 시 신청서 식별번호로 먼저 조회합니다. 있으면
  신용등급·한도를 그대로 쓰고, 없으면 거래외국환은행 지정 등을 식별번호 해시로
  만든 Mock 값으로 채웁니다. 지정 상태는 당행 70% · 타행 20% · 미지정 10%이며,
  기존지정목적은 당행 지정일 때만 채웁니다. 법인 사업자등록번호는 국세청 검증번호
  규칙대로 계산한 유효 번호입니다.
- **SWIFT 조회**: 8자리 BIC로 조회하면 본점을 뜻하는 `XXX` 지점을 먼저 찾습니다.
- **PostgreSQL 드라이버**: Render가 주는 `postgresql://` 주소는
  `database/connection.py`가 `postgresql+psycopg2://`로 바꿔 씁니다(SQLAlchemy
  2.1의 기본 드라이버 변경 대응).

사유코드·법령 벡터 인덱스(`data/chroma/`)는 첫 검색 때 자동으로 만들어집니다.
법령 인덱스는 버전(`RagRetriever.INDEX_VERSION`)을 함께 기록해 두고, 코드에서 색인
방식이 바뀌어 버전이 달라지면 다음 검색 때 한 번 자동으로 다시 만듭니다. 사유코드
인덱스는 활성 사유코드 목록의 서명을 기록해 두고, 관리자 화면에서 사유코드를
추가·수정·비활성화하거나 CSV를 다시 적재해 목록이 달라지면 다음 추천 때 자동으로
다시 만듭니다. 강제로 재색인하려면 아래 명령을 씁니다.

```bash
python -c "from services.reason_code.mapper import ReasonCodeMapper; ReasonCodeMapper().build_index(force=True)"
python -c "from rag.retriever import RagRetriever; RagRetriever().build_index(force=True)"
```

---

## 4. 테스트

```bash
pytest
```

`tests/conftest.py`가 DB 시딩을 보장하고, DB를 지우는 테스트는 임시 SQLite를
씁니다. 외부 API를 부르는 테스트는 모두 가짜 응답을 씁니다.

| 파일 | 범위 |
|---|---|
| `test_ocr.py` | Mock OCR 정상/누락/오인식 필드, 은행원 수정 |
| `test_vision_ocr.py` | PDF 첫 페이지 변환, 렌더링 배율 제한, 스키마 정규화 |
| `test_claude_ocr.py` | Claude OCR 키·주소·인증 헤더, 요청 형식, 이미지 축소, 오류 처리 |
| `test_embedding_client.py` | 임베딩 3단계 폴백 선택 |
| `test_cloudflare_embed_client.py` | Cloudflare 임베딩 배치·오류 처리 |
| `test_llm.py` | Mock LLM 거래 문맥 구조화 |
| `test_reason_code.py` | 사유코드 Vector Search, 필요서류 추출 |
| `test_law_api.py` | 법령 API 응답 파싱, 별지 서식 HWP 본문·첨부서류 추출 |
| `test_rag.py` | Chunking, PDF 로더, 조문 검색 |
| `test_regulation_display.py` | 법령 원문 표시 형식 |
| `test_payment_procedure.py` | 지급절차 판정(제4-2~4-4조, 제10-9·10-11조, 거주자 구분) |
| `test_fx_rate.py` | 한국은행 ECOS 미화 환산 |
| `test_swift.py` | 정상/제재 은행, 8·11자리 BIC, SWIFT 마스터 CSV 동기화 |
| `test_validation.py` | 금액 파싱, SWIFT BIC 검증 |
| `test_kst.py` | 처리 로그 한국 시간 표시, 금액 소수점 |
| `test_cumulative.py` | 처리 완료한 무증빙 송금의 연간 누계 반영, 5천불 예외 횟수 |
| `test_pii_encryption.py` | 개인정보 컬럼 암호화, 식별번호 색인 조회, 기존 평문 DB 전환 |
| `test_local_app.py` | 로컬 실행 시 배포 화면 파일·API 주소 |
| `test_database_url.py` | PostgreSQL 주소 드라이버 지정 |
| `test_integration_flow.py` | OCR → 확정 → 분석 → 사유코드 → RAG → SWIFT 전체 흐름 |

현재 170건 중 169건이 통과하고, `test_database_url.py`의 1건은 `psycopg2`가 설치된
환경(배포용 `requirements-render.txt`)에서만 실행되어 로컬에서는 건너뜁니다.

---

## 5. 프로젝트 구조

```text
render_api.py               # 배포판 FastAPI 서버 (services/rag/schemas/database 재사용)
render.yaml                 # Render Blueprint (서비스·환경변수·DB)
deploy/aws/                 # AWS 이전 가이드와 EC2 설치·갱신 스크립트
requirements-render.txt     # 배포판 의존성
netlify/                    # 배포판 화면 (빌드 도구 없는 HTML/CSS/JS)
  index.html, js/app.js     # ①~⑥ 업무 흐름, ⑦~⑩ 조회 화면
  js/admin.js               # 관리자 수정 화면
  config.js                 # 배포 API 주소(AWS)
  _headers                  # 보안 헤더, js/css 캐시 정책(no-cache)
local_app.py                # 로컬에서 배포 화면 + API를 한 주소로 실행 (run_local.ps1 / run_local.sh)
app.py                      # 로컬 Streamlit 진입점
frontend/                   # Streamlit 화면 (upload, ocr_result, transaction_analysis,
                            #   regulation, swift, summary, 조회 화면 4종, theme)
requirements.txt            # 로컬 의존성
setup.ps1 / setup.sh        # 원클릭 셋업
config/settings.py          # 환경변수 기반 전역 설정 (다른 모듈은 os.environ을 직접 읽지 않음)
database/                   # SQLAlchemy 모델·연결·시딩
schemas/                    # Pydantic 데이터 구조
services/
  ocr/                      # OCR (mock / vision / claude)
  llm/                      # LLM 거래 문맥 분석 (mock / Ollama)
  reason_code/              # 사유코드 Vector Search, 법령 원문 기반 필요서류 추출
  payment_procedure.py      # 지급절차 판정 (결정론적 규칙)
  fx_rate.py                # 한국은행 ECOS 미화 환산
  swift/                    # SWIFT/제재 조회
  system_lookup/            # 고객 시스템 조회 (Mock)
  embedding_client.py       # 임베딩 폴백 (Ollama → Cloudflare → 해시)
  ollama_client.py, cloudflare_embed_client.py
  designated_purpose_codes.py
rag/                        # 법령 API/PDF 로더, Chunker, Embedder, Retriever,
                            #   적용 범위 판정(legal_scope), 서식 해석(form_resolver)
data/                       # 마스터 CSV, 법령 PDF, 참고용 실제 서식(forms/)
static/fonts/               # Streamlit용 하나체
tests/                      # pytest
```

---

## 6. 화면 흐름의 은행원 확인 장치

원칙은 "위험 신호를 자동으로 거절하지 않고, 은행원이 명시적으로 확인하게 한다"입니다.
다만 규정의 금액 기준을 넘는 무증빙 송금은 코드가 증빙 처리로 바꿉니다(아래 "지급절차
판정 규칙").

### 배포 화면 (Netlify)

- **③ 사유코드 확인**: '분석 시작' 후 후보를 하나 선택해야 '사유코드 확인'이
  켜집니다. 다시 분석하거나 ②를 재확정하면 후보와 버튼 상태가 초기화됩니다.
- **④ 사유코드 재확인 시 초기화**: ③으로 돌아가 사유코드를 다시 확인하면 이전
  사유코드 기준의 법령·필요서류·지급절차 판정을 지우고 새로 검색합니다.
- **④ 지급절차 판정**: 체크해야 할 필요서류(아래 "지급절차 판정 규칙")를 모두 체크해야
  '다음'이 켜집니다. 무증빙 처리 가능이면 목록을 "(무증빙 - 참고용)"으로 바꾸고 체크박스를
  비활성화합니다. 판정이 '처리 불가'(사후관리 대상인데 지정은행이 당행이 아님, 미화
  환산액을 알 수 없음)면 판정 아래 확인 체크를 해야 넘어가고, 판정을 새로 받으면 체크가
  풀립니다.
- **④ 미화 환산**: 무증빙이고 통화가 USD가 아니면 환산 결과(예: "EUR 10,000 →
  USD 11,500"), 적용 환율, 기준일을 보여줍니다. 자동 환산이 안 되면 'USD 환산액
  직접 입력' 칸에 넣은 값으로 판정합니다. 판정은 증빙/무증빙 선택이나 환산액 입력이 바뀌면
  자동으로 다시 받습니다(환산액은 입력을 잠깐 멈추거나 Enter를 누르면 반영).
- **⑤ SWIFT 조회**: 지금 입력된 BIC로 조회해야 '다음'이 켜집니다. 조회 전이거나
  조회 뒤 입력값을 바꾸면 꺼지고, 버튼 옆에 이유를 보여줍니다. 제재 등재 은행이거나
  처리 안내사항이 있는 은행이면 확인 체크도 해야 합니다. 등록되지 않은 BIC는
  수취은행을 확인할 수 없어 넘어갈 수 없습니다(제재 은행은 마스터에 있어 조회됩니다).
- **⑥ 최종 처리 요약**: 사유코드 미확인, 제재 등재 은행, 지급절차 판정 '불가',
  필요서류 미체크, SWIFT 미조회·재조회 누락을 확인 항목으로 모아 보여주고, 확인 체크를 해야 '처리
  완료'가 켜집니다. 사이드바로 ⑤를 건너뛴 경우도 여기서 잡습니다.
- **진행 중 취소**: 서버 응답을 기다리는 동안 뜨는 로딩 창에 '취소' 버튼이 있습니다. 누르면
  진행 중인 요청을 끊고 로딩 창을 닫으며, 그 단계에 그대로 남아 다시 시도할 수 있습니다.
  응답이 3분 넘게 없으면 자동으로 끊습니다(Render 서버 깨우기 약 1분, Claude OCR 최대 2분을
  고려한 시간). 서버가 이미 처리를 시작한 요청은 서버 쪽에서 끝까지 실행될 수 있어, 거래정보
  저장 중에 취소하고 다시 저장하면 거래 기록이 하나 더 남을 수 있습니다. Streamlit은 화면 오른쪽
  위의 실행 표시에 있는 'Stop'으로 멈춥니다.
- **처음으로 / 새 거래 시작**: 진행 중에는 제목 오른쪽에 '처음으로' 버튼이
  보입니다. 완료 전이면 한 번 확인한 뒤, 상태와 화면에 그려진 내용을 모두 지우고
  ①로 돌아갑니다.
- **② 재확정 시 초기화**: ②를 다시 확정하면 이후 단계의 분석·사유코드·법령·SWIFT
  결과를 모두 지웁니다.

### 공통 (Streamlit 포함)

- **④ 지급절차 판정 규칙**: 외국환거래규정(2026-01-01 시행 개정 반영) 금액 기준을 그대로
  비교합니다. 자세한 조문은 설계 문서 29절에 있습니다.

  | 구분 | 무증빙 처리 기준 |
  |---|---|
  | 자본거래(사후관리 대상) | 당행이 지정거래외국환은행이어야 합니다. 아니면 지정·변경이 먼저 필요합니다(제10-11조) |
  | 거주자 | 지정거래은행이 필요 없습니다. 은행·소액송금업자 등 전 기관 합산 연간 10만불까지 무증빙 가능합니다. 10만불을 넘어도 건당 5천불 이하는 1~2회까지 가능합니다(제4-3조①1호·2호가목) |
  | 비거주자·외국인거주자 | 당행이 지정거래외국환은행이면 연간 5만불까지 무증빙 가능합니다(제4-4조②). 지정은행이 아니거나 5만불을 넘으면 건당 5천불 이하만 1~2회까지 가능합니다 |

  한도(거주자 10만불, 그 외 5만불)를 넘고 건당 5천불도 넘으면 **무증빙을 골라도 증빙으로
  처리합니다.** 화면의 선택이 '증빙'으로 바뀌고 그 이유를 판정 위에 보여줍니다. 비거주자·외국인
  거주자의 증빙은 취득경위 입증서류라, 체크리스트 끝에 "자금 취득경위 입증서류(외국환거래규정
  제4-4조제1항)"를 붙입니다.

  한도를 넘거나 지정은행이 아닌 곳에서 건당 5천불 이하 예외로 처리하면, 판정 아래에
  "…1~2회까지 가능하지만, 그 이상 반복하면 국세청·관세청 제재 대상이 될 수 있습니다"
  안내를 보여줍니다. 비거주자 5천불 예외와 1~2회 기준은 규정 조문이 아니라 창구 실무
  기준을 따른 것이라 근거에 그렇게 표시합니다.

  **연간 누계 반영**: 무증빙으로 처리 가능한 판정대로 '처리 완료'하면 이번 송금액(USD)을
  거래에 남기고, 같은 고객(식별번호, 없으면 출금 계좌번호)의 다음 신청서부터 연간 누계액에
  더합니다. 고객 마스터(또는 미등록 고객의 해시 Mock) 값에 당행에서 올해 처리 완료한 무증빙
  송금 합계를 더하는 방식이라 원본 값은 바뀌지 않습니다. ④ 조회 정보에 "당행 처리 ○○ 포함",
  ⑥ 요약에 "처리 완료 시 연간 누계 +USD ○○", ⑦ 처리 로그에 "누계 +○○", ⑧ 고객 데이터의
  누계에 반영된 값이 보입니다. 증빙으로 처리한 송금은 더하지 않습니다. 건당 5천불 이하 예외로
  처리한 횟수도 세어, 같은 고객이 다시 예외로 처리하면 1~2회 안내 뒤에 "올해 이 예외로 이미
  ○회 처리했습니다"(2회 이상이면 증빙 처리 검토)를 덧붙입니다.

  필요서류 체크리스트는 판정을 따릅니다.
  - 무증빙 처리 가능 → 사유코드 기준 필요서류는 참고용(체크하지 않아도 진행)
  - 증빙(직접 선택 또는 한도 초과로 전환) → 사유코드 기준 필요서류 필수. 비거주자·외국인거주자는
    취득경위 입증서류도 필수
- **필요서류 체크리스트**: 사유코드 CSV의 예시가 아니라 RAG가 찾은 법령 원문과
  공식 서식에서만 만듭니다. 각 항목에 실제로 쓴 법령명과 조문을 표시하고, 포괄
  근거만 있으면 "부분 추출"로 안내합니다. '(요구 시)' 조건부 서류는 선택 사항이라 원문
  순서와 관계없이 맨 끝(판정이 붙인 취득경위 입증서류보다도 뒤)에 표시합니다.
- **SWIFT 조회 필수**: Streamlit 화면도 ⑤에서 지금 입력된 BIC로 조회해야 '다음'이
  켜지고, 등록되지 않은 BIC면 넘어갈 수 없습니다. ⑥은 SWIFT를 조회하지 않았으면 확인
  항목으로 표시하고, 등록되지 않은 BIC면 확인 체크를 해도 처리 완료를 막습니다.
- **⑥ 필요서류 판단 기준**: ④의 '다음' 버튼과 같습니다. 판정상 참고용인 서류와
  '(요구 시)' 조건부 서류는 체크하지 않아도 확인 항목으로 잡지 않습니다.
  사유코드를 확인하지 않고 ⑥으로 온 경우도 확인 항목으로 표시합니다.
- **사이드바 자유 이동**: 어느 단계든 바로 이동할 수 있습니다. 앞 단계 데이터가
  없으면 빈 화면을 보여줍니다. 완료 표시는 실제로 제출·확정한 단계 기준입니다.
- **⑦~⑩ 조회 화면**: 처리 로그, 고객 데이터, 사유코드, 지정목적코드는 순서와
  무관한 조회 화면입니다. 처리 로그의 "OCR 수정 내역"은 은행원이 ②에서 고친
  필드만 OCR 인식값과 확정값을 대조해 보여줍니다. 고객 데이터와 처리 로그의 OCR 수정
  내역은 식별번호·계좌번호를 마스킹합니다(원문은 관리자 수정 화면에서만 보입니다).
- **사유코드 후보의 유사도**: 확률이 아니라 임베딩 코사인 유사도(참고값)입니다.
  bge-m3는 사유코드 이름을 그대로 넣어도 70%대가 최고라, 실제 신청서 문장에서는
  50~60%대가 보통입니다. "키워드 일치"는 사유코드 키워드가 검색 문장에 글자
  그대로 들어 있는지를 뜻합니다. 검색 문장은 LLM이 정리한 정규화 목적과 송금 목적
  원문을 합친 것입니다(Streamlit은 LLM이 뽑은 핵심 키워드도 덧붙입니다).
- **Mock 표시**: 실제 데이터처럼 오해하지 않도록 Mock·샘플 데이터에 표시를 붙입니다.
  - ④ 고객 조회 정보: "Mock 데이터입니다(당행 등록 고객 마스터 100건 또는 식별정보 해시
    기반)" 안내. Mock 기준 연간 한도를 넘으면 "Mock 데이터 기준 연간 송금 한도를
    초과했습니다" 경고
  - ④ 관련 법령(`RAG_MODE=mock`): 조문 제목 뒤에 "· 샘플 데이터", 목록 아래에 시연용
    예시라는 안내
  - ⑧ 고객 데이터: 시연용 Mock 데이터라는 안내
  - 배포 화면은 사이드바에 "Mock/데모 데이터가 포함되어 있습니다" 경고를 항상 보여주고,
    샘플 조문에는 "샘플" 배지를 붙입니다.

---

## 7. 범위 밖 (구현하지 않음)

- 증빙서류 OCR / 자동 분류 / 자동 진위 판정 (실제 서류는 은행원이 직접 확인합니다)
- OCR/사유코드에 대한 자동 승인·거절, confidence 임계치 기반 자동 통과
- 임의의 숫자 가중치를 조합한 사유코드 점수식
- SWIFT/제재 데이터 조회만으로의 송금 가능 여부 자동 확정
- 실제 금융결제원 / 은행 Core DB / 신용정보원 연동 (Mock Service로 대체)

---

## 8. 보안

### 적용한 보안 조치

| 영역 | 조치 |
|---|---|
| API 키 | 모든 키는 Render 환경변수·`.env`로만 받고 코드·저장소에 넣지 않습니다(커밋 이력 전체 점검 완료). 한국은행 ECOS 키는 로그에서 가리고, 법령 API 키는 로그·캐시·벡터 metadata에 남기지 않습니다. |
| 스크립트 삽입(XSS) | 배포 화면은 사용자·OCR 값을 모두 HTML 이스케이프해서 넣습니다. Netlify에 CSP 헤더를 두어 스크립트는 자기 사이트 파일만, API 호출은 API 서버 주소로만 허용합니다. |
| SQL 인젝션 | 모든 DB 조회를 SQLAlchemy ORM 매개변수 방식으로 합니다. |
| 파일 업로드 | PDF·JPG·PNG만, 20MB 이하, 확장자와 파일 앞부분(매직 바이트)이 일치해야 받습니다. 파일명은 특수문자를 지우고, 배포 API는 OCR이 끝나면(실패해도) 서버에서 지웁니다. 로컬 Streamlit은 ② 원본 미리보기를 위해 `data/uploads/`에 보관합니다. |
| 관리자 기능 | `ADMIN_PASSWORD`로 로그인하면 HMAC 서명 토큰(1시간 만료)을 발급합니다. 암호·서명은 시간차 공격이 안 되는 방식으로 비교합니다. |
| 개인정보 저장 | 고객명·식별번호·계좌번호·수취인명·OCR 수정 내역을 DB에 AES-256-GCM으로 암호화해 저장합니다(`database/encryption.py`). 키(`PII_ENCRYPTION_KEY`)는 서버 환경변수에만 두고, 같은 고객 찾기는 HMAC 색인으로 합니다. 로그에는 식별번호 뒤 2자리만 남깁니다. |
| 개인정보 표시 | 인증 없이 열리는 조회 화면(⑦ 처리 로그의 OCR 수정 내역, ⑧ 고객 데이터)은 식별번호·계좌번호를 마스킹합니다. 원문은 관리자 수정 화면에서만 보입니다. |
| API 문서 | FastAPI 자동 문서(`/docs`, `/redoc`, `/openapi.json`)는 기본으로 끕니다. 로컬에서 볼 때만 `ENABLE_API_DOCS=true`로 켭니다. |
| 전송 구간 | Netlify·API 서버(AWS, Caddy) 모두 HTTPS이고, Netlify는 HSTS, `X-Frame-Options: DENY`, `nosniff` 헤더를 보냅니다. CORS는 `FRONTEND_ORIGINS`의 Netlify 주소만 허용합니다. |
| 의존성 | `pip-audit` 점검 결과 chromadb에 알려진 취약점 5건이 있으나, 모두 Chroma를 별도 서버로 띄워 HTTP API를 열 때 해당합니다. 이 프로젝트는 파일에 저장하는 내장 방식(`PersistentClient`)이라 해당하지 않습니다. |
| AI 판단 범위 | AI 결과는 참고 정보이고 사유코드·필요서류·송금 여부는 은행원이 확정합니다. 신청서 문장에 LLM을 속이는 내용이 들어가도 자동으로 승인되는 것은 없습니다. |

### 프로토타입의 한계와 실제 도입 시 방안

심사·시연용 공개 배포라 아래 세 가지는 의도적으로 단순하게 두었습니다. 실제 은행에
도입할 때는 은행의 기존 내부 인프라로 해결하는 영역입니다.

| 한계 | 지금 상태 | 실제 도입 시 |
|---|---|---|
| 업무 API 인증 | OCR·분석·거래 저장·처리 로그 API를 누구나 호출할 수 있습니다(관리자 수정만 인증). CORS는 브라우저만 제한하므로 호출 횟수 제한도 없습니다. | 은행 내부망 안에서만 서비스하고, 행내 SSO로 직원을 인증하며 역할별 권한과 접근 감사 로그를 둡니다. 게이트웨이에서 호출 횟수를 제한합니다. |
| 개인정보 저장 | 앱에서 개인정보 컬럼을 암호화하지만, 키는 서버 환경변수 하나이고 키 교체 기능이 없습니다. | 키를 은행 KMS·HSM에서 관리하고 정기 교체하거나, 은행의 DB 암호화 솔루션으로 옮깁니다. 보관 기간·파기 정책을 적용합니다. |
| 외부 AI 전송 | 신청서 이미지는 외부 Claude API(현재 SSAFY GMS 경유)로, 송금 목적 문장은 Ollama Cloud로 전송됩니다. | 은행 자체 AI 인프라(내부망에 설치한 OCR·LLM·임베딩 모델)를 씁니다. 모델 호출부는 환경변수로 교체할 수 있게 분리되어 있고, 로컬 Vision OCR(`OCR_MODE=vision`)과 로컬 Ollama LLM·임베딩으로 외부 전송 없이 돌리는 구성도 이미 지원합니다. |

내부망에 두는 것만으로 인증이 해결되지는 않습니다. 내부 직원이라도 담당 업무에
맞는 권한만 갖고 조회 기록이 남아야 하므로, 행내 SSO·권한 관리와 함께 적용합니다.

---

## 9. 알려진 제약

- **필요서류가 비어 있을 수 있습니다.** 규정이 "지급등의 사유와 금액을 입증하는
  서류"처럼 포괄적으로만 정한 경우 구체 서류명을 만들어내지 않고 부분 추출로
  표시합니다. 근거를 못 찾아도 예시 서류로 대체하지 않습니다.
- **Mock 모드의 필요서류는 샘플 규정 기준입니다.** 샘플 규정은 해외부동산만
  실제 조문처럼 서식명을 적어 두어 필요서류(부동산취득신고(수리)서)가 나오고,
  나머지 거래는 비어 있거나 부분 추출로 나올 수 있습니다. 실제 필요서류는 API
  모드에서 확인하세요.
- **OCR은 PDF 첫 페이지만 인식합니다.** 외화송금신청서는 1페이지에 필요한
  정보가 모두 있습니다. 여러 페이지면 화면에 경고를 표시합니다.
- **OCR이 스키마 밖 값을 돌려주면** 그 필드만 비우고 경고를 남깁니다. 은행원이
  ②에서 직접 입력합니다.
- **SWIFT 마스터는 31건뿐입니다.** 그 외 BIC는 "등록되지 않은 SWIFT Code"로
  나오고 ⑤에서 다음으로 넘어갈 수 없습니다(수취은행을 확인할 수 없으므로). 예시
  신청서 11건의 BIC는 모두 마스터에 있습니다(예시3·11은 수취은행 칸 대신 결제은행 칸에 적혀
  있어, OCR이 못 가져오면 ②에서 직접 입력). 제재 조회 흐름 시연용입니다.
- **업무 API는 인증 없이 호출됩니다.** 8절 "프로토타입의 한계"를 참고하세요.
- **사후관리 대상 여부는 근사값입니다.** 사유코드 마스터에 제10-11조 사후관리 대상 표시가
  없어, 사유코드 분류가 "자본거래"인지로 판단합니다. 규정상 무증빙 예외는 신고가 필요 없는
  거래에만 적용되지만, 지금 판정은 자본거래라도 당행이 지정은행이면 금액 기준으로만 봅니다.
  실제 해당 여부는 은행원이 확인합니다.
- **비거주자 건당 5천불 예외와 1~2회 기준은 창구 실무 기준입니다.** 규정 조문(제4-4조)에는
  없는 기준이라 판정 근거에 "창구 기준"으로 표시합니다.
- **연간 누계에는 당행에서 처리한 송금만 더합니다.** 실제로는 해외송금 통합관리시스템이 다른
  은행·소액송금업자의 무증빙 송금까지 합산하지만, 프로토타입은 그 조회를 고객 마스터 Mock
  값으로 대신하고 당행 처리분만 더합니다. 같은 예시 신청서를 같은 고객으로 여러 번 처리하면
  누계가 늘어 판정이 달라집니다(예: 예시1은 두 번째부터 증빙으로 전환). DB를 새로 만들면
  처음 값으로 돌아갑니다.
- **Mock 해시 임베딩은 의미 검색만큼 정확하지 않습니다.** 검색 품질은
  `LLM_MODE=live`에서 확인하세요.
- **가상환경을 만든 뒤 프로젝트 폴더 이름을 바꾸면** `fixar/bin/streamlit`,
  `pytest` 같은 실행 파일이 깨집니다(첫 줄에 절대경로가 들어 있음). `fixar/`를
  지우고 셋업 스크립트를 다시 실행하세요.
- **콘솔 한글이 깨지면** 터미널 인코딩을 UTF-8로 바꾸세요(Windows `chcp 65001`).
- **② 원본 미리보기에 PDF가 안 뜨면** 크롬의 "PDF 파일은 항상 다운로드" 설정
  (`chrome://settings/content/pdfDocuments`)을 끄세요. 브라우저 설정이라 코드로
  우회할 수 없습니다.

---

## 10. 배포 운영 메모

> **AWS로 이전**: 콜드 스타트, 무료 DB 만료, 고정 IP 문제를 없애려고 API 서버와 DB를
> AWS(EC2 + RDS, 서울 리전)로 옮겼습니다. 설치·갱신 방법은 [`deploy/aws/README.md`](deploy/aws/README.md)에
> 있습니다. Render 구성은 되돌릴 때를 대비해 일시 중지 상태로 남겨 둡니다.

### 구성과 주소

| 구성 | 주소 | 배포 |
|---|---|---|
| 화면 (Netlify) | https://fixar-fx-regtech.netlify.app | 크레딧을 아끼려고 자동 빌드를 멈춰 두었습니다. 수정이 모이면 Netlify 대시보드에서 수동 배포합니다 |
| API (AWS EC2 `fixar-api`) | https://fixar-api.duckdns.org | master 머지 후 서버에서 `bash /opt/fixar/app/deploy/aws/update.sh` |
| DB (AWS RDS `fixar-db`) | EC2에서만 접속 | PostgreSQL, 저장 데이터 암호화 |
| (예비) API·DB (Render) | https://fixar-api-pg9a.onrender.com | 일시 중지. 되돌릴 때만 다시 켭니다 |

- 화면이 부르는 API 주소는 `netlify/config.js`에 있습니다.
- AWS 서버의 환경변수는 `/etc/fixar/fixar.env`에 있습니다(아래 Render 표와 같은 변수).
- Render 빌드는 `pip install -r requirements-render.txt && python -m database.seed`,
  상태 확인은 `/api/health`입니다.

### Render 환경변수

키 값은 Render 대시보드(fixar-api > Environment)에만 넣습니다. 코드, `.env.example`,
제출용 ZIP에는 넣지 않습니다. 목록은 `render.yaml`과 같습니다.

| 변수 | 용도 |
|---|---|
| `LLM_MODE`, `OCR_MODE`, `RAG_MODE` | 실행 모드 (`live` / `claude` / `api`) |
| `OLLAMA_API_KEY` | LLM 거래 문맥 분석 (Ollama Cloud) |
| `CLAUDE_OCR_API_KEY`, `CLAUDE_OCR_BASE_URL`, `CLAUDE_OCR_AUTH_HEADER` | OCR (Claude) |
| `CLOUDFLARE_EMBED_ACCOUNT_ID`, `CLOUDFLARE_EMBED_API_TOKEN` | 임베딩 (Cloudflare) |
| `LAW_API_KEY` | 법령 원문 (국가법령정보 API) |
| `BOK_ECOS_API_KEY` | ④ 미화 환산 (한국은행 ECOS) |
| `DATABASE_URL` | PostgreSQL (Blueprint가 자동 연결) |
| `FRONTEND_ORIGINS` | CORS 허용 주소 (Netlify 주소) |
| `ADMIN_PASSWORD`, `ADMIN_TOKEN_SECRET` | 관리자 수정 화면 로그인 |
| `PII_ENCRYPTION_KEY` | 개인정보 DB 암호화 키(자동 생성). 잃으면 암호화된 개인정보를 되살릴 수 없습니다 |
| `ENABLE_API_DOCS` | (선택) `true`면 `/docs` API 문서를 켭니다. 배포판에서는 넣지 않습니다 |
| `PYTHON_VERSION` | 빌드용 Python (3.11.11) |

값을 바꾸고 저장하면 Render가 다시 배포합니다.

### OCR 키 전환 (GMS → Anthropic)

테스트 기간에는 SSAFY GMS 키를 쓰고, 제출 시에는 본인 Anthropic 키로 바꿉니다.

1. [Claude Console](https://platform.claude.com)에서 API 키를 발급하고 크레딧을
   충전합니다. Claude 구독(Pro/Max)과 API는 결제가 따로입니다.
2. Render에서 `CLAUDE_OCR_API_KEY`를 새 키(`sk-ant-...`)로 바꾸고
   `CLAUDE_OCR_BASE_URL`을 지웁니다. `CLAUDE_OCR_AUTH_HEADER`는 `x-api-key` 그대로 둡니다.
3. 재배포가 끝나면 신청서 하나로 OCR이 되는지 확인합니다.

### 외부 서비스 한도와 확인 방법

| 서비스 | 확인 위치 | 한도·주의 |
|---|---|---|
| Cloudflare Workers AI | dash.cloudflare.com > AI > Workers AI | Free 플랜은 하루 10,000 Neurons, 매일 09:00(KST)에 초기화. 넘어도 과금 없이 그날 호출만 거절되고 해시 임베딩으로 폴백(검색 정확도 저하) |
| Anthropic (OCR) | platform.claude.com > Usage | 충전한 크레딧만큼 사용 |
| Netlify | app.netlify.com > 팀 > Usage | 무료 플랜은 월 300크레딧. 운영 배포 1회에 15크레딧, 전송량 1GB에 20크레딧(하나체 폰트 때문에 첫 방문 1명당 약 40MB) |
| Render 웹 서비스 | Render 대시보드 | 무료 플랜은 15분 동안 요청이 없으면 잠들고, 첫 요청 때 깨어나느라 1분 안팎 걸림. 배포는 크레딧이 아니라 월 빌드 500분에서 차감(Workspace Settings > Billing) |
| Render PostgreSQL | Render 대시보드 > fixar-db | 무료 DB는 만든 날부터 30일 뒤 만료되고, 14일 안에 유료로 올리지 않으면 데이터와 함께 삭제됨. 발표·심사 기간이 만료일 안에 드는지 확인 |
| 국가법령정보 API | open.law.go.kr 마이페이지 | IP 화이트리스트(2.4절). 등록 IP가 어긋나면 법령 검색 실패 |

- Cloudflare 사용량은 대부분 서버가 깨어난 뒤 법령 원문을 다시 색인할 때 나옵니다.
  무료 서버는 디스크가 유지되지 않아 재시작마다 `data/law_api_cache/`,
  `data/chroma/`를 새로 만듭니다.
- 발표 전에는 사이트를 한 번 열어 서버를 미리 깨워 두세요.

### DB 새로 만들기 (만료 대비, 제출 전 초기화)

무료 DB가 만료되기 전이나, 테스트 중에 쌓인 거래 기록을 비우고 싶을 때 DB를 새로 만듭니다.
사유코드·고객·SWIFT 마스터는 배포할 때 `python -m database.seed`가 CSV에서 다시 채우고,
지정목적코드는 서버가 켜질 때 채웁니다. ⑦ 처리 로그의 거래 기록, 거래로 쌓인 연간 누계,
관리자 화면에서 고친 마스터 데이터는 사라집니다.

1. Render 대시보드에서 기존 PostgreSQL `fixar-db`를 삭제합니다(Settings > Delete).
2. Blueprints > 이 저장소의 Blueprint > Manual Sync를 누릅니다. `render.yaml`의 `fixar-db`가
   새로 만들어지고 `fixar-api`의 `DATABASE_URL`에 연결됩니다.
3. `fixar-api`를 다시 배포합니다(Manual Deploy).
4. 배포 사이트의 ⑧ 고객 데이터·⑨ 사유코드에 100건씩 보이고 ⑦ 처리 로그가 비어 있는지 확인합니다.

2에서 DB가 생기지 않으면 PostgreSQL을 직접 만들고(웹 서비스와 같은 리전), `fixar-api` >
Environment의 `DATABASE_URL`을 새 DB의 Internal Database URL로 바꾼 뒤 다시 배포합니다.

### 배포 후 확인

1. Render 로그에서 법령 동기화 결과를 확인합니다.
   ```
   국가법령정보 API 동기화: 외국환거래법 조문=37 별표/서식=0
   국가법령정보 API 동기화: 외국환거래법 시행령 조문=66 별표/서식=5
   국가법령정보 API 동기화: 외국환거래규정 조문=208 별표/서식=52
   ```
2. 사이드바 모드 표시가 LLM `gpt-oss:120b-cloud (Ollama)`, OCR `claude-opus-4-8
   (Claude)`, RAG `@cf/baai/bge-m3 (Cloudflare) + ChromaDB (API)`, 환율 `한국은행 ECOS
   매매기준율`인지 봅니다. RAG가 해시 임베딩으로 나오면 Cloudflare 키와 사용량을
   확인합니다.
3. 실제 신청서 한 장으로 ①~⑥을 끝까지 진행합니다. 해외부동산이면 ④ 필요서류에
   부동산취득신고(수리)서와 서식 첨부서류(부동산매매계약서 등)가 나오는지, USD가
   아닌 신청서라면 무증빙을 골라 환산 결과가 나오는지 봅니다.
4. 새 화면이 안 보이면 `Ctrl+Shift+R`로 강력 새로고침합니다. `netlify/_headers`가
   js/css를 `no-cache`로 두어 보통은 바로 반영됩니다.

### 문제 해결

| 증상 | 확인할 것 |
|---|---|
| ④ 법령·필요서류 검색이 계속 실패 | 국가법령정보 API IP 화이트리스트, `LAW_API_KEY` |
| 필요서류에 서식 첨부서류가 안 붙음 | Render 로그의 `별표/서식=` 숫자, "서식 파일을 읽지 못했습니다" 경고 |
| RAG 표시가 해시 임베딩 | Cloudflare 토큰·Account ID, 오늘 사용량 |
| OCR 오류 | `CLAUDE_OCR_*` 값, GMS 토큰 잔량 또는 Anthropic 크레딧 |
| ④ "미화 자동 환산 실패" | `BOK_ECOS_API_KEY`, 화면에 나온 ECOS 오류 코드 |
| 화면은 뜨는데 모든 요청 실패 | `FRONTEND_ORIGINS`가 Netlify 주소와 같은지, Render 서버가 깨어났는지. Render 주소를 바꿨다면 `netlify/config.js`와 `netlify/_headers`의 CSP `connect-src`도 같이 바꿨는지 |
| Render 빌드 실패 | Render 빌드 로그. DB가 만료됐으면 `DATABASE_URL` 연결 실패로 시딩 단계에서 멈춤 |
