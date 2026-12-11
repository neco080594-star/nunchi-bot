"""비용 상한 부품 시험 (가짜 비용, 가짜 AI 응답)."""
import asyncio

import litellm
import pytest
from forecasting_tools import GeneralLlm, MonetaryCostManager

from bot import config
from bot.cost_guard import (
    CostLimitReached,
    RunCostGuard,
    contains_cost_limit,
    ensure_prices_known,
)


def _add_cost(amount: float) -> None:
    MonetaryCostManager.increase_current_usage_in_parent_managers(amount)


def test_guard_trips_at_limit_and_records_question():
    with RunCostGuard(1.0) as guard:
        _add_cost(0.6)
        guard.check("https://example.org/q/1")  # 아직 상한 아래
        _add_cost(0.5)
        assert guard.limit_reached
        with pytest.raises(CostLimitReached):
            guard.check("https://example.org/q/2")
        with pytest.raises(CostLimitReached):
            guard.check("https://example.org/q/2")  # 같은 문제는 한 번만 기록
    assert guard.skipped == ["https://example.org/q/2"]
    assert guard.spent_usd == pytest.approx(1.1)
    assert "q/2" in guard.summary_text()


def test_zero_limit_means_no_limit():
    with RunCostGuard(0) as guard:
        _add_cost(50.0)
        guard.check("https://example.org/q/1")
    assert not guard.limit_reached and guard.skipped == []


def test_cost_outside_guard_is_not_counted():
    guard = RunCostGuard(1.0)
    _add_cost(5.0)
    with guard:
        pass
    assert guard.spent_usd == 0


def test_contains_cost_limit_looks_inside_exception_groups():
    inner = CostLimitReached("skip")
    group = ExceptionGroup("outer", [ExceptionGroup("mid", [inner])])
    assert contains_cost_limit(group)
    assert not contains_cost_limit(ExceptionGroup("other", [ValueError("x")]))
    try:
        try:
            raise CostLimitReached("skip")
        except CostLimitReached as e:
            raise RuntimeError("wrapped") from e
    except RuntimeError as wrapped:
        assert contains_cost_limit(wrapped)


def test_split_reports_separates_cost_skips_from_real_failures():
    guard = RunCostGuard(1.0)
    real_error = RuntimeError("진짜 오류")
    skip = ExceptionGroup("1 sub-exceptions", [CostLimitReached("skip")])
    kept, skipped = guard.split_reports(["report-a", real_error, skip])
    assert kept == ["report-a", real_error]
    assert skipped == [skip]


def test_configured_claude_models_have_prices():
    ensure_prices_known([config.CLAUDE_FORECAST_MODEL, config.CLAUDE_HELPER_MODEL])
    for model in (config.CLAUDE_FORECAST_MODEL, config.CLAUDE_HELPER_MODEL):
        prompt_cost, completion_cost = litellm.cost_per_token(
            model=model, prompt_tokens=1_000_000, completion_tokens=0
        )
        assert prompt_cost > 0, model


def test_unknown_model_gets_conservative_price():
    model = "anthropic/claude-nunchi-test-unknown"
    assert ensure_prices_known([model]) == [model]
    prompt_cost, completion_cost = litellm.cost_per_token(
        model=model, prompt_tokens=1_000_000, completion_tokens=1_000_000
    )
    expected_in, expected_out = config.UNKNOWN_MODEL_PRICE_PER_MTOK
    assert prompt_cost == pytest.approx(expected_in)
    assert completion_cost == pytest.approx(expected_out)
    assert ensure_prices_known([model]) == []  # 두 번째는 이미 알아서 등록 안 함


