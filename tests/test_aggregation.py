"""여러 번 예측 합치기 (F030).

시험 조건: 가짜 예측 5개로 합친 값이 기대값과 일치.

- 예/아니오: 다섯 확률의 중앙값(템플릿 그대로, 설계서 4장 '중앙값').
- 숫자형·단계형: 다섯 누적 분포의 칸별 평균(분포 평균 = 다섯 분포를 똑같이 섞은 분포).
  F096까지는 칸별 중앙값이었어요. 설정 bot/config.py NUMERIC_AGGREGATION("mean"/"median")으로 고를 수 있어요.
- 날짜형: 칸별 중앙값 그대로(DATE_AGGREGATION). F030은 숫자형만 말하고 날짜형은 대회에 안 나와요(F044).
  통과한 F091의 시험 조건(43324 실제 답 → 경계 뒤 79% 이상)이 중앙값 기준이라 바꾸지 않았어요.
- 객관식: 선택지마다 평균(템플릿 그대로). F030 범위 밖이라 지금 모습을 지키기만 해요.

기대값은 손으로 계산할 수 있게 골랐어요. 다섯 예측이 모두 같은 지점 x에서 20·40·40·60·90%를 말하면
x에서 합친 높이는 평균 (0.2+0.4+0.4+0.6+0.9)/5 = 0.50, 중앙값이면 0.40이에요. 그래서 둘이 구별돼요.
"""
from __future__ import annotations

import asyncio
import logging
import re
from datetime import datetime, timezone

import numpy as np
import pytest
from forecasting_tools import (
    DateQuestion,
    NumericDistribution,
    NumericReport,
    Percentile,
    PredictedOption,
    PredictedOptionList,
)
from forecasting_tools.data_models.data_organizer import DataOrganizer

from bot import config
from bot import numeric_tails as nt
from bot.dryrun import block_network
from bot.fake_llm import FakeLlm, fake_llms
from bot.fixtures import load_fixture_post_json, load_fixture_question

LOW, HIGH = 4_000_000.0, 10_000_000.0  # 46224 모양: 400만~1,000만, 두 경계 열림, 201칸(한 칸 30,000)
X = 7_990_000.0  # 4,000,000 + 133 × 30,000 → 제출 칸 133번이 정확히 이 값이에요
X_INDEX = 133
HEIGHTS_AT_X = [0.2, 0.4, 0.4, 0.6, 0.9]
MEAN_AT_X = 0.5  # (0.2 + 0.4 + 0.4 + 0.6 + 0.9) / 5 = 2.5 / 5 (손 계산)
MEDIAN_AT_X = 0.4


# ---- 문제와 봇 --------------------------------------------------------------------------------


def _numeric_question(lower=LOW, upper=HIGH, open_lower=True, open_upper=True):
    post = load_fixture_post_json("numeric")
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


class ScriptedLlm(FakeLlm):
    """예측 자리(default)에서 정해 둔 답 글을 차례로 돌려줘요."""

    def __init__(self, answers: list[str]) -> None:
        super().__init__("default")
        self.answers = list(answers)

    async def _mockable_direct_call_to_model(self, prompt):  # type: ignore[override]
        response = await super()._mockable_direct_call_to_model(prompt)
        response.data = self.answers[(self.calls - 1) % len(self.answers)]
        return response


def _bot():
    import main as bot_main

    bot = bot_main.build_bot("test_questions", fake_llms())
    bot.publish_reports_to_metaculus = False
    bot.folder_to_save_reports_to = None
    return bot


def _run_bot(question, answers: list[str]):
    """main.py 봇을 가짜 AI로 문제 하나에 돌려요(조사 → 예측 5번 → 합치기). 제출은 꺼요."""
    with block_network() as attempts:
        import main as bot_main

        llms = fake_llms()
        llms["default"] = ScriptedLlm(answers)
        bot = bot_main.build_bot("test_questions", llms)
        bot.publish_reports_to_metaculus = False
        bot.folder_to_save_reports_to = None
        reports = asyncio.run(bot.forecast_questions([question], return_exceptions=True))
    assert attempts == []
    report = reports[0]
    assert not isinstance(report, BaseException), report
    assert report.errors == []
    assert llms["default"].calls == config.PREDICTIONS_PER_RESEARCH_REPORT == 5
    return report


