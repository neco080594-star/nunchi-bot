"""숫자형·단계형·날짜형: 범위 밖(특히 열린 경계 밖) 지점을 올바르게 처리 (F040).

왜:
- F096부터 예측 부탁 글이 1%·99% 지점을 받아요. 열린 경계 문제에서 봇은 꼬리를 범위 밖 멀리 둘 수 있어요
  (예: 범위 0~100인데 '99% 지점 350', 로그 눈금 10~100,000인데 '99% 지점 500,000').
- 템플릿(forecasting-tools NumericDistribution) 검사는 이런 예측을 통째로 버려요.
  ① 지점이 '경계 ± 범위의 2배'보다 멀면 'far exceeding the bounds'
  ② 범위 ± 25% 안에 지점이 하나도 없으면 'No declared percentiles are within the range'
  ③ 로그 눈금 문제에서 지점이 0점(zero point)보다 작으면 'less than the zero point'
  봇 코드의 다른 길(백분위만 쓰는 템플릿 방식)도 같은 검사에 걸려서 그 예측은 실패했어요. 다섯 개가 다 그러면 그 문제는
  예측 없이 끝나요. 같은 봇 말이 경계에서 조금만 밖이면(예: '99% 지점 250') 잘 나가는데, 멀면 버려지는 셈이에요.
- 열린 경계 밖 지점은 '경계 밖 확률'만 정해요(Metaculus는 경계 안 201칸과 양 끝 밖 확률만 받아요). 그래서 경계 높이만
  템플릿이 하던 계산 그대로(경계 밖 줄이 있으면 그 점, 없으면 이웃 두 지점 사이 직선, 로그 눈금이면 로그 위치로) 정하고,
  경계 밖 지점은 빼도 제출 분포는 하나도 안 바뀌어요. 닫힌 경계 밖 지점은 템플릿이 어차피 '경계 - 여유'로 옮기니 경계로
  옮겨요.
- 템플릿 검사가 받는 예측(지금 잘 나가는 예측)은 한 글자도 안 바꿔요. 걸릴 때만 이렇게 정리해서 다시 만들어요.

시험이 보는 것:
- 걸리던 모양 12가지(선형·로그 눈금·단계형·날짜형, 위·아래·양쪽, 경계 밖 줄 있음·없음, 닫힌 경계, 0점 아래, 범위 안
  지점 없음)가 이제 예측이 되고, 제출 칸 201개 높이가 '템플릿 계산을 검사 없이 했을 때'와 같아요(따로 계산한 값과 비교).
- 진짜 봇 흐름(main.py, 가짜 AI)에서 다섯 예측이 모두 살아남고 제출 분포가 Metaculus 규칙을 지켜요.
- 지금 잘 나가는 예측은 그대로(지킴 시험), 무작위 600가지 모양에서 실패 0번.
- 정리했을 때만 로그 '📐 범위 밖 지점 (F040)' 한 줄, 시험 실행 기록 latest.md '범위 밖 지점 (F040)' 칸.
"""
from __future__ import annotations

import asyncio
import logging
import random
import re
from datetime import datetime, timezone

import numpy as np
import pytest
from forecasting_tools import DateQuestion, NumericDistribution, Percentile
from forecasting_tools.data_models.data_organizer import DataOrganizer
from forecasting_tools.data_models.numeric_report import NumericDefaults

from bot import config
from bot import numeric_tails as nt
from bot import run_report
from bot.dryrun import block_network
from bot.fake_llm import FakeLlm, fake_llms
from bot.fixtures import load_fixture_post_json

LINE_MARK = "📐 범위 밖 지점 (F040): "


# ---- 문제 만들기 ------------------------------------------------------------------------------


def numeric_question(lower, upper, open_lower, open_upper, kind="numeric", zero_point=None, nominal=None, count=None):
    """가짜 숫자형(단계형) 문제 파일의 범위·열림·0점만 바꿔서. 로그 눈금은 zero_point(경계보다 작아야 해요)."""
    post = load_fixture_post_json(kind)
    q = post["question"]
    q["open_lower_bound"] = open_lower
    q["open_upper_bound"] = open_upper
    low_name, high_name = nominal if nominal is not None else (lower, upper)
    q["scaling"].update(
        range_min=lower,
        range_max=upper,
        nominal_min=low_name,
        nominal_max=high_name,
        zero_point=zero_point,
        open_lower_bound=open_lower,
        open_upper_bound=open_upper,
    )
    if count is not None:
        q["scaling"]["inbound_outcome_count"] = count
    return DataOrganizer.get_question_from_post_json(post)


def date_question():
    """2027-01-01(닫힘) ~ 2032-01-01(열림). 오늘(2026-12)은 범위 앞이라 '오늘 점'이 안 들어가요."""
    return DateQuestion(
        question_text="When will the fictional Nunchiville tram open?",
        page_url="https://www.metaculus.com/questions/900099/",
        id_of_question=900099,
        id_of_post=900099,
        lower_bound=datetime(2027, 1, 1, tzinfo=timezone.utc),
        upper_bound=datetime(2032, 1, 1, tzinfo=timezone.utc),
        open_lower_bound=False,
        open_upper_bound=True,
    )


