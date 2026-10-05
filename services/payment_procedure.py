"""지급등의 절차 판정 - 외국환거래규정 제4-2조~제4-4조 + 제10-9조/제10-11조.

④ 법령·필요서류 화면에서 "거주자 구분 + 지정거래은행 상태 + 증빙/무증빙 선택 +
송금액 + 연간 누계액"을 기준으로 이 송금을 당행에서 어떻게 처리할 수 있는지 판정한다.

근거 조문 (data/regulations/외국환거래규정 제2026-88호 원문, 2026-01-01 시행 개정 반영):
    - 제4-2조(지급등의 절차) ①: 지급등을 하려는 자는 원칙적으로 지급등의
      증빙서류를 제출해야 한다.
    - 제4-3조(거주자의 지급등 절차 예외) - 거주자(외국인거주자 제외)만 해당.
      ①1호: 신고 불요 거래로서 연간 누계금액이 미화 10만불 이내인 지급은 증빙서류
      없이 가능하다. 10만불은 은행·소액송금업자 등 외국환업무취급기관 전체를 합산한
      금액이다(해외송금 통합관리시스템으로 합산 관리). 2026-01-01부터 거주자 무증빙
      송금의 지정거래은행 제도는 폐지되었다.
      ①2호 가목: 연간 누계금액을 초과하여 지급하려는 경우에도 건당 미화 5천불
      이내면 증빙 없이 가능하다. 창구 기준으로 1~2회까지는 가능하지만 그 이상
      반복하면 국세청·관세청 제재 대상이 될 수 있어 안내를 붙인다.
    - 제4-4조(비거주자 또는 외국인거주자의 지급등) ①: 자금의 취득경위를 입증하는
      서류를 제출해 확인받은 경우에 지급할 수 있다. ②: 그런 서류가 없으면 연간
      미화 5만불 범위에서 지정거래외국환은행을 통해 지급할 수 있다. 그 밖에 건당
      미화 5천불 이하 송금은 지정거래은행이 아니거나 5만불을 넘어도 1~2회까지
      취득경위 입증서류 없이 처리하는 창구 기준을 따른다(반복 시 제재 안내).
    - 제10-9조(사후관리절차 등) ①: 거래외국환은행을 지정한 경우에는 그 지정된
      은행이 사후관리를 한다.
    - 제10-11조(거래외국환은행 지정 등) ①: 해외직접투자·해외부동산취득 등 열거된
      사후관리 대상 거래와 제4-4조제2항 지급은 거래외국환은행을 지정해야 한다.
      ⑤: 지정된 은행을 변경하려면 현재 지정 은행을 경유해야 한다("변경 절차").

거래외국환은행 지정 대상인지는 사유코드 구분("자본거래")으로 짐작하지 않는다. 제10-11조제1항은
해외유학·해외체재 경비(제4호, 제4-5조) 같은 경상거래도 열거하기 때문이다. AI가 제10-11조제1항의
어느 호에 해당하는지 원문 인용과 함께 고르고(services/reason_code/designation.py), 그 결과를
``designation_required``·``designation_basis``로 받는다. 판단하지 못했으면 지정 대상이 아닌 것으로
보고 ``designation_notice``로 원문 대조를 안내한다.

무증빙을 골랐는데 한도(거주자 10만불, 그 외 5만불)를 넘고 건당 5천불도 넘으면 무증빙으로
처리할 수 없으므로, 불가 판정 대신 증빙 기준으로 다시 판정해 돌려준다
(``forced_documented_reason``). 사후관리 대상 거래의 지정은행 요건은 증빙으로 해결되지
않으므로 불가 판정 그대로 둔다.

이 모듈은 임의의 숫자 가중치를 조합한 점수식이 아니라, 조문에 나온 금액
기준(미화 5천불/5만불/10만불)을 그대로 비교하는 명확한 규칙이다(섹션 12 원칙과
동일). 최종 처리 가능 여부는 은행원이 확인한다(섹션 3 원칙) - 이 모듈은
판단을 대신하지 않고 참고 정보와 근거 조문을 제시할 뿐이다.
"""

from __future__ import annotations

from dataclasses import dataclass, replace
from decimal import Decimal

ANNUAL_CUMULATIVE_LIMIT_USD = Decimal("100000")
"""제4-3조제1항제1호 - 거주자 무증빙 지급의 연간 누계 한도(미화 10만불, 전 기관 합산)."""

