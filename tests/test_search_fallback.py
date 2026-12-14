"""검색이 실패하면 AI 단독 조사로 넘어가기 (F029).

전에는 Keenable 검색이 오류를 내거나(인터넷 끊김, 429, 시간 초과, 이상한 응답) 검색어 AI가 실패하면
조사 단계가 통째로 멈춰서 그 문제는 예측 없이 '실패'로 끝났어요. 결과가 0개뿐이어도 예측 AI는
'결과 없음' 글만 읽었어요. 이제는
- 검색어 하나가 오류여도 남은 검색어는 계속 검색하고, 성공한 검색어만으로 조사 글을 만들어요.
  로그의 '🔎 검색 결과 수' 줄에 오류난 검색어는 '×'로 적고, 검색어마다 '⚠️ 검색 오류' 줄을 남겨요.
- 쓸 만한 결과가 하나도 없으면(모두 오류, 모두 0개, 섞임) 또는 검색어 AI가 실패하면, 검색 없는
  AI(자리 이름 fallback_researcher, Claude면 Sonnet)가 템플릿 조사 부탁 글로 조사해요. F025 전 조사와 같아요.
  조사 글 맨 위에 '[Search fallback] …' 한 줄을 붙여서 예측 AI와 공개 댓글이 검색 없는 조사인 줄 알아요.
  로그 '🛟 AI 단독 조사: <주소> · 까닭: … · 조사 글 n글자' 한 줄, 시험 실행 기록(latest.md)에 '검색 실패 (F029)' 칸.
- 미래 엿보기 막기(LeakGuardError)는 넘기지 않고 그대로 멈춰요. 채점이면 대신 쓸 AI도 검색 없는 AI인지 먼저 봐요.

F029 시험 조건은 '검색 오류를 흉내 낸 시험에서 예측이 끝까지 나옴'이에요. 인터넷은 쓰지 않아요.
"""
from __future__ import annotations

import asyncio
import io
import json
import logging
import socket
from urllib.error import HTTPError, URLError

import pytest
from forecasting_tools import ForecastBot, GeneralLlm

import main as bot_main
from bot import base_rate, config, leak_guard, run_report
from bot import search_fallback as sf
from bot import search_queries as sq
from bot.call_meter import PURPOSE_LABELS
from bot.dryrun import block_network
from bot.fake_llm import FAKE_PURPOSES, FAKE_QUERY_ANGLES, FAKE_RESEARCH, FakeLlm, fake_llms
from bot.fixtures import FIXTURE_KINDS, load_fixture_question
from bot.llm_setup import ai_model_names, choose_llms
from integrations.keenable_searcher import NO_RESULTS_TEXT, KeenableSearcher
from test_time_left import ALL_KINDS, question_with_cutoff

CLAUDE_ENV = {"ANTHROPIC_API_KEY": "sk-test-not-real"}
LABEL = "https://www.metaculus.com/questions/111/"


def _result(n: int) -> dict:
    return {
        "title": f"Title {n}",
        "url": f"https://example.org/{n}",
        "description": f"snippet {n}",
        "published_at": "2026-09-01T00:00:00Z",
    }


class ListSearcher:
    """검색어마다 정해 둔 결과 수를 주거나 오류를 내는 가짜 검색기(Keenable처럼 결과 목록 모양)."""

    def __init__(self, plan: dict | None = None) -> None:
        self.plan = plan or {}
        self.seen: list[str] = []
        self.last_result_count: int | None = None

    async def invoke_results(self, query: str) -> list[dict]:
        self.seen.append(query)
        self.last_result_count = None
        outcome = self.plan.get(query, 2)
        if isinstance(outcome, BaseException):
            raise outcome
        results = [_result(k) for k in range(1, outcome + 1)]
        self.last_result_count = len(results)
        return results


def _messages(caplog, mark: str) -> list[str]:
    return [r.getMessage() for r in caplog.records if r.getMessage().startswith(mark)]


# ---- 검색어 하나하나: 오류가 나도 남은 검색어는 계속 -----------------------------------------------


