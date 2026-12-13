"""기준 확률 찾기 시험 (F027, bot/base_rate.py).

F027 시험 조건: '조사 결과에 기준 확률 칸이 채워짐 (가짜 AI)'. 봇은 조사 뒤, 예측 전에 기준 확률 AI에게
'비슷한 과거 사례가 얼마나 자주 일어났나'를 묻고, 답(네 칸)을 검사해서 조사 글 끝에 'BASE RATE STEP' 칸으로 붙여요.
예측 5번은 그 칸을 같이 읽고, 조사 요약은 그 칸을 빼고 읽고, 공개 댓글은 조사 칸 끝에 그 칸을 보여 줘요.

기대 글은 손으로 적었어요. 인터넷은 쓰지 않아요(가짜 AI, 가짜 Keenable 응답).
"""
from __future__ import annotations

import asyncio
import io
import json
import logging
from datetime import date

import pytest
from forecasting_tools import GeneralLlm

import main as bot_main
from bot import base_rate as br
from bot import comment as cm
from bot import config
from bot import dated_summary as ds
from bot import research_budget as rb
from bot.dryrun import block_network, run_dryrun
from bot.fake_llm import FAKE_BASE_RATE_PERCENT, FAKE_BASE_RATE_TEXT, FakeLlm, fake_answer, fake_llms
from bot.fixtures import FIXTURE_KINDS, load_fixture_question
from bot.leak_guard import LeakGuardError, set_research_cutoff
from bot.question_context import NOT_RESOLVED_CORE, question_context, time_left_context
from test_time_left import ALL_KINDS, question_with_cutoff

GOOD = (
    "Reference class: Incumbent-party nominees in US presidential elections since 1948.\n"
    "Past cases: The incumbent party won 9 of 19 elections (from memory).\n"
    "Base rate: 47%\n"
    "Why it may not fit: This race has an unusually unpopular sitting president."
)

# 진짜 AI가 쓸 법한 모양: 머리말, 굵은 칸 이름, 여러 줄 Past cases, 칸 이름 앞 글머리표·제목 표시
SONNET_LIKE = (
    "Here is the base rate.\n\n"
    "**Reference class:** Ceasefire talks in long interstate wars since 1945.\n"
    "**Past cases:**\n"
    "- Korea 1951–1953: talks took about 2 years (from memory).\n"
    "- Iran–Iraq 1988: a ceasefire came 8 years in (https://e.org/iran-iraq).\n"
    "\n"
    "- **Base rate**: about 12% within a 6-month window\n"
    "## Why it may not fit: Both sides now face strong outside pressure."
)

# 결과마다 날짜가 붙은 검색 조사 글(F026 모양)
SEARCH_RESEARCH = rb.render(
    [
        ("past ceasefires", [
            {"title": "History of ceasefires", "url": "https://e.org/history", "description": "Talks took years.",
             "published_at": "2026-03-01T00:00:00Z"},
            {"title": "Fresh news", "url": "https://e.org/news", "description": "Talks resumed.",
             "published_at": "2026-12-10T08:00:00Z"},
        ]),
        ("latest talks", [
            {"title": "Data page", "url": "https://e.org/data", "description": "Table",
             "acquired_at": "2026-12-12T01:00:00Z"},
        ]),
    ],
    dates=True,
    today=date(2026, 12, 13),
)


def _question(kind: str = "binary"):
    return load_fixture_question(kind)


class ScriptedLlm(FakeLlm):
    """정해 둔 답을 차례로 하는 가짜 기준 확률 AI. 답이 Exception이면 그걸 올려요. 받은 부탁을 기록해요."""

    def __init__(self, *answers) -> None:
        super().__init__("base_rate")
        self.answers = list(answers)

    async def invoke(self, prompt, *args, **kwargs):  # type: ignore[override]
        self.calls += 1
        self.prompts.append(prompt)
        answer = self.answers[min(self.calls, len(self.answers)) - 1]
        if isinstance(answer, BaseException):
            raise answer
        return answer


