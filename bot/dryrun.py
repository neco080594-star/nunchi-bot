"""건식 실행 (F010): 인터넷과 키 없이 봇 전체 흐름을 가짜 문제 4개에 돌려요.

    uv run python -m bot.dryrun

- 진짜 봇(main.py의 build_bot)이 조사 → 예측 여러 번 → 답 해석 → 합치기 → 보고서 만들기를
  그대로 해요. AI 부르는 곳만 가짜 AI(bot/fake_llm.py)로 바꿔요. 진짜 키가 있어도 안 써요.
- 문제는 tests/fixtures/questions/의 가짜 문제 4개(예/아니오, 숫자, 단계형, 객관식)예요.
- 예측 제출은 꺼요. 돌리는 동안 인터넷 연결을 막고, 연결 시도가 한 번이라도 있으면 실패예요.
- 문제마다 한 줄씩 결과를 보여 주고, 모두 예측이 나오면 종료 코드 0, 아니면 1이에요.
"""
from __future__ import annotations

import asyncio
import logging
import os
import socket
from contextlib import contextmanager
from dataclasses import dataclass, field
from typing import Iterator

# 무거운 부품(forecasting-tools, litellm)은 인터넷을 막은 뒤에 불러와요.
# 불러올 때 인터넷을 쓰려 해도 잡히게 하려고요.


class NetworkBlocked(ConnectionError):
    """건식 실행 중에 인터넷에 연결하려 했어요."""


@contextmanager
def block_network() -> Iterator[list[str]]:
    """이 안에서는 바깥 인터넷 연결을 막고, 시도를 목록에 적어요.

    컴퓨터 안쪽 연결(AF_UNIX, asyncio가 내부에서 씀)은 그대로 둬요.
    """
    attempts: list[str] = []
    real_connect = socket.socket.connect
    real_connect_ex = socket.socket.connect_ex
    real_getaddrinfo = socket.getaddrinfo

    def refuse(what: str) -> NetworkBlocked:
        attempts.append(what)
        return NetworkBlocked(f"건식 실행 중에는 인터넷을 쓰지 않아요: {what}")

    def guarded_connect(self, address):
        if self.family == socket.AF_UNIX:
            return real_connect(self, address)
        raise refuse(f"connect {address!r}")

    def guarded_connect_ex(self, address):
        if self.family == socket.AF_UNIX:
            return real_connect_ex(self, address)
        raise refuse(f"connect {address!r}")

    def guarded_getaddrinfo(host, *args, **kwargs):
        raise refuse(f"주소 찾기 {host!r}")

    socket.socket.connect = guarded_connect  # type: ignore[method-assign]
    socket.socket.connect_ex = guarded_connect_ex  # type: ignore[method-assign]
    socket.getaddrinfo = guarded_getaddrinfo  # type: ignore[assignment]
    try:
        yield attempts
    finally:
        socket.socket.connect = real_connect  # type: ignore[method-assign]
        socket.socket.connect_ex = real_connect_ex  # type: ignore[method-assign]
        socket.getaddrinfo = real_getaddrinfo  # type: ignore[assignment]


@dataclass
class DryrunResult:
    questions: list = field(default_factory=list)
    reports: list = field(default_factory=list)  # ForecastReport 또는 오류
    network_attempts: list[str] = field(default_factory=list)
    llm_calls: dict[str, int] = field(default_factory=dict)
    llm_prompts: dict[str, list[str]] = field(default_factory=dict)
    published: bool = False
    cost_usd: float = 0.0
    # 글 번호 → 그 문제에서 부른 AI 횟수(목적별)와 추정 비용 (F020, bot/call_meter.py)
    question_usage: dict = field(default_factory=dict)

    @property
    def ok(self) -> bool:
        from forecasting_tools import ForecastReport

        return (
            len(self.questions) > 0
            and len(self.reports) == len(self.questions)
            and all(isinstance(r, ForecastReport) and not r.errors for r in self.reports)
            and not self.network_attempts
            and not self.published
        )


