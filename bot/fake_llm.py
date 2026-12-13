"""건식 실행용 가짜 AI (F010).

인터넷과 키 없이 봇 전체 흐름을 돌려 보려고 만든 AI 흉내예요.
진짜 AI(GeneralLlm)와 똑같이 생겼고, 맨 끝에서 AI 회사에 묻는 한 곳
(`_mockable_direct_call_to_model`, 템플릿이 흉내 내라고 열어 둔 자리)만 바꿔요.
그래서 재시도, 답 형식 맞추기(structure_output), 비용 기록은 진짜 코드가 그대로 돌아요.

받은 부탁(프롬프트)을 보고 정해진 답을 해요. 모르는 부탁이면 아무 답이나 하지 않고 실패해요.
- 검색어 부탁 → 문제 제목 앞 여섯 낱말에 각도 낱말을 붙인 검색어 4개 (F024)
- 조사 부탁 → 가짜 조사 글
- 요약 부탁 → 가짜 요약
- 날짜 붙은 요약 부탁(F026) → 부탁 글 속 날짜 있는 결과 앞 FAKE_DATED_ITEMS개(새것부터)의 날짜·주소로 항목 목록
- 기준 확률 부탁(F027) → 네 칸(Reference class·Past cases·Base rate·Why it may not fit). 예/아니오면
  'Base rate: FAKE_BASE_RATE_PERCENT%', 다른 유형이면 한 문장
- 예/아니오 예측 → "Probability: 35%"
- 숫자·단계형 예측 → 범위(아래 끝~위 끝)의 1·5·10·20·40·60·80·90·95·99% 지점을 백분위 값으로,
  열린 경계마다 '경계 밖 확률' 줄(Probability below/above)이 부탁 글에 있으면 FAKE_OUTSIDE_PERCENT로 (F096)
- 객관식 예측 → 선택지 N개에 N : N-1 : ... : 1 비율
- 날짜형 예측 → 오늘(또는 아래 경계가 더 뒤면 아래 경계)~위 경계의 1~99% 지점을 날짜로, 경계 밖 줄
  (Probability before/after)이 부탁 글에 있으면 FAKE_OUTSIDE_PERCENT로 (F091)
- 답 해석(parser) 부탁 → 위 예측 글에서 숫자·날짜를 읽어 정해진 형식(JSON)으로
"""
from __future__ import annotations

import ast
import json
import re
from datetime import datetime, timezone

from forecasting_tools import GeneralLlm
from forecasting_tools.ai_models.ai_utils.response_types import TextTokenCostResponse

FAKE_BINARY_PERCENT = 35
FAKE_PERCENTILES: tuple[int, ...] = (1, 5, 10, 20, 40, 60, 80, 90, 95, 99)
# 열린 경계 밖 확률(%). 1% 지점보다 작아야 백분위와 맞아요(F096). 템플릿이 줄 없을 때 넣는 값(0.5%)과 다르게 둬요.
FAKE_OUTSIDE_PERCENT = 0.3
FAKE_RESEARCH = "[DRY RUN] fake research: no real news was searched. Nothing has changed yet."
FAKE_SUMMARY = "[DRY RUN] fake summary: the research says nothing has changed yet."
FAKE_DATED_ITEMS = 3
# 기준 확률(F027). 예측 값(FAKE_BINARY_PERCENT)과 다르게 둬서 어느 글에서 온 숫자인지 구별돼요.
FAKE_BASE_RATE_PERCENT = 20
FAKE_BASE_RATE_TEXT = "[DRY RUN] fake base rate: usually stays about the same as now."

# 어떤 부탁인지 알아보는 글자들 (main.py와 forecasting-tools의 프롬프트에 있는 문장).
_PARSER_MARK = "You are a data analyst helping to convert text into structured data"
_SUMMARY_MARK = "Please summarize the following research"
# 날짜 붙은 요약 (F026, bot/dated_summary.py summary_prompt)
_DATED_SUMMARY_MARK = "Please summarize the following web search results as a dated list."
_DATED_SUMMARY_RESEARCH = "The search results are:\n"
_RESEARCH_MARK = "You are an assistant to a superforecaster"
_QUERY_MARK = "You write web search queries for a superforecaster's research assistant."
# 기준 확률 (F027, bot/base_rate.py PROMPT_FIRST_LINE)
_BASE_RATE_MARK = "You find base rates for a superforecaster."
_BINARY_MARK = 'final answer as: "Probability: ZZ%"'
_MULTIPLE_CHOICE_MARK = "final probabilities for the N options"
_NUMERIC_MARK = "Percentile 1: XX (lowest number value)"
# 부탁 글 끝 답 형식의 경계 밖 확률 줄 (F096, bot/numeric_tails.final_answer_block)
_OUTSIDE_FORMAT = re.compile(r"^(Probability (below|above) [^\n]*?): XX%$", re.M)
# 날짜형 끝 답 형식 (F091, bot/numeric_tails._date_final_answer_block)
_DATE_MARK = "Percentile 1: YYYY-MM-DD (oldest date)"
_DATE_OUTSIDE_FORMAT = re.compile(r"^(Probability (before|after) [^\n]*?): XX%$", re.M)

