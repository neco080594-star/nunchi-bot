"""숫자형·단계형 문제 채점 점수 시험 (F014).

backtest/scoring.py의 numeric_baseline_score를 손으로 계산한 값과 맞춰 봐요.
공식 템플릿에는 숫자형 점수가 없어서, 대회(Metaculus) 방식인 '기준 점수(baseline score)'를 써요.

    점수 = 100 × ln(정답 칸에 준 확률 ÷ 기준 확률) ÷ 2

- 칸: 범위 안을 N칸(보통 200, 단계형은 값 개수)으로 나누고, 범위 아래·위에 한 칸씩 더 있어요.
- 기준 확률: 범위 밖 칸은 0.05, 범위 안 칸은 (1 - 0.05 × 열린 경계 수) ÷ N.
- 아무것도 모르는 고른 예측이면 0점, 높을수록 좋아요.

기대값은 주석의 손 계산 그대로예요. 코드의 math.log로 기대값을 만들지 않았고,
따로 소수 30자리 계산(decimal)으로 다시 맞춰 봤어요.
점수 안내 페이지의 '가장 나쁜 점수 -230'(확률 밀도 0.01)과 '가장 좋은 점수 +183'(밀도 35, 두 경계 열림)도
같은 식으로 나와요: 50 × ln(0.01) = -230.26, 50 × ln(35 ÷ 0.9) = +183.04.
"""
import math
from types import SimpleNamespace

import pytest

from backtest import scoring
from bot.fixtures import load_fixture_question


def make_question(lower=0.0, upper=200.0, open_lower=False, open_upper=False,
                  zero_point=None, cdf_size=201):
    """템플릿 문제 객체(NumericQuestion)와 같은 이름의 칸만 가진 가짜 문제."""
    return SimpleNamespace(
        lower_bound=lower, upper_bound=upper,
        open_lower_bound=open_lower, open_upper_bound=open_upper,
        zero_point=zero_point, cdf_size=cdf_size,
    )


def cdf_from_inbound_pmf(below: float, inbound: list[float]) -> list[float]:
    """범위 아래 확률과 범위 안 칸별 확률로 누적 분포(CDF)를 만들어요. 길이는 칸 수 + 1."""
    cdf = [below]
    for p in inbound:
        cdf.append(cdf[-1] + p)
    return cdf


# 0~200 범위, 200칸이면 한 칸이 1이에요. 칸 k는 (k-1, k]를 맡아요 (경계에 걸린 값은 아래 칸).
UNIFORM = [i / 200 for i in range(201)]  # 모든 칸에 0.005 (고른 예측)

# 101~150번 칸(값 100 초과 ~ 150 이하)에 반(0.5)을 몰아 줌: 그 50칸은 0.01씩,
# 나머지 150칸은 0.5 ÷ 150 = 1/300씩. 양쪽 경계 닫힘이라 기준 확률은 1/200 = 0.005.
HALF_MIDDLE = cdf_from_inbound_pmf(
    0.0, [1 / 300] * 100 + [0.01] * 50 + [1 / 300] * 50
)

# (이름, 분포, 정답, 손으로 계산한 점수)
HAND_EXAMPLES = [
    # 고른 예측: 정답 칸 0.005 ÷ 기준 0.005 = 1 → 50 × ln 1 = 0
    ("고른 예측", UNIFORM, "150.5", 0.0),
    # 몰아 준 곳에 정답(120.5 → 121번 칸): 0.01 ÷ 0.005 = 2 → 50 × ln 2 = +34.657359
    ("몰아 준 곳 적중", HALF_MIDDLE, "120.5", 34.65735903),
    # 몰아 준 곳 밖에 정답(10.5 → 11번 칸): (1/300) ÷ (1/200) = 2/3 → 50 × ln(2/3) = -20.273255
    ("몰아 준 곳 빗나감", HALF_MIDDLE, "10.5", -20.27325541),
]


@pytest.mark.parametrize("name, cdf, outcome, expected", HAND_EXAMPLES)
def test_closed_bounds_hand_examples(name, cdf, outcome, expected):
    q = make_question()
    assert scoring.numeric_baseline_score(cdf, outcome, q) == pytest.approx(expected, abs=1e-6)


