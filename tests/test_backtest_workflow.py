"""과거 문제 채점 워크플로(backtest.yaml) 시험 (F018).

AI 직원이 커밋 메시지에 [backtest]를 넣어 main에 올리거나 사람이 손으로 누르면,
Actions가 채점 실행기(backtest/run.py)를 돌려 점수표를 test-results 가지에 올려요.
- backtest_latest.md: 사람이 읽는 점수표 (커밋, 채점 단계 결과, 점수표)
- backtest_latest.json: 다음 채점과 비교할 때 쓰는 점수 (점수표가 없으면 옛 파일을 지워요)
- runs/backtest-<시각>-<커밋>.md: 지난 기록

지금은 건식 채점만 해요 (가짜 문제 4개 + 가짜 AI, 인터넷·키 없음, 비용 0).
진짜 AI 채점(F019)은 해결된 문제를 받을 길(BLOCKED.md 질문 3)과 채점용 비용 상한이 정해진 뒤
이 시험을 일부러 바꿔서 열어요. 그전에 누가 AI 키를 넣거나 --dry-run을 빼면 시험이 실패해요.

GitHub의 if 조건은 job_runs()로 흉내 내고, 워크플로 안의 셸 명령은 꺼내서 직접 돌려 봐요.
test-results 가지에 올리는 단계는 GitHub 주소를 이 컴퓨터의 빈 저장소로 바꿔 끼워 돌려요.
"""
import json
import os
import re
import subprocess
import sys
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parent.parent
WORKFLOWS = ROOT / ".github" / "workflows"
WORKFLOW = WORKFLOWS / "backtest.yaml"

MARK = "[backtest]"

TERM_EVENT = re.compile(r"^github\.event_name\s*==\s*'([^']*)'$")
TERM_MESSAGE = re.compile(r"^contains\(\s*github\.event\.head_commit\.message\s*,\s*'([^']*)'\s*\)$")
SECRET_REF = re.compile(r"secrets\.([A-Za-z_][A-Za-z0-9_]*)")


def job_runs(condition: str, event_name: str, head_message: str | None) -> bool:
    """GitHub job if 조건 흉내 ('A || B' 꼴만). contains()는 대소문자를 가리지 않아요."""
    condition = condition.strip()
    if condition.startswith("${{") and condition.endswith("}}"):
        condition = condition[3:-2].strip()
    result = False
    for term in condition.split("||"):
        term = term.strip()
        if m := TERM_EVENT.match(term):
            result = result or event_name == m.group(1)
        elif m := TERM_MESSAGE.match(term):
            result = result or m.group(1).lower() in (head_message or "").lower()
        else:
            raise AssertionError(f"흉내 낼 수 없는 조건이에요. 사람이 다시 봐야 해요: {term!r}")
    return result


def load(path: Path) -> dict:
    return yaml.safe_load(path.read_text(encoding="utf-8"))


def triggers(workflow: dict) -> dict:
    """PyYAML은 'on:'을 참(True)으로 읽어서 둘 다 봐요."""
    on = workflow.get("on", workflow.get(True))
    if isinstance(on, str):
        return {on: None}
    if isinstance(on, list):
        return {name: None for name in on}
    return dict(on or {})


def the_job() -> dict:
    jobs = load(WORKFLOW).get("jobs") or {}
    assert len(jobs) == 1, f"backtest.yaml에는 일(job)이 하나만 있어야 해요. 지금: {sorted(jobs)}"
    return next(iter(jobs.values()))


def step_named(name: str) -> dict:
    found = [step for step in the_job().get("steps") or [] if step.get("name") == name]
    assert len(found) == 1, f"'{name}' 단계를 하나 찾아야 해요. 찾은 수: {len(found)}"
    return found[0]


def run_texts(job: dict) -> str:
    return "\n".join(str(step.get("run", "")) for step in job.get("steps") or [])


# 워크플로 단계 이름 (시험이 셸 명령을 꺼내 돌릴 때 써요)
SCORE_STEP = "Score (dry run)"
WRITE_STEP = "Write backtest_latest.md"
PUBLISH_STEP = "Publish to test-results branch"


# ---- 깨어나는 때와 실행 조건 ------------------------------------------------------------


def test_workflow_wakes_only_on_push_to_main_or_by_hand():
    on = triggers(load(WORKFLOW))
    assert set(on) == {"push", "workflow_dispatch"}, f"예약 실행 없이 푸시와 손 실행만이어야 해요. 지금: {sorted(on)}"
    assert (on["push"] or {}).get("branches") == ["main"]


