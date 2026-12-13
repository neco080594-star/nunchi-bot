"""한 번 실행 비용 상한이 실제로 지켜지는지 (F093, F084와 함께).

12-11 시험 실행(cd97e29)은 상한 1달러에 3.99달러를 썼어요. 상한은 문제마다 조사를 시작할 때만 봤는데,
검색 조사는 금방 끝나서 5문제 조사가 37초 안에 다 시작됐고, 돈이 드는 예측 5번은 그 뒤 여러 문제가
동시에 돌아 비용이 늦게 쌓였어요.

여기서는 진짜 봇(main.build_bot, Claude 설정의 조사 도구 keenable)을 가짜 AI·가짜 Keenable로 돌려요.
- 가짜 AI는 부를 때마다 정해 둔 비용을 템플릿 비용 계산기에 적어요(진짜 AI와 같은 자리).
- 예측 AI는 조금 기다렸다가 비용을 적어요. 진짜처럼 '조사는 빠르고 예측 비용은 늦게 쌓이는' 모양이에요.
- 문제 제목에 [cap-test NN] 표시를 넣어, 어느 부탁이 어느 문제 것인지 알아봐요.

손 계산 (상한 1달러, 문제당 비용 c, 문제 하나를 조사부터 제출까지 통째로 차례로):
- 새 문제는 '지금까지 쓴 돈 + 문제당 평균 × (아직 안 끝난 문제 + 이번 문제)'가 상한을 넘으면 시작 안 해요(F084).
  첫 문제는 평균을 몰라서 '지금까지 쓴 돈 < 상한'만 봐요.
- c = 0.80: 1번째 시작(0 → 0.80). 2번째: 0.80 + 0.80 = 1.60 > 1 → 건너뜀. 1문제, 0.80달러.
- c = 0.16: k문제 뒤 0.16k + 0.16 ≤ 1 이면 시작 → k = 0~5 → 6문제, 0.96달러.
- 어느 경우든 문제는 '쓴 돈 < 상한'일 때만 시작하고 차례로 하니, 총비용 < 상한 + 가장 비싼 문제 하나.
"""
from __future__ import annotations

import asyncio
import io
import json
import re
from contextlib import contextmanager

import pytest
from forecasting_tools import ForecastReport, MonetaryCostManager

import main as bot_main
from bot import config
from bot.cost_guard import CostLimitReached, RunCostGuard
from bot.dryrun import block_network
from bot.fake_llm import FakeLlm
from bot.fixtures import FIXTURE_KINDS, load_fixture_question
from bot.llm_setup import choose_llms

CLAUDE_ENV = {"ANTHROPIC_API_KEY": "sk-test-not-real"}
LIMIT = 1.0
MARK = re.compile(r"\[cap-test (\d+)\]")
QUERY_COST = 0.01  # 조사·검색어(검색어 AI 한 번)
FORECAST_DELAY_SECONDS = 0.02  # 예측 비용은 조금 늦게 쌓여요


class CostlyFakeLlm(FakeLlm):
    """부를 때마다 문제별로 정해 둔 비용을 템플릿 비용 계산기에 적는 가짜 AI.

    cost_for(문제 번호) → 이 호출 한 번의 비용. 어느 문제 것인지 모르는 부탁(답 해석)은 0이에요.
    부른 순서를 events에 (목적, 문제 번호)로 적어요.
    """

    def __init__(self, purpose: str, cost_for, events: list, delay: float = 0.0) -> None:
        super().__init__(purpose)
        self.cost_for = cost_for
        self.events = events
        self.delay = delay

    async def _mockable_direct_call_to_model(self, prompt):  # type: ignore[override]
        text = prompt if isinstance(prompt, str) else str(prompt)
        match = MARK.search(text)
        number = int(match.group(1)) if match else None
        if number is not None:
            self.events.append((self.purpose, number))
        if self.delay:
            await asyncio.sleep(self.delay)
        response = await super()._mockable_direct_call_to_model(prompt)
        cost = self.cost_for(number) if number is not None else 0.0
        MonetaryCostManager.increase_current_usage_in_parent_managers(cost)
        return response.model_copy(update={"cost": cost})


