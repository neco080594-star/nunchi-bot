"""보고서에 모델별 답을 기록 (F032).

시험 조건: 보고서에 모델 이름과 각 답이 있음.

- 보고서(템플릿 ForecastReport)의 해설(= 공개 댓글, bot/comment.py)에서 예측마다
  '*Forecaster k* (model: 모델 이름): 답'(SUMMARY 칸)과 '## R1: Forecaster k Reasoning (model: 모델 이름)'
  (FORECASTS 칸 제목)으로 어느 모델이 그 답을 냈는지 보여요.
- 이름표는 '차례로 짐작'이 아니라 그 예측을 실제로 만든 모델이에요(bot/model_answers.py가 예측 객체마다 기록).
  그래서 이 시험은 가짜 모델이 추론 글에 적은 자기 이름(scripted answer from A/B)과 이름표를 대조해요.
- 문제마다 로그 한 줄 '🤖 모델별 답 (F032): …'을 남기고, 시험 실행 기록 latest.md에 '모델별 답 (F032)' 칸이 생겨요
  (Metaculus 댓글은 토큰 없이 못 읽어서, 감독과 다음 세션은 이 칸으로 봐요).

기대값은 가짜 모델이 말한 값이에요(손으로 적음).
"""
from __future__ import annotations

import asyncio
import logging
import re
from datetime import datetime, timezone

import pytest
from forecasting_tools import (
    DateQuestion,
    NumericDistribution,
    Percentile,
    PredictedOption,
    PredictedOptionList,
)
from forecasting_tools.data_models.data_organizer import DataOrganizer
from forecasting_tools.data_models.forecast_report import ReasonedPrediction

from bot import comment as cm
from bot import model_answers
from bot import run_report
from bot.dryrun import block_network
from bot.fake_llm import FakeLlm, fake_llms
from bot.fixtures import load_fixture_post_json, load_fixture_question

MODEL_A = "dryrun/fake-default"
MODEL_B = "dryrun/fake-forecaster_2"
MODEL_C = "dryrun/fake-forecaster_3"
TAG_MODEL = {"A": MODEL_A, "B": MODEL_B, "C": MODEL_C}
LINE_MARK = "🤖 모델별 답 (F032): "


class ScriptedModel(FakeLlm):
    """예측 자리 하나. 예측 부탁에는 정해 둔 답 글을 차례로 돌려줘요. delay초 쉬었다 답해요(늦게 끝나는 모델)."""

    def __init__(self, purpose: str, answers: list[str], delay: float = 0.0) -> None:
        super().__init__(purpose)
        self.answers = list(answers)
        self.delay = delay

    async def _mockable_direct_call_to_model(self, prompt):  # type: ignore[override]
        response = await super()._mockable_direct_call_to_model(prompt)
        if self.delay:
            await asyncio.sleep(self.delay)
        response.data = self.answers[(self.calls - 1) % len(self.answers)]
        return response


class BrokenModel(FakeLlm):
    async def _mockable_direct_call_to_model(self, prompt):  # type: ignore[override]
        self.calls += 1
        raise RuntimeError("model B is down")


def _run(questions, models: dict, caplog=None):
    with block_network() as attempts:
        import main as bot_main

        llms = fake_llms()
        llms.update(models)
        bot = bot_main.build_bot("test_questions", llms)
        bot.publish_reports_to_metaculus = False
        bot.folder_to_save_reports_to = None
        if caplog is not None:
            with caplog.at_level(logging.INFO):
                reports = asyncio.run(bot.forecast_questions(list(questions), return_exceptions=True))
        else:
            reports = asyncio.run(bot.forecast_questions(list(questions), return_exceptions=True))
    assert attempts == []
    for report in reports:
        assert not isinstance(report, BaseException), report
    return reports


def _binary(tag: str, percent: float) -> str:
    return f"(a) scripted answer from {tag}.\n(b) status quo.\n\nProbability: {percent}%"


