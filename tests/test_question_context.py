"""문제 읽기 시험 (F021).

설계서 4장 '문제 읽기': 제목, 배경, 해결 기준, 세부 조건, 마감·해결 날짜, 문제 유형을 하나의 문맥으로
정리해서, 빠진 항목 없이 프롬프트에 넣어요.

템플릿은 문제마다 칸을 따로 끼워 넣었고, 세 가지가 빠져 있었어요.
- 날짜(열린 날, 마감, 해결 예정)는 어느 부탁 글에도 없었어요.
- 조사 부탁 글에는 배경이 없었어요.
- 세부 조건이 비어 있으면(None) 부탁 글에 'None'이라는 글자가 그대로 들어갔어요.

정한 규칙 (bot/question_context.py `question_context`):
- 한 덩어리 글: 제목 → 유형 → 배경 → 해결 기준 → 세부 조건 → 날짜 순서.
- 날짜는 세계 표준시(UTC)로 'YYYY-MM-DD HH:MM UTC'. 없으면 '(not given)'.
- 빈 칸(None, 빈 글자, 공백만)은 '(none given)'.
- 정답, 실제 해결 시각, 실제 마감 시각, 다른 사람들 예측은 넣지 않아요(9조, 채점 때 정답이 새지 않게).
- 조사 부탁 1개와 예측 부탁 5가지(예/아니오, 객관식, 숫자, 단계형, 날짜)가 모두 이 덩어리를 그대로 써요.

기대값(날짜 글자, 유형 줄)은 가짜 문제 파일을 보고 손으로 적은 값이에요. 코드로 기대값을 만들지 않아요.
"""
from __future__ import annotations

import asyncio
from datetime import datetime, timedelta, timezone

import pytest
from forecasting_tools import BinaryQuestion, DateQuestion, MultipleChoiceQuestion, NumericQuestion

import main as bot_main
from bot import dryrun
from bot.fake_llm import fake_llms
from bot.fixtures import FIXTURE_KINDS, load_fixture_question
from bot.question_context import question_context

# 가짜 문제 파일(tests/fixtures/questions/*.json)을 보고 손으로 적은 값
EXPECTED_DATES = {
    "binary": ("2026-12-01 00:00 UTC", "2029-12-01 00:00 UTC", "2030-01-01 00:00 UTC"),
    "numeric": ("2026-12-01 00:00 UTC", "2029-12-31 00:00 UTC", "2030-03-01 00:00 UTC"),
    "discrete": ("2026-12-01 00:00 UTC", "2029-07-01 00:00 UTC", "2029-08-31 00:00 UTC"),
    "multiple_choice": ("2026-12-01 00:00 UTC", "2029-10-01 00:00 UTC", "2029-11-15 00:00 UTC"),
}
EXPECTED_TYPE_LINE = {
    "binary": "Question type: binary (yes/no)",
    "numeric": "Question type: numeric (a number on a continuous range)",
    "discrete": "Question type: discrete (a number from a fixed set of steps)",
    "multiple_choice": "Question type: multiple choice (a probability for each option)",
    "date": "Question type: date (when something will happen)",
}


def text_fields(question) -> dict[str, str]:
    return {
        "title": question.question_text,
        "background": question.background_info,
        "resolution criteria": question.resolution_criteria,
        "fine print": question.fine_print,
    }


def date_lines(kind: str) -> list[str]:
    opened, closes, resolves = EXPECTED_DATES[kind]
    return [
        f"- Question opened: {opened}",
        f"- Forecasting closes: {closes}",
        f"- Scheduled resolution: {resolves}",
    ]


def make_date_question(**changes) -> DateQuestion:
    """날짜형 가짜 문제(대회 가짜 문제 파일에는 날짜형이 없어서 여기서 만들어요)."""
    fields = dict(
        question_text="When will the fictional Nunchiville tram reopen?",
        background_info="The fictional tram closed for repairs in 2026.",
        resolution_criteria="Resolves on the first day of regular tram service.",
        fine_print="Test runs do not count.",
        upper_bound=datetime(2031, 1, 1, tzinfo=timezone.utc),
        lower_bound=datetime(2027, 1, 1, tzinfo=timezone.utc),
        open_upper_bound=True,
        open_lower_bound=False,
        open_time=datetime(2026, 12, 2, 6, 30, tzinfo=timezone.utc),
        close_time=datetime(2028, 2, 3, 4, 5, tzinfo=timezone.utc),
        scheduled_resolution_time=datetime(2031, 1, 1, 0, 0, tzinfo=timezone.utc),
    )
    fields.update(changes)
    return DateQuestion(**fields)


