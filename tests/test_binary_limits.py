"""예/아니오 확률을 2%~98%로 제한 (F037).

시험 조건(features.json): 1%와 99.9% 입력이 각각 2%, 98%로 바뀌는 시험 통과.

설계서 2장 5조 '근거만큼만 확신: 예/아니오 확률은 2%~98% 밖으로 내보내지 않아요'.
전에는 템플릿 그대로 1%~99%였어요(bot/config.py). 실제 시험 실행 기록을 보면 43327은 실행 6번 모두
예측 5개가 '0%~0.3%'를 말해 1%로 잘려 나갔어요(F037 뒤에는 2%).

- 자르기는 예측 하나하나에 해요(main.py _binary_prompt_to_forecast → bot/binary_limits.py limit).
  합치기는 다섯 값의 중앙값이라, 잘린 값의 중앙값 = 중앙값을 자른 값이에요(자르기가 순서를 안 바꿔서).
  예측 하나가 실패해 짝수 개면 가운데 둘의 평균이라 조금 다를 수 있지만, 그래도 늘 범위 안이에요.
- 잘린 예측은 공개 댓글의 예측 줄에 '(answer read as 0.3%, kept within the bot's 2%–98% range)'를 붙여요.
  추론 글은 'Probability: 0.3%'인데 줄은 '2.0%'라서, 그 까닭을 숨기지 않으려고요(운영 규칙 10조).
- 문제마다 로그 한 줄 '🔒 예/아니오 범위 (F037): …'과 시험 실행 기록 latest.md '예/아니오 범위 (F037)' 칸.

기대값은 손으로 계산했어요(각 시험의 주석).
"""
from __future__ import annotations

import asyncio
import logging
import math
import random
import re
import statistics

import pytest
from forecasting_tools import BinaryQuestion
from forecasting_tools.data_models.binary_report import BinaryPrediction
from forecasting_tools.data_models.forecast_report import ReasonedPrediction

from bot import binary_limits as bl
from bot import comment as cm
from bot import config
from bot import run_report
from bot.dryrun import block_network
from bot.fake_llm import FakeLlm, fake_llms
from bot.fixtures import load_fixture_question

LINE_MARK = "🔒 예/아니오 범위 (F037): "
NOTE = "kept within the bot's 2%–98% range"


# ---- 자르기 함수 ------------------------------------------------------------------------------------


def test_config_range_is_the_spec_range_2_to_98_percent():
    assert (config.BINARY_PROBABILITY_MIN, config.BINARY_PROBABILITY_MAX) == (0.02, 0.98)


def test_feature_condition_1_percent_becomes_2_and_99_9_percent_becomes_98():
    # features.json F037 시험 조건 그대로.
    assert bl.limit(0.01) == pytest.approx(0.02, abs=1e-15)
    assert bl.limit(0.999) == pytest.approx(0.98, abs=1e-15)


@pytest.mark.parametrize(
    "raw, expected",
    [
        (0.0, 0.02),
        (0.001, 0.02),  # 템플릿이 '0%'를 0.1%로 바꿔 넘겨요
        (0.003, 0.02),  # 43327 실제 답 '0.3%'
        (0.0199, 0.02),
        (0.02, 0.02),  # 경계 위는 그대로
        (0.021, 0.021),
        (0.3, 0.3),
        (0.5, 0.5),
        (0.979, 0.979),
        (0.98, 0.98),
        (0.9801, 0.98),
        (0.995, 0.98),
        (1.0, 0.98),
    ],
)
def test_limit_cuts_only_outside_the_range(raw, expected):
    assert bl.limit(raw) == pytest.approx(expected, abs=1e-15)


@pytest.mark.parametrize("bad", [math.nan, math.inf, -math.inf])
def test_limit_refuses_values_that_are_not_numbers(bad):
    # 예전 코드(max(0.01, min(0.99, x)))는 nan을 99%로 만들었어요. 그런 값은 그 예측만 실패시켜요.
    with pytest.raises(ValueError):
        bl.limit(bad)


def test_range_sits_inside_what_metaculus_accepts():
    # Metaculus는 예/아니오 0.1%~99.9%만 받아요(forecasting_tools metaculus_client).
    assert 0.001 <= config.BINARY_PROBABILITY_MIN < 0.5 < config.BINARY_PROBABILITY_MAX <= 0.999
    # 위·아래가 대칭이에요(설계서 2%~98%).
    assert config.BINARY_PROBABILITY_MIN + config.BINARY_PROBABILITY_MAX == pytest.approx(1.0)


