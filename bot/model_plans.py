"""모델 묶음: 크레딧(돈)에 맞춰 모델을 고르는 설정값 (F033).

bot/config.py의 `MODEL_PLAN` 한 줄이 어느 묶음(MODEL_PLANS)을 쓸지 정해요. 묶음마다 자리 네 개
(SLOTS: 예측 목록·기준 확률·대신 조사·도우미)에 모델 이름이 있고, config.py가 고른 묶음을 자리별 이름
(CLAUDE_FORECAST_MODELS 등)으로 풀어 둬요. 봇(bot/llm_setup.py choose_llms)은 그 이름을 읽어요.
그래서 묶음을 바꿔도 봇 코드는 그대로예요.

이 모듈이 하는 일
- 묶음 검사(check_plans): 자리가 빠지거나 남거나, 예측 목록이 비었거나, 이름이 글자가 아니면 알려 줘요.
- 문제당 비용 추정(estimate_cost_per_question): 실제로 잰 standard 값(config.MODEL_PLAN_MEASURED_COST_PER_QUESTION_USD)
  × 가격 비율. 가격은 비용 상한(bot/cost_guard.py)이 세는 값과 같은 litellm 가격표예요(counted_price).
  - 큰 자리(예측·기준 확률)와 도우미 자리로 나눠요. 대신 조사는 검색이 실패할 때만 불려서(최근 시험 실행 0번) 빼요.
  - 예측 목록이 여럿이면 예측 5번 차례(F031)대로 평균 가격을 내요.
  - 잰 값에서 도우미 몫 h는 몰라요. 0 ~ h_max로 두고 범위로 적어요. h_max = s / (1 + s),
    s = 도우미 가격 / 큰 자리 가격(기준 묶음). 도우미(검색어·요약·답 해석)가 읽고 쓰는 양이 큰 자리(조사 글을
    예측 5번·기준 확률 1번이 매번 읽음)보다 많지 않다는 가정이에요.
  - 모델이 같은 양을 읽고 쓴다고 가정해요. 실제로는 모델마다 답 길이가 달라서 차이가 날 수 있어요.
- 로그 한 줄(describe_plan): '🧩 모델 묶음 (F033): 이름 · 자리별 모델 · 문제당 비용 · 한 번 상한에 몇 문제 ·
  한 달 목표에 몇 문제'. 비용 추정이 고장 나도 봇은 멈추지 않고 '비용 추정 못 함'만 적어요.
"""
from __future__ import annotations

import math
from collections import Counter
from typing import Mapping

from bot import config

SLOTS: tuple[str, ...] = ("forecast", "base_rate", "fallback_research", "helper")
LINE_MARK = "🧩 모델 묶음 (F033): "
# 소수 나눗셈 오차(예: 60 / 0.08000000000000002 = 749.999…)로 문제 수가 하나 적게 나오지 않게 더하는 작은 값.
_FLOOR_EPSILON = 1e-9
# 가격을 물을 때 쓰는 토큰 수. 봇 부탁 글 크기쯤이고 Haiku 5.5의 '긴 글 가격' 문턱(10만 토큰)보다 훨씬 작아요.
_PRICE_SAMPLE_TOKENS = 1_000


def check_plans(plans: Mapping[str, Mapping[str, object]]) -> list[str]:
    """묶음 목록에서 고칠 곳을 글로 모아요. 없으면 빈 목록."""
    problems: list[str] = []
    for name, plan in plans.items():
        missing = [slot for slot in SLOTS if slot not in plan]
        extra = [slot for slot in plan if slot not in SLOTS]
        if missing:
            problems.append(f"{name}: 빠진 자리 {', '.join(missing)}")
        if extra:
            problems.append(f"{name}: 모르는 자리 {', '.join(map(str, extra))}")
        forecast = plan.get("forecast")
        if "forecast" in plan and (
            not isinstance(forecast, tuple)
            or not forecast
            or not all(isinstance(m, str) and m.strip() for m in forecast)
        ):
            problems.append(f"{name}: forecast는 모델 이름 하나 이상의 묶음(tuple)이어야 해요: {forecast!r}")
        for slot in ("base_rate", "fallback_research", "helper"):
            value = plan.get(slot)
            if slot in plan and not (isinstance(value, str) and value.strip()):
                problems.append(f"{name}: {slot}는 모델 이름 글자여야 해요: {value!r}")
    return problems


def resolve(name: str) -> dict[str, tuple[str, ...] | str]:
    """묶음 이름 → 자리별 모델. 없는 이름이면 고를 수 있는 이름을 알려 주며 멈춰요."""
    plans = config.MODEL_PLANS
    if name not in plans:
        raise ValueError(f"모델 묶음 {name!r}는 없어요. 고를 수 있는 값: {', '.join(plans)}")
    plan = plans[name]
    problems = check_plans({name: plan})
    if problems:
        raise ValueError("모델 묶음 설정에 고칠 곳이 있어요: " + " / ".join(problems))
    return {slot: plan[slot] for slot in SLOTS}


def plan_model_names(plan: Mapping[str, object]) -> list[str]:
    """묶음에 나오는 모델 이름 모두(차례대로, 겹치면 한 번)."""
    names: list[str] = []
    for slot in SLOTS:
        value = plan.get(slot)
        for model in value if isinstance(value, tuple) else (value,):
            if isinstance(model, str) and model and model not in names:
                names.append(model)
    return names


