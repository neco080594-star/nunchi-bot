"""날짜 붙은 조사 요약 (F026).

템플릿 요약(forecast_bot.py summarize_research)은 조사 글을 '1~2문단'으로 줄여요. 공개 해설 댓글의
'Research Summary' 칸이 이 글이고, 설정 USE_RESEARCH_SUMMARY_TO_FORECAST가 True면 예측도 이 글을 읽어요.
문단 요약에는 어느 소식이 언제 것인지가 없어서, 결과마다 날짜 줄(bot/result_dates.py)이 붙은 검색 조사 글이면
요약을 '날짜 붙은 항목 목록'으로 받아요.

규칙 (요약 AI에게 부탁하고, 받은 글을 코드가 검사해요):
- 글은 항목('- '로 시작하는 줄)만. 제목·머리말·따로 된 출처 목록 없이.
- 항목마다 맨 앞에 그 소식이 나온 결과의 날짜를 대괄호로: 발행 날짜 '[2026-10-28]', 고친 날짜만 있으면
  '[updated 2026-11-02]', 가져온 날짜만 있으면 '[fetched 2026-12-03]'. 날짜가 하나도 없는 결과는 쓰지 않아요.
- 항목마다 그 결과의 주소를 괄호로.
- 새것부터 차례로, 가져온 날짜 항목은 맨 뒤로(부탁만 하고 검사하지 않아요), 많아야 DATED_SUMMARY_MAX_ITEMS개(부탁만).

검사 (check_summary): 빈 줄이 아닌 줄이 모두 항목이고, 항목마다 맨 앞 날짜 표시가 있고, 조사 글 속 결과 주소를
하나 이상 적었고, 날짜 표시가 그 주소 결과의 날짜와 같아야 해요(지어낸 날짜·주소를 막아요). 항목이 하나도 없어도
안 돼요. 어기면 무엇을 어겼는지 붙여 한 번 더 물어요(DATED_SUMMARY_ATTEMPTS번까지). 끝내 어기거나 AI가 실패하면
코드가 만든 '날짜 붙은 결과 목록'(fallback_summary)을 쓰고, 첫 줄에 자동 목록이라고 적어요.
날짜 있는 결과가 하나도 없으면 AI를 부르지 않고 그렇다고 한 줄만 적어요.

검색 모양이 아니거나 날짜 줄이 없는 조사 글(AI가 쓴 조사, 옛 모양)은 템플릿 요약 그대로예요(main.py).
문제마다 로그 한 줄 '🗓️ 조사 요약 날짜: …'을 남겨요. 요약은 조사 글만 보고 새 정보를 넣지 않아요(9조).
"""
from __future__ import annotations

import logging
import re
from dataclasses import dataclass, field
from datetime import date
from typing import Optional

from bot import config
from bot.comment import parse_search_results
from bot.research_budget import trim
from bot.result_dates import DATE_MARK, ResultDates

logger = logging.getLogger(__name__)

SUMMARY_MARK = "Please summarize the following web search results as a dated list."
LOG_MARK = f"{DATE_MARK} 조사 요약 날짜:"
NO_DATED_RESULTS = "No dated search results to summarize."
FALLBACK_NOTE = (
    "*Automatic list of the newest dated search results (titles and links only), because the summarizer's "
    "answer did not follow the date rules.*"
)

_BULLET = re.compile(r"^\s*(?:[-*•+]|\d{1,3}[.)])\s+(.*\S)\s*$")
_TAG = re.compile(r"^(?:\*\*)?\[(?:(fetched|updated) )?(\d{4}-\d{2}-\d{2})\](?:\*\*)?(?=[\s:–—-]|$)")


@dataclass(frozen=True)
class DatedResult:
    """조사 글 속 결과 하나 (검색어 번호, 순위, 제목, 주소, 날짜)."""

    query_number: int
    rank: int
    title: str
    url: str
    dates: ResultDates


def dated_results(research: str) -> Optional[list[DatedResult]]:
    """날짜 줄이 붙은 검색 조사 글이면 결과 목록, 아니면 None(검색 모양이 아니거나 날짜 줄이 하나도 없음)."""
    groups = parse_search_results(research or "")
    if groups is None:
        return None
    results = [
        DatedResult(number, rank, item.title, item.url, item.dates)
        for number, (_, items) in enumerate(groups, start=1)
        for rank, item in enumerate(items, start=1)
        if item.dates is not None
    ]
    if not results:
        return None
    return results


