"""AI 호출 수와 추정 비용 시험 (F020).

채점 점수표(backtest/results/scores.md·scores.json)에 문제마다 'AI를 몇 번 불렀고, 비용이 얼마였는지'가 적히는지 봐요.

- 계량기(bot/call_meter.py)는 봇의 AI마다 맨 끝 호출 자리를 감싸서 부를 때마다 목적(조사·요약·예측·답 해석)과
  비용을 적어요. 문제 하나를 하는 동안은 그 문제의 계량기가 켜져 있어요. 여러 문제를 함께 돌려도 섞이지 않아야 해요.
- 건식 실행(가짜 AI)은 비용 0이에요. 비용 칸이 진짜로 문제별로 나뉘는지는 '값이 붙는 가짜 AI'로 확인해요.
  이 가짜 AI는 진짜 AI(GeneralLlm)처럼 템플릿 비용 계산기에도 비용을 적어서, 템플릿이 문제마다 따로 재는 값
  (report.price_estimate)과 계량기 값을 맞춰 볼 수 있어요. 비용은 부탁 글 길이에 비례해서 문제마다 달라요.

기대 호출 수는 봇 설정에서 손으로 셈해요 (지금 설정이면 문제마다 18번):
  조사 1 + 기준 확률 1(F027) + 요약 1 + 예측 5 + 답 해석 5 × 2 (예측 글 하나를 두 번 읽어 맞춰 봄)
"""
from __future__ import annotations

import asyncio
import copy
import json
from types import SimpleNamespace

import pytest

from backtest import run as bt
from bot import call_meter as cm
from bot import config
from bot import dryrun
from bot.fake_llm import FAKE_PURPOSES, FakeLlm, FakeLlmError

FIXTURE_POSTS = [900001, 900002, 900003, 900004]

# 문제 하나에 드는 호출 (설정에서 셈): 조사 1, 기준 확률 1(F027, 조사마다 한 번), 요약 1, 예측 5, 답 해석 5 × 2
_RESEARCH = config.RESEARCH_REPORTS_PER_QUESTION
_PREDICTIONS = _RESEARCH * config.PREDICTIONS_PER_RESEARCH_REPORT
CALLS_PER_QUESTION = {
    "researcher": _RESEARCH,
    "base_rate": _RESEARCH if config.BASE_RATE_STEP else 0,
    "summarizer": _RESEARCH,
    "default": _PREDICTIONS,
    "parser": _PREDICTIONS * config.STRUCTURE_OUTPUT_VALIDATION_SAMPLES,
}
TOTAL_PER_QUESTION = sum(CALLS_PER_QUESTION.values())

# 가짜 AI가 예/아니오 예측 부탁으로 알아보는 글자가 든 짧은 부탁
BINARY_PROMPT = 'Will it rain? Give your final answer as: "Probability: ZZ%"'


class PricedFakeLlm(FakeLlm):
    """값이 붙는 가짜 AI: 부탁 글 한 글자에 백만분의 1달러.

    진짜 AI(GeneralLlm)처럼 템플릿 비용 계산기(MonetaryCostManager)에도 비용을 적고,
    응답에도 같은 비용을 붙여요.
    """

    PRICE_PER_CHAR = 1e-6

    async def _mockable_direct_call_to_model(self, prompt):  # type: ignore[override]
        from forecasting_tools.ai_models.resource_managers.monetary_cost_manager import MonetaryCostManager

        response = await super()._mockable_direct_call_to_model(prompt)
        cost = len(prompt if isinstance(prompt, str) else str(prompt)) * self.PRICE_PER_CHAR
        MonetaryCostManager.increase_current_usage_in_parent_managers(cost)
        return response.model_copy(update={"cost": cost})


def priced_fake_llms() -> dict[str, FakeLlm]:
    # 검색어 AI(query_writer, F024)·기준 확률 AI(base_rate, F027)도 가짜로 채워요. 빠지면 봇이 템플릿 기본 AI
    # (진짜 모델)를 끼워 넣어요.
    return {purpose: PricedFakeLlm(purpose) for purpose in FAKE_PURPOSES}


