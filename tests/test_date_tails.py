"""날짜형 경계 밖 확률과 이미 지난 날짜 (F091).

왜: 12-08 시험 실행(f9a27ca)의 날짜형 43324(우크라이나 계엄 해제 날짜, 아래 경계 2022-05-29 닫힘, 위 경계 2027-05-28 열림).
- 봇 글 다섯 개는 '경계 뒤 약 90~95%'인데, 백분위 여섯 개 중 넷~여섯 개를 경계 날짜와 똑같이 적었어요. 템플릿은 겹친 값을
  경계 바로 위로 모으고 앞 지점과 직선으로 이어서 제출 분포의 경계 뒤 확률이 79%(다섯 예측 각각 59~89%)로 줄었어요.
- 10% 지점이 2027년 5월인데 템플릿이 아래 경계(2022년)부터 직선으로 이어, 이미 지난 날짜(2022-05 ~ 2026-12-08)에
  약 10%가 갔어요. 문제가 열려 있으니 일어날 수 없는 구간이에요.

고친 것(bot/numeric_tails.py, main.py 날짜형):
- 부탁 글: 1~99% 지점(날짜)과 열린 경계마다 'Probability before/after <날짜>' 줄(아래 경계가 이미 지났으면 안 받음),
  '오늘 앞 날짜는 보통 일어날 수 없음' 한 줄.
- 예측 하나: 경계 밖 확률 점(숫자형 F096과 같은 규칙, 백분위가 먼저) + 오늘 0시 '오늘 점'(봇이 오늘 앞에 둔 백분위만큼).
- 합치기: 숫자형과 같은 faithful_aggregate(정리 한 번, 보이는 값 = 제출 값).

시험 데이터: tests/fixtures/f091/43324_answers.json = f9a27ca Actions 기록의 43324 실제 AI 답 다섯 개와 답 해석 AI가 읽은 값.
지킴 시험 데이터: tests/fixtures/f091/numeric_before_f091.json = 고치기 전 코드(0fda65b)가 보통 숫자형에 낸 제출 분포.
"""
from __future__ import annotations

import asyncio
import json
import logging
import re
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import pytest
from forecasting_tools import DateQuestion, NumericDistribution, Percentile
from forecasting_tools.ai_models.ai_utils.response_types import TextTokenCostResponse
from forecasting_tools.data_models.numeric_report import DateReport

import test_numeric_tails as f096
from bot import config
from bot import numeric_tails as nt
from bot.dryrun import block_network
from bot.fake_llm import FAKE_OUTSIDE_PERCENT, FakeLlm, fake_llms
from bot.leak_guard import set_research_cutoff

ROOT = Path(__file__).resolve().parent.parent
DATA = json.loads((ROOT / "tests" / "fixtures" / "f091" / "43324_answers.json").read_text(encoding="utf-8"))
BEFORE = json.loads((ROOT / "tests" / "fixtures" / "f091" / "numeric_before_f091.json").read_text(encoding="utf-8"))
ANSWERS = DATA["answers"]
RUN_NOW = datetime(2026, 12, 8, 10, 4, tzinfo=timezone.utc)  # 실제 실행 시각(부탁 글 'Today is 2026-12-08')
TODAY = datetime(2026, 12, 8, tzinfo=timezone.utc).timestamp()  # 오늘 0시
DAY = 86400.0


def _ts(text: str) -> float:
    return datetime.fromisoformat(text.replace("Z", "+00:00")).astimezone(timezone.utc).timestamp()


LOWER_43324 = _ts(DATA["question"]["lower_bound"])
UPPER_43324 = _ts(DATA["question"]["upper_bound"])
# 43324 제출 칸 경계 중 오늘(12-08) 뒤 첫 자리. Metaculus 공개 API의 continuous_range에 '2026-12-05T15:00:00Z',
# '2026-12-14T18:00:00Z'가 이어져 있어요(한 칸 약 9일). 오늘 점은 오늘이 든 칸의 끝에 가요.
EDGE_43324 = _ts("2026-12-14T18:00:00Z")


# ---- 문제 만들기 -----------------------------------------------------------------


def _date_question(lower: str, upper: str, open_lower: bool, open_upper: bool, number: int = 900091) -> DateQuestion:
    return DateQuestion(
        question_text=f"Fictional date question {number}?",
        page_url=f"https://www.metaculus.com/questions/{number}/",
        id_of_question=number,
        id_of_post=number,
        lower_bound=datetime.fromisoformat(lower).replace(tzinfo=timezone.utc),
        upper_bound=datetime.fromisoformat(upper).replace(tzinfo=timezone.utc),
        open_lower_bound=open_lower,
        open_upper_bound=open_upper,
    )