def _per_call_costs(question_cost: float) -> tuple[float, float]:
    """문제당 비용을 (검색어 AI 한 번, 예측 AI 한 번)으로 나눠요. 예측은 설정대로 5번."""
    forecasts = config.RESEARCH_REPORTS_PER_QUESTION * config.PREDICTIONS_PER_RESEARCH_REPORT
    return QUERY_COST, (question_cost - QUERY_COST) / forecasts


def _questions(n: int) -> list:
    """가짜 문제 4가지 유형을 돌려 가며 n개. 번호·주소·제목 표시를 문제마다 다르게."""
    questions = []
    for i in range(1, n + 1):
        question = load_fixture_question(FIXTURE_KINDS[(i - 1) % len(FIXTURE_KINDS)])
        question.id_of_post = 990000 + i
        question.id_of_question = 990000 + i
        question.page_url = f"https://www.metaculus.com/questions/{990000 + i}/"
        question.question_text = f"[cap-test {i:02d}] {question.question_text}"
        questions.append(question)
    return questions


@pytest.fixture
def keenable(monkeypatch):
    """검색어마다 결과 2개를 돌려주는 가짜 Keenable (인터넷 안 씀)."""
    import integrations.keenable_searcher as module

    def fake_urlopen(request, timeout=None):
        body = {"results": [
            {"title": f"Title {k}", "url": f"https://example.org/{k}", "description": f"snippet {k}",
             "published_at": "2026-09-01T00:00:00Z"}
            for k in (1, 2)
        ]}
        return io.BytesIO(json.dumps(body).encode("utf-8"))

    monkeypatch.setattr(module, "urlopen", fake_urlopen)


def _build(question_costs, events: list):
    """진짜 봇 설정(시험 구역 모드) + Claude 설정의 조사 도구(keenable) + 값이 붙는 가짜 AI."""
    if not callable(question_costs):
        fixed = float(question_costs)
        question_costs = lambda number: fixed  # noqa: E731

    def query_cost(number):
        return _per_call_costs(question_costs(number))[0]

    def forecast_cost(number):
        return _per_call_costs(question_costs(number))[1]

    zero = lambda number: 0.0  # noqa: E731
    llms = {
        "query_writer": CostlyFakeLlm("query_writer", query_cost, events),
        "summarizer": CostlyFakeLlm("summarizer", zero, events),
        "default": CostlyFakeLlm("default", forecast_cost, events, delay=FORECAST_DELAY_SECONDS),
        "parser": CostlyFakeLlm("parser", zero, events),
        # 기준 확률 AI(F027). 비용 0이라 손 계산 그대로예요. 빠지면 템플릿 기본 AI(진짜 모델)가 끼어요.
        "base_rate": CostlyFakeLlm("base_rate", zero, events),
    }
    llms["researcher"] = choose_llms(CLAUDE_ENV)["researcher"]
    assert llms["researcher"] == "keenable"  # 지금 Claude 설정의 조사 도구
    bot = bot_main.build_bot("test_questions", llms)
    bot.publish_reports_to_metaculus = False
    return bot


def _run(bot, questions, guard):
    bot.cost_guard = guard
    with block_network() as attempts:
        if guard is None:
            reports = asyncio.run(bot.forecast_questions(questions, return_exceptions=True))
        else:
            with guard:
                reports = asyncio.run(bot.forecast_questions(questions, return_exceptions=True))
    assert attempts == []
    return reports


def _forecasts(reports) -> list[ForecastReport]:
    return [r for r in reports if isinstance(r, ForecastReport)]


