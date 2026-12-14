"""AskNews 연결 (F036): 키가 있을 때만 AskNews 뉴스를 조사에 더하고, 없으면 건너뛰고 기록해요.

설계서 4장 표의 조사 줄은 'Keenable 검색이 기본. AskNews 등은 크레딧이 생기면'이에요. AskNews는 대회 협력
뉴스 검색이라 참가 봇에 무료 크레딧을 주기도 해요(키는 감독이 받아 GitHub Secrets에 넣어요).

하는 일 (봇 main.py run_research → bot/search_fallback.py research_with_fallback이 불러요):
- 조사 도구가 Keenable일 때, 검색어 AI가 검색어를 만든 뒤 AskNews 뉴스 검색을 한 번 해요. 검색어는 문제 제목이에요
  (템플릿 AskNews 조사도 제목을 그대로 넘겨요. AskNews는 문장으로 묻는 검색을 받아요). 한 문제에 한 번만 불러요
  (무료 쪽은 10초에 한 번 제한이 있다고 템플릿이 적어 둠. 봇은 문제를 하나씩 하고 사이에 AI 호출이 있어요).
- 기사마다 Keenable 결과와 같은 모양(제목·주소·설명·발행 날짜)으로 바꿔서, 검색 묶음 하나로 조사 글 끝에 붙여요:
  'Search query 5 of 5: AskNews news search: <제목>'. 그래서 날짜 줄(F026), 조사 글 길이 상한(F094), 날짜 요약(F026),
  공개 댓글 출처 목록(F095)이 그대로 작동해요. 상한(15,000글자)은 그대로라 예측 비용은 늘지 않아요(추정).
- 부르지 않는 경우(로그 '📰 AskNews (F036): <주소> · 건너뜀 · 까닭'):
  설정 꺼짐(bot/config.py ASKNEWS_ENABLED) / 채점(기준 날짜 있음, 9조: AskNews 결과는 기준 날짜로 거를 수 없어요,
  bot/leak_guard.py도 AskNews를 '날짜로 못 거르는 도구'로 봐요) / 키 없음.
  키: ASKNEWS_CLIENT_ID+ASKNEWS_SECRET(둘 다) 또는 ASKNEWS_API_KEY. 빈 글자는 없는 것(Actions는 없는 Secret을 빈 글자로 넘겨요).
  둘 다 있으면 템플릿(AskNewsSearcher)처럼 CLIENT_ID+SECRET을 써요.
- 오류·시간 초과(ASKNEWS_TIMEOUT_SECONDS)면 '· 오류 · 종류: 내용 · Keenable 결과만 씀' 한 줄을 남기고 계속해요.
  미래 엿보기 막기(LeakGuardError)는 넘기지 않고 그대로 멈춰요.
- 불렀으면 '· 결과 n개 · 검색어 '<제목>'' 한 줄. 쓸 결과(주소 있는 기사)가 0개면 묶음을 붙이지 않아요.

시험 실행 기록(latest.md)의 'AskNews (F036)' 칸(bot/run_report.py news_section)이 '📰' 줄을 모아요.
비용: AI 호출이 아니라서 AI 비용은 0이에요. AskNews 크레딧만 써요.
"""
from __future__ import annotations

import asyncio
import logging
import os
from typing import Any, Mapping, Optional

from asknews_sdk import AsyncAskNewsSDK

from bot import config
from bot.leak_guard import LeakGuardError
from bot.search_queries import error_text

logger = logging.getLogger(__name__)

MARK = "📰 AskNews (F036):"
GROUP_HEAD = "AskNews news search: "
LOG_QUERY_MAX_CHARS = 120

SKIP_OFF = "설정 꺼짐 (ASKNEWS_ENABLED)"
SKIP_BACKTEST = "채점이라 안 부름 (기준 날짜로 거를 수 없어서, 9조)"
SKIP_NO_KEY = "키 없음 (ASKNEWS_CLIENT_ID+ASKNEWS_SECRET 또는 ASKNEWS_API_KEY)"


def _value(env: Mapping[str, str], name: str) -> Optional[str]:
    value = (env.get(name) or "").strip()
    return value or None


