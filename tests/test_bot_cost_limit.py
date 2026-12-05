"""봇 전체 흐름 시험: 가짜 AI로 문제 4개를 돌려, 비용 상한에 닿은 뒤의 문제는 건너뛰는지 봐요."""
import asyncio

from forecasting_tools import (
    BinaryQuestion,
    ForecastReport,
    GeneralLlm,
    MonetaryCostManager,
    ReasonedPrediction,
)

from bot.cost_guard import CostLimitReached, RunCostGuard


class FakeLlm(GeneralLlm):
    """인터넷 없이 정해진 글을 돌려주고, 정해진 비용을 바로 더하는 가짜 AI."""

    def __init__(self, text: str, cost: float) -> None:
        super().__init__(model="anthropic/claude-sonnet-5-5")
        self.fake_text = text
        self.fake_cost = cost
        self.calls = 0

    async def invoke(self, prompt, *args, **kwargs) -> str:  # type: ignore[override]
        self.calls += 1
        MonetaryCostManager.increase_current_usage_in_parent_managers(self.fake_cost)
        return self.fake_text


def _make_bot(monkeypatch, researcher: FakeLlm):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-test-not-real")
    import main

    class FakeBot(main.FallTemplateBot2026):
        async def _run_forecast_on_binary(self, question, research):
            text = await self.get_llm("default", "llm").invoke("forecast")
            return ReasonedPrediction(prediction_value=0.3, reasoning=text)

    return FakeBot(
        research_reports_per_question=1,
        predictions_per_research_report=2,
        publish_reports_to_metaculus=False,
        skip_previously_forecasted_questions=False,
        llms={
            "default": FakeLlm("Probability: 30%", 0.0),
            "researcher": researcher,
            "summarizer": FakeLlm("summary", 0.0),
            "parser": FakeLlm("{}", 0.0),
        },
    )


def _questions(n: int) -> list[BinaryQuestion]:
    return [
        BinaryQuestion(
            question_text=f"Will test event {i} happen?",
            page_url=f"https://example.org/questions/{i}",
            id_of_question=i,
            id_of_post=i,
        )
        for i in range(1, n + 1)
    ]


def test_questions_after_limit_are_skipped_and_recorded(monkeypatch):
    # 조사 한 번에 0.6달러: 1번째(0→0.6), 2번째(0.6→1.2)까지 하고, 3·4번째는 건너뛰어야 해요.
    researcher = FakeLlm("research notes", 0.6)
    bot = _make_bot(monkeypatch, researcher)
    guard = RunCostGuard(1.0)
    bot.cost_guard = guard

    with guard:
        reports = asyncio.run(bot.forecast_questions(_questions(4), return_exceptions=True))

    kept, skipped = guard.split_reports(reports)
    assert len(kept) == 2 and all(isinstance(r, ForecastReport) for r in kept)
    assert len(skipped) == 2
    assert len(guard.skipped) == 2
    assert researcher.calls == 2
    assert guard.spent_usd == 1.2
    # 건너뛴 문제는 오류 요약에 '진짜 실패'로 섞이지 않아요.
    bot.log_report_summary(kept)


def test_no_guard_runs_every_question(monkeypatch):
    researcher = FakeLlm("research notes", 0.6)
    bot = _make_bot(monkeypatch, researcher)
    reports = asyncio.run(bot.forecast_questions(_questions(3), return_exceptions=True))
    assert all(isinstance(r, ForecastReport) for r in reports)
    assert researcher.calls == 3


def test_limit_reached_before_start_skips_everything(monkeypatch):
    researcher = FakeLlm("research notes", 0.1)
    bot = _make_bot(monkeypatch, researcher)
    guard = RunCostGuard(1.0)
    bot.cost_guard = guard
    with guard:
        MonetaryCostManager.increase_current_usage_in_parent_managers(1.0)
        reports = asyncio.run(bot.forecast_questions(_questions(2), return_exceptions=True))
    kept, skipped = guard.split_reports(reports)
    assert kept == [] and len(skipped) == 2
    assert researcher.calls == 0
    assert all(not isinstance(r, CostLimitReached) or "건너뜀" in str(r) for r in skipped)
