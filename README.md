# FIXAR (ForeIgn eXchange AI for RegTech) - 외환거래 업무 지원 AI 시스템 (프로토타입)

은행 창구 직원의 외환거래 업무를 지원하는 Streamlit 프로토타입입니다.

고객이 수기로 작성한 외화송금신청서를 OCR로 구조화하고, 은행원이 결과를
확인/수정한 뒤, Ollama LLM 문맥 분석 → 사유코드 검색 → 국가법령정보센터 PDF
기반 RAG → SWIFT/제재 DB 조회까지 이어지는 업무 흐름을 시연합니다.

> 이 시스템은 은행원의 업무를 **지원**하는 도구입니다. AI가 법률적 최종
> 판단이나 실제 송금 승인 여부를 자동으로 결정하지 않으며, 모든 최종 확인은
> 은행원이 수행합니다.

---

## 1. 빠른 시작 (API Key / Ollama 없이도 동작)

두 스크립트 모두 동일한 절차를 처리합니다: `project/` 가상환경 생성 →
`requirements.txt` 설치(PaddleOCR 포함) → `.env` 생성 → 로컬 Ollama 설치
확인(없으면 설치 여부를 물어봄) → 임베딩 모델(`bge-m3`) pull → DB
초기화/시딩까지 한 번에 처리합니다.

> **파이썬 버전**: 이 저장소는 특정 Python 버전을 강제로 고정하지 않습니다
> (`pyproject.toml`/`.python-version` 없음). 아래 스크립트는 그냥 PATH에 있는
> `python`(Windows) 또는 `python3`(macOS/Linux) 명령을 그대로 써서 `project/`
> 가상환경을 만듭니다. 이 세션에서는 macOS + **Python 3.13.13**으로 전체
> 플로우(PaddleOCR 실기 인식 + Ollama Live + 실제 법령 PDF RAG)까지 정상
> 동작하는 것을 확인했습니다 - 다만 강제된 버전은 아니므로, 사용하시는
> Python이 너무 오래된 버전(3.9 이하 등)이면 문제가 생길 수 있습니다. 미리
> `python3 --version`으로 확인해주세요(3.10 이상 권장).

### Windows - 원클릭 셋업 (권장)

```powershell
.\setup.ps1
```

- Ollama 설치를 건너뛰려면: `.\setup.ps1 -SkipOllama`
- 모든 확인 프롬프트 없이 바로 진행하려면: `.\setup.ps1 -Yes`

### macOS/Linux - 원클릭 셋업 (권장)

```bash
chmod +x setup.sh   # 최초 1회만
./setup.sh
```

- Ollama 설치를 건너뛰려면: `./setup.sh --skip-ollama`
- 모든 확인 프롬프트 없이 바로 진행하려면: `./setup.sh --yes`

