"""AskNews 연결 (F036): 키가 있을 때만 AskNews 뉴스를 조사에 더하고, 없으면 건너뛰고 기록해요.

설계서 4장 표의 조사 줄: '키 없이 쓰는 Keenable 검색이 기본. AskNews 등은 크레딧이 생기면'.
F036 시험 조건: '키가 없을 때 건너뛰는 기록, 있을 때 결과 1개 이상'.

하는 일 (bot/asknews_news.py):
- 조사 도구가 Keenable일 때 AskNews 뉴스 검색을 한 번 더 해요(검색어 = 문제 제목,
  템플릿 AskNews 조사와 같음). 결과는 Keenable 결과와 같은 모양(제목·주소·날짜 줄·설명)의 검색 묶음 하나로
  조사 글 끝에 붙어요: 'Search query 5 of 5: AskNews news search: <제목>'. 그래서 날짜 줄(F026), 길이 상한(F094),
  날짜 요약(F026), 댓글 출처 목록(F095)이 그대로 작동해요.
- 키(ASKNEWS_CLIENT_ID+ASKNEWS_SECRET 또는 ASKNEWS_API_KEY)가 없으면 부르지 않고 로그 한 줄
  '📰 AskNews (F036): <주소> · 건너뜀 · 키 없음 (…)'. 채점(기준 날짜 있음)이면 날짜로 거를 수 없어서 부르지 않아요(9조).
- AskNews가 오류·시간 초과면 로그 한 줄을 남기고 Keenable 결과만으로 계속해요(봇은 안 멈춤).
- Keenable이 모두 실패해도 AskNews 결과가 있으면 AI 단독 조사(F029)로 넘어가지 않고 그 결과를 써요.
- 시험 실행 기록(latest.md)에 'AskNews (F036)' 칸.

인터넷은 쓰지 않아요. AskNews 도구(AsyncAskNewsSDK)는 가짜로 바꿔요.
"""
from __future__ import annotations

import asyncio
import logging
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace

import pytest
from forecasting_tools import ForecastBot

from bot import asknews_news as an
from bot import comment, config, dated_summary, leak_guard, run_report
from bot import search_fallback as sf
from bot import search_queries as sq
from bot.dryrun import block_network
from bot.fake_llm import FAKE_QUERY_ANGLES
from bot.fixtures import FIXTURE_KINDS, load_fixture_question
from test_search_fallback import ListSearcher, _always_fail, _bot, _messages, _question, keenable  # noqa: F401

ROOT = Path(__file__).resolve().parent.parent
LABEL = "https://www.metaculus.com/questions/222/"
KEYS = {"ASKNEWS_CLIENT_ID": "id-not-real", "ASKNEWS_SECRET": "secret-not-real"}
ALL_KEY_NAMES = ("ASKNEWS_CLIENT_ID", "ASKNEWS_SECRET", "ASKNEWS_API_KEY")


def _article(n: int, **overrides) -> SimpleNamespace:
    fields = dict(
        eng_title=f"AskNews headline {n}",
        title=f"Titre {n}",
        article_url=f"https://news.example.com/story-{n}",
        summary=f"AskNews summary {n} about the question subject.",
        pub_date=datetime(2026, 12, 10, 8, 30, tzinfo=timezone.utc) - timedelta(days=n),
        source_id=f"source{n}",
        language="en",
    )
    fields.update(overrides)
    return SimpleNamespace(**fields)


@pytest.fixture
def no_keys(monkeypatch):
    for name in ALL_KEY_NAMES:
        monkeypatch.delenv(name, raising=False)


@pytest.fixture
def with_keys(monkeypatch, no_keys):
    for name, value in KEYS.items():
        monkeypatch.setenv(name, value)


@pytest.fixture
def asknews(monkeypatch):
    """가짜 AskNews 도구. state['articles']가 돌려줄 기사(예외면 그 오류, 'hang'이면 멈춤).
    made: 도구를 만든 인자들, searches: search_news 인자들."""
    state = {"articles": [_article(1), _article(2), _article(3)], "made": [], "searches": []}

    class FakeSDK:
        def __init__(self, **kwargs):
            state["made"].append(kwargs)
            self.news = self

        async def __aenter__(self):
            return self

        async def __aexit__(self, *exc):
            return False

        async def search_news(self, **kwargs):
            state["searches"].append(kwargs)
            outcome = state["articles"]
            if outcome == "hang":
                await asyncio.sleep(3600)
            if isinstance(outcome, BaseException):
                raise outcome
            return SimpleNamespace(as_dicts=list(outcome), as_string=None)

    monkeypatch.setattr(an, "AsyncAskNewsSDK", FakeSDK)
    return state


