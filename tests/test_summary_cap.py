"""조사 요약 길이 상한 (F028, bot/summary_cap.py).

F028 시험 조건: '긴 가짜 검색 결과에서도 요약이 상한 이하'. 조사 요약(댓글의 Research Summary, 요약으로 예측하는
설정이면 예측 AI가 읽는 글)은 요약 AI가 쓴 글이라 길이를 코드가 막지 않았어요. 요약 AI가 항목을 많이 쓰거나
(날짜 요약, F026), 자동 목록 주소가 길거나, 조사 도구가 AI라 템플릿 문단 요약을 쓰면 길이에 끝이 없었어요.

줄이는 방법 (bot/summary_cap.py):
1. 상한(bot/config.py RESEARCH_SUMMARY_MAX_CHARS) 안이면 한 글자도 안 바꿔요.
2. 넘으면 위에서부터 줄을 통째로 남기고, 빈 줄 하나 뒤에 '몇 항목을 뺐는지' 안내 한 줄을 붙여요.
   항목(목록 줄)은 통째로만 남겨요(날짜·주소가 잘리지 않게). 새것부터 쓴 목록이라 오래된 항목이 빠져요.
3. 다음 줄이 문단(목록 줄이 아님)이면 남은 자리만큼 낱말 사이에서 잘라 넣어요. 아무것도 못 남기면
   첫 줄은 항목이어도 잘라 넣어요.
4. 안내 줄조차 안 들어가는 아주 작은 상한이면 글 앞부분만 낱말 사이에서 잘라요.

기대 글은 손으로 셌어요(아래 주석). 인터넷은 쓰지 않아요(가짜 AI, 가짜 Keenable 응답).
"""
from __future__ import annotations

import asyncio
import io
import json
import logging
import random
import re
from pathlib import Path

import pytest

from bot import base_rate, config
from bot import dated_summary as ds
from bot import summary_cap as sc
from bot.dryrun import block_network
from bot.fake_llm import FakeLlm
from bot.fixtures import FIXTURE_KINDS, load_fixture_question
from test_dated_summary import _bot, _capture, real_keenable  # noqa: F401 - pytest 준비물(fixture)
from test_research_budget import RESEARCH_START, long_keenable  # noqa: F401 - pytest 준비물(fixture)

REAL = json.loads((Path(__file__).parent / "fixtures" / "f028" / "real_summaries.json").read_text(encoding="utf-8"))

# 34글자 항목 6개: '- '(2) + '[2026-12-10]'(12) + ' '(1) + 'A'(1) + ' '(1) + '(https://e.org/a)'(17)
LINES = [f"- [2026-12-{10 - i:02d}] {c} (https://e.org/{c.lower()})" for i, c in enumerate("ABCDEF")]


# ---- 설정 ---------------------------------------------------------------------------------------


def test_config_has_a_summary_length_limit():
    assert config.RESEARCH_SUMMARY_MAX_CHARS == 4_000


def test_real_summaries_are_under_the_limit_and_stay_exactly_the_same():
    # 12-13 시험 실행 두 번의 실제 날짜 요약 5개(2,342~3,148글자)는 상한 안이라 그대로예요(지킴).
    lengths = [len(s["summary"]) for s in REAL["summaries"]]
    assert lengths == [2342, 2724, 3148, 2727, 2773]
    for s in REAL["summaries"]:
        capped = sc.cap_summary(s["summary"])
        assert capped.text == s["summary"]
        assert capped.cut == "none"
        bullets = sum(1 for line in s["summary"].splitlines() if line.startswith("- ["))
        assert capped.items_total == capped.items_kept == bullets and bullets in (11, 12)


# ---- 손 계산 ------------------------------------------------------------------------------------


def test_lines_are_34_characters_by_hand():
    assert [len(line) for line in LINES] == [34] * 6


def test_under_the_limit_nothing_changes():
    text = "\n".join(LINES)  # 6 × 34 + 5 = 209
    for limit in (209, 300):
        capped = sc.cap_summary(text, limit)
        assert capped.text == text and capped.cut == "none"
        assert (capped.items_total, capped.items_kept) == (6, 6)