# ---- 문맥 덩어리 하나 -----------------------------------------------------------------------


@pytest.mark.parametrize("kind", FIXTURE_KINDS)
def test_context_has_every_text_field_of_the_fake_question(kind):
    question = load_fixture_question(kind)
    context = question_context(question)
    for name, value in text_fields(question).items():
        assert value and value.strip(), f"가짜 문제 {kind}의 {name} 칸이 비어 있어요(시험 준비 오류)"
        assert value.strip() in context, f"{kind}: {name}이(가) 문맥에 없어요"


@pytest.mark.parametrize("kind", FIXTURE_KINDS)
def test_context_has_open_close_and_resolution_dates(kind):
    context = question_context(load_fixture_question(kind))
    for line in date_lines(kind):
        assert line in context.splitlines()


@pytest.mark.parametrize("kind", FIXTURE_KINDS)
def test_context_names_the_question_type(kind):
    context = question_context(load_fixture_question(kind))
    assert EXPECTED_TYPE_LINE[kind] in context.splitlines()


def test_date_question_type_and_dates():
    context = question_context(make_date_question())
    lines = context.splitlines()
    assert EXPECTED_TYPE_LINE["date"] in lines
    assert "- Question opened: 2026-12-02 06:30 UTC" in lines
    assert "- Forecasting closes: 2028-02-03 04:05 UTC" in lines
    assert "- Scheduled resolution: 2031-01-01 00:00 UTC" in lines


def test_fields_come_in_one_block_in_reading_order():
    question = load_fixture_question("binary")
    context = question_context(question)
    places = [
        context.index(question.question_text.strip()),
        context.index(EXPECTED_TYPE_LINE["binary"]),
        context.index(question.background_info.strip()),
        context.index(question.resolution_criteria.strip()),
        context.index(question.fine_print.strip()),
        context.index("- Question opened:"),
        context.index("- Forecasting closes:"),
        context.index("- Scheduled resolution:"),
    ]
    assert places == sorted(places)
    # 덩어리 앞뒤에 빈 줄이 붙지 않아요(부탁 글 안에 그대로 끼워 넣어요)
    assert context == context.strip()


def test_times_in_other_time_zones_are_written_in_utc():
    kst = timezone(timedelta(hours=9))
    question = make_date_question(
        close_time=datetime(2028, 2, 3, 8, 59, tzinfo=kst),  # 한국 08:59 = 세계 표준시 전날 23:59
        open_time=datetime(2026, 12, 2, 0, 0, tzinfo=kst),
    )
    lines = question_context(question).splitlines()
    assert "- Forecasting closes: 2028-02-02 23:59 UTC" in lines
    assert "- Question opened: 2026-12-01 15:00 UTC" in lines


@pytest.mark.parametrize("blank", [None, "", "   \n  "])
def test_blank_fields_say_none_given_instead_of_none(blank):
    question = make_date_question(background_info=blank, fine_print=blank, resolution_criteria=blank)
    context = question_context(question)
    assert "None" not in context
    assert context.count("(none given)") == 3


def test_missing_dates_say_not_given():
    question = make_date_question(open_time=None, close_time=None, scheduled_resolution_time=None)
    lines = question_context(question).splitlines()
    assert "- Question opened: (not given)" in lines
    assert "- Forecasting closes: (not given)" in lines
    assert "- Scheduled resolution: (not given)" in lines
    assert "None" not in "\n".join(lines)


def test_answer_and_actual_times_and_crowd_forecast_never_enter_the_context():
    # 채점용 문제 객체에 정답이나 실제 해결 시각이 실수로 남아 있어도 봇에게 가지 않아요(9조).
    question = load_fixture_question("binary")
    question.resolution_string = "SECRET_ANSWER_7319"
    question.actual_resolution_time = datetime(2027, 3, 4, 5, 6, tzinfo=timezone.utc)
    question.community_prediction_at_access_time = 0.4321
    context = question_context(question)
    assert "SECRET_ANSWER_7319" not in context
    assert "2027-03-04" not in context
    assert "0.4321" not in context and "43.21" not in context


def test_leading_and_trailing_spaces_of_fields_are_trimmed():
    question = make_date_question(fine_print="\n\n  Test runs do not count.  \n")
    assert "\nTest runs do not count.\n" in question_context(question) + "\n"


