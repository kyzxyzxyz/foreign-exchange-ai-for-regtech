# FIXAR (ForeIgn eXchange AI for RegTech) - 외환거래 업무 지원 AI 시스템 (프로토타입)

은행 창구 직원의 외화송금 업무를 지원하는 AI 프로토타입입니다.

고객이 손으로 작성한 외화송금신청서를 Vision 모델 OCR로 구조화하고, 은행원이
결과를 확인·수정한 뒤, LLM 거래 문맥 분석 → 사유코드 검색 → 외국환거래 법령
원문 기반 RAG(필요서류·지급절차 판정) → SWIFT/제재 DB 조회까지 이어지는 업무
흐름을 지원합니다.

- **배포판**: Netlify 웹 화면(`netlify/`) + Render FastAPI 서버(`render_api.py`) +
  PostgreSQL. OCR은 Claude Vision, LLM은 Ollama Cloud, 법령 원문은 국가법령정보
  공동활용 API를 씁니다.
- **로컬 프로토타입**: Streamlit 화면(`app.py`) + SQLite. 아래 "빠른 시작"대로
  API 키 없이 Mock 모드로 전체 흐름을 실행할 수 있습니다.

설계 명세와 개발 이력은 [`fx-trade-assistant-ai_prompt.md`](fx-trade-assistant-ai_prompt.md)를
참고하세요.

> 이 시스템은 은행원의 업무를 **지원**하는 도구입니다. AI가 법률적 최종
> 판단이나 실제 송금 승인 여부를 자동으로 결정하지 않으며, 모든 최종 확인은
> 은행원이 수행합니다.

---

## 1. 빠른 시작 (API Key / Ollama 없이도 동작)

두 스크립트 모두 동일한 절차를 처리합니다: `fixar/` 가상환경 생성 →
`requirements.txt` 설치 → `.env` 생성 → 로컬 Ollama 설치 확인(없으면 설치
여부를 물어봄) → 임베딩 모델(`bge-m3`) pull → DB 초기화/시딩까지 한 번에
처리합니다.

> **참고**: 임베딩 모델(`bge-m3`)은 사유코드/RAG 검색에 항상 쓰이므로
> 무조건 pull합니다. 반면 LLM 모델(`OLLAMA_MODEL`, 기본 `gpt-oss:120b-cloud`)과
> Vision 모델(`OLLAMA_VISION_MODEL`, 기본 `qwen2.5vl`)은 `.env`를 먼저 채운
> 뒤 스크립트를 실행해야 자동으로 받아집니다 - `.env`의 `LLM_MODE=live`일
> 때만 LLM 모델을, `OCR_MODE=vision`일 때만 Vision 모델을 pull합니다
> (기본값인 `mock`/`mock` 상태로 실행하면 두 모델 모두 건너뜁니다 - 수 GB
> 모델을 불필요하게 받지 않기 위함입니다). 나중에 모드를 바꾸고 스크립트를
> 다시 실행해도 됩니다. LLM 기본 모델(`gpt-oss:120b-cloud`)은 Ollama Cloud
> 모델이라 pull 자체는 수 초면 끝나지만(가중치는 로컬에 받지 않음)
> Ollama Cloud 계정/`OLLAMA_API_KEY`가 없으면 인증 오류가 날 수 있습니다 -
> 이 경우 셋업이 중단되지 않고 경고만 뜨고 계속 진행되며, `.env`를
> `OLLAMA_MODEL=llama3.1` + `OLLAMA_BASE_URL=http://localhost:11434`로
> 바꾸면 무료로 로컬에서 쓸 수 있습니다.

> **파이썬 버전**: 이 저장소는 특정 Python 버전을 강제로 고정하지 않습니다
> (`pyproject.toml`/`.python-version` 없음). 아래 스크립트는 그냥 PATH에 있는
> `python`(Windows) 또는 `python3`(macOS/Linux) 명령을 그대로 써서 `fixar/`
> 가상환경을 만듭니다. macOS + **Python 3.13.13**(로컬), Python 3.11(Render
> 배포)에서 동작을 확인했습니다. 다만 강제된 버전은 아니므로, 사용하시는
> Python이 너무 오래된 버전(3.9 이하 등)이면 문제가 생길 수 있습니다. 미리
> `python3 --version`으로 확인해주세요(3.10 이상 권장).

### Windows - 원클릭 셋업 (권장)

```powershell
powershell -ExecutionPolicy Bypass -File .\setup.ps1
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
경로만 `fixar/bin/...`로 다르고 나머지 단계는 동일합니다. Ollama가 없으면
[공식 설치 스크립트](https://ollama.com/install.sh)를 실행할지 물어보고,
pull 전에 로컬 Ollama 서버(`ollama serve`)가 안 떠 있으면 백그라운드로 잠깐
띄워줍니다.

(Ollama는 Python 패키지가 아니라 백그라운드 서비스가 딸린 시스템 프로그램이라
`requirements.txt`/pip로는 설치할 수 없어, 스크립트가 공식 설치 스크립트를
별도로 실행합니다. Ollama 없이도 앱은 Mock 모드로 정상 동작합니다.)

### 실행 (원클릭 셋업을 마쳤다면)

가상환경을 활성화하지 않고 실행 파일을 직접 호출하면 됩니다.

```powershell
.\fixar\Scripts\streamlit.exe run app.py   # Windows
```

```bash
fixar/bin/streamlit run app.py             # macOS/Linux
```

브라우저에서 `http://localhost:8501` 로 접속합니다. `.env`의 기본값
(`LLM_MODE=mock`, `OCR_MODE=mock`, `RAG_MODE=mock`)만으로 Ollama/PDF 없이
전체 업무 흐름을 처음부터 끝까지 시연할 수 있습니다. 다음에 다시 실행할 때도
`setup.ps1`/`setup.sh`를 또 돌릴 필요 없이 이 명령만 실행하면 됩니다(이미
설치된 건 건드리지 않고 그대로 스킵하는 멱등적인 스크립트이긴 하지만,
매번 pip install/모델 pull 확인 과정을 거치므로 이후에는 이 쪽이 더 빠릅니다).

### 수동 설치 (직접 단계별로 제어하고 싶을 때)

```bash
python -m venv fixar
fixar\Scripts\activate       # Windows (PowerShell 실행 정책 오류가 나면 아래 설명처럼 실행 파일을 직접 호출)
# source fixar/bin/activate  # macOS/Linux

pip install -r requirements.txt

copy .env.example .env         # Windows (또는 cp .env.example .env)

python -m database.seed        # 사유코드 100건 + SWIFT 마스터 + 등록 고객 마스터 100건 적재

streamlit run app.py
```

가상환경 폴더명은 `fixar` 로 통일했습니다 (활성화 없이 바로 실행하려면
`fixar\Scripts\streamlit.exe run app.py`(Windows) 또는
`fixar/bin/streamlit run app.py`(macOS/Linux)처럼 실행 파일을 직접
호출해도 됩니다 - Windows PowerShell 실행 정책 때문에 `activate.ps1`이
막힐 때 특히 유용합니다). 이후 접속 방법은 위 "실행" 섹션과 동일합니다.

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
| `fixar/` 가상환경 | 애초에 커밋 대상이 아님 | `setup.ps1`/`setup.sh` 또는 수동 설치로 각자 생성 |

> **하나체(Hana2) 폰트 라이선스**: 개인/기업 모두 상업적 용도로 무료
> 사용을 허용하며, 배포되는 형태 그대로 쓰는 한(수정·재판매·CI/BI 제작
> 금지) 재배포 제한이 없어 `static/fonts/*.ttf`를 저장소에 그대로
> 커밋해뒀습니다.

**로컬에서 실제 모델로 전체 기능을 쓰려면**(로컬 Vision OCR + Ollama Cloud
LLM(`gpt-oss:120b-cloud`) + 로컬 bge-m3 임베딩), `copy .env.example .env` 후
`LLM_MODE=live`/`OCR_MODE=vision`으로 바꾸고 본인의 Ollama Cloud API 키를
`OLLAMA_API_KEY`에 채워주세요. 법령 원문까지 실제로 쓰려면 `RAG_MODE=api`와
`LAW_API_KEY`도 채웁니다 -
모델명(`OLLAMA_MODEL`/`OLLAMA_VISION_MODEL`)과 접속 주소는 이미 기본값으로
맞춰져 있습니다(자세한 내용은 "2. 실행 모드" 섹션 참고). 하나체는 이미
저장소에 포함되어 있어 별도 작업이 필요 없습니다.

이걸 안 해도 **Mock 모드로 전체 업무 흐름(OCR→분석→사유코드→법령→SWIFT→요약)
을 처음부터 끝까지 시연하는 데는 전혀 문제가 없습니다.**

---

## 2. 실행 모드 (.env)

`.env.example` 참고. 세 가지 모드를 독립적으로 켜고 끌 수 있습니다.

`.env.example`은 **API KEY 넣는곳 → LLM → OCR → RAG** 순서로 정리되어
있습니다. 기본값(LLM=Ollama Cloud, Vision/임베딩=로컬 Ollama) 그대로
쓴다면 상단의 `OLLAMA_API_KEY`(LLM용) **하나만** 채우면 됩니다 -
`OLLAMA_VISION_API_KEY`/`OLLAMA_EMBED_API_KEY`는 각각 OCR/RAG 섹션에
있지만 로컬 Ollama는 인증이 필요 없어 기본은 비워둡니다(Vision/임베딩도
Cloud나 별도 인증 엔드포인트로 바꿀 때만 채우면 됩니다).

