"""'문제가 이미 해결됐다고 가정하지 말 것' 지시 시험 (F023).

왜 필요한가:
- 템플릿은 예/아니오 예측 부탁 글에만 'The resolution criteria above have not yet been satisfied.'가 있었어요.
  객관식·숫자·단계형·날짜 예측 부탁 글과 조사 부탁 글에는 아무 말이 없었어요.
- 답 해석(parser) 부탁 글은 '이미 해결된 것으로 보는 글'이면 답을 꺼내지 말라고 해요(main.py
  _create_resolved_question_parsing_message). 그래서 예측 글이 '이미 정해졌다'고 쓰면 그 문제는 실패해요.
- 과거 문제 채점에서 AI가 결과를 기억하고 '이미 끝났다'고 쓰면 미래 엿보기예요(운영 규칙 9조).

정한 규칙 (bot/question_context.py `not_resolved_notice`):
- 공통 두 문장(조사·예측 모두):
    This question is still open and has not resolved yet. Do not assume it has already resolved,
    even if you think you remember the outcome or a date in it seems to have passed.
- 조사 부탁 글은 뒤에 'Report its current status as of today, and say plainly when you cannot confirm it.'
- 예측 부탁 글은 뒤에 'If the evidence says the outcome is already almost certain, show that in your forecast
  instead of treating the question as decided.' (거의 확실하면 확률로 보이고, '이미 정해짐'으로 쓰지 않게요)
- 자리: 남은 기간 덩어리(F022) 바로 뒤, 빈 줄 하나 띄고 한 번. 조사 1개와 예측 4가지(예/아니오·객관식·
  숫자·단계형·날짜) 모두. 예/아니오의 템플릿 문장은 그대로 둬요.
- 한 줄, 숫자 없음(날짜·정답 같은 새 정보가 안 들어가요). 채점이든 실전이든 같은 글이에요.

기대 글은 손으로 적은 글이에요. 코드로 기대값을 만들지 않아요.
"""
from __future__ import annotations

from datetime import datetime, timezone

import pytest

from backtest import run as bt
from bot import dryrun
from bot.fixtures import load_fixture_question
from bot.question_context import not_resolved_notice, question_context, time_left_context
from test_time_left import ALL_KINDS, capture_forecast_prompt, make_question, question_with_cutoff, research_prompt

UTC = timezone.utc

CORE = (
    "This question is still open and has not resolved yet. "
    "Do not assume it has already resolved, even if you think you remember the outcome "
    "or a date in it seems to have passed."
)
RESEARCH_TAIL = "Report its current status as of today, and say plainly when you cannot confirm it."
FORECAST_TAIL = (
    "If the evidence says the outcome is already almost certain, show that in your forecast "
    "instead of treating the question as decided."
)
RESEARCH_NOTICE = CORE + " " + RESEARCH_TAIL
FORECAST_NOTICE = CORE + " " + FORECAST_TAIL
TEMPLATE_BINARY_LINE = "The resolution criteria above have not yet been satisfied."


# ---- 글 자체 -----------------------------------------------------------------------------------


def test_research_notice_wording():
    assert not_resolved_notice("research") == RESEARCH_NOTICE


def test_forecast_notice_wording():
    assert not_resolved_notice("forecast") == FORECAST_NOTICE


@pytest.mark.parametrize("purpose", ["", "Research", "parser", "summary", None])
def test_unknown_purpose_is_refused(purpose):
    # 오타로 엉뚱한 글이 들어가거나 빈 글이 되지 않게 멈춰요.
    with pytest.raises(ValueError):
        not_resolved_notice(purpose)


@pytest.mark.parametrize("purpose", ["research", "forecast"])
def test_notice_is_one_plain_line_without_digits(purpose):
    notice = not_resolved_notice(purpose)
    assert "\n" not in notice
    assert notice == notice.strip()
    # 숫자가 없으면 날짜·정답 같은 새 정보가 들어갈 수 없어요(9조).
    assert not any(ch.isdigit() for ch in notice)
    assert "None" not in notice


# ---- 부탁 글(프롬프트) 안에: 채점(기준 날짜 있음) ----------------------------------------------------


@pytest.mark.parametrize("kind", ALL_KINDS)
def test_forecast_prompt_has_the_forecast_notice_once_right_after_the_time_block(kind):
    question = question_with_cutoff(kind)
    prompt = capture_forecast_prompt(question)
    assert prompt.count(CORE) == 1
    assert prompt.count(FORECAST_NOTICE) == 1
    assert RESEARCH_TAIL not in prompt
    assert question_context(question) + "\n\n" + time_left_context(question) + "\n\n" + FORECAST_NOTICE in prompt