def test_one_failed_query_does_not_stop_the_others_by_hand(caplog):
    searcher = ListSearcher({"b": OSError("network down")})
    with caplog.at_level(logging.INFO):
        run = asyncio.run(sq.search_all(searcher, ["a", "b", "c"], label=LABEL, dates=False))
    assert searcher.seen == ["a", "b", "c"]
    assert run.queries == ["a", "b", "c"]
    assert run.counts == [2, None, 2]
    assert run.failed == 1
    assert run.usable
    # 조사 글은 성공한 검색어 둘만으로 만든 글과 글자까지 같아요(번호도 1 of 2, 2 of 2).
    alone = asyncio.run(sq.search_each(ListSearcher(), ["a", "c"], dates=False))
    assert run.text == alone
    assert run.text.startswith("Search query 1 of 2: a\n1. Title 1\n   https://example.org/1\n   snippet 1\n\n")
    assert "\n\nSearch query 2 of 2: c\n1. Title 1\n" in run.text
    assert _messages(caplog, "🔎 검색 결과 수:") == [f"🔎 검색 결과 수: {LABEL} · 검색어 3개 · 결과 4개 (2·×·2)"]
    assert _messages(caplog, "⚠️ 검색 오류:") == [f"⚠️ 검색 오류: {LABEL} · 검색어 2/3 'b' · OSError: network down"]


def test_every_query_failing_leaves_no_text_and_is_not_usable(caplog):
    searcher = ListSearcher({q: URLError("down") for q in ("a", "b", "c")})
    with caplog.at_level(logging.INFO):
        run = asyncio.run(sq.search_all(searcher, ["a", "b", "c"], label=LABEL))
    assert searcher.seen == ["a", "b", "c"]
    assert run.text == ""
    assert run.failed == 3
    assert not run.usable
    assert _messages(caplog, "🔎 검색 결과 수:") == [f"🔎 검색 결과 수: {LABEL} · 검색어 3개 · 결과 0개 (×·×·×)"]
    assert len(_messages(caplog, "⚠️ 검색 오류:")) == 3
    assert not _messages(caplog, "📏 조사 글 길이")  # 글을 만들지 않았어요


def test_every_query_with_zero_results_is_not_usable():
    run = asyncio.run(sq.search_all(ListSearcher({"a": 0, "b": 0}), ["a", "b"], dates=False))
    assert run.counts == [0, 0]
    assert run.failed == 0
    assert not run.usable
    assert run.text == f"Search query 1 of 2: a\n{NO_RESULTS_TEXT}\n\nSearch query 2 of 2: b\n{NO_RESULTS_TEXT}"


def test_one_result_anywhere_is_enough():
    run = asyncio.run(sq.search_all(ListSearcher({"a": 0, "b": OSError("x"), "c": 1}), ["a", "b", "c"]))
    assert run.usable
    assert run.counts == [0, None, 1]


def test_a_searcher_that_does_not_count_is_usable_when_it_answers():
    class Plain:
        async def invoke(self, query):
            return f"results for {query}"

    run = asyncio.run(sq.search_all(Plain(), ["x", "y"]))
    assert run.counts == [None, None]
    assert run.failed == 0
    assert run.usable  # 결과 수를 모르면 쓸 만하다고 봐요(글을 줬으니까요)
    assert run.text == "Search query 1 of 2: x\nresults for x\n\nSearch query 2 of 2: y\nresults for y"


def test_leak_guard_error_is_never_swallowed():
    searcher = ListSearcher({"b": leak_guard.LeakGuardError("no")})
    with pytest.raises(leak_guard.LeakGuardError):
        asyncio.run(sq.search_all(searcher, ["a", "b", "c"]))
    assert searcher.seen == ["a", "b"]


def test_search_each_keeps_working_with_some_failures_and_raises_when_all_fail():
    text = asyncio.run(sq.search_each(ListSearcher({"b": OSError("x")}), ["a", "b"], dates=False))
    assert text == asyncio.run(sq.search_each(ListSearcher(), ["a"], dates=False))
    first = OSError("first")
    with pytest.raises(sq.SearchFailed) as caught:
        asyncio.run(sq.search_each(ListSearcher({"a": first, "b": OSError("second")}), ["a", "b"]))
    assert caught.value.__cause__ is first


