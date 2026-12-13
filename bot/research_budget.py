"""예측 부탁 글에 넣는 조사 글 길이 상한 (F094).

F025(Keenable 검색) 뒤 검색 원문(검색어 4~5개 × 결과 10개, 문제당 58,000~116,000글자)이 예측 5번에
그대로 들어가서 문제당 비용이 약 0.16달러에서 약 0.80달러로 5배가 됐어요. 그래서 조사 글 전체 길이에
상한(bot/config.py RESEARCH_MAX_CHARS)을 둬요. 설정상 예측은 요약이 아니라 이 글을 읽어요.

맞추는 방법 (fit_research):
1. 상한 안이면 지금 글 그대로(한 글자도 안 바뀜).
2. 넘으면 검색어 머리·순위·제목·주소는 두고, 결과마다 붙은 설명 글을 같은 길이까지만 남겨요.
   짧은 설명은 그대로, 긴 설명만 잘려요(water_level: 모두 합쳐 남은 자리에 맞는 가장 큰 길이).
   자른 설명은 낱말 사이에서 끊고 끝에 '…'를 붙여요(trim). 기사는 보통 앞부분에 요점이 있어요.
3. 그 길이가 RESEARCH_MIN_SNIPPET_CHARS보다 짧아지면, 검색어마다 순위가 낮은 결과부터 빼요(10위, 9위, …).
   모든 검색어의 1위는 남겨요.
4. 그래도 넘으면(제목·주소만으로 넘거나, 결과 목록이 아니라 글을 돌려주는 검색기) 글 끝을 잘라 맞춰요.

글 모양은 search_each(F024)가 만들던 것과 같아요: 'Search query n of N: 검색어' 줄 + 템플릿 Keenable 결과 모양
(integrations/keenable_searcher.py format_result). 문제마다 로그 한 줄 '📏 조사 글 길이: …'을 남겨요.
dates=True면 결과마다 주소 줄 아래에 날짜 줄을 넣어요(F026, bot/result_dates.py). 날짜 줄은 제목·주소처럼
자르지 않는 몫(overhead)이라, 같은 상한 안에서 설명 글이 그만큼 짧아져요.

새 정보를 넣지 않고 받은 검색 결과를 줄이기만 해요(9조 미래 엿보기와 무관).
줄인 효과(점수)는 채점으로만 판단해요(설계 원칙 6).
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Sequence

from bot import config
from bot.result_dates import date_line
from integrations.keenable_searcher import NO_RESULTS_TEXT, format_result, result_snippet

ELLIPSIS = "…"
LENGTH_MARK = "📏 조사 글 길이:"

# (검색어, 결과 목록) 또는 (검색어, 검색기가 돌려준 글)
Group = tuple[str, "list[dict[str, Any]] | str"]


def trim(text: str, limit: int) -> str:
    """text를 limit글자 이하로. 넘으면 낱말 사이(뒤쪽 절반 안의 마지막 빈칸·줄바꿈)에서 끊고 '…'를 붙여요."""
    if len(text) <= limit:
        return text
    if limit <= 0:
        return ""
    cut = text[: limit - 1]
    space = max(cut.rfind(" "), cut.rfind("\n"))
    if space > (limit - 1) // 2:
        cut = cut[:space]
    return cut.rstrip() + ELLIPSIS


def water_level(lengths: Sequence[int], budget: int) -> int | None:
    """길이들을 모두 level 이하로 자를 때 합이 budget 안에 드는 가장 큰 level. 안 잘라도 되면 None."""
    if sum(lengths) <= budget:
        return None
    if budget <= 0:
        return 0
    remaining = budget
    ordered = sorted(lengths)
    for index, length in enumerate(ordered):
        left = len(ordered) - index
        if length * left > remaining:
            return remaining // left
        remaining -= length
    return None  # 여기 오지 않아요(합이 budget보다 크면 위에서 끝나요)


def _visible(item: dict[str, Any]) -> str:
    """글에 실제로 보이는 설명(끝 빈칸은 format_result가 지워요)."""
    return str(result_snippet(item)).rstrip()


def render(
    groups: Sequence[Group],
    keep_rank: int | None = None,
    snippet_limit: int | None = None,
    dates: bool = False,
    today: Any = None,
) -> str:
    """검색어마다 머리 + 결과. keep_rank위까지만, 설명은 snippet_limit글자까지만(None이면 그대로).
    dates=True면 결과마다 날짜 줄(F026). today를 주면 날짜 줄에 '며칠 전'도 적어요."""
    parts = []
    for number, (query, results) in enumerate(groups, start=1):
        if isinstance(results, str):
            body = results
        elif not results:
            body = NO_RESULTS_TEXT
        else:
            body = "\n\n".join(
                format_result(
                    rank,
                    item,
                    None if snippet_limit is None else trim(_visible(item), snippet_limit),
                    date_line(item, today) if dates else None,
                )
                for rank, item in enumerate(results, start=1)
                if keep_rank is None or rank <= keep_rank
            )
        parts.append(f"Search query {number} of {len(groups)}: {query}\n{body}")
    return "\n\n".join(parts)


@dataclass
class FittedResearch:
    text: str
    original_chars: int
    max_chars: int | None
    results_total: int
    results_kept: int
    snippet_limit: int | None  # 결과 설명을 자른 길이. 안 잘랐으면 None
    end_cut: bool  # 4번(글 끝 자르기)까지 갔는지

    @property
    def cut(self) -> bool:
        return len(self.text) != self.original_chars

    def log_line(self, label: str | None) -> str:
        limit = f"{self.max_chars:,}" if self.max_chars and self.max_chars > 0 else "없음"
        head = f"{LENGTH_MARK} {label or '-'}"
        if not self.cut:
            return f"{head} · {self.original_chars:,}글자 그대로 (상한 {limit})"
        parts = [f"{head} · 원래 {self.original_chars:,}글자 → {len(self.text):,}글자 (상한 {limit})"]
        if self.results_total:
            parts.append(f"결과 {self.results_kept}/{self.results_total}개")
        if self.snippet_limit is not None:
            parts.append(f"결과 설명 최대 {self.snippet_limit:,}글자")
        if self.end_cut:
            parts.append("끝을 잘라 맞춤")
        return " · ".join(parts)


def _kept_items(groups: Sequence[Group], keep_rank: int) -> list[dict[str, Any]]:
    return [
        item
        for _, results in groups
        if not isinstance(results, str)
        for rank, item in enumerate(results, start=1)
        if rank <= keep_rank
    ]


def fit_research(
    groups: Sequence[Group],
    max_chars: int | None = None,
    min_snippet_chars: int | None = None,
    dates: bool = False,
    today: Any = None,
) -> FittedResearch:
    """검색 결과 묶음을 조사 글로 만들어 max_chars글자 이하로 맞춰요(위 설명의 1~4). dates·today는 render와 같아요."""
    if min_snippet_chars is None:
        min_snippet_chars = config.RESEARCH_MIN_SNIPPET_CHARS
    full = render(groups, dates=dates, today=today)
    lists = [results for _, results in groups if not isinstance(results, str)]
    total = sum(len(results) for results in lists)
    fitted = FittedResearch(full, len(full), max_chars, total, total, None, False)
    if max_chars is None or max_chars <= 0 or len(full) <= max_chars:
        return fitted

    text = full
    max_rank = max((len(results) for results in lists), default=0)
    for keep_rank in range(max_rank, 0, -1):
        items = _kept_items(groups, keep_rank)
        lengths = [len(_visible(item)) for item in items]
        overhead = len(render(groups, keep_rank, dates=dates, today=today)) - sum(lengths)
        budget = max_chars - overhead
        level = water_level(lengths, budget)
        if keep_rank == 1 or (budget >= 0 and (level is None or level >= min_snippet_chars)):
            text = render(groups, keep_rank, level, dates=dates, today=today)
            fitted.results_kept = len(items)
            fitted.snippet_limit = level
            break

    if len(text) > max_chars:
        text = text[: max_chars - len(ELLIPSIS)] + ELLIPSIS
        fitted.end_cut = True
    fitted.text = text
    return fitted