def _find(llm, kind: str = "binary", research: str = SEARCH_RESEARCH, **kwargs) -> br.BaseRateResult:
    return asyncio.run(br.find_base_rate(_question(kind), research, llm, **kwargs))


# ---- 부탁 글 ------------------------------------------------------------------------------------


def test_prompt_has_the_question_time_left_not_resolved_and_research():
    question = _question("binary")
    prompt = br.base_rate_prompt(question, SEARCH_RESEARCH)
    assert prompt.startswith(br.PROMPT_FIRST_LINE + "\n")
    # 문제 덩어리(F021) → 남은 기간(F022) → 아직 안 끝났음(F023) → 조사 글 → 규칙 → 답 모양 차례
    parts = [question_context(question), time_left_context(question), NOT_RESOLVED_CORE, SEARCH_RESEARCH.strip(),
             "Rules:", "Write exactly these four parts"]
    where = [prompt.index(part) for part in parts]
    assert where == sorted(where)
    assert all(prompt.count(part) == 1 for part in parts)
    for name in br.FIELDS:
        assert f"\n{name}: <" in prompt
    assert "Do not forecast this question" in prompt
    assert f"under {config.BASE_RATE_MAX_WORDS} words" in prompt


@pytest.mark.parametrize("kind", ALL_KINDS)
def test_prompt_asks_for_the_base_rate_that_fits_the_question_type(kind):
    question = question_with_cutoff(kind)
    prompt = br.base_rate_prompt(question, "")
    expected = {
        "binary": "Base rate: <a percentage, like 'Base rate: 15%'",
        "numeric": "Base rate: <the usual value, or the usual change",
        "discrete": "Base rate: <the usual value, or the usual change",
        "multiple_choice": "Base rate: <how often each option, or each kind of option",
        "date": "Base rate: <how long similar things usually took",
    }[kind]
    assert expected in prompt
    assert prompt.count("\nBase rate: <") == 1


def test_prompt_for_an_unknown_question_type_uses_the_general_wording():
    question = _question("binary").model_copy(update={"question_type": "conditional"})
    assert "Base rate: <how often the event happened, or the usual value, in those cases>" in br.base_rate_prompt(question, "")


def test_prompt_without_research_says_so():
    prompt = br.base_rate_prompt(_question(), "  \n ")
    assert f"(they may include past cases):\n{br.NO_RESEARCH}\n" in prompt


def test_backtest_prompt_only_allows_cases_before_the_cutoff_day():
    # 기준 날짜 2026-10-01 00:00 UTC → 부탁 글의 '오늘'은 그 바로 앞(09-30). 그 뒤 날짜는 안 나와요(9조).
    question = question_with_cutoff("binary")
    prompt = br.base_rate_prompt(question, "")
    assert "Only use past cases that were over before today (2026-09-30)." in prompt
    assert "Time left, counted from today (2026-09-30 UTC):" in prompt


def test_prompt_word_limit_follows_config(monkeypatch):
    monkeypatch.setattr(config, "BASE_RATE_MAX_WORDS", 120)
    assert "- Keep the whole answer under 120 words." in br.base_rate_prompt(_question(), "")


# ---- 답 읽기 ------------------------------------------------------------------------------------


def test_parse_plain_answer():
    fields, counts = br.parse_answer(GOOD)
    assert fields == {
        "Reference class": "Incumbent-party nominees in US presidential elections since 1948.",
        "Past cases": "The incumbent party won 9 of 19 elections (from memory).",
        "Base rate": "47%",
        "Why it may not fit": "This race has an unusually unpopular sitting president.",
    }
    assert counts == {name: 1 for name in br.FIELDS}


