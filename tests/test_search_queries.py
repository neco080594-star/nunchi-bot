"""검색어 만들기 시험 (F024): 문제마다 검색어 3~5개.

왜 필요한가:
- 템플릿의 Keenable 조사는 문제 제목 한 줄을 그대로 검색어로 써요(main.py run_research). 제목은
  'Will ... before January 1, 2030?' 같은 긴 질문이라 뉴스 검색에 잘 안 맞고, 한 가지 각도만 봐요.
- 설계서 4장 '조사': 검색어를 만들고, 최신 뉴스와 기준 확률을 찾고, 날짜를 붙여 요약.
  이 기능은 그 첫 단계예요. Keenable을 실제 조사 도구로 켜는 건 F025(live)예요.

정한 규칙 (bot/search_queries.py):
- 부탁 글: 첫 줄 표시 + 문제 덩어리(F021) + 남은 기간(F022) + '아직 안 끝났음' 두 문장(F023) +
  각도 안내 + 'Query: '로 시작하는 줄만 쓰라는 형식 줄.
- 답 읽기: 'Query:'(대소문자 무관, 번호·글머리표·굵은 글씨 허용)로 시작하는 줄만 검색어로 받아요.
  앞뒤 따옴표 한 쌍과 겹친 빈칸을 정리하고, 빈 것·150글자 넘는 것은 버리고, 같은 검색어(대소문자·빈칸
  무시)는 처음 것만 남겨요.
- 3개 이상이면 앞에서 5개까지 써요. 3개 미만이면 한 번 더 물어요(설정 2번). 그래도 모자라면 멈춰요
  (검색 실패를 AI 단독 조사로 넘기는 건 F029).
- 봇: 조사 도구가 keenable일 때만 검색어 AI(query_writer)를 부르고, 검색어마다 차례로 검색해요.
  조사 도구가 검색 없는 AI면 부르지 않아요. Claude 설정의 조사 도구는 F025부터 keenable이에요.
- 채점(기준 날짜 있음)이면 검색어 AI도 날짜로 거를 수 없는 검색 AI면 멈춰요(9조).

기대 글은 손으로 적은 글이에요. 코드로 기대값을 만들지 않아요.
"""
from __future__ import annotations

import asyncio
import copy
import io
import json
from datetime import date, datetime, timezone

import pytest
from forecasting_tools import GeneralLlm

import main as bot_main
from bot import config, leak_guard
from bot import search_queries as sq
from bot.call_meter import PURPOSE_LABELS
from bot.fake_llm import fake_answer, fake_llms
from bot.fixtures import load_fixture_question
from bot.leak_guard import LeakGuardError
from bot.llm_setup import choose_llms
from bot.question_context import question_context, time_left_context
from test_time_left import ALL_KINDS, question_with_cutoff

UTC = timezone.utc

FIRST_LINE = "You write web search queries for a superforecaster's research assistant."
SECOND_LINE = "The research assistant will run each query on a news search engine and report what it finds."
NOT_RESOLVED = (
    "This question is still open and has not resolved yet. "
    "Do not assume it has already resolved, even if you think you remember the outcome "
    "or a date in it seems to have passed."
)
INSTRUCTIONS = (
    "Write between 3 and 5 search queries that would find the most useful information for forecasting this question.\n"
    "Cover different angles, for example:\n"
    "- the latest news about the main subject of the question\n"
    "- the source or data that the resolution criteria say will decide the outcome\n"
    "- scheduled events or deadlines before the resolution date\n"
    "- how often similar things have happened before\n"
    "Make each query short (about 3 to 12 words) and specific, the way a person types into a search engine, "
    "with names, places and dates where they help. Do not use quotation marks or search operators.\n"
    "Do not put an answer or an assumed outcome in a query.\n"
    "\n"
    'Write each query on its own line, starting with "Query: ". Write nothing else.'
)