_NUMBER = r"(-?\d+(?:\.\d+)?)"
_DATE = r"(\d{4}-\d\d-\d\d)"


class FakeLlmError(ValueError):
    """가짜 AI가 모르는 부탁을 받았어요."""


class FakeLlm(GeneralLlm):
    """정해진 답을 하는 가짜 AI. 부른 횟수와 받은 부탁을 기록해요."""

    def __init__(self, purpose: str) -> None:
        # allowed_tries=1: 가짜 AI가 실패하면 기다렸다 다시 묻지 않고 바로 실패해요.
        super().__init__(model=f"dryrun/fake-{purpose}", allowed_tries=1)
        self.purpose = purpose
        self.calls = 0
        self.prompts: list[str] = []

    async def _mockable_direct_call_to_model(self, prompt) -> TextTokenCostResponse:  # type: ignore[override]
        text = prompt if isinstance(prompt, str) else str(prompt)
        self.calls += 1
        self.prompts.append(text)
        answer = fake_answer(text)
        return TextTokenCostResponse(
            data=answer,
            prompt_tokens_used=0,
            completion_tokens_used=0,
            total_tokens_used=0,
            model=self.model,
            cost=0.0,
        )


# 봇이 쓰는 AI 자리 모두. 검색어 AI(query_writer, F024)와 기준 확률 AI(base_rate, F027),
# 검색이 실패하면 대신 조사하는 AI(fallback_researcher, F029, 조사 부탁 글이라 가짜 조사 글로 답해요)도 있어요.
# 빠지면 봇이 템플릿 기본 AI(진짜 모델)를 끼워 넣어요.
FAKE_PURPOSES: tuple[str, ...] = (
    "default",
    "researcher",
    "summarizer",
    "parser",
    "query_writer",
    "base_rate",
    "fallback_researcher",
)


def fake_llms() -> dict[str, FakeLlm]:
    """봇이 쓰는 AI 자리(FAKE_PURPOSES)를 모두 가짜로 채워요."""
    return {purpose: FakeLlm(purpose) for purpose in FAKE_PURPOSES}


def fake_answer(prompt: str) -> str:
    # 답 해석 부탁에는 예측 글이 통째로 들어 있어서 맨 먼저 봐요.
    if _PARSER_MARK in prompt:
        return _parse(prompt)
    if _QUERY_MARK in prompt:
        return _queries_answer(prompt)
    if prompt.startswith(_BASE_RATE_MARK):
        return _base_rate_answer(prompt)
    if _DATED_SUMMARY_MARK in prompt:
        return _dated_summary_answer(prompt)
    if _SUMMARY_MARK in prompt:
        return FAKE_SUMMARY
    if _RESEARCH_MARK in prompt:
        return FAKE_RESEARCH
    if _BINARY_MARK in prompt:
        return _reasoning(f"Probability: {FAKE_BINARY_PERCENT}%")
    if _MULTIPLE_CHOICE_MARK in prompt:
        return _reasoning(_multiple_choice_answer(prompt))
    if _NUMERIC_MARK in prompt:
        return _reasoning(_numeric_answer(prompt))
    if _DATE_MARK in prompt:
        return _reasoning(_date_answer(prompt))
    raise FakeLlmError(f"가짜 AI가 모르는 부탁이에요: {prompt[:200]!r}")


def _reasoning(final_answer: str) -> str:
    return (
        "[DRY RUN] fake forecaster. This text was written by the dry-run fake AI, not a model.\n"
        "(a) Time left: unknown in a dry run.\n"
        "(b) Status quo: nothing changes.\n\n"
        f"{final_answer}"
    )