def test_count_line_marks_failed_queries_by_hand():
    assert (
        sq.search_count_line("L", [10, None, 3], failed={1})
        == "🔎 검색 결과 수: L · 검색어 3개 · 결과 13개 (10·×·3)"
    )
    # 모르는 검색어('?')가 있으면 합계도 몰라요. 실패한 검색어는 결과가 없다는 걸 알아요.
    assert (
        sq.search_count_line("L", [None, None, 3], failed={0})
        == "🔎 검색 결과 수: L · 검색어 3개 · 결과 알 수 없음 (×·?·3)"
    )
    assert sq.search_count_line("L", [1, 2]) == "🔎 검색 결과 수: L · 검색어 2개 · 결과 3개 (1·2)"  # 전과 같음


# ---- 진짜 Keenable 검색기에 오류 여러 가지 -----------------------------------------------------------


def _http_error(code: int) -> HTTPError:
    return HTTPError("https://api.keenable.ai/v1/search/public", code, "err", {}, io.BytesIO(b""))


ERROR_KINDS = {
    "url-error": lambda: URLError("Temporary failure in name resolution"),
    "http-429": lambda: _http_error(429),
    "http-500": lambda: _http_error(500),
    "timeout": lambda: socket.timeout("timed out"),
    "connection-reset": lambda: ConnectionResetError(104, "Connection reset by peer"),
    "bad-json": "not json",
    "no-results-key": {"items": []},
}


@pytest.fixture
def keenable(monkeypatch):
    """검색어마다 rule(query)가 정한 대로 답하는 가짜 Keenable. 목록이면 결과, 예외 만드는 함수면 그 오류,
    글자면 그 글을 응답 본문으로, 사전이면 그 사전을 JSON 응답으로."""
    import integrations.keenable_searcher as module

    seen: list[str] = []
    state = {"rule": lambda query: [_result(1), _result(2)]}

    def fake_urlopen(request, timeout=None):
        query = json.loads(request.data.decode("utf-8"))["query"]
        seen.append(query)
        outcome = state["rule"](query)
        if callable(outcome):
            raise outcome()
        if isinstance(outcome, str):
            return io.BytesIO(outcome.encode("utf-8"))
        if isinstance(outcome, dict):
            return io.BytesIO(json.dumps(outcome).encode("utf-8"))
        return io.BytesIO(json.dumps({"results": outcome}).encode("utf-8"))

    monkeypatch.setattr(module, "urlopen", fake_urlopen)
    return state, seen


@pytest.mark.parametrize("kind", list(ERROR_KINDS))
def test_real_keenable_searcher_errors_count_as_failed_queries(keenable, caplog, kind):
    state, seen = keenable
    bad = ERROR_KINDS[kind]
    state["rule"] = lambda query: bad if query == "bad" else [_result(1)]
    with caplog.at_level(logging.INFO):
        run = asyncio.run(sq.search_all(KeenableSearcher(), ["good", "bad", "also good"], label="L"))
    assert seen == ["good", "bad", "also good"]
    assert run.counts == [1, None, 1]
    assert run.failed == 1 and run.usable
    assert "Search query 2 of 2: also good" in run.text
    assert _messages(caplog, "🔎 검색 결과 수:") == ["🔎 검색 결과 수: L · 검색어 3개 · 결과 2개 (1·×·1)"]
    [warning] = _messages(caplog, "⚠️ 검색 오류:")
    assert warning.startswith("⚠️ 검색 오류: L · 검색어 2/3 'bad' · ")


# ---- 까닭 글 (영어는 조사 글 맨 위, 한국어는 로그) -------------------------------------------------------


def _run(counts, errors: dict[int, BaseException]):
    return sq.SearchRun(queries=[f"q{i}" for i in range(len(counts))], counts=counts, errors=errors, text="")


def test_reason_when_every_search_failed_by_hand():
    reason = sf.reason_for_run(_run([None, None, None], {i: URLError("x") for i in range(3)}))
    assert reason.en == "all 3 searches failed with errors"
    assert reason.ko == "검색어 3개 모두 오류 (URLError 3번)"


