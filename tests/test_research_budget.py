"""예측 부탁 글에 넣는 조사 글 길이 상한 (F094).

F025 뒤 검색 원문(검색어 4~5개 × 결과 10개, 문제당 58,000~116,000글자)이 예측 5번에 그대로 들어가서
문제당 비용이 약 0.16달러에서 약 0.80달러로 5배가 됐어요. 그래서 조사 글 전체 길이에 상한을 둬요
(bot/config.py RESEARCH_MAX_CHARS).

줄이는 방법 (bot/research_budget.py):
1. 상한 안이면 지금 글 그대로(한 글자도 안 바뀜).
2. 넘으면 제목·주소·검색어 머리는 두고, 결과마다 붙은 설명 글을 똑같은 길이까지만 남겨요.
   짧은 설명은 그대로, 긴 설명만 잘려요(물 채우기: 모두 합쳐 남은 자리에 맞는 가장 큰 길이).
   자른 설명은 낱말 사이에서 끊고 끝에 '…'를 붙여요.
3. 그 길이가 RESEARCH_MIN_SNIPPET_CHARS보다 짧아지면, 검색어마다 순위가 낮은 결과부터 빼요
   (10위, 9위, … 차례). 모든 검색어의 1위는 남겨요.
4. 그래도 넘으면(제목·주소만으로 넘는 경우) 글 끝을 잘라 상한에 맞춰요.

기대 값은 손으로 셌어요(아래 주석의 계산). 인터넷은 쓰지 않아요.
"""
from __future__ import annotations

import asyncio
import io
import json
import logging

import pytest

import main as bot_main
from bot import base_rate, config
from bot import research_budget as rb
from bot import search_queries as sq
from bot.dryrun import block_network
from bot.fake_llm import FakeLlm, fake_answer, fake_llms
from bot.fixtures import FIXTURE_KINDS, load_fixture_question
from bot.llm_setup import choose_llms
from integrations.keenable_searcher import KeenableSearcher

CLAUDE_ENV = {"ANTHROPIC_API_KEY": "sk-test-not-real"}
RESEARCH_START = "Your research assistant says:\n"
RESEARCH_END = "\n\nToday is "


# ---- 설정 ---------------------------------------------------------------------------------


def test_config_has_a_research_length_limit():
    # 12-11·12-12 시험 실행 6문제로 센 값: 조사 글 1글자에 약 0.000008달러(예측 5번 합, 추정).
    # 그 검색 결과를 다시 틀어 보니 15,000글자면 문제당 약 0.20~0.31달러(추정, 넉넉히), 목표는 평균 0.30달러 이하.
    assert config.RESEARCH_MAX_CHARS == 15_000
    assert config.RESEARCH_MIN_SNIPPET_CHARS == 300
    assert 0 < config.RESEARCH_MIN_SNIPPET_CHARS < config.RESEARCH_MAX_CHARS


# ---- 설명 글 자르기 ---------------------------------------------------------------------------


def test_trim_keeps_short_text_as_is():
    assert rb.trim("short", 10) == "short"
    assert rb.trim("exactly10!", 10) == "exactly10!"


def test_trim_cuts_between_words_and_adds_an_ellipsis_by_hand():
    # 9글자: 앞 8글자 'abcde fg'에서 마지막 빈칸(5번째 자리, 8 ÷ 2 = 4보다 뒤) 앞까지 → 'abcde' + '…' = 6글자
    # (낱말 'fg'를 반만 남기지 않아요)
    assert rb.trim("abcde fghij", 9) == "abcde…"
    # 빈칸이 앞쪽 절반에만 있으면 낱말 중간에서 끊어요: 앞 7글자 'ab cdef' → 빈칸이 2번째라 그대로
    assert rb.trim("ab cdefghij", 8) == "ab cdef…"
    # 빈칸이 없으면 그냥 끊어요
    assert rb.trim("abcdefghij", 5) == "abcd…"
    # 줄바꿈도 낱말 사이로 봐요
    assert rb.trim("abcde\nfghij", 9) == "abcde…"
    # 끊은 자리 끝 빈칸은 지워요: 앞 7글자 'abcdef ' → 'abcdef…'
    assert rb.trim("abcdef ghij", 8) == "abcdef…"


def test_trim_never_goes_over_the_limit():
    text = "word " * 200
    for limit in range(0, 60):
        assert len(rb.trim(text, limit)) <= limit
    assert rb.trim(text, 0) == ""
    assert rb.trim(text, 1) == "…"


