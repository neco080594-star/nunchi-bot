"""검색어 만들기 (F024): 문제마다 검색어 3~5개.

템플릿의 Keenable 조사는 문제 제목 한 줄을 그대로 검색어로 써요. 제목은 'Will ... before January 1, 2030?'
같은 긴 질문이라 뉴스 검색에 잘 안 맞고, 한 가지 각도만 봐요. 설계서 4장 '조사'의 첫 단계는 '검색어를 만들고'예요.

하는 일:
- search_query_prompt: AI에게 줄 부탁 글. 문제 덩어리(F021), 남은 기간(F022), '아직 안 끝났음'(F023)을
  그대로 넣고, 여러 각도(최신 소식, 해결 기준이 말하는 출처·자료, 해결 전 예정된 일, 비슷한 일의 과거 빈도)로
  짧은 검색어를 'Query: '로 시작하는 줄에 쓰게 해요.
- parse_search_queries: 답에서 'Query:' 줄만 검색어로 받아요(번호·글머리표·굵은 글씨·대소문자 허용).
  앞뒤 따옴표 한 쌍과 겹친 빈칸을 정리하고, 빈 것·너무 긴 것(설명 글)은 버리고, 같은 검색어는 처음 것만.
- make_search_queries: 3개 이상이면 앞에서 5개까지. 모자라면 한 번 더 묻고(설정), 그래도 모자라면 멈춰요.
  검색어 AI가 실패하거나 검색 결과가 하나도 없으면 AI 단독 조사로 넘어가요(F029, bot/search_fallback.py).
- search_all (F029): 검색어마다 차례로 검색하고, 오류가 난 검색어는 '×'로 적고 남은 검색어를 계속해요.
  성공한 검색어만으로 조사 글을 만들고, 쓸 만한 결과가 있는지(usable)를 함께 돌려줘요.
  검색어마다 '⚠️ 검색 오류: <문제 주소> · 검색어 2/4 '검색어' · 오류 종류: 내용' 로그를 남겨요.
  미래 엿보기 막기(LeakGuardError)는 넘기지 않고 그대로 멈춰요.
- search_each: search_all의 조사 글만 돌려줘요. 모든 검색어가 오류면 SearchFailed.
  검색어마다 차례로 검색하고 'Search query n of N: ...' 머리를 붙여 이어요.
  한꺼번에 보내지 않고 차례로 보내요(키 없는 검색이라 너무 몰아서 묻지 않게요).
  끝에 로그 한 줄 '🔎 검색 결과 수: <문제 주소> · 검색어 n개 · 결과 m개 (검색어별)'을 남겨요(F025).
  시험 실행 기록(latest.md)의 '검색' 칸(bot/run_report.py)이 이 줄을 모아요.
  이은 글은 상한(RESEARCH_MAX_CHARS) 이하로 맞춰요(F094, bot/research_budget.py). 예측 5번이 이 글을 읽어서
  검색 원문을 다 넣으면 문제당 비용이 5배가 됐어요.

봇(main.py)은 조사 도구가 keenable일 때만 이걸 써요. Claude 설정의 조사 도구가 keenable이에요(F025).

미래 엿보기(9조): 부탁 글에는 정답·실제 해결 시각이 없어요. '오늘'은 채점이면 기준 날짜 바로 앞이에요.
AI가 결과를 기억해 검색어에 담을 수는 있지만, 검색 결과 자체는 기준 날짜로 걸러져요(leak_guard).

설정값(3, 5, 150자, 2번)은 bot/config.py에 있어요. 글은 영어예요(부탁 글 전체가 영어).
"""
from __future__ import annotations

import logging
import re
from dataclasses import dataclass, field

from bot import config
from bot.leak_guard import LeakGuardError
from bot.question_context import NOT_RESOLVED_CORE, question_context, time_left_context
from bot.research_budget import fit_research

logger = logging.getLogger(__name__)

# 가짜 AI(bot/fake_llm.py)가 이 부탁을 알아보는 첫 줄이기도 해요.
PROMPT_FIRST_LINE = "You write web search queries for a superforecaster's research assistant."
_PROMPT_SECOND_LINE = "The research assistant will run each query on a news search engine and report what it finds."
_ANGLES = (
    "Cover different angles, for example:\n"
    "- the latest news about the main subject of the question\n"
    "- the source or data that the resolution criteria say will decide the outcome\n"
    "- scheduled events or deadlines before the resolution date\n"
    "- how often similar things have happened before"
)
_STYLE = (
    "Make each query short (about 3 to 12 words) and specific, the way a person types into a search engine, "
    "with names, places and dates where they help. Do not use quotation marks or search operators.\n"
    "Do not put an answer or an assumed outcome in a query."
)
_FORMAT = 'Write each query on its own line, starting with "Query: ". Write nothing else.'

