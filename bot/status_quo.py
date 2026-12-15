"""예/아니오 예측을 현상 유지 쪽으로 살짝 당기는 옵션 (F038). 기본은 꺼짐이에요.

설계서 2장 4조 '현상 유지에 무게(세상은 대개 천천히 바뀌어요)'와 4장 보정 줄 '현상 유지 쪽으로 살짝 당기기,
채점으로 효과 확인 후에만 켬'. 켜는 스위치는 bot/config.py STATUS_QUO_NUDGE예요(효과 채점은 F039).

- 방향(stated_status_quo): 예측 부탁 글은 답 앞에 '(b) The status quo outcome if nothing changed.'를 쓰게 해요.
  그 (b) 칸(다음 '(c)' 앞까지)에서 결과 낱말 Yes/No를 읽어요. 결과 낱말은 대문자로 시작하고 바로 뒤에 문장 부호나
  줄 끝이 오는 것만이에요('Status quo: No.', 'resolves Yes.', '"No"', 'No —'). 'No change', 'No founding member'처럼
  뒤에 낱말이 오는 No는 꾸밈말이라 결과로 안 읽어요. 대신 반대쪽 낱말은 어떤 모양으로든(뒤에 낱말이 와도) 칸 안에
  하나라도 있으면 '못 읽음'이에요('Status quo: No under the new rule … it is Yes.'를 Yes로 잘못 읽지 않으려고요.
  그래서 'Yes. No new law is needed.'처럼 꾸밈말 No가 있으면 Yes도 못 읽음이 돼요. 틀린 쪽으로 당기는 것보다 안 당기는
  게 안전해서예요). 결과 낱말이 없거나, (b) 칸이 없거나 현상 유지('status quo', 'nothing chang…')를 말하지 않아도
  '못 읽음'이라 당기지 않아요. 실제 AI 예측 글 90개(4문제)에서 86개를 No로 읽었고 Yes로 잘못 읽은 글은 0개,
  4개는 못 읽음이에요(tests/fixtures/f038). 90개의 (b) 칸에는 Yes라는 낱말이 한 번도 없었어요.
- 세기(nudge): 현상 유지 반대쪽 결과의 승산(확률 ÷ (1 - 확률))에 STATUS_QUO_NUDGE_ODDS_FACTOR(0.8)를 곱해요.
  아니오 쪽: p' = f·p / (f·p + 1 - p), 예 쪽: p' = p / (p + f·(1 - p)). 0.8이면 50% → 44.4%, 30% → 25.5%.
  승산에 곱해서 50% 근처는 조금 더, 끝(2%·98% 근처)은 조금만 움직여요. 순서를 안 바꿔서 중앙값과 차례가 상관없어요.
- 차례(main.py _binary_prompt_to_forecast): 답 해석 → 당기기(apply) → F037 범위 자르기 → 합치기(중앙값).
  조건부 문제의 예/아니오 부분은 댓글에 까닭을 적는 자리가 없어서 당기지 않아요(대회에도 안 나와요).
- 기록(apply / find): 당기기 전 값·당긴 값·방향을 문제마다 적어 둬요(F037 기록과 같은 방식).
- 댓글(with_note): 당긴 예측만 예측 줄 끝에 '(answer read as 30.0%, nudged toward its stated status quo (No))'.
  자르기까지 했으면 '(answer read as 1.0%, nudged toward its stated status quo (No) to 0.8%, then kept within the
  bot's 2%–98% range)'. 추론 글은 안 바꿔요(운영 규칙 10조). 당기지 않은 줄은 F037 덧말(있으면)이나 템플릿 글 그대로예요.
- 로그 한 줄(켜져 있을 때만, 예/아니오 문제마다):
    '🧲 현상 유지 당기기 (F038): <문제 주소> · 예측 5개 · 당김 3개 (아니오 쪽 3·예 쪽 0) · 못 읽음 2개 ·
     F1 30.0%→25.53% (아니오) | F2 30.0% (못 읽음) | … · 최종 25.53% · 세기 반대쪽 승산 ×0.8'
  F037 줄('🔒 예/아니오 범위')은 자르기 전 값, 곧 당긴 뒤 값을 적어요.

꺼져 있으면(기본) apply가 받은 값을 그대로 돌려주고 아무것도 안 적어요. 예측·댓글·로그가 F038 전과 같아요.
"""
from __future__ import annotations

import math
import re
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from typing import Iterator, Optional, Sequence

from bot import binary_limits, config