# ---- 날짜 붙은 요약 (F026) ------------------------------------------------------------


def _dated_summary_answer(prompt: str) -> str:
    """부탁 글 속 조사 글에서 날짜 있는 결과를 새것부터 FAKE_DATED_ITEMS개 골라 규칙대로 항목을 써요."""
    from bot.dated_summary import dated_results  # 가짜 AI를 쓰지 않는 곳에서 불필요하게 불러오지 않게

    start = prompt.find(_DATED_SUMMARY_RESEARCH)
    if start < 0:
        raise FakeLlmError("날짜 요약 부탁에서 조사 글을 못 찾았어요")
    research = prompt[start + len(_DATED_SUMMARY_RESEARCH):]
    # 다시 묻는 부탁이면 조사 글 뒤에 '지난 답이 어긴 규칙'이 붙어요. 그 앞까지만 조사 글이에요.
    research = research.split("\n\nYour last answer broke these rules:", 1)[0]
    results = [r for r in (dated_results(research) or []) if r.dates.tag and r.url]
    results.sort(key=lambda r: r.dates.newest_first_key, reverse=True)
    picked, seen = [], set()
    for result in results:
        if result.url not in seen:
            seen.add(result.url)
            picked.append(result)
    if not picked:
        raise FakeLlmError("날짜 요약 부탁에 날짜 있는 결과가 없어요")
    return "\n".join(
        f"- [{r.dates.tag}] [DRY RUN] fake fact from search result {r.query_number}-{r.rank} ({r.url})"
        for r in picked[:FAKE_DATED_ITEMS]
    )


# ---- 기준 확률 (F027) ------------------------------------------------------------------


def _base_rate_answer(prompt: str) -> str:
    """네 칸 답. 예/아니오면 퍼센트, 다른 유형이면 한 문장. 유형은 부탁 글의 'Question type:' 줄로 알아봐요."""
    match = re.search(r"^Question type: (.+)$", prompt, re.M)
    if not match:
        raise FakeLlmError("기준 확률 부탁에서 문제 유형을 못 찾았어요")
    rate = f"{FAKE_BASE_RATE_PERCENT}%" if match.group(1).startswith("binary") else FAKE_BASE_RATE_TEXT
    return "\n".join(
        [
            "Reference class: [DRY RUN] fake reference class written by the dry-run fake AI, not a model.",
            "Past cases: [DRY RUN] no past cases were looked at.",
            f"Base rate: {rate}",
            "Why it may not fit: [DRY RUN] this is not a real base rate.",
        ]
    )


# ---- 검색어 (F024) ---------------------------------------------------------------

FAKE_QUERY_ANGLES: tuple[str, ...] = ("latest news", "official data", "upcoming events", "past cases")
_FAKE_QUERY_WORDS = 6


def _queries_answer(prompt: str) -> str:
    """문제 제목 앞 여섯 낱말(물음표 뺌) + 각도 낱말로 검색어 4개. 'Query:'가 없는 머리 줄도 하나 붙여요."""
    match = re.search(r"^Question: (.+)$", prompt, re.M)
    if not match:
        raise FakeLlmError("검색어 부탁에서 문제 제목을 못 찾았어요")
    base = " ".join(match.group(1).replace("?", " ").split()[:_FAKE_QUERY_WORDS])
    lines = ["[DRY RUN] fake search queries written by the dry-run fake AI, not a model."]
    lines += [f"Query: {base} {angle}" for angle in FAKE_QUERY_ANGLES]
    return "\n".join(lines)


# ---- 예측 글 만들기 ------------------------------------------------------------


def _multiple_choice_answer(prompt: str) -> str:
    match = re.search(r"The options are: (\[.*\])", prompt)
    if not match:
        raise FakeLlmError("객관식 부탁에서 선택지 목록을 못 찾았어요")
    options = ast.literal_eval(match.group(1))
    weights = list(range(len(options), 0, -1))
    total = sum(weights)
    return "\n".join(
        f"{option}: {weight / total * 100:.1f}%" for option, weight in zip(options, weights)
    )


def _numeric_answer(prompt: str) -> str:
    low = _bound(prompt, "lower")
    high = _bound(prompt, "higher")
    outside = {side: label for label, side in _OUTSIDE_FORMAT.findall(prompt)}
    lines = []
    if "below" in outside:
        lines.append(f"{outside['below']}: {FAKE_OUTSIDE_PERCENT}%")
    for percentile in FAKE_PERCENTILES:
        value = low + (high - low) * percentile / 100
        lines.append(f"Percentile {percentile}: {_plain_number(value)}")
    if "above" in outside:
        lines.append(f"{outside['above']}: {FAKE_OUTSIDE_PERCENT}%")
    return "\n".join(lines)