def test_reason_when_every_search_was_empty_by_hand():
    reason = sf.reason_for_run(_run([0, 0, 0, 0], {}))
    assert reason.en == "all 4 searches found no results"
    assert reason.ko == "검색어 4개 모두 결과 0개"


def test_reason_when_failures_and_empty_searches_mix_by_hand():
    errors = {0: URLError("x"), 2: socket.timeout("t"), 3: URLError("y")}
    reason = sf.reason_for_run(_run([None, 0, None, None, 0], errors))
    assert reason.en == "3 searches failed with errors and 2 found no results"
    assert reason.ko == "검색어 5개 중 오류 3개·결과 0개 2개 (URLError 2번·TimeoutError 1번)"
    one = sf.reason_for_run(_run([None, 0], {0: OSError("x")}))
    assert one.en == "1 search failed with an error and 1 found no results"


def test_reason_when_the_query_writer_failed_by_hand():
    reason = sf.reason_for_query_writer(sq.SearchQueryError("too few"))
    assert reason.en == "the search query writer failed"
    assert reason.ko == "검색어 AI 실패 (SearchQueryError)"


def test_note_tells_the_forecaster_there_was_no_search_by_hand():
    assert sf.fallback_note("all 3 searches failed with errors") == (
        "[Search fallback] Web search did not work for this question (all 3 searches failed with errors). "
        "The research below was written by an AI from its own knowledge, without searching the web, "
        "so it may be out of date and miss recent news."
    )


def test_fallback_line_by_hand():
    assert (
        sf.fallback_line(LABEL, "검색어 4개 모두 결과 0개", 12345)
        == f"🛟 AI 단독 조사: {LABEL} · 까닭: 검색어 4개 모두 결과 0개 · 조사 글 12,345글자"
    )
    assert sf.fallback_line(None, "x", 5) == "🛟 AI 단독 조사: - · 까닭: x · 조사 글 5글자"


# ---- 설정: 대신 쓸 AI 자리 ---------------------------------------------------------------------------


def test_claude_setup_has_a_fallback_researcher_without_search():
    llms = choose_llms(CLAUDE_ENV)
    fallback = llms["fallback_researcher"]
    assert fallback.model == config.CLAUDE_FALLBACK_RESEARCH_MODEL == "anthropic/claude-sonnet-5-5"
    assert fallback is not llms["default"]  # 계량기가 목적을 따로 세게 다른 객체
    leak_guard.check_researcher_allowed(fallback)  # 검색 없는 AI라 채점에서도 써요
    assert "anthropic/claude-sonnet-5-5" in ai_model_names(llms)


def test_fake_llms_and_meter_know_the_fallback_slot():
    assert "fallback_researcher" in FAKE_PURPOSES
    assert PURPOSE_LABELS["fallback_researcher"] == "AI 단독 조사"


def test_template_default_for_the_fallback_slot_is_the_template_forecaster():
    defaults = bot_main.FallTemplateBot2026._llm_config_defaults()
    assert "fallback_researcher" in defaults
    assert GeneralLlm.to_model_name(defaults["fallback_researcher"]) == GeneralLlm.to_model_name(defaults["default"])


# ---- 봇 조사 끝까지 (가짜 AI + 가짜 Keenable) ----------------------------------------------------------


def _bot(**overrides):
    llms = fake_llms()
    llms["researcher"] = choose_llms(CLAUDE_ENV)["researcher"]
    llms.update(overrides)
    bot = bot_main.build_bot("test_questions", llms)
    bot.publish_reports_to_metaculus = False
    return bot, llms


def _question(kind: str, with_cutoff: bool):
    question = question_with_cutoff(kind)
    if not with_cutoff:
        question.custom_metadata.pop(leak_guard.CUTOFF_KEY)
    return question


def _always_fail(query):
    return lambda: URLError("Temporary failure in name resolution")