def _ts(year, month=1, day=1) -> float:
    return datetime(year, month, day, tzinfo=timezone.utc).timestamp()


def pts(stated: dict) -> list[Percentile]:
    return [Percentile(percentile=p / 100, value=float(v)) for p, v in sorted(stated.items())]


def answer_text(stated: dict, below=None, above=None, below_label="X", above_label="X") -> str:
    lines = []
    if below is not None:
        lines.append(f"Probability below {below_label}: {below}%")
    lines += [f"Percentile {p}: {v}" for p, v in sorted(stated.items())]
    if above is not None:
        lines.append(f"Probability above {above_label}: {above}%")
    return "\n".join(lines)


# ---- 따로 만든 계산 (템플릿 계산을 검사 없이) --------------------------------------------------


def unchecked(points, question) -> NumericDistribution:
    """템플릿 분포를 검사 없이 만들어요(model_construct). _get_cdf_at은 템플릿 그대로의 계산(경계 점 더하기 + 직선)."""
    lower, upper = nt._bound_values(question)
    return NumericDistribution.model_construct(
        declared_percentiles=list(points),
        open_upper_bound=question.open_upper_bound,
        open_lower_bound=question.open_lower_bound,
        upper_bound=upper,
        lower_bound=lower,
        zero_point=question.zero_point,
        cdf_size=question.cdf_size,
        is_date=isinstance(question, DateQuestion),
        standardize_cdf=True,
    )


def grid_heights(dist, question) -> np.ndarray:
    """정리 전 칸 높이(제출 칸 자리마다 _get_cdf_at). 제출 분포 = 이 값에 템플릿 정리를 한 번.
    템플릿 계산이 못 재는 칸(0점 아래 지점 때문에 위치가 nan)은 nan."""
    size = question.cdf_size or NumericDefaults.DEFAULT_CDF_SIZE
    heights = []
    with np.errstate(invalid="ignore", divide="ignore"):
        for i in range(size):
            try:
                heights.append(dist._get_cdf_at(i / (size - 1)))
            except ValueError:
                heights.append(float("nan"))
    return np.array(heights)


def template_accepts(points, question) -> bool:
    try:
        NumericDistribution.from_question(list(points), question)
        return True
    except ValueError:
        return False


# ---- 걸리던 모양 12가지 ------------------------------------------------------------------------

LIN_UP = {1: 5, 5: 10, 10: 20, 20: 30, 40: 45, 60: 60, 80: 75, 90: 90, 95: 110, 99: 350}
LIN_LOW = {1: -250, 5: -10, 10: 5, 20: 15, 40: 30, 60: 45, 80: 60, 90: 75, 95: 85, 99: 95}
LOG_UP = {1: 50, 5: 100, 10: 200, 20: 500, 40: 2000, 60: 8000, 80: 30000, 90: 90000, 95: 200000, 99: 500000}
LOG_UP2 = {1: 50, 5: 100, 10: 200, 20: 500, 40: 2000, 60: 8000, 80: 30000, 90: 150000, 95: 300000, 99: 500000}
LOG_ZERO = {1: -5, 5: 2, 10: 20, 20: 500, 40: 2000, 60: 8000, 80: 30000, 90: 60000, 95: 80000, 99: 95000}
LOG_ZERO_NAN = {1: -50, 5: -1, 10: 20, 20: 500, 40: 2000, 60: 8000, 80: 30000, 90: 60000, 95: 80000, 99: 95000}
ALL_ABOVE = {1: 130, 5: 140, 10: 150, 20: 160, 40: 170, 60: 180, 80: 190, 90: 200, 95: 210, 99: 220}
DISCRETE = {1: 0, 5: 1, 10: 2, 20: 3, 40: 5, 60: 7, 80: 10, 90: 12, 95: 30, 99: 60}
BOTH = {1: -400, 5: 1, 10: 5, 20: 20, 40: 40, 60: 60, 80: 80, 90: 95, 95: 99, 99: 500}
BIMODAL = {1: -500, 5: -300, 10: -100, 20: -40, 40: -10, 60: 150, 80: 200, 90: 300, 95: 400, 99: 600}

