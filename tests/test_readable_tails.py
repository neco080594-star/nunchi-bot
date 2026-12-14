"""경계 밖 확률이 큰 숫자형·단계형·날짜형의 '사람이 읽는 최종 예측' 글 (F099).

왜: 공개 해설 댓글의 'Final Prediction'과 latest.md '문제별 요약' 표의 '최종 예측' 칸은 템플릿 글 함수
(make_readable_prediction, get_percentiles_at_target_heights)가 10·20·40·60·80·90% 지점을 찾아 적어요. 그 높이가
분포 안에 없으면(경계 밖 확률이 10%를 넘으면) 경계 값으로 잘라서 '90% chance of value below <경계>'처럼 적었어요.
제출은 맞고 글만 틀렸어요.
- 43324 날짜형(9e88fda, 12-14 07:23 KST): 제출 '2027-05-28 뒤 94.00%'인데 댓글은 '10.00%~90.00% chance of value
  below 2027-05-28' 여섯 줄, 표는 '10%=2027-05-28 … 90%=2027-05-28'이라 '그 날짜 전 90%'로 거꾸로 읽혔어요.
- 45517 단계형(abad447): 제출 아래 경계 밖 16.00%인데 글은 '10% chance of value below 0.095'.

고친 것(bot/readable_tails.py): 분포에 안 닿는 지점은 빼고, 그쪽 경계 밖 확률을 한 줄로 적어요
('- 30.00% chance of value above 100.0 (outside the upper bound)', 표는 '100 초과 30.00% (위 경계 밖)',
날짜형은 '2027-05-28 뒤 94.00% (위 경계 밖)'). 지점이 모두 분포에 닿는 보통 예측은 글이 한 글자도 안 바뀌어요.

시험 방법은 리뷰어 재현과 같아요: 같은 예측 5개를 forecast_distribution → faithful_aggregate에 넣고 글을 봐요.
그리고 main.py 봇 흐름(가짜 AI)으로 실제 댓글·표 줄도 봐요.
"""
from __future__ import annotations

import logging
import re
from datetime import datetime, timezone

import numpy as np
import pytest
from forecasting_tools import (
    BinaryReport,
    DateQuestion,
    MultipleChoiceReport,
    NumericDistribution,
    NumericReport,
    Percentile,
    PredictedOption,
    PredictedOptionList,
)

import test_date_tails as f091
import test_numeric_tails as f096
from bot import numeric_tails as nt
from bot import readable_tails as rt
from bot.dryrun import _short_prediction
from bot.question_lines import report_row, short_prediction

DAY = 86400.0


# ---- 예측 만들기 (리뷰어 재현 방법) ---------------------------------------------------------


def _answer(percentiles: dict[int, object], below=None, above=None, below_label="", above_label="", date=False) -> str:
    """봇 답 글 모양: (아래 밖 줄) 백분위 1~99 (위 밖 줄)."""
    lines = ["(a) F099 test answer."]
    word_below, word_above = ("before", "after") if date else ("below", "above")
    if below is not None:
        lines.append(f"Probability {word_below} {below_label}: {below}%")
    lines += [f"Percentile {p}: {v}" for p, v in percentiles.items()]
    if above is not None:
        lines.append(f"Probability {word_above} {above_label}: {above}%")
    return "\n".join(lines)


def _numeric_final(question, percentiles: dict[int, float], below=None, above=None, copies=5):
    """같은 예측 copies개를 합친 제출 분포와 예측 하나."""
    lower, upper = nt.bound_numbers(question)
    text = _answer(percentiles, below, above, f"{lower}", f"{upper}")
    points = [Percentile(percentile=p / 100, value=float(v)) for p, v in percentiles.items()]
    one = nt.forecast_distribution(points, question, text)
    final, _ = nt.faithful_aggregate([one] * copies, question)
    return final, one


def _date_final(question, percentiles: dict[int, str], after=None, now=f091.RUN_NOW, copies=5):
    text = _answer(percentiles, above=after, above_label=nt._date_text(question.upper_bound), date=True)
    points = [
        Percentile(percentile=p / 100, value=datetime.fromisoformat(v).replace(tzinfo=timezone.utc).timestamp())
        for p, v in percentiles.items()
    ]
    one = nt.forecast_distribution(points, question, text, now=now)
    final, _ = nt.faithful_aggregate([one] * copies, question)
    return final, one


def upper_only_0_100():
    return f096._numeric_question(0.0, 100.0, False, True)


def lower_only_0_100():
    return f096._numeric_question(0.0, 100.0, True, False)


def both_open_0_100():
    return f096._numeric_question(0.0, 100.0, True, True)