_SUMMARY_LINE = re.compile(r"^\*Forecaster (\d+)\* \(model: ([^)\n]+)\): (.*)$", re.MULTILINE)
_HEADING = re.compile(r"^## R1: Forecaster (\d+) Reasoning \(model: ([^)\n]+)\)$", re.MULTILINE)


def _summary_lines(explanation: str) -> dict[int, tuple[str, str]]:
    return {int(k): (model, answer) for k, model, answer in _SUMMARY_LINE.findall(explanation)}


def _reasoning_blocks(explanation: str) -> dict[int, tuple[str, str]]:
    """FORECASTS 칸: 예측 번호 → (제목의 모델 이름, 그 제목 아래 글)."""
    heads = list(_HEADING.finditer(explanation))
    blocks = {}
    for i, head in enumerate(heads):
        end = heads[i + 1].start() if i + 1 < len(heads) else len(explanation)
        blocks[int(head.group(1))] = (head.group(2), explanation[head.end():end])
    return blocks


def _author(text: str) -> str:
    """추론 글에 가짜 모델이 적어 둔 자기 이름(A/B/C) → 실제 모델 이름."""
    tags = set(re.findall(r"scripted answer from ([ABC])\.", text))
    assert len(tags) == 1, text[:300]
    return TAG_MODEL[tags.pop()]


def _answer_lines(caplog) -> list[str]:
    return [r.getMessage() for r in caplog.records if r.getMessage().startswith(LINE_MARK)]


# ---- 예/아니오: 두 모델 ---------------------------------------------------------------------------


def test_report_names_the_model_and_the_answer_for_every_forecast(caplog):
    a = ScriptedModel("default", [_binary("A", p) for p in (10, 30, 50)])
    b = ScriptedModel("forecaster_2", [_binary("B", p) for p in (40, 90)])
    [report] = _run([load_fixture_question("binary")], {"default": a, "forecaster_2": b}, caplog)
    summary = _summary_lines(report.explanation)
    blocks = _reasoning_blocks(report.explanation)
    assert sorted(summary) == sorted(blocks) == [1, 2, 3, 4, 5]
    for k in range(1, 6):
        model, answer = summary[k]
        heading_model, text = blocks[k]
        # 이름표 = 그 추론 글을 실제로 쓴 모델, 답 = 그 글이 말한 확률
        assert model == heading_model == _author(text)
        stated = re.search(r"Probability: (\d+)%", text).group(1)
        assert answer == f"{float(stated)}%"
    # 예측 차례는 F031대로 A·B·A·B·A
    assert [summary[k][0] for k in range(1, 6)] == [MODEL_A, MODEL_B, MODEL_A, MODEL_B, MODEL_A]
    # 모델별 답 모음(손 계산): A 10·30·50, B 40·90
    by_model = {}
    for model, answer in summary.values():
        by_model.setdefault(model, []).append(answer)
    assert sorted(by_model[MODEL_A]) == ["10.0%", "30.0%", "50.0%"]
    assert sorted(by_model[MODEL_B]) == ["40.0%", "90.0%"]
    assert report.prediction == pytest.approx(0.40, abs=1e-12)  # 합치기는 그대로(F031)


def test_reasoning_under_each_heading_is_the_models_text_unchanged(caplog):
    # 10조: 추론 글은 제목 단계만 바뀌고 내용 그대로. 제목 줄에 모델 이름이 붙어도 차례는 맞아요.
    answers_a = [_binary("A", p) for p in (10, 30, 50)]
    answers_b = [_binary("B", p) for p in (40, 90)]
    a = ScriptedModel("default", answers_a)
    b = ScriptedModel("forecaster_2", answers_b)
    [report] = _run([load_fixture_question("binary")], {"default": a, "forecaster_2": b}, caplog)
    blocks = _reasoning_blocks(report.explanation)
    for k, (_, text) in blocks.items():
        assert text.strip() in {cm.nest(t, cm.REASONING_LEVEL).strip() for t in answers_a + answers_b}
    assert cm.sections_ok(report.explanation, 5)
    assert report.first_rationale.startswith(f"## R1: Forecaster 1 Reasoning (model: {MODEL_A})\n")
    assert "scripted answer from A." in report.first_rationale


