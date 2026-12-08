"""시험 실행 결과 파일(latest.md) 만들기 시험 (F006).

builder_test.yaml이 봇을 시험 구역에서 돌린 뒤 bot/run_report.py로 latest.md를 써요.
다음 세션의 AI 직원과 감독은 이 파일만 보고 판단하니까, 아래가 꼭 보여야 해요.
- 실행 시각 (한국 시각과 세계 표준시 둘 다)
- 커밋 해시 (어느 커밋의 시험인지)
- 결과 요약 (성공한 예측 수, 실패 수, 비용, 비용 상한으로 건너뛴 문제 수)

로그는 실제 시험 실행(2026-12-05, 1b2e2b5)의 출력 모양을 줄여서 옮겨 왔어요.
"""
import ast
import json
import os
import re
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

import pytest
import yaml

from bot import run_report

ROOT = Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "bot" / "run_report.py"
BUILDER = ROOT / ".github" / "workflows" / "builder_test.yaml"

SUCCESS_LOG = """\
🤖  Running mode=test_questions, publish=yes

Bot: FallTemplateBot2026
✅ URL: https://www.metaculus.com/questions/46224 | Minor Errors: 0
✅ URL: https://www.metaculus.com/questions/46223 | Minor Errors: 1
✅ URL: https://www.metaculus.com/questions/43325 | Minor Errors: 0

================================================================================
🎉  Bot submitted 3 forecast(s).

  ✅ https://www.metaculus.com/questions/46224
  ✅ https://www.metaculus.com/questions/46223  (with 1 minor error(s))
  ✅ https://www.metaculus.com/questions/43325

  Tournament: https://www.metaculus.com/tournament/bot-testing-area/
================================================================================

================================================================================
💰 이번 실행 AI 비용: $1.2767 (한 번 상한 $1.00, 한 달 목표 $60)
⏭️  비용 상한으로 건너뛴 문제 2개:
  - https://www.metaculus.com/questions/43322
  - https://www.metaculus.com/questions/43321
================================================================================
"""

PARTIAL_LOG = """\
🤖  Running mode=test_questions, publish=yes

Bot: FallTemplateBot2026
✅ URL: https://www.metaculus.com/questions/46224 | Minor Errors: 0

❌ Exception: RuntimeError | Message: Error while processing question
❌ Exception: ValueError | Message: could not parse percentiles

================================================================================
⚠️   Partial — 1 succeeded, 2 failed.

  ✅ https://www.metaculus.com/questions/46224

  ❌ RuntimeError: Error while processing question url: 'https://www.metaculus.com/questions/43323'
  ❌ ValueError: could not parse percentiles
================================================================================

================================================================================
💰 이번 실행 AI 비용: $0.3100 (한 번 상한 $1.00, 한 달 목표 $60)
⏭️  비용 상한으로 건너뛴 문제: 없음
================================================================================
"""

STARTED = datetime(2026, 12, 6, 4, 10, 5, tzinfo=timezone.utc)
FINISHED = datetime(2026, 12, 6, 4, 13, 20, tzinfo=timezone.utc)


def env(**extra):
    base = {
        "SHA": "0123456789abcdef0123456789abcdef01234567",
        "COMMIT_MSG": "F006: 시험 결과에 실행 시각 넣기\n\n두 번째 줄",
        "OUTCOME": "success",
        "MISSING": "",
        "SECONDS_TAKEN": "195",
        "STARTED_AT": str(int(STARTED.timestamp())),
    }
    base.update(extra)
    return base


# ---- 시각 ---------------------------------------------------------------------


def test_time_is_shown_in_korea_time_and_utc():
    assert run_report.format_time(STARTED) == "2026-12-06 13:10 KST (2026-12-06 04:10 UTC)"


def test_korea_time_crosses_midnight_correctly():
    late = datetime(2026, 12, 6, 15, 30, tzinfo=timezone.utc)
    assert run_report.format_time(late) == "2026-12-07 00:30 KST (2026-12-06 15:30 UTC)"


def test_report_shows_start_and_summary_time():
    report = run_report.build_report(SUCCESS_LOG, env(), now=FINISHED)
    assert "- 실행 시작: 2026-12-06 13:10 KST (2026-12-06 04:10 UTC)" in report
    assert "- 요약 작성: 2026-12-06 13:13 KST (2026-12-06 04:13 UTC)" in report


