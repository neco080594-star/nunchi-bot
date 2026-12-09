"""오늘 날짜와 마감까지 남은 기간 시험 (F022).

설계서 4장 '문제 읽기'와 템플릿 예측 부탁 글의 (a) '결과가 알려지기까지 남은 시간'을 봇이 스스로 셈하지 않게,
오늘 날짜와 남은 일수를 부탁 글에 적어 줘요. 지난 시험 실행에서 봇이 '마감 날짜를 모른다'고 적은 적이 있어요
(45517, 리뷰어 12-09). 조사 부탁 글에는 오늘 날짜도 없었어요.

정한 규칙 (bot/question_context.py `time_left_context`, bot/leak_guard.py `prompt_now`):
- 덩어리 모양:
    Time left, counted from today (YYYY-MM-DD UTC):
    - Until forecasting closes: ...
    - Until scheduled resolution: ...
- '지금'은 prompt_now: 기준 날짜(채점)가 있으면 기준 날짜 바로 앞 순간, 없으면(실전) 진짜 지금(UTC).
  '오늘'은 그 '지금'의 날짜(UTC)라서 예측 부탁 글의 'Today is ...'(prompt_today)와 늘 같아요.
- 남은 기간 글자:
    48시간 미만: 'D.D days (H hours)', 1시간 미만이면 'D.D days (M minutes)'
    2일 이상 60일 미만: 'N days' (N은 버림)
    60일 이상 730일 미만: 'N days (about M.M months)' (한 달 = 365.25/12일)
    730일 이상: 'N days (about Y.Y years)' (한 해 = 365.25일)
    이미 지났으면: 'already passed ... ago'
    날짜가 없으면: '(not given)'
- 새 정보는 없어요: 이미 부탁 글에 있는 날짜(F021)와 오늘(F088)로 뺄셈만 해요. 정답·실제 해결 시각은 안 써요(9조).
- 조사 부탁 글 1개와 예측 부탁 글 4가지(예/아니오, 객관식, 숫자·단계형, 날짜)에 문제 덩어리 바로 뒤로 한 번씩.

기대값은 손으로 셈한 값이에요(계산 도구로 따로 확인). 코드로 기대값을 만들지 않아요.
"""
from __future__ import annotations

import asyncio
import math
import re
from datetime import datetime, timedelta, timezone

import pytest
from forecasting_tools import BinaryQuestion, DateQuestion, MultipleChoiceQuestion, NumericQuestion

import main as bot_main
from backtest import run as bt
from bot import dryrun, leak_guard
from bot.fake_llm import fake_llms
from bot.fixtures import FIXTURE_KINDS, load_fixture_question
from bot.question_context import question_context, time_left_context

UTC = timezone.utc
NOW = datetime(2026, 12, 9, 15, 0, tzinfo=UTC)
HEADER = re.compile(r"Time left, counted from today \((\d{4}-\d{2}-\d{2}) UTC\):")
TODAY_LINE = re.compile(r"Today is (\d{4}-\d{2}-\d{2})\.")


def make_question(close=None, resolve=None, **changes) -> DateQuestion:
    fields = dict(
        question_text="When will the fictional Nunchiville ferry return?",
        background_info="The fictional ferry stopped in 2026.",
        resolution_criteria="Resolves on the first regular sailing.",
        fine_print="Test sailings do not count.",
        upper_bound=datetime(2031, 1, 1, tzinfo=UTC),
        lower_bound=datetime(2027, 1, 1, tzinfo=UTC),
        open_upper_bound=True,
        open_lower_bound=False,
        open_time=datetime(2026, 12, 1, tzinfo=UTC),
        close_time=close,
        scheduled_resolution_time=resolve,
    )
    fields.update(changes)
    return DateQuestion(**fields)


def lines_of(question, now=NOW) -> dict[str, str]:
    block = time_left_context(question, now=now).splitlines()
    return {
        "close": block[1].removeprefix("- Until forecasting closes: "),
        "resolve": block[2].removeprefix("- Until scheduled resolution: "),
    }


# ---- 덩어리 모양 (손 계산) ---------------------------------------------------------------------


def test_block_for_the_binary_fake_question_by_hand():
    # 가짜 예/아니오 문제: 마감 2029-12-01 00:00, 해결 예정 2030-01-01 00:00 (UTC)
    # 2026-12-09 15:00부터: 마감까지 1087.375일(약 2.98년), 해결까지 1118.375일(약 3.06년)
    question = load_fixture_question("binary")
    assert time_left_context(question, now=NOW) == (
        "Time left, counted from today (2026-12-09 UTC):\n"
        "- Until forecasting closes: 1087 days (about 3.0 years)\n"
        "- Until scheduled resolution: 1118 days (about 3.1 years)"
    )


