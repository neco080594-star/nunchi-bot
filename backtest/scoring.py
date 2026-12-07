"""과거 문제 채점 점수 계산 (설계서 5장). 점수 계산식은 감독 승인 없이 바꾸지 않아요.

예/아니오 문제 (F013):
- brier_score(p, outcome) = (p - 결과)^2. 결과는 '예'=1, '아니오'=0.
  낮을수록 좋아요. 0이 만점, 1이 가장 나쁨. 늘 반반(50%)이라고 하면 0.25.
- log_score(p, outcome) = ln(실제로 일어난 쪽에 준 확률). 자연로그예요(템플릿과 같음).
  높을수록(0에 가까울수록) 좋아요. 늘 반반이라고 하면 ln(0.5) = -0.693.
  0%나 100%면 ln(0) = -무한대가 되니, Metaculus가 받는 범위(0.1%~99.9%)로 잘라서 계산해요.

p는 '예'일 확률(0~1)이에요. 70%는 0.7로 넘겨요.
outcome은 저장 파일의 정답 글자("yes"/"no") 또는 True/False예요.
취소·애매("annulled", "ambiguous")처럼 채점하면 안 되는 값은 오류로 막아요.
- binary_baseline_score(p, outcome) = 100 × (log₂ 일어난 쪽 확률 + 1) (F016에서 더함).
  아래 객관식 기준 점수에 선택지 2개를 넣은 것과 같아요. 세 유형을 한 눈금으로 비교하려고 써요.

숫자형·단계형 문제 (F014):
- numeric_baseline_score(cdf, outcome, question) = 100 × ln(정답 칸 확률 ÷ 기준 확률) ÷ 2.
  공식 템플릿에는 숫자형 점수가 없어서 대회(Metaculus) 방식인 '기준 점수(baseline score)'를 써요.
  높을수록 좋아요. 아무것도 모르는 고른 예측이면 0점이에요.
- 칸: 범위 안을 N칸(숫자형은 보통 200, 단계형은 값 개수)으로 나누고, 범위 아래·위에 한 칸씩 더 있어요.
  칸 k(1~N)는 위치 ((k-1)/N, k/N]를 맡아요. 경계에 딱 걸린 값은 아래 칸이에요
  (템플릿 약속: cdf[i] = P(값 ≤ i번째 위치), cdf[0] = P(값 < 아래 경계)).
- 기준 확률: 범위 밖 칸은 0.05, 범위 안 칸은 (1 - 0.05 × 열린 경계 수) ÷ N.
- cdf는 봇이 내는 누적 분포 그대로예요: [p.percentile for p in 분포.cdf] (길이 N + 1).
- question은 템플릿 문제 객체(NumericQuestion, DiscreteQuestion)예요.
- outcome은 저장 파일의 정답 글자("523000.0", "3", "below_lower_bound", "above_upper_bound") 또는 숫자예요.

객관식 문제 (F015):
- multiple_choice_baseline_score(prediction, outcome, question) = 100 × ln(정답 선택지 확률 × N) ÷ ln N.
  N은 선택지 수. 숫자형과 같은 대회 방식 '기준 점수'예요. 1/N씩 고르게 주면 0점, 정답에 100%면 +100점.
  선택지 2개면 예/아니오 기준 점수(100 × (log2 p + 1))와 같아요.
- prediction은 봇 예측 객체(PredictedOptionList) 그대로나 {선택지 이름: 확률} 사전이에요.
  선택지 이름이 문제와 정확히 같아야 하고, 확률은 0~1, 합은 1이어야 해요.
- outcome은 저장 파일의 정답 글자(선택지 이름 그대로)예요. question은 템플릿 문제 객체(MultipleChoiceQuestion).
"""
import math
from collections.abc import Mapping
from numbers import Real

# Metaculus가 예/아니오 예측으로 받는 범위 (템플릿 metaculus_client의 제출 검사와 같음)
LOG_SCORE_MIN_PROB = 0.001
LOG_SCORE_MAX_PROB = 0.999


def _check_probability(p) -> float:
    if isinstance(p, bool) or not isinstance(p, Real):
        raise ValueError(f"확률은 0~1 사이 숫자여야 해요: {p!r}")
    p = float(p)
    if not 0.0 <= p <= 1.0:  # nan·무한대도 여기서 걸려요
        raise ValueError(f"확률은 0~1 사이 숫자여야 해요 (70%는 0.7): {p!r}")
    return p


def _check_outcome(outcome) -> bool:
    """정답이 '예'면 True, '아니오'면 False."""
    if outcome is True or outcome == "yes":
        return True
    if outcome is False or outcome == "no":
        return False
    raise ValueError(f"예/아니오 정답은 'yes'·'no' 또는 True·False여야 해요: {outcome!r}")


def brier_score(p, outcome) -> float:
    """Brier 점수 = (p - 결과)^2. 낮을수록 좋아요."""
    p = _check_probability(p)
    result = 1.0 if _check_outcome(outcome) else 0.0
    return (p - result) ** 2


