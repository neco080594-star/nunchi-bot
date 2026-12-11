"""문제 읽기 (F021).

설계서 4장 '문제 읽기': 제목, 배경, 해결 기준, 세부 조건, 마감·해결 날짜, 문제 유형을 하나의 문맥으로
정리해서 빠진 항목 없이 프롬프트에 넣어요. 설계 원칙 3: 제목만 보지 말고 끝까지 읽기.

템플릿은 부탁 글마다 칸을 따로 끼워 넣어서 세 가지가 빠져 있었어요.
- 날짜(열린 날, 마감, 해결 예정)는 어느 부탁 글에도 없었어요.
- 조사 부탁 글에는 배경이 없었어요.
- 칸이 비어 있으면(None) 부탁 글에 'None'이라는 글자가 그대로 들어갔어요.

이 덩어리를 조사 부탁 글과 예측 부탁 글(예/아니오, 객관식, 숫자·단계형, 날짜)이 모두 그대로 써요(main.py).

넣지 않는 것: 정답(resolution_string), 실제 해결·마감 시각, 다른 사람들 예측.
과거 문제 채점 때 정답이 새지 않게요(운영 규칙 9조). 날짜는 '예정' 시각만 넣어요.
한계: 과거 문제는 Metaculus가 일찍 끝난 문제의 마감 예정 시각을 고쳐 두었을 수 있어요. 채점의 기준 날짜도
같은 시각을 써서(backtest/run.py) 봇이 보는 '오늘'과는 어긋나지 않아요.

글은 영어예요(부탁 글 전체가 영어). 들여쓰기 없는 줄만 써요(clean_indents가 줄 앞 공백을 지워서).
"""
from __future__ import annotations

import math
from datetime import datetime, timedelta, timezone
from typing import Any

from bot.leak_guard import prompt_now

NONE_GIVEN = "(none given)"
NOT_GIVEN = "(not given)"

# 문제 유형(question_type) → 부탁 글에 적는 이름
TYPE_LABELS = {
    "binary": "binary (yes/no)",
    "numeric": "numeric (a number on a continuous range)",
    "discrete": "discrete (a number from a fixed set of steps)",
    "multiple_choice": "multiple choice (a probability for each option)",
    "date": "date (when something will happen)",
}


def _text(value: Any) -> str:
    """칸 글자. 비었으면(None, 빈 글자, 공백만) '(none given)'."""
    if value is None:
        return NONE_GIVEN
    text = str(value).strip()
    return text if text else NONE_GIVEN


def _when(value: Any) -> str:
    """시각을 세계 표준시 'YYYY-MM-DD HH:MM UTC'로. 없으면 '(not given)'."""
    if not isinstance(value, datetime):
        return NOT_GIVEN
    if value.tzinfo is None or value.utcoffset() is None:
        moment = value.replace(tzinfo=timezone.utc)  # forecasting-tools는 시간대 없는 값을 UTC로 써요
    else:
        moment = value.astimezone(timezone.utc)
    return moment.strftime("%Y-%m-%d %H:%M UTC")


def _type_label(question) -> str:
    kind = getattr(question, "question_type", None)
    if not kind:
        return "unknown"
    return TYPE_LABELS.get(str(kind), str(kind))


def question_context(question) -> str:
    """문제 하나를 읽는 순서대로 한 덩어리 글로: 제목 → 유형 → 배경 → 해결 기준 → 세부 조건 → 날짜."""
    lines = [
        f"Question: {_text(question.question_text)}",
        f"Question type: {_type_label(question)}",
        "",
        "Background:",
        _text(getattr(question, "background_info", None)),
        "",
        "Resolution criteria (the outcome will be decided by these):",
        _text(getattr(question, "resolution_criteria", None)),
        "",
        "Fine print:",
        _text(getattr(question, "fine_print", None)),
        "",
        "Key dates:",
        f"- Question opened: {_when(getattr(question, 'open_time', None))}",
        f"- Forecasting closes: {_when(getattr(question, 'close_time', None))}",
        f"- Scheduled resolution: {_when(getattr(question, 'scheduled_resolution_time', None))}",
    ]
    return "\n".join(lines)


# ---- 오늘 날짜와 남은 기간 (F022) ------------------------------------------------------------------

_DAYS_PER_MONTH = 365.25 / 12
_DAYS_PER_YEAR = 365.25


def _as_utc(value: datetime) -> datetime:
    if value.tzinfo is None or value.utcoffset() is None:
        return value.replace(tzinfo=timezone.utc)  # _when과 같이 시간대 없는 값은 UTC
    return value.astimezone(timezone.utc)


