"""공개 해설 댓글 만들기 (F095).

봇은 예측마다 해설을 시험 구역(나중엔 대회)에 공개 댓글로 올려요. 템플릿(forecast_bot.py _create_comment)은
1. 조사 글(검색 원문)을 댓글에 통째로 넣고 글 전체를 들여쓰기 정리(clean_indents)해요. 검색 결과 설명 속
   '   # 제목' 줄이 줄 앞 빈칸이 지워지며 맨 위 제목('# ')이 되어 댓글 차례(SUMMARY·RESEARCH·FORECASTS)가
   어긋났어요. 12-11·12-12 시험 실행에서 모든 문제가 'Failed to get first rationale'.
2. 댓글이 150,000글자를 넘으면 앞 2,000글자만 남겨 봇 추론이 통째로 빠져요.
3. 남의 기사 본문을 대량으로 공개 댓글에 옮기고, 감독이 폰으로 읽기 어려워요.

이 파일이 만드는 댓글:
- 차례는 템플릿과 같아요: '# SUMMARY'(질문·최종 예측·예측 다섯 개·조사 요약) → '# RESEARCH' → '# FORECASTS'
  (예측 추론마다 '## R1: Forecaster k Reasoning'). 템플릿 보고서 함수(summary, first_rationale)가 그대로 읽어요.
- 예측마다 그 예측을 만든 모델 이름을 붙여요(F032, bot/model_answers.py): 예측 줄 '*Forecaster k* (model: 이름): 답',
  추론 제목 '## R1: Forecaster k Reasoning (model: 이름)'. 모델을 모르면(ForecastPiece.model이 None) 옛 모양 그대로예요.
- 조사 글 끝의 기준 확률 칸(F027, bot/base_rate.py)은 떼어 읽고, 조사 칸 맨 끝 '### Base rate (outside view)'
  아래에 예측 AI가 읽은 글 그대로 보여 줘요(줄이지 않아요. 칸 길이는 기준 확률 단계가 이미 상한으로 막아요).
- 조사 칸에는 검색어와 결과의 제목·주소만 적어요. 예측 AI가 실제로 읽은 결과 목록 그대로이고, 설명 글은
  옮기지 않아요. 조사 글에 결과마다 날짜 줄이 있으면(F026) 줄 앞에 '[2026-10-28]' 같은 날짜 표시도 붙여요. 검색 모양이 아닌 조사 글(AI가 쓴 조사)은 앞부분만(COMMENT_RESEARCH_TEXT_MAX_CHARS) 넣어요.
- 끼워 넣는 글(조사 요약, 예측 추론, 예측 값)의 제목 줄은 그 칸 아래 단계로 내려요(nest). 들여쓰기 정리는
  하지 않아요. 그래서 맨 위 제목은 늘 셋, FORECASTS 아래 두 번째 단계는 늘 예측 추론 수만큼이에요.
- 전체가 COMMENT_MAX_CHARS를 넘으면 출처 목록 → 조사 요약 → 예측 추론 차례로 줄여요. 추론은 마지막까지
  그대로 두고, 줄여야 하면 모두 같은 길이까지(낱말 사이에서 끊고 '…').
- 다 만든 뒤 차례를 템플릿의 MarkdownTree로 다시 읽어 확인해요. 어긋나면 끼워 넣은 글의 줄 앞 '#'을 모두
  글자('\\#')로 바꾼 판을 써요.

봇 추론 글은 제목 단계와 줄 수만 바꾸고 내용은 손대지 않아요(10조). 문제마다 로그 한 줄
'💬 해설 댓글: <주소> · n글자 (상한 m) · 차례 맞음 · 예측 추론 5개 · 조사 칸: 검색어 a개·출처 b/c개'을 남겨요
(시험 실행 기록 latest.md의 '해설 댓글' 칸, bot/run_report.py).
"""
from __future__ import annotations

import logging
import re
from dataclasses import dataclass, field
from typing import NamedTuple, Optional, Sequence

from forecasting_tools.data_models.markdown_tree import MarkdownTree