def counted_price(model: str) -> tuple[float, float]:
    """비용 상한이 세는 가격(100만 토큰당 달러: 입력, 출력). litellm이 모르는 모델은 봇과 똑같이 먼저 등록해요.

    봇의 부탁 글 크기(1,000토큰)로 물어서 100만 토큰당으로 늘려요. 100만 토큰으로 바로 물으면 Haiku 5.5가
    '10만 토큰 넘는 글' 가격(0.5·2.5달러)으로 나와요. 봇 부탁 글은 그보다 훨씬 짧아서 0.1·0.5달러로 세요.
    """
    import litellm

    from bot.cost_guard import ensure_prices_known

    ensure_prices_known([model])
    input_cost, output_cost = litellm.cost_per_token(
        model=model, prompt_tokens=_PRICE_SAMPLE_TOKENS, completion_tokens=_PRICE_SAMPLE_TOKENS
    )
    scale = 1_000_000 / _PRICE_SAMPLE_TOKENS
    return float(input_cost) * scale, float(output_cost) * scale


def _forecast_price(forecast: tuple[str, ...]) -> tuple[float, float]:
    """예측 5번 차례(F031: i번째 예측은 목록의 i % 길이 번째)대로 본 평균 가격."""
    n = config.PREDICTIONS_PER_RESEARCH_REPORT
    prices = [counted_price(forecast[i % len(forecast)]) for i in range(n)]
    return (sum(p[0] for p in prices) / n, sum(p[1] for p in prices) / n)


def _ratios(new: tuple[float, float], old: tuple[float, float]) -> list[float]:
    return [new[0] / old[0], new[1] / old[1]]


def estimate_cost_per_question(name: str) -> tuple[float, float]:
    """문제당 비용 추정(낮은 끝, 높은 끝), 달러. 기준 묶음이면 잰 값 그대로."""
    plan = resolve(name)
    reference = resolve(config.MODEL_PLAN_MEASURED)
    measured = config.MODEL_PLAN_MEASURED_COST_PER_QUESTION_USD

    ref_forecast = _forecast_price(reference["forecast"])  # type: ignore[arg-type]
    ref_base = counted_price(reference["base_rate"])  # type: ignore[arg-type]
    ref_helper = counted_price(reference["helper"])  # type: ignore[arg-type]

    big = _ratios(_forecast_price(plan["forecast"]), ref_forecast) + _ratios(  # type: ignore[arg-type]
        counted_price(plan["base_rate"]), ref_base  # type: ignore[arg-type]
    )
    small = _ratios(counted_price(plan["helper"]), ref_helper)  # type: ignore[arg-type]

    # 도우미 몫의 끝(h_max): 도우미가 큰 자리만큼 읽고 쓸 때. 입력·출력 중 도우미가 비싼 쪽으로 넉넉히 잡아요.
    share = max(ref_helper[i] / min(ref_forecast[i], ref_base[i]) for i in (0, 1))
    h_max = share / (1 + share)

    def mix(h: float, big_ratio: float, small_ratio: float) -> float:
        return (1 - h) * big_ratio + h * small_ratio

    low = measured * min(mix(h, min(big), min(small)) for h in (0.0, h_max))
    high = measured * max(mix(h, max(big), max(small)) for h in (0.0, h_max))
    return low, high


def _count(budget: float, cost: float) -> int:
    return int(math.floor(budget / cost + _FLOOR_EPSILON))


def _range_text(low: float, high: float, fmt) -> str:
    a, b = fmt(low), fmt(high)
    return a if a == b else f"{a}~{b}"


def _forecast_text(forecast: tuple[str, ...]) -> str:
    n = config.PREDICTIONS_PER_RESEARCH_REPORT
    counts = Counter(forecast[i % len(forecast)] for i in range(n))
    order = list(dict.fromkeys(forecast))
    return " + ".join(f"{model} ×{counts[model]}" for model in order if counts[model])


def describe_plan(name: str) -> str:
    """로그 한 줄. 어떤 오류가 나도 봇을 멈추지 않아요."""
    try:
        plan = resolve(name)
    except Exception as error:  # noqa: BLE001 - 로그 한 줄이 봇을 멈추면 안 돼요
        return f"{LINE_MARK}{name} · 묶음을 못 읽음 ({type(error).__name__}: {error})"
    parts = [
        f"{LINE_MARK}{name}",
        f"예측 {_forecast_text(plan['forecast'])}",  # type: ignore[arg-type]
        f"기준 확률 {plan['base_rate']}",
        f"대신 조사 {plan['fallback_research']}",
        f"도우미 {plan['helper']}",
    ]
    try:
        low, high = estimate_cost_per_question(name)
        how = "시험 실행 평균" if name == config.MODEL_PLAN_MEASURED else "추정"
        parts.append(f"문제당 약 {_range_text(low, high, lambda v: f'${v:.2f}')} ({how})")
        limit = config.RUN_COST_LIMIT_USD
        if limit > 0:
            parts.append(
                f"한 번 상한 ${limit:.2f}에 약 {_range_text(_count(limit, high), _count(limit, low), str)}문제"
            )
        target = config.MONTHLY_COST_TARGET_USD
        parts.append(
            f"한 달 목표 ${target:g}에 약 {_range_text(_count(target, high), _count(target, low), str)}문제"
        )
    except Exception as error:  # noqa: BLE001
        parts.append(f"비용 추정 못 함 ({type(error).__name__})")
    return " · ".join(parts)