def _question_obj(title: str = "Will the bridge open before 2027?"):
    return SimpleNamespace(question_text=title, page_url=LABEL)


# ---- 키 읽기 --------------------------------------------------------------------------------------


def test_credentials_need_both_oauth_parts_or_an_api_key():
    assert an.credentials({}) is None
    assert an.credentials({"ASKNEWS_CLIENT_ID": "a"}) is None
    assert an.credentials({"ASKNEWS_SECRET": "b"}) is None
    assert an.credentials({"ASKNEWS_CLIENT_ID": "a", "ASKNEWS_SECRET": "b"}) == {
        "client_id": "a",
        "client_secret": "b",
    }
    assert an.credentials({"ASKNEWS_API_KEY": "k"}) == {"api_key": "k"}
    # 둘 다 있으면 템플릿처럼 OAuth를 써요.
    both = {"ASKNEWS_CLIENT_ID": "a", "ASKNEWS_SECRET": "b", "ASKNEWS_API_KEY": "k"}
    assert an.credentials(both) == {"client_id": "a", "client_secret": "b"}


def test_empty_secrets_from_actions_count_as_missing():
    """GitHub Actions는 없는 Secret을 빈 글자로 넘겨요. 빈칸만 있어도 없는 것으로 봐요."""
    assert an.credentials({"ASKNEWS_CLIENT_ID": "", "ASKNEWS_SECRET": "", "ASKNEWS_API_KEY": ""}) is None
    assert an.credentials({"ASKNEWS_CLIENT_ID": "  ", "ASKNEWS_SECRET": "b"}) is None
    assert an.credentials({"ASKNEWS_API_KEY": " \n"}) is None


# ---- 기사 → 결과 모양 ------------------------------------------------------------------------------


def test_article_becomes_a_keenable_shaped_result_by_hand():
    result = an.to_result(_article(1))
    assert result == {
        "title": "AskNews headline 1",
        "url": "https://news.example.com/story-1",
        "description": "AskNews summary 1 about the question subject.",
        "published_at": "2026-12-09T08:30:00+00:00",
    }


def test_article_without_english_title_uses_its_title_and_without_url_is_dropped():
    assert an.to_result(_article(1, eng_title=None))["title"] == "Titre 1"
    assert an.to_result(_article(1, eng_title="", title=""))["title"] == "https://news.example.com/story-1"
    assert an.to_result(_article(1, article_url=None)) is None
    assert an.to_result(_article(1, article_url="  ")) is None


def test_article_without_date_has_no_date_field():
    assert "published_at" not in an.to_result(_article(1, pub_date=None))


# ---- 문제 하나: 부르기·건너뛰기 ---------------------------------------------------------------------


def test_no_keys_means_no_call_and_a_skip_line(no_keys, asknews, caplog):
    with caplog.at_level(logging.INFO):
        group = asyncio.run(an.news_group(_question_obj(), label=LABEL, cutoff=None))
    assert group is None
    assert asknews["made"] == [] and asknews["searches"] == []
    assert _messages(caplog, an.MARK) == [
        f"📰 AskNews (F036): {LABEL} · 건너뜀 · 키 없음 (ASKNEWS_CLIENT_ID+ASKNEWS_SECRET 또는 ASKNEWS_API_KEY)"
    ]


def test_with_keys_the_question_title_is_searched_and_results_come_back(with_keys, asknews, caplog):
    with caplog.at_level(logging.INFO):
        group = asyncio.run(an.news_group(_question_obj(), label=LABEL, cutoff=None))
    query, results = group
    assert query == "AskNews news search: Will the bridge open before 2027?"
    assert [r["url"] for r in results] == [f"https://news.example.com/story-{n}" for n in (1, 2, 3)]
    [made] = asknews["made"]
    assert made["client_id"] == "id-not-real" and made["client_secret"] == "secret-not-real"
    assert made.get("api_key") is None
    assert made["scopes"] == {"news"}
    [search] = asknews["searches"]
    assert search["query"] == "Will the bridge open before 2027?"
    assert search["n_articles"] == config.ASKNEWS_ARTICLES
    assert search["strategy"] == config.ASKNEWS_STRATEGY
    assert search["return_type"] == "dicts"
    assert _messages(caplog, an.MARK) == [
        f"📰 AskNews (F036): {LABEL} · 결과 3개 · 검색어 'Will the bridge open before 2027?'"
    ]


