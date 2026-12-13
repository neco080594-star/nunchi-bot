"""숫자형·단계형 분포 꼬리를 봇이 말한 그대로 제출하기 (F096).

왜: 봇은 10·20·40·60·80·90% 지점 여섯 개만 말하고, 템플릿은 열린 경계 바로 위·아래에 5%씩을 박고
그 사이를 직선으로 이었어요. 그리고 제출 전 '최소 확률 깔기'(_standardize_cdf)를 두 번 거쳐서
(예측 하나마다 한 번, 다섯 개 중앙값에 또 한 번) 분포가 한 번 더 밀렸어요.
12-12 시험 실행(07ff2e0)의 46224(미국 정부 지출, 400만~1,000만, 두 경계 열림)는 다섯 예측 모두
'10% 지점 7,600,000'인데 제출 분포의 10% 지점은 6,916,551, 400만 아래 5.08%, 700만 아래 10.14%였어요.

고친 것:
- 예측 부탁 글: 1·5·95·99% 지점과, 열린 경계마다 '경계 밖 확률' 한 줄(Probability below/above)을 더 받아요.
- 예측 하나: 봇이 말한 지점 + 경계 밖 확률 점(백분위와 어긋나지 않게 맞춤)으로 분포를 만들어요.
- 합치기: 다섯 예측의 '봇이 뜻한 누적 분포'(정리 전) 중앙값을 목표로 잡고, 제출 정리를 한 번 거친 뒤에도
  목표와 같게 나오도록 미리 맞춘 값을 넘겨요. 정리를 두 번 거치지 않아요. 보이는 값 = 제출하는 값.

시험 데이터: tests/fixtures/f096/46224_reasoning.json 은 07ff2e0 Actions 기록에서 꺼낸 46224 실제 AI 답 다섯 개예요.
새 형식에 더 필요한 값(1·5·95·99% 지점, 경계 밖 0%)은 이 시험이 정해서 끝 답에 끼워 넣어요.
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
from forecasting_tools import (
    DateQuestion,
    NumericDistribution,
    NumericQuestion,
    NumericReport,
    Percentile,
)
from forecasting_tools.data_models.data_organizer import DataOrganizer
from forecasting_tools.data_models.numeric_report import DateReport

from bot import config
from bot import numeric_tails as nt
from bot.dryrun import block_network
from bot.fake_llm import FakeLlm, fake_answer, fake_llms
from bot.fixtures import load_fixture_post_json, load_fixture_question

ROOT = Path(__file__).resolve().parent.parent
REASONING_46224 = json.loads(
    (ROOT / "tests" / "fixtures" / "f096" / "46224_reasoning.json").read_text(encoding="utf-8")
)
LOW, HIGH = 4_000_000.0, 10_000_000.0
CELL = (HIGH - LOW) / 200  # 201칸 분포의 한 칸 = 30,000


# ---- 문제 만들기 -----------------------------------------------------------------


def _numeric_question(lower, upper, open_lower, open_upper, kind="numeric"):
    """가짜 숫자형 문제 파일의 범위·열림만 바꿔서 문제 객체로. 46224 모양 = 400만~1,000만, 두 경계 열림."""
    post = load_fixture_post_json(kind)
    q = post["question"]
    q["open_lower_bound"] = open_lower
    q["open_upper_bound"] = open_upper
    q["scaling"].update(
        range_min=lower,
        range_max=upper,
        nominal_min=lower,
        nominal_max=upper,
        open_lower_bound=open_lower,
        open_upper_bound=open_upper,
    )
    return DataOrganizer.get_question_from_post_json(post)


def question_46224():
    return _numeric_question(LOW, HIGH, True, True)


def _date_question():
    return DateQuestion(
        question_text="When will the fictional Nunchiville tram open?",
        page_url="https://www.metaculus.com/questions/900099/",
        id_of_question=900099,
        id_of_post=900099,
        lower_bound=datetime(2027, 1, 1, tzinfo=timezone.utc),
        upper_bound=datetime(2032, 1, 1, tzinfo=timezone.utc),
        open_lower_bound=False,
        open_upper_bound=True,
    )


# ---- 46224 실제 답에 새 형식 값 끼워 넣기 ------------------------------------------

# 이 시험이 정한 새 형식 값: 다섯 예측 모두 같게. 봇의 90% 지점(848만~860만)보다 위, 10% 지점(760만)보다 아래.
EXTRA_46224 = {"below": 0, "p1": 7_100_000, "p5": 7_350_000, "p95": 8_800_000, "p99": 9_200_000, "above": 0}


def _new_format_answer(text: str, extra: dict) -> str:
    """실제 답의 끝 'Percentile 10~90' 여섯 줄은 그대로 두고, 새 형식 줄을 차례에 맞게 끼워요."""
    lines = text.rstrip().splitlines()
    assert lines[-6].startswith("Percentile 10:") and lines[-1].startswith("Percentile 90:"), lines[-6:]
    head, six = lines[:-6], lines[-6:]
    block = [f"Probability below 4000000.0: {extra['below']}%", f"Percentile 1: {extra['p1']}", f"Percentile 5: {extra['p5']}"]
    block += six
    block += [f"Percentile 95: {extra['p95']}", f"Percentile 99: {extra['p99']}", f"Probability above 10000000.0: {extra['above']}%"]
    return "\n".join(head + block)


def _stated(text: str) -> dict[int, float]:
    return {int(p): float(v) for p, v in re.findall(r"^Percentile (\d+): ([\d.]+)$", text, re.M)}


# ---- 진짜 봇 흐름 (가짜 AI) ---------------------------------------------------------


class ScriptedLlm(FakeLlm):
    """예측 자리(default)에서 정해 둔 답 글을 차례로 돌려줘요. 받은 부탁 글은 기록해요."""

    def __init__(self, answers: list[str]) -> None:
        super().__init__("default")
        self.answers = list(answers)

    async def _mockable_direct_call_to_model(self, prompt):  # type: ignore[override]
        response = await super()._mockable_direct_call_to_model(prompt)
        response.data = self.answers[(self.calls - 1) % len(self.answers)]
        return response


def _run_bot(question, answers: list[str] | None):
    """main.py 봇을 가짜 AI로 문제 하나에 돌려요. answers가 None이면 가짜 AI 규칙 답. 제출은 꺼요."""
    with block_network() as attempts:
        import main as bot_main

        llms = fake_llms()
        if answers is not None:
            llms["default"] = ScriptedLlm(answers)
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
    """Metaculus에 실제로 올라가는 누적 분포(publish_report_to_metaculus가 쓰는 get_cdf)."""
    return report.prediction.get_cdf()


def _quantile(cdf: list[Percentile], height: float) -> float:
    return float(np.interp(height, [p.percentile for p in cdf], [p.value for p in cdf]))


def _below(cdf: list[Percentile], value: float) -> float:
    return float(np.interp(value, [p.value for p in cdf], [p.percentile for p in cdf]))


def _assert_metaculus_ok(cdf: list[Percentile], question) -> None:
    """Metaculus가 받는 모양인지: 칸 수, 칸마다 최소·최대 증가, 열린 쪽 최소 0.1%, 닫힌 쪽 0과 1, 템플릿 검사."""
    heights = np.array([p.percentile for p in cdf])
    n = question.cdf_size
    assert len(heights) == n
    steps = np.diff(heights)
    assert steps.min() >= 0.01 / (n - 1) - 1e-9, steps.min()
    assert steps.max() <= 0.2 * 200 / (n - 1) + 1e-9, steps.max()
    if question.open_lower_bound:
        # 소수 계산 오차에도 0.1% 아래로 안 내려가요(Metaculus가 정확히 비교해도 통과하게).
        assert heights[0] >= 0.001
    else:
        assert heights[0] == 0.0
    if question.open_upper_bound:
        assert 1 - heights[-1] >= 0.001
    else:
        assert heights[-1] == 1.0
    # 템플릿 자체 검사(값·백분위 차례, 간격, 범위)도 통과해야 해요.
    NumericDistribution.from_question(cdf, question)


def _assert_shown_is_posted(report) -> None:
    """보이는 최종 예측(declared_percentiles를 이은 선)과 실제로 올라가는 칸 높이가 같아요."""
    shown = report.prediction.declared_percentiles
    posted = report.prediction.get_cdf()
    along = np.interp([p.value for p in posted], [p.value for p in shown], [p.percentile for p in shown])
    assert float(np.max(np.abs(along - np.array([p.percentile for p in posted])))) < 1e-9


@pytest.fixture(scope="module")
def run_46224():
    answers = [_new_format_answer(t, EXTRA_46224) for t in REASONING_46224]
    return _run_bot(question_46224(), answers)


# ---- 시험 데이터가 진짜 그 실행인지 ---------------------------------------------------


def test_fixture_is_the_real_07ff2e0_answers_and_template_reproduces_reviewer_numbers():
    # 리뷰어가 템플릿 함수로 다시 계산한 값(합친 분포): 10% 지점 7,223,105, 경계 밖 각 5.04%, 700만 아래 9.66%.
    assert len(REASONING_46224) == 5
    stated = [_stated(t) for t in REASONING_46224]
    assert all(s[10] == 7_600_000 for s in stated)
    assert sorted(s[90] for s in stated) == [8_480_000, 8_550_000, 8_600_000, 8_600_000, 8_600_000]
    question = question_46224()
    dists = [
        NumericDistribution.from_question([Percentile(percentile=p / 100, value=v) for p, v in s.items()], question)
        for s in stated
    ]
    template = asyncio.run(NumericReport.aggregate_predictions(dists, question))
    merged = template.declared_percentiles
    assert merged[0].percentile == pytest.approx(0.0504, abs=1e-4)
    assert 1 - merged[-1].percentile == pytest.approx(0.0504, abs=1e-4)
    assert _quantile(merged, 0.1) == pytest.approx(7_223_105, abs=1)
    assert _quantile(merged, 0.9) == pytest.approx(8_657_732, abs=1)
    assert _below(merged, 7_000_000) == pytest.approx(0.0966, abs=1e-4)
    # 실제로 올라간 분포는 정리를 한 번 더 거쳐서 더 밀렸어요.
    posted = template.get_cdf()
    assert _quantile(posted, 0.1) == pytest.approx(6_916_551, abs=1)


# ---- 시험 조건: 46224 실제 답 + 새 형식 값 → 제출 분포 --------------------------------


def test_46224_outside_bounds_at_most_one_percent_each(run_46224):
    posted = _posted(run_46224[0])
    assert posted[0].percentile <= 0.01
    assert 1 - posted[-1].percentile <= 0.01


def test_46224_ten_percent_point_is_what_the_bot_said(run_46224):
    posted = _posted(run_46224[0])
    assert abs(_quantile(posted, 0.1) - 7_600_000) <= CELL


def test_46224_ninety_percent_point_is_what_the_bot_said(run_46224):
    posted = _posted(run_46224[0])
    assert abs(_quantile(posted, 0.9) - 8_600_000) <= CELL


def test_46224_below_seven_million_at_most_three_percent(run_46224):
    posted = _posted(run_46224[0])
    assert _below(posted, 7_000_000) <= 0.03


def test_46224_every_stated_point_lands_within_one_cell(run_46224):
    # 다섯 예측이 말한 지점의 중앙값(템플릿과 같은 '누적 분포 중앙값' 방식)과 제출 분포가 한 칸 안에서 같아요.
    posted = _posted(run_46224[0])
    answers = [_stated(_new_format_answer(t, EXTRA_46224)) for t in REASONING_46224]
    for p in (1, 5, 10, 20, 40, 60, 80, 90, 95, 99):
        median_value = float(np.median([a[p] for a in answers]))
        assert abs(_quantile(posted, p / 100) - median_value) <= CELL, p


def test_46224_posted_shape_is_accepted(run_46224):
    posted = _posted(run_46224[0])
    _assert_metaculus_ok(posted, question_46224())
    # 칸마다 증가가 Metaculus 최소(5e-05)보다 소수 반올림에 안 걸릴 만큼 커요(평평한 꼬리에서도).
    assert np.diff([p.percentile for p in posted]).min() >= 5e-05 + 1e-6


def test_46224_shown_final_prediction_is_the_posted_one(run_46224):
    # 댓글·latest.md가 보여 주는 최종 예측(declared_percentiles)이 실제로 올라가는 값과 같아야 해요.
    report = run_46224[0]
    shown = report.prediction.declared_percentiles
    posted = _posted(report)
    assert [p.value for p in shown] == pytest.approx([p.value for p in posted])
    assert [p.percentile for p in shown] == pytest.approx([p.percentile for p in posted], abs=1e-9)


def test_46224_each_forecast_shows_the_bot_values(run_46224):
    # 예측 하나하나는 봇이 말한 지점을 그대로 들고 있어요(10조: 손대지 않음). 경계 밖 0%는 경계 위 점으로.
    report, llms = run_46224
    # 보고서에는 예측 하나하나가 안 남아서, 같은 답 글로 예측 하나를 만드는 함수를 직접 불러요.
    question = question_46224()
    text = _new_format_answer(REASONING_46224[0], EXTRA_46224)
    stated = _stated(text)
    parsed = [Percentile(percentile=p / 100, value=v) for p, v in stated.items()]
    one = nt.forecast_distribution(parsed, question, text)
    got = {round(p.percentile * 100, 6): p.value for p in one.declared_percentiles}
    for p, v in stated.items():
        assert got[p] == v
    assert got[0] == LOW
    assert got[100] == HIGH


# ---- 부탁 글 ------------------------------------------------------------------------


def test_prompt_asks_for_tails_and_outside_lines_for_open_bounds(run_46224):
    _, llms = run_46224
    prompts = llms["default"].prompts
    assert len(prompts) == config.PREDICTIONS_PER_RESEARCH_REPORT
    below = re.compile(r"^Probability below 4000000\.0( visitors)?: XX%$", re.M)
    above = re.compile(r"^Probability above 10000000\.0( visitors)?: XX%$", re.M)
    for prompt in prompts:
        for p in (1, 5, 10, 20, 40, 60, 80, 90, 95, 99):
            assert f"Percentile {p}: XX" in prompt
        assert len(below.findall(prompt)) == 1
        assert len(above.findall(prompt)) == 1
        # 차례: 아래 경계 밖 → 1% → ... → 99% → 위 경계 밖
        order = [below.search(prompt).start()]
        order += [prompt.index(f"Percentile {p}: XX") for p in (1, 5, 10, 20, 40, 60, 80, 90, 95, 99)]
        order += [above.search(prompt).start()]
        assert order == sorted(order)


def test_prompt_has_no_outside_line_for_closed_bound():
    # 가짜 숫자형 문제: 아래 경계 닫힘(10만), 위 경계 열림(90만).
    _, llms = _run_bot(load_fixture_question("numeric"), None)
    for prompt in llms["default"].prompts:
        assert "Probability below" not in prompt
        assert re.search(r"^Probability above 900000\.0( visitors)?: XX%$", prompt, re.M)


def test_parser_is_told_to_skip_outside_lines(run_46224):
    _, llms = run_46224
    parser_prompts = llms["parser"].prompts
    assert parser_prompts
    for prompt in parser_prompts:
        assert "Probability below" in prompt and "not percentiles" in prompt


# ---- 경계 밖 확률 줄 읽기 ----------------------------------------------------------------


def test_read_outside_lines_basic():
    text = "blah\nProbability below 4000000.0: 0%\nPercentile 1: 7100000\nProbability above 10000000.0: 30%\n"
    assert nt.read_outside_lines(text) == (0.0, pytest.approx(0.30))


@pytest.mark.parametrize(
    "line, expected",
    [
        ("Probability below 4,000,000 millions: 2.5%", 0.025),
        ("- Probability below 4000000: <1%", 0.01),
        ("**Probability below 4000000:** 0.5 %", 0.005),
        ("  Probability below 4000000 (lower bound): ~3%", 0.03),
        ("Probability below 4000000: 150%", None),
        ("The probability below 4000000 is tiny: 2%", None),
        ("Probability below 4000000: none", None),
    ],
)
def test_read_outside_lines_variants(line, expected):
    below, above = nt.read_outside_lines(line)
    assert above is None
    if expected is None:
        assert below is None
    else:
        assert below == pytest.approx(expected)


def test_read_outside_lines_last_answer_wins():
    text = "Draft:\nProbability above 10: 40%\n...\nFinal:\nProbability above 10: 20%\n"
    assert nt.read_outside_lines(text) == (None, pytest.approx(0.20))


def test_read_outside_lines_missing():
    assert nt.read_outside_lines("Percentile 10: 5\nPercentile 90: 9") == (None, None)


# ---- 경계 점 넣기 규칙 -----------------------------------------------------------------


def _pts(pairs):
    return [Percentile(percentile=p, value=v) for p, v in pairs]


SIX = [(0.1, 7.6e6), (0.2, 7.8e6), (0.4, 8.0e6), (0.6, 8.2e6), (0.8, 8.4e6), (0.9, 8.6e6)]


def test_knots_add_bound_points_from_stated_outside():
    knots = nt.tail_knots(_pts(SIX), question_46224(), below=0.0, above=0.03)
    assert (knots[0].percentile, knots[0].value) == (0.0, LOW)
    assert (knots[-1].percentile, knots[-1].value) == (pytest.approx(0.97), HIGH)
    assert [(p.percentile, p.value) for p in knots[1:-1]] == SIX


def test_knots_without_outside_lines_are_the_bot_points():
    knots = nt.tail_knots(_pts(SIX), question_46224(), below=None, above=None)
    assert [(p.percentile, p.value) for p in knots] == SIX


def test_knots_sort_the_parsed_points():
    knots = nt.tail_knots(_pts(list(reversed(SIX))), question_46224(), below=None, above=None)
    assert [(p.percentile, p.value) for p in knots] == SIX


def test_knots_keep_percentiles_when_outside_line_disagrees():
    # 10% 지점이 범위 안(760만)인데 '아래 경계 밖 25%'라고 하면 서로 어긋나요. 백분위가 먼저예요:
    # 경계 점은 10%보다 조금 아래(0.1 - 여유)로 맞춰요. 위쪽 '경계 밖 50%'도 90% 지점과 어긋나서 0.9 + 여유로.
    knots = nt.tail_knots(_pts(SIX), question_46224(), below=0.25, above=0.50)
    assert knots[0].value == LOW and knots[0].percentile == pytest.approx(0.1 - config.NUMERIC_OUTSIDE_MARGIN)
    assert knots[-1].value == HIGH and knots[-1].percentile == pytest.approx(0.9 + config.NUMERIC_OUTSIDE_MARGIN)


def test_knots_outside_line_fills_gap_between_points_across_bound():
    # 60% 지점 950만(안), 80% 지점 1,060만(밖) → 위 경계 높이는 0.6~0.8 사이. '위 경계 밖 30%' → 0.70.
    pts = _pts([(0.2, 7.8e6), (0.4, 8.6e6), (0.6, 9.5e6), (0.8, 10.6e6), (0.9, 11.2e6)])
    knots = nt.tail_knots(pts, question_46224(), below=None, above=0.30)
    assert (0.7, HIGH) in [(round(p.percentile, 9), p.value) for p in knots]
    assert [p.value for p in knots] == sorted(p.value for p in knots)


def test_knots_drop_points_exactly_on_bound_when_bound_point_is_added():
    pts = _pts([(0.2, 7.8e6), (0.6, 9.5e6), (0.8, HIGH), (0.9, HIGH)])
    knots = nt.tail_knots(pts, question_46224(), below=None, above=0.30)
    assert [p.value for p in knots].count(HIGH) == 1
    assert knots[-1].percentile == pytest.approx(0.70)


def test_knots_ignore_outside_lines_on_closed_bounds():
    closed = _numeric_question(LOW, HIGH, False, False)
    knots = nt.tail_knots(_pts(SIX), closed, below=0.05, above=0.05)
    assert [(p.percentile, p.value) for p in knots] == SIX


# ---- 위 경계 밖 30% ----------------------------------------------------------------------

# 60% 지점 850만(안), 80% 지점 1,010만(밖). 두 점을 그냥 직선으로 이으면 1,000만에서 0.7875라
# 위 경계 밖이 약 21%로 줄어요(템플릿). 봇은 '위 경계 밖 30%'라고 따로 말했고, 0.6~0.8 사이라 백분위와도 맞아요.
ABOVE_30 = """(a) test answer that means 'above the upper bound with 30%'.
Probability below 4000000.0: 0%
Percentile 1: 6000000
Percentile 5: 6600000
Percentile 10: 7000000
Percentile 20: 7400000
Percentile 40: 8000000
Percentile 60: 8500000
Percentile 80: 10100000
Percentile 90: 11000000
Percentile 95: 11500000
Percentile 99: 12500000
Probability above 10000000.0: 30%"""


def test_upper_outside_thirty_percent_is_posted():
    report, _ = _run_bot(question_46224(), [ABOVE_30])
    posted = _posted(report)
    assert 1 - posted[-1].percentile >= 0.25
    assert 1 - posted[-1].percentile == pytest.approx(0.30, abs=0.005)
    _assert_metaculus_ok(posted, question_46224())


# ---- 다섯 예측이 서로 다를 때: 칸마다 합치기(F030부터 기본 평균, 설정 "median"이면 F096 때 중앙값) ----------


def _shifted_answer(shift: float) -> str:
    base = {1: 7_100_000, 5: 7_350_000, 10: 7_600_000, 20: 7_800_000, 40: 8_000_000,
            60: 8_150_000, 80: 8_350_000, 90: 8_600_000, 95: 8_800_000, 99: 9_200_000}
    lines = ["(a) shifted test answer.", "Probability below 4000000.0: 0%"]
    lines += [f"Percentile {p}: {v + shift:.0f}" for p, v in base.items()]
    lines += ["Probability above 10000000.0: 0%"]
    return "\n".join(lines)


SHIFTS = [-600_000, -100_000, 0, 150_000, 700_000]  # 평균(+30,000)과 중앙값(0)이 달라요


@pytest.mark.parametrize("method, combine", [("median", np.median), ("mean", np.mean)])
def test_aggregate_is_pointwise_combination_of_what_each_forecast_meant(monkeypatch, method, combine):
    # 예측마다 봇이 뜻한 누적 분포(점 사이 직선)를 따로 계산해, 칸마다 다섯 개를 합친 값과 제출 분포를 비교해요.
    # F096 때는 중앙값만 봤어요. F030부터 기본이 평균이라 두 방식 모두 '정리 한 번 뒤 목표 그대로'인지 봐요.
    monkeypatch.setattr(config, "NUMERIC_AGGREGATION", method)
    answers = [_shifted_answer(s) for s in SHIFTS]
    report, _ = _run_bot(question_46224(), answers)
    posted = _posted(report)
    xs = np.array([p.value for p in posted])
    meant = []
    for text in answers:
        st = _stated(text)
        px = [LOW] + [st[p] for p in sorted(st)] + [HIGH]
        py = [0.0] + [p / 100 for p in sorted(st)] + [1.0]
        meant.append(np.interp(xs, px, py))
    expected = combine(np.array(meant), axis=0)
    heights = np.array([p.percentile for p in posted])
    middle = (expected >= 0.05) & (expected <= 0.95)  # Metaculus 최소 확률이 안 닿는 곳
    assert middle.sum() > 40  # 중앙값: 약 735만~880만 48칸, 평균은 더 넓어요
    assert float(np.max(np.abs(heights[middle] - expected[middle]))) < 1e-6
    _assert_shown_is_posted(report)


# ---- 꼬리가 길게 평평해도 Metaculus 최소보다 여유 -----------------------------------------------------

HIGH_ONLY = """(a) test answer: everything near the top of the range.
Probability below 4000000.0: 0%
Percentile 1: 9000000
Percentile 5: 9200000
Percentile 10: 9300000
Percentile 20: 9400000
Percentile 40: 9550000
Percentile 60: 9650000
Percentile 80: 9800000
Percentile 90: 9880000
Percentile 95: 9920000
Percentile 99: 9960000
Probability above 10000000.0: 0.5%"""


def test_long_flat_tail_keeps_margin_over_metaculus_minimum():
    report, _ = _run_bot(question_46224(), [HIGH_ONLY])
    posted = _posted(report)
    _assert_metaculus_ok(posted, question_46224())
    assert np.diff([p.percentile for p in posted]).min() >= 5e-05 + 1e-6
    assert _below(posted, 9_000_000) <= 0.015  # 봇: 900만 아래 1% (+ Metaculus 최소 깔림)
    _assert_shown_is_posted(report)


# ---- 제출 규칙 검사 ---------------------------------------------------------------------------------


def _cdf(heights, lower=LOW, upper=HIGH):
    xs = np.linspace(lower, upper, len(heights))
    return [Percentile(percentile=float(h), value=float(x)) for h, x in zip(heights, xs)]


def test_submittable_check_accepts_good_and_rejects_bad_shapes():
    open_q = question_46224()
    closed_q = _numeric_question(LOW, HIGH, False, False)
    good = np.linspace(0.002, 0.998, 201)
    nt._check_submittable(_cdf(good), open_q)
    bad_cases = [
        (np.linspace(0.0005, 0.998, 201), open_q),  # 열린 아래 밖 0.1% 미만
        (np.linspace(0.002, 0.9995, 201), open_q),  # 열린 위 밖 0.1% 미만
        (np.linspace(0.002, 0.998, 200), open_q),  # 칸 수
        (np.concatenate([[0.002, 0.00201], np.linspace(0.003, 0.998, 199)]), open_q),  # 증가가 너무 작음
        (np.concatenate([np.linspace(0.002, 0.3, 100), np.linspace(0.6, 0.998, 101)]), open_q),  # 한 칸에 30%
        (np.linspace(0.001, 1.0, 201), closed_q),  # 닫힌 아래가 0이 아님
        (np.linspace(0.0, 0.999, 201), closed_q),  # 닫힌 위가 1이 아님
    ]
    for heights, question in bad_cases:
        with pytest.raises(ValueError):
            nt._check_submittable(_cdf(heights), question)


# ---- 닫힌 경계·단계형·날짜형 --------------------------------------------------------------


def test_closed_bounds_get_no_outside_probability():
    both_closed = _numeric_question(LOW, HIGH, False, False)
    report, llms = _run_bot(both_closed, None)
    for prompt in llms["default"].prompts:
        assert "Probability below" not in prompt and "Probability above" not in prompt
        assert "Percentile 1: XX (lowest number value)" in prompt
    posted = _posted(report)
    _assert_shown_is_posted(report)
    assert posted[0].percentile == 0.0
    assert posted[-1].percentile == 1.0
    _assert_metaculus_ok(posted, both_closed)


@pytest.mark.parametrize("open_lower, open_upper", [(False, True), (True, False), (False, False)])
def test_small_closed_range_is_accepted(open_lower, open_upper):
    # 0~100(퍼센트 문제 모양). 템플릿은 닫힌 경계에서 '경계 + 범위의 1%' 안의 값을 그 자리로 옮겨서 칸이 겹쳐요.
    question = _numeric_question(0.0, 100.0, open_lower, open_upper)
    report, _ = _run_bot(question, None)
    posted = _posted(report)
    _assert_metaculus_ok(posted, question)
    _assert_shown_is_posted(report)
    for p in (10, 50, 90):
        assert abs(_quantile(posted, p / 100) - p) <= 100 / 200, p


def test_fixture_numeric_closed_lower_open_upper_is_accepted():
    question = load_fixture_question("numeric")
    report, _ = _run_bot(question, None)
    posted = _posted(report)
    assert posted[0].percentile == 0.0
    _assert_metaculus_ok(posted, question)


def test_discrete_is_accepted_and_follows_fake_answer():
    question = load_fixture_question("discrete")
    report, _ = _run_bot(question, None)
    posted = _posted(report)
    _assert_metaculus_ok(posted, question)
    _assert_shown_is_posted(report)
    # 가짜 AI: 위 경계(12개) 밖 확률을 FAKE_OUTSIDE_PERCENT로 말해요.
    from bot.fake_llm import FAKE_OUTSIDE_PERCENT

    assert 1 - posted[-1].percentile == pytest.approx(FAKE_OUTSIDE_PERCENT / 100, abs=1e-6)


def test_date_questions_use_the_same_faithful_aggregate():
    # F096 때는 날짜형을 템플릿 그대로 뒀어요. F091부터 날짜형도 숫자형과 같은 맞춤 합치기예요(정리 한 번, 보이는 값 = 제출 값).
    # 자세한 날짜형 시험은 tests/test_date_tails.py에 있어요.
    import main as bot_main

    question = _date_question()
    base = datetime(2027, 6, 1, tzinfo=timezone.utc).timestamp()
    day = 86400
    dists = [
        NumericDistribution.from_question(
            [Percentile(percentile=p, value=base + (k + i * 60) * day) for i, p in enumerate([0.1, 0.2, 0.4, 0.6, 0.8, 0.9])],
            question,
        )
        for k in range(5)
    ]
    bot = bot_main.build_bot("test_questions", fake_llms())
    ours = asyncio.run(bot._aggregate_predictions(dists, question))
    final, _ = nt.faithful_aggregate(dists, question)
    template = asyncio.run(DateReport.aggregate_predictions(dists, question))
    assert [p.percentile for p in ours.get_cdf()] == [p.percentile for p in final.get_cdf()]
    assert [p.percentile for p in ours.get_cdf()] != [p.percentile for p in template.get_cdf()]
    # 템플릿은 정리를 두 번 해서 가운데 지점이 밀려요. 맞춤 합치기는 다섯 예측 50% 지점(중앙값 k=2)에 한 칸 안으로 맞아요.
    cell = (question.upper_bound.timestamp() - question.lower_bound.timestamp()) / 200
    median_50 = base + (2 + 3 * 60) * day - 0.5 * 60 * day  # 40%와 60% 지점 사이 가운데
    assert abs(_quantile(ours.get_cdf(), 0.5) - median_50) <= cell
    _assert_shown_is_posted_values(ours)
    _assert_metaculus_ok(ours.get_cdf(), question)


def _assert_shown_is_posted_values(prediction) -> None:
    shown = prediction.declared_percentiles
    posted = prediction.get_cdf()
    along = np.interp([p.value for p in posted], [p.value for p in shown], [p.percentile for p in shown])
    assert float(np.max(np.abs(along - np.array([p.percentile for p in posted])))) < 1e-9


# ---- 맞춤이 실패하면 템플릿 방식으로 --------------------------------------------------------


def test_falls_back_to_template_aggregation_on_error(monkeypatch, caplog):
    import main as bot_main

    question = question_46224()
    dists = [NumericDistribution.from_question(_pts(SIX), question) for _ in range(5)]

    def boom(*args, **kwargs):
        raise ValueError("boom")

    monkeypatch.setattr(nt, "faithful_aggregate", boom)
    bot = bot_main.build_bot("test_questions", fake_llms())
    with caplog.at_level(logging.WARNING):
        ours = asyncio.run(bot._aggregate_predictions(dists, question))
    template = asyncio.run(NumericReport.aggregate_predictions(dists, question))
    assert [p.percentile for p in ours.get_cdf()] == [p.percentile for p in template.get_cdf()]
    assert any("템플릿 방식" in r.getMessage() for r in caplog.records)


def test_forecast_distribution_falls_back_to_template_points_when_knots_fail(monkeypatch):
    question = question_46224()

    def bad(*args, **kwargs):
        return _pts([(0.5, 9e6), (0.4, 8e6)])  # 차례가 틀린 점 → 템플릿 검사 실패

    monkeypatch.setattr(nt, "tail_knots", bad)
    one = nt.forecast_distribution(_pts(SIX), question, "Probability above 10000000.0: 3%")
    assert [(p.percentile, p.value) for p in one.declared_percentiles] == SIX


# ---- 로그 한 줄 -----------------------------------------------------------------------------


def test_log_line_per_numeric_question(caplog):
    with caplog.at_level(logging.INFO, logger="bot.numeric_tails"):
        _run_bot(question_46224(), [_new_format_answer(t, EXTRA_46224) for t in REASONING_46224])
    lines = [r.getMessage() for r in caplog.records if r.getMessage().startswith("📐 ")]
    assert len(lines) == 1, lines
    line = lines[0]
    assert "https://www.metaculus.com/questions/900002" in line
    assert "예측 5개" in line
    assert "10%=7600000" in line
    m = re.search(r"경계 밖 아래 ([\d.]+)% · 위 ([\d.]+)%", line)
    assert m and float(m.group(1)) <= 1 and float(m.group(2)) <= 1