def test_bullets_are_kept_whole_from_the_top_by_hand():
    text = "\n".join(LINES)  # 209글자, 상한 150
    # 안내 줄 '*(4 more items left out to keep this summary within 150 characters.)*' = 69글자
    # 항목 2개: 34 + 1 + 34 = 69 → 69 + 2(빈 줄) + 69 = 140 ≤ 150
    # 항목 3개: 104 + 2 + 69('3 more items') = 175 > 150
    capped = sc.cap_summary(text, 150)
    assert capped.text == (
        "- [2026-12-10] A (https://e.org/a)\n"
        "- [2026-12-09] B (https://e.org/b)\n"
        "\n"
        "*(4 more items left out to keep this summary within 150 characters.)*"
    )
    assert len(capped.text) == 140
    assert (capped.original_chars, capped.items_total, capped.items_kept, capped.cut) == (209, 6, 2, "lines")


def test_one_item_left_out_says_item_by_hand():
    text = "\n".join(LINES[:3])  # 104글자, 상한 103
    # 항목 2개: 69 + 2 + 68('*(1 more item left out … within 103 characters.)*') = 139 > 103
    # 항목 1개: 34 + 2 + 69('2 more items') = 105 > 103 → 아무 줄도 통째로 못 남겨요.
    # 첫 줄은 항목이지만 아무것도 못 남겨서 잘라 넣어요: 자리 = 103 - 2 - 69 = 32 < 40(최소 조각) → 못 넣어요.
    # 안내 줄도 못 붙이니 글 앞부분만: trim(글, 103). 앞 102글자 안 마지막 빈칸은 86번째('C' 뒤)
    # → 앞 86글자('… - [2026-12-08] C') + '…' = 87글자
    capped = sc.cap_summary(text, 103)
    assert capped.cut == "trim"
    assert capped.text == "- [2026-12-10] A (https://e.org/a)\n- [2026-12-09] B (https://e.org/b)\n- [2026-12-08] C…"
    assert len(capped.text) == 87
    assert len(capped.text) <= 103
    text2 = "\n".join(LINES[:2] + ["- [2026-12-08] C (https://e.org/c) " + "z" * 60])
    # 3번째 항목이 길어 2개만: 69 + 2 + 68 = 139 ≤ 140
    capped2 = sc.cap_summary(text2, 140)
    assert capped2.text.endswith("\n\n*(1 more item left out to keep this summary within 140 characters.)*")
    assert capped2.items_kept == 2


def test_header_line_stays_and_bullets_are_dropped_from_the_end_by_hand():
    # 자동 목록(F026)처럼 첫 줄이 안내 글(목록 아님)이고 그 뒤가 항목이에요.
    header = "*Automatic list.*"  # 17글자
    text = "\n".join([header] + LINES[:5])  # 17 + 1 + 5 × 34 + 4 = 192
    # 머리 + 항목 1개: 17 + 1 + 34 = 52 → 52 + 2 + 69('4 more items') = 123 ≤ 150
    # 머리 + 항목 2개: 87 + 2 + 69('3 more items') = 158 > 150
    capped = sc.cap_summary(text, 150)
    assert capped.text == (
        "*Automatic list.*\n"
        "- [2026-12-10] A (https://e.org/a)\n"
        "\n"
        "*(4 more items left out to keep this summary within 150 characters.)*"
    )
    assert (len(capped.text), capped.items_total, capped.items_kept) == (123, 5, 1)


def test_paragraph_and_source_list_by_hand():
    # 템플릿 요약처럼 문단 뒤에 출처 목록이 있어요.
    para = "The research says A and B."  # 26글자
    sources = [f"- https://e.org/source-{k}" for k in range(1, 9)]  # 24글자씩
    text = "\n".join([para, "", "Sources:"] + sources)  # 26 + 1 + 0 + 1 + 8 + 8 × 24 + 8 = 236
    assert len(text) == 236
    # 출처 j개: 36 + 25j + 2 + 69 ≤ 150 → j = 1 (132), j = 2는 157
    capped = sc.cap_summary(text, 150)
    assert capped.text == (
        "The research says A and B.\n\nSources:\n- https://e.org/source-1\n"
        "\n*(7 more items left out to keep this summary within 150 characters.)*"
    )
    assert (len(capped.text), capped.items_total, capped.items_kept, capped.cut) == (132, 8, 1, "lines")