def _aggregate(predictions, question):
    return asyncio.run(_bot()._aggregate_predictions(predictions, question))


def _heights(dist: NumericDistribution) -> np.ndarray:
    return np.array([p.percentile for p in dist.get_cdf()])


def _values(dist: NumericDistribution) -> np.ndarray:
    return np.array([p.value for p in dist.get_cdf()])


# ---- 예/아니오: 중앙값 -----------------------------------------------------------------------------


def _binary_answer(percent: float) -> str:
    return f"(a) scripted binary answer.\n(b) status quo.\n\nProbability: {percent}%"


def test_binary_five_fake_forecasts_give_the_median():
    # 다섯 답 10·20·30·60·90% → 중앙값 30%(평균이면 42%). 봇 전체 흐름(조사 → 예측 5번 → 합치기)으로 확인해요.
    question = load_fixture_question("binary")
    report = _run_bot(question, [_binary_answer(p) for p in (10, 20, 30, 60, 90)])
    assert report.prediction == pytest.approx(0.30, abs=1e-12)
    assert report.prediction != pytest.approx(0.42)


def test_binary_median_of_an_even_count_is_the_middle_two_average():
    # 예측 하나가 실패해 네 개만 남으면: 10·20·60·90% → 가운데 둘(20·60)의 평균 40%.
    question = load_fixture_question("binary")
    assert _aggregate([0.1, 0.2, 0.6, 0.9], question) == pytest.approx(0.40, abs=1e-12)


def test_binary_is_not_changed_by_the_distribution_setting(monkeypatch):
    question = load_fixture_question("binary")
    for method in ("mean", "median"):
        monkeypatch.setattr(config, "NUMERIC_AGGREGATION", method)
        assert _aggregate([0.1, 0.2, 0.3, 0.6, 0.9], question) == pytest.approx(0.30, abs=1e-12)


# ---- 숫자형: 칸별 평균 -------------------------------------------------------------------------------

BASE = {1: 7_100_000, 5: 7_350_000, 10: 7_600_000, 20: 7_800_000, 40: 8_000_000,
        60: 8_150_000, 80: 8_350_000, 90: 8_600_000, 95: 8_800_000, 99: 9_200_000}
# 다섯 예측을 옮겨서 X(7,990,000)에 각각 20·40·40·60·90% 지점이 오게 해요.
# 20%: 7,800,000 + 190,000 / 40%: 8,000,000 − 10,000 (두 개) / 60%: 8,150,000 − 160,000 / 90%: 8,600,000 − 610,000
SHIFTS = [190_000, -10_000, -10_000, -160_000, -610_000]


def _shifted(shift: float) -> dict[int, float]:
    return {p: v + shift for p, v in BASE.items()}


def _numeric_answer(stated: dict[int, float]) -> str:
    lines = ["(a) scripted numeric answer.", "Probability below 4000000.0: 0%"]
    lines += [f"Percentile {p}: {v:.0f}" for p, v in stated.items()]
    lines += ["Probability above 10000000.0: 0%"]
    return "\n".join(lines)


def _meant(stated: dict[int, float], xs: np.ndarray) -> np.ndarray:
    """봇이 뜻한 누적 분포(경계 밖 0%, 점 사이 직선)를 저장소 코드 없이 직접 계산해요."""
    px = [LOW] + [stated[p] for p in sorted(stated)] + [HIGH]
    py = [0.0] + [p / 100 for p in sorted(stated)] + [1.0]
    return np.interp(xs, px, py)


def test_shifted_answers_say_the_chosen_heights_at_x():
    # 시험 데이터 자체 확인: X에서 다섯 예측이 정말 20·40·40·60·90%를 말해요.
    heights = [float(_meant(_shifted(s), np.array([X]))[0]) for s in SHIFTS]
    assert heights == pytest.approx(HEIGHTS_AT_X, abs=1e-12)
    assert float(np.mean(heights)) == pytest.approx(MEAN_AT_X)
    assert float(np.median(heights)) == pytest.approx(MEDIAN_AT_X)