# 위쪽만 열림(템플릿 가짜 숫자 문제와 같은 모양): 범위 안 0.9를 고르게(칸당 0.0045), 범위 위 0.1.
# 기준 확률: 범위 안 (1 - 0.05) ÷ 200 = 0.00475, 범위 위 0.05.
OPEN_UPPER = [0.9 * i / 200 for i in range(201)]


def test_open_upper_inbound_hand_example():
    # 0.0045 ÷ 0.00475 = 18/19 → 50 × ln(18/19) = -2.703361
    q = make_question(open_upper=True)
    assert scoring.numeric_baseline_score(OPEN_UPPER, "50.5", q) == pytest.approx(-2.70336106, abs=1e-6)


def test_open_upper_above_bound_hand_example():
    # 범위 위 0.1 ÷ 0.05 = 2 → 50 × ln 2 = +34.657359
    q = make_question(open_upper=True)
    got = scoring.numeric_baseline_score(OPEN_UPPER, "above_upper_bound", q)
    assert got == pytest.approx(34.65735903, abs=1e-6)


def test_number_above_open_upper_bound_counts_as_above():
    """정답이 '범위 위' 글자가 아니라 범위를 넘는 숫자로 와도 범위 위 칸으로 채점해요."""
    q = make_question(open_upper=True)
    assert scoring.numeric_baseline_score(OPEN_UPPER, "250", q) == pytest.approx(34.65735903, abs=1e-6)


# 양쪽 열림: 범위 아래 0.02, 범위 안 0.95를 고르게(칸당 0.00475), 범위 위 0.03.
# 기준 확률: 범위 안 (1 - 0.05 × 2) ÷ 200 = 0.0045, 범위 밖 0.05.
OPEN_BOTH = [0.02 + 0.95 * i / 200 for i in range(201)]


@pytest.mark.parametrize("outcome, expected", [
    # 0.02 ÷ 0.05 = 0.4 → 50 × ln 0.4 = -45.814537
    ("below_lower_bound", -45.81453659),
    # 0.03 ÷ 0.05 = 0.6 → 50 × ln 0.6 = -25.541281
    ("above_upper_bound", -25.54128119),
    # 0.00475 ÷ 0.0045 = 19/18 → 50 × ln(19/18) = +2.703361
    ("99.5", 2.70336106),
    ("-3", -45.81453659),  # 범위 아래 숫자도 범위 아래 칸
])
def test_open_both_hand_examples(outcome, expected):
    q = make_question(open_lower=True, open_upper=True)
    assert scoring.numeric_baseline_score(OPEN_BOTH, outcome, q) == pytest.approx(expected, abs=1e-6)


# ----- 단계형 (진짜 가짜 문제 파일: 금메달 0~12개, 13칸, 위쪽 열림) -----
# 값 3에 0.4, 범위 위(13개 이상)에 0.05, 나머지 12개 값에 0.55 ÷ 12씩.
# 칸 k는 값 k-1을 맡아요 (범위 -0.5~12.5를 13칸으로 나눔). 값 3은 4번 칸.
DISCRETE_PMF = [0.55 / 12] * 3 + [0.4] + [0.55 / 12] * 9
DISCRETE_CDF = cdf_from_inbound_pmf(0.0, DISCRETE_PMF)


@pytest.mark.parametrize("outcome, expected", [
    # 기준 확률 (1 - 0.05) ÷ 13. 0.4 ÷ (0.95/13) = 5.2/0.95 = 5.473684 → 50 × ln = +84.997596
    ("3", 84.99759600),
    # (0.55/12) ÷ (0.95/13) = 7.15/11.4 = 0.627193 → 50 × ln = -23.325050
    ("7", -23.32504993),
    ("0", -23.32504993),   # 가장 아래 값(범위 맨 아래 칸)
    ("12", -23.32504993),  # 가장 위 값(범위 맨 위 칸)
    ("3.0", 84.99759600),  # 정답 글자가 3.0이어도 같아요
    # 범위 위 0.05 ÷ 0.05 = 1 → 0
    ("above_upper_bound", 0.0),
])
def test_discrete_fixture_hand_examples(outcome, expected):
    q = load_fixture_question("discrete")
    assert q.cdf_size == 14
    got = scoring.numeric_baseline_score(DISCRETE_CDF, outcome, q)
    assert got == pytest.approx(expected, abs=1e-6)