# ---- 물 채우기 --------------------------------------------------------------------------------


def test_water_level_by_hand():
    # 합 160 ≤ 200 → 안 잘라도 돼요
    assert rb.water_level([10, 50, 100], 200) is None
    # 자리 100: 10은 그대로(10×3 ≤ 100, 남은 90), 50×2 = 100 > 90 → 90 ÷ 2 = 45. 10 + 45 + 45 = 100
    assert rb.water_level([10, 50, 100], 100) == 45
    # 순서가 섞여 있어도 같아요
    assert rb.water_level([100, 10, 50], 100) == 45
    # 자리 7, 길이 3개 → 7 ÷ 3 = 2(버림)
    assert rb.water_level([5, 5, 5], 7) == 2
    assert rb.water_level([5, 5], 0) == 0
    assert rb.water_level([5, 5], -3) == 0
    assert rb.water_level([], 0) is None


@pytest.mark.parametrize("budget", [0, 1, 17, 99, 100, 101, 250, 399, 1000])
def test_water_level_fits_the_budget_and_keeps_short_ones_whole(budget):
    lengths = [3, 40, 40, 90, 120, 7]
    level = rb.water_level(lengths, budget)
    used = sum(lengths) if level is None else sum(min(n, level) for n in lengths)
    assert used <= budget or (level is None and sum(lengths) <= budget)
    if level is not None:
        # 더 큰 길이를 주면 자리를 넘어요(가장 큰 길이를 골랐다는 뜻)
        assert sum(min(n, level + 1) for n in lengths) > budget


# ---- 조사 글 맞추기 (손 계산) -------------------------------------------------------------------


def _item(title: str, url: str, description: str) -> dict:
    return {"title": title, "url": url, "description": description}


def _two_by_two(snippet_chars: int = 100) -> list:
    """검색어 2개 × 결과 2개. 결과 하나 = '1. A\\n   u\\n   ' 13글자 + 설명."""
    return [
        ("q1", [_item("A", "u", "x" * snippet_chars), _item("A", "u", "x" * snippet_chars)]),
        ("q2", [_item("A", "u", "x" * snippet_chars), _item("A", "u", "x" * snippet_chars)]),
    ]


def test_render_matches_the_old_search_each_text_by_hand():
    groups = [("q1", [_item("T", "https://e.org/1", "snip")]), ("q2", [])]
    assert rb.render(groups) == (
        "Search query 1 of 2: q1\n"
        "1. T\n"
        "   https://e.org/1\n"
        "   snip\n"
        "\n"
        "Search query 2 of 2: q2\n"
        "No Keenable search results found."
    )


def test_under_the_limit_nothing_changes_by_hand():
    groups = _two_by_two()
    # 검색어 머리 'Search query 1 of 2: q1\\n' 24글자, 결과 113글자 × 2 + 사이 2 = 228 → 검색어 하나 252,
    # 둘 + 사이 2 = 506글자
    full = rb.render(groups)
    assert len(full) == 506
    fitted = rb.fit_research(groups, max_chars=506, min_snippet_chars=10)
    assert fitted.text == full
    assert fitted.cut is False
    assert (fitted.original_chars, fitted.results_total, fitted.results_kept, fitted.snippet_limit) == (506, 4, 4, None)


def test_over_the_limit_every_snippet_gets_the_same_length_by_hand():
    groups = _two_by_two()
    # 제목·주소·머리 = 506 - 설명 400 = 106글자. 상한 306 → 설명 자리 200 → 4개에 50글자씩
    fitted = rb.fit_research(groups, max_chars=306, min_snippet_chars=10)
    assert fitted.snippet_limit == 50
    assert fitted.results_kept == 4
    assert len(fitted.text) == 306
    one = "x" * 49 + "…"  # 빈칸이 없어서 49글자 + '…'
    assert fitted.text == (
        f"Search query 1 of 2: q1\n1. A\n   u\n   {one}\n\n2. A\n   u\n   {one}\n\n"
        f"Search query 2 of 2: q2\n1. A\n   u\n   {one}\n\n2. A\n   u\n   {one}"
    )


