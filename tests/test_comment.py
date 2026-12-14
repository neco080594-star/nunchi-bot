"""공개 해설 댓글 (F095).

템플릿(forecast_bot.py _create_comment)은 조사 글(검색 원문)을 댓글에 통째로 넣고 글 전체를 들여쓰기
정리(clean_indents)해요. 그래서
1. 검색 결과 설명 속 '   # 제목' 줄이 줄 앞 빈칸이 지워지며 맨 위 제목('# ')이 되어 댓글 차례
   (SUMMARY·RESEARCH·FORECASTS)가 어긋났어요. 12-11·12-12 시험 실행에서 모든 문제가
   'Failed to get first rationale'.
2. 댓글이 150,000글자를 넘으면 앞 2,000글자만 남아 봇 추론이 통째로 빠져요.
3. 남의 기사 본문을 대량으로 공개 댓글에 옮기고, 폰으로 읽기 어려워요.

새 댓글(bot/comment.py)은 조사 칸에 검색어와 결과의 제목·주소만 적고, 끼워 넣는 글의 제목 줄은
그 칸 아래 단계로 내리고, 들여쓰기 정리를 하지 않아요. 전체 길이 상한은 bot/config.py COMMENT_MAX_CHARS.

시험 조건(features.json F095): 줄 앞 공백 + '# '로 시작하는 줄이 섞인 가짜 검색 원문 300,000글자로 만든
보고서의 해설이 댓글 상한(150,000보다 작게) 이하, report.first_rationale이 오류 없이 나옴, 예측 5번의
추론 글이 모두 빠짐없이 들어 있음, 검색 원문의 200글자 넘는 문단이 해설에 그대로 들어 있지 않음.

기대 값은 손으로 셌어요. 인터넷은 쓰지 않아요.
"""
from __future__ import annotations

import asyncio
import io
import json
import logging
import re
from datetime import datetime, timezone

import pytest
from forecasting_tools import BinaryReport, ReasonedPrediction
from forecasting_tools.data_models.forecast_report import ResearchWithPredictions
from forecasting_tools.data_models.markdown_tree import MarkdownTree
from forecasting_tools.forecast_bots.forecast_bot import ForecastBot

import main as bot_main
from bot import comment as cm
from bot import config
from bot import run_report
from bot.dryrun import block_network
from bot.fake_llm import FakeLlm, fake_llms
from bot.fixtures import FIXTURE_KINDS, load_fixture_question
from bot.llm_setup import choose_llms

CLAUDE_ENV = {"ANTHROPIC_API_KEY": "sk-test-not-real"}
TEMPLATE_MAX = 150_000  # 템플릿 forecast_bot.py _create_comment의 max_comment_size


# ---- 설정 ----------------------------------------------------------------------------------


def test_config_has_comment_limits():
    assert 0 < config.COMMENT_MAX_CHARS < TEMPLATE_MAX
    assert 0 < config.COMMENT_RESEARCH_TEXT_MAX_CHARS < config.COMMENT_MAX_CHARS
    assert 0 < config.COMMENT_SOURCE_TITLE_MAX_CHARS <= 200


# ---- 제목 줄 내리기 (nest) ---------------------------------------------------------------------


def test_nest_moves_headings_under_the_given_level_by_hand():
    text = "intro\n# A\nbody\n## B\n   # Indented\n#hashtag and C# stay\n    # four spaces is not a heading"
    assert cm.nest(text, 3) == (
        "intro\n### A\nbody\n#### B\n### Indented\n#hashtag and C# stay\n    # four spaces is not a heading"
    )


def test_nest_keeps_relative_levels_and_caps_at_six_by_hand():
    # 가장 높은 단계(##)가 4가 되고, 나머지는 같은 만큼 내려가요. 6보다 깊으면 6.
    assert cm.nest("## a\n### b\n##### c\n######## d", 4) == "#### a\n##### b\n###### c\n###### d"


def test_nest_leaves_text_without_headings_alone():
    text = "Probability distribution:\n- 10.00% chance of value below 3\n\n(a) Time left"
    assert cm.nest(text, 3) == text


def test_nest_hides_heading_marks_inside_code_and_closes_open_code_by_hand():
    text = "a\n```\n# comment\n```\n# real\n~~~~python\n## inside\nx = 1"
    assert cm.nest(text, 3) == "a\n```\n # comment\n```\n### real\n~~~~python\n ## inside\nx = 1\n~~~~"