# ----- 칸 고르기 -----

@pytest.mark.parametrize("outcome, bucket", [
    ("0", 1),        # 닫힌 아래 경계값은 첫 칸
    ("0.5", 1),
    ("1", 1),        # 경계에 딱 걸리면 아래 칸 (템플릿 약속: cdf[i] = P(값 ≤ i번째 위치))
    ("1.0001", 2),
    ("100", 100),
    ("100.5", 101),
    ("150", 150),
    ("150.0001", 151),
    ("199.9", 200),
    ("200", 200),    # 닫힌 위 경계값은 마지막 칸
])
def test_bucket_edges_linear(outcome, bucket):
    assert scoring.outcome_bucket(outcome, make_question()) == bucket


def test_bucket_edge_decides_score():
    """150은 몰아 준 칸(150번)에 들고, 150.0001은 그 밖(151번)이에요."""
    q = make_question()
    assert scoring.numeric_baseline_score(HALF_MIDDLE, "150", q) == pytest.approx(34.65735903, abs=1e-6)
    assert scoring.numeric_baseline_score(HALF_MIDDLE, "150.0001", q) == pytest.approx(-20.27325541, abs=1e-6)
    assert scoring.numeric_baseline_score(HALF_MIDDLE, "100", q) == pytest.approx(-20.27325541, abs=1e-6)
    assert scoring.numeric_baseline_score(HALF_MIDDLE, "100.5", q) == pytest.approx(34.65735903, abs=1e-6)


@pytest.mark.parametrize("outcome, bucket", [
    ("below_lower_bound", 0),
    ("above_upper_bound", 201),
    (-0.001, 0),
    (200.001, 201),
])
def test_bucket_out_of_bounds(outcome, bucket):
    q = make_question(open_lower=True, open_upper=True)
    assert scoring.outcome_bucket(outcome, q) == bucket


@pytest.mark.parametrize("outcome, bucket", [
    # 범위 1~1000, 영점 0인 로그 눈금: 위치 = log10(값) ÷ 3
    ("1", 1),
    ("10", 67),      # 위치 1/3 → 66.67번째 경계 위 → 67번 칸
    ("100", 134),    # 위치 2/3 → 133.33 → 134번 칸
    ("1000", 200),
    ("31.6227766", 100),  # √1000 → 위치 0.5 근처 (99.99999...) → 100번 칸
])
def test_bucket_log_scale(outcome, bucket):
    q = make_question(lower=1.0, upper=1000.0, zero_point=0.0)
    assert scoring.outcome_bucket(outcome, q) == bucket


@pytest.mark.parametrize("lower, upper, zero_point", [
    (1.0, 1000.0, 0.0),
    (0.1, 1000.0, -10.0),   # 영점이 0이 아닌 로그 눈금
    (3.0, 123.4, 0.05),
    (0.0, 200.0, None),     # 보통(직선) 눈금
])
@pytest.mark.parametrize("fraction", [0.0, 0.001, 0.25, 0.5, 0.731, 0.999, 1.0])
def test_position_matches_template(lower, upper, zero_point, fraction):
    """위치 계산이 템플릿(forecasting-tools)의 계산과 같아요."""
    from forecasting_tools.data_models.numeric_report import NumericDistribution, Percentile

    q = make_question(lower=lower, upper=upper, zero_point=zero_point)
    dist = NumericDistribution(
        declared_percentiles=[Percentile(percentile=0.1 * k, value=lower + (upper - lower) * 0.1 * k)
                              for k in range(1, 10)],
        open_upper_bound=False, open_lower_bound=False,
        upper_bound=upper, lower_bound=lower, zero_point=zero_point, cdf_size=201,
        strict_validation=False,
    )
    value = lower + (upper - lower) * fraction
    assert scoring.unscaled_location(value, q) == pytest.approx(
        dist._nominal_location_to_cdf_location(value), abs=1e-12
    )