def test_drops_low_ranked_results_before_snippets_get_too_short_by_hand():
    groups = _two_by_two()
    # 4개 모두 두면 50글자 < 최소 60 → 2위를 빼요. 1위만: 검색어 하나 24 + 113 = 137, 둘 + 2 = 276글자,
    # 제목·주소·머리 76, 설명 자리 306 - 76 = 230 ≥ 설명 200 → 안 잘라요
    fitted = rb.fit_research(groups, max_chars=306, min_snippet_chars=60)
    assert (fitted.results_kept, fitted.snippet_limit) == (2, None)
    full_snip = "x" * 100
    assert fitted.text == (
        f"Search query 1 of 2: q1\n1. A\n   u\n   {full_snip}\n\n" f"Search query 2 of 2: q2\n1. A\n   u\n   {full_snip}"
    )
    assert len(fitted.text) == 276


def test_short_snippets_stay_whole_while_long_ones_are_cut():
    groups = [("q", [_item("A", "u", "short one"), _item("A", "u", "y " * 500)])]
    fitted = rb.fit_research(groups, max_chars=200, min_snippet_chars=10)
    assert "   short one\n" in fitted.text
    assert fitted.text.endswith("…")
    assert len(fitted.text) <= 200


def test_no_results_text_and_query_headers_survive_cutting():
    groups = [("q1", [_item("A", "u", "z" * 1000)]), ("q2", []), ("q3", [_item("B", "v", "z" * 1000)])]
    fitted = rb.fit_research(groups, max_chars=300, min_snippet_chars=10)
    assert len(fitted.text) <= 300
    for n, q in enumerate(("q1", "q2", "q3"), start=1):
        assert f"Search query {n} of 3: {q}\n" in fitted.text
    assert "Search query 2 of 3: q2\nNo Keenable search results found.\n\n" in fitted.text
    assert "1. A\n   u\n   zzz" in fitted.text and "1. B\n   v\n   zzz" in fitted.text


def test_plain_text_results_are_cut_at_the_end_when_too_long():
    """결과 목록이 아니라 글자로 돌려주는 검색기(템플릿 밖 검색기)는 끝을 잘라 맞춰요."""
    groups = [("q1", "a" * 400), ("q2", "b" * 400)]
    fitted = rb.fit_research(groups, max_chars=300, min_snippet_chars=10)
    assert len(fitted.text) == 300
    assert fitted.text.endswith("…")
    assert fitted.text.startswith("Search query 1 of 2: q1\naaa")
    assert fitted.cut is True


def test_titles_alone_over_the_limit_are_cut_at_the_end():
    groups = [("q", [_item("T" * 500, "u", "s")])]
    fitted = rb.fit_research(groups, max_chars=100, min_snippet_chars=10)
    assert len(fitted.text) == 100
    assert fitted.text.endswith("…")


def test_no_limit_means_no_change():
    groups = _two_by_two(5000)
    for limit in (None, 0, -1):
        assert rb.fit_research(groups, max_chars=limit).text == rb.render(groups)


def _five_by_ten(snippet_chars: int = 5000) -> list:
    """검색어 5개 × 결과 10개 × 설명 5,000글자. 제목 'Title qrr' 9글자, 주소 'https://example.org/qrr' 23글자."""
    groups = []
    for q in range(1, 6):
        results = []
        for r in range(1, 11):
            lead = f"Lead {q}{r:02d}. "
            filler = " ".join(f"w{q}{r:02d}x{i}" for i in range(2000))
            # 끝 글자를 '.'로 둬서 설명이 정확히 snippet_chars글자예요(끝 빈칸이 지워지지 않게)
            snippet = (lead + filler)[: snippet_chars - 1] + "."
            results.append(_item(f"Title {q}{r:02d}", f"https://example.org/{q}{r:02d}", snippet))
        groups.append((f"fake query {q}", results))
    return groups


