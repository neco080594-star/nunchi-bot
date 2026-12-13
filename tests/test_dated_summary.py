"""날짜 붙은 조사 요약 (F026, bot/dated_summary.py).

F026 시험 조건: '요약문의 각 항목에 날짜가 있음'. 결과마다 날짜 줄이 붙은 검색 조사 글이면 요약은
'- [날짜] 소식 (주소)' 항목 목록이에요. 코드가 항목마다 날짜·주소를 조사 글 속 결과와 맞춰 보고, 어기면 한 번 더
묻고, 끝내 어기면 코드가 만든 날짜 목록을 써요. 그래서 요약 AI가 무엇을 쓰든 남는 요약의 항목은 모두 날짜가 있어요.

기대 글은 손으로 적었어요. 인터넷은 쓰지 않아요(가짜 AI, 가짜 Keenable 응답).
"""
from __future__ import annotations

import asyncio
import io
import json
import logging
import re
from datetime import date

import pytest
from forecasting_tools import GeneralLlm

import main as bot_main
from bot import comment as cm
from bot import config
from bot import dated_summary as ds
from bot import research_budget as rb
from bot.dryrun import block_network
from bot.fake_llm import FakeLlm, fake_answer, fake_llms
from bot.fixtures import FIXTURE_KINDS, load_fixture_question
from test_result_dates import TODAY, real_groups

RESEARCH = rb.render(
    [
        ("q1", [
            {"title": "Old poll", "url": "https://e.org/poll", "description": "Poll A 45%", "published_at": "2026-09-01T00:00:00Z"},
            {"title": "Fresh news", "url": "https://e.org/news", "description": "Event B", "published_at": "2026-12-10T08:00:00Z"},
        ]),
        ("q2", [
            {"title": "Data page", "url": "https://e.org/data", "description": "Table", "acquired_at": "2026-12-12T01:00:00Z"},
            {"title": "Mystery", "url": "https://e.org/mystery", "description": "No date here"},
            {"title": "Revised", "url": "https://e.org/rev", "description": "R", "updated_at": "2026-11-20"},
        ]),
    ],
    dates=True,
    today=TODAY,
)
RESULTS = ds.dated_results(RESEARCH)

GOOD = (
    "- [2026-12-10] Event B happened (https://e.org/news)\n"
    "- [fetched 2026-12-12] The data page shows a table (https://e.org/data)\n"
    "- [updated 2026-11-20] R was revised (https://e.org/rev)\n"
    "- [2026-09-01] Poll A had 45% ([Old poll](https://e.org/poll))"
)


class ScriptedLlm(GeneralLlm):
    """정해 둔 답을 차례로 내는 가짜 AI(답 대신 예외를 넣으면 그 예외를 일으켜요). 받은 부탁을 적어요."""

    def __init__(self, *answers) -> None:
        super().__init__(model="dryrun/scripted", allowed_tries=1)
        self.answers = list(answers)
        self.prompts: list[str] = []

    async def invoke(self, prompt, *args, **kwargs) -> str:  # type: ignore[override]
        self.prompts.append(prompt)
        answer = self.answers.pop(0)
        if isinstance(answer, BaseException):
            raise answer
        return answer


def run(llm, research=RESEARCH, **kwargs):
    return asyncio.run(ds.summarize("Will B happen?", research, llm, **kwargs))


# ---- 조사 글 읽기 ------------------------------------------------------------------------------------


def test_dated_results_by_hand():
    assert [(r.query_number, r.rank, r.url, r.dates.tag) for r in RESULTS] == [
        (1, 1, "https://e.org/poll", "2026-09-01"),
        (1, 2, "https://e.org/news", "2026-12-10"),
        (2, 1, "https://e.org/data", "fetched 2026-12-12"),
        (2, 2, "https://e.org/mystery", None),
        (2, 3, "https://e.org/rev", "updated 2026-11-20"),
    ]