def question_43324() -> DateQuestion:
    q = DATA["question"]
    assert q["range_min"] == LOWER_43324 and q["range_max"] == UPPER_43324
    return DateQuestion(
        question_text=q["title"],
        page_url="https://www.metaculus.com/questions/43324/",
        id_of_question=43324,
        id_of_post=43324,
        lower_bound=datetime.fromtimestamp(q["range_min"], tz=timezone.utc),
        upper_bound=datetime.fromtimestamp(q["range_max"], tz=timezone.utc),
        open_lower_bound=q["open_lower_bound"],
        open_upper_bound=q["open_upper_bound"],
        cdf_size=q["inbound_outcome_count"] + 1,
    )


@pytest.fixture
def frozen_now(monkeypatch):
    """봇의 '지금'을 실제 실행 시각(12-08 10:04 UTC)으로. 부탁 글의 'Today is'·남은 기간·오늘 점이 모두 이 순간이에요."""
    import bot.leak_guard
    import bot.question_context

    for module in (bot.leak_guard, bot.question_context, nt):
        monkeypatch.setattr(module, "prompt_now", lambda question: RUN_NOW, raising=False)
    return RUN_NOW


# ---- 진짜 봇 흐름 (가짜 AI) ---------------------------------------------------------


def _reply(llm: FakeLlm, prompt, data: str) -> TextTokenCostResponse:
    """가짜 AI 규칙 답을 거치지 않고 정해 둔 글로 답해요(부른 횟수·받은 부탁은 기록)."""
    llm.calls += 1
    llm.prompts.append(prompt if isinstance(prompt, str) else str(prompt))
    return TextTokenCostResponse(
        data=data, prompt_tokens_used=0, completion_tokens_used=0, total_tokens_used=0, model=llm.model, cost=0.0
    )


class ScriptedLlm(FakeLlm):
    """예측 자리(default)에서 정해 둔 답 글을 차례로 돌려줘요."""

    def __init__(self, answers: list[str]) -> None:
        super().__init__("default")
        self.answers = list(answers)

    async def _mockable_direct_call_to_model(self, prompt):  # type: ignore[override]
        return _reply(self, prompt, self.answers[self.calls % len(self.answers)])