# 줄 앞 글머리표·번호: '-', '*', '•', '·', '1.', '2)', '(3)'
_BULLET = re.compile(r"^(?:[-*•·]+|\d+[.)]|\(\d+\))\s*")
# 'Query:', 'query 3:', '**Query:**' (굵은 글씨 별표·밑줄 허용)
_QUERY_MARK = re.compile(r"^[*_]*\s*query\s*\d*\s*[*_]*\s*:\s*[*_]*\s*", re.IGNORECASE)
# 앞뒤를 감싼 따옴표 한 쌍
_QUOTE_PAIRS = (('"', '"'), ("'", "'"), ("“", "”"), ("‘", "’"), ("`", "`"))


class SearchQueryError(RuntimeError):
    """AI가 쓸 만한 검색어를 정해진 개수만큼 주지 않았어요."""


class SearchFailed(RuntimeError):
    """모든 검색어가 오류로 끝났어요(F029). 첫 오류가 __cause__예요."""


def search_query_prompt(question) -> str:
    """검색어를 부탁하는 글. 개수는 config에서 읽어요."""
    count = f"Write between {config.SEARCH_QUERIES_MIN} and {config.SEARCH_QUERIES_MAX} search queries"
    return "\n".join(
        [
            PROMPT_FIRST_LINE,
            _PROMPT_SECOND_LINE,
            "",
            question_context(question),
            "",
            time_left_context(question),
            "",
            NOT_RESOLVED_CORE,
            "",
            f"{count} that would find the most useful information for forecasting this question.",
            _ANGLES,
            _STYLE,
            "",
            _FORMAT,
        ]
    )


def _unwrap(text: str) -> str:
    """앞뒤를 감싼 따옴표 한 쌍을 벗겨요. 짝이 안 맞으면 그대로."""
    for left, right in _QUOTE_PAIRS:
        if len(text) >= 2 and text.startswith(left) and text.endswith(right):
            return text[len(left) : -len(right)].strip()
    return text


def parse_search_queries(text: str) -> list[str]:
    """AI 답에서 검색어만 꺼내요. 순서는 답 그대로, 같은 검색어(대소문자·빈칸 무시)는 처음 것만."""
    queries: list[str] = []
    seen: set[str] = set()
    for raw in (text or "").splitlines():
        line = _BULLET.sub("", raw.strip())
        mark = _QUERY_MARK.match(line)
        if mark is None:
            continue
        query = " ".join(_unwrap(line[mark.end() :].strip()).split())
        if not query or len(query) > config.SEARCH_QUERY_MAX_CHARS:
            continue
        key = query.casefold()
        if key in seen:
            continue
        seen.add(key)
        queries.append(query)
    return queries


async def make_search_queries(question, llm) -> list[str]:
    """AI(llm)에게 검색어를 받아요. MIN개 이상이면 앞에서 MAX개까지. 끝내 모자라면 SearchQueryError."""
    prompt = search_query_prompt(question)
    attempts = max(1, config.SEARCH_QUERY_ATTEMPTS)
    found: list[str] = []
    for attempt in range(1, attempts + 1):
        answer = await llm.invoke(prompt)
        found = parse_search_queries(answer)
        if len(found) >= config.SEARCH_QUERIES_MIN:
            queries = found[: config.SEARCH_QUERIES_MAX]
            logger.info(f"검색어 {len(queries)}개 ({getattr(question, 'page_url', None)}): {queries}")
            return queries
        logger.warning(
            f"검색어가 {len(found)}개뿐이에요({attempt}/{attempts}번째, 적어도 {config.SEARCH_QUERIES_MIN}개): "
            f"{getattr(question, 'page_url', None)}"
        )
    raise SearchQueryError(
        f"AI에게 {attempts}번 물었지만 검색어가 {len(found)}개뿐이에요"
        f"(적어도 {config.SEARCH_QUERIES_MIN}개): {getattr(question, 'page_url', None)}"
    )


SEARCH_COUNT_MARK = "🔎 검색 결과 수:"
SEARCH_ERROR_MARK = "⚠️ 검색 오류:"
# 로그의 검색 결과 수 줄에서 오류로 실패한 검색어 자리(F029). bot/run_report.py가 같은 글자를 읽어요.
FAILED_MARK = "×"


def search_count_line(label: str | None, counts: list[int | None], failed=frozenset()) -> str:
    """문제 하나의 검색 결과 수 로그 줄(F025). 결과 수를 모르는 검색어는 '?'이고, 그러면 합계도 모름이에요.
    오류로 실패한 검색어(failed, 차례 번호 0부터)는 '×'예요(F029). 결과가 없다는 걸 알아서 합계는 그대로 세요.
    bot/run_report.py가 같은 모양을 읽어요(표준 라이브러리만 써서 이 모듈을 못 불러와요)."""
    marks = [FAILED_MARK if i in failed else ("?" if c is None else str(c)) for i, c in enumerate(counts)]
    known = [c for i, c in enumerate(counts) if i not in failed]
    total = "알 수 없음" if any(c is None for c in known) else f"{sum(known)}개"
    return f"{SEARCH_COUNT_MARK} {label or '-'} · 검색어 {len(counts)}개 · 결과 {total} ({'·'.join(marks)})"


