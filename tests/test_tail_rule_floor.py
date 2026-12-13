"""경계 밖 확률이 Metaculus 바닥(0.10%)으로 떨어지지 않게 하기 (F097).

왜: 숫자형·단계형에서 봇이 '99% 지점'을 위 경계보다 아래에 두고 '위 경계 밖 1%'라고 하면, 99% 지점과 경계 사이는
봇 말로는 확률이 0이에요. 그런데 Metaculus 규칙은 칸마다 조금씩(201칸이면 칸마다 0.005%) 확률을 두라고 해서
봇 말 그대로는 못 내요. F096 맞춤 합치기는 이 '맞출 수 없는 목표'를 되풀이해 맞추다가 끝 칸을 끝까지 밀어 올려
위 경계 밖이 바닥 0.10%가 됐어요(리뷰어가 저장소 코드로 재현: 숫자형 0~100, 99% 지점 90, '위 밖 1%' → 0.10%).
아래 경계 쪽 거울 모양은 0.99%로 잘 나가서 위·아래가 다르게 움직였어요.

고친 것(bot/numeric_tails.py rule_feasible): 맞추기 전에 목표를 '규칙이 허락하는 분포'로 먼저 옮겨요.
- 규칙을 이미 지키는 목표는 하나도 안 바뀌어요(F096·F091·F030 그대로).
- 열린 경계 밖 확률은 봇이 말한 값 그대로 두고(바닥 0.1% 이상), 규칙이 요구하는 칸마다 최소 확률은 그 경계에 가까운
  안쪽 칸이 내줘요. 위·아래가 같은 방식이에요(아래쪽은 지금 결과 0.99% 그대로).
- 로그 '📐' 줄의 '(Metaculus 최소 확률 규칙 때문)'은 차이가 정말 규칙 때문일 때만 붙어요.

시험 문제와 값은 features.json F097 시험 조건 그대로예요. 리뷰어처럼 같은 예측 5개를 forecast_distribution →
faithful_aggregate(저장소 코드)에 넣어요.
"""
from __future__ import annotations

import logging

import numpy as np
import pytest
from forecasting_tools import Percentile

import test_numeric_tails as f096
from bot import config
from bot import numeric_tails as nt
from bot.fixtures import load_fixture_question

# 숫자형 0~100(위만 열림). 99% 지점 90, 그 앞은 보통 모양.
UP_90 = {1: 20, 5: 30, 10: 35, 20: 45, 40: 55, 60: 65, 80: 75, 90: 82, 95: 86, 99: 90}
UP_97 = {**UP_90, 95: 93, 99: 97}
# 단계형 가짜 문제(-0.5~12.5, 0~12개, 위만 열림). 99% 지점 8.5.
DISCRETE_85 = {1: 0.5, 5: 1.5, 10: 2, 20: 3, 40: 4, 60: 5, 80: 6, 90: 7, 95: 7.5, 99: 8.5}


def _up_question():
    return f096._numeric_question(0.0, 100.0, False, True)


def _low_question():
    return f096._numeric_question(0.0, 100.0, True, False)


def _mirror(p1: float) -> dict[int, float]:
    """아래 경계 쪽 거울 모양(아래만 열림): 1% 지점 p1, 그 위는 보통 모양."""
    steps = {1: 0, 5: 5, 10: 10, 20: 20, 40: 30, 60: 40, 80: 50, 90: 55, 95: 60, 99: 65}
    return {p: min(p1 + d, 99.5) for p, d in steps.items()}


def _aggregate(question, stated: dict, text: str):
    """리뷰어 재현과 같은 길: 같은 예측 5개 → forecast_distribution → faithful_aggregate."""
    pts = [Percentile(percentile=p / 100, value=v) for p, v in stated.items()]
    dists = [nt.forecast_distribution(pts, question, text) for _ in range(5)]
    final, target = nt.faithful_aggregate(dists, question)
    return final, target


def _upper_outside(final) -> float:
    return 1 - final.get_cdf()[-1].percentile


def _lower_outside(final) -> float:
    return final.get_cdf()[0].percentile


def _height_at(final, value: float) -> float:
    cdf = final.get_cdf()
    return float(np.interp(value, [p.value for p in cdf], [p.percentile for p in cdf]))


# ---- features.json F097 시험 조건 ------------------------------------------------------------


def test_numeric_p99_90_upper_one_percent_is_not_floored():
    question = _up_question()
    final, _ = _aggregate(question, UP_90, "Probability above 100.0: 1%")
    assert _upper_outside(final) >= 0.0085
    f096._assert_metaculus_ok(final.get_cdf(), question)


def test_numeric_p99_97_upper_one_percent_is_not_floored():
    question = _up_question()
    final, _ = _aggregate(question, UP_97, "Probability above 100.0: 1%")
    assert _upper_outside(final) >= 0.0092
    f096._assert_metaculus_ok(final.get_cdf(), question)