class LoggedParser(FakeLlm):
    """답 해석 자리: 43324 답 글이면 실제 실행에서 Haiku가 읽은 값(Actions 기록)을 그대로 돌려줘요."""

    def __init__(self) -> None:
        super().__init__("parser")

    async def _mockable_direct_call_to_model(self, prompt):  # type: ignore[override]
        text = prompt if isinstance(prompt, str) else str(prompt)
        matches = [a for a in ANSWERS if a["reasoning"][:300] in text]
        if len(matches) != 1:
            return await super()._mockable_direct_call_to_model(prompt)
        data = json.dumps(
            [
                {"percentile": p, "value": datetime.fromtimestamp(v, tz=timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")}
                for p, v in matches[0]["parsed"]
            ]
        )
        return _reply(self, prompt, data)


def _run_bot(question, answers: list[str] | None, parser: FakeLlm | None = None):
    """main.py 봇을 가짜 AI로 문제 하나에 돌려요. 제출은 꺼요."""
    with block_network() as attempts:
        import main as bot_main

        llms = fake_llms()
        if answers is not None:
            llms["default"] = ScriptedLlm(answers)
        if parser is not None:
            llms["parser"] = parser
        bot = bot_main.build_bot("test_questions", llms)
        bot.publish_reports_to_metaculus = False
        bot.folder_to_save_reports_to = None
        reports = asyncio.run(bot.forecast_questions([question], return_exceptions=True))
    assert attempts == []
    report = reports[0]
    assert not isinstance(report, BaseException), report
    assert report.errors == []
    return report, llms


def _posted(report) -> list[Percentile]:
    return report.prediction.get_cdf()


def _at(cdf: list[Percentile], value: float) -> float:
    """value 앞 확률(누적 분포를 칸 사이 직선으로 읽음)."""
    return float(np.interp(value, [p.value for p in cdf], [p.percentile for p in cdf]))


def _after(cdf: list[Percentile]) -> float:
    return 1 - cdf[-1].percentile


def _template_43324():
    """템플릿 방식(고치기 전): 해석 값 다섯 개 → from_question → DateReport 중앙값 합치기."""
    question = question_43324()
    dists = [
        NumericDistribution.from_question([Percentile(percentile=p, value=v) for p, v in a["parsed"]], question)
        for a in ANSWERS
    ]
    return dists, asyncio.run(DateReport.aggregate_predictions(dists, question))


@pytest.fixture
def run_43324_logged(frozen_now):
    return _run_bot(question_43324(), [a["reasoning"] for a in ANSWERS], LoggedParser())


# ---- 시험 데이터가 진짜 그 실행인지 ---------------------------------------------------


def test_fixture_is_the_real_f9a27ca_run_and_template_reproduces_reviewer_numbers():
    assert DATA["run"]["commit"] == "f9a27ca" and len(ANSWERS) == 5
    for a in ANSWERS:
        assert "Reasoning" not in a["reasoning"][:20]
        assert len(re.findall(r"^Percentile (10|20|40|60|80|90): 2027-05-\d\d$", a["reasoning"], re.M)) == 6
        assert [p for p, _ in a["parsed"]] == [0.1, 0.2, 0.4, 0.6, 0.8, 0.9]
        # 해석 값은 답 글의 날짜와 같고, 2027-05-29만 위 경계 2027-05-28로 적혔어요.
        stated = re.findall(r"^Percentile \d+: (2027-05-\d\d)$", a["reasoning"], re.M)
        assert [min(_ts(d + "T00:00:00Z"), UPPER_43324) for d in stated] == [v for _, v in a["parsed"]]
    dists, merged = _template_43324()
    singles = sorted(_after(d.get_cdf()) for d in dists)
    assert singles[0] == pytest.approx(0.5944, abs=1e-4) and singles[-1] == pytest.approx(0.8911, abs=1e-4)
    assert 1 - merged.declared_percentiles[-1].percentile == pytest.approx(0.7922, abs=1e-4)  # 리뷰어 79%
    posted = merged.get_cdf()
    assert _at(posted, TODAY) == pytest.approx(0.1078, abs=1e-3)  # 리뷰어 '약 10%'
    assert _after(posted) == pytest.approx(0.7845, abs=1e-4)


# ---- 시험 조건: 43324 실제 답 다섯 개 → 제출 분포 ------------------------------------------


def test_43324_real_answers_past_dates_at_most_one_percent(run_43324_logged):
    posted = _posted(run_43324_logged[0])
    assert _at(posted, TODAY) <= 0.01
    # 1%는 Metaculus 최소 규칙(칸마다 0.01/200) 때문에 지난 칸 181개가 받는 바닥(약 0.91%)이에요.
    past_cells = sum(1 for p in posted if p.value < TODAY) - 1
    assert _at(posted, TODAY) <= past_cells * 0.01 / 200 + 0.0005


def test_43324_real_answers_outside_not_below_template(run_43324_logged):
    posted = _posted(run_43324_logged[0])
    _, merged = _template_43324()
    template_after = 1 - merged.declared_percentiles[-1].percentile
    assert _after(posted) >= template_after - 1e-9
    assert _after(posted) >= 0.79


def test_43324_real_answers_with_text_parser_too(frozen_now):
    # 답 해석을 가짜 AI(글의 날짜를 그대로 읽음, 2027-05-29는 경계 하루 뒤)로 해도 같은 조건을 지켜요.
    report, _ = _run_bot(question_43324(), [a["reasoning"] for a in ANSWERS])
    posted = _posted(report)
    assert _at(posted, TODAY) <= 0.01
    assert _after(posted) >= 0.79
    _assert_metaculus_ok(posted, question_43324())


def test_43324_posted_shape_is_accepted_and_shown_is_posted(run_43324_logged):
    report = run_43324_logged[0]
    _assert_metaculus_ok(_posted(report), question_43324())
    f096._assert_shown_is_posted(report)


def test_43324_each_forecast_keeps_the_bot_points(frozen_now):
    # 10조: 예측 하나하나는 봇이 말한(해석된) 지점을 그대로 들고, 오늘 점 하나만 더해요.
    question = question_43324()
    for a in ANSWERS:
        parsed = [Percentile(percentile=p, value=v) for p, v in a["parsed"]]
        one = nt.forecast_distribution(parsed, question, a["reasoning"])
        declared = one.declared_percentiles
        today_points = [p for p in declared if p.value == EDGE_43324]
        assert len(today_points) == 1 and today_points[0].percentile == pytest.approx(config.NUMERIC_OUTSIDE_MARGIN)
        rest = [p for p in declared if p.value != EDGE_43324]
        assert [p.percentile for p in rest] == [p for p, _ in a["parsed"]]
        # 경계에 겹친 값은 템플릿 검사가 경계 바로 위(1초 안)로 옮겨요. 그 밖엔 글자 그대로.
        assert [p.value for p in rest] == pytest.approx([v for _, v in a["parsed"]], abs=1.0)


def test_43324_aggregate_matches_bot_outside_and_template_lost_it(run_43324_logged):
    # 다섯 예측의 경계 위 높이(봇이 뜻한 값) 0.4·0.2·0.2·0.1·0.2 → 중앙값 0.2 → 경계 뒤 80%.
    posted = _posted(run_43324_logged[0])
    assert _after(posted) == pytest.approx(0.80, abs=1e-6)


# ---- 시험 조건: 새 형식 '경계 밖 94%' -------------------------------------------------------

NEW_94_AT_BOUND = """(a) test answer meaning 'after the upper bound with 94%'.
Percentile 1: 2027-02-15
Percentile 5: 2027-05-01
Percentile 10: 2027-05-28
Percentile 20: 2027-05-28
Percentile 40: 2027-05-28
Percentile 60: 2027-05-28
Percentile 80: 2027-05-28
Percentile 90: 2027-05-28
Percentile 95: 2027-05-28
Percentile 99: 2027-05-28
Probability after 2027-05-28: 94%"""

NEW_94_BEYOND = """(a) test answer meaning 'after the upper bound with 94%', percentiles written past the bound.
Percentile 1: 2027-02-15
Percentile 5: 2027-05-01
Percentile 10: 2027-06-15
Percentile 20: 2027-09-01
Percentile 40: 2028-03-01
Percentile 60: 2028-10-01
Percentile 80: 2029-09-01
Percentile 90: 2030-06-01
Percentile 95: 2031-01-01
Percentile 99: 2032-01-01
Probability after 2027-05-28: 94%"""


@pytest.mark.parametrize("answer", [NEW_94_AT_BOUND, NEW_94_BEYOND], ids=["at_bound", "beyond_bound"])
def test_new_format_94_percent_after_is_posted(frozen_now, answer):
    question = question_43324()
    report, _ = _run_bot(question, [answer])
    posted = _posted(report)
    assert _after(posted) >= 0.89
    assert _after(posted) == pytest.approx(0.94, abs=0.005)
    assert _at(posted, TODAY) <= 0.01
    _assert_metaculus_ok(posted, question)
    f096._assert_shown_is_posted(report)


NEW_94_NUMERIC = """(a) test answer meaning 'above the upper bound with 94%'.
Probability below 4000000.0: 0%
Percentile 1: 8000000
Percentile 5: 9800000
Percentile 10: 10000000
Percentile 20: 10000000
Percentile 40: 10000000
Percentile 60: 10000000
Percentile 80: 10000000
Percentile 90: 10000000
Percentile 95: 10000000
Percentile 99: 10000000
Probability above 10000000.0: 94%"""


def test_new_format_94_percent_above_numeric_is_posted():
    # 숫자형도 같은 함수를 써요. 백분위를 경계 값에 겹쳐 적어도 경계 밖 94%가 그대로 나가요.
    question = f096.question_46224()
    report, _ = _run_bot(question, [NEW_94_NUMERIC])
    posted = _posted(report)
    assert _after(posted) >= 0.89
    assert _after(posted) == pytest.approx(0.94, abs=0.005)
    _assert_metaculus_ok(posted, question)


def test_without_outside_line_repeated_bound_values_still_post_beyond_bound():
    # 경계 밖 줄이 없는 옛 형식 숫자형(46224 모양): 90% 지점 다섯 개 경계 값이면 템플릿처럼 경계 위 높이 = 첫 겹친 지점.
    question = f096.question_46224()
    answer = "\n".join(
        ["(a) old format."]
        + [f"Percentile {p}: {v}" for p, v in [(10, 9_000_000), (20, 9_500_000)]]
        + [f"Percentile {p}: 10000000" for p in (40, 60, 80, 90)]
    )
    report, _ = _run_bot(question, [answer])
    posted = _posted(report)
    assert _after(posted) == pytest.approx(0.60, abs=0.01)
    _assert_metaculus_ok(posted, question)


# ---- 지킴 시험: 보통 숫자형은 고치기 전(0fda65b, F096 뒤)과 같음 -----------------------------

GUARD_CASES = {
    "fixture_numeric": (lambda: f096.load_fixture_question("numeric"), None),
    "fixture_discrete": (lambda: f096.load_fixture_question("discrete"), None),
    "q46224_new_format": (f096.question_46224, [f096._new_format_answer(x, f096.EXTRA_46224) for x in f096.REASONING_46224]),
    "q46224_shifted": (f096.question_46224, [f096._shifted_answer(s) for s in f096.SHIFTS]),
    "q46224_both_closed": (lambda: f096._numeric_question(f096.LOW, f096.HIGH, False, False), None),
    "q46224_above_30": (f096.question_46224, [f096.ABOVE_30]),
}


def test_guard_snapshot_was_made_before_this_change():
    assert BEFORE["made_from_commit"].startswith("0fda65b")
    assert set(BEFORE["cases"]) == set(GUARD_CASES)


def _run_bot_with_target(question, answers, monkeypatch):
    """봇을 돌리면서 맞춤 합치기가 받은 목표(봇이 뜻한 누적 분포, 규칙으로 옮기기 전)도 꺼내요."""
    seen = {}
    original = nt.faithful_aggregate

    def spy(predictions, q):
        final, target = original(predictions, q)
        seen["target"] = target
        return final, target

    monkeypatch.setattr(nt, "faithful_aggregate", spy)
    report, _ = _run_bot(question, answers)
    return report, seen["target"]


# F097 전 0fda65b 값과 '규칙이 안 걸리는 칸'에서 허락하는 차이. 템플릿 정리(_standardize_cdf)가 10자리에서 반올림해서
# 두 계산 길(점으로 넘기기·칸 높이 바로 넘기기)이 1e-10 안에서 달라질 수 있어요. 둘 다 봇 목표와 1e-10 안이에요.
ROUNDING = 1e-9
# F097이 바꾸는 칸(규칙이 걸리는 경계 근처)에서 0fda65b 값과의 최대 차이. 46224 실제 답 0.022%p(계산), 넉넉히.
F097_MAX_CHANGE = 0.0005


def _assert_same_as_before_f097_aside(name, report, target, question):
    """지킴 시험의 뜻은 그대로(보통 숫자형 제출 = 0fda65b), F097 몫만 따로 봐요.
    - 칸 자리는 똑같아요.
    - Metaculus 규칙이 안 걸리는 칸(rule_feasible이 목표를 안 바꾸는 칸)은 0fda65b와 같아요(반올림 차이 ROUNDING 안).
    - 규칙이 걸리는 칸(봇이 경계 밖 0% 등이라 최소 확률을 깔아야 하는 칸)만 F097의 '규칙이 허락하는 목표'로 바뀌고,
      바뀐 크기는 F097_MAX_CHANGE 안이에요. 규칙이 안 걸리는 문제는 예전처럼 1e-12까지 똑같아요."""
    posted = _posted(report)
    saved = BEFORE["cases"][name]
    assert [p.value for p in posted] == saved["values"]
    heights = np.array([p.percentile for p in posted])
    before = np.array(saved["heights"])
    goal = nt.rule_feasible(target, question)
    binds = np.abs(goal - np.asarray(target)) > 1e-12
    if not binds.any():
        assert np.max(np.abs(heights - before)) < 1e-12
        return
    assert np.max(np.abs(heights[~binds] - before[~binds])) < ROUNDING
    assert np.max(np.abs(heights[binds] - goal[binds])) < ROUNDING
    assert np.max(np.abs(heights[binds] - before[binds])) < F097_MAX_CHANGE


@pytest.mark.parametrize("name", sorted(GUARD_CASES))
def test_ordinary_numeric_submission_is_unchanged(name, monkeypatch):
    # F030부터 숫자형 기본 합치기는 칸별 평균이에요. 이 지킴 시험은 F091이 보통 숫자형을 안 바꿨는지 보는 것이라
    # 그때 방식(칸별 중앙값, 설정 "median")으로 돌려 0fda65b와 똑같은지 봐요. 평균과의 차이는 tests/test_aggregation.py가 봐요.
    # F097부터는 Metaculus 규칙이 걸리는 경계 근처 칸만 '규칙이 허락하는 목표'로 바뀌어요(_assert_same_as_before_f097_aside).
    monkeypatch.setattr(config, "NUMERIC_AGGREGATION", "median")
    make, answers = GUARD_CASES[name]
    question = make()
    report, target = _run_bot_with_target(question, answers, monkeypatch)
    _assert_same_as_before_f097_aside(name, report, target, question)


# 다섯 예측이 모두 같은 답인 경우(가짜 AI 규칙 답이거나 답 하나를 되풀이): 평균 = 중앙값이라 기본 설정(평균)에서도 그대로예요.
SAME_ANSWER_CASES = ("fixture_numeric", "fixture_discrete", "q46224_both_closed", "q46224_above_30")


@pytest.mark.parametrize("name", SAME_ANSWER_CASES)
def test_ordinary_numeric_with_agreeing_forecasts_is_unchanged_by_the_mean(name, monkeypatch):
    assert config.NUMERIC_AGGREGATION == "mean"
    make, answers = GUARD_CASES[name]
    assert answers is None or len(set(answers)) == 1
    question = make()
    report, target = _run_bot_with_target(question, answers, monkeypatch)
    _assert_same_as_before_f097_aside(name, report, target, question)


@pytest.mark.parametrize("name", ("q46224_new_format", "q46224_shifted"))
def test_ordinary_numeric_with_disagreeing_forecasts_now_uses_the_mean(name):
    # 다섯 예측이 다른 두 경우만 바뀌어요(F030이 뜻한 변화). 0fda65b 값과 다르고, 바뀐 분포도 Metaculus 규칙을 지켜요.
    # 칸별 평균이 맞는지는 tests/test_aggregation.py와 test_numeric_tails.py의 칸별 합치기 시험이 봐요.
    make, answers = GUARD_CASES[name]
    assert len(set(answers)) > 1
    question = make()
    report, _ = _run_bot(question, answers)
    posted = _posted(report)
    heights = np.array([p.percentile for p in posted])
    assert float(np.max(np.abs(heights - np.array(BEFORE["cases"][name]["heights"])))) > 1e-6
    _assert_metaculus_ok(posted, question)
    f096._assert_shown_is_posted(report)


# ---- 부탁 글 ------------------------------------------------------------------------


def _order(prompt: str, labels: list[str]) -> list[int]:
    return [prompt.index(label) for label in labels]


def test_date_prompt_asks_for_tails_today_and_after_line(run_43324_logged):
    _, llms = run_43324_logged
    prompts = llms["default"].prompts
    assert len(prompts) == config.PREDICTIONS_PER_RESEARCH_REPORT
    for prompt in prompts:
        labels = [f"Percentile {p}: YYYY-MM-DD" for p in config.NUMERIC_PERCENTILES]
        assert "Percentile 1: YYYY-MM-DD (oldest date)" in prompt
        assert "Percentile 99: YYYY-MM-DD (newest date)" in prompt
        assert len(re.findall(r"^Probability after 2027-05-28: XX%$", prompt, re.M)) == 1
        assert "Probability before" not in prompt.split("Formatting Instructions")[1].replace("'Probability before'", "")
        assert _order(prompt, labels + ["Probability after 2027-05-28: XX%"]) == sorted(
            _order(prompt, labels + ["Probability after 2027-05-28: XX%"])
        )
        assert "Today is 2026-12-08 and the question has not resolved" in prompt
        assert "every date you give should be 2026-12-08 or later" in prompt
        assert "Percentile 10: YYYY-MM-DD (oldest date)" not in prompt  # 템플릿 옛 형식이 남지 않음


def test_date_prompt_open_lower_bound_in_past_has_no_before_line(frozen_now):
    question = _date_question("2024-01-01", "2029-01-01", True, True)
    _, llms = _run_bot(question, None)
    for prompt in llms["default"].prompts:
        assert not re.search(r"^Probability before", prompt, re.M)
        assert re.search(r"^Probability after 2029-01-01: XX%$", prompt, re.M)


def test_date_prompt_open_lower_bound_in_future_has_before_line(frozen_now):
    question = _date_question("2027-06-01", "2030-01-01", True, False)
    _, llms = _run_bot(question, None)
    for prompt in llms["default"].prompts:
        assert len(re.findall(r"^Probability before 2027-06-01: XX%$", prompt, re.M)) == 1
        assert not re.search(r"^Probability after", prompt, re.M)
        assert prompt.index("Probability before 2027-06-01: XX%") < prompt.index("Percentile 1: YYYY-MM-DD")


def test_date_parser_is_told_to_skip_outside_lines(run_43324_logged):
    _, llms = run_43324_logged
    assert llms["parser"].prompts
    for prompt in llms["parser"].prompts:
        assert "'Probability after'" in prompt and "not percentiles" in prompt


# ---- 경계 밖 줄 읽기 (날짜 낱말) ------------------------------------------------------------


@pytest.mark.parametrize(
    "line, expected",
    [
        ("Probability after 2027-05-28: 94%", (None, 0.94)),
        ("Probability before 2027-06-01: 3%", (0.03, None)),
        ("**Probability after 2027-05-28:** ~92%", (None, 0.92)),
        ("- Probability after 2027-05-28T00:00:00Z: 90.5%", (None, 0.905)),
        ("Probability after 2027-05-28: soon", (None, None)),
        ("The probability after 2027-05-28 is 94%", (None, None)),
    ],
)
def test_read_outside_lines_date_words(line, expected):
    got = nt.read_outside_lines(line)
    assert got == (
        pytest.approx(expected[0]) if expected[0] is not None else None,
        pytest.approx(expected[1]) if expected[1] is not None else None,
    )


# ---- 오늘 점 규칙 ---------------------------------------------------------------------


def _pts(pairs):
    return [Percentile(percentile=p, value=v) for p, v in pairs]


def _day(text: str) -> float:
    return _ts(text + "T00:00:00Z")


MAY_2027 = [(0.1, _day("2027-05-01")), (0.5, _day("2027-05-20")), (0.9, _day("2027-05-27"))]


def test_grid_edge_matches_metaculus_continuous_range():
    assert nt._grid_edge_at_or_after(question_43324(), TODAY) == EDGE_43324
    assert nt._grid_edge_at_or_after(question_43324(), _ts("2026-12-05T15:00:00Z")) == _ts("2026-12-05T15:00:00Z")
    assert nt._grid_edge_at_or_after(question_43324(), LOWER_43324) == LOWER_43324


def test_today_point_added_at_end_of_todays_cell_with_tiny_height():
    knots = nt.tail_knots(_pts(MAY_2027), question_43324(), None, None, now=RUN_NOW)
    assert (knots[0].percentile, knots[0].value) == (pytest.approx(config.NUMERIC_OUTSIDE_MARGIN), EDGE_43324)
    assert [(p.percentile, p.value) for p in knots[1:]] == MAY_2027


def test_today_point_stays_at_midnight_when_bot_expects_it_within_todays_cell():
    # 봇의 1% 지점이 오늘~칸 끝 사이(12-10)면 칸 끝으로 밀지 않고 오늘 0시에 둬요.
    pts = [(0.01, _day("2026-12-10"))] + MAY_2027
    knots = nt.tail_knots(_pts(pts), question_43324(), None, None, now=RUN_NOW)
    assert (knots[0].percentile, knots[0].value) == (pytest.approx(config.NUMERIC_OUTSIDE_MARGIN), TODAY)
    assert [(p.percentile, p.value) for p in knots[1:]] == pts


def test_today_point_keeps_bot_percentile_before_today():
    # 봇이 10% 지점을 지난 날짜에 두면(되돌아본 날짜를 묻는 문제일 수 있음) 그 10%는 그대로, 오늘 점은 그 위에.
    pts = [(0.1, _day("2026-06-01")), (0.5, _day("2027-05-20")), (0.9, _day("2027-05-27"))]
    knots = nt.tail_knots(_pts(pts), question_43324(), None, None, now=RUN_NOW)
    assert (0.1, _day("2026-06-01")) in [(p.percentile, p.value) for p in knots]
    today = [p for p in knots if p.value == EDGE_43324]
    assert len(today) == 1 and today[0].percentile == pytest.approx(0.1 + config.NUMERIC_OUTSIDE_MARGIN)


def test_no_today_point_when_bot_already_put_a_point_on_today():
    pts = [(0.01, TODAY)] + MAY_2027
    knots = nt.tail_knots(_pts(pts), question_43324(), None, None, now=RUN_NOW)
    assert [(p.percentile, p.value) for p in knots] == pts


def test_no_today_point_when_today_is_outside_the_range():
    future = _date_question("2027-01-01", "2030-01-01", False, True)
    pts = [(0.1, _day("2027-06-01")), (0.9, _day("2029-01-01"))]
    assert [(p.percentile, p.value) for p in nt.tail_knots(_pts(pts), future, None, None, now=RUN_NOW)] == pts


def test_no_today_point_when_no_bot_point_is_after_today():
    pts = [(0.1, _day("2023-01-01")), (0.9, _day("2026-01-01"))]
    knots = nt.tail_knots(_pts(pts), question_43324(), None, None, now=RUN_NOW)
    assert [(p.percentile, p.value) for p in knots] == pts


def test_numeric_questions_get_no_today_point():
    knots = nt.tail_knots(_pts(f096.SIX), f096.question_46224(), None, None, now=RUN_NOW)
    assert [(p.percentile, p.value) for p in knots] == f096.SIX
    # 범위가 '오늘'의 초 단위 시각(약 17억 9천만)을 품는 숫자형(예: 10억~30억)에도 오늘 점은 없어요.
    wide = f096._numeric_question(1e9, 3e9, True, True)
    pts = [(0.1, 1.2e9), (0.5, 2.0e9), (0.9, 2.8e9)]
    assert 1e9 < TODAY < 3e9
    assert [(p.percentile, p.value) for p in nt.tail_knots(_pts(pts), wide, None, None, now=RUN_NOW)] == pts


def test_backtest_today_point_uses_the_cutoff_not_the_real_today():
    # 9조: 채점(기준 날짜가 붙은 문제)이면 오늘 점은 기준 날짜 바로 앞 순간의 날짜예요. 진짜 오늘을 안 써요.
    question = _date_question("2024-01-01", "2028-01-01", False, True)
    set_research_cutoff(question, "2025-03-10T12:00:00Z")
    pts = [(0.1, _day("2026-01-01")), (0.9, _day("2027-06-01"))]
    knots = nt.tail_knots(_pts(pts), question, None, None)
    today = [p for p in knots if p.percentile == pytest.approx(config.NUMERIC_OUTSIDE_MARGIN)]
    assert len(today) == 1 and today[0].value == nt._grid_edge_at_or_after(question, _day("2025-03-10"))
    assert _day("2025-03-10") <= today[0].value < _day("2025-03-10") + (4 * 365 + 1) * DAY / 200
    # 자정 딱인 기준 날짜는 전날(부탁 글 'Today is'와 같은 날)
    midnight = _date_question("2024-01-01", "2028-01-01", False, True, number=900092)
    set_research_cutoff(midnight, "2025-03-10T00:00:00Z")
    assert nt.today_value(midnight) == _day("2025-03-09")


def test_outside_and_today_points_together_on_open_lower_bound_in_past():
    # 아래 경계 열림(지난 날짜): 줄을 안 받아서 경계 점은 없고, 오늘 점만. 제출 분포 아래 밖은 Metaculus 최소(0.1%) 근처.
    question = _date_question("2024-01-01", "2029-01-01", True, True)
    pts = [(0.1, _day("2027-06-01")), (0.5, _day("2028-01-01")), (0.9, _day("2028-09-01"))]
    knots = nt.tail_knots(_pts(pts), question, None, 0.05, now=RUN_NOW)
    assert knots[0].value == nt._grid_edge_at_or_after(question, TODAY)
    assert (pytest.approx(0.95), _ts("2029-01-01T00:00:00Z")) == (knots[-1].percentile, knots[-1].value)


# ---- 날짜형 끝까지 (가짜 AI 규칙 답) ----------------------------------------------------------


@pytest.mark.parametrize(
    "lower, upper, open_lower, open_upper",
    [
        ("2022-05-29", "2027-05-28", False, True),  # 43324 모양
        ("2024-01-01", "2029-01-01", True, True),  # 아래 열림(지난 날짜)
        ("2027-06-01", "2030-01-01", True, False),  # 아래 열림(앞으로의 날짜)
        ("2025-01-01", "2028-01-01", False, False),  # 둘 다 닫힘
    ],
)
def test_date_end_to_end_with_fake_ai_is_accepted(frozen_now, lower, upper, open_lower, open_upper):
    question = _date_question(lower, upper, open_lower, open_upper)
    report, _ = _run_bot(question, None)
    posted = _posted(report)
    _assert_metaculus_ok(posted, question)
    f096._assert_shown_is_posted(report)
    if open_upper:
        assert _after(posted) == pytest.approx(FAKE_OUTSIDE_PERCENT / 100, abs=1e-6)
    lower_ts = _ts(lower + "T00:00:00Z")
    if lower_ts < TODAY:
        # 가짜 AI는 1% 지점을 오늘 바로 뒤(하루~이틀 뒤)에 둬요. 오늘이 든 칸 안의 확률은 봇이 '곧 일어남'이라고 말한 몫이라
        # 그대로 둬요(Metaculus는 칸 안을 고르게 읽어서 일부가 오늘 앞으로 셈해져요). 그 칸 앞의 지난 날짜만 봐요.
        cell_start = max(p.value for p in posted if p.value <= TODAY)
        assert _at(posted, cell_start) <= 0.01
    elif open_lower:
        assert posted[0].percentile == pytest.approx(FAKE_OUTSIDE_PERCENT / 100, abs=1e-6)


# ---- 합치기·실패 대비·기록 ------------------------------------------------------------------


def test_date_aggregate_is_pointwise_median_of_what_each_forecast_meant(frozen_now):
    question = question_43324()
    dists = [
        nt.forecast_distribution([Percentile(percentile=p, value=v) for p, v in a["parsed"]], question, a["reasoning"])
        for a in ANSWERS
    ]
    import main as bot_main

    bot = bot_main.build_bot("test_questions", fake_llms())
    ours = asyncio.run(bot._aggregate_predictions(dists, question))
    final, target = nt.faithful_aggregate(dists, question)
    assert [p.percentile for p in ours.get_cdf()] == [p.percentile for p in final.get_cdf()]
    heights = np.array([p.percentile for p in ours.get_cdf()])
    middle = (target >= 0.05) & (target <= 0.95)
    assert float(np.max(np.abs(heights[middle] - target[middle]))) < 1e-6


def test_date_falls_back_to_template_aggregation_on_error(frozen_now, monkeypatch, caplog):
    import main as bot_main

    question = question_43324()
    dists = [NumericDistribution.from_question(_pts(MAY_2027), question) for _ in range(5)]

    def boom(*args, **kwargs):
        raise ValueError("boom")

    monkeypatch.setattr(nt, "faithful_aggregate", boom)
    bot = bot_main.build_bot("test_questions", fake_llms())
    with caplog.at_level(logging.WARNING):
        ours = asyncio.run(bot._aggregate_predictions(dists, question))
    template = asyncio.run(DateReport.aggregate_predictions(dists, question))
    assert [p.percentile for p in ours.get_cdf()] == [p.percentile for p in template.get_cdf()]
    assert any("템플릿 방식" in r.getMessage() for r in caplog.records)


def test_log_line_per_date_question(frozen_now, caplog):
    with caplog.at_level(logging.INFO, logger="bot.numeric_tails"):
        _run_bot(question_43324(), [a["reasoning"] for a in ANSWERS], LoggedParser())
    lines = [r.getMessage() for r in caplog.records if r.getMessage().startswith("📐 ")]
    assert len(lines) == 1, lines
    line = lines[0]
    assert line.startswith("📐 날짜 분포(F091): https://www.metaculus.com/questions/43324/")
    assert "예측 5개" in line and "경계 밖 앞 닫힘" in line
    past = re.search(r"오늘\(2026-12-08\) 앞 ([\d.]+)%", line)
    after = re.search(r"뒤 ([\d.]+)%", line)
    assert past and float(past.group(1)) <= 1
    assert after and float(after.group(1)) >= 79
    assert "50%=>2027-05-28" in line  # 50% 지점은 경계 뒤


# ---- 도움 함수 --------------------------------------------------------------------------


def _assert_metaculus_ok(cdf, question):
    f096._assert_metaculus_ok(cdf, question)
