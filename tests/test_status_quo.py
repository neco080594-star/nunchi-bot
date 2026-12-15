"""현상 유지 쪽으로 살짝 당기는 옵션 (F038).

시험 조건(features.json): 옵션을 켜고 끄면 결과가 달라지는 시험 통과, 기본값 꺼짐.

설계서 2장 4조 '현상 유지에 무게'와 4장 보정 줄 '현상 유지 쪽으로 살짝 당기기, 채점으로 효과 확인 후에만 켬'.
- 방향: 예측 AI가 추론 글 (b)에 스스로 적은 '아무것도 안 바뀌면 나올 결과'(Yes/No)를 읽어요(bot/status_quo.py).
  못 읽으면(Yes/No가 없거나 둘 다 있으면) 그 예측은 당기지 않아요.
- 세기: 현상 유지 반대쪽 결과의 승산(확률/(1-확률))에 bot/config.py STATUS_QUO_NUDGE_ODDS_FACTOR(0.8)를 곱해요.
- 예측 하나하나를 당긴 뒤 F037 범위(2%~98%)로 자르고, 합치기는 그대로 중앙값이에요.
- 당긴 예측은 공개 댓글 예측 줄에 까닭을 적어요(운영 규칙 10조). 꺼져 있으면 아무것도 안 바뀌어요.

기대값은 손으로 계산했어요(각 시험의 주석, 승산 × 0.8).
"""
from __future__ import annotations

import asyncio
import json
import logging
import math
import random
import re
import statistics
from pathlib import Path

import pytest
from forecasting_tools.data_models.binary_report import BinaryPrediction

from bot import binary_limits as bl
from bot import comment as cm
from bot import config
from bot import status_quo as sq
from bot.dryrun import block_network
from bot.fake_llm import FakeLlm, fake_llms
from bot.fixtures import load_fixture_question

LINE_MARK = "🧲 현상 유지 당기기 (F038): "
REAL = json.loads((Path(__file__).parent / "fixtures" / "f038" / "binary_reasonings.json").read_text(encoding="utf-8"))
RANGE_NOTE = "kept within the bot's 2%–98% range"


@pytest.fixture
def nudge_on(monkeypatch):
    monkeypatch.setattr(config, "STATUS_QUO_NUDGE", True)


# ---- 기본값 ---------------------------------------------------------------------------------------


def test_default_is_off_with_odds_factor_0_8():
    assert config.STATUS_QUO_NUDGE is False
    assert config.STATUS_QUO_NUDGE_ODDS_FACTOR == 0.8
    assert sq.enabled() is False


# ---- (b)에 적은 현상 유지 결과 읽기 ------------------------------------------------------------------


@pytest.mark.parametrize(
    "text, expected",
    [
        ("(a) 20 days.\n(b) Status quo: No. None has left.\n(c) No scenario: quiet.", "no"),
        ("(a) t.\n(b) The status quo is Yes. The law is already in force.\n(c) x", "yes"),
        ("**(a)** t\n\n**(b) Status quo:** **No**.\n\n**(c) No scenario:** x", "no"),
        ("(b) Status quo outcome:** No. The threshold is far away.\n(c) x", "no"),
        # (c) 뒤의 'resolves No'는 읽지 않아요.
        ("(b) Status quo: the incumbent stays, so the question resolves Yes.\n(c) No scenario: it resolves No.", "yes"),
        # 'No change'의 No는 결과가 아니에요(뒤에 낱말). 'No.'만 결과예요.
        ("(b) Status quo: No change is expected, so the answer would be No.\n(c) x", "no"),
        ("(b) Status quo — No — since nothing has happened.\n(c) x", "no"),
        ("(b) Status quo: Yes (the treaty is already in force).\n(c) x", "yes"),
        ('(b) The status quo is "No".\n(c) x', "no"),
        ("(b) If nothing changes, the outcome is NO.\n(c) x", "no"),
        ("(b) Status quo: the record stands at $360M, so the status quo points to No.\n\n(c) x", "no"),
        # 못 읽음: 결과 낱말이 없음, 'No'가 꾸밈말로만 있음, 둘 다 있음, (b)가 없음, (b)가 현상 유지 칸이 아님.
        ("(b) Status quo: all six stay in the EU. This is the outcome if nothing changes.\n(c) x", None),
        ("(b) Status quo: No founding member has triggered Article 50.\n(c) x", None),
        ("(b) Status quo: unclear. Yes if the old rule counts, No if the new one does.\n(c) x", None),
        ("(b) Status quo: Yes, if the old rule counts; No, if the new one does.\n(c) x", None),
        # 반대쪽 낱말이 어떤 모양으로든 있으면 못 읽음(틀린 쪽으로 당기지 않으려고). 꾸밈말 No도 Yes를 막아요.
        ("(b) Status quo: No under the new rule. Under the old rule it is Yes.\n(c) x", None),
        ("(b) Status quo: No, though a Yes could come quickly.\n(c) x", None),
        ("(b) Status quo: Yes. No new law is needed.\n(c) x", None),
        ("(a) Time left: 20 days.\nProbability: 30%", None),
        ("(a) Time left.\n(b) The bill passed. Yes.\n(c) x", None),
        ("(b) Status quo: no founding member has left, so no.\n(c) x", None),
    ],
)
def test_reads_the_status_quo_the_forecaster_wrote_in_b(text, expected):
    assert sq.stated_status_quo(text) == expected


