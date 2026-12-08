"""시험 실행의 문제별 기록 시험 (F081).

시험 실행 기록(latest.md)에는 지금 로그 끝 150줄만 남아서, 마지막 문제 하나의 예측만 보여요.
그래서 봇(main.py)이 실행 끝에 문제마다 한 줄 기록(번호, 유형, 최종 예측, 비용, 상태)을
run_questions.json에 쓰고, bot/run_report.py가 그걸 latest.md의 '문제별 요약' 표로 옮겨요.

- 봇 쪽 기록은 bot/question_lines.py가 만들어요(이 파일).
- 표 그리기는 tests/test_run_report.py에서 따로 봐요.

기대값은 가짜 AI 규칙으로 손으로 적은 값이에요(tests/test_dryrun.py와 같은 규칙).
- 예/아니오 35%, 객관식 40·30·20·10%
- 숫자형 10만~90만 → 18만, 26만, 42만, 58만, 74만, 82만
- 날짜형은 손으로 만든 예측(2027-06-01 ~ 2030-01-01)
"""
from __future__ import annotations

import json
import logging
import os
import re
import runpy
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

import pytest
from forecasting_tools import (
    DateQuestion,
    DateReport,
    ForecastBot,
    NumericDistribution,
    Percentile,
)

from bot import question_lines
from bot.cost_guard import CostLimitReached
from bot.dryrun import block_network, run_dryrun

ROOT = Path(__file__).resolve().parent.parent
RUN_REPORT = ROOT / "bot" / "run_report.py"
MAIN = ROOT / "main.py"

DATE_VALUES = ["2027-06-01", "2028-01-01", "2028-06-01", "2029-01-01", "2029-06-01", "2030-01-01"]


@pytest.fixture(scope="module")
def dry():
    # 건식 실행은 몇 초 걸려서 이 파일 안에서 한 번만 돌려요.
    result = run_dryrun()
    assert result.ok
    return result


def _date_report() -> DateReport:
    question = DateQuestion(
        question_text="When will the fictional Nunchiville tram open?",
        page_url="https://www.metaculus.com/questions/900099/",
        id_of_question=900099,
        id_of_post=900099,
        lower_bound=datetime(2027, 1, 1, tzinfo=timezone.utc),
        upper_bound=datetime(2032, 1, 1, tzinfo=timezone.utc),
        open_lower_bound=False,
        open_upper_bound=True,
    )
    points = [
        Percentile(percentile=p, value=datetime.fromisoformat(d).replace(tzinfo=timezone.utc).timestamp())
        for p, d in zip([0.1, 0.2, 0.4, 0.6, 0.8, 0.9], DATE_VALUES)
    ]
    return DateReport(
        question=question,
        explanation="# Summary\nfake date forecast\n",
        prediction=NumericDistribution.from_question(points, question),
        price_estimate=0.1234,
        errors=["one forecaster failed"],
    )


def _failure() -> RuntimeError:
    # 템플릿이 문제 하나가 실패했을 때 돌려주는 모양(forecast_bot._reraise_exception_with_prepended_message).
    try:
        try:
            raise ValueError("could not parse percentiles")
        except ValueError as inner:
            raise RuntimeError(
                "Error while processing question url: 'https://www.metaculus.com/questions/43323': "
                "ValueError - could not parse percentiles"
            ) from inner
    except RuntimeError as outer:
        return outer


def _group_failure() -> ExceptionGroup:
    return ExceptionGroup(
        "2 sub-exceptions -> Error while processing question url: "
        "'https://www.metaculus.com/questions/46224/': boom",
        [TimeoutError("research timed out"), KeyError("x")],
    )


def _numbers(text: str) -> list[float]:
    return [float(v) for v in re.findall(r"=(-?[0-9.e+]+)", text)]


# ---- 문제 한 줄 만들기 ------------------------------------------------------------