# ---- 계량기 ---------------------------------------------------------------------------


def test_meter_counts_only_calls_made_inside_it():
    cm.record_call("default", 0.5)  # 계량기 밖: 어디에도 안 적혀요
    with cm.CallMeter() as meter:
        cm.record_call("default", 0.25)
        cm.record_call("parser", 0.125)
        cm.record_call("default", 0.0)
    cm.record_call("parser", 1.0)  # 끝난 뒤: 안 적혀요
    assert meter.calls == {"default": 2, "parser": 1}
    assert meter.total_calls == 3
    assert meter.cost_usd == pytest.approx(0.375)


def test_nested_meters_both_count():
    # 실행 전체 계량기 안에 문제 계량기가 켜져도 두 곳 모두에 적혀요.
    with cm.CallMeter() as outer:
        cm.record_call("researcher", 0.1)
        with cm.CallMeter() as inner:
            cm.record_call("default", 0.2)
        cm.record_call("parser", 0.3)
    assert outer.calls == {"researcher": 1, "default": 1, "parser": 1}
    assert outer.cost_usd == pytest.approx(0.6)
    assert inner.calls == {"default": 1}
    assert inner.cost_usd == pytest.approx(0.2)


def test_meters_in_questions_running_together_do_not_mix():
    # 봇은 여러 문제를 함께(asyncio) 돌려요. 차례를 넘기며 번갈아 불러도 문제마다 따로 세야 해요.
    async def question(n, out):
        with cm.CallMeter() as meter:
            for _ in range(n):
                cm.record_call("default", 0.01)
                await asyncio.sleep(0)  # 다른 문제에게 차례를 넘겨요
        out[n] = meter

    async def main():
        out = {}
        with cm.CallMeter() as whole:
            await asyncio.gather(question(2, out), question(3, out), question(5, out))
        return out, whole

    out, whole = asyncio.run(main())
    assert {n: meter.total_calls for n, meter in out.items()} == {2: 2, 3: 3, 5: 5}
    assert whole.total_calls == 10


def test_metered_ai_records_purpose_and_cost_and_answers_the_same():
    llms = {"default": PricedFakeLlm("default"), "parser": PricedFakeLlm("parser"), "researcher": "asknews/news-summaries"}
    assert cm.meter_llms(llms) == ["default", "parser"]  # 모델 이름 글자(asknews)는 AI 객체가 아니라 그대로 둬요
    assert llms["researcher"] == "asknews/news-summaries"
    with cm.CallMeter() as meter:
        answer = asyncio.run(llms["default"].invoke(BINARY_PROMPT))
    assert "Probability: 35%" in answer  # 원래 AI의 답 그대로
    assert llms["default"].calls == 1  # 원래 AI가 실제로 불렸어요
    assert meter.calls == {"default": 1}
    assert meter.cost_usd == pytest.approx(len(BINARY_PROMPT) * 1e-6)


def test_failed_ai_call_is_counted_with_zero_cost_and_the_error_is_kept():
    llm = FakeLlm("default")
    cm.meter_llms({"default": llm})
    with cm.CallMeter() as meter:
        with pytest.raises(FakeLlmError):
            asyncio.run(llm.invoke("가짜 AI가 모르는 부탁"))
    assert meter.calls == {"default": 1}
    assert meter.cost_usd == 0.0


def test_metering_twice_does_not_count_twice():
    llm = PricedFakeLlm("default")
    llms = {"default": llm}
    cm.meter_llms(llms)
    cm.meter_llms(llms)
    with cm.CallMeter() as meter:
        asyncio.run(llm.invoke(BINARY_PROMPT))
    assert meter.total_calls == 1


