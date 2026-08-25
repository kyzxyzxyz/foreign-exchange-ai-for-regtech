# 외환거래 업무 지원 AI 시스템 (프로토타입)

은행 창구 직원의 외환거래 업무를 지원하는 Streamlit 프로토타입입니다.

고객이 수기로 작성한 외화송금신청서를 OCR로 구조화하고, 은행원이 결과를
확인/수정한 뒤, Ollama LLM 문맥 분석 → 사유코드 검색 → 국가법령정보센터 PDF
기반 RAG → SWIFT/제재 DB 조회까지 이어지는 업무 흐름을 시연합니다.

> 이 시스템은 은행원의 업무를 **지원**하는 도구입니다. AI가 법률적 최종
> 판단이나 실제 송금 승인 여부를 자동으로 결정하지 않으며, 모든 최종 확인은
> 은행원이 수행합니다.

---

## 1. 빠른 시작 (API Key / Ollama 없이도 동작)

### Windows - 원클릭 셋업 (권장)

```powershell
.\setup.ps1
```

`project/` 가상환경 생성 → `requirements.txt` 설치(PaddleOCR 포함) →
`.env` 생성 → 로컬 Ollama 설치 확인(없으면 설치 여부를 물어봄) → 임베딩
모델(`bge-m3`) pull → DB 초기화/시딩까지 한 번에 처리합니다.

- Ollama 설치를 건너뛰려면: `.\setup.ps1 -SkipOllama`
- 모든 확인 프롬프트 없이 바로 진행하려면: `.\setup.ps1 -Yes`

(Ollama는 Python 패키지가 아니라 백그라운드 서비스가 딸린 시스템 프로그램이라
`requirements.txt`/pip로는 설치할 수 없어, 스크립트가 공식 설치 스크립트를
별도로 실행합니다. Ollama 없이도 앱은 Mock 모드로 정상 동작합니다.)

### 수동 설치 (macOS/Linux 또는 직접 제어하고 싶을 때)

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
`project\Scripts\streamlit.exe run app.py` 처럼 실행 파일을 직접 호출해도
됩니다 - Windows PowerShell 실행 정책 때문에 `activate.ps1`이 막힐 때 유용합니다).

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

**네, 바로 실행은 됩니다 - 단, Mock 위주 상태로 시작합니다.** 아래 세 가지는
`.gitignore`에 걸려있어 저장소에 포함되지 않고, 각자 로컬에서 준비해야 합니다.

| 빠지는 것 | 이유 | 없으면 어떻게 되나 |
|---|---|---|
| `.env` | 개인 Ollama Cloud API 키 등 민감정보가 들어있음 | `.env.example`의 기본값(`LLM_MODE=mock`, `OCR_MODE=mock`, `RAG_MODE=mock`)으로 동작 - **앱 자체는 정상 실행됨** |
| `static/fonts/*.ttf` (하나은행 서체) | 라이선스 서체라 재배포 금지 | 브라우저 기본 폰트로 대체 표시, 앱 동작에는 지장 없음 |
| `project/` 가상환경 | 애초에 커밋 대상이 아님 | `setup.ps1` 또는 수동 설치로 각자 생성 |

**작성자(이 프로젝트를 처음 만든 사람)와 완전히 동일한 상태**(PaddleOCR 실제
인식 + Ollama Cloud LLM + 로컬 bge-m3 임베딩 + 하나체)로 맞추려면:

1. `copy .env.example .env` 후, 본인의 Ollama 설정/API 키를 채운다
   (`OCR_MODE=paddle`, `LLM_MODE=live`, `OLLAMA_BASE_URL`/`OLLAMA_MODEL`/
   `OLLAMA_API_KEY` 등 - 자세한 값은 "2. 실행 모드" 섹션 참고)