def test_parse_bold_bullets_headings_and_multiline_past_cases():
    fields, counts = br.parse_answer(SONNET_LIKE)
    assert fields == {
        "Reference class": "Ceasefire talks in long interstate wars since 1945.",
        "Past cases": (
            "- Korea 1951–1953: talks took about 2 years (from memory).\n"
            "- Iran–Iraq 1988: a ceasefire came 8 years in (https://e.org/iran-iraq)."
        ),
        "Base rate": "about 12% within a 6-month window",
        "Why it may not fit": "Both sides now face strong outside pressure.",
    }
    assert br.check_answer(SONNET_LIKE, _question("binary")) == []


def test_parse_keeps_the_first_of_a_repeated_label_and_counts_it():
    fields, counts = br.parse_answer(GOOD + "\nBase rate: 60%\nmore text")
    assert fields["Base rate"] == "47%"
    assert fields["Why it may not fit"] == "This race has an unusually unpopular sitting president."
    assert counts["Base rate"] == 2


def test_words_that_only_look_like_labels_are_not_labels():
    fields, counts = br.parse_answer("Base rates vary: a lot\nBaseline: 5%\nThe base rate: 4%")
    assert fields == {} and counts == {}


# ---- 검사 ---------------------------------------------------------------------------------------


@pytest.mark.parametrize("kind", ALL_KINDS)
def test_good_answer_passes_for_every_type(kind):
    assert br.check_answer(GOOD, question_with_cutoff(kind)) == []


@pytest.mark.parametrize(
    "answer, problem",
    [
        (GOOD.replace("Past cases:", "Past:"), "The answer has no line starting with 'Past cases:'."),
        (GOOD.replace("Reference class: Incumbent-party nominees in US presidential elections since 1948.",
                      "Reference class:"), "'Reference class:' is empty."),
        (GOOD + "\nWhy it may not fit: again", "The label 'Why it may not fit:' appears 2 times; write it only once."),
        ("", "The answer has no line starting with 'Reference class:'."),
    ],
)
def test_check_finds_missing_empty_and_repeated_parts(answer, problem):
    assert problem in br.check_answer(answer, _question("numeric"))


def test_empty_answer_breaks_every_part():
    assert br.check_answer("   ", _question()) == [f"The answer has no line starting with '{n}:'." for n in br.FIELDS]


@pytest.mark.parametrize("rate", ["about one in five", "0.2", "20 percent"])
def test_binary_base_rate_needs_a_percentage(rate):
    answer = GOOD.replace("Base rate: 47%", f"Base rate: {rate}")
    assert br.check_answer(answer, _question("binary")) == [
        "For a yes/no question, the 'Base rate:' line must give a percentage, like 'Base rate: 15%', "
        "or start with 'unknown' and say why."
    ]
    # 다른 유형은 한 문장이어도 돼요
    assert br.check_answer(answer, _question("numeric")) == []


def test_binary_percentage_must_be_between_0_and_100():
    answer = GOOD.replace("Base rate: 47%", "Base rate: 120%")
    assert br.check_answer(answer, _question("binary")) == [
        "A percentage on the 'Base rate:' line is not between 0% and 100%."
    ]
    assert br.check_answer(GOOD.replace("47%", "0%"), _question("binary")) == []
    assert br.check_answer(GOOD.replace("47%", "100.0 %"), _question("binary")) == []
    assert br.check_answer(GOOD.replace("47%", "between 3% and 8%"), _question("binary")) == []


@pytest.mark.parametrize("rate", ["unknown — no similar cases", "Unknown: too few cases", "**unknown** (no data)"])
def test_unknown_base_rate_is_allowed(rate):
    answer = GOOD.replace("Base rate: 47%", f"Base rate: {rate}")
    assert br.check_answer(answer, _question("binary")) == []
    assert br.is_unknown(br.parse_answer(answer)[0]["Base rate"])


def test_too_long_answer_is_a_problem(monkeypatch):
    monkeypatch.setattr(config, "BASE_RATE_MAX_CHARS", 100)
    problems = br.check_answer(GOOD, _question())
    assert problems == [f"The answer is {len(GOOD):,} characters long. Keep it under 100 characters (about 200 words)."]
    monkeypatch.setattr(config, "BASE_RATE_MAX_CHARS", len(GOOD))
    assert br.check_answer(GOOD, _question()) == []