def credentials(env: Optional[Mapping[str, str]] = None) -> Optional[dict[str, str]]:
    """AskNews 키. CLIENT_ID+SECRET이 둘 다 있으면 그것(템플릿처럼 먼저), 아니면 API_KEY, 없으면 None."""
    env = os.environ if env is None else env
    client_id = _value(env, "ASKNEWS_CLIENT_ID")
    secret = _value(env, "ASKNEWS_SECRET")
    if client_id and secret:
        return {"client_id": client_id, "client_secret": secret}
    api_key = _value(env, "ASKNEWS_API_KEY")
    if api_key:
        return {"api_key": api_key}
    return None


def _text(value: Any) -> str:
    return value.strip() if isinstance(value, str) else ""


def to_result(article: Any) -> Optional[dict[str, Any]]:
    """AskNews 기사 하나를 Keenable 결과 모양으로. 주소가 없으면 None(출처로 쓸 수 없어요)."""
    url = _text(getattr(article, "article_url", None))
    if not url:
        return None
    title = _text(getattr(article, "eng_title", None)) or _text(getattr(article, "title", None)) or url
    result: dict[str, Any] = {
        "title": title,
        "url": url,
        "description": _text(getattr(article, "summary", None)),
    }
    published = getattr(article, "pub_date", None)
    if published is not None:
        result["published_at"] = published.isoformat() if hasattr(published, "isoformat") else str(published)
    return result


def short(text: str, limit: int = LOG_QUERY_MAX_CHARS) -> str:
    """로그에 적는 검색어(한 줄, limit글자까지, 넘으면 끝에 '…')."""
    line = " ".join(str(text).split())
    return line if len(line) <= limit else line[: limit - 1].rstrip() + "…"


def _line(label: Optional[str], *parts: str) -> str:
    return " · ".join([f"{MARK} {label or '-'}", *parts])


async def search(query: str, keys: Mapping[str, str]) -> list[dict[str, Any]]:
    """AskNews 뉴스 검색 한 번. 기사들을 Keenable 결과 모양 목록으로(주소 없는 기사는 빼요)."""
    async with AsyncAskNewsSDK(
        client_id=keys.get("client_id"),
        client_secret=keys.get("client_secret"),
        api_key=keys.get("api_key"),
        scopes={"news"},
    ) as ask:
        response = await ask.news.search_news(
            query=query,
            n_articles=config.ASKNEWS_ARTICLES,
            return_type="dicts",
            strategy=config.ASKNEWS_STRATEGY,
        )
    articles = getattr(response, "as_dicts", None) or []
    return [result for result in (to_result(article) for article in articles) if result is not None]


async def news_group(question, *, label: Optional[str], cutoff) -> Optional[tuple[str, list[dict[str, Any]]]]:
    """문제 하나의 AskNews 검색 묶음 (머리 글, 결과 목록). 부르지 않았거나 오류이거나 결과가 0개면 None.
    어느 경우든 로그 '📰' 한 줄을 남겨요(위 설명)."""
    if not config.ASKNEWS_ENABLED:
        logger.info(_line(label, "건너뜀", SKIP_OFF))
        return None
    if cutoff is not None:
        logger.info(_line(label, "건너뜀", SKIP_BACKTEST))
        return None
    keys = credentials()
    if keys is None:
        logger.info(_line(label, "건너뜀", SKIP_NO_KEY))
        return None
    query = " ".join(str(question.question_text).split())
    try:
        results = await asyncio.wait_for(search(query, keys), timeout=config.ASKNEWS_TIMEOUT_SECONDS)
    except LeakGuardError:
        raise
    except Exception as error:
        logger.warning(_line(label, "오류", error_text(error), "Keenable 결과만 씀"))
        return None
    logger.info(_line(label, f"결과 {len(results)}개", f"검색어 '{short(query)}'"))
    if not results:
        return None
    return (f"{GROUP_HEAD}{query}", results)


class NewsSearch:
    """봇이 research_with_fallback에 넘기는 AskNews 묶음 만들기(채점 기준 날짜를 들고 있어요)."""

    def __init__(self, cutoff=None) -> None:
        self.cutoff = cutoff

    async def __call__(self, question, label: Optional[str]):
        return await news_group(question, label=label, cutoff=self.cutoff)
