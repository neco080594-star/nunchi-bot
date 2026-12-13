"""건식 실행 시험 (F010).

`uv run python -m bot.dryrun` 이 인터넷과 키 없이 가짜 문제 4개에 예측을 내는지 봐요.
진짜 봇(main.py)의 흐름(조사 → 예측 여러 번 → 답 해석 → 합치기 → 보고서)을 그대로 지나고,
AI 부르는 곳만 가짜 AI(bot/fake_llm.py)로 바뀌어야 해요.

기대값은 가짜 AI 규칙으로 손으로 계산한 값이에요.
- 예/아니오: 35%
- 숫자·단계형: 범위(아래 끝~위 끝)의 1·5·10·20·40·60·80·90·95·99% 지점, 열린 경계 밖 0.3% (F096)
- 객관식: 선택지가 N개면 N : N-1 : ... : 1 비율 (4개면 40·30·20·10%)
"""
from __future__ import annotations

import asyncio
import os
import socket
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import pytest
from forecasting_tools import (
    BinaryReport,
    DateQuestion,
    ForecastReport,
    MultipleChoiceReport,
    NumericDistribution,
    NumericReport,
    Percentile,
)

from bot import config
from bot.dryrun import DryrunResult, block_network, format_result, main, run_dryrun
from bot.fake_llm import FakeLlm, FakeLlmError

ROOT = Path(__file__).resolve().parent.parent


@pytest.fixture(scope="module")
def result() -> DryrunResult:
    # 건식 실행은 몇 초 걸려서 이 파일 안에서 한 번만 돌리고 같이 써요.
    return run_dryrun()


def _report_for(result: DryrunResult, post_id: int):
    for question, report in zip(result.questions, result.reports):
        if question.id_of_post == post_id:
            return question, report
    raise AssertionError(f"{post_id}번 문제가 결과에 없어요")


# ---- 전체 흐름 -----------------------------------------------------------------


def test_dryrun_forecasts_all_four_fixture_questions(result):
    assert [q.id_of_post for q in result.questions] == [900001, 900002, 900003, 900004]
    assert len(result.reports) == 4
    assert all(isinstance(r, ForecastReport) for r in result.reports), result.reports
    # 예측 5번 중 하나라도 실패하면 보고서에 작은 오류로 남아요. 건식 실행은 0건이어야 해요.
    assert all(r.errors == [] for r in result.reports)
    assert result.ok


def test_binary_prediction_is_fake_answer(result):
    _, report = _report_for(result, 900001)
    assert isinstance(report, BinaryReport)
    assert report.prediction == pytest.approx(0.35)


def test_multiple_choice_prediction_follows_option_order(result):
    _, report = _report_for(result, 900004)
    assert isinstance(report, MultipleChoiceReport)
    got = {o.option_name: o.probability for o in report.prediction.predicted_options}
    assert got == pytest.approx(
        {"Blue Party": 0.4, "Green Party": 0.3, "Orange Party": 0.2, "Other": 0.1}
    )


@pytest.mark.parametrize("post_id", [900002, 900003])
def test_numeric_prediction_comes_from_fake_percentiles(result, post_id):
    # 가짜 AI는 범위(아래 끝~위 끝)의 p% 지점을 'Percentile p'로 말하고, 열린 위 경계 밖을 0.3%로 말해요.
    # F096 뒤로는 실제로 올라가는 분포(get_cdf)가 봇이 말한 지점을 한 칸 안에서 그대로 지나요.
    # (숫자형 10만~90만: 10% 지점 18만, 90% 지점 82만 / 단계형 0~12개: 10% 지점 1.2개, 90% 지점 10.8개)
    from bot.fake_llm import FAKE_OUTSIDE_PERCENT, FAKE_PERCENTILES

    question, report = _report_for(result, post_id)
    assert isinstance(report, NumericReport)
    cdf = report.prediction.get_cdf()
    heights = [p.percentile for p in cdf]
    values = [p.value for p in cdf]
    assert len(cdf) == question.cdf_size
    low, high = question.nominal_lower_bound, question.nominal_upper_bound
    cell = (question.upper_bound - question.lower_bound) / (question.cdf_size - 1)
    for p in FAKE_PERCENTILES:
        said = low + (high - low) * p / 100
        assert abs(float(np.interp(p / 100, heights, values)) - said) <= cell, p
    # 두 가짜 문제 모두 아래 닫힘, 위 열림
    assert heights[0] == 0.0
    assert 1 - heights[-1] == pytest.approx(FAKE_OUTSIDE_PERCENT / 100, abs=1e-6)