def test_limit_follows_the_config_values(monkeypatch):
    monkeypatch.setattr(config, "BINARY_PROBABILITY_MIN", 0.05)
    monkeypatch.setattr(config, "BINARY_PROBABILITY_MAX", 0.95)
    assert bl.limit(0.01) == pytest.approx(0.05)
    assert bl.limit(0.999) == pytest.approx(0.95)
    assert bl.range_words() == "5%~95%"
    assert bl.note(0.01) == "(answer read as 1.0%, kept within the bot's 5%–95% range)"


def test_a_broken_config_range_stops_instead_of_guessing(monkeypatch):
    monkeypatch.setattr(config, "BINARY_PROBABILITY_MIN", 0.9)
    monkeypatch.setattr(config, "BINARY_PROBABILITY_MAX", 0.1)
    with pytest.raises(ValueError):
        bl.limit(0.5)


def test_range_words_and_note():
    assert bl.range_words() == "2%~98%"
    assert bl.percent(0.003) == "0.3%"
    assert bl.percent(0.02) == "2.0%"
    assert bl.percent(0.999) == "99.9%"
    assert bl.note(0.003) == f"(answer read as 0.3%, {NOTE})"


def test_clipping_each_forecast_gives_the_same_median_as_clipping_the_median():
    # 홀수 개(보통 5개)면 자르기가 순서를 안 바꿔서, 잘린 값의 중앙값 = 중앙값을 자른 값이에요.
    # 짝수 개(예측 하나가 실패)면 가운데 둘의 평균이라 다를 수 있지만, 늘 범위 안이에요.
    rng = random.Random(37)
    edge = [0.0, 0.001, 0.005, 0.01, 0.015, 0.02, 0.025, 0.5, 0.975, 0.98, 0.985, 0.99, 0.999, 1.0]
    for _ in range(2000):
        n = rng.choice([1, 2, 3, 4, 5])
        raws = [rng.choice(edge) if rng.random() < 0.6 else rng.random() for _ in range(n)]
        clipped_then_median = statistics.median([bl.limit(r) for r in raws])
        if n % 2 == 1:
            assert clipped_then_median == pytest.approx(bl.limit(statistics.median(raws)), abs=1e-12), raws
        assert 0.02 <= clipped_then_median <= 0.98


def test_even_count_example_by_hand():
    # 하나가 실패해 두 개만 남은 극단 예: 1%·98.5% → 2%·98% → 가운데 둘 평균 50%(자르기 전 중앙값 49.75%).
    assert statistics.median([bl.limit(0.01), bl.limit(0.985)]) == pytest.approx(0.50)
    assert statistics.median([0.01, 0.985]) == pytest.approx(0.4975)


# ---- 봇 코드 길: 답 해석 뒤 자르기 ------------------------------------------------------------------


def _binary_prompt_forecast(monkeypatch, raw: float) -> float:
    import main as bot_main

    async def fake_structure_output(*args, **kwargs):
        return BinaryPrediction(prediction_in_decimal=raw)

    monkeypatch.setattr(bot_main, "structure_output", fake_structure_output)
    bot = bot_main.build_bot("test_questions", llms=fake_llms())
    question = load_fixture_question("binary")
    with block_network():
        prompt = 'The last thing you write is your final answer as: "Probability: ZZ%", 0-100'
        result = asyncio.run(bot._binary_prompt_to_forecast(question, prompt))
    return result.prediction_value


def test_bot_code_path_turns_1_percent_into_2_and_99_9_percent_into_98(monkeypatch):
    # main.py가 실제로 쓰는 길(답 해석 → 자르기). 예전 코드는 1% → 1%, 99.9% → 99%였어요.
    assert _binary_prompt_forecast(monkeypatch, 0.01) == pytest.approx(0.02, abs=1e-15)
    assert _binary_prompt_forecast(monkeypatch, 0.999) == pytest.approx(0.98, abs=1e-15)
    assert _binary_prompt_forecast(monkeypatch, 0.3) == pytest.approx(0.3, abs=1e-15)