def test_log_line_lists_each_models_answers_matching_the_report(caplog):
    a = ScriptedModel("default", [_binary("A", p) for p in (10, 30, 50)])
    b = ScriptedModel("forecaster_2", [_binary("B", p) for p in (40, 90)])
    question = load_fixture_question("binary")
    [report] = _run([question], {"default": a, "forecaster_2": b}, caplog)
    [line] = _answer_lines(caplog)
    summary = _summary_lines(report.explanation)

    def group(model):
        ks = [k for k in range(1, 6) if summary[k][0] == model]
        return f"[{model} {len(ks)}개] " + " | ".join(f"F{k} {summary[k][1]}" for k in ks)

    assert line == (
        f"{LINE_MARK}{question.page_url} · 예측 5개 · 모델 2개 · {group(MODEL_A)} · {group(MODEL_B)}"
    )
    assert "실패" not in line


def test_a_slow_first_model_still_gets_its_own_answers():
    # A가 늦게 답해서 B의 예측이 먼저 끝나도 이름표는 실제 쓴 모델이에요(끝난 차례로 짐작하지 않음).
    a = ScriptedModel("default", [_binary("A", p) for p in (10, 30, 50)], delay=0.05)
    b = ScriptedModel("forecaster_2", [_binary("B", p) for p in (40, 90)])
    [report] = _run([load_fixture_question("binary")], {"default": a, "forecaster_2": b})
    summary = _summary_lines(report.explanation)
    blocks = _reasoning_blocks(report.explanation)
    assert len(summary) == 5
    for k in range(1, 6):
        assert summary[k][0] == blocks[k][0] == _author(blocks[k][1])


def test_three_models_each_get_their_own_label(caplog):
    # 모델 셋이면 A·B·C·A·B: A 10%, B 80%, C 50%
    a = ScriptedModel("default", [_binary("A", 10)])
    b = ScriptedModel("forecaster_2", [_binary("B", 80)])
    c = ScriptedModel("forecaster_3", [_binary("C", 50)])
    question = load_fixture_question("binary")
    [report] = _run([question], {"default": a, "forecaster_2": b, "forecaster_3": c}, caplog)
    summary = _summary_lines(report.explanation)
    assert [summary[k] for k in range(1, 6)] == [
        (MODEL_A, "10.0%"), (MODEL_B, "80.0%"), (MODEL_C, "50.0%"), (MODEL_A, "10.0%"), (MODEL_B, "80.0%"),
    ]
    [line] = _answer_lines(caplog)
    assert line == (
        f"{LINE_MARK}{question.page_url} · 예측 5개 · 모델 3개 · [{MODEL_A} 2개] F1 10.0% | F4 10.0% · "
        f"[{MODEL_B} 2개] F2 80.0% | F5 80.0% · [{MODEL_C} 1개] F3 50.0%"
    )


def test_one_model_setting_labels_all_five_with_that_model(caplog):
    # 지금 설정(모델 하나)이면 다섯 줄 모두 같은 모델 이름이에요.
    a = ScriptedModel("default", [_binary("A", p) for p in (10, 20, 30, 60, 90)])
    question = load_fixture_question("binary")
    [report] = _run([question], {"default": a}, caplog)
    summary = _summary_lines(report.explanation)
    assert [summary[k][0] for k in range(1, 6)] == [MODEL_A] * 5
    assert sorted(answer for _, answer in summary.values()) == ["10.0%", "20.0%", "30.0%", "60.0%", "90.0%"]
    [line] = _answer_lines(caplog)
    assert line.startswith(f"{LINE_MARK}{question.page_url} · 예측 5개 · 모델 1개 · [{MODEL_A} 5개] F1 ")