def test_nested_text_never_makes_a_section_above_the_level():
    text = "# one\n   # two\n## three\n```\n# four\n```\n#\tfive"
    for level in (3, 4):
        nested = cm.nest(text, level)
        for line in nested.split("\n"):
            m = re.match(r"^(#{1,8}) ", line)
            if m:
                assert len(m.group(1)) >= level


# ---- 조사 칸 ------------------------------------------------------------------------------------

SMALL_RESEARCH = (
    "Search query 1 of 2: alpha\n"
    "1. Title A\n   https://a.example/1\n   snippet a\n\n"
    "2. Title B\n   https://a.example/2\n   snippet b\n\n"
    "Search query 2 of 2: beta\n"
    "No Keenable search results found."
)


def test_parse_search_research_by_hand():
    groups = cm.parse_search_research(SMALL_RESEARCH)
    assert groups == [
        ("alpha", [("Title A", "https://a.example/1"), ("Title B", "https://a.example/2")]),
        ("beta", []),
    ]


def test_numbered_lines_inside_descriptions_are_not_sources():
    """설명 속 번호 목록 + 들여쓴 주소 줄은 결과가 아니에요(순위가 차례에 안 맞거나, 빈 줄 뒤가 아님)."""
    research = (
        "Search query 1 of 1: q\n"
        "1. Real one\n   https://real.example/1\n   Lead text.\n\n1. Inner list one\n   https://inner.example/1\n"
        "Top list:\n2. Inner list two\n   https://inner.example/2\n\n"
        "2. Real two\n   https://real.example/2\n   snippet"
    )
    assert cm.parse_search_research(research) == [
        ("q", [("Real one", "https://real.example/1"), ("Real two", "https://real.example/2")])
    ]


def test_result_with_empty_address_is_still_listed():
    research = "Search query 1 of 1: q\n1. No address\n   \n   snippet\n\n2. Second\n   https://x.example/2"
    assert cm.parse_search_research(research) == [("q", [("No address", ""), ("Second", "https://x.example/2")])]


def test_unusual_line_breaks_do_not_make_new_sections():
    """템플릿은 splitlines로 줄을 나눠서 \\r, \\u2028, \\x0c도 줄바꿈이에요. 그 뒤 '# '도 제목으로 내려야 해요."""
    reasoning = "intro\r# Sneaky one\u2028## Sneaky two\x0c# Sneaky three\r\nend"
    piece = cm.ReportPiece(SMALL_RESEARCH, "s\u2028# summary heading", [cm.ForecastPiece("1%", reasoning)] * 2)
    comment = cm.build_comment("Q?", "1%", [], [piece])
    assert comment.sections_ok and not comment.escaped
    first = _binary_report(comment.text).first_rationale
    assert "### Sneaky one" in first and "#### Sneaky two" in first and "### Sneaky three" in first


def test_text_that_is_not_search_results_is_not_parsed_as_search():
    assert cm.parse_search_research("The AI wrote this research.\n1. a point") is None
    assert cm.parse_search_research("") is None


def _small_comment(**kwargs) -> cm.Comment:
    report = cm.ReportPiece(
        research=SMALL_RESEARCH,
        summary="Summary text.\n# Heading in summary",
        forecasts=[cm.ForecastPiece("35.0%", "Reason one\n# Big"), cm.ForecastPiece("40.0%", "Reason two")],
    )
    metadata = [("Total Cost", "$0.1 (estimated)"), ("Time Spent", "0.5 minutes"), ("LLMs", "`{}`"), ("Bot Name", "Bot")]
    return cm.build_comment("Will X happen?", "35.0%", metadata, [report], **kwargs)


def test_whole_comment_by_hand():
    # 조사 글 길이: 27 + 11 + 23 + 14 + 11 + 23 + 14 + 26 + 33 = 182글자
    expected = (
        "# SUMMARY\n"
        "*Question*: Will X happen?\n"
        "*Final Prediction*: 35.0%\n"
        "*Total Cost*: $0.1 (estimated)\n"
        "*Time Spent*: 0.5 minutes\n"
        "*LLMs*: `{}`\n"
        "*Bot Name*: Bot\n"
        "\n"
        "## Report 1 Summary\n"
        "### Forecasts\n"
        "*Forecaster 1*: 35.0%\n"
        "*Forecaster 2*: 40.0%\n"
        "\n"
        "### Research Summary\n"
        "Summary text.\n"
        "#### Heading in summary\n"
        "\n"
        "# RESEARCH\n"
        "## Report 1 Research\n"
        "The forecasters read these web search results (182 characters with short descriptions). "
        "Only titles and links are listed here.\n"
        "\n"
        "### Search query 1 of 2: alpha\n"
        "1. Title A — https://a.example/1\n"
        "2. Title B — https://a.example/2\n"
        "\n"
        "### Search query 2 of 2: beta\n"
        "No results.\n"
        "\n"
        "# FORECASTS\n"
        "## R1: Forecaster 1 Reasoning\n"
        "Reason one\n"
        "### Big\n"
        "\n"
        "## R1: Forecaster 2 Reasoning\n"
        "Reason two"
    )
    comment = _small_comment()
    assert comment.text == expected
    assert comment.sections_ok and not comment.escaped and comment.cuts == []
    assert (comment.rationales, comment.queries, comment.sources_shown, comment.sources_total) == (2, 2, 2, 2)