PER_TRANSACTION_LIMIT_USD = Decimal("5000")
"""제4-3조제1항제2호가목 - 연간 누계를 넘은 뒤에도 무증빙이 가능한 건당 한도(미화 5천불)."""

NON_RESIDENT_ANNUAL_LIMIT_USD = Decimal("50000")
"""제4-4조제2항 - 비거주자·외국인거주자가 취득경위 입증서류 없이 지정거래외국환은행을
통해 지급할 수 있는 연간 한도(미화 5만불)."""

SPLIT_REMITTANCE_NOTICE = (
    "한도를 넘은(또는 지정거래은행이 아닌) 건당 미화 5천불 이하 송금은 1~2회까지 가능하지만, "
    "그 이상 반복하면 국세청·관세청 제재 대상이 될 수 있습니다. 같은 고객의 최근 송금 "
    "횟수를 확인하세요."
)
"""한도 초과 후 건당 5천불 이하 예외로 처리할 때 붙이는 안내."""

ACQUISITION_DOCUMENT = "자금 취득경위 입증서류(외국환거래규정 제4-4조제1항)"
"""비거주자·외국인거주자가 증빙으로 지급할 때 ④ 필요서류 체크리스트에 더하는 항목."""

RESIDENT = "RESIDENT"


@dataclass(frozen=True)
class PaymentProcedureResult:
    """판정 결과. 화면에는 이 결과를 참고 정보로만 보여주고, 최종 처리
    가능 여부는 은행원이 결정한다."""

    can_proceed_as_selected: bool
    """지금 선택한 증빙/무증빙 방식으로 당행에서 처리 가능한지."""

    requires_documents: bool
    """이 거래를 처리하려면(또는 계속 처리하려면) 증빙서류가 필요한지."""

    counts_toward_cumulative: bool
    """이 금액이 연간 누계액에 반영되는지(무증빙만 반영, 증빙은 미반영)."""

    projected_cumulative_usd: Decimal | None
    """이 거래를 반영하면 연간 누계액이 얼마가 되는지(참고용, USD)."""

    message: str
    """은행원에게 보여줄 판정 설명."""

    citation: str
    """근거 조문."""

    citation_articles: tuple[str, ...] = ()
    """semantic 검색 없이 조문번호로 정확 조회할 근거 조문 목록."""

    notice: str | None = None
    """판정과 별도로 은행원에게 보여줄 주의 문구(예: 쪼개기 송금 제재 안내)."""

    additional_documents: tuple[str, ...] = ()
    """사유코드 기준 필요서류와 별도로 ④ 체크리스트에 더해야 하는 서류(항상 체크 필요)."""

    reason_documents_required: bool = True
    """사유코드 기준 필요서류를 체크해야 하는지. 거짓이면 그 목록은 참고용이다
    (무증빙 처리 가능한 경우)."""

    forced_documented_reason: str | None = None
    """무증빙을 골랐지만 한도(거주자 10만불, 그 외 5만불)를 넘고 건당 5천불도 넘어
    증빙 처리로 바꿨을 때 그 이유. 값이 있으면 이 결과는 증빙 기준 판정이고, 화면은
    증빙/무증빙 선택을 증빙으로 바꾼다."""

    small_amount_exception: bool = False
    """한도를 넘었거나 지정거래은행이 아니어서 건당 5천불 이하 예외로 처리하는지."""

    cumulative_added_usd: Decimal | None = None
    """이 판정대로 처리를 완료하면 연간 누계액에 더할 금액(무증빙으로 처리 가능한 경우의
    이번 송금액). 증빙이거나 처리할 수 없으면 None."""