def test_dryrun_uses_configured_number_of_ai_calls(result):
    # 설정값이 바뀌어도 맞도록 config에서 계산해요.
    questions = 4
    research = config.RESEARCH_REPORTS_PER_QUESTION
    predictions = research * config.PREDICTIONS_PER_RESEARCH_REPORT
    assert result.llm_calls == {
        "default": questions * predictions,
        "researcher": questions * research,
        "summarizer": questions * research,
        "parser": questions * predictions * config.STRUCTURE_OUTPUT_VALIDATION_SAMPLES,
        # 검색어 AI(F024)는 조사 도구가 keenable일 때만 불려요. 건식 실행 조사 도구는 가짜 AI라 0번.
        "query_writer": 0,
        # 기준 확률 AI(F027)는 조사마다 한 번(조사 도구와 상관없이). 가짜 AI가 첫 번째에 규칙을 지켜요.
        "base_rate": questions * research,
        # 검색이 실패하면 대신 조사하는 AI(F029)는 조사 도구가 keenable이고 검색이 실패할 때만 불려요. 0번.
        "fallback_researcher": 0,
    }


def test_research_flows_into_forecast_prompts(result):
    # 진짜 봇의 예측 질문(main.py)을 지나는지: 문제 제목, 해결 기준, 가짜 조사 글이 들어가야 해요.
    forecast_prompts = result.llm_prompts["default"]
    for question in result.questions:
        matching = [p for p in forecast_prompts if question.question_text in p]
        assert len(matching) == config.PREDICTIONS_PER_RESEARCH_REPORT
        for prompt in matching:
            assert question.resolution_criteria in prompt
            assert "Your research assistant says" in prompt
            assert "[DRY RUN] fake research" in prompt


# ---- 안전 장치 -----------------------------------------------------------------


def test_dryrun_never_publishes(monkeypatch):
    def refuse(*args, **kwargs):
        raise AssertionError("건식 실행이 Metaculus에 제출하려 했어요")

    monkeypatch.setattr(ForecastReport, "publish_report_to_metaculus", refuse)
    outcome = run_dryrun()
    assert outcome.published is False
    assert outcome.ok, format_result(outcome)


def test_dryrun_makes_no_network_attempts(result):
    assert result.network_attempts == []


def test_dryrun_ignores_real_looking_keys(monkeypatch):
    # 진짜 키가 있어도 가짜 AI만 써야 해요. 진짜 AI를 부르면 인터넷 시도가 잡혀요.
    monkeypatch.setenv("ANTHROPIC_API_KEY", "test-not-a-real-anthropic-key")
    monkeypatch.setenv("OPENROUTER_API_KEY", "test-not-a-real-openrouter-key")
    monkeypatch.setenv("METACULUS_TOKEN", "not-a-real-token")
    outcome = run_dryrun()
    assert outcome.network_attempts == []
    assert outcome.ok, format_result(outcome)
    assert sum(outcome.llm_calls.values()) > 0


def test_block_network_stops_and_records_connections():
    original_connect = socket.socket.connect
    original_getaddrinfo = socket.getaddrinfo
    with block_network() as attempts:
        with pytest.raises(OSError):
            socket.create_connection(("example.org", 443), timeout=1)
        sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        try:
            with pytest.raises(OSError):
                sock.connect(("192.0.2.1", 443))  # 문서용 주소라 진짜로 가도 안 닿아요
        finally:
            sock.close()
        # 컴퓨터 안쪽 연결(asyncio가 쓰는 것)은 막지 않아요.
        asyncio.run(asyncio.sleep(0))
    assert len(attempts) == 2
    assert socket.socket.connect is original_connect
    assert socket.getaddrinfo is original_getaddrinfo


def test_fake_llm_refuses_unknown_requests():
    # 템플릿 질문이 바뀌어 가짜 AI가 모르는 부탁이 오면, 아무 답이나 하지 말고 실패해야 해요.
    llm = FakeLlm("default")
    with pytest.raises(FakeLlmError):
        asyncio.run(llm.invoke("Tell me a joke"))