def test_a_broken_model_is_left_out_of_the_report_and_counted_as_failed_in_the_log(caplog):
    # B가 늘 실패하면 보고서에는 A의 세 답만(Forecaster 1~3, 모두 A), 로그에 '실패 2번'과 B의 모델 이름·오류 종류.
    a = ScriptedModel("default", [_binary("A", p) for p in (10, 30, 50)])
    b = BrokenModel("forecaster_2")
    question = load_fixture_question("binary")
    [report] = _run([question], {"default": a, "forecaster_2": b}, caplog)
    summary = _summary_lines(report.explanation)
    assert sorted(summary) == [1, 2, 3]
    assert {model for model, _ in summary.values()} == {MODEL_A}
    assert sorted(answer for _, answer in summary.values()) == ["10.0%", "30.0%", "50.0%"]
    [line] = _answer_lines(caplog)
    error_type = report.errors[0].split(":", 1)[0]
    # F 번호는 댓글의 Forecaster 번호(남은 예측 1~3)예요. 예측 차례(0·2·4)가 아니에요.
    answers = " | ".join(f"F{k} {summary[k][1]}" for k in (1, 2, 3))
    assert line == (
        f"{LINE_MARK}{question.page_url} · 예측 3개 · 모델 1개 · [{MODEL_A} 3개] {answers}"
        f" · 실패 2번: [{MODEL_B}] {error_type} 2번"
    )


# ---- 기록이 고장 나도 예측과 보고서는 나가요 ------------------------------------------------------


def test_a_broken_log_line_does_not_stop_the_report(monkeypatch, caplog):
    def boom(*args, **kwargs):
        raise RuntimeError("log line broke")

    monkeypatch.setattr(model_answers, "answers_line", boom)
    a = ScriptedModel("default", [_binary("A", 30)])
    [report] = _run([load_fixture_question("binary")], {"default": a}, caplog)
    assert report.prediction == pytest.approx(0.30)
    assert len(_summary_lines(report.explanation)) == 5
    warnings = [r.getMessage() for r in caplog.records if r.levelno == logging.WARNING]
    assert any(m.startswith(LINE_MARK) and "줄을 못 만듦: RuntimeError: log line broke" in m for m in warnings)


def test_a_broken_lookup_labels_forecasts_not_recorded_and_keeps_the_report(monkeypatch, caplog):
    def boom(*args, **kwargs):
        raise RuntimeError("lookup broke")

    monkeypatch.setattr(model_answers, "who_made", boom)
    monkeypatch.setattr(model_answers, "answers_line", lambda *a, **k: f"{LINE_MARK} skipped in this test")
    a = ScriptedModel("default", [_binary("A", 30)])
    [report] = _run([load_fixture_question("binary")], {"default": a}, caplog)
    summary = _summary_lines(report.explanation)
    assert [summary[k] for k in range(1, 6)] == [(model_answers.NOT_RECORDED, "30.0%")] * 5
    assert cm.sections_ok(report.explanation, 5)


def test_model_name_lookup_never_raises():
    import main as bot_main

    bot = bot_main.build_bot("test_questions", fake_llms())
    assert bot._model_name("default") == MODEL_A
    assert bot._model_name("no_such_seat") == model_answers.NOT_RECORDED


def test_two_questions_keep_their_own_records(caplog):
    a = ScriptedModel("default", [_binary("A", 20)])
    b = ScriptedModel("forecaster_2", [_binary("B", 70)])
    first = load_fixture_question("binary")
    second_post = load_fixture_post_json("binary")
    second_post["id"] += 1
    second_post["question"]["id"] += 1
    second = DataOrganizer.get_question_from_post_json(second_post)
    reports = _run([first, second], {"default": a, "forecaster_2": b}, caplog)
    lines = _answer_lines(caplog)
    assert [line.split(" · ")[0] for line in lines] == [f"{LINE_MARK}{first.page_url}", f"{LINE_MARK}{second.page_url}"]
    for report, line in zip(reports, lines):
        assert len(_summary_lines(report.explanation)) == 5
        assert " · 예측 5개 · 모델 2개 · " in line
        assert f"[{MODEL_A} 3개]" in line and f"[{MODEL_B} 2개]" in line


# ---- 객관식·숫자형 ---------------------------------------------------------------------------------