from bot import base_rate, config
from bot.research_budget import trim, water_level
from bot.result_dates import ResultDates, parse_date_line

logger = logging.getLogger(__name__)

COMMENT_MARK = "💬 해설 댓글:"

# 검색 조사 글 모양 (bot/research_budget.py render, integrations/keenable_searcher.py format_result)
_QUERY_HEAD = re.compile(r"^Search query (\d+) of (\d+): (.*)$")
_RANK = re.compile(r"^(\d+)\. (.*)$")
# 주소 줄: 빈칸 3개 + 주소 한 덩어리(주소가 비면 빈칸 3개뿐). 설명 줄은 빈칸 3개 + 여러 낱말이라 달라요.
_URL_LINE = re.compile(r"^   (\S*)[ \t]*$")
_URL_LOOKAHEAD = 3  # 순위 줄 뒤 몇 줄 안에서 주소 줄을 찾을지(제목이 여러 줄일 때)

# 제목 줄: CommonMark는 줄 앞 빈칸 0~3개 + '#' 1~6개 + 빈칸(또는 줄 끝). 템플릿 MarkdownTree는 줄 앞 빈칸 없이
# '#' 1~8개 + 빈칸. 둘 다 잡으려고 '#' 1~8개까지 봐요.
_HEADING = re.compile(r"^ {0,3}(#{1,8})(?:[ \t]+(.*?))?[ \t]*$")
_TREE_HEADING = re.compile(r"^#{1,8} ")
_FENCE_OPEN = re.compile(r"^ {0,3}(`{3,}|~{3,})")
_MAX_LEVEL = 6

# 끼워 넣는 글의 제목 단계: 예측 추론은 '## R1: …' 아래(3), 조사 요약은 '### Research Summary' 아래(4).
REASONING_LEVEL = 3
SUMMARY_LEVEL = 4
VALUE_LEVEL = 3
RESEARCH_TEXT_LEVEL = 3
# 기준 확률 칸(F027): '### Base rate (outside view)' 아래(4).
BASE_RATE_TITLE = "Base rate (outside view)"
BASE_RATE_TEXT_LEVEL = 4

# 출처 목록을 줄일 때, 검색 모양이 아닌 조사 글을 줄이는 차례(설정 길이에 곱함). 0이면 글을 안 보여 줘요.
_TEXT_STEPS = (1.0, 0.75, 0.5, 0.25, 0.1, 0.0)


@dataclass
class ForecastPiece:
    """예측 한 번: 읽기 좋은 예측 값, 예측 AI가 쓴 추론 글, 그 예측을 만든 모델 이름(F032, 모르면 None)."""

    prediction: str
    reasoning: str
    model: Optional[str] = None


def _model_note(piece: ForecastPiece) -> str:
    """예측 줄과 추론 제목에 붙이는 ' (model: 이름)'(F032). 모델을 모르면(None) 붙이지 않아 옛 모양 그대로예요."""
    if piece.model is None:
        return ""
    from bot.model_answers import NOT_RECORDED, clean_model_name

    return f" (model: {clean_model_name(piece.model) or NOT_RECORDED})"


@dataclass
class ReportPiece:
    """조사 한 번과 그 조사로 한 예측들 (템플릿 ResearchWithPredictions 한 개)."""

    research: str
    summary: str
    forecasts: list[ForecastPiece]


@dataclass
class Comment:
    text: str
    max_chars: int
    sections_ok: bool
    escaped: bool  # 제목 내리기로 차례가 안 맞아 '#'를 글자로 바꾼 판을 썼는지
    rationales: int
    research_kind: str  # "search" / "text" / "none" / "mixed"
    queries: int = 0
    sources_shown: int = 0
    sources_total: int = 0
    text_shown: int = 0
    text_total: int = 0
    cuts: list[str] = field(default_factory=list)

    def log_line(self, label: Optional[str]) -> str:
        if not self.sections_ok:
            order = "어긋남"
        elif self.escaped:
            order = "맞음(제목표시를글자로)"
        else:
            order = "맞음"
        if self.research_kind == "search":
            research = f"검색어 {self.queries}개·출처 {self.sources_shown}/{self.sources_total}개"
        elif self.research_kind == "text":
            research = f"AI 조사 글 {self.text_shown:,}/{self.text_total:,}글자"
        elif self.research_kind == "mixed":
            research = (
                f"검색어 {self.queries}개·출처 {self.sources_shown}/{self.sources_total}개 + "
                f"AI 조사 글 {self.text_shown:,}/{self.text_total:,}글자"
            )
        else:
            research = "없음"
        line = (
            f"{COMMENT_MARK} {label or '-'} · {len(self.text):,}글자 (상한 {self.max_chars:,}) · 차례 {order}"
            f" · 예측 추론 {self.rationales}개 · 조사 칸: {research}"
        )
        if self.cuts:
            line += f" · 줄임: {', '.join(self.cuts)}"
        return line