@pytest.fixture(scope="module")
def numeric_report():
    return _run_bot(_numeric_question(), [_numeric_answer(_shifted(s)) for s in SHIFTS])


def test_numeric_five_fake_forecasts_give_the_mean_at_x(numeric_report):
    posted = numeric_report.prediction.get_cdf()
    assert posted[X_INDEX].value == pytest.approx(X)
    assert posted[X_INDEX].percentile == pytest.approx(MEAN_AT_X, abs=1e-6)
    assert abs(posted[X_INDEX].percentile - MEDIAN_AT_X) > 0.05


def test_numeric_posted_cdf_is_the_pointwise_mean_where_metaculus_minimum_does_not_reach(numeric_report):
    posted = numeric_report.prediction
    xs = _values(posted)
    expected = np.mean([_meant(_shifted(s), xs) for s in SHIFTS], axis=0)
    heights = _heights(posted)
    middle = (expected >= 0.05) & (expected <= 0.95)
    assert middle.sum() > 40
    assert float(np.max(np.abs(heights[middle] - expected[middle]))) < 1e-6
    # 꼬리는 Metaculus 최소 확률(열린 쪽 0.1% 이상, 칸마다 조금씩) 때문에 조금 달라요. 그래도 1%p 안이에요.
    assert float(np.max(np.abs(heights - expected))) < 0.01


def test_numeric_shown_final_prediction_is_the_posted_one(numeric_report):
    # 댓글·latest.md가 보여 주는 최종 예측(declared_percentiles)이 실제로 올라가는 값과 같아요(F096 그대로).
    shown = numeric_report.prediction.declared_percentiles
    posted = numeric_report.prediction.get_cdf()
    along = np.interp([p.value for p in posted], [p.value for p in shown], [p.percentile for p in shown])
    assert float(np.max(np.abs(along - np.array([p.percentile for p in posted])))) < 1e-9


def test_numeric_mean_is_wider_than_any_single_middle_forecast(numeric_report):
    # 섞은 분포는 다섯 예측의 생각을 모두 담아요: 10%~90% 사이 폭이 가운데 예측(옮김 −10,000) 하나보다 넓어요.
    posted = numeric_report.prediction.get_cdf()
    h = [p.percentile for p in posted]
    v = [p.value for p in posted]
    width = float(np.interp(0.9, h, v) - np.interp(0.1, h, v))
    middle_width = BASE[90] - BASE[10]
    assert width > middle_width


def _numeric_dists(question):
    return [
        NumericDistribution.from_question(
            nt.tail_knots(
                [Percentile(percentile=p / 100, value=v) for p, v in _shifted(s).items()], question, 0.0, 0.0
            ),
            question,
        )
        for s in SHIFTS
    ]


def test_median_setting_keeps_the_f096_way(monkeypatch):
    # 설정을 "median"으로 두면 F096까지처럼 칸별 중앙값이에요(X에서 40%).
    question = _numeric_question()
    monkeypatch.setattr(config, "NUMERIC_AGGREGATION", "median")
    merged = _aggregate(_numeric_dists(question), question)
    assert merged.get_cdf()[X_INDEX].percentile == pytest.approx(MEDIAN_AT_X, abs=1e-6)
    monkeypatch.setattr(config, "NUMERIC_AGGREGATION", "mean")
    merged = _aggregate(_numeric_dists(question), question)
    assert merged.get_cdf()[X_INDEX].percentile == pytest.approx(MEAN_AT_X, abs=1e-6)


def test_unknown_setting_is_refused(monkeypatch):
    question = _numeric_question()
    monkeypatch.setattr(config, "NUMERIC_AGGREGATION", "average")
    with pytest.raises(ValueError):
        nt.faithful_aggregate(_numeric_dists(question), question)
    with pytest.raises(ValueError):
        nt.simple_aggregate(_numeric_dists(question), question)


