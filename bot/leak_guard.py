"""미래 엿보기 방지 (F017).

과거 문제로 채점할 때 봇이 그 문제 마감 뒤의 자료를 보면 점수가 부풀어요(CLAUDE.md 9조, 설계서 5장).
그래서 조사 단계에 문제마다 '기준 날짜'를 넘기고, 그 뒤 날짜의 자료를 빼요.

- 기준 날짜는 문제 객체의 custom_metadata["research_cutoff"]에 글자(UTC)로 붙여요.
  채점 실행기(backtest/run.py)가 붙이고, 실전(열린 문제)에는 붙이지 않아요.
- 자료의 날짜 = 발행 날짜. 발행 날짜가 없으면 검색 도구가 그 쪽을 가져온 날짜(그때의 내용이라서).
  고친 날짜가 더 늦으면 고친 날짜.
- 그 날짜가 기준 날짜보다 늦으면 빼요. 날짜가 없거나 읽을 수 없으면 빼요(빼는 쪽이 안전).
- 시간대가 없는 시각은 세계에서 가장 늦은 곳(UTC-12) 시각으로 봐요. 날짜만 있으면 그날이
  가장 늦게 끝나는 때(다음 날 12:00 UTC)로 봐요.
- 기준 날짜가 있는데 날짜로 거를 수 없는 조사 도구(AskNews, smart-searcher, 검색하는 AI)면 멈춰요.
  설계서 5장: '날짜 제한이 안 되는 검색 도구면 그 도구는 채점에서 빼요.'
- 예측 부탁 글의 '오늘'(F088)도 기준 날짜 바로 앞 순간의 날짜예요(prompt_today). 실전은 진짜 오늘.
- 한계: 발행 뒤 내용을 고치고 고친 날짜를 안 적은 쪽(실시간 기사 등)은 거를 수 없어요.
  AI가 학습으로 이미 아는 결과도 거를 수 없어요(채점 결과표에 적어요).
"""
from __future__ import annotations

import logging
import re
from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta, timezone
from email.utils import parsedate_to_datetime
from typing import Any

from integrations.keenable_searcher import KeenableSearcher

logger = logging.getLogger(__name__)

CUTOFF_KEY = "research_cutoff"

# 검색 결과에서 읽는 날짜 칸 이름 (검색 도구마다 이름이 달라요)
PUBLISHED_KEYS = ("published_at", "published_date", "publishedDate", "publishedAt",
                  "datePublished", "pub_date", "published", "date")
UPDATED_KEYS = ("updated_at", "updatedAt", "modified_at", "dateModified", "last_modified",
                "lastModified", "updated")
FETCHED_KEYS = ("acquired_at", "crawled_at", "fetched_at", "retrieved_at")

# 시간대가 없으면 가장 늦은 곳(UTC-12)으로 봐요: 그곳 시각 + 12시간 = UTC
_LATEST_OFFSET = timedelta(hours=12)

# 날짜로 거를 수 없는 조사 도구를 알아보는 이름 조각과 AI 설정 칸
_SEARCH_NAME_PARTS = {"search", "searcher", "online", "sonar", "perplexity", "asknews", "exa"}
_SEARCH_SETTINGS = ("tools", "web_search_options", "plugins")


class LeakGuardError(RuntimeError):
    """채점 중에 마감 뒤 자료가 들어갈 수 있어서 조사를 멈췄어요."""


# ---- 날짜 읽기 --------------------------------------------------------------------------


def _blank(value: Any) -> bool:
    return value is None or (isinstance(value, str) and not value.strip())