def test_research_without_date_lines_is_not_dated():
    assert ds.dated_results(rb.render([("q", [{"title": "T", "url": "u", "description": "s"}])])) is None
    assert ds.dated_results("The AI wrote this research.") is None
    assert ds.dated_results("") is None
    assert ds.dated_results(None) is None


# ---- 부탁 글 ---------------------------------------------------------------------------------------


def test_prompt_has_the_question_the_rules_and_the_research_once():
    prompt = ds.summary_prompt("Will B happen?", RESEARCH)
    assert prompt.startswith(ds.SUMMARY_MARK + " The research tries to help answer the following question:\nWill B happen?\n")
    assert prompt.endswith("The search results are:\n" + RESEARCH)
    assert prompt.count(RESEARCH) == 1
    assert f"at most {config.DATED_SUMMARY_MAX_ITEMS} bullet points" in prompt
    for rule in ("[YYYY-MM-DD]", "[updated YYYY-MM-DD]", "[fetched YYYY-MM-DD]", "'no date'",
                 "link in parentheses", "newest to oldest", "put [fetched ...] bullets last", "Do not answer the question", "no separate source list"):
        assert rule in prompt
    # 가짜 AI가 템플릿 요약 부탁으로 착각하지 않아요
    assert "Please summarize the following research" not in prompt


def test_retry_prompt_lists_the_problems():
    prompt = ds.retry_prompt("P", [f"problem {k}" for k in range(1, 8)])
    assert prompt == (
        "P\n\nYour last answer broke these rules:\n- problem 1\n- problem 2\n- problem 3\n- problem 4\n- problem 5\n"
        "- … and 2 more\nWrite the whole list again and follow every rule."
    )


# ---- 검사 (손으로) --------------------------------------------------------------------------------


def test_good_summary_has_no_problems():
    assert ds.check_summary(GOOD, RESULTS) == []
    assert len(ds.summary_items(GOOD)) == 4 and ds.undated_items(GOOD) == []
    # 다른 목록 표시·굵은 날짜·빈 줄도 괜찮아요
    other = "1. **[2026-12-10]** Event B (https://e.org/news)\n\n* [2026-09-01]: Poll (https://e.org/poll/)"
    assert ds.check_summary(other, RESULTS) == []


@pytest.mark.parametrize(
    "summary, problem",
    [
        ("", "There are no bullets."),
        ("Here is the list:\n- [2026-12-10] Event B (https://e.org/news)",
         "Line 1 is not a bullet starting with '- ': 'Here is the list:'"),
        ("- Event B happened (https://e.org/news)",
         "Bullet on line 1 does not start with a date in square brackets: 'Event B happened (https://e.org/news)'"),
        ("- Event B [2026-12-10] (https://e.org/news)",
         "Bullet on line 1 does not start with a date in square brackets: 'Event B [2026-12-10] (https://e.org/news)'"),
        ("- [2026-02-30] Event B (https://e.org/news)",
         "Bullet on line 1 does not start with a date in square brackets: '[2026-02-30] Event B (https://e.org/news)'"),
        ("- [2026-12-10] Event B (https://other.org/x)", "Bullet on line 1 has no link copied from the search results."),
        ("- [2026-12-11] Event B (https://e.org/news)",
         "Bullet on line 1 says [2026-12-11] but the result it links to is dated 2026-12-10."),
        # 가져온 날짜만 있는 결과는 'fetched'를 붙여야 해요(글이 쓰인 날이 아니라서)
        ("- [2026-12-12] Table (https://e.org/data)",
         "Bullet on line 1 says [2026-12-12] but the result it links to is dated fetched 2026-12-12."),
        ("- [fetched 2026-12-10] Event B (https://e.org/news)",
         "Bullet on line 1 says [fetched 2026-12-10] but the result it links to is dated 2026-12-10."),
        # 날짜 없는 결과는 쓰면 안 돼요
        ("- [2026-12-13] Mystery (https://e.org/mystery)",
         "Bullet on line 1 says [2026-12-13] but the result it links to is dated no date."),
    ],
)
def test_each_broken_rule_is_named_by_hand(summary, problem):
    assert ds.check_summary(summary, RESULTS) == [problem]