def test_api_key_alone_is_passed_to_the_tool(monkeypatch, no_keys, asknews):
    monkeypatch.setenv("ASKNEWS_API_KEY", "key-not-real")
    group = asyncio.run(an.news_group(_question_obj(), label=LABEL, cutoff=None))
    assert group is not None
    [made] = asknews["made"]
    assert made["api_key"] == "key-not-real"
    assert made.get("client_id") is None and made.get("client_secret") is None


def test_backtest_never_calls_asknews_even_with_keys(with_keys, asknews, caplog):
    """채점(기준 날짜 있음)이면 AskNews를 안 불러요. AskNews 결과는 기준 날짜로 거를 수 없어요(9조, leak_guard)."""
    with caplog.at_level(logging.INFO):
        group = asyncio.run(
            an.news_group(_question_obj(), label=LABEL, cutoff=datetime(2026, 6, 1, tzinfo=timezone.utc))
        )
    assert group is None
    assert asknews["made"] == [] and asknews["searches"] == []
    assert _messages(caplog, an.MARK) == [
        f"📰 AskNews (F036): {LABEL} · 건너뜀 · 채점이라 안 부름 (기준 날짜로 거를 수 없어서, 9조)"
    ]


def test_switched_off_in_config_means_no_call(monkeypatch, with_keys, asknews, caplog):
    monkeypatch.setattr(config, "ASKNEWS_ENABLED", False)
    with caplog.at_level(logging.INFO):
        group = asyncio.run(an.news_group(_question_obj(), label=LABEL, cutoff=None))
    assert group is None and asknews["made"] == []
    assert _messages(caplog, an.MARK) == [f"📰 AskNews (F036): {LABEL} · 건너뜀 · 설정 꺼짐 (ASKNEWS_ENABLED)"]


@pytest.mark.parametrize(
    "error",
    [RuntimeError("401 Unauthorized"), ConnectionError("network down"), ValueError("bad response")],
)
def test_asknews_errors_are_logged_and_do_not_stop_the_bot(with_keys, asknews, caplog, error):
    asknews["articles"] = error
    with caplog.at_level(logging.INFO):
        group = asyncio.run(an.news_group(_question_obj(), label=LABEL, cutoff=None))
    assert group is None
    [line] = _messages(caplog, an.MARK)
    assert line == (
        f"📰 AskNews (F036): {LABEL} · 오류 · {type(error).__name__}: {error} · Keenable 결과만 씀"
    )


def test_asknews_that_hangs_times_out(monkeypatch, with_keys, asknews, caplog):
    monkeypatch.setattr(config, "ASKNEWS_TIMEOUT_SECONDS", 0.05)
    asknews["articles"] = "hang"
    with caplog.at_level(logging.INFO):
        group = asyncio.run(an.news_group(_question_obj(), label=LABEL, cutoff=None))
    assert group is None
    [line] = _messages(caplog, an.MARK)
    assert line.startswith(f"📰 AskNews (F036): {LABEL} · 오류 · TimeoutError")


def test_leak_guard_stop_is_never_swallowed(with_keys, asknews):
    asknews["articles"] = leak_guard.LeakGuardError("future result")
    with pytest.raises(leak_guard.LeakGuardError):
        asyncio.run(an.news_group(_question_obj(), label=LABEL, cutoff=None))


def test_zero_articles_adds_no_group(with_keys, asknews, caplog):
    asknews["articles"] = [_article(1, article_url=None)]  # 주소 없는 기사뿐 → 쓸 결과 0개
    with caplog.at_level(logging.INFO):
        group = asyncio.run(an.news_group(_question_obj(), label=LABEL, cutoff=None))
    assert group is None
    assert _messages(caplog, an.MARK) == [
        f"📰 AskNews (F036): {LABEL} · 결과 0개 · 검색어 'Will the bridge open before 2027?'"
    ]


def test_long_titles_are_shortened_in_the_log_but_searched_in_full(with_keys, asknews, caplog):
    title = "Will " + "very " * 60 + "long things happen?"
    with caplog.at_level(logging.INFO):
        asyncio.run(an.news_group(_question_obj(title), label=LABEL, cutoff=None))
    assert asknews["searches"][0]["query"] == title
    [line] = _messages(caplog, an.MARK)
    assert len(line) < 250 and line.endswith("…'")