# ---- 봇 전체 흐름(가짜 AI): 조사 → 예측 5번 → 합치기 → 댓글 --------------------------------------------


class ScriptedLlm(FakeLlm):
    """예측 자리(default)에서 정해 둔 답 글을 차례로 돌려줘요."""

    def __init__(self, answers: list[str]) -> None:
        super().__init__("default")
        self.answers = list(answers)

    async def _mockable_direct_call_to_model(self, prompt):  # type: ignore[override]
        response = await super()._mockable_direct_call_to_model(prompt)
        response.data = self.answers[(self.calls - 1) % len(self.answers)]
        return response


def _answer(percent: str) -> str:
    return f"(a) scripted binary answer.\n(b) status quo.\n\nProbability: {percent}%"


def _run(questions, answers: list[str], caplog=None):
    with block_network() as attempts:
        import main as bot_main

        llms = fake_llms()
        llms["default"] = ScriptedLlm([_answer(p) for p in answers])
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
_HEADING = re.compile(r"^## R1: Forecaster (\d+) Reasoning \(model: [^)\n]+\)$", re.MULTILINE)


def _summary(explanation: str) -> dict[int, str]:
    return {int(k): answer for k, answer in _SUMMARY_LINE.findall(explanation)}


def _stated(explanation: str) -> dict[int, str]:
    """FORECASTS 칸: 예측 번호 → 그 추론 글의 'Probability: X%'의 X(글자 그대로)."""
    heads = list(_HEADING.finditer(explanation))
    stated = {}
    for i, head in enumerate(heads):
        end = heads[i + 1].start() if i + 1 < len(heads) else len(explanation)
        found = re.findall(r"Probability: ([0-9.]+)%", explanation[head.end():end])
        stated[int(head.group(1))] = found[-1]
    return stated


def _lines(caplog) -> list[str]:
    return [r.getMessage() for r in caplog.records if r.getMessage().startswith(LINE_MARK)]


def test_five_answers_of_1_percent_are_submitted_as_2_percent(caplog):
    # 다섯 답 모두 1% → 하나하나 2% → 중앙값 2%(예전 코드는 1%).
    [report] = _run([load_fixture_question("binary")], ["1"] * 5, caplog)
    assert report.prediction == pytest.approx(0.02, abs=1e-15)
    assert "*Final Prediction*: 2.0%" in report.explanation


def test_five_answers_of_99_9_percent_are_submitted_as_98_percent():
    [report] = _run([load_fixture_question("binary")], ["99.9"] * 5)
    assert report.prediction == pytest.approx(0.98, abs=1e-15)


def test_mixed_answers_are_cut_one_by_one_before_the_median(caplog):
    # 0.3·1·50·99.5·99.9% → 2·2·50·98·98% → 중앙값 50%.
    question = load_fixture_question("binary")
    [report] = _run([question], ["0.3", "1", "50", "99.5", "99.9"], caplog)
    assert report.prediction == pytest.approx(0.50, abs=1e-15)
    summary = _summary(report.explanation)
    stated = _stated(report.explanation)
    assert sorted(stated.values()) == sorted(["0.3", "1", "50", "99.5", "99.9"])
    # 줄마다: 추론 글이 말한 값이 범위 밖이면 '잘린 값 (answer read as 말한 값, …)', 안이면 템플릿 글 그대로.
    expected = {
        "0.3": f"2.0% (answer read as 0.3%, {NOTE})",
        "1": f"2.0% (answer read as 1.0%, {NOTE})",
        "50": "50.0%",
        "99.5": f"98.0% (answer read as 99.5%, {NOTE})",
        "99.9": f"98.0% (answer read as 99.9%, {NOTE})",
    }
    for k, said in stated.items():
        assert summary[k] == expected[said], (k, said, summary[k])
    assert "*Final Prediction*: 50.0%" in report.explanation
    # 댓글 차례(F095)는 그대로 맞아요.
    assert cm.sections_ok(report.explanation, 5)
    comment_lines = [r.getMessage() for r in caplog.records if "💬 해설 댓글:" in r.getMessage()]
    assert len(comment_lines) == 1 and "차례 맞음" in comment_lines[0]


