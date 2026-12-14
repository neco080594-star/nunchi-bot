"""예/아니오 확률을 2%~98%로 제한 (F037).

설계서 2장 5조 '근거만큼만 확신: 예/아니오 확률은 2%~98% 밖으로 내보내지 않아요'.
전에는 템플릿 그대로 1%~99%였어요. 실제 시험 실행 기록에서 43327은 실행 6번 모두 예측 5개가
'Probability: 0%~0.3%'를 말해 1%로 잘려 나갔어요(F037 뒤에는 2%).

- 자르기(limit): 예측 하나하나의 해석된 확률을 bot/config.py BINARY_PROBABILITY_MIN~MAX(지금 0.02~0.98)로
  잘라요(main.py _binary_prompt_to_forecast). 합치기는 템플릿 그대로 다섯 값의 중앙값이에요. 범위 안 값들의
  중앙값이라 최종 예측도 늘 범위 안이에요. 예측이 홀수 개(보통 5개)면 자르기가 순서를 안 바꿔서 '잘린 값의
  중앙값 = 중앙값을 자른 값'이에요. 하나가 실패해 짝수 개면 가운데 둘의 평균이라 조금 다를 수 있어요
  (예: 1%·98.5% → 2%·98% → 50%, 자르기 전 중앙값은 49.75%). 숫자가 아닌 값(nan·inf)은 범위 끝으로 바꾸지 않고
  그 예측만 실패시켜요(예전 max/min 식은 nan을 99%로 만들었어요).
- 기록(remember / raw_for): 잘리기 전 값(해석된 답)을 문제마다 적어 둬요(question_records, F032 기록과 같은 방식).
  댓글을 만들 때 예측의 추론 글과 잘린 값으로 그 기록을 찾아요(템플릿이 예측 객체를 복사해 넘겨도 글은 같아요).
- 댓글(with_note): 잘린 예측만 예측 줄 끝에 '(answer read as 0.3%, kept within the bot's 2%–98% range)'.
  추론 글은 'Probability: 0.3%'인데 줄은 '2.0%'라서, 까닭을 숨기지 않으려고요(운영 규칙 10조). 추론 글은 안 바꿔요.
  범위 안 예측과 다른 유형의 줄은 템플릿 글 그대로예요.
- 로그 한 줄(question_line), 예/아니오 문제마다:
    '🔒 예/아니오 범위 (F037): <문제 주소> · 예측 5개 · 잘림 4개 (아래 2·위 2) ·
     F1 0.3%→2.0% | F2 1.0%→2.0% | F3 50.0% | F4 99.5%→98.0% | F5 99.9%→98.0% · 최종 50.0% · 범위 2%~98%'
  Fk는 댓글의 'Forecaster k'와 같은 번호예요(조사가 둘 이상이면 'R2F1'). 기록을 못 찾은 예측은 '3.0% (기록 없음)'으로
  적고 끝에 '· 답 기록 없음 n개'를 붙여요. 시험 실행 기록 latest.md의 '예/아니오 범위 (F037)' 칸이 이 줄을 읽어요.

범위를 바꾸려면 bot/config.py 두 값만 고쳐요(설계서: 채점으로 조정 가능, 조정은 승인 후).
기록이나 줄을 만들다 문제가 생겨도 예측과 댓글은 멈추지 않아요(main.py가 감싸요).
"""
from __future__ import annotations

import math
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from typing import Iterator, Optional, Sequence

from bot import config

LINE_MARK = "🔒 예/아니오 범위 (F037):"
NO_RECORD = "기록 없음"


def _bounds() -> tuple[float, float]:
    low, high = float(config.BINARY_PROBABILITY_MIN), float(config.BINARY_PROBABILITY_MAX)
    if not (0.0 <= low < high <= 1.0):
        raise ValueError(f"예/아니오 범위 설정이 이상해요: {low}~{high} (bot/config.py BINARY_PROBABILITY_MIN/MAX)")
    return low, high


def limit(raw: float) -> float:
    """해석된 예/아니오 확률(0~1)을 설정 범위로 잘라요. 범위 안이면 그대로예요."""
    value = float(raw)
    if not math.isfinite(value):
        raise ValueError(f"예/아니오 확률이 숫자가 아니에요: {raw!r}")
    low, high = _bounds()
    return min(high, max(low, value))


def _number(fraction: float) -> str:
    return f"{fraction * 100:g}"


def range_words() -> str:
    """로그·기록용 범위 글. 예: '2%~98%'."""
    low, high = _bounds()
    return f"{_number(low)}%~{_number(high)}%"


def percent(p: float) -> str:
    """템플릿 예/아니오 글과 같은 모양(BinaryReport.make_readable_prediction): 0.003 → '0.3%'."""
    return f"{round(p * 100, 2)}%"