def _multiple_choice(tag: str, percents: list[float]) -> str:
    options = ["Blue Party", "Green Party", "Orange Party", "Other"]
    lines = [f"(a) scripted answer from {tag}."] + [f"{o}: {p}%" for o, p in zip(options, percents)]
    return "\n".join(lines)


def test_multiple_choice_report_shows_each_models_option_answers(caplog):
    a = ScriptedModel("default", [_multiple_choice("A", [70, 20, 5, 5])])
    b = ScriptedModel("forecaster_2", [_multiple_choice("B", [10, 20, 40, 30])])
    question = load_fixture_question("multiple_choice")
    [report] = _run([question], {"default": a, "forecaster_2": b}, caplog)
    text = report.explanation
    summary = _summary_lines(text)
    assert [summary[k][0] for k in range(1, 6)] == [MODEL_A, MODEL_B, MODEL_A, MODEL_B, MODEL_A]
    # 객관식 답은 이름표 줄 아래 선택지 목록(템플릿 글 그대로)이에요. 다음 이름표 줄 전까지가 그 예측의 답이에요.
    starts = [m.start() for m in _SUMMARY_LINE.finditer(text)]
    end_of_list = text.index("### Research Summary")
    for i, start in enumerate(starts):
        chunk = text[start:(starts[i + 1] if i + 1 < len(starts) else end_of_list)]
        if MODEL_A in chunk.splitlines()[0]:
            assert "- Blue Party: 70.0%" in chunk and "- Orange Party: 5.0%" in chunk
        else:
            assert "- Blue Party: 10.0%" in chunk and "- Orange Party: 40.0%" in chunk
    [line] = _answer_lines(caplog)
    a_answer = "Blue Party 70.0%, Green Party 20.0%, Orange Party 5.0%, Other 5.0%"
    b_answer = "Blue Party 10.0%, Green Party 20.0%, Orange Party 40.0%, Other 30.0%"
    assert line == (
        f"{LINE_MARK}{question.page_url} · 예측 5개 · 모델 2개 · "
        f"[{MODEL_A} 3개] F1 {a_answer} | F3 {a_answer} | F5 {a_answer} · "
        f"[{MODEL_B} 2개] F2 {b_answer} | F4 {b_answer}"
    )


LOW, HIGH = 4_000_000.0, 10_000_000.0
BASE = {1: 7_100_000, 5: 7_350_000, 10: 7_600_000, 20: 7_800_000, 40: 8_000_000,
        60: 8_150_000, 80: 8_350_000, 90: 8_600_000, 95: 8_800_000, 99: 9_200_000}


def _numeric_question():
    post = load_fixture_post_json("numeric")
    q = post["question"]
    q["open_lower_bound"] = True
    q["open_upper_bound"] = True
    q["scaling"].update(
        range_min=LOW, range_max=HIGH, nominal_min=LOW, nominal_max=HIGH,
        open_lower_bound=True, open_upper_bound=True,
    )
    return DataOrganizer.get_question_from_post_json(post)


def _numeric(tag: str, shift: float) -> str:
    lines = [f"(a) scripted answer from {tag}.", "Probability below 4000000.0: 0%"]
    lines += [f"Percentile {p}: {v + shift:.0f}" for p, v in BASE.items()]
    lines += ["Probability above 10000000.0: 0%"]
    return "\n".join(lines)


