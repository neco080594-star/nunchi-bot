"""과거 문제 채점 때 봇이 보는 '오늘' 시험 (F088).

예측 부탁 글에는 'Today is 2026-12-08.'처럼 오늘 날짜가 들어가요(main.py, 템플릿 그대로).
과거 문제로 채점할 때도 진짜 오늘이 들어가면, 봇은 '마감이 벌써 지났는데 소식이 없으니 아니오'처럼
풀 수 있어서 점수가 부풀어요(운영 규칙 9조: 마감 뒤 정보를 쓰지 않아요).

정한 규칙 (bot/leak_guard.py `prompt_today`):
- 문제에 기준 날짜(research_cutoff, 채점 실행기가 붙임)가 있으면 '오늘' = 기준 날짜 바로 앞 순간의 날짜(UTC).
  예측은 마감 전에 하는 거라서, 기준 날짜가 자정 딱(00:00 UTC)이면 전날이에요.
- 기준 날짜가 없으면(실전, 열린 문제) 진짜 오늘이에요. F022부터 남은 기간과 맞추려고 UTC 날짜예요
  (템플릿은 이 컴퓨터 시각이었는데 GitHub Actions 컴퓨터 시각이 UTC라 같은 값).
- 닫힌 문제라도 기준 날짜가 없으면 진짜 오늘을 써요(멈추지 않아요). 실전 조건부 문제의 부모 문제가
  이미 닫혀 있을 수 있어서, 여기서 멈추면 실전 동작이 바뀌어요. 닫힌 문제 막기는 조사 단계(F017)가 해요.

마감이 지난 가짜 문제는 수집 스크립트(backtest/collect.py make_record)가 만드는 모양 그대로 만들어요.
기대 날짜는 손으로 적은 값이에요. 코드로 기대값을 만들지 않아요.
"""
from __future__ import annotations

import asyncio
import re
from datetime import datetime, timezone
from pathlib import Path

import pytest
from forecasting_tools import DateQuestion
from forecasting_tools.data_models.questions import QuestionState

import main as bot_main
from backtest import collect
from backtest import run as bt
from bot import config, dryrun, leak_guard
from bot.fake_llm import fake_llms
from bot.fixtures import FIXTURE_KINDS, load_fixture_post_json, load_fixture_question

ROOT = Path(__file__).resolve().parent.parent

# 가짜 문제 4개를 '이미 해결된 지난 문제'로 바꿀 때 쓰는 마감·해결 시각과, 봇이 봐야 할 '오늘'(손으로 적음)
CLOSED = {
    # 마감이 자정 딱 → 예측은 그 전에 하니까 전날
    "binary": ("2026-10-01T00:00:00Z", "2026-10-05T12:00:00Z", "2026-09-30"),
    # 마감이 낮 → 그날
    "numeric": ("2026-09-15T14:30:00Z", "2026-09-20T00:00:00Z", "2026-09-15"),
    # 마감보다 일찍 해결 → 해결 시각이 기준 날짜(F017), 그날
    "discrete": ("2026-08-01T00:00:00Z", "2026-07-20T06:00:00Z", "2026-07-20"),
    # 한국 시각으로 적힌 마감 08-21 08:59:59 = 세계 표준시 08-20 23:59:59 → 08-20
    "multiple_choice": ("2026-08-21T08:59:59+09:00", "2026-08-25T00:00:00Z", "2026-08-20"),
}
EXPECTED_TODAY = {
    900001: "2026-09-30",
    900002: "2026-09-15",
    900003: "2026-07-20",
    900004: "2026-08-20",
}
TODAY_LINE = re.compile(r"Today is (\d{4}-\d{2}-\d{2})\.")


def real_today_strings() -> set[str]:
    """진짜 오늘 날짜 글자들 (이 컴퓨터 시각과 세계 표준시가 다를 수 있어서 둘 다)."""
    return {
        datetime.now().strftime("%Y-%m-%d"),
        datetime.now(timezone.utc).strftime("%Y-%m-%d"),
    }


def closed_records() -> list[dict]:
    """가짜 문제 4개를 해결된 지난 문제로 바꿔, 수집 스크립트와 같은 모양의 채점 기록으로 만들어요."""
    records = []
    for kind in FIXTURE_KINDS:
        post = load_fixture_post_json(kind)
        question = post["question"]
        close, resolve, _ = CLOSED[kind]
        for target in (post, question):
            target["status"] = "resolved"
            target["open_time"] = "2026-06-01T00:00:00Z"
            target["scheduled_close_time"] = close
            target["actual_close_time"] = close
            target["scheduled_resolve_time"] = resolve
            target["actual_resolve_time"] = resolve
        post["resolved"] = True
        question["cp_reveal_time"] = "2026-06-02T00:00:00Z"
        question["resolution"] = bt.FIXTURE_ANSWERS[kind]
        records.append(collect.make_record(post, "test"))
    return records