def test_low_answers_give_a_lower_median_before_f037_and_2_percent_now():
    # 0.5·1·1.5·3·60% → 2·2·2·3·60% → 중앙값 2%. (1%~99%였다면 1·1·1.5·3·60% → 1.5%)
    [report] = _run([load_fixture_question("binary")], ["0.5", "1", "1.5", "3", "60"])
    assert report.prediction == pytest.approx(0.02, abs=1e-15)


def test_zero_percent_answer_is_read_as_0_1_percent_and_cut_to_2(caplog):
    # 템플릿 답 해석이 '0%'를 0.1%로 바꿔 넘겨요(binary_report.py). 줄에는 해석된 값 0.1%를 적어요.
    [report] = _run([load_fixture_question("binary")], ["0"] * 5, caplog)
    assert report.prediction == pytest.approx(0.02, abs=1e-15)
    assert set(_summary(report.explanation).values()) == {f"2.0% (answer read as 0.1%, {NOTE})"}


def test_answers_on_the_edges_or_inside_are_not_marked(caplog):
    # 2%·98%는 경계 위라 그대로, 10~90%도 그대로 → 댓글에 덧말 없음, 줄의 '잘림 0개'.
    question = load_fixture_question("binary")
    [report] = _run([question], ["2", "98", "50", "2", "98"], caplog)
    assert report.prediction == pytest.approx(0.50, abs=1e-15)
    assert "kept within" not in report.explanation
    assert sorted(_summary(report.explanation).values()) == ["2.0%", "2.0%", "50.0%", "98.0%", "98.0%"]
    [line] = _lines(caplog)
    assert " · 예측 5개 · 잘림 0개 (아래 0·위 0) · " in line


def test_ordinary_answers_keep_the_template_comment_lines():
    # 10·20·30·60·90% → 30%(F030 시험과 같음), 예측 줄은 템플릿 글 그대로.
    [report] = _run([load_fixture_question("binary")], ["10", "20", "30", "60", "90"])
    assert report.prediction == pytest.approx(0.30, abs=1e-15)
    assert sorted(_summary(report.explanation).values()) == ["10.0%", "20.0%", "30.0%", "60.0%", "90.0%"]
    assert "kept within" not in report.explanation


def test_log_line_matches_the_comment(caplog):
    question = load_fixture_question("binary")
    [report] = _run([question], ["0.3", "1", "50", "99.5", "99.9"], caplog)
    [line] = _lines(caplog)
    head = f"{LINE_MARK}{question.page_url} · 예측 5개 · 잘림 4개 (아래 2·위 2) · "
    assert line.startswith(head), line
    assert line.endswith(" · 최종 50.0% · 범위 2%~98%"), line
    answers = line[len(head):].split(" · 최종 ")[0].split(" | ")
    stated = _stated(report.explanation)
    shown = {"0.3": "0.3%→2.0%", "1": "1.0%→2.0%", "50": "50.0%", "99.5": "99.5%→98.0%", "99.9": "99.9%→98.0%"}
    # Fk는 댓글의 Forecaster k와 같은 번호예요.
    assert answers == [f"F{k} {shown[stated[k]]}" for k in sorted(stated)]


def test_other_question_types_get_no_range_line_or_note(caplog):
    # 숫자형·객관식은 F037 범위 밖이에요. 가짜 AI 기본 답으로 돌려도 줄·덧말이 없어요.
    with block_network() as attempts:
        import main as bot_main

        bot = bot_main.build_bot("test_questions", fake_llms())
        bot.publish_reports_to_metaculus = False
        bot.folder_to_save_reports_to = None
        questions = [load_fixture_question("numeric"), load_fixture_question("multiple_choice")]
        with caplog.at_level(logging.INFO):
            reports = asyncio.run(bot.forecast_questions(questions, return_exceptions=True))
    assert attempts == []
    for report in reports:
        assert not isinstance(report, BaseException), report
        assert "kept within" not in report.explanation
    assert _lines(caplog) == []


def test_note_follows_the_config_range_in_the_whole_flow(monkeypatch):
    monkeypatch.setattr(config, "BINARY_PROBABILITY_MIN", 0.05)
    monkeypatch.setattr(config, "BINARY_PROBABILITY_MAX", 0.95)
    [report] = _run([load_fixture_question("binary")], ["3"] * 5)
    assert report.prediction == pytest.approx(0.05)
    assert set(_summary(report.explanation).values()) == {
        "5.0% (answer read as 3.0%, kept within the bot's 5%–95% range)"
    }


