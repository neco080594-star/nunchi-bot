"""숫자형·단계형 분포 꼬리를 봇이 말한 그대로 제출하기 (F096).

왜 만들었나:
- 템플릿은 10·20·40·60·80·90% 지점 여섯 개만 받고, 열린 경계 바로 위·아래에 '가장 낮은(높은) 지점의 반'(5%)을
  박고 그 사이를 직선으로 이었어요. 그래서 봇이 답을 범위 한가운데로 봐도 경계 밖에 5%씩이 갔어요.
- 제출 전 '최소 확률 깔기'(템플릿 _standardize_cdf, Metaculus 규칙: 칸마다 조금씩, 열린 쪽 밖 0.1% 이상)를
  두 번 거쳤어요. 예측 하나마다 한 번, 다섯 개를 합친 중앙값에 또 한 번. 그만큼 분포가 밀렸어요.
- 12-12 시험 실행(07ff2e0)의 46224는 다섯 예측 모두 '10% 지점 7,600,000'인데 실제로 올라간 분포의 10% 지점은
  6,916,551, 400만 아래 5.08%, 700만 아래 10.14%였어요.

하는 일:
1. 부탁 글(final_answer_block, tail_instructions): 1·5·95·99% 지점과, 열린 경계마다 '경계 밖 확률' 한 줄을 더 받아요.
2. 예측 하나(forecast_distribution): 봇이 말한 백분위 + 경계 밖 확률 점(tail_knots)으로 분포를 만들어요.
   경계 밖 확률이 백분위와 어긋나면 백분위가 먼저예요(경계 점을 이웃 백분위 사이로 맞춤). 경계 밖 줄이 없으면
   템플릿과 똑같아요.
3. 합치기(faithful_aggregate): 다섯 예측의 '봇이 뜻한 누적 분포'(정리 전, 템플릿 _get_cdf_at)를 칸별로 합친 것을
   목표로 잡고, 제출 정리를 한 번 거친 뒤에도 목표와 같게 나오도록 미리 맞춘 값을 넘겨요. 결과는 정리가 끝난 분포라 다시
   정리하지 않아요(standardize_cdf=False). 그래서 댓글·기록에 보이는 최종 예측 = 실제로 올라가는 값이에요.
   Metaculus 최소 규칙 때문에 맞출 수 없는 곳(봇이 0%라고 한 곳 등)은 규칙이 허락하는 가장 작은 값이 돼요.
   숫자형·단계형의 칸별 합치기는 F030부터 평균(분포 평균, config.NUMERIC_AGGREGATION = "mean")이에요. F096 때는 중앙값이었고
   설정을 "median"으로 두면 그대로 돌아가요. 날짜형은 중앙값 그대로예요(config.DATE_AGGREGATION, F091 시험 조건).
   맞춤이 실패하면 템플릿 길(simple_aggregate)로 같은 방식을 써요.

봇의 예측 값을 바꾸는 게 아니라, 봇이 말한 분포를 제출 형식으로 옮길 때 생기던 밀림을 없애는 일이에요(10조).

날짜형 (F091): 같은 방식을 날짜형에도 써요.
- 12-08 시험 실행(f9a27ca)의 43324(우크라이나 계엄 해제 날짜, 위 경계 2027-05-28 열림)는 봇 글이 '경계 뒤 약 90~95%'
  인데, 백분위를 경계 날짜에 겹쳐 적어서 제출 분포의 경계 뒤는 79%였고, 10% 지점(2027년 5월)과 아래 경계(2022년)를
  직선으로 이어 이미 지난 날짜(2022-05 ~ 2026-12-08)에 약 10%가 갔어요.
- 부탁 글: 1~99% 지점(날짜)과 열린 경계마다 'Probability before/after <날짜>' 줄. 아래 경계가 이미 지난 날짜면 그 줄은
  안 받아요(열린 문제라 보통 일어날 수 없어요).
- 예측 하나: 경계 점에 더해 '오늘 점'을 넣어요. 자리는 오늘 0시(UTC)가 든 제출 칸의 끝(Metaculus는 칸 안을 고르게 읽어서),
  높이는 봇이 그 앞에 둔 백분위만큼(없으면 거의 0)이라, 봇이 말한 지점은 그대로 두고 점 사이 직선이 지난 날짜에 흘리던
  확률만 없어져요. '오늘'은 부탁 글의 'Today is'와 같은 leak_guard.prompt_now(채점이면 기준 날짜 바로 앞, 9조)예요.
- 합치기: 숫자형과 같은 faithful_aggregate.
템플릿 함수 이름(_get_cdf_at 등)은 forecasting-tools 0.3.5 기준이에요.
"""
from __future__ import annotations