class SilentQueryWriter(FakeLlm):
    """검색어를 하나도 안 주는 검색어 AI."""

    def __init__(self) -> None:
        super().__init__("query_writer")

    async def _mockable_direct_call_to_model(self, prompt):  # type: ignore[override]
        response = await super()._mockable_direct_call_to_model(prompt)
        return response.model_copy(update={"data": "I cannot help with that."})


class BrokenLlm(FakeLlm):
    """부르면 오류를 내는 AI(회사 서버 장애 흉내)."""

    async def _mockable_direct_call_to_model(self, prompt):  # type: ignore[override]
        self.calls += 1
        raise RuntimeError("AI service unavailable")


@pytest.mark.parametrize("kind", ALL_KINDS)
@pytest.mark.parametrize("with_cutoff", [False, True])
def test_bot_falls_back_to_ai_research_when_every_search_fails(keenable, caplog, kind, with_cutoff):
    state, seen = keenable
    state["rule"] = _always_fail
    bot, llms = _bot()
    question = _question(kind, with_cutoff)
    with caplog.at_level(logging.INFO), block_network() as attempts:
        research = asyncio.run(bot.run_research(question))
    assert attempts == []
    n = len(FAKE_QUERY_ANGLES)
    assert len(seen) == n  # 검색어마다 한 번씩 다 해 봤어요
    reason = f"all {n} searches failed with errors"
    expected = f"{sf.fallback_note(reason)}\n\n{FAKE_RESEARCH}"
    search_part, section = base_rate.split(research)
    assert search_part == expected
    assert section is not None  # 기준 확률 칸(F027)도 그대로 붙어요
    assert llms["fallback_researcher"].calls == 1
    assert llms["fallback_researcher"].prompts == [bot._get_research_prompt(question, "keenable")]
    label = question.page_url or "-"
    assert _messages(caplog, "🛟 AI 단독 조사:") == [
        f"🛟 AI 단독 조사: {label} · 까닭: 검색어 {n}개 모두 오류 (URLError {n}번) · 조사 글 {len(expected):,}글자"
    ]
    assert _messages(caplog, "🔎 검색 결과 수:") == [
        f"🔎 검색 결과 수: {label} · 검색어 {n}개 · 결과 0개 ({'·'.join(['×'] * n)})"
    ]


def test_bot_falls_back_when_every_search_is_empty(keenable, caplog):
    state, _ = keenable
    state["rule"] = lambda query: []
    bot, llms = _bot()
    question = load_fixture_question("binary")
    with caplog.at_level(logging.INFO):
        research = asyncio.run(bot.run_research(question))
    assert research.startswith(sf.fallback_note("all 4 searches found no results") + "\n\n" + FAKE_RESEARCH)
    assert llms["fallback_researcher"].calls == 1
    [line] = _messages(caplog, "🛟 AI 단독 조사:")
    assert f"{question.page_url} · 까닭: 검색어 4개 모두 결과 0개 · " in line


@pytest.mark.parametrize("writer", ["silent", "broken"])
def test_bot_falls_back_when_the_query_writer_fails(keenable, caplog, writer):
    _, seen = keenable
    query_writer = SilentQueryWriter() if writer == "silent" else BrokenLlm("query_writer")
    bot, llms = _bot(query_writer=query_writer)
    question = load_fixture_question("numeric")
    with caplog.at_level(logging.INFO):
        research = asyncio.run(bot.run_research(question))
    assert seen == []  # 검색어가 없어서 검색은 안 했어요
    assert research.startswith(sf.fallback_note("the search query writer failed") + "\n\n" + FAKE_RESEARCH)
    assert llms["fallback_researcher"].calls == 1
    [line] = _messages(caplog, "🛟 AI 단독 조사:")
    assert f"{question.page_url} · 까닭: 검색어 AI 실패 (" in line
    if writer == "silent":
        assert "까닭: 검색어 AI 실패 (SearchQueryError) · " in line
    assert len(_messages(caplog, "⚠️ 검색어 AI 실패:")) == 1