# (이름, 문제 만들기, 봇 지점, 아래 밖 줄, 위 밖 줄, 기대: 경계 높이 {"lower": 높이, "upper": 높이} 중 손 계산으로 아는 것)
FAR_CASES = [
    # 위 밖 줄 5%: 경계 점 = 95% → 이웃(90% 지점 90 · 95% 지점 110) 사이로 맞춤 → 94.99% (위 밖 5.01%)
    ("linear_upper_line", lambda: numeric_question(0, 100, False, True), LIN_UP, None, 5, {"upper": 0.95 - 1e-4}),
    # 줄 없음: 90% 지점 90(위치 0.9)과 95% 지점 110(위치 1.1) 사이 직선의 위치 1 → 92.5%
    ("linear_upper_noline", lambda: numeric_question(0, 100, False, True), LIN_UP, None, None, {"upper": 0.925}),
    # 아래 밖 줄 5%: 이웃(5% 지점 -10 · 10% 지점 5) 사이로 맞춤 → 5.01%
    ("linear_lower_line", lambda: numeric_question(0, 100, True, False), LIN_LOW, 5, None, {"lower": 0.05 + 1e-4}),
    # 로그 눈금 10~100,000(0점 0), 위 밖 줄 10%: 이웃(90% 지점 90,000 · 95% 지점 200,000) 사이 → 90.01%
    ("log_upper_line", lambda: numeric_question(10, 1e5, False, True, zero_point=0.0), LOG_UP, None, 10, {"upper": 0.9 + 1e-4}),
    # 로그 눈금 줄 없음: 로그 위치로 직선(아래 시험이 따로 손 계산)
    ("log_upper_noline", lambda: numeric_question(10, 1e5, False, True, zero_point=0.0), LOG_UP2, None, None, {}),
    # 로그 눈금, 1% 지점 -5가 0점(0) 아래. 아래 밖 줄 3%: 이웃(5% 지점 2 · 10% 지점 20) 사이 → 5.01%
    ("log_below_zero_line", lambda: numeric_question(10, 1e5, True, True, zero_point=0.0), LOG_ZERO, 3, 1, {"lower": 0.05 + 1e-4}),
    # 줄 없음, 범위 밖 마지막 지점(5% 지점 -1)이 0점 아래라 위치를 못 잼 → 두 높이(5%·10%) 가운데 7.5%
    ("log_below_zero_nan", lambda: numeric_question(10, 1e5, True, True, zero_point=0.0), LOG_ZERO_NAN, None, None, {"lower": 0.075}),
    # 지점이 모두 위 경계 위(130~220), 줄 없음, 아래 닫힘: 템플릿은 (아래 경계, 0)에서 1% 지점(위치 1.3)까지 직선
    #   → 위치 1에서 1%/1.3 = 0.769% (위 밖 99.23%)
    ("all_above_noline", lambda: numeric_question(0, 100, False, True), ALL_ABOVE, None, None, {"upper": 0.01 / 1.3}),
    # 닫힌 위 경계 밖 지점(95% 110, 99% 350): 경계로 옮김(템플릿도 '경계 - 여유'로 옮겨요) → 위 밖 0
    ("closed_upper_far", lambda: numeric_question(0, 100, False, False), LIN_UP, None, None, {}),
    # 단계형 -0.5~12.5(위 열림), 99% 지점 60(검사 한계 38.5), 위 밖 줄 8%: 이웃(90% 12 · 95% 30) 사이 → 92%
    ("discrete_upper_line", lambda: numeric_question(-0.5, 12.5, False, True, kind="discrete", nominal=(0, 12)), DISCRETE, None, 8, {"upper": 0.92}),
    # 양쪽 멀리, 줄 2%·2%: 아래 이웃(1% -400 · 5% 1) 사이라 2% 그대로, 위 이웃(95% 99 · 99% 500) 사이라 98% 그대로
    ("both_far_lines", lambda: numeric_question(0, 100, True, True), BOTH, 2, 2, {"lower": 0.02, "upper": 0.98}),
    # 범위 안 지점 없이 양쪽으로 갈림, 줄 없음: 40% 지점 -10(위치 -0.1)과 60% 지점 150(위치 1.5)을 잇는 한 직선
    #   → 아래 경계 40% + 20% × 0.1/1.6 = 41.25%, 위 경계 40% + 20% × 1.1/1.6 = 53.75%
    ("bimodal_noline", lambda: numeric_question(0, 100, True, True), BIMODAL, None, None, {"lower": 0.4125, "upper": 0.5375}),
]


@pytest.mark.parametrize("name, make, stated, below, above, expected", FAR_CASES, ids=[c[0] for c in FAR_CASES])
def test_far_shape_was_rejected_by_template(name, make, stated, below, above, expected):
    # 고치기 전 모습 재현: 템플릿 검사가 이 지점들(경계 밖 줄 점을 넣은 것과 백분위만)을 둘 다 버려요.
    question = make()
    knots = nt.tail_knots(pts(stated), question, below / 100 if below is not None else None,
                          above / 100 if above is not None else None)
    assert not template_accepts(knots, question)
    assert not template_accepts(pts(stated), question)


@pytest.mark.parametrize("name, make, stated, below, above, expected", FAR_CASES, ids=[c[0] for c in FAR_CASES])
def test_far_shape_now_makes_a_forecast(name, make, stated, below, above, expected):
    question = make()
    dist = nt.forecast_distribution(pts(stated), question, answer_text(stated, below, above))
    cdf = dist.get_cdf()  # 템플릿 검사(칸 수·간격·범위)를 지나요
    heights = np.array([p.percentile for p in cdf])
    lower, upper = nt._bound_values(question)
    # 남은 지점은 모두 경계 안(경계 위 포함)이에요. 닫힌 경계로 옮긴 지점이 여럿이면 템플릿 검사가 겹친 값을
    # 경계 바로 밖(경계 ± 1e-10 × 높이)으로 벌려 둬요(템플릿 그대로, 그 뒤 템플릿이 '경계 - 여유'로 옮겨요).
    tiny = 1e-9 * (upper - lower)
    assert all(lower - tiny <= p.value <= upper + tiny for p in dist.declared_percentiles)
    raw = grid_heights(dist, question)
    if "upper" in expected:
        assert raw[-1] == pytest.approx(expected["upper"], abs=1e-9)
    if "lower" in expected:
        assert raw[0] == pytest.approx(expected["lower"], abs=1e-9)
    if not question.open_upper_bound:
        assert heights[-1] == 1.0
    if not question.open_lower_bound:
        assert heights[0] == 0.0