def test_one_long_paragraph_is_cut_between_words_by_hand():
    text = " ".join(f"w{i:02d}" for i in range(60))  # 60 × 3 + 59 = 239글자, 한 줄
    # 안내 줄 '*(The rest was cut to keep this summary within 120 characters.)*' = 64글자
    # 자리 = 120 - 2 - 64 = 54 → trim(글, 54): 앞 53글자 안 마지막 빈칸은 51번째(w12 뒤) → 'w00 … w12' 51 + '…' = 52
    capped = sc.cap_summary(text, 120)
    assert capped.text == (
        "w00 w01 w02 w03 w04 w05 w06 w07 w08 w09 w10 w11 w12…\n\n"
        "*(The rest was cut to keep this summary within 120 characters.)*"
    )
    assert (len(capped.text), capped.items_total, capped.items_kept, capped.cut) == (118, 0, 0, "piece")


def test_next_paragraph_fills_the_room_left_by_hand():
    p1 = " ".join(f"a{i:02d}" for i in range(15))  # 59글자
    p2 = " ".join(f"b{i:02d}" for i in range(75))  # 299글자
    text = f"{p1}\n\n{p2}"  # 360
    # p1과 빈 줄을 남기고, p2 자리 = 200 - (59 + 1 + 1) - 2 - 64 = 73 → trim(p2, 73):
    # 앞 72글자 안 마지막 빈칸은 71번째(b17 뒤) → 'b00 … b17' 71 + '…' = 72
    capped = sc.cap_summary(text, 200)
    assert capped.text == (
        f"{p1}\n\n" + " ".join(f"b{i:02d}" for i in range(18)) + "…\n\n"
        "*(The rest was cut to keep this summary within 200 characters.)*"
    )
    assert (len(capped.text), capped.cut) == (199, "piece")


def test_one_giant_bullet_is_cut_but_keeps_its_date_by_hand():
    bullet = "- [2026-12-10] " + " ".join(["fact"] * 100) + " (https://e.org/a)"
    # 자리 = 200 - 2 - 64 = 134 → trim(항목, 134): 앞 133글자 안 마지막 빈칸은 129번째 → 'fact' 23개 129 + '…' = 130
    capped = sc.cap_summary(bullet, 200)
    assert capped.text == (
        "- [2026-12-10] " + " ".join(["fact"] * 23) + "…\n\n"
        "*(The rest was cut to keep this summary within 200 characters.)*"
    )
    assert (len(capped.text), capped.items_total, capped.items_kept, capped.cut) == (196, 1, 1, "piece")
    assert ds.undated_items(capped.text) == []


def test_note_line_is_not_a_bullet():
    # 안내 줄은 목록 줄이 아니라서 '요약 항목마다 날짜'(F026)를 깨지 않아요.
    capped = sc.cap_summary("\n".join(LINES), 150)
    assert ds.summary_items(capped.text) == [line[2:] for line in LINES[:2]]
    assert ds.undated_items(capped.text) == []


def test_no_limit_means_no_change():
    text = "x " * 50_000
    for limit in (0, -1):
        capped = sc.cap_summary(text, limit)
        assert capped.text == text and capped.cut == "off"


def test_windows_line_breaks_count_after_joining():
    text = "\r\n".join(LINES)  # 6 × 34 + 5 × 2 = 214
    capped = sc.cap_summary(text, 150)
    assert capped.text.startswith(LINES[0] + "\n" + LINES[1] + "\n\n*(4 more items")
    assert len(capped.text) <= 150
    # '\r\n'을 '\n'으로만 바꿔도 들어가면(3 × 34 + 2 × 2 = 106 → 104 ≤ 105) 항목을 빼지 않아요.
    small = sc.cap_summary("\r\n".join(LINES[:3]), 105)
    assert small.text == "\n".join(LINES[:3])
    assert (small.cut, small.items_total, small.items_kept) == ("lines", 3, 3)