# ---- 제목 줄 내리기 -----------------------------------------------------------------------------


def _scan(lines: Sequence[str]) -> tuple[list[Optional[int]], list[bool], Optional[str]]:
    """줄마다 (코드 밖 제목 줄이면 단계, 아니면 None), (코드 안 줄인지), 끝에 열린 코드 울타리."""
    levels: list[Optional[int]] = []
    inside: list[bool] = []
    fence: Optional[str] = None
    for line in lines:
        if fence is None:
            opened = _FENCE_OPEN.match(line)
            if opened:
                fence = opened.group(1)
                levels.append(None)
                inside.append(False)
                continue
            heading = _HEADING.match(line)
            levels.append(len(heading.group(1)) if heading else None)
            inside.append(False)
        else:
            stripped = line.strip()
            closes = (
                len(line) - len(line.lstrip(" ")) <= 3
                and stripped
                and set(stripped) == {fence[0]}
                and len(stripped) >= len(fence)
            )
            levels.append(None)
            inside.append(not closes)
            if closes:
                fence = None
    return levels, inside, fence


def close_fences(text: str) -> str:
    """끝까지 닫히지 않은 코드 울타리(```, ~~~)를 닫아요. 안 닫으면 뒤 칸 전체가 코드로 보여요."""
    _, _, fence = _scan(text.splitlines())
    return text if fence is None else f"{text}\n{fence}"


def nest(text: str, top_level: int) -> str:
    """글 속 제목 줄을 top_level 아래로 내려요. 가장 높은 제목이 top_level이 되고 나머지는 같은 만큼(6까지).

    줄 앞 빈칸 1~3개 뒤 제목('   # 제목')도 제목으로 봐요(웹 화면에서도 제목). 코드 울타리 안의 '# ' 줄은
    앞에 빈칸 하나를 붙여 템플릿 MarkdownTree가 제목으로 읽지 않게 해요. 열린 코드 울타리는 닫아요.
    """
    # 템플릿 MarkdownTree는 splitlines로 줄을 나눠요(\r, \u2028 등도 줄바꿈). 같은 기준으로 나눠야 빠짐없이 봐요.
    lines = text.splitlines()
    levels, inside, fence = _scan(lines)
    found = [level for level in levels if level is not None]
    shift = top_level - min(found) if found else 0
    out = []
    for line, level, in_code in zip(lines, levels, inside):
        if level is not None:
            rest = (_HEADING.match(line).group(2) or "").strip()
            new_level = min(_MAX_LEVEL, level + shift)
            out.append("#" * new_level + (f" {rest}" if rest else ""))
        elif in_code and _TREE_HEADING.match(line):
            out.append(" " + line)
        else:
            out.append(line)
    result = "\n".join(out)
    return result if fence is None else f"{result}\n{fence}"


def escape_headings(text: str) -> str:
    """줄 앞(빈칸 뒤 포함) '#'을 글자 '\\#'로. 차례가 어긋날 때만 쓰는 안전한 판이에요."""
    return "\n".join(re.sub(r"^(\s*)#", r"\1\\#", line) for line in text.splitlines())


# ---- 조사 칸 --------------------------------------------------------------------------------------

Source = tuple[str, str]  # (제목, 주소)
SearchGroups = list[tuple[str, list[Source]]]