import logging
import re
from datetime import datetime, timezone
from typing import Optional

import numpy as np
from forecasting_tools import DateQuestion, NumericDistribution, NumericQuestion, Percentile
from forecasting_tools.data_models.numeric_report import NumericDefaults

from bot import config
from bot.leak_guard import prompt_now

logger = logging.getLogger(__name__)

# Metaculus 규칙: 열린 경계 밖에는 적어도 이만큼의 확률이 있어야 해요(템플릿 _standardize_cdf와 같은 값).
OPEN_BOUND_MIN = 0.001


def is_tail_question(question) -> bool:
    """숫자형·단계형(DiscreteQuestion은 NumericQuestion의 한 종류, F096)과 날짜형(F091)."""
    return isinstance(question, (NumericQuestion, DateQuestion))


def is_date_question(question) -> bool:
    return isinstance(question, DateQuestion)


def _bound_values(question) -> tuple[float, float]:
    """분포 계산에 쓰는 경계 값. 날짜형은 초 단위 시각(템플릿 from_question과 같음)."""
    if is_date_question(question):
        return question.lower_bound.timestamp(), question.upper_bound.timestamp()
    return float(question.lower_bound), float(question.upper_bound)


def _date_text(moment) -> str:
    if not isinstance(moment, datetime):
        moment = datetime.fromtimestamp(float(moment), tz=timezone.utc)
    return moment.astimezone(timezone.utc).strftime("%Y-%m-%d")


def today_value(question, now: Optional[datetime] = None) -> float:
    """'오늘 점' 자리: 부탁 글의 'Today is' 날짜(prompt_now, UTC)의 0시, 초 단위 시각."""
    moment = (now if now is not None else prompt_now(question)).astimezone(timezone.utc)
    return datetime(moment.year, moment.month, moment.day, tzinfo=timezone.utc).timestamp()


def _asked_sides(question, now: Optional[datetime] = None) -> tuple[bool, bool]:
    """부탁 글에서 '경계 밖 확률' 줄을 받는 쪽 (아래, 위). 열린 경계만. 날짜형 아래쪽은 경계가 오늘보다 뒤일 때만이에요
    (이미 지난 날짜 앞 확률은 묻지 않아요. 오늘 점이 그 자리를 맡아요)."""
    ask_lower = bool(question.open_lower_bound)
    if ask_lower and is_date_question(question):
        ask_lower = question.lower_bound.timestamp() > today_value(question, now)
    return ask_lower, bool(question.open_upper_bound)


# ---- 부탁 글 ---------------------------------------------------------------------------------


def bound_numbers(question) -> tuple[float, float]:
    """부탁 글에 보여 주는 경계 숫자. main.py 범위 문장과 같아요(nominal 값이 있으면 그것)."""
    lower = question.nominal_lower_bound if question.nominal_lower_bound is not None else question.lower_bound
    upper = question.nominal_upper_bound if question.nominal_upper_bound is not None else question.upper_bound
    return lower, upper


def _outside_label(side: str, number, unit: Optional[str]) -> str:
    unit_text = f" {unit}" if unit else ""
    return f"Probability {side} {number}{unit_text}"


def final_answer_block(question, now: Optional[datetime] = None) -> str:
    """끝 답 형식: (열린 아래 경계) 경계 밖 확률 → 백분위 1~99 → (열린 위 경계) 경계 밖 확률."""
    if is_date_question(question):
        return _date_final_answer_block(question, now)
    lower, upper = bound_numbers(question)
    unit = question.unit_of_measure
    percentiles = config.NUMERIC_PERCENTILES
    lines = []
    if question.open_lower_bound:
        lines.append(f"{_outside_label('below', lower, unit)}: XX%")
    for p in percentiles:
        note = ""
        if p == percentiles[0]:
            note = " (lowest number value)"
        elif p == percentiles[-1]:
            note = " (highest number value)"
        lines.append(f"Percentile {p}: XX{note}")
    if question.open_upper_bound:
        lines.append(f"{_outside_label('above', upper, unit)}: XX%")
    return "\n".join(lines)


