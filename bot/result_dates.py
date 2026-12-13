"""검색 결과에 날짜 붙이기 (F026).

F025 뒤 봇은 Keenable 검색 결과(제목·주소·설명)를 읽고 예측해요. 그런데 결과마다 언제 글인지가 조사 글에
없었어요. Keenable은 결과마다 발행 날짜(published_at)와 가져온 날짜(acquired_at)를 주는데(12-13에 실제 결과
50개를 받아 보니 발행 날짜 32개, 가져온 날짜 48개, 둘 다 없음 2개), 템플릿 글 모양(format_result)이 그 칸을
버려서 예측 AI는 3개월 전 기사와 어제 기사를 구별할 수 없었어요.

그래서 결과마다 주소 줄 바로 아래에 날짜 줄 하나를 넣어요(bot/research_budget.py render):

    1. 제목
       https://주소
       Published: 2026-10-28 (46 days before today)
       설명 …

날짜 줄 모양 (today는 부탁 글의 'Today is'와 같은 날, bot/leak_guard.py prompt_now. 채점이면 기준 날짜):
- 발행 날짜 있음: 'Published: 2026-10-28 (46 days before today)'
  고친 날짜가 더 늦으면 뒤에 ', updated 2026-11-02 (41 days before today)'
- 발행 날짜 없고 고친 날짜만: 'Published: not given; updated 2026-11-02 (41 days before today)'
- 발행·고친 날짜 없고 가져온 날짜만: 'Published: not given; page fetched 2026-12-03 (10 days before today)'
  (가져온 날짜는 '그때 그 쪽 내용'이라는 뜻이지 글이 쓰인 날이 아니에요)
- 아무 날짜도 없음: 'Published: not given; no date'
- 날짜만 적고(시각 없음) 시간대가 없으면 그 날짜 그대로, 시간대가 있으면 UTC 날짜로 바꿔요.
  읽을 수 없는 값은 없는 것으로 봐요. 날짜 칸 이름은 bot/leak_guard.py와 같은 목록이에요.

조사 요약(bot/dated_summary.py)과 공개 해설 댓글의 출처 목록(bot/comment.py)은 이 줄을 다시 읽어요
(parse_date_line). 새 정보를 넣지 않고 검색 도구가 준 날짜를 옮기기만 해요(9조). 채점이면 기준 날짜 뒤 결과는
이미 빠져 있어요(bot/leak_guard.py).
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date, datetime, timezone
from email.utils import parsedate_to_datetime
from typing import Any, Optional

# 날짜 칸 이름 (bot/leak_guard.py와 같아요. leak_guard는 Keenable 검색기를 불러와서 여기서는 글자로 둬요.
# tests/test_result_dates.py가 두 목록이 같은지 지켜요)
PUBLISHED_KEYS = ("published_at", "published_date", "publishedDate", "publishedAt",
                  "datePublished", "pub_date", "published", "date")
UPDATED_KEYS = ("updated_at", "updatedAt", "modified_at", "dateModified", "last_modified",
                "lastModified", "updated")
FETCHED_KEYS = ("acquired_at", "crawled_at", "fetched_at", "retrieved_at")

DATE_LINE_HEAD = "Published:"
DATE_MARK = "🗓️"


@dataclass(frozen=True)
class ResultDates:
    """결과 하나의 날짜들(UTC 날짜). 없으면 None."""

    published: Optional[date] = None
    updated: Optional[date] = None
    fetched: Optional[date] = None

    @property
    def main(self) -> Optional[date]:
        """이 결과를 대표하는 날짜: 발행 → 고친 → 가져온 날짜 차례."""
        return self.published or self.updated or self.fetched

    @property
    def tag(self) -> Optional[str]:
        """요약·댓글에 붙이는 짧은 날짜 표시. 발행 '2026-10-28', 고친 'updated 2026-11-02',
        가져온 'fetched 2026-12-03', 없으면 None."""
        if self.published:
            return self.published.isoformat()
        if self.updated:
            return f"updated {self.updated.isoformat()}"
        if self.fetched:
            return f"fetched {self.fetched.isoformat()}"
        return None

    @property
    def newest_first_key(self) -> tuple[int, date]:
        """새것부터 늘어놓을 때 쓰는 열쇠(큰 것이 앞). 발행·고친 날짜가 있는 결과가 먼저이고, 가져온 날짜만 있는
        결과는 그 뒤예요(가져온 날짜는 글이 쓰인 날이 아니라서 '새 소식'으로 앞에 두지 않아요)."""
        if self.published or self.updated:
            return (1, self.published or self.updated)
        return (0, self.fetched or date.min)

    def allowed_tags(self) -> set[tuple[str, str]]:
        """요약 항목이 이 결과를 쓸 때 맞는 날짜 표시들 (종류, 날짜). 종류 ''는 날짜만 적은 것."""
        tags: set[tuple[str, str]] = set()
        if self.published:
            tags.add(("", self.published.isoformat()))
        if self.updated:
            tags.add(("updated", self.updated.isoformat()))
            if not self.published:
                tags.add(("", self.updated.isoformat()))
        if self.fetched and not self.published and not self.updated:
            tags.add(("fetched", self.fetched.isoformat()))
        return tags


# ---- 날짜 읽기 ----------------------------------------------------------------------------------


def _blank(value: Any) -> bool:
    return value is None or (isinstance(value, str) and not value.strip())


def read_date(value: Any) -> Optional[date]:
    """날짜 값을 UTC 날짜로. 못 읽으면 None."""
    if _blank(value):
        return None
    if isinstance(value, datetime):
        moment = value
    elif isinstance(value, date):
        return value
    elif isinstance(value, str):
        text = value.strip()
        try:
            return date.fromisoformat(text)
        except ValueError:
            pass
        try:
            moment = datetime.fromisoformat(text.replace("Z", "+00:00"))
        except ValueError:
            try:
                moment = parsedate_to_datetime(text)
            except (TypeError, ValueError, IndexError):
                return None
    else:
        return None
    if moment.tzinfo is None or moment.utcoffset() is None:
        return moment.date()
    return moment.astimezone(timezone.utc).date()


def _latest(item: dict, keys: tuple[str, ...]) -> Optional[date]:
    days = [read_date(item.get(key)) for key in keys]
    days = [d for d in days if d is not None]
    return max(days) if days else None


def result_dates(item: dict) -> ResultDates:
    """검색 결과 하나의 날짜들. 고친 날짜는 발행 날짜보다 늦을 때만 남겨요."""
    published = _latest(item, PUBLISHED_KEYS)
    updated = _latest(item, UPDATED_KEYS)
    if published and updated and updated <= published:
        updated = None
    return ResultDates(published, updated, _latest(item, FETCHED_KEYS))


def _today(today: Any) -> Optional[date]:
    if today is None:
        return None
    if isinstance(today, datetime):
        return read_date(today if today.tzinfo else today.replace(tzinfo=timezone.utc))
    return read_date(today)


def relative(day: date, today: Optional[date]) -> str:
    """'(46 days before today)'. today가 없으면 빈 글자."""
    if today is None:
        return ""
    gap = (today - day).days
    if gap == 0:
        return " (today)"
    if gap == 1:
        return " (1 day before today)"
    if gap > 1:
        return f" ({gap:,} days before today)"
    if gap == -1:
        return " (1 day after today)"
    return f" ({-gap:,} days after today)"


# ---- 날짜 줄 ------------------------------------------------------------------------------------


def date_line(item: dict, today: Any = None) -> str:
    """결과 하나의 날짜 줄(줄 앞 빈칸 없이). 위 설명의 모양 그대로예요."""
    dates = result_dates(item)
    now = _today(today)
    if dates.published:
        line = f"{DATE_LINE_HEAD} {dates.published.isoformat()}{relative(dates.published, now)}"
        if dates.updated:
            line += f", updated {dates.updated.isoformat()}{relative(dates.updated, now)}"
        return line
    if dates.updated:
        return f"{DATE_LINE_HEAD} not given; updated {dates.updated.isoformat()}{relative(dates.updated, now)}"
    if dates.fetched:
        return f"{DATE_LINE_HEAD} not given; page fetched {dates.fetched.isoformat()}{relative(dates.fetched, now)}"
    return f"{DATE_LINE_HEAD} not given; no date"


_REL = r"(?: \((?:today|[\d,]+ days? (?:before|after) today)\))?"
_DAY = r"(\d{4}-\d{2}-\d{2})"
_LINE_PATTERNS = (
    (re.compile(rf"^{DATE_LINE_HEAD} {_DAY}{_REL}(?:, updated {_DAY}{_REL})?$"), ("published", "updated")),
    (re.compile(rf"^{DATE_LINE_HEAD} not given; updated {_DAY}{_REL}$"), ("updated",)),
    (re.compile(rf"^{DATE_LINE_HEAD} not given; page fetched {_DAY}{_REL}$"), ("fetched",)),
    (re.compile(rf"^{DATE_LINE_HEAD} not given; no date$"), ()),
)


def parse_date_line(line: str) -> Optional[ResultDates]:
    """date_line이 만든 줄(줄 앞 빈칸은 있어도 됨)을 다시 읽어요. 날짜 줄이 아니면 None."""
    text = line.strip()
    for pattern, names in _LINE_PATTERNS:
        found = pattern.match(text)
        if found:
            values = {name: date.fromisoformat(v) for name, v in zip(names, found.groups()) if v}
            return ResultDates(**values)
    return None