# ---- 어떤 글이든 상한 이하 ------------------------------------------------------------------------


def _random_summary(rng: random.Random) -> str:
    lines = []
    for _ in range(rng.randint(0, 40)):
        kind = rng.random()
        words = " ".join(rng.choice(["fact", "날짜", "word", "x" * rng.randint(1, 30), "é"]) for _ in range(rng.randint(1, 80)))
        if kind < 0.6:
            lines.append(f"- [2026-12-{rng.randint(1, 12):02d}] {words} (https://e.org/{rng.randint(1, 99)})")
        elif kind < 0.8:
            lines.append(words)
        elif kind < 0.9:
            lines.append("")
        else:
            lines.append("x" * rng.randint(1, 800))  # 빈칸 없는 긴 줄
    return "\n".join(lines)


@pytest.mark.parametrize("seed", range(40))
def test_any_summary_fits_any_limit(seed):
    rng = random.Random(seed)
    text = _random_summary(rng)
    original = ds.summary_items(text)
    for limit in (1, 30, 80, 150, 400, 1_000, 4_000):
        capped = sc.cap_summary(text, limit)
        assert len(capped.text) <= limit
        if len(text) <= limit:
            assert capped.text == text
            continue
        kept = ds.summary_items(capped.text)
        assert capped.items_kept == len(kept) and capped.items_total == len(original)
        # 통째로 남긴 항목은 원래 항목의 앞쪽 그대로(차례 같음). 잘린 조각만 '…'로 끝나요.
        whole = [k for k in kept if not k.endswith(sc.ELLIPSIS)]
        assert whole == original[: len(whole)]


# ---- 로그 한 줄 ---------------------------------------------------------------------------------


def test_log_lines_by_hand():
    same = sc.cap_summary("a" * 3148)
    assert same.log_line("L") == "📝 조사 요약 길이: L · 3,148글자 그대로 (상한 4,000)"
    lines = sc.cap_summary("\n".join(LINES), 150)
    assert lines.log_line("L") == "📝 조사 요약 길이: L · 원래 209글자 → 140글자 (상한 150) · 항목 6개 중 2개 남김"
    piece = sc.cap_summary(" ".join(f"w{i:02d}" for i in range(60)), 120)
    assert piece.log_line("L") == "📝 조사 요약 길이: L · 원래 239글자 → 118글자 (상한 120) · 마지막 줄을 낱말 사이에서 자름"
    trimmed = sc.cap_summary("\n".join(LINES[:3]), 103)
    assert trimmed.log_line(None) == (
        f"📝 조사 요약 길이: - · 원래 104글자 → {len(trimmed.text)}글자 (상한 103) · 항목 3개 중 3개 남김 · 안내 줄이 안 들어가 글 앞부분만 남김"
    )
    off = sc.cap_summary("b" * 9999, 0)
    assert off.log_line("L") == "📝 조사 요약 길이: L · 9,999글자 (상한 꺼짐)"


# ---- 봇 끝까지 (시험 조건: 긴 가짜 검색 결과에서도 요약이 상한 이하) ---------------------------------

LONG_SENTENCE = "The result reports a long chain of developments, figures and quotes about this topic " * 3


def long_answer(prompt: str) -> str:
    """날짜 요약 부탁이면 결과마다 긴 항목 하나(날짜·주소 규칙은 지킴, 항목 수 부탁 12개는 안 지킴).
    템플릿 문단 요약 부탁이면 20,000글자 문단 한 줄."""
    if ds.SUMMARY_MARK not in prompt:
        return " ".join(f"para{i}" for i in range(3_000))[:20_000]
    research = prompt.split("The search results are:\n", 1)[1]
    results = [r for r in ds.dated_results(research) or [] if r.dates.tag]
    return "\n".join(f"- [{r.dates.tag}] {LONG_SENTENCE}{r.query_number}-{r.rank}. ({r.url})" for r in results)


