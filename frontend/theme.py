"""공통 디자인 테마.

은행 내부 업무 시스템 느낌의 카드형 레이아웃(하나은행 CI 그린 사이드바 +
화이트 카드)을 Streamlit 기본 컴포넌트 위에 CSS로 입힌다. 실제 셀렉터는
Streamlit의 내부 ``data-testid`` 를 대상으로 하므로, Streamlit 버전이 크게
바뀌면 일부 셀렉터를 다시 확인해야 할 수 있다 (설치된 버전: streamlit>=1.38,
확인:1.62).

색상은 하나은행의 공식 브랜드 가이드 문서를 직접 확인한 것이 아니라 일반적으로
알려진 하나은행 CI 그린 톤으로 근사한 것이다. 정확한 공식 헥스코드가 있으면
``--brand`` 계열 변수만 바꾸면 된다.
"""

from __future__ import annotations

import streamlit as st

_CSS = """
<style>
:root{
  /* 하나은행 CI 그린 근사 팔레트 */
  --brand:#008485; --brand-dark:#00453D; --brand-darker:#013129; --brand-mid:#0F6E5F;
  --brand-light:#E5F4F1; --brand-light-border:#BFE0D8; --brand-light-text:#04594F;
  --ink:#172033; --muted:#68748a;
  --line:#dce3ed; --bg:#f3f6fa; --green:#16865c; --amber:#b16b00; --red:#dc2626;
}

/* 하나은행 서체(Hana2)는 .streamlit/config.toml의 [[theme.fontFaces]] +
   [theme].font 로 Streamlit 앱 전체 기본 폰트로 등록되어 있다. 여기서는
   우리가 직접 만든 커스텀 HTML(사이드바, 카드 헤더 등)에도 동일하게
   적용되도록 폰트 패밀리명을 맞춰서 한 번 더 명시한다. */
html, body, [class*="css"] { font-family: "hana2", "Noto Sans KR", Arial, sans-serif; }

/* 전체 배경 (테스트id는 태그가 버전마다 달라질 수 있어 태그명을 지정하지 않는다) */
[data-testid="stAppViewContainer"], [data-testid="stMain"] { background: var(--bg); }
[data-testid="stMainBlockContainer"] { padding-top: 1.8rem; padding-bottom: 3rem; max-width: 1200px; }
[data-testid="stHeader"] { background: transparent; }

/* 사이드바 */
section[data-testid="stSidebar"] { background: var(--brand-dark); }
section[data-testid="stSidebar"] > div { padding-top: 1.2rem; }
section[data-testid="stSidebar"] * { color: #CFE7E1; }
section[data-testid="stSidebar"] hr { border-color: #0B5347; }

/* 사이드바 네비게이션 버튼 - 화면 여유가 있어 글자를 넉넉하게 키운다 */
section[data-testid="stSidebar"] [data-testid="stButton"] button {
  background: transparent !important; border: 0 !important; box-shadow: none !important;
  text-align: left; justify-content: flex-start; color: #AFD6CD !important;
  font-weight: 600; border-radius: 8px !important; padding: 13px 14px !important; width: 100%;
}
section[data-testid="stSidebar"] [data-testid="stButton"] button:hover:not(:disabled) {
  background: var(--brand-darker) !important; color: white !important;
}
section[data-testid="stSidebar"] [data-testid="stButton"] button:disabled {
  opacity: 0.4 !important; cursor: not-allowed; color: #AFD6CD !important;
}
section[data-testid="stSidebar"] [data-testid="stButton"] button p { font-size: 16px; margin: 0; }

/* 카드: st.container(border=True, key="fx_card_...")로 만든 컨테이너만 대상으로 한다.
   Streamlit 버전에 따라 바뀌는 내부 testid/emotion 클래스에 의존하지 않고,
   우리가 직접 지정한 key(-> "st-key-<key>" 클래스)만 신뢰한다. */
[class*="st-key-fx_card"] {
  background: white !important; border: 1px solid var(--line) !important;
  border-radius: 12px !important; box-shadow: 0 2px 8px rgba(0,69,61,0.06);
}

/* 메인 영역 버튼 */
[data-testid="stMain"] button[data-testid="stBaseButton-primary"] {
  background: var(--brand); border-color: var(--brand); border-radius: 7px; font-weight: 700;
}
[data-testid="stMain"] button[data-testid="stBaseButton-primary"]:hover {
  background: var(--brand-mid); border-color: var(--brand-mid);
}
[data-testid="stMain"] button[data-testid="stBaseButton-secondary"] {
  border-radius: 7px; border-color: var(--line); color: var(--ink); font-weight: 700; background: white;
}
[data-testid="stMain"] button[data-testid="stBaseButton-secondary"]:hover:not(:disabled) {
  border-color: var(--brand); color: var(--brand);
}

/* 비활성 버튼: Streamlit이 disabled 상태에서는 primary도 secondary 스타일로
   내려버려서, primary/secondary 규칙과 무관하게 항상 회색으로 보이도록
   별도 규칙을 :disabled 전용으로 둔다 (특이도를 위해 위 규칙들과 동일하게
   button[data-testid=...] 형태를 함께 명시). */
[data-testid="stMain"] button:disabled,
[data-testid="stMain"] button[data-testid="stBaseButton-primary"]:disabled,
[data-testid="stMain"] button[data-testid="stBaseButton-secondary"]:disabled {
  background: #eef1f5 !important; border-color: #dde3ea !important;
  color: #a3adbd !important; cursor: not-allowed; font-weight: 600;
}

/* 입력 요소 (포커스 시 기본 하늘색 테두리 대신 브랜드 그린) */
[data-testid="stTextInput"] input, [data-testid="stTextArea"] textarea,
[data-testid="stNumberInput"] input {
  border-radius: 7px !important; border: 1px solid #ced7e4 !important;
}
[data-testid="stTextInput"]:focus-within input, [data-testid="stTextArea"]:focus-within textarea,
[data-testid="stNumberInput"]:focus-within input {
  border-color: var(--brand) !important; box-shadow: 0 0 0 1px var(--brand) !important;
}
[data-testid="stSelectbox"] > div > div { border-radius: 7px !important; border: 1px solid #ced7e4 !important; }
[data-testid="stSelectbox"]:focus-within > div > div {
  border-color: var(--brand) !important; box-shadow: 0 0 0 1px var(--brand) !important;
}

/* 체크박스/라디오(필요서류 체크, 사유코드 선택 등) 기본 하늘색 대신 브랜드 그린 */
input[type="checkbox"], input[type="radio"] { accent-color: var(--brand) !important; }

/* 헤딩 옆 "#" 앵커 링크 아이콘도 기본 하늘색이라 맞춘다 */
a[href^="#"] { color: var(--brand) !important; }

/* st.info() 안내 박스 - Streamlit 기본은 하늘색이라 브랜드 그린으로 덮어쓴다.
   success(초록)/warning(주황)/error(빨강)는 의미가 있는 색이라 그대로 둔다.
   실제로 눈에 보이는 배경은 안쪽(stAlertContentInfo)이 아니라 바깥쪽
   stAlertContainer가 그린다 - 안쪽만 덮으면 바깥쪽 하늘색이 테두리처럼
   비쳐 보이므로 둘 다 지정한다. :has()로 info 컨텐츠를 담은 컨테이너만
   골라서, success/warning/error 컨테이너는 건드리지 않는다. */
[data-testid="stAlertContainer"]:has([data-testid="stAlertContentInfo"]) {
  background: var(--brand-light) !important;
}
[data-testid="stAlertContentInfo"] {
  background: var(--brand-light) !important; color: var(--brand-light-text) !important;
}
[data-testid="stAlertContentInfo"] * { color: var(--brand-light-text) !important; }

/* 메트릭 */
[data-testid="stMetric"] { background: #f7f9fc; border-radius: 8px; padding: 10px 14px; }
[data-testid="stMetricLabel"] p { color: var(--muted) !important; font-size: 11px !important; }
[data-testid="stMetricValue"] { color: var(--ink); font-size: 16px; }

/* 진행률 바 */
[data-testid="stProgress"] div[role="progressbar"] > div { background: var(--green) !important; }

/* 섹션 헤더 (section_title 헬퍼) */
.fx-section-title{display:flex;gap:12px;align-items:flex-start;border-bottom:1px solid #edf0f5;padding-bottom:14px;margin-bottom:16px;}
.fx-section-title .fx-badge{width:31px;height:31px;border-radius:7px;background:var(--brand-light);color:var(--brand);display:grid;place-items:center;font-size:13px;font-weight:800;flex-shrink:0;}
.fx-section-title h2{margin:0;padding:0;font-size:17px;color:var(--ink);}
.fx-section-title p{margin:5px 0 0;color:var(--muted);font-size:12px;}

/* 사이드바 브랜드 / 정보 카드 - 화면 여유가 있어 글자를 넉넉하게 키운다 */
.fx-brand{display:flex;gap:12px;align-items:center;padding:0 4px 22px;}
.fx-brand-mark{display:grid;place-items:center;width:42px;height:42px;background:var(--brand);border-radius:10px;font-weight:800;color:white;flex-shrink:0;font-size:9px;letter-spacing:.2px;}
.fx-brand b{color:white;display:block;font-size:17px;}
.fx-brand small{color:#9CCAC0;font-size:13px;}

.fx-version-card{background:var(--brand-darker);border:1px solid #0B5347;border-radius:10px;padding:14px;display:flex;flex-direction:column;gap:10px;margin:14px 4px 0;}
.fx-version-card .fx-vc-row{display:flex;flex-direction:column;gap:2px;font-size:11px;color:#9CCAC0;letter-spacing:.3px;}
.fx-version-card .fx-vc-row b{color:white;font-weight:700;font-size:13px;line-height:1.4;word-break:break-word;}
.fx-version-card i{font-style:normal;color:#FFCF7A;font-size:11px;margin-top:6px;display:block;line-height:1.5;}

.fx-user{display:flex;gap:10px;align-items:center;border-top:1px solid #0B5347;margin:18px 4px 0;padding:16px 0 0;}
.fx-user span{width:34px;height:34px;background:var(--brand-mid);border-radius:50%;display:grid;place-items:center;flex-shrink:0;}
.fx-user b{color:white;font-size:14px;display:block;}
.fx-user small{color:#9CCAC0;font-size:13px;}

/* 페이지 상단 헤더 */
.fx-page-eyebrow{color:var(--brand);font-size:12px;font-weight:800;margin:0 0 4px;}
.fx-page-title{font-size:25px;margin:0;color:var(--ink);}

/* AI 참고정보 안내 배너 */
.fx-notice{display:flex;gap:14px;align-items:center;background:var(--brand-light);border:1px solid var(--brand-light-border);color:var(--brand-light-text);padding:12px 16px;border-radius:8px;font-size:12px;margin:18px 0;}
.fx-notice b{color:var(--brand-dark);}
</style>
"""