def test_missing_or_broken_start_time_is_marked_unknown():
    for value in ("", "어제", "-5"):
        report = run_report.build_report(SUCCESS_LOG, env(STARTED_AT=value), now=FINISHED)
        assert "- 실행 시작: 알 수 없음" in report
        # 요약 작성 시각은 시작 시각이 없어도 보여요.
        assert "- 요약 작성: 2026-12-06 13:13 KST" in report


# ---- 결과 요약 ------------------------------------------------------------------


def test_summary_of_successful_run():
    summary = run_report.summarize_log(SUCCESS_LOG)
    assert summary.published is True
    assert summary.succeeded == 3
    assert summary.failed == 0
    assert summary.with_minor_errors == 1
    assert summary.cost_usd == "$1.2767"
    assert summary.cost_skipped == 2


def test_summary_of_partly_failed_run():
    summary = run_report.summarize_log(PARTIAL_LOG)
    assert summary.succeeded == 1
    assert summary.failed == 2
    assert summary.with_minor_errors == 0
    assert summary.cost_usd == "$0.3100"
    assert summary.cost_skipped == 0


def test_summary_of_dry_run_is_marked_not_published():
    log = SUCCESS_LOG.replace("publish=yes", "publish=no (dry run)").replace(
        "submitted", "produced (dry run)"
    )
    summary = run_report.summarize_log(log)
    assert summary.published is False
    assert summary.succeeded == 3


def test_summary_of_empty_log_says_unknown_instead_of_zero():
    # 봇이 중간에 멈춰 마지막 요약이 없으면 '0건'이 아니라 '알 수 없음'이어야 해요.
    summary = run_report.summarize_log("Traceback (most recent call last):\n  boom\n")
    assert summary.succeeded is None
    assert summary.failed is None
    assert summary.cost_usd is None
    assert summary.cost_skipped is None
    report = run_report.build_report("", env(OUTCOME="failure"), now=FINISHED)
    assert "- 성공한 예측: 알 수 없음" in report
    assert "- 이번 실행 AI 비용: 알 수 없음" in report


def test_report_has_summary_section_with_counts():
    report = run_report.build_report(SUCCESS_LOG, env(), now=FINISHED)
    assert "## 결과 요약" in report
    assert "- 한 줄 판정: 예측 3건 제출, 실패 0건" in report
    assert "- 성공한 예측: 3건 (시험 구역에 제출함)" in report
    assert "- 실패한 문제: 0건" in report
    assert "- 작은 오류가 붙은 예측: 1건" in report
    assert "- 이번 실행 AI 비용: $1.2767" in report
    assert "- 비용 상한으로 건너뛴 문제: 2개" in report


def test_one_line_verdict_for_failures_and_missing_keys():
    partial = run_report.build_report(PARTIAL_LOG, env(), now=FINISHED)
    assert "- 한 줄 판정: 예측 1건 제출, 실패 2건" in partial
    no_keys = run_report.build_report(
        "", env(OUTCOME="", MISSING=" METACULUS_TOKEN", SECONDS_TAKEN=""), now=FINISHED
    )
    assert "- 한 줄 판정: 키가 없어 봇을 돌리지 않음 (METACULUS_TOKEN)" in no_keys
    assert "- 결과: skipped" in no_keys


# ---- 기존 항목 (다음 세션이 읽는 줄) ---------------------------------------------


def test_report_keeps_commit_hash_and_first_line_of_message():
    report = run_report.build_report(SUCCESS_LOG, env(), now=FINISHED)
    assert report.startswith("# 시험 실행 결과\n")
    assert "- 커밋: 0123456789abcdef0123456789abcdef01234567" in report
    assert "- 커밋 메시지: F006: 시험 결과에 실행 시각 넣기\n" in report
    assert "두 번째 줄" not in report
    assert "- 결과: success" in report
    assert "- 걸린 시간(초): 195" in report
    assert "- 없는 키: 없음" in report


def test_manual_run_has_no_commit_message():
    report = run_report.build_report(SUCCESS_LOG, env(COMMIT_MSG=""), now=FINISHED)
    assert "- 커밋 메시지: (수동 실행)" in report


def test_secret_values_are_hidden_everywhere():
    secret = "sk-ant-very-secret-value"
    log = SUCCESS_LOG + f"\ncalling with key {secret}\n"
    report = run_report.build_report(
        log, env(ANTHROPIC_API_KEY=secret, COMMIT_MSG=f"oops {secret}"), now=FINISHED
    )
    assert secret not in report
    assert "[가림]" in report


