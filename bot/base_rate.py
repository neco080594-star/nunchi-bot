"""기준 확률 찾기 (F027): 비슷한 과거 사례가 얼마나 자주 일어났는지 따로 묻는 단계.

설계서 4장 '조사': 검색어를 만들고, 최신 뉴스와 기준 확률(비슷한 과거 사례 빈도)을 찾고, 날짜를 붙여 요약해요.
검색어(F024)·최신 뉴스(F025)·날짜(F026)는 있었는데 기준 확률을 묻는 곳은 없었어요. 템플릿 예측 부탁 글은
'현상 유지'와 '예상 밖 결과'만 물어서, 예측 AI는 이번 일의 사정(안쪽 시각)부터 봤어요. 예측을 잘하는 사람은 먼저
'이런 일은 보통 얼마나 자주 일어나나'(바깥 시각)에서 출발해서 이번 사정으로 고쳐요.

하는 일:
- 조사 뒤, 예측 전에 AI(자리 이름 base_rate, Claude 설정이면 예측과 같은 Sonnet)에게 한 번 물어요(base_rate_prompt).
  넣는 것: 문제 덩어리(F021), 남은 기간(F022), '아직 안 끝났음'(F023), 조사 글(검색 결과, F094 상한 안).
- 답은 네 칸이에요: Reference class(비슷한 과거 사례 묶음) / Past cases(그 사례들에서 일어난 일, 횟수·값·날짜) /
  Base rate(기준 확률) / Why it may not fit(이번 문제가 그 묶음과 다른 점).
  'Base rate:' 칸은 유형마다 달라요: 예/아니오는 퍼센트, 객관식은 선택지(또는 선택지 종류)마다 빈도, 숫자·단계형은
  보통 값이나 같은 기간의 보통 변화 범위, 날짜형은 비슷한 일이 보통 걸린 기간. 못 찾으면 'unknown'과 까닭.
- 검사(check_answer): 네 칸이 한 번씩 있고 비어 있지 않음, 예/아니오는 'Base rate:'에 0~100% 값(또는 unknown),
  답 전체가 BASE_RATE_MAX_CHARS글자 이하. 어기면 무엇을 어겼는지 붙여 한 번 더 물어요(BASE_RATE_ATTEMPTS번까지).
- 받은 네 칸을 정해진 차례로 다시 적어 조사 글 끝에 'BASE RATE STEP' 칸으로 붙여요(attach). 예측 5번이 이 칸을
  같이 읽어요. 칸 안의 글은 AI가 쓴 그대로예요(칸 이름 앞뒤 굵은 글씨·글머리표만 떼요, 10조).
  끝내 어기거나 AI가 실패하면 '이번엔 기준 확률이 없다'는 두 줄만 붙이고 예측은 그대로 해요.
- 조사 요약(F026)과 해설 댓글(F095)은 이 칸을 떼고(split) 검색 결과만 읽어요. 댓글은 조사 칸 끝에 이 칸을 따로
  보여 줘요(bot/comment.py).
- 문제마다 로그 한 줄 '📚 기준 확률: <주소> · 칸 채움 · Base rate: … · AI에 n번 물음'.

미래 엿보기(9조): 부탁 글의 '오늘'은 채점이면 기준 날짜 바로 앞(leak_guard.prompt_today)이고, '오늘 전에 끝난
사례만 쓰라'고 적어요. 조사 글은 이미 기준 날짜로 걸렀어요. AI가 기억으로 아는 뒷일은 막을 수 없어요(예측 AI도 같은
한계, 설계서 5장). 채점이면 이 AI도 날짜로 거를 수 없는 검색 AI가 아닌지 봐요(main.py run_research).

설정값은 bot/config.py '기준 확률' 칸에 있어요. 글은 영어예요(부탁 글 전체가 영어).
"""
from __future__ import annotations

import logging
import re
from dataclasses import dataclass, field
from typing import Optional

from bot import config
from bot.leak_guard import prompt_today
from bot.question_context import NOT_RESOLVED_CORE, question_context, time_left_context
from bot.research_budget import trim

logger = logging.getLogger(__name__)