def _span(delta: timedelta) -> str:
    """0 이상인 기간을 글자로. 48시간 미만은 소수 한 자리 일과 시간(1시간 미만은 분), 그 위는 버린 일수."""
    days = delta.total_seconds() / 86400
    if delta < timedelta(hours=1):
        return f"{days:.1f} days ({round(delta.total_seconds() / 60)} minutes)"
    if delta < timedelta(hours=48):
        return f"{days:.1f} days ({round(delta.total_seconds() / 3600)} hours)"
    whole = math.floor(days)
    if days < 60:
        return f"{whole} days"
    if days < 730:
        return f"{whole} days (about {days / _DAYS_PER_MONTH:.1f} months)"
    return f"{whole} days (about {days / _DAYS_PER_YEAR:.1f} years)"


def _left(now: datetime, target: Any) -> str:
    if not isinstance(target, datetime):
        return NOT_GIVEN
    delta = _as_utc(target) - now
    if delta < timedelta(0):
        return f"already passed {_span(-delta)} ago"
    return _span(delta)


def time_left_context(question, now: datetime | None = None) -> str:
    """오늘 날짜와 마감·해결 예정까지 남은 기간 (F022).

    '지금'은 leak_guard.prompt_now: 채점이면 기준 날짜 바로 앞 순간, 실전이면 진짜 지금(UTC).
    그래서 '오늘'은 예측 부탁 글의 'Today is ...'(prompt_today)와 늘 같은 날짜예요.
    새 정보는 없어요. 위 덩어리의 예정 날짜와 오늘로 뺄셈만 해요(정답·실제 해결 시각은 안 씀, 9조).
    한계: 과거 문제에서 일찍 끝난 문제는 예정 시각이 실제 시각으로 고쳐져 있을 수 있는데(위 맨 위 설명),
    그러면 '해결까지 0분'처럼 그 사실이 눈에 더 잘 띄어요. 날짜 줄(F021)에 이미 있는 정보예요.
    now는 시험에서 시각을 고정할 때만 넘겨요.
    """
    if now is None:
        now = prompt_now(question)
    now = _as_utc(now)
    lines = [
        f"Time left, counted from today ({now.strftime('%Y-%m-%d')} UTC):",
        f"- Until forecasting closes: {_left(now, getattr(question, 'close_time', None))}",
        f"- Until scheduled resolution: {_left(now, getattr(question, 'scheduled_resolution_time', None))}",
    ]
    return "\n".join(lines)


# ---- '이미 해결됐다고 가정하지 말 것' (F023) ----------------------------------------------------------

# 조사·예측 부탁 글에 똑같이 들어가는 두 문장.
NOT_RESOLVED_CORE = (
    "This question is still open and has not resolved yet. "
    "Do not assume it has already resolved, even if you think you remember the outcome "
    "or a date in it seems to have passed."
)
_NOT_RESOLVED_TAIL = {
    # 조사 담당은 예측을 안 해요. 지금 상태를 알리고, 모르면 모른다고 쓰게 해요.
    "research": "Report its current status as of today, and say plainly when you cannot confirm it.",
    # 답 해석(parser)은 '이미 정해진 것으로 보는 글'에서 답을 꺼내지 않아요(main.py
    # _create_resolved_question_parsing_message). 거의 확실하면 확률로 보이게 해서 문제가 실패하지 않게요.
    "forecast": (
        "If the evidence says the outcome is already almost certain, show that in your forecast "
        "instead of treating the question as decided."
    ),
}


def not_resolved_notice(purpose: str) -> str:
    """'문제가 아직 안 끝났으니 끝났다고 가정하지 말 것' 한 줄 (F023).

    purpose: 'research'(조사 부탁 글) 또는 'forecast'(예측 부탁 글 네 가지). 다른 값이면 멈춰요.
    템플릿은 예/아니오 예측 부탁 글에만 '해결 기준은 아직 충족되지 않았다'가 있었어요(그 줄은 그대로 둬요).
    숫자가 없는 고정된 글이라 날짜·정답 같은 새 정보는 안 들어가요(9조). 채점에서는 봇이 보는 '오늘'
    (기준 날짜 바로 앞)에서 문제가 아직 안 끝났으니 사실 그대로이고, AI가 결과를 기억해 '이미 끝났다'고
    쓰는 미래 엿보기를 줄여요.
    """
    if purpose not in _NOT_RESOLVED_TAIL:
        raise ValueError(f"모르는 부탁 글 종류예요: {purpose!r} (research 또는 forecast)")
    return f"{NOT_RESOLVED_CORE} {_NOT_RESOLVED_TAIL[purpose]}"

