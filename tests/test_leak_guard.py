"""미래 엿보기 방지 시험 (F017).

과거 문제로 채점할 때 봇이 그 문제 마감 뒤의 자료를 보면 점수가 부풀어요(운영 규칙 9조, 설계서 5장).
그래서 조사 단계에 문제마다 '기준 날짜'를 넘기고, 그 뒤 날짜의 검색 결과를 빼요.

정한 규칙 (bot/leak_guard.py):
- 자료의 날짜 = 발행 날짜. 발행 날짜가 없으면 검색 도구가 그 쪽을 가져온 날짜(그때의 내용이라서).
  고친 날짜가 더 늦으면 고친 날짜.
- 그 날짜가 기준 날짜보다 늦으면 빼요. 기준 날짜와 딱 같으면 남겨요.
- 날짜가 없거나 읽을 수 없는 자료는 빼요(빼는 쪽이 안전).
- 시간대가 없는 시각은 세계에서 가장 늦은 곳(UTC-12) 시각으로, 날짜만 있으면 그날이 가장 늦게
  끝나는 때(다음 날 12:00 UTC)로 봐요. 기준 날짜 바로 앞뒤 자료를 잘못 남기지 않으려고요.
- 채점 실행기는 문제마다 기준 날짜 = 마감 시각(해결이 더 이르면 해결 시각)을 넘겨요.
- 기준 날짜가 있는데 날짜로 거를 수 없는 조사 도구(AskNews, smart-searcher, 검색 AI)면 조사를 멈춰요.
- 닫힌 문제를 기준 날짜 없이 조사하지 않아요.

가짜 검색 결과는 Keenable 공개 검색의 실제 응답 모양(2026-12-07 확인) 그대로예요:
{"query", "mode", "results": [{"title", "url", "description", "snippet", "published_at"(있을 때만), "acquired_at"}]}
기대값은 손으로 적은 날짜예요. 코드로 기대값을 만들지 않아요.
"""
from __future__ import annotations

import asyncio
import copy
import io
import json
from datetime import datetime, timezone

import pytest
from forecasting_tools import GeneralLlm
from forecasting_tools.data_models.questions import QuestionState

import main as bot_main
from backtest import run as bt
from bot import base_rate, leak_guard
from bot.fake_llm import fake_llms
from bot.fixtures import load_fixture_question
from bot.leak_guard import LeakGuardError


def utc(*args) -> datetime:
    return datetime(*args, tzinfo=timezone.utc)


# 문제 마감(기준 날짜): 2026-10-01 00:00 UTC
CLOSE = "2026-10-01T00:00:00Z"


def _result(title, url, published_at=None, acquired_at=None, snippet="..."):
    item = {"title": title, "url": url, "description": "", "snippet": snippet}
    if published_at is not None:
        item["published_at"] = published_at
    if acquired_at is not None:
        item["acquired_at"] = acquired_at
    return item


# 손으로 고른 가짜 검색 결과 7개와, 기준 날짜 2026-10-01 00:00 UTC에서의 판정
FAKE_RESULTS = [
    # 1. 마감 전 발행, 검색 도구는 마감 뒤에 가져옴 → 발행 날짜로 판정 → 남김
    _result("Fed holds rates in September", "https://news.example/a1",
            "2026-09-16T18:00:14Z", "2026-11-07T16:13:08Z"),
    # 2. 마감 뒤 발행 → 뺌
    _result("Fed hikes in October", "https://news.example/a2",
            "2026-10-07T18:00:37Z", "2026-11-22T01:44:58Z"),
    # 3. 발행 날짜 없는 실시간 쪽, 마감 뒤에 가져옴 → 그때 내용이라 뺌
    _result("Fed rate monitor (live)", "https://news.example/a3", None, "2026-12-01T01:01:31Z"),
    # 4. 발행 날짜 없는 쪽, 마감 전에 가져옴 → 남김
    _result("FOMC meeting schedule", "https://news.example/a4", None, "2026-09-20T08:00:00Z"),
    # 5. 딱 마감 시각에 발행 → 남김
    _result("Statement at the close", "https://news.example/a5", "2026-10-01T00:00:00Z", "2026-10-01T00:05:00Z"),
    # 6. 마감 1초 뒤 발행 → 뺌
    _result("One second late", "https://news.example/a6", "2026-10-01T00:00:01Z", "2026-10-01T00:09:00Z"),
    # 7. 날짜가 하나도 없음 → 뺌
    _result("Undated page", "https://news.example/a7"),
]
KEPT_TITLES = ["Fed holds rates in September", "FOMC meeting schedule", "Statement at the close"]
LATE_TITLES = ["Fed hikes in October", "Fed rate monitor (live)", "One second late"]
UNDATED_TITLES = ["Undated page"]


