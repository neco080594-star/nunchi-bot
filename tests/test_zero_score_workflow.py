"""제0호 대 봇 채점 워크플로(zero_score.yaml) 시험 (F090).

AI 직원이 커밋 메시지에 [zero-score]를 넣어 main에 올리거나 사람이 손으로 누르면,
Actions가 test-results 가지의 그림자 봇 예측(zero/<번호>.json)을 받아 backtest/zero_score.py로
채점하고, test-results 가지에 올려요.
- zero_score.md: 사람이 읽는 채점표 (합계, 문제별, 채점 단계 결과)
- zero_score.json: 리뷰어가 지표로 옮길 때 쓰는 점수 (채점표가 없으면 옛 파일을 지워요)
- runs/zero-score-<시각>-<커밋>.md: 지난 기록

AI를 부르지 않아서 비용 0이에요. Metaculus 토큰도 AI 키도 받지 않아요.
GitHub의 if 조건은 job_runs()로 흉내 내고, 워크플로 안의 셸 명령은 꺼내서 직접 돌려 봐요.
test-results 가지를 받고 올리는 단계는 GitHub 주소를 이 컴퓨터의 빈 저장소로 바꿔 끼워 돌려요.
"""
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parent.parent
WORKFLOWS = ROOT / ".github" / "workflows"
WORKFLOW = WORKFLOWS / "zero_score.yaml"
SHADOW_DIR = ROOT / "tests" / "fixtures" / "zero_shadow"

MARK = "[zero-score]"

FETCH_STEP = "Fetch shadow records"
SCORE_STEP = "Score zero vs bot"
WRITE_STEP = "Write zero_score.md"
PUBLISH_STEP = "Publish to test-results branch"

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
    on = workflow.get("on", workflow.get(True))
    if isinstance(on, str):
        return {on: None}
    if isinstance(on, list):
        return {name: None for name in on}
    return dict(on or {})


def the_job() -> dict:
    jobs = load(WORKFLOW).get("jobs") or {}
    assert len(jobs) == 1, f"zero_score.yaml에는 일(job)이 하나만 있어야 해요. 지금: {sorted(jobs)}"
    return next(iter(jobs.values()))


def step_named(name: str) -> dict:
    found = [step for step in the_job().get("steps") or [] if step.get("name") == name]
    assert len(found) == 1, f"'{name}' 단계를 하나 찾아야 해요. 찾은 수: {len(found)}"
    return found[0]


def run_texts(job: dict) -> str:
    return "\n".join(str(step.get("run", "")) for step in job.get("steps") or [])


# ---- 깨어나는 때와 실행 조건 ------------------------------------------------------------


def test_workflow_wakes_only_on_push_to_main_or_by_hand():
    on = triggers(load(WORKFLOW))
    assert set(on) == {"push", "workflow_dispatch"}, f"예약 실행 없이 푸시와 손 실행만이어야 해요. 지금: {sorted(on)}"
    assert (on["push"] or {}).get("branches") == ["main"]


@pytest.mark.parametrize(
    "event_name, message, expected",
    [
        ("push", "F090 진행: 채점표 [zero-score]", True),
        ("push", "[ZERO-SCORE] 대문자", True),
        ("push", "첫 줄\n\n본문에 [zero-score] 언급", True),
        ("push", "그림자 예측 [zero]", False),  # 그림자 예측(약 1달러)과 헷갈리면 안 돼요
        ("push", "시험 실행 [test]", False),
        ("push", "채점 [backtest]", False),
        ("push", "평소 커밋", False),
        ("push", "괄호 없는 zero-score 낱말", False),
        ("push", "", False),
        ("push", None, False),
        ("workflow_dispatch", None, True),
    ],
)
def test_gate_examples(event_name, message, expected):
    assert job_runs(the_job()["if"], event_name, message) is expected