def test_log_tail_keeps_only_last_150_lines():
    log = "\n".join(f"줄 {i}" for i in range(400))
    report = run_report.build_report(log, env(), now=FINISHED)
    assert "줄 399" in report
    assert "줄 250" in report
    assert "줄 249\n" not in report


# ---- 문제별 요약 (F081) -----------------------------------------------------------
# 봇(main.py, bot/question_lines.py)이 run_questions.json에 문제마다 한 줄을 써요.
# 아래는 그 파일 모양을 손으로 적은 것이에요. SUCCESS_LOG와 같은 실행(제출 3, 건너뜀 2)이에요.


def _row(post_id, kind, status="ok", prediction=None, cost=None, minor=0, note="", title="Q"):
    return {
        "post_id": post_id,
        "url": None if post_id is None else f"https://www.metaculus.com/questions/{post_id}",
        "type": kind,
        "title": title,
        "status": status,
        "prediction": prediction,
        "cost_usd": cost,
        "minor_errors": minor,
        "note": note,
    }


def _questions(rows) -> str:
    return json.dumps({"format": "nunchi-run-questions-v1", "questions": rows}, ensure_ascii=False)


SUCCESS_ROWS = [
    _row(46224, "binary", prediction="12.0%", cost=0.1491, title="Will it rain?"),
    _row(46223, "multiple_choice", prediction="A 50.0%, B 30.0%, C 20.0%", cost=0.2, minor=1),
    _row(43325, "numeric", prediction="10%=-24.6161, 20%=-21.0783, 40%=-17.5211, 60%=-15.4746, 80%=-12.4398, 90%=-9.49153", cost=0.149),
    _row(43322, None, status="skipped"),
    _row(43321, None, status="skipped"),
]


def _section(report: str) -> str:
    return report.split("## 문제별 요약")[1].split("## 로그 끝부분")[0]


def _table(report: str) -> list[str]:
    # 문제 줄만: 번호 칸이 링크이거나 '-'인 줄 (머리 줄 '| 번호'와 구분 줄 '| ---'는 빼요)
    return [line for line in _section(report).splitlines() if line.startswith(("| [", "| - |"))]


def test_question_table_has_one_row_per_question_in_order():
    report = run_report.build_report(SUCCESS_LOG, env(), now=FINISHED, questions_text=_questions(SUCCESS_ROWS))
    assert report.index("## 결과 요약") < report.index("## 문제별 요약") < report.index("## 로그 끝부분")
    assert "| 번호 | 유형 | 상태 | 최종 예측 | 비용 | 제목 |" in _section(report)
    rows = _table(report)
    assert [re.search(r"\[(\d+)\]", r).group(1) for r in rows] == ["46224", "46223", "43325", "43322", "43321"]


def test_question_row_shows_link_type_status_prediction_cost_and_title():
    report = run_report.build_report(SUCCESS_LOG, env(), now=FINISHED, questions_text=_questions(SUCCESS_ROWS))
    first, second, third, skipped, _ = _table(report)
    assert first == (
        "| [46224](https://www.metaculus.com/questions/46224/) | 예/아니오 | 제출함 | 12.0% | $0.149 | Will it rain? |"
    )
    assert "| 객관식 | 제출함 (작은 오류 1건) | A 50.0%, B 30.0%, C 20.0% | $0.200 |" in second
    assert "| 숫자 | 제출함 | 10%=-24.6161," in third and "90%=-9.49153 |" in third
    assert "| - | 건너뜀 (비용 상한) | - | - |" in skipped


@pytest.mark.parametrize(
    "kind, label",
    [("binary", "예/아니오"), ("numeric", "숫자"), ("discrete", "단계형"),
     ("multiple_choice", "객관식"), ("date", "날짜"), ("conditional", "conditional"), (None, "-")],
)
def test_question_type_is_shown_in_korean(kind, label):
    report = run_report.build_report(SUCCESS_LOG, env(), now=FINISHED, questions_text=_questions([_row(1, kind)]))
    (row,) = _table(report)
    assert f"| {label} |" in row


