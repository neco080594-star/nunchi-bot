"""대회 워크플로 '이어달리기' 시험 (F085).

GitHub 예약 실행은 20분마다로 적어 둬도 실제로는 5~14시간씩 빠져요.
정규 대회·MiniBench 문제는 열린 뒤 3시간만 받아서, 이대로면 많이 놓쳐요.
그래서 대회 워크플로 끝에 relay 일이 30분 간격이 되도록 기다렸다가
같은 워크플로를 손 실행으로 다시 불러요(bot/relay.py).

이 시험이 지키는 것
1. 워크플로 모양: relay는 봇을 돌리지 않고, AI 키·대회 토큰을 받지 않고,
   손 실행 권한(actions: write)만 더 받고, 취소하면 멈추고, main에서만 이어 달려요.
   예측(forecast_job)은 그대로 실전 스위치(gate)에 묶여 있어요.
2. bot/relay.py: 기다리는 시간 계산, 다른 실행이 이미 기다리면 안 부르기,
   실패하면 세 번까지 다시 해 보고 그래도 안 되면 실패로 끝내기.
   진짜 GitHub 대신 가짜 응답으로 돌려요(인터넷 없음).
"""
from __future__ import annotations

import ast
import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
import yaml

from bot import relay

ROOT = Path(__file__).resolve().parent.parent
WORKFLOW = ROOT / ".github" / "workflows" / "run_bot_on_tournament.yaml"
UTC = timezone.utc


def load_workflow() -> dict:
    return yaml.safe_load(WORKFLOW.read_text(encoding="utf-8"))


def triggers(workflow: dict) -> dict:
    on = workflow.get("on", workflow.get(True))
    if isinstance(on, list):
        return {name: None for name in on}
    return dict(on or {})


def relay_job() -> dict:
    jobs = load_workflow()["jobs"]
    assert "relay" in jobs, "대회 워크플로에 relay 일이 없어요"
    return jobs["relay"]


def relay_step() -> dict:
    steps = [s for s in relay_job().get("steps") or [] if "bot/relay.py" in str(s.get("run", ""))]
    assert len(steps) == 1, "relay 일에서 bot/relay.py를 돌리는 단계가 하나여야 해요"
    return steps[0]


# ---------------------------------------------------------------------------
# 1. 워크플로 모양


def test_workflow_still_wakes_by_schedule_and_by_hand():
    on = triggers(load_workflow())
    assert "workflow_dispatch" in on, "손 실행이 없으면 이어달리기가 다음 실행을 못 불러요"
    assert "schedule" in on, "사슬이 끊겼을 때 다시 잇는 예비 예약 실행이 있어야 해요"
    assert set(on) <= {"workflow_dispatch", "schedule"}, f"푸시 같은 다른 사건으로 깨면 안 돼요: {sorted(on)}"


def test_one_run_at_a_time():
    concurrency = load_workflow().get("concurrency") or {}
    assert concurrency.get("group"), "같은 워크플로가 겹쳐 돌지 않게 concurrency 묶음이 있어야 해요"
    assert concurrency.get("cancel-in-progress") is False, "돌고 있는 실행(예측 중일 수 있음)을 끊으면 안 돼요"


def test_relay_waits_for_gate_and_forecast():
    needs = relay_job().get("needs")
    needs = [needs] if isinstance(needs, str) else list(needs or [])
    assert set(needs) == {"gate", "forecast_job"}, f"relay는 문지기와 예측이 끝난 뒤에 돌아야 해요: {needs}"


def test_relay_condition_stops_on_cancel_off_main_and_variable():
    condition = str(relay_job().get("if", ""))
    assert "!cancelled()" in condition, "실행을 취소하면 다음 주자를 부르지 않아야 해요 (always() 금지)"
    assert "always()" not in condition
    assert "github.ref == 'refs/heads/main'" in condition, "main 가지에서만 이어 달려요"
    assert "vars.NUNCHI_RELAY != 'off'" in condition, "감독이 저장소 변수로 끌 수 있어야 해요"


def test_relay_never_runs_the_bot():
    for step in relay_job().get("steps") or []:
        run = str(step.get("run", ""))
        assert "main.py" not in run and "main_with_no_framework" not in run, "relay가 봇을 돌리면 안 돼요"
        assert "uv run" not in run, "relay는 저장소 부품 없이 표준 파이썬만 써요"


def test_relay_gets_no_ai_keys_or_metaculus_token():
    text = yaml.safe_dump(relay_job())
    for name in (
        "METACULUS_TOKEN", "ANTHROPIC_API_KEY", "OPENROUTER_API_KEY", "OPENAI_API_KEY",
        "PERPLEXITY_API_KEY", "EXA_API_KEY", "ASKNEWS", "KEENABLE", "secrets.",
    ):
        assert name not in text, f"relay 일에 {name}이 들어가면 안 돼요 (AI 비용 0, 대회 제출 불가여야 해요)"