> **주의**: `.env`/`.env.example`에 `KEY=값  # 설명`처럼 값과 같은 줄에
> 주석을 달지 마세요. `python-dotenv`가 인라인 주석을 잘라내지 않고
> `# 설명` 부분까지 그대로 값에 포함시켜서, 그 값이 Ollama 클라이언트의
> `Authorization` HTTP 헤더로 들어가는 순간 한글을 ASCII로 인코딩하지
> 못해 `UnicodeEncodeError`가 발생합니다(OCR 화면에 "OCR 분석 중
> 예기치 못한 오류가 발생했습니다"로 표시됨). 설명은 반드시 값 윗줄에
> 별도 주석으로 적어야 합니다.

| 변수 | 값 | 설명 |
|---|---|---|
| `LLM_MODE` | `mock` (기본) / `live` | `live`면 Ollama로 거래 문맥 분석 + 사유코드/RAG 임베딩까지 수행 |
| `OCR_MODE` | `mock` (기본) / `vision` / `qwen_cloud` / `claude` | 아래 "OCR 모드" 참고 |
| `RAG_MODE` | `mock` (기본) / `pdf` / `api` | `api`면 국가법령정보 API의 최신 원문 snapshot을 색인 |

모드와 별개로 `BOK_ECOS_API_KEY`를 넣으면 ④ 지급절차 판정에서 USD가 아닌
송금액을 미화로 자동 환산합니다. 비워두면 은행원이 USD 환산액을 직접
입력합니다(아래 "한국은행 ECOS 환율 API" 참고).

### OCR 모드

| 모드 | 방식 | 지원 파일 | 비고 |
|---|---|---|---|
| `mock` | 파일명 키워드로 고정된 시나리오 반환 | 무관 | 아무 설치 없이 바로 시연 가능 |
| `vision` **(로컬 개발 권장)** | 로컬 Ollama Vision(멀티모달 LLM)이 이미지에서 직접 구조화된 JSON 추출 | JPG/PNG/PDF(PDF는 첫 페이지만) | Ollama + Vision 모델(`qwen2.5vl` 권장) 설치 필요 - 실측 결과 `qwen_cloud`보다 정확도가 높습니다. **다만 배포 환경(Streamlit Cloud/Netlify+Render)에서는 로컬 Ollama 프로세스를 띄울 수 없어 동작하지 않습니다** |
| `qwen_cloud` | Qwen Cloud(Alibaba Cloud Model Studio, 기본 `qwen-vl-max`) REST API가 이미지에서 직접 구조화된 JSON 추출 | JPG/PNG/PDF(PDF는 첫 페이지만) | 로컬 설치 불필요, API Key만 있으면 배포된 링크에서도 그대로 동작 - 이전 배포 기본값입니다. 현재 배포는 `claude`를 씁니다. 아래 "Qwen Cloud 설정" 참고 |
| `claude` **(배포 환경 권장)** | Anthropic Claude Vision(기본 `claude-opus-4-8`)이 이미지에서 직접 구조화된 JSON 추출 | JPG/PNG/PDF(PDF는 첫 페이지만) | 공식 Anthropic Python SDK 사용. 키와 접속 주소를 환경변수로만 받아 SSAFY GMS 같은 프록시 키와 Anthropic 직접 키를 코드 수정 없이 전환한다 - 아래 "Claude 설정" 참고 |

모든 모드는 `OCR_MODE` 값만 바꾸면 언제든 전환할 수 있습니다(로컬 개발
중에도 `claude`/`qwen_cloud`로 클라우드 API를 그대로 테스트할 수 있습니다) -
**로컬 개발 환경에서는 `vision`을, 로컬 Ollama를 띄울 수 없는 배포 환경(Netlify
프론트엔드 + Render 백엔드 등)에서는 `claude`를 씁니다(`render.yaml` 기본값).**

> **요약**: `qwen2.5vl`(로컬 Ollama Vision)이 `qwen-vl-max`(Qwen Cloud)보다
> 실측 정확도가 더 좋았습니다. 다만 이번 프로토타입의 배포 환경(Netlify+Render)은
> 로컬 Ollama 프로세스를 띄울 수 없어 배포판은 클라우드 API를 씁니다. 처음에는
> `qwen-vl-max`를 썼고, Qwen Cloud 키 만료(2026-10-10)에 맞춰 지금은 Claude
> Vision(`claude-opus-4-8`, `OCR_MODE=claude`)으로 바꿨습니다. **실제 운영
> 환경에 적용할 때는 고객 개인정보가 외부 API로 나가지 않도록 `qwen2.5vl`(또는
> 동급의 자체 호스팅 Vision 모델)을 쓰는 쪽도 검토해야 합니다.**

> **과거 PaddleOCR 모드는 제거했습니다.** 실제 손글씨 신청서 예시
> (`data/forms/`)로 직접 비교한 결과입니다:
>
> | 모드 | 소요 시간 | 정확도 |
> |---|---|---|
> | PaddleOCR(제거됨) | 약 5분(2480×3507px 이미지 1장 기준) | 라벨이 밀집된 레이아웃에서 다수 필드가 깨짐(성명·목적 등) |
> | `vision` (`qwen2.5vl`, 로컬) | **콜드 스타트 약 70~90초** / 캐시 재사용 시 약 17초 | 이름·주민번호·계좌번호·SWIFT·금액 등 거의 전부 정확히 추출 |
> | `vision` (`llava`, 로컬) | 약 29초 | ❌ 이미지를 읽지 않고 프롬프트의 필드 설명 문구를 그대로 베낌 - **사용 비권장** |
> | `qwen_cloud` (`qwen-vl-max`) | 수 초~10여 초 | 이름·계좌번호·SWIFT·금액·통화 등 대부분 정확, 손글씨 숫자 1~2자리 오인식 정도만 남음 |
> | `qwen_cloud` (`qwen-vl-plus`) | 수 초~10여 초 | `qwen-vl-max`와 비슷한 수준(약간 더 저렴, 정확도는 근소하게 낮음) |
> | `qwen_cloud` (`qwen2.5-omni-7b`) | 수 초~10여 초 | ❌ 실시간 멀티모달 대화/음성용 모델이라 문서 인식이 약함 - `customer_type`을 매번 잘못 판단하고 이름/계좌번호를 다른 필드 텍스트로 착각하는 등 심각한 오인식 - **사용 비권장** |
> | `qwen_cloud` (`qwen-vl-ocr`) | 수 초 | ❌ 프롬프트의 필드 설명 문구를 값으로 그대로 베낌(`llava`와 동일한 패턴) - **사용 비권장** |
>
> PaddleOCR은 신청서 레이아웃을 이해하는 게 아니라 "성명/SWIFT/금액" 같은
> 라벨 주변 텍스트를 규칙으로 찾는 방식이라 라벨이 밀집된 실제 서식에서
> 부정확했고, 처리 시간도 vision보다 훨씬 길어 삭제했습니다(패키지
> 450MB + 다운로드된 모델 캐시 142MB 정리, 자세한 내용은 프롬프트 md
> 41.18 참고). `vision` 모드는 모델이 이미지 전체를 한 번에 이해해서
> JSON을 바로 뽑아내지만, **모델 자체의 성능 차이가 결과에 큰 영향을
> 줍니다** - 작고 영어 위주로 학습된 모델(`llava`)은 한글이 섞인 조밀한
> 문서에서 거의 못 씁니다.
>
> **`qwen2.5vl` 소요 시간에 대한 참고**: 대부분 시간(약 50초)은 실제
> 텍스트 생성이 아니라 **이미지+프롬프트를 처리하는 단계**(Ollama의
> `prompt_eval_duration`)에서 씁니다. Ollama는 직전 요청과 이미지·프롬프트가
> 완전히 동일하면 이 처리 결과를 캐시해서 재사용하므로, 같은 이미지를
> 바로 다시 요청하면 그 부분을 건너뛰고 약 17초로 끝납니다. 하지만
> 실사용에서는 은행원이 매번 다른 신청서 이미지를 업로드하므로 캐시가
> 재사용될 일이 없고, **매번 콜드 스타트(70~90초 안팎)로 봐야 실제
> 체감 속도에 가깝습니다.** 자세한 실측은 프롬프트 md 41.20 참고.

인식이 틀리거나 비어 있는 필드는 OCR 결과 확인 화면에서 은행원이 직접
채우거나 고치면 됩니다(원래 그 화면의 목적입니다).

세 모드는 서로 섞어 쓸 수 있습니다 (예: OCR은 Mock, LLM은 실제 Ollama).

### Ollama 설정 (LLM_MODE=live / OCR_MODE=vision)

LLM/Vision/임베딩이 각각 완전히 독립된 접속 정보(`OLLAMA_*` /
`OLLAMA_VISION_*` / `OLLAMA_EMBED_*`)를 쓰므로, 셋을 서로 다른 곳에
자유롭게 조합할 수 있습니다. 기본값은 **LLM은 Ollama Cloud, Vision/임베딩은
로컬 Ollama**입니다(Ollama Cloud는 Vision/임베딩 모델을 제공하지 않기
때문 - 아래 참고).

**LLM 분석 (`OLLAMA_BASE_URL` / `OLLAMA_MODEL` / `OLLAMA_API_KEY`)**

- **기본값: Ollama Cloud + `gpt-oss:120b-cloud`.** `llama3.1`(8B, 로컬)과
  실측 비교한 결과 종합 지능/코딩/한국어 이해 전부 확실히 앞서서(섹션
  "2. 실행 모드" 위쪽 표는 OCR 기준이지만 LLM도 같은 방식으로 비교함,
  자세한 수치는 프롬프트 md 41.21 참고) 기본 모델로 채택했습니다.
  [ollama.com](https://ollama.com)에서 계정을 만들고 API Key를 발급받아
  `OLLAMA_API_KEY`에 채워주세요.
- **무료로 쓰고 싶다면**: `OLLAMA_BASE_URL=http://localhost:11434`,
  `OLLAMA_MODEL=llama3.1`, `OLLAMA_API_KEY`는 비워두고 로컬에
  `ollama pull llama3.1`.

**Vision OCR (`OLLAMA_VISION_BASE_URL` / `OLLAMA_VISION_MODEL` / `OLLAMA_VISION_API_KEY`, `OCR_MODE=vision`일 때만)**

```bash
ollama pull qwen2.5vl
```

- **항상 로컬 Ollama가 기본값입니다** - 위 LLM 기본값이 Cloud로
  바뀐 것과 무관하게, Ollama Cloud는 Vision 모델을 제공하지 않으므로
  `OLLAMA_VISION_BASE_URL=http://localhost:11434`로 고정해뒀습니다.
- `llava`도 선택은 가능하지만, 실제 한글 손글씨 서식으로 검증한 결과
  이미지를 제대로 읽지 못하고 프롬프트의 필드 설명 문구를 그대로 베끼는
  문제가 있어 **권장하지 않습니다**(위 "OCR 모드" 실측 비교 참고).
- 비워두면(즉 값을 지우면) 위 LLM용 접속 정보(`OLLAMA_BASE_URL`/
  `OLLAMA_API_KEY`)를 그대로 씁니다 - 다만 기본값이 Cloud라 Vision
  모델을 못 찾을 것이므로, 값을 지우지 말고 그대로 두는 걸 권장합니다.
- `OLLAMA_VISION_NUM_CTX`(기본 `8192`): 이미지 인코딩 토큰이 모델/서버
  기본 컨텍스트 크기(흔히 4096)를 넘기면
  `exceed_context_size_error`가 발생합니다. 신청서 이미지 + 프롬프트
  기준 약 4400 토큰이 필요해 여유를 두고 8192로 잡았습니다. 더 큰 이미지를
  쓰거나 여전히 초과 오류가 나면 이 값을 올리세요(프롬프트 md 41.52
  참고).

**임베딩 - 사유코드/RAG 검색 (`OLLAMA_EMBED_BASE_URL` / `OLLAMA_EMBED_MODEL` / `OLLAMA_EMBED_API_KEY`)**

- Ollama Cloud는 임베딩 모델도 제공하지 않으므로(대형 채팅 모델 전용
  서비스), Vision과 마찬가지로 **로컬 Ollama**가 기본값입니다.
- 다국어(한국어 포함) 검색 품질이 좋은 `bge-m3`를 권장합니다:
  ```bash
  ollama pull bge-m3
  ```
- 비워두면 위 LLM용 접속 정보(`OLLAMA_BASE_URL`/`OLLAMA_API_KEY`)를 그대로
  씁니다.

`services/embedding_client.py`는 `LLM_MODE=live`일 때 다음 순서로 폴백합니다
(`EmbeddingClient.backend_name`으로 실제 연결된 백엔드를 확인할 수 있고,
사이드바/`/api/config` 배지도 이 값을 그대로 보여줍니다):

1. **로컬 Ollama**(`bge-m3`, 위 설정) - 로컬 개발 환경 기본값.
2. **Cloudflare Workers AI**(`CLOUDFLARE_EMBED_ACCOUNT_ID`/`API_TOKEN`,
   기본 모델 `@cf/baai/bge-m3`) - 로컬 Ollama가 없는 배포 환경(Render 등)
   에서도 **로컬과 완전히 동일한 bge-m3 모델**을 그대로 쓰기 위한 클라우드
   백엔드입니다. 하루 10,000 뉴런까지 무료이고 가입에 신용카드가 필요 없습니다.
   [dash.cloudflare.com](https://dash.cloudflare.com)에서 가입 후, 우측
   사이드바의 Account ID와 "Workers AI" 권한이 있는 API Token
   ([대시보드 > Profile > API Tokens](https://dash.cloudflare.com/profile/api-tokens))을
   발급받아 채웁니다.
3. **Qwen Cloud**(`QWEN_EMBED_API_KEY`/`_BASE_URL`/`_MODEL`, 기본 모델
   `text-embedding-v3`) - 위 Cloudflare마저 없거나 실패하면 시도하는
   2차 폴백입니다. `bge-m3`와는 다른 모델이라 근사 대체용입니다.
   `QWEN_EMBED_API_KEY`를 비워두면 이미 OCR에 쓰고 있는
   `QWEN_OCR_API_KEY`를 그대로 재사용하므로(같은 DashScope 계정이면)
   별도 등록이 필요 없습니다.
4. **경량 해시 임베딩** - 위 셋 다 실패(또는 `LLM_MODE=mock`)하면 최후
   폴백. 검색 파이프라인 자체는 계속 동작하지만 정확도는 낮아집니다.

네 백엔드는 벡터 차원/의미 체계가 달라 같은 이름의 ChromaDB 컬렉션을
공유하지 않고 `backend_name`별로 분리합니다(`ollama`/`cloudflare`/
`qwen_cloud`/`hash`) - 배포 환경에서 실제로 어떤 백엔드가 쓰이고 있는지는
`/api/config`의 RAG 배지나 사이드바에서 바로 확인할 수 있습니다.

### Qwen Cloud 설정 (OCR_MODE=qwen_cloud)

`vision` 모드(로컬 Ollama `qwen2.5vl`)가 실측 정확도는 더 높지만, 로컬
Ollama 프로세스가 반드시 떠 있어야 해서 Streamlit Community Cloud나
Netlify(프론트엔드)+Render(백엔드) 같은 배포 환경에서는 OCR만 동작하지
않는 문제가 있습니다. 이런 배포 환경에서 REST API로 대신하려고 처음 도입한
모드입니다. **현재 `render.yaml`의 배포 기본값은 `OCR_MODE=claude`**로
바뀌었고(위 "Claude 설정" 참고), `QWEN_OCR_API_KEY`는 임베딩 2차 폴백(Qwen
Cloud 임베딩)이 재사용하므로 키가 유효한 동안은 Render에 그대로 둡니다.

```dotenv
OCR_MODE=qwen_cloud
QWEN_OCR_API_KEY=발급받은_API_Key
```

- [https://www.qwencloud.com](https://www.qwencloud.com)에서 계정을 만들고
  API Key를 발급받아 `QWEN_OCR_API_KEY`에 채워주세요.
- 내부적으로 Alibaba Cloud Model Studio(DashScope)의 OpenAI 호환
  (`/compatible-mode/v1`) Chat Completions 엔드포인트를 REST로 직접
  호출합니다(`QWEN_OCR_BASE_URL`) - 로컬 설치나 별도 SDK가 필요 없어
  배포된 링크에서도 그대로 동작합니다.
- 기본 모델은 `qwen-vl-max`(`QWEN_OCR_MODEL`)입니다. 처음에는 이 프로젝트
  이름과 같은 `qwen2.5-omni-7b`로 시작했으나, 실제 손글씨 신청서 샘플로
  검증한 결과 실시간 멀티모달 대화/음성용 모델이라 문서 인식이 약해(위
  "OCR 모드" 실측 비교 표 참고) `qwen-vl-max`로 바꿨습니다. 프롬프트/JSON
  파싱/스키마 정규화 로직은 `vision` 모드(`services/ocr/vision_ocr.py`)와
  `services/ocr/_common.py`를 공유합니다.
- **모델을 바꾸려면 코드 수정 없이 `QWEN_OCR_MODEL` 값만 바꾸면 됩니다.**
  단, DashScope 계정마다 사용 가능한 모델이 다를 수 있습니다 - 예를 들어
  실측 중 `qwen2.5-vl-72b/32b/7b/3b-instruct`는 이 프로젝트의 테스트
  계정에서 `access_denied`(403)로 거부됐습니다(Model Studio 콘솔에서
  모델별 사용 권한을 별도로 활성화해야 하는 것으로 보입니다). 다른 모델을
  쓰려면 먼저 [Model Studio 콘솔](https://www.alibabacloud.com/help/en/model-studio/)에서
  해당 모델이 활성화돼 있는지 확인하세요.
- DashScope Qwen-Omni 계열(`*-omni-*`)은 스트리밍 응답(`stream=true`)이
  아니면 API 오류가 나므로, 내부에서 SSE 스트림을 직접 읽어 텍스트를
  이어붙인 뒤 한 번에 처리합니다 - 화면에는 최종 결과만 표시됩니다.
  `qwen-vl-max`/`qwen-vl-plus`처럼 스트리밍이 필수가 아닌 모델에도 항상
  `stream=true`로 보내는데, 정상 동작하며(스트리밍만 될 뿐 결과는 동일)
  코드를 모델별로 분기하지 않아도 되는 이점이 있습니다.
- `QWEN_OCR_TIMEOUT`(기본 `120`초): 이미지 처리 콜드 스타트를 감안해
  `vision` 모드와 동일하게 여유를 뒀습니다.

### Claude 설정 (OCR_MODE=claude)

키와 접속 주소만 바꾸면 코드 수정 없이 전환됩니다.

```dotenv
OCR_MODE=claude
# 테스트 기간 - SSAFY GMS 등 프록시 키
CLAUDE_OCR_API_KEY=프록시_키
CLAUDE_OCR_BASE_URL=프록시_주소
# 제출/운영 - Anthropic 직접 발급 키 (https://platform.claude.com)
# CLAUDE_OCR_API_KEY=sk-ant-...
# CLAUDE_OCR_BASE_URL=            (비우면 https://api.anthropic.com)
```

- 프록시가 `Authorization: Bearer <키>` 헤더를 요구하면 `CLAUDE_OCR_AUTH_HEADER=bearer`로 바꿉니다(기본 `x-api-key`).
- 모델은 `CLAUDE_OCR_MODEL`(기본 `claude-opus-4-8`)로 바꿀 수 있습니다.
- 긴 변이 1800px을 넘거나 3.5MB를 넘는 사진은 보내기 전에 JPEG로 축소합니다(API의 이미지 크기 상한 대비).
- 구현: `services/ocr/claude_ocr.py`(프롬프트/파싱/정규화는 `services/ocr/_common.py` 공유).

### 국가법령정보 공동활용 API (RAG_MODE=api, 최종 권장)

`.env.example`의 RAG 섹션에 이미 `LAW_API_*` 블록이 들어있습니다. 기존
`.env`의 다른 값은 그대로 두고 아래 두 값만 바꾸면 됩니다(나머지
`LAW_API_*` 값은 기본값 그대로 써도 됩니다).

```dotenv
RAG_MODE=api
LAW_API_KEY=발급받은_OC_값
```

> **IP 화이트리스트 등록이 반드시 필요합니다.** 이 API는
> [open.law.go.kr](https://open.law.go.kr) 마이페이지 > "OPEN API 신청" >
> 신청 내역 선택 > "수정"에서 **사전에 등록한 IP/도메인에서 온 요청만
> 허용**합니다 - 등록 안 된 IP로 호출하면 `"사용자 정보 검증에
> 실패하였습니다"` 오류가 나며(RAG_MODE=api인데 ④ 법령·필요서류 검색이
> 계속 실패한다면 십중팔구 이 문제), 이 화면은 **CIDR 대역(`/24` 등)
> 표기를 지원하지 않고 개별 IP만 등록**할 수 있습니다(슬래시가 들어간
> 값을 넣으면 서버가 잘못 쪼개 저장합니다).
>
> - **로컬 개발**: 지금 개발 중인 컴퓨터의 공인 IP(`curl ifconfig.me`로
>   확인) 하나만 등록하면 됩니다.
> - **Render 배포**: Render 무료 플랜은 고정 IP가 아니라 리전 공유 대역
>   (서비스 개요 화면의 "Connect" 드롭다운 > Outbound IP Addresses에서
>   확인 가능, 예: `74.220.48.0/24` + `74.220.56.0/24`, 총 512개)에서
>   요청마다 다른 IP로 나갑니다. **CIDR을 못 쓰니 그 대역의 IP 512개를
>   전부 개별 등록**해야 안정적으로 통과합니다(하나씩 입력 후 "추가"
>   버튼을 눌러야 리스트에 쌓이는 구식 UI라 번거롭지만, 등록 후에는
>   재발하지 않는다 - Render의 Dedicated IP 유료 애드온을 쓰면 IP 1개만
>   등록해도 되지만 Pro 워크스페이스 플랜 이상이 필요하다).
> - Render 무료 플랜은 디스크가 영속적이지 않아 **재배포/재시작마다
>   `data/law_api_cache/`의 last-good snapshot이 사라지고 처음부터 다시
>   동기화**합니다 - IP 화이트리스트가 정상이라면 문제없이 재동기화되지만,
>   등록 IP가 나중에 어긋나면(API 쪽 정책 변경 등) 같은 오류가 재발할 수
>   있습니다.

앱은 외국환거래법·시행령·외국환거래규정과 해당 규정이 참조하는 공식
별지·별표 서식을 동기화하며, 매 검색마다 API를 호출하지 않습니다. 최신 응답을
`data/law_api_cache/`에 last-good snapshot으로 저장한 뒤 ChromaDB를 검색합니다.
API 장애 시 정상 snapshot이 있으면 그것을 사용합니다. HWPX/PDF 서식은 실제
서식인지 검증한 뒤 첨부서류 목록을 추출하며, 오류 페이지나 유효하지 않은 응답은
색인하지 않습니다.

법/시행령/규정/서식은 서로 다른 역할로 분리됩니다. 필요서류 검색은
외국환거래규정 조문과 그 조문이 직접 참조하는 공식 서식을 중심으로 수행하고,
거래 유형과 적용 범위가 맞지 않는 조문은 후보에서 제외합니다. 구체적인 서류
목록이나 공식 서식 근거가 있으면 이를 우선하며, 제4-2조의 "지급등의 사유와
금액을 입증하는 서류" 같은 공통 문구는 구체 근거가 없을 때만 보조 결과로
사용합니다. 검색·추출에 실패하더라도 사유코드 CSV의 예시 필요서류로 대체하지
않습니다. 삭제된 항·호는 번호만 남기지 않고 `삭제`로 표시하며 원래 호 번호도
그대로 유지합니다. 자세한 내용은
[`RAG_API_GENERALIZED_V6.md`](rag/RAG_API_GENERALIZED_V6.md)를 참고하세요.

### 한국은행 ECOS 환율 API (④ 미화 환산)

무증빙 송금 한도(건당 미화 5,000불, 연간 누계 미화 100,000불)는 미화
기준입니다. 송금 통화가 EUR·JPY처럼 USD가 아니면 먼저 미화로 환산해야
판정할 수 있어서, [한국은행 ECOS Open API](https://ecos.bok.or.kr/api)의
"주요국 통화의 대원화환율"(통계표 `731Y001`, 일별 매매기준율)을 씁니다.

```env
BOK_ECOS_API_KEY=발급받은_인증키
```

배포판은 Render 대시보드의 Environment에 `BOK_ECOS_API_KEY`를 Secret으로
추가하면 됩니다(`render.yaml`에 자리만 잡아 두었습니다). 코드 수정은
필요 없습니다.

- 환산 방식: `USD 환산액 = 송금액 × (원/해당통화) ÷ (원/미국달러)`입니다.
  원/일본엔처럼 100단위로 고시하는 통화는 100으로 나눕니다.
- 주말·공휴일에는 값이 없으므로 최근 14일 중 가장 최근 영업일 값을 쓰고,
  화면에 기준일을 함께 보여줍니다. 같은 날에는 서버 메모리 캐시를 씁니다.
- 통화는 "EUR", "유로", "엔화", "USD $"처럼 적혀 있어도 ISO 코드로 바꿔
  찾습니다. 통계표에 없는 통화이거나 API 호출이 실패하면 사유를 보여주고
  은행원이 USD 환산액을 직접 입력하게 합니다.
- 인증키는 URL 경로에 들어가므로 오류 메시지와 로그에서는 가립니다.
- 환산 결과는 참고용입니다. 창구에서 적용하는 환율은 은행원이 확인합니다.
- 구현: `services/fx_rate.py`, 테스트: `tests/test_fx_rate.py`.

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

배포 환경(Render)은 `DATABASE_URL`로 PostgreSQL을 씁니다. Render가 주는
연결 문자열은 드라이버 없이 `postgresql://...` 형태인데, SQLAlchemy 2.1부터
이 주소의 기본 드라이버가 psycopg2에서 psycopg(3)로 바뀌어 빌드 단계의
`python -m database.seed`가 `No module named 'psycopg'`로 실패한 적이 있습니다.
그래서 `database/connection.py`가 드라이버 없는 `postgresql://`(와 옛 표기
`postgres://`) 주소를 `postgresql+psycopg2://`로 바꿔, 배포 의존성에 들어 있는
`psycopg2-binary`를 쓰도록 합니다. 드라이버가 이미 적힌 주소와 SQLite 주소는
그대로 둡니다.

사유코드/SWIFT 원본 데이터는 코드가 아닌 `data/reason_codes.csv`,
`data/swift_sanction_master.csv` 에서 관리합니다. `data/reason_codes.csv`는
`data/generate_reason_codes.py` 로 생성된 약 100건의 테스트용 사유코드입니다
(실제 은행 사유코드 체계가 아닌 프로토타입 시연용 데이터입니다).

`data/swift_sanction_master.csv`(총 31건)는 데모 시나리오용으로 직접
작성한 수기 큐레이션 데이터입니다 - 정상 은행 25건과 제재 은행 6건
(러시아 2·이란 2·북한·쿠바, OFAC/UN 제재 케이스)이 예상 소요시간·처리
유의사항까지 채워져 있습니다(U.S. Bank `USBKUS44XXX`, European Central
Bank `ECBFDEFFXXX` 포함). `services/ocr/mock_ocr.py` 데모 시나리오,
`tests/test_swift.py`, `tests/test_integration_flow.py`가 이 데이터를
사용합니다.

> 한때는 공개 저장소([`maranemil/swift-bic-codes-allinone`](https://github.com/maranemil/swift-bic-codes-allinone))에서
> 가져온 실제 SWIFT/BIC 데이터 109,008건을 은행명/국가 조회용으로 추가
> 적재했었지만, `is_sanctioned`가 전부 `false`로만 채워져 있어 실제 제재
> 여부와 무관하게 일괄 "정상"으로 조회되는 문제가 있었고(예: 러시아(RU)
> 은행만 2,691건이 섞여 있었음), 출처 라이선스도 불명확하고 2019년
> 스냅샷이라 오래되어 제거했습니다. 지금은 데모 시나리오와 정확히 맞는
> 수기 큐레이션 데이터만 남아 있습니다(이후 2건을 추가해 지금은 31건).

8자리 BIC로 조회하면(Branch Code 미포함) `services/swift/service.py`가
한 은행의 여러 지점 중 관례상 본점을 뜻하는 `XXX` Branch Code를 우선
매칭하고, 없으면 등재된 지점 중 하나로 폴백합니다.

`data/registered_customers.csv`(총 100건, `data/generate_registered_
customers.py`로 생성)는 **당행에 이미 등록되어 있는 고객 마스터** Mock
데이터입니다. 신청서 OCR로 매번 새로 생기는 `customer_profile`(거래
이력)과는 완전히 별개로, 은행이 사전에 보유한 고정 고객 목록을 흉내낸
것입니다. ②단계에서 거래정보를 확정하면 `services/system_lookup`이
신청서의 식별번호로 이 마스터를 먼저 조회합니다 - 있으면 그 고객의
신용등급(1~10)·연간 송금한도(USD)를 그대로 쓰고, 없으면(당행 미등록/
신규 고객) 신용등급/한도는 비운 채 나머지 항목(거래외국환은행 지정 등)만
식별정보를 해시한 결정론적 Mock 값으로 채웁니다. 개인·법인 모두 영문명
(`name_eng`)을 갖고 있고(법인은 "STEM KIND CO., LTD." 형태, 예: `(주)삼일식품`
→ `SAMIL FOODS CO., LTD.`), 당행(하나은행) 계좌번호(`account_number`,
`000-000000-00000` 3-6-5 자릿수 형식)도 보내는분 정보로 함께 갖고
있습니다. ⑧ 고객 데이터 화면에서 전체 100건을 조회할 수 있습니다
(식별번호·계좌번호는 마스킹 표시). 법인 고객의 사업자등록번호(10자리,
`XXX-XX-XXXXX`)도 실제 분류 체계를 따릅니다 - 가운데 2자리는 영리법인
본점 코드(`81`/`85`/`86`/`87`/`88`)만 쓰고, 마지막 1자리는 국세청이
공개한 검증번호 계산식(가중치 `[1,3,7,1,3,7,1,3,5]`)으로 실제 유효하게
계산합니다.

거래외국환은행 지정(`designated_bank_status`)은 단순 Y/N이 아니라 실제
"거래외국환은행 지정제도"를 반영해 **당행(SELF) 70% · 타행(OTHER) 20% ·
미지정(NONE) 10%** 3단계로 Mock 배정했습니다. 기존지정목적 코드는
**당행 지정(SELF)인 경우에만** 채우고 타행(OTHER)·미지정(NONE)은
비워둡니다 - 고객이 타행을 지정거래은행으로 등록했다면 그 지정목적은
타행에 등록된 정보라 당행 시스템이 알 수 있는 값이 아니기 때문입니다.
④ 법령·필요서류 화면에서 타행 지정 고객을 조회하면 "지정거래외국환은행
변경 절차가 필요할 수 있습니다" 경고가 함께 뜹니다. 기존지정목적 3자리
코드 체계(대분류/중분류/소분류, `services/designated_purpose_codes.py`)는
실제 외국환거래 목적코드가 아니라 이 프로젝트에서 임의로 만든 것이며,
⑩ 지정목적코드 화면에서 전체 100가지 조합을 조회할 수 있습니다.

③ 거래 문맥 분석에서 후보로 추천되는 사유코드 마스터(`ReasonCode`, DB
`reason_codes` 테이블) 전체는 ⑨ 사유코드 화면에서 검색해 조회할 수
있습니다.

**④ 법령·필요서류 화면의 "지급 절차 판정"**(`services/payment_procedure.py`)은
외국환거래규정 **제4-2조/제4-3조**(지급등의 절차 및 예외 - 증빙서류 없이
가능한 연간 누계 미화 10만불, 초과 시 건당 미화 5천불 예외)와
**제10-9조/제10-11조**(사후관리, 거래외국환은행 지정 - 지정된 은행만
사후관리 가능, 변경 시 현재 지정 은행을 경유)를 근거로, 지정거래은행
상태(당행/타행/미지정) · 증빙/무증빙 여부(은행원이 화면에서 직접 선택) ·
송금액 · 연간 누계액을 조합해 처리 가능 여부를 판정합니다. 예: 누계
7만불 고객이 3.5만불을 무증빙으로 보내려 하면 반영 후 10.5만불로 10만불을
초과해 "증빙서류 필요"로 안내됩니다.

- 정확한 금액 비교(미화 5천불/10만불)는 RAG나 LLM이 아니라 **결정론적
  Python 코드**로 계산합니다 - 이 프로젝트는 임의의 숫자 가중치를 조합한
  점수식이나 LLM의 산술 판단에 기대지 않는다는 원칙(사유코드 Vector
  Search와 동일)을 여기에도 적용했습니다. 최종 처리 가능 여부는 은행원이
  확인합니다.
- "사후관리 필요(제10-11조 지정 대상) 여부"는 사유코드 대분류가
  "자본거래"인지로 근사합니다 - 화면에도 이 근사를 명시하고, 정확한 해당
  여부는 은행원이 재확인하도록 안내합니다.
- 판정과 별개로, 근거가 된 조문 원문을 실제로 확인할 수 있도록 이 절차
  전용 검색어("지급등의 절차 예외 증빙서류 연간 누계금액..." 등)로 RAG
  검색을 한 번 더 실행해 "관련 조문 원문 확인" 펼침 메뉴에 보여줍니다
  (사유코드의 `regulation_tags`로 필터링하는 기존 "관련 법령" 검색과는
  별개 - 이 절차 조문은 거래 유형 태그와 무관하게 항상 적용되기 때문).
- 무증빙 한도는 미화 기준이라, 송금 통화가 USD가 아니면 한국은행 ECOS
  매매기준율로 미화 환산한 금액으로 판정합니다(아래 "한국은행 ECOS 환율
  API" 참고). 환산 결과와 기준일을 화면에 보여주고, 은행원이 USD 환산액을
  직접 입력하면 그 값을 우선합니다. 무증빙을 골랐을 때만 환산합니다.
- **왼쪽 "필요서류" 체크리스트와의 연동**: "무증빙"을 선택하면(제4-3조
  예외 대상 - 애초에 증빙서류가 필요 없는 거래) 사유코드의 필요서류를
  전부 체크하지 않아도 "다음" 버튼이 활성화됩니다. 체크박스 자체는
  참고용으로 계속 보여주되, 진행을 막지는 않습니다. "증빙"을 선택하면
  기존과 동일하게 전부 체크해야 다음 단계로 진행할 수 있습니다.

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
| `tests/test_vision_ocr.py` | Vision OCR의 PDF 지원(래스터화, 페이지 수, 렌더링 배율 캡)과 스키마 정규화(enum/금액) 폴백 |
| `tests/test_database_url.py` | DATABASE_URL 정규화 - 드라이버 없는 PostgreSQL 주소에 psycopg2 명시(SQLAlchemy 2.1 기본 드라이버 변경 회귀 방지) |
| `tests/test_claude_ocr.py` | Claude OCR - 키/프록시 주소/인증 헤더 설정, 요청 형식, 큰 이미지 축소, API 오류·거절 처리(네트워크 호출은 monkeypatch) |
| `tests/test_qwen_ocr.py` | Qwen Cloud OCR - API Key 검증, SSE 스트림 조각 이어붙이기, 빈 응답 처리(네트워크 호출은 monkeypatch) |
| `tests/test_embedding_client.py` | 임베딩 4단계 폴백(Ollama→Cloudflare→Qwen Cloud→해시) 전 조합의 backend_name 선택 검증 |
| `tests/test_cloudflare_embed_client.py` | Cloudflare Workers AI 임베딩 - URL/배치 분할/오류 처리(네트워크 호출은 monkeypatch) |
| `tests/test_qwen_embed_client.py` | Qwen Cloud 임베딩 - 배치 분할/순서 보존/오류 처리(네트워크 호출은 monkeypatch) |
| `tests/test_validation.py` | 금액 파싱(쉼표 등), SWIFT BIC 정규화/형식 검증 유틸리티 |
| `tests/test_llm.py` | Mock LLM 거래 문맥 구조화 (부동산/유학/무역/기타) |
| `tests/test_reason_code.py` | 사유코드 Vector Search (명확/유사 목적, 복수 후보, 매칭 없음) |
| `tests/test_law_api.py` | 국가법령정보 API JSON 파서 회귀(조문 정규화, 행정규칙 개행/삭제 항 처리, 실제 네트워크 호출 없음) |
| `tests/test_rag.py` | Chunking, PDF 로더, 법령/조문 검색, 검색 없음, PDF 출처·페이지 표시 |
| `tests/test_regulation_display.py` | 법령 원문 표시 형식(목록 번호·삭제 표시 보존) 회귀 |
| `tests/test_payment_procedure.py` | 지급등의 절차 판정(제4-2/4-3조, 제10-9/10-11조) - 지정은행 상태별 차단/허용, 누계 한도 |
| `tests/test_fx_rate.py` | 한국은행 ECOS 미화 환산 - 통화 표기 정규화, 100단위 통화, 캐시, 오류 시 인증키 노출 방지 |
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
render_api.py                # [팀 담당: 배포] netlify/ Vanilla Web UI를 Render에 배포할 때
                              # 붙이는 FastAPI 연결 계층 - services/schemas/database/rag를 그대로 재사용
requirements-render.txt      # render_api.py 배포 전용 의존성(FastAPI/uvicorn/psycopg2 등) - 메인
                              # Streamlit 앱은 그냥 requirements.txt만 쓰면 된다
netlify/                    # [팀 담당: 배포] render_api.py가 붙는 정적 Vanilla Web UI
                              # (HTML/CSS/JS, 빌드 도구 없이 Netlify에 그대로 배포)
render.yaml                  # Render Blueprint - render_api.py 배포 설정(env var, DB 등)을 코드로 관리
setup.ps1                   # 원클릭 셋업 - Windows (pip install + Ollama 설치 확인 + 모델 pull + DB seed)
setup.sh                    # 원클릭 셋업 - macOS/Linux (setup.ps1과 동일한 절차)
config/settings.py          # 환경변수 기반 전역 설정
database/                   # SQLAlchemy 모델·연결·시딩
schemas/                    # Pydantic 데이터 구조 (고객/거래/사유코드/SWIFT/분석)
rag/                        # [팀 담당: RAG] 법령 API/PDF 로더 · Chunker · Embedder · Retriever
  law_api.py                # 법령 API 원문·별지·별표 서식 수집 및 유효성 검증
  document_loader.py        # data/regulations/ PDF를 페이지 단위 텍스트로 추출(출처·페이지 보존)
  chunker.py                # 조(Article) 단위 Parent + 항·호·목 경계 기반 Child 계층적 Chunking
  embedder.py                # RAG 청크 Embedding (사유코드와 동일한 EmbeddingClient 재사용)
  sample_regulations.py     # RAG_MODE=mock용 샘플 규정 텍스트
  retriever.py              # 거래 범위 기반 검색·후보 조문 확장·근거 역할 분리
  legal_scope.py            # 거래 유형과 조문 적용 범위 판정
  form_resolver.py          # 조문이 참조하는 공식 서식과 첨부서류 해석
services/
  ollama_client.py          # LLM·임베딩 공용 Ollama Client 헬퍼 (로컬/Cloud, API Key)
  embedding_client.py       # 사유코드·RAG 공용 Embedding 클라이언트 (Ollama→Cloudflare→Qwen Cloud→해시 폴백)
  cloudflare_embed_client.py # Cloudflare Workers AI(@cf/baai/bge-m3) REST 클라이언트
  qwen_embed_client.py      # Qwen Cloud(text-embedding-v3) REST 클라이언트 - 임베딩 2차 폴백
  ocr/                      # OCR Service (Mock / Ollama Vision / Qwen Cloud / Claude)
    claude_ocr.py            # Claude Vision(Anthropic Messages API) 클라이언트 - 키/주소는 환경변수로만 받음
    qwen_ocr.py              # Qwen Cloud(qwen-vl-max) Vision-Language REST 클라이언트
    _common.py               # vision_ocr.py/qwen_ocr.py 공유 프롬프트/파싱/정규화 로직
  llm/                      # LLM Service (Mock / Ollama)
  reason_code/              # 사유코드 Vector Search 및 법령 원문 기반 필요서류 추출
  payment_procedure.py      # 지급등의 절차 판정 (외국환거래규정 제4-2/4-3조, 제10-9/10-11조)
  fx_rate.py                # 한국은행 ECOS 매매기준율로 미화 환산 (④ 무증빙 한도 판정용)
  swift/                    # SWIFT SQL 조회
  system_lookup/            # Mock System Lookup (금융결제원/Core DB/신용정보원 가정)
  designated_purpose_codes.py  # 기존지정목적 3자리 코드 체계 (대분류/중분류/소분류, 시연용 임의 정의)
data/                       # Mock 데이터(CSV), RAG 원문 PDF, SQLite, Chroma 인덱스, 참고용 실제 서식(forms/)
static/fonts/                # 하나체(Hana2) TTF 6종 - .streamlit/config.toml의 [[theme.fontFaces]]가 참조
frontend/                   # [팀 담당: 프론트엔드] Streamlit 화면
  theme.py                  # 디자인 테마 (하나은행 CI 그린 사이드바 + 화이트 카드)
  upload.py / ocr_result.py / transaction_analysis.py / regulation.py / swift.py / summary.py
                              # regulation.py는 송금 처리 조문과 필요서류 근거 조문을 분리 표시
  processing_log.py         # ⑦ 처리 로그 - COMPLETED 처리된 거래를 DB에서 조회
  customer_data.py          # ⑧ 고객 데이터 - 당행 등록 고객 마스터 100건 조회
  reason_codes.py           # ⑨ 사유코드 - 사유코드 마스터 100건 조회
  purpose_codes.py          # ⑩ 지정목적코드 - 기존지정목적 코드 100가지 조회
                              # ⑦~⑩은 ①~⑥처럼 "다음"으로 순서대로 도달하는 마법사 단계가 아니라
                              # 사이드바에서 언제든 바로 들어가는 별도 조회 화면이다(섹션 6 참고)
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

- **사이드바 자유 이동**: ①~⑥ 마법사와 ⑦~⑩ 조회 화면 어느 단계든 사이드바에서 바로 클릭해 이동할
  수 있습니다 - 이전엔 아직 도달하지 못한 단계로 가면 안전장치가 앞 단계로
  강제로 되돌려버렸지만, 은행원이 정보를 미리 알고 있어 특정 단계를 먼저
  확인/입력하고 싶은 경우가 많아 이동 자체는 항상 허용하도록 바꿨습니다.
  이전 단계 데이터 없이 어떤 단계로 바로 가면 그 화면은 빈 서식으로
  렌더링됩니다(④ 법령/필요서류처럼 사유코드가 있어야만 의미 있는 검색은
  사유코드가 없으면 실행하지 않고 빈 상태만 보여줍니다). 사이드바의
  "✅ 완료" 표시는 지금 보고 있는 단계 번호가 아니라, 각 화면의 실제
  제출/확정 액션을 거쳐 도달한 단계(`max_step_reached`) 기준이라 번호만
  옮겨 다닌 단계까지 완료로 잘못 표시되지 않습니다.
- **필요서류 체크리스트**: 사유코드 CSV에 저장된 예시 목록이 아니라 RAG가
  검색한 법령 원문과 공식 서식에서만 생성합니다. 구체적인 번호 목록·공식 서식의
  첨부서류·거래별 서류 설명을 공통 증빙 문구보다 우선하고, 각 항목에는 실제
  산출에 사용한 법령명과 조문을 기록합니다. 포괄 근거만 확인되면 이를 완전한
  서류 목록으로 표시하지 않고 추가 확인이 필요한 부분 추출로 안내합니다.
  증빙 거래에서 필수 항목을 하나라도 체크하지 않으면 "다음" 버튼이
  비활성화됩니다.
- **법령 근거 분리 표시**: 지급 절차 판정 아래의 "관련 조문 원문 확인"에는
  증빙·무증빙과 송금 처리 절차를 판단할 때 참고한 조문을 표시합니다. 오른쪽
  "관련 법령"에는 검색 후보 전체가 아니라 필요서류 산출에 실제 사용된
  `법령명 + 조문`만 표시해 두 종류의 근거가 섞이지 않게 합니다.
- **최종 처리 완료**: ②단계에서 거래정보를 확정한 적이 없으면(DB에 저장할
  레코드 자체가 없음) "✅ 처리 완료" 버튼이 비활성화되고 이유가 안내됩니다.
  SWIFT 조회 결과가 제재 데이터 등재 은행이거나 필요서류 체크가 남아있으면,
  "위 사항을 확인했으며..." 체크박스를 직접 눌러야만 버튼이 활성화됩니다
  (자동으로 막지는 않고, 은행원이 명시적으로 확인하도록 요구합니다 -
  "7. 범위 밖"의 "자동 확정하지 않음" 원칙과 일치). 완료 처리되면 ⑦ 처리
  로그에서 확인할 수 있습니다.
- **SWIFT 재조회 안내**: SWIFT BIC를 조회한 뒤 입력값을 다시 수정하면
  "다시 조회해주세요" 캡션이 뜹니다 - 다만 사이드바 자유 이동 원칙과
  맞춰 "다음" 버튼 자체를 막지는 않으므로(⑥으로 그냥 넘어갈 수도 있음),
  최종 판단은 은행원 몫입니다. 입력창에서 Enter를 누르면 "다음"이 아니라
  "조회"가 실행됩니다(`st.form`으로 감싸 폼 안의 유일한 제출 버튼에
  Enter가 연결되도록 함).
- **SWIFT 조회 결과 안내사항 확인**: 조회된 은행에 `handling_note`가 있으면
  (예: European Central Bank처럼 제재 대상은 아니지만 정책기관 성격상
  일반 개인/기업 상업 송금을 거의 받지 않는 경우) 캡션이 아니라
  `st.warning`으로 강조 표시되고, "위 안내사항을 확인했습니다" 체크박스를
  직접 눌러야만 "다음" 버튼이 활성화됩니다 - ⑥단계의 "자동으로 막지는
  않고 명시적으로 확인하도록 요구" 원칙(바로 위 "최종 처리 완료" 항목)을
  ⑤단계에도 동일하게 적용한 것입니다. `handling_note`가 없는 은행은
  이 확인 절차 없이 바로 "다음"으로 진행됩니다.
- **OCR 데이터 재확정 시 이후 단계 초기화**: 사이드바로 되돌아가 OCR 결과를
  고쳐서 다시 제출하면, 이전에 만들어진 AI 분석/사유코드/법령 검색/SWIFT
  조회 결과가 전부 초기화됩니다 - 수정 전 데이터를 기준으로 만들어진 참고
  정보가 수정 후 화면에 그대로 남아있지 않도록 합니다.
- **⑦ 처리 로그**: ①~⑥ 마법사와 달리 "다음"으로 순서대로 도달하는 단계가
  아니라 언제든 들어가는 별도 조회 화면입니다(사이드바에도 번호 없이
  구분선 아래에 표시). `TransactionStatus.COMPLETED`로 완료 처리된 거래를
  DB에서 최신순으로 보여주며, 브라우저 세션을 새로고침하거나 "새 거래
  시작"을 눌러도 DB 기록이라 사라지지 않습니다. 다만 SWIFT 제재 조회
  결과처럼 세션에만 있고 DB 컬럼이 없는 일부 정보는 로그에 포함되지
  않습니다. "OCR 수정 내역 상세"는 은행원이 ② 화면에서 실제로 고친
  필드만 OCR 인식값/확정값을 대조해 보여주며, 고객유형/거주자구분/
  수취인유형처럼 Enum 값을 갖는 필드는 `CORPORATE`/`RESIDENT` 같은 영문
  코드가 아니라 화면 표시용 한글 라벨(법인/거주자 등)로 나옵니다(프롬프트
  md 41.56 참고).
- **⑧~⑩ 조회 화면**: 고객 데이터/사유코드/지정목적코드도 ⑦ 처리 로그와
  같은 성격의 조회 전용 화면입니다(마법사 순번 아님, 사이드바에 번호 없이
  표시). 각각 검색창으로 필터링할 수 있습니다.
- **원본 신청서 PDF 미리보기**: ② OCR 결과 확인 화면에서 PDF를 업로드하면
  Vision OCR과 동일하게 `pypdfium2`로 1페이지를 이미지로 렌더링해
  보여줍니다(여러 페이지가 있어도 1페이지만).
- **Mock 시스템 조회 데이터 라벨링**: 신용정보원/금융결제원 연동을 흉내 낸
  Mock 데이터(`services/system_lookup/mock_service.py`)는 "🧪 Mock 데이터"로
  명확히 표시됩니다 - 실제 신용정보 조회 결과처럼 보이지 않도록 하기
  위함입니다.
- **임베딩 폴백 표시**: `LLM_MODE=live`인데 Ollama 임베딩 연결이 실패해
  경량 해시 임베딩으로 자동 전환된 경우, 사유코드/법령 검색 화면에 경고
  캡션이 표시됩니다 - 사이드바의 RAG 배지가 "bge-m3 + ChromaDB"로
  표시되어도 실제 검색은 해시 임베딩으로 이뤄졌을 수 있다는 걸 알리기
  위함입니다.
- **로딩 스피너 문구**: `ReasonCodeMapper`/`RagRetriever`(둘 다
  `@st.cache_resource`로 프로세스당 한 번만 생성)를 처음 만들 때 Streamlit이
  자동으로 띄우는 스피너에 `show_spinner`로 "사유코드 검색 엔진을 준비하는
  중입니다..."/"법령 검색 엔진을 준비하는 중입니다..."를 지정해뒀습니다 -
  지정하지 않으면 Streamlit 기본값인 내부 함수명(`_get_reason_code_mapper()`
  등)이 그대로 화면에 노출됩니다.

### 배포 화면(Netlify)의 확인 장치

위 항목은 Streamlit 화면 기준입니다. 실제 배포 화면(`netlify/`)은 같은
원칙("자동으로 막거나 거절하지 않고 은행원이 명시적으로 확인")을 다음과
같이 구현합니다.

- **③ 사유코드 확인**: '분석 시작' 후 사유코드 후보를 하나 선택해야
  '사유코드 확인' 버튼이 켜집니다. 그 전까지는 버튼 옆에 안내 문구가
  보입니다. 다시 분석하거나 ②를 재확정하면 후보 목록과 버튼 상태가
  초기화됩니다.
- **④ 지급절차 판정**: '증빙'이면 필요서류를 모두 체크해야 '다음'이
  켜집니다. 판정 결과가 '선택한 방식으로 처리 불가'(예: 타행 지정 고객의
  건당 미화 5,000불 초과 무증빙)면 판정 결과 아래 확인 체크를 해야
  '다음'이 켜지고, 판정을 새로 받으면 체크가 다시 풀립니다. 판정이
  '처리 가능'이면 확인 체크는 나타나지 않습니다.
- **④ 무증빙 시 필요서류**: '무증빙'을 골랐고 판정도 '무증빙으로 처리
  가능'(증빙서류 불필요)이면 필요서류 목록을 참고용으로 바꿉니다 - 제목이
  "(무증빙 - 참고용)"으로 바뀌고, "증빙서류 제출이 필요하지 않다"는 안내가
  뜨며, 체크박스는 흐리게 비활성화됩니다. 이때 ⑥ 요약의 필요서류는
  "무증빙 - 증빙서류 불필요"로 표시되고 미체크 항목으로 잡지 않습니다.
  무증빙이라도 판정이 '불가'면 목록은 그대로 두고 위 확인 체크를 요구합니다.
- **④ 미화 환산**: 무증빙이고 송금 통화가 USD가 아니면 판정 위에 환산
  결과("EUR 10,000 → USD 11,500", 적용 환율, 한국은행 ECOS 기준일)를
  보여줍니다. 자동 환산이 안 되면 사유를 보여주고, 'USD 환산액 직접 입력'
  칸에 값을 넣으면 그 값으로 다시 판정합니다.
- **⑤ SWIFT 조회**: 제재 데이터 등재 은행이거나 처리 안내사항이 있는
  은행이면 조회 결과 아래 확인 체크를 해야 '다음'이 켜집니다. 다시
  조회하면 체크가 풀립니다.
- **⑥ 최종 처리 요약**: 제재 등재 은행, 지급절차 판정 '불가', 필요서류
  미체크, SWIFT 재조회 누락이 하나라도 있으면 확인 항목으로 모아 보여주고,
  확인 체크를 해야 '처리 완료'가 켜집니다.
- **처음으로 / 새 거래 시작**: ①~⑥ 진행 중에는 페이지 제목 오른쪽에
  '처음으로' 버튼이 보입니다. 완료 처리 전이면 확인 창을 한 번 띄운 뒤,
  상태뿐 아니라 화면에 그려진 내용(원본 미리보기, 분석 결과, 후보 목록,
  고객 조회·판정, SWIFT 입력값과 결과, 요약, 확인 체크, 목차 체크 표시)까지
  모두 초기화하고 ①로 돌아갑니다. ⑥의 '새 거래 시작'도 같은 동작입니다.

---

## 7. 범위 밖 (구현하지 않음)

- 증빙서류 OCR / 자동 분류 / 자동 진위 판정 (실제 서류는 은행원이 직접 확인합니다)
- OCR/사유코드에 대한 자동 승인·거절, confidence 임계치 기반 자동 통과
- 임의의 숫자 가중치를 조합한 사유코드 점수식
- SWIFT/제재 데이터 조회만으로의 송금 가능 여부 자동 확정
- 실제 금융결제원 / 은행 Core DB / 신용정보원 연동 (Mock Service로 대체)

## 8. 알려진 제약

- 외국환거래규정이 거래별 문서명을 열거하지 않고 "지급등의 사유와 금액을
  입증하는 서류"처럼 포괄적인 증빙 범위만 규정한 경우, 시스템은 구체 서류명을
  임의로 생성하지 않습니다. 이 결과는 부분 추출로 표시되며 실제 제출 문서는
  은행원이 관련 원문과 업무 기준을 함께 확인해야 합니다.
- 법령 원문에서 필요서류 근거를 찾지 못해도 사유코드 CSV의 예시 정답으로
  대체하지 않으므로 체크리스트가 비어 있을 수 있습니다. 공식 서식의 첨부서류도
  법령 API에서 내려받은 HWPX/PDF가 정상적으로 검증·추출된 경우에만 반영됩니다.
- **테스트 3건이 실패합니다**(128건 중 125건 통과). 모두 필요서류 추출과
  관련 있습니다.
  - `test_integration_flow.py::test_end_to_end_real_estate_scenario`
  - `test_reason_code.py::test_required_documents_result_from_reason_code`
  - `test_reason_code.py::test_parenthesized_real_estate_form_name_is_extracted`

  앞의 두 건은 Mock 샘플 규정이 "부동산 매매계약서, … 서류 등을 제출"처럼
  쉼표로 나열하는 문장인데, 현재 추출 규칙이 이 형태를 읽지 못해 빈 목록이
  나오기 때문입니다. 그래서 **Mock 모드에서는 해외부동산 시나리오의 필요서류
  목록이 비어** 보입니다. 마지막 한 건은 국가법령정보 API로 받은 공식 서식
  첨부목록이 있어야 통과하므로, 법령 API 캐시가 있는 환경에서만 통과합니다.
- Vision 기반 OCR(`OCR_MODE=vision`/`qwen_cloud`/`claude`)은 PDF를 지원하지만
  **첫 페이지만 인식에 사용합니다**(`pypdfium2`로 첫 페이지를 이미지로
  변환 후 처리).
  여러 페이지가 있으면 2페이지 이후 내용은 반영되지 않으며, 이 경우 OCR
  결과 확인 화면에 경고가 함께 표시됩니다. 외화송금신청서는 1페이지에
  필요한 정보가 모두 있어 실사용에는 문제가 없습니다(2페이지는 자동화기기
  이용 신청 등 무관한 내용).
- PDF 렌더링 배율(`_PDF_RENDER_SCALE=2.0`, 약 144DPI)은 표준 A4/Letter
  신청서 기준이며, 렌더링 결과의 긴 쪽이 1800px을 넘으면 자동으로
  배율을 낮춘다(`_MAX_RENDER_DIM_PX`). 페이지 크기가 비정상적으로 큰
  PDF(예: 스캐너가 큰 캔버스로 낮은 DPI로 찍은 스캔)는 배율을 그대로
  곱하면 수천만 화소짜리 이미지가 나와 Vision 모델의 컨텍스트 크기를
  훨씬 초과할 수 있기 때문이다 - 모델은 DPI가 아니라 절대 픽셀 수로
  토큰화하므로, DPI가 낮아도 페이지 자체가 크면 토큰이 그만큼 늘어난다
  (프롬프트 md 41.52 참고).
- Vision 모델이 `customer_type`/`residence_status`/`recipient_type`을
  스키마 값(`INDIVIDUAL`/`CORPORATE`/`RESIDENT`/`NON_RESIDENT`/
  `FOREIGN_RESIDENT`)과 정확히 일치하지 않는 값(한글, 오탈자 등)으로
  반환하거나, `remittance_amount`에 쉼표·통화 기호가 섞여 있어도 OCR
  전체가 실패하지 않습니다. 억지로 추측해 매핑하지 않고 해당 필드만 비운
  채 경고를 남기므로(쉼표/통화 기호는 정리해서 파싱), ② 화면에서
  은행원이 직접 확인/입력하면 됩니다(프롬프트 md 41.53 참고). `customer_type`/
  `residence_status`는 `CustomerProfile` 스키마에 `INDIVIDUAL`/`RESIDENT`
  기본값이 있었던 탓에 한때 인식 실패 시에도 "OCR이 그렇게 인식했다"는
  것처럼 조용히 기본값이 채워졌었는데(⑦ 처리 로그의 OCR 수정 내역을
  오염시킴), 이제는 기본값 없이 미인식이면 그대로 빈 값(`None`)으로
  남습니다(프롬프트 md 41.56 참고).
- **`qwen_cloud` 모드는 `QWEN_OCR_MODEL`로 어떤 모델을 고르느냐에 따라
  인식 품질이 크게 갈립니다.** 실제 손글씨 신청서 샘플로 비교한 결과
  기본값(`qwen-vl-max`)과 `qwen-vl-plus`는 대부분 필드를 정확히
  인식했지만, 실시간 멀티모달 대화/음성용으로 튜닝된 `qwen2.5-omni-7b`는
  `customer_type`을 매번 잘못 판단하고 이름/계좌번호를 다른 필드의
  텍스트로 착각하는 등 심각하게 부정확했고, 문서 OCR 전용 모델인
  `qwen-vl-ocr`은 프롬프트의 필드 설명 문구를 값으로 그대로 베끼는
  문제가 있었습니다(`llava`와 동일한 패턴). 게다가 `qwen2.5-vl-*`
  계열은 DashScope 계정에 따라 `access_denied`(403)로 아예 호출이
  거부될 수 있습니다 - Model Studio 콘솔에서 모델별 사용 권한을 별도로
  활성화해야 하는 것으로 보입니다. 자세한 비교는 프롬프트 md 41.57
  참고.
- 로컬 Ollama Vision(`OCR_MODE=vision`, `qwen2.5vl`)이 `qwen_cloud`
  모드보다 실측 정확도가 더 높습니다 - 로컬 개발 환경에서는 `vision`을
  권장하고, 로컬 Ollama를 띄울 수 없는 배포 환경(Netlify+Render 등)에서만
  `qwen_cloud`로 대신합니다(위 "OCR 모드" 참고).
- 콘솔에 한글 로그가 깨져 보이면 터미널 인코딩이 UTF-8이 아닌 경우입니다
  (Windows `cmd`/PowerShell에서는 `chcp 65001` 실행 권장).
- Mock 모드의 경량 해시 임베딩은 실제 의미 기반 검색만큼 정교하지 않습니다.
  정확한 검색 품질 확인은 `LLM_MODE=live`(Ollama) 환경에서 확인하세요.
- SWIFT 마스터 데이터는 데모 시나리오용 수기 큐레이션 31건(정상 25 ·
  제재 6)만 있습니다. 그 외 실제 은행 BIC 코드는 등록되어 있지 않아
  조회하면 "등록되지 않은 SWIFT Code"로 뜹니다 - 실제 은행 DB 조회를
  대체하는 게 아니라 제재 조회 UX/로직 시연용입니다. 자세한 내용은
  "3. DB 초기화 / 재적재" 참고.
- **`fixar/` 가상환경을 만든 뒤 프로젝트 폴더 이름을 바꾸면
  (`mv`/Finder 이름 변경) `fixar/bin/streamlit`, `pytest`, `pip` 등
  pip이 만든 실행 스크립트가 전부 깨집니다** - 이 스크립트들의 첫 줄
  (셔뱅)에 파이썬 절대경로가 하드코딩되어 있어서입니다. 증상: 폴더명을
  바꾼 뒤 `streamlit run app.py`는 되는데 `fixar/bin/streamlit run
  app.py`나 `pytest`가 "Command not found"/"No such file or directory"로
  실패합니다. 해결: 가장 간단한 방법은 `fixar/`를 지우고
  `setup.sh`/`setup.ps1`을 다시 실행해 새로 만드는 것입니다. 가상환경을
  다시 만들기 번거로우면 아래처럼 셔뱅과 `pyvenv.cfg`의 경로를 일괄
  치환해도 됩니다(macOS/Linux 기준):
  ```bash
  OLD=/절대/경로/옛폴더명
  NEW=/절대/경로/새폴더명
  grep -rl "$OLD" fixar/bin/ | xargs sed -i '' "s|$OLD|$NEW|g"
  sed -i '' "s|$OLD|$NEW|g" fixar/pyvenv.cfg
  ```
- **Render 무료 플랜은 디스크가 영속적이지 않습니다** - 재배포/재시작마다
  `data/law_api_cache/`, `data/chroma/` 등 로컬 캐시가 사라져 처음부터
  다시 만들어집니다(국가법령정보 API 재동기화, RAG/사유코드 재인덱싱).
  일반적인 재배포/재시작에서는 자동으로 다시 채워지므로 문제가 없지만,
  국가법령정보 API의 IP 화이트리스트가 나중에 어긋나면(위 "국가법령정보
  공동활용 API" 참고) 재동기화 자체가 실패할 수 있습니다.
- ② OCR 결과 확인 화면의 "원본 신청서" 미리보기가 PDF에서 안 뜨고
  빈 화면(회색 박스)으로 남는 경우, **가장 흔한 원인은 브라우저의
  "PDF 파일은 항상 다운로드" 설정입니다**(크롬:
  `chrome://settings/content/pdfDocuments`). 이 설정이 켜져 있으면
  코드가 맞더라도 브라우저가 `<iframe>` 안에서 PDF를 뷰어로 열지 않고
  다운로드를 시도해서 미리보기 영역이 계속 비어 보입니다 - 꺼서(=크롬
  내장 PDF 뷰어로 열도록) 정상 표시되는 것을 실사용자 환경에서
  확인했습니다. 코드로 우회할 수 없는 브라우저 정책 설정이라 안내만
  가능합니다.
  그다음으로 확인할 것은 브라우저 캐시입니다 - 예전에는 `netlify/_headers`가
  `/js/*`, `/css/*`를 `max-age=3600`으로 캐시해서, 배포 직후 최대 1시간 동안
  새 `index.html`과 옛 `js/app.js`가 섞여 새 기능이 안 보일 수 있었습니다.
  지금은 두 경로 모두 `no-cache`(매번 서버에 새 버전이 있는지 확인하고,
  바뀌지 않았으면 브라우저에 있던 파일을 그대로 씀)로 바꿔 배포 즉시
  반영됩니다. 그래도 옛 화면이 보이면 `Ctrl+Shift+R` 강력 새로고침으로
  확인하세요.
  마지막으로, 신청서 파일을 업로드하면(특히 드래그앤드롭) 브라우저/OS가
  `File.type`을 빈 문자열이나 `application/octet-stream`처럼 틀린
  값으로 줄 수 있습니다. 예전에는 이 경우 `file.type==="application/pdf"`
  판정에 실패해 `<img>` 태그로 렌더링을 시도하거나, blob URL의
  Content-Type이 틀려 `<iframe>`이어도 브라우저 PDF 뷰어가 안 켜지는
  버그가 있었는데, 이제는 `file.type`보다 파일 확장자(`.pdf`/`.jpe?g`/
  `.png`)를 우선 신뢰해 PDF/이미지 여부를 판별하고 미리보기용 blob도
  확장자로 정한 MIME 타입을 명시해서 새로 만듭니다(프롬프트 md 41.61,
  41.62 참고).
