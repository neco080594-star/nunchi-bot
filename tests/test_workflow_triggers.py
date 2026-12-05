"""시험 실행 워크플로의 실행 조건 시험 (F004).

builder_test.yaml은 main에 푸시될 때마다 깨어나지만, 봇을 실제로 돌리는 일(job)은
커밋 메시지에 [test]가 있거나 사람이 손으로 실행(workflow_dispatch)했을 때만 해요.
봇을 한 번 돌리면 AI 비용이 1달러쯤 들어서, 이 조건이 풀리면 푸시마다 돈이 나가요.

GitHub의 if 조건을 아래 job_runs()로 흉내 내서, 어떤 커밋 메시지에 돌고 안 도는지
예시로 확인해요. 조건 모양이 바뀌어 흉내 낼 수 없으면 시험이 실패해서 사람이 다시 보게 해요.
"""
import re
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parent.parent
WORKFLOWS = ROOT / ".github" / "workflows"
BUILDER = WORKFLOWS / "builder_test.yaml"

# 이 표시가 커밋 메시지에 있어야 시험 실행이 돌아요 (CLAUDE.md 출근 루틴 6번).
TEST_MARK = "[test]"

TERM_EVENT = re.compile(r"^github\.event_name\s*==\s*'([^']*)'$")
TERM_MESSAGE = re.compile(
    r"^contains\(\s*github\.event\.head_commit\.message\s*,\s*'([^']*)'\s*\)$"
)


def load(path: Path) -> dict:
    return yaml.safe_load(path.read_text(encoding="utf-8"))


def triggers(workflow: dict) -> dict:
    """워크플로가 깨어나는 사건 목록. PyYAML은 'on:'을 참(True)으로 읽어서 둘 다 봐요."""
    on = workflow.get("on", workflow.get(True))
    if isinstance(on, str):
        return {on: None}
    if isinstance(on, list):
        return {name: None for name in on}
    return dict(on or {})


def job_runs(condition: str, event_name: str, head_message: str | None) -> bool:
    """GitHub의 job if 조건을 흉내 내요. 'A || B || ...' 꼴만 알아요.

    - github.event_name == '...' : 사건 이름이 같으면 참
    - contains(github.event.head_commit.message, '...') : 마지막 커밋 메시지에 글자가 있으면 참.
      GitHub의 contains()는 대소문자를 가리지 않아요. 메시지가 없으면 빈 글로 봐요.
    """
    condition = condition.strip()
    if condition.startswith("${{") and condition.endswith("}}"):
        condition = condition[3:-2].strip()
    result = False
    for term in condition.split("||"):
        term = term.strip()
        if match := TERM_EVENT.match(term):
            result = result or event_name == match.group(1)
        elif match := TERM_MESSAGE.match(term):
            result = result or match.group(1).lower() in (head_message or "").lower()
        else:
            raise AssertionError(f"흉내 낼 수 없는 조건이에요. 사람이 다시 봐야 해요: {term!r}")
    return result


def gated_jobs(workflow: dict) -> dict:
    return workflow.get("jobs") or {}


def test_builder_yaml_parses():
    workflow = load(BUILDER)
    assert isinstance(workflow, dict)
    assert gated_jobs(workflow), "builder_test.yaml에 job이 없어요"


def test_builder_wakes_only_on_push_to_main_or_by_hand():
    on = triggers(load(BUILDER))
    assert set(on) == {"push", "workflow_dispatch"}, (
        f"시험 실행은 main 푸시와 손 실행으로만 깨어나야 해요. 지금: {sorted(on)}"
    )
    assert (on["push"] or {}).get("branches") == ["main"]


def test_every_job_needs_test_mark_or_manual_run():
    for name, job in gated_jobs(load(BUILDER)).items():
        condition = job.get("if")
        assert condition, f"job '{name}'에 실행 조건(if)이 없어서 푸시마다 돌아요"
        assert TEST_MARK in condition, f"job '{name}' 조건에 {TEST_MARK} 확인 문구가 없어요"
        assert not job_runs(condition, "push", "F004 통과: 실행 조건 확인")
        assert job_runs(condition, "push", f"봇 프롬프트 고침 {TEST_MARK}")
        assert job_runs(condition, "workflow_dispatch", None)


@pytest.mark.parametrize(
    "event_name, head_message, expected",
    [
        ("push", "F004 통과: 실행 조건 확인", False),  # 평소 커밋은 안 돌아요
        ("push", "봇 프롬프트 고침 [test]", True),
        ("push", "[test] 시험 실행", True),
        # 주의: 첫 줄이 아니라 본문에 있어도, 설명하려고 적어도 돌아요 (1달러쯤 나가요)
        ("push", "첫 줄\n\n본문 설명에 [test] 언급", True),
        ("push", "대문자도 돌아요 [TEST]", True),  # GitHub contains()는 대소문자 무시
        ("push", "괄호 없는 test 낱말", False),
        ("push", "", False),
        ("push", None, False),  # 마지막 커밋 정보가 없는 푸시 (예: 가지만 지움)
        ("workflow_dispatch", None, True),  # 사람이 손으로 누르면 돌아요
    ],
)
def test_gate_examples(event_name, head_message, expected):
    (job,) = gated_jobs(load(BUILDER)).values()
    assert job_runs(job["if"], event_name, head_message) is expected


def test_bot_run_step_is_inside_gated_job():
    """봇을 돌리는 단계는 조건이 걸린 job 안에만 있어야 해요."""
    found = False
    for job in gated_jobs(load(BUILDER)).values():
        for step in job.get("steps") or []:
            if "main.py" in str(step.get("run", "")):
                found = True
                assert job.get("if"), "봇을 돌리는 job에 조건이 없어요"
    assert found, "builder_test.yaml에서 main.py를 돌리는 단계를 못 찾았어요"


def test_simulator_rejects_unknown_condition():
    with pytest.raises(AssertionError):
        job_runs("always()", "push", "아무 말")


def test_no_other_workflow_runs_test_questions_automatically():
    """시험 구역 문제로 봇을 돌리는 다른 워크플로는 손 실행만 되거나 [test] 조건이 걸려야 해요."""
    for path in sorted(WORKFLOWS.glob("*.y*ml")):
        workflow = load(path)
        automatic = set(triggers(workflow)) - {"workflow_dispatch"}
        for name, job in gated_jobs(workflow).items():
            runs_test_questions = any(
                "--mode test_questions" in str(step.get("run", ""))
                for step in job.get("steps") or []
            )
            if runs_test_questions and automatic:
                condition = job.get("if") or ""
                assert TEST_MARK in condition, (
                    f"{path.name}의 job '{name}'이 {sorted(automatic)} 때 조건 없이 봇을 돌려요"
                )
                assert not job_runs(condition, "push", "평소 커밋")