# 가짜 AI가 가짜 예/아니오 문제에 내는 검색어 (제목 앞 여섯 낱말 + 각도 낱말, 손으로 적음)
BINARY_FAKE_QUERIES = [
    "Will the fictional city of Nunchiville latest news",
    "Will the fictional city of Nunchiville official data",
    "Will the fictional city of Nunchiville upcoming events",
    "Will the fictional city of Nunchiville past cases",
]


# ---- 설정값 ------------------------------------------------------------------------------------


def test_config_values():
    assert config.SEARCH_QUERIES_MIN == 3
    assert config.SEARCH_QUERIES_MAX == 5
    assert config.SEARCH_QUERY_MAX_CHARS == 150
    assert config.SEARCH_QUERY_ATTEMPTS == 2


# ---- 부탁 글 -----------------------------------------------------------------------------------


@pytest.mark.parametrize("kind", ALL_KINDS)
def test_prompt_is_the_whole_question_then_the_rules_by_hand(kind):
    question = question_with_cutoff(kind)  # 기준 날짜를 붙여 '오늘'을 고정해요(2026-09-30)
    expected = (
        f"{FIRST_LINE}\n{SECOND_LINE}\n\n"
        f"{question_context(question)}\n\n"
        f"{time_left_context(question)}\n\n"
        f"{NOT_RESOLVED}\n\n"
        f"{INSTRUCTIONS}"
    )
    assert sq.search_query_prompt(question) == expected


def test_prompt_for_the_binary_fake_question_counts_from_the_cutoff_by_hand():
    # 기준 날짜 2026-10-01 00:00 UTC → '오늘'은 바로 앞 순간인 2026-09-30 (F088과 같은 규칙)
    # 마감 2029-12-01까지 1157일(10-01→3년 뒤 10-01 1096일(2028-02-29 포함) + 10월 31 + 11월 30),
    # 해결 예정 2030-01-01까지 1188일(+12월 31). 1157/365.25 = 3.17년, 1188/365.25 = 3.25년.
    prompt = sq.search_query_prompt(question_with_cutoff("binary"))
    assert (
        "Time left, counted from today (2026-09-30 UTC):\n"
        "- Until forecasting closes: 1157 days (about 3.2 years)\n"
        "- Until scheduled resolution: 1188 days (about 3.3 years)"
    ) in prompt
    assert "Question: Will the fictional city of Nunchiville open its second subway line before January 1, 2030?" in prompt
    assert str(datetime.now(UTC).date()) not in prompt


def test_prompt_numbers_follow_the_config(monkeypatch):
    monkeypatch.setattr(config, "SEARCH_QUERIES_MIN", 2)
    monkeypatch.setattr(config, "SEARCH_QUERIES_MAX", 4)
    prompt = sq.search_query_prompt(question_with_cutoff("binary"))
    assert "Write between 2 and 4 search queries" in prompt
    assert "between 3 and 5" not in prompt


def test_prompt_has_no_indented_lines_and_no_none():
    for kind in ALL_KINDS:
        prompt = sq.search_query_prompt(question_with_cutoff(kind))
        assert "None" not in prompt
        assert all(line == line.lstrip() for line in prompt.splitlines())


def test_prompt_never_carries_the_answer():
    question = question_with_cutoff("binary")
    question.resolution_string = "yes-THE-ANSWER"
    question.actual_resolution_time = datetime(2027, 3, 3, tzinfo=UTC)
    prompt = sq.search_query_prompt(question)
    assert "THE-ANSWER" not in prompt
    assert "2027-03-03" not in prompt


def test_prompt_is_not_mistaken_for_another_kind_of_request():
    # 가짜 AI는 부탁 글 속 표시 글자로 종류를 알아봐요. 다른 부탁의 표시가 섞이면 안 돼요.
    prompt = sq.search_query_prompt(question_with_cutoff("multiple_choice"))
    for other_mark in (
        "You are an assistant to a superforecaster",
        "You are a data analyst helping to convert text into structured data",
        "Please summarize the following research",
        'final answer as: "Probability: ZZ%"',
        "final probabilities for the N options",
        "Percentile 1: XX (lowest number value)",
    ):
        assert other_mark not in prompt