def _bound(prompt: str, side: str) -> float:
    # main.py의 범위 문장: "can not be lower than 0.0" 또는 "likely not higher than 12.0"
    match = re.search(rf"not (?:be )?{side} than {_NUMBER}", prompt)
    if not match:
        raise FakeLlmError(f"숫자형 부탁에서 범위({side})를 못 찾았어요")
    return float(match.group(1))


def _plain_number(value: float) -> str:
    # 과학 표기(1e+06) 없이, 끝의 0은 떼고 적어요.
    return f"{value:.6f}".rstrip("0").rstrip(".")


def _day(text: str) -> datetime:
    return datetime.strptime(text, "%Y-%m-%d").replace(tzinfo=timezone.utc)


def _date_answer(prompt: str) -> str:
    """날짜형 (F091): 시작(오늘과 아래 경계 중 뒤) ~ 위 경계를 백분위 비율로 나눈 날짜."""
    found = {}
    for side in ("lower", "higher"):
        match = re.search(rf"not (?:be )?{side} than {_DATE}", prompt)
        if not match:
            raise FakeLlmError(f"날짜형 부탁에서 범위({side})를 못 찾았어요")
        found[side] = _day(match.group(1))
    today = re.search(rf"^Today is {_DATE}", prompt, re.M)
    if not today:
        raise FakeLlmError("날짜형 부탁에서 'Today is'를 못 찾았어요")
    start = max(found["lower"], _day(today.group(1)))
    end = found["higher"]
    outside = {side: label for label, side in _DATE_OUTSIDE_FORMAT.findall(prompt)}
    lines = []
    if "before" in outside:
        lines.append(f"{outside['before']}: {FAKE_OUTSIDE_PERCENT}%")
    for percentile in FAKE_PERCENTILES:
        moment = start + (end - start) * (percentile / 100)
        lines.append(f"Percentile {percentile}: {moment.strftime('%Y-%m-%d')}")
    if "after" in outside:
        lines.append(f"{outside['after']}: {FAKE_OUTSIDE_PERCENT}%")
    return "\n".join(lines)


# ---- 답 해석 (parser) ---------------------------------------------------------


def _parse(prompt: str) -> str:
    type_match = re.search(r"python parsable type:\s*\n\s*(.+)", prompt)
    text_match = re.search(r"START TEXT[<> ]*(.*?)[<> ]*END TEXT", prompt, re.S)
    if not type_match or not text_match:
        raise FakeLlmError("답 해석 부탁의 모양이 달라요")
    wanted = type_match.group(1)
    text = text_match.group(1)

    if "BinaryPrediction" in wanted:
        found = re.findall(rf"Probability:\s*{_NUMBER}\s*%", text)
        if not found:
            raise FakeLlmError("예측 글에 'Probability: ..%'가 없어요")
        return json.dumps({"prediction_in_decimal": float(found[-1]) / 100})

    if "PredictedOptionList" in wanted:
        found = re.findall(rf"^(.+?):\s*{_NUMBER}%\s*$", text, re.M)
        if not found:
            raise FakeLlmError("예측 글에 선택지 확률이 없어요")
        return json.dumps(
            {
                "predicted_options": [
                    {"option_name": name.strip(), "probability": float(p) / 100}
                    for name, p in found
                ]
            }
        )

    if "DatePercentile" in wanted:
        found = re.findall(rf"^\W*Percentile\s+(\d+):\s*{_DATE}", text, re.M)
        if not found:
            raise FakeLlmError("예측 글에 백분위 날짜가 없어요")
        return json.dumps(
            [{"percentile": int(p) / 100, "value": f"{d}T00:00:00Z"} for p, d in found]
        )

    if "Percentile" in wanted:
        found = re.findall(rf"Percentile\s+(\d+):\s*{_NUMBER}", text)
        if not found:
            raise FakeLlmError("예측 글에 백분위 값이 없어요")
        return json.dumps(
            [{"percentile": int(p) / 100, "value": float(v)} for p, v in found]
        )

    raise FakeLlmError(f"가짜 AI가 모르는 답 형식이에요: {wanted}")