class _StubBot:
    """문제마다 정해진 횟수만큼 AI를 부르는 흉내 봇. 실패하는 문제도 있어요."""

    async def _run_individual_question(self, question):
        for _ in range(question.n):
            cm.record_call("default", 0.01)
            await asyncio.sleep(0)
        if question.fail:
            raise RuntimeError("흉내 실패")
        return f"보고서 {question.id_of_post}"


def test_question_meters_split_calls_by_post_and_keep_results_and_errors():
    bot = _StubBot()
    by_post = cm.meter_questions(bot)
    questions = [
        SimpleNamespace(id_of_post=11, n=2, fail=False),
        SimpleNamespace(id_of_post=12, n=3, fail=True),
        SimpleNamespace(id_of_post=13, n=1, fail=False),
    ]

    async def main():
        return await asyncio.gather(*(bot._run_individual_question(q) for q in questions), return_exceptions=True)

    results = asyncio.run(main())
    assert results[0] == "보고서 11" and results[2] == "보고서 13"
    assert isinstance(results[1], RuntimeError)  # 오류도 그대로
    assert {post: meter.total_calls for post, meter in by_post.items()} == {11: 2, 12: 3, 13: 1}
    assert by_post[12].cost_usd == pytest.approx(0.03)  # 실패한 문제에 쓴 것도 남아요


def test_same_post_twice_adds_up_instead_of_overwriting():
    bot = _StubBot()
    by_post = cm.meter_questions(bot)
    asyncio.run(bot._run_individual_question(SimpleNamespace(id_of_post=21, n=2, fail=False)))
    asyncio.run(bot._run_individual_question(SimpleNamespace(id_of_post=21, n=3, fail=False)))
    assert by_post[21].total_calls == 5
    assert by_post[21].cost_usd == pytest.approx(0.05)


def test_backtest_refuses_the_same_post_twice_before_the_bot_runs():
    # 문제별 사용량은 글 번호로 나눠서, 같은 글이 두 번 있으면 어느 줄 것인지 알 수 없어요. 돈 쓰기 전에 멈춰요.
    records = bt.fixture_records()
    records.append(copy.deepcopy(records[0]))
    seen = []
    with pytest.raises(ValueError, match="900001"):
        bt.run_backtest(records, lambda qs: seen.extend(qs) or [], mode="test", question_set="x")
    assert seen == []


# ---- 건식 실행 (진짜 봇 흐름 + 가짜 AI) ---------------------------------------------------


@pytest.fixture(scope="module")
def dry_result():
    return dryrun.run_dryrun()


def test_dryrun_counts_ai_calls_for_each_question(dry_result):
    assert sorted(dry_result.question_usage) == FIXTURE_POSTS
    for post in FIXTURE_POSTS:
        usage = dry_result.question_usage[post]
        assert usage.calls == CALLS_PER_QUESTION, post
        assert usage.cost_usd == 0.0  # 가짜 AI


def test_dryrun_meter_misses_no_ai_call(dry_result):
    # 가짜 AI가 스스로 센 횟수(llm_calls)와 문제별 계량기 합이 같아야 해요. 빠진 호출이 없다는 뜻이에요.
    metered = sum(usage.total_calls for usage in dry_result.question_usage.values())
    assert metered == sum(dry_result.llm_calls.values()) == 4 * TOTAL_PER_QUESTION


@pytest.fixture(scope="module")
def priced_result():
    import bot.fake_llm

    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(bot.fake_llm, "fake_llms", priced_fake_llms)
        return dryrun.run_dryrun()


def test_cost_per_question_matches_the_templates_own_per_question_cost(priced_result):
    # 템플릿은 문제마다 따로 비용을 재요(report.price_estimate). 계량기 값이 그것과 같아야 문제별로 맞게 나뉜 거예요.
    by_post = {report.question.id_of_post: report for report in priced_result.reports}
    costs = {}
    for post in FIXTURE_POSTS:
        usage = priced_result.question_usage[post]
        assert usage.calls == CALLS_PER_QUESTION
        assert usage.cost_usd > 0
        assert usage.cost_usd == pytest.approx(by_post[post].price_estimate, rel=1e-9, abs=1e-12), post
        costs[post] = usage.cost_usd
    assert len({round(c, 9) for c in costs.values()}) == 4  # 문제마다 비용이 달라서 섞이면 드러나요
    # 문제별 합 = 실행 전체 비용(비용 상한 장치가 잰 값)
    assert sum(costs.values()) == pytest.approx(priced_result.cost_usd, rel=1e-9)