# ---- 기준 확률 받기 --------------------------------------------------------------------------------

SECTION_FOR_GOOD = (
    f"{br.SECTION_HEAD}\n"
    f"{br.SECTION_INTRO}\n"
    "Reference class: Incumbent-party nominees in US presidential elections since 1948.\n"
    "Past cases: The incumbent party won 9 of 19 elections (from memory).\n"
    "Base rate: 47%\n"
    "Why it may not fit: This race has an unusually unpopular sitting president."
)


def test_good_first_answer_fills_the_field():
    llm = ScriptedLlm(GOOD)
    result = _find(llm)
    assert (result.status, result.asked, result.filled, result.value) == ("ai", 1, True, "47%")
    assert result.section == SECTION_FOR_GOOD
    assert llm.prompts == [br.base_rate_prompt(_question(), SEARCH_RESEARCH)]
    assert result.log_line("L") == "📚 기준 확률: L · 칸 채움 · 47% · AI에 1번 물음"


def test_answer_is_rewritten_in_the_fixed_order_without_changing_the_words():
    shuffled = "\n".join(reversed(GOOD.splitlines()))
    result = _find(ScriptedLlm(shuffled))
    assert result.section == SECTION_FOR_GOOD


def test_multiline_part_starts_on_the_line_after_its_label():
    result = _find(ScriptedLlm(SONNET_LIKE))
    assert result.section == (
        f"{br.SECTION_HEAD}\n{br.SECTION_INTRO}\n"
        "Reference class: Ceasefire talks in long interstate wars since 1945.\n"
        "Past cases:\n"
        "- Korea 1951–1953: talks took about 2 years (from memory).\n"
        "- Iran–Iraq 1988: a ceasefire came 8 years in (https://e.org/iran-iraq).\n"
        "Base rate: about 12% within a 6-month window\n"
        "Why it may not fit: Both sides now face strong outside pressure."
    )
    # 붙인 칸을 다시 읽어도 같은 네 칸이에요(머리말·굵은 글씨·글머리표만 빠짐)
    assert br.parse_answer(br.split(br.attach("r", result))[1])[0] == result.fields


def test_broken_answer_is_asked_again_with_the_problems():
    llm = ScriptedLlm("Base rate: 30%", GOOD)
    result = _find(llm)
    assert (result.status, result.asked, result.value) == ("ai", 2, "47%")
    retry = llm.prompts[1]
    assert retry.startswith(llm.prompts[0] + "\n\nYour last answer broke these rules:\n")
    assert "- The answer has no line starting with 'Reference class:'." in retry
    assert retry.endswith("Write the whole answer again and follow every rule.")


def test_answer_that_keeps_breaking_the_rules_leaves_the_field_empty(caplog):
    llm = ScriptedLlm("I think it is likely.")
    result = _find(llm)
    assert (result.status, result.asked, result.filled, result.value) == ("broken", 2, False, "")
    assert llm.calls == config.BASE_RATE_ATTEMPTS == 2
    assert result.section == (
        f"{br.SECTION_HEAD}\nThe base-rate step did not give a usable answer this time "
        "(it did not follow the answer format), so there is no base rate here."
    )
    with caplog.at_level(logging.INFO, logger="bot.base_rate"):
        br.log_result(result, "L")
    assert caplog.records[-1].levelno == logging.WARNING
    assert caplog.records[-1].getMessage() == (
        "📚 기준 확률: L · 칸 비움(답 모양을 2번 어김: The answer has no line starting with 'Reference class:'.) · AI에 2번 물음"
    )


def test_attempts_follow_config(monkeypatch):
    monkeypatch.setattr(config, "BASE_RATE_ATTEMPTS", 1)
    llm = ScriptedLlm("nothing", GOOD)
    assert _find(llm).status == "broken" and llm.calls == 1