def test_job_has_mark_condition():
    condition = the_job().get("if")
    assert condition, "채점 일에 실행 조건(if)이 없어서 푸시마다 돌아요"
    assert MARK in condition


@pytest.mark.parametrize(
    "event_name, message, expected",
    [
        ("push", "F018 진행: 채점 워크플로 [backtest]", True),
        ("push", "[BACKTEST] 대문자", True),  # GitHub contains()는 대소문자를 가리지 않아요
        ("push", "첫 줄\n\n본문에 [backtest] 언급", True),  # 본문에 적기만 해도 돌아요
        ("push", "평소 커밋", False),
        ("push", "시험 실행 [test]", False),
        ("push", "수집 [collect]", False),
        ("push", "그림자 예측 [zero]", False),
        ("push", "키 확인 [keycheck]", False),
        ("push", "괄호 없는 backtest 낱말", False),
        ("push", "", False),
        ("push", None, False),  # 마지막 커밋 정보가 없는 푸시
        ("workflow_dispatch", None, True),
    ],
)
def test_gate_examples(event_name, message, expected):
    assert job_runs(the_job()["if"], event_name, message) is expected


def test_backtest_mark_starts_no_other_marked_workflow():
    """[backtest] 커밋이 시험 실행([test], 약 1달러)이나 다른 표시 워크플로를 깨우면 안 돼요.
    '[backtest]' 안에 'test]'가 들어 있어서 일부러 확인해요."""
    checked = []
    for path in sorted(WORKFLOWS.glob("*.y*ml")):
        if path == WORKFLOW:
            continue
        for name, job in (load(path).get("jobs") or {}).items():
            condition = job.get("if") or ""
            if "head_commit.message" not in condition:
                continue
            assert not job_runs(condition, "push", f"F018 진행 {MARK}"), f"{path.name}의 '{name}'이 {MARK}로 깨어나요"
            checked.append(path.name)
    assert {"builder_test.yaml", "backtest_collect.yaml", "zero_shadow.yaml", "key_check.yaml"} <= set(checked)


def test_only_this_workflow_runs_scoring_and_never_automatically():
    """채점 실행기를 돌리는 일은 backtest.yaml 하나뿐이고, 표시나 손 실행 없이는 안 돌아요."""
    found = []
    for path in sorted(WORKFLOWS.glob("*.y*ml")):
        workflow = load(path)
        for name, job in (workflow.get("jobs") or {}).items():
            if "backtest.run" not in run_texts(job):
                continue
            found.append(path.name)
            assert "schedule" not in triggers(workflow), f"{path.name}이 예약 실행으로 채점해요"
            condition = job.get("if") or ""
            assert MARK in condition
            assert not job_runs(condition, "push", "평소 커밋")
    assert found == ["backtest.yaml"]


# ---- 무엇을 돌리나: 건식 채점만, 봇·실전·비밀값 없음 ------------------------------------


def test_scoring_step_is_dry_run_only():
    run = str(step_named(SCORE_STEP).get("run", ""))
    assert "uv run python -m backtest.run" in run
    assert "--dry-run" in run, "진짜 AI 채점은 F019에서 비용 상한을 정한 뒤 일부러 열어요"
    # 점수표는 공개 가지에 올라가요. 진짜 문제의 문제별 예측·점수를 보면 숨겨진 정답을 거꾸로 알 수 있어서,
    # 올려도 되는지(BLOCKED.md 질문 2) 정해질 때까지 가짜 문제(지어낸 정답)만 채점해요.
    assert "--questions" not in run


def test_job_never_runs_the_bot_or_touches_live_switch():
    text = run_texts(the_job())
    assert "main.py" not in text
    assert "--mode" not in text
    assert "bot.shadow" not in text
    assert "live.txt" not in text


def test_only_github_token_is_used():
    """AI 키가 없으니 돈이 안 나가고, Metaculus 토큰이 없으니 Metaculus에 아무것도 못 올려요."""
    secrets = set(SECRET_REF.findall(WORKFLOW.read_text(encoding="utf-8")))
    assert secrets == {"GITHUB_TOKEN"}, f"건식 채점에는 GITHUB_TOKEN만 있어야 해요. 지금: {sorted(secrets)}"