def _titles(items):
    return [item["title"] for item in items]


# ---- 자료의 날짜 읽기 -----------------------------------------------------------------


@pytest.mark.parametrize(
    "item, want",
    [
        ({"published_at": "2026-12-07T10:03:21Z"}, utc(2026, 12, 7, 10, 3, 21)),
        # 시간대가 붙은 시각은 세계 표준시로 바꿔요: 19:03 KST = 10:03 UTC
        ({"published_at": "2026-12-07T19:03:21+09:00"}, utc(2026, 12, 7, 10, 3, 21)),
        ({"published_at": "2026-12-07T10:03:21.500Z"}, utc(2026, 12, 7, 10, 3, 21, 500000)),
        # RSS 모양 날짜
        ({"published_at": "Mon, 07 Dec 2026 10:03:21 GMT"}, utc(2026, 12, 7, 10, 3, 21)),
        # 날짜만: 그날이 가장 늦게 끝나는 때(UTC-12의 자정) = 다음 날 12:00 UTC
        ({"published_at": "2026-11-30"}, utc(2026, 12, 1, 12, 0, 0)),
        # 시간대 없는 시각: 가장 늦은 곳(UTC-12) 시각으로 = 12시간 뒤
        ({"published_at": "2026-11-30T10:00:00"}, utc(2026, 11, 30, 22, 0, 0)),
        # 발행 날짜가 있으면 가져온 날짜는 안 봐요
        ({"published_at": "2026-09-16T18:00:14Z", "acquired_at": "2026-11-07T16:13:08Z"}, utc(2026, 9, 16, 18, 0, 14)),
        # 발행 날짜가 없으면 가져온 날짜(그때의 내용)
        ({"acquired_at": "2026-12-01T01:01:31Z"}, utc(2026, 12, 1, 1, 1, 31)),
        # 고친 날짜가 더 늦으면 고친 날짜
        ({"published_at": "2026-09-01T00:00:00Z", "updated_at": "2026-10-15T00:00:00Z"}, utc(2026, 10, 15)),
        # 고친 날짜가 더 이르면(이상한 값) 발행 날짜
        ({"published_at": "2026-09-01T00:00:00Z", "updated_at": "2026-08-01T00:00:00Z"}, utc(2026, 9, 1)),
        # 다른 검색 도구들이 쓰는 이름도 읽어요
        ({"publishedDate": "2026-09-02T00:00:00Z"}, utc(2026, 9, 2)),
        ({"pub_date": "2026-09-03T00:00:00Z"}, utc(2026, 9, 3)),
        ({"date": "2026-09-04T00:00:00Z"}, utc(2026, 9, 4)),
        ({"datePublished": "2026-09-05T00:00:00Z", "dateModified": "2026-09-06T00:00:00Z"}, utc(2026, 9, 6)),
        # 빈 값은 '날짜 안 적힘'으로 봐요 → 가져온 날짜로
        ({"published_at": "", "acquired_at": "2026-09-07T00:00:00Z"}, utc(2026, 9, 7)),
        ({"published_at": None, "acquired_at": "2026-09-08T00:00:00Z"}, utc(2026, 9, 8)),
    ],
)
def test_content_time_reads_the_date_of_the_content(item, want):
    assert leak_guard.content_time(item) == want


@pytest.mark.parametrize(
    "item",
    [
        {"title": "no dates"},
        {"published_at": ""},
        # 읽을 수 없는 날짜가 하나라도 있으면 '날짜 모름'이에요 (그게 더 늦은 날짜일 수 있어서)
        {"published_at": "last week"},
        {"published_at": "2026-11"},
        {"published_at": 1764543210},
        {"published_at": True},
        {"published_at": "2026-09-01T00:00:00Z", "updated_at": "yesterday"},
        {"acquired_at": "2026-09-01T00:00:00Z", "dateModified": "?"},
    ],
)
def test_content_time_is_unknown_when_no_readable_date(item):
    assert leak_guard.content_time(item) is None


