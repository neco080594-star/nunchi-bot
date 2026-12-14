"""검색이 실패하면 AI 단독 조사로 넘어가기 (F029).

조사 도구가 Keenable 검색(F025)일 때 봇(main.py run_research)이 이 모듈로 조사해요.

전에는 검색어 AI가 실패하거나 Keenable이 오류(인터넷 끊김, 429, 시간 초과, 이상한 응답)를 내면 조사 단계가
통째로 멈춰서, 그 문제는 예측 없이 '실패'로 끝났어요. 결과가 모두 0개면 예측 AI는 '결과 없음' 글만 읽었어요.

하는 일:
1. 검색어 AI(query_writer)로 검색어를 받아요(F024). 실패하면 → 4.
2. 검색어마다 검색해요(bot/search_queries.py search_all). 검색어 하나가 오류여도 남은 검색어는 계속해요.
3. 쓸 만한 결과가 하나라도 있으면 그 조사 글을 그대로 써요(오류난 검색어만 빠짐). 없으면(모두 오류, 모두 0개,
   섞임) → 4.
4. 검색 없는 AI(자리 이름 fallback_researcher, Claude면 Sonnet)가 템플릿 조사 부탁 글로 조사해요.
   F025 전 조사(검색 없는 Sonnet)와 같은 방식이에요. 조사 글 맨 위에 '[Search fallback] …' 한 줄을 붙여서
   예측 AI와 공개 댓글이 검색 없는 조사인 줄 알아요(10조: 봇이 실제로 한 것만).
   로그 '🛟 AI 단독 조사: <주소> · 까닭: … · 조사 글 n글자' 한 줄. 이 AI도 실패하면
   '🛟 AI 단독 조사 실패: …' 한 줄을 남기고 오류를 그대로 올려요(그 문제는 전처럼 실패).

미래 엿보기 막기(LeakGuardError)는 넘기지 않고 그대로 멈춰요. 채점이면 대신 쓸 AI도 검색 없는 AI인지
봇이 검색 전에 봐요(main.py, bot/leak_guard.py check_researcher_allowed).

비용: 검색이 잘 되면 0. 넘어가면 Sonnet 한 번(문제 덩어리 부탁 글, 답 약 1,000~2,000토큰), 문제당 약 0.01~0.03달러(추정).
예측 5번이 읽는 조사 글은 검색 글(상한 15,000글자)보다 보통 짧아서 그만큼은 덜 들어요(추정).
시험 실행 기록(latest.md)의 '검색 실패 (F029)' 칸(bot/run_report.py)이 '🛟' 줄을 모아요.
"""
from __future__ import annotations

import logging
from collections import Counter
from dataclasses import dataclass

from bot.leak_guard import LeakGuardError
from bot.search_queries import SearchRun, error_text, make_search_queries, search_all

logger = logging.getLogger(__name__)

NOTE_HEAD = "[Search fallback]"
FALLBACK_MARK = "🛟 AI 단독 조사:"
FALLBACK_FAILED_MARK = "🛟 AI 단독 조사 실패:"
QUERY_WRITER_FAILED_MARK = "⚠️ 검색어 AI 실패:"


@dataclass(frozen=True)
class Reason:
    """검색으로 조사하지 못한 까닭. en은 조사 글 맨 위 안내(예측 AI와 공개 댓글), ko는 로그."""

    en: str
    ko: str


def _error_kinds(errors) -> str:
    counted = Counter(type(error).__name__ for error in errors)
    return "·".join(f"{name} {n}번" for name, n in counted.most_common())


def reason_for_run(run: SearchRun) -> Reason:
    """쓸 만한 결과가 없는 검색(run.usable이 거짓)의 까닭."""
    failed = run.failed
    empty = len(run.counts) - failed
    total = len(run.counts)
    kinds = _error_kinds(run.errors[i] for i in sorted(run.errors))
    if empty == 0:
        en = "the only search failed with an error" if total == 1 else f"all {total} searches failed with errors"
        return Reason(en, f"검색어 {total}개 모두 오류 ({kinds})")
    if failed == 0:
        en = "the only search found no results" if total == 1 else f"all {total} searches found no results"
        return Reason(en, f"검색어 {total}개 모두 결과 0개")
    searches = "1 search failed with an error" if failed == 1 else f"{failed} searches failed with errors"
    return Reason(
        f"{searches} and {empty} found no results",
        f"검색어 {total}개 중 오류 {failed}개·결과 0개 {empty}개 ({kinds})",
    )


def reason_for_query_writer(error: BaseException) -> Reason:
    return Reason("the search query writer failed", f"검색어 AI 실패 ({type(error).__name__})")


def fallback_note(reason_en: str) -> str:
    """AI 단독 조사 글 맨 위에 붙이는 안내 한 줄(영어, 부탁 글이 영어라서)."""
    return (
        f"{NOTE_HEAD} Web search did not work for this question ({reason_en}). "
        "The research below was written by an AI from its own knowledge, without searching the web, "
        "so it may be out of date and miss recent news."
    )


def fallback_line(label: str | None, reason_ko: str, chars: int) -> str:
    """AI 단독 조사로 넘어간 문제의 로그 한 줄. bot/run_report.py가 같은 모양을 읽어요."""
    return f"{FALLBACK_MARK} {label or '-'} · 까닭: {reason_ko} · 조사 글 {chars:,}글자"


async def research_alone(fallback_llm, prompt: str, reason: Reason, label: str | None) -> str:
    """검색 없는 AI가 조사해요. 글 맨 위에 안내 한 줄. 이 AI도 실패하면 로그 한 줄을 남기고 오류를 올려요."""
    try:
        text = await fallback_llm.invoke(prompt)
    except Exception as error:
        logger.error(f"{FALLBACK_FAILED_MARK} {label or '-'} · 까닭: {reason.ko} · {error_text(error)}")
        raise
    research = f"{fallback_note(reason.en)}\n\n{text}"
    logger.warning(fallback_line(label, reason.ko, len(research)))
    return research


async def research_with_fallback(question, *, searcher, query_writer, fallback_llm, prompt, label, today, news=None) -> str:
    """검색으로 조사하고, 안 되면 검색 없는 AI가 조사해요(위 설명 1~4). prompt는 템플릿 조사 부탁 글이에요.

    news(F036, bot/asknews_news.py NewsSearch): 검색 뒤에 불러서 (머리 글, 결과 목록) 묶음 또는 None을 받아요.
    묶음이 있으면 조사 글 끝에 붙고, 검색어가 모두 실패해도 그 결과가 있으면 AI 단독 조사로 넘어가지 않아요.
    검색어 AI가 실패하면(1번) 부르지 않아요.
    """
    try:
        queries = await make_search_queries(question, query_writer)
    except LeakGuardError:
        raise
    except Exception as error:
        logger.warning(f"{QUERY_WRITER_FAILED_MARK} {label or '-'} · {error_text(error)}")
        return await research_alone(fallback_llm, prompt, reason_for_query_writer(error), label)
    extra = []
    if news is not None:
        group = await news(question, label)
        if group is not None:
            extra.append(group)
    run = await search_all(searcher, queries, label=label, today=today, extra_groups=extra)
    if run.usable:
        return run.text
    return await research_alone(fallback_llm, prompt, reason_for_run(run), label)