def test_ai_failure_does_not_stop_the_question():
    result = _find(ScriptedLlm(RuntimeError("boom  \n now")))
    assert (result.status, result.asked, result.filled, result.error) == ("failed", 1, False, "RuntimeError: boom now")
    assert "The base-rate step failed this time" in result.section
    assert result.log_line("L") == "📚 기준 확률: L · 칸 비움(AI 실패: RuntimeError: boom now) · AI에 1번 물음"


def test_unknown_base_rate_still_fills_the_field():
    answer = GOOD.replace("Base rate: 47%", "Base rate: unknown, no comparable cases")
    result = _find(ScriptedLlm(answer))
    assert (result.status, result.filled, result.value) == ("unknown", True, "unknown, no comparable cases")
    assert "Base rate: unknown, no comparable cases" in result.section
    assert result.log_line("L") == "📚 기준 확률: L · 칸 채움(기준 확률 모름) · unknown, no comparable cases · AI에 1번 물음"


def test_long_base_rate_value_is_shortened_only_in_the_log():
    value = "between 10% and 20% " * 10
    result = _find(ScriptedLlm(GOOD.replace("Base rate: 47%", f"Base rate: {value}")))
    assert result.value == value.strip()
    line = result.log_line("L")
    assert line.startswith("📚 기준 확률: L · 칸 채움 · between 10% and 20%") and "…" in line
    assert len(line.split(" · ")[2]) <= 100


# ---- 조사 글에 붙이고 떼기 -------------------------------------------------------------------------


def test_attach_and_split_give_back_the_search_research_unchanged():
    result = br.BaseRateResult("ai", br.parse_answer(GOOD)[0], 1)
    research = br.attach(SEARCH_RESEARCH, result)
    assert research == SEARCH_RESEARCH.rstrip() + "\n\n" + SECTION_FOR_GOOD
    search, section = br.split(research)
    assert search == SEARCH_RESEARCH.rstrip()
    assert section == SECTION_FOR_GOOD.split("\n", 1)[1]
    # 검색 결과 읽기(F095)와 날짜 요약(F026)이 보는 결과가 붙이기 전과 같아요.
    assert cm.parse_search_results(search) == cm.parse_search_results(SEARCH_RESEARCH)
    assert ds.dated_results(search) == ds.dated_results(SEARCH_RESEARCH)


def test_split_without_a_section_keeps_the_research():
    assert br.split(SEARCH_RESEARCH) == (SEARCH_RESEARCH, None)
    assert br.split("") == ("", None)
    # 머리 줄 글자가 줄 중간에 있으면 칸이 아니에요
    text = f"Someone wrote {br.SECTION_HEAD} in a sentence."
    assert br.split(text) == (text, None)


def test_empty_research_gets_only_the_section():
    result = br.BaseRateResult("ai", br.parse_answer(GOOD)[0], 1)
    research = br.attach("", result)
    assert research == SECTION_FOR_GOOD
    assert br.split(research) == ("", SECTION_FOR_GOOD.split("\n", 1)[1])


def test_split_takes_the_last_section():
    text = f"research\n\n{br.SECTION_HEAD}\nfirst\n\n{br.SECTION_HEAD}\nsecond"
    assert br.split(text) == (f"research\n\n{br.SECTION_HEAD}\nfirst", "second")


# ---- 가짜 AI -----------------------------------------------------------------------------------


@pytest.mark.parametrize("kind", ALL_KINDS)
def test_fake_ai_answers_the_base_rate_prompt_by_the_rules(kind):
    question = question_with_cutoff(kind)
    prompt = br.base_rate_prompt(question, SEARCH_RESEARCH)
    answer = fake_answer(prompt)
    assert br.check_answer(answer, question) == []
    rate = br.parse_answer(answer)[0]["Base rate"]
    assert rate == (f"{FAKE_BASE_RATE_PERCENT}%" if kind == "binary" else FAKE_BASE_RATE_TEXT)
    assert fake_answer(br.retry_prompt(prompt, ["x"])) == answer