@pytest.mark.parametrize("name, make, stated, below, above, expected", FAR_CASES, ids=[c[0] for c in FAR_CASES])
def test_far_shape_cells_equal_template_math_without_the_rejection(name, make, stated, below, above, expected):
    """제출 칸 201개(단계형은 14개) 정리 전 높이가 '템플릿 계산을 검사 없이 했을 때'와 같아요.
    0점 아래 지점은 템플릿도 위치를 못 재서(nan) 그 칸만 빼고 봐요(그 경계 높이는 위 시험이 손 계산으로 봐요)."""
    question = make()
    b = below / 100 if below is not None else None
    a = above / 100 if above is not None else None
    ours = grid_heights(nt.forecast_distribution(pts(stated), question, answer_text(stated, below, above)), question)
    reference = grid_heights(unchecked(nt.tail_knots(pts(stated), question, b, a), question), question)
    ok = np.isfinite(reference)
    if name == "log_below_zero_nan":
        assert not ok.all()  # 템플릿 계산이 정말 못 재는 칸이 있어요
    else:
        assert ok.all()
    assert np.max(np.abs(ours[ok] - reference[ok])) < 1e-9


def test_log_upper_noline_is_the_log_position_straight_line():
    # 손 계산: 로그 눈금 위치 = ln((v - 10) × (r - 1) + 99,990) - ln(99,990)) / ln(r), r = 100,000 / 10 = 10,000
    question = numeric_question(10, 1e5, False, True, zero_point=0.0)

    def location(v):
        r = 1e5 / 10
        return (np.log((v - 10) * (r - 1) + (1e5 - 10)) - np.log(1e5 - 10)) / np.log(r)

    la, lb = location(30000), location(150000)
    expected = 0.8 + (0.9 - 0.8) * (1 - la) / (lb - la)
    dist = nt.forecast_distribution(pts(LOG_UP2), question, answer_text(LOG_UP2))
    assert grid_heights(dist, question)[-1] == pytest.approx(expected, abs=1e-9)
    # 값으로 직선을 그었다면(로그 무시) 0.8 + 0.1 × 70,000/120,000 = 85.8%라 달라요.
    assert abs(expected - (0.8 + 0.1 * 70000 / 120000)) > 0.01


def test_date_far_after_upper_bound():
    # 날짜형 2027-01-01~2032-01-01(위 열림). 99% 지점 2045년은 검사 한계(위 경계 + 10년 = 2042년)보다 멀어요.
    question = date_question()
    stated = {1: _ts(2027, 3), 5: _ts(2027, 6), 10: _ts(2028), 20: _ts(2029), 40: _ts(2030), 60: _ts(2031),
              80: _ts(2031, 10), 90: _ts(2033), 95: _ts(2036), 99: _ts(2045)}
    points = pts(stated)
    knots = nt.tail_knots(points, question, None, 0.15)
    assert not template_accepts(knots, question)
    dist = nt.forecast_distribution(points, question, "Probability after 2032-01-01: 15%")
    dist.get_cdf()
    raw = grid_heights(dist, question)
    assert raw[-1] == pytest.approx(0.85, abs=1e-9)  # 이웃 80%·90% 사이라 봇 말 그대로
    assert np.max(np.abs(raw - grid_heights(unchecked(knots, question), question))) < 1e-9


# ---- 지금 잘 나가는 예측은 그대로 ----------------------------------------------------------------

KEEP_CASES = [
    ("inside_both_open", lambda: numeric_question(0, 100, True, True),
     {1: 5, 5: 10, 10: 15, 20: 25, 40: 40, 60: 55, 80: 70, 90: 80, 95: 88, 99: 96}, 0, 0),
    ("upper_beyond_but_near", lambda: numeric_question(0, 100, False, True),
     {1: 5, 5: 10, 10: 20, 20: 35, 40: 55, 60: 75, 80: 105, 90: 120, 95: 140, 99: 180}, None, 30),
    ("upper_beyond_near_noline", lambda: numeric_question(0, 100, False, True),
     {1: 5, 5: 10, 10: 20, 20: 35, 40: 55, 60: 75, 80: 105, 90: 120, 95: 140, 99: 180}, None, None),
    ("log_inside", lambda: numeric_question(1, 1000, True, True, zero_point=0.0),
     {1: 2, 5: 4, 10: 6, 20: 10, 40: 30, 60: 80, 80: 200, 90: 400, 95: 600, 99: 900}, 0.5, 0.5),
    ("discrete_near", lambda: numeric_question(-0.5, 12.5, False, True, kind="discrete", nominal=(0, 12)),
     {1: 0, 5: 1, 10: 2, 20: 3, 40: 5, 60: 7, 80: 10, 90: 13, 95: 15, 99: 20}, None, 20),
    ("closed_upper_near", lambda: numeric_question(0, 100, False, False),
     {1: 5, 5: 10, 10: 20, 20: 35, 40: 55, 60: 75, 80: 105, 90: 120, 95: 140, 99: 180}, None, None),
]