def error_text(error: BaseException, limit: int = 200) -> str:
    """오류를 로그 한 줄로: '오류 종류: 내용'(내용은 한 줄로 모아 limit글자까지)."""
    detail = " ".join(str(error).split())[:limit]
    return f"{type(error).__name__}: {detail}" if detail else type(error).__name__


@dataclass
class SearchRun:
    """검색어 모두를 검색한 결과(F029).

    counts: 검색어마다 결과 수(모르면 None, 오류여도 None). errors: 오류난 검색어 차례(0부터) → 오류.
    text: 성공한 검색어만으로 만든 조사 글(성공한 검색어가 없으면 빈 글). 덧붙인 묶음(AskNews, F036)이 있으면 그 뒤에.
    extra_results: 덧붙인 묶음의 결과 수 합(F036). 1개 이상이면 Keenable이 모두 실패해도 쓸 만해요.
    """

    queries: list[str]
    counts: list[int | None]
    errors: dict[int, BaseException] = field(default_factory=dict)
    text: str = ""
    extra_results: int = 0

    @property
    def failed(self) -> int:
        return len(self.errors)

    @property
    def usable(self) -> bool:
        """성공한 검색어 중 결과가 1개 이상이거나 결과 수를 모르는 것(글을 줬으니)이 있으면 쓸 만해요.
        덧붙인 묶음(AskNews, F036)에 결과가 있어도 쓸 만해요."""
        if self.extra_results > 0:
            return True
        return any(c is None or c > 0 for i, c in enumerate(self.counts) if i not in self.errors)


async def search_all(
    searcher,
    queries: list[str],
    label: str | None = None,
    max_chars: int | None = None,
    today=None,
    dates: bool = True,
    extra_groups=(),
) -> SearchRun:
    """검색어마다 차례로 검색하고, 검색어 머리를 붙여 한 글로 이어요. 끝에 결과 수 로그 한 줄.

    검색어 하나가 오류여도 남은 검색어는 계속 검색해요(F029). 오류난 검색어는 글에서 빼고(번호는 성공한
    검색어끼리 1부터), 로그 줄에는 '×'로 남겨요. 미래 엿보기 막기(LeakGuardError)는 그대로 멈춰요.

    글 전체는 max_chars(기본 bot/config.py RESEARCH_MAX_CHARS) 이하로 맞춰요(F094, bot/research_budget.py).
    결과 목록을 주는 검색기(Keenable의 invoke_results)면 결과마다 설명을 잘라 맞추고, 글만 주는 검색기면
    끝을 잘라 맞춰요. 상한 안이면 글은 전과 똑같아요. 맞춘 결과를 로그 한 줄 '📏 조사 글 길이: …'로 남겨요.
    결과 목록이면 결과마다 주소 줄 아래에 날짜 줄을 넣어요(F026, dates=False면 안 넣음). today는 부탁 글의
    'Today is'와 같은 순간(bot/leak_guard.py prompt_now)이고, 주면 날짜 줄에 '며칠 전'도 적어요.

    extra_groups(F036): 검색어 묶음들 뒤에 그대로 붙일 (머리 글, 결과 목록) 묶음들(AskNews 뉴스). 같은 글 모양·같은 상한으로
    맞춰요. '🔎 검색 결과 수' 줄은 이 검색기의 검색어만 세요(덧붙인 묶음은 따로 '📰' 줄이 있어요).
    """
    groups: list = []
    run = SearchRun(queries=list(queries), counts=[])
    for number, query in enumerate(queries):
        try:
            if hasattr(searcher, "invoke_results"):
                results = await searcher.invoke_results(query)
            else:
                results = await searcher.invoke(query)
        except LeakGuardError:
            raise
        except Exception as error:
            run.errors[number] = error
            run.counts.append(None)
            logger.warning(
                f"{SEARCH_ERROR_MARK} {label or '-'} · 검색어 {number + 1}/{len(queries)} '{query}' · {error_text(error)}"
            )
            continue
        # Keenable 검색기는 마지막 검색의 결과 수를 기억해요(F025). 세지 않는 검색기면 모름(None).
        run.counts.append(getattr(searcher, "last_result_count", None))
        groups.append((query, results))
    logger.info(search_count_line(label, run.counts, failed=set(run.errors)))
    for head, results in extra_groups:
        groups.append((head, results))
        run.extra_results += len(results)
    if groups:
        limit = config.RESEARCH_MAX_CHARS if max_chars is None else max_chars
        fitted = fit_research(groups, limit, dates=dates, today=today)
        logger.info(fitted.log_line(label))
        run.text = fitted.text
    return run


async def search_each(
    searcher,
    queries: list[str],
    label: str | None = None,
    max_chars: int | None = None,
    today=None,
    dates: bool = True,
) -> str:
    """search_all의 조사 글만 돌려줘요. 모든 검색어가 오류로 끝나면 SearchFailed(첫 오류가 원인)."""
    run = await search_all(searcher, queries, label=label, max_chars=max_chars, today=today, dates=dates)
    if queries and run.failed == len(queries):
        first = run.errors[min(run.errors)]
        raise SearchFailed(f"검색어 {len(queries)}개 모두 오류예요: {label or '-'} · {error_text(first)}") from first
    return run.text