def test_rows_follow_report_order_with_number_type_and_ok_status(dry):
    rows = question_lines.build_rows(dry.reports, [])
    assert [r["post_id"] for r in rows] == [900001, 900002, 900003, 900004]
    assert [r["type"] for r in rows] == ["binary", "numeric", "discrete", "multiple_choice"]
    assert all(r["status"] == "ok" for r in rows)
    assert all(r["minor_errors"] == 0 for r in rows)
    for row, question in zip(rows, dry.questions):
        assert row["url"] == question.page_url
        assert row["title"] == question.question_text


def test_binary_and_multiple_choice_predictions_are_readable(dry):
    rows = {r["post_id"]: r for r in question_lines.build_rows(dry.reports, [])}
    assert rows[900001]["prediction"] == "35.0%"
    assert rows[900004]["prediction"] == (
        "Blue Party 40.0%, Green Party 30.0%, Orange Party 20.0%, Other 10.0%"
    )


@pytest.mark.parametrize(
    "post_id, expected, tolerance",
    [
        (900002, [180000, 260000, 420000, 580000, 740000, 820000], 0.02 * 800000),
        # 단계형은 제출하는 누적 분포가 한 칸(1개) 간격이라, 읽어 낸 지점이 반 칸쯤 어긋날 수 있어요.
        (900003, [1.2, 2.4, 4.8, 7.2, 9.6, 10.8], 0.5),
    ],
)
def test_numeric_predictions_show_six_percentile_points(dry, post_id, expected, tolerance):
    rows = {r["post_id"]: r for r in question_lines.build_rows(dry.reports, [])}
    text = rows[post_id]["prediction"]
    assert [p for p in re.findall(r"(\d+)%=", text)] == ["10", "20", "40", "60", "80", "90"]
    assert _numbers(text) == pytest.approx(expected, abs=tolerance)


def test_date_prediction_is_written_as_dates_not_seconds():
    (row,) = question_lines.build_rows([_date_report()], [])
    assert row["type"] == "date"
    assert row["prediction"] == ", ".join(
        f"{p}%={d}" for p, d in zip([10, 20, 40, 60, 80, 90], DATE_VALUES)
    )
    assert row["cost_usd"] == pytest.approx(0.1234)
    assert row["minor_errors"] == 1


def test_cost_comes_from_each_reports_own_estimate(dry):
    reports = [r.model_copy() for r in dry.reports]  # 같이 쓰는 건식 결과는 건드리지 않아요
    reports[0].price_estimate = 0.149
    reports[1].price_estimate = None
    rows = question_lines.build_rows(reports, [])
    assert rows[0]["cost_usd"] == pytest.approx(0.149)
    assert rows[1]["cost_usd"] is None


def test_failed_question_keeps_its_number_and_real_reason():
    (row,) = question_lines.build_rows([_failure()], [])
    assert row["status"] == "failed"
    assert row["post_id"] == 43323
    assert row["prediction"] is None and row["type"] is None
    assert row["note"].startswith("ValueError: could not parse percentiles")


def test_failed_group_shows_first_inner_reason():
    (row,) = question_lines.build_rows([_group_failure()], [])
    assert row["status"] == "failed"
    assert row["post_id"] == 46224
    assert row["note"].startswith("TimeoutError: research timed out")


def test_failure_without_question_link_has_no_number():
    (row,) = question_lines.build_rows([ValueError("no url here")], [])
    assert row["status"] == "failed" and row["post_id"] is None
    assert row["note"] == "ValueError: no url here"


def test_cost_skipped_questions_come_last_as_skipped(dry):
    skipped = [
        "https://www.metaculus.com/questions/43322",
        "https://www.metaculus.com/questions/43321/",
    ]
    rows = question_lines.build_rows([dry.reports[0], _failure()], skipped)
    assert [r["status"] for r in rows] == ["ok", "failed", "skipped", "skipped"]
    assert [r["post_id"] for r in rows[2:]] == [43322, 43321]
    assert rows[2]["url"] == skipped[0]
    assert all(r["prediction"] is None for r in rows[2:])