def test_report_steps_run_even_when_scoring_fails():
    assert step_named(SCORE_STEP).get("continue-on-error") is True
    assert step_named(WRITE_STEP).get("if") == "always()"
    assert step_named(PUBLISH_STEP).get("if") == "always()"
    names = [step.get("name") for step in the_job().get("steps") or []]
    assert names.index(SCORE_STEP) < names.index(WRITE_STEP) < names.index(PUBLISH_STEP)


def test_publish_never_force_pushes():
    run = str(step_named(PUBLISH_STEP).get("run", ""))
    assert "test-results" in run
    push_parts = [part for part in re.split(r"\|\||&&|;|\{|\}", run) if "git push" in part]
    assert push_parts
    for part in push_parts:
        for token in part.split():
            assert not token.startswith("--force"), part
            assert not (token.startswith("-") and not token.startswith("--") and "f" in token), part
            assert not token.startswith("+"), part  # +가지 이름도 강제로 덮어써요


# ---- 셸 명령을 꺼내 직접 돌려 보기 ---------------------------------------------------------


def _bash(script: str, *, cwd: Path, env: dict) -> subprocess.CompletedProcess:
    full_env = {k: v for k, v in os.environ.items() if k not in ("GITHUB_TOKEN", "GH_TOKEN")}
    full_env.update(env)
    return subprocess.run(
        ["bash", "-e", "-c", script], cwd=cwd, env=full_env, capture_output=True, text=True, timeout=300
    )


def _step_script(name: str) -> str:
    return str(step_named(name)["run"])


def _job_env() -> dict:
    return {k: str(v) for k, v in (the_job().get("env") or {}).items() if "${{" not in str(v)}


def _run_score_and_write(runner_temp: Path, outcome: str | None = None) -> subprocess.CompletedProcess:
    env = {**_job_env(), "RUNNER_TEMP": str(runner_temp), "SHA": "abc1234def5678"}
    # uv 대신 지금 파이썬으로 같은 명령을 돌려요 (uv run이 하는 일은 의존성 맞추기뿐이에요).
    score = _step_script(SCORE_STEP).replace("uv run python", f'"{sys.executable}"')
    scored = _bash(score, cwd=ROOT, env=env)
    env["OUTCOME"] = outcome or ("success" if scored.returncode == 0 else "failure")
    written = _bash(_step_script(WRITE_STEP), cwd=ROOT, env=env)
    assert written.returncode == 0, written.stderr
    return scored


@pytest.fixture(scope="module")
def dry_run_outputs(tmp_path_factory) -> Path:
    runner_temp = tmp_path_factory.mktemp("runner_temp")
    scored = _run_score_and_write(runner_temp)
    assert scored.returncode == 0, scored.stdout[-2000:] + scored.stderr[-2000:]
    return runner_temp


def test_real_dry_run_writes_scores_into_runner_temp(dry_run_outputs):
    out = dry_run_outputs / "backtest"
    scores = json.loads((out / "scores.json").read_text(encoding="utf-8"))
    assert scores["format"] == "nunchi-backtest-scores/1"
    assert scores["mode"] == "dryrun"
    assert scores["summary"]["total"] == 4
    assert scores["summary"]["scored"] == 4
    # 저장소 안(backtest/results)이 아니라 Actions 임시 폴더에 써요
    assert (out / "scores.md").exists()


def test_latest_md_has_commit_outcome_and_score_table(dry_run_outputs):
    text = (dry_run_outputs / "backtest" / "backtest_latest.md").read_text(encoding="utf-8")
    lines = text.splitlines()
    assert lines[0].startswith("# ")
    assert [line for line in lines if line.startswith("# ")] == [lines[0]], "맨 위 제목은 하나만"
    assert "- 커밋: abc1234def5678" in text
    assert "- 채점 단계 결과(Actions): success" in text
    assert re.search(r"- 요약 작성: \d{4}-\d{2}-\d{2} \d{2}:\d{2} KST", text)
    assert "## 과거 문제 채점 결과" in text  # 점수표 제목은 한 단계 내려요
    assert "### 전체 점수" in text
    assert "### 문제별 점수" in text
    assert "건식 실행" in text
    assert "| 전체 | 4 |" in text