def _parse_time(value: Any, *, exact: bool) -> datetime:
    """날짜 값을 UTC 시각으로 읽어요. 못 읽으면 ValueError.

    exact=True(기준 날짜)면 시간대까지 있는 정확한 시각만 받아요.
    exact=False(자료 날짜)면 날짜만·시간대 없는 값을 가장 늦은 경우로 읽어요.
    """
    if isinstance(value, datetime):
        moment = value
    elif isinstance(value, date):
        if exact:
            raise ValueError(f"기준 날짜는 시간대까지 있는 정확한 시각이어야 해요: {value!r}")
        return datetime.combine(value + timedelta(days=1), time(), timezone.utc) + _LATEST_OFFSET
    elif isinstance(value, str) and value.strip():
        text = value.strip()
        try:  # 날짜만 (2026-11-30, 20261130, 2026-W48-1)
            day = date.fromisoformat(text)
        except ValueError:
            day = None
        if day is not None:
            return _parse_time(day, exact=exact)
        try:
            moment = datetime.fromisoformat(text.replace("Z", "+00:00"))
        except ValueError:
            try:
                moment = parsedate_to_datetime(text)
            except (TypeError, ValueError, IndexError):
                raise ValueError(f"날짜를 읽을 수 없어요: {value!r}") from None
    else:
        raise ValueError(f"날짜를 읽을 수 없어요: {value!r}")

    if moment.tzinfo is None or moment.utcoffset() is None:
        if exact:
            raise ValueError(f"기준 날짜에 시간대가 없어요: {value!r}")
        return moment.replace(tzinfo=timezone.utc) + _LATEST_OFFSET
    return moment.astimezone(timezone.utc)


def parse_cutoff(value: Any) -> datetime:
    """기준 날짜를 읽어요. 시간대까지 있는 정확한 시각만 받아요."""
    return _parse_time(value, exact=True)


def _latest(item: dict, keys: tuple[str, ...]) -> datetime | None:
    times = [_parse_time(item[key], exact=False) for key in keys if not _blank(item.get(key))]
    return max(times) if times else None


def content_time(item: dict) -> datetime | None:
    """자료 내용이 언제 것인지(UTC). 날짜가 없거나 하나라도 못 읽으면 None(날짜 모름)."""
    try:
        published = _latest(item, PUBLISHED_KEYS)
        updated = _latest(item, UPDATED_KEYS)
        fetched = _latest(item, FETCHED_KEYS)
    except ValueError:
        return None
    base = published if published is not None else fetched
    times = [t for t in (base, updated) if t is not None]
    return max(times) if times else None


# ---- 거르기 -----------------------------------------------------------------------------


@dataclass
class CutoffFilter:
    cutoff: datetime
    kept: list = field(default_factory=list)
    dropped_late: list = field(default_factory=list)
    dropped_undated: list = field(default_factory=list)

    @property
    def total(self) -> int:
        return len(self.kept) + len(self.dropped_late) + len(self.dropped_undated)

    def summary_line(self) -> str:
        return (
            f"기준 날짜 {self.cutoff:%Y-%m-%d %H:%M} UTC: 검색 결과 {self.total}개 중 {len(self.kept)}개 남김 "
            f"(기준 날짜 뒤 {len(self.dropped_late)}개, 날짜 모름 {len(self.dropped_undated)}개 뺌)"
        )


def filter_before_cutoff(items: list[dict], cutoff: Any) -> CutoffFilter:
    """기준 날짜 뒤 자료와 날짜 모르는 자료를 빼요. 순서는 그대로, 받은 목록은 안 바꿔요."""
    result = CutoffFilter(cutoff=parse_cutoff(cutoff))
    for item in items:
        moment = content_time(item)
        if moment is None:
            result.dropped_undated.append(item)
        elif moment > result.cutoff:
            result.dropped_late.append(item)
        else:
            result.kept.append(item)
    return result


class CutoffKeenableSearcher(KeenableSearcher):
    """기준 날짜 뒤 결과를 빼는 Keenable 검색. 글 모양은 템플릿 검색과 같아요."""

    def __init__(self, cutoff: Any, **kwargs) -> None:
        super().__init__(**kwargs)
        self.cutoff = parse_cutoff(cutoff)
        self.last_filter: CutoffFilter | None = None

    def _search(self, query: str) -> list[dict[str, Any]]:
        self.last_filter = filter_before_cutoff(super()._search(query), self.cutoff)
        logger.info(f"미래 엿보기 방지: {self.last_filter.summary_line()}")
        return self.last_filter.kept


