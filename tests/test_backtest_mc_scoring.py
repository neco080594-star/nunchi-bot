"""객관식 문제 채점 점수 시험 (F015).

backtest/scoring.py의 multiple_choice_baseline_score를 손으로 계산한 값과 맞춰 봐요.
공식 템플릿에는 객관식 점수가 없어서(템플릿에 '아직 안 만듦'으로 비어 있음),
숫자형(F014)과 같은 대회(Metaculus) 방식 '기준 점수(baseline score)'를 써요.

    점수 = 100 × ln(정답 선택지에 준 확률 × 선택지 수) ÷ ln(선택지 수)
         = 100 × log_N(N × p)          (N = 선택지 수, p = 정답 선택지 확률)

- 모든 선택지에 1/N씩(아무것도 모름)이면 0점, 정답에 100%면 +100점. 높을수록 좋아요.
- 점수 안내 페이지(Metaculus Scores FAQ) 글: '모든 결과에 같은 확률이면 0, 예/아니오·객관식을
  완벽하게 맞히면 +100'. 식 그림은 안 읽혀서, 페이지의 숫자로 맞춰 봐요:
  예/아니오 예시 '80% → 예면 +68, 아니오면 -132'와 표(70%·90%·99%), 8지선다 '가장 나쁜 점수 -232'.
  예/아니오는 선택지 2개짜리 객관식과 같아요.

기대값은 주석의 손 계산 그대로예요. 코드의 math.log로 기대값을 만들지 않았어요.
손 계산은 log_4(x) = log_2(x) ÷ 2, log_2(10) = 3.321928095를 써요.
"""
import math
from types import SimpleNamespace

import numpy as np
import pytest
from forecasting_tools.data_models.multiple_choice_report import (
    PredictedOption,
    PredictedOptionList,
)

from backtest import scoring
from bot.fixtures import load_fixture_question

# 가짜 객관식 문제(tests/fixtures/questions/multiple_choice.json)의 선택지 4개
MC_QUESTION = load_fixture_question("multiple_choice")
OPTIONS = ["Blue Party", "Green Party", "Orange Party", "Other"]

# 봇이 4:3:2:1로 말한 예측
PRED_4321 = {"Blue Party": 0.4, "Green Party": 0.3, "Orange Party": 0.2, "Other": 0.1}
UNIFORM_4 = {name: 0.25 for name in OPTIONS}


def make_question(options):
    """템플릿 문제 객체(MultipleChoiceQuestion)와 같은 이름의 칸(options)만 가진 가짜 문제."""
    return SimpleNamespace(options=list(options))


def as_bot_prediction(probs: dict) -> PredictedOptionList:
    """봇이 실제로 내는 객관식 예측 객체(템플릿 PredictedOptionList)로 바꿔요."""
    return PredictedOptionList(
        predicted_options=[
            PredictedOption(option_name=name, probability=p) for name, p in probs.items()
        ]
    )


def test_fixture_question_has_the_four_options():
    """손 계산은 가짜 문제의 선택지 4개를 기준으로 해요."""
    assert list(MC_QUESTION.options) == OPTIONS


# (이름, 예측, 정답, 손으로 계산한 점수). N = 4라서 ln(4p) ÷ ln 4 = log_2(4p) ÷ 2.
HAND_EXAMPLES = [
    # 고르게 0.25씩: 4 × 0.25 = 1 → ln 1 = 0 → 0점
    ("고른 예측", UNIFORM_4, "Green Party", 0.0),
    # 4:3:2:1, 정답 Blue(0.4): log_2(1.6) = 4 - log_2 10 = 0.678071905 → ÷2 → ×100 = +33.9035953
    ("가장 높게 본 것이 정답", PRED_4321, "Blue Party", 33.90359526),
    # 정답 Green(0.3): log_2(1.2) = log_2 12 - log_2 10 = 3.584962501 - 3.321928095 = 0.263034406
    #   → ÷2 → ×100 = +13.1517203
    ("두 번째가 정답", PRED_4321, "Green Party", 13.15172029),
    # 정답 Orange(0.2): log_2(0.8) = 3 - log_2 10 = -0.321928095 → ÷2 → ×100 = -16.0964047
    ("세 번째가 정답", PRED_4321, "Orange Party", -16.09640474),
    # 정답 Other(0.1): log_2(0.4) = 2 - log_2 10 = -1.321928095 → ÷2 → ×100 = -66.0964047
    ("가장 낮게 본 것이 정답", PRED_4321, "Other", -66.09640474),
]