LINE_MARK = "🧲 현상 유지 당기기 (F038):"
UNREAD = "못 읽음"
NO_RECORD = "기록 없음"
_WORDS = {"no": "아니오", "yes": "예"}

# (b) 칸: '(b)'부터 다음 '(c)' 앞까지(없으면 글 끝까지).
_SECTION = re.compile(r"\(b\)(.*?)(?=\(c\)|\Z)", re.S)
_ABOUT_STATUS_QUO = re.compile(r"status quo|nothing chang", re.I)
# 결과 낱말: 앞에 영어 글자가 없고, 뒤에 (굵게 별표를 건너) 문장 부호·괄호·따옴표·줄표가 오거나 줄이 끝나는 Yes/No.
_OUTCOME = re.compile(
    r"(?<![A-Za-z])(Yes|No|YES|NO)(?=\**(?:\s*[.,;:!?)\]\"'’”(—–]|\s+-\s|\s*$))",
    re.M,
)
# 반대쪽 낱말(뒤에 무엇이 오든). 하나라도 있으면 못 읽음이에요.
_ANY = {
    "no": re.compile(r"(?<![A-Za-z])(?:Yes|YES)(?![A-Za-z])"),
    "yes": re.compile(r"(?<![A-Za-z])(?:No|NO)(?![A-Za-z])"),
}


def enabled() -> bool:
    return bool(config.STATUS_QUO_NUDGE)


def odds_factor() -> float:
    factor = float(config.STATUS_QUO_NUDGE_ODDS_FACTOR)
    if not (math.isfinite(factor) and 0.0 < factor <= 1.0):
        raise ValueError(
            f"현상 유지 당기기 세기가 이상해요: {factor} (bot/config.py STATUS_QUO_NUDGE_ODDS_FACTOR, 0보다 크고 1 이하)"
        )
    return factor


def stated_status_quo(reasoning: str) -> Optional[str]:
    """예측 글 (b) 칸에 적은 현상 유지 결과. 'yes' / 'no', 못 읽으면 None."""
    for section in _SECTION.finditer(str(reasoning)):
        text = section.group(1)
        if not _ABOUT_STATUS_QUO.search(text):
            continue
        found = {word.lower() for word in _OUTCOME.findall(text)}
        if len(found) != 1:
            return None
        word = found.pop()
        return None if _ANY[word].search(text) else word
    return None


def nudge(p: float, direction: Optional[str]) -> float:
    """확률 p를 direction('yes'/'no') 쪽으로 옮겨요. direction이 None이면 그대로예요."""
    if direction is None:
        return p
    factor = odds_factor()
    if direction == "no":
        return factor * p / (factor * p + (1.0 - p))
    if direction == "yes":
        return p / (p + factor * (1.0 - p))
    raise ValueError(f"현상 유지 방향은 'yes'나 'no'예요: {direction!r}")


# ---- 문제별 기록 ---------------------------------------------------------------------------------


@dataclass(frozen=True)
class Moved:
    """예측 하나: 문제 주소, 추론 글, 답 해석 값(당기기 전), 당긴 값, 읽은 방향(None = 못 읽음)."""

    url: str
    reasoning: str
    raw: float
    nudged: float
    direction: Optional[str]

    @property
    def changed(self) -> bool:
        return self.direction is not None and self.nudged != self.raw


_RECORDS: ContextVar[Optional[list[Moved]]] = ContextVar("nunchi_status_quo", default=None)


@contextmanager
def question_records() -> Iterator[None]:
    """이 안에서 당긴 예/아니오 예측을 모아요. 문제 하나를 할 때 켜요."""
    token = _RECORDS.set([])
    try:
        yield
    finally:
        _RECORDS.reset(token)


def apply(url: str, reasoning: str, raw: float, conditional: bool = False) -> float:
    """답 해석 값 raw를 (켜져 있으면) 현상 유지 쪽으로 옮기고 적어 둬요. 꺼져 있거나 조건부 부분이면 그대로예요."""
    if not enabled() or conditional:
        return raw
    value = float(raw)
    if not math.isfinite(value):
        return raw  # F037 자르기가 그 예측만 실패시켜요
    direction = stated_status_quo(reasoning)
    moved = nudge(value, direction)
    found = _RECORDS.get()
    if found is not None:
        found.append(Moved(url=str(url), reasoning=str(reasoning), raw=value, nudged=moved, direction=direction))
    return moved


