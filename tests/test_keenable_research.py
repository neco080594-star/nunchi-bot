"""Keenable 검색을 조사에 연결 (F025).

전에는 Claude 설정의 조사 도구가 검색 없는 Claude(기억만으로 조사)였어요. 이제 키 없이 쓰는
Keenable 검색이 조사 도구예요. 검색어 AI(F024)가 검색어 3~5개를 만들고 하나씩 검색해요.

F025 시험 조건은 '[test] 실행 로그에 검색 결과 수가 1 이상'이에요. 그래서
- 검색기(KeenableSearcher)가 마지막 검색의 결과 수를 기억하고(last_result_count),
- 문제마다 로그에 '🔎 검색 결과 수: <문제 주소> · 검색어 n개 · 결과 m개 (검색어별)' 한 줄을 남기고,
- 시험 실행 기록(latest.md)에 '검색' 칸을 만들어 그 줄들을 모아요(bot/run_report.py).

기대 글은 손으로 적었어요. 인터넷은 쓰지 않아요(가짜 Keenable 응답).
"""
from __future__ import annotations

import asyncio
import io
import json
import logging

import pytest

import main as bot_main
from bot import config, leak_guard, run_report
from bot import search_queries as sq
from bot.fake_llm import fake_llms
from bot.fixtures import load_fixture_question
from bot.llm_setup import choose_llms, describe_llms
from integrations.keenable_searcher import KeenableSearcher
from test_time_left import ALL_KINDS, question_with_cutoff

CLAUDE_ENV = {"ANTHROPIC_API_KEY": "sk-test-not-real"}


class _FakeResponse(io.BytesIO):
    """urlopen이 돌려주는 응답 흉내."""


def _result(n: int, published: str = "2026-09-01T00:00:00Z") -> dict:
    return {
        "title": f"Title {n}",
        "url": f"https://example.org/{n}",
        "description": f"snippet {n}",
        "published_at": published,
    }


@pytest.fixture
def keenable(monkeypatch):
    """검색어마다 정해 둔 결과를 돌려주는 가짜 Keenable. 정하지 않은 검색어는 결과 2개."""
    import integrations.keenable_searcher as module

    plan: dict[str, list[dict]] = {}
    seen: list[str] = []

    def fake_urlopen(request, timeout=None):
        query = json.loads(request.data.decode("utf-8"))["query"]
        seen.append(query)
        results = plan.get(query, [_result(1), _result(2)])
        return _FakeResponse(json.dumps({"results": results}).encode("utf-8"))

    monkeypatch.setattr(module, "urlopen", fake_urlopen)
    return plan, seen


# ---- Claude 설정의 조사 도구 ---------------------------------------------------------------


def test_claude_setup_researches_with_keenable():
    llms = choose_llms(CLAUDE_ENV)
    assert config.CLAUDE_RESEARCHER == "keenable"
    assert llms["researcher"] == "keenable"
    # 다른 자리는 그대로예요.
    assert llms["default"].model == "anthropic/claude-sonnet-5-5"
    assert llms["summarizer"].model == "anthropic/claude-haiku-5-5"
    assert llms["parser"].model == "anthropic/claude-haiku-5-5"
    assert llms["query_writer"].model == "anthropic/claude-haiku-5-5"
    assert set(llms) == {
        "default", "researcher", "summarizer", "parser", "query_writer", "base_rate", "fallback_researcher"
    }


def test_template_defaults_are_unchanged_without_claude_key():
    assert choose_llms({"OPENROUTER_API_KEY": "sk-or-test"}) is None


def test_describe_llms_shows_the_search_tool():
    text = describe_llms(choose_llms(CLAUDE_ENV))
    assert "researcher=keenable" in text
    assert "default=anthropic/claude-sonnet-5-5" in text
    assert "query_writer=anthropic/claude-haiku-5-5" in text
    assert "base_rate=anthropic/claude-sonnet-5-5" in text