@pytest.mark.parametrize("name, probs, outcome, expected", HAND_EXAMPLES)
def test_matches_hand_calculation(name, probs, outcome, expected):
    score = scoring.multiple_choice_baseline_score(probs, outcome, MC_QUESTION)
    assert score == pytest.approx(expected, abs=1e-6), name


@pytest.mark.parametrize("name, probs, outcome, expected", HAND_EXAMPLES)
def test_bot_prediction_object_gives_same_score(name, probs, outcome, expected):
    """봇이 내는 예측 객체(PredictedOptionList)를 그대로 넣어도 같은 점수예요 (F016 채점 실행기용)."""
    score = scoring.multiple_choice_baseline_score(as_bot_prediction(probs), outcome, MC_QUESTION)
    assert score == pytest.approx(expected, abs=1e-6), name


def test_two_questions_differ_by_exactly_100_when_n_times_p_differs_by_factor_n():
    """손 계산끼리의 관계: Blue(0.4)와 Other(0.1)는 4배 차이 → 점수는 정확히 100점 차이."""
    blue = scoring.multiple_choice_baseline_score(PRED_4321, "Blue Party", MC_QUESTION)
    other = scoring.multiple_choice_baseline_score(PRED_4321, "Other", MC_QUESTION)
    assert blue - other == pytest.approx(100.0, abs=1e-9)


def test_perfect_forecast_scores_100():
    """정답에 100%면 +100점 (안내 페이지: '완벽하게 맞히면 +100')."""
    probs = {"Blue Party": 0.0, "Green Party": 1.0, "Orange Party": 0.0, "Other": 0.0}
    assert scoring.multiple_choice_baseline_score(probs, "Green Party", MC_QUESTION) == pytest.approx(100.0)


@pytest.mark.parametrize("outcome", OPTIONS)
def test_uniform_scores_zero_for_any_answer(outcome):
    assert scoring.multiple_choice_baseline_score(UNIFORM_4, outcome, MC_QUESTION) == pytest.approx(0.0, abs=1e-12)


# 안내 페이지 숫자와 맞추기. 페이지 값은 반올림·버림이 섞여 있어서 1점 안쪽이면 같다고 봐요.
# (선택지 수, 정답 선택지 확률, 페이지 값, 손 계산)
PAGE_ANCHORS = [
    # 예/아니오 = 선택지 2개. 80% 예측: 예면 100 × log_2(1.6) = +67.807 → 페이지 +68
    (2, 0.8, 68, 67.80719051),
    # 80% 예측, 아니오로 끝남 → 정답 쪽에 20%: 100 × log_2(0.4) = -132.193 → 페이지 -132
    (2, 0.2, -132, -132.19280949),
    # 70%: 100 × log_2(1.4) = +48.543 → 페이지 +48 / 30%: 100 × log_2(0.6) = -73.697 → 페이지 -74
    (2, 0.7, 48, 48.54268272),
    (2, 0.3, -74, -73.69655942),
    # 90%: 100 × log_2(1.8) = +84.800 → +85 / 10%: 100 × log_2(0.2) = -232.193 → -232
    (2, 0.9, 85, 84.79969066),
    (2, 0.1, -232, -232.19280949),
    # 99%: 100 × log_2(1.98) = +98.550 → +99 / 1%: 100 × log_2(0.02) = -564.386 → -564
    (2, 0.99, 99, 98.55004303),
    (2, 0.01, -564, -564.38561898),
    # 예/아니오 가장 나쁜 점수(0.1%): 100 × log_2(0.002) = -896.578 → 페이지 -897
    (2, 0.001, -897, -896.57842847),
    # 8지선다 가장 나쁜 점수(0.1%): 100 × log_8(0.008) = 100 × (3 - log_2 1000) ÷ 3
    #   = 100 × (3 - 9.965784285) ÷ 3 = -232.193 → 페이지 -232
    (8, 0.001, -232, -232.19280949),
    # 8지선다 가장 좋은 점수(99.9%): 100 × log_8(7.992) = 100 × (3 + log_2 0.999) ÷ 3 = +99.952 → 페이지 +99.9
    (8, 0.999, 99.9, 99.95188610),
]