# ---- 실패 보고와 명령 ------------------------------------------------------------


def _date_question() -> DateQuestion:
    # 실패 보고 시험용 날짜형 문제. F091부터 가짜 AI가 날짜형에도 답해서, 시험에서 날짜형 부탁을 모르게 바꿔요.
    return DateQuestion(
        question_text="When will the fictional Nunchiville tram open?",
        page_url="https://example.org/questions/900099",
        id_of_question=900099,
        id_of_post=900099,
        lower_bound=datetime(2027, 1, 1, tzinfo=timezone.utc),
        upper_bound=datetime(2032, 1, 1, tzinfo=timezone.utc),
        open_lower_bound=False,
        open_upper_bound=True,
    )


def test_failed_question_makes_dryrun_fail_and_is_reported(monkeypatch, capsys):
    import bot.fake_llm
    import bot.fixtures

    monkeypatch.setattr(
        bot.fixtures, "load_all_fixture_questions", lambda: [_date_question()]
    )
    # 가짜 AI가 날짜형 부탁을 못 알아보게 해서(모르는 부탁 → FakeLlmError) 이 문제가 실패하게 해요.
    monkeypatch.setattr(bot.fake_llm, "_DATE_MARK", "(이 시험에서는 날짜형 부탁을 모름)")
    assert main() == 1
    out = capsys.readouterr().out
    question_lines = [line for line in out.splitlines() if "900099" in line]
    assert len(question_lines) == 1
    assert "실패" in question_lines[0]  # 문제 줄에 실패와 까닭이 보여야 해요
    assert "FakeLlmError" in question_lines[0] or "가짜 AI" in question_lines[0]
    assert "건식 실행 통과" not in out


def test_any_network_attempt_or_publish_fails_the_dryrun(result):
    # 예측이 다 나와도, 인터넷을 쓰려 했거나 제출이 켜져 있으면 통과가 아니에요.
    base = dict(questions=result.questions, reports=result.reports)
    assert DryrunResult(**base).ok
    assert not DryrunResult(**base, network_attempts=["connect ('1.2.3.4', 443)"]).ok
    assert not DryrunResult(**base, published=True).ok
    assert not DryrunResult(**base | {"reports": result.reports[:3]}).ok
    assert not DryrunResult(questions=[], reports=[]).ok
    # 예측 5번 중 하나라도 실패해 작은 오류가 붙어도 통과가 아니에요.
    with_error = [result.reports[0].model_copy(update={"errors": ["가짜 오류"]})]
    assert not DryrunResult(**base | {"reports": with_error + result.reports[1:]}).ok


def test_format_result_lists_every_question(result):
    text = format_result(result)
    for post_id in (900001, 900002, 900003, 900004):
        assert str(post_id) in text
    for label in ("예/아니오", "숫자", "단계형", "객관식"):
        assert label in text
    assert "35.0%" in text
    assert "Blue Party 40.0%" in text
    # 숫자·단계형은 한 줄에 짧게: 백분위=값 (영어 긴 문장 없이)
    assert "10%=" in text and "90%=" in text
    assert "chance of value below" not in text
    assert "인터넷 연결 시도: 0번" in text
    assert "건식 실행 통과" in text


def test_command_runs_without_network_settings(tmp_path):
    # 실제 명령(python -m bot.dryrun)을 새 프로그램으로 돌려요.
    # 시험 설정(conftest)의 litellm 가격표 설정 없이도 인터넷을 안 써야 해요.
    env = {
        k: v
        for k, v in os.environ.items()
        if k
        not in {
            "LITELLM_LOCAL_MODEL_COST_MAP",
            "ANTHROPIC_API_KEY",
            "OPENROUTER_API_KEY",
            "METACULUS_TOKEN",
        }
    }
    done = subprocess.run(
        [sys.executable, "-m", "bot.dryrun"],
        cwd=ROOT,
        env=env,
        capture_output=True,
        text=True,
        timeout=300,
    )
    assert done.returncode == 0, done.stdout + done.stderr
    for post_id in (900001, 900002, 900003, 900004):
        assert str(post_id) in done.stdout
    assert "인터넷 연결 시도: 0번" in done.stdout
    assert "건식 실행 통과" in done.stdout