def test_failed_question_shows_reason_and_unknown_number():
    rows = [
        _row(43323, None, status="failed", note="ValueError: could not parse percentiles"),
        _row(None, None, status="failed", note="RuntimeError: boom"),
    ]
    report = run_report.build_report(PARTIAL_LOG, env(), now=FINISHED, questions_text=_questions(rows))
    section = _section(report)
    assert "| [43323](https://www.metaculus.com/questions/43323/) | - | 실패 (ValueError: could not parse percentiles) | - | - |" in section
    assert "| - | - | 실패 (RuntimeError: boom) | - | - |" in section


def test_dry_run_rows_are_not_called_submitted():
    log = SUCCESS_LOG.replace("publish=yes", "publish=no (dry run)").replace("submitted", "produced (dry run)")
    report = run_report.build_report(log, env(), now=FINISHED, questions_text=_questions(SUCCESS_ROWS))
    assert "제출함" not in _section(report)
    assert _table(report)[0].count("| 만듦 (제출 안 함) |") == 1


def test_rows_say_forecast_when_publish_flag_is_unknown():
    report = run_report.build_report("", env(OUTCOME="failure"), now=FINISHED, questions_text=_questions(SUCCESS_ROWS[:1]))
    assert "| 예측함 |" in _table(report)[0]


def test_cells_cannot_break_the_table_and_long_titles_are_cut():
    rows = [_row(5, "binary", prediction="1.0%", title="a | b\nc " + "x" * 200, note="")]
    report = run_report.build_report(SUCCESS_LOG, env(), now=FINISHED, questions_text=_questions(rows))
    (row,) = _table(report)
    assert row.count("|") == 7  # 칸 6개
    assert "\n" not in row
    title = row.rsplit("|", 2)[1].strip()
    assert title.startswith("a / b c x") and title.endswith("…") and len(title) <= 61


def test_secret_values_are_hidden_in_question_rows():
    secret = "sk-ant-very-secret-value"
    rows = [_row(5, None, status="failed", note=f"AuthError: bad key {secret}")]
    report = run_report.build_report(
        SUCCESS_LOG, env(ANTHROPIC_API_KEY=secret), now=FINISHED, questions_text=_questions(rows)
    )
    assert secret not in report
    assert "[가림]" in _section(report)


def test_counts_in_heading_and_check_against_summary_match():
    report = run_report.build_report(SUCCESS_LOG, env(), now=FINISHED, questions_text=_questions(SUCCESS_ROWS))
    assert "## 문제별 요약 (예측 3줄, 실패 0줄, 건너뜀 2줄)" in report
    check = next(line for line in _section(report).splitlines() if line.startswith("- 맞춰 보기"))
    assert check.endswith("→ 맞음")
    assert "예측 3줄 = 3건" in check and "건너뜀 2줄 = 2개" in check


def test_check_warns_when_rows_and_summary_disagree():
    report = run_report.build_report(SUCCESS_LOG, env(), now=FINISHED, questions_text=_questions(SUCCESS_ROWS[:2]))
    check = next(line for line in _section(report).splitlines() if line.startswith("- 맞춰 보기"))
    assert "→ 주의: 다름" in check
    assert "예측 2줄 ≠ 3건" in check and "건너뜀 0줄 ≠ 2개" in check


def test_check_says_unknown_when_bot_stopped_before_final_summary():
    # 실패한 문제가 있으면 템플릿 요약이 오류를 일으켜 마지막 요약 상자가 없어요. 건너뜀 수만 알아요.
    log = (
        "🤖  Running mode=test_questions, publish=yes\n\n"
        "Bot: FallTemplateBot2026\n"
        "✅ URL: https://www.metaculus.com/questions/1 | Minor Errors: 0\n"
        "❌ Exception: RuntimeError | Message: Error while processing question url: 'x'\n"
        "================================================================================\n"
        "💰 이번 실행 AI 비용: $0.3100 (한 번 상한 $1.00, 한 달 목표 $60)\n"
        "⏭️  비용 상한으로 건너뛴 문제: 없음\n"
        "================================================================================\n"
        "RuntimeError: 1 errors occurred while forecasting\n"
    )
    rows = [_row(1, "binary", prediction="5.0%"), _row(2, None, status="failed", note="X: y")]
    report = run_report.build_report(log, env(OUTCOME="failure"), now=FINISHED, questions_text=_questions(rows))
    check = next(line for line in _section(report).splitlines() if line.startswith("- 맞춰 보기"))
    assert "예측 1줄 (요약 없음)" in check and "실패 1줄 (요약 없음)" in check
    assert "건너뜀 0줄 = 0개" in check and check.endswith("→ 맞음")


