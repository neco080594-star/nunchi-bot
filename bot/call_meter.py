"""AI 호출 계량기 (F020): 문제마다 AI를 몇 번 불렀고 추정 비용이 얼마였는지 재요.

- 봇의 AI(GeneralLlm)마다 맨 끝 호출 자리(`_mockable_direct_call_to_model`, 템플릿이 흉내 내라고 열어 둔
  자리)를 감싸서, 부를 때마다 지금 켜진 계량기에 목적(검색어·조사·기준 확률·요약·예측·답 해석)과 비용을 적어요.
  템플릿이 다시 묻기(재시도)를 하면 그 자리를 다시 지나서 한 번씩 더 세요.
  답이 안 온 호출도 세고, 비용은 몰라서 0으로 적어요. 오류는 그대로 봇에게 돌려줘요.
- 비용은 AI 응답에 붙은 값이에요. 진짜 AI면 litellm이 토큰 수와 가격표로 계산한 추정값(청구서 아님),
  가짜 AI면 0이에요.
- 계량기는 asyncio 작업마다 따로 켜져요(ContextVar, 템플릿 비용 계산기 MonetaryCostManager와 같은 방식).
  봇이 여러 문제를 함께 돌려도 문제별로 나뉘어요.
- 문제별 계량기는 봇의 `_run_individual_question`(문제 하나를 조사부터 합치기까지 하는 곳)을 감싸서 켜요.
- 봇 동작은 바꾸지 않아요. 감싼 함수는 원래 함수를 그대로 부르고 결과와 오류를 그대로 돌려줘요.
- 지금은 채점(건식 실행)에서만 달아요. 실전 봇(main.py)에는 달지 않아요.
"""
from __future__ import annotations

from contextvars import ContextVar, Token
from typing import Any, Mapping

# 봇이 쓰는 AI 목적 이름 → 사람이 읽는 이름 (점수표에 이 순서로 적어요)
# query_writer(검색어, F024)는 조사 도구가 keenable일 때만 불려요.
PURPOSE_LABELS = {
    "query_writer": "검색어",
    "researcher": "조사",
    "fallback_researcher": "AI 단독 조사",  # F029, 검색이 실패했을 때만
    "base_rate": "기준 확률",  # F027
    "summarizer": "요약",
    "default": "예측",
    "parser": "답 해석",
}

_ACTIVE: ContextVar[tuple["CallMeter", ...]] = ContextVar("nunchi_call_meters", default=())
_METERED_MARK = "_nunchi_metered_purpose"


class CallMeter:
    """`with` 안에서 부른 AI 호출을 목적별로 세고 비용을 더해요. 겹쳐 켜면 모두에 적혀요."""

    def __init__(self) -> None:
        self.calls: dict[str, int] = {}
        self.cost_usd: float = 0.0
        self._tokens: list[Token] = []

    def __enter__(self) -> "CallMeter":
        self._tokens.append(_ACTIVE.set(_ACTIVE.get() + (self,)))
        return self

    def __exit__(self, exc_type, exc_value, traceback) -> None:
        _ACTIVE.reset(self._tokens.pop())

    @property
    def total_calls(self) -> int:
        return sum(self.calls.values())

    def add(self, purpose: str, cost_usd: float) -> None:
        self.calls[purpose] = self.calls.get(purpose, 0) + 1
        self.cost_usd += cost_usd

    def merge(self, other: "CallMeter") -> None:
        for purpose, n in other.calls.items():
            self.calls[purpose] = self.calls.get(purpose, 0) + n
        self.cost_usd += other.cost_usd


def record_call(purpose: str, cost_usd: float) -> None:
    """AI 한 번 부름을 지금 켜진 모든 계량기에 적어요. 켜진 계량기가 없으면 아무 일도 안 해요."""
    for meter in _ACTIVE.get():
        meter.add(purpose, cost_usd)


def _response_cost(response: Any) -> float:
    cost = getattr(response, "cost", None)
    return float(cost) if cost else 0.0


def meter_llms(llms: Mapping[str, Any]) -> list[str]:
    """AI 객체(GeneralLlm)마다 계량기를 달아요. 단 목적 이름 목록을 돌려줘요.

    모델 이름 글자(예: 'asknews/news-summaries')는 AI 객체가 아니라 그대로 둬요.
    이미 단 AI는 다시 달지 않아요(두 번 세지 않게).
    """
    from forecasting_tools import GeneralLlm

    metered: list[str] = []
    for purpose, llm in llms.items():
        if not isinstance(llm, GeneralLlm):
            continue
        metered.append(purpose)
        if getattr(llm, _METERED_MARK, None) is not None:
            continue
        original = llm._mockable_direct_call_to_model

        async def metered_call(prompt, _original=original, _purpose=purpose):
            try:
                response = await _original(prompt)
            except BaseException:
                record_call(_purpose, 0.0)
                raise
            record_call(_purpose, _response_cost(response))
            return response

        llm._mockable_direct_call_to_model = metered_call  # type: ignore[method-assign]
        setattr(llm, _METERED_MARK, purpose)
    return metered


def _question_key(question: Any):
    post_id = getattr(question, "id_of_post", None)
    return post_id if post_id is not None else getattr(question, "page_url", None)


def meter_questions(bot: Any) -> dict[Any, CallMeter]:
    """봇이 문제 하나를 하는 동안 그 문제의 계량기를 켜요. 글 번호 → 계량기 사전을 돌려줘요.

    봇이 문제를 마치거나 실패하면 그때까지 센 값이 사전에 들어가요. 같은 글이 두 번 오면 더해요.
    """
    by_question: dict[Any, CallMeter] = {}
    original = bot._run_individual_question

    async def metered_question(question):
        meter = CallMeter()
        try:
            with meter:
                return await original(question)
        finally:
            key = _question_key(question)
            if key in by_question:
                by_question[key].merge(meter)
            else:
                by_question[key] = meter

    bot._run_individual_question = metered_question
    return by_question


def meter_bot(bot: Any) -> dict[Any, CallMeter]:
    """봇의 AI 모두에 계량기를 달고, 문제별 계량기 사전을 돌려줘요."""
    meter_llms(bot._llms)
    return meter_questions(bot)