def test_log_scale_zero_point_matters():
    """영점이 다르면 같은 값이라도 다른 칸이에요 (범위 0.1~1000, 값 10)."""
    zero = make_question(lower=0.1, upper=1000.0, zero_point=0.0)
    shifted = make_question(lower=0.1, upper=1000.0, zero_point=-10.0)
    # 영점 0: log(10/0.1)/log(1000/0.1) = 2/4 = 0.5 → 100번 칸 경계 → 100번 칸
    assert scoring.outcome_bucket("10", zero) == 100
    assert scoring.outcome_bucket("10", shifted) != 100


@pytest.mark.parametrize("outcome, bucket", [("123.4", 200), ("3", 1)])
def test_bound_values_with_rounding_noise_stay_inside(outcome, bucket):
    """로그 눈금에서 위 경계값의 위치가 소수점 오차로 1.0000000000000002가 돼도 마지막 칸이에요."""
    q = make_question(lower=3.0, upper=123.4, zero_point=-10.0)
    assert scoring.unscaled_location(123.4, q) > 1.0  # 이 범위에서는 실제로 1을 살짝 넘어요
    assert scoring.outcome_bucket(outcome, q) == bucket


def test_cdf_to_pmf_has_out_of_bound_cells():
    pmf = scoring.cdf_to_pmf(OPEN_BOTH)
    assert len(pmf) == 202
    assert pmf[0] == pytest.approx(0.02)
    assert pmf[-1] == pytest.approx(0.03)
    assert pmf[1] == pytest.approx(0.00475)
    assert sum(pmf) == pytest.approx(1.0)


# ----- 봇이 실제로 내는 분포 그대로 -----

def _template_distribution(question, percentiles):
    from forecasting_tools.data_models.numeric_report import NumericDistribution, Percentile

    return NumericDistribution.from_question(
        [Percentile(percentile=p, value=v) for p, v in percentiles], question
    )


def test_scores_template_distribution_for_numeric_fixture():
    """가짜 숫자 문제(10만~90만, 위쪽 열림)에 템플릿 분포를 만들어 그 CDF 그대로 채점해요."""
    q = load_fixture_question("numeric")
    sharp = _template_distribution(q, [(0.1, 380000), (0.5, 400000), (0.9, 420000)])
    wide = _template_distribution(q, [(0.1, 200000), (0.5, 400000), (0.9, 700000)])
    sharp_cdf = [p.percentile for p in sharp.cdf]
    wide_cdf = [p.percentile for p in wide.cdf]
    assert len(sharp_cdf) == 201

    hit_sharp = scoring.numeric_baseline_score(sharp_cdf, "400000", q)
    hit_wide = scoring.numeric_baseline_score(wide_cdf, "400000", q)
    miss_sharp = scoring.numeric_baseline_score(sharp_cdf, "800000", q)
    miss_wide = scoring.numeric_baseline_score(wide_cdf, "800000", q)
    # 맞히면 좁은(자신 있는) 분포가 더 좋고, 크게 빗나가면 좁은 분포가 더 나빠요.
    assert hit_sharp > hit_wide > 0
    assert miss_sharp < miss_wide
    # 점수 안내 페이지의 범위(-230 ~ +183) 안
    for s in (hit_sharp, hit_wide, miss_sharp, miss_wide):
        assert -231 < s < 184


def test_template_distribution_matches_formula():
    """템플릿 CDF로 낸 점수 = 50 × ln(정답 칸 확률 ÷ (0.95/200)). 칸은 템플릿 위치 계산으로 찾아요."""
    q = load_fixture_question("numeric")
    dist = _template_distribution(q, [(0.1, 250000), (0.5, 400000), (0.9, 600000)])
    cdf = [p.percentile for p in dist.cdf]
    value = 523456.0
    position = dist._nominal_location_to_cdf_location(value)
    k = math.ceil(position * 200)
    expected = 50 * math.log((cdf[k] - cdf[k - 1]) / (0.95 / 200))
    assert scoring.numeric_baseline_score(cdf, str(value), q) == pytest.approx(expected, abs=1e-9)