# ---- 기준 날짜로 거르기 (F017 확인 방법: 마감일 뒤 날짜의 가짜 검색 결과가 빠짐) -------------------


def test_search_results_dated_after_the_close_are_removed():
    result = leak_guard.filter_before_cutoff(FAKE_RESULTS, CLOSE)
    assert _titles(result.kept) == KEPT_TITLES  # 순서도 그대로
    assert _titles(result.dropped_late) == LATE_TITLES
    assert _titles(result.dropped_undated) == UNDATED_TITLES


def test_filter_keeps_counts_and_says_them_in_one_line():
    result = leak_guard.filter_before_cutoff(FAKE_RESULTS, CLOSE)
    assert (result.total, len(result.kept), len(result.dropped_late), len(result.dropped_undated)) == (7, 3, 3, 1)
    line = result.summary_line()
    assert "7" in line and "3" in line and "1" in line
    assert "2026-10-01 00:00 UTC" in line


def test_filter_does_not_change_the_given_list():
    items = copy.deepcopy(FAKE_RESULTS)
    leak_guard.filter_before_cutoff(items, CLOSE)
    assert items == FAKE_RESULTS


def test_filter_accepts_an_aware_datetime_cutoff():
    result = leak_guard.filter_before_cutoff(FAKE_RESULTS, utc(2026, 10, 1))
    assert _titles(result.kept) == KEPT_TITLES


def test_date_only_item_is_kept_only_when_that_day_is_over_everywhere():
    # 9월 30일만 적힌 자료는 10월 1일 12:00 UTC가 지나야 확실히 '그 전'이에요.
    items = [{"title": "day", "published_at": "2026-09-30"}]
    assert leak_guard.filter_before_cutoff(items, "2026-10-01T11:59:59Z").kept == []
    assert _titles(leak_guard.filter_before_cutoff(items, "2026-10-01T12:00:00Z").kept) == ["day"]


@pytest.mark.parametrize(
    "bad_cutoff",
    [
        "2026-10-01",  # 날짜만: 어느 시각인지 모름
        "2026-10-01T00:00:00",  # 시간대 없음
        datetime(2026, 10, 1),  # 시간대 없음
        "soon",
        "",
        None,
    ],
)
def test_cutoff_must_be_an_exact_time_with_timezone(bad_cutoff):
    with pytest.raises(ValueError):
        leak_guard.filter_before_cutoff(FAKE_RESULTS, bad_cutoff)


# ---- Keenable 검색에 기준 날짜 끼우기 -----------------------------------------------------


class _FakeKeenableResponse(io.BytesIO):
    """urlopen이 돌려주는 응답 흉내: with 문과 read()만 써요."""


@pytest.fixture
def fake_keenable(monkeypatch):
    """Keenable에 가는 대신 가짜 응답을 돌려줘요. 받은 부탁(검색어)을 적어 둬요."""
    import integrations.keenable_searcher as keenable

    calls: list[dict] = []

    def fake_urlopen(request, timeout=None):
        calls.append(json.loads(request.data.decode("utf-8")))
        body = {"query": calls[-1]["query"], "mode": "pro", "results": copy.deepcopy(FAKE_RESULTS)}
        return _FakeKeenableResponse(json.dumps(body).encode("utf-8"))

    monkeypatch.setattr(keenable, "urlopen", fake_urlopen)
    return calls


def test_keenable_with_cutoff_shows_only_results_before_the_close(fake_keenable):
    searcher = leak_guard.CutoffKeenableSearcher(CLOSE)
    text = asyncio.run(searcher.invoke("Will the Fed hike in October 2026?"))
    for title in KEPT_TITLES:
        assert title in text
    for title in LATE_TITLES + UNDATED_TITLES:
        assert title not in text
    assert fake_keenable == [{"query": "Will the Fed hike in October 2026?", "max_results": 10}]
    assert searcher.last_filter is not None and len(searcher.last_filter.kept) == 3


def test_keenable_with_cutoff_before_every_result_finds_nothing(fake_keenable):
    searcher = leak_guard.CutoffKeenableSearcher("2026-01-01T00:00:00Z")
    text = asyncio.run(searcher.invoke("q"))
    assert text == "No Keenable search results found."