def _one_question_at_a_time(events: list) -> bool:
    """부탁 순서에서 한 문제의 부탁이 다른 문제 부탁 사이에 끼지 않았는지."""
    order = [number for _, number in events]
    blocks = [n for i, n in enumerate(order) if i == 0 or order[i - 1] != n]
    return len(blocks) == len(set(blocks))


# ---- F093 시험 조건 ---------------------------------------------------------------------


def test_ten_questions_at_80_cents_stay_under_limit_plus_one_question(keenable):
    """F093: 문제당 0.80달러, 조사는 곧바로 끝남, 10문제, 상한 1달러 → 총비용 1.80달러 이하, 1문제 이상 예측."""
    events: list = []
    bot = _build(0.80, events)
    guard = RunCostGuard(LIMIT)
    reports = _run(bot, _questions(10), guard)
    forecasts = _forecasts(reports)
    assert guard.spent_usd <= LIMIT + 0.80 + 1e-9
    assert len(forecasts) >= 1
    # 손 계산: 1문제만, 0.80달러. 나머지 9문제는 비용 상한으로 건너뜀(실패 아님).
    assert len(forecasts) == 1
    assert guard.spent_usd == pytest.approx(0.80)
    kept, skipped = guard.split_reports(reports)
    assert len(skipped) == 9 and len(guard.skipped) == 9
    assert all(isinstance(r, ForecastReport) for r in kept)


def test_ten_questions_at_16_cents_still_forecast_at_least_five(keenable):
    """F093 지킴 시험: 문제당 0.16달러면 5문제 이상 예측. F084: 총비용 1.10달러 이하."""
    events: list = []
    bot = _build(0.16, events)
    guard = RunCostGuard(LIMIT)
    forecasts = _forecasts(_run(bot, _questions(10), guard))
    assert len(forecasts) >= 5
    assert guard.spent_usd <= 1.10
    # 손 계산: 6문제, 0.96달러.
    assert len(forecasts) == 6
    assert guard.spent_usd == pytest.approx(0.96)
    assert [r.question.id_of_post for r in forecasts] == [990001 + k for k in range(6)]


def test_questions_run_one_at_a_time_from_research_to_submission(keenable):
    """조사만이 아니라 예측까지 한 문제씩 끝내고 다음 문제를 시작해요 (설정 MAX_CONCURRENT_QUESTIONS = 1)."""
    events: list = []
    bot = _build(0.01, events)
    guard = RunCostGuard(LIMIT)
    forecasts = _forecasts(_run(bot, _questions(5), guard))
    assert len(forecasts) == 5
    assert _one_question_at_a_time(events)
    order = [n for _, n in events]
    assert [n for i, n in enumerate(order) if i == 0 or order[i - 1] != n] == [1, 2, 3, 4, 5]
    # 문제마다 검색어 1 + 기준 확률 1(F027) + 요약 1 + 예측 5번이 모두 그 문제 칸 안에 있어요.
    # (숫자·단계형은 답 해석 부탁에도 문제 글이 들어 있어 그 칸에 같이 보여요.)
    for number in range(1, 6):
        purposes = [p for p, n in events if n == number and p != "parser"]
        assert purposes == ["query_writer", "base_rate", "summarizer"] + ["default"] * 5


@pytest.mark.parametrize("question_cost", [0.05, 0.16, 0.33, 0.50, 0.80, 0.99, 1.20, 2.50])
def test_total_never_passes_limit_plus_the_most_expensive_question(keenable, question_cost):
    events: list = []
    bot = _build(question_cost, events)
    guard = RunCostGuard(LIMIT)
    forecasts = _forecasts(_run(bot, _questions(10), guard))
    assert len(forecasts) >= 1  # 처음엔 늘 시작해요(쓴 돈 0 < 상한)
    most_expensive = max(r.price_estimate for r in forecasts)
    assert guard.spent_usd <= LIMIT + most_expensive + 1e-9
    # 문제마다 따로 잰 비용(템플릿)의 합이 실행 전체 비용과 같아요(한 문제씩이라 안 섞임).
    assert sum(r.price_estimate for r in forecasts) == pytest.approx(guard.spent_usd)