def test_numeric_log_line_gives_each_forecasts_10_50_90_points(caplog):
    # A는 +190,000, B는 −260,000 옮긴 값. 50% 지점은 40%(8,000,000)와 60%(8,150,000)의 가운데 8,075,000에서 옮김(손 계산).
    # A: 10%=7,790,000 50%=8,265,000 90%=8,790,000 / B: 10%=7,340,000 50%=7,815,000 90%=8,340,000
    a = ScriptedModel("default", [_numeric("A", 190_000)])
    b = ScriptedModel("forecaster_2", [_numeric("B", -260_000)])
    question = _numeric_question()
    [report] = _run([question], {"default": a, "forecaster_2": b}, caplog)
    summary = _summary_lines(report.explanation)
    blocks = _reasoning_blocks(report.explanation)
    for k in range(1, 6):
        assert summary[k][0] == blocks[k][0] == _author(blocks[k][1])
    [line] = _answer_lines(caplog)
    a_answer = "10%=7,790,000 50%=8,265,000 90%=8,790,000"
    b_answer = "10%=7,340,000 50%=7,815,000 90%=8,340,000"
    assert line == (
        f"{LINE_MARK}{question.page_url} · 예측 5개 · 모델 2개 · "
        f"[{MODEL_A} 3개] F1 {a_answer} | F3 {a_answer} | F5 {a_answer} · "
        f"[{MODEL_B} 2개] F2 {b_answer} | F4 {b_answer}"
    )


# ---- 건식 실행(지금 설정 그대로, 4유형) -----------------------------------------------------------


def test_dryrun_reports_name_the_model_for_all_five_forecasts_of_every_type():
    from bot.dryrun import run_dryrun

    result = run_dryrun()
    assert result.ok
    for report in result.reports:
        summary = _summary_lines(report.explanation)
        assert [summary[k][0] for k in range(1, 6)] == [MODEL_A] * 5, report.question.page_url
        blocks = _reasoning_blocks(report.explanation)
        assert [blocks[k][0] for k in range(1, 6)] == [MODEL_A] * 5
        assert cm.sections_ok(report.explanation, 5)


# ---- 기록과 짝짓기 (bot/model_answers.py) ---------------------------------------------------------


def _prediction(value: float, text: str) -> ReasonedPrediction:
    return ReasonedPrediction(prediction_value=value, reasoning=text)


def test_who_made_matches_the_same_object_first():
    with model_answers.question_records():
        p1 = _prediction(0.3, "same words")
        p2 = _prediction(0.3, "same words")  # 내용이 같은 다른 예측
        model_answers.record(0, "default", MODEL_A, p1)
        model_answers.record(1, "forecaster_2", MODEL_B, p2)
        made = model_answers.who_made([p2, p1])
    assert [m.model for m in made] == [MODEL_B, MODEL_A]


def test_who_made_falls_back_to_equal_copies_once_each():
    # 템플릿이 예측을 복사해 넘겨도(지금은 안 그래요) 같은 내용의 기록을 한 번씩만 써서 짝지어요.
    with model_answers.question_records():
        p1 = _prediction(0.1, "from A")
        p2 = _prediction(0.9, "from B")
        model_answers.record(0, "default", MODEL_A, p1)
        model_answers.record(1, "forecaster_2", MODEL_B, p2)
        made = model_answers.who_made([p2.model_copy(), p1.model_copy(), p1.model_copy()])
    assert [None if m is None else m.model for m in made] == [MODEL_B, MODEL_A, None]


def test_unrecorded_predictions_are_labelled_not_recorded():
    with model_answers.question_records():
        made = model_answers.who_made([_prediction(0.5, "nobody")])
    assert made == [None]
    assert model_answers.model_label(None) == model_answers.NOT_RECORDED == "not recorded"


def test_records_outside_a_question_are_ignored_and_never_raise():
    p = _prediction(0.5, "outside")
    model_answers.record(0, "default", MODEL_A, p)  # 문제 밖: 아무 일도 안 함
    assert model_answers.who_made([p]) == [None]
    assert model_answers.failures() == []


def test_question_records_are_fresh_for_each_question():
    p = _prediction(0.5, "first question")
    with model_answers.question_records():
        model_answers.record(0, "default", MODEL_A, p)
        assert len(model_answers.records()) == 1
    with model_answers.question_records():
        assert model_answers.records() == []
        assert model_answers.who_made([p]) == [None]


def test_model_label_keeps_one_short_line_without_backticks():
    made = model_answers.Made(slot=0, purpose="default", model="weird`model\nname  x" + "y" * 200)
    label = model_answers.model_label(made)
    assert "`" not in label and "\n" not in label and "(" not in label and ")" not in label
    assert label.startswith("weirdmodel name x")
    assert len(label) <= model_answers.MODEL_LABEL_MAX