def test_scores_template_distribution_for_discrete_fixture():
    q = load_fixture_question("discrete")
    dist = _template_distribution(q, [(0.1, 1), (0.5, 3), (0.9, 6)])
    cdf = [p.percentile for p in dist.cdf]
    assert len(cdf) == 14
    near = scoring.numeric_baseline_score(cdf, "3", q)
    far = scoring.numeric_baseline_score(cdf, "11", q)
    assert near > 0 > far


# ----- 잘못된 입력은 오류 -----

@pytest.mark.parametrize("outcome", [
    "annulled", "ambiguous", "", "abc", "nan", "inf", None, True, False, float("nan"),
    "2026-01-01",
])
def test_bad_outcomes_raise(outcome):
    with pytest.raises(ValueError):
        scoring.numeric_baseline_score(UNIFORM, outcome, make_question())


@pytest.mark.parametrize("cdf", [
    UNIFORM[:-1],                       # 200개 (201개여야 함)
    UNIFORM + [1.0],                    # 202개
    [100 * x for x in UNIFORM],         # 0~1 대신 0~100(백분율)
    [x - 0.01 for x in UNIFORM],        # 0보다 작은 값
    UNIFORM[:100] + [0.3] + UNIFORM[101:],  # 내려가는 곳
    UNIFORM[:50] + [float("nan")] + UNIFORM[51:],
])
def test_bad_cdfs_raise(cdf):
    with pytest.raises(ValueError):
        scoring.numeric_baseline_score(cdf, "150.5", make_question())


def test_bool_in_cdf_raises():
    with pytest.raises(ValueError):
        scoring.numeric_baseline_score([False] + UNIFORM[1:-1] + [True], "150.5", make_question())


def test_outside_closed_bound_raises():
    """닫힌 경계 밖으로는 해결될 수 없어요. 그런 정답이 오면 0점이나 -무한대가 아니라 오류예요."""
    q = make_question()
    for outcome in ("above_upper_bound", "below_lower_bound", "200.5", "-1"):
        with pytest.raises(ValueError):
            scoring.numeric_baseline_score(UNIFORM, outcome, q)


@pytest.mark.parametrize("outcome, open_lower, open_upper", [
    ("below_lower_bound", False, True),
    ("-1", False, True),
    ("above_upper_bound", True, False),
    ("201", True, False),
])
def test_outside_closed_bound_raises_even_if_cdf_has_mass_there(outcome, open_lower, open_upper):
    """분포가 범위 밖에 확률을 줬더라도, 닫힌 쪽 경계 밖 정답은 오류예요."""
    q = make_question(open_lower=open_lower, open_upper=open_upper)
    with pytest.raises(ValueError, match="닫힌"):
        scoring.numeric_baseline_score(OPEN_BOTH, outcome, q)


@pytest.mark.parametrize("outcome", ["inf", "-inf", float("inf"), float("-inf"), "nan"])
def test_infinite_outcomes_raise_on_open_question(outcome):
    """양쪽 열린 문제에서도 무한대 정답은 '범위 밖'이 아니라 오류예요."""
    q = make_question(open_lower=True, open_upper=True)
    with pytest.raises(ValueError):
        scoring.numeric_baseline_score(OPEN_BOTH, outcome, q)


def test_zero_mass_on_outcome_raises():
    """정답 칸 확률이 0이면 ln(0)이라 점수를 낼 수 없어요. Metaculus도 이런 분포는 받지 않아요."""
    flat = cdf_from_inbound_pmf(0.0, [0.0] * 10 + [1 / 190] * 190)
    with pytest.raises(ValueError):
        scoring.numeric_baseline_score(flat, "5.5", make_question())


def test_binary_scores_unchanged():
    """F013 점수는 그대로예요."""
    assert scoring.brier_score(0.7, "yes") == pytest.approx(0.09)
    assert scoring.log_score(0.7, "yes") == pytest.approx(-0.35667494, abs=1e-7)
