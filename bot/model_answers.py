"""보고서에 모델별 답을 기록 (F032).

예측 모델이 여럿이면(F031, bot/config.py CLAUDE_FORECAST_MODELS) 예측 5번을 모델들이 돌아가며 맡아요. 그런데
보고서(템플릿 ForecastReport의 해설 = 공개 댓글)에는 '*Forecaster k*: 답'만 있어서 어느 모델이 그 답을 냈는지
알 수 없었어요. 그러면 모델을 섞은 효과(F035)를 볼 수 없어요.

그래서
- 예측 하나를 만들 때마다(main.py _make_prediction) 그 예측 객체와 맡은 모델 이름을 문제별 기록에 적어요
  (실패한 예측은 모델 이름과 오류 종류만). 기록은 문제마다 새로 시작해요(question_records, F031 차례 세기와 같은 방식).
- 보고서를 만들 때(main.py _create_unified_explanation) 예측 객체마다 기록을 찾아(who_made) 댓글의 예측 줄과
  추론 제목에 모델 이름을 붙여요(bot/comment.py). 끝난 차례나 목록 차례로 짐작하지 않아요. 같은 객체를 먼저 찾고,
  템플릿이 복사해 넘긴 경우를 대비해 내용이 같은 기록을 한 번씩만 써요. 못 찾으면 'not recorded'라고 적어요.
- 문제마다 로그 한 줄을 남겨요(answers_line). 시험 실행 기록 latest.md의 '모델별 답 (F032)' 칸이 이 줄을 읽어요
  (bot/run_report.py. Metaculus 댓글은 토큰 없이 못 읽어서 감독과 다음 세션은 이 칸으로 봐요).
    '🤖 모델별 답 (F032): <문제 주소> · 예측 5개 · 모델 2개 · [모델A 3개] F1 10.0% | F3 30.0% | F5 50.0% ·
     [모델B 2개] F2 40.0% | F4 90.0% · 실패 1번: [모델C] RuntimeError 1번'
  Fk는 댓글의 'Forecaster k'와 같은 번호예요(조사가 둘 이상이면 'R2F1'처럼 앞에 조사 번호).

답 글은 봇이 낸 값을 읽기 쉽게 옮긴 것뿐이에요(10조): 예/아니오 '3.0%', 객관식 '선택지 40.0%, …',
숫자·단계형 '10%=값 50%=값 90%=값'(그 예측이 말한 점 사이 직선), 날짜형은 날짜.
기록이나 로그 줄을 만들다 문제가 생겨도 예측과 보고서는 멈추지 않아요(main.py가 감싸요).
"""
from __future__ import annotations

import logging
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Iterator, Optional, Sequence

import numpy as np

logger = logging.getLogger(__name__)

LINE_MARK = "🤖 모델별 답 (F032):"
NOT_RECORDED = "not recorded"
MODEL_LABEL_MAX = 80
_COMPACT_HEIGHTS = (0.1, 0.5, 0.9)


@dataclass(frozen=True)
class Made:
    """예측 하나를 누가 만들었는지. 실패한 예측은 prediction 없이 error(오류 종류 이름)만 있어요."""

    slot: int
    purpose: str
    model: str
    prediction: object = None
    error: Optional[str] = None


# 문제 하나의 기록. 문제를 시작할 때 새 목록을 켜고, 그 문제의 예측 작업들이 같은 목록에 적어요
# (asyncio 작업은 만들 때 이 값을 물려받아서 목록 하나를 함께 가리켜요).
_RECORDS: ContextVar[Optional[list[Made]]] = ContextVar("nunchi_model_answers", default=None)


@contextmanager
def question_records() -> Iterator[None]:
    """이 안에서 만든 예측의 모델 기록을 모아요. 문제 하나를 할 때 켜요."""
    token = _RECORDS.set([])
    try:
        yield
    finally:
        _RECORDS.reset(token)


def record(slot: int, purpose: str, model: str, prediction: object) -> None:
    """예측 하나를 기록해요. 문제 밖이면 아무 일도 안 해요."""
    found = _RECORDS.get()
    if found is not None:
        found.append(Made(slot=slot, purpose=purpose, model=str(model), prediction=prediction))


def record_failure(slot: int, purpose: str, model: str, error: BaseException) -> None:
    """실패한 예측 하나를 기록해요(모델 이름과 오류 종류만). 문제 밖이면 아무 일도 안 해요."""
    found = _RECORDS.get()
    if found is not None:
        found.append(Made(slot=slot, purpose=purpose, model=str(model), error=type(error).__name__))


def records() -> list[Made]:
    found = _RECORDS.get()
    return [] if found is None else list(found)


def failures() -> list[Made]:
    return [made for made in records() if made.error is not None]