def test_a_bullet_citing_two_results_may_use_either_date():
    two = "- [2026-09-01] Poll and event (https://e.org/poll, https://e.org/news)"
    assert ds.check_summary(two, RESULTS) == []


def test_template_paragraph_summary_breaks_the_rules():
    paragraph = "The research says event B happened and a poll showed 45%.\n\nSources: https://e.org/news"
    problems = ds.check_summary(paragraph, RESULTS)
    assert problems[-1] == "There are no bullets." and len(problems) == 3


# ---- 자동 목록 ----------------------------------------------------------------------------------


def test_fallback_by_hand():
    # 새것부터. 가져온 날짜만 있는 결과(12-12)는 날짜가 더 늦어도 발행·고친 날짜가 있는 결과 뒤예요.
    assert ds.fallback_summary(RESULTS) == (
        f"{ds.FALLBACK_NOTE}\n"
        "- [2026-12-10] Fresh news (https://e.org/news)\n"
        "- [updated 2026-11-20] Revised (https://e.org/rev)\n"
        "- [2026-09-01] Old poll (https://e.org/poll)\n"
        "- [fetched 2026-12-12] Data page (https://e.org/data)"
    )
    assert ds.fallback_summary(RESULTS, max_items=2).count("\n- ") == 2


def test_fallback_lists_each_address_once_and_skips_undated():
    research = rb.render(
        [
            ("a", [{"title": "Same", "url": "https://s.org", "description": "x", "published_at": "2026-11-01"},
                   {"title": "None", "url": "https://n.org", "description": "y"}]),
            ("b", [{"title": "Same again", "url": "https://s.org", "description": "x", "published_at": "2026-11-01"}]),
        ],
        dates=True,
    )
    text = ds.fallback_summary(ds.dated_results(research))
    assert text == f"{ds.FALLBACK_NOTE}\n- [2026-11-01] Same (https://s.org)"
    assert ds.undated_items(text) == []


def test_fallback_with_no_dated_results():
    research = rb.render([("a", [{"title": "None", "url": "https://n.org", "description": "y"}])], dates=True)
    assert ds.fallback_summary(ds.dated_results(research)) == ds.NO_DATED_RESULTS


# ---- 요약 받기 ----------------------------------------------------------------------------------


def test_good_first_answer_is_kept_as_is():
    llm = ScriptedLlm(GOOD)
    summary = run(llm)
    assert (summary.text, summary.status, summary.asked) == (GOOD, "ai", 1)
    assert llm.prompts == [ds.summary_prompt("Will B happen?", RESEARCH)]
    assert summary.log_line("L") == "🗓️ 조사 요약 날짜: L · 항목 4개 · 날짜 있음 4개 · AI에 1번 물음 · 요약 AI 글 그대로"


def test_broken_first_answer_is_asked_again_with_the_problems():
    llm = ScriptedLlm("- Event B happened (https://e.org/news)", GOOD)
    summary = run(llm)
    assert (summary.text, summary.status, summary.asked) == (GOOD, "ai", 2)
    assert llm.prompts[1] == ds.retry_prompt(
        llm.prompts[0],
        ["Bullet on line 1 does not start with a date in square brackets: 'Event B happened (https://e.org/news)'"],
    )


def test_broken_twice_uses_the_automatic_dated_list():
    llm = ScriptedLlm("A paragraph.", "Another paragraph.")
    summary = run(llm)
    assert summary.status == "fallback" and summary.asked == 2
    assert summary.text == ds.fallback_summary(RESULTS)
    assert summary.items == 4 and summary.dated == 4
    assert summary.log_line("L") == (
        "🗓️ 조사 요약 날짜: L · 항목 4개 · 날짜 있음 4개 · AI에 2번 물음 · "
        "자동 목록(요약 AI가 날짜 규칙을 2번 어김: Line 1 is not a bullet starting with '- ': 'Another paragraph.')"
    )