# ---- 문제에 기준 날짜 붙이기 -----------------------------------------------------------------


def set_research_cutoff(question, cutoff: Any) -> datetime:
    """문제 객체에 기준 날짜를 붙여요. 보고서 저장(JSON)이 깨지지 않게 글자로 넣어요."""
    moment = parse_cutoff(cutoff)
    question.custom_metadata[CUTOFF_KEY] = moment.strftime("%Y-%m-%dT%H:%M:%S.%fZ")
    return moment


def research_cutoff_for(question) -> datetime | None:
    """이 문제의 기준 날짜. 없으면 None(실전). 닫힌 문제인데 없으면 멈춰요."""
    value = (question.custom_metadata or {}).get(CUTOFF_KEY)
    if value is not None:
        return parse_cutoff(value)
    state = getattr(getattr(question, "state", None), "value", None)
    if state in ("closed", "resolved"):
        raise LeakGuardError(
            f"닫힌 문제({question.page_url})를 기준 날짜 없이 조사하지 않아요. "
            "채점은 backtest/run.py로 돌려요."
        )
    return None


def prompt_now(question) -> datetime:
    """부탁 글이 보는 '지금'(UTC, F022). '오늘'과 '마감까지 남은 기간'이 모두 이 순간에서 나와요.

    기준 날짜가 있으면(채점) 기준 날짜 바로 앞 순간이에요. 예측은 마감 전에 하는 거라서요.
    기준 날짜가 없으면(실전) 진짜 지금이에요. 닫힌 문제라도 멈추지 않아요
    (실전 조건부 문제의 부모 문제는 닫혀 있을 수 있어요. 닫힌 문제 막기는 조사 단계가 해요).
    """
    value = (question.custom_metadata or {}).get(CUTOFF_KEY)
    if value is None:
        return datetime.now(timezone.utc)
    return parse_cutoff(value) - timedelta(microseconds=1)


def prompt_today(question) -> str:
    """예측 부탁 글의 '오늘'(YYYY-MM-DD, F088) = prompt_now의 날짜(UTC).

    기준 날짜가 자정 딱(00:00 UTC)이면 전날이에요. 진짜 오늘이 들어가면 봇이 '마감이 지났는데 소식이
    없으니 아니오'처럼 풀 수 있어요(9조).
    실전은 진짜 오늘이에요. 템플릿은 이 컴퓨터 시각의 날짜였는데, GitHub Actions 컴퓨터 시각이 UTC라
    같은 값이에요. 남은 기간(F022)과 어긋나지 않게 UTC로 맞췄어요.
    """
    return prompt_now(question).strftime("%Y-%m-%d")


# ---- 조사 도구 검사 --------------------------------------------------------------------------


def check_researcher_allowed(researcher) -> None:
    """기준 날짜가 있을 때 쓸 수 있는 조사 도구인지 봐요. 날짜로 거를 수 없으면 LeakGuardError.

    되는 것: keenable(날짜로 걸러요), 조사 없음, 검색 없이 기억만 쓰는 AI.
    """
    settings = getattr(researcher, "litellm_kwargs", None) or {}
    name = getattr(researcher, "model", researcher)
    name = "" if name is None else str(name)
    parts = set(re.split(r"[/\-_:.]+", name.lower()))
    extra = settings.get("extra_body") if isinstance(settings.get("extra_body"), dict) else {}
    search_settings = [key for key in _SEARCH_SETTINGS if settings.get(key) or extra.get(key)]
    if parts & _SEARCH_NAME_PARTS or search_settings:
        raise LeakGuardError(
            f"조사 도구 {name!r}는 날짜로 거를 수 없어서 채점에 쓰지 않아요 (설계서 5장). "
            "keenable이나 검색 없는 AI를 써요."
        )