def test_bot_keeps_search_research_when_only_some_queries_fail(keenable, caplog):
    state, seen = keenable
    state["rule"] = lambda query: _always_fail(query) if query.endswith("official data") else [_result(1)]
    bot, llms = _bot()
    question = load_fixture_question("binary")
    with caplog.at_level(logging.INFO):
        research = asyncio.run(bot.run_research(question))
    assert len(seen) == 4
    assert research.startswith("Search query 1 of 3: ")
    assert "official data" not in base_rate.split(research)[0]
    assert llms["fallback_researcher"].calls == 0
    assert not _messages(caplog, "🛟 AI 단독 조사")
    assert _messages(caplog, "🔎 검색 결과 수:") == [
        f"🔎 검색 결과 수: {question.page_url} · 검색어 4개 · 결과 3개 (1·×·1·1)"
    ]


def test_bot_with_working_search_never_calls_the_fallback(keenable, caplog):
    bot, llms = _bot()
    question = load_fixture_question("multiple_choice")
    with caplog.at_level(logging.INFO):
        research = asyncio.run(bot.run_research(question))
    assert research.startswith("Search query 1 of 4: ")
    assert sf.NOTE_HEAD not in research
    assert llms["fallback_researcher"].calls == 0
    assert not _messages(caplog, "🛟") and not _messages(caplog, "⚠️ 검색")


def test_backtest_stops_before_searching_when_the_fallback_ai_can_search(keenable):
    """채점(기준 날짜 있음)이면 대신 쓸 AI도 날짜로 거를 수 없는 검색 AI인지 검색 전에 봐요(9조)."""
    _, seen = keenable
    bot, llms = _bot(fallback_researcher=GeneralLlm(model="openrouter/perplexity/sonar"))
    with pytest.raises(leak_guard.LeakGuardError):
        asyncio.run(bot.run_research(_question("binary", with_cutoff=True)))
    assert seen == []
    assert llms["query_writer"].calls == 0


def test_live_run_does_not_check_the_fallback_ai_for_search(keenable):
    """실전(기준 날짜 없음)은 템플릿처럼 아무 조사 AI나 써도 돼요. 검색이 잘 되면 대신 쓸 AI는 안 불려요."""
    bot, _ = _bot(fallback_researcher=GeneralLlm(model="openrouter/perplexity/sonar"))
    research = asyncio.run(bot.run_research(_question("binary", with_cutoff=False)))
    assert research.startswith("Search query 1 of 4: ")


def test_bot_stops_when_the_fallback_ai_also_fails(keenable, caplog):
    state, _ = keenable
    state["rule"] = _always_fail
    bot, llms = _bot(fallback_researcher=BrokenLlm("fallback_researcher"))
    question = load_fixture_question("binary")
    with caplog.at_level(logging.INFO), pytest.raises(Exception) as caught:
        asyncio.run(bot.run_research(question))
    assert "AI service unavailable" in str(caught.value) or "AI service unavailable" in repr(caught.value.__cause__)
    assert llms["fallback_researcher"].calls >= 1
    [line] = _messages(caplog, "🛟 AI 단독 조사 실패:")
    assert line.startswith(f"🛟 AI 단독 조사 실패: {question.page_url} · 까닭: 검색어 4개 모두 오류 (URLError 4번) · ")
    assert not _messages(caplog, "🛟 AI 단독 조사:")


def test_bot_never_turns_a_leak_guard_stop_into_ai_research(keenable):
    state, _ = keenable
    state["rule"] = lambda query: (lambda: leak_guard.LeakGuardError("cutoff broken"))
    bot, llms = _bot()
    with pytest.raises(leak_guard.LeakGuardError):
        asyncio.run(bot.run_research(load_fixture_question("binary")))
    assert llms["fallback_researcher"].calls == 0


def test_query_writer_leak_guard_stop_is_not_turned_into_ai_research(keenable):
    """검색어 단계에서 미래 엿보기 막기가 걸려도 AI 단독 조사로 넘기지 않고 멈춰요."""

    class GuardedWriter(FakeLlm):
        async def _mockable_direct_call_to_model(self, prompt):  # type: ignore[override]
            raise leak_guard.LeakGuardError("cutoff broken")

    _, seen = keenable
    bot, llms = _bot(query_writer=GuardedWriter("query_writer"))
    with pytest.raises(leak_guard.LeakGuardError):
        asyncio.run(bot.run_research(load_fixture_question("binary")))
    assert seen == []
    assert llms["fallback_researcher"].calls == 0