class SourceItem(NamedTuple):
    """조사 글 속 결과 하나: 제목, 주소, 날짜 줄(F026). 날짜 줄이 없는 옛 모양이면 dates는 None."""

    title: str
    url: str
    dates: Optional[ResultDates]


DatedGroups = list[tuple[str, list[SourceItem]]]


def _one_line(text: str) -> str:
    return " ".join(str(text).split())


def parse_search_research(research: str) -> Optional[SearchGroups]:
    """검색 조사 글을 (검색어, [(제목, 주소), …]) 목록으로 읽어요. 검색 모양이 아니면 None.
    날짜까지 읽으려면 parse_search_results를 써요."""
    groups = parse_search_results(research)
    if groups is None:
        return None
    return [(query, [(item.title, item.url) for item in items]) for query, items in groups]


def parse_search_results(research: str) -> Optional[DatedGroups]:
    """검색 조사 글을 (검색어, [SourceItem(제목, 주소, 날짜), …]) 목록으로 읽어요. 검색 모양이 아니면 None.

    검색어 머리는 1번부터 차례대로이고 '몇 개 중'이 같아야 머리로 봐요. 결과는 검색어마다 1번부터 차례대로이고
    검색어 머리나 빈 줄 바로 뒤에 오는 순위 줄과, 그 뒤 몇 줄 안의 주소 줄('   주소')로 알아봐요
    (설명 글 속 번호 목록을 결과로 잘못 읽지 않게). 주소 줄 바로 다음 줄이 날짜 줄(bot/result_dates.py)이면
    그 날짜를 같이 읽어요(F026).
    """
    lines = research.split("\n")
    if not lines or not _QUERY_HEAD.match(lines[0]) or _QUERY_HEAD.match(lines[0]).group(1) != "1":
        return None
    total = _QUERY_HEAD.match(lines[0]).group(2)
    groups: DatedGroups = []
    i = 0
    while i < len(lines):
        head = _QUERY_HEAD.match(lines[i])
        if head and head.group(1) == str(len(groups) + 1) and head.group(2) == total:
            groups.append((_one_line(head.group(3)), []))
            i += 1
            continue
        rank = _RANK.match(lines[i])
        # 결과 줄은 검색어 머리 바로 뒤이거나 빈 줄 뒤예요(결과끼리 빈 줄로 이어요). 설명 속 번호 줄과 구별해요.
        after_break = not lines[i - 1].strip() or bool(_QUERY_HEAD.match(lines[i - 1]))
        if groups and rank and after_break and rank.group(1) == str(len(groups[-1][1]) + 1):
            title_parts = [rank.group(2)]
            url: Optional[str] = None
            j = i + 1
            while j < len(lines) and j <= i + _URL_LOOKAHEAD:
                found = _URL_LINE.match(lines[j])
                if found:
                    url = found.group(1)
                    break
                if not lines[j].strip() or _RANK.match(lines[j]) or lines[j].startswith("   "):
                    break
                title_parts.append(lines[j])
                j += 1
            if url is not None:
                dates = parse_date_line(lines[j + 1]) if j + 1 < len(lines) and lines[j + 1].startswith("   ") else None
                groups[-1][1].append(SourceItem(_one_line(" ".join(title_parts)), url, dates))
                i = j + (2 if dates is not None else 1)
                continue
        i += 1
    return groups


def _source_line(rank: int, title: str, url: str, title_max: int, dates: Optional[ResultDates] = None) -> str:
    title = trim(title, title_max)
    if dates is not None:  # 날짜 줄이 있는 조사 글(F026): 날짜 없는 결과는 '[no date]'
        title = f"[{dates.tag or 'no date'}] {title}"
    return f"{rank}. {title} — {url}" if url else f"{rank}. {title}"


def _plural(n: int, word: str, words: str) -> str:
    return f"{n} {word if n == 1 else words}"