def test_attempts_follow_the_config(monkeypatch):
    monkeypatch.setattr(config, "DATED_SUMMARY_ATTEMPTS", 3)
    llm = ScriptedLlm("bad", "bad", GOOD)
    assert run(llm).status == "ai" and len(llm.prompts) == 3
    monkeypatch.setattr(config, "DATED_SUMMARY_ATTEMPTS", 1)
    llm = ScriptedLlm("bad")
    assert run(llm).status == "fallback" and len(llm.prompts) == 1


def test_ai_failure_uses_the_automatic_list_unless_the_summary_is_needed():
    summary = run(ScriptedLlm(TimeoutError("slow")))
    assert summary.status == "failed" and summary.text == ds.fallback_summary(RESULTS)
    assert summary.log_line("L").endswith("자동 목록(요약 AI 실패: TimeoutError: slow)")
    with pytest.raises(TimeoutError):
        run(ScriptedLlm(TimeoutError("slow")), raise_errors=True)


def test_no_dated_results_means_no_ai_call():
    research = rb.render([("a", [{"title": "None", "url": "https://n.org", "description": "y"}])], dates=True)
    llm = ScriptedLlm()
    summary = run(llm, research=research)
    assert (summary.text, summary.status, summary.asked, llm.prompts) == (ds.NO_DATED_RESULTS, "no_dates", 0, [])
    assert summary.log_line("L") == "🗓️ 조사 요약 날짜: L · 항목 0개 · 날짜 있음 0개 · AI에 0번 물음 · 날짜 있는 결과 없음(AI 안 부름)"


# ---- 가짜 AI ------------------------------------------------------------------------------------


def test_fake_ai_answers_the_dated_summary_by_the_rules():
    answer = fake_answer(ds.summary_prompt("Q?", RESEARCH))
    assert answer == (
        "- [2026-12-10] [DRY RUN] fake fact from search result 1-2 (https://e.org/news)\n"
        "- [updated 2026-11-20] [DRY RUN] fake fact from search result 2-3 (https://e.org/rev)\n"
        "- [2026-09-01] [DRY RUN] fake fact from search result 1-1 (https://e.org/poll)"
    )
    assert ds.check_summary(answer, RESULTS) == []
    # 다시 묻는 부탁에도 같은 답(뒤에 붙은 문제 목록은 조사 글이 아니에요)
    assert fake_answer(ds.retry_prompt(ds.summary_prompt("Q?", RESEARCH), ["x"])) == answer


# ---- 봇 끝까지 (시험 조건: 요약문의 각 항목에 날짜가 있음) ------------------------------------------


@pytest.fixture
def real_keenable(monkeypatch):
    """검색어 차례대로 12-13 실제 결과(날짜 칸 그대로) 10개씩을 돌려주는 가짜 Keenable."""
    import integrations.keenable_searcher as module

    groups = real_groups()
    seen: list[str] = []

    def fake_urlopen(request, timeout=None):
        seen.append(json.loads(request.data.decode("utf-8"))["query"])
        _, items = groups[(len(seen) - 1) % len(groups)]
        return io.BytesIO(json.dumps({"results": items}).encode("utf-8"))

    monkeypatch.setattr(module, "urlopen", fake_urlopen)
    return seen


def _bot(summarizer=None, researcher="keenable"):
    llms = fake_llms()
    if researcher is not None:
        llms["researcher"] = researcher
    if summarizer is not None:
        llms["summarizer"] = summarizer
    bot = bot_main.build_bot("test_questions", llms)
    bot.publish_reports_to_metaculus = False
    return bot, llms