# ---- 답 읽기 -----------------------------------------------------------------------------------


def test_parse_plain_lines():
    assert sq.parse_search_queries("Query: alpha one\nQuery: beta two\nQuery: gamma three") == [
        "alpha one",
        "beta two",
        "gamma three",
    ]


def test_parse_accepts_numbers_bullets_and_bold():
    text = "\n".join(
        [
            "1. Query: first one",
            "2) Query: second one",
            "- Query: third one",
            "* query: fourth one",
            "**Query 5:** fifth one",
            "- **Query:** sixth one",
            "(7) QUERY 7: seventh one",
            "• Query: eighth one",
        ]
    )
    assert sq.parse_search_queries(text) == [
        "first one",
        "second one",
        "third one",
        "fourth one",
        "fifth one",
        "sixth one",
        "seventh one",
        "eighth one",
    ]


def test_parse_skips_lines_without_the_query_mark():
    text = (
        "Here are some search queries for this question:\n"
        "\n"
        "Queries:\n"
        "Query: Nunchiville subway line 2 opening date\n"
        "This one looks for the official schedule.\n"
        "Search query: not taken\n"
        "Query: Nunchiville transit authority budget 2029\n"
        "```\n"
        "Query: Nunchiville subway construction delays\n"
    )
    assert sq.parse_search_queries(text) == [
        "Nunchiville subway line 2 opening date",
        "Nunchiville transit authority budget 2029",
        "Nunchiville subway construction delays",
    ]


def test_parse_removes_one_pair_of_wrapping_quotes_and_extra_spaces():
    text = "\n".join(
        [
            'Query: "Nunchiville   subway"',
            "Query: 'museum visitors 2028'",
            "Query: “council election poll”",
            "Query: ‘gold medals record’",
            "Query: `ferry return date`",
            'Query: Nunchiville "Line 2" opening',  # 가운데 따옴표는 그대로
            'Query: "unpaired start',  # 짝이 안 맞으면 그대로
        ]
    )
    assert sq.parse_search_queries(text) == [
        "Nunchiville subway",
        "museum visitors 2028",
        "council election poll",
        "gold medals record",
        "ferry return date",
        'Nunchiville "Line 2" opening',
        '"unpaired start',
    ]


def test_parse_drops_duplicates_keeping_the_first_spelling():
    text = "Query: Nunchiville Subway\nQuery: nunchiville   subway\nQuery: NUNCHIVILLE SUBWAY \nQuery: other"
    assert sq.parse_search_queries(text) == ["Nunchiville Subway", "other"]


def test_parse_drops_empty_and_too_long_queries():
    exactly = "a" * 150
    too_long = "b" * 151
    text = f"Query:\nQuery:    \nQuery: \"\"\nQuery: {exactly}\nQuery: {too_long}\nQuery: ok"
    assert sq.parse_search_queries(text) == [exactly, "ok"]


def test_parse_long_limit_follows_the_config(monkeypatch):
    monkeypatch.setattr(config, "SEARCH_QUERY_MAX_CHARS", 10)
    assert sq.parse_search_queries("Query: 0123456789\nQuery: 0123456789x") == ["0123456789"]


def test_parse_of_nothing_is_empty():
    assert sq.parse_search_queries("") == []
    assert sq.parse_search_queries("I cannot help with that.") == []


# ---- 검색어 만들기 (AI에게 묻기) -------------------------------------------------------------------


class ScriptedLlm(GeneralLlm):
    """정해 둔 답을 차례로 내는 가짜 AI. 받은 부탁을 적어요."""

    def __init__(self, *answers: str) -> None:
        super().__init__(model="dryrun/scripted", allowed_tries=1)
        self.answers = list(answers)
        self.prompts: list[str] = []

    async def invoke(self, prompt, *args, **kwargs) -> str:  # type: ignore[override]
        self.prompts.append(prompt)
        return self.answers.pop(0)


def lines(*queries: str) -> str:
    return "\n".join(f"Query: {q}" for q in queries)