_STEP_HEADERS: dict[int, tuple[str, str]] = {
    1: ("신청서 업로드", "외화송금신청서 처리"),
    2: ("OCR 결과 확인", "OCR 인식 결과 확인 · 수정"),
    3: ("거래 문맥 분석", "거래 문맥 분석 · 사유코드 확인"),
    4: ("법령 · 필요서류", "관련 법령 및 필요서류 확인"),
    5: ("SWIFT 조회", "수취은행 SWIFT · 제재 조회"),
    6: ("최종 처리 요약", "외환거래 처리 요약"),
}


def inject_theme() -> None:
    st.markdown(_CSS, unsafe_allow_html=True)


def section_title(icon: str, title: str, subtitle: str | None = None) -> None:
    """카드 내부 섹션 제목을 번호/아이콘 배지가 있는 헤더로 렌더링한다."""

    subtitle_html = f"<p>{subtitle}</p>" if subtitle else ""
    st.markdown(
        f'<div class="fx-section-title"><div class="fx-badge">{icon}</div>'
        f"<div><h2>{title}</h2>{subtitle_html}</div></div>",
        unsafe_allow_html=True,
    )


def render_page_header(step: int) -> None:
    eyebrow, title = _STEP_HEADERS.get(step, ("", ""))
    st.markdown(
        f'<p class="fx-page-eyebrow">{eyebrow}</p><h1 class="fx-page-title">{title}</h1>',
        unsafe_allow_html=True,
    )


