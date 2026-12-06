"""시험 실행 결과 파일(latest.md) 만들기 시험 (F006).

builder_test.yaml이 봇을 시험 구역에서 돌린 뒤 bot/run_report.py로 latest.md를 써요.
다음 세션의 AI 직원과 감독은 이 파일만 보고 판단하니까, 아래가 꼭 보여야 해요.
- 실행 시각 (한국 시각과 세계 표준시 둘 다)
- 커밋 해시 (어느 커밋의 시험인지)
- 결과 요약 (성공한 예측 수, 실패 수, 비용, 비용 상한으로 건너뛴 문제 수)

로그는 실제 시험 실행(2026-12-05, 1b2e2b5)의 출력 모양을 줄여서 옮겨 왔어요.
"""
import ast
import os
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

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