def test_real_reasonings_are_never_read_as_yes_and_86_of_90_as_no():
    # 실제 AI 예측 글 90개(시험 실행 7번·그림자 예측 2번, 4문제). 네 문제 모두 (b)에 현상 유지 = No라고 적었어요.
    # 손으로 읽은 결과: 86개는 'No'를 결과로 적음, 4개는 Yes/No 낱말 없이 설명만 함(43325 1·43327 1·46720 2).
    items = REAL["items"]
    assert len(items) == 90
    read = [sq.stated_status_quo(item["text"]) for item in items]
    assert read.count("yes") == 0
    assert read.count("no") == 86
    unread = sorted(item["question"] for item, r in zip(items, read) if r is None)
    assert unread == [43325, 43327, 46720, 46720]


# ---- 당기기 계산 -----------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "p, direction, expected",
    [
        (0.50, "no", 0.4 / 0.9),  # 승산 1 → 0.8: 0.4/0.9 = 44.44%
        (0.30, "no", 0.24 / 0.94),  # 25.53%
        (0.10, "no", 0.08 / 0.98),  # 8.16%
        (0.90, "no", 0.72 / 0.82),  # 87.80%
        (0.30, "yes", 0.30 / 0.86),  # 아니오 쪽 승산 × 0.8: 34.88%
        (0.90, "yes", 0.90 / 0.98),  # 아니오 쪽 승산 1/9 × 0.8: 0.9/(0.9+0.08) = 91.84%
        (0.30, None, 0.30),  # 못 읽으면 그대로
        (0.0, "no", 0.0),
        (1.0, "yes", 1.0),
        (0.0, "yes", 0.0),
        (1.0, "no", 1.0),
    ],
)
def test_nudge_multiplies_the_odds_against_the_status_quo_by_0_8(p, direction, expected):
    assert sq.nudge(p, direction) == pytest.approx(expected, abs=1e-12)


def test_nudge_moves_toward_the_status_quo_and_is_mirror_symmetric():
    rng = random.Random(38)
    for _ in range(3000):
        p = rng.random()
        to_no, to_yes = sq.nudge(p, "no"), sq.nudge(p, "yes")
        assert 0.0 <= to_no <= p <= to_yes <= 1.0
        assert to_yes == pytest.approx(1.0 - sq.nudge(1.0 - p, "no"), abs=1e-12)
        q = rng.random()
        if p < q:  # 순서가 안 바뀌어요(중앙값과 자르기 차례가 상관없어요)
            assert sq.nudge(p, "no") <= sq.nudge(q, "no")