def test_config_settings_are_mean_for_numeric_and_median_for_dates():
    assert config.NUMERIC_AGGREGATION == "mean"
    assert config.DATE_AGGREGATION == "median"
    assert set(nt.AGGREGATION_METHODS) == {"mean", "median"}


def test_unknown_date_setting_is_refused(monkeypatch):
    question = _date_question()
    monkeypatch.setattr(config, "DATE_AGGREGATION", "mode")
    with pytest.raises(ValueError):
        nt.aggregation_method(question)
    # 숫자형 설정은 날짜형에 안 닿아요.
    monkeypatch.setattr(config, "DATE_AGGREGATION", "median")
    monkeypatch.setattr(config, "NUMERIC_AGGREGATION", "average")
    assert nt.aggregation_method(question) == "median"
    with pytest.raises(ValueError):
        nt.aggregation_method(_numeric_question())


# ---- 단계형: 같은 칸별 평균 · 날짜형: 중앙값 그대로 ----------------------------------------------------


def test_discrete_five_forecasts_give_the_mean():
    # 단계형 가짜 문제: -0.5~12.5, 14칸(0.5, 1.5, …). 4.5(5번 칸)에서 다섯 예측이 10·30·30·50·80%를 말해요.
    # 평균 (0.1 + 0.3 + 0.3 + 0.5 + 0.8) / 5 = 0.40, 중앙값 0.30 (손 계산).
    question = load_fixture_question("discrete")
    dists = [
        NumericDistribution.from_question(
            [Percentile(percentile=0.05, value=1.5), Percentile(percentile=h, value=4.5), Percentile(percentile=0.95, value=9.5)],
            question,
        )
        for h in (0.1, 0.3, 0.3, 0.5, 0.8)
    ]
    merged = _aggregate(dists, question)
    cdf = merged.get_cdf()
    assert cdf[5].value == pytest.approx(4.5)
    assert cdf[5].percentile == pytest.approx(0.40, abs=1e-6)
    assert len(cdf) == question.cdf_size == 14


def _date_dists(question):
    lower = question.lower_bound.timestamp()
    cell = (question.upper_bound.timestamp() - lower) / 200
    at = lambda i: lower + i * cell  # noqa: E731
    dists = [
        NumericDistribution.from_question(
            [Percentile(percentile=0.05, value=at(40)), Percentile(percentile=h, value=at(100)),
             Percentile(percentile=0.95, value=at(180))],
            question,
        )
        for h in HEIGHTS_AT_X
    ]
    return dists, at(100)


def test_date_keeps_the_median_by_default():
    # 날짜형: 2027-01-01 ~ 2032-01-01, 201칸. 가운데 칸(100번)에서 다섯 예측이 20·40·40·60·90%를 말해요 → 중앙값 40%.
    question = _date_question()
    dists, mid = _date_dists(question)
    cdf = _aggregate(dists, question).get_cdf()
    assert cdf[100].value == pytest.approx(mid)
    assert cdf[100].percentile == pytest.approx(MEDIAN_AT_X, abs=1e-6)


def test_date_mean_setting_gives_the_mean(monkeypatch):
    # 설정을 바꾸면 날짜형도 평균(50%)이 돼요. 숫자형 설정과는 따로예요.
    monkeypatch.setattr(config, "DATE_AGGREGATION", "mean")
    question = _date_question()
    dists, mid = _date_dists(question)
    cdf = _aggregate(dists, question).get_cdf()
    assert cdf[100].value == pytest.approx(mid)
    assert cdf[100].percentile == pytest.approx(MEAN_AT_X, abs=1e-6)


def test_numeric_setting_does_not_touch_dates(monkeypatch):
    monkeypatch.setattr(config, "NUMERIC_AGGREGATION", "mean")
    monkeypatch.setattr(config, "DATE_AGGREGATION", "median")
    question = _date_question()
    dists, _ = _date_dists(question)
    assert _aggregate(dists, question).get_cdf()[100].percentile == pytest.approx(MEDIAN_AT_X, abs=1e-6)


