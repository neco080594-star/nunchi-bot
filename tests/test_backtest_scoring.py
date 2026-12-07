"""예/아니오 문제 채점 점수 시험 (F013).

backtest/scoring.py의 두 점수를 손으로 계산한 값과 맞춰 봐요.

- Brier 점수 = (예측 확률 - 결과)^2. 결과는 '예'=1, '아니오'=0. 낮을수록 좋아요 (0~1).
- 로그 점수 = ln(실제로 일어난 쪽에 준 확률). 높을수록(0에 가까울수록) 좋아요.
  0%·100%는 ln(0) = -무한대가 되니, Metaculus가 받는 범위(0.1%~99.9%)로 잘라서 계산해요.

기대값은 아래 주석의 손 계산 그대로예요. 코드의 math.log로 기대값을 만들지 않아요
(같은 실수를 두 번 하면 시험이 못 잡으니까요).
"""
import math

import numpy as np
import pytest

from backtest import scoring

# (예측 확률, 정답, 손으로 계산한 Brier, 손으로 계산한 로그 점수)
HAND_EXAMPLES = [
    # 70% 예측, '예'로 해결: (0.7-1)^2 = 0.09 / ln(0.7) = -0.356675
    (0.7, "yes", 0.09, -0.35667494),
    # 70% 예측, '아니오'로 해결: (0.7-0)^2 = 0.49 / ln(1-0.7) = ln(0.3) = -1.203973
    (0.7, "no", 0.49, -1.20397280),
    # 반반 예측: (0.5-1)^2 = 0.25 / ln(0.5) = -0.693147
    (0.5, "yes", 0.25, -0.69314718),
    # 2%라고 했는데 '예' (자신 있게 틀림): (0.02-1)^2 = 0.98^2 = 0.9604
    # / ln(0.02) = ln 2 - ln 100 = 0.693147 - 4.605170 = -3.912023
    (0.02, "yes", 0.9604, -3.91202301),
    # 90%라고 했는데 '아니오': (0.9-0)^2 = 0.81 / ln(0.1) = -2.302585
    (0.9, "no", 0.81, -2.30258509),
]


@pytest.mark.parametrize("p, outcome, brier, _log", HAND_EXAMPLES)
def test_brier_matches_hand_calculation(p, outcome, brier, _log):
    assert scoring.brier_score(p, outcome) == pytest.approx(brier, abs=1e-9)


@pytest.mark.parametrize("p, outcome, _brier, log", HAND_EXAMPLES)
def test_log_score_matches_hand_calculation(p, outcome, _brier, log):
    assert scoring.log_score(p, outcome) == pytest.approx(log, abs=1e-7)


@pytest.mark.parametrize("p", [0.02, 0.3, 0.5, 0.7, 0.98])
def test_true_false_mean_the_same_as_yes_no(p):
    assert scoring.brier_score(p, True) == scoring.brier_score(p, "yes")
    assert scoring.brier_score(p, False) == scoring.brier_score(p, "no")
    assert scoring.log_score(p, True) == scoring.log_score(p, "yes")
    assert scoring.log_score(p, False) == scoring.log_score(p, "no")


@pytest.mark.parametrize("p", [0.02, 0.3, 0.5, 0.7, 0.98])
def test_saying_p_for_yes_is_saying_1_minus_p_for_no(p):
    """'예일 확률 p'와 '아니오일 확률 1-p'에 같은 결과면 점수도 같아요."""
    assert scoring.brier_score(p, "yes") == pytest.approx(scoring.brier_score(1 - p, "no"))
    assert scoring.log_score(p, "yes") == pytest.approx(scoring.log_score(1 - p, "no"))


def test_closer_forecast_scores_better():
    """'예'로 끝난 문제: 90%가 60%보다 좋아요. Brier는 낮을수록, 로그 점수는 높을수록 좋음."""
    assert scoring.brier_score(0.9, "yes") < scoring.brier_score(0.6, "yes")
    assert scoring.log_score(0.9, "yes") > scoring.log_score(0.6, "yes")
    # '아니오'로 끝나면 거꾸로
    assert scoring.brier_score(0.1, "no") < scoring.brier_score(0.4, "no")
    assert scoring.log_score(0.1, "no") > scoring.log_score(0.4, "no")


def test_perfect_and_worst_brier():
    assert scoring.brier_score(1.0, "yes") == 0.0
    assert scoring.brier_score(0.0, "no") == 0.0
    assert scoring.brier_score(0.0, "yes") == 1.0
    assert scoring.brier_score(1.0, "no") == 1.0


@pytest.mark.parametrize(
    "p, outcome, expected",
    [
        # 100% '예' → 99.9%로 잘라서 ln(0.999) = -0.0010005
        (1.0, "yes", -0.00100050),
        # 0% '예' (완전히 틀림) → 0.1%로 잘라서 ln(0.001) = -6.907755 (무한대가 아님)
        (0.0, "yes", -6.90775528),
        # 0% '아니오' → '아니오'에 100%를 준 셈 → ln(0.999)
        (0.0, "no", -0.00100050),
        # 100% '아니오' → '아니오'에 0%를 준 셈 → ln(0.001)
        (1.0, "no", -6.90775528),
        # 99.95%도 99.9%로 잘려요
        (0.9995, "yes", -0.00100050),
        # 잘리는 경계 안쪽(0.1%)은 그대로: ln(0.001)
        (0.001, "yes", -6.90775528),
    ],
)
def test_log_score_clips_to_metaculus_range(p, outcome, expected):
    score = scoring.log_score(p, outcome)
    assert math.isfinite(score)
    assert score == pytest.approx(expected, abs=1e-7)