def render_search(research: str, groups: DatedGroups, keep: Optional[int], title_max: int) -> tuple[str, int]:
    """검색 조사 칸 글과 보여 준 출처 수. keep: None이면 모두, n이면 검색어마다 n위까지,
    0이면 검색어만, -1이면 안내 한 줄만. groups는 parse_search_results 모양(날짜가 있으면 줄 앞에 붙여요)."""
    total = sum(len(results) for _, results in groups)
    size = f"{len(research):,} characters with short descriptions"
    if keep is not None and keep < 0:
        return (
            f"The forecasters read web search results for {_plural(len(groups), 'search query', 'search queries')}"
            f" ({size}). They are not listed here to keep this comment short.",
            0,
        )
    shown = 0
    blocks = []
    for number, (query, results) in enumerate(groups, start=1):
        kept = results if keep is None else results[:keep]
        shown += len(kept)
        head = f"### Search query {number} of {len(groups)}: {trim(query, 300)}"
        if keep == 0:
            blocks.append(head)
        elif not results:
            blocks.append(f"{head}\nNo results.")
        else:
            body = "\n".join(
                _source_line(rank, item.title, item.url, title_max, item.dates)
                for rank, item in enumerate(kept, start=1)
            )
            blocks.append(f"{head}\n{body}")
    if keep == 0:
        intro = (
            f"The forecasters read these web search results ({size}). "
            f"Only the search queries are listed here ({total} results not listed) to keep this comment short."
        )
        return intro + "\n\n" + "\n".join(blocks), 0
    dated = any(item.dates is not None for _, results in groups for item in results)
    listed = "dates, titles and links" if dated else "titles and links"
    intro = f"The forecasters read these web search results ({size}). Only {listed} are listed here"
    if keep is not None and shown < total:
        intro += f", top {keep} per query ({shown} of {total} results)"
    return intro + ".\n\n" + "\n\n".join(blocks), shown


def render_text(research: str, chars: int, escape: bool) -> tuple[str, int]:
    """검색 모양이 아닌 조사 글(AI가 쓴 조사). 앞 chars글자까지만 보여 줘요."""
    if not research.strip():
        return "No research text was given to the forecasters.", 0
    head = f"The forecasters read this research text ({len(research):,} characters)."
    if chars <= 0:
        return head + " It is not shown here to keep this comment short.", 0
    shown_text = trim(research, chars)
    if len(shown_text) < len(research):
        head += f" Only the first {chars:,} characters are shown here."
    body = _insert(shown_text, RESEARCH_TEXT_LEVEL, escape)
    return f"{head}\n\n{body}", min(chars, len(research))


def render_base_rate(section: str, escape: bool) -> str:
    """기준 확률 칸(F027, 머리 줄 뺀 글). 조사 칸 끝에 '### Base rate (outside view)' 아래로 넣어요.
    예측 AI가 읽은 칸 글 그대로이고, 글 속 제목 줄만 그 아래 단계로 내려요."""
    body = section.strip() or "The base-rate step gave no text."
    return f"### {BASE_RATE_TITLE}\n{_insert(body, BASE_RATE_TEXT_LEVEL, escape)}"


# ---- 댓글 만들기 ---------------------------------------------------------------------------------


def _insert(text: str, level: int, escape: bool) -> str:
    """끼워 넣는 글: 제목 내리고(nest), 차례가 어긋났던 판이면 '#'을 글자로."""
    nested = nest(text, level)
    return escape_headings(nested) if escape else nested


def _assemble(
    question_text: str,
    final_prediction: str,
    metadata: Sequence[tuple[str, str]],
    reports: Sequence[ReportPiece],
    summaries: Sequence[str],
    research_bodies: Sequence[str],
    rationales: Sequence[str],
    escape: bool,
) -> str:
    lines = [
        "# SUMMARY",
        f"*Question*: {_one_line(question_text)}",
        f"*Final Prediction*: {_insert(final_prediction, VALUE_LEVEL, escape)}",
        *(f"*{label}*: {' '.join(str(value).splitlines())}" for label, value in metadata),
        "",
    ]
    for number, (report, summary) in enumerate(zip(reports, summaries), start=1):
        lines += [f"## Report {number} Summary", "### Forecasts"]
        lines += [
            f"*Forecaster {k}*{_model_note(piece)}: {_insert(piece.prediction, VALUE_LEVEL, escape)}"
            for k, piece in enumerate(report.forecasts, start=1)
        ]
        lines += ["", "### Research Summary", summary, ""]
    lines.append("# RESEARCH")
    for number, body in enumerate(research_bodies, start=1):
        lines += [f"## Report {number} Research", body, ""]
    lines.append("# FORECASTS")
    names = [
        f"## R{number}: Forecaster {k} Reasoning{_model_note(piece)}"
        for number, report in enumerate(reports, start=1)
        for k, piece in enumerate(report.forecasts, start=1)
    ]
    blocks = [f"{name}\n{text}" for name, text in zip(names, rationales)]
    return "\n".join(lines) + "\n" + "\n\n".join(blocks)