# ---- 문제에 기준 날짜 붙이기 ----------------------------------------------------------------


def test_question_carries_its_research_cutoff():
    question = load_fixture_question("binary")
    assert leak_guard.research_cutoff_for(question) is None  # 열린 문제, 기준 날짜 없음 = 실전
    leak_guard.set_research_cutoff(question, "2026-10-01T09:00:00+09:00")
    assert leak_guard.research_cutoff_for(question) == utc(2026, 10, 1, 0, 0, 0)
    # 보고서를 글(JSON)로 저장할 때 깨지지 않게 글자로 넣어요.
    json.dumps(question.custom_metadata)


@pytest.mark.parametrize("bad", ["2026-10-01", "2026-10-01T00:00:00", "soon", None])
def test_question_cutoff_must_be_an_exact_time(bad):
    question = load_fixture_question("binary")
    with pytest.raises(ValueError):
        leak_guard.set_research_cutoff(question, bad)


@pytest.mark.parametrize("state", [QuestionState.CLOSED, QuestionState.RESOLVED])
def test_closed_question_without_cutoff_is_not_researched(state):
    question = load_fixture_question("binary")
    question.state = state
    with pytest.raises(LeakGuardError):
        leak_guard.research_cutoff_for(question)
    leak_guard.set_research_cutoff(question, CLOSE)
    assert leak_guard.research_cutoff_for(question) == utc(2026, 10, 1)


# ---- 날짜로 거를 수 없는 조사 도구 --------------------------------------------------------


@pytest.mark.parametrize(
    "researcher",
    [
        "keenable",  # 날짜로 걸러요
        None,
        "",
        "None",
        "no_research",
        GeneralLlm(model="anthropic/claude-sonnet-5-5"),  # 지금 쓰는 조사 AI: 검색 없이 기억만
        "anthropic/claude-sonnet-5-5",
        fake_llms()["researcher"],  # 건식 실행 가짜 AI (이름 dryrun/fake-researcher)
    ],
)
def test_researchers_that_add_no_unfiltered_search_are_allowed(researcher):
    leak_guard.check_researcher_allowed(researcher)


@pytest.mark.parametrize(
    "researcher",
    [
        "asknews/news-summaries",
        "asknews/deep-research/low-depth",
        "smart-searcher/anthropic/claude-sonnet-5-5",
        GeneralLlm(model="perplexity/sonar-pro"),
        GeneralLlm(model="openrouter/openai/gpt-4o-search-preview"),
        "openai/gpt-4o-search-preview",
        "metaculus/gpt-4o-search-preview",
        GeneralLlm(model="openrouter/openai/gpt-4o:online"),
        "exa/exa",
        GeneralLlm.grounded_model("gemini/gemini-2.5-flash"),  # 구글 검색 도구가 붙은 AI
        GeneralLlm(model="anthropic/claude-sonnet-5-5", web_search_options={"search_context_size": "low"}),
        GeneralLlm(model="openrouter/anthropic/claude-sonnet-5-5", extra_body={"plugins": [{"id": "web"}]}),
    ],
)
def test_researchers_that_search_without_date_limits_are_refused(researcher):
    with pytest.raises(LeakGuardError):
        leak_guard.check_researcher_allowed(researcher)


# ---- 봇의 조사 단계 (main.py) ----------------------------------------------------------------


def _bot_with_researcher(researcher):
    llms = fake_llms()
    llms["researcher"] = researcher
    bot = bot_main.build_bot("test_questions", llms)
    bot.publish_reports_to_metaculus = False
    return bot


def test_bot_research_with_cutoff_drops_results_after_the_close(fake_keenable):
    bot = _bot_with_researcher("keenable")
    question = load_fixture_question("binary")
    leak_guard.set_research_cutoff(question, CLOSE)
    research = asyncio.run(bot.run_research(question))
    for title in KEPT_TITLES:
        assert title in research
    for title in LATE_TITLES + UNDATED_TITLES:
        assert title not in research


def test_bot_research_without_cutoff_is_unchanged_for_live_runs(fake_keenable):
    bot = _bot_with_researcher("keenable")
    question = load_fixture_question("binary")  # 열린 문제, 기준 날짜 없음
    research = asyncio.run(bot.run_research(question))
    for title in KEPT_TITLES + LATE_TITLES + UNDATED_TITLES:
        assert title in research


