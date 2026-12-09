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

from datetime import datetime, timezone
from typing import Any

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