def make(question, llm):
    return asyncio.run(sq.make_search_queries(question, llm))


def test_make_asks_once_with_the_prompt_and_returns_the_queries():
    question = question_with_cutoff("numeric")
    llm = ScriptedLlm(lines("q one", "q two", "q three", "q four"))
    assert make(question, llm) == ["q one", "q two", "q three", "q four"]
    assert llm.prompts == [sq.search_query_prompt(question)]


@pytest.mark.parametrize(
    "given, expected",
    [
        (["a1", "a2", "a3"], ["a1", "a2", "a3"]),  # 3개: 아래 끝
        (["a1", "a2", "a3", "a4", "a5"], ["a1", "a2", "a3", "a4", "a5"]),  # 5개: 위 끝
        (["a1", "a2", "a3", "a4", "a5", "a6", "a7"], ["a1", "a2", "a3", "a4", "a5"]),  # 7개 → 앞 5개
    ],
)
def test_make_keeps_three_to_five(given, expected):
    llm = ScriptedLlm(lines(*given))
    assert make(question_with_cutoff("binary"), llm) == expected
    assert len(llm.prompts) == 1


def test_make_counts_after_dropping_duplicates():
    # 4줄이지만 같은 것이 둘이라 3개 → 통과
    llm = ScriptedLlm(lines("same", "SAME", "two", "three"))
    assert make(question_with_cutoff("binary"), llm) == ["same", "two", "three"]


def test_make_asks_again_when_there_are_too_few():
    question = question_with_cutoff("discrete")
    llm = ScriptedLlm(lines("only", "two"), lines("b1", "b2", "b3", "b4"))
    assert make(question, llm) == ["b1", "b2", "b3", "b4"]
    assert llm.prompts == [sq.search_query_prompt(question)] * 2  # 두 번째도 같은 부탁 글


def test_make_stops_after_the_set_number_of_tries():
    llm = ScriptedLlm(lines("one", "two"), "Sorry, no queries.", lines("c1", "c2", "c3"))
    with pytest.raises(sq.SearchQueryError) as error:
        make(question_with_cutoff("binary"), llm)
    assert len(llm.prompts) == 2  # 설정 2번에서 멈추고 세 번째 답은 안 받아요
    assert "2번" in str(error.value) and "0개" in str(error.value)


def test_make_tries_follow_the_config(monkeypatch):
    monkeypatch.setattr(config, "SEARCH_QUERY_ATTEMPTS", 3)
    llm = ScriptedLlm(lines("one"), lines("one", "two"), lines("c1", "c2", "c3"))
    assert make(question_with_cutoff("binary"), llm) == ["c1", "c2", "c3"]
    assert len(llm.prompts) == 3


def test_make_min_and_max_follow_the_config(monkeypatch):
    monkeypatch.setattr(config, "SEARCH_QUERIES_MIN", 1)
    monkeypatch.setattr(config, "SEARCH_QUERIES_MAX", 2)
    assert make(question_with_cutoff("binary"), ScriptedLlm(lines("x"))) == ["x"]
    assert make(question_with_cutoff("binary"), ScriptedLlm(lines("x", "y", "z"))) == ["x", "y"]


# ---- 검색어마다 검색하기 ------------------------------------------------------------------------


class RecordingSearcher:
    def __init__(self) -> None:
        self.queries: list[str] = []

    async def invoke(self, query: str) -> str:
        self.queries.append(query)
        return f"results for {query}"


def test_search_each_runs_every_query_in_order_and_labels_the_results_by_hand():
    searcher = RecordingSearcher()
    text = asyncio.run(sq.search_each(searcher, ["first q", "second q", "third q"]))
    assert searcher.queries == ["first q", "second q", "third q"]
    assert text == (
        "Search query 1 of 3: first q\n"
        "results for first q\n"
        "\n"
        "Search query 2 of 3: second q\n"
        "results for second q\n"
        "\n"
        "Search query 3 of 3: third q\n"
        "results for third q"
    )


# ---- 가짜 AI ---------------------------------------------------------------------------------