# ---- 검색 글에 붙이기 (search_all extra_groups) ---------------------------------------------------------


def _group(n: int = 2):
    return ("AskNews news search: Q?", [an.to_result(_article(k)) for k in range(1, n + 1)])


def test_asknews_group_comes_after_keenable_groups_with_date_lines(caplog):
    with caplog.at_level(logging.INFO):
        run = asyncio.run(
            sq.search_all(ListSearcher(), ["a", "b"], label=LABEL, today=datetime(2026, 12, 14, tzinfo=timezone.utc),
                          extra_groups=[_group()])
        )
    assert run.text.startswith("Search query 1 of 3: a\n")
    assert "\n\nSearch query 2 of 3: b\n" in run.text
    tail = run.text.split("\n\nSearch query 3 of 3: AskNews news search: Q?\n", 1)[1]
    assert tail.startswith(
        "1. AskNews headline 1\n   https://news.example.com/story-1\n"
        "   Published: 2026-12-09 (5 days before today)\n   AskNews summary 1 about the question subject."
    )
    # '🔎 검색 결과 수' 줄은 Keenable 검색어만 세요(F025 칸 그대로). AskNews는 '📰' 줄이 따로 있어요.
    assert _messages(caplog, "🔎 검색 결과 수:") == [f"🔎 검색 결과 수: {LABEL} · 검색어 2개 · 결과 4개 (2·2)"]
    # 📏 줄은 글 전체(AskNews 결과 포함)를 세요.
    assert _messages(caplog, "📏 조사 글 길이:") == [f"📏 조사 글 길이: {LABEL} · {len(run.text):,}글자 그대로 (상한 15,000)"]


def test_parsers_read_asknews_results_like_any_search_result():
    run = asyncio.run(
        sq.search_all(ListSearcher(), ["a"], today=datetime(2026, 12, 14, tzinfo=timezone.utc), extra_groups=[_group(3)])
    )
    groups = comment.parse_search_results(run.text)
    assert [q for q, _ in groups] == ["a", "AskNews news search: Q?"]
    assert [item.url for item in groups[1][1]] == [f"https://news.example.com/story-{k}" for k in (1, 2, 3)]
    assert [item.dates.published.isoformat() for item in groups[1][1]] == ["2026-12-09", "2026-12-08", "2026-12-07"]
    dated = dated_summary.dated_results(run.text)
    assert len(dated) == 2 + 3


def test_length_cap_counts_asknews_results_too():
    long = [dict(an.to_result(_article(k)), description="x " * 3000) for k in range(1, 11)]
    run = asyncio.run(sq.search_all(ListSearcher(), ["a", "b"], extra_groups=[("AskNews news search: Q?", long)]))
    assert len(run.text) <= config.RESEARCH_MAX_CHARS
    assert "Search query 3 of 3: AskNews news search: Q?\n1. AskNews headline 1\n" in run.text


def test_without_extra_groups_the_text_is_unchanged():
    plain = asyncio.run(sq.search_all(ListSearcher(), ["a", "b"]))
    empty = asyncio.run(sq.search_all(ListSearcher(), ["a", "b"], extra_groups=[]))
    assert plain.text == empty.text and plain.usable == empty.usable


def test_asknews_results_make_the_search_usable_when_keenable_fails():
    failing = ListSearcher({q: OSError("down") for q in ("a", "b")})
    run = asyncio.run(sq.search_all(failing, ["a", "b"], extra_groups=[_group()]))
    assert run.failed == 2
    assert run.usable
    assert run.text.startswith("Search query 1 of 1: AskNews news search: Q?\n1. AskNews headline 1\n")
    nothing = asyncio.run(sq.search_all(ListSearcher({q: OSError("down") for q in ("a", "b")}), ["a", "b"]))
    assert not nothing.usable and nothing.text == ""


# ---- 봇 조사 끝까지 (가짜 AI + 가짜 Keenable + 가짜 AskNews) ---------------------------------------------


def test_bot_without_keys_research_is_the_same_as_before(keenable, no_keys, asknews, monkeypatch, caplog):
    """키가 없으면(지금 상태) 조사 글이 F036 전과 한 글자도 안 바뀌고, 문제마다 '건너뜀' 한 줄만 더해져요."""
    question = load_fixture_question("binary")
    bot, _ = _bot()
    with caplog.at_level(logging.INFO):
        research = asyncio.run(bot.run_research(question))
    assert _messages(caplog, an.MARK) == [
        f"📰 AskNews (F036): {question.page_url} · 건너뜀 · 키 없음 (ASKNEWS_CLIENT_ID+ASKNEWS_SECRET 또는 ASKNEWS_API_KEY)"
    ]
    monkeypatch.setattr(config, "ASKNEWS_ENABLED", False)
    before = asyncio.run(_bot()[0].run_research(question))
    assert research == before
    assert "AskNews" not in research
    assert asknews["made"] == []