2. `static/fonts/`에 하나은행 서체(Hana2) TTF 파일 6종을 직접 받아 넣는다
   (사내 배포 경로 등을 통해 별도로 구해야 함 - 이 저장소에는 포함되어
   있지 않음)

이 두 가지를 안 해도 **Mock 모드로 전체 업무 흐름(OCR→분석→사유코드→법령
→SWIFT→요약)을 처음부터 끝까지 시연하는 데는 전혀 문제가 없습니다.**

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
| `paddle` | PaddleOCR로 실제 텍스트 인식 후 규칙 기반으로 필드 매핑 | JPG/PNG | `requirements.txt`에 포함되어 `pip install`만으로 사용 가능. 최초 실행 시 모델 가중치(수백MB)를 자동 다운로드한다(인터넷 필요) |
| `vision` | Ollama Vision(멀티모달 LLM)이 이미지에서 직접 구조화된 JSON 추출 | JPG/PNG | Ollama + Vision 모델(`llava` 등) 설치 필요 |

`paddle` 모드는 실제 텍스트를 인식하지만, 신청서 레이아웃을 이해하는 것이
아니라 "성명/SWIFT/금액" 같은 라벨 주변 텍스트를 규칙으로 찾는 방식이라
완벽하지 않다. 인식이 틀리거나 비어 있는 필드는 OCR 결과 확인 화면에서
은행원이 직접 채우거나 고치면 된다(원래 그 화면의 목적이다).

> **Windows 참고**: 이 프로젝트를 확인한 환경(Windows CPU)에서는 PaddleOCR의
> oneDNN 가속 경로가 일부 모델 조합에서 크래시하는 문제가 있어
> (`NotImplementedError: ConvertPirAttribute2RuntimeAttribute...`),
> `services/ocr/paddle_ocr.py`에서 `enable_mkldnn=False`로 우회 처리했다.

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
ollama pull llava
```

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
python -c "from services.rag.retriever import RagRetriever; RagRetriever().build_index(force=True)"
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

```text
app.py                      # Streamlit 진입점 (Wizard 라우팅)
setup.ps1                   # 원클릭 셋업 (pip install + Ollama 설치 확인 + 모델 pull + DB seed)
config/settings.py          # 환경변수 기반 전역 설정
database/                   # SQLAlchemy 모델·연결·시딩
schemas/                    # Pydantic 데이터 구조 (고객/거래/사유코드/SWIFT/분석)
services/
  ollama_client.py          # LLM·임베딩 공용 Ollama Client 헬퍼 (로컬/Cloud, API Key)
  embedding_client.py       # 사유코드·RAG 공용 Embedding 클라이언트
  ocr/                      # OCR Service (Mock / PaddleOCR / Ollama Vision)
  llm/                      # LLM Service (Mock / Ollama)
  reason_code/              # 사유코드 Vector Search
  rag/                      # PDF 로더 · Chunker · Embedder · Retriever
  swift/                    # SWIFT SQL 조회
  system_lookup/            # Mock System Lookup (금융결제원/Core DB/신용정보원 가정)
data/                       # Mock 데이터(CSV), RAG 원문 PDF, SQLite, Chroma 인덱스
ui/
  theme.py                  # 디자인 테마 (네이비 사이드바 + 화이트 카드)
  upload.py / ocr_result.py / transaction_analysis.py / regulation.py / swift.py / summary.py
tests/                      # pytest
```

---

## 6. 범위 밖 (구현하지 않음)

- 증빙서류 OCR / 자동 분류 / 자동 진위 판정 (실제 서류는 은행원이 직접 확인합니다)
- OCR/사유코드에 대한 자동 승인·거절, confidence 임계치 기반 자동 통과
- 임의의 숫자 가중치를 조합한 사유코드 점수식
- SWIFT/제재 데이터 조회만으로의 송금 가능 여부 자동 확정
- 실제 금융결제원 / 은행 Core DB / 신용정보원 연동 (Mock Service로 대체)

## 7. 알려진 제약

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