def test_one_broken_report_does_not_hide_the_others(dry):
    class Broken:
        pass

    rows = question_lines.build_rows([Broken(), dry.reports[0]], [])
    assert [r["status"] for r in rows] == ["failed", "ok"]
    assert "Broken" in rows[0]["note"]


def test_long_and_multiline_reason_is_shortened_to_one_line():
    (row,) = question_lines.build_rows([ValueError("line one\nline two " + "x" * 500)], [])
    assert "\n" not in row["note"]
    assert len(row["note"]) <= 200


# ---- 파일로 쓰기 ----------------------------------------------------------------


def test_nothing_is_written_when_env_is_not_set(dry, tmp_path, monkeypatch):
    # 실전(대회·컵) 워크플로는 이 값을 주지 않아요. 그때는 아무 파일도 안 써요.
    monkeypatch.chdir(tmp_path)
    assert question_lines.save_from_env(dry.reports, [], env={}) is None
    assert list(tmp_path.iterdir()) == []


def test_file_is_written_where_env_says(dry, tmp_path):
    target = tmp_path / "out" / "run_questions.json"
    target.parent.mkdir()
    saved = question_lines.save_from_env(
        list(dry.reports) + [_date_report(), _failure()],
        ["https://www.metaculus.com/questions/43322"],
        env={question_lines.ENV_NAME: str(target)},
    )
    assert saved == target
    data = json.loads(target.read_text(encoding="utf-8"))
    assert data["format"] == question_lines.FORMAT
    statuses = [q["status"] for q in data["questions"]]
    assert statuses == ["ok"] * 5 + ["failed", "skipped"]
    expected_keys = {"post_id", "url", "type", "title", "status", "prediction", "cost_usd", "minor_errors", "note"}
    assert all(set(q) == expected_keys for q in data["questions"])


def test_writing_problem_never_stops_the_bot(dry, tmp_path, caplog):
    # 기록을 못 써도 봇 실행 결과(종료 코드, 비용 요약)는 그대로여야 해요.
    with caplog.at_level(logging.WARNING):
        saved = question_lines.save_from_env(dry.reports, [], env={question_lines.ENV_NAME: str(tmp_path)})
    assert saved is None
    assert "run_questions" in caplog.text or "문제별 기록" in caplog.text


# ---- main.py를 그대로 돌려 보기 (대회 부르는 곳만 가짜) -----------------------------------


def _run_main(monkeypatch, capsys, tmp_path, returned, skipped_urls, env_file: bool = True):
    """main.py를 `--mode test_questions`로 실행해요. Metaculus·AI는 부르지 않아요."""
    calls = []

    async def fake_forecast_on_tournament(self, tournament_id, return_exceptions=False):
        calls.append(tournament_id)
        self.cost_guard.skipped.extend(skipped_urls)
        return list(returned)

    monkeypatch.setattr(ForecastBot, "forecast_on_tournament", fake_forecast_on_tournament)
    monkeypatch.setenv("METACULUS_TOKEN", "test-not-a-real-metaculus-token")
    monkeypatch.setenv("ANTHROPIC_API_KEY", "test-not-a-real-anthropic-key")
    monkeypatch.delenv("OPENROUTER_API_KEY", raising=False)
    target = tmp_path / "run_questions.json"
    if env_file:
        monkeypatch.setenv(question_lines.ENV_NAME, str(target))
    else:
        monkeypatch.delenv(question_lines.ENV_NAME, raising=False)
    monkeypatch.setattr(sys, "argv", ["main.py", "--mode", "test_questions"])
    monkeypatch.chdir(tmp_path)
    error = None
    with block_network() as attempts:
        try:
            runpy.run_path(str(MAIN), run_name="__main__")
        except Exception as caught:  # 실패한 문제가 있으면 템플릿 요약이 오류를 일으켜요
            error = caught
    assert attempts == [], attempts
    assert len(calls) == 1
    return target, capsys.readouterr().out, error