@pytest.mark.parametrize("kind", ALL_KINDS)
def test_research_prompt_has_the_research_notice_once_right_after_the_time_block(kind):
    question = question_with_cutoff(kind)
    prompt = research_prompt(question)
    assert prompt.count(CORE) == 1
    assert prompt.count(RESEARCH_NOTICE) == 1
    assert FORECAST_TAIL not in prompt
    assert question_context(question) + "\n\n" + time_left_context(question) + "\n\n" + RESEARCH_NOTICE in prompt


# ---- 부탁 글 안에: 실전(기준 날짜 없음) -------------------------------------------------------------


def live_question(kind: str):
    if kind == "date":
        return make_question(close=datetime(2029, 12, 1, tzinfo=UTC), resolve=datetime(2030, 1, 1, tzinfo=UTC))
    return load_fixture_question(kind)


@pytest.mark.parametrize("kind", ALL_KINDS)
def test_live_forecast_prompt_has_the_same_notice_once(kind):
    prompt = capture_forecast_prompt(live_question(kind))
    assert prompt.count(FORECAST_NOTICE) == 1
    assert prompt.count(CORE) == 1


@pytest.mark.parametrize("kind", ALL_KINDS)
def test_live_research_prompt_has_the_same_notice_once(kind):
    prompt = research_prompt(live_question(kind))
    assert prompt.count(RESEARCH_NOTICE) == 1
    assert prompt.count(CORE) == 1


def test_binary_prompt_keeps_the_template_line_once_after_the_notice():
    prompt = capture_forecast_prompt(live_question("binary"))
    assert prompt.count(TEMPLATE_BINARY_LINE) == 1
    assert prompt.index(FORECAST_NOTICE) < prompt.index(TEMPLATE_BINARY_LINE)


@pytest.mark.parametrize("kind", ["multiple_choice", "numeric", "discrete", "date"])
def test_template_binary_line_is_not_copied_to_other_kinds(kind):
    # 객관식·숫자·날짜에 '기준이 아직 충족 안 됨'을 단정하지 않아요(그 유형엔 '충족'이 없어요).
    assert TEMPLATE_BINARY_LINE not in capture_forecast_prompt(live_question(kind))


# ---- 건식 실행(진짜 봇 흐름 + 가짜 AI) -------------------------------------------------------------


def test_dryrun_every_research_and_forecast_prompt_has_its_notice_once():
    result = dryrun.run_dryrun()
    assert result.ok
    seen = {"researcher": 0, "default": 0}
    for question in result.questions:
        for purpose, notice in (("researcher", RESEARCH_NOTICE), ("default", FORECAST_NOTICE)):
            mine = [p for p in result.llm_prompts[purpose] if question.question_text in p]
            assert mine, f"{question.id_of_post}: {purpose} 부탁 글이 없어요"
            for prompt in mine:
                assert prompt.count(notice) == 1, f"{question.id_of_post} {purpose}"
                assert prompt.count(CORE) == 1
                seen[purpose] += 1
    # 모든 조사·예측 부탁 글이 문제 하나에 속하고, 빠진 것이 없어요.
    assert seen["researcher"] == len(result.llm_prompts["researcher"])
    assert seen["default"] == len(result.llm_prompts["default"])


def test_dryrun_parser_and_summary_prompts_do_not_get_the_notice():
    # 답 해석·요약은 예측 글을 다루는 일이라 이 지시가 필요 없어요(가짜 AI가 고르는 글자도 그대로).
    result = dryrun.run_dryrun()
    assert result.ok
    for purpose in ("parser", "summarizer"):
        for prompt in result.llm_prompts[purpose]:
            assert CORE not in prompt


def test_backtest_prompts_have_the_same_notice():
    from test_today_cutoff import closed_records  # F088 시험의 가짜 지난 문제 4개 그대로

    seen: dict = {}

    def recorder(questions):
        seen["result"] = dryrun.run_dryrun(questions)
        return seen["result"].reports

    run = bt.run_backtest(closed_records(), recorder, mode="dryrun", question_set="지난 가짜 문제 4개")
    assert [row.status for row in run.rows] == [bt.SCORED] * 4
    result = seen["result"]
    for question in result.questions:
        for purpose, notice in (("researcher", RESEARCH_NOTICE), ("default", FORECAST_NOTICE)):
            mine = [p for p in result.llm_prompts[purpose] if question.question_text in p]
            assert mine
            for prompt in mine:
                assert prompt.count(notice) == 1, f"{question.id_of_post} {purpose}"