def test_factor_one_changes_nothing_and_bad_factors_are_refused(monkeypatch):
    monkeypatch.setattr(config, "STATUS_QUO_NUDGE_ODDS_FACTOR", 1.0)
    assert sq.nudge(0.3, "no") == pytest.approx(0.3, abs=1e-15)
    for bad in (0.0, -0.5, 1.5, float("nan"), float("inf")):
        monkeypatch.setattr(config, "STATUS_QUO_NUDGE_ODDS_FACTOR", bad)
        with pytest.raises(ValueError):
            sq.nudge(0.3, "no")


def test_factor_follows_the_config(monkeypatch):
    monkeypatch.setattr(config, "STATUS_QUO_NUDGE_ODDS_FACTOR", 0.5)
    assert sq.nudge(0.5, "no") == pytest.approx(1 / 3)  # 승산 1 → 0.5
    assert sq.nudge(0.5, "yes") == pytest.approx(2 / 3)


# ---- 봇 코드 길: 답 해석 → 당기기 → 자르기 -------------------------------------------------------------


def _binary_prompt_forecast(monkeypatch, raw: float, reasoning: str, question=None) -> float:
    import main as bot_main

    async def fake_structure_output(*args, **kwargs):
        return BinaryPrediction(prediction_in_decimal=raw)

    monkeypatch.setattr(bot_main, "structure_output", fake_structure_output)
    llms = fake_llms()
    llms["default"] = ScriptedLlm([reasoning])
    bot = bot_main.build_bot("test_questions", llms=llms)
    question = question or load_fixture_question("binary")
    with block_network():
        prompt = 'The last thing you write is your final answer as: "Probability: ZZ%", 0-100'
        result = asyncio.run(bot._binary_prompt_to_forecast(question, prompt))
    return result.prediction_value


_NO = "(a) t.\n(b) Status quo: No. Nothing has happened yet.\n(c) No scenario: quiet.\n(d) Yes scenario: surprise.\n\nProbability: 30%"


def test_bot_code_path_off_keeps_the_answer(monkeypatch):
    assert _binary_prompt_forecast(monkeypatch, 0.30, _NO) == pytest.approx(0.30, abs=1e-15)


def test_bot_code_path_on_moves_30_percent_to_25_53(monkeypatch, nudge_on):
    assert _binary_prompt_forecast(monkeypatch, 0.30, _NO) == pytest.approx(0.24 / 0.94, abs=1e-12)


def test_bot_code_path_on_nudges_then_cuts_to_the_f037_range(monkeypatch, nudge_on):
    # 1% → 0.8016%(당김) → 2%(F037 자르기). 99%·Yes → 99.2% → 98%.
    assert _binary_prompt_forecast(monkeypatch, 0.01, _NO) == pytest.approx(0.02, abs=1e-15)
    yes = _NO.replace("Status quo: No.", "Status quo: Yes.")
    assert _binary_prompt_forecast(monkeypatch, 0.99, yes) == pytest.approx(0.98, abs=1e-15)


def test_parts_of_conditional_questions_are_not_nudged(monkeypatch, nudge_on):
    # 조건부 문제의 예/아니오 부분은 댓글에 까닭을 적는 자리가 없어서 당기지 않아요(대회에도 안 나와요).
    part = load_fixture_question("binary").model_copy(update={"conditional_type": "yes"})
    assert _binary_prompt_forecast(monkeypatch, 0.30, _NO, part) == pytest.approx(0.30, abs=1e-15)


# ---- 봇 전체 흐름(가짜 AI): 조사 → 예측 5번 → 당기기 → 자르기 → 합치기 → 댓글 ------------------------------


class ScriptedLlm(FakeLlm):
    """예측 자리(default)에서 정해 둔 답 글을 차례로 돌려줘요."""

    def __init__(self, answers: list[str]) -> None:
        super().__init__("default")
        self.answers = list(answers)

    async def _mockable_direct_call_to_model(self, prompt):  # type: ignore[override]
        response = await super()._mockable_direct_call_to_model(prompt)
        response.data = self.answers[(self.calls - 1) % len(self.answers)]
        return response


_STATUS = {
    "no": "No. Nothing has happened yet.",
    "yes": "Yes. The rule is already in force.",
    None: "the record stands and nothing has happened yet.",
}