@pytest.mark.parametrize("name, make, stated, below, above", KEEP_CASES, ids=[c[0] for c in KEEP_CASES])
def test_accepted_forecasts_are_unchanged(name, make, stated, below, above, caplog):
    question = make()
    b = below / 100 if below is not None else None
    a = above / 100 if above is not None else None
    knots = nt.tail_knots(pts(stated), question, b, a)
    assert template_accepts(knots, question)
    before = NumericDistribution.from_question(knots, question)  # 고치기 전 forecast_distribution이 하던 그대로
    with caplog.at_level(logging.INFO, logger="bot.numeric_tails"):
        after = nt.forecast_distribution(pts(stated), question, answer_text(stated, below, above))
    assert [(p.percentile, p.value) for p in after.declared_percentiles] == [
        (p.percentile, p.value) for p in before.declared_percentiles
    ]
    assert [p.percentile for p in after.get_cdf()] == [p.percentile for p in before.get_cdf()]
    assert not any(LINE_MARK in r.getMessage() for r in caplog.records)


def test_other_template_failures_still_fall_back_to_bot_points(monkeypatch):
    # 범위 밖 지점이 없는데 다른 까닭으로 걸리면(차례가 틀린 점) 전처럼 템플릿 방식(백분위만)으로 가요.
    question = numeric_question(0, 100, True, True)
    six = {10: 20, 20: 30, 40: 45, 60: 60, 80: 75, 90: 90}
    monkeypatch.setattr(nt, "tail_knots", lambda *a, **k: [Percentile(percentile=0.5, value=90.0),
                                                           Percentile(percentile=0.4, value=80.0)])
    one = nt.forecast_distribution(pts(six), question, "Probability above 100: 3%")
    assert [(p.percentile, p.value) for p in one.declared_percentiles] == [(p.percentile, p.value) for p in pts(six)]


def test_still_raises_when_nothing_can_be_made():
    # 정리해도 만들 수 없는 예측(지점 하나뿐)은 전처럼 실패해요(조용히 지어내지 않아요).
    question = numeric_question(0, 100, False, True)
    with pytest.raises(ValueError):
        nt.forecast_distribution([Percentile(percentile=0.5, value=500.0)], question, "")


# ---- pin_beyond 함수 자체 ---------------------------------------------------------------------


def test_pin_beyond_is_none_when_nothing_is_outside():
    question = numeric_question(0, 100, True, True)
    assert nt.pin_beyond(pts({10: 20, 50: 50, 90: 80}), question) is None


def test_pin_beyond_keeps_existing_bound_point_and_drops_the_rest():
    question = numeric_question(0, 100, False, True)
    points = [Percentile(percentile=0.5, value=50.0), Percentile(percentile=0.8, value=100.0),
              Percentile(percentile=0.9, value=500.0)]
    pinned, notes = nt.pin_beyond(points, question)
    assert [(p.percentile, p.value) for p in pinned] == [(0.5, 50.0), (0.8, 100.0)]
    assert len(notes) == 1 and "위" in notes[0] and "1개" in notes[0]


def test_pin_beyond_moves_closed_side_points_to_the_bound():
    question = numeric_question(0, 100, True, False)
    pinned, notes = nt.pin_beyond(pts({10: 20, 50: 50, 90: 900}), question)
    assert [(p.percentile, p.value) for p in pinned] == [(0.1, 20.0), (0.5, 50.0), (0.9, 100.0)]
    assert any("닫힌 위" in n for n in notes)


def test_pin_beyond_clamps_bound_height_between_neighbours():
    # 이웃 두 지점이 경계를 사이에 두고 붙어 있으면 경계 점은 이웃보다 여유(NUMERIC_OUTSIDE_MARGIN)만큼 안쪽이에요.
    question = numeric_question(0, 100, False, True)
    points = pts({50: 50, 90: 99.9999, 95: 1000})
    pinned, _ = nt.pin_beyond(points, question)
    bound = [p for p in pinned if p.value == 100.0]
    assert len(bound) == 1
    assert bound[0].percentile == pytest.approx(0.9 + config.NUMERIC_OUTSIDE_MARGIN)


def test_template_height_never_leaves_zero_to_one(monkeypatch):
    # 템플릿 계산은 소수 오차로 1.0000000000000004처럼 1을 살짝 넘을 수 있어요(로그 눈금 닫힌 경계 등).
    # 그 값이 경계 점 높이가 되면 Percentile 검사(0~1)에 걸리니 0~1로 잘라요.
    question = numeric_question(0, 100, True, False)
    monkeypatch.setattr(NumericDistribution, "_get_cdf_at", lambda self, at: 1.0000000000000004)
    assert nt._template_height(pts({10: 20, 90: 80}), question, 1.0) == 1.0
    monkeypatch.setattr(NumericDistribution, "_get_cdf_at", lambda self, at: -4e-16)
    assert nt._template_height(pts({10: 20, 90: 80}), question, 0.0) == 0.0
    monkeypatch.setattr(NumericDistribution, "_get_cdf_at", lambda self, at: float("nan"))
    assert np.isnan(nt._template_height(pts({10: 20, 90: 80}), question, 0.0))