def test_five_queries_of_ten_long_results_by_hand():
    """F094 시험 조건의 모양(검색어 5개 × 결과 10개 × 5,000글자), 상한 15,000·최소 300.

    결과 하나 = 순위 '1. '(10위는 '10. ' 4글자) + 제목 9 + '\\n   ' 4 + 주소 23 + '\\n   ' 4 + 설명.
    검색어 머리 'Search query 1 of 5: fake query 1\\n' = 34글자, 결과 사이 2, 검색어 사이 2.
    - 10위까지: 검색어 하나 34 + (9×43 + 44) + 2×9 = 483, 다섯 + 사이 8 = 2,423 → 설명 자리 12,577 ÷ 50 = 251 < 300
    - 9위까지: 34 + 9×43 + 2×8 = 437, × 5 + 8 = 2,193 → 12,807 ÷ 45 = 284 < 300
    - 8위까지: 34 + 8×43 + 2×7 = 392, × 5 + 8 = 1,968 → 13,032 ÷ 40 = 325(버림) ≥ 300 → 이것
    """
    groups = _five_by_ten()
    assert len(rb.render(groups)) == 2423 + 50 * 5000
    fitted = rb.fit_research(groups, max_chars=15_000, min_snippet_chars=300)
    assert (fitted.results_total, fitted.results_kept, fitted.snippet_limit) == (50, 40, 325)
    assert len(fitted.text) <= 15_000
    for q in range(1, 6):
        assert f"Search query {q} of 5: fake query {q}\n" in fitted.text
        for r in range(1, 9):
            assert f"{r}. Title {q}{r:02d}\n   https://example.org/{q}{r:02d}\n   Lead {q}{r:02d}. " in fitted.text
        for r in (9, 10):
            assert f"Title {q}{r:02d}" not in fitted.text
    snippets = [line for line in fitted.text.split("\n") if line.startswith("   Lead ")]
    assert len(snippets) == 40
    assert all(line.endswith("…") and len(line) - 3 <= 325 for line in snippets)


def test_log_line_by_hand():
    fitted = rb.fit_research(_two_by_two(), max_chars=306, min_snippet_chars=10)
    assert fitted.log_line("https://www.metaculus.com/questions/1/") == (
        "📏 조사 글 길이: https://www.metaculus.com/questions/1/ · 원래 506글자 → 306글자 (상한 306) "
        "· 결과 4/4개 · 결과 설명 최대 50글자"
    )
    same = rb.fit_research(_two_by_two(), max_chars=1000, min_snippet_chars=10)
    assert same.log_line(None) == "📏 조사 글 길이: - · 506글자 그대로 (상한 1,000)"
    plain = rb.fit_research([("q", "a" * 400)], max_chars=100, min_snippet_chars=10)
    # 머리 'Search query 1 of 1: q\\n' 23글자 + 400 = 423글자
    assert plain.log_line("L") == "📏 조사 글 길이: L · 원래 423글자 → 100글자 (상한 100) · 끝을 잘라 맞춤"


# ---- 검색기와 search_each ---------------------------------------------------------------------


@pytest.fixture
def long_keenable(monkeypatch):
    """검색어마다 결과 10개 × 설명 5,000글자를 돌려주는 가짜 Keenable(인터넷 안 씀). 받은 검색어를 적어요."""
    import integrations.keenable_searcher as module

    seen: list[str] = []

    def fake_urlopen(request, timeout=None):
        query = json.loads(request.data.decode("utf-8"))["query"]
        seen.append(query)
        n = len(seen)
        results = [
            {
                "title": f"Result {n}-{r} about {query}",
                "url": f"https://example.org/{n}/{r}",
                "description": f"Lead {n}-{r}. " + ("long text " * 600)[:4990],
                "published_at": "2026-09-01T00:00:00Z",
            }
            for r in range(1, 11)
        ]
        return io.BytesIO(json.dumps({"results": results}).encode("utf-8"))

    monkeypatch.setattr(module, "urlopen", fake_urlopen)
    return seen


@pytest.fixture
def short_keenable(monkeypatch):
    """검색어마다 짧은 결과 2개(지금 시험들과 같은 모양)."""
    import integrations.keenable_searcher as module

    def fake_urlopen(request, timeout=None):
        body = {"results": [
            {"title": f"Title {k}", "url": f"https://example.org/{k}", "description": f"snippet {k}",
             "published_at": "2026-09-01T00:00:00Z"}
            for k in (1, 2)
        ]}
        return io.BytesIO(json.dumps(body).encode("utf-8"))

    monkeypatch.setattr(module, "urlopen", fake_urlopen)


def test_searcher_gives_result_lists_and_counts_them(long_keenable):
    searcher = KeenableSearcher()
    results = asyncio.run(searcher.invoke_results("abc"))
    assert len(results) == 10 and searcher.last_result_count == 10
    assert results[0]["title"] == "Result 1-1 about abc"
    # 글로 받는 길(템플릿 invoke)은 예전 모양 그대로예요
    text = asyncio.run(searcher.invoke("abc"))
    assert text.startswith("1. Result 2-1 about abc\n   https://example.org/2/1\n   Lead 2-1. long text")