def test_fake_forecaster_is_not_fooled_by_the_section_in_the_research():
    # 예측 부탁 글은 조사 글(기준 확률 칸 포함)을 품어요. 가짜 AI는 그래도 예측 답을 해요.
    prompt = 'Your research assistant says:\n' + SECTION_FOR_GOOD + '\nfinal answer as: "Probability: ZZ%"'
    assert fake_answer(prompt).endswith("Probability: 35%")


# ---- 공개 댓글 ---------------------------------------------------------------------------------


def _comment(research: str, reasoning: str = "Because.") -> cm.Comment:
    piece = cm.ReportPiece(research=research, summary="- [2026-12-10] Talks resumed (https://e.org/news)",
                           forecasts=[cm.ForecastPiece("35.0%", reasoning)] * 5)
    return cm.build_comment("Will it happen?", "35.0%", [("Bot Name", "test")], [piece])


def test_comment_shows_the_base_rate_after_the_sources():
    result = br.BaseRateResult("ai", br.parse_answer(GOOD)[0], 1)
    comment = _comment(br.attach(SEARCH_RESEARCH, result))
    assert comment.sections_ok and not comment.escaped
    assert comment.research_kind == "search" and comment.queries == 2 and comment.sources_total == 3
    research_part = comment.text.split("# RESEARCH\n", 1)[1].split("\n# FORECASTS", 1)[0]
    sources, block = research_part.split("\n\n### Base rate (outside view)\n")
    assert "3. " not in sources and "1. [2026-03-01] History of ceasefires — https://e.org/history" in sources
    assert block.strip() == SECTION_FOR_GOOD.split("\n", 1)[1]
    assert br.SECTION_HEAD not in comment.text  # 머리 줄 대신 댓글 제목을 써요


def test_comment_without_a_section_is_unchanged():
    assert _comment(SEARCH_RESEARCH).text == _comment(SEARCH_RESEARCH).text
    assert "Base rate (outside view)" not in _comment(SEARCH_RESEARCH).text


def test_headings_inside_the_base_rate_are_nested_under_it():
    answer = GOOD.replace("Past cases: The incumbent", "Past cases:\n# Big heading\n## Small\nThe incumbent")
    result = br.BaseRateResult("ai", br.parse_answer(answer)[0], 1)
    comment = _comment(br.attach(SEARCH_RESEARCH, result))
    assert comment.sections_ok and not comment.escaped
    assert "\n#### Big heading\n##### Small\n" in comment.text


def test_comment_for_ai_written_research_also_shows_the_section():
    result = br.BaseRateResult("ai", br.parse_answer(GOOD)[0], 1)
    comment = _comment(br.attach("The AI researcher wrote this.", result))
    assert comment.sections_ok and comment.research_kind == "text"
    assert comment.text_total == len("The AI researcher wrote this.")
    assert "The AI researcher wrote this.\n\n### Base rate (outside view)\n" in comment.text


# ---- 봇 끝까지 (시험 조건: 조사 결과에 기준 확률 칸이 채워짐, 가짜 AI) ---------------------------------


def _capture(bot) -> dict[str, dict[str, str]]:
    """문제마다 봇이 실제로 만든 조사 글과 요약 글을 잡아 둬요."""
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


def _bot(researcher="keenable", **llm_changes):
    llms = fake_llms()
    if researcher is not None:
        llms["researcher"] = researcher
    llms.update(llm_changes)
    bot = bot_main.build_bot("test_questions", llms)
    bot.publish_reports_to_metaculus = False
    return bot, llms


@pytest.fixture
def keenable(monkeypatch):
    """검색어마다 날짜 붙은 결과 2개를 돌려주는 가짜 Keenable (인터넷 안 씀)."""
    import integrations.keenable_searcher as module

    seen: list[str] = []

    def fake_urlopen(request, timeout=None):
        seen.append(json.loads(request.data.decode("utf-8"))["query"])
        body = {"results": [
            {"title": f"Past case {len(seen)}-{k}", "url": f"https://e.org/{len(seen)}/{k}", "description": "d",
             "published_at": f"2026-0{k}-01T00:00:00Z"}
            for k in (1, 2)
        ]}
        return io.BytesIO(json.dumps(body).encode("utf-8"))

    monkeypatch.setattr(module, "urlopen", fake_urlopen)
    return seen