def test_main_writes_question_file_after_a_successful_run(dry, monkeypatch, capsys, tmp_path):
    returned = list(dry.reports) + [_date_report(), CostLimitReached("비용 상한")]
    skipped = ["https://www.metaculus.com/questions/43322"]
    target, out, error = _run_main(monkeypatch, capsys, tmp_path, returned, skipped)
    assert error is None
    rows = json.loads(target.read_text(encoding="utf-8"))["questions"]
    assert [r["post_id"] for r in rows] == [900001, 900002, 900003, 900004, 900099, 43322]
    assert [r["status"] for r in rows] == ["ok"] * 5 + ["skipped"]
    assert "Bot submitted 5 forecast(s)" in out


def test_main_still_writes_question_file_when_a_question_fails(dry, monkeypatch, capsys, tmp_path):
    # 실패한 문제가 있으면 템플릿 요약(log_report_summary)이 오류를 일으켜서 마지막 요약 상자가 안 나와요.
    # 그래도 문제별 기록은 남아야 해요. 그때 latest.md에서 문제별로 볼 곳은 이것뿐이에요.
    returned = [dry.reports[0], _failure(), dry.reports[3]]
    target, out, error = _run_main(monkeypatch, capsys, tmp_path, returned, [])
    assert isinstance(error, RuntimeError)
    rows = json.loads(target.read_text(encoding="utf-8"))["questions"]
    assert [(r["post_id"], r["status"]) for r in rows] == [(900001, "ok"), (43323, "failed"), (900004, "ok")]
    assert "이번 실행 AI 비용" in out


def test_main_writes_nothing_without_env(dry, monkeypatch, capsys, tmp_path):
    target, _, error = _run_main(monkeypatch, capsys, tmp_path, list(dry.reports), [], env_file=False)
    assert error is None
    assert not target.exists()
    assert not (tmp_path / "run_questions.json").exists()


# ---- 끝에서 끝까지: main.py 출력 + 기록 → run_report.py → latest.md -------------------------


def test_latest_md_gets_one_row_per_submitted_question(dry, monkeypatch, capsys, tmp_path):
    returned = list(dry.reports) + [_date_report(), CostLimitReached("비용 상한")]
    skipped = ["https://www.metaculus.com/questions/43322"]
    target, out, error = _run_main(monkeypatch, capsys, tmp_path, returned, skipped)
    assert error is None
    (tmp_path / "run.log").write_text(out, encoding="utf-8")
    env = {
        "PATH": os.environ.get("PATH", ""),
        "SHA": "abc1234",
        "COMMIT_MSG": "F081 진행",
        "OUTCOME": "success",
        "MISSING": "",
        question_lines.ENV_NAME: target.name,
    }
    done = subprocess.run(
        [sys.executable, "-I", str(RUN_REPORT)], cwd=tmp_path, env=env,
        capture_output=True, text=True, timeout=60,
    )
    assert done.returncode == 0, done.stderr
    latest = (tmp_path / "latest.md").read_text(encoding="utf-8")
    assert "- 한 줄 판정: 예측 5건 제출, 실패 0건" in latest
    section = latest.split("## 문제별 요약")[1].split("## 로그 끝부분")[0]
    table = [line for line in section.splitlines() if line.startswith("| [")]
    submitted = [line for line in table if "| 제출함" in line]
    assert len(submitted) == 5  # 제출한 문제 수만큼
    kinds = ["예/아니오", "숫자", "단계형", "객관식", "날짜"]
    for line, kind, post_id in zip(submitted, kinds, [900001, 900002, 900003, 900004, 900099]):
        assert f"[{post_id}]" in line and f"| {kind} |" in line
    assert "35.0%" in submitted[0]
    assert "Blue Party 40.0%" in submitted[3]
    assert "10%=2027-06-01" in submitted[4] and "작은 오류 1건" in submitted[4]
    assert any("[43322]" in line and "건너뜀" in line for line in table)
    assert "맞음" in section
