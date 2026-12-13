"""조사 요약 길이 상한 (F028).

조사 요약은 공개 해설 댓글의 'Research Summary' 칸이고, 설정 USE_RESEARCH_SUMMARY_TO_FORECAST가 True면 예측
AI가 읽는 글이에요. 요약 AI가 쓴 글이라 길이를 코드가 막지 않았어요. 날짜 요약(F026)은 '항목 12개까지'를
부탁만 하고, 자동 목록은 주소 길이에 끝이 없고, 조사 도구가 AI면 템플릿 문단 요약(1~2문단 부탁만)이에요.
그래서 어느 길로 나온 요약이든 마지막에 이 상한을 걸어요(main.py summarize_research, 기준 확률 칸을 붙이기 전).

줄이는 방법 (설정 RESEARCH_SUMMARY_MAX_CHARS):
1. 상한 안이면 한 글자도 안 바꿔요. 0 이하면 상한이 꺼져요.
2. 넘으면 위에서부터 줄을 통째로 남기고, 빈 줄 하나 뒤에 안내 한 줄을 붙여요:
   '*(n more items left out to keep this summary within 4,000 characters.)*' (뺀 항목이 없으면
   '*(The rest was cut to keep this summary within 4,000 characters.)*'). 안내 줄은 목록 줄이 아니라서
   '요약 항목마다 날짜'(F026)를 깨지 않아요. 날짜 요약은 새것부터라 오래된 항목·가져온 날짜 항목이 빠져요.
3. 항목(목록 줄)은 통째로만 남겨요(날짜·주소가 잘리지 않게). 남긴 줄 다음 줄이 문단(목록 줄 아님)이면 남은
   자리만큼 낱말 사이에서 잘라 넣어요(MIN_PIECE_CHARS보다 짧으면 안 넣어요). 아무 줄도 못 남기면 첫 줄은
   항목이어도 잘라 넣어요.
4. 안내 줄조차 안 들어가는 아주 작은 상한이면 안내 없이 글 앞부분만 낱말 사이에서 잘라요.

줄은 splitlines로 나눠 '\\n'으로 이어요. 요약 글은 줄 수와 차례만 바꾸고 내용은 손대지 않아요(10조).
문제마다 로그 한 줄 '📝 조사 요약 길이: <주소> · …'을 남겨요(줄였으면 경고).
"""
from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import Optional

from bot import config
from bot.dated_summary import summary_items
from bot.research_budget import ELLIPSIS, trim

logger = logging.getLogger(__name__)

LOG_MARK = "📝 조사 요약 길이:"
# 남은 자리가 이보다 작으면 다음 문단을 잘라 넣지 않아요('…'만 남는 조각을 막아요).
MIN_PIECE_CHARS = 40

__all__ = ["CappedSummary", "ELLIPSIS", "LOG_MARK", "MIN_PIECE_CHARS", "cap_summary", "log_cap", "note"]


def note(left_out: int, limit: int) -> str:
    """줄였다는 안내 한 줄. left_out은 뺀 항목 수(0이면 '나머지를 잘랐다')."""
    if left_out > 0:
        items = "item" if left_out == 1 else "items"
        return f"*({left_out} more {items} left out to keep this summary within {limit:,} characters.)*"
    return f"*(The rest was cut to keep this summary within {limit:,} characters.)*"


@dataclass(frozen=True)
class CappedSummary:
    text: str
    original_chars: int
    limit: int  # 0 이하면 꺼짐
    items_total: int  # 원래 요약의 항목(목록 줄) 수
    items_kept: int  # 남은 요약의 항목 수(잘린 조각 포함, 안내 줄 빼고)
    cut: str  # "none" 그대로 / "off" 상한 꺼짐 / "lines" 뒤 줄을 뺌 / "piece" 마지막 줄을 잘라 넣음 / "trim" 글 앞부분만

    def log_line(self, label: Optional[str]) -> str:
        head = f"{LOG_MARK} {label or '-'}"
        if self.cut == "off":
            return f"{head} · {self.original_chars:,}글자 (상한 꺼짐)"
        if self.cut == "none":
            return f"{head} · {self.original_chars:,}글자 그대로 (상한 {self.limit:,})"
        parts = [f"원래 {self.original_chars:,}글자 → {len(self.text):,}글자 (상한 {self.limit:,})"]
        if self.items_total:
            parts.append(f"항목 {self.items_total}개 중 {self.items_kept}개 남김")
        if self.cut == "piece":
            parts.append("마지막 줄을 낱말 사이에서 자름")
        elif self.cut == "trim":
            parts.append("안내 줄이 안 들어가 글 앞부분만 남김")
        elif not self.items_total:
            parts.append("뒤쪽 줄을 뺌")
        return f"{head} · {' · '.join(parts)}"


def _is_item(line: str) -> bool:
    return bool(summary_items(line))


def _finish(kept: list[str], left_out: int, limit: int) -> str:
    body = "\n".join(kept).rstrip()
    return f"{body}\n\n{note(left_out, limit)}"


def cap_summary(text: str, limit: Optional[int] = None) -> CappedSummary:
    """요약 글을 상한 이하로 줄여요(위 설명)."""
    limit = config.RESEARCH_SUMMARY_MAX_CHARS if limit is None else limit
    text = text or ""
    lines = text.splitlines()
    flags = [_is_item(line) for line in lines]
    total = sum(flags)

    def result(out: str, cut: str) -> CappedSummary:
        return CappedSummary(out, len(text), limit, total, len(summary_items(out)), cut)

    if limit <= 0:
        return result(text, "off")
    if len(text) <= limit:
        return result(text, "none")
    joined = "\n".join(lines)
    if len(joined) <= limit:  # 줄바꿈('\r\n' 등)만 '\n'으로 바꿔도 들어가면 그것만
        return result(joined, "lines")

    # 통째로 남길 줄 수 k: 남긴 줄 + 안내 줄이 상한 안인 가장 큰 k (남긴 줄에 글자가 있어야 해요)
    best = 0
    for k in range(len(lines) - 1, 0, -1):
        if "".join(lines[:k]).strip() and len(_finish(lines[:k], sum(flags[k:]), limit)) <= limit:
            best = k
            break
    kept = lines[:best]

    # 남긴 줄 뒤 첫 글 줄이 문단이면(아무것도 못 남겼으면 항목이어도) 남은 자리만큼 잘라 넣어요.
    nxt = next((i for i in range(best, len(lines)) if lines[i].strip()), None)
    if nxt is not None and (not flags[nxt] or not best):
        tail = note(sum(flags[nxt + 1:]), limit)
        prefix = "\n".join(kept).rstrip()
        if prefix:
            # 사이에 빈 줄이 있었으면 빈 줄 하나를 둬요(문단 사이).
            prefix += "\n\n" if nxt > 0 and not lines[nxt - 1].strip() else "\n"
        room = limit - len(prefix) - 2 - len(tail)
        if room >= MIN_PIECE_CHARS:
            return result(f"{prefix}{trim(lines[nxt], room)}\n\n{tail}", "piece")

    if best:
        return result(_finish(kept, sum(flags[best:]), limit), "lines")
    # 안내 줄조차 안 들어가면 글 앞부분만
    return result(trim(joined, limit), "trim")


def log_cap(capped: CappedSummary, label: Optional[str]) -> None:
    line = capped.log_line(label)
    if capped.cut in ("none", "off"):
        logger.info(line)
    else:
        logger.warning(line)