# ---- 부탁 글 ------------------------------------------------------------------------------------


def summary_prompt(question_text: str, research: str) -> str:
    """요약 AI에게 보내는 부탁 글. 템플릿 요약 부탁처럼 질문 문장과 조사 글만 넣어요."""
    most = config.DATED_SUMMARY_MAX_ITEMS
    return (
        f"{SUMMARY_MARK} The research tries to help answer the following question:\n"
        f"{question_text}\n\n"
        "Every search result below has a line starting with 'Published:' that tells when it was published.\n\n"
        "Rules:\n"
        f"- Write at most {most} bullet points. Each bullet starts with '- ' and gives one fact or development.\n"
        "- Start every bullet with the date of the search result it comes from, in square brackets, copied from "
        "that result's 'Published:' line: [YYYY-MM-DD] for the published date; [updated YYYY-MM-DD] if the "
        "result only has an updated date; [fetched YYYY-MM-DD] if the result only has a page fetched date. "
        "Leave out results whose line says 'no date'.\n"
        "- After the date, state the fact in one sentence, then put that result's link in parentheses, "
        "copied exactly.\n"
        "- Order the bullets from newest to oldest, and put [fetched ...] bullets last, because a fetched date "
        "is not when the page was written.\n"
        "- Only summarize the search results. Do not answer the question, do not add opinions, and do not add "
        "facts that are not in the results.\n"
        "- Write only the bullets: no title, no introduction, no separate source list.\n\n"
        "The search results are:\n"
        f"{research}"
    )


def retry_prompt(prompt: str, problems: list[str]) -> str:
    shown = problems[:5]
    more = f"\n- … and {len(problems) - len(shown)} more" if len(problems) > len(shown) else ""
    listed = "\n".join(f"- {p}" for p in shown)
    return (
        f"{prompt}\n\n"
        f"Your last answer broke these rules:\n{listed}{more}\n"
        "Write the whole list again and follow every rule."
    )


# ---- 검사 ---------------------------------------------------------------------------------------


def summary_items(summary: str) -> list[str]:
    """요약 글의 항목(목록 줄)들, 목록 표시를 뗀 글."""
    return [m.group(1) for m in (_BULLET.match(line) for line in (summary or "").splitlines()) if m]


def item_date(item: str) -> Optional[tuple[str, str]]:
    """항목 맨 앞 날짜 표시 (종류, 날짜). 종류는 '', 'updated', 'fetched'. 없거나 없는 날이면 None."""
    found = _TAG.match(item)
    if not found:
        return None
    try:
        date.fromisoformat(found.group(2))
    except ValueError:
        return None
    return (found.group(1) or "", found.group(2))


def _cited(item: str, results: list[DatedResult]) -> list[DatedResult]:
    return [r for r in results if r.url and r.url.rstrip("/") in item]


def check_summary(summary: str, results: list[DatedResult]) -> list[str]:
    """요약 글이 규칙을 어긴 곳들(영어 한 줄씩, 다시 물을 때 그대로 보여 줘요). 없으면 빈 목록."""
    problems: list[str] = []
    items = 0
    for number, line in enumerate((summary or "").splitlines(), start=1):
        if not line.strip():
            continue
        bullet = _BULLET.match(line)
        if bullet is None:
            problems.append(f"Line {number} is not a bullet starting with '- ': {trim(line.strip(), 80)!r}")
            continue
        items += 1
        body = bullet.group(1)
        tag = item_date(body)
        if tag is None:
            problems.append(f"Bullet on line {number} does not start with a date in square brackets: {trim(body, 80)!r}")
            continue
        cited = _cited(body, results)
        if not cited:
            problems.append(f"Bullet on line {number} has no link copied from the search results.")
            continue
        if not any(tag in r.dates.allowed_tags() for r in cited):
            shown = sorted({r.dates.tag or "no date" for r in cited})
            written = f"{tag[0]} {tag[1]}".strip()
            problems.append(
                f"Bullet on line {number} says [{written}] but the result it links to is dated {', '.join(shown)}."
            )
    if items == 0:
        problems.append("There are no bullets.")
    return problems


def undated_items(summary: str) -> list[str]:
    """맨 앞 날짜 표시가 없는 항목들 (F026 시험 조건 '요약문의 각 항목에 날짜가 있음')."""
    return [item for item in summary_items(summary) if item_date(item) is None]