def evaluate_payment_procedure(
    *, prior_small_exception_count: int = 0, designation_notice: str | None = None, **kwargs
) -> PaymentProcedureResult:
    """지급 절차를 판정한다(인자는 ``_evaluate`` 참고).

    무증빙을 골랐는데 한도를 넘고 건당 5천불도 넘으면 무증빙으로 처리할 수 없으므로,
    불가 판정 대신 증빙 기준으로 다시 판정해 돌려준다(``forced_documented_reason``).

    ``prior_small_exception_count``는 같은 고객이 올해 이미 건당 5천불 이하 예외로
    처리한 횟수다. 예외로 처리하는 판정이면 안내에 그 횟수를 덧붙인다.
    """

    result = _evaluate(**kwargs)
    if result.forced_documented_reason is not None and not kwargs.get("is_documented"):
        documented = _evaluate(**{**kwargs, "is_documented": True})
        result = replace(
            documented,
            forced_documented_reason=result.forced_documented_reason,
            citation=f"{result.citation}, {documented.citation.removeprefix('외국환거래규정 ')}",
            citation_articles=tuple(dict.fromkeys(result.citation_articles + documented.citation_articles)),
        )
    if result.counts_toward_cumulative and result.can_proceed_as_selected:
        result = replace(result, cumulative_added_usd=kwargs.get("amount_usd"))
    if result.small_amount_exception and prior_small_exception_count > 0:
        result = replace(result, notice=f"{result.notice} {_prior_exception_notice(prior_small_exception_count)}")
    if designation_notice:
        # 거래외국환은행 지정 대상인지 판단하지 못했으면 원문 대조를 안내한다.
        result = replace(result, notice=f"{result.notice} {designation_notice}" if result.notice else designation_notice)
    return result


def _prior_exception_notice(count: int) -> str:
    """같은 고객의 올해 건당 5천불 이하 예외 처리 횟수 안내."""

    if count == 1:
        return "이 고객은 올해 이 예외로 이미 1회 처리했습니다."
    return (
        f"이 고객은 올해 이 예외로 이미 {count}회 처리해, 이번 송금은 제재 대상이 될 수 "
        "있습니다. 증빙 처리를 검토하세요."
    )