def test_mark_starts_no_other_marked_workflow():
    """[zero-score] 커밋이 그림자 예측([zero])이나 시험 실행([test])을 깨우면 AI 비용이 나가요."""
    checked = []
    for path in sorted(WORKFLOWS.glob("*.y*ml")):
        if path == WORKFLOW:
            continue
        for name, job in (load(path).get("jobs") or {}).items():
            condition = job.get("if") or ""
            if "head_commit.message" not in condition:
                continue
            assert not job_runs(condition, "push", f"F090 진행 {MARK}"), f"{path.name}의 '{name}'이 {MARK}로 깨어나요"
            checked.append(path.name)
    assert {"builder_test.yaml", "zero_shadow.yaml", "backtest.yaml"} <= set(checked)


def test_only_this_workflow_runs_zero_score():
    found = [
        path.name
        for path in sorted(WORKFLOWS.glob("*.y*ml"))
        for job in (load(path).get("jobs") or {}).values()
        if "backtest.zero_score" in run_texts(job)
    ]
    assert found == ["zero_score.yaml"]


# ---- 무엇을 돌리나: 채점만, 봇·실전·비밀값 없음 -----------------------------------------


def test_job_never_runs_the_bot_or_touches_live_switch():
    text = run_texts(the_job())
    assert "main.py" not in text
    assert "bot.shadow" not in text
    assert "live.txt" not in text
    assert "python -m backtest.zero_score" in str(step_named(SCORE_STEP).get("run", ""))


def test_only_github_token_is_used():
    secrets = set(SECRET_REF.findall(WORKFLOW.read_text(encoding="utf-8")))
    assert secrets == {"GITHUB_TOKEN"}, f"채점에는 GITHUB_TOKEN만 있어야 해요. 지금: {sorted(secrets)}"


def test_report_steps_run_even_when_scoring_fails():
    assert step_named(SCORE_STEP).get("continue-on-error") is True
    assert step_named(WRITE_STEP).get("if") == "always()"
    assert step_named(PUBLISH_STEP).get("if") == "always()"
    names = [step.get("name") for step in the_job().get("steps") or []]
    assert names.index(FETCH_STEP) < names.index(SCORE_STEP) < names.index(WRITE_STEP) < names.index(PUBLISH_STEP)


def test_publish_never_force_pushes():
    run = str(step_named(PUBLISH_STEP).get("run", ""))
    assert "test-results" in run
    push_parts = [part for part in re.split(r"\|\||&&|;|\{|\}", run) if "git push" in part]
    assert push_parts
    for part in push_parts:
        for token in part.split():
            assert not token.startswith("--force"), part
            assert not (token.startswith("-") and not token.startswith("--") and "f" in token), part
            assert not token.startswith("+"), part


# ---- 셸 명령을 꺼내 직접 돌려 보기 ---------------------------------------------------------


def _git(*args, cwd: Path, env: dict | None = None) -> str:
    return subprocess.run(["git", *args], cwd=cwd, env=env, check=True, capture_output=True, text=True).stdout


def _bash(script: str, *, cwd: Path, env: dict) -> subprocess.CompletedProcess:
    full_env = {k: v for k, v in os.environ.items() if k not in ("GITHUB_TOKEN", "GH_TOKEN")}
    full_env.update(env)
    return subprocess.run(
        ["bash", "-e", "-c", script], cwd=cwd, env=full_env, capture_output=True, text=True, timeout=300
    )


def _step_script(name: str) -> str:
    return str(step_named(name)["run"])


@pytest.fixture()
def fake_remote(tmp_path) -> tuple[Path, dict]:
    """test-results 가지에 다른 기록(latest.md)과 그림자 봇 예측(zero/)이 이미 있는 가짜 GitHub 저장소."""
    remote = tmp_path / "remote.git"
    _git("init", "-q", "--bare", str(remote), cwd=tmp_path)
    seed = tmp_path / "seed"
    seed.mkdir()
    _git("init", "-q", cwd=seed)
    _git("checkout", "-q", "--orphan", "test-results", cwd=seed)
    (seed / "latest.md").write_text("시험 실행 결과\n", encoding="utf-8")
    shutil.copytree(SHADOW_DIR, seed / "zero")
    _git("add", "latest.md", "zero", cwd=seed)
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