@pytest.mark.parametrize("n, p, page_value, hand", PAGE_ANCHORS)
def test_matches_metaculus_scores_page(n, p, page_value, hand):
    options = [f"option {i}" for i in range(n)]
    rest = (1.0 - p) / (n - 1)
    probs = {name: (p if i == 0 else rest) for i, name in enumerate(options)}
    score = scoring.multiple_choice_baseline_score(probs, "option 0", make_question(options))
    assert score == pytest.approx(hand, abs=1e-6)
    assert abs(score - page_value) < 1.0


def test_only_the_answer_probability_matters():
    """정답에 준 확률이 같으면, 나머지를 틀린 선택지에 어떻게 나눴든 점수가 같아요 (로그 점수의 성질)."""
    a = {"Blue Party": 0.4, "Green Party": 0.3, "Orange Party": 0.2, "Other": 0.1}
    b = {"Blue Party": 0.4, "Green Party": 0.05, "Orange Party": 0.05, "Other": 0.5}
    assert scoring.multiple_choice_baseline_score(a, "Blue Party", MC_QUESTION) == pytest.approx(
        scoring.multiple_choice_baseline_score(b, "Blue Party", MC_QUESTION)
    )


def test_more_probability_on_answer_scores_better():
    scores = [
        scoring.multiple_choice_baseline_score(
            {"Blue Party": p, "Green Party": (1 - p) / 3, "Orange Party": (1 - p) / 3, "Other": (1 - p) / 3},
            "Blue Party",
            MC_QUESTION,
        )
        for p in (0.05, 0.25, 0.5, 0.9)
    ]
    assert scores == sorted(scores)
    assert scores[0] < 0 < scores[2]


def test_option_order_does_not_matter():
    reordered = {"Other": 0.1, "Orange Party": 0.2, "Blue Party": 0.4, "Green Party": 0.3}
    assert scoring.multiple_choice_baseline_score(reordered, "Orange Party", MC_QUESTION) == pytest.approx(
        -16.09640474, abs=1e-6
    )


def test_numpy_float_is_accepted():
    probs = {name: np.float64(p) for name, p in PRED_4321.items()}
    assert scoring.multiple_choice_baseline_score(probs, "Blue Party", MC_QUESTION) == pytest.approx(
        33.90359526, abs=1e-6
    )


@pytest.mark.parametrize(
    "bad_outcome",
    [
        "annulled",  # 취소된 문제는 채점하지 않아요
        "ambiguous",  # 애매하게 끝난 문제도
        "Purple Party",  # 선택지에 없는 답
        "blue party",  # 저장 파일은 선택지 이름 그대로 써요 (대소문자 다르면 다른 답)
        "",
        None,
        0,  # 선택지 번호는 받지 않아요
        True,
    ],
)
def test_bad_outcome_is_rejected(bad_outcome):
    with pytest.raises(ValueError):
        scoring.multiple_choice_baseline_score(PRED_4321, bad_outcome, MC_QUESTION)


@pytest.mark.parametrize(
    "bad_probs",
    [
        # 선택지 하나가 빠짐
        {"Blue Party": 0.5, "Green Party": 0.3, "Orange Party": 0.2},
        # 문제에 없는 선택지가 끼어 있음
        {"Blue Party": 0.4, "Green Party": 0.3, "Orange Party": 0.2, "Other": 0.05, "Purple Party": 0.05},
        # 선택지 이름이 다름 (대소문자)
        {"blue party": 0.4, "Green Party": 0.3, "Orange Party": 0.2, "Other": 0.1},
        # 40% 를 0.4 대신 40으로 넘긴 실수
        {"Blue Party": 40, "Green Party": 30, "Orange Party": 20, "Other": 10},
        # 0보다 작은 값
        {"Blue Party": 0.6, "Green Party": 0.3, "Orange Party": 0.2, "Other": -0.1},
        # 합이 1이 아님 (1.1, 0.9)
        {"Blue Party": 0.5, "Green Party": 0.3, "Orange Party": 0.2, "Other": 0.1},
        {"Blue Party": 0.3, "Green Party": 0.3, "Orange Party": 0.2, "Other": 0.1},
        # 숫자가 아닌 값
        {"Blue Party": float("nan"), "Green Party": 0.3, "Orange Party": 0.2, "Other": 0.1},
        {"Blue Party": "0.4", "Green Party": 0.3, "Orange Party": 0.2, "Other": 0.1},
        {"Blue Party": True, "Green Party": 0.0, "Orange Party": 0.0, "Other": 0.0},
        {"Blue Party": None, "Green Party": 0.3, "Orange Party": 0.2, "Other": 0.1},
        # 빈 예측
        {},
    ],
)
def test_bad_prediction_is_rejected(bad_probs):
    with pytest.raises(ValueError):
        scoring.multiple_choice_baseline_score(bad_probs, "Blue Party", MC_QUESTION)