def test_discrete_p99_8_5_upper_one_percent_is_not_floored_and_keeps_the_99_point():
    question = load_fixture_question("discrete")
    final, _ = _aggregate(question, DISCRETE_85, "Probability above 12: 1%")
    assert _upper_outside(final) >= 0.0064
    at_85 = [p.percentile for p in final.get_cdf() if abs(p.value - 8.5) < 1e-9]
    assert len(at_85) == 1
    assert abs(at_85[0] - 0.99) <= 0.005
    f096._assert_metaculus_ok(final.get_cdf(), question)


# ---- 지킴 시험: 지금 잘 나가는 것은 그대로 ------------------------------------------------------


def test_upper_point_eight_percent_stays_point_eight():
    # 99% 지점 90, '위 밖 0.8%'는 규칙을 지킬 자리가 있어서 지금도 0.80%예요.
    question = _up_question()
    final, target = _aggregate(question, UP_90, "Probability above 100.0: 0.8%")
    assert _upper_outside(final) == pytest.approx(0.008, abs=1e-6)
    heights = np.array([p.percentile for p in final.get_cdf()])
    assert float(np.max(np.abs(heights - target))) < 1e-6  # 규칙을 지키는 목표는 그대로 나가요


@pytest.mark.parametrize("p1", [3, 10, 30])
def test_lower_mirror_stays_point_nine_nine(p1):
    # 아래만 열림, 1% 지점 3·10·30, '아래 밖 1%' → 지금처럼 0.99%(경계 점 여유 1e-4 때문에 1.00 아님).
    question = _low_question()
    final, _ = _aggregate(question, _mirror(p1), "Probability below 0.0: 1%")
    assert _lower_outside(final) == pytest.approx(0.0099, abs=5e-6)
    f096._assert_metaculus_ok(final.get_cdf(), question)


# ---- 위·아래가 같은 방식 ------------------------------------------------------------------------


@pytest.mark.parametrize("edge", [10, 3, 30])
def test_upper_and_lower_mirror_move_the_same_way(edge):
    # 위만 열림 99% 지점 100-edge '위 밖 1%'와, 아래만 열림 1% 지점 edge '아래 밖 1%'는 거울 모양이에요.
    # 경계 밖 확률과, 99%(1%) 지점의 누적 확률이 봇 말과 떨어진 만큼이 같아야 해요.
    up_q, low_q = _up_question(), _low_question()
    low_stated = _mirror(edge)
    up_stated = {100 - p: 100 - v for p, v in low_stated.items()}
    up, _ = _aggregate(up_q, up_stated, "Probability above 100.0: 1%")
    low, _ = _aggregate(low_q, low_stated, "Probability below 0.0: 1%")
    assert _upper_outside(up) == pytest.approx(_lower_outside(low), abs=1e-6)
    up_shift = 0.99 - _height_at(up, 100 - edge)
    low_shift = _height_at(low, edge) - 0.01
    assert up_shift == pytest.approx(low_shift, abs=1e-5)
    # 99%(1%) 지점은 규칙이 요구하는 만큼만 움직여요: 칸 수 × 칸마다 최소(0.01/200) 정도, 넉넉히 1.5배.
    cells = edge / 0.5
    assert 0 <= up_shift <= 1.5 * cells * 0.01 / 200 + 1e-4


# ---- 맞춘 결과가 규칙을 지킨 목표 그대로 ---------------------------------------------------------


@pytest.mark.parametrize(
    "make_question, stated, text",
    [
        (_up_question, UP_90, "Probability above 100.0: 1%"),
        (_up_question, UP_97, "Probability above 100.0: 1%"),
        (lambda: load_fixture_question("discrete"), DISCRETE_85, "Probability above 12: 1%"),
        (_low_question, _mirror(10), "Probability below 0.0: 1%"),
    ],
)
def test_posted_equals_rule_feasible_target(make_question, stated, text):
    question = make_question()
    final, target = _aggregate(question, stated, text)
    feasible = nt.rule_feasible(target, question)
    heights = np.array([p.percentile for p in final.get_cdf()])
    assert float(np.max(np.abs(heights - feasible))) < 1e-6
    # 옮긴 목표 자체도 Metaculus 규칙을 지켜요.
    nt._check_submittable(
        [Percentile(percentile=float(h), value=p.value) for h, p in zip(feasible, final.get_cdf())], question
    )


def test_rule_feasible_leaves_a_feasible_target_alone():
    question = _up_question()
    _, target = _aggregate(question, UP_90, "Probability above 100.0: 0.8%")
    assert np.array_equal(nt.rule_feasible(target, question), target)