# ---- F029 시험 조건: 검색 오류를 흉내 내도 예측이 끝까지 나옴 ---------------------------------------------


FAILURES = {
    "all-errors": lambda query: _always_fail(query),
    "http-429": lambda query: (lambda: _http_error(429)),
    "all-empty": lambda query: [],
    "bad-json": lambda query: "<html>gateway error</html>",
}


@pytest.mark.parametrize("failure", list(FAILURES) + ["query-writer"])
def test_forecasts_finish_for_every_question_type_when_search_fails(keenable, caplog, failure):
    state, _ = keenable
    overrides = {}
    if failure == "query-writer":
        overrides["query_writer"] = BrokenLlm("query_writer")
    else:
        state["rule"] = FAILURES[failure]
    bot, llms = _bot(**overrides)
    questions = [load_fixture_question(kind) for kind in FIXTURE_KINDS]
    with caplog.at_level(logging.INFO), block_network() as attempts:
        reports = asyncio.run(bot.forecast_questions(questions, return_exceptions=True))
        ForecastBot.log_report_summary(reports)
    assert attempts == []
    assert not [r for r in reports if isinstance(r, BaseException)]
    assert len(reports) == len(FIXTURE_KINDS)
    for report in reports:
        assert report.prediction is not None
        # 공개 댓글 조사 칸에도 검색 없는 조사였다고 보여요(10조: 봇이 실제로 한 것만).
        assert sf.NOTE_HEAD in report.explanation
        assert report.first_rationale.startswith("## R1: Forecaster 1 Reasoning (model: dryrun/fake-default)\n")  # F032
    assert llms["fallback_researcher"].calls == len(FIXTURE_KINDS)
    assert len(_messages(caplog, "🛟 AI 단독 조사:")) == len(FIXTURE_KINDS)
    assert "Failed to get first rationale" not in caplog.text
    comment_lines = _messages(caplog, "💬 해설 댓글:")
    assert len(comment_lines) == len(FIXTURE_KINDS) and all(" · 차례 맞음 · " in line for line in comment_lines)


def test_forecasts_finish_with_the_real_searcher_when_the_internet_is_cut(caplog):
    """가짜 응답 없이 진짜 Keenable 검색기·진짜 urlopen을 쓰고 인터넷 연결만 끊어요(GitHub Actions에서 Keenable이
    안 닿을 때와 같은 모양). 검색어마다 연결을 시도하다 오류가 나고, 네 문제 모두 AI 단독 조사로 예측이 나와요."""
    bot, llms = _bot()
    questions = [load_fixture_question(kind) for kind in FIXTURE_KINDS]
    with caplog.at_level(logging.INFO), block_network() as attempts:
        reports = asyncio.run(bot.forecast_questions(questions, return_exceptions=True))
    assert not [r for r in reports if isinstance(r, BaseException)]
    assert all(r.prediction is not None for r in reports)
    n = len(FAKE_QUERY_ANGLES)
    assert len(attempts) == len(FIXTURE_KINDS) * n  # 검색어마다 한 번씩 연결을 시도했어요(AI는 가짜라 0번)
    lines = _messages(caplog, "🛟 AI 단독 조사:")
    assert len(lines) == len(FIXTURE_KINDS)
    assert all(f"· 까닭: 검색어 {n}개 모두 오류 (URLError {n}번) · " in line for line in lines)
    assert llms["fallback_researcher"].calls == len(FIXTURE_KINDS)


def test_without_fallback_the_same_search_failure_used_to_fail_the_question(keenable, monkeypatch):
    """대조 시험: 대신 쓸 AI로 넘기는 길을 끄면(옛 동작) 같은 검색 오류에 문제가 실패해요."""
    state, _ = keenable
    state["rule"] = _always_fail

    async def old_way(question, *, searcher, query_writer, fallback_llm, prompt, label, today):
        queries = await sq.make_search_queries(question, query_writer)
        return await sq.search_each(searcher, queries, label=label, today=today)

    monkeypatch.setattr(sf, "research_with_fallback", old_way)
    bot, _ = _bot()
    [report] = asyncio.run(bot.forecast_questions([load_fixture_question("binary")], return_exceptions=True))
    assert isinstance(report, BaseException)