def test_duplicate_option_in_bot_prediction_is_rejected():
    """봇 예측 객체에 같은 선택지가 두 번 나오면 막아요 (사전으로 바꾸면 하나가 조용히 사라지니까요).

    줄을 하나 버리면 남은 4개 합이 딱 1이 되게 골라서, 합 검사가 아니라 중복 검사가 잡는지 봐요.
    """
    duplicated = PredictedOptionList.model_construct(
        predicted_options=[
            PredictedOption(option_name="Blue Party", probability=0.4),
            PredictedOption(option_name="Green Party", probability=0.3),
            PredictedOption(option_name="Orange Party", probability=0.2),
            PredictedOption(option_name="Other", probability=0.1),
            PredictedOption(option_name="Blue Party", probability=0.4),
        ]
    )
    with pytest.raises(ValueError):
        scoring.multiple_choice_baseline_score(duplicated, "Blue Party", MC_QUESTION)


@pytest.mark.parametrize("bad_prediction", [None, [0.4, 0.3, 0.2, 0.1], "Blue Party", 0.4])
def test_prediction_must_be_mapping_or_bot_prediction(bad_prediction):
    """선택지 이름 없이 확률만 늘어놓은 목록은 순서가 섞이면 틀린 점수가 나와서 받지 않아요."""
    with pytest.raises(ValueError):
        scoring.multiple_choice_baseline_score(bad_prediction, "Blue Party", MC_QUESTION)


def test_zero_on_the_answer_is_rejected():
    """정답에 0%면 ln 0 = -무한대라 점수를 못 내요 (봇은 선택지마다 최소 0.1%를 줘서 생기지 않아요)."""
    probs = {"Blue Party": 0.0, "Green Party": 0.5, "Orange Party": 0.3, "Other": 0.2}
    with pytest.raises(ValueError):
        scoring.multiple_choice_baseline_score(probs, "Blue Party", MC_QUESTION)


def test_zero_on_a_wrong_option_is_fine():
    probs = {"Blue Party": 0.5, "Green Party": 0.0, "Orange Party": 0.3, "Other": 0.2}
    # log_4(4 × 0.5) = log_4 2 = 0.5 → +50
    assert scoring.multiple_choice_baseline_score(probs, "Blue Party", MC_QUESTION) == pytest.approx(50.0)


def test_sum_within_rounding_is_accepted():
    """합이 1과 아주 조금(소수점 오차) 다른 것은 받아요."""
    probs = {"Blue Party": 0.4 + 1e-12, "Green Party": 0.3, "Orange Party": 0.2, "Other": 0.1}
    assert math.isfinite(scoring.multiple_choice_baseline_score(probs, "Blue Party", MC_QUESTION))


@pytest.mark.parametrize("options", [["only one"], []])
def test_question_needs_at_least_two_options(options):
    """선택지가 1개면 ln 1 = 0으로 나누게 돼요. 채점하지 않아요."""
    probs = {name: 1.0 for name in options}
    with pytest.raises(ValueError):
        scoring.multiple_choice_baseline_score(probs, "only one", make_question(options))


def test_question_with_duplicate_options_is_rejected():
    question = make_question(["A", "A", "B"])
    with pytest.raises(ValueError):
        scoring.multiple_choice_baseline_score({"A": 0.5, "B": 0.5}, "A", question)