def test_comment_reads_like_the_template_report():
    comment = _small_comment()
    report = _binary_report(comment.text)
    assert report.summary.startswith("# SUMMARY\n*Question*: Will X happen?")
    assert report.research.startswith("# RESEARCH\n## Report 1 Research")
    assert report.first_rationale == "## R1: Forecaster 1 Reasoning\nReason one\n### Big\n"


def test_metadata_lines_match_the_template_by_hand():
    assert cm.template_metadata(0.299612, 0.4437, {"default": "m"}, "Bot") == [
        ("Total Cost", "$0.2996 (estimated)"),
        ("Time Spent", "0.44 minutes"),
        ("LLMs", "`{'default': 'm'}`"),
        ("Bot Name", "Bot"),
    ]
    off = "extra_metadata_in_explanation is disabled"
    assert cm.template_metadata(1, 2, {}, "Bot", enabled=False) == [
        ("Total Cost", off), ("Time Spent", off), ("LLMs", f"`{off}`"), ("Bot Name", off)
    ]


def test_comment_head_is_the_same_as_the_template_head():
    """머리(질문·최종 예측·비용·시간·모델·봇 이름)와 예측 값 줄은 템플릿 댓글과 같아요."""
    bot = bot_main.build_bot("test_questions", fake_llms())
    collection = ResearchWithPredictions(
        research_report=SMALL_RESEARCH,
        summary_report="Summary.",
        predictions=[ReasonedPrediction(prediction_value=p, reasoning="r") for p in (0.3, 0.4)],
    )
    question = load_fixture_question("binary")
    old = ForecastBot._create_comment(bot, question, [collection], 0.35, 0.123456, 0.987)
    new = bot._create_unified_explanation(question, [collection], 0.35, 0.123456, 0.987)
    old_head = old.split("\n## Report 1 Summary")[0].strip()  # 템플릿 글은 맨 앞에 빈 줄이 하나 있어요
    new_head = new.split("\n## Report 1 Summary")[0].strip()
    assert new_head == old_head
    # 예측 값 줄의 값은 템플릿과 같아요. F032부터 이름표 뒤에 그 예측을 만든 모델이 붙어요. 이 시험의 예측은 봇이 만든 게
    # 아니라(손으로 만든 객체) 기록이 없어서 'not recorded'예요.
    assert "*Forecaster 1*: 30.0%\n*Forecaster 2*: 40.0%\n" in old
    assert "*Forecaster 1* (model: not recorded): 30.0%\n*Forecaster 2* (model: not recorded): 40.0%\n" in new


def test_log_line_by_hand():
    comment = _small_comment()
    assert comment.log_line("https://q/1") == (
        f"💬 해설 댓글: https://q/1 · {len(comment.text):,}글자 (상한 {config.COMMENT_MAX_CHARS:,}) · 차례 맞음"
        " · 예측 추론 2개 · 조사 칸: 검색어 2개·출처 2/2개"
    )


def test_text_research_is_shown_short_and_nested():
    text = "# AI research\n" + ("word " * 5000)
    report = cm.ReportPiece(research=text, summary="s", forecasts=[cm.ForecastPiece("1%", "r")])
    comment = cm.build_comment("Q?", "1%", [], [report])
    body = comment.text.split("## Report 1 Research\n", 1)[1].split("\n# FORECASTS", 1)[0]
    shown = config.COMMENT_RESEARCH_TEXT_MAX_CHARS
    assert body.startswith(
        f"The forecasters read this research text ({len(text):,} characters). "
        f"Only the first {shown:,} characters are shown here.\n\n### AI research\nword word"
    )
    assert len(body) < shown + 200
    assert comment.sections_ok
    assert "조사 칸: AI 조사 글" in comment.log_line("L")