@pytest.mark.parametrize(
    "target, expected",
    [
        (datetime(2026, 12, 10, 8, 0, tzinfo=UTC), "0.7 days (17 hours)"),        # 17시간
        (datetime(2026, 12, 11, 12, 0, tzinfo=UTC), "1.9 days (45 hours)"),       # 45시간 = 1.875일
        (datetime(2026, 12, 11, 14, 0, tzinfo=UTC), "2.0 days (47 hours)"),       # 47시간 = 1.958일
        (datetime(2026, 12, 10, 8, 40, tzinfo=UTC), "0.7 days (18 hours)"),       # 17시간 40분 → 반올림 18
        (datetime(2026, 12, 9, 15, 25, tzinfo=UTC), "0.0 days (25 minutes)"),     # 25분
        (datetime(2026, 12, 9, 15, 0, tzinfo=UTC), "0.0 days (0 minutes)"),       # 바로 지금(채점 때 마감 순간)
        (datetime(2026, 12, 11, 15, 0, tzinfo=UTC), "2 days"),                    # 딱 48시간부터 일 단위
        (datetime(2026, 12, 12, 15, 0, tzinfo=UTC), "3 days"),
        (datetime(2027, 1, 1, 0, 0, tzinfo=UTC), "22 days"),                      # 22.375일 → 버림
        (datetime(2027, 2, 7, 12, 36, tzinfo=UTC), "59 days"),                    # 59.9일 → 버림
        (datetime(2027, 2, 7, 15, 0, tzinfo=UTC), "60 days (about 2.0 months)"),  # 60일부터 달
        (datetime(2027, 3, 19, 15, 0, tzinfo=UTC), "100 days (about 3.3 months)"),  # 100 ÷ 30.4375 = 3.29
        # 2028년 2월 29일이 끼어서 2026-12-09 → 2028-12-09는 731일이에요
        (datetime(2028, 12, 7, 15, 0, tzinfo=UTC), "729 days (about 24.0 months)"),  # 729 ÷ 30.4375 = 23.95
        (datetime(2028, 12, 8, 15, 0, tzinfo=UTC), "730 days (about 2.0 years)"),   # 730일부터 해
    ],
)
def test_time_left_wording(target, expected):
    assert lines_of(make_question(close=target, resolve=target)) == {"close": expected, "resolve": expected}


@pytest.mark.parametrize(
    "target, expected",
    [
        (datetime(2026, 12, 6, 13, 0, tzinfo=UTC), "already passed 3 days ago"),            # 3일 2시간 전
        (datetime(2026, 12, 9, 5, 0, tzinfo=UTC), "already passed 0.4 days (10 hours) ago"),  # 10시간 전
    ],
)
def test_a_date_in_the_past_says_already_passed(target, expected):
    # 실전에서도 해결 예정 시각이 지났는데 아직 해결 안 된 문제가 있어요.
    assert lines_of(make_question(close=target, resolve=target))["resolve"] == expected


def test_missing_dates_say_not_given():
    assert lines_of(make_question()) == {"close": "(not given)", "resolve": "(not given)"}


def test_times_without_a_zone_are_utc_and_other_zones_are_converted():
    # 시간대 없는 값은 UTC로 봐요(F021 _when과 같음). 한국 시각 12-10 17:00 = UTC 12-10 08:00 → 17시간
    kst = timezone(timedelta(hours=9))
    question = make_question(resolve=datetime(2026, 12, 10, 17, 0, tzinfo=kst))
    # 문제 모델은 만들 때 시간대 없는 값을 UTC로 바꿔 줘서, 만든 뒤에 넣어 시간대 없는 값 그대로 둬요.
    question.close_time = datetime(2026, 12, 10, 8, 0)
    assert question.close_time.tzinfo is None
    assert lines_of(question) == {"close": "0.7 days (17 hours)", "resolve": "0.7 days (17 hours)"}
    # 시험용 '지금'도 시간대가 없으면 UTC로 봐요.
    assert lines_of(question, now=datetime(2026, 12, 9, 15, 0)) == {
        "close": "0.7 days (17 hours)", "resolve": "0.7 days (17 hours)"}


def test_today_in_the_header_is_the_utc_date_of_now():
    # 한국 시각 12-10 07:00 = UTC 12-09 22:00 → 오늘은 12-09
    kst = timezone(timedelta(hours=9))
    block = time_left_context(make_question(), now=datetime(2026, 12, 10, 7, 0, tzinfo=kst))
    assert HEADER.findall(block) == ["2026-12-09"]