def _answer(percent: str, status: str | None, tag: str = "") -> str:
    return (
        f"(a) scripted binary answer{tag}.\n(b) Status quo: {_STATUS[status]}\n"
        f"(c) No scenario: quiet.\n(d) Yes scenario: surprise.\n\nProbability: {percent}%"
    )


def _run(questions, texts: list[str], caplog=None):
    with block_network() as attempts:
        import main as bot_main

        llms = fake_llms()
        llms["default"] = ScriptedLlm(texts)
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
        assert report.errors == []
    return reports


_SUMMARY_LINE = re.compile(r"^\*Forecaster (\d+)\* \(model: [^)\n]+\): (.*)$", re.MULTILINE)


def _summary(explanation: str) -> list[str]:
    return sorted(answer for _, answer in _SUMMARY_LINE.findall(explanation))


def _lines(caplog) -> list[str]:
    return [r.getMessage() for r in caplog.records if r.getMessage().startswith(LINE_MARK)]


def test_feature_condition_turning_the_option_on_and_off_changes_the_result(monkeypatch, caplog):
    # 다섯 답 모두 30%, (b) 현상 유지 = No. 꺼짐(기본) → 30%, 켜짐 → 25.53%(승산 3/7 × 0.8 = 24/70).
    question = load_fixture_question("binary")
    texts = [_answer("30", "no")] * 5
    [off] = _run([question], texts, caplog)
    assert off.prediction == pytest.approx(0.30, abs=1e-15)
    assert _lines(caplog) == []
    monkeypatch.setattr(config, "STATUS_QUO_NUDGE", True)
    [on] = _run([question], texts)
    assert on.prediction == pytest.approx(0.24 / 0.94, abs=1e-12)
    assert on.prediction != off.prediction


def test_off_leaves_the_comment_without_any_nudge_note():
    [report] = _run([load_fixture_question("binary")], [_answer("30", "no")] * 5)
    assert "nudged" not in report.explanation
    assert _summary(report.explanation) == ["30.0%"] * 5
    assert "*Final Prediction*: 30.0%" in report.explanation


def test_on_writes_why_each_line_moved_in_the_public_comment(nudge_on, caplog):
    [report] = _run([load_fixture_question("binary")], [_answer("30", "no")] * 5, caplog)
    assert _summary(report.explanation) == ["25.53% (answer read as 30.0%, nudged toward its stated status quo (No))"] * 5
    assert "*Final Prediction*: 25.53%" in report.explanation
    # 추론 글은 그대로예요('Probability: 30%'), 댓글 차례(F095)도 맞아요.
    assert report.explanation.count("Probability: 30%") == 5
    assert cm.sections_ok(report.explanation, 5)
    comment_lines = [r.getMessage() for r in caplog.records if "💬 해설 댓글:" in r.getMessage()]
    assert len(comment_lines) == 1 and "차례 맞음" in comment_lines[0]


def test_on_with_a_yes_status_quo_moves_up():
    # 30%, (b) 현상 유지 = Yes → 아니오 쪽 승산 7/3 × 0.8 → 30/86 = 34.88%.
    with _on():
        [report] = _run([load_fixture_question("binary")], [_answer("30", "yes")] * 5)
    assert report.prediction == pytest.approx(0.30 / 0.86, abs=1e-12)
    assert set(_summary(report.explanation)) == {"34.88% (answer read as 30.0%, nudged toward its stated status quo (Yes))"}