def _date_final_answer_block(question, now: Optional[datetime]) -> str:
    """날짜형 끝 답 형식(F091): (오늘보다 뒤인 열린 아래 경계) 앞 확률 → 백분위 1~99 날짜 → (열린 위 경계) 뒤 확률."""
    ask_lower, ask_upper = _asked_sides(question, now)
    percentiles = config.NUMERIC_PERCENTILES
    lines = []
    if ask_lower:
        lines.append(f"Probability before {_date_text(question.lower_bound)}: XX%")
    for p in percentiles:
        note = ""
        if p == percentiles[0]:
            note = " (oldest date)"
        elif p == percentiles[-1]:
            note = " (newest date)"
        lines.append(f"Percentile {p}: YYYY-MM-DD{note}")
    if ask_upper:
        lines.append(f"Probability after {_date_text(question.upper_bound)}: XX%")
    return "\n".join(lines)


def tail_instructions(question, now: Optional[datetime] = None) -> str:
    """형식 안내에 더하는 줄: 꼬리 지점과 경계 밖 확률을 어떻게 적는지."""
    if is_date_question(question):
        return _date_tail_instructions(question, now)
    lower, upper = bound_numbers(question)
    first, last = config.NUMERIC_PERCENTILES[0], config.NUMERIC_PERCENTILES[-1]
    lines = [
        f"- Percentile {first} and Percentile {last} describe your tails: only {first} in 100 outcomes should fall "
        f"below your Percentile {first} value, and only {100 - last} in 100 above your Percentile {last} value."
    ]
    sides = []
    if question.open_lower_bound:
        sides.append(("below", lower, f"if your Percentile {first} value is above {lower}, it is at most {first}%"))
    if question.open_upper_bound:
        sides.append(("above", upper, f"if your Percentile {last} value is below {upper}, it is at most {100 - last}%"))
    for side, number, example in sides:
        lines.append(
            f"- The question range is open {side} {number}, so the outcome can land {side} it. On the "
            f"'Probability {side}' line, write your probability (0-100%) that the outcome lands {side} {number}. "
            f"It must agree with your percentiles ({example})."
        )
    return "\n".join(lines)


def _date_tail_instructions(question, now: Optional[datetime]) -> str:
    """날짜형 형식 안내에 더하는 줄(F091): 꼬리 지점, 오늘 앞 날짜, 경계 밖 확률."""
    ask_lower, ask_upper = _asked_sides(question, now)
    first, last = config.NUMERIC_PERCENTILES[0], config.NUMERIC_PERCENTILES[-1]
    today = _date_text(today_value(question, now))
    lines = [
        f"- Percentile {first} and Percentile {last} describe your tails: only {first} in 100 outcomes should fall "
        f"before your Percentile {first} date, and only {100 - last} in 100 after your Percentile {last} date.",
        f"- Today is {today} and the question has not resolved, so the outcome is normally not a date before today. "
        f"Unless the question can resolve to a date that has already passed, every date you give should be {today} "
        "or later.",
    ]
    sides = []
    if ask_lower:
        lower = _date_text(question.lower_bound)
        sides.append(("before", lower, f"if your Percentile {first} date is after {lower}, it is at most {first}%"))
    if ask_upper:
        upper = _date_text(question.upper_bound)
        sides.append(("after", upper, f"if your Percentile {last} date is before {upper}, it is at most {100 - last}%"))
    for side, date, example in sides:
        lines.append(
            f"- The question range is open {side} {date}, so the outcome can land {side} it. On the "
            f"'Probability {side}' line, write your probability (0-100%) that the outcome lands {side} {date}. "
            f"It must agree with your percentiles ({example})."
        )
    return "\n".join(lines)


def parser_note() -> str:
    """답 해석(parser) 부탁에 더하는 줄: 경계 밖 확률 줄은 백분위가 아니에요."""
    return (
        "- Lines that start with 'Probability below', 'Probability above', 'Probability before' or 'Probability "
        "after' are not percentiles (they give the chance that the outcome falls outside the question range). Do not "
        "turn them into percentiles; return only the 'Percentile N' values."
    )