def test_answer_and_actual_resolution_time_are_never_used():
    question = load_fixture_question("binary")
    question.resolution_string = "SECRET_ANSWER_7319"
    question.actual_resolution_time = datetime(2026, 12, 20, tzinfo=UTC)  # 실제 해결이 11일 뒤라는 걸 쓰면 안 돼요
    block = time_left_context(question, now=NOW)
    assert "SECRET_ANSWER_7319" not in block
    assert "10 days" not in block and "11 days" not in block
    assert "1118 days" in block


def test_block_has_no_indented_lines_and_no_none():
    # clean_indents가 줄 앞 공백을 지우니 들여쓰기 없는 줄만 써요(F021과 같음).
    block = time_left_context(make_question(), now=NOW)
    assert all(line == line.lstrip() for line in block.splitlines())
    assert "None" not in block


# ---- '지금'은 prompt_now: 채점이면 기준 날짜 바로 앞, 실전이면 진짜 지금 --------------------------------


def test_prompt_now_with_a_cutoff_is_just_before_the_cutoff():
    question = load_fixture_question("binary")
    leak_guard.set_research_cutoff(question, "2026-10-01T00:00:00Z")
    assert leak_guard.prompt_now(question) == datetime(2026, 9, 30, 23, 59, 59, 999999, tzinfo=UTC)


def test_prompt_now_without_a_cutoff_is_the_real_now_in_utc():
    before = datetime.now(UTC)
    now = leak_guard.prompt_now(load_fixture_question("binary"))
    after = datetime.now(UTC)
    assert now.utcoffset() == timedelta(0)
    assert before <= now <= after


def test_prompt_today_is_the_date_of_prompt_now():
    question = load_fixture_question("binary")
    leak_guard.set_research_cutoff(question, "2026-08-21T08:59:59+09:00")
    assert leak_guard.prompt_today(question) == "2026-08-20"
    assert leak_guard.prompt_now(question).strftime("%Y-%m-%d") == "2026-08-20"


def test_default_now_with_a_cutoff_counts_from_the_cutoff_by_hand():
    # 기준 2026-10-01 00:00 → 지금 09-30 23:59:59.999999. 마감 2029-12-01까지 1157일(+1µs, 약 3.17년),
    # 해결 2030-01-01까지 1188일(약 3.25년)
    question = load_fixture_question("binary")
    leak_guard.set_research_cutoff(question, "2026-10-01T00:00:00Z")
    assert time_left_context(question) == (
        "Time left, counted from today (2026-09-30 UTC):\n"
        "- Until forecasting closes: 1157 days (about 3.2 years)\n"
        "- Until scheduled resolution: 1188 days (about 3.3 years)"
    )


def test_default_now_without_a_cutoff_counts_from_the_real_now():
    question = load_fixture_question("binary")
    before = datetime.now(UTC)
    block = time_left_context(question)
    after = datetime.now(UTC)
    assert HEADER.findall(block)[0] in {before.strftime("%Y-%m-%d"), after.strftime("%Y-%m-%d")}
    shown = int(re.search(r"Until forecasting closes: (\d+) days", block).group(1))
    close = datetime(2029, 12, 1, tzinfo=UTC)
    allowed = {math.floor((close - moment).total_seconds() / 86400) for moment in (before, after)}
    assert shown in allowed


# ---- 부탁 글(프롬프트) 안에 ------------------------------------------------------------------------


class _Captured(Exception):
    pass


def capture_forecast_prompt(question) -> str:
    bot = bot_main.build_bot("test_questions", fake_llms())
    seen: list[str] = []

    async def grab(_question, prompt):
        seen.append(prompt)
        raise _Captured

    for name in ("_binary_prompt_to_forecast", "_multiple_choice_prompt_to_forecast",
                 "_numeric_prompt_to_forecast", "_date_prompt_to_forecast"):
        setattr(bot, name, grab)
    if isinstance(question, BinaryQuestion):
        forecast = bot._run_forecast_on_binary
    elif isinstance(question, MultipleChoiceQuestion):
        forecast = bot._run_forecast_on_multiple_choice
    elif isinstance(question, NumericQuestion):
        forecast = bot._run_forecast_on_numeric
    elif isinstance(question, DateQuestion):
        forecast = bot._run_forecast_on_date
    else:
        raise AssertionError(f"시험하지 않는 유형: {type(question)}")
    with pytest.raises(_Captured):
        asyncio.run(forecast(question, "RESEARCH_PLACEHOLDER"))
    assert len(seen) == 1
    return seen[0]


def research_prompt(question) -> str:
    return bot_main.FallTemplateBot2026._get_research_prompt(question, fake_llms()["researcher"])


ALL_KINDS = (*FIXTURE_KINDS, "date")