def test_claude_research_setup_is_allowed_in_backtests():
    # 채점(9조)에서도 쓸 수 있어요: Keenable은 날짜로 거르고, 검색어 AI는 검색하지 않는 AI예요.
    llms = choose_llms(CLAUDE_ENV)
    leak_guard.check_researcher_allowed(llms["researcher"])
    leak_guard.check_researcher_allowed(llms["query_writer"])
    leak_guard.check_researcher_allowed(llms["base_rate"])  # 기준 확률 AI(F027)도 검색 없는 AI


# ---- 검색기가 결과 수를 기억 ---------------------------------------------------------------


def test_searcher_remembers_how_many_results_the_last_search_gave(keenable):
    plan, _ = keenable
    plan["three"] = [_result(1), _result(2), _result(3)]
    plan["none"] = []
    searcher = KeenableSearcher()
    assert searcher.last_result_count is None  # 아직 검색 전
    text = asyncio.run(searcher.invoke("three"))
    assert searcher.last_result_count == 3
    assert text.startswith("1. Title 1\n   https://example.org/1\n   snippet 1")
    assert asyncio.run(searcher.invoke("none")) == "No Keenable search results found."
    assert searcher.last_result_count == 0


def test_cutoff_searcher_counts_only_results_it_kept(keenable):
    plan, _ = keenable
    plan["q"] = [
        _result(1, "2026-09-01T00:00:00Z"),
        _result(2, "2026-10-20T00:00:00Z"),  # 기준 날짜 뒤라 빠져요
        _result(3, "2026-09-30T00:00:00Z"),
    ]
    searcher = leak_guard.CutoffKeenableSearcher("2026-10-01T00:00:00Z")
    text = asyncio.run(searcher.invoke("q"))
    assert searcher.last_result_count == 2
    assert "Title 2" not in text


# ---- 문제마다 로그 한 줄 -------------------------------------------------------------------


def test_search_each_logs_one_count_line_by_hand(keenable, caplog):
    plan, _ = keenable
    plan["a"] = [_result(1), _result(2)]
    plan["b"] = []
    plan["c"] = [_result(1), _result(2), _result(3)]
    with caplog.at_level(logging.INFO, logger="bot.search_queries"):
        text = asyncio.run(
            sq.search_each(KeenableSearcher(), ["a", "b", "c"], label="https://www.metaculus.com/questions/111/")
        )
    lines = [r.getMessage() for r in caplog.records if "검색 결과 수" in r.getMessage()]
    assert lines == ["🔎 검색 결과 수: https://www.metaculus.com/questions/111/ · 검색어 3개 · 결과 5개 (2·0·3)"]
    # 조사 글 모양은 F024 그대로예요.
    assert text.startswith("Search query 1 of 3: a\n1. Title 1\n")
    assert "\n\nSearch query 2 of 3: b\nNo Keenable search results found.\n\nSearch query 3 of 3: c\n" in text


def test_count_line_with_unknown_counts_and_no_label():
    assert sq.search_count_line(None, [4, None]) == "🔎 검색 결과 수: - · 검색어 2개 · 결과 알 수 없음 (4·?)"
    assert sq.search_count_line("u", [0, 0, 0]) == "🔎 검색 결과 수: u · 검색어 3개 · 결과 0개 (0·0·0)"


def test_search_each_with_a_searcher_that_does_not_count(caplog):
    class Plain:
        async def invoke(self, query):
            return f"results for {query}"

    with caplog.at_level(logging.INFO, logger="bot.search_queries"):
        text = asyncio.run(sq.search_each(Plain(), ["x", "y", "z"], label="L"))
    assert text == "Search query 1 of 3: x\nresults for x\n\nSearch query 2 of 3: y\nresults for y\n\nSearch query 3 of 3: z\nresults for z"
    assert "🔎 검색 결과 수: L · 검색어 3개 · 결과 알 수 없음 (?·?·?)" in caplog.text


# ---- 봇 끝까지: Claude 설정 조사 도구 + 가짜 AI + 가짜 Keenable ----------------------------