# ---- 답 읽기 -------------------------------------------------------------------------------------

# 경계 이름 칸은 줄의 마지막 ': N%' 앞까지 무엇이든(날짜·시각의 ':'도 돼요).
_OUTSIDE_LINE = re.compile(
    r"^[ \t]*(?:[-*•][ \t]*)?\**[ \t]*Probability[ \t]+(below|above|before|after)\b[^\n]*?:[ \t]*\**[ \t]*"
    r"[<≤~≈]?[ \t]*(\d+(?:\.\d+)?)[ \t]*%",
    re.IGNORECASE | re.MULTILINE,
)
# 날짜형 낱말(before/after)은 숫자형 낱말(below/above)과 같은 쪽이에요.
_SIDE = {"below": "below", "before": "below", "above": "above", "after": "above"}


def read_outside_lines(text: str) -> tuple[Optional[float], Optional[float]]:
    """예측 글에서 'Probability below/above/before/after ...: N%' 줄을 읽어 (아래 밖, 위 밖) 확률(0~1)로. 없으면 None.

    같은 줄이 여러 번 있으면(초안·최종) 마지막 것을 써요. 100%를 넘으면 None이에요.
    """
    found: dict[str, Optional[float]] = {"below": None, "above": None}
    for side, number in _OUTSIDE_LINE.findall(text or ""):
        value = float(number)
        found[_SIDE[side.lower()]] = value / 100 if 0 <= value <= 100 else None
    return found["below"], found["above"]


# ---- 예측 하나 ----------------------------------------------------------------------------------


def _with_bound_point(points: list[Percentile], bound: float, height: float) -> list[Percentile]:
    """경계 위에 (높이, 경계) 점을 넣어요. 높이는 경계 안쪽·바깥쪽 백분위 사이로 맞춰요(백분위가 먼저)."""
    margin = config.NUMERIC_OUTSIDE_MARGIN
    under = [p.percentile for p in points if p.value < bound]
    over = [p.percentile for p in points if p.value > bound]
    floor = max(under) + margin if under else 0.0
    ceiling = min(over) - margin if over else 1.0
    if floor > ceiling:
        # 경계를 사이에 둔 두 백분위가 너무 붙어서 넣을 자리가 없어요. 템플릿 방식(직선)에 맡겨요.
        return points
    height = min(max(height, floor), ceiling)
    kept = [p for p in points if p.value != bound]
    kept.append(Percentile(percentile=height, value=bound))
    return sorted(kept, key=lambda p: p.percentile)


def _grid_edge_at_or_after(question, value: float) -> float:
    """제출 칸(201칸 등)의 경계 중 value와 같거나 뒤인 첫 자리. 템플릿과 같은 위치 계산(로그 눈금 포함)을 써요."""
    lower, upper = _bound_values(question)
    size = question.cdf_size or NumericDefaults.DEFAULT_CDF_SIZE
    probe = NumericDistribution.model_construct(
        declared_percentiles=[],
        open_upper_bound=question.open_upper_bound,
        open_lower_bound=question.open_lower_bound,
        upper_bound=upper,
        lower_bound=lower,
        zero_point=question.zero_point,
        cdf_size=size,
        is_date=is_date_question(question),
    )
    index = int(np.ceil(probe._nominal_location_to_cdf_location(value) * (size - 1) - 1e-9))
    return float(probe._cdf_location_to_nominal_location(index / (size - 1)))


def today_anchor(points: list[Percentile], question, today: float) -> float:
    """오늘 점을 둘 자리. Metaculus는 칸 안을 고르게 읽어서, 오늘 0시가 든 칸에 확률을 주면 그 일부가 지난 날짜가 돼요.
    그래서 보통은 그 칸의 끝(오늘과 같거나 뒤인 첫 칸 경계)에 둬요. 봇의 점이 오늘~그 칸 끝 사이에 있거나
    오늘이 마지막 칸이면 오늘 0시에 둬요(봇이 곧 일어난다고 본 것을 칸 끝으로 밀지 않아요)."""
    _, upper = _bound_values(question)
    edge = _grid_edge_at_or_after(question, today)
    if edge >= upper or any(today <= p.value <= edge for p in points):
        return today
    return edge