def test_missing_question_file_is_said_plainly():
    report = run_report.build_report(SUCCESS_LOG, env(), now=FINISHED)
    section = _section(report)
    assert "run_questions.json" in section and "없어요" in section
    assert "| 번호 |" not in section
    no_keys = run_report.build_report("", env(OUTCOME="", MISSING=" METACULUS_TOKEN"), now=FINISHED)
    assert "## 문제별 요약" in no_keys


@pytest.mark.parametrize(
    "text",
    ["{not json", "[]", json.dumps({"format": "other", "questions": []}), json.dumps({"format": "nunchi-run-questions-v1", "questions": [1, 2]})],
)
def test_broken_question_file_is_reported_not_crashed(text):
    report = run_report.build_report(SUCCESS_LOG, env(), now=FINISHED, questions_text=text)
    assert "문제별 기록을 읽지 못했어요" in _section(report)
    assert "- 한 줄 판정: 예측 3건 제출, 실패 0건" in report  # 나머지는 그대로


def test_empty_question_list_says_no_questions():
    report = run_report.build_report(
        "ℹ️   No new questions to forecast on this run.\n", env(), now=FINISHED, questions_text=_questions([])
    )
    assert "다룬 문제가 없어요" in _section(report)


# ---- 스크립트로 실행 (Actions와 같은 방식) ----------------------------------------


def run_script(tmp_path: Path, log: str | None, **extra) -> subprocess.CompletedProcess:
    if log is not None:
        (tmp_path / "run.log").write_text(log, encoding="utf-8")
    script_env = {"PATH": os.environ.get("PATH", ""), **env(**extra)}
    # -I: 저장소 부품을 불러오지 않고 표준 라이브러리만으로 돌아가는지 봐요.
    return subprocess.run(
        [sys.executable, "-I", str(SCRIPT)],
        cwd=tmp_path,
        env=script_env,
        capture_output=True,
        text=True,
        timeout=60,
    )


def test_script_writes_latest_md_from_run_log(tmp_path):
    done = run_script(tmp_path, SUCCESS_LOG)
    assert done.returncode == 0, done.stderr
    latest = (tmp_path / "latest.md").read_text(encoding="utf-8")
    assert "- 실행 시작: 2026-12-06 13:10 KST" in latest
    assert "- 커밋: 0123456789abcdef0123456789abcdef01234567" in latest
    assert "- 한 줄 판정: 예측 3건 제출, 실패 0건" in latest


def test_script_still_writes_latest_md_without_run_log(tmp_path):
    done = run_script(tmp_path, None, OUTCOME="", MISSING=" METACULUS_TOKEN")
    assert done.returncode == 0, done.stderr
    latest = (tmp_path / "latest.md").read_text(encoding="utf-8")
    assert "- 결과: skipped" in latest
    assert "- 실행 시작: 2026-12-06 13:10 KST" in latest


def test_script_reads_default_question_file(tmp_path):
    (tmp_path / "run_questions.json").write_text(_questions(SUCCESS_ROWS), encoding="utf-8")
    done = run_script(tmp_path, SUCCESS_LOG)
    assert done.returncode == 0, done.stderr
    latest = (tmp_path / "latest.md").read_text(encoding="utf-8")
    assert len(_table(latest)) == 5
    assert "→ 맞음" in latest


def test_script_reads_question_file_named_in_env(tmp_path):
    (tmp_path / "other.json").write_text(_questions(SUCCESS_ROWS[:1]), encoding="utf-8")
    (tmp_path / "run_questions.json").write_text(_questions(SUCCESS_ROWS), encoding="utf-8")
    done = run_script(tmp_path, SUCCESS_LOG, RUN_QUESTIONS_FILE="other.json")
    assert done.returncode == 0, done.stderr
    latest = (tmp_path / "latest.md").read_text(encoding="utf-8")
    assert len(_table(latest)) == 1


def test_script_survives_unreadable_question_file(tmp_path):
    (tmp_path / "run_questions.json").write_bytes(b"\xff\xfe\x00 not json")
    done = run_script(tmp_path, SUCCESS_LOG)
    assert done.returncode == 0, done.stderr
    latest = (tmp_path / "latest.md").read_text(encoding="utf-8")
    assert "문제별 기록을 읽지 못했어요" in latest