def _run_all(runner_temp: Path, env: dict, *, score_cmd: str | None = None) -> subprocess.CompletedProcess:
    env = {**env, "RUNNER_TEMP": str(runner_temp)}
    fetched = _bash(_step_script(FETCH_STEP), cwd=ROOT, env=env)
    assert fetched.returncode == 0, fetched.stdout + fetched.stderr
    score = _step_script(SCORE_STEP).replace(
        "python -m backtest.zero_score", score_cmd or f'"{sys.executable}" -m backtest.zero_score'
    )
    scored = _bash(score, cwd=ROOT, env=env)
    env["OUTCOME"] = "success" if scored.returncode == 0 else "failure"
    written = _bash(_step_script(WRITE_STEP), cwd=ROOT, env=env)
    assert written.returncode == 0, written.stdout + written.stderr
    published = _bash(_step_script(PUBLISH_STEP), cwd=ROOT, env=env)
    assert published.returncode == 0, published.stdout + published.stderr
    return scored


def test_real_run_publishes_score_table_and_keeps_other_records(tmp_path, fake_remote):
    remote, env = fake_remote
    scored = _run_all(tmp_path / "rt", env)
    assert scored.returncode == 0, scored.stdout + scored.stderr

    files = _remote_files(remote)
    assert files["latest.md"] == "시험 실행 결과\n"  # 다른 기록은 그대로
    assert files["zero/46801.json"] == (SHADOW_DIR / "46801.json").read_text(encoding="utf-8")
    text = files["zero_score.md"]
    assert text.startswith("# 제0호 대 봇 채점표")
    assert "- 커밋: abc1234def5678" in text
    assert "- 채점 단계 결과(Actions): success" in text
    assert "## 합계" in text and "## 문제별" in text
    assert len([line for line in text.splitlines() if line.startswith("| [")]) == 8
    data = json.loads(files["zero_score.json"])
    assert data["format"] == "nunchi-zero-score-v1"
    assert len(data["rows"]) == 8
    runs = [name for name in files if name.startswith("runs/zero-score-")]
    assert len(runs) == 1 and runs[0].endswith("-abc1234.md")
    assert files[runs[0]] == text
    message = _git("log", "-1", "--format=%s", "test-results", cwd=remote)
    assert message.startswith("zero score result abc1234")


def test_failed_scoring_is_visible_and_removes_stale_json(tmp_path, fake_remote):
    remote, env = fake_remote
    _run_all(tmp_path / "rt1", env)
    assert "zero_score.json" in _remote_files(remote)

    fail = f'"{sys.executable}" -c "import sys; print(\'채점 멈춤: 지문이 달라요\'); sys.exit(1)"'
    scored = _run_all(tmp_path / "rt2", {**env, "SHA": "9999999aaaa"}, score_cmd=fail)
    assert scored.returncode != 0  # 파이프 뒤 tee가 실패를 삼키지 않아요
    files = _remote_files(remote)
    assert "zero_score.json" not in files  # 지난 점수를 이번 것으로 잘못 읽지 않게
    text = files["zero_score.md"]
    assert "- 채점 단계 결과(Actions): failure" in text
    assert "채점표가 없어요" in text
    assert "채점 멈춤: 지문이 달라요" in text  # 기록 끝부분이 보여요
    assert files["latest.md"] == "시험 실행 결과\n"


def test_publish_retries_once_when_another_result_landed_first(tmp_path, fake_remote):
    """그림자 예측 같은 다른 워크플로가 사이에 먼저 올리면 첫 푸시는 거절돼요. 받아서 다시 올려 둘 다 남겨요."""
    remote, env = fake_remote
    other = tmp_path / "other"
    _git("clone", "-q", "-b", "test-results", str(remote), str(other), cwd=tmp_path)
    hooks = tmp_path / "hooks"
    hooks.mkdir()
    flag = tmp_path / "raced"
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

    _run_all(tmp_path / "rt", env)
    assert flag.exists(), "가짜 경쟁이 일어나지 않았어요"
    files = _remote_files(remote)
    assert files["zero_latest.md"] == "z\n"
    assert files["zero_score.md"].startswith("# 제0호 대 봇 채점표")