def _with_today_point(points: list[Percentile], question, today: float) -> list[Percentile]:
    """날짜형(F091): 오늘 자리(today_anchor)에 점을 넣어요. 높이는 봇이 그 앞에 둔 가장 높은 백분위 + 여유(없으면 여유만).

    봇이 말한 지점은 하나도 안 바꿔요. 오늘 앞 마지막 지점(또는 아래 경계)과 오늘 뒤 첫 지점을 잇는 직선이
    이미 지난 날짜에 흘리던 확률만 오늘 뒤로 옮겨요. 아래처럼 맞지 않으면 점을 안 넣어요(템플릿 방식):
    - 오늘이 범위 밖(아래 경계 < 오늘 < 위 경계가 아님), 또는 봇의 점이 그 자리에 딱 있음(봇이 이미 그 자리를 정함)
    - 그 자리 뒤에 점이 하나도 없음, 또는 앞뒤 점이 너무 붙어 넣을 자리가 없음
    """
    lower, upper = _bound_values(question)
    if not (lower < today < upper):
        return points
    anchor = today_anchor(points, question, today)
    if any(p.value == anchor for p in points):
        return points
    margin = config.NUMERIC_OUTSIDE_MARGIN
    under = [p.percentile for p in points if p.value < anchor]
    over = [p.percentile for p in points if p.value > anchor]
    if not over:
        return points
    height = (max(under) if under else 0.0) + margin
    if height > min(over) - margin:
        return points
    return sorted(points + [Percentile(percentile=height, value=anchor)], key=lambda p: p.percentile)


def tail_knots(
    percentiles: list[Percentile],
    question,
    below: Optional[float],
    above: Optional[float],
    now: Optional[datetime] = None,
) -> list[Percentile]:
    """봇이 말한 백분위(차례대로)에, 열린 경계마다 봇이 말한 경계 밖 확률 점을 더해요.

    - 닫힌 경계, 또는 경계 밖 줄이 없으면 점을 안 넣어요(템플릿이 하던 대로).
    - 경계와 똑같은 값의 백분위는 경계 점이 대신해요.
    - 날짜형은 오늘 점도 넣어요(F091, now가 없으면 prompt_now).
    """
    points = sorted(percentiles, key=lambda p: p.percentile)
    lower, upper = _bound_values(question)
    if question.open_lower_bound and below is not None:
        points = _with_bound_point(points, lower, below)
    if question.open_upper_bound and above is not None:
        points = _with_bound_point(points, upper, 1 - above)
    if is_date_question(question):
        points = _with_today_point(points, question, today_value(question, now))
    return points


def forecast_distribution(
    percentiles: list[Percentile], question, reasoning: str, now: Optional[datetime] = None
) -> NumericDistribution:
    """예측 하나: 백분위 + 경계 밖 확률 점(+ 날짜형은 오늘 점). 템플릿 검사에 걸리면 템플릿 방식(백분위만)으로 만들어요."""
    below, above = read_outside_lines(reasoning)
    try:
        return NumericDistribution.from_question(tail_knots(percentiles, question, below, above, now), question)
    except ValueError as error:
        logger.warning(
            f"📐 경계 밖 확률 점을 넣으면 분포 검사에 걸려서 백분위만 써요(템플릿 방식): {question.page_url} · "
            f"{type(error).__name__}: {' '.join(str(error).split())[:200]}"
        )
        return NumericDistribution.from_question(list(percentiles), question)


# ---- 합치기 --------------------------------------------------------------------------------------


def _grid(question) -> tuple[int, list[float]]:
    size = question.cdf_size or NumericDefaults.DEFAULT_CDF_SIZE
    return size, [i / (size - 1) for i in range(size)]


def _declared_mask(values: list[float], question) -> list[bool]:
    """제출 칸 중 선언할 칸. 템플릿은 닫힌 경계에서 '경계 + 여유' 안의 값을 그 자리로 옮겨서(_add_explicit_upper_
    lower_bound_percentiles) 칸이 겹쳐요. 그 안의 칸은 빼고 경계 칸만 둬요(그 사이는 템플릿이 직선으로 이어요)."""
    lower, upper = values[0], values[-1]
    span = abs(upper - lower)
    buffer = 1 if span > 100 else 0.01 * span  # 템플릿과 같은 여유
    keep = [True] * len(values)
    for i, value in enumerate(values):
        if i not in (0, len(values) - 1):
            if not question.open_lower_bound and value <= lower + buffer:
                keep[i] = False
            if not question.open_upper_bound and value >= upper - buffer:
                keep[i] = False
    return keep