# 리뷰어 값: 0~100(위만 열림), 80% 지점 110·'위 밖 30%'.
ABOVE_30 = {1: 10, 5: 20, 10: 30, 20: 40, 40: 60, 60: 80, 80: 110, 90: 130, 95: 140, 99: 160}
# 아래 거울: 0~100(아래만 열림), 20% 지점 -5·'아래 밖 25%'.
BELOW_25 = {1: -40, 5: -30, 10: -20, 20: -5, 40: 20, 60: 40, 80: 60, 90: 70, 95: 80, 99: 90}
# 두 쪽 다 15%.
BOTH_15 = {1: -30, 5: -20, 10: -5, 20: 10, 40: 40, 60: 60, 80: 90, 90: 105, 95: 120, 99: 130}
# 보통 예측: 위 밖 0.5%.
NORMAL = {1: 5, 5: 12, 10: 20, 20: 30, 40: 45, 60: 55, 80: 70, 90: 80, 95: 88, 99: 98}

# 43324 모양: 아래 경계 2022-05-29 닫힘, 위 경계 2027-05-28 열림, '뒤 94%'. 앞 지점 셋만 경계 안이에요.
AFTER_94 = {
    1: "2027-01-20", 5: "2027-04-10", 10: "2027-07-01", 20: "2027-10-01", 40: "2028-03-01",
    60: "2028-08-01", 80: "2029-03-01", 90: "2029-09-01", 95: "2030-01-01", 99: "2031-01-01",
}


# ---- 글이 제출과 맞는지 (줄마다 실제 제출 분포로 확인) --------------------------------------------

_LINE = re.compile(r"^- (\d+\.\d+)% chance of value (below|above) (.+?)(?: \(outside the (lower|upper) bound\))?$")


def _value(text: str, is_date: bool) -> float:
    if is_date:
        return datetime.strptime(text, "%Y-%m-%d %H:%M:%S UTC").replace(tzinfo=timezone.utc).timestamp()
    return float(text)


def _cdf_at(final: NumericDistribution, value: float) -> float:
    cdf = final.get_cdf()
    return float(np.interp(value, [p.value for p in cdf], [p.percentile for p in cdf]))


def wrong_lines(text: str, final: NumericDistribution, tolerance: float = 1e-4) -> list[str]:
    """글의 확률 줄 중 실제 제출 분포와 다른 확률을 말하는 줄. 'below V' = V 앞 누적, 'above V' = 1 - 누적."""
    lines = text.strip().splitlines()
    assert lines[0] == "Probability distribution:", text
    wrong = []
    for line in lines[1:]:
        found = _LINE.match(line)
        assert found, f"모르는 줄 모양: {line!r}"
        said = float(found.group(1)) / 100
        at = _cdf_at(final, _value(found.group(3), final.is_date))
        true = at if found.group(2) == "below" else 1 - at
        if abs(said - true) > tolerance:
            wrong.append(f"{line}  (제출 {true:.4%})")
    return wrong


# ---- 시험 조건 1: 숫자형 위 밖 30% -----------------------------------------------------------------


def test_upper_30_submission_is_30_and_template_text_was_wrong():
    # 재현: 제출은 위 경계 밖 30.00%인데, 템플릿 글은 '80%·90% chance of value below 100'이라고 적어요.
    final, _ = _numeric_final(upper_only_0_100(), ABOVE_30, below=None, above=30)
    assert 1 - final.get_cdf()[-1].percentile == pytest.approx(0.30, abs=5e-5)
    old = NumericReport.make_readable_prediction(final)
    assert "- 80.00% chance of value below 100.0\n" in old and "- 90.00% chance of value below 100.0\n" in old
    assert len(wrong_lines(old, final)) == 2


def test_upper_30_comment_text_says_30_outside_and_no_wrong_line():
    final, _ = _numeric_final(upper_only_0_100(), ABOVE_30, above=30)
    text = rt.readable_numeric(final)
    assert "- 30.00% chance of value above 100.0 (outside the upper bound)\n" in text
    assert "chance of value below 100.0" not in text
    assert wrong_lines(text, final) == []
    # 분포 안에 있는 지점(10·20·40·60%)은 템플릿 글 그대로예요.
    old = NumericReport.make_readable_prediction(final).splitlines()
    assert [line for line in old if line.startswith(("- 10.00%", "- 20.00%", "- 40.00%", "- 60.00%"))] == [
        line for line in text.splitlines() if line.startswith(("- 10.00%", "- 20.00%", "- 40.00%", "- 60.00%"))
    ]