# ---- 진짜 봇 흐름 (main.py, 가짜 AI) ------------------------------------------------------------


class ScriptedLlm(FakeLlm):
    """예측 자리(default)에서 정해 둔 답 글을 차례로 돌려줘요."""

    def __init__(self, answers: list[str]) -> None:
        super().__init__("default")
        self.answers = list(answers)

    async def _mockable_direct_call_to_model(self, prompt):  # type: ignore[override]
        response = await super()._mockable_direct_call_to_model(prompt)
        response.data = self.answers[(self.calls - 1) % len(self.answers)]
        return response


def run_bot(question, answers):
    with block_network() as attempts:
        import main as bot_main

        llms = fake_llms()
        llms["default"] = ScriptedLlm(answers)
        bot = bot_main.build_bot("test_questions", llms)
        bot.publish_reports_to_metaculus = False
        bot.folder_to_save_reports_to = None
        reports = asyncio.run(bot.forecast_questions([question], return_exceptions=True))
    assert attempts == []
    return reports[0]


def assert_metaculus_ok(cdf, question):
    heights = np.array([p.percentile for p in cdf])
    n = question.cdf_size
    assert len(heights) == n
    steps = np.diff(heights)
    assert steps.min() >= 0.01 / (n - 1) - 1e-9
    assert steps.max() <= NumericDefaults.get_max_pmf_value(n, include_wiggle_room=False) + 1e-9
    if question.open_lower_bound:
        assert heights[0] >= 0.001
    else:
        assert heights[0] == 0.0
    if question.open_upper_bound:
        assert 1 - heights[-1] >= 0.001
    else:
        assert heights[-1] == 1.0
    NumericDistribution.from_question(cdf, question)


def _numbers(stated: dict, scale: float = 1.0) -> dict:
    return {p: v * scale for p, v in stated.items()}


FLOW_CASES = [
    # (이름, 문제, 답 다섯 개(지점, 아래 줄, 위 줄), 기대 위 밖(평균), 기대 아래 밖(평균))
    (
        "linear_far_upper",
        lambda: numeric_question(0, 100, False, True),
        [(LIN_UP, None, a) for a in (5, 5, 5, 5, 5)],
        0.05 + 1e-4,
        None,
    ),
    (
        "log_far_upper_mixed",  # 줄 있는 답 3개(10%) + 줄 없는 답 2개
        lambda: numeric_question(10, 1e5, False, True, zero_point=0.0),
        [(LOG_UP, None, 10), (LOG_UP, None, 10), (LOG_UP, None, 10), (LOG_UP2, None, None), (LOG_UP2, None, None)],
        None,
        None,
    ),
    (
        "discrete_far_upper",
        lambda: numeric_question(-0.5, 12.5, False, True, kind="discrete", nominal=(0, 12)),
        [(DISCRETE, None, 8)] * 5,
        0.08,
        None,
    ),
]


@pytest.mark.parametrize("name, make, answers, above, below", FLOW_CASES, ids=[c[0] for c in FLOW_CASES])
def test_bot_flow_keeps_all_five_forecasts(name, make, answers, above, below, caplog):
    question = make()
    texts = [answer_text(s, b, a, below_label="L", above_label="U") for s, b, a in answers]
    with caplog.at_level(logging.INFO):
        report = run_bot(question, texts)
    assert not isinstance(report, BaseException), report
    assert report.errors == []
    cdf = report.prediction.get_cdf()
    assert_metaculus_ok(cdf, question)
    # 다섯 예측 모두 살아남아 댓글에 다섯 개가 다 있어요.
    assert len(re.findall(r"\*Forecaster \d+\*", report.explanation)) == 5
    # 정리 줄은 예측마다 한 줄(다섯 개)이고, 줄마다 문제 주소가 있어요.
    lines = [r.getMessage() for r in caplog.records if r.getMessage().startswith(LINE_MARK)]
    assert len(lines) == 5, lines
    assert all(question.page_url in line for line in lines)
    # 제출 위 밖 확률 = 다섯 예측 경계 높이의 평균(F030)과 같아요(규칙 바닥보다 클 때).
    expected_raw = []
    for s, b, a in answers:
        dist = nt.forecast_distribution(pts(s), question, answer_text(s, b, a))
        expected_raw.append(grid_heights(dist, question))
    target = np.mean(expected_raw, axis=0)
    if above is not None:
        assert 1 - target[-1] == pytest.approx(above, abs=1e-9)
    assert 1 - cdf[-1].percentile == pytest.approx(1 - target[-1], abs=2e-4)


def test_bot_flow_before_fix_lost_every_forecast_shape():
    # 이 답 모양을 고치기 전 코드의 두 길(경계 밖 점 넣기·백분위만)이 모두 못 받는다는 것을 다시 봐요(재현).
    question = numeric_question(0, 100, False, True)
    knots = nt.tail_knots(pts(LIN_UP), question, None, 0.05)
    assert not template_accepts(knots, question) and not template_accepts(pts(LIN_UP), question)


# ---- 로그 한 줄 ------------------------------------------------------------------------------