def test_latest_md_says_so_when_scoring_stopped(tmp_path):
    (tmp_path / "backtest.log").write_text("첫 줄\n채점 실행기 멈춤: 마지막 기록 줄\n", encoding="utf-8")
    env = {"RUNNER_TEMP": str(tmp_path), "SHA": "fff0000", "OUTCOME": "failure"}
    written = _bash(_step_script(WRITE_STEP), cwd=ROOT, env=env)
    assert written.returncode == 0, written.stderr
    text = (tmp_path / "backtest" / "backtest_latest.md").read_text(encoding="utf-8")
    assert "- 커밋: fff0000" in text
    assert "- 채점 단계 결과(Actions): failure" in text
    assert "점수표가 없어요" in text
    assert "채점 실행기 멈춤: 마지막 기록 줄" in text  # 기록 끝부분이 보여요
    assert not (tmp_path / "backtest" / "scores.json").exists()


def test_latest_md_is_written_even_without_log(tmp_path):
    """의존성 설치에서 멈추면 채점 단계가 건너뛰어져 기록도 없어요. 그래도 요약은 써요."""
    env = {"RUNNER_TEMP": str(tmp_path), "SHA": "fff0000", "OUTCOME": "skipped"}
    written = _bash(_step_script(WRITE_STEP), cwd=ROOT, env=env)
    assert written.returncode == 0, written.stderr
    text = (tmp_path / "backtest" / "backtest_latest.md").read_text(encoding="utf-8")
    assert "- 채점 단계 결과(Actions): skipped" in text
    assert "점수표가 없어요" in text


def test_score_step_failure_is_visible(tmp_path, monkeypatch):
    """채점 실행기가 실패 종료하면 단계도 실패해야 해요 (파이프 뒤 tee가 종료 코드를 삼키지 않게)."""
    env = {**_job_env(), "RUNNER_TEMP": str(tmp_path), "SHA": "abc"}
    score = _step_script(SCORE_STEP).replace("uv run python -m backtest.run", f'"{sys.executable}" -c "import sys; print(\'멈춤\'); sys.exit(1)"')
    result = _bash(score, cwd=ROOT, env=env)
    assert result.returncode != 0
    assert "멈춤" in (tmp_path / "backtest.log").read_text(encoding="utf-8")


# ---- test-results 가지에 올리기 (GitHub 주소를 이 컴퓨터의 빈 저장소로 바꿔 끼움) -----------


def _git(*args, cwd: Path, env: dict | None = None) -> str:
    return subprocess.run(["git", *args], cwd=cwd, env=env, check=True, capture_output=True, text=True).stdout