def sections_ok(text: str, rationale_count: int) -> bool:
    """템플릿 보고서처럼 읽었을 때 맨 위 제목이 SUMMARY·RESEARCH·FORECASTS 셋이고,
    FORECASTS 아래 두 번째 단계가 예측 추론 수만큼인지."""
    try:
        sections = MarkdownTree.turn_markdown_into_report_sections(text)
    except Exception:  # noqa: BLE001 - 읽다 실패하면 차례가 어긋난 것으로 봐요
        return False
    if [(s.level, s.title) for s in sections] != [(1, "SUMMARY"), (1, "RESEARCH"), (1, "FORECASTS")]:
        return False
    subs = sections[2].sub_sections
    return len(subs) == rationale_count and all(s.level == 2 for s in subs)


def _shrink(pieces: list[str], overflow: int, level_offset: int) -> list[str]:
    """pieces 합을 overflow만큼 줄여요. 모두 같은 길이(물 높이)까지, 낱말 사이에서 끊고 열린 코드는 닫아요."""
    lengths = [len(p) for p in pieces]
    level = water_level(lengths, sum(lengths) - overflow)
    if level is None:
        return pieces
    level = max(0, level - level_offset)
    return [close_fences(trim(p, level)) if len(p) > level else p for p in pieces]


def build_comment(
    question_text: str,
    final_prediction: str,
    metadata: Sequence[tuple[str, str]],
    reports: Sequence[ReportPiece],
    max_chars: Optional[int] = None,
    title_max: Optional[int] = None,
    text_max: Optional[int] = None,
) -> Comment:
    """공개 해설 댓글을 만들어요. 차례가 어긋나면 '#'을 글자로 바꾼 판으로 한 번 더 만들어요."""
    comment = _build(question_text, final_prediction, metadata, reports, max_chars, title_max, text_max, escape=False)
    if comment.sections_ok:
        return comment
    logger.warning("해설 댓글 차례가 어긋나서 끼워 넣은 글의 '#'을 글자로 바꿔 다시 만들어요")
    return _build(question_text, final_prediction, metadata, reports, max_chars, title_max, text_max, escape=True)