def test_metaculus_range_is_what_metaculus_accepts():
    """잘라 내는 범위는 템플릿의 Metaculus 제출 검사(0.001~0.999)와 같아요."""
    assert scoring.LOG_SCORE_MIN_PROB == 0.001
    assert scoring.LOG_SCORE_MAX_PROB == 0.999


def test_numpy_float_is_accepted():
    """봇 예측이 numpy 숫자로 와도 같은 점수예요."""
    assert scoring.brier_score(np.float64(0.7), "yes") == pytest.approx(0.09)
    assert scoring.log_score(np.float64(0.7), "yes") == pytest.approx(-0.35667494)


@pytest.mark.parametrize(
    "bad_p",
    [
        -0.1,  # 0보다 작음
        1.1,  # 1보다 큼
        70,  # 70%를 0.7 대신 70으로 넘긴 실수
        float("nan"),
        float("inf"),
        None,
        "0.7",  # 글자
        True,  # 참/거짓은 확률이 아님
    ],
)
@pytest.mark.parametrize("score", ["brier_score", "log_score"])
def test_bad_probability_is_rejected(score, bad_p):
    with pytest.raises(ValueError):
        getattr(scoring, score)(bad_p, "yes")


@pytest.mark.parametrize(
    "bad_outcome",
    [
        "annulled",  # 취소된 문제는 채점하지 않아요
        "ambiguous",  # 애매하게 끝난 문제도
        "Yes",  # 저장 파일은 소문자 yes/no만 써요
        "",
        None,
        1,  # 숫자 1/0은 받지 않아요 (확률과 헷갈림)
        0,
        0.5,
    ],
)
@pytest.mark.parametrize("score", ["brier_score", "log_score"])
def test_bad_outcome_is_rejected(score, bad_outcome):
    with pytest.raises(ValueError):
        getattr(scoring, score)(0.7, bad_outcome)


# ----- 예/아니오 기준 점수 (F016에서 더함) -----
# 채점 실행기 점수표에서 세 유형을 같은 눈금(0점 = 아무것도 모르는 예측)으로 맞추려고 더했어요.
# 새 식이 아니라 F015 객관식 기준 점수에 선택지 2개(예, 아니오)를 넣은 것이에요:
#     점수 = 100 × ln(일어난 쪽에 준 확률 × 2) ÷ ln 2 = 100 × (log₂ p + 1)
# 로그 점수처럼 0.1%~99.9%로 잘라요(Metaculus가 받는 범위). 손 계산은 log₂ 0.8 = -0.321928,
# log₂ 0.2 = log₂ 0.8 - 2 = -2.321928, log₂ 0.65 = -0.621488, log₂ 0.001 = -3 × log₂ 10 = -9.965784.

# (예측 확률, 정답, 손으로 계산한 기준 점수)
BASELINE_HAND_EXAMPLES = [
    # 점수 안내 페이지 예시: 80% → '예'면 +68, '아니오'면 -132
    (0.8, "yes", 67.80719051),  # 100 × (-0.321928 + 1)
    (0.8, "no", -132.19280949),  # 100 × (-2.321928 + 1)
    (0.5, "yes", 0.0),  # 반반이면 0점
    (0.5, "no", 0.0),
    # 건식 실행 가짜 AI의 35%, '아니오'로 해결: 일어난 쪽 확률 0.65
    (0.35, "no", 37.85116233),  # 100 × (-0.621488 + 1)
    (0.35, True, -51.45731728),  # 100 × (log₂ 0.35 + 1) = 100 × (-1.514573 + 1)
    # 0%라고 했는데 '예': 0.1%로 잘라서 100 × (-9.965784 + 1) = -896.58 (안내 페이지 0.1% → -897)
    (0.0, "yes", -896.57842847),
    (1.0, "no", -896.57842847),  # 100%라고 했는데 '아니오'도 같아요
    (1.0, "yes", 99.85565831),  # 99.9%로 잘라서 100 × (log₂ 0.999 + 1) = 100 × (1 - 0.0014435)
]


@pytest.mark.parametrize("p, outcome, expected", BASELINE_HAND_EXAMPLES)
def test_binary_baseline_score_matches_hand_calculation(p, outcome, expected):
    assert scoring.binary_baseline_score(p, outcome) == pytest.approx(expected, abs=1e-4)


@pytest.mark.parametrize("p", [0.02, 0.2, 0.35, 0.5, 0.8, 0.98])
@pytest.mark.parametrize("outcome", ["yes", "no"])
def test_binary_baseline_score_equals_two_option_multiple_choice(p, outcome):
    # 선택지 2개짜리 객관식과 같은 점수여야 해요 (README의 약속).
    from types import SimpleNamespace

    question = SimpleNamespace(options=["yes", "no"])
    mc = scoring.multiple_choice_baseline_score({"yes": p, "no": 1 - p}, outcome, question)
    assert scoring.binary_baseline_score(p, outcome) == pytest.approx(mc, abs=1e-9)


@pytest.mark.parametrize("bad_p", [-0.1, 1.5, 70, float("nan"), None, "0.7", True])
def test_binary_baseline_score_rejects_bad_probability(bad_p):
    with pytest.raises(ValueError):
        scoring.binary_baseline_score(bad_p, "yes")


@pytest.mark.parametrize("bad_outcome", ["annulled", "ambiguous", "Yes", "", None, 1, 0])
def test_binary_baseline_score_rejects_bad_outcome(bad_outcome):
    with pytest.raises(ValueError):
        scoring.binary_baseline_score(0.7, bad_outcome)
