"""사람이 읽는 최종 예측 글: 경계 밖 확률이 큰 숫자형·단계형·날짜형 (F099).

왜 만들었나:
- 공개 해설 댓글의 'Final Prediction'(main.py)과 시험 실행 기록 latest.md '문제별 요약' 표의 '최종 예측' 칸
  (bot/question_lines.py, 건식 실행·그림자 예측 요약은 bot/dryrun.py)은 템플릿 글 함수(make_readable_prediction,
  get_percentiles_at_target_heights)로 10·20·40·60·80·90% 지점을 적어요. 템플릿은 그 높이가 분포에 없으면
  (경계 밖 확률이 10%를 넘으면) 경계 값으로 잘라서 '90% chance of value below <경계>'처럼 제출과 다른 확률을 적었어요.
- 43324 날짜형(9e88fda, 12-14 07:23 KST 시험 실행)은 제출이 '2027-05-28 뒤 94.00%'인데 댓글은 '10.00%~90.00% chance
  of value below 2027-05-28' 여섯 줄, 표는 '10%=2027-05-28 … 90%=2027-05-28'이라 '그 날짜 전 90%'로 거꾸로 읽혔어요.
  45517 단계형(abad447)은 제출 아래 경계 밖 16.00%인데 글은 '10% chance of value below 0.095'였어요.
- 제출 분포는 맞고 글만 틀렸어요. 운영 규칙 10조(해설에는 봇이 실제로 한 추론만)와 감독이 표를 읽고 판정한다는 점 때문에
  고쳐요.

하는 일:
- 10·20·40·60·80·90% 지점 중 분포에 닿는 것(가장 낮은 점 ~ 가장 높은 점 높이 안)만 템플릿과 같은 값으로 적어요.
- 분포에 안 닿는 지점이 있으면 그 지점은 빼고, 그쪽 끝 확률을 한 줄로 적어요.
  - 댓글: '- 30.00% chance of value above 100.0 (outside the upper bound)',
          '- 25.00% chance of value below 0.0 (outside the lower bound)'
  - 표:   '100 초과 30.00% (위 경계 밖)', '0 미만 25.00% (아래 경계 밖)', 날짜형 '2027-05-28 뒤 94.00% (위 경계 밖)'
- 지점이 모두 분포에 닿는 보통 예측(경계 밖이 10%보다 작음)은 템플릿 글과 한 글자도 같아요.
- 선언 지점이 10개 이하인 분포는 템플릿이 그 지점들을 그대로 적어요(모두 분포 위의 점이라 맞는 말이에요). 그대로 둬요.
- 예측 하나(댓글 '*Forecaster k*' 줄)는 봇이 말한 1~99% 지점을 들고 있어 늘 닿으니 템플릿 글 그대로예요
  (경계 밖 지점도 봇이 말한 그대로, 예: '80.00% chance of value below 110.0').

봇 예측 값은 하나도 안 바꿔요. 제출 분포를 사람이 읽는 글로 옮기는 방식만 바꿔요(10조).
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Callable, Optional

# 템플릿 get_percentiles_at_target_heights 기본 높이와 같아요.
TARGET_HEIGHTS: tuple[float, ...] = (0.1, 0.2, 0.4, 0.6, 0.8, 0.9)
# 글은 확률을 소수 둘째 자리 퍼센트(0.01%p)까지 적어요. 높이 차이가 그 반(0.005%p)보다 작으면 같은 글이라
# '닿음'으로 봐요(예: 위 밖이 딱 10%인 분포의 '90.00% chance of value below <경계>'는 맞는 말이에요).
REACH_TOLERANCE = 5e-5
# 끝 점이 경계 위에 있는지 볼 때 소수 오차.
_BOUND_EPSILON = 1e-9
# 템플릿 make_readable_prediction: 선언 지점이 이보다 많을 때만 목표 높이로 다시 찾아요.
_TEMPLATE_DIRECT_MAX = 10


@dataclass(frozen=True)
class Edge:
    """분포 끝 바깥 확률. below면 value보다 작을 확률, above면 value보다 클 확률."""

    probability: float
    value: float
    is_bound: bool  # value가 문제 경계(제출 분포의 첫·끝 칸)인지


@dataclass(frozen=True)
class Split:
    inside: tuple  # 분포에 닿는 지점들(Percentile, 템플릿과 같은 값)
    below: Optional[Edge]  # 아래쪽으로 안 닿는 지점이 있을 때만
    above: Optional[Edge]  # 위쪽으로 안 닿는 지점이 있을 때만

    @property
    def clipped(self) -> bool:
        return self.below is not None or self.above is not None


def split_targets(prediction, targets: tuple[float, ...] = TARGET_HEIGHTS) -> Split:
    """목표 높이를 분포에 닿는 것과 안 닿는 것으로 나눠요. 템플릿처럼 선언 지점(declared_percentiles)을 이은 선으로 봐요.

    합친 최종 예측(bot/numeric_tails.py faithful_aggregate)의 선언 지점 첫·끝은 제출 칸의 첫·끝(아래 경계 앞 확률,
    위 경계까지 확률)이라, 끝 확률 = 실제 제출의 경계 밖 확률이에요."""
    points = list(prediction.declared_percentiles)
    low, high = points[0], points[-1]
    found = prediction.get_percentiles_at_target_heights(list(targets))
    inside = tuple(
        p for p in found if low.percentile - REACH_TOLERANCE <= p.percentile <= high.percentile + REACH_TOLERANCE
    )
    below = above = None
    if any(t < low.percentile - REACH_TOLERANCE for t in targets):
        below = Edge(low.percentile, low.value, low.value <= prediction.lower_bound + _BOUND_EPSILON)
    if any(t > high.percentile + REACH_TOLERANCE for t in targets):
        above = Edge(1 - high.percentile, high.value, high.value >= prediction.upper_bound - _BOUND_EPSILON)
    return Split(inside, below, above)


# ---- 댓글 글 (영어, 템플릿 모양) --------------------------------------------------------------------


def _template_value(prediction) -> Callable[[float], str]:
    """템플릿 make_readable_prediction과 같은 값 글자."""
    if prediction.is_date:
        return lambda value: datetime.fromtimestamp(value, tz=timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")
    return lambda value: str(round(value, 6))


def readable_numeric(prediction) -> str:
    """숫자형·단계형·날짜형 분포 글. 안 닿는 지점이 없으면 템플릿 글 그대로."""
    from forecasting_tools import NumericReport

    template = NumericReport.make_readable_prediction(prediction)
    if len(prediction.declared_percentiles) <= _TEMPLATE_DIRECT_MAX:
        return template
    split = split_targets(prediction)
    if not split.clipped:
        return template
    show = _template_value(prediction)
    lines = ["Probability distribution:"]
    if split.below is not None:
        note = " (outside the lower bound)" if split.below.is_bound else ""
        lines.append(f"- {split.below.probability:.2%} chance of value below {show(split.below.value)}{note}")
    lines += [f"- {p.percentile:.2%} chance of value below {show(p.value)}" for p in split.inside]
    if split.above is not None:
        note = " (outside the upper bound)" if split.above.is_bound else ""
        lines.append(f"- {split.above.probability:.2%} chance of value above {show(split.above.value)}{note}")
    return "\n".join(lines) + "\n"


def readable(report_type, prediction) -> str:
    """댓글에 넣는 예측 글(main.py). 숫자형·단계형·날짜형 분포는 readable_numeric, 나머지는 템플릿 그대로."""
    from forecasting_tools import NumericDistribution

    if isinstance(prediction, NumericDistribution):
        return readable_numeric(prediction)
    return report_type.make_readable_prediction(prediction)


# ---- 표 칸 글 (한국어, latest.md·건식 실행·그림자 예측 요약) ----------------------------------------


def date_text(value: float) -> str:
    """날짜형 값(초)을 날짜 글자로. bot/question_lines.py가 쓰던 것과 같아요."""
    return datetime.fromtimestamp(value, timezone.utc).date().isoformat()


def short_points(prediction, show: Callable[[float], str]) -> str:
    """'10%=값, 20%=값, …' 한 줄. 안 닿는 지점은 빼고 '100 초과 30.00% (위 경계 밖)'처럼 끝 확률을 적어요.
    날짜형은 '앞'·'뒤', 숫자형·단계형은 '미만'·'초과'. 안 닿는 지점이 없으면 고치기 전 글과 같아요."""
    split = split_targets(prediction)
    before, after = ("앞", "뒤") if prediction.is_date else ("미만", "초과")
    parts = []
    if split.below is not None:
        note = " (아래 경계 밖)" if split.below.is_bound else ""
        parts.append(f"{show(split.below.value)} {before} {split.below.probability * 100:.2f}%{note}")
    parts += [f"{p.percentile * 100:.0f}%={show(p.value)}" for p in split.inside]
    if split.above is not None:
        note = " (위 경계 밖)" if split.above.is_bound else ""
        parts.append(f"{show(split.above.value)} {after} {split.above.probability * 100:.2f}%{note}")
    return ", ".join(parts)