def _build(
    question_text: str,
    final_prediction: str,
    metadata: Sequence[tuple[str, str]],
    reports: Sequence[ReportPiece],
    max_chars: Optional[int],
    title_max: Optional[int],
    text_max: Optional[int],
    escape: bool,
) -> Comment:
    max_chars = config.COMMENT_MAX_CHARS if max_chars is None else max_chars
    title_max = config.COMMENT_SOURCE_TITLE_MAX_CHARS if title_max is None else title_max
    text_max = config.COMMENT_RESEARCH_TEXT_MAX_CHARS if text_max is None else text_max

    # 조사 글 끝의 기준 확률 칸(F027)은 떼어 두고 검색 결과만 읽어요. 그 칸은 조사 칸 끝에 따로 보여 줘요.
    split_research = [base_rate.split(r.research) for r in reports]
    searches = [search for search, _ in split_research]
    base_rate_blocks = [
        None if section is None else render_base_rate(section, escape) for _, section in split_research
    ]
    parsed = [parse_search_results(search) for search in searches]
    summaries = [_insert(r.summary, SUMMARY_LEVEL, escape) for r in reports]
    rationales = [_insert(p.reasoning, REASONING_LEVEL, escape) for r in reports for p in r.forecasts]
    cuts: list[str] = []

    def research_bodies(step: int) -> tuple[list[str], int, int]:
        """step 0이 가장 자세하고, 클수록 짧아요. (칸 글들, 보여 준 출처 수, 보여 준 조사 글 글자 수)"""
        bodies, sources, chars = [], 0, 0
        for search, groups, block in zip(searches, parsed, base_rate_blocks):
            if groups is not None:
                body, shown = render_search(search, groups, search_steps[step], title_max)
                sources += shown
            else:
                body, shown = render_text(search, int(text_max * _TEXT_STEPS[text_step(step)]), escape)
                chars += shown
            bodies.append(body if block is None else f"{body}\n\n{block}")
        return bodies, sources, chars

    max_rank = max((len(results) for groups in parsed if groups for _, results in groups), default=0)
    # 출처 목록 줄이는 차례: 모두 → 검색어마다 (가장 긴 순위 - 1)위 … 1위 → 검색어만 → 안내 한 줄
    search_steps: list[Optional[int]] = [None, *range(max_rank - 1, 0, -1), 0, -1]
    steps = max(len(search_steps), len(_TEXT_STEPS))
    search_steps += [-1] * (steps - len(search_steps))

    def text_step(step: int) -> int:
        return min(step, len(_TEXT_STEPS) - 1)

    def assemble(bodies: Sequence[str]) -> str:
        return _assemble(question_text, final_prediction, metadata, reports, summaries, bodies, rationales, escape)

    step = 0
    bodies, sources, chars = research_bodies(step)
    text = assemble(bodies)
    while len(text) > max_chars and step < steps - 1:
        step += 1
        bodies, sources, chars = research_bodies(step)
        text = assemble(bodies)
    if step > 0:
        cuts.append("출처 목록" if any(g is not None for g in parsed) else "조사 글")
    # 그래도 넘으면 조사 요약, 그다음 예측 추론을 같은 길이까지 줄여요(남는 만큼 몇 번 더).
    for name, pieces in (("조사 요약", summaries), ("예측 추론", rationales)):
        tries = 0
        while len(text) > max_chars and any(pieces) and tries < 20:
            shrunk = _shrink(list(pieces), len(text) - max_chars, level_offset=tries * 4)
            pieces[:] = shrunk
            text = assemble(bodies)
            tries += 1
            if name not in cuts:
                cuts.append(name)

    kinds = {"search" if g is not None else ("text" if search.strip() else "none") for search, g in zip(searches, parsed)}
    if len(kinds) > 1:
        kinds.discard("none")
    kind = kinds.pop() if len(kinds) == 1 else "mixed"
    return Comment(
        text=text,
        max_chars=max_chars,
        sections_ok=sections_ok(text, len(rationales)),
        escaped=escape,
        rationales=len(rationales),
        research_kind=kind,
        queries=sum(len(g) for g in parsed if g),
        sources_shown=sources,
        sources_total=sum(len(results) for g in parsed if g for _, results in g),
        text_shown=chars,
        text_total=sum(len(search) for search, g in zip(searches, parsed) if g is None),
        cuts=cuts,
    )


def template_metadata(
    final_cost: float, minutes: float, llm_dict: object, bot_name: str, enabled: bool = True
) -> list[tuple[str, str]]:
    """댓글 머리의 비용·시간·모델·봇 이름 줄. 템플릿 _create_comment와 같은 글이에요."""
    disabled = "extra_metadata_in_explanation is disabled"
    return [
        ("Total Cost", f"${round(final_cost, 4)} (estimated)" if enabled else disabled),
        ("Time Spent", f"{round(minutes, 2)} minutes" if enabled else disabled),
        ("LLMs", f"`{llm_dict if enabled else disabled}`"),
        ("Bot Name", bot_name if enabled else disabled),
    ]


def log_comment(comment: Comment, label: Optional[str]) -> None:
    """문제마다 로그 한 줄(시험 실행 기록 latest.md '해설 댓글' 칸이 읽어요)."""
    line = comment.log_line(label)
    if comment.sections_ok:
        logger.info(line)
    else:
        logger.warning(line)