def _claude_research_bot():
    llms = fake_llms()
    llms["researcher"] = choose_llms(CLAUDE_ENV)["researcher"]
    bot = bot_main.build_bot("test_questions", llms)
    bot.publish_reports_to_metaculus = False
    return bot, llms


@pytest.mark.parametrize("kind", ALL_KINDS)
@pytest.mark.parametrize("with_cutoff", [False, True])
def test_bot_research_with_claude_setup_searches_and_logs_the_count(keenable, caplog, kind, with_cutoff):
    _, seen = keenable
    bot, llms = _claude_research_bot()
    question = question_with_cutoff(kind)
    if not with_cutoff:
        question.custom_metadata.pop(leak_guard.CUTOFF_KEY)  # 실전처럼 기준 날짜 없음
    with caplog.at_level(logging.INFO):
        research = asyncio.run(bot.run_research(question))
    assert llms["query_writer"].calls == 1
    assert 3 <= len(seen) <= 5
    assert research.startswith(f"Search query 1 of {len(seen)}: {seen[0]}\n1. Title 1\n")
    lines = [r.getMessage() for r in caplog.records if "검색 결과 수" in r.getMessage()]
    n = len(seen)
    label = question.page_url or "-"  # 가짜 날짜형 문제는 주소가 없어요
    assert lines == [f"🔎 검색 결과 수: {label} · 검색어 {n}개 · 결과 {2 * n}개 ({'·'.join(['2'] * n)})"]


def test_bot_research_for_the_binary_fake_question_by_hand(keenable, caplog):
    bot, _ = _claude_research_bot()
    question = load_fixture_question("binary")
    with caplog.at_level(logging.INFO):
        asyncio.run(bot.run_research(question))
    assert f"🔎 검색 결과 수: {question.page_url} · 검색어 4개 · 결과 8개 (2·2·2·2)" in caplog.text


# ---- 시험 실행 기록(latest.md)의 '검색' 칸 -------------------------------------------------

LOG_WITH_SEARCH = """\
2026-12-11 13:00:01 INFO bot.search_queries: 🔎 검색 결과 수: https://www.metaculus.com/questions/46224/ · 검색어 4개 · 결과 37개 (10·9·10·8)
some other line
2026-12-11 13:00:09 INFO bot.search_queries: 🔎 검색 결과 수: https://www.metaculus.com/questions/43327/ · 검색어 3개 · 결과 0개 (0·0·0)
2026-12-11 13:00:15 INFO bot.search_queries: 🔎 검색 결과 수: https://www.metaculus.com/questions/43325/ · 검색어 5개 · 결과 알 수 없음 (10·?·3·2·1)
"""


def test_search_section_sums_questions_queries_and_results_by_hand():
    lines = run_report.search_section(LOG_WITH_SEARCH)
    assert lines[0] == "## 검색 (F025)"
    assert "- 한 줄 판정: 검색 결과 53개 이상 (검색한 문제 3개, 검색어 12개, 결과 0개인 검색어 3개, 결과 수를 모르는 검색어 1개)" in lines
    assert "- https://www.metaculus.com/questions/46224/ · 검색어 4개 · 결과 37개 (10·9·10·8)" in lines
    assert "- https://www.metaculus.com/questions/43327/ · 검색어 3개 · 결과 0개 (0·0·0)" in lines
    assert "- https://www.metaculus.com/questions/43325/ · 검색어 5개 · 결과 알 수 없음 (10·?·3·2·1)" in lines


def test_search_section_when_all_counts_are_known():
    log = LOG_WITH_SEARCH.splitlines()[0] + "\n"
    lines = run_report.search_section(log)
    assert "- 한 줄 판정: 검색 결과 37개 (검색한 문제 1개, 검색어 4개, 결과 0개인 검색어 0개)" in lines


def test_search_section_says_zero_when_every_search_was_empty():
    log = LOG_WITH_SEARCH.splitlines()[2] + "\n"
    lines = run_report.search_section(log)
    assert "- 한 줄 판정: 검색 결과 0개 (검색한 문제 1개, 검색어 3개, 결과 0개인 검색어 3개)" in lines