def test_relay_permissions_are_minimal():
    perms = relay_job().get("permissions")
    assert perms == {"actions": "write", "contents": "read"}, f"relay 권한은 손 실행 부르기와 읽기만: {perms}"
    assert "permissions" not in load_workflow(), "워크플로 전체 권한을 바꾸지 말고 relay 일에만 줘요"


def test_relay_has_a_time_limit_longer_than_its_wait():
    job = relay_job()
    limit = job.get("timeout-minutes")
    assert isinstance(limit, int) and limit <= 60, "relay가 몇 시간씩 붙잡지 않게 시간 제한이 있어야 해요"
    every = int(relay_step()["env"]["RELAY_EVERY_MINUTES"])
    assert relay.MIN_EVERY_MINUTES <= every <= relay.MAX_EVERY_MINUTES
    assert limit >= every + 5, "기다리는 시간보다 시간 제한이 짧으면 부르기 전에 끊겨요"


def test_relay_calls_this_same_workflow():
    env = relay_step().get("env") or {}
    assert env.get("RELAY_WORKFLOW") == WORKFLOW.name, "다른 워크플로를 부르면 안 돼요"
    assert env.get("GH_TOKEN") == "${{ github.token }}", "GitHub가 실행마다 주는 임시 열쇠만 써요"


def test_relay_checks_out_before_running_script():
    steps = relay_job().get("steps") or []
    uses = [str(s.get("uses", "")) for s in steps]
    assert uses and uses[0].startswith("actions/checkout@"), "bot/relay.py를 읽으려면 먼저 저장소를 받아야 해요"


def test_forecast_job_is_unchanged_and_still_gated():
    jobs = load_workflow()["jobs"]
    forecast = jobs["forecast_job"]
    assert forecast.get("needs") == "gate"
    assert forecast.get("if") == "needs.gate.outputs.live == 'on'"
    assert "relay" not in str(forecast.get("needs"))


def test_relay_script_uses_standard_library_only():
    tree = ast.parse((ROOT / "bot" / "relay.py").read_text(encoding="utf-8"))
    allowed = {"__future__", "json", "math", "os", "sys", "time", "urllib", "datetime", "typing"}
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            names = [alias.name.split(".")[0] for alias in node.names]
        elif isinstance(node, ast.ImportFrom):
            names = [(node.module or "").split(".")[0]]
        else:
            continue
        for name in names:
            assert name in allowed, f"relay.py가 바깥 모듈 {name}을 불러요 (Actions에서 부품 없이 돌아야 해요)"


def test_relay_script_compiles_for_python_311():
    source = (ROOT / "bot" / "relay.py").read_text(encoding="utf-8")
    ast.parse(source, feature_version=(3, 11))


# ---------------------------------------------------------------------------
# 2. 기다리는 시간 계산


def t(text: str) -> datetime:
    return datetime.fromisoformat(text).replace(tzinfo=UTC)


@pytest.mark.parametrize(
    "started, now, every, expected",
    [
        ("2026-12-09T00:00:00", "2026-12-09T00:00:20", 30, 30 * 60 - 20),  # 문지기만 돌고 바로 옴
        ("2026-12-09T00:00:00", "2026-12-09T00:12:00", 30, 18 * 60),  # 예측에 12분 걸림
        ("2026-12-09T00:00:00", "2026-12-09T00:29:30", 30, 60),  # 남은 30초 → 최소 1분
        ("2026-12-09T00:00:00", "2026-12-09T01:40:00", 30, 60),  # 예측이 오래 걸림 → 최소 1분
        ("2026-12-09T00:00:00", "2026-12-08T23:59:00", 30, 30 * 60),  # 시계가 어긋나도 30분을 넘지 않음
        ("2026-12-09T00:00:00", "2026-12-09T00:00:00.5", 20, 20 * 60),  # 소수점은 올림
    ],
)
def test_plan_sleep(started, now, every, expected):
    assert relay.plan_sleep(t(started), t(now), every) == expected


@pytest.mark.parametrize(
    "raw, expected, warns",
    [
        (None, 30, False),
        ("", 30, False),
        ("30", 30, False),
        (" 20 ", 20, False),
        ("50", 50, False),
        ("5", 30, True),  # 너무 잦음
        ("55", 30, True),  # 확인 간격이 1시간에 가까워짐
        ("thirty", 30, True),
        ("-10", 30, True),
    ],
)
def test_every_minutes(raw, expected, warns):
    value, warning = relay.every_minutes(raw)
    assert value == expected
    assert bool(warning) is warns


def test_parse_time_reads_github_format():
    assert relay.parse_time("2026-12-08T10:51:02Z") == t("2026-12-08T10:51:02")
    assert relay.parse_time("") is None
    assert relay.parse_time(None) is None
    assert relay.parse_time("어제") is None