def _keep_corner(chosen: list[int], i: int, heights, keep, gap: float) -> None:
    """i를 넣기 전에: 바로 앞 칸(i-1)이 건너뛰어져서 '평평하다가 갑자기 오르는' 모퉁이가 직선으로 뭉개지면 그 칸을 살려요(F091).

    날짜형 오늘 점 앞은 수백 칸이 거의 평평해서(높이 차 1e-4) gap 규칙으로 모퉁이 칸이 빠지면, 멀리 앞 점과 모퉁이 뒤 점을
    잇는 직선이 지난 날짜에 확률을 흘려요. 이웃 점 높이 차 gap 규칙(템플릿 검사 5e-05)은 그대로 지켜요:
    모퉁이 칸과 앞 점이 너무 가까우면 앞 점(첫 칸이 아니면)을 모퉁이 칸으로 바꿔요(평평한 구간이라 직선이 같아요).
    """
    j = i - 1
    a = chosen[-1]
    if gap <= 0 or j <= a or not keep[j]:
        return
    straight = heights[a] + (heights[i] - heights[a]) * (j - a) / (i - a)
    if abs(straight - heights[j]) <= gap or heights[i] - heights[j] < gap:
        return
    if heights[j] - heights[a] >= gap:
        chosen.append(j)
    elif a != 0 and len(chosen) >= 2 and heights[j] - heights[chosen[-2]] >= gap:
        chosen[-1] = j


def _points(heights, values, keep, gap: float = 0.0) -> list[Percentile]:
    """넘길 칸만 점으로. gap이 있으면 이웃 점과 높이 차가 gap보다 작은 칸은 건너뛰어요(첫·끝 칸은 늘 넘김).
    건너뛰면 직선이 크게 어긋나는 모퉁이 칸은 살려요(_keep_corner)."""
    chosen: list[int] = []
    last = len(heights) - 1
    for i, (height, kept) in enumerate(zip(heights, keep)):
        if i in (0, last):
            if i == last and chosen and len(chosen) > 1 and height - heights[chosen[-1]] < gap:
                chosen.pop()
            chosen.append(i)
        elif kept and height - heights[chosen[-1]] >= gap:
            _keep_corner(chosen, i, heights, keep, gap)
            chosen.append(i)
    return [Percentile(percentile=float(heights[i]), value=float(values[i])) for i in chosen]


def _feasible(heights: np.ndarray, question) -> np.ndarray:
    """정리 전 분포가 될 수 있게: 0~1 안, 칸마다 최소 증가, 닫힌 경계는 0과 1."""
    step = config.NUMERIC_MIN_STEP
    d = np.clip(np.asarray(heights, dtype=float), 0.0, 1.0)
    if not question.open_lower_bound:
        d[0] = 0.0
    for i in range(1, len(d)):
        d[i] = max(d[i], d[i - 1] + step)
    d[-1] = 1.0 if not question.open_upper_bound else min(d[-1], 1.0)
    for i in range(len(d) - 2, -1, -1):
        d[i] = min(d[i], d[i + 1] - step)
    d = np.clip(d, 0.0, 1.0)
    if not question.open_lower_bound:
        d[0] = 0.0
    if not question.open_upper_bound:
        d[-1] = 1.0
    return d


def _standardized(heights, values, keep, question) -> np.ndarray:
    """템플릿이 제출 전에 하는 정리(최소 확률 깔기)를 한 번 거친 칸 높이."""
    points = _points(heights, values, keep, gap=config.NUMERIC_DECLARED_GAP)
    cdf = NumericDistribution.from_question(points, question).get_cdf()
    return np.array([p.percentile for p in cdf])


# 칸별로 합치는 방식(F030). 평균 = 분포 평균(섞은 분포), 중앙값 = F096·F091까지.
# 숫자형·단계형은 config.NUMERIC_AGGREGATION, 날짜형은 config.DATE_AGGREGATION을 따라요.
AGGREGATION_METHODS = {"mean": np.mean, "median": np.median}
_METHOD_WORDS = {"mean": "평균", "median": "중앙값"}