def _distribution(points: list[tuple[float, float]]) -> NumericDistribution:
    return NumericDistribution.model_construct(
        declared_percentiles=[Percentile(percentile=p, value=v) for p, v in points],
        open_upper_bound=True, open_lower_bound=True, upper_bound=1.0, lower_bound=0.0, zero_point=None,
    )


def test_compact_answers_for_each_type():
    binary = load_fixture_question("binary")
    assert model_answers.compact_answer(0.035, binary) == "3.5%"
    options = PredictedOptionList(predicted_options=[
        PredictedOption(option_name="Blue", probability=0.4), PredictedOption(option_name="Green", probability=0.6),
    ])
    assert model_answers.compact_answer(options, load_fixture_question("multiple_choice")) == "Blue 40.0%, Green 60.0%"
    # 숫자형: 봇이 말한 점 사이 직선으로 10·50·90% 지점(손 계산: 5%=0·15%=2,000 → 10%=1,000, 40%=2,000·60%=3,000 → 50%=2,500)
    numeric = _distribution([(0.05, 0.0), (0.15, 2000.0), (0.4, 2000.0), (0.6, 3000.0), (0.95, 4000.0)])
    assert model_answers.compact_answer(numeric, load_fixture_question("numeric")) == (
        "10%=1,000 50%=2,500 90%=3,857"
    )
    small = _distribution([(0.1, 0.25), (0.5, 3.5), (0.9, 12.75)])
    assert model_answers.compact_answer(small, load_fixture_question("discrete")) == "10%=0.25 50%=3.5 90%=12.75"
    day = datetime(2027, 3, 1, tzinfo=timezone.utc).timestamp()
    dates = _distribution([(0.1, day), (0.5, day + 86400 * 10), (0.9, day + 86400 * 100)])
    date_question = DateQuestion(
        question_text="Fictional date question?", page_url="https://www.metaculus.com/questions/900032/",
        id_of_question=900032, id_of_post=900032,
        lower_bound=datetime(2026, 1, 1, tzinfo=timezone.utc), upper_bound=datetime(2028, 1, 1, tzinfo=timezone.utc),
        open_lower_bound=False, open_upper_bound=True,
    )
    assert model_answers.compact_answer(dates, date_question) == "10%=2027-03-01 50%=2027-03-11 90%=2027-06-09"
    assert model_answers.compact_answer(_distribution([]), binary) == "?"  # 점이 없으면 물음표, 오류 없음


# ---- 해설 댓글 만들기 (bot/comment.py) ------------------------------------------------------------


def _comment(pieces):
    return cm.build_comment(
        "Will it happen?", "35.0%", [], [cm.ReportPiece(research="", summary="Short summary.", forecasts=pieces)]
    )


def test_comment_puts_the_model_next_to_each_forecaster():
    comment = _comment([
        cm.ForecastPiece("35.0%", "Reason one", model=MODEL_A),
        cm.ForecastPiece("40.0%", "Reason two", model=MODEL_B),
    ])
    assert f"*Forecaster 1* (model: {MODEL_A}): 35.0%\n*Forecaster 2* (model: {MODEL_B}): 40.0%\n" in comment.text
    assert f"## R1: Forecaster 1 Reasoning (model: {MODEL_A})\nReason one" in comment.text
    assert f"## R1: Forecaster 2 Reasoning (model: {MODEL_B})\nReason two" in comment.text
    assert comment.sections_ok and comment.rationales == 2


def test_comment_without_a_model_keeps_the_old_lines():
    comment = _comment([cm.ForecastPiece("35.0%", "Reason one")])
    assert "*Forecaster 1*: 35.0%\n" in comment.text
    assert "## R1: Forecaster 1 Reasoning\nReason one" in comment.text


def test_comment_cleans_a_strange_model_name():
    comment = _comment([cm.ForecastPiece("35.0%", "Reason one", model="a`b\n# c")])
    assert "*Forecaster 1* (model: ab # c): 35.0%" in comment.text
    assert comment.sections_ok