def test_bot_refuses_unfiltered_search_tool_before_searching(monkeypatch):
    searched = []

    class RecordingAskNews:
        async def call_preconfigured_version(self, *args, **kwargs):
            searched.append(args)
            return "news"

    monkeypatch.setattr(bot_main, "AskNewsSearcher", RecordingAskNews)
    bot = _bot_with_researcher("asknews/news-summaries")
    question = load_fixture_question("binary")
    leak_guard.set_research_cutoff(question, CLOSE)
    with pytest.raises(LeakGuardError):
        asyncio.run(bot.run_research(question))
    assert searched == []
    # 기준 날짜가 없는 실전이면 같은 도구를 그대로 써요. 끝에는 기준 확률 칸(F027)이 붙어요.
    live_question = load_fixture_question("binary")
    assert base_rate.split(asyncio.run(bot.run_research(live_question)))[0] == "news"
    assert len(searched) == 1


def test_bot_does_not_research_a_closed_question_without_cutoff():
    bot = _bot_with_researcher(fake_llms()["researcher"])
    question = load_fixture_question("binary")
    question.state = QuestionState.CLOSED
    with pytest.raises(LeakGuardError):
        asyncio.run(bot.run_research(question))


# ---- 채점 실행기가 기준 날짜를 넘김 ---------------------------------------------------------


class _CutoffRecorder:
    """봇 자리에 앉아, 받은 문제마다 기준 날짜를 적어 두는 가짜 봇."""

    def __init__(self):
        self.cutoffs: dict[int, datetime | None] = {}

    def __call__(self, questions):
        from types import SimpleNamespace

        reports = []
        for q in questions:
            self.cutoffs[q.id_of_post] = leak_guard.research_cutoff_for(q)
            prediction = {
                "binary": 0.5,
                "multiple_choice": {"Blue Party": 0.25, "Green Party": 0.25, "Orange Party": 0.25, "Other": 0.25},
            }.get(q.question_type, [i / 200 * 0.9 + 0.05 for i in range(201)])
            reports.append(SimpleNamespace(prediction=prediction, errors=[]))
        return reports


def test_backtest_gives_each_question_its_close_time_as_cutoff():
    recorder = _CutoffRecorder()
    bt.run_backtest(bt.fixture_records(), recorder, mode="test", question_set="x")
    # 가짜 문제 4개의 마감 시각 (tests/fixtures/questions/*.json의 scheduled_close_time)
    assert recorder.cutoffs == {
        900001: utc(2029, 12, 1),
        900002: utc(2029, 12, 31),
        900003: utc(2029, 7, 1),
        900004: utc(2029, 10, 1),
    }


def test_backtest_uses_the_resolve_time_when_it_is_earlier_than_the_close():
    # 일찍 해결된 문제: 해결 뒤 자료에는 정답이 있어서, 둘 중 이른 쪽까지만 봐요.
    records = bt.fixture_records()
    records[0]["resolve_time"] = "2029-06-01T00:00:00Z"
    recorder = _CutoffRecorder()
    bt.run_backtest(records, recorder, mode="test", question_set="x")
    assert recorder.cutoffs[900001] == utc(2029, 6, 1)
    assert recorder.cutoffs[900002] == utc(2029, 12, 31)


def test_backtest_without_resolve_time_uses_the_close_time():
    records = bt.fixture_records()
    records[0]["resolve_time"] = None
    recorder = _CutoffRecorder()
    bt.run_backtest(records, recorder, mode="test", question_set="x")
    assert recorder.cutoffs[900001] == utc(2029, 12, 1)


@pytest.mark.parametrize("field, bad", [("close_time", "2029-12-01T00:00:00"), ("close_time", "soon"),
                                        ("close_time", None), ("resolve_time", "later")])
def test_backtest_stops_before_the_bot_runs_when_the_cutoff_cannot_be_read(field, bad):
    records = bt.fixture_records()
    records[2][field] = bad
    recorder = _CutoffRecorder()
    with pytest.raises(ValueError):
        bt.run_backtest(records, recorder, mode="test", question_set="x")
    assert recorder.cutoffs == {}  # 한 문제도 봇에게 가지 않았어요