def test_upper_30_table_cell_says_30_outside():
    final, _ = _numeric_final(upper_only_0_100(), ABOVE_30, above=30)
    cell = short_prediction(final, "numeric")
    assert "100 초과 30.00% (위 경계 밖)" in cell
    assert "80%=100" not in cell and "90%=100" not in cell
    assert cell.startswith("10%=")
    # 건식 실행·그림자 예측 요약(_short_prediction)도 같은 글이에요.
    assert _short_prediction(final) == cell


# ---- 시험 조건 2: 아래 거울 ---------------------------------------------------------------------


def test_lower_25_mirror():
    final, _ = _numeric_final(lower_only_0_100(), BELOW_25, below=25)
    assert final.get_cdf()[0].percentile == pytest.approx(0.25, abs=5e-5)
    old = NumericReport.make_readable_prediction(final)
    assert "- 10.00% chance of value below 0.0\n" in old and len(wrong_lines(old, final)) == 2
    text = rt.readable_numeric(final)
    assert text.splitlines()[1] == "- 25.00% chance of value below 0.0 (outside the lower bound)"
    assert "- 10.00% chance" not in text and "- 20.00% chance" not in text
    assert wrong_lines(text, final) == []
    cell = short_prediction(final, "numeric")
    assert cell.startswith("0 미만 25.00% (아래 경계 밖), 40%=")
    assert "10%=0" not in cell and "20%=0" not in cell


# ---- 시험 조건 3: 날짜형 43324 모양 (뒤 94%) ------------------------------------------------------


def test_date_43324_shape_after_94():
    question = f091.question_43324()
    final, _ = _date_final(question, AFTER_94, after=94)
    assert 1 - final.get_cdf()[-1].percentile == pytest.approx(0.94, abs=5e-5)
    old = NumericReport.make_readable_prediction(final)
    assert old.count("chance of value below 2027-05-28 00:00:00 UTC") == 6  # 고치기 전: 여섯 줄 모두 경계 날짜
    text = rt.readable_numeric(final)
    assert "- 94.00% chance of value above 2027-05-28 00:00:00 UTC (outside the upper bound)\n" in text
    assert "below 2027-05-28" not in text
    assert wrong_lines(text, final) == []
    cell = short_prediction(final, "date")
    assert "2027-05-28 뒤 94.00% (위 경계 밖)" in cell
    assert "=2027-05-28" not in cell


# ---- 두 쪽 다, 단계형 ------------------------------------------------------------------------------


def test_both_sides_outside_15():
    final, _ = _numeric_final(both_open_0_100(), BOTH_15, below=15, above=15)
    text = rt.readable_numeric(final)
    lines = text.splitlines()
    assert lines[1] == "- 15.00% chance of value below 0.0 (outside the lower bound)"
    assert lines[-1] == "- 15.00% chance of value above 100.0 (outside the upper bound)"
    assert [line[:8] for line in lines[2:-1]] == ["- 20.00%", "- 40.00%", "- 60.00%", "- 80.00%"]
    assert wrong_lines(text, final) == []
    cell = short_prediction(final, "numeric")
    assert cell.startswith("0 미만 15.00% (아래 경계 밖), 20%=") and cell.endswith(", 100 초과 15.00% (위 경계 밖)")


def test_discrete_upper_outside_20():
    # 단계형(가짜 문제 파일: 0~12, 위만 열림, 칸 경계 -0.5~12.5): 80% 지점 14·'위 밖 20%'.
    question = f096._numeric_question(-0.5, 12.5, False, True, kind="discrete")
    final, _ = _numeric_final(
        question, {1: 0, 5: 1, 10: 2, 20: 4, 40: 6, 60: 9, 80: 14, 90: 15, 95: 16, 99: 18}, above=20
    )
    assert 1 - final.get_cdf()[-1].percentile == pytest.approx(0.20, abs=5e-4)
    text = rt.readable_numeric(final)
    assert re.search(r"^- 20\.\d\d% chance of value above 12\.5 \(outside the upper bound\)$", text, re.M), text
    assert "chance of value below 12.5" not in text
    assert wrong_lines(text, final) == []


# ---- 지킴 시험: 경계 밖이 작은 보통 예측은 글이 한 글자도 안 바뀜 ----------------------------------


def _old_cell(prediction, date: bool = False) -> str:
    """고치기 전 표 칸 글(bot/question_lines.py, bot/dryrun.py 그대로)."""
    if date:
        return ", ".join(
            f"{p.percentile * 100:.0f}%={datetime.fromtimestamp(p.value, timezone.utc).date().isoformat()}"
            for p in prediction.get_percentiles_at_target_heights()
        )
    return ", ".join(f"{p.percentile * 100:.0f}%={p.value:g}" for p in prediction.get_percentiles_at_target_heights())