`setup.ps1`을 macOS/Linux용 Bash로 그대로 옮긴 스크립트입니다 - 가상환경
경로만 `project/bin/...`로 다르고 나머지 단계는 동일합니다. Ollama가 없으면
[공식 설치 스크립트](https://ollama.com/install.sh)를 실행할지 물어보고,
pull 전에 로컬 Ollama 서버(`ollama serve`)가 안 떠 있으면 백그라운드로 잠깐
띄워줍니다.

(Ollama는 Python 패키지가 아니라 백그라운드 서비스가 딸린 시스템 프로그램이라
`requirements.txt`/pip로는 설치할 수 없어, 스크립트가 공식 설치 스크립트를
별도로 실행합니다. Ollama 없이도 앱은 Mock 모드로 정상 동작합니다.)

### 수동 설치 (직접 단계별로 제어하고 싶을 때)

```bash
python -m venv project
project\Scripts\activate       # Windows (PowerShell 실행 정책 오류가 나면 아래 "직접 실행" 참고)
# source project/bin/activate  # macOS/Linux

pip install -r requirements.txt

copy .env.example .env         # Windows (또는 cp .env.example .env)

python -m database.seed        # 사유코드 100건 + SWIFT 마스터 데이터 적재

streamlit run app.py
```

가상환경 폴더명은 `project` 로 통일했습니다 (활성화 없이 바로 실행하려면
`project\Scripts\streamlit.exe run app.py`(Windows) 또는
`project/bin/streamlit run app.py`(macOS/Linux)처럼 실행 파일을 직접
호출해도 됩니다 - Windows PowerShell 실행 정책 때문에 `activate.ps1`이
막힐 때 특히 유용합니다).

브라우저에서 `http://localhost:8501` 로 접속합니다. `.env`의 기본값
(`LLM_MODE=mock`, `OCR_MODE=mock`, `RAG_MODE=mock`)만으로 Ollama/PDF 없이
전체 업무 흐름을 처음부터 끝까지 시연할 수 있습니다.

데모 시 업로드 파일명에 다음 키워드를 포함하면 Mock OCR이 다른 시나리오를
보여줍니다 (파일명 어디에 포함되어도 됩니다):

| 파일명 키워드 | 시나리오 |
|---|---|
| (키워드 없음) | 해외부동산 취득 (홍길동) |
| `study` / `유학` | 해외유학비 (김유학) |
| `trade` / `무역` | 물품수입대금 (중국 거래처) |
| `sanction` / `제재` | 제재 데이터 등재 은행 케이스 (러시아) |

### git clone으로 받은 팀원은 바로 실행되나요?

**네, 바로 실행은 됩니다 - 단, Mock 위주 상태로 시작합니다.** 아래 두 가지는
`.gitignore`에 걸려있어 저장소에 포함되지 않고, 각자 로컬에서 준비해야 합니다.
(하나체 폰트는 `static/fonts/`에 TTF 6종이 저장소에 커밋되어 있어 git
clone만 하면 자동으로 딸려옵니다 - 별도로 구할 필요 없습니다.)

| 빠지는 것 | 이유 | 없으면 어떻게 되나 |
|---|---|---|
| `.env` | 개인 Ollama Cloud API 키 등 민감정보가 들어있음 | `.env.example`의 기본값(`LLM_MODE=mock`, `OCR_MODE=mock`, `RAG_MODE=mock`)으로 동작 - **앱 자체는 정상 실행됨** |
| `project/` 가상환경 | 애초에 커밋 대상이 아님 | `setup.ps1`/`setup.sh` 또는 수동 설치로 각자 생성 |

> **하나체(Hana2) 폰트 라이선스**: 개인/기업 모두 상업적 용도로 무료
> 사용을 허용하며, 배포되는 형태 그대로 쓰는 한(수정·재판매·CI/BI 제작
> 금지) 재배포 제한이 없어 `static/fonts/*.ttf`를 저장소에 그대로
> 커밋해뒀습니다.

**작성자(이 프로젝트를 처음 만든 사람)와 완전히 동일한 상태**(PaddleOCR 실제
인식 + Ollama Cloud LLM + 로컬 bge-m3 임베딩)로 맞추려면, `copy
.env.example .env` 후 본인의 Ollama 설정/API 키를 채워주세요(`OCR_MODE=paddle`,
`LLM_MODE=live`, `OLLAMA_BASE_URL`/`OLLAMA_MODEL`/`OLLAMA_API_KEY` 등 - 자세한
값은 "2. 실행 모드" 섹션 참고). 하나체는 이미 저장소에 포함되어 있어 별도
작업이 필요 없습니다.

이걸 안 해도 **Mock 모드로 전체 업무 흐름(OCR→분석→사유코드→법령→SWIFT→요약)
을 처음부터 끝까지 시연하는 데는 전혀 문제가 없습니다.**

---

## 2. 실행 모드 (.env)

`.env.example` 참고. 세 가지 모드를 독립적으로 켜고 끌 수 있습니다.

| 변수 | 값 | 설명 |
|---|---|---|
| `LLM_MODE` | `mock` (기본) / `live` | `live`면 Ollama로 거래 문맥 분석 + 사유코드/RAG 임베딩까지 수행 |
| `OCR_MODE` | `mock` (기본) / `paddle` / `vision` | 아래 "OCR 모드" 참고 |
| `RAG_MODE` | `mock` (기본) / `pdf` | `pdf`면 `data/regulations/`의 실제 PDF를 색인 |

### OCR 모드

| 모드 | 방식 | 지원 파일 | 비고 |
|---|---|---|---|
| `mock` | 파일명 키워드로 고정된 시나리오 반환 | 무관 | 아무 설치 없이 바로 시연 가능 |
| `vision` **(권장)** | Ollama Vision(멀티모달 LLM)이 이미지에서 직접 구조화된 JSON 추출 | JPG/PNG | Ollama + Vision 모델(`qwen2.5vl` 권장) 설치 필요. 아래 실측 비교 참고 |
| `paddle` | PaddleOCR로 실제 텍스트 인식 후 규칙 기반으로 필드 매핑 | JPG/PNG/PDF | `requirements.txt`에 포함되어 `pip install`만으로 사용 가능(Ollama 불필요). 최초 실행 시 모델 가중치(수백MB)를 자동 다운로드합니다(인터넷 필요) |

**실제 손글씨 신청서 예시(`data/forms/`)로 두 실사용 모드를 직접
비교했습니다:**

| 모드 | 소요 시간 | 정확도 |
|---|---|---|
| `paddle` | 약 5분(2480×3507px 이미지 1장 기준) | 라벨이 밀집된 레이아웃에서 다수 필드가 깨짐(성명·목적 등) |
| `vision` (`qwen2.5vl`) | 약 17초 | 이름·주민번호·계좌번호·SWIFT·금액 등 거의 전부 정확히 추출 |
| `vision` (`llava`) | 약 29초 | ❌ 이미지를 읽지 않고 프롬프트의 필드 설명 문구를 그대로 베낌 - **사용 비권장** |

`paddle` 모드는 신청서 레이아웃을 이해하는 게 아니라 "성명/SWIFT/금액"
같은 라벨 주변 텍스트를 규칙으로 찾는 방식이라, 라벨이 밀집된 실제 서식
에서는 부정확합니다. `vision` 모드는 모델이 이미지 전체를 한 번에
이해해서 JSON을 바로 뽑아내므로 이런 문제가 없지만, **모델 자체의
성능 차이가 결과에 큰 영향을 줍니다** - 작고 영어 위주로 학습된 모델
(`llava`)은 한글이 섞인 조밀한 문서에서 거의 못 씁니다.

두 모드 모두 인식이 틀리거나 비어 있는 필드는 OCR 결과 확인 화면에서
은행원이 직접 채우거나 고치면 됩니다(원래 그 화면의 목적입니다).

> **Windows 참고**: 이 프로젝트를 확인한 환경(Windows CPU)에서는 PaddleOCR의
> oneDNN 가속 경로가 일부 모델 조합에서 크래시하는 문제가 있어
> (`NotImplementedError: ConvertPirAttribute2RuntimeAttribute...`),
> `services/ocr/paddle_ocr.py`에서 `enable_mkldnn=False`로 우회 처리했습니다.

세 모드는 서로 섞어 쓸 수 있습니다 (예: OCR은 Mock, LLM은 실제 Ollama).

### Ollama 설정 (LLM_MODE=live / OCR_MODE=vision)

로컬 Ollama와 Ollama Cloud를 섞어 쓸 수 있습니다 - 예: LLM은 Cloud의 대형
모델, 임베딩은 로컬의 경량 모델. LLM용과 임베딩용 접속 정보는 완전히 분리
되어 있습니다.

**LLM 분석 (`OLLAMA_BASE_URL` / `OLLAMA_MODEL` / `OLLAMA_API_KEY`)**

- 로컬: `ollama pull llama3.1` 등 설치 후 `OLLAMA_BASE_URL=http://localhost:11434`,
  `OLLAMA_API_KEY`는 비워둠
- Ollama Cloud: `OLLAMA_BASE_URL=https://ollama.com`, `OLLAMA_MODEL=<모델>-cloud`
  (예: `gpt-oss:120b-cloud`), `OLLAMA_API_KEY=<발급받은 키>`

**임베딩 - 사유코드/RAG 검색 (`OLLAMA_EMBED_BASE_URL` / `OLLAMA_EMBED_MODEL` / `OLLAMA_EMBED_API_KEY`)**

- Ollama Cloud는 임베딩 모델을 제공하지 않으므로(대형 채팅 모델 전용
  서비스), 임베딩은 보통 **로컬 Ollama**를 사용합니다.
- 다국어(한국어 포함) 검색 품질이 좋은 `bge-m3`를 권장합니다:
  ```bash
  ollama pull bge-m3
  ```
- 비워두면 위 LLM용 접속 정보(`OLLAMA_BASE_URL`/`OLLAMA_API_KEY`)를 그대로
  씁니다.

**Vision OCR (`OLLAMA_VISION_MODEL`, `OCR_MODE=vision`일 때만)**

```bash
ollama pull qwen2.5vl
```

`llava`도 선택은 가능하지만, 실제 한글 손글씨 서식으로 검증한 결과
이미지를 제대로 읽지 못하고 프롬프트의 필드 설명 문구를 그대로 베끼는
문제가 있어 **권장하지 않습니다**(위 "OCR 모드" 실측 비교 참고).

Ollama(로컬/Cloud 모두) 연결이 실패하면 LLM 분석은 화면에 오류 메시지가
표시되고, 임베딩(사유코드/RAG 검색)은 자동으로 경량 해시 기반 임베딩으로
폴백하여 검색 파이프라인 자체는 계속 동작합니다 (정확도는 낮아질 수
있습니다).

### RAG용 국가법령정보센터 PDF 등록 (RAG_MODE=pdf)

[국가법령정보센터](https://www.law.go.kr)에서 내려받은 외국환거래법령 PDF를
`data/regulations/` 에 넣고 `.env`의 `RAG_MODE=pdf` 로 변경하면, 다음 인덱싱
시 해당 PDF들을 자동으로 읽어 Chunking → Embedding → Vector DB 색인을
수행합니다. 자세한 내용은 [`data/regulations/README.md`](data/regulations/README.md)
참고.

PDF가 없거나 `RAG_MODE=mock`인 경우, 시스템은 시연용 **샘플 규정 텍스트**로
RAG 파이프라인 자체는 그대로 보여주되 화면에 "🧪 샘플 데이터"로 명확히
표시합니다. 샘플 데이터는 실제 법령 원문이 아닙니다.

---

## 3. DB 초기화 / 재적재

SQLite 파일(`data/fx_remittance.db`)을 사용하며, 최초 실행 시 `app.py`가
자동으로 테이블을 생성합니다. 사유코드/SWIFT Mock 데이터는 아래 명령으로
적재합니다 (이미 데이터가 있으면 건너뜁니다).

```bash
python -m database.seed            # 최초 1회 (또는 데이터가 비어있을 때)
python -m database.seed --reset    # 기존 데이터를 지우고 CSV로 다시 적재
```

사유코드/SWIFT 원본 데이터는 코드가 아닌 `data/reason_codes.csv`,
`data/swift_sanction_master.csv` 에서 관리합니다. `data/reason_codes.csv`는
`data/generate_reason_codes.py` 로 생성된 약 100건의 테스트용 사유코드입니다
(실제 은행 사유코드 체계가 아닌 프로토타입 시연용 데이터입니다).

`data/swift_sanction_master.csv`(총 109,037건)는 두 부분으로 구성됩니다.

- **수기 큐레이션 29건** (파일 상단): 데모 시나리오용으로 직접 작성한
  데이터로, 정상 은행 23건과 제재 은행 6건(러시아 2·이란 2·북한·쿠바,
  OFAC/UN 제재 케이스)이 예상 소요시간·처리 유의사항까지 채워져 있습니다.
  `services/ocr/mock_ocr.py` 데모 시나리오, `tests/test_swift.py`,
  `tests/test_integration_flow.py`가 이 데이터를 사용합니다.
- **외부 SWIFT/BIC 데이터 109,008건** (파일 나머지): 공개 저장소
  [`maranemil/swift-bic-codes-allinone`](https://github.com/maranemil/swift-bic-codes-allinone)의
  `AllCountries_v1` 데이터(232개국)를 가져와, BIC 코드에서 직접 국가코드를
  재계산하고(원본 CSV의 국가 컬럼은 스크래핑 오류로 신뢰할 수 없어 사용하지
  않음 - 전체 행의 약 37%에서 국가 컬럼이 실제 코드가 가리키는 국가와
  달랐음) 코드 기준 중복 2.5만여 건을 제거해 적재했습니다. **이 부분은
  은행명/국가만 채워져 있고 `is_sanctioned`는 전부 `false`,
  `estimated_days`/`handling_note`는 비어 있습니다 - 실제 제재 여부를
  스크리닝한 데이터가 아니므로 제재 판단 근거로 쓰면 안 됩니다.** 예를
  들어 러시아(RU) 은행만 2,691건, 이란(IR) 330건이 이 안에 섞여 있지만
  전부 `is_sanctioned=false`로, 실제로 제재 대상인지 여부와 무관하게
  일괄 "정상"으로 조회됩니다 - 큐레이션 6건(위 목록)을 정확히 조회할 때만
  제재 경고가 뜹니다. 원본 저장소는 출처가 명확한 라이선스 표기가 없고
  스냅샷도 2019년 기준으로 오래되었으므로, 실제 은행 정보와 다를 수
  있습니다(시연/조회 UX 확인용으로만 사용).

8자리 BIC로 조회하면(Branch Code 미포함) `services/swift/service.py`가
한 은행의 여러 지점 중 관례상 본점을 뜻하는 `XXX` Branch Code를 우선
매칭하고, 없으면 등재된 지점 중 하나로 폴백합니다.

사유코드/RAG의 Vector 인덱스(Chroma, `data/chroma/`)는 화면에서 검색이 처음
호출될 때 자동으로 생성됩니다. DB를 재적재한 뒤에는 아래로 강제 재색인할 수
있습니다.

```bash
python -c "from services.reason_code.mapper import ReasonCodeMapper; ReasonCodeMapper().build_index(force=True)"
python -c "from rag.retriever import RagRetriever; RagRetriever().build_index(force=True)"
```

> 임베딩 백엔드(Mock 해시 ↔ Ollama)를 바꾸면(=`.env`의 `LLM_MODE` 변경) 벡터
> 차원이 달라지므로 위 명령으로 재색인해야 합니다.

---

## 4. 테스트

```bash
pytest
```

`tests/conftest.py`가 세션 시작 시 DB 시딩을 보장하며, RAG 재색인처럼 SQL을
지우고 다시 쓰는 테스트는 격리된 임시 SQLite DB를 사용해 실제 개발 DB
(`data/fx_remittance.db`)를 건드리지 않습니다.

| 파일 | 범위 |
|---|---|
| `tests/test_ocr.py` | Mock OCR 정상/누락/오인식 필드, 체크박스형 필드, SWIFT 인식, 은행원 수정 |
| `tests/test_paddle_ocr.py` | PaddleOCR 텍스트→필드 매핑 규칙(성명/SWIFT/금액/법인 판별), 미지원 파일 형식 |
| `tests/test_llm.py` | Mock LLM 거래 문맥 구조화 (부동산/유학/무역/기타) |
| `tests/test_reason_code.py` | 사유코드 Vector Search (명확/유사 목적, 복수 후보, 매칭 없음) |
| `tests/test_rag.py` | Chunking, PDF 로더, 법령/조문 검색, 검색 없음, PDF 출처·페이지 표시 |
| `tests/test_swift.py` | 정상/제재 은행, 8자리/11자리 BIC, 미등록 SWIFT |
| `tests/test_integration_flow.py` | OCR→확정→분석→사유코드→RAG→SWIFT 전체 흐름 |

---

## 5. 프로젝트 구조

팀 작업 분담에 맞춰 **RAG(`rag/`)와 프론트엔드(`frontend/`)를 프로젝트 최상위
디렉토리로 분리**했습니다 - 원래 각각 `services/rag/`, `ui/` 안에 있던
것을 그대로 옮긴 것으로, 파일 내용이나 동작은 바뀌지 않았습니다(내부 import
경로만 `services.rag.*` → `rag.*`, `ui.*` → `frontend.*`로 갱신).

```text
app.py                      # Streamlit 진입점 (Wizard 라우팅)
setup.ps1                   # 원클릭 셋업 - Windows (pip install + Ollama 설치 확인 + 모델 pull + DB seed)
setup.sh                    # 원클릭 셋업 - macOS/Linux (setup.ps1과 동일한 절차)
config/settings.py          # 환경변수 기반 전역 설정
database/                   # SQLAlchemy 모델·연결·시딩
schemas/                    # Pydantic 데이터 구조 (고객/거래/사유코드/SWIFT/분석)
rag/                        # [팀 담당: RAG] PDF 로더 · Chunker · Embedder · Retriever
services/
  ollama_client.py          # LLM·임베딩 공용 Ollama Client 헬퍼 (로컬/Cloud, API Key)
  embedding_client.py       # 사유코드·RAG 공용 Embedding 클라이언트
  ocr/                      # OCR Service (Mock / PaddleOCR / Ollama Vision)
  llm/                      # LLM Service (Mock / Ollama)
  reason_code/              # 사유코드 Vector Search
  swift/                    # SWIFT SQL 조회
  system_lookup/            # Mock System Lookup (금융결제원/Core DB/신용정보원 가정)
data/                       # Mock 데이터(CSV), RAG 원문 PDF, SQLite, Chroma 인덱스, 참고용 실제 서식(forms/)
static/fonts/                # 하나체(Hana2) TTF 6종 - .streamlit/config.toml의 [[theme.fontFaces]]가 참조
frontend/                   # [팀 담당: 프론트엔드] Streamlit 화면
  theme.py                  # 디자인 테마 (네이비 사이드바 + 화이트 카드)
  upload.py / ocr_result.py / transaction_analysis.py / regulation.py / swift.py / summary.py
tests/                      # pytest
```

> `rag/`는 `services/` 바깥에 있지만 여전히 일반 Python 패키지라서
> `from rag.retriever import RagRetriever`처럼 그냥 임포트하면 됩니다.
> 마찬가지로 `frontend/`도 `from frontend import theme`처럼 씁니다.
> `services/embedding_client.py`(임베딩 공용 클라이언트)와
> `services/reason_code/`(사유코드 검색)는 RAG 전용이 아니라 다른
> 서비스와도 공유되는 인프라라 `rag/`로 옮기지 않고 그대로 뒀습니다.

---

## 6. 화면 흐름의 은행원 확인 장치

Wizard가 다음 단계로 넘어가거나 처리를 완료할 때, 은행원의 확인을 실제로
강제하는 장치를 화면에 넣어두었습니다.

- **필요서류 체크리스트**: 하나라도 체크하지 않으면 "다음 → SWIFT 조회"
  버튼이 비활성화됩니다.
- **최종 처리 완료**: SWIFT 조회 결과가 제재 데이터 등재 은행이거나 필요서류
  체크가 남아있으면, "위 사항을 확인했으며..." 체크박스를 직접 눌러야만
  "✅ 처리 완료" 버튼이 활성화됩니다(자동으로 막지는 않고, 은행원이 명시적으로
  확인하도록 요구합니다 - 섹션 6의 "자동 확정하지 않음" 원칙과 일치).
- **SWIFT 재조회 강제**: SWIFT BIC를 조회한 뒤 입력값을 다시 수정하면, 새로
  조회하기 전까지는 "다음" 버튼이 비활성화됩니다(이전 코드의 결과가 화면에
  남아있는 상태로 다음 단계로 넘어가는 것을 방지).
- **OCR 데이터 재확정 시 이후 단계 초기화**: 사이드바로 되돌아가 OCR 결과를
  고쳐서 다시 제출하면, 이전에 만들어진 AI 분석/사유코드/법령 검색/SWIFT
  조회 결과가 전부 초기화됩니다 - 수정 전 데이터를 기준으로 만들어진 참고
  정보가 수정 후 화면에 그대로 남아있지 않도록 합니다.
- **Mock 시스템 조회 데이터 라벨링**: 신용정보원/금융결제원 연동을 흉내 낸
  Mock 데이터(`services/system_lookup/mock_service.py`)는 "🧪 Mock 데이터"로
  명확히 표시됩니다 - 실제 신용정보 조회 결과처럼 보이지 않도록 하기
  위함입니다.
- **임베딩 폴백 표시**: `LLM_MODE=live`인데 Ollama 임베딩 연결이 실패해
  경량 해시 임베딩으로 자동 전환된 경우, 사유코드/법령 검색 화면에 경고
  캡션이 표시됩니다 - 사이드바의 "Live" 배지만 보고 검색 품질까지 Live라고
  오해하지 않도록 하기 위함입니다.

---

## 7. 범위 밖 (구현하지 않음)

- 증빙서류 OCR / 자동 분류 / 자동 진위 판정 (실제 서류는 은행원이 직접 확인합니다)
- OCR/사유코드에 대한 자동 승인·거절, confidence 임계치 기반 자동 통과
- 임의의 숫자 가중치를 조합한 사유코드 점수식
- SWIFT/제재 데이터 조회만으로의 송금 가능 여부 자동 확정
- 실제 금융결제원 / 은행 Core DB / 신용정보원 연동 (Mock Service로 대체)

## 8. 알려진 제약

- Vision OCR(`OCR_MODE=vision`)은 이미지(JPG/PNG)만 지원하며 PDF는 지원하지
  않습니다.
- 콘솔에 한글 로그가 깨져 보이면 터미널 인코딩이 UTF-8이 아닌 경우입니다
  (Windows `cmd`/PowerShell에서는 `chcp 65001` 실행 권장).
- Mock 모드의 경량 해시 임베딩은 실제 의미 기반 검색만큼 정교하지 않습니다.
  정확한 검색 품질 확인은 `LLM_MODE=live`(Ollama) 환경에서 확인하세요.
- SWIFT 마스터 데이터 109,037건 중 실제 제재 스크리닝이 된 것은 수기
  큐레이션 6건뿐입니다. 나머지 109,008건은 은행 식별 정보만 있고
  `is_sanctioned`가 전부 `false`라 실제 제재 대상이어도 "정상"으로 조회될
  수 있습니다. 자세한 내용은 "3. DB 초기화 / 재적재" 참고.
- PaddleOCR 텍스트 매퍼(`text_field_mapper.py`)는 "라벨 다음에 오는 텍스트"를
  줄 단위로 찾는 방식이라, 라벨/괄호 설명/다음 라벨이 한 줄에 밀집된
  레이아웃(예: `받으실분 (Beneficiary) 수취인 계좌번호 (BNF's A/C No.)`처럼
  여러 항목이 한 줄에 이어 붙은 경우)에서는 성명/송금목적 같은 필드가
  깨질 수 있습니다. 실제 하나은행 서식으로 시뮬레이션해 확인된 한계이며,
  "9. OCR 필드 매핑"의 SWIFT/계좌번호 오인식 문제와는 별개로 아직
  고치지 않았습니다.
- **`project/` 가상환경을 만든 뒤 프로젝트 폴더 이름을 바꾸면
  (`mv`/Finder 이름 변경) `project/bin/streamlit`, `pytest`, `pip` 등
  pip이 만든 실행 스크립트가 전부 깨집니다** - 이 스크립트들의 첫 줄
  (셔뱅)에 파이썬 절대경로가 하드코딩되어 있어서입니다. 증상: 폴더명을
  바꾼 뒤 `streamlit run app.py`는 되는데 `project/bin/streamlit run
  app.py`나 `pytest`가 "Command not found"/"No such file or directory"로
  실패합니다. 해결: 가장 간단한 방법은 `project/`를 지우고
  `setup.sh`/`setup.ps1`을 다시 실행해 새로 만드는 것입니다. 가상환경을
  다시 만들기 번거로우면 아래처럼 셔뱅과 `pyvenv.cfg`의 경로를 일괄
  치환해도 됩니다(macOS/Linux 기준):
  ```bash
  OLD=/절대/경로/옛폴더명
  NEW=/절대/경로/새폴더명
  grep -rl "$OLD" project/bin/ | xargs sed -i '' "s|$OLD|$NEW|g"
  sed -i '' "s|$OLD|$NEW|g" project/pyvenv.cfg
  ```

---

## 9. OCR 필드 매핑 (실제 은행 서식 기준)

`OCR_MODE=paddle`(`services/ocr/text_field_mapper.py`)이 실제 은행 서식
([하나은행 외화송금신청서, 서식번호 3-09-0131](data/forms/하나은행_외화송금신청서_3-09-0131.pdf))
에서 어떤 필드를 인식해서 쓰고, 어떤 필드는 그냥 버리는지 정리합니다.
Mock/Vision 모드는 이 표와 무관합니다(Mock은 파일명 기반 고정 시나리오,
Vision은 Ollama가 이미지에서 직접 JSON을 추출 - 아래에서 다루는 라벨
중복/밀집 레이아웃 문제 자체가 Vision 모드에는 해당하지 않습니다. "2. 실행
모드"의 실측 비교 참고).

### 실제로 인식해서 쓰는 필드

| 서식 필드 | 매핑되는 스키마 필드 |
|---|---|
| 성명/상호 - 영문(English) / 국문(Korean) | `customer_profile.name_eng` / `name_ko` |
| 주민(사업자)번호 (I.D No. / Passport No.) | `customer_profile.identification_no` |
| 보내는분 계좌번호 (A/C NO) | `customer_profile.account_number` |
| 송금액 - 통화(CURRENCY) | `transaction_request.remittance_currency` |
| 송금액 - 금액(AMOUNT) | `transaction_request.remittance_amount` |
| 받으실분 거래은행 - 은행명(BANK NAME) | `recipient_info.beneficiary_bank_name` |
| 받으실분 거래은행 - 은행코드(BANK CODE) | `recipient_info.swift_bic` ※ |
| 받으실분 - 성명(Name) | `recipient_info.recipient_name` |
| 받으실분 - 국가명(COUNTRY) | `recipient_info.recipient_country` |
| 송금 목적(PURPOSE OF PAYMENT) | `transaction_request.raw_transaction_purpose` |

`customer_type`(개인/법인)과 `recipient_type`은 별도 체크박스가 없어서,
이름/상호 텍스트에 법인 표시("주식회사", "(주)" 등)가 있는지로 추론합니다.
`residence_status`는 본문에 "비거주자"라는 단어가 있는지로 추론합니다.

※ `swift_bic`은 이 표에서는 **①업로드 단계(OCR)에서 처음 채워지는 출처**를
가리킵니다 - 이후 **②OCR 결과 확인** 화면에서 은행원이 원본과 대조해 고칠
수 있고, **⑤SWIFT 조회** 화면([frontend/swift.py:59](frontend/swift.py:59))은 이 값을
새로 채우는 게 아니라 `default_code = transaction.recipient_info.swift_bic`로
입력창에 미리 띄워준 뒤 SWIFT/제재 DB 조회에 그대로 사용합니다(여기서도
은행원이 고쳐서 다시 조회 가능). 즉 같은 필드 하나가 OCR → 은행원 확인 →
SWIFT 조회 세 화면을 순서대로 거쳐가는 구조입니다.

### 서식엔 있지만 쓰지 않는 필드

송금방법 체크박스, 송금정보등록(신규/변경/해지), 보내는분 주소/전화번호,
과거송금번호, 수수료 납부 방법/부담 주체, **결제은행**(중계은행) 섹션 전체,
지점명/도시명, 신청인과의 관계, HAPPY E-MAIL 서비스, 적요(DETAILS OF
PAYMENT), 약관 동의 문구·서명란·대리인 정보·지점장 확인 전체, 2페이지
(자동화기기 이용 신청, 사전송금방식 수입대금 지급) 전체.

### 스키마에 아예 없는 정보

**수취인 계좌번호(BNF's A/C No.)** - `RecipientInfo`에 계좌번호 필드가
없어서 이 값은 인식해도 저장할 곳이 없습니다.

### 같은 라벨이 여러 번 나오는 문제 (수정 완료)

이 서식은 라벨은 같지만 의미가 다른 필드가 두 번씩 나옵니다.

- **SWIFT/은행코드**: "결제은행"(송금인이 지정 안 하면 은행이 임의로 정하는
  중계은행) 섹션에도 `은행코드(SWIFT BIC)` 라벨이 있고, 정작 원하는
  "받으실분 거래은행"(수취은행) 섹션에는 `은행코드(BANK CODE)` 라벨이
  있습니다. 결제은행 쪽이 문서에서 더 먼저 나와서, 문맥 구분 없이 라벨만
  보면 엉뚱한 중계은행 코드가 수취은행 SWIFT로 잘못 채워집니다.
- **계좌번호**: "보내는분 계좌번호"와 "수취인 계좌번호"에 똑같이 "계좌번호"
  라벨이 쓰입니다. 수취인 계좌번호가 먼저 인식되면, 스키마에 자리가 없는
  그 값이 송금인 본인 계좌번호 자리에 잘못 들어갈 수 있습니다.

`_find_after_label()`에 `exclude_context` 옵션을 추가해, 라벨과 같은 줄
(또는 바로 위 줄)에 "결제은행"/"중계은행"/"REIMBURS"가 있으면 SWIFT 라벨
매치를 건너뛰고, "수취인"/"BNF"/"BENEFICIARY"가 있으면 계좌번호 라벨
매치를 건너뛰도록 고쳤습니다. 또한 "계좌번호(A/C NO)"처럼 라벨 뒤에 괄호
영문 약어만 붙어있는 경우 그걸 실제 값으로 잘못 반환하던 부분도 함께
고쳤습니다(값은 그 다음 줄에서 찾도록 폴백).