def test_empty_research_says_so():
    report = cm.ReportPiece(research="", summary="s", forecasts=[cm.ForecastPiece("1%", "r")])
    comment = cm.build_comment("Q?", "1%", [], [report])
    assert "## Report 1 Research\nNo research text was given to the forecasters.\n\n# FORECASTS" in comment.text
    assert comment.sections_ok


def test_long_titles_are_cut_and_put_on_one_line():
    title = "Very long\ntitle " + "x" * 400
    research = f"Search query 1 of 1: q\n1. {title}\n   https://t.example/1\n   snippet"
    groups = cm.parse_search_research(research)
    assert groups is not None and groups[0][1][0][1] == "https://t.example/1"
    report = cm.ReportPiece(research=research, summary="s", forecasts=[cm.ForecastPiece("1%", "r")])
    text = cm.build_comment("Q?", "1%", [], [report]).text
    line = next(l for l in text.split("\n") if l.startswith("1. "))
    assert "\n" not in line and "x" * 400 not in text
    assert len(line.split(" — ")[0]) <= 3 + config.COMMENT_SOURCE_TITLE_MAX_CHARS


# ---- 시험 조건: 300,000글자 검색 원문 ------------------------------------------------------------


def _raw_search_research(queries: int = 5, results: int = 10, snippet_chars: int = 6_000) -> str:
    """'   # 제목'으로 시작하는 설명(줄 앞 공백 + '# '), 설명 속 '# '·'## '·닫히지 않은 코드 줄이 섞인 검색 원문."""
    groups = []
    for q in range(1, queries + 1):
        items = []
        for r in range(1, results + 1):
            paragraph = (f"Paragraph of article {q}-{r} with many words that a news site wrote. " * 5).strip()
            body = (
                f"# Headline {q}-{r} from the article\n{paragraph}\n\n## Section of article {q}-{r}\n"
                f"   ### indented {q}-{r}\n```\n{paragraph}\n\n"
            )
            while len(body) < snippet_chars:
                body += f"{paragraph}\n\n"
            body = body[:snippet_chars]
            items.append(f"{r}. Article title {q}-{r}\n   https://news.example/{q}/{r}\n   {body}".rstrip())
        groups.append(f"Search query {q} of {queries}: topic {q}\n" + "\n\n".join(items))
    return "\n\n".join(groups)


def _rationale(k: int, chars: int = 1_500) -> str:
    text = (
        f"# Forecaster analysis {k}\n(a) Time left: about 600 days.\n   # Indented line {k}\n"
        f"## Base rate {k}\n```\n# code comment {k}\n```\nMarker: reasoning-{k}-end-of-intro\n"
    )
    while len(text) < chars:
        text += f"Point {k}: the status quo usually holds, so the forecast stays near the base rate.\n"
    return text + f"Final marker reasoning-{k}"


def _binary_report(explanation: str) -> BinaryReport:
    return BinaryReport(question=load_fixture_question("binary"), prediction=0.35, explanation=explanation)


def _long_paragraphs(research: str) -> list[str]:
    """검색 원문에서 200글자 넘는 문단(빈 줄 사이 덩어리)과 줄. 주소 줄은 빼요."""
    pieces = [p.strip() for p in research.split("\n\n")] + [l.strip() for l in research.split("\n")]
    return [p for p in set(pieces) if len(p) > 200 and not p.startswith("http")]


def test_raw_research_fixture_is_big_and_has_indented_headings():
    research = _raw_search_research()
    assert len(research) >= 300_000
    assert research.count("\n   # Headline ") == 50
    assert len(_long_paragraphs(research)) >= 50