def test_other_active_runs_skips_self_and_finished():
    runs = [
        {"id": 1, "status": "in_progress"},  # 나
        {"id": 2, "status": "completed"},
        {"id": 3, "status": "queued"},
        {"id": 4, "status": "pending"},
        {"id": 5, "status": "waiting"},
    ]
    assert [r["id"] for r in relay.other_active_runs(runs, "1")] == [3, 4, 5]
    assert relay.other_active_runs([{"id": 1, "status": "in_progress"}], 1) == []


# ---------------------------------------------------------------------------
# 3. relay() 전체 흐름 (가짜 GitHub)


class FakeGitHub:
    def __init__(self, started="2026-12-09T00:00:00Z", others=(), dispatch=(204,), run_status=200, list_status=200):
        self.started = started
        self.others = list(others)
        self.dispatch = list(dispatch)
        self.run_status = run_status
        self.list_status = list_status
        self.calls: list[tuple[str, str, object]] = []

    def __call__(self, method, path, body):
        self.calls.append((method, path, body))
        if method == "GET" and path == "/repos/o/r/actions/runs/1":
            if self.run_status != 200:
                return self.run_status, {"message": "nope"}
            return 200, {"id": 1, "run_started_at": self.started}
        if method == "GET" and path.startswith("/repos/o/r/actions/workflows/run_bot_on_tournament.yaml/runs"):
            if self.list_status != 200:
                return self.list_status, {"message": "nope"}
            runs = [{"id": 1, "status": "in_progress"}] + self.others
            return 200, {"workflow_runs": runs}
        if method == "POST" and path == "/repos/o/r/actions/workflows/run_bot_on_tournament.yaml/dispatches":
            status = self.dispatch.pop(0) if self.dispatch else 500
            return status, ({"message": "server error"} if status >= 300 else None)
        raise AssertionError(f"뜻밖의 호출: {method} {path}")

    def dispatches(self):
        return [c for c in self.calls if c[0] == "POST"]


ENV = {
    "GITHUB_REPOSITORY": "o/r",
    "GITHUB_RUN_ID": "1",
    "GITHUB_REF": "refs/heads/main",
    "RELAY_WORKFLOW": "run_bot_on_tournament.yaml",
    "RELAY_EVERY_MINUTES": "30",
    "GH_TOKEN": "ghs_fake_token_value",
}


def run_relay(api, env=None, now="2026-12-09T00:00:40"):
    slept: list[int] = []
    logs: list[str] = []
    code = relay.relay(
        env or ENV, api, sleep=slept.append, now=lambda: t(now), log=logs.append,
    )
    return code, slept, logs


def test_relay_waits_then_dispatches_main_once():
    api = FakeGitHub()
    code, slept, logs = run_relay(api)
    assert code == 0
    assert slept == [30 * 60 - 40]
    assert api.dispatches() == [
        ("POST", "/repos/o/r/actions/workflows/run_bot_on_tournament.yaml/dispatches", {"ref": "main"})
    ]
    assert any("다음 주자" in line for line in logs)


def test_relay_does_not_dispatch_when_another_run_is_waiting():
    api = FakeGitHub(others=[{"id": 7, "status": "queued", "event": "schedule"}])
    code, slept, logs = run_relay(api)
    assert code == 0
    assert api.dispatches() == []
    assert any("7" in line for line in logs)


def test_relay_ignores_finished_runs_when_deciding():
    api = FakeGitHub(others=[{"id": 7, "status": "completed"}])
    code, _, _ = run_relay(api)
    assert code == 0 and len(api.dispatches()) == 1


def test_relay_dispatches_even_if_listing_fails():
    api = FakeGitHub(list_status=500)
    code, _, _ = run_relay(api)
    assert code == 0 and len(api.dispatches()) == 1


def test_relay_waits_full_interval_when_start_time_unknown():
    api = FakeGitHub(run_status=404)
    code, slept, _ = run_relay(api)
    assert code == 0 and slept == [30 * 60]


def test_relay_retries_then_succeeds():
    api = FakeGitHub(dispatch=[500, 502, 204])
    code, slept, _ = run_relay(api)
    assert code == 0
    assert len(api.dispatches()) == 3
    assert slept[1:] == [relay.RETRY_PAUSE_SECONDS, relay.RETRY_PAUSE_SECONDS]


def test_relay_fails_loudly_after_three_tries():
    api = FakeGitHub(dispatch=[403, 403, 403, 204])
    code, _, logs = run_relay(api)
    assert code == 1, "부르기에 실패하면 실행이 실패로 보여야 다음 세션이 알아채요"
    assert len(api.dispatches()) == relay.DISPATCH_TRIES == 3
    assert any("403" in line for line in logs)