def _evaluate(
    *,
    designated_bank_status: str,
    designation_required: bool,
    designation_basis: str | None = None,
    is_documented: bool,
    amount_usd: Decimal | None,
    accumulated_usd: Decimal,
    residence_status: str | None = RESIDENT,
) -> PaymentProcedureResult:
    """지급 절차를 판정한다.

    Args:
        designated_bank_status: "SELF"(당행) / "OTHER"(타행) / "NONE"(미지정).
        designation_required: 거래외국환은행 지정 대상일 수 있는 거래(근거 조문이 제10-11조제1항 열거 호의 조문)인지.
        designation_basis: 그 근거(예: "외국환거래규정 제10-11조제1항제4호: …"). 판정 문구에 넣는다.
        is_documented: 은행원이 이 거래에 대해 증빙서류(비거주자·외국인거주자는
            취득경위 입증서류)를 제출/확인받기로 했는지(참) 아니면 무증빙으로
            처리하려는지(거짓).
        amount_usd: 이번 송금액(USD). 알 수 없으면 ``None``.
        accumulated_usd: 이번 송금 반영 전 연간 누계액(USD).
        residence_status: "RESIDENT"(거주자) / "NON_RESIDENT"(비거주자) /
            "FOREIGN_RESIDENT"(외국인거주자). 비우면 거주자로 본다.
    """

    bank_label = {"SELF": "당행", "OTHER": "타행", "NONE": "미지정"}.get(
        designated_bank_status, designated_bank_status
    )
    is_resident = (residence_status or RESIDENT) == RESIDENT

    # 1. 사후관리가 필요한 거래인데 당행이 지정거래은행이 아니면, 증빙 여부와
    #    무관하게 당행에서 사후관리 자체를 할 수 없다(제10-9조제1항).
    if designation_required and designated_bank_status != "SELF":
        # 결론(지정거래은행 상태)부터 말하고 문장을 나눈다(41.133). 괄호로 끝나는 조치 문구 뒤 조사는 문구마다 맞춘다.
        if designated_bank_status == "OTHER":
            situation = "지정거래은행이 타행입니다."
            action = "먼저 지정거래외국환은행 변경 절차(제10-11조제5항 - 현재 지정 은행을 거쳐 당행의 확인을 받아야 함)를 밟아야 합니다."
        else:
            situation = "지정거래은행이 없습니다."
            action = "먼저 당행을 지정거래외국환은행으로 지정(제10-11조제1항)해야 합니다."
        return PaymentProcedureResult(
            can_proceed_as_selected=False,
            requires_documents=is_documented,
            counts_toward_cumulative=False,
            projected_cumulative_usd=None,
            message=(
                f"{situation} 이 거래는 거래외국환은행 지정 대상일 수 있습니다({designation_basis or '제10-11조제1항'}). "
                f"지정 대상이라면 당행에서 사후관리를 할 수 없으므로, {action} "
                "지정 대상이 아니라면(예: 취득이 아닌 처분대금 회수) 확인 후 진행하세요."
            ),
            citation="외국환거래규정 제10-9조제1항, 제10-11조제1항·제5항",
            citation_articles=("제10-9조", "제10-11조"),
        )

    # 2. 증빙서류를 제출/확인받는 경우 - 연간 누계액에는 반영되지 않는다.
    if is_documented:
        if not is_resident:
            return PaymentProcedureResult(
                can_proceed_as_selected=True,
                requires_documents=True,
                counts_toward_cumulative=False,
                projected_cumulative_usd=accumulated_usd,
                message=(
                    "비거주자·외국인거주자는 자금의 취득경위를 입증하는 서류(국내 급여·소득, "
                    "외국에서 받은 자금 등)를 받아 확인하면 처리 가능한 거래입니다. 아래 필요서류에 "
                    "추가했습니다. 연간 누계액에는 반영되지 않습니다."
                ),
                citation="외국환거래규정 제4-4조제1항",
                citation_articles=("제4-4조",),
                additional_documents=(ACQUISITION_DOCUMENT,),
            )
        return PaymentProcedureResult(
            can_proceed_as_selected=True,
            requires_documents=True,
            counts_toward_cumulative=False,
            projected_cumulative_usd=accumulated_usd,
            message="증빙서류로 처리 가능한 거래입니다. 연간 누계액에는 반영되지 않습니다.",
            citation="외국환거래규정 제4-2조제1항",
            citation_articles=("제4-2조",),
        )

    # 3. 무증빙 처리를 원하는 경우.
    if amount_usd is None:
        return PaymentProcedureResult(
            can_proceed_as_selected=False,
            requires_documents=False,
            counts_toward_cumulative=False,
            projected_cumulative_usd=None,
            message=(
                "송금액의 미화(USD) 환산액을 확인할 수 없어 무증빙 한도를 판정할 수 없습니다. "
                "송금액을 확인하거나 USD 환산액을 직접 입력하세요."
            ),
            citation="외국환거래규정 제4-3조제1항" if is_resident else "외국환거래규정 제4-4조제2항",
            citation_articles=("제4-3조",) if is_resident else ("제4-4조",),
        )

    projected = accumulated_usd + amount_usd

    if not is_resident:
        return _evaluate_non_resident(designated_bank_status, bank_label, amount_usd, projected)

    # 3-1. 거주자: 전 기관 합산 연간 누계 10만불 이내(제4-3조제1항제1호).
    if projected <= ANNUAL_CUMULATIVE_LIMIT_USD:
        return PaymentProcedureResult(
            can_proceed_as_selected=True,
            requires_documents=False,
            counts_toward_cumulative=True,
            projected_cumulative_usd=projected,
            message=(
                f"무증빙으로 처리 가능합니다(반영 후 연간 누계액 {projected:,.0f}달러, "
                "은행·소액송금업자 등 전 기관 합산 기준)."
            ),
            citation="외국환거래규정 제4-3조제1항제1호",
            citation_articles=("제4-3조",),
            reason_documents_required=False,
        )

    # 3-2. 누계를 넘어도 건당 5천불 이내면 무증빙 가능(제4-3조제1항제2호가목).
    if amount_usd <= PER_TRANSACTION_LIMIT_USD:
        return PaymentProcedureResult(
            can_proceed_as_selected=True,
            requires_documents=False,
            counts_toward_cumulative=True,
            projected_cumulative_usd=projected,
            message=(
                f"반영 후 연간 누계액이 {projected:,.0f}달러로 미화 {ANNUAL_CUMULATIVE_LIMIT_USD:,.0f}불을 "
                f"넘지만 건당 미화 {PER_TRANSACTION_LIMIT_USD:,.0f}불 이내라 무증빙으로 처리 가능합니다."
            ),
            citation="외국환거래규정 제4-3조제1항제2호가목",
            citation_articles=("제4-3조",),
            notice=SPLIT_REMITTANCE_NOTICE,
            reason_documents_required=False,
            small_amount_exception=True,
        )

    return PaymentProcedureResult(
        can_proceed_as_selected=False,
        requires_documents=True,
        counts_toward_cumulative=False,
        projected_cumulative_usd=projected,
        message="무증빙으로 처리할 수 없습니다.",
        citation="외국환거래규정 제4-3조제1항제1호·제2호",
        citation_articles=("제4-3조",),
        forced_documented_reason=(
            f"반영 후 연간 누계액이 {projected:,.0f}달러로 미화 {ANNUAL_CUMULATIVE_LIMIT_USD:,.0f}불을 "
            f"넘고 건당 미화 {PER_TRANSACTION_LIMIT_USD:,.0f}불도 넘어 무증빙으로 처리할 수 없습니다. "
            "증빙으로 처리합니다."
        ),
    )