def question_with_cutoff(kind: str):
    question = (make_question(close=datetime(2029, 12, 1, tzinfo=UTC), resolve=datetime(2030, 1, 1, tzinfo=UTC))
                if kind == "date" else load_fixture_question(kind))
    leak_guard.set_research_cutoff(question, "2026-10-01T00:00:00Z")
    return question


@pytest.mark.parametrize("kind", ALL_KINDS)
def test_forecast_prompt_has_the_time_block_once_right_after_the_question(kind):
    question = question_with_cutoff(kind)  # 기준 날짜가 있으면 '지금'이 고정이라 글자 그대로 비교해요
    prompt = capture_forecast_prompt(question)
    block = time_left_context(question)
    assert prompt.count(block) == 1
    assert prompt.count("Time left, counted from today") == 1
    assert question_context(question) + "\n\n" + block in prompt


@pytest.mark.parametrize("kind", ALL_KINDS)
def test_research_prompt_has_the_time_block_once_right_after_the_question(kind):
    # 템플릿 조사 부탁 글에는 오늘 날짜가 아예 없었어요.
    question = question_with_cutoff(kind)
    prompt = research_prompt(question)
    block = time_left_context(question)
    assert prompt.count(block) == 1
    assert question_context(question) + "\n\n" + block in prompt


@pytest.mark.parametrize("kind", ALL_KINDS)
def test_today_in_the_block_matches_today_is_in_the_forecast_prompt(kind):
    # 실전(기준 날짜 없음): 두 '오늘'이 같은 함수(prompt_now)에서 나와요.
    question = make_question(close=datetime(2029, 12, 1, tzinfo=UTC)) if kind == "date" else load_fixture_question(kind)
    prompt = capture_forecast_prompt(question)
    assert HEADER.findall(prompt) == TODAY_LINE.findall(prompt)
    assert len(HEADER.findall(prompt)) == 1


# ---- 건식 실행(진짜 봇 흐름 + 가짜 AI) -------------------------------------------------------------


def test_dryrun_every_research_and_forecast_prompt_has_today_and_days_left():
    result = dryrun.run_dryrun()
    assert result.ok
    for question in result.questions:
        for purpose in ("researcher", "default"):
            mine = [p for p in result.llm_prompts[purpose] if question.question_text in p]
            assert mine, f"{question.id_of_post}: {purpose} 부탁 글이 없어요"
            for prompt in mine:
                assert len(HEADER.findall(prompt)) == 1
                assert re.search(r"- Until forecasting closes: \d+ days", prompt)
                assert re.search(r"- Until scheduled resolution: \d+ days", prompt)


# 지난 문제 건식 채점(F088 시험과 같은 가짜 지난 문제 4개). 손 계산:
#   900001 기준=마감 10-01 00:00, 해결 10-05 12:00 → 마감까지 0분, 해결까지 4.5일
#   900002 기준=마감 09-15 14:30, 해결 09-20 00:00 → 0분, 4.40일
#   900003 해결 07-20 06:00이 마감 08-01보다 일러 기준=해결 → 마감까지 11.75일, 해결까지 0분
#   900004 마감 08-20 23:59:59 UTC, 해결 08-25 00:00 → 0분, 4일 1초
EXPECTED_BACKTEST = {
    900001: ("2026-09-30", "0.0 days (0 minutes)", "4 days"),
    900002: ("2026-09-15", "0.0 days (0 minutes)", "4 days"),
    900003: ("2026-07-20", "11 days", "0.0 days (0 minutes)"),
    900004: ("2026-08-20", "0.0 days (0 minutes)", "4 days"),
}


def test_backtest_prompts_count_from_the_cutoff_day_by_hand():
    from test_today_cutoff import closed_records  # F088 시험의 가짜 지난 문제 4개 그대로

    seen: dict = {}

    def recorder(questions):
        seen["result"] = dryrun.run_dryrun(questions)
        return seen["result"].reports

    run = bt.run_backtest(closed_records(), recorder, mode="dryrun", question_set="지난 가짜 문제 4개")
    assert [row.status for row in run.rows] == [bt.SCORED] * 4
    result = seen["result"]
    for question in result.questions:
        today, close, resolve = EXPECTED_BACKTEST[question.id_of_post]
        block = (f"Time left, counted from today ({today} UTC):\n"
                 f"- Until forecasting closes: {close}\n"
                 f"- Until scheduled resolution: {resolve}")
        for purpose in ("researcher", "default"):
            mine = [p for p in result.llm_prompts[purpose] if question.question_text in p]
            assert mine
            for prompt in mine:
                assert block in prompt, f"{question.id_of_post} {purpose}"