class LongDatedSummarizer(FakeLlm):
    """길게 쓰는 요약 AI (long_answer)."""

    def __init__(self) -> None:
        super().__init__("summarizer")

    async def _mockable_direct_call_to_model(self, prompt):  # type: ignore[override]
        response = await super()._mockable_direct_call_to_model(prompt)
        return response.model_copy(update={"data": long_answer(str(prompt))})


def _logged(caplog) -> list[str]:
    return [r.getMessage() for r in caplog.records if r.getMessage().startswith(sc.LOG_MARK)]


def test_dry_run_with_long_search_results_keeps_every_summary_under_the_limit(long_keenable, caplog):
    summarizer = LongDatedSummarizer()
    bot, llms = _bot(summarizer)
    captured = _capture(bot)
    questions = [load_fixture_question(kind) for kind in FIXTURE_KINDS]
    with caplog.at_level(logging.INFO), block_network() as attempts:
        reports = asyncio.run(bot.forecast_questions(questions, return_exceptions=True))
    assert attempts == []
    assert not [r for r in reports if isinstance(r, BaseException)]
    lines = _logged(caplog)
    assert len(lines) == len(questions)
    for report in reports:
        summary = captured[report.question.page_url]["summary"]
        research = captured[report.question.page_url]["research"]
        assert len(summary) <= config.RESEARCH_SUMMARY_MAX_CHARS
        # 요약 AI 답은 상한보다 훨씬 길었어요(결과마다 항목 하나, 약 280글자).
        answer = [p for p in summarizer.prompts if ds.SUMMARY_MARK in p and report.question.question_text in p]
        assert len(answer) == 1  # 날짜 규칙은 지켜서 다시 묻지 않아요
        full = ds.summary_items(long_answer(answer[0]))
        assert len(full) >= 20 and len(long_answer(answer[0])) > 2 * config.RESEARCH_SUMMARY_MAX_CHARS
        # 남은 항목은 요약 AI 항목의 앞쪽 그대로이고, 모두 날짜가 있고, 조사 글 속 결과 주소예요.
        kept = ds.summary_items(summary)
        assert 5 <= len(kept) < len(full) and kept == full[: len(kept)]
        assert ds.undated_items(summary) == []
        assert all(re.search(r"\((https://example\.org/\d+/\d+)\)$", k).group(1) in research for k in kept)
        assert summary.endswith(f"left out to keep this summary within {config.RESEARCH_SUMMARY_MAX_CHARS:,} characters.)*")
        # 공개 댓글의 Research Summary 칸에도 줄인 요약 그대로
        assert summary in report.explanation
        assert any(
            line.startswith(f"{sc.LOG_MARK} {report.question.page_url} · 원래 ")
            and f"(상한 {config.RESEARCH_SUMMARY_MAX_CHARS:,}) · 항목 {len(full)}개 중 {len(kept)}개 남김" in line
            for line in lines
        )


def test_dry_run_with_short_results_keeps_the_summary_exactly(real_keenable, caplog):
    bot, llms = _bot()
    captured = _capture(bot)
    with caplog.at_level(logging.INFO), block_network():
        [report] = asyncio.run(bot.forecast_questions([load_fixture_question("binary")], return_exceptions=True))
    assert not isinstance(report, BaseException)
    summary = captured[report.question.page_url]["summary"]
    # 가짜 요약 AI 답 그대로(한 글자도 안 바뀜)
    from bot.fake_llm import fake_answer

    assert summary == fake_answer(llms["summarizer"].prompts[0])
    assert _logged(caplog) == [f"{sc.LOG_MARK} {report.question.page_url} · {len(summary):,}글자 그대로 (상한 4,000)"]


def test_dry_run_template_paragraph_summary_is_cut(caplog):
    # 조사 도구가 AI(검색 모양이 아닌 글)면 템플릿 문단 요약이에요. 20,000글자 문단도 상한 이하로.
    bot, _ = _bot(LongDatedSummarizer(), researcher=None)
    captured = _capture(bot)
    with caplog.at_level(logging.INFO), block_network():
        [report] = asyncio.run(bot.forecast_questions([load_fixture_question("binary")], return_exceptions=True))
    assert not isinstance(report, BaseException)
    summary = captured[report.question.page_url]["summary"]
    assert len(summary) <= config.RESEARCH_SUMMARY_MAX_CHARS
    assert summary.startswith("para0 para1 para2 ")
    assert summary.endswith("…\n\n*(The rest was cut to keep this summary within 4,000 characters.)*")
    assert summary in report.explanation