def test_bound_holds_when_later_questions_cost_more_than_the_average(keenable):
    """평균보다 비싼 문제가 뒤에 와도: 1~3번 0.10, 4번부터 0.90.

    손 계산: 1(0→0.1), 2(0.1+0.1≤1 → 0.2), 3(0.2+0.1 → 0.3), 4(0.3+0.1=0.4 ≤ 1 → 시작, 0.3→1.2),
    5(1.2 ≥ 1 → 건너뜀). 4문제, 1.20달러 ≤ 1 + 0.90.
    """
    events: list = []
    bot = _build(lambda number: 0.10 if number <= 3 else 0.90, events)
    guard = RunCostGuard(LIMIT)
    forecasts = _forecasts(_run(bot, _questions(10), guard))
    assert len(forecasts) == 4
    assert guard.spent_usd == pytest.approx(1.20)
    assert guard.spent_usd <= LIMIT + 0.90 + 1e-9


def test_without_a_guard_every_question_runs_one_at_a_time(keenable):
    events: list = []
    bot = _build(0.80, events)
    forecasts = _forecasts(_run(bot, _questions(6), None))
    assert len(forecasts) == 6
    assert _one_question_at_a_time(events)


def test_same_bot_in_two_event_loops_like_the_tournament_mode(keenable):
    """대회 모드는 정규 대회와 MiniBench를 asyncio.run 두 번으로 돌려요.

    지금은 forecasting_tools가 nest_asyncio를 켜서 asyncio.run이 같은 이벤트 루프를 다시 써요.
    그게 바뀌어 루프가 둘이 되어도 문(세마포어)이 앞 루프에 묶여 멈추지 않는지, 루프를 일부러 둘 만들어 봐요.
    """
    events: list = []
    bot = _build(0.05, events)
    guard = RunCostGuard(LIMIT)
    results = []
    for batch in (_questions(3), _questions(6)[3:]):
        loop = asyncio.new_event_loop()
        try:
            with block_network() as attempts, guard:
                reports = loop.run_until_complete(bot.forecast_questions(batch, return_exceptions=True))
        finally:
            loop.close()
        assert attempts == []
        results.append(_forecasts(reports))
    assert [len(r) for r in results] == [3, 3]
    assert _one_question_at_a_time(events)


class PeakWatch(RunCostGuard):
    """동시에 진행 중인 문제 수의 최댓값을 재는 상한(시험용)."""

    def __init__(self) -> None:
        super().__init__(0)  # 상한 끔: 동시에 몇 개 도는지만 봐요
        self.now = 0
        self.peak = 0

    @contextmanager
    def track_question(self, question_url: str):
        with super().track_question(question_url):
            self.now += 1
            self.peak = max(self.peak, self.now)
            try:
                yield
            finally:
                self.now -= 1


@pytest.mark.parametrize("gate", [1, 2])
def test_question_gate_follows_the_setting(keenable, gate):
    events: list = []
    bot = _build(0.05, events)
    bot._max_concurrent_questions = gate
    guard = PeakWatch()
    forecasts = _forecasts(_run(bot, _questions(4), guard))
    assert len(forecasts) == 4
    assert guard.peak == gate


def test_skip_message_says_why(keenable, caplog):
    events: list = []
    bot = _build(0.80, events)
    guard = RunCostGuard(LIMIT)
    reports = _run(bot, _questions(2), guard)
    _, skipped = guard.split_reports(reports)
    assert len(skipped) == 1
    assert "넘을 것 같아서 건너뜀" in caplog.text
    assert "https://www.metaculus.com/questions/990002/" in caplog.text
    assert not isinstance(skipped[0], CostLimitReached) or "건너뜀" in str(skipped[0])
