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
3. 합치기(faithful_aggregate): 다섯 예측의 '봇이 뜻한 누적 분포'(정리 전, 템플릿 _get_cdf_at) 중앙값을 목표로 잡고,
   제출 정리를 한 번 거친 뒤에도 목표와 같게 나오도록 미리 맞춘 값을 넘겨요. 결과는 정리가 끝난 분포라 다시 정리하지
   않아요(standardize_cdf=False). 그래서 댓글·기록에 보이는 최종 예측 = 실제로 올라가는 값이에요.
   Metaculus 최소 규칙 때문에 맞출 수 없는 곳(봇이 0%라고 한 곳 등)은 규칙이 허락하는 가장 작은 값이 돼요.

봇의 예측 값을 바꾸는 게 아니라, 봇이 말한 분포를 제출 형식으로 옮길 때 생기던 밀림을 없애는 일이에요(10조).
날짜형은 이번에 안 바꿔요(F091에서 함께). 템플릿 함수 이름(_get_cdf_at 등)은 forecasting-tools 0.3.5 기준이에요.
"""
from __future__ import annotations

import logging
import re
from typing import Optional

import numpy as np
from forecasting_tools import NumericDistribution, NumericQuestion, Percentile
from forecasting_tools.data_models.numeric_report import NumericDefaults

from bot import config

logger = logging.getLogger(__name__)

# Metaculus 규칙: 열린 경계 밖에는 적어도 이만큼의 확률이 있어야 해요(템플릿 _standardize_cdf와 같은 값).
OPEN_BOUND_MIN = 0.001


def is_tail_question(question) -> bool:
    """숫자형과 단계형(DiscreteQuestion은 NumericQuestion의 한 종류)만. 날짜형은 아니에요."""
    return isinstance(question, NumericQuestion)


# ---- 부탁 글 ---------------------------------------------------------------------------------


def bound_numbers(question) -> tuple[float, float]:
    """부탁 글에 보여 주는 경계 숫자. main.py 범위 문장과 같아요(nominal 값이 있으면 그것)."""
    lower = question.nominal_lower_bound if question.nominal_lower_bound is not None else question.lower_bound
    upper = question.nominal_upper_bound if question.nominal_upper_bound is not None else question.upper_bound
    return lower, upper


def _outside_label(side: str, number, unit: Optional[str]) -> str:
    unit_text = f" {unit}" if unit else ""
    return f"Probability {side} {number}{unit_text}"


def final_answer_block(question) -> str:
    """끝 답 형식: (열린 아래 경계) 경계 밖 확률 → 백분위 1~99 → (열린 위 경계) 경계 밖 확률."""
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


def tail_instructions(question) -> str:
    """형식 안내에 더하는 줄: 꼬리 지점과 경계 밖 확률을 어떻게 적는지."""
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


def parser_note() -> str:
    """답 해석(parser) 부탁에 더하는 줄: 경계 밖 확률 줄은 백분위가 아니에요."""
    return (
        "- Lines that start with 'Probability below' or 'Probability above' are not percentiles (they give the chance "
        "that the outcome falls outside the question range). Do not turn them into percentiles; return only the "
        "'Percentile N' values."
    )


# ---- 답 읽기 -------------------------------------------------------------------------------------

_OUTSIDE_LINE = re.compile(
    r"^[ \t]*(?:[-*•][ \t]*)?\**[ \t]*Probability[ \t]+(below|above)\b[^\n:]*:[ \t]*\**[ \t]*"
    r"[<≤~≈]?[ \t]*(\d+(?:\.\d+)?)[ \t]*%",
    re.IGNORECASE | re.MULTILINE,
)


def read_outside_lines(text: str) -> tuple[Optional[float], Optional[float]]:
    """예측 글에서 'Probability below/above ...: N%' 줄을 읽어 (아래 밖, 위 밖) 확률(0~1)로. 없으면 None.

    같은 줄이 여러 번 있으면(초안·최종) 마지막 것을 써요. 100%를 넘으면 None이에요.
    """
    found: dict[str, Optional[float]] = {"below": None, "above": None}
    for side, number in _OUTSIDE_LINE.findall(text or ""):
        value = float(number)
        found[side.lower()] = value / 100 if 0 <= value <= 100 else None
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


def tail_knots(
    percentiles: list[Percentile],
    question,
    below: Optional[float],
    above: Optional[float],
) -> list[Percentile]:
    """봇이 말한 백분위(차례대로)에, 열린 경계마다 봇이 말한 경계 밖 확률 점을 더해요.

    - 닫힌 경계, 또는 경계 밖 줄이 없으면 점을 안 넣어요(템플릿이 하던 대로).
    - 경계와 똑같은 값의 백분위는 경계 점이 대신해요.
    """
    points = sorted(percentiles, key=lambda p: p.percentile)
    if question.open_lower_bound and below is not None:
        points = _with_bound_point(points, float(question.lower_bound), below)
    if question.open_upper_bound and above is not None:
        points = _with_bound_point(points, float(question.upper_bound), 1 - above)
    return points


def forecast_distribution(percentiles: list[Percentile], question, reasoning: str) -> NumericDistribution:
    """예측 하나: 백분위 + 경계 밖 확률 점. 템플릿 검사에 걸리면 템플릿 방식(백분위만)으로 만들어요."""
    below, above = read_outside_lines(reasoning)
    try:
        return NumericDistribution.from_question(tail_knots(percentiles, question, below, above), question)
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


def _points(heights, values, keep, gap: float = 0.0) -> list[Percentile]:
    """넘길 칸만 점으로. gap이 있으면 이웃 점과 높이 차가 gap보다 작은 칸은 건너뛰어요(첫·끝 칸은 늘 넘김)."""
    chosen: list[int] = []
    last = len(heights) - 1
    for i, (height, kept) in enumerate(zip(heights, keep)):
        if i in (0, last):
            if i == last and chosen and len(chosen) > 1 and height - heights[chosen[-1]] < gap:
                chosen.pop()
            chosen.append(i)
        elif kept and height - heights[chosen[-1]] >= gap:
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


def faithful_aggregate(predictions: list[NumericDistribution], question) -> tuple[NumericDistribution, np.ndarray]:
    """다섯 예측을 합쳐 제출할 분포를 만들어요. (분포, 목표 칸 높이)를 돌려줘요.

    목표 = 예측마다 '봇이 뜻한 누적 분포'(정리 전)의 칸별 중앙값(템플릿 합치기와 같은 '중앙값' 방식).
    정리를 한 번 거친 결과가 목표와 같아지게 정리 전 값을 되풀이해서 맞추고, 정리된 결과를 그대로 제출해요.
    """
    if not predictions:
        raise ValueError("합칠 예측이 없어요")
    _, locations = _grid(question)
    first = predictions[0]
    values = [first._cdf_location_to_nominal_location(loc) for loc in locations]
    target = np.median(
        np.array([[p._get_cdf_at(loc) for loc in locations] for p in predictions]), axis=0
    )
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


def summary_line(question, prediction_count: int, final: NumericDistribution, target: np.ndarray) -> str:
    """로그 한 줄: 실제로 올라가는 분포의 경계 밖 확률과 10·50·90% 지점, 봇 목표와 가장 큰 차이."""
    cdf = final.get_cdf()
    heights = np.array([p.percentile for p in cdf])
    values = [p.value for p in cdf]
    below = f"{heights[0] * 100:.2f}%" if question.open_lower_bound else "닫힘"
    above = f"{(1 - heights[-1]) * 100:.2f}%" if question.open_upper_bound else "닫힘"
    points = " · ".join(
        f"{int(h * 100)}%={_fmt(float(np.interp(h, heights, values)))}" for h in (0.1, 0.5, 0.9)
    )
    gap = float(np.max(np.abs(heights - target))) * 100
    return (
        f"📐 숫자 분포(F096): {question.page_url} · 예측 {prediction_count}개 · 경계 밖 아래 {below} · 위 {above} · "
        f"{points} · 봇 목표와 가장 큰 차이 {gap:.2f}%p (Metaculus 최소 확률 규칙 때문)"
    )