def test_search_section_without_search_lines():
    assert run_report.search_section("no search here\n") == [
        "## 검색 (F025)",
        "",
        "- 검색 기록 없음 (조사 도구가 검색을 쓰지 않았거나, 봇이 조사 전에 멈췄어요)",
    ]


def test_report_puts_search_section_between_summary_and_question_table():
    report = run_report.build_report(LOG_WITH_SEARCH, {"SHA": "abc", "OUTCOME": "success"}, now=_now())
    assert report.index("## 결과 요약") < report.index("## 검색 (F025)") < report.index("## 문제별 요약")


def test_search_section_reads_the_same_line_the_bot_writes():
    line = sq.search_count_line("https://www.metaculus.com/questions/9/", [3, 1])
    lines = run_report.search_section(f"2026-12-11 INFO x: {line}\n")
    assert "- 한 줄 판정: 검색 결과 4개 (검색한 문제 1개, 검색어 2개, 결과 0개인 검색어 0개)" in lines


def _now():
    from datetime import datetime, timezone

    return datetime(2026, 12, 11, 4, 0, tzinfo=timezone.utc)


# ---- 가격표 확인은 AI 자리만 (조사 도구 이름 글자는 빼요) ----------------------------------


def test_ai_model_names_skip_the_search_tool():
    from bot.llm_setup import ai_model_names

    names = ai_model_names(choose_llms(CLAUDE_ENV))
    assert names == [
        "anthropic/claude-sonnet-5-5",  # default
        "anthropic/claude-haiku-5-5",  # summarizer
        "anthropic/claude-haiku-5-5",  # parser
        "anthropic/claude-haiku-5-5",  # query_writer
        "anthropic/claude-sonnet-5-5",  # base_rate (F027)
        "anthropic/claude-sonnet-5-5",  # fallback_researcher (F029)
    ]


def test_shadow_run_starts_with_the_claude_setup(tmp_path, monkeypatch):
    """제0호 그림자 예측(F087)도 Claude 설정을 써요. 조사 도구가 이름 글자여도 시작에서 멈추지 않아요."""
    from bot import shadow
    from bot.dryrun import block_network

    monkeypatch.setenv("METACULUS_TOKEN", "test-not-a-real-metaculus-token")
    monkeypatch.setenv("ANTHROPIC_API_KEY", "test-not-a-real-anthropic-key")
    seen = {}

    class Reached(Exception):
        pass

    def fake_run_shadow(post_ids, records, *, fetch, llms, commit):
        seen["llms"] = llms
        raise Reached

    monkeypatch.setattr(shadow, "run_shadow", fake_run_shadow)
    with block_network() as attempts, pytest.raises(Reached):
        shadow.main(["--records", str(tmp_path / "zero"), "--summary", str(tmp_path / "s.md"), "--commit", "abc"])
    assert attempts == []
    assert seen["llms"]["researcher"] == "keenable"


def test_failed_search_does_not_keep_the_previous_count(keenable, monkeypatch):
    """검색이 오류로 끝나면 앞 검색의 결과 수가 남아 있지 않아요(모름 = None)."""
    import integrations.keenable_searcher as module

    searcher = KeenableSearcher()
    asyncio.run(searcher.invoke("first"))
    assert searcher.last_result_count == 2

    def broken(request, timeout=None):
        raise OSError("network down")

    monkeypatch.setattr(module, "urlopen", broken)
    with pytest.raises(OSError):
        asyncio.run(searcher.invoke("second"))
    assert searcher.last_result_count is None


def test_search_section_ignores_a_line_whose_counts_do_not_match():
    # '검색어 3개'인데 검색어별 결과가 2개뿐인 줄은 잘못 쓴 줄이라 세지 않아요.
    log = "x: 🔎 검색 결과 수: https://www.metaculus.com/questions/1/ · 검색어 3개 · 결과 3개 (1·2)\n"
    assert "- 검색 기록 없음" in run_report.search_section(log)[2]