def test_two_binary_questions_keep_their_own_records(caplog):
    # 문제마다 기록이 따로라, 두 번째 문제 줄에 첫 문제 답이 섞이지 않아요.
    first = load_fixture_question("binary")
    second = first.model_copy(deep=True)
    second.page_url = "https://www.metaculus.com/questions/900037/"
    second.id_of_question = 900037
    second.id_of_post = 900037
    reports = _run([first, second], ["1"] * 5 + ["40"] * 5, caplog)
    lines = _lines(caplog)
    assert len(lines) == 2
    by_url = {line[len(LINE_MARK):].split(" · ", 1)[0]: line for line in lines}
    assert set(by_url) == {first.page_url, second.page_url}
    predictions = sorted(r.prediction for r in reports)
    assert predictions == pytest.approx([0.02, 0.40])
    low = [line for line in lines if " · 최종 2.0% · " in line]
    high = [line for line in lines if " · 최종 40.0% · " in line]
    assert len(low) == 1 and " · 잘림 5개 (아래 5·위 0) · " in low[0]
    assert len(high) == 1 and " · 잘림 0개 (아래 0·위 0) · " in high[0]


# ---- 줄 만들기(가짜 예측 객체로) ----------------------------------------------------------------------


def _question(url: str = "https://www.metaculus.com/questions/43327/") -> BinaryQuestion:
    q = load_fixture_question("binary")
    q.page_url = url
    return q


def test_question_line_marks_forecasts_without_a_record():
    # 기록을 못 찾은 예측은 '기록 없음'으로 적고 따로 세요(잘림 수에는 안 넣어요).
    q = _question()
    with bl.question_records():
        bl.remember(q.page_url, "said 0.3", 0.003, 0.02)
        preds = [
            ReasonedPrediction(prediction_value=0.02, reasoning="said 0.3"),
            ReasonedPrediction(prediction_value=0.03, reasoning="never recorded"),
        ]
        line = bl.question_line(q.page_url, preds, 0.025)
    assert line == (
        f"{LINE_MARK}{q.page_url} · 예측 2개 · 잘림 1개 (아래 1·위 0) · "
        "F1 0.3%→2.0% | F2 3.0% (기록 없음) · 최종 2.5% · 범위 2%~98% · 답 기록 없음 1개"
    )


def test_collections_line_numbers_forecasts_like_the_comment():
    # 조사 하나면 F1·F2, 둘 이상이면 R1F1·R2F1(댓글과 F032 줄과 같은 번호).
    from types import SimpleNamespace

    q = _question()
    with bl.question_records():
        bl.remember(q.page_url, "a", 0.01, 0.02)
        bl.remember(q.page_url, "b", 0.5, 0.5)
        one = [SimpleNamespace(predictions=[ReasonedPrediction(prediction_value=0.02, reasoning="a"),
                                            ReasonedPrediction(prediction_value=0.5, reasoning="b")])]
        two = one + [SimpleNamespace(predictions=[ReasonedPrediction(prediction_value=0.5, reasoning="b")])]
        assert " · F1 1.0%→2.0% | F2 50.0% · " in bl.collections_line(q.page_url, one, 0.26)
        assert " · R1F1 1.0%→2.0% | R1F2 50.0% | R2F1 50.0% · " in bl.collections_line(q.page_url, two, 0.5)


def test_records_outside_a_question_are_ignored():
    # 문제 밖(기록 상자 없음)에서는 적지도 찾지도 않아요. 예측은 그대로 잘려요.
    bl.remember("u", "r", 0.003, 0.02)
    assert bl.raw_for("u", ReasonedPrediction(prediction_value=0.02, reasoning="r")) is None


def test_raw_for_needs_the_same_question_text_and_value():
    with bl.question_records():
        bl.remember("u1", "text", 0.003, 0.02)
        assert bl.raw_for("u1", ReasonedPrediction(prediction_value=0.02, reasoning="text")) == 0.003
        assert bl.raw_for("u2", ReasonedPrediction(prediction_value=0.02, reasoning="text")) is None
        assert bl.raw_for("u1", ReasonedPrediction(prediction_value=0.03, reasoning="text")) is None
        assert bl.raw_for("u1", ReasonedPrediction(prediction_value=0.02, reasoning="other")) is None