@pytest.fixture
def long_url_keenable(monkeypatch):
    """주소가 1,500글자인 결과 10개씩(날짜 있음). 자동 목록(F026)이 길어져요."""
    import integrations.keenable_searcher as module

    seen: list[str] = []

    def fake_urlopen(request, timeout=None):
        seen.append(json.loads(request.data.decode("utf-8"))["query"])
        n = len(seen)
        results = [
            {"title": f"Result {n}-{r}", "url": f"https://example.org/{n}/{r}/" + "p" * 1_500,
             "description": f"Lead {n}-{r}.", "published_at": f"2026-11-{r:02d}T00:00:00Z"}
            for r in range(1, 11)
        ]
        return io.BytesIO(json.dumps({"results": results}).encode("utf-8"))

    monkeypatch.setattr(module, "urlopen", fake_urlopen)
    return seen


class ParagraphOnly(FakeLlm):
    """날짜 규칙을 안 지키는 요약 AI(늘 문단) → 자동 목록을 써요."""

    def __init__(self) -> None:
        super().__init__("summarizer")

    async def _mockable_direct_call_to_model(self, prompt):  # type: ignore[override]
        response = await super()._mockable_direct_call_to_model(prompt)
        return response.model_copy(update={"data": "The research says many things happened recently."})


def test_dry_run_automatic_list_with_long_addresses_is_cut(long_url_keenable, caplog):
    bot, _ = _bot(ParagraphOnly())
    captured = _capture(bot)
    with caplog.at_level(logging.INFO), block_network():
        [report] = asyncio.run(bot.forecast_questions([load_fixture_question("binary")], return_exceptions=True))
    assert not isinstance(report, BaseException)
    summary = captured[report.question.page_url]["summary"]
    research = captured[report.question.page_url]["research"]
    assert len(summary) <= config.RESEARCH_SUMMARY_MAX_CHARS
    # 줄이기 전 자동 목록은 상한보다 길어요(항목 하나 약 1,550글자).
    full = ds.fallback_summary(ds.dated_results(research))
    full_items = ds.summary_items(full)
    assert len(full) > config.RESEARCH_SUMMARY_MAX_CHARS and len(full_items) >= 3
    assert summary.startswith(ds.FALLBACK_NOTE + "\n- [2026-11-")
    kept = ds.summary_items(summary)
    # 머리 줄 + 항목 2개 + 안내 줄이면 약 3,300글자, 3개면 약 4,800글자라 2개만 들어가요.
    assert kept == full_items[:2] and ds.undated_items(summary) == []
    dropped = len(full_items) - 2
    assert summary.endswith(f"*({dropped} more items left out to keep this summary within 4,000 characters.)*")


def test_summary_used_for_forecasting_is_cut_before_the_base_rate_section(long_keenable):
    # 요약으로 예측하는 설정(지금은 꺼짐)이면 예측 5번이 줄인 요약 + 기준 확률 칸(F027)을 읽어요.
    bot, llms = _bot(LongDatedSummarizer())
    bot.use_research_summary_to_forecast = True
    with block_network():
        [report] = asyncio.run(bot.forecast_questions([load_fixture_question("binary")], return_exceptions=True))
    assert not isinstance(report, BaseException)
    prompts = [p for p in llms["default"].prompts if RESEARCH_START in p]
    assert len(prompts) == config.PREDICTIONS_PER_RESEARCH_REPORT
    for prompt in prompts:
        start = prompt.index(RESEARCH_START) + len(RESEARCH_START)
        research = prompt[start: prompt.index("\n\nToday is ", start)]
        summary, section = base_rate.split(research)
        assert section is not None and "Base rate: 20%" in section
        assert len(summary) <= config.RESEARCH_SUMMARY_MAX_CHARS
        assert "left out to keep this summary within 4,000 characters.)*" in summary