# 가짜 AI(bot/fake_llm.py)가 이 부탁을 알아보는 첫 줄이기도 해요.
PROMPT_FIRST_LINE = "You find base rates for a superforecaster."
# 조사 글 끝에 붙는 칸의 머리 줄. 검색 결과 글(줄 앞 빈칸 3개 설명, '1. 제목' 순위 줄)에는 이런 줄이 없어요.
SECTION_HEAD = "=== BASE RATE STEP ==="
SECTION_INTRO = (
    "Before the forecasts, a separate step looked for a base rate: how often similar past cases happened "
    "(the outside view). It did not forecast this question and did not look at the details of this case."
)
LOG_MARK = "📚 기준 확률:"
NO_RESEARCH = "(no research was found)"

FIELDS: tuple[str, ...] = ("Reference class", "Past cases", "Base rate", "Why it may not fit")
BASE_RATE = "Base rate"

# 유형마다 'Base rate:' 칸에 쓸 것
_RATE_GUIDES = {
    "binary": (
        "a percentage, like 'Base rate: 15%': how often the event happened in those cases "
        "within a time window as long as this question's"
    ),
    "multiple_choice": (
        "how often each option, or each kind of option, was the outcome in those cases, as percentages"
    ),
    "numeric": (
        "the usual value, or the usual change over a time window as long as this question's, "
        "as a range (for example 'usually between X and Y')"
    ),
    "discrete": (
        "the usual value, or the usual change over a time window as long as this question's, "
        "as a range (for example 'usually between X and Y')"
    ),
    "date": (
        "how long similar things usually took from a comparable starting point: a typical length and a range"
    ),
}
_RATE_GUIDE_OTHER = "how often the event happened, or the usual value, in those cases"

# 칸 이름 줄: 글머리표·제목 표시·굵은 글씨를 허용해요. '**Base rate:** 15%', '- Base rate: 15%', '## Past cases:'
_LABEL = re.compile(
    r"^\s*(?:[-*•]\s+|#{1,6}\s+)?(?:\*\*|__)?\s*"
    r"(reference class|past cases|base rate|why it may not fit)"
    r"\s*(?:\*\*|__)?\s*:\s*(?:\*\*|__)?[ \t]*(.*?)\s*$",
    re.IGNORECASE,
)
_PERCENT = re.compile(r"(?<![\d.])(\d{1,3}(?:\.\d+)?)\s*%")
_UNKNOWN = re.compile(r"^[\W_]*unknown\b", re.IGNORECASE)


def _canonical(label: str) -> str:
    low = " ".join(label.lower().split())
    for name in FIELDS:
        if name.lower() == low:
            return name
    raise ValueError(label)  # _LABEL이 잡는 이름만 와요


def _kind(question) -> str:
    return str(getattr(question, "question_type", "") or "")


def rate_guide(question) -> str:
    return _RATE_GUIDES.get(_kind(question), _RATE_GUIDE_OTHER)


# ---- 부탁 글 ------------------------------------------------------------------------------------


def base_rate_prompt(question, research: str) -> str:
    """기준 확률을 부탁하는 글. 오늘·남은 기간은 부탁 글 '오늘'과 같은 순간(채점이면 기준 날짜 바로 앞)이에요."""
    research_text = research.strip() if research and research.strip() else NO_RESEARCH
    rate_line = f"Base rate: <{rate_guide(question)}>"
    return "\n".join(
        [
            PROMPT_FIRST_LINE,
            "A base rate is the outside view: before looking at the details of this case, how often did things "
            "like this happen in similar past cases? The superforecaster will start from your base rate and then "
            "adjust it for the details of this case.",
            "",
            question_context(question),
            "",
            time_left_context(question),
            "",
            NOT_RESOLVED_CORE,
            "",
            "The research assistant found these search results (they may include past cases):",
            research_text,
            "",
            "Rules:",
            "- Pick one reference class: a group of similar past cases that can be counted or measured. Prefer a "
            "group with many cases (ideally 10 or more) that is still close to this question. Count over a time "
            "window as long as the time left in this question.",
            f"- Only use past cases that were over before today ({prompt_today(question)}). Use facts from the search "
            "results (give their links) and what you already know; write 'from memory' after facts that are not in "
            "the search results.",
            "- Do not forecast this question and do not adjust for the details of this case. Only give the base rate.",
            "- If there is no sensible reference class, write 'Base rate: unknown' and say why.",
            f"- Keep the whole answer under {config.BASE_RATE_MAX_WORDS} words.",
            "",
            "Write exactly these four parts, each starting on a new line with its label, and nothing else:",
            "Reference class: <one sentence: which similar past cases you counted>",
            "Past cases: <what happened in those cases, with counts, values or dates>",
            rate_line,
            "Why it may not fit: <one or two sentences on how this question differs from those cases>",
        ]
    )


