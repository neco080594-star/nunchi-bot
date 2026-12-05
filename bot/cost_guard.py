"""한 번 실행(run)의 AI 비용 상한.

감독 지시(2026-12-05): 한 번 실행에 AI 비용이 1달러를 넘으면 남은 문제는 건너뛰고 기록해요.

동작 방식
- 실행 전체를 `RunCostGuard`로 감싸면, forecasting_tools의 비용 계산기(litellm 기반)가
  AI 호출이 끝날 때마다 비용을 더해 줘요.
- 봇은 문제마다 조사를 시작하기 직전에 `check()`를 불러요. 상한에 닿았으면
  그 문제는 시작하지 않고 `CostLimitReached`로 건너뛰고, 건너뛴 문제 주소를 남겨요.
- 이미 진행 중인 문제는 끝까지 해요. 그래서 실제 비용은 상한을 조금 넘을 수 있어요.
"""
from __future__ import annotations

import logging
from typing import Iterable

import litellm
from forecasting_tools import MonetaryCostManager

from bot import config

logger = logging.getLogger(__name__)


class CostLimitReached(Exception):
    """비용 상한 때문에 문제를 건너뛸 때 쓰는 신호. 오류가 아니라 정해진 동작이에요."""


def _litellm_knows_price(model: str) -> bool:
    try:
        prompt_cost, completion_cost = litellm.cost_per_token(
            model=model, prompt_tokens=1000, completion_tokens=1000
        )
    except Exception:
        return False
    return (prompt_cost + completion_cost) > 0


def ensure_prices_known(models: Iterable[str]) -> list[str]:
    """litellm이 가격을 모르는 모델을 가격표에 등록해요. 등록한 모델 이름을 돌려줘요."""
    registered: list[str] = []
    for model in sorted(set(models)):
        if not model or _litellm_knows_price(model):
            continue
        input_price, output_price = config.MODEL_PRICES_PER_MTOK.get(
            model, config.UNKNOWN_MODEL_PRICE_PER_MTOK
        )
        provider, _, bare_name = model.partition("/")
        if not bare_name:
            provider, bare_name = "openai", model
        entry = {
            "input_cost_per_token": input_price / 1_000_000,
            "output_cost_per_token": output_price / 1_000_000,
            "litellm_provider": provider,
            "mode": "chat",
        }
        litellm.register_model({model: dict(entry), bare_name: dict(entry)})
        logger.warning(
            f"litellm 가격표에 없는 모델이라 가격을 직접 등록함: {model} "
            f"(입력 ${input_price}/100만 토큰, 출력 ${output_price}/100만 토큰)"
        )
        registered.append(model)
    return registered


def contains_cost_limit(error: BaseException) -> bool:
    """예외 묶음(ExceptionGroup) 안쪽까지 살펴서 비용 상한 때문에 멈춘 건지 알려 줘요."""
    seen: set[int] = set()
    stack: list[BaseException] = [error]
    while stack:
        current = stack.pop()
        if id(current) in seen:
            continue
        seen.add(id(current))
        if isinstance(current, CostLimitReached):
            return True
        if isinstance(current, BaseExceptionGroup):
            stack.extend(current.exceptions)
        for linked in (current.__cause__, current.__context__):
            if linked is not None:
                stack.append(linked)
    return False


class RunCostGuard:
    """한 번 실행 전체의 AI 비용을 재고, 상한에 닿으면 새 문제를 막아요."""

    def __init__(self, limit_usd: float = config.RUN_COST_LIMIT_USD) -> None:
        self.limit_usd = limit_usd
        self.skipped: list[str] = []
        # hard_limit=0: forecasting_tools 쪽 강제 중단은 끄고, 비용 재기만 맡겨요.
        self._tracker = MonetaryCostManager(hard_limit=0)

    def __enter__(self) -> "RunCostGuard":
        self._tracker.__enter__()
        return self

    def __exit__(self, exc_type, exc_value, traceback) -> None:
        self._tracker.__exit__(exc_type, exc_value, traceback)

    @property
    def spent_usd(self) -> float:
        return self._tracker.current_usage

    @property
    def limit_reached(self) -> bool:
        return self.limit_usd > 0 and self.spent_usd >= self.limit_usd

    def check(self, question_url: str) -> None:
        """상한에 닿았으면 이 문제를 건너뛰었다고 적고 CostLimitReached를 일으켜요."""
        if not self.limit_reached:
            return
        if question_url not in self.skipped:
            self.skipped.append(question_url)
        message = (
            f"비용 상한 ${self.limit_usd:.2f}에 닿아서 건너뜀 "
            f"(지금까지 ${self.spent_usd:.4f}): {question_url}"
        )
        logger.warning(message)
        raise CostLimitReached(message)

    def split_reports(self, reports: list) -> tuple[list, list[BaseException]]:
        """실행 결과에서 '비용 상한으로 건너뛴 문제'를 따로 떼어 내요."""
        kept: list = []
        skipped: list[BaseException] = []
        for report in reports:
            if isinstance(report, BaseException) and contains_cost_limit(report):
                skipped.append(report)
            else:
                kept.append(report)
        return kept, skipped

    def summary_text(self) -> str:
        limit = f"${self.limit_usd:.2f}" if self.limit_usd > 0 else "없음"
        lines = [
            "=" * 80,
            f"💰 이번 실행 AI 비용: ${self.spent_usd:.4f} (한 번 상한 {limit}, "
            f"한 달 목표 ${config.MONTHLY_COST_TARGET_USD:.0f})",
        ]
        if self.skipped:
            lines.append(f"⏭️  비용 상한으로 건너뛴 문제 {len(self.skipped)}개:")
            lines.extend(f"  - {url}" for url in self.skipped)
        else:
            lines.append("⏭️  비용 상한으로 건너뛴 문제: 없음")
        lines.append("=" * 80)
        return "\n".join(lines)
