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
"""
import math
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