def test_log_line_says_what_was_dropped_and_why(caplog):
    question = numeric_question(0, 100, False, True)
    with caplog.at_level(logging.INFO, logger="bot.numeric_tails"):
        nt.forecast_distribution(pts(LIN_UP), question, answer_text(LIN_UP, None, 5))
    lines = [r.getMessage() for r in caplog.records if r.getMessage().startswith(LINE_MARK)]
    assert len(lines) == 1, lines
    line = lines[0]
    assert question.page_url in line
    assert "위 경계 밖 지점 2개" in line and "95%=110" in line and "99%=350" in line
    assert "경계 100" in line and "94.99%" in line
    assert "범위에서 너무 먼 지점" in line
    # 예전 '템플릿 방식으로 백분위만' 경고는 안 나와요(정리로 살렸으니까요).
    assert not any("백분위만 써요" in r.getMessage() for r in caplog.records)


@pytest.mark.parametrize(
    "stated, question_args, reason",
    [
        (ALL_ABOVE, dict(lower=0, upper=100, open_lower=False, open_upper=True), "범위 근처 지점 없음"),
        (LOG_ZERO, dict(lower=10, upper=1e5, open_lower=True, open_upper=True, zero_point=0.0), "로그 눈금 0점 아래"),
    ],
)
def test_log_line_reason_words(stated, question_args, reason, caplog):
    question = numeric_question(**question_args)
    with caplog.at_level(logging.INFO, logger="bot.numeric_tails"):
        nt.forecast_distribution(pts(stated), question, answer_text(stated))
    lines = [r.getMessage() for r in caplog.records if r.getMessage().startswith(LINE_MARK)]
    assert len(lines) == 1 and reason in lines[0], lines


# ---- latest.md 칸 ----------------------------------------------------------------------------

_LOG = "\n".join(
    [
        "2026-12-15 12:00:00 INFO something else",
        "2026-12-15 12:00:01 INFO 📐 범위 밖 지점 (F040): https://www.metaculus.com/questions/1/ · 템플릿 검사: 범위에서 너무 먼 지점 · "
        "위 경계 밖 지점 2개(95%=110, 99%=350) 빼고 경계 100에 94.99% 점",
        "2026-12-15 12:00:02 INFO 📐 범위 밖 지점 (F040): https://www.metaculus.com/questions/1/ · 템플릿 검사: 범위에서 너무 먼 지점 · "
        "위 경계 밖 지점 1개(99%=350) 빼고 경계 100에 95.00% 점",
        "2026-12-15 12:00:03 INFO 📐 범위 밖 지점 (F040): https://www.metaculus.com/questions/2/ · 템플릿 검사: 로그 눈금 0점 아래 · "
        "아래 경계 밖 지점 1개(1%=-5) 빼고 경계 10에 5.01% 점",
    ]
)


def test_latest_md_section_counts_forecasts_and_questions():
    lines = run_report.bounds_section(_LOG)
    assert lines[0] == "## 범위 밖 지점 (F040)"
    assert lines[2] == "- 한 줄 판정: 범위 밖 지점을 정리해 살린 예측 3개 (문제 2개)"
    assert sum(1 for l in lines if l.startswith("- https://www.metaculus.com/questions/")) == 3


def test_latest_md_section_when_nothing_happened():
    assert run_report.bounds_section("nothing here") == [
        "## 범위 밖 지점 (F040)",
        "",
        "- 한 줄 판정: 정리한 예측 0개 (모든 숫자형·단계형·날짜형 예측이 템플릿 검사를 그대로 지났거나, 이 칸 전 코드예요)",
    ]


def test_latest_md_has_the_section_after_the_binary_range_section():
    report = run_report.build_report(_LOG, {"OUTCOME": "success", "SHA": "abc"}, datetime(2026, 12, 15, tzinfo=timezone.utc))
    assert report.index("## 예/아니오 범위 (F037)") < report.index("## 범위 밖 지점 (F040)") < report.index("## 문제 차례 (F098)")


def test_log_line_matches_the_latest_md_pattern(caplog):
    # 봇이 쓰는 줄 모양 = latest.md가 읽는 모양.
    question = numeric_question(0, 100, False, True)
    with caplog.at_level(logging.INFO, logger="bot.numeric_tails"):
        nt.forecast_distribution(pts(LIN_UP), question, answer_text(LIN_UP, None, 5))
    log = "\n".join(r.getMessage() for r in caplog.records)
    lines = run_report.bounds_section(log)
    assert lines[2] == "- 한 줄 판정: 범위 밖 지점을 정리해 살린 예측 1개 (문제 1개)"


# ---- 무작위 600가지 모양 ----------------------------------------------------------------------