def test_script_imports_only_standard_library():
    # Actions는 의존성이 없는 맨 python3로 이 스크립트를 돌려요. 시험용 파이썬에는
    # 봇 부품(requests 등)이 깔려 있어서, 위 실행 시험만으로는 이걸 못 잡아요.
    tree = ast.parse(SCRIPT.read_text(encoding="utf-8"))
    imported = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            imported.update(alias.name.split(".")[0] for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module:
            assert node.level == 0, "저장소 안 모듈을 불러오면 안 돼요"
            imported.add(node.module.split(".")[0])
    outside = imported - set(sys.stdlib_module_names) - {"__future__"}
    assert not outside, f"표준 라이브러리가 아닌 모듈: {sorted(outside)}"


def test_script_runs_on_python_3_11_syntax():
    # Actions는 파이썬 3.11로 돌아요. 더 새 문법을 쓰면 거기서만 깨져요.
    ast.parse(SCRIPT.read_text(encoding="utf-8"), feature_version=(3, 11))


# ---- 워크플로 연결 ----------------------------------------------------------------


def builder_steps() -> list[dict]:
    workflow = yaml.safe_load(BUILDER.read_text(encoding="utf-8"))
    (job,) = workflow["jobs"].values()
    return job["steps"]


def step_index(steps: list[dict], predicate) -> int:
    for index, step in enumerate(steps):
        if predicate(step):
            return index
    raise AssertionError("찾는 단계가 워크플로에 없어요")


def test_workflow_records_start_time_before_running_bot():
    steps = builder_steps()
    clock = step_index(steps, lambda s: "started_at=" in str(s.get("run", "")))
    bot = step_index(steps, lambda s: "main.py" in str(s.get("run", "")))
    assert clock < bot, "시작 시각은 봇을 돌리기 전에 적어야 해요"
    assert "if" not in steps[clock], "시작 시각 기록은 조건 없이 늘 돌아야 해요"
    assert steps[clock].get("id"), "시작 시각 단계에 id가 있어야 요약 단계가 읽어요"


def test_workflow_summary_step_uses_script_and_start_time():
    steps = builder_steps()
    clock = next(s for s in steps if "started_at=" in str(s.get("run", "")))
    summary = steps[step_index(steps, lambda s: "bot/run_report.py" in str(s.get("run", "")))]
    assert summary.get("if") == "always()", "요약은 봇이 실패해도 써야 해요"
    assert summary["env"]["STARTED_AT"] == f"${{{{ steps.{clock['id']}.outputs.started_at }}}}"
    for name in ("OUTCOME", "MISSING", "SECONDS_TAKEN", "SHA", "COMMIT_MSG"):
        assert name in summary["env"], f"요약 단계에 {name}이 없어요"


def test_workflow_hides_every_secret_it_receives():
    # 워크플로가 받는 비밀값 이름이 모두 요약 단계에도 들어가야 가릴 수 있어요.
    workflow = yaml.safe_load(BUILDER.read_text(encoding="utf-8"))
    (job,) = workflow["jobs"].values()
    secret_names = {name for name, value in job["env"].items() if "secrets." in str(value)}
    assert secret_names <= set(run_report.SECRET_NAMES)


def test_workflow_bot_and_summary_share_one_question_file():
    # 봇(main.py)이 쓰는 문제별 기록 파일과 요약(run_report.py)이 읽는 파일이 같아야 해요 (F081).
    from bot import question_lines

    assert question_lines.ENV_NAME == run_report.QUESTIONS_ENV
    workflow = yaml.safe_load(BUILDER.read_text(encoding="utf-8"))
    (job,) = workflow["jobs"].values()
    value = job["env"].get(run_report.QUESTIONS_ENV)
    assert value and "${{" not in value and "/" not in value, "작업 폴더 안의 고정 파일 이름이어야 해요"
    steps = builder_steps()
    bot = steps[step_index(steps, lambda s: "main.py" in str(s.get("run", "")))]
    summary = steps[step_index(steps, lambda s: "bot/run_report.py" in str(s.get("run", "")))]
    for step in (bot, summary):
        assert run_report.QUESTIONS_ENV not in (step.get("env") or {}), "단계에서 다른 이름으로 바꾸면 안 돼요"
    assert run_report.QUESTIONS_ENV not in str(bot.get("run", ""))


def test_question_file_is_not_committed_from_local_runs():
    ignored = (ROOT / ".gitignore").read_text(encoding="utf-8").splitlines()
    assert "run_questions.json" in ignored