def retry_prompt(prompt: str, problems: list[str]) -> str:
    shown = problems[:5]
    more = f"\n- … and {len(problems) - len(shown)} more" if len(problems) > len(shown) else ""
    listed = "\n".join(f"- {p}" for p in shown)
    return (
        f"{prompt}\n\n"
        f"Your last answer broke these rules:\n{listed}{more}\n"
        "Write the whole answer again and follow every rule."
    )


# ---- 답 읽기와 검사 -------------------------------------------------------------------------------


def parse_answer(text: str) -> tuple[dict[str, str], dict[str, int]]:
    """답에서 네 칸을 읽어요. (칸 이름 → 글, 칸 이름 → 나온 횟수). 같은 칸이 또 나오면 처음 것만 글로 둬요.
    칸 글은 이름 줄의 나머지 + 다음 칸 이름 줄 전까지의 줄들이에요. 첫 칸 앞의 글은 버려요."""
    lines_of: dict[str, list[str]] = {}
    counts: dict[str, int] = {}
    current: Optional[str] = None
    for line in (text or "").splitlines():
        found = _LABEL.match(line)
        if found:
            name = _canonical(found.group(1))
            counts[name] = counts.get(name, 0) + 1
            if counts[name] == 1:
                lines_of[name] = [found.group(2)]
                current = name
            else:
                current = None  # 두 번째 같은 칸의 글은 버려요(검사가 어김으로 잡아요)
            continue
        if current is not None:
            lines_of[current].append(line.rstrip())
    fields = {name: "\n".join(lines).strip() for name, lines in lines_of.items()}
    return fields, counts


def is_unknown(value: str) -> bool:
    return bool(_UNKNOWN.match(value or ""))


def percents(value: str) -> list[float]:
    return [float(p) for p in _PERCENT.findall(value or "")]


def check_answer(text: str, question) -> list[str]:
    """답이 규칙을 어긴 곳들(영어 한 줄씩, 다시 물을 때 그대로 보여 줘요). 없으면 빈 목록."""
    problems: list[str] = []
    fields, counts = parse_answer(text)
    for name in FIELDS:
        n = counts.get(name, 0)
        if n == 0:
            problems.append(f"The answer has no line starting with '{name}:'.")
        elif n > 1:
            problems.append(f"The label '{name}:' appears {n} times; write it only once.")
        elif not fields.get(name):
            problems.append(f"'{name}:' is empty.")
    rate = fields.get(BASE_RATE, "")
    if _kind(question) == "binary" and rate and not is_unknown(rate):
        found = percents(rate)
        if not found:
            problems.append(
                "For a yes/no question, the 'Base rate:' line must give a percentage, like 'Base rate: 15%', "
                "or start with 'unknown' and say why."
            )
        elif not all(0 <= p <= 100 for p in found):
            problems.append("A percentage on the 'Base rate:' line is not between 0% and 100%.")
    size = len((text or "").strip())
    if size > config.BASE_RATE_MAX_CHARS:
        problems.append(
            f"The answer is {size:,} characters long. Keep it under {config.BASE_RATE_MAX_CHARS:,} characters "
            f"(about {config.BASE_RATE_MAX_WORDS} words)."
        )
    return problems


# ---- 결과와 조사 글에 붙이기 --------------------------------------------------------------------------


