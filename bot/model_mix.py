"""여러 모델의 답 합치기 (F031).

문제 하나에 예측을 5번(bot/config.py PREDICTIONS_PER_RESEARCH_REPORT) 해요. 예측 모델 목록
(CLAUDE_FORECAST_MODELS)에 모델이 여럿이면 예측마다 돌아가며 맡아요: i번째 예측(0부터)은 목록의
i % 길이 번째 모델. 모델 둘이면 A·B·A·B·A(A 3번, B 2번)예요. 같은 모델을 두 번 적으면 더 자주 해요.

- 모델 자리 이름: 첫 모델은 템플릿 자리 'default'(템플릿이 꼭 있어야 하는 자리), 둘째부터 'forecaster_2',
  'forecaster_3', …. 자리마다 다른 AI 객체라 계량기(bot/call_meter.py)가 따로 세요.
- 합치기는 그대로예요: 다섯 답(모델이 섞여 있어도)을 예/아니오는 중앙값, 숫자형·단계형은 칸별 평균,
  객관식은 선택지별 평균으로 하나로 만들어요(main.py _aggregate_predictions, bot/numeric_tails.py).
- 어느 예측이 몇 번째인지는 문제마다 처음부터 세요(question_slots). 예측 5번이 동시에 돌아도 시작하는 차례
  (asyncio가 작업을 만든 차례)대로 0·1·2·3·4를 받아요. 문제 밖에서 부르면 늘 0(첫 모델)이에요.
- 모델이 하나(지금 설정)면 예측 5번 모두 'default'라 템플릿과 같아요.
- 어느 모델이 어느 예측을 냈는지는 bot/model_answers.py가 예측 객체마다 기록하고, 보고서(댓글)와 로그에 적어요(F032).
- 채점(기준 날짜 있음)이면 예측 모델 모두가 검색 없는 AI인지 조사 전에 봐요(main.py run_research, 미래 엿보기 막기).
- 모델이 둘 이상이면 봇을 만들 때 템플릿이 "There is no default for llm: 'forecaster_2'" 경고를 한 번 남겨요.
  템플릿 기본 자리에 없는 이름이라서 나는 말이고, 동작에는 영향이 없어요(기본 자리에 넣으면 모델 하나일 때도
  자리가 생겨 차례가 바뀌어서 넣지 않았어요).
"""
from __future__ import annotations

import itertools
import re
from contextlib import contextmanager
from contextvars import ContextVar
from typing import Iterator, Mapping

FIRST_PURPOSE = "default"
_EXTRA_PREFIX = "forecaster_"
_EXTRA_PURPOSE = re.compile(rf"^{_EXTRA_PREFIX}(\d+)$")

# 문제 하나의 예측 차례 세기. 문제를 시작할 때 새로 켜고, 그 문제의 예측 작업들이 같은 셈을 나눠 써요
# (asyncio 작업은 만들 때 이 값을 물려받아요. 셈 객체 하나를 함께 가리켜요).
_SLOTS: ContextVar[Iterator[int] | None] = ContextVar("nunchi_forecast_slots", default=None)
# 지금 예측하는 작업이 쓸 모델 자리 이름.
_PURPOSE: ContextVar[str] = ContextVar("nunchi_forecast_purpose", default=FIRST_PURPOSE)


def forecaster_purpose(position: int) -> str:
    """목록의 position번째(1부터) 모델의 자리 이름: 1 → 'default', 2 → 'forecaster_2', …"""
    if position < 1:
        raise ValueError(f"예측 모델 차례는 1부터예요: {position}")
    return FIRST_PURPOSE if position == 1 else f"{_EXTRA_PREFIX}{position}"


def forecast_purposes(llms: Mapping[str, object]) -> tuple[str, ...]:
    """AI 자리 사전에서 예측 모델 자리를 차례대로: 'default' 다음 forecaster_2, forecaster_3, … (숫자 차례)."""
    extras = sorted(
        (int(match.group(1)), purpose)
        for purpose in llms
        if (match := _EXTRA_PURPOSE.match(purpose))
    )
    return (FIRST_PURPOSE,) + tuple(purpose for _, purpose in extras)


def purpose_for_slot(purposes: tuple[str, ...], slot: int) -> str:
    return purposes[slot % len(purposes)]


@contextmanager
def question_slots() -> Iterator[None]:
    """이 안에서 시작한 예측은 0부터 차례를 받아요. 문제 하나를 할 때 켜요."""
    token = _SLOTS.set(itertools.count())
    try:
        yield
    finally:
        _SLOTS.reset(token)


def next_slot() -> int:
    """다음 예측 차례(0부터). 문제 밖이면 늘 0."""
    counter = _SLOTS.get()
    return 0 if counter is None else next(counter)


@contextmanager
def forecasting_with(purpose: str) -> Iterator[None]:
    """이 안의 예측은 purpose 자리 모델로 해요."""
    token = _PURPOSE.set(purpose)
    try:
        yield
    finally:
        _PURPOSE.reset(token)


def current_purpose() -> str:
    return _PURPOSE.get()