def test_bot_with_keys_adds_asknews_results_to_the_research(keenable, with_keys, asknews, caplog):
    question = load_fixture_question("binary")
    bot, _ = _bot()
    with caplog.at_level(logging.INFO):
        research = asyncio.run(bot.run_research(question))
    n = len(FAKE_QUERY_ANGLES)
    head = f"Search query {n + 1} of {n + 1}: AskNews news search: {question.question_text}"
    assert head in research
    assert "https://news.example.com/story-1" in research
    assert asknews["searches"][0]["query"] == question.question_text
    assert _messages(caplog, an.MARK) == [
        f"📰 AskNews (F036): {question.page_url} · 결과 3개 · 검색어 '{an.short(question.question_text)}'"
    ]


def test_bot_in_backtest_never_calls_asknews(keenable, with_keys, asknews):
    research = asyncio.run(_bot()[0].run_research(_question("binary", with_cutoff=True)))
    assert asknews["made"] == []
    assert "AskNews" not in research


def test_bot_uses_asknews_instead_of_ai_research_when_keenable_fails(keenable, with_keys, asknews, caplog):
    state, _ = keenable
    state["rule"] = _always_fail
    bot, llms = _bot()
    question = load_fixture_question("numeric")
    with caplog.at_level(logging.INFO):
        research = asyncio.run(bot.run_research(question))
    assert research.startswith(f"Search query 1 of 1: AskNews news search: {question.question_text}\n")
    assert sf.NOTE_HEAD not in research
    assert llms["fallback_researcher"].calls == 0
    assert not _messages(caplog, "🛟")


def test_bot_falls_back_to_ai_research_when_keenable_fails_and_asknews_errors(keenable, with_keys, asknews, caplog):
    state, _ = keenable
    state["rule"] = _always_fail
    asknews["articles"] = RuntimeError("429 Too Many Requests")
    bot, llms = _bot()
    with caplog.at_level(logging.INFO):
        research = asyncio.run(bot.run_research(load_fixture_question("binary")))
    assert research.startswith(sf.NOTE_HEAD)
    assert llms["fallback_researcher"].calls == 1
    assert len(_messages(caplog, "🛟 AI 단독 조사:")) == 1


@pytest.mark.parametrize("keys", ["with", "without"])
def test_forecasts_and_comments_finish_for_every_question_type(request, keenable, asknews, caplog, keys):
    """F036 조건: 키 없으면 건너뛰는 기록, 있으면 결과 1개 이상 — 네 유형 모두 예측·댓글이 끝까지 나와요."""
    request.getfixturevalue("with_keys" if keys == "with" else "no_keys")
    bot, _ = _bot()
    questions = [load_fixture_question(kind) for kind in FIXTURE_KINDS]
    with caplog.at_level(logging.INFO), block_network() as attempts:
        reports = asyncio.run(bot.forecast_questions(questions, return_exceptions=True))
        ForecastBot.log_report_summary(reports)
    assert attempts == []
    assert not [r for r in reports if isinstance(r, BaseException)]
    assert all(r.prediction is not None for r in reports)
    lines = _messages(caplog, an.MARK)
    assert len(lines) == len(FIXTURE_KINDS)
    comments = _messages(caplog, "💬 해설 댓글:")
    assert len(comments) == len(FIXTURE_KINDS) and all(" · 차례 맞음 · " in c for c in comments)
    assert "Failed to get first rationale" not in caplog.text
    if keys == "with":
        assert all(" · 결과 3개 · " in line for line in lines)
        for report in reports:
            # 공개 댓글 조사 칸에 AskNews 결과가 날짜와 함께 보여요(10조: 봇이 실제로 읽은 것).
            assert "AskNews news search: " in report.explanation
            assert "[2026-12-09] AskNews headline 1 — https://news.example.com/story-1" in report.explanation
        assert len(asknews["searches"]) == len(FIXTURE_KINDS)
    else:
        assert all(" · 건너뜀 · 키 없음 " in line for line in lines)
        assert all("AskNews" not in r.explanation for r in reports)
        assert asknews["made"] == []