def test_with_note_only_when_the_value_was_cut():
    assert bl.with_note("2.0%", 0.003, 0.02) == f"2.0% (answer read as 0.3%, {NOTE})"
    assert bl.with_note("3.0%", 0.03, 0.03) == "3.0%"
    assert bl.with_note("3.0%", None, 0.03) == "3.0%"


# ---- 시험 실행 기록 latest.md 칸 (bot/run_report.py) -----------------------------------------------

_LOG = "\n".join([
    "2026-12-15 07:22:00 INFO noise line",
    f"2026-12-15 07:22:01 INFO {LINE_MARK}https://www.metaculus.com/questions/43327 · 예측 5개 · "
    "잘림 5개 (아래 5·위 0) · F1 0.3%→2.0% | F2 0.1%→2.0% | F3 0.3%→2.0% | F4 0.2%→2.0% | F5 0.3%→2.0% · "
    "최종 2.0% · 범위 2%~98%",
    f"2026-12-15 07:23:01 INFO {LINE_MARK}https://www.metaculus.com/questions/43325 · 예측 4개 · "
    "잘림 1개 (아래 0·위 1) · F1 3.0% | F2 99.5%→98.0% | F3 3.0% | F4 2.0% · 최종 3.0% · 범위 2%~98%",
])


def test_run_report_range_section_sums_questions_and_cuts():
    lines = run_report.limit_section(_LOG)
    assert lines[0] == "## 예/아니오 범위 (F037)"
    assert lines[2] == "- 한 줄 판정: 예/아니오 문제 2개 · 예측 9개 · 범위(2%~98%)로 잘린 예측 6개 (아래 5·위 1)"
    assert lines[4] == (
        "- https://www.metaculus.com/questions/43327 · 예측 5개 · 잘림 5개 (아래 5·위 0) · "
        "F1 0.3%→2.0% | F2 0.1%→2.0% | F3 0.3%→2.0% | F4 0.2%→2.0% | F5 0.3%→2.0% · 최종 2.0% · 범위 2%~98%"
    )
    assert lines[5].startswith("- https://www.metaculus.com/questions/43325 · 예측 4개 · 잘림 1개 (아래 0·위 1)")
    assert len(lines) == 6


def test_run_report_range_section_counts_missing_records():
    log = (
        f"{LINE_MARK}https://www.metaculus.com/questions/1 · 예측 2개 · 잘림 1개 (아래 1·위 0) · "
        "F1 0.3%→2.0% | F2 3.0% (기록 없음) · 최종 2.5% · 범위 2%~98% · 답 기록 없음 1개"
    )
    verdict = run_report.limit_section(log)[2]
    assert verdict == (
        "- 한 줄 판정: 예/아니오 문제 1개 · 예측 2개 · 범위(2%~98%)로 잘린 예측 1개 (아래 1·위 0) · 답 기록 없음 1개"
    )


def test_run_report_range_section_without_lines():
    assert run_report.limit_section("nothing here") == [
        "## 예/아니오 범위 (F037)",
        "",
        "- 예/아니오 범위 기록 없음 (F037 전 코드이거나, 이번 실행에 예/아니오 문제가 없었어요)",
    ]


def test_build_report_places_the_range_section_after_the_model_section():
    report = run_report.build_report(
        _LOG, {"OUTCOME": "success"}, now=run_report.datetime(2026, 12, 15, tzinfo=run_report.timezone.utc)
    )
    assert (
        report.index("## 모델별 답 (F032)")
        < report.index("## 예/아니오 범위 (F037)")
        < report.index("## 문제 차례 (F098)")
    )


def test_end_to_end_bot_log_goes_into_the_latest_md_section(caplog):
    _run([load_fixture_question("binary")], ["0.3", "1", "50", "99.5", "99.9"], caplog)
    log = "\n".join(f"2026-12-15 07:22:00 INFO {r.getMessage()}" for r in caplog.records)
    lines = run_report.limit_section(log)
    assert lines[2] == "- 한 줄 판정: 예/아니오 문제 1개 · 예측 5개 · 범위(2%~98%)로 잘린 예측 4개 (아래 2·위 2)"
    assert lines[4] == "- " + _lines(caplog)[0][len(LINE_MARK):]