def _expected_value(kind: str) -> str:
    return f"{FAKE_BASE_RATE_PERCENT}%" if kind == "binary" else FAKE_BASE_RATE_TEXT


def test_dry_run_fills_the_base_rate_field_for_every_question(caplog):
    """F027 시험 조건. 건식 실행(가짜 AI, 인터넷 없음)에서 문제 4개 모두 조사 결과에 기준 확률 칸이 채워져요."""
    with caplog.at_level(logging.INFO, logger="bot.base_rate"):
        result = run_dryrun()
    assert result.ok
    assert result.llm_calls["base_rate"] == len(FIXTURE_KINDS)  # 문제마다 한 번, 다시 묻지 않음
    lines = [r.getMessage() for r in caplog.records if r.getMessage().startswith(br.LOG_MARK)]
    for question, report in zip(result.questions, result.reports):
        kind = question.question_type
        value = _expected_value(kind)
        assert f"{br.LOG_MARK} {question.page_url} · 칸 채움 · {value} · AI에 1번 물음" in lines
        # 예측 부탁 글 5개 모두 조사 글 끝에 기준 확률 칸이 있고, 'Base rate:' 칸이 채워져 있어요.
        prompts = [p for p in result.llm_prompts["default"] if question.question_text in p]
        assert len(prompts) == config.PREDICTIONS_PER_RESEARCH_REPORT
        for prompt in prompts:
            assert prompt.count(br.SECTION_HEAD) == 1
            assert f"\nBase rate: {value}\n" in prompt
            assert prompt.index("[DRY RUN] fake research") < prompt.index(br.SECTION_HEAD)
        # 공개 댓글의 조사 칸 끝에도 같은 칸
        assert f"### Base rate (outside view)\n{br.SECTION_INTRO}\n" in report.explanation
        assert f"\nBase rate: {value}\n" in report.research
        assert report.first_rationale  # 댓글 차례 그대로(F095)
    # 기준 확률 부탁에는 그 문제의 조사 글이 들어가요(건식 실행 조사는 가짜 AI 글)
    assert all("[DRY RUN] fake research" in p for p in result.llm_prompts["base_rate"])
    # 요약 부탁에는 기준 확률 칸이 안 들어가요(요약은 조사 결과만)
    assert result.llm_prompts["summarizer"] and all(br.SECTION_HEAD not in p for p in result.llm_prompts["summarizer"])


def test_search_research_gets_the_base_rate_after_the_results(keenable, caplog):
    bot, llms = _bot()
    captured = _capture(bot)
    question = _question("binary")
    with caplog.at_level(logging.INFO), block_network() as attempts:
        [report] = asyncio.run(bot.forecast_questions([question], return_exceptions=True))
    assert attempts == [] and not isinstance(report, BaseException)
    research = captured[question.page_url]["research"]
    search, section = br.split(research)
    assert section is not None and "\nBase rate: 20%\n" in section
    # 기준 확률 부탁은 검색 결과(날짜 줄 포함)를 그대로 읽었어요
    [prompt] = llms["base_rate"].prompts
    assert search.strip() in prompt and "Published: 2026-01-01" in prompt
    # 날짜 요약(F026)은 검색 결과만 읽고 규칙대로 요약했어요
    assert "요약 AI 글 그대로" in caplog.text
    assert all(br.SECTION_HEAD not in p for p in llms["summarizer"].prompts)
    assert captured[question.page_url]["summary"] in report.explanation
    # 공개 댓글: 출처 목록 뒤에 기준 확률
    assert "### Search query 4 of 4:" in report.explanation
    assert report.explanation.index("### Search query 4 of 4:") < report.explanation.index("### Base rate (outside view)")