def test_f095_condition_with_300k_raw_search_text():
    research = _raw_search_research()
    rationales = [_rationale(k) for k in range(1, 6)]
    report_piece = cm.ReportPiece(
        research=research,
        summary="The research says outlays keep growing.\n# Summary heading\nSources: https://news.example/1/1",
        forecasts=[cm.ForecastPiece(f"{30 + k}.0%", r) for k, r in enumerate(rationales, start=1)],
    )
    comment = cm.build_comment("Will X happen?", "33.0%", [("Bot Name", "Bot")], [report_piece])
    text = comment.text
    # ① 댓글 상한 이하
    assert len(text) <= config.COMMENT_MAX_CHARS
    # ② first_rationale이 오류 없이 나오고, 첫 번째 추론이에요
    report = _binary_report(text)
    first = report.first_rationale
    assert first.startswith("## R1: Forecaster 1 Reasoning\n### Forecaster analysis 1\n")
    assert "reasoning-1-end-of-intro" in first and "Final marker reasoning-1" in first
    assert "reasoning-2" not in first
    # ③ 예측 5번의 추론 글이 모두 빠짐없이(제목 단계만 내림)
    for k, rationale in enumerate(rationales, start=1):
        assert f"## R1: Forecaster {k} Reasoning\n{cm.nest(rationale, 3)}" in text
        assert text.count(f"Final marker reasoning-{k}") == 1
    # ④ 검색 원문의 200글자 넘는 문단은 그대로 들어 있지 않아요
    for paragraph in _long_paragraphs(research):
        assert paragraph not in text
    # 출처(제목·주소)는 모두 남아요
    for q in range(1, 6):
        for r in range(1, 11):
            assert f"{r}. Article title {q}-{r} — https://news.example/{q}/{r}" in text
    assert comment.sections_ok and not comment.escaped
    sections = MarkdownTree.turn_markdown_into_report_sections(text)
    assert [(s.level, s.title) for s in sections] == [(1, "SUMMARY"), (1, "RESEARCH"), (1, "FORECASTS")]
    assert [s.title for s in sections[2].sub_sections] == [f"R1: Forecaster {k} Reasoning" for k in range(1, 6)]


def _template_comment(research: str, rationales: list[str]) -> str:
    """같은 입력을 템플릿 _create_comment로 만들어요(고치기 전 동작)."""
    bot = bot_main.build_bot("test_questions", fake_llms())
    collection = ResearchWithPredictions(
        research_report=research,
        summary_report="The research says outlays keep growing.",
        predictions=[ReasonedPrediction(prediction_value=0.35, reasoning=r) for r in rationales],
    )
    return ForecastBot._create_comment(bot, load_fixture_question("binary"), [collection], 0.35, 0.1, 0.5)


def test_template_comment_breaks_on_the_same_input():
    """고치기 전 확인: 템플릿 댓글은 같은 입력에서 차례가 깨지거나 잘려요."""
    rationales = [_rationale(k) for k in range(1, 6)]
    # 300,000글자: 150,000을 넘어 앞 2,000글자만 남고 추론이 통째로 빠져요
    big = _template_comment(_raw_search_research(), rationales)
    assert len(big) < 2_200 and "reasoning-1" not in big
    with pytest.raises(ValueError):
        _binary_report(big).first_rationale
    # 15,000글자(F094 상한 안): 안 잘려도 '   # 제목' 줄이 맨 위 제목이 되어 차례가 깨져요
    small_research = _raw_search_research(queries=5, results=6, snippet_chars=400)
    assert len(small_research) <= config.RESEARCH_MAX_CHARS
    small = _template_comment(small_research, rationales)
    assert len(small) < TEMPLATE_MAX
    with pytest.raises(ValueError, match="forecast"):
        _binary_report(small).first_rationale
    # 새 댓글은 같은 입력에서 차례가 맞아요
    piece = cm.ReportPiece(small_research, "s", [cm.ForecastPiece("35.0%", r) for r in rationales])
    fixed = cm.build_comment("Q?", "35.0%", [], [piece])
    assert _binary_report(fixed.text).first_rationale.startswith("## R1: Forecaster 1 Reasoning\n")


# ---- 길이 상한을 넘을 때 줄이는 차례 -------------------------------------------------------------


def test_many_sources_are_cut_from_low_ranks_and_reasoning_stays_whole():
    research = _raw_search_research(queries=5, results=10, snippet_chars=300)
    rationales = [_rationale(k) for k in range(1, 6)]
    piece = cm.ReportPiece(research, "s", [cm.ForecastPiece("1%", r) for r in rationales])
    full = cm.build_comment("Q?", "1%", [], [piece])
    limit = len(full.text) - 1_000
    comment = cm.build_comment("Q?", "1%", [], [piece], max_chars=limit)
    assert len(comment.text) <= limit
    assert comment.cuts == ["출처 목록"]
    assert comment.sources_shown < comment.sources_total == 50
    for q in range(1, 6):  # 검색어마다 1위는 남아요
        assert f"1. Article title {q}-1 — https://news.example/{q}/1" in comment.text
    assert "10. Article title 1-10" not in comment.text
    for rationale in rationales:
        assert cm.nest(rationale, 3) in comment.text
    assert comment.sections_ok
    assert "줄임: 출처 목록" in comment.log_line("L")


