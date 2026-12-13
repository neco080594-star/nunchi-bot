"""검색 결과에 날짜 붙이기 (F026, bot/result_dates.py).

Keenable은 결과마다 발행 날짜(published_at)와 가져온 날짜(acquired_at)를 주는데, 템플릿 글 모양이 그 칸을 버려서
예측 AI는 결과가 언제 글인지 몰랐어요. 이제 결과마다 주소 줄 바로 아래에 날짜 줄이 들어가요.

기대 글은 손으로 적었어요(며칠 전도 손으로 셈). 인터넷은 쓰지 않아요(가짜 Keenable 응답).
실제 모양 시험 데이터: tests/fixtures/f026/keenable_dates.json (12-13에 받은 실제 결과 50개의 날짜 칸).
"""
from __future__ import annotations

import asyncio
import io
import json
import logging
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import pytest

from bot import comment as cm
from bot import config, leak_guard
from bot import research_budget as rb
from bot import result_dates as rd
from bot import search_queries as sq
from integrations.keenable_searcher import KeenableSearcher, format_result

UTC = timezone.utc
FIXTURE = Path(__file__).parent / "fixtures" / "f026" / "keenable_dates.json"
TODAY = date(2026, 12, 13)


def real_groups(snippet_fill: str = "word ") -> list[tuple[str, list[dict]]]:
    """시험 데이터의 결과 50개. 설명 글은 받은 길이만큼 가짜 글로 채워요."""
    data = json.loads(FIXTURE.read_text())
    groups = []
    for block in data["queries"]:
        items = []
        for raw in block["results"]:
            item = {k: v for k, v in raw.items() if k != "snippet_chars"}
            n = raw["snippet_chars"]
            item["snippet"] = (snippet_fill * (n // len(snippet_fill) + 1))[:n]
            items.append(item)
        groups.append((block["query"], items))
    return groups


# ---- 날짜 칸 이름 ---------------------------------------------------------------------------------


def test_date_keys_are_the_same_as_the_leak_guard():
    # 미래 엿보기 방지가 거르는 날짜와 부탁 글에 보이는 날짜가 같은 칸에서 나와야 해요.
    assert rd.PUBLISHED_KEYS == leak_guard.PUBLISHED_KEYS
    assert rd.UPDATED_KEYS == leak_guard.UPDATED_KEYS
    assert rd.FETCHED_KEYS == leak_guard.FETCHED_KEYS


# ---- 날짜 줄 (손으로 셈) -----------------------------------------------------------------------------


@pytest.mark.parametrize(
    "item, today, expected",
    [
        # 10-28 → 12-13: 10월 남은 3일 + 11월 30일 + 12월 13일 = 46일
        ({"published_at": "2026-10-28T00:00:00Z"}, TODAY, "Published: 2026-10-28 (46 days before today)"),
        ({"published_at": "2026-10-28T00:00:00Z"}, None, "Published: 2026-10-28"),
        ({"published_at": "2026-12-13T23:59:00Z"}, TODAY, "Published: 2026-12-13 (today)"),
        ({"published_at": "2026-12-12T01:00:00Z"}, TODAY, "Published: 2026-12-12 (1 day before today)"),
        ({"published_at": "2026-12-14"}, TODAY, "Published: 2026-12-14 (1 day after today)"),
        ({"published_at": "2026-12-15"}, TODAY, "Published: 2026-12-15 (2 days after today)"),
        # 2023-05-01 → 2026-12-13: 2023-05-01 → 2026-05-01 = 365×3 + 1(2024-02-29) = 1,096, + 5월 31·6월 30·7월 31
        # ·8월 31·9월 30·10월 31·11월 30 = 214, + 12일 = 1,322
        ({"published_at": "2023-05-01"}, TODAY, "Published: 2023-05-01 (1,322 days before today)"),
        # 고친 날짜가 더 늦으면 같이 (11-02 → 12-13 = 28 + 13 = 41일)
        (
            {"published_at": "2026-10-28T00:00:00Z", "updated_at": "2026-11-02T08:00:00Z"},
            TODAY,
            "Published: 2026-10-28 (46 days before today), updated 2026-11-02 (41 days before today)",
        ),
        # 고친 날짜가 같거나 이르면 안 적어요
        ({"published_at": "2026-10-28T09:00:00Z", "updated_at": "2026-10-28T23:00:00Z"}, TODAY,
         "Published: 2026-10-28 (46 days before today)"),
        ({"published_at": "2026-10-28", "dateModified": "2026-10-01"}, TODAY,
         "Published: 2026-10-28 (46 days before today)"),
        ({"updated_at": "2026-11-02"}, TODAY, "Published: not given; updated 2026-11-02 (41 days before today)"),
        # 12-03 → 12-13 = 10일
        ({"acquired_at": "2026-12-03T16:39:56Z"}, TODAY,
         "Published: not given; page fetched 2026-12-03 (10 days before today)"),
        ({"published_at": None, "acquired_at": "2026-12-03T16:39:56Z"}, TODAY,
         "Published: not given; page fetched 2026-12-03 (10 days before today)"),
        # 가져온 날짜는 발행 날짜가 있으면 안 적어요
        ({"published_at": "2026-10-28", "acquired_at": "2026-12-03T16:39:56Z"}, TODAY,
         "Published: 2026-10-28 (46 days before today)"),
        # 같은 종류 칸이 여럿이면 가장 늦은 날짜(미래 엿보기 방지와 같은 규칙)
        ({"published_at": "2026-10-01", "date": "2026-10-28"}, TODAY, "Published: 2026-10-28 (46 days before today)"),
        ({"acquired_at": "2026-12-03", "crawled_at": "2026-11-20"}, TODAY,
         "Published: not given; page fetched 2026-12-03 (10 days before today)"),
        ({}, TODAY, "Published: not given; no date"),
        ({"published_at": "", "acquired_at": "  "}, TODAY, "Published: not given; no date"),
        # 읽을 수 없는 발행 날짜는 없는 것으로
        ({"published_at": "last Tuesday", "acquired_at": "2026-12-03T16:39:56Z"}, TODAY,
         "Published: not given; page fetched 2026-12-03 (10 days before today)"),
    ],
)
def test_date_line_by_hand(item, today, expected):
    assert rd.date_line(item, today) == expected


def test_time_zones_become_utc_dates():
    # 시간대가 있으면 UTC 날짜로: 10-28 23:30 (UTC-5) = 10-29 04:30 UTC
    assert rd.read_date("2026-10-28T23:30:00-05:00") == date(2026, 10, 29)
    # 10-29 01:00 (UTC+9) = 10-28 16:00 UTC
    assert rd.read_date("2026-10-29T01:00:00+09:00") == date(2026, 10, 28)
    # 시간대가 없으면 적힌 날짜 그대로
    assert rd.read_date("2026-10-28T23:30:00") == date(2026, 10, 28)
    assert rd.read_date("2026-10-28") == date(2026, 10, 28)
    # 이메일 꼴 날짜
    assert rd.read_date("Wed, 28 Oct 2026 22:00:00 -0500") == date(2026, 10, 29)
    assert rd.read_date(datetime(2026, 10, 28, 23, 0, tzinfo=timezone(timedelta(hours=-3)))) == date(2026, 10, 29)
    assert rd.read_date(date(2026, 10, 28)) == date(2026, 10, 28)
    for bad in (None, "", "   ", "soon", 12345, "2026-13-01"):
        assert rd.read_date(bad) is None


def test_today_as_a_moment_is_counted_in_utc():
    item = {"published_at": "2026-12-12T12:00:00Z"}
    # 12-13 08:00 서울 = 12-12 23:00 UTC → 같은 날
    seoul = datetime(2026, 12, 13, 8, 0, tzinfo=timezone(timedelta(hours=9)))
    assert rd.date_line(item, seoul) == "Published: 2026-12-12 (today)"
    # 시간대 없는 순간은 UTC로 봐요
    assert rd.date_line(item, datetime(2026, 12, 13, 0, 30)) == "Published: 2026-12-12 (1 day before today)"
    # 채점의 '지금'(기준 날짜 바로 앞 순간): 기준 12-01 00:00 UTC → 11-30 23:59:59.999999
    now = leak_guard.parse_cutoff("2026-12-01T00:00:00Z") - timedelta(microseconds=1)
    assert rd.date_line({"published_at": "2026-11-30"}, now) == "Published: 2026-11-30 (today)"


# ---- 날짜 줄 다시 읽기 --------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "line, tag",
    [
        ("Published: 2026-10-28 (46 days before today)", "2026-10-28"),
        ("   Published: 2026-10-28", "2026-10-28"),
        ("Published: 2026-10-28 (1,322 days before today), updated 2026-11-02 (41 days before today)", "2026-10-28"),
        ("Published: 2026-12-14 (1 day after today)", "2026-12-14"),
        ("Published: 2026-12-13 (today)", "2026-12-13"),
        ("Published: not given; updated 2026-11-02 (41 days before today)", "updated 2026-11-02"),
        ("Published: not given; page fetched 2026-12-03 (10 days before today)", "fetched 2026-12-03"),
        ("Published: not given; page fetched 2026-12-03", "fetched 2026-12-03"),
        ("Published: not given; no date", None),
    ],
)
def test_parse_date_line_by_hand(line, tag):
    parsed = rd.parse_date_line(line)
    assert parsed is not None and parsed.tag == tag


@pytest.mark.parametrize(
    "line",
    [
        "   snippet text",
        "Published: yesterday",
        "Published: 2026-10-28 and more words",
        "Published: 2026-10-28 (46 days ago)",
        "published: 2026-10-28",
        "",
    ],
)
def test_other_lines_are_not_date_lines(line):
    assert rd.parse_date_line(line) is None


def test_newest_first_key_puts_fetched_only_results_last():
    keys = {
        "pub": rd.ResultDates(date(2026, 9, 1)).newest_first_key,
        "upd": rd.ResultDates(updated=date(2026, 11, 20)).newest_first_key,
        "fetch": rd.ResultDates(fetched=date(2026, 12, 12)).newest_first_key,
        "none": rd.ResultDates().newest_first_key,
    }
    assert sorted(keys, key=keys.get, reverse=True) == ["upd", "pub", "fetch", "none"]


def test_allowed_tags_by_hand():
    assert rd.ResultDates(date(2026, 10, 28)).allowed_tags() == {("", "2026-10-28")}
    assert rd.ResultDates(date(2026, 10, 28), date(2026, 11, 2)).allowed_tags() == {
        ("", "2026-10-28"), ("updated", "2026-11-02")
    }
    assert rd.ResultDates(updated=date(2026, 11, 2)).allowed_tags() == {("", "2026-11-02"), ("updated", "2026-11-02")}
    assert rd.ResultDates(fetched=date(2026, 12, 3)).allowed_tags() == {("fetched", "2026-12-03")}
    assert rd.ResultDates(date(2026, 10, 28), fetched=date(2026, 12, 3)).allowed_tags() == {("", "2026-10-28")}
    assert rd.ResultDates().allowed_tags() == set()


def test_every_real_result_round_trips():
    """실제 결과 50개: 날짜 줄을 만들고 다시 읽으면 같은 날짜 표시. 발행 32개·가져온 날짜만 16개·없음 2개."""
    counts = {"published": 0, "fetched": 0, "none": 0}
    for _, items in real_groups():
        for item in items:
            line = rd.date_line(item, TODAY)
            parsed = rd.parse_date_line(line)
            assert parsed is not None, line
            assert parsed.tag == rd.result_dates(item).tag
            if item.get("published_at"):
                counts["published"] += 1
                assert parsed.tag == item["published_at"][:10]  # 모두 'Z'(UTC) 값이라 앞 10글자가 날짜
            elif item.get("acquired_at"):
                counts["fetched"] += 1
                assert parsed.tag == f"fetched {item['acquired_at'][:10]}"
            else:
                counts["none"] += 1
                assert line == "Published: not given; no date"
    assert counts == {"published": 32, "fetched": 16, "none": 2}


# ---- 조사 글 모양 -----------------------------------------------------------------------------------


def test_format_result_puts_the_date_line_right_under_the_address():
    item = {"title": "T", "url": "https://e.org/1", "description": "snip"}
    assert format_result(1, item, date_line="Published: 2026-10-28") == (
        "1. T\n   https://e.org/1\n   Published: 2026-10-28\n   snip"
    )
    # 날짜 줄이 없으면 템플릿 모양 그대로
    assert format_result(1, item) == "1. T\n   https://e.org/1\n   snip"
    # 설명이 비면 날짜 줄이 끝
    assert format_result(2, {"title": "T", "url": "u"}, date_line="Published: not given; no date") == (
        "2. T\n   u\n   Published: not given; no date"
    )


def test_render_with_dates_by_hand():
    groups = [
        ("q1", [{"title": "T", "url": "https://e.org/1", "description": "snip", "published_at": "2026-10-28T00:00:00Z"},
                {"title": "U", "url": "https://e.org/2", "description": "more", "acquired_at": "2026-12-03T16:39:56Z"}]),
        ("q2", []),
    ]
    assert rb.render(groups, dates=True, today=TODAY) == (
        "Search query 1 of 2: q1\n"
        "1. T\n"
        "   https://e.org/1\n"
        "   Published: 2026-10-28 (46 days before today)\n"
        "   snip\n"
        "\n"
        "2. U\n"
        "   https://e.org/2\n"
        "   Published: not given; page fetched 2026-12-03 (10 days before today)\n"
        "   more\n"
        "\n"
        "Search query 2 of 2: q2\n"
        "No Keenable search results found."
    )
    # dates를 안 주면 F094 모양 그대로
    assert "Published:" not in rb.render(groups)


def _dated_blocks(research: str):
    groups = cm.parse_search_results(research)
    assert groups is not None
    return groups


def test_real_results_fit_the_limit_and_every_kept_result_keeps_its_date():
    groups = real_groups()
    fitted = rb.fit_research(groups, config.RESEARCH_MAX_CHARS, dates=True, today=TODAY)
    assert len(fitted.text) <= config.RESEARCH_MAX_CHARS
    parsed = _dated_blocks(fitted.text)
    assert [q for q, _ in parsed] == [q for q, _ in groups]
    kept = 0
    for (_, items), (_, raw) in zip(parsed, groups):
        for item, original in zip(items, raw):
            kept += 1
            assert item.url == original["url"]
            assert item.dates is not None and item.dates.tag == rd.result_dates(original).tag
    assert kept == fitted.results_kept
    # 날짜 줄은 결과마다 정확히 하나
    assert fitted.text.count("\n   Published: ") == kept


def test_real_results_cost_of_date_lines_by_count():
    """같은 상한(15,000) 안에서 날짜 줄만큼 설명 자리가 줄어요. 얼마나 줄었는지 세어 적어 둬요(시험이 고정)."""
    groups = real_groups()
    before = rb.fit_research(groups, config.RESEARCH_MAX_CHARS)
    after = rb.fit_research(groups, config.RESEARCH_MAX_CHARS, dates=True, today=TODAY)
    date_chars = sum(len(rd.date_line(item, TODAY)) + 4 for _, items in groups for item in items)
    assert before.original_chars + date_chars == after.original_chars
    assert len(after.text) <= config.RESEARCH_MAX_CHARS and len(before.text) <= config.RESEARCH_MAX_CHARS
    # 12-13 실제 결과 50개(설명 글 합 62,052글자): 날짜 줄 2,683글자가 더해져요(69,870 → 72,553).
    # 두 경우 모두 검색어마다 6위까지(30개) 남고, 설명 최대 길이가 373 → 311글자로 줄어요(약 17%).
    # 상한(비용)은 그대로 두고 날짜를 얻는 대신 설명을 조금 덜 읽어요.
    assert (before.original_chars, after.original_chars) == (69_870, 72_553)
    assert after.results_kept == before.results_kept == 30
    assert (before.snippet_limit, after.snippet_limit) == (373, 311)


# ---- search_each와 봇 조사 ------------------------------------------------------------------------


@pytest.fixture
def real_keenable(monkeypatch):
    """검색어 차례대로 시험 데이터의 결과 10개씩을 돌려주는 가짜 Keenable."""
    import integrations.keenable_searcher as module

    groups = real_groups()
    seen: list[str] = []

    def fake_urlopen(request, timeout=None):
        query = json.loads(request.data.decode("utf-8"))["query"]
        seen.append(query)
        _, items = groups[(len(seen) - 1) % len(groups)]
        return io.BytesIO(json.dumps({"results": items}).encode("utf-8"))

    monkeypatch.setattr(module, "urlopen", fake_urlopen)
    return groups, seen


def test_search_each_dates_every_real_result(real_keenable, caplog):
    groups, _ = real_keenable
    with caplog.at_level(logging.INFO, logger="bot.search_queries"):
        text = asyncio.run(sq.search_each(KeenableSearcher(), [q for q, _ in groups], label="L", today=TODAY))
    parsed = _dated_blocks(text)
    # 상한 15,000에 맞추느라 검색어마다 6위까지(30개) 남아요(위 시험). 남은 결과는 모두 날짜 줄이 있어요.
    assert sum(len(items) for _, items in parsed) == 30
    assert all(item.dates is not None for _, items in parsed for item in items)
    assert "🔎 검색 결과 수: L · 검색어 5개 · 결과 50개 (10·10·10·10·10)" in caplog.text
    assert "Published: 2026-12-08 (5 days before today)" in text  # 위키백과 2028 민주당 경선 여론조사(12-08)


def test_bot_research_counts_days_from_the_backtest_cutoff(monkeypatch):
    """채점이면 '며칠 전'은 기준 날짜(10-01) 바로 앞 순간에서 세고, 기준 뒤 결과와 날짜 없는 결과는 빠져요."""
    import integrations.keenable_searcher as module
    import main as bot_main
    from bot.fake_llm import fake_llms
    from test_time_left import question_with_cutoff

    def fake_urlopen(request, timeout=None):
        results = [
            {"title": "Early", "url": "https://e.org/early", "description": "a", "published_at": "2026-09-20T10:00:00Z"},
            {"title": "Late", "url": "https://e.org/late", "description": "b", "published_at": "2026-10-05T10:00:00Z"},
            {"title": "Fetched", "url": "https://e.org/fetched", "description": "c", "acquired_at": "2026-09-30T23:00:00Z"},
            {"title": "Undated", "url": "https://e.org/undated", "description": "d"},
        ]
        return io.BytesIO(json.dumps({"results": results}).encode("utf-8"))

    monkeypatch.setattr(module, "urlopen", fake_urlopen)
    llms = fake_llms()
    llms["researcher"] = "keenable"
    bot = bot_main.build_bot("test_questions", llms)
    research = asyncio.run(bot.run_research(question_with_cutoff("binary")))
    # 기준 2026-10-01 00:00 UTC → '지금'은 09-30. 09-20 → 10일 전, 09-30 → 오늘
    assert "1. Early\n   https://e.org/early\n   Published: 2026-09-20 (10 days before today)\n   a" in research
    assert "2. Fetched\n   https://e.org/fetched\n   Published: not given; page fetched 2026-09-30 (today)\n   c" in research
    assert "Late" not in research and "Undated" not in research


def test_bot_research_in_a_live_run_counts_from_the_real_today(monkeypatch):
    import integrations.keenable_searcher as module
    import main as bot_main
    from bot.fake_llm import fake_llms
    from bot.fixtures import load_fixture_question

    yesterday = (datetime.now(UTC) - timedelta(days=1)).date().isoformat()

    def fake_urlopen(request, timeout=None):
        results = [{"title": "News", "url": "https://e.org/n", "description": "x", "published_at": f"{yesterday}T12:00:00Z"}]
        return io.BytesIO(json.dumps({"results": results}).encode("utf-8"))

    monkeypatch.setattr(module, "urlopen", fake_urlopen)
    llms = fake_llms()
    llms["researcher"] = "keenable"
    bot = bot_main.build_bot("test_questions", llms)
    research = asyncio.run(bot.run_research(load_fixture_question("binary")))
    assert f"   Published: {yesterday} (1 day before today)\n" in research


# ---- 공개 해설 댓글의 출처 목록 (bot/comment.py) ------------------------------------------------------


DATED_RESEARCH = rb.render(
    [
        ("alpha", [
            {"title": "Title A", "url": "https://a.example/1", "description": "snippet a", "published_at": "2026-10-28T00:00:00Z"},
            {"title": "Title B", "url": "https://a.example/2", "description": "snippet b", "acquired_at": "2026-12-03T16:39:56Z"},
            {"title": "Title C", "url": "", "description": "snippet c"},
        ]),
        ("beta", []),
    ],
    dates=True,
    today=TODAY,
)


def test_comment_parser_reads_the_date_lines():
    groups = cm.parse_search_results(DATED_RESEARCH)
    assert [(q, [(i.title, i.url, i.dates.tag if i.dates else "-") for i in items]) for q, items in groups] == [
        ("alpha", [("Title A", "https://a.example/1", "2026-10-28"),
                   ("Title B", "https://a.example/2", "fetched 2026-12-03"),
                   ("Title C", "", None)]),
        ("beta", []),
    ]
    # 날짜 줄은 설명 글로 넘어가지 않고, 옛 읽기 함수는 (제목, 주소) 그대로예요
    assert cm.parse_search_research(DATED_RESEARCH) == [
        ("alpha", [("Title A", "https://a.example/1"), ("Title B", "https://a.example/2"), ("Title C", "")]),
        ("beta", []),
    ]


def test_comment_source_lines_start_with_the_date_by_hand():
    groups = cm.parse_search_results(DATED_RESEARCH)
    body, shown = cm.render_search(DATED_RESEARCH, groups, None, 120)
    assert shown == 3
    assert body == (
        f"The forecasters read these web search results ({len(DATED_RESEARCH):,} characters with short descriptions)."
        " Only dates, titles and links are listed here.\n\n"
        "### Search query 1 of 2: alpha\n"
        "1. [2026-10-28] Title A — https://a.example/1\n"
        "2. [fetched 2026-12-03] Title B — https://a.example/2\n"
        "3. [no date] Title C\n\n"
        "### Search query 2 of 2: beta\n"
        "No results."
    )


def test_comment_without_date_lines_is_unchanged():
    old = rb.render([("alpha", [{"title": "Title A", "url": "https://a.example/1", "description": "s"}])])
    body, _ = cm.render_search(old, cm.parse_search_results(old), None, 120)
    assert "Only titles and links are listed here." in body
    assert "1. Title A — https://a.example/1" in body


def test_dated_comment_keeps_its_sections():
    piece = cm.ReportPiece(DATED_RESEARCH, "- [2026-10-28] A (https://a.example/1)", [cm.ForecastPiece("1%", "r")] * 5)
    comment = cm.build_comment("Q?", "1%", [], [piece])
    assert comment.sections_ok and not comment.escaped
    assert "1. [2026-10-28] Title A — https://a.example/1" in comment.text
    assert "#### " not in comment.text.split("### Research Summary")[1].split("# RESEARCH")[0]
    assert comment.sources_total == 3 and comment.sources_shown == 3