@dataclass
class BaseRateResult:
    status: str  # "ai"(칸 채움) / "unknown"(AI가 기준 확률을 모른다고 함) / "broken"(규칙 어김) / "failed"(AI 실패)
    fields: dict[str, str] = field(default_factory=dict)
    asked: int = 0
    problems: list[str] = field(default_factory=list)
    error: Optional[str] = None

    @property
    def filled(self) -> bool:
        """'Base rate:' 칸에 값이 있는지(unknown과 그 까닭도 값이에요). 규칙을 어겼거나 AI가 실패하면 False."""
        return self.status in ("ai", "unknown") and bool(self.fields.get(BASE_RATE))

    @property
    def value(self) -> str:
        return self.fields.get(BASE_RATE, "") if self.filled else ""

    @property
    def section(self) -> str:
        """조사 글 끝에 붙는 칸 글(머리 줄 포함)."""
        if self.filled:
            body = [SECTION_INTRO, *(_field_line(name, self.fields[name]) for name in FIELDS)]
        elif self.status == "failed":
            body = ["The base-rate step failed this time (the AI call did not work), so there is no base rate here."]
        else:
            body = [
                "The base-rate step did not give a usable answer this time (it did not follow the answer format), "
                "so there is no base rate here."
            ]
        return "\n".join([SECTION_HEAD, *body])

    def log_line(self, label: Optional[str]) -> str:
        head = f"{LOG_MARK} {label or '-'}"
        tail = f"AI에 {self.asked}번 물음"
        if self.status == "ai":
            return f"{head} · 칸 채움 · {trim(' '.join(self.value.split()), 100)} · {tail}"
        if self.status == "unknown":
            return f"{head} · 칸 채움(기준 확률 모름) · {trim(' '.join(self.value.split()), 100)} · {tail}"
        if self.status == "failed":
            return f"{head} · 칸 비움(AI 실패: {self.error}) · {tail}"
        first = trim(self.problems[0], 120) if self.problems else "-"
        return f"{head} · 칸 비움(답 모양을 {self.asked}번 어김: {first}) · {tail}"


def _field_line(name: str, value: str) -> str:
    """칸 하나. 여러 줄 글(목록 등)이면 칸 이름 다음 줄부터 적어요(첫 줄 목록표·제목이 이름 줄에 붙지 않게)."""
    return f"{name}:\n{value}" if "\n" in value else f"{name}: {value}"


def join_section(text: str, section: str) -> str:
    """글 끝에 칸을 붙여요(빈 줄 하나 띄움). 글이 비었으면 칸만."""
    text = (text or "").rstrip()
    return f"{text}\n\n{section}" if text else section


def attach(research: str, result: BaseRateResult) -> str:
    return join_section(research, result.section)


def split(research: str) -> tuple[str, Optional[str]]:
    """조사 글을 (검색 결과 부분, 기준 확률 칸 글(머리 줄 뺌) 또는 None)으로 나눠요. 칸은 맨 끝 것 하나예요."""
    research = research or ""
    if research.startswith(SECTION_HEAD + "\n") or research == SECTION_HEAD:
        return "", research[len(SECTION_HEAD):].strip("\n")
    where = research.rfind("\n" + SECTION_HEAD + "\n")
    if where < 0:
        if research.endswith("\n" + SECTION_HEAD):
            return research[: -len(SECTION_HEAD) - 1].rstrip(), ""
        return research, None
    return research[:where].rstrip(), research[where + len(SECTION_HEAD) + 2:].strip("\n")


# ---- 기준 확률 받기 --------------------------------------------------------------------------------


async def find_base_rate(question, research: str, llm, attempts: Optional[int] = None) -> BaseRateResult:
    """기준 확률을 받아요(위 설명). AI가 실패해도 오류를 올리지 않아요(예측은 기준 확률 없이도 해요)."""
    attempts = max(1, config.BASE_RATE_ATTEMPTS if attempts is None else attempts)
    prompt = base_rate_prompt(question, research)
    ask = prompt
    problems: list[str] = []
    asked = 0
    for _ in range(attempts):
        asked += 1
        try:
            answer = await llm.invoke(ask)
        except Exception as error:  # noqa: BLE001 - 기준 확률이 없어도 예측은 해요
            name = f"{type(error).__name__}: {' '.join(str(error).split())[:120]}"
            return BaseRateResult("failed", asked=asked, problems=problems, error=name)
        answer = (answer or "").strip()
        problems = check_answer(answer, question)
        if not problems:
            fields, _ = parse_answer(answer)
            status = "unknown" if is_unknown(fields[BASE_RATE]) else "ai"
            return BaseRateResult(status, fields, asked)
        ask = retry_prompt(prompt, problems)
    return BaseRateResult("broken", asked=asked, problems=problems)


def log_result(result: BaseRateResult, label: Optional[str]) -> None:
    line = result.log_line(label)
    if result.status == "ai":
        logger.info(line)
    else:
        logger.warning(line)