def test_very_long_reasoning_is_cut_last_and_evenly():
    rationales = [_rationale(k, chars=20_000 + 3_000 * k) for k in range(1, 6)]
    piece = cm.ReportPiece(SMALL_RESEARCH, "summary " * 2_000, [cm.ForecastPiece("1%", r) for r in rationales])
    comment = cm.build_comment("Q?", "1%", [], [piece], max_chars=50_000)
    assert len(comment.text) <= 50_000
    assert comment.cuts == ["출처 목록", "조사 요약", "예측 추론"]
    report = _binary_report(comment.text)
    assert report.first_rationale.startswith("## R1: Forecaster 1 Reasoning\n### Forecaster analysis 1\n")
    sections = MarkdownTree.turn_markdown_into_report_sections(comment.text)
    lengths = [len(s.text_of_section_and_subsections) for s in sections[2].sub_sections]
    assert len(lengths) == 5 and max(lengths) - min(lengths) < 200  # 모두 같은 길이까지
    for k in range(1, 6):
        assert f"Marker: reasoning-{k}-end-of-intro" in comment.text
    assert comment.sections_ok


def test_reasoning_cut_inside_code_gets_its_code_closed():
    """코드 울타리 안에서 잘린 추론은 울타리를 닫아요. 안 닫으면 웹 화면에서 다음 추론까지 코드로 보여요."""
    rationale = "intro\n```text\n" + "a line of code\n" * 3_000 + "```\nend"
    piece = cm.ReportPiece(SMALL_RESEARCH, "s", [cm.ForecastPiece("1%", rationale)] * 5)
    comment = cm.build_comment("Q?", "1%", [], [piece], max_chars=20_000)
    assert len(comment.text) <= 20_000 and "예측 추론" in comment.cuts
    blocks = comment.text.split("\n## R1: Forecaster ")[1:]
    assert len(blocks) == 5
    for block in blocks:
        fences = [line for line in block.split("\n") if line.startswith("```")]
        assert fences[0] == "```text" and fences[-1] == "```" and len(fences) == 2
        assert "end" not in block.split("\n")  # 잘린 뒤라 끝 줄은 없어요


def test_falls_back_to_plain_hash_marks_if_sections_would_break(monkeypatch):
    """제목 내리기가 고장 나도(가짜로 그대로 돌려줌) 차례 검사가 잡고 '#'를 글자로 바꾼 판을 써요."""
    monkeypatch.setattr(cm, "nest", lambda text, level: text)
    rationales = [_rationale(k) for k in range(1, 6)]
    piece = cm.ReportPiece(SMALL_RESEARCH, "# Summary heading", [cm.ForecastPiece("1%", r) for r in rationales])
    comment = cm.build_comment("Q?", "1%", [], [piece])
    assert comment.escaped and comment.sections_ok
    assert "\\# Forecaster analysis 1" in comment.text
    assert _binary_report(comment.text).first_rationale.startswith("## R1: Forecaster 1 Reasoning\n")
    assert "차례 맞음(제목표시를글자로)" in comment.log_line("L")


# ---- 진짜 봇 끝까지 (가짜 AI, 가짜 Keenable) -----------------------------------------------------


@pytest.fixture
def heading_keenable(monkeypatch):
    """검색어마다 결과 10개 × 설명 6,000글자. 설명은 '# 제목'으로 시작하고 속에 '## '·코드 줄이 있어요."""
    import integrations.keenable_searcher as module

    seen: list[str] = []

    def fake_urlopen(request, timeout=None):
        query = json.loads(request.data.decode("utf-8"))["query"]
        seen.append(query)
        n = len(seen)
        results = []
        for r in range(1, 11):
            paragraph = (f"Article {n}-{r} paragraph with plenty of words from a news site. " * 5).strip()
            body = f"# Headline {n}-{r}\n{paragraph}\n\n## Part {n}-{r}\n```\n"
            while len(body) < 6_000:
                body += f"{paragraph}\n\n"
            results.append(
                {"title": f"Article {n}-{r}", "url": f"https://news.example/{n}/{r}", "description": body[:6_000],
                 "published_at": "2026-09-01T00:00:00Z"}
            )
        return io.BytesIO(json.dumps({"results": results}).encode("utf-8"))

    monkeypatch.setattr(module, "urlopen", fake_urlopen)
    return seen