# ---- 시험 실행 기록(latest.md) ---------------------------------------------------------------------------

_P = "2026-12-13 10:00:00,000 - bot.search_queries - INFO - "


def test_search_section_counts_failed_queries_by_hand():
    log = (
        f"{_P}🔎 검색 결과 수: https://www.metaculus.com/questions/1/ · 검색어 4개 · 결과 12개 (10·×·2·×)\n"
        f"{_P}🔎 검색 결과 수: https://www.metaculus.com/questions/2/ · 검색어 3개 · 결과 0개 (×·×·×)\n"
    )
    lines = run_report.search_section(log)
    assert (
        "- 한 줄 판정: 검색 결과 12개 (검색한 문제 2개, 검색어 7개, 결과 0개인 검색어 0개, 오류로 실패한 검색어 5개)"
        in lines
    )
    assert "- https://www.metaculus.com/questions/2/ · 검색어 3개 · 결과 0개 (×·×·×)" in lines


def test_search_section_reads_the_failed_line_the_bot_writes():
    line = sq.search_count_line("https://www.metaculus.com/questions/9/", [3, None], failed={1})
    lines = run_report.search_section(f"{_P}{line}\n")
    assert "- 한 줄 판정: 검색 결과 3개 (검색한 문제 1개, 검색어 2개, 결과 0개인 검색어 0개, 오류로 실패한 검색어 1개)" in lines


def test_fallback_section_by_hand():
    log = (
        f"{_P}🛟 AI 단독 조사: https://www.metaculus.com/questions/1/ · 까닭: 검색어 4개 모두 오류 (URLError 4번) · 조사 글 2,345글자\n"
        "noise\n"
        f"{_P}🛟 AI 단독 조사: https://www.metaculus.com/questions/2/ · 까닭: 검색어 AI 실패 (SearchQueryError) · 조사 글 1,000글자\n"
        f"{_P}🛟 AI 단독 조사 실패: https://www.metaculus.com/questions/3/ · 까닭: 검색어 3개 모두 결과 0개 · RuntimeError: boom\n"
    )
    assert run_report.fallback_section(log) == [
        "## 검색 실패 (F029)",
        "",
        "- 한 줄 판정: AI 단독 조사로 넘어간 문제 2개 · AI 단독 조사도 실패한 문제 1개",
        "",
        "- https://www.metaculus.com/questions/1/ · 까닭: 검색어 4개 모두 오류 (URLError 4번) · 조사 글 2,345글자",
        "- https://www.metaculus.com/questions/2/ · 까닭: 검색어 AI 실패 (SearchQueryError) · 조사 글 1,000글자",
        "- 실패: https://www.metaculus.com/questions/3/ · 까닭: 검색어 3개 모두 결과 0개 · RuntimeError: boom",
    ]


def test_fallback_section_without_fallbacks():
    assert run_report.fallback_section("nothing here\n") == [
        "## 검색 실패 (F029)",
        "",
        "- 한 줄 판정: AI 단독 조사로 넘어간 문제 0개",
    ]


def test_fallback_section_reads_the_line_the_bot_writes():
    line = sf.fallback_line("https://www.metaculus.com/questions/5/", "검색어 4개 모두 결과 0개", 999)
    assert run_report.fallback_section(f"{_P}{line}\n")[2] == "- 한 줄 판정: AI 단독 조사로 넘어간 문제 1개"


def test_report_puts_the_fallback_section_after_search_and_before_comments():
    report = run_report.build_report("", {"SHA": "abc", "OUTCOME": "success"}, now=_now())
    assert report.index("## 검색 (F025)") < report.index("## 검색 실패 (F029)") < report.index("## 해설 댓글 (F095)")


def _now():
    from datetime import datetime, timezone

    return datetime(2026, 12, 13, 10, 0, tzinfo=timezone.utc)
