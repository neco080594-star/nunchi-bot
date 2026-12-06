"""대회·컵 워크플로의 실전 스위치 시험 (F005).

진짜 대회(정규 대회, MiniBench, Metaculus 컵)에 예측을 올리는 워크플로는
먼저 gate 일(job)이 config/live.txt를 읽고, 그 값이 on일 때만 예측하는 일이 돌아야 해요.

이 시험은 세 가지를 봐요.
1. 저장소의 모든 워크플로에서 '시험 구역이 아닌 곳'으로 봇(main.py)을 돌리는 일을 찾아서,
   하나도 빠짐없이 gate에 묶여 있는지.
2. gate가 실제로 쓰는 셸 명령을 여러 가지 live.txt 내용으로 직접 돌려서,
   어떤 값일 때 예측하는 일이 깨어나는지.
3. GitHub의 == 비교는 대소문자를 가리지 않아요. 그래서 gate가 'ON'·'On'을 그대로 내보내면
   GitHub는 on으로 보고 예측을 올려요. init.sh와 실전 스위치 시험은 이런 값을 오타로 보니,
   gate도 정확히 소문자 on일 때만 on을 내보내야 해요.

조건 모양이 바뀌어 흉내 낼 수 없으면 시험이 실패해서 사람이 다시 보게 해요.
"""
import re
import subprocess
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parent.parent
WORKFLOWS = ROOT / ".github" / "workflows"
LIVE_PATH = "config/live.txt"

# 진짜 대회에 예측을 올리는 워크플로. 이 둘은 반드시 찾아져야 해요.
EXPECTED_LIVE_WORKFLOWS = {"run_bot_on_tournament.yaml", "run_bot_on_metaculus_cup.yaml"}

BOT_SCRIPT = re.compile(r"\bmain(?:_with_no_framework)?\.py\b")
MODE_ARG = re.compile(r"--mode[ =]+(\S+)")
NEEDS_OUTPUT_EQ = re.compile(r"^needs\.([\w-]+)\.outputs\.([\w-]+)\s*==\s*'([^']*)'$")
STEP_OUTPUT_REF = re.compile(r"^\$\{\{\s*steps\.([\w-]+)\.outputs\.([\w-]+)\s*\}\}$")


def load(path: Path) -> dict:
    return yaml.safe_load(path.read_text(encoding="utf-8"))


def all_workflows() -> list[Path]:
    return sorted(WORKFLOWS.glob("*.y*ml"))


def jobs(workflow: dict) -> dict:
    return workflow.get("jobs") or {}


def needs_of(job: dict) -> list[str]:
    needs = job.get("needs") or []
    return [needs] if isinstance(needs, str) else list(needs)


def posts_to_real_competition(job: dict) -> bool:
    """봇을 시험 구역(test_questions)이 아닌 곳으로 돌리는 단계가 있으면 참.

    main.py는 --mode를 안 주면 정규 대회(tournament)로 돌아요.
    """
    for step in job.get("steps") or []:
        run = str(step.get("run", ""))
        if not BOT_SCRIPT.search(run):
            continue
        modes = MODE_ARG.findall(run)
        if not modes or any(mode != "test_questions" for mode in modes):
            return True
    return False


def live_jobs() -> list[tuple[Path, str, dict, dict]]:
    """(파일, 일 이름, 일, 워크플로 전체) — 진짜 대회에 예측을 올리는 일 전부."""
    found = []
    for path in all_workflows():
        workflow = load(path)
        for name, job in jobs(workflow).items():
            if posts_to_real_competition(job):
                found.append((path, name, job, workflow))
    return found


def job_runs(condition: str | None, gate_outputs: dict[str, dict[str, str]]) -> bool:
    """GitHub의 job if 조건을 흉내 내요. needs.<일>.outputs.<값> == '...' 한 가지 꼴만 알아요.

    GitHub는 문자열을 비교할 때 대소문자를 가리지 않아요. 그래서 'ON' == 'on'도 참이에요.
    조건이 없으면 앞의 일이 성공했을 때 항상 돌아요.
    """
    if not condition:
        return True
    condition = condition.strip()
    if condition.startswith("${{") and condition.endswith("}}"):
        condition = condition[3:-2].strip()
    match = NEEDS_OUTPUT_EQ.match(condition)
    if not match:
        raise AssertionError(f"흉내 낼 수 없는 조건이에요. 사람이 다시 봐야 해요: {condition!r}")
    job_name, output_name, expected = match.groups()
    actual = gate_outputs.get(job_name, {}).get(output_name, "")
    return actual.lower() == expected.lower()