def _evaluate_non_resident(
    designated_bank_status: str, bank_label: str, amount_usd: Decimal, projected: Decimal
) -> PaymentProcedureResult:
    """비거주자·외국인거주자가 취득경위 입증서류 없이 지급하려는 경우."""

    is_designated = designated_bank_status == "SELF"

    # 1. 당행이 지정거래외국환은행이고 연간 5만불 이내(제4-4조제2항).
    if is_designated and projected <= NON_RESIDENT_ANNUAL_LIMIT_USD:
        return PaymentProcedureResult(
            can_proceed_as_selected=True,
            requires_documents=False,
            counts_toward_cumulative=True,
            projected_cumulative_usd=projected,
            message=(
                "당행이 지정거래외국환은행이라 취득경위 입증서류 없이 처리 가능합니다"
                f"(반영 후 연간 누계액 {projected:,.0f}달러, 한도 미화 {NON_RESIDENT_ANNUAL_LIMIT_USD:,.0f}불)."
            ),
            citation="외국환거래규정 제4-4조제2항",
            citation_articles=("제4-4조",),
            reason_documents_required=False,
        )

    # 문장 앞부분: 허용(…넘지만 건당 5천불 이하라 가능)과 증빙 전환(…넘고 건당 5천불도 넘어 불가)의
    # 연결어가 달라 따로 만든다.
    if is_designated:
        over_limit = (
            f"반영 후 연간 누계액이 {projected:,.0f}달러로 미화 "
            f"{NON_RESIDENT_ANNUAL_LIMIT_USD:,.0f}불을 넘"
        )
        reason_allowed = f"{over_limit}지만"
        reason_forced = f"{over_limit}고 건당 미화 {PER_TRANSACTION_LIMIT_USD:,.0f}불도 넘어"
    else:
        # "미지정이고"는 어색해 지정은행이 없으면 "없고/없지만"으로 쓴다.
        bank_stem = "지정거래외국환은행이 없" if designated_bank_status == "NONE" else f"지정거래외국환은행이 {bank_label}이"
        reason_allowed = f"{bank_stem}지만"
        reason_forced = f"{bank_stem}고 건당 미화 {PER_TRANSACTION_LIMIT_USD:,.0f}불을 넘어"

    # 2. 건당 5천불 이하는 1~2회까지 취득경위 입증서류 없이 처리(창구 기준, 반복 시 제재 안내).
    if amount_usd <= PER_TRANSACTION_LIMIT_USD:
        return PaymentProcedureResult(
            can_proceed_as_selected=True,
            requires_documents=False,
            counts_toward_cumulative=True,
            projected_cumulative_usd=projected,
            message=(
                f"{reason_allowed} 건당 미화 {PER_TRANSACTION_LIMIT_USD:,.0f}불 이하라 취득경위 입증서류 없이 "
                "처리 가능합니다."
            ),
            citation="외국환거래규정 제4-4조 (건당 5천불 이하 소액 송금은 창구 기준)",
            citation_articles=("제4-4조",),
            notice=SPLIT_REMITTANCE_NOTICE,
            reason_documents_required=False,
            small_amount_exception=True,
        )

    # 3. 그 밖에는 무증빙 불가 - evaluate_payment_procedure가 증빙 기준으로 다시 판정한다.
    return PaymentProcedureResult(
        can_proceed_as_selected=False,
        requires_documents=True,
        counts_toward_cumulative=False,
        projected_cumulative_usd=projected,
        message="무증빙으로 처리할 수 없습니다.",
        citation="외국환거래규정 제4-4조제2항",
        citation_articles=("제4-4조",),
        forced_documented_reason=(
            f"{reason_forced} 무증빙으로 처리할 수 없습니다. "
            "증빙(취득경위 입증서류)으로 처리합니다."
        ),
    )