def test_normal_prediction_text_is_unchanged():
    final, one = _numeric_final(upper_only_0_100(), NORMAL, above=0.5)
    assert 1 - final.get_cdf()[-1].percentile == pytest.approx(0.005, abs=5e-5)
    assert rt.readable_numeric(final) == NumericReport.make_readable_prediction(final)
    assert short_prediction(final, "numeric") == _old_cell(final)
    assert _short_prediction(final) == _old_cell(final)
    assert rt.readable_numeric(one) == NumericReport.make_readable_prediction(one)


def test_46224_real_answers_text_is_unchanged(run_46224):
    report = run_46224[0]
    assert rt.readable_numeric(report.prediction) == NumericReport.make_readable_prediction(report.prediction)
    assert report_row(report)["prediction"] == _old_cell(report.prediction)
    assert f"*Final Prediction*: {NumericReport.make_readable_prediction(report.prediction)}" in report.explanation


def test_each_forecast_line_is_unchanged_even_when_final_is_outside():
    # 예측 하나(댓글 '*Forecaster k*' 줄)는 봇이 말한 지점을 그대로 들고 있어 1~99% 높이가 모두 닿아요.
    # 그래서 경계 밖이 30%여도 예측 하나의 글은 템플릿 그대로예요(봇이 말한 '80% chance below 110').
    for question, stated, below, above in [
        (upper_only_0_100(), ABOVE_30, None, 30),
        (lower_only_0_100(), BELOW_25, 25, None),
        (both_open_0_100(), BOTH_15, 15, 15),
    ]:
        _, one = _numeric_final(question, stated, below=below, above=above)
        assert rt.readable_numeric(one) == NumericReport.make_readable_prediction(one)
    _, one = _date_final(f091.question_43324(), AFTER_94, after=94)
    assert rt.readable_numeric(one) == NumericReport.make_readable_prediction(one)


def test_short_declared_list_is_template_text():
    # 선언 지점이 10개 이하면 템플릿은 그 지점을 그대로 적어요(모두 분포 위의 점이라 맞는 말). 그대로 둬요.
    question = upper_only_0_100()
    few = NumericDistribution.from_question(
        [Percentile(percentile=p, value=v) for p, v in [(0.1, 20.0), (0.3, 50.0), (0.6, 90.0), (0.7, 100.0)]], question
    )
    assert rt.readable_numeric(few) == NumericReport.make_readable_prediction(few)


def test_other_types_use_their_template_text():
    assert rt.readable(BinaryReport, 0.35) == BinaryReport.make_readable_prediction(0.35)
    options = PredictedOptionList(
        predicted_options=[PredictedOption(option_name="A", probability=0.6), PredictedOption(option_name="B", probability=0.4)]
    )
    assert rt.readable(MultipleChoiceReport, options) == MultipleChoiceReport.make_readable_prediction(options)
    final, _ = _numeric_final(upper_only_0_100(), ABOVE_30, above=30)
    assert rt.readable(NumericReport, final) == rt.readable_numeric(final)


def test_just_at_ninety_percent_reach_stays_template():
    # 위 밖이 딱 10%면 90% 지점이 경계에 닿아요: '90.00% chance of value below 100.0'은 맞는 말이라 그대로예요.
    final, _ = _numeric_final(
        upper_only_0_100(), {1: 5, 5: 12, 10: 20, 20: 30, 40: 45, 60: 60, 80: 80, 90: 100, 95: 110, 99: 120}, above=10
    )
    assert 1 - final.get_cdf()[-1].percentile == pytest.approx(0.10, abs=5e-5)
    assert rt.readable_numeric(final) == NumericReport.make_readable_prediction(final)
    assert wrong_lines(rt.readable_numeric(final), final) == []


# ---- main.py 봇 흐름: 실제 댓글과 표 줄 --------------------------------------------------------


def _final_block(explanation: str) -> str:
    head = "*Final Prediction*: "
    start = explanation.index(head) + len(head)
    end = explanation.index("\n*", start)
    return explanation[start:end] + "\n"


def _assert_forecast_lines_are_template(explanation: str, one: NumericDistribution) -> None:
    """댓글 '*Forecaster k* (model: …): 글' 다섯 줄이 모두 예측 하나의 템플릿 글 그대로이고 뒤에 덧붙은 것이 없어요."""
    template = NumericReport.make_readable_prediction(one)
    for k in range(1, 6):
        pattern = rf"\*Forecaster {k}\*(?: \(model: [^)]*\))?: " + re.escape(template) + r"(?=\*Forecaster |\n)"
        assert len(re.findall(pattern, explanation)) == 1, (k, template)