class FiveQueryWriter(FakeLlm):
    """검색어를 늘 5개 주는 가짜 검색어 AI."""

    def __init__(self) -> None:
        super().__init__("query_writer")

    async def _mockable_direct_call_to_model(self, prompt):  # type: ignore[override]
        response = await super()._mockable_direct_call_to_model(prompt)
        return response.model_copy(update={"data": "\n".join(f"Query: five query {k}" for k in range(1, 6))})


class HeadingForecaster(FakeLlm):
    """가짜 예측 AI. 추론 글 앞에 제목 줄(맨 위·들여쓴·코드 속)과 부를 때마다 다른 표시를 붙여요."""

    def __init__(self) -> None:
        super().__init__("default")

    async def _mockable_direct_call_to_model(self, prompt):  # type: ignore[override]
        response = await super()._mockable_direct_call_to_model(prompt)
        head = (
            f"# My analysis\n   # Indented note\n## Evidence\n```\n# code\n```\nMarker: call-{self.calls}-marker\n"
        )
        return response.model_copy(update={"data": head + response.data})


def _run_bot(monkeypatch, research_max: int):
    monkeypatch.setattr(config, "RESEARCH_MAX_CHARS", research_max)
    llms = fake_llms()
    llms["researcher"] = choose_llms(CLAUDE_ENV)["researcher"]
    assert llms["researcher"] == "keenable"
    llms["query_writer"] = FiveQueryWriter()
    llms["default"] = HeadingForecaster()
    bot = bot_main.build_bot("test_questions", llms)
    bot.publish_reports_to_metaculus = False
    captured: dict[str, str] = {}
    original = bot.run_research

    async def capture(question):
        research = await original(question)
        captured[question.page_url] = research
        return research

    bot.run_research = capture  # type: ignore[method-assign]
    questions = [load_fixture_question(kind) for kind in FIXTURE_KINDS]
    with block_network() as attempts:
        reports = asyncio.run(bot.forecast_questions(questions, return_exceptions=True))
    assert attempts == []
    assert not [r for r in reports if isinstance(r, BaseException)]
    return reports, captured, llms


@pytest.mark.parametrize("research_max", [0, 15_000], ids=["research-cap-off-300k", "research-cap-on"])
def test_dry_run_comments_keep_their_sections(monkeypatch, heading_keenable, caplog, research_max):
    with caplog.at_level(logging.INFO):
        reports, captured, llms = _run_bot(monkeypatch, research_max)
        ForecastBot.log_report_summary(reports)  # 템플릿 요약 찍기(first_rationale 읽기)도 오류 없이
    assert len(reports) == len(FIXTURE_KINDS)
    markers = re.compile(r"Marker: call-\d+-marker")
    all_markers = set()
    for report in reports:
        research = captured[report.question.page_url]
        if research_max == 0:
            assert len(research) >= 300_000
            assert research.count("\n   # Headline ") == 50
        text = report.explanation
        assert len(text) <= config.COMMENT_MAX_CHARS
        assert report.first_rationale.startswith(
            # F032: 제목 끝에 그 예측을 만든 모델 이름이 붙어요(건식 실행은 가짜 모델 하나).
            "## R1: Forecaster 1 Reasoning (model: dryrun/fake-default)\n"
            "### My analysis\n### Indented note\n#### Evidence\n```\n # code\n```\n"
        )
        found = markers.findall(text)
        assert len(found) == config.PREDICTIONS_PER_RESEARCH_REPORT == len(set(found))
        all_markers.update(found)
        for paragraph in _long_paragraphs(research):
            assert paragraph not in text
        # 출처 줄 앞에 결과 날짜 표시가 붙어요(F026). 가짜 결과는 모두 2026-09-01 발행.
        assert "1. [2026-09-01] Article " in text and " — https://news.example/" in text
    # 예측 AI가 쓴 추론 글 모두(문제 4개 × 5번)가 댓글 어딘가에 하나씩
    assert len(all_markers) == len(FIXTURE_KINDS) * config.PREDICTIONS_PER_RESEARCH_REPORT
    lines = [r.getMessage() for r in caplog.records if r.getMessage().startswith("💬 해설 댓글:")]
    assert len(lines) == len(FIXTURE_KINDS)
    assert all(" · 차례 맞음 · 예측 추론 5개 · 조사 칸: 검색어 5개·출처 " in line for line in lines)
    assert "Failed to get first rationale" not in caplog.text
    assert "<<<<<<<<<<<<<<<<<<<< First Rationale >>>>>>>>>>>>>>>>>>>>>" in caplog.text