def test_relay_accepts_200_with_run_details():
    api = FakeGitHub(dispatch=[200])
    code, _, _ = run_relay(api)
    assert code == 0 and len(api.dispatches()) == 1


@pytest.mark.parametrize("ref", ["refs/heads/feature", "refs/tags/v1", "", None])
def test_relay_only_on_main(ref):
    env = dict(ENV)
    if ref is None:
        env.pop("GITHUB_REF")
    else:
        env["GITHUB_REF"] = ref
    api = FakeGitHub()
    code, slept, _ = run_relay(api, env=env)
    assert code == 0
    assert api.calls == [] and slept == [], "main이 아니면 기다리지도 부르지도 않아요"


@pytest.mark.parametrize("missing", ["GITHUB_REPOSITORY", "RELAY_WORKFLOW", "GH_TOKEN"])
def test_relay_fails_without_required_settings(missing):
    env = dict(ENV)
    env.pop(missing)
    api = FakeGitHub()
    code, slept, _ = run_relay(api, env=env)
    assert code == 1 and api.calls == [] and slept == []


def test_relay_accepts_github_token_name_too():
    env = dict(ENV)
    env.pop("GH_TOKEN")
    env["GITHUB_TOKEN"] = "ghs_other"
    code, _, _ = run_relay(FakeGitHub(), env=env)
    assert code == 0


def test_relay_bad_interval_falls_back_to_default():
    env = dict(ENV, RELAY_EVERY_MINUTES="3")
    code, slept, logs = run_relay(FakeGitHub(), env=env)
    assert code == 0 and slept == [30 * 60 - 40]
    assert any("30" in line for line in logs)


def test_relay_never_prints_the_token():
    for api in (FakeGitHub(), FakeGitHub(dispatch=[401, 401, 401]), FakeGitHub(run_status=500, list_status=500)):
        _, _, logs = run_relay(api)
        assert all("ghs_fake_token_value" not in line for line in logs)


def test_github_api_sends_token_header_and_reads_errors(monkeypatch):
    """urllib 쪽 감싸개: 열쇠 머리말, JSON 몸통, HTTP 오류와 연결 오류를 숫자로 돌려줘요."""
    import io
    import urllib.error

    seen = {}

    class Resp:
        status = 204

        def read(self):
            return b""

        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

    def fake_urlopen(req, timeout):
        seen["auth"] = req.get_header("Authorization")
        seen["data"] = req.data
        seen["method"] = req.get_method()
        seen["url"] = req.full_url
        return Resp()

    monkeypatch.setattr(relay.urllib.request, "urlopen", fake_urlopen)
    call = relay.github_api("tok123", base="https://api.example")
    assert call("POST", "/x", {"ref": "main"}) == (204, None)
    assert seen == {
        "auth": "Bearer tok123",
        "data": json.dumps({"ref": "main"}).encode(),
        "method": "POST",
        "url": "https://api.example/x",
    }

    def http_error(req, timeout):
        raise urllib.error.HTTPError(req.full_url, 403, "Forbidden", {}, io.BytesIO(b'{"message":"no"}'))

    monkeypatch.setattr(relay.urllib.request, "urlopen", http_error)
    assert call("GET", "/y", None) == (403, {"message": "no"})

    def down(req, timeout):
        raise urllib.error.URLError("network down")

    monkeypatch.setattr(relay.urllib.request, "urlopen", down)
    status, body = call("GET", "/z", None)
    assert status == 0 and "network down" in body["message"]


def test_main_reads_environment(monkeypatch):
    calls = []

    def fake_relay(env, api, **kwargs):
        calls.append(env.get("RELAY_WORKFLOW"))
        return 0

    monkeypatch.setattr(relay, "relay", fake_relay)
    monkeypatch.setenv("RELAY_WORKFLOW", "run_bot_on_tournament.yaml")
    monkeypatch.setenv("GH_TOKEN", "x")
    assert relay.main() == 0
    assert calls == ["run_bot_on_tournament.yaml"]


def test_default_log_shows_up_before_the_long_wait(capsys, monkeypatch):
    """Actions 기록에서 '몇 초 기다린다'가 기다리기 전에 보여야 해요 (출력을 모아 두지 않기).

    첫 실제 실행(12-09)에서 이 줄이 30분 기다린 뒤에야 찍혔어요.
    """
    printed = []

    def fake_print(*args, **kwargs):
        printed.append(kwargs.get("flush"))

    monkeypatch.setattr("builtins.print", fake_print)
    relay.relay(ENV, FakeGitHub(), sleep=lambda s: None, now=lambda: t("2026-12-09T00:00:40"))
    assert printed and all(printed), "print마다 flush=True여야 해요"


def test_kst_label():
    assert relay.kst(t("2026-12-08T15:00:00")) == "12-09 00:00 KST"