# ---- 자동 목록 ----------------------------------------------------------------------------------


def fallback_summary(results: list[DatedResult], max_items: Optional[int] = None) -> str:
    """요약 AI가 규칙을 끝내 어겼거나 실패할 때 쓰는 글: 날짜 있는 결과를 새것부터(같은 주소는 한 번).
    가져온 날짜만 있는 결과는 발행·고친 날짜가 있는 결과 뒤에 둬요."""
    most = config.DATED_SUMMARY_MAX_ITEMS if max_items is None else max_items
    seen: set[str] = set()
    picked: list[DatedResult] = []
    for result in results:
        key = result.url or f"{result.query_number}-{result.rank}"
        if result.dates.tag is None or key in seen:
            continue
        seen.add(key)
        picked.append(result)
    if not picked:
        return NO_DATED_RESULTS
    # 새것부터: 발행·고친 날짜가 있는 결과가 먼저, 가져온 날짜만 있는 결과는 뒤. 같으면 조사 글 차례 그대로(안정 정렬)
    picked.sort(key=lambda r: r.dates.newest_first_key, reverse=True)
    lines = [FALLBACK_NOTE]
    for result in picked[:most]:
        title = trim(" ".join(result.title.split()), config.COMMENT_SOURCE_TITLE_MAX_CHARS)
        link = f" ({result.url})" if result.url else ""
        lines.append(f"- [{result.dates.tag}] {title}{link}")
    return "\n".join(lines)


# ---- 요약 받기 ----------------------------------------------------------------------------------


@dataclass
class DatedSummary:
    text: str
    status: str  # "ai" / "fallback" / "failed" / "no_dates"
    asked: int = 0
    problems: list[str] = field(default_factory=list)
    error: Optional[str] = None

    @property
    def items(self) -> int:
        return len(summary_items(self.text))

    @property
    def dated(self) -> int:
        return self.items - len(undated_items(self.text))

    def log_line(self, label: Optional[str]) -> str:
        head = f"{LOG_MARK} {label or '-'} · 항목 {self.items}개 · 날짜 있음 {self.dated}개 · AI에 {self.asked}번 물음"
        if self.status == "ai":
            return f"{head} · 요약 AI 글 그대로"
        if self.status == "fallback":
            first = trim(self.problems[0], 120) if self.problems else "-"
            return f"{head} · 자동 목록(요약 AI가 날짜 규칙을 {self.asked}번 어김: {first})"
        if self.status == "failed":
            return f"{head} · 자동 목록(요약 AI 실패: {self.error})"
        return f"{head} · 날짜 있는 결과 없음(AI 안 부름)"


async def summarize(
    question_text: str,
    research: str,
    llm,
    results: Optional[list[DatedResult]] = None,
    attempts: Optional[int] = None,
    raise_errors: bool = False,
) -> DatedSummary:
    """날짜 붙은 요약을 받아요(위 설명). raise_errors면 AI 실패를 그대로 올려요(요약으로 예측할 때, 템플릿과 같음)."""
    if results is None:
        results = dated_results(research) or []
    if not any(r.dates.tag for r in results):
        return DatedSummary(NO_DATED_RESULTS, "no_dates")
    attempts = max(1, config.DATED_SUMMARY_ATTEMPTS if attempts is None else attempts)
    prompt = summary_prompt(question_text, research)
    ask = prompt
    problems: list[str] = []
    asked = 0
    for _ in range(attempts):
        asked += 1
        try:
            answer = await llm.invoke(ask)
        except Exception as error:  # noqa: BLE001 - 템플릿 요약도 실패하면 경고만 남기고 계속해요
            if raise_errors:
                raise
            name = f"{type(error).__name__}: {' '.join(str(error).split())[:120]}"
            return DatedSummary(fallback_summary(results), "failed", asked, problems, name)
        answer = (answer or "").strip()
        problems = check_summary(answer, results)
        if not problems:
            return DatedSummary(answer, "ai", asked)
        ask = retry_prompt(prompt, problems)
    return DatedSummary(fallback_summary(results), "fallback", asked, problems)


def log_summary(summary: DatedSummary, label: Optional[str]) -> None:
    line = summary.log_line(label)
    if summary.status == "ai" or summary.status == "no_dates":
        logger.info(line)
    else:
        logger.warning(line)