@pytest.mark.parametrize("model", [config.CLAUDE_FORECAST_MODEL, config.CLAUDE_HELPER_MODEL])
def test_fake_claude_call_is_counted(monkeypatch, model):
    """가짜 응답(mock_response)으로 AI를 부르면, 인터넷 없이도 비용이 상한 장치에 잡혀요."""
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-test-not-real")
    ensure_prices_known([model])
    llm = GeneralLlm(model=model, mock_response="Probability: 30%")

    async def run() -> float:
        with RunCostGuard(1.0) as guard:
            await llm.invoke("hello " * 300)
            await asyncio.sleep(0.3)  # litellm이 비용 기록을 마칠 시간
            return guard.spent_usd

    assert asyncio.run(run()) > 0


# ---- 문제 수를 세서 다음 문제 비용까지 보기 (F093·F084) ------------------------------------


def test_first_question_starts_without_an_average():
    with RunCostGuard(1.0) as guard:
        assert guard.average_question_usd is None
        with guard.track_question("https://example.org/q/1"):
            assert guard.in_flight == 1
            _add_cost(0.6)
    assert guard.in_flight == 0 and guard.finished == 1
    assert guard.average_question_usd == pytest.approx(0.6)
    assert guard.skipped == []


def test_next_question_is_skipped_when_the_average_would_cross_the_limit():
    with RunCostGuard(1.0) as guard:
        with guard.track_question("https://example.org/q/1"):
            _add_cost(0.6)
        # 0.6 + 0.6 × 1 = 1.2 > 1: 아직 상한 아래지만 시작 안 함
        assert not guard.limit_reached
        with pytest.raises(CostLimitReached, match="넘을 것 같아서 건너뜀"):
            with guard.track_question("https://example.org/q/2"):
                raise AssertionError("시작하면 안 돼요")
    assert guard.skipped == ["https://example.org/q/2"]
    assert guard.finished == 1 and guard.in_flight == 0  # 건너뛴 문제는 안 셈


def test_next_question_starts_when_the_average_still_fits():
    with RunCostGuard(1.0) as guard:
        with guard.track_question("https://example.org/q/1"):
            _add_cost(0.5)
        with guard.track_question("https://example.org/q/2"):  # 0.5 + 0.5 = 1.0, 넘지 않음
            _add_cost(0.5)
    assert guard.skipped == [] and guard.finished == 2


def test_questions_still_running_count_in_the_estimate():
    with RunCostGuard(1.0) as guard:
        with guard.track_question("https://example.org/q/1"):
            _add_cost(0.4)
        with guard.track_question("https://example.org/q/2"):
            # 끝난 문제 평균 0.4. 진행 중 1 + 이번 1 → 0.4 + 0.4 × 2 = 1.2 > 1
            with pytest.raises(CostLimitReached):
                guard.check("https://example.org/q/3")
    with RunCostGuard(1.0) as alone:
        with alone.track_question("https://example.org/q/1"):
            _add_cost(0.4)
        alone.check("https://example.org/q/3")  # 진행 중 없음: 0.4 + 0.4 = 0.8, 시작함


def test_failed_question_still_counts_as_finished():
    with RunCostGuard(1.0) as guard:
        with pytest.raises(ValueError):
            with guard.track_question("https://example.org/q/1"):
                _add_cost(0.2)
                raise ValueError("문제 실패")
    assert guard.finished == 1 and guard.in_flight == 0
    assert guard.average_question_usd == pytest.approx(0.2)


def test_zero_limit_never_skips_even_with_an_average():
    with RunCostGuard(0) as guard:
        for n in range(3):
            with guard.track_question(f"https://example.org/q/{n}"):
                _add_cost(5.0)
    assert guard.skipped == [] and guard.finished == 3


def test_summary_lines_keep_their_shape_for_the_run_report():
    with RunCostGuard(1.0) as guard:
        with guard.track_question("https://example.org/q/1"):
            _add_cost(0.6)
        with pytest.raises(CostLimitReached):
            guard.check("https://example.org/q/2")
    text = guard.summary_text()
    assert "💰 이번 실행 AI 비용: $0.6000 (한 번 상한 $1.00" in text
    assert "⏭️  비용 상한으로 건너뛴 문제 1개:" in text
    assert "  - https://example.org/q/2" in text