def test_search_each_cuts_long_results_to_the_config_limit(long_keenable, caplog):
    with caplog.at_level(logging.INFO, logger="bot.search_queries"):
        text = asyncio.run(sq.search_each(KeenableSearcher(), [f"q{i}" for i in range(1, 6)], label="L"))
    assert len(text) <= config.RESEARCH_MAX_CHARS
    for i in range(1, 6):
        assert (
            f"Search query {i} of 5: q{i}\n1. Result {i}-1 about q{i}\n   https://example.org/{i}/1\n"
            f"   Published: 2026-09-01\n   Lead {i}-1."
        ) in text
    # 검색 결과 수 줄(F025)은 검색이 돌려준 수 그대로예요(줄인 뒤 수가 아니에요)
    assert "🔎 검색 결과 수: L · 검색어 5개 · 결과 50개 (10·10·10·10·10)" in caplog.text
    length_lines = [r.getMessage() for r in caplog.records if r.getMessage().startswith(rb.LENGTH_MARK)]
    # 손 계산 (상한 15,000, 최소 300). 제목 'Result 1-1 about q1' 19글자(10위 20), 주소 23글자(10위 24),
    # 날짜 줄(F026, today 없음) 'Published: 2026-09-01' 21글자 + 줄바꿈·빈칸 4.
    # 결과 하나 = 3 + 19 + 4 + 23 + 4 + 21 + 4 = 78(10위 4 + 20 + 4 + 24 + 4 + 21 + 4 = 81) + 설명.
    # 설명 = 'Lead 1-1. ' 10글자 + 'long text ' 반복 4,990글자(끝 빈칸은 지워져 4,989) = 4,999(10위 5,000).
    # 머리 'Search query 1 of 5: q1\\n' 24글자.
    # - 10위까지: 24 + 9×78 + 81 + 2×9 = 825, ×5 + 8 = 4,133 → 10,867 ÷ 50 = 217 < 300
    # - 9위까지: 24 + 9×78 + 2×8 = 742, ×5 + 8 = 3,718 → 11,282 ÷ 45 = 250 < 300
    # - 8위까지: 24 + 8×78 + 2×7 = 662, ×5 + 8 = 3,318 → 11,682 ÷ 40 = 292 < 300
    # - 7위까지: 24 + 7×78 + 2×6 = 582, ×5 + 8 = 2,918 → 12,082 ÷ 35 = 345 ≥ 300 → 이것
    # 원래 길이 = 4,133 + 45×4,999 + 5×5,000 = 254,088
    # (날짜 줄 전에는 8위까지·317글자였어요. 날짜 줄만큼 설명 자리가 줄어요.)
    assert length_lines == [
        f"📏 조사 글 길이: L · 원래 254,088글자 → {len(text):,}글자 (상한 15,000) · 결과 35/50개 · 결과 설명 최대 345글자"
    ]


def test_search_each_without_dates_keeps_the_f094_shape(long_keenable, caplog):
    """dates=False면 날짜 줄 없이 F094 때와 같은 글이에요(손 계산은 F094 그대로: 8위까지·317글자)."""
    with caplog.at_level(logging.INFO, logger="bot.search_queries"):
        text = asyncio.run(
            sq.search_each(KeenableSearcher(), [f"q{i}" for i in range(1, 6)], label="L", dates=False)
        )
    assert "Published:" not in text
    length_lines = [r.getMessage() for r in caplog.records if r.getMessage().startswith(rb.LENGTH_MARK)]
    assert length_lines == [
        f"📏 조사 글 길이: L · 원래 252,838글자 → {len(text):,}글자 (상한 15,000) · 결과 40/50개 · 결과 설명 최대 317글자"
    ]


def test_search_each_leaves_short_results_exactly_as_before(short_keenable, caplog):
    with caplog.at_level(logging.INFO, logger="bot.search_queries"):
        text = asyncio.run(sq.search_each(KeenableSearcher(), ["a", "b"], label="L"))
    # 상한 안이라 자르지 않아요. 결과마다 날짜 줄만 더해져요(F026, today를 안 줘서 '며칠 전'은 없음).
    assert text == (
        "Search query 1 of 2: a\n"
        "1. Title 1\n   https://example.org/1\n   Published: 2026-09-01\n   snippet 1\n\n"
        "2. Title 2\n   https://example.org/2\n   Published: 2026-09-01\n   snippet 2\n\n"
        "Search query 2 of 2: b\n"
        "1. Title 1\n   https://example.org/1\n   Published: 2026-09-01\n   snippet 1\n\n"
        "2. Title 2\n   https://example.org/2\n   Published: 2026-09-01\n   snippet 2"
    )
    assert f"📏 조사 글 길이: L · {len(text)}글자 그대로 (상한 {config.RESEARCH_MAX_CHARS:,})" in caplog.text


