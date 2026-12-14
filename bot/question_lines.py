"""시험 실행의 문제별 기록 (F081).

시험 실행 기록(latest.md)에는 로그 끝 150줄만 남아서 마지막 문제 하나의 예측만 보였어요.
그래서 봇(main.py)이 실행 끝에 문제마다 한 줄씩(번호, 유형, 최종 예측, 비용, 상태)을
JSON 파일로 써 두고, bot/run_report.py가 그 파일을 latest.md의 '문제별 요약' 표로 옮겨요.

- 파일은 환경 변수 RUN_QUESTIONS_FILE이 있을 때만 써요. 시험 실행 워크플로(builder_test.yaml)만
  이 값을 줘요. 실전(대회·컵) 워크플로는 주지 않아서 실전 동작은 그대로예요.
- 기록을 못 써도 봇은 멈추지 않아요(경고만 남겨요). 문제 하나의 줄을 못 만들어도 나머지는 써요.
- 예측 값은 봇이 낸 최종 예측을 사람이 읽을 수 있게 옮긴 것뿐이에요(10조: 손대지 않음).
"""
from __future__ import annotations

import json
import logging
import os
import re
from pathlib import Path
from typing import Iterable, Mapping, Optional

logger = logging.getLogger(__name__)

ENV_NAME = "RUN_QUESTIONS_FILE"
FORMAT = "nunchi-run-questions-v1"
_NOTE_LIMIT = 200
_POST_ID = re.compile(r"/questions/(\d+)")


def _row(**values) -> dict:
    row = {
        "post_id": None,
        "url": None,
        "type": None,
        "title": None,
        "status": "failed",
        "prediction": None,
        "cost_usd": None,
        "minor_errors": 0,
        "note": "",
    }
    row.update(values)
    return row


def _one_line(text: str) -> str:
    return " ".join(str(text).split())[:_NOTE_LIMIT]


def _post_id_in(text: str) -> Optional[int]:
    found = _POST_ID.search(text)
    return int(found.group(1)) if found else None


def _chain(error: BaseException) -> list[BaseException]:
    """오류와 그 안쪽 오류들(묶음의 첫 오류, 원인)을 바깥부터 차례로 모아요."""
    chain: list[BaseException] = []
    current: Optional[BaseException] = error
    while current is not None and current not in chain:
        chain.append(current)
        inner = getattr(current, "exceptions", None)
        current = inner[0] if inner else current.__cause__
    return chain


def short_prediction(prediction, question_type: Optional[str]) -> str:
    """최종 예측을 한 줄로: 예/아니오 '35.0%', 객관식 '선택지 40.0%, ...', 숫자형 '10%=값, ...'.
    숫자형·날짜형에서 경계 밖 확률이 커서 10~90% 지점이 분포에 안 닿으면 그 지점 대신 경계 밖 확률을 적어요(F099)."""
    from bot import readable_tails
    from bot.dryrun import _short_prediction
    from forecasting_tools import NumericDistribution

    if question_type == "date" and isinstance(prediction, NumericDistribution):
        # 날짜형 값은 초(유닉스 시각)로 들어 있어서 날짜로 바꿔 보여 줘요.
        # F099: 경계 밖 확률이 커서 지점이 분포에 안 닿으면 '2027-05-28 뒤 94.00% (위 경계 밖)'처럼 적어요.
        return readable_tails.short_points(prediction, readable_tails.date_text)
    return _short_prediction(prediction)


def report_row(report) -> dict:
    question = report.question
    question_type = getattr(question, "question_type", None)
    return _row(
        post_id=question.id_of_post,
        url=question.page_url,
        type=question_type,
        title=question.question_text,
        status="ok",
        prediction=short_prediction(report.prediction, question_type),
        cost_usd=report.price_estimate,
        minor_errors=len(report.errors or []),
    )


def failure_row(error: BaseException) -> dict:
    chain = _chain(error)
    cause = chain[-1]
    post_id = next((pid for e in chain if (pid := _post_id_in(str(e))) is not None), None)
    return _row(post_id=post_id, note=_one_line(f"{type(cause).__name__}: {cause}"))


def skipped_row(url: str) -> dict:
    return _row(post_id=_post_id_in(url), url=url, status="skipped", note="비용 상한")


def build_rows(reports: Iterable, cost_skipped_urls: Iterable[str]) -> list[dict]:
    """실행 결과(보고서 또는 오류) 순서대로 한 줄씩, 비용 상한으로 건너뛴 문제는 맨 뒤에."""
    from forecasting_tools import ForecastReport

    rows = []
    for report in reports:
        try:
            if isinstance(report, ForecastReport):
                rows.append(report_row(report))
            elif isinstance(report, BaseException):
                rows.append(failure_row(report))
            else:
                raise TypeError(f"보고서도 오류도 아닌 결과: {type(report).__name__}")
        except Exception as error:  # 한 줄을 못 만들어도 나머지 문제는 적어요
            rows.append(_row(note=_one_line(f"요약 줄 만들기 실패 ({type(error).__name__}: {error})")))
    rows.extend(skipped_row(url) for url in cost_skipped_urls)
    return rows


def save_from_env(
    reports: Iterable,
    cost_skipped_urls: Iterable[str],
    env: Optional[Mapping[str, str]] = None,
) -> Optional[Path]:
    """RUN_QUESTIONS_FILE이 있으면 문제별 기록을 그 파일에 써요. 실패해도 오류를 내지 않아요."""
    env = os.environ if env is None else env
    target = (env.get(ENV_NAME) or "").strip()
    if not target:
        return None
    path = Path(target)
    try:
        data = {"format": FORMAT, "questions": build_rows(reports, cost_skipped_urls)}
        path.write_text(json.dumps(data, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    except Exception as error:
        logger.warning(f"문제별 기록(run_questions)을 {path}에 못 썼어요: {type(error).__name__}: {error}")
        return None
    return path