def aggregation_method(question) -> str:
    """이 문제에 설정된 합치기 방식 이름. 모르는 값이면 조용히 다른 방식으로 넘어가지 않고 멈춰요."""
    name = "DATE_AGGREGATION" if is_date_question(question) else "NUMERIC_AGGREGATION"
    method = getattr(config, name)
    if method not in AGGREGATION_METHODS:
        raise ValueError(f"{name}은 {', '.join(AGGREGATION_METHODS)} 중 하나여야 해요: {method!r}")
    return method


def method_word(question) -> str:
    """로그에 쓰는 한국어 이름: '평균' 또는 '중앙값'."""
    return _METHOD_WORDS[aggregation_method(question)]


def combine_heights(rows, question) -> np.ndarray:
    """예측마다의 칸 높이(줄 = 예측 하나)를 칸별로 합쳐요(F030). 누적 분포는 칸마다 평균·중앙값을 내도 차례가 지켜져요."""
    return AGGREGATION_METHODS[aggregation_method(question)](np.asarray(rows, dtype=float), axis=0)


def faithful_aggregate(predictions: list[NumericDistribution], question) -> tuple[NumericDistribution, np.ndarray]:
    """다섯 예측을 합쳐 제출할 분포를 만들어요. (분포, 목표 칸 높이)를 돌려줘요.

    목표 = 예측마다 '봇이 뜻한 누적 분포'(정리 전)를 칸별로 합친 것. 숫자형·단계형은 평균(F030), 날짜형은 중앙값(F091),
    설정(NUMERIC_AGGREGATION, DATE_AGGREGATION)으로 바꿀 수 있어요.
    정리를 한 번 거친 결과가 목표와 같아지게 정리 전 값을 되풀이해서 맞추고, 정리된 결과를 그대로 제출해요.
    """
    if not predictions:
        raise ValueError("합칠 예측이 없어요")
    _, locations = _grid(question)
    first = predictions[0]
    values = [first._cdf_location_to_nominal_location(loc) for loc in locations]
    target = combine_heights([[p._get_cdf_at(loc) for loc in locations] for p in predictions], question)
    keep = _declared_mask(values, question)

    before = _feasible(target, question)
    for _ in range(config.NUMERIC_FIT_ROUNDS):
        after = _standardized(before, values, keep, question)
        adjusted = _feasible(before + (target - after), question)
        moved = float(np.max(np.abs(adjusted - before)))
        before = adjusted
        if moved < 1e-12:
            break
    posted = _standardized(before, values, keep, question)
    # 정리 결과는 열린 쪽 밖이 딱 0.1%일 수 있어요. 다시 정리하지 않는 분포를 칸으로 읽을 때 소수 오차(약 1e-16)로
    # 0.1%보다 작아지지 않게 아주 조금(NUMERIC_EDGE_MARGIN) 안쪽으로 둬요.
    edge = OPEN_BOUND_MIN + config.NUMERIC_EDGE_MARGIN
    if question.open_lower_bound:
        posted[0] = max(posted[0], edge)
    if question.open_upper_bound:
        posted[-1] = min(posted[-1], 1 - edge)

    final = NumericDistribution.from_question(_points(posted, values, keep), question, standardize_cdf=False)
    # 정리가 끝난 분포라 다시 정리하지 않아요. 그래도 실제로 나갈 값이 Metaculus 규칙을 지키는지 한 번 더 봐요.
    _check_submittable(final.get_cdf(), question)
    return final, target


def simple_aggregate(predictions: list[NumericDistribution], question) -> NumericDistribution:
    """맞춤 합치기가 실패했을 때 쓰는 템플릿 길(NumericReport.aggregate_predictions와 같음): 예측마다 정리된 칸 높이를
    칸별로 합치고 템플릿이 한 번 더 정리해요. 칸별 중앙값 자리만 설정한 방식(숫자형·단계형은 F030부터 평균)을 써요.
    설정이 "median"이면(날짜형 기본) 템플릿과 똑같아요."""
    if not predictions:
        raise ValueError("합칠 예측이 없어요")
    cdfs = [p.get_cdf() for p in predictions]
    xs = [point.value for point in cdfs[0]]
    for cdf in cdfs:
        if [point.value for point in cdf] != xs:
            raise ValueError("예측마다 칸 자리가 달라요")
    heights = combine_heights([[point.percentile for point in cdf] for cdf in cdfs], question)
    merged = [Percentile(value=x, percentile=float(h)) for x, h in zip(xs, heights)]
    return NumericDistribution.from_question(merged, question)