@pytest.fixture()
def fake_remote(tmp_path) -> tuple[Path, dict]:
    """test-results 가지에 다른 워크플로의 latest.md가 이미 있는 가짜 GitHub 저장소."""
    remote = tmp_path / "remote.git"
    _git("init", "-q", "--bare", str(remote), cwd=tmp_path)
    seed = tmp_path / "seed"
    seed.mkdir()
    _git("init", "-q", cwd=seed)
    _git("checkout", "-q", "--orphan", "test-results", cwd=seed)
    (seed / "latest.md").write_text("시험 실행 결과\n", encoding="utf-8")
    _git("add", "latest.md", cwd=seed)
    _git("-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "seed", cwd=seed)
    _git("push", "-q", str(remote), "test-results", cwd=seed)

    gitconfig = tmp_path / "gitconfig"
    gitconfig.write_text(
        f'[url "{remote.as_uri()}"]\n'
        "    insteadOf = https://x-access-token:dummy-token@github.com/owner/nunchi-bot.git\n"
        "[init]\n    defaultBranch = main\n",
        encoding="utf-8",
    )
    env = {
        "GIT_CONFIG_GLOBAL": str(gitconfig),
        "GIT_CONFIG_NOSYSTEM": "1",
        "GH_TOKEN": "dummy-token",
        "GITHUB_REPOSITORY": "owner/nunchi-bot",
        "SHA": "abc1234def5678",
        "HOME": str(tmp_path),
    }
    return remote, env


def _remote_files(remote: Path) -> dict[str, str]:
    names = _git("ls-tree", "-r", "--name-only", "test-results", cwd=remote).split()
    return {name: _git("show", f"test-results:{name}", cwd=remote) for name in names}


def _publish(runner_temp: Path, env: dict) -> None:
    result = _bash(_step_script(PUBLISH_STEP), cwd=ROOT, env={**env, "RUNNER_TEMP": str(runner_temp)})
    assert result.returncode == 0, result.stdout + result.stderr


def test_publish_puts_latest_files_and_keeps_others(tmp_path, fake_remote):
    remote, env = fake_remote
    runner_temp = tmp_path / "rt"
    (runner_temp / "backtest").mkdir(parents=True)
    (runner_temp / "backtest" / "backtest_latest.md").write_text("# 채점\n점수표\n", encoding="utf-8")
    (runner_temp / "backtest" / "scores.json").write_text('{"format": "nunchi-backtest-scores/1"}\n', encoding="utf-8")
    _publish(runner_temp, env)

    files = _remote_files(remote)
    assert files["latest.md"] == "시험 실행 결과\n"  # 다른 워크플로 기록은 그대로
    assert files["backtest_latest.md"] == "# 채점\n점수표\n"
    assert json.loads(files["backtest_latest.json"])["format"] == "nunchi-backtest-scores/1"
    runs = [name for name in files if name.startswith("runs/backtest-")]
    assert len(runs) == 1 and runs[0].endswith("-abc1234.md")
    assert files[runs[0]] == files["backtest_latest.md"]
    message = _git("log", "-1", "--format=%s", "test-results", cwd=remote)
    assert message.startswith("backtest result abc1234")


def test_publish_removes_stale_json_when_scoring_failed(tmp_path, fake_remote):
    """점수표가 없으면 옛 backtest_latest.json을 지워요. 남아 있으면 지난 점수를 이번 것으로 잘못 읽어요."""
    remote, env = fake_remote
    first = tmp_path / "rt1"
    (first / "backtest").mkdir(parents=True)
    (first / "backtest" / "backtest_latest.md").write_text("첫 번째\n", encoding="utf-8")
    (first / "backtest" / "scores.json").write_text("{}\n", encoding="utf-8")
    _publish(first, env)
    assert "backtest_latest.json" in _remote_files(remote)

    second = tmp_path / "rt2"
    (second / "backtest").mkdir(parents=True)
    (second / "backtest" / "backtest_latest.md").write_text("점수표가 없어요\n", encoding="utf-8")
    _publish(second, {**env, "SHA": "9999999aaaa"})
    files = _remote_files(remote)
    assert "backtest_latest.json" not in files
    assert files["backtest_latest.md"] == "점수표가 없어요\n"
    assert files["latest.md"] == "시험 실행 결과\n"


def test_publish_retries_once_when_another_result_landed_first(tmp_path, fake_remote):
    """다른 워크플로(예: 그림자 예측)가 사이에 먼저 올리면 첫 푸시는 거절돼요.
    그때 최신을 받아 다시 올려서, 두 결과가 모두 남아야 해요 (강제로 덮어쓰지 않음)."""
    remote, env = fake_remote
    other = tmp_path / "other"
    _git("clone", "-q", "-b", "test-results", str(remote), str(other), cwd=tmp_path)
    hooks = tmp_path / "hooks"
    hooks.mkdir()
    flag = tmp_path / "raced"
    # 첫 푸시 바로 전에 한 번만, 다른 쪽이 원격 가지를 앞으로 밀어요.
    (hooks / "pre-push").write_text(
        "#!/bin/bash\n"
        f'if [ ! -f "{flag}" ]; then\n'
        f'  touch "{flag}"\n'
        f'  cd "{other}" && echo z > zero_latest.md && git add zero_latest.md\n'
        "  git -c user.name=o -c user.email=o@o commit -qm other\n"
        "  env -u GIT_DIR -u GIT_WORK_TREE -u GIT_INDEX_FILE git push -q origin test-results\n"
        "fi\n",
        encoding="utf-8",
    )
    (hooks / "pre-push").chmod(0o755)
    gitconfig = Path(env["GIT_CONFIG_GLOBAL"])
    gitconfig.write_text(gitconfig.read_text(encoding="utf-8") + f"[core]\n    hooksPath = {hooks}\n", encoding="utf-8")

    runner_temp = tmp_path / "rt"
    (runner_temp / "backtest").mkdir(parents=True)
    (runner_temp / "backtest" / "backtest_latest.md").write_text("이번 채점\n", encoding="utf-8")
    (runner_temp / "backtest" / "scores.json").write_text("{}\n", encoding="utf-8")
    _publish(runner_temp, env)

    assert flag.exists(), "가짜 경쟁이 일어나지 않았어요"
    files = _remote_files(remote)
    assert files["zero_latest.md"] == "z\n"  # 먼저 올라간 다른 결과가 남아요
    assert files["backtest_latest.md"] == "이번 채점\n"
    assert files["latest.md"] == "시험 실행 결과\n"
    subjects = _git("log", "--format=%s", "test-results", cwd=remote).splitlines()
    assert subjects[0].startswith("backtest result abc1234")
    assert subjects[1] == "other"  # 다른 결과 위에 이어 붙음