def gate_script(gate_job: dict) -> tuple[str, str]:
    """gate 일이 내보내는 live 값을 만드는 단계의 (단계 id, 셸 명령)."""
    outputs = gate_job.get("outputs") or {}
    assert "live" in outputs, "gate 일이 live 값을 내보내지 않아요 (outputs.live 없음)"
    ref = STEP_OUTPUT_REF.match(str(outputs["live"]).strip())
    assert ref, f"gate의 outputs.live 모양을 알 수 없어요: {outputs['live']!r}"
    step_id, output_name = ref.groups()
    assert output_name == "live"
    for step in gate_job.get("steps") or []:
        if step.get("id") == step_id:
            run = step.get("run")
            assert run, f"gate의 '{step_id}' 단계에 셸 명령이 없어요"
            return step_id, run
    raise AssertionError(f"gate에서 id가 '{step_id}'인 단계를 못 찾았어요")


def run_gate(script: str, tmp_path: Path, live_text: str | None) -> dict[str, str]:
    """gate 명령을 GitHub처럼 bash -e로 돌리고, GITHUB_OUTPUT에 적힌 값을 돌려줘요.

    live_text가 None이면 config/live.txt 파일이 없는 경우예요.
    """
    work = tmp_path / "repo"
    (work / "config").mkdir(parents=True)
    if live_text is not None:
        (work / LIVE_PATH).write_text(live_text, encoding="utf-8")
    output_file = tmp_path / "github_output"
    output_file.write_text("", encoding="utf-8")
    subprocess.run(
        ["bash", "-e", "-c", script],
        cwd=work,
        env={"GITHUB_OUTPUT": str(output_file), "PATH": "/usr/bin:/bin"},
        check=True,
        capture_output=True,
        text=True,
        timeout=30,
    )
    values: dict[str, str] = {}
    for line in output_file.read_text(encoding="utf-8").splitlines():
        assert "<<" not in line.split("=", 1)[0], "여러 줄 출력 모양은 흉내 내지 않아요"
        key, sep, value = line.partition("=")
        if sep:
            values[key] = value  # 같은 이름이 여러 번 나오면 마지막 값이 남아요
    return values


def forecast_would_run(path: Path, job_name: str, tmp_path: Path, live_text: str | None) -> bool:
    workflow = load(path)
    job = jobs(workflow)[job_name]
    gate_outputs = {}
    for dep in needs_of(job):
        dep_job = jobs(workflow)[dep]
        if (dep_job.get("outputs") or {}).get("live"):
            _, script = gate_script(dep_job)
            values = run_gate(script, tmp_path / dep, live_text)
            gate_outputs[dep] = {"live": values.get("live", "")}
    return job_runs(job.get("if"), gate_outputs)


# ---------------------------------------------------------------------------
# 1. 찾기와 묶임


def test_live_workflows_found():
    found = {path.name for path, *_ in live_jobs()}
    assert EXPECTED_LIVE_WORKFLOWS <= found, (
        f"진짜 대회에 예측하는 워크플로를 못 찾았어요. 찾은 것: {sorted(found)}"
    )


@pytest.mark.parametrize("name", sorted(EXPECTED_LIVE_WORKFLOWS))
def test_live_workflow_yaml_parses(name):
    workflow = load(WORKFLOWS / name)
    assert isinstance(workflow, dict) and jobs(workflow)