# ---- 시험 실행 기록 latest.md 칸 (bot/run_report.py) -----------------------------------------------

_LOG = "\n".join([
    "2026-12-14 07:22:00 INFO noise line",
    f"2026-12-14 07:22:01 INFO {LINE_MARK}https://www.metaculus.com/questions/43325 · 예측 5개 · 모델 1개 · "
    "[anthropic/claude-sonnet-5-5 5개] F1 3.0% | F2 2.0% | F3 3.0% | F4 5.0% | F5 3.0%",
    f"2026-12-14 07:23:01 INFO {LINE_MARK}https://www.metaculus.com/questions/46223 · 예측 4개 · 모델 2개 · "
    "[anthropic/claude-sonnet-5-5 3개] F1 A 40.0%, B 60.0% | F2 A 50.0%, B 50.0% | F4 A 45.0%, B 55.0% · "
    "[anthropic/claude-haiku-5-5 1개] F3 A 30.0%, B 70.0% · 실패 1번: [anthropic/claude-haiku-5-5] RuntimeError 1번",
])


def test_run_report_model_section_sums_models_and_failures():
    lines = run_report.model_section(_LOG)
    assert lines[0] == "## 모델별 답 (F032)"
    assert lines[2] == (
        "- 한 줄 판정: 문제 2개 · 예측 9개 · 모델 2개 "
        "(anthropic/claude-sonnet-5-5 8개, anthropic/claude-haiku-5-5 1개) · 실패 1번"
    )
    assert lines[4] == (
        "- https://www.metaculus.com/questions/43325 · 예측 5개 · 모델 1개 · "
        "[anthropic/claude-sonnet-5-5 5개] F1 3.0% | F2 2.0% | F3 3.0% | F4 5.0% | F5 3.0%"
    )
    assert lines[5].startswith("- https://www.metaculus.com/questions/46223 · 예측 4개 · 모델 2개 · ")
    assert len(lines) == 6


def test_run_report_model_section_without_lines():
    assert run_report.model_section("nothing here") == [
        "## 모델별 답 (F032)",
        "",
        "- 모델별 답 기록 없음 (F032 전 코드이거나, 봇이 예측까지 가지 못했어요)",
    ]


def test_run_report_model_section_flags_counts_that_do_not_add_up():
    log = (
        f"{LINE_MARK}https://www.metaculus.com/questions/1 · 예측 5개 · 모델 1개 · "
        "[x/model 4개] F1 3.0% | F2 2.0% | F3 3.0% | F4 5.0%"
    )
    verdict = run_report.model_section(log)[2]
    assert verdict.endswith(" · 주의: 모델별 수의 합이 예측 수와 다른 문제 1개")


def test_build_report_places_the_model_section_after_the_comment_section():
    report = run_report.build_report(_LOG, {"OUTCOME": "success"}, now=run_report.datetime(2026, 12, 14, tzinfo=run_report.timezone.utc))
    assert report.index("## 해설 댓글 (F095)") < report.index("## 모델별 답 (F032)") < report.index("## 문제 차례 (F098)")


def test_end_to_end_bot_log_goes_into_the_latest_md_section(caplog):
    a = ScriptedModel("default", [_binary("A", p) for p in (10, 30, 50)])
    b = ScriptedModel("forecaster_2", [_binary("B", p) for p in (40, 90)])
    question = load_fixture_question("binary")
    _run([question], {"default": a, "forecaster_2": b}, caplog)
    log = "\n".join(f"2026-12-14 07:22:00 INFO {r.getMessage()}" for r in caplog.records)
    lines = run_report.model_section(log)
    assert lines[2] == f"- 한 줄 판정: 문제 1개 · 예측 5개 · 모델 2개 ({MODEL_A} 3개, {MODEL_B} 2개) · 실패 0번"
    assert lines[4] == "- " + _answer_lines(caplog)[0][len(LINE_MARK):]