# ---- 시험 실행 기록 (latest.md 'AskNews (F036)' 칸) ------------------------------------------------------


def test_news_section_without_lines():
    assert run_report.news_section("nothing here") == [
        "## AskNews (F036)",
        "",
        "- AskNews 기록 없음 (F036 전 코드이거나, 조사 도구가 Keenable이 아니거나, 봇이 조사 전에 멈췄어요)",
    ]


def test_news_section_by_hand():
    log = "\n".join(
        [
            "2026-12-14 INFO 📰 AskNews (F036): https://q/1 · 건너뜀 · 키 없음 (ASKNEWS_CLIENT_ID+ASKNEWS_SECRET 또는 ASKNEWS_API_KEY)",
            "2026-12-14 INFO 📰 AskNews (F036): https://q/2 · 결과 7개 · 검색어 'Will X?'",
            "2026-12-14 INFO 📰 AskNews (F036): https://q/3 · 결과 0개 · 검색어 'Will Y?'",
            "2026-12-14 WARNING 📰 AskNews (F036): https://q/4 · 오류 · RuntimeError: 429 · Keenable 결과만 씀",
            "2026-12-14 INFO 📰 AskNews (F036): https://q/5 · 건너뜀 · 키 없음 (ASKNEWS_CLIENT_ID+ASKNEWS_SECRET 또는 ASKNEWS_API_KEY)",
            "2026-12-14 INFO 📰 AskNews (F036): https://q/6 · 건너뜀 · 채점이라 안 부름 (기준 날짜로 거를 수 없어서, 9조)",
        ]
    )
    lines = run_report.news_section(log)
    assert lines[:3] == [
        "## AskNews (F036)",
        "",
        "- 한 줄 판정: 문제 6개 · AskNews 결과 7개 (부른 문제 2개, 결과 0개인 문제 1개) · "
        "건너뜀 3문제 (키 없음 2, 채점이라 안 부름 1) · 오류 1문제",
    ]
    assert lines[3] == ""
    assert lines[4:] == [
        "- https://q/1 · 건너뜀 · 키 없음 (ASKNEWS_CLIENT_ID+ASKNEWS_SECRET 또는 ASKNEWS_API_KEY)",
        "- https://q/2 · 결과 7개 · 검색어 'Will X?'",
        "- https://q/3 · 결과 0개 · 검색어 'Will Y?'",
        "- https://q/4 · 오류 · RuntimeError: 429 · Keenable 결과만 씀",
        "- https://q/5 · 건너뜀 · 키 없음 (ASKNEWS_CLIENT_ID+ASKNEWS_SECRET 또는 ASKNEWS_API_KEY)",
        "- https://q/6 · 건너뜀 · 채점이라 안 부름 (기준 날짜로 거를 수 없어서, 9조)",
    ]


def test_news_section_reads_the_lines_the_bot_writes(no_keys, asknews, caplog):
    with caplog.at_level(logging.INFO):
        asyncio.run(an.news_group(_question_obj(), label="https://q/1", cutoff=None))
    lines = run_report.news_section(caplog.text)
    assert lines[2] == "- 한 줄 판정: 문제 1개 · AskNews 결과 0개 (부른 문제 0개) · 건너뜀 1문제 (키 없음 1) · 오류 0문제"


def test_report_puts_the_news_section_after_the_fallback_section():
    report = run_report.build_report("", {"OUTCOME": "success"}, now=datetime(2026, 12, 14, tzinfo=timezone.utc))
    assert report.index("## 검색 실패 (F029)") < report.index("## AskNews (F036)") < report.index("## 해설 댓글 (F095)")


# ---- 워크플로: AskNews 키를 봇에 넘겨요 ----------------------------------------------------------------


@pytest.mark.parametrize(
    "workflow",
    ["builder_test.yaml", "run_bot_on_tournament.yaml", "run_bot_on_metaculus_cup.yaml", "test_bot.yaml", "zero_shadow.yaml"],
)
def test_workflows_that_pass_asknews_pass_all_three_names(workflow):
    text = (ROOT / ".github" / "workflows" / workflow).read_text(encoding="utf-8")
    for name in ALL_KEY_NAMES:
        assert f"{name}: ${{{{ secrets.{name} }}}}" in text


def test_run_report_masks_the_asknews_api_key():
    assert "ASKNEWS_API_KEY" in run_report.SECRET_NAMES