# ---- 채점 점수표 ----------------------------------------------------------------------


def _table(md: str, heading: str) -> list[dict[str, str]]:
    """마크다운 표를 머리줄 이름 → 칸 값 사전 목록으로 읽어요."""
    lines = md.split(heading, 1)[1].strip().splitlines()
    rows = [line for line in lines if line.startswith("|")]
    header = [cell.strip() for cell in rows[0].strip("|").split("|")]
    out = []
    for line in rows[2:]:
        cells = [cell.strip() for cell in line.strip("|").split("|")]
        out.append(dict(zip(header, cells)))
    return out


@pytest.fixture(scope="module")
def dry_backtest():
    return bt.run_backtest(bt.fixture_records(), bt.dryrun_forecaster, mode="dryrun", question_set="가짜 문제 4개")


def test_dry_run_score_table_has_ai_call_and_cost_columns(dry_backtest):
    md = bt.format_markdown(dry_backtest)
    rows = _table(md, "## 문제별 점수")
    assert [row["글 번호"] for row in rows] == [str(p) for p in FIXTURE_POSTS]
    for row in rows:
        assert row["AI 호출"] == str(TOTAL_PER_QUESTION)  # 지금 설정이면 18
        assert row["추정 비용"] == "$0.0000"


def test_dry_run_summary_line_shows_totals_by_purpose(dry_backtest):
    md = bt.format_markdown(dry_backtest)
    line = next(line for line in md.splitlines() if line.startswith("- AI 사용:"))
    total = 4 * TOTAL_PER_QUESTION
    assert f"호출 {total}번" in line
    assert f"문제당 평균 {TOTAL_PER_QUESTION:.1f}번" in line
    assert f"조사 {4 * CALLS_PER_QUESTION['researcher']}" in line
    assert f"요약 {4 * CALLS_PER_QUESTION['summarizer']}" in line
    assert f"예측 {4 * CALLS_PER_QUESTION['default']}" in line
    assert f"답 해석 {4 * CALLS_PER_QUESTION['parser']}" in line
    assert "추정 비용 $0.0000" in line
    assert "가짜 AI라 비용이 0" in line
    assert "안 잡힌" not in line and "주의" not in line


def test_dry_run_score_json_has_usage(dry_backtest, tmp_path):
    bt.write_outputs(dry_backtest, tmp_path)
    data = json.loads((tmp_path / "scores.json").read_text(encoding="utf-8"))
    for row in data["rows"]:
        assert row["llm_calls"] == TOTAL_PER_QUESTION
        assert row["llm_calls_by_purpose"] == CALLS_PER_QUESTION
        assert row["cost_usd"] == 0.0
    usage = data["summary"]["llm_usage"]
    assert usage["calls"] == 4 * TOTAL_PER_QUESTION
    assert usage["calls_by_purpose"] == {k: 4 * v for k, v in CALLS_PER_QUESTION.items()}
    assert usage["cost_usd"] == 0.0
    assert usage["mean_calls_per_question"] == TOTAL_PER_QUESTION
    assert usage["unattributed_calls"] == 0
    assert usage["questions_without_usage"] == 0


# 점수는 이 파일에서 안 봐요. 채점이 되는 모양이기만 하면 돼요 (숫자형 201칸, 단계형 14칸, 위쪽 열림 0.05).
HAND_PREDICTIONS = {
    "binary": 0.8,
    "numeric": [0.0025 * i for i in range(101)] + [0.25 + 0.007 * i for i in range(1, 101)],
    "discrete": [0.0] + [k / 13 * 0.95 for k in range(1, 14)],
    "multiple_choice": {"Blue Party": 0.4, "Green Party": 0.3, "Orange Party": 0.2, "Other": 0.1},
}