def test_on_unread_answers_stay_and_the_median_uses_both(nudge_on, caplog):
    # No 셋(30% → 25.53%)과 못 읽음 둘(30% 그대로) → 25.53·25.53·25.53·30·30 → 중앙값 25.53%.
    question = load_fixture_question("binary")
    texts = [_answer("30", "no", " A"), _answer("30", "no", " B"), _answer("30", "no", " C"),
             _answer("30", None, " D"), _answer("30", None, " E")]
    [report] = _run([question], texts, caplog)
    assert report.prediction == pytest.approx(0.24 / 0.94, abs=1e-12)
    assert _summary(report.explanation) == sorted(
        ["25.53% (answer read as 30.0%, nudged toward its stated status quo (No))"] * 3 + ["30.0%"] * 2
    )
    [line] = _lines(caplog)
    head = f"{LINE_MARK}{question.page_url} · 예측 5개 · 당김 3개 (아니오 쪽 3·예 쪽 0) · 못 읽음 2개 · "
    assert line.startswith(head), line
    assert line.endswith(" · 최종 25.53% · 세기 반대쪽 승산 ×0.8"), line
    answers = line[len(head):].split(" · 최종 ")[0].split(" | ")
    assert [a.split(" ", 1)[0] for a in answers] == ["F1", "F2", "F3", "F4", "F5"]
    assert sorted(a.split(" ", 1)[1] for a in answers) == sorted(["30.0%→25.53% (아니오)"] * 3 + ["30.0% (못 읽음)"] * 2)


def test_on_nudge_then_cut_is_explained_in_one_note(nudge_on, caplog):
    # 1%·No → 0.8016% → 2%(F037). 줄 하나에 두 까닭을 차례대로 적어요.
    [report] = _run([load_fixture_question("binary")], [_answer("1", "no")] * 5, caplog)
    assert report.prediction == pytest.approx(0.02, abs=1e-15)
    assert set(_summary(report.explanation)) == {
        f"2.0% (answer read as 1.0%, nudged toward its stated status quo (No) to 0.8%, then {RANGE_NOTE})"
    }
    # F037 줄은 자르기 전 값(당긴 뒤 값)을 적어요.
    [f037] = [r.getMessage() for r in caplog.records if r.getMessage().startswith(bl.LINE_MARK)]
    assert " · 잘림 5개 (아래 5·위 0) · " in f037 and "0.8%→2.0%" in f037


def test_on_cut_without_a_readable_status_quo_keeps_the_f037_note(nudge_on):
    [report] = _run([load_fixture_question("binary")], [_answer("1", None)] * 5)
    assert set(_summary(report.explanation)) == {f"2.0% (answer read as 1.0%, {RANGE_NOTE})"}


def test_on_other_question_types_are_untouched(nudge_on, caplog):
    # 숫자형·객관식은 F038 밖이에요. 켜도 줄·덧말이 없어요.
    questions = [load_fixture_question("numeric"), load_fixture_question("multiple_choice")]
    with block_network() as attempts:
        import main as bot_main

        bot = bot_main.build_bot("test_questions", fake_llms())
        bot.publish_reports_to_metaculus = False
        bot.folder_to_save_reports_to = None
        with caplog.at_level(logging.INFO):
            reports = asyncio.run(bot.forecast_questions(questions, return_exceptions=True))
    assert attempts == []
    for report in reports:
        assert not isinstance(report, BaseException), report
        assert "nudged" not in report.explanation
    assert _lines(caplog) == []


def test_on_two_binary_questions_keep_their_own_records(nudge_on, caplog):
    first = load_fixture_question("binary")
    second = first.model_copy(deep=True)
    second.page_url = "https://www.metaculus.com/questions/900038/"
    second.id_of_question = 900038
    second.id_of_post = 900038
    reports = _run([first, second], [_answer("30", "no")] * 5 + [_answer("40", "yes")] * 5, caplog)
    assert sorted(r.prediction for r in reports) == pytest.approx(sorted([0.24 / 0.94, 0.40 / 0.88]))
    lines = _lines(caplog)
    assert len(lines) == 2
    by_url = {line[len(LINE_MARK):].split(" · ", 1)[0]: line for line in lines}
    assert set(by_url) == {first.page_url, second.page_url}
    assert sum(" · 당김 5개 (아니오 쪽 5·예 쪽 0) · " in line for line in lines) == 1
    assert sum(" · 당김 5개 (아니오 쪽 0·예 쪽 5) · " in line for line in lines) == 1