def test_almost_everything_above_the_upper_bound_still_posts_the_rule_maximum():
    # 범위가 낡아서 봇이 '위 경계 밖 99.5%'라고 하는 경우. 안쪽 200칸에 규칙 최소(칸마다 약 0.005%)를 깔면 위 경계 밖은
    # 약 98.96%까지만 돼요. 맞춤 길(템플릿으로 넘어가지 않고)로 그 값 가까이 나가야 해요.
    question = _up_question()
    stated = {1: 101, 5: 102, 10: 103, 20: 104, 40: 105, 60: 106, 80: 107, 90: 108, 95: 109, 99: 110}
    pts = [Percentile(percentile=p / 100, value=v) for p, v in stated.items()]
    dists = [nt.forecast_distribution(pts, question, "Probability above 100.0: 99.5%") for _ in range(5)]
    final, target = nt.faithful_aggregate(dists, question)
    f096._assert_metaculus_ok(final.get_cdf(), question)
    most = 1 - 200 * (0.01 / 200)  # 규칙이 허락하는 가장 큰 위 경계 밖(닫힌 아래 경계)
    assert most - 0.001 <= _upper_outside(final) <= most
    heights = np.array([p.percentile for p in final.get_cdf()])
    assert float(np.max(np.abs(heights - nt.rule_feasible(target, question)))) < 1e-6


def test_standardized_is_the_template_get_cdf_of_the_declared_cells():
    # 맞춤 안 정리(_standardized)는 템플릿 get_cdf(넘기는 칸을 점으로 줬을 때)와 같은 계산이어야 해요.
    # 닫힌 경계 여유 안 칸(넘기지 않는 칸)에 일부러 다른 값을 넣어도 템플릿처럼 직선으로 이어요.
    masked = 0
    for question in (_up_question(), _low_question(), f096.question_46224(), load_fixture_question("discrete")):
        n = question.cdf_size
        _, locations = nt._grid(question)
        probe = nt._probe(question)
        values = [probe._cdf_location_to_nominal_location(loc) for loc in locations]
        keep = nt._declared_mask(values, question)
        low = 0.02 if question.open_lower_bound else 0.0
        high = 0.97 if question.open_upper_bound else 1.0
        t = np.arange(n) / (n - 1)
        heights = low + (high - low) * (0.3 * t + 0.7 * t**2)  # 고르지 않게 오르는 모양(칸마다 0.005% 넘게)
        for i in range(n):
            if not keep[i]:
                heights[i] += 0.003  # 넘기지 않는 칸은 아무 값이어도 결과가 같아야 해요
                masked += 1
        template = nt.NumericDistribution.from_question(nt._points(heights, values, keep), question).get_cdf()
        ours = nt._standardized(heights, values, keep, question)
        # 템플릿 정리는 10자리에서 반올림해요. 점 사이를 다시 잇는 소수 오차가 반올림 한 단계(1e-10)까지 날 수 있어요.
        assert np.max(np.abs(ours - np.array([p.percentile for p in template]))) <= 1.5e-10, question.page_url
    assert masked > 0  # 닫힌 경계 0~100 문제에는 넘기지 않는 칸이 있어요


# ---- 로그 한 줄의 까닭 --------------------------------------------------------------------------


def _log_line(caplog, question, stated, text) -> str:
    final, target = _aggregate(question, stated, text)
    caplog.clear()
    with caplog.at_level(logging.INFO, logger="bot.numeric_tails"):
        nt.log_summary(question, 5, final, target)
    lines = [r.getMessage() for r in caplog.records if r.getMessage().startswith("📐 ")]
    assert len(lines) == 1, lines
    return lines[0]


def test_log_says_rule_when_the_gap_is_the_rule(caplog):
    line = _log_line(caplog, _up_question(), UP_90, "Probability above 100.0: 1%")
    assert "(Metaculus 최소 확률 규칙 때문)" in line
    assert "위 0.99%" in line


def test_log_says_no_reason_when_there_is_no_gap(caplog):
    line = _log_line(caplog, _up_question(), UP_90, "Probability above 100.0: 0.8%")
    assert "봇 목표와 가장 큰 차이 0.00%p" in line
    assert "규칙 때문" not in line


def test_log_says_fit_gap_when_the_fit_did_not_follow(caplog, monkeypatch):
    # 맞춤을 한 번도 안 하면(되풀이 0번) 정리가 분포를 밀어요. 그 차이는 규칙 때문이 아니에요.
    monkeypatch.setattr(config, "NUMERIC_FIT_ROUNDS", 0)
    line = _log_line(caplog, _up_question(), UP_90, "Probability above 100.0: 0.8%")
    assert "(Metaculus 최소 확률 규칙 때문)" not in line
    assert "맞춤이 못 따라간 차이" in line
