"""③ 거래 분석 때 외부 LLM(Ollama Cloud)에 보내는 내용(services/llm/ollama_service.py)."""

from __future__ import annotations

import pytest

from schemas.analysis import TransactionAnalysisInput
from services.llm.ollama_service import _build_user_prompt


def _input(recipient_type, recipient_name):
    return TransactionAnalysisInput(raw_transaction_purpose="해외 유학비", remittance_currency="USD",
                                    remittance_amount="1000", recipient_name=recipient_name,
                                    recipient_country="US", recipient_type=recipient_type)


@pytest.mark.parametrize("recipient_type", ["INDIVIDUAL", None])
def test_individual_recipient_name_is_not_sent(recipient_type):
    prompt = _build_user_prompt(_input(recipient_type, "JOHN MICHAEL SMITH"))

    assert "JOHN MICHAEL SMITH" not in prompt
    assert "수취인: 이름 비공개" in prompt
    # 분석에 필요한 다른 항목은 그대로 보낸다.
    assert "해외 유학비" in prompt and "USD" in prompt and "수취 국가: US" in prompt


def test_corporate_recipient_name_is_sent_for_analysis():
    prompt = _build_user_prompt(_input("CORPORATE", "UNIVERSITY OF EXAMPLE"))

    assert "수취인: UNIVERSITY OF EXAMPLE (CORPORATE)" in prompt