class _PromptRecorder:
    """봇 자리에 앉아 건식 실행(진짜 봇 흐름 + 가짜 AI)을 돌리고, AI가 받은 부탁 글을 모두 남겨요."""

    def __init__(self):
        self.result: dryrun.DryrunResult | None = None

    def __call__(self, questions):
        self.result = dryrun.run_dryrun(questions)
        return self.result.reports


@pytest.fixture(scope="module")
def backtest_run():
    before = real_today_strings()
    recorder = _PromptRecorder()
    run = bt.run_backtest(closed_records(), recorder, mode="dryrun", question_set="지난 가짜 문제 4개")
    return run, recorder.result, before | real_today_strings()


def _all_prompts(result) -> list[str]:
    return [prompt for prompts in result.llm_prompts.values() for prompt in prompts]


# ---- 지난 문제 건식 채점: 봇이 보는 '오늘' -------------------------------------------------------


def test_closed_questions_are_all_scored(backtest_run):
    run, result, _ = backtest_run
    assert result.network_attempts == []
    assert [row.status for row in run.rows] == [bt.SCORED] * 4


def test_record_shape_is_a_closed_question_from_the_collector(backtest_run):
    # 수집 스크립트 모양: 봇에게 주는 원문은 '닫힘'이고 정답이 없어요.
    _, result, _ = backtest_run
    for question in result.questions:
        assert question.state == QuestionState.CLOSED
        assert question.resolution_string is None


def test_every_forecast_prompt_says_today_is_the_cutoff_day(backtest_run):
    _, result, _ = backtest_run
    forecast_prompts = result.llm_prompts["default"]
    for question in result.questions:
        mine = [p for p in forecast_prompts if question.question_text in p]
        # 예측 5번 모두 그 문제의 기준 날짜를 '오늘'로 봐요
        assert len(mine) == config.PREDICTIONS_PER_RESEARCH_REPORT
        for prompt in mine:
            assert TODAY_LINE.findall(prompt) == [EXPECTED_TODAY[question.id_of_post]]


def test_no_prompt_anywhere_has_the_real_today(backtest_run):
    # 조사·요약·예측·답 해석 부탁 글 모두에서 진짜 오늘 날짜가 없어야 해요.
    _, result, real_today = backtest_run
    prompts = _all_prompts(result)
    assert len(prompts) > 0
    for prompt in prompts:
        for today in real_today:
            assert today not in prompt


def test_the_only_today_lines_are_the_cutoff_days(backtest_run):
    _, result, _ = backtest_run
    seen = {day for prompt in _all_prompts(result) for day in TODAY_LINE.findall(prompt)}
    assert seen == set(EXPECTED_TODAY.values())


def test_scorecard_says_the_bot_sees_the_cutoff_day_as_today(backtest_run):
    run, _, _ = backtest_run
    text = bt.format_markdown(run)
    assert "'오늘'" in text


# ---- 실전(열린 문제)은 그대로 ---------------------------------------------------------------------


def test_live_forecast_prompts_keep_the_real_today():
    before = real_today_strings()
    result = dryrun.run_dryrun()  # 가짜 문제 4개, 열린 문제, 기준 날짜 없음
    allowed = before | real_today_strings()
    days = [day for prompt in result.llm_prompts["default"] for day in TODAY_LINE.findall(prompt)]
    assert len(days) == 4 * config.PREDICTIONS_PER_RESEARCH_REPORT
    assert set(days) <= allowed


# ---- 예측 부탁 글 네 가지(예/아니오·객관식·숫자·날짜)가 모두 같은 '오늘'을 써요 ------------------------


def _date_question() -> DateQuestion:
    # 가짜 문제 묶음에 날짜형이 없어서 여기서 만들어요. 템플릿 실전에는 날짜형도 나와요.
    return DateQuestion(
        question_text="When will the fictional Nunchiville tram open?",
        page_url="https://example.org/questions/900099",
        id_of_question=900099,
        id_of_post=900099,
        lower_bound=datetime(2027, 1, 1, tzinfo=timezone.utc),
        upper_bound=datetime(2032, 1, 1, tzinfo=timezone.utc),
        open_lower_bound=False,
        open_upper_bound=True,
    )


_BUILDERS = {
    "binary": ("_run_forecast_on_binary", "_binary_prompt_to_forecast"),
    "multiple_choice": ("_run_forecast_on_multiple_choice", "_multiple_choice_prompt_to_forecast"),
    "numeric": ("_run_forecast_on_numeric", "_numeric_prompt_to_forecast"),
    "date": ("_run_forecast_on_date", "_date_prompt_to_forecast"),
}