def test_bot_comment_and_table_row_for_upper_30(caplog):
    question = upper_only_0_100()
    answer = _answer(ABOVE_30, above=30, above_label="100.0")
    with caplog.at_level(logging.INFO):
        report, _ = f096._run_bot(question, [answer])
    final = report.prediction
    # 제출 분포는 그대로: 같은 답을 리뷰어 방법으로 합친 것과 칸마다 같아요.
    direct, _ = _numeric_final(question, ABOVE_30, above=30)
    assert [p.percentile for p in final.get_cdf()] == pytest.approx([p.percentile for p in direct.get_cdf()], abs=1e-12)
    block = _final_block(report.explanation)
    assert block == rt.readable_numeric(final)
    assert "- 30.00% chance of value above 100.0 (outside the upper bound)" in block
    assert wrong_lines(block, final) == []
    # 예측 줄 다섯 개(봇이 말한 '80% chance below 110')는 예측 하나의 템플릿 글 그대로예요.
    _, one = _numeric_final(question, ABOVE_30, above=30)
    _assert_forecast_lines_are_template(report.explanation, one)
    assert report.explanation.count("- 80.00% chance of value below 110.0") == 5
    assert "chance of value below 100.0" not in report.explanation
    assert "100 초과 30.00% (위 경계 밖)" in report_row(report)["prediction"]
    # 댓글 차례 검사(F095)도 그대로 통과해요.
    lines = [r.getMessage() for r in caplog.records if r.getMessage().startswith("💬 해설 댓글:")]
    assert len(lines) == 1 and " · 차례 맞음 · " in lines[0]


def test_bot_comment_for_date_after_94(frozen_now, caplog):
    question = f091.question_43324()
    answer = _answer(AFTER_94, above=94, above_label="2027-05-28", date=True)
    with caplog.at_level(logging.INFO):
        report, _ = f091._run_bot(question, [answer])
    final = report.prediction
    assert 1 - final.get_cdf()[-1].percentile == pytest.approx(0.94, abs=5e-5)
    block = _final_block(report.explanation)
    assert "- 94.00% chance of value above 2027-05-28 00:00:00 UTC (outside the upper bound)" in block
    assert "below 2027-05-28" not in block
    assert wrong_lines(block, final) == []
    assert "2027-05-28 뒤 94.00% (위 경계 밖)" in report_row(report)["prediction"]
    _, one = _date_final(question, AFTER_94, after=94)
    _assert_forecast_lines_are_template(report.explanation, one)
    lines = [r.getMessage() for r in caplog.records if r.getMessage().startswith("💬 해설 댓글:")]
    assert len(lines) == 1 and " · 차례 맞음 · " in lines[0]


def test_bot_comment_for_real_43324_answers(frozen_now):
    # 실제 AI 답(f9a27ca 43324 다섯 개, 답 해석도 실제 Haiku 값): 제출 경계 뒤 80.00%. 고치기 전 글은
    # 40~90% 지점을 모두 '…below 2027-05-28'로 적었어요(제출은 그 날짜 전 20%).
    report, _ = f091._run_bot(f091.question_43324(), [a["reasoning"] for a in f091.ANSWERS], f091.LoggedParser())
    final = report.prediction
    after = 1 - final.get_cdf()[-1].percentile
    assert after == pytest.approx(0.80, abs=5e-5)
    old = NumericReport.make_readable_prediction(final)
    assert len(wrong_lines(old, final)) >= 4
    block = _final_block(report.explanation)
    assert f"- {after:.2%} chance of value above 2027-05-28 00:00:00 UTC (outside the upper bound)" in block
    assert wrong_lines(block, final) == []
    assert block.count("chance of value below") == 2  # 10·20% 지점은 경계 안(제출과 같은 값)
    assert f"2027-05-28 뒤 {after * 100:.2f}% (위 경계 밖)" in report_row(report)["prediction"]


@pytest.fixture(scope="module")
def run_46224():
    answers = [f096._new_format_answer(t, f096.EXTRA_46224) for t in f096.REASONING_46224]
    return f096._run_bot(f096.question_46224(), answers)


@pytest.fixture
def frozen_now(monkeypatch):
    import bot.leak_guard
    import bot.question_context

    for module in (bot.leak_guard, bot.question_context, nt):
        monkeypatch.setattr(module, "prompt_now", lambda question: f091.RUN_NOW, raising=False)
    return f091.RUN_NOW