def _hand_report(question):
    return SimpleNamespace(prediction=HAND_PREDICTIONS[question.question_type], errors=[])


def _usage(calls: dict[str, int], cost: float) -> cm.CallMeter:
    meter = cm.CallMeter()
    for purpose, n in calls.items():
        for _ in range(n):
            meter.add(purpose, 0.0)
    meter.cost_usd = cost
    return meter


HAND_CALLS = {"researcher": 1, "summarizer": 1, "default": 5, "parser": 10}


def _hand_batch_forecaster(*, fail_post=None, usage=None, unattributed=0, tracked=None):
    def forecaster(questions):
        reports = [
            RuntimeError("흉내 실패") if q.id_of_post == fail_post else _hand_report(q) for q in questions
        ]
        given = usage if usage is not None else {
            900001: _usage(HAND_CALLS, 0.10),
            900002: _usage(HAND_CALLS, 0.20),
            900003: _usage({"researcher": 1}, 0.03),  # 조사 뒤 요약 전에 실패한 문제라고 쳐요
            900004: _usage(HAND_CALLS, 0.40),
        }
        return bt.ForecastBatch(reports=reports, usage=given, unattributed_calls=unattributed, tracked_cost_usd=tracked)

    return forecaster


def test_hand_usage_totals_include_failed_questions():
    run = bt.run_backtest(bt.fixture_records(), _hand_batch_forecaster(fail_post=900003, tracked=0.73),
                          mode="test", question_set="손 계산")
    s = run.summary()["llm_usage"]
    # 호출: 17 + 17 + 1 + 17 = 52, 비용: 0.10 + 0.20 + 0.03 + 0.40 = 0.73 (실패한 문제 것도 넣어요)
    assert s["calls"] == 52
    assert s["calls_by_purpose"] == {"researcher": 4, "summarizer": 3, "default": 15, "parser": 30}
    assert s["cost_usd"] == pytest.approx(0.73)
    assert s["mean_calls_per_question"] == pytest.approx(13.0)  # 52 ÷ 4
    assert s["mean_cost_per_question"] == pytest.approx(0.1825)  # 0.73 ÷ 4
    md = bt.format_markdown(run)
    rows = {row["글 번호"]: row for row in _table(md, "## 문제별 점수")}
    assert rows["900003"]["상태"] == "예측 실패"
    assert rows["900003"]["AI 호출"] == "1"
    assert rows["900003"]["추정 비용"] == "$0.0300"
    assert rows["900004"]["AI 호출"] == "17"
    assert rows["900004"]["추정 비용"] == "$0.4000"
    line = next(line for line in md.splitlines() if line.startswith("- AI 사용:"))
    assert "호출 52번(문제당 평균 13.0번 · 조사 4, 요약 3, 예측 15, 답 해석 30)" in line
    assert "추정 비용 $0.7300(문제당 평균 $0.1825)" in line
    assert "가짜 AI" not in line  # 건식 실행이 아니면 그 말은 안 해요
    assert "주의" not in line  # 템플릿 비용 계산기 합과 같아요


def test_calls_outside_any_question_are_counted_and_shown():
    run = bt.run_backtest(bt.fixture_records(), _hand_batch_forecaster(unattributed=3), mode="test", question_set="x")
    s = run.summary()["llm_usage"]
    assert s["calls"] == 52 + 3
    assert s["mean_calls_per_question"] == pytest.approx(13.0)  # 문제당 평균에는 안 넣어요
    line = next(line for line in bt.format_markdown(run).splitlines() if line.startswith("- AI 사용:"))
    assert "호출 55번" in line
    assert "어느 문제에도 안 잡힌 호출 3번" in line