def _check_submittable(cdf: list[Percentile], question) -> None:
    heights = np.array([p.percentile for p in cdf])
    size = len(heights)
    steps = np.diff(heights)
    problems = []
    if size != (question.cdf_size or NumericDefaults.DEFAULT_CDF_SIZE):
        problems.append(f"칸 수 {size}")
    if steps.min() < 0.01 / (size - 1) - 1e-9:
        problems.append(f"가장 작은 증가 {steps.min():.3g}")
    if steps.max() > NumericDefaults.get_max_pmf_value(size, include_wiggle_room=False) + 1e-9:
        problems.append(f"가장 큰 증가 {steps.max():.3g}")
    if question.open_lower_bound and heights[0] < OPEN_BOUND_MIN:
        problems.append(f"아래 밖 {heights[0]:.6f}")
    if not question.open_lower_bound and heights[0] != 0.0:
        problems.append(f"닫힌 아래 {heights[0]}")
    if question.open_upper_bound and 1 - heights[-1] < OPEN_BOUND_MIN:
        problems.append(f"위 밖 {1 - heights[-1]:.6f}")
    if not question.open_upper_bound and heights[-1] != 1.0:
        problems.append(f"닫힌 위 {heights[-1]}")
    if problems:
        raise ValueError("제출 분포가 Metaculus 규칙에 안 맞아요: " + ", ".join(problems))


# ---- 기록 ----------------------------------------------------------------------------------------


def _fmt(value: float) -> str:
    return f"{value:.0f}" if abs(value) >= 1000 else f"{value:.4g}"


def log_summary(question, prediction_count: int, final: NumericDistribution, target: np.ndarray) -> None:
    logger.info(summary_line(question, prediction_count, final, target))


def _point_text(height: float, heights: np.ndarray, values: list[float], show) -> str:
    """h% 지점. 경계 밖에 있으면(분포가 그 높이에 안 닿으면) '<아래 경계'·'>위 경계'로 적어요."""
    if height < heights[0]:
        return f"<{show(values[0])}"
    if height > heights[-1]:
        return f">{show(values[-1])}"
    return show(float(np.interp(height, heights, values)))


def summary_line(question, prediction_count: int, final: NumericDistribution, target: np.ndarray) -> str:
    """로그 한 줄: 실제로 올라가는 분포의 경계 밖 확률과 10·50·90% 지점, 봇 목표와 가장 큰 차이.
    날짜형(F091)은 날짜로 적고 '오늘 앞' 확률도 적어요."""
    cdf = final.get_cdf()
    heights = np.array([p.percentile for p in cdf])
    values = [p.value for p in cdf]
    below = f"{heights[0] * 100:.2f}%" if question.open_lower_bound else "닫힘"
    above = f"{(1 - heights[-1]) * 100:.2f}%" if question.open_upper_bound else "닫힘"
    show = _date_text if is_date_question(question) else _fmt
    points = " · ".join(
        f"{int(h * 100)}%={_point_text(h, heights, values, show)}" for h in (0.1, 0.5, 0.9)
    )
    gap = float(np.max(np.abs(heights - target))) * 100
    rule = f"봇 목표와 가장 큰 차이 {gap:.2f}%p (Metaculus 최소 확률 규칙 때문)"
    combined = f"예측 {prediction_count}개 칸별 {method_word(question)}으로 합침"
    if is_date_question(question):
        today = today_value(question)
        lower, upper = _bound_values(question)
        if today <= lower:
            past = f"{heights[0] * 100:.2f}%" if question.open_lower_bound else "0.00%"
        else:
            past = f"{float(np.interp(min(today, upper), values, heights)) * 100:.2f}%"
        return (
            f"📐 날짜 분포(F091): {question.page_url} · {combined} · 오늘({_date_text(today)}) 앞 {past} · "
            f"경계 밖 앞 {below} · 뒤 {above} · {points} · {rule}"
        )
    return (
        f"📐 숫자 분포(F096): {question.page_url} · {combined} · 경계 밖 아래 {below} · 위 {above} · "
        f"{points} · {rule}"
    )