def test_every_live_job_waits_for_a_gate_that_reads_the_switch():
    for path, name, job, workflow in live_jobs():
        gates = [
            dep for dep in needs_of(job)
            if (jobs(workflow).get(dep, {}).get("outputs") or {}).get("live")
        ]
        assert gates, f"{path.name}의 '{name}'이 실전 스위치(gate)를 기다리지 않아요"
        assert job.get("if"), f"{path.name}의 '{name}'에 실행 조건(if)이 없어요"
        for gate in gates:
            gate_job = jobs(workflow)[gate]
            assert not posts_to_real_competition(gate_job), "gate가 직접 봇을 돌리면 안 돼요"
            assert not gate_job.get("if"), "gate는 조건 없이 늘 돌아서 스위치를 읽어야 해요"
            _, script = gate_script(gate_job)
            assert LIVE_PATH in script, f"{path.name}의 gate가 {LIVE_PATH}를 읽지 않아요"
            uses = [str(step.get("uses", "")) for step in gate_job.get("steps") or []]
            assert any(u.startswith("actions/checkout@") for u in uses), (
                f"{path.name}의 gate가 저장소를 받지 않아서 스위치 파일을 읽을 수 없어요"
            )


# ---------------------------------------------------------------------------
# 2. gate 명령을 직접 돌려 보기

SWITCH_CASES = [
    ("off\n", False),
    ("off", False),
    ("on\n", True),
    ("on", True),
    (" on \r\n", True),  # init.sh처럼 공백·줄바꿈은 지우고 봐요
    ("On\n", False),  # 대소문자 오타는 꺼진 것으로 봐요 (init.sh도 실패시켜요)
    ("ON\n", False),
    ("oN", False),
    ("", False),  # 빈 파일
    (None, False),  # 파일이 없음
    ("onn\n", False),
    ("on # 승인\n", False),
    ("off\non\n", False),
    ("live=on\n", False),
]


@pytest.mark.parametrize("live_text, expected", SWITCH_CASES)
def test_forecast_runs_only_when_switch_is_exactly_on(tmp_path, live_text, expected):
    cases = live_jobs()
    assert cases
    for i, (path, name, _job, _workflow) in enumerate(cases):
        got = forecast_would_run(path, name, tmp_path / f"case{i}", live_text)
        assert got is expected, (
            f"{path.name}의 '{name}': live.txt={live_text!r}일 때 "
            f"{'예측이 돌아요' if got else '예측이 안 돌아요'} (기대: {'돎' if expected else '안 돎'})"
        )


def test_gate_writes_exactly_on_or_off(tmp_path):
    """gate가 내보내는 값 자체도 on/off 둘 중 하나여야 기록을 읽기 쉬워요."""
    for i, (path, name, job, workflow) in enumerate(live_jobs()):
        for dep in needs_of(job):
            dep_job = jobs(workflow)[dep]
            if not (dep_job.get("outputs") or {}).get("live"):
                continue
            _, script = gate_script(dep_job)
            for j, (text, expected) in enumerate(SWITCH_CASES):
                values = run_gate(script, tmp_path / f"{i}-{dep}-{j}", text)
                assert values.get("live") == ("on" if expected else "off"), (
                    f"{path.name}의 gate: live.txt={text!r} → live={values.get('live')!r}"
                )


# ---------------------------------------------------------------------------
# 3. 흉내 내는 함수 자체의 시험


def test_simulator_is_case_insensitive_like_github():
    assert job_runs("needs.gate.outputs.live == 'on'", {"gate": {"live": "ON"}})
    assert not job_runs("needs.gate.outputs.live == 'on'", {"gate": {"live": "off"}})
    assert job_runs(None, {})


def test_simulator_rejects_unknown_condition():
    with pytest.raises(AssertionError):
        job_runs("always()", {})
    with pytest.raises(AssertionError):
        job_runs("needs.gate.outputs.live != 'off'", {"gate": {"live": "off"}})


def test_detects_bot_runs_by_mode():
    def job(run):
        return {"steps": [{"run": run}]}

    assert posts_to_real_competition(job("uv run python main.py"))
    assert posts_to_real_competition(job("uv run python main.py --mode metaculus_cup"))
    assert posts_to_real_competition(job("python main.py --mode=tournament"))
    assert posts_to_real_competition(job("python main_with_no_framework.py"))
    assert not posts_to_real_competition(job("uv run python main.py --mode test_questions"))
    assert not posts_to_real_competition(job("uv sync --locked"))