def _capture(bot) -> dict[str, dict[str, str]]:
    """문제마다 봇이 실제로 만든 조사 글과 요약 글을 잡아 둬요(보고서의 research·summary는 댓글에서 다시 읽은 글이라서)."""
    captured: dict[str, dict[str, str]] = {}
    research, summarize = bot.run_research, bot.summarize_research

    async def run_research(question):
        text = await research(question)
        captured.setdefault(question.page_url, {})["research"] = text
        return text

    async def summarize_research(question, text):
        summary = await summarize(question, text)
        captured.setdefault(question.page_url, {})["summary"] = summary
        return summary

    bot.run_research = run_research  # type: ignore[method-assign]
    bot.summarize_research = summarize_research  # type: ignore[method-assign]
    return captured


def _check_every_item(summary: str, research: str) -> int:
    """F026 시험 조건을 저장소 검사 함수와 따로 봐요: 항목마다 맨 앞 날짜가 있고, 그 날짜가 조사 글에 있어요."""
    items = [line for line in summary.splitlines() if line.startswith("- ")]
    assert items, summary
    for item in items:
        found = re.match(r"^- \[(?:fetched |updated )?(\d{4}-\d{2}-\d{2})\] ", item)
        assert found, item
        assert re.search(rf"\n   Published: .*{found.group(1)}", research), item
    return len(items)


def test_dry_run_summary_items_all_have_dates(real_keenable, caplog):
    bot, llms = _bot()
    captured = _capture(bot)
    questions = [load_fixture_question(kind) for kind in FIXTURE_KINDS]
    with caplog.at_level(logging.INFO), block_network() as attempts:
        reports = asyncio.run(bot.forecast_questions(questions, return_exceptions=True))
    assert attempts == []
    assert not [r for r in reports if isinstance(r, BaseException)]
    lines = [r.getMessage() for r in caplog.records if r.getMessage().startswith(ds.LOG_MARK)]
    assert len(lines) == len(FIXTURE_KINDS)
    for report in reports:
        research = captured[report.question.page_url]["research"]
        summary = captured[report.question.page_url]["summary"]
        assert _check_every_item(summary, research) == 3  # 가짜 AI는 3개
        assert ds.undated_items(summary) == []
        assert f"{ds.LOG_MARK} {report.question.page_url} · 항목 3개 · 날짜 있음 3개 · AI에 1번 물음 · 요약 AI 글 그대로" in lines
        # 공개 댓글의 Research Summary 칸에도 그대로, 출처 줄에는 날짜 표시
        assert summary in report.explanation
        assert re.search(r"\n1\. \[(?:\d{4}-\d{2}-\d{2}|fetched \d{4}-\d{2}-\d{2}|no date)\] ", report.explanation)
    # 요약 AI는 문제마다 한 번(다시 묻지 않음)
    assert llms["summarizer"].calls == len(FIXTURE_KINDS)


class ParagraphSummarizer(FakeLlm):
    """규칙을 안 지키는 요약 AI: 늘 템플릿처럼 문단을 써요."""

    def __init__(self) -> None:
        super().__init__("summarizer")

    async def _mockable_direct_call_to_model(self, prompt):  # type: ignore[override]
        response = await super()._mockable_direct_call_to_model(prompt)
        return response.model_copy(update={"data": "The research says many things happened recently."})


def test_dry_run_with_a_summarizer_that_breaks_the_rules(real_keenable, caplog):
    bot, llms = _bot(ParagraphSummarizer())
    captured = _capture(bot)
    with caplog.at_level(logging.INFO), block_network():
        [report] = asyncio.run(bot.forecast_questions([load_fixture_question("binary")], return_exceptions=True))
    assert not isinstance(report, BaseException)
    assert llms["summarizer"].calls == 2  # 한 번 더 물어요
    summary = captured[report.question.page_url]["summary"]
    research = captured[report.question.page_url]["research"]
    assert summary.startswith(ds.FALLBACK_NOTE)
    assert _check_every_item(summary, research) == config.DATED_SUMMARY_MAX_ITEMS
    assert summary in report.explanation
    assert "자동 목록(요약 AI가 날짜 규칙을 2번 어김: Line 1 is not a bullet" in caplog.text
    # 자동 목록은 새것부터: 발행 날짜 있는 결과가 날짜가 줄지 않고 내려가고, 가져온 날짜만 있는 결과는 그 뒤
    tags = [re.match(r"^- \[([^\]]+)\]", line).group(1) for line in summary.splitlines()[1:]]
    keys = [(0, t.split()[-1]) if t.startswith("fetched") else (1, t.split()[-1]) for t in tags]
    assert keys == sorted(keys, reverse=True)