def test_real_46720_answers_off_38_percent_and_on_34_78_percent(monkeypatch):
    # 그림자 예측(Actions 47898648493) 46720 실제 추론 글 다섯 개: 30·30·40·38·42%.
    # 손으로 읽은 (b): 앞 셋은 'No'(… status quo is No / points to No), 뒤 둘은 Yes/No 없이 설명만.
    items = [i for i in REAL["items"] if i["question"] == 46720]
    said = [float(i["said_percent"]) / 100 for i in items]
    assert said == [0.30, 0.30, 0.40, 0.38, 0.42]
    texts = [i["text"] for i in items]
    [off] = _run([load_fixture_question("binary")], texts)
    assert off.prediction == pytest.approx(0.38, abs=1e-12)  # 30·30·38·40·42의 중앙값
    monkeypatch.setattr(config, "STATUS_QUO_NUDGE", True)
    [on] = _run([load_fixture_question("binary")], texts)
    odds = lambda p: p / (1 - p)  # noqa: E731
    back = lambda o: o / (1 + o)  # noqa: E731
    expected = statistics.median([back(odds(0.30) * 0.8), back(odds(0.30) * 0.8), back(odds(0.40) * 0.8), 0.38, 0.42])
    assert on.prediction == pytest.approx(expected, abs=1e-12)
    assert on.prediction == pytest.approx(0.32 / 0.92, abs=1e-12)  # 40% → 34.78%가 가운데
    assert on.explanation.count("nudged toward its stated status quo (No)") == 3


# ---- 기록과 줄(가짜 예측 객체로) -------------------------------------------------------------------


class _Prediction:
    def __init__(self, value: float, reasoning: str) -> None:
        self.prediction_value = value
        self.reasoning = reasoning


def test_off_records_nothing():
    with sq.question_records():
        assert sq.apply("u", _NO, 0.30) == 0.30
        assert sq.find("u", _NO, 0.30) is None


def test_on_records_and_finds_by_question_reasoning_and_value(nudge_on):
    with sq.question_records():
        moved = sq.apply("u", _NO, 0.30)
        assert moved == pytest.approx(0.24 / 0.94)
        found = sq.find("u", _NO, moved)
        assert found is not None and found.raw == 0.30 and found.direction == "no"
        assert sq.find("other", _NO, moved) is None
        assert sq.find("u", _NO + " ", moved) is None
    assert sq.find("u", _NO, moved) is None  # 문제 밖이면 기록이 없어요


def test_question_line_marks_missing_records(nudge_on):
    with sq.question_records():
        nudged = sq.apply("u", _NO, 0.30)
        predictions = [_Prediction(nudged, _NO), _Prediction(0.5, "not recorded")]
        line = sq.question_line("u", predictions, nudged)
    assert line == (
        f"{LINE_MARK}u · 예측 2개 · 당김 1개 (아니오 쪽 1·예 쪽 0) · 못 읽음 0개 · "
        "F1 30.0%→25.53% (아니오) | F2 50.0% (기록 없음) · 최종 25.53% · 세기 반대쪽 승산 ×0.8 · 답 기록 없음 1개"
    )


def test_question_line_does_not_borrow_another_questions_record(nudge_on):
    # 같은 글·같은 값이라도 다른 문제 주소의 기록은 쓰지 않아요.
    with sq.question_records():
        nudged = sq.apply("https://a/1", _NO, 0.30)
        line = sq.question_line("https://a/2", [_Prediction(nudged, _NO)], nudged)
    assert " · 당김 0개 (아니오 쪽 0·예 쪽 0) · 못 읽음 0개 · F1 25.53% (기록 없음) · " in line
    assert line.endswith(" · 답 기록 없음 1개")


# 작은 도우미: with 문으로 켜기(monkeypatch 없이 켜고 끄는 길도 맞는지).
class _on:
    def __enter__(self):
        self._before = config.STATUS_QUO_NUDGE
        config.STATUS_QUO_NUDGE = True

    def __exit__(self, *exc):
        config.STATUS_QUO_NUDGE = self._before
        return False


def test_math_isfinite_guard():
    # 숫자가 아닌 답은 당기지 않고 그대로 넘겨요(F037 자르기가 그 예측만 실패시켜요).
    with _on():
        assert math.isnan(sq.apply("u", _NO, float("nan")))