# ---- 부탁 글(프롬프트) 안에 그대로 ------------------------------------------------------------


class _Captured(Exception):
    """예측 부탁 글을 받은 뒤 AI를 부르지 않고 멈추려고 던져요."""


def capture_forecast_prompt(question) -> str:
    """봇의 예측 함수가 만든 부탁 글을 AI에 보내기 직전에 잡아요(가짜 AI도 안 불러요)."""
    bot = bot_main.build_bot("test_questions", fake_llms())
    seen: list[str] = []

    async def grab(_question, prompt):
        seen.append(prompt)
        raise _Captured

    for name in (
        "_binary_prompt_to_forecast",
        "_multiple_choice_prompt_to_forecast",
        "_numeric_prompt_to_forecast",
        "_date_prompt_to_forecast",
    ):
        setattr(bot, name, grab)
    # 템플릿(ForecastBot._make_prediction)과 같은 순서로 유형에 맞는 예측 함수를 골라요.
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


ALL_KINDS = (*FIXTURE_KINDS, "date")


def question_of(kind: str):
    return make_date_question() if kind == "date" else load_fixture_question(kind)


@pytest.mark.parametrize("kind", ALL_KINDS)
def test_forecast_prompt_contains_the_whole_context_block(kind):
    question = question_of(kind)
    prompt = capture_forecast_prompt(question)
    context = question_context(question)
    assert context.startswith("Question: ")  # 빈 덩어리는 어디에나 '들어 있어서' 먼저 봐요
    assert context in prompt
    assert "- Forecasting closes: " in prompt  # 템플릿 부탁 글에는 날짜가 없었어요


@pytest.mark.parametrize("kind", ALL_KINDS)
def test_forecast_prompt_has_each_field_exactly_once(kind):
    # 문맥 덩어리를 넣고 옛 칸들을 그대로 두면 같은 글이 두 번 들어가요.
    question = question_of(kind)
    prompt = capture_forecast_prompt(question)
    for name, value in text_fields(question).items():
        assert prompt.count(value.strip()) == 1, f"{kind}: {name}이(가) {prompt.count(value.strip())}번 있어요"


@pytest.mark.parametrize("kind", ALL_KINDS)
def test_forecast_prompt_still_has_today_research_and_answer_format(kind):
    prompt = capture_forecast_prompt(question_of(kind))
    assert "RESEARCH_PLACEHOLDER" in prompt
    assert "Today is " in prompt
    assert "The last thing you write is your final" in prompt


def test_binary_prompt_keeps_the_template_note_that_criteria_are_not_yet_met():
    prompt = capture_forecast_prompt(load_fixture_question("binary"))
    assert "have not yet been satisfied" in prompt


def test_blank_fine_print_does_not_put_none_into_the_forecast_prompt():
    question = make_date_question(fine_print=None)
    prompt = capture_forecast_prompt(question)
    assert "\nNone\n" not in prompt
    assert "(none given)" in prompt


@pytest.mark.parametrize("kind", ALL_KINDS)
def test_research_prompt_contains_the_whole_context_block(kind):
    question = question_of(kind)
    researcher = fake_llms()["researcher"]
    prompt = bot_main.FallTemplateBot2026._get_research_prompt(question, researcher)
    context = question_context(question)
    assert context.startswith("Question: ")
    assert context in prompt
    # 템플릿 조사 부탁 글에는 배경과 날짜가 없었어요
    assert question.background_info.strip() in prompt
    assert "- Forecasting closes: " in prompt
    assert "You are an assistant to a superforecaster" in prompt


# ---- 건식 실행(진짜 봇 흐름 + 가짜 AI) 끝까지 ----------------------------------------------------


@pytest.fixture(scope="module")
def dry():
    result = dryrun.run_dryrun()
    assert result.ok, "건식 실행이 실패했어요"
    return result


def test_dryrun_every_research_and_forecast_prompt_has_its_question_context(dry):
    for question in dry.questions:
        context = question_context(question)
        assert context.startswith("Question: ")
        for purpose in ("researcher", "default"):
            mine = [p for p in dry.llm_prompts[purpose] if question.question_text in p]
            assert mine, f"{question.id_of_post}: {purpose} 부탁 글이 없어요"
            for prompt in mine:
                assert context in prompt


def test_dryrun_no_prompt_has_a_bare_none_line(dry):
    for prompts in dry.llm_prompts.values():
        for prompt in prompts:
            assert "\nNone\n" not in prompt