def _random_case(rng: random.Random):
    kind = rng.choice(["linear", "linear", "log", "discrete"])
    open_lower, open_upper = rng.random() < 0.6, rng.random() < 0.8
    if kind == "log":
        zero = rng.choice([0.0, -10.0, 0.5])
        lower = zero + rng.choice([0.5, 1, 10, 100])
        upper = zero + (lower - zero) * rng.choice([10, 100, 1000, 1e4])  # 0점에서 잰 비율(늘 위 > 아래)
        question = numeric_question(lower, upper, open_lower, open_upper, zero_point=zero)
    elif kind == "discrete":
        lo = rng.choice([0, 5, 20])
        hi = lo + rng.choice([6, 12, 30])
        question = numeric_question(lo - 0.5, hi + 0.5, open_lower, open_upper, kind="discrete",
                                    nominal=(lo, hi), count=hi - lo + 1)
        zero = None
    else:
        lower = rng.uniform(-100, 100)
        upper = lower + rng.choice([1, 10, 100, 1000, 1e6])
        question = numeric_question(lower, upper, open_lower, open_upper)
        zero = None
    lo_b, hi_b = nt._bound_values(question)
    span = hi_b - lo_b
    # 가운데와 퍼짐: 범위 안·가장자리·밖 멀리까지
    center = lo_b + span * rng.choice([0.5, 0.1, 0.9, -0.5, 1.5, 3.0, -2.0, rng.uniform(-1, 2)])
    spread = span * rng.choice([0.05, 0.2, 0.5, 1.0, 3.0, 10.0])
    values = sorted(center + spread * rng.uniform(-1.2, 1.2) for _ in config.NUMERIC_PERCENTILES)
    if rng.random() < 0.3:  # 꼬리 하나를 아주 멀리
        values[-1] = values[-1] + span * rng.choice([5, 20, 100])
    if rng.random() < 0.3:
        values[0] = values[0] - span * rng.choice([5, 20, 100])
    if zero is not None and rng.random() < 0.7:
        values = [max(v, zero + (lo_b - zero) * 0.01) for v in values]  # 로그 눈금은 보통 0점 위
    values = sorted(values)
    for i in range(1, len(values)):  # 같은 값 없이 차례대로(봇은 늘 다른 값을 적어요)
        if values[i] <= values[i - 1]:
            values[i] = values[i - 1] + span * 1e-3
    stated = dict(zip(config.NUMERIC_PERCENTILES, values))
    below = round(rng.uniform(0, 40), 1) if open_lower and rng.random() < 0.7 else None
    above = round(rng.uniform(0, 40), 1) if open_upper and rng.random() < 0.7 else None
    return question, stated, below, above


def test_random_shapes_never_lose_a_forecast(caplog):
    """무작위 600가지(선형·로그 눈금·단계형, 열림·닫힘, 경계 밖 줄 있음·없음, 꼬리를 아주 멀리 등).
    - 템플릿 검사가 받던 예측: 고치기 전과 같아요.
    - 걸리던 예측: 이제 모두 예측이 되고, 칸 높이가 '그 길(경계 밖 점 넣기, 또는 그게 안 되면 백분위만)의 템플릿 계산을
      검사 없이 했을 때'와 같아요. 어느 길이었는지는 '백분위만 써요' 경고 줄로 알아요.
    - 다섯 개를 합친 제출 분포는 Metaculus 규칙을 지켜요."""
    import main as bot_main

    bot = bot_main.build_bot("test_questions", fake_llms())
    rng = random.Random(40)
    rescued = kept = plain = 0
    for _ in range(600):
        question, stated, below, above = _random_case(rng)
        b = below / 100 if below is not None else None
        a = above / 100 if above is not None else None
        knots = nt.tail_knots(pts(stated), question, b, a)
        accepted = template_accepts(knots, question)
        caplog.clear()
        with caplog.at_level(logging.INFO, logger="bot.numeric_tails"):
            dist = nt.forecast_distribution(pts(stated), question, answer_text(stated, below, above))
        dist.get_cdf()
        ours = grid_heights(dist, question)
        messages = [r.getMessage() for r in caplog.records]
        if accepted:
            kept += 1
            before = NumericDistribution.from_question(knots, question)
            assert [(p.percentile, p.value) for p in dist.declared_percentiles] == [
                (p.percentile, p.value) for p in before.declared_percentiles
            ]
            assert not any(LINE_MARK in m for m in messages)
        else:
            rescued += 1
            assert sum(LINE_MARK in m for m in messages) == 1, messages
            went_plain = any("백분위만 써요" in m for m in messages)
            plain += went_plain
            reference = grid_heights(unchecked(pts(stated) if went_plain else knots, question), question)
            ok = np.isfinite(reference)
            # 이웃이 아주 붙어 경계 점을 여유만큼 옮긴 경우만 그만큼(여유 1e-4) 다를 수 있어요.
            assert np.max(np.abs(ours[ok] - reference[ok])) <= config.NUMERIC_OUTSIDE_MARGIN + 1e-9
        # 실제로 나가는 값: 봇의 합치기(main.py, 맞춤이 실패하면 템플릿 길) 결과가 Metaculus 규칙을 지켜요.
        # 합치기는 하나에 약 0.14초라, 정리한 예측은 네 개 중 하나, 그대로 둔 예측은 여섯 개 중 하나만 봐요
        # (그대로 둔 예측은 고치기 전과 같아요). 그래도 100가지가 넘어요.
        if (not accepted and rescued % 4 == 0) or (accepted and kept % 6 == 0):
            final = asyncio.run(bot._aggregate_predictions([dist] * 5, question))
            assert_metaculus_ok(final.get_cdf(), question)
    # 시험이 두 경우를 고루 봤는지. 백분위만 길은 드물어요(봇 말이 서로 크게 어긋날 때).
    assert rescued >= 100 and kept >= 100, (rescued, kept)
    assert plain <= rescued // 5, (plain, rescued)