def note(raw: float) -> str:
    """잘린 예측 줄 끝에 붙는 공개 댓글 글(영어, 댓글이 영어라서)."""
    low, high = _bounds()
    return f"(answer read as {percent(raw)}, kept within the bot's {_number(low)}%–{_number(high)}% range)"


def was_cut(raw: Optional[float], limited: object) -> bool:
    return raw is not None and isinstance(limited, float) and raw != limited


def with_note(text: str, raw: Optional[float], limited: object) -> str:
    """댓글 예측 줄의 글. 잘린 예측만 덧말을 붙이고, 아니면 글 그대로예요."""
    return f"{text} {note(raw)}" if was_cut(raw, limited) else text


# ---- 문제별 기록 ---------------------------------------------------------------------------------


@dataclass(frozen=True)
class Said:
    """예측 하나: 문제 주소, 추론 글, 해석된 확률(잘리기 전), 낸 확률(잘린 뒤)."""

    url: str
    reasoning: str
    raw: float
    limited: float


# 문제 하나의 기록. 문제를 시작할 때 새 목록을 켜고, 그 문제의 예측 작업들이 같은 목록에 적어요
# (asyncio 작업은 만들 때 이 값을 물려받아서 목록 하나를 함께 가리켜요).
_RECORDS: ContextVar[Optional[list[Said]]] = ContextVar("nunchi_binary_limits", default=None)


@contextmanager
def question_records() -> Iterator[None]:
    """이 안에서 만든 예/아니오 예측의 '잘리기 전 값'을 모아요. 문제 하나를 할 때 켜요."""
    token = _RECORDS.set([])
    try:
        yield
    finally:
        _RECORDS.reset(token)


def remember(url: str, reasoning: str, raw: float, limited: float) -> None:
    """예측 하나를 적어요. 문제 밖이면 아무 일도 안 해요."""
    found = _RECORDS.get()
    if found is not None:
        found.append(Said(url=str(url), reasoning=str(reasoning), raw=float(raw), limited=float(limited)))


def raw_for(url: str, prediction: object) -> Optional[float]:
    """예측 객체(ReasonedPrediction)의 잘리기 전 값. 같은 문제·같은 추론 글·같은 낸 값의 기록을 찾아요. 없으면 None."""
    found = _RECORDS.get()
    value = getattr(prediction, "prediction_value", None)
    reasoning = getattr(prediction, "reasoning", None)
    if not found or not isinstance(value, float) or reasoning is None:
        return None
    for said in found:
        if said.url == str(url) and said.reasoning == reasoning and said.limited == value:
            return said.raw
    return None


# ---- 로그 한 줄 -----------------------------------------------------------------------------------


def question_line(url: str, predictions: Sequence[object], final: object, labels: Optional[Sequence[str]] = None) -> str:
    """예/아니오 문제 하나의 로그 줄(위 모양). predictions는 댓글 차례대로의 예측 객체예요."""
    labels = list(labels) if labels is not None else [f"F{k}" for k in range(1, len(predictions) + 1)]
    answers: list[str] = []
    below = above = missing = 0
    for label, prediction in zip(labels, predictions):
        value = getattr(prediction, "prediction_value", None)
        shown = percent(value) if isinstance(value, float) else str(value)
        raw = raw_for(url, prediction)
        if raw is None:
            missing += 1
            answers.append(f"{label} {shown} ({NO_RECORD})")
        elif was_cut(raw, value):
            below += raw < value
            above += raw > value
            answers.append(f"{label} {percent(raw)}→{shown}")
        else:
            answers.append(f"{label} {shown}")
    final_shown = percent(final) if isinstance(final, float) else str(final)
    line = (
        f"{LINE_MARK} {url} · 예측 {len(answers)}개 · 잘림 {below + above}개 (아래 {below}·위 {above}) · "
        f"{' | '.join(answers)} · 최종 {final_shown} · 범위 {range_words()}"
    )
    if missing:
        line += f" · 답 {NO_RECORD} {missing}개"
    return line


def collections_line(url: str, collections: Sequence[object], final: object) -> str:
    """조사 묶음들(템플릿 ResearchWithPredictions)로 로그 한 줄. 예측 번호는 댓글과 같아요(조사가 둘 이상이면 'R2F1')."""
    multi = len(collections) > 1
    labels: list[str] = []
    predictions: list[object] = []
    for number, collection in enumerate(collections, start=1):
        for k, prediction in enumerate(getattr(collection, "predictions", []), start=1):
            labels.append(f"R{number}F{k}" if multi else f"F{k}")
            predictions.append(prediction)
    return question_line(url, predictions, final, labels)