def run_dryrun(questions: list | None = None) -> DryrunResult:
    """가짜 AI로 봇을 돌려요. questions가 없으면 가짜 문제 4개를 써요."""
    with block_network() as attempts:
        import main as bot_main
        from bot import call_meter
        from bot import config
        from bot import fixtures
        from bot.cost_guard import RunCostGuard
        from bot.fake_llm import fake_llms

        if questions is None:
            questions = fixtures.load_all_fixture_questions()
        llms = fake_llms()
        # 진짜 실행과 같은 설정(예측 횟수 등)으로 봇을 만들고, 제출만 꺼요.
        bot = bot_main.build_bot("test_questions", llms)
        bot.publish_reports_to_metaculus = False
        bot.folder_to_save_reports_to = None
        cost_guard = RunCostGuard(config.RUN_COST_LIMIT_USD)
        bot.cost_guard = cost_guard
        # 문제마다 AI 호출 수와 비용을 재요 (F020). 봇 동작은 그대로예요.
        question_usage = call_meter.meter_bot(bot)
        with cost_guard:
            reports = asyncio.run(bot.forecast_questions(questions, return_exceptions=True))

    return DryrunResult(
        questions=list(questions),
        reports=list(reports),
        network_attempts=list(attempts),
        llm_calls={purpose: llm.calls for purpose, llm in llms.items()},
        llm_prompts={purpose: list(llm.prompts) for purpose, llm in llms.items()},
        published=bool(bot.publish_reports_to_metaculus),
        cost_usd=cost_guard.spent_usd,
        question_usage=dict(question_usage),
    )


_KIND_LABELS = {
    "binary": "예/아니오",
    "numeric": "숫자",
    "discrete": "단계형",
    "multiple_choice": "객관식",
    "date": "날짜",
}


def describe_report(question, report) -> str:
    """문제 하나를 한 줄로: 유형, 번호, 최종 예측(또는 실패 까닭)."""
    kind = _KIND_LABELS.get(getattr(question, "question_type", ""), "기타")
    head = f"- {kind} {question.id_of_post}:"
    if isinstance(report, BaseException):
        cause = _first_cause(report)
        message = " ".join(str(cause).split())[:160]
        return f"{head} 실패 ({type(cause).__name__}: {message})"
    return f"{head} {_short_prediction(report.prediction)} (작은 오류 {len(report.errors)}건)"


def _first_cause(error: BaseException) -> BaseException:
    """오류 묶음(ExceptionGroup) 안쪽의 첫 진짜 오류를 찾아요. 까닭이 보이게요."""
    while getattr(error, "exceptions", None):
        error = error.exceptions[0]  # type: ignore[attr-defined]
    return error


def _short_prediction(prediction) -> str:
    from forecasting_tools import NumericDistribution, PredictedOptionList

    if isinstance(prediction, float):
        return f"{prediction * 100:.1f}%"
    if isinstance(prediction, PredictedOptionList):
        return ", ".join(
            f"{o.option_name} {o.probability * 100:.1f}%" for o in prediction.predicted_options
        )
    if isinstance(prediction, NumericDistribution):
        # F099: 10~90% 지점이 분포에 안 닿으면(경계 밖 확률이 큼) 경계 값으로 자르지 않고 '100 초과 30.00% (위 경계 밖)'.
        from bot.readable_tails import short_points

        return short_points(prediction, lambda value: f"{value:g}")
    return str(prediction)


def format_result(result: DryrunResult) -> str:
    lines = ["# 건식 실행 결과 (가짜 AI, 인터넷 없음, 제출 안 함)", ""]
    lines += [describe_report(q, r) for q, r in zip(result.questions, result.reports)]
    calls = ", ".join(f"{purpose} {n}번" for purpose, n in result.llm_calls.items())
    lines += [
        "",
        f"- 가짜 AI 부른 횟수: {calls} (합계 {sum(result.llm_calls.values())}번)",
        f"- 인터넷 연결 시도: {len(result.network_attempts)}번",
        f"- 예측 제출: {'함' if result.published else '안 함'}",
        f"- AI 비용: ${result.cost_usd:.4f}",
    ]
    for attempt in result.network_attempts[:5]:
        lines.append(f"  - 막은 연결: {attempt}")
    lines.append("")
    if result.ok:
        lines.append(f"건식 실행 통과: 문제 {len(result.questions)}개 모두 예측이 나왔어요.")
    else:
        lines.append("건식 실행 실패: 위에서 '실패'나 인터넷 연결 시도를 확인해 주세요.")
    return "\n".join(lines)


def main() -> int:
    # litellm이 시작할 때 인터넷에서 가격표를 받지 않고, 패키지에 든 가격표를 쓰게 해요.
    os.environ.setdefault("LITELLM_LOCAL_MODEL_COST_MAP", "True")
    logging.basicConfig(level=logging.WARNING, format="%(levelname)s %(name)s: %(message)s")
    # 건식 실행은 Metaculus에 가지 않아서 토큰이 없다는 경고는 필요 없어요.
    logging.getLogger("forecasting_tools.helpers.metaculus_client").setLevel(logging.ERROR)
    result = run_dryrun()
    print(format_result(result))
    return 0 if result.ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