def test_fake_ai_has_a_query_writer():
    assert "query_writer" in fake_llms()


def test_fake_ai_writes_four_queries_for_the_binary_fake_question_by_hand():
    prompt = sq.search_query_prompt(question_with_cutoff("binary"))
    assert sq.parse_search_queries(fake_answer(prompt)) == BINARY_FAKE_QUERIES


@pytest.mark.parametrize("kind", ALL_KINDS)
def test_fake_ai_gives_three_to_five_queries_for_every_kind(kind):
    question = question_with_cutoff(kind)
    queries = make(question, fake_llms()["query_writer"])
    assert 3 <= len(queries) <= 5
    first_words = question.question_text.split()[:3]
    assert all(" ".join(first_words) in q for q in queries)


# ---- 봇 조사 단계 (main.py) -------------------------------------------------------------------


class _FakeKeenableResponse(io.BytesIO):
    """urlopen이 돌려주는 응답 흉내."""


@pytest.fixture
def keenable_requests(monkeypatch):
    """Keenable 대신 검색어를 제목에 담은 가짜 결과 하나를 돌려줘요. 받은 부탁을 적어요."""
    import integrations.keenable_searcher as keenable

    requests: list[dict] = []

    def fake_urlopen(request, timeout=None):
        payload = json.loads(request.data.decode("utf-8"))
        requests.append(payload)
        body = {
            "results": [
                {
                    "title": f"Result about {payload['query']}",
                    "url": f"https://example.org/{len(requests)}",
                    "description": "snippet",
                    "published_at": "2026-09-01T00:00:00Z",
                }
            ]
        }
        return _FakeKeenableResponse(json.dumps(body).encode("utf-8"))

    monkeypatch.setattr(keenable, "urlopen", fake_urlopen)
    return requests


def _bot(researcher="keenable", **changes):
    llms = fake_llms()
    llms["researcher"] = researcher
    llms.update(changes)
    bot = bot_main.build_bot("test_questions", llms)
    bot.publish_reports_to_metaculus = False
    return bot, llms


@pytest.mark.parametrize("kind", ALL_KINDS)
@pytest.mark.parametrize("with_cutoff", [False, True])
def test_keenable_research_searches_three_to_five_queries_made_by_the_ai(keenable_requests, kind, with_cutoff):
    bot, llms = _bot()
    question = question_with_cutoff(kind)
    if not with_cutoff:
        question.custom_metadata.pop(leak_guard.CUTOFF_KEY)  # 실전처럼 기준 날짜 없음
    research = asyncio.run(bot.run_research(question))

    writer = llms["query_writer"]
    assert writer.calls == 1
    assert writer.prompts == [sq.search_query_prompt(question)]
    expected = sq.parse_search_queries(fake_answer(writer.prompts[0]))
    searched = [r["query"] for r in keenable_requests]
    assert searched == expected
    assert 3 <= len(searched) <= 5
    assert question.question_text not in searched  # 제목 한 줄 검색(템플릿)은 이제 안 해요
    for n, query in enumerate(searched, start=1):
        assert f"Search query {n} of {len(searched)}: {query}" in research
        assert f"Result about {query}" in research
    assert llms["researcher"] == "keenable"


def test_keenable_research_for_the_binary_fake_question_by_hand(keenable_requests):
    bot, _ = _bot()
    research = asyncio.run(bot.run_research(load_fixture_question("binary")))
    assert [r["query"] for r in keenable_requests] == BINARY_FAKE_QUERIES
    days = (datetime.now(UTC).date() - date(2026, 9, 1)).days
    assert research.startswith(
        "Search query 1 of 4: Will the fictional city of Nunchiville latest news\n"
        "1. Result about Will the fictional city of Nunchiville latest news\n"
        "   https://example.org/1\n"
        f"   Published: 2026-09-01 ({days:,} days before today)\n"  # 날짜 줄 (F026)
        "   snippet\n"
        "\n"
        "Search query 2 of 4: Will the fictional city of Nunchiville official data\n"
    )