def log_score(p, outcome) -> float:
    """로그 점수 = ln(실제로 일어난 쪽에 준 확률). 높을수록 좋아요."""
    p = _check_probability(p)
    p = min(max(p, LOG_SCORE_MIN_PROB), LOG_SCORE_MAX_PROB)
    return math.log(p if _check_outcome(outcome) else 1.0 - p)


def binary_baseline_score(p, outcome) -> float:
    """예/아니오 기준 점수 = 100 × (log₂ 일어난 쪽 확률 + 1). 높을수록 좋아요 (F016).

    새 식이 아니라 객관식 기준 점수(F015)에 선택지 2개를 넣은 것이에요. 반반이면 0점.
    로그 점수처럼 0.1%~99.9%로 잘라요.
    """
    return 100.0 * (log_score(p, outcome) / math.log(2) + 1.0)


# ----- 숫자형·단계형 (F014) -----

# 대회 방식 기준 확률: 범위 밖 칸 하나에 0.05, 열린 경계 하나마다 범위 안에서 0.05를 덜어요.
OUT_OF_BOUNDS_BASELINE = 0.05
# 칸 경계에 걸린 값을 소수점 오차 때문에 위 칸으로 보내지 않게 하는 여유
_EDGE_TOLERANCE = 1e-10
BELOW_LOWER_BOUND = "below_lower_bound"
ABOVE_UPPER_BOUND = "above_upper_bound"


def _inbound_count(question) -> int:
    return int(question.cdf_size) - 1


def _check_cdf(cdf, question) -> list[float]:
    expected = int(question.cdf_size)
    values = list(cdf)
    if len(values) != expected:
        raise ValueError(f"누적 분포는 {expected}개여야 해요: {len(values)}개")
    checked = []
    for value in values:
        if isinstance(value, bool) or not isinstance(value, Real):
            raise ValueError(f"누적 분포 값은 0~1 사이 숫자여야 해요: {value!r}")
        value = float(value)
        if not 0.0 <= value <= 1.0:  # nan도 여기서 걸려요
            raise ValueError(f"누적 분포 값은 0~1 사이 숫자여야 해요 (70%는 0.7): {value!r}")
        if checked and value < checked[-1]:
            raise ValueError("누적 분포가 중간에 내려가요")
        checked.append(value)
    return checked


def cdf_to_pmf(cdf) -> list[float]:
    """누적 분포(N+1개)를 칸별 확률(N+2개)로 바꿔요. 맨 앞은 범위 아래, 맨 뒤는 범위 위."""
    values = [float(v) for v in cdf]
    return [values[0]] + [b - a for a, b in zip(values, values[1:])] + [1.0 - values[-1]]


def unscaled_location(value: float, question) -> float:
    """정답 값을 범위 위 위치(아래 경계 0, 위 경계 1)로 바꿔요. 템플릿 계산과 같아요."""
    range_min = float(question.lower_bound)
    range_max = float(question.upper_bound)
    zero_point = question.zero_point
    if zero_point is None:
        return (value - range_min) / (range_max - range_min)
    # 로그 눈금 문제
    deriv_ratio = (range_max - zero_point) / (range_min - zero_point)
    return (
        math.log((value - range_min) * (deriv_ratio - 1) + (range_max - range_min))
        - math.log(range_max - range_min)
    ) / math.log(deriv_ratio)


def _parse_outcome(outcome):
    """'범위 아래'·'범위 위' 글자는 그대로, 숫자는 float로 돌려줘요."""
    if outcome in (BELOW_LOWER_BOUND, ABOVE_UPPER_BOUND):
        return outcome
    if isinstance(outcome, bool):
        raise ValueError(f"숫자형 정답이 아니에요: {outcome!r}")
    if isinstance(outcome, str):
        try:
            value = float(outcome)
        except ValueError:
            raise ValueError(f"숫자형 정답이 아니에요 (취소·애매는 채점 안 함): {outcome!r}") from None
    elif isinstance(outcome, Real):
        value = float(outcome)
    else:
        raise ValueError(f"숫자형 정답이 아니에요: {outcome!r}")
    if not math.isfinite(value):
        raise ValueError(f"숫자형 정답이 아니에요: {outcome!r}")
    return value


def outcome_bucket(outcome, question) -> int:
    """정답이 든 칸 번호. 0은 범위 아래, N+1은 범위 위, 1~N은 범위 안이에요."""
    n = _inbound_count(question)
    value = _parse_outcome(outcome)
    if isinstance(value, str):
        return 0 if value == BELOW_LOWER_BOUND else n + 1
    if value < question.lower_bound:
        return 0
    if value > question.upper_bound:
        return n + 1
    location = unscaled_location(value, question)
    # 경계값의 소수점 오차(예: 위 경계가 1.0000000000000002)는 여유와 앞뒤 칸 막기로 흡수해요.
    return min(max(int(location * n + 1 - _EDGE_TOLERANCE), 1), n)