class BrokenBaseRateLlm(FakeLlm):
    """규칙을 안 지키는 기준 확률 AI."""

    def __init__(self) -> None:
        super().__init__("base_rate")

    async def _mockable_direct_call_to_model(self, prompt):  # type: ignore[override]
        response = await super()._mockable_direct_call_to_model(prompt)
        return response.model_copy(update={"data": "Things like this happen sometimes."})


def test_broken_base_rate_ai_does_not_stop_the_forecast(keenable, caplog):
    bot, llms = _bot(base_rate=BrokenBaseRateLlm())
    captured = _capture(bot)
    with caplog.at_level(logging.INFO), block_network():
        [report] = asyncio.run(bot.forecast_questions([_question("binary")], return_exceptions=True))
    assert not isinstance(report, BaseException) and report.prediction == pytest.approx(0.35)
    assert llms["base_rate"].calls == 2
    _, section = br.split(captured[report.question.page_url]["research"])
    assert "there is no base rate here" in section
    assert "칸 비움(답 모양을 2번 어김" in caplog.text


def test_step_can_be_turned_off(keenable, monkeypatch):
    monkeypatch.setattr(config, "BASE_RATE_STEP", False)
    bot, llms = _bot()
    captured = _capture(bot)
    with block_network():
        [report] = asyncio.run(bot.forecast_questions([_question("binary")], return_exceptions=True))
    assert not isinstance(report, BaseException)
    assert llms["base_rate"].calls == 0
    assert br.split(captured[report.question.page_url]["research"])[1] is None
    assert "Base rate (outside view)" not in report.explanation


def test_forecasting_from_the_summary_keeps_the_base_rate(keenable):
    bot, llms = _bot()
    bot.use_research_summary_to_forecast = True
    captured = _capture(bot)
    with block_network():
        [report] = asyncio.run(bot.forecast_questions([_question("binary")], return_exceptions=True))
    assert not isinstance(report, BaseException)
    summary = captured[report.question.page_url]["summary"]
    _, section = br.split(summary)
    assert section is not None and "\nBase rate: 20%\n" in section
    forecast_prompts = [p for p in llms["default"].prompts if br.SECTION_HEAD in p]
    assert len(forecast_prompts) == config.PREDICTIONS_PER_RESEARCH_REPORT


def test_backtest_refuses_a_base_rate_ai_that_searches_before_searching(keenable):
    searcher = GeneralLlm(model="perplexity/sonar-pro")
    bot, llms = _bot(base_rate=searcher)
    question = question_with_cutoff("binary")
    with block_network(), pytest.raises(LeakGuardError):
        asyncio.run(bot.run_research(question))
    assert keenable == [] and llms["query_writer"].calls == 0  # 검색 전에 멈춰요


def test_backtest_base_rate_prompt_sees_only_the_cutoff_day(keenable):
    bot, llms = _bot()
    question = _question("binary")
    set_research_cutoff(question, "2026-10-01T00:00:00Z")
    with block_network():
        research = asyncio.run(bot.run_research(question))
    [prompt] = llms["base_rate"].prompts
    assert "before today (2026-09-30)" in prompt
    assert "2026-01-01" in prompt and "2026-02-01" in prompt  # 기준 날짜 전 결과는 남아요
    assert "\nBase rate: 20%\n" in research


def test_template_defaults_add_a_base_rate_ai_like_the_forecaster(monkeypatch):
    monkeypatch.setenv("OPENROUTER_API_KEY", "sk-or-test")
    for key in ("OPENAI_API_KEY", "ANTHROPIC_API_KEY", "METACULUS_TOKEN"):
        monkeypatch.delenv(key, raising=False)
    defaults = bot_main.FallTemplateBot2026._llm_config_defaults()
    assert defaults["base_rate"].model == defaults["default"].model == "openrouter/openai/gpt-4o"
    assert defaults["base_rate"] is not defaults["default"]