def test_keenable_research_falls_back_when_the_ai_gives_too_few_queries(keenable_requests):
    # F024 때는 여기서 멈췄어요(SearchQueryError). F029부터는 검색 없는 AI가 대신 조사해요(bot/search_fallback.py).
    writer = ScriptedLlm(lines("one"), lines("one", "two"))
    bot, llms = _bot(query_writer=writer)
    research = asyncio.run(bot.run_research(load_fixture_question("binary")))
    assert keenable_requests == []  # 검색은 하지 않아요
    assert research.startswith("[Search fallback] Web search did not work for this question (the search query writer failed).")
    assert llms["fallback_researcher"].calls == 1


@pytest.mark.parametrize(
    "writer",
    [
        GeneralLlm(model="perplexity/sonar-pro"),
        GeneralLlm(model="openrouter/openai/gpt-4o-search-preview"),
    ],
)
def test_backtest_refuses_a_query_writer_that_searches_without_date_limits(keenable_requests, writer):
    bot, _ = _bot(query_writer=writer)
    question = question_with_cutoff("binary")
    with pytest.raises(LeakGuardError):
        asyncio.run(bot.run_research(question))
    assert keenable_requests == []


def test_live_run_does_not_check_the_query_writer(keenable_requests):
    # 실전(기준 날짜 없음)에는 미래 엿보기가 없어서 검사하지 않아요. 템플릿 다른 조사 도구와 같아요.
    writer = ScriptedLlm(lines("l1", "l2", "l3"))
    writer.model = "perplexity/sonar-pro"
    bot, _ = _bot(query_writer=writer)
    asyncio.run(bot.run_research(load_fixture_question("binary")))
    assert [r["query"] for r in keenable_requests] == ["l1", "l2", "l3"]


@pytest.mark.parametrize("kind", ALL_KINDS)
def test_research_without_keenable_does_not_call_the_query_writer(kind):
    # 조사 도구가 검색 없는 AI면 검색어 AI를 부르지 않아요(비용 0). Claude 설정은 F025부터 keenable이에요.
    llms = fake_llms()
    bot = bot_main.build_bot("test_questions", llms)
    asyncio.run(bot.run_research(question_with_cutoff(kind)))
    assert llms["query_writer"].calls == 0
    assert llms["researcher"].calls == 1


# ---- 모델 자리 ---------------------------------------------------------------------------------


def test_claude_setup_uses_the_helper_model_for_queries():
    llms = choose_llms({"ANTHROPIC_API_KEY": "sk-test-not-real"})
    assert llms["query_writer"].model == "anthropic/claude-haiku-5-5"
    assert llms["query_writer"] is not llms["summarizer"]  # 계량기가 목적을 따로 세게 다른 객체


def test_template_defaults_add_a_query_writer_like_the_summarizer(monkeypatch):
    monkeypatch.setenv("OPENROUTER_API_KEY", "sk-or-test")
    for key in ("OPENAI_API_KEY", "ANTHROPIC_API_KEY", "METACULUS_TOKEN"):
        monkeypatch.delenv(key, raising=False)
    defaults = bot_main.FallTemplateBot2026._llm_config_defaults()
    assert set(defaults) == {
        "default", "summarizer", "researcher", "parser", "query_writer", "base_rate", "fallback_researcher"
    }
    assert defaults["query_writer"].model == defaults["summarizer"].model == "openrouter/openai/gpt-4o-mini"
    assert defaults["query_writer"] is not defaults["summarizer"]


def test_bot_with_missing_query_writer_falls_back_to_the_default():
    llms = fake_llms()
    del llms["query_writer"]
    bot = bot_main.build_bot("test_questions", llms)
    assert isinstance(bot.get_llm("query_writer"), GeneralLlm)


def test_call_meter_names_the_query_writer():
    assert PURPOSE_LABELS["query_writer"] == "검색어"
    assert list(PURPOSE_LABELS) == [
        "query_writer", "researcher", "fallback_researcher", "base_rate", "summarizer", "default", "parser"
    ]