def numeric_baseline_score(cdf, outcome, question) -> float:
    """대회 방식 기준 점수 = 100 × ln(정답 칸 확률 ÷ 기준 확률) ÷ 2. 높을수록 좋아요."""
    values = _check_cdf(cdf, question)
    n = _inbound_count(question)
    bucket = outcome_bucket(outcome, question)
    if bucket == 0 and not question.open_lower_bound:
        raise ValueError(f"아래 경계가 닫힌 문제인데 정답이 범위 아래예요: {outcome!r}")
    if bucket == n + 1 and not question.open_upper_bound:
        raise ValueError(f"위 경계가 닫힌 문제인데 정답이 범위 위예요: {outcome!r}")
    mass = cdf_to_pmf(values)[bucket]
    if mass <= 0.0:
        raise ValueError(f"정답 칸 확률이 0이라 점수를 낼 수 없어요 (칸 {bucket})")
    if bucket in (0, n + 1):
        baseline = OUT_OF_BOUNDS_BASELINE
    else:
        open_bounds = int(bool(question.open_lower_bound)) + int(bool(question.open_upper_bound))
        baseline = (1.0 - OUT_OF_BOUNDS_BASELINE * open_bounds) / n
    return 100.0 * math.log(mass / baseline) / 2.0


# ----- 객관식 (F015) -----

# 선택지 확률 합이 1과 이만큼까지 달라도 소수점 오차로 봐요 (봇 예측은 합이 1로 맞춰져 와요).
_MC_SUM_TOLERANCE = 1e-6


def _prediction_pairs(prediction) -> list[tuple[str, object]]:
    """봇 예측 객체(PredictedOptionList)나 {선택지: 확률} 사전을 (선택지, 확률) 목록으로 바꿔요."""
    if hasattr(prediction, "predicted_options"):
        return [(o.option_name, o.probability) for o in prediction.predicted_options]
    if isinstance(prediction, Mapping):
        return list(prediction.items())
    raise ValueError(
        f"객관식 예측은 봇 예측 객체나 {{선택지 이름: 확률}} 사전이어야 해요: {type(prediction).__name__}"
    )


def _check_option_probabilities(prediction, options: list[str]) -> dict[str, float]:
    pairs = _prediction_pairs(prediction)
    names = [name for name, _ in pairs]
    if len(set(names)) != len(names):
        raise ValueError(f"예측에 같은 선택지가 두 번 나와요: {names}")
    if set(names) != set(options):
        missing = [o for o in options if o not in names]
        extra = [n for n in names if n not in options]
        raise ValueError(f"예측 선택지가 문제와 달라요. 빠짐: {missing}, 문제에 없음: {extra}")
    probs = {}
    for name, p in pairs:
        if isinstance(p, bool) or not isinstance(p, Real):
            raise ValueError(f"선택지 확률은 0~1 사이 숫자여야 해요: {name}={p!r}")
        p = float(p)
        if not 0.0 <= p <= 1.0:  # nan도 여기서 걸려요
            raise ValueError(f"선택지 확률은 0~1 사이 숫자여야 해요 (40%는 0.4): {name}={p!r}")
        probs[name] = p
    total = sum(probs.values())
    if abs(total - 1.0) > _MC_SUM_TOLERANCE:
        raise ValueError(f"선택지 확률의 합이 1이 아니에요: {total}")
    return probs


def multiple_choice_baseline_score(prediction, outcome, question) -> float:
    """대회 방식 기준 점수 = 100 × ln(정답 선택지 확률 × 선택지 수) ÷ ln(선택지 수). 높을수록 좋아요.

    모든 선택지에 1/N씩이면 0점, 정답에 100%면 +100점. 선택지 2개면 예/아니오 기준 점수와 같아요.
    prediction: 봇 예측 객체(PredictedOptionList) 그대로, 또는 {선택지 이름: 확률} 사전.
    outcome: 저장 파일의 정답 글자(선택지 이름 그대로). question: 템플릿 문제 객체(MultipleChoiceQuestion).
    """
    options = list(question.options)
    if len(options) < 2:
        raise ValueError(f"선택지가 2개 이상이어야 채점할 수 있어요: {options}")
    if len(set(options)) != len(options):
        raise ValueError(f"문제에 같은 선택지가 두 번 있어요: {options}")
    if not isinstance(outcome, str) or outcome not in options:
        raise ValueError(f"객관식 정답은 선택지 이름 그대로여야 해요 (취소·애매는 채점 안 함): {outcome!r}")
    probs = _check_option_probabilities(prediction, options)
    p = probs[outcome]
    if p <= 0.0:
        raise ValueError(f"정답 선택지 확률이 0이라 점수를 낼 수 없어요: {outcome!r}")
    n = len(options)
    return 100.0 * math.log(p * n) / math.log(n)