def test_research_text_written_by_an_ai_keeps_the_template_summary():
    # 조사 도구가 AI(검색 모양이 아닌 글)면 템플릿 요약 부탁 그대로예요.
    bot, llms = _bot(researcher=None)
    captured = _capture(bot)
    with block_network():
        [report] = asyncio.run(bot.forecast_questions([load_fixture_question("binary")], return_exceptions=True))
    assert captured[report.question.page_url]["summary"] == "[DRY RUN] fake summary: the research says nothing has changed yet."
    assert llms["summarizer"].prompts
    assert all("Please summarize the following research" in p and ds.SUMMARY_MARK not in p
               for p in llms["summarizer"].prompts)


def test_summary_disabled_keeps_the_template_message(real_keenable):
    bot, llms = _bot()
    bot.enable_summarize_research = False
    research = asyncio.run(bot.run_research(load_fixture_question("binary")))
    text = asyncio.run(bot.summarize_research(load_fixture_question("binary"), research))
    assert text == "Summarize research was disabled for this run"
    assert llms["summarizer"].calls == 0


def test_backtest_summary_sees_only_results_before_the_cutoff(monkeypatch):
    import integrations.keenable_searcher as module
    from test_time_left import question_with_cutoff

    def fake_urlopen(request, timeout=None):
        results = [
            {"title": "Early", "url": "https://e.org/early", "description": "a", "published_at": "2026-09-20T10:00:00Z"},
            {"title": "Late", "url": "https://e.org/late", "description": "b", "published_at": "2026-10-05T10:00:00Z"},
        ]
        return io.BytesIO(json.dumps({"results": results}).encode("utf-8"))

    monkeypatch.setattr(module, "urlopen", fake_urlopen)
    bot, llms = _bot()
    question = question_with_cutoff("binary")
    research = asyncio.run(bot.run_research(question))
    summary = asyncio.run(bot.summarize_research(question, research))
    assert "https://e.org/late" not in research and "https://e.org/late" not in "".join(llms["summarizer"].prompts)
    assert summary == "- [2026-09-20] [DRY RUN] fake fact from search result 1-1 (https://e.org/early)"


class FailingSummarizer(FakeLlm):
    """늘 실패하는 요약 AI."""

    def __init__(self) -> None:
        super().__init__("summarizer")

    async def _mockable_direct_call_to_model(self, prompt):  # type: ignore[override]
        raise TimeoutError("summarizer down")


def test_summarizer_failure_in_the_bot_uses_the_automatic_list(real_keenable, caplog):
    bot, llms = _bot(FailingSummarizer())
    captured = _capture(bot)
    with caplog.at_level(logging.INFO), block_network():
        [report] = asyncio.run(bot.forecast_questions([load_fixture_question("binary")], return_exceptions=True))
    assert not isinstance(report, BaseException)
    summary = captured[report.question.page_url]["summary"]
    assert summary.startswith(ds.FALLBACK_NOTE) and ds.undated_items(summary) == []
    assert "자동 목록(요약 AI 실패: TimeoutError: summarizer down)" in caplog.text


def test_summarizer_failure_stops_the_question_when_forecasts_read_the_summary(real_keenable):
    # 요약으로 예측하는 설정이면 템플릿처럼 실패를 그대로 올려요(자동 목록으로 예측하지 않게).
    bot, _ = _bot(FailingSummarizer())
    bot.use_research_summary_to_forecast = True
    research = asyncio.run(bot.run_research(load_fixture_question("binary")))
    with pytest.raises(TimeoutError):
        asyncio.run(bot.summarize_research(load_fixture_question("binary"), research))