def find(url: str, reasoning: str, nudged: object) -> Optional[Moved]:
    """같은 문제·같은 추론 글·같은 당긴 값의 기록. 없으면 None."""
    found = _RECORDS.get()
    if not found or not isinstance(nudged, float):
        return None
    for moved in found:
        if moved.url == str(url) and moved.reasoning == reasoning and moved.nudged == nudged:
            return moved
    return None


def _find_for(url: str, prediction: object) -> Optional[Moved]:
    """예측 객체(ReasonedPrediction, 값은 잘린 뒤)의 기록: 같은 문제·같은 추론 글이고, 당긴 값을 자르면 그 값인 것."""
    found = _RECORDS.get()
    value = getattr(prediction, "prediction_value", None)
    reasoning = getattr(prediction, "reasoning", None)
    if not found or not isinstance(value, float) or reasoning is None:
        return None
    for moved in found:
        if (
            moved.url == str(url)
            and moved.reasoning == reasoning
            and math.isfinite(moved.nudged)
            and binary_limits.limit(moved.nudged) == value
        ):
            return moved
    return None


# ---- 댓글 덧말 -----------------------------------------------------------------------------------


def note(moved: Moved, limited: object) -> str:
    """당긴 예측 줄 끝의 공개 댓글 글(영어). 자르기까지 했으면 두 까닭을 차례대로 적어요."""
    side = "Yes" if moved.direction == "yes" else "No"
    text = f"(answer read as {binary_limits.percent(moved.raw)}, nudged toward its stated status quo ({side})"
    if binary_limits.was_cut(moved.nudged, limited):
        low, high = binary_limits.range_words().split("~")
        text += f" to {binary_limits.percent(moved.nudged)}, then kept within the bot's {low}–{high} range"
    return text + ")"


def with_note(text: str, url: str, prediction: object) -> str:
    """댓글 예측 줄. 당긴 예측은 F038 덧말, 아니면 F037 덧말(잘렸으면)이나 글 그대로예요."""
    limited = getattr(prediction, "prediction_value", None)
    moved = _find_for(url, prediction)
    if moved is not None and moved.changed:
        return f"{text} {note(moved, limited)}"
    return binary_limits.with_note(text, binary_limits.raw_for(url, prediction), limited)


# ---- 로그 한 줄 -----------------------------------------------------------------------------------


def _factor_words() -> str:
    return f"세기 반대쪽 승산 ×{odds_factor():g}"


def question_line(url: str, predictions: Sequence[object], final: object, labels: Optional[Sequence[str]] = None) -> str:
    """예/아니오 문제 하나의 로그 줄(위 모양). predictions는 댓글 차례대로의 예측 객체예요."""
    labels = list(labels) if labels is not None else [f"F{k}" for k in range(1, len(predictions) + 1)]
    answers: list[str] = []
    to_no = to_yes = unread = missing = 0
    for label, prediction in zip(labels, predictions):
        moved = _find_for(url, prediction)
        if moved is None:
            missing += 1
            value = getattr(prediction, "prediction_value", None)
            shown = binary_limits.percent(value) if isinstance(value, float) else str(value)
            answers.append(f"{label} {shown} ({NO_RECORD})")
        elif moved.direction is None:
            unread += 1
            answers.append(f"{label} {binary_limits.percent(moved.raw)} ({UNREAD})")
        else:
            to_no += moved.direction == "no"
            to_yes += moved.direction == "yes"
            answers.append(
                f"{label} {binary_limits.percent(moved.raw)}→{binary_limits.percent(moved.nudged)} ({_WORDS[moved.direction]})"
            )
    final_shown = binary_limits.percent(final) if isinstance(final, float) else str(final)
    line = (
        f"{LINE_MARK} {url} · 예측 {len(answers)}개 · 당김 {to_no + to_yes}개 (아니오 쪽 {to_no}·예 쪽 {to_yes}) · "
        f"{UNREAD} {unread}개 · {' | '.join(answers)} · 최종 {final_shown} · {_factor_words()}"
    )
    if missing:
        line += f" · 답 {NO_RECORD} {missing}개"
    return line


def collections_line(url: str, collections: Sequence[object], final: object) -> str:
    """조사 묶음들로 로그 한 줄. 예측 번호는 댓글과 같아요(조사가 둘 이상이면 'R2F1')."""
    multi = len(collections) > 1
    labels: list[str] = []
    predictions: list[object] = []
    for number, collection in enumerate(collections, start=1):
        for k, prediction in enumerate(getattr(collection, "predictions", []), start=1):
            labels.append(f"R{number}F{k}" if multi else f"F{k}")
            predictions.append(prediction)
    return question_line(url, predictions, final, labels)