# ---- 봇 끝까지: 예측 부탁 글 하나에 들어간 조사 글 (F094 시험 조건) ---------------------------------


class FiveQueryWriter(FakeLlm):
    """검색어를 늘 5개 주는 가짜 검색어 AI (시험 조건: 검색어 5개)."""

    def __init__(self) -> None:
        super().__init__("query_writer")

    async def _mockable_direct_call_to_model(self, prompt):  # type: ignore[override]
        response = await super()._mockable_direct_call_to_model(prompt)
        lines = "\n".join(f"Query: five query {k}" for k in range(1, 6))
        return response.model_copy(update={"data": lines})


def _bot(query_writer=None):
    llms = fake_llms()
    llms["researcher"] = choose_llms(CLAUDE_ENV)["researcher"]
    assert llms["researcher"] == "keenable"
    if query_writer is not None:
        llms["query_writer"] = query_writer
    bot = bot_main.build_bot("test_questions", llms)
    bot.publish_reports_to_metaculus = False
    return bot, llms


def _research_in(prompt: str) -> str:
    start = prompt.index(RESEARCH_START) + len(RESEARCH_START)
    end = prompt.index(RESEARCH_END, start)
    return prompt[start:end]


def _forecast_prompts(llms) -> list[str]:
    return [p for p in llms["default"].prompts if RESEARCH_START in p]


def test_dry_run_with_long_search_results_keeps_every_forecast_prompt_under_the_limit(long_keenable):
    bot, llms = _bot(FiveQueryWriter())
    questions = [load_fixture_question(kind) for kind in FIXTURE_KINDS]
    with block_network() as attempts:
        reports = asyncio.run(bot.forecast_questions(questions, return_exceptions=True))
    assert attempts == []
    assert not [r for r in reports if isinstance(r, BaseException)]
    prompts = _forecast_prompts(llms)
    expected = len(questions) * config.RESEARCH_REPORTS_PER_QUESTION * config.PREDICTIONS_PER_RESEARCH_REPORT
    assert len(prompts) == expected
    assert len(long_keenable) == 5 * len(questions)  # 문제마다 검색어 5개
    for prompt in prompts:
        # 조사 글 끝의 기준 확률 칸(F027)은 상한 밖이에요(그 칸 길이는 BASE_RATE_MAX_CHARS가 막아요).
        research, section = base_rate.split(_research_in(prompt))
        assert section is not None and len(section) <= config.BASE_RATE_MAX_CHARS + len(base_rate.SECTION_INTRO) + 100
        assert len(research) <= config.RESEARCH_MAX_CHARS
        assert "Search query 5 of 5: five query 5" in research
        assert "Lead " in research


def test_dry_run_with_short_search_results_puts_the_same_research_as_before(short_keenable):
    bot, llms = _bot()
    question = load_fixture_question("binary")
    with block_network() as attempts:
        asyncio.run(bot.forecast_questions([question], return_exceptions=True))
    assert attempts == []
    prompts = _forecast_prompts(llms)
    assert len(prompts) == config.PREDICTIONS_PER_RESEARCH_REPORT
    queries = sq.parse_search_queries(fake_answer(llms["query_writer"].prompts[0]))
    assert len(queries) == 4
    # 결과마다 날짜 줄(F026). '며칠 전'은 부탁 글의 'Today is'와 같은 날(실전이라 진짜 오늘, UTC)에서 세요.
    from datetime import date, datetime, timezone

    days = (datetime.now(timezone.utc).date() - date(2026, 9, 1)).days
    dated = f"Published: 2026-09-01 ({days:,} days before today)"
    block = (
        f"1. Title 1\nhttps://example.org/1\n{dated}\nsnippet 1\n\n"
        f"2. Title 2\nhttps://example.org/2\n{dated}\nsnippet 2"
    )
    expected = "\n\n".join(f"Search query {n} of {len(queries)}: {q}\n{block}" for n, q in enumerate(queries, start=1))
    # 부탁 글 안에서는 템플릿 들여쓰기 정리(clean_indents)로 줄 앞 빈칸이 빠져요(전과 같음).
    # 검색 결과 부분은 전과 같고, 그 뒤에 기준 확률 칸(F027)이 붙어요.
    for prompt in prompts:
        research, section = base_rate.split(_research_in(prompt))
        assert research == expected
        assert section is not None and "Base rate: 20%" in section