def _forecast_prompt(kind: str, question) -> str:
    """main.py가 만든 예측 부탁 글을 AI에게 보내기 직전에 붙잡아요."""
    bot = bot_main.build_bot("test_questions", fake_llms())
    bot.publish_reports_to_metaculus = False
    run_name, send_name = _BUILDERS[kind]
    caught: list[str] = []

    async def catch(question, prompt):
        caught.append(prompt)
        return "caught"

    setattr(bot, send_name, catch)
    asyncio.run(getattr(bot, run_name)(question, "research text"))
    assert len(caught) == 1
    return caught[0]


def _question(kind: str):
    return _date_question() if kind == "date" else load_fixture_question(kind)


@pytest.mark.parametrize("kind", list(_BUILDERS))
def test_each_forecast_prompt_uses_the_cutoff_day(kind):
    question = _question(kind)
    leak_guard.set_research_cutoff(question, "2026-10-01T00:00:00Z")
    prompt = _forecast_prompt(kind, question)
    assert TODAY_LINE.findall(prompt) == ["2026-09-30"]
    for today in real_today_strings():
        assert today not in prompt


@pytest.mark.parametrize("kind", list(_BUILDERS))
def test_each_forecast_prompt_keeps_the_real_today_without_cutoff(kind):
    before = real_today_strings()
    prompt = _forecast_prompt(kind, _question(kind))
    days = TODAY_LINE.findall(prompt)
    assert len(days) == 1
    assert days[0] in before | real_today_strings()


def test_every_today_line_in_main_uses_prompt_today():
    # 앞으로 '오늘'이 들어가는 부탁 글을 더할 때(F022 등)도 같은 함수를 써야 해요.
    lines = [line.strip() for line in (ROOT / "main.py").read_text(encoding="utf-8").splitlines()
             if "Today is" in line or "today is" in line.lower()]
    assert len(lines) >= 4
    for line in lines:
        assert "{prompt_today(question)}" in line, line


# ---- prompt_today 규칙 ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "cutoff, today",
    [
        ("2026-10-01T00:00:00Z", "2026-09-30"),  # 자정 딱 → 전날
        ("2026-10-01T00:00:01Z", "2026-10-01"),  # 자정 1초 뒤 → 그날
        ("2026-10-01T14:30:00Z", "2026-10-01"),  # 낮 → 그날
        ("2026-10-01T23:59:59Z", "2026-10-01"),
        ("2026-08-21T08:59:59+09:00", "2026-08-20"),  # 한국 시각 → 세계 표준시 날짜
        ("2026-03-01T00:00:00Z", "2026-02-28"),  # 달이 바뀌는 자정
        ("2027-01-01T00:00:00Z", "2026-12-31"),  # 해가 바뀌는 자정
    ],
)
def test_prompt_today_is_the_day_just_before_the_cutoff(cutoff, today):
    question = load_fixture_question("binary")
    leak_guard.set_research_cutoff(question, cutoff)
    assert leak_guard.prompt_today(question) == today


def test_prompt_today_reads_a_cutoff_written_with_an_offset():
    # 채점 실행기는 UTC 글자로 붙이지만, 다른 시간대 글자가 들어와도 세계 표준시 날짜로 읽어요.
    question = load_fixture_question("binary")
    question.custom_metadata[leak_guard.CUTOFF_KEY] = "2026-08-21T08:59:59+09:00"
    assert leak_guard.prompt_today(question) == "2026-08-20"


def test_prompt_today_without_cutoff_is_the_real_today():
    question = load_fixture_question("binary")  # 열린 문제, 기준 날짜 없음
    before = datetime.now().strftime("%Y-%m-%d")
    today = leak_guard.prompt_today(question)
    assert today in {before, datetime.now().strftime("%Y-%m-%d")}


def test_prompt_today_does_not_stop_a_closed_question_without_cutoff():
    # 실전 조건부 문제의 부모 문제는 이미 닫혀 있을 수 있어요. 여기서 멈추면 실전이 바뀌어요.
    question = load_fixture_question("binary")
    question.state = QuestionState.CLOSED
    before = datetime.now().strftime("%Y-%m-%d")
    assert leak_guard.prompt_today(question) in {before, datetime.now().strftime("%Y-%m-%d")}


@pytest.mark.parametrize("bad", ["2026-10-01T00:00:00", "2026-10-01", "soon"])
def test_prompt_today_refuses_an_unreadable_cutoff(bad):
    question = load_fixture_question("binary")
    question.custom_metadata[leak_guard.CUTOFF_KEY] = bad
    with pytest.raises(ValueError):
        leak_guard.prompt_today(question)