def render_notice() -> None:
    st.markdown(
        '<div class="fx-notice"><span>ℹ</span><div>'
        "<b>이 화면의 AI 분석/검색 결과는 은행원의 업무 참고 정보입니다.</b><br>"
        "법률적 최종 판단과 송금 승인 여부는 은행원이 직접 결정합니다."
        "</div></div>",
        unsafe_allow_html=True,
    )


def render_sidebar(steps: list[tuple[int, str]], current_step: int, mode_badges: list[tuple[str, str]]) -> None:
    with st.sidebar:
        st.markdown(
            '<div class="fx-brand"><div class="fx-brand-mark">FIXAR</div>'
            "<div><b>FIXAR</b><small>외화송금신청서 처리 지원</small></div></div>",
            unsafe_allow_html=True,
        )

        # 현재 단계 행만 강조 (st.container(key=...)가 만들어주는 st-key-* 클래스를 이용).
        # 주의: 사이드바는 Streamlit 레이아웃상 항상 메인 영역보다 DOM에서
        # 먼저 나오기 때문에, 이 <style> 태그가 Python에서 inject_theme()
        # 보다 "나중에" 호출되어도 실제 문서 순서는 더 앞이 될 수 있다.
        # 그래서 소스 순서에 기대지 않고, 기본 규칙
        # (section[data-testid="stSidebar"] [data-testid="stButton"] button:disabled)
        # 보다 선택자 특이도를 한 단계 더 높여서(같은 체인 + 클래스) 항상
        # 이기도록 한다.
        st.markdown(
            f"<style>"
            f'section[data-testid="stSidebar"] .st-key-fx_nav_{current_step} [data-testid="stButton"] button, '
            f'section[data-testid="stSidebar"] .st-key-fx_nav_{current_step} [data-testid="stButton"] button:disabled '
            f"{{ background:#0F6E5F !important; color:white !important; opacity:1 !important; }}"
            f'section[data-testid="stSidebar"] .st-key-fx_nav_{current_step} [data-testid="stButton"] button p '
            f"{{ color:white !important; font-weight:700 !important; }}"
            f"</style>",
            unsafe_allow_html=True,
        )

        # 이미 완료(방문)한 단계만 되돌아갈 수 있다. 아직 도달하지 못한 단계로
        # 보내면 각 화면의 안전장치가 앞 단계로 되돌려버려 "눌렀는데 딴 데로
        # 튕기는" 부자연스러운 경험이 되므로, 애초에 갈 수 없는 단계는
        # 비활성으로 표시한다. 현재 위치("▶")도 눌러봐야 의미가 없으므로
        # 비활성으로 둔다.
        for num, label in steps:
            with st.container(key=f"fx_nav_{num}"):
                if num < current_step:
                    if st.button(f"✅  {label}", key=f"fx_navbtn_{num}", use_container_width=True):
                        st.session_state.step = num
                        st.rerun()
                elif num == current_step:
                    st.button(f"▶  {label}", key=f"fx_navbtn_{num}", use_container_width=True, disabled=True)
                else:
                    st.button(f"{num}. {label}", key=f"fx_navbtn_{num}", use_container_width=True, disabled=True)

        rows = "".join(f'<div class="fx-vc-row"><span>{k}</span><b>{v}</b></div>' for k, v in mode_badges)
        st.markdown(
            f'<div class="fx-version-card">{rows}'
            "<i>⚠ Mock/데모 데이터가 포함되어 있습니다 — 실무 적용 전 검증 필요</i></div>",
            unsafe_allow_html=True,
        )

        st.markdown(
            '<div class="fx-user"><span>👤</span><div><b>은행원</b>'
            "<small>외환거래 담당</small></div></div>",
            unsafe_allow_html=True,
        )