# ---- 맞춤이 실패하면: 템플릿 길, 설정한 방식으로 ----------------------------------------------------------


def test_fallback_uses_the_mean_too(monkeypatch, caplog):
    question = _numeric_question()
    dists = _numeric_dists(question)

    def boom(*args, **kwargs):
        raise ValueError("boom")

    monkeypatch.setattr(nt, "faithful_aggregate", boom)
    with caplog.at_level(logging.WARNING):
        ours = _aggregate(dists, question)
    # 템플릿 합치기(NumericReport.aggregate_predictions)와 같은 길에서 np.median만 np.mean으로 바꾼 값을 직접 계산해요.
    cdfs = [d.get_cdf() for d in dists]
    mean_cdf = [
        Percentile(value=cdfs[0][i].value, percentile=float(np.mean([c[i].percentile for c in cdfs])))
        for i in range(len(cdfs[0]))
    ]
    expected = NumericDistribution.from_question(mean_cdf, question)
    assert _heights(ours) == pytest.approx(_heights(expected), abs=1e-12)
    template = asyncio.run(NumericReport.aggregate_predictions(dists, question))
    assert float(np.max(np.abs(_heights(ours) - _heights(template)))) > 0.01  # 템플릿(중앙값)과는 달라요
    assert any("템플릿 방식" in r.getMessage() and "평균" in r.getMessage() for r in caplog.records)


def test_fallback_with_median_setting_is_exactly_the_template(monkeypatch):
    question = _numeric_question()
    dists = _numeric_dists(question)
    monkeypatch.setattr(nt, "faithful_aggregate", lambda *a, **k: (_ for _ in ()).throw(ValueError("boom")))
    monkeypatch.setattr(config, "NUMERIC_AGGREGATION", "median")
    ours = _aggregate(dists, question)
    template = asyncio.run(NumericReport.aggregate_predictions(dists, question))
    assert list(_heights(ours)) == list(_heights(template))


# ---- 객관식: 선택지마다 평균(템플릿 그대로 지킴) -------------------------------------------------------------


def test_multiple_choice_is_the_per_option_mean():
    question = load_fixture_question("multiple_choice")
    rows = [
        (0.5, 0.3, 0.1, 0.1),
        (0.4, 0.3, 0.2, 0.1),
        (0.6, 0.2, 0.1, 0.1),
        (0.2, 0.5, 0.2, 0.1),
        (0.3, 0.4, 0.2, 0.1),
    ]
    preds = [
        PredictedOptionList(
            predicted_options=[PredictedOption(option_name=n, probability=p) for n, p in zip(question.options, row)]
        )
        for row in rows
    ]
    merged = _aggregate(preds, question)
    got = {o.option_name: o.probability for o in merged.predicted_options}
    # 손 계산: Blue (0.5+0.4+0.6+0.2+0.3)/5 = 0.40, Green 1.7/5 = 0.34, Orange 0.8/5 = 0.16, Other 0.10
    assert got == pytest.approx({"Blue Party": 0.40, "Green Party": 0.34, "Orange Party": 0.16, "Other": 0.10})


# ---- 로그 한 줄 -------------------------------------------------------------------------------------------


def test_log_line_says_how_forecasts_were_combined(caplog, monkeypatch):
    question = _numeric_question()
    with caplog.at_level(logging.INFO, logger="bot.numeric_tails"):
        _aggregate(_numeric_dists(question), question)
    lines = [r.getMessage() for r in caplog.records if r.getMessage().startswith("📐 숫자 분포")]
    assert len(lines) == 1, lines
    assert re.search(r"예측 5개 칸별 평균으로 합침", lines[0]), lines[0]

    caplog.clear()
    monkeypatch.setattr(config, "NUMERIC_AGGREGATION", "median")
    with caplog.at_level(logging.INFO, logger="bot.numeric_tails"):
        _aggregate(_numeric_dists(question), question)
    lines = [r.getMessage() for r in caplog.records if r.getMessage().startswith("📐 숫자 분포")]
    assert "예측 5개 칸별 중앙값으로 합침" in lines[0]