def test_dry_run_comment_with_short_research_has_every_source(monkeypatch):
    """짧은 검색 결과(지금 가짜 Keenable 모양)면 결과 하나하나가 출처 줄로 남아요."""
    import integrations.keenable_searcher as module

    def fake_urlopen(request, timeout=None):
        body = {"results": [{"title": f"Title {k}", "url": f"https://example.org/{k}", "description": f"snippet {k}"}
                            for k in (1, 2)]}
        return io.BytesIO(json.dumps(body).encode("utf-8"))

    monkeypatch.setattr(module, "urlopen", fake_urlopen)
    llms = fake_llms()
    llms["researcher"] = "keenable"
    bot = bot_main.build_bot("test_questions", llms)
    bot.publish_reports_to_metaculus = False
    with block_network():
        [report] = asyncio.run(bot.forecast_questions([load_fixture_question("binary")], return_exceptions=True))
    text = report.explanation
    # 이 가짜 결과에는 날짜 칸이 없어서 출처 줄 앞이 '[no date]'예요(F026).
    assert text.count("1. [no date] Title 1 — https://example.org/1\n2. [no date] Title 2 — https://example.org/2") == 4
    assert "snippet 1" not in text
    assert report.first_rationale.startswith("## R1: Forecaster 1 Reasoning (model: dryrun/fake-default)\n")  # F032


# ---- 시험 실행 기록 latest.md '해설 댓글' 칸 (bot/run_report.py) ---------------------------------

_PREFIX = "2026-12-12 04:06:15,907 - bot.comment - INFO - "


def test_latest_md_comment_section_by_hand():
    log = (
        f"{_PREFIX}💬 해설 댓글: https://q/1 · 21,345글자 (상한 50,000) · 차례 맞음 · 예측 추론 5개 · 조사 칸: 검색어 5개·출처 30/30개\n"
        "noise\n"
        f"{_PREFIX}💬 해설 댓글: https://q/2 · 9,876글자 (상한 50,000) · 차례 맞음(제목표시를글자로) · 예측 추론 5개 · 조사 칸: 없음\n"
        "2026-12-12 - WARNING - 💬 해설 댓글: https://q/3 · 51,000글자 (상한 50,000) · 차례 어긋남 · 예측 추론 4개 · 조사 칸: 없음\n"
        "Failed to get first rationale: The indexes for the sections are probably off.\n"
    )
    assert run_report.comment_section(log) == [
        "## 해설 댓글 (F095)",
        "",
        "- 한 줄 판정: 해설 댓글 3개 · 차례 맞음 2개 · 상한 넘음 1개 · 'Failed to get first rationale' 1번"
        " · 가장 긴 댓글 51,000글자 (상한 50,000)",
        "",
        "- https://q/1 · 21,345글자 (상한 50,000) · 차례 맞음 · 예측 추론 5개 · 조사 칸: 검색어 5개·출처 30/30개",
        "- https://q/2 · 9,876글자 (상한 50,000) · 차례 맞음(제목표시를글자로) · 예측 추론 5개 · 조사 칸: 없음",
        "- https://q/3 · 51,000글자 (상한 50,000) · 차례 어긋남 · 예측 추론 4개 · 조사 칸: 없음",
    ]


def test_latest_md_comment_section_without_comment_lines():
    old_log = "Failed to get first rationale: x\nFailed to get first rationale: y\n"
    assert run_report.comment_section(old_log)[2] == (
        "- 한 줄 판정: 해설 댓글 기록 없음 (봇이 댓글을 만들기 전에 멈췄거나 예측이 없었어요), "
        "'Failed to get first rationale' 2번"
    )


def test_latest_md_reads_the_bot_log_line_exactly():
    """봇이 찍는 줄(Comment.log_line)을 latest.md 칸이 그대로 읽어요(모양이 어긋나면 기록이 빠져요)."""
    comment = _small_comment()
    line = comment.log_line("https://www.metaculus.com/questions/46224")
    section = run_report.comment_section(_PREFIX + line + "\n")
    assert section[2].startswith("- 한 줄 판정: 해설 댓글 1개 · 차례 맞음 1개 · 상한 넘음 0개 · 'Failed to get first rationale' 0번")
    assert section[4] == "- " + line.split("해설 댓글: ", 1)[1]


def test_latest_md_has_the_comment_section_after_search():
    report = run_report.build_report("", {"SHA": "abc", "OUTCOME": "success"}, now=datetime.now(timezone.utc))
    assert report.index("## 검색 (F025)") < report.index("## 해설 댓글 (F095)") < report.index("## 문제별 요약")