def who_made(predictions: Sequence[object]) -> list[Optional[Made]]:
    """예측 객체마다 기록을 찾아요: 같은 객체 먼저, 없으면 내용이 같은 아직 안 쓴 기록. 못 찾으면 None."""
    made = [m for m in records() if m.error is None]
    used: set[int] = set()
    result: list[Optional[Made]] = [None] * len(predictions)
    for i, prediction in enumerate(predictions):
        for j, m in enumerate(made):
            if j not in used and m.prediction is prediction:
                result[i] = m
                used.add(j)
                break
    for i, prediction in enumerate(predictions):
        if result[i] is not None:
            continue
        for j, m in enumerate(made):
            if j not in used and _same(m.prediction, prediction):
                result[i] = m
                used.add(j)
                break
    return result


def _same(left: object, right: object) -> bool:
    try:
        return bool(left == right)
    except Exception:  # noqa: BLE001 - 비교가 안 되는 값이면 다른 것으로 봐요
        return False


def clean_model_name(name: object) -> str:
    """댓글과 로그에 쓰는 모델 이름 모양: 한 줄, 백틱·괄호·대괄호 빼고, 너무 길면 자름(빈 이름이면 빈 글)."""
    text = str(name)
    for mark in "`()[]":
        text = text.replace(mark, "")
    return " ".join(text.split())[:MODEL_LABEL_MAX]


def model_label(made: Optional[Made]) -> str:
    """예측 하나의 모델 이름(clean_model_name 모양). 기록이 없으면 'not recorded'."""
    if made is None:
        return NOT_RECORDED
    return clean_model_name(made.model) or NOT_RECORDED


# ---- 답 한 줄 ------------------------------------------------------------------------------------


def _number(value: float) -> str:
    return f"{value:,.0f}" if abs(value) >= 1000 else f"{value:.4g}"


def _is_date_question(question: object) -> bool:
    from forecasting_tools import DateQuestion

    return isinstance(question, DateQuestion)


def compact_answer(value: object, question: object) -> str:
    """예측 하나의 답을 한 줄로. 모르는 모양이면 글자 그대로(한 줄), 숫자 분포에 점이 없으면 '?'."""
    from forecasting_tools import NumericDistribution, PredictedOptionList

    if isinstance(value, float):
        return f"{value * 100:.1f}%"
    if isinstance(value, PredictedOptionList):
        return ", ".join(f"{o.option_name} {o.probability * 100:.1f}%" for o in value.predicted_options)
    if isinstance(value, NumericDistribution):
        points = sorted(value.declared_percentiles, key=lambda p: p.percentile)
        if not points:
            return "?"
        heights = [p.percentile for p in points]
        values = [p.value for p in points]
        parts = []
        for height in _COMPACT_HEIGHTS:
            at = float(np.interp(height, heights, values))
            if _is_date_question(question):
                shown = datetime.fromtimestamp(at, timezone.utc).date().isoformat()
            else:
                shown = _number(at)
            parts.append(f"{height * 100:.0f}%={shown}")
        return " ".join(parts)
    return " ".join(str(value).split())


# ---- 로그 한 줄 ----------------------------------------------------------------------------------


def answers_line(question: object, collections: Sequence[object]) -> str:
    """문제 하나의 모델별 답 한 줄(맨 위 설명의 모양). collections는 템플릿 ResearchWithPredictions 목록."""
    multi = len(collections) > 1
    rows: list[tuple[str, str, str]] = []  # (Fk, 모델 이름, 답)
    flat = [p for c in collections for p in c.predictions]
    makers = iter(who_made(flat))
    for number, collection in enumerate(collections, start=1):
        for k, prediction in enumerate(collection.predictions, start=1):
            tag = f"R{number}F{k}" if multi else f"F{k}"
            rows.append((tag, model_label(next(makers)), compact_answer(prediction.prediction_value, question)))
    groups: dict[str, list[str]] = {}
    for tag, model, answer in rows:
        groups.setdefault(model, []).append(f"{tag} {answer}")
    parts = [
        f"{LINE_MARK} {getattr(question, 'page_url', None) or '-'}",
        f"예측 {len(rows)}개",
        f"모델 {len(groups)}개",
        *(f"[{model} {len(items)}개] " + " | ".join(items) for model, items in groups.items()),
    ]
    failed = failures()
    if failed:
        counts: dict[tuple[str, str], int] = {}
        for made in failed:
            key = (model_label(made), made.error or "Error")
            counts[key] = counts.get(key, 0) + 1
        detail = ", ".join(f"[{model}] {error} {n}번" for (model, error), n in counts.items())
        parts.append(f"실패 {len(failed)}번: {detail}")
    return " · ".join(parts)