def test_dryrun_forecaster_reports_fake_ai_calls_the_meter_missed(monkeypatch):
    # 가짜 AI는 70번 불렸다고 세는데 문제별 계량기 합이 68번이면, 2번은 어느 문제에도 안 잡힌 거예요.
    questions = [bt.question_from_record(r) for r in bt.fixture_records()]
    usage = {post: _usage(HAND_CALLS, 0.0) for post in FIXTURE_POSTS}

    def run_dryrun(qs):
        return dryrun.DryrunResult(
            questions=list(qs),
            reports=[_hand_report(q) for q in qs],
            llm_calls={"default": 22, "researcher": 4, "summarizer": 4, "parser": 40},
            question_usage=usage,
            cost_usd=0.0,
        )

    monkeypatch.setattr(dryrun, "run_dryrun", run_dryrun)
    batch = bt.dryrun_forecaster(questions)
    assert batch.unattributed_calls == 2
    assert batch.usage is usage
    assert batch.tracked_cost_usd == 0.0


def test_cost_that_the_meter_missed_is_warned():
    # 템플릿 비용 계산기는 0.93달러를 쟀는데 계량기는 0.73달러: 계량기가 못 단 AI가 있다는 뜻이에요.
    run = bt.run_backtest(bt.fixture_records(), _hand_batch_forecaster(tracked=0.93), mode="test", question_set="x")
    line = next(line for line in bt.format_markdown(run).splitlines() if line.startswith("- AI 사용:"))
    assert "주의" in line and "$0.9300" in line


def test_question_without_usage_is_marked_unknown():
    usage = {900001: _usage(HAND_CALLS, 0.10), 900002: _usage(HAND_CALLS, 0.20), 900004: _usage(HAND_CALLS, 0.40)}
    run = bt.run_backtest(bt.fixture_records(), _hand_batch_forecaster(usage=usage), mode="test", question_set="x")
    md = bt.format_markdown(run)
    rows = {row["글 번호"]: row for row in _table(md, "## 문제별 점수")}
    assert rows["900003"]["AI 호출"] == "-" and rows["900003"]["추정 비용"] == "-"
    s = run.summary()["llm_usage"]
    assert s["questions_without_usage"] == 1
    assert s["calls"] == 51
    assert s["mean_calls_per_question"] == pytest.approx(17.0)  # 아는 3문제로만 평균
    line = next(line for line in md.splitlines() if line.startswith("- AI 사용:"))
    assert "사용량을 모르는 문제 1개" in line


def test_forecaster_that_gives_no_usage_still_works():
    # 사용량을 안 알려 주는 봇(그냥 예측 목록)도 채점은 돼요. 칸은 '-'예요.
    run = bt.run_backtest(bt.fixture_records(), lambda qs: [_hand_report(q) for q in qs], mode="test", question_set="x")
    assert run.summary()["llm_usage"] is None
    md = bt.format_markdown(run)
    assert all(row["AI 호출"] == "-" and row["추정 비용"] == "-" for row in _table(md, "## 문제별 점수"))
    assert "- AI 사용: 이 봇은 AI 호출 수와 비용을 알려 주지 않았어요." in md


def test_priced_dry_run_backtest_rows_match_template_costs():
    import bot.fake_llm

    seen = {}

    def forecaster(questions):
        batch = bt.dryrun_forecaster(questions)
        seen["batch"] = batch
        return batch

    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(bot.fake_llm, "fake_llms", priced_fake_llms)
        run = bt.run_backtest(bt.fixture_records(), forecaster, mode="dryrun", question_set="x")
    reports = {r.question.id_of_post: r for r in seen["batch"].reports}
    for row in run.rows:
        assert row.llm_calls == TOTAL_PER_QUESTION
        assert row.cost_usd == pytest.approx(reports[row.post_id].price_estimate, rel=1e-9)
    s = run.summary()["llm_usage"]
    assert s["cost_usd"] == pytest.approx(seen["batch"].tracked_cost_usd, rel=1e-9)
    line = next(line for line in bt.format_markdown(run).splitlines() if line.startswith("- AI 사용:"))
    assert "주의" not in line
