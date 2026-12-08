"""대회 워크플로 '이어달리기' (F085).

왜: GitHub 예약 실행(schedule)은 20분마다로 적어 둬도 실제로는 5~14시간씩 빠져요
(12-05~12-08 나흘에 9번). 그런데 정규 대회·MiniBench 문제는 열린 뒤 3시간만
예측을 받아서, 이대로 실전을 켜면 문제를 많이 놓쳐요.

무엇: 대회 워크플로(run_bot_on_tournament.yaml)의 마지막 일(relay)이 이 스크립트를 돌려요.
1. 이번 실행이 시작한 뒤 RELAY_EVERY_MINUTES(기본 30분)가 될 때까지 기다리고,
2. 같은 워크플로의 다른 실행이 이미 기다리고 있지 않으면,
3. 같은 워크플로를 손 실행(workflow_dispatch)으로 다시 불러요.
새 실행은 다시 문지기(gate)로 실전 스위치를 읽고, on일 때만 예측해요.
스위치가 off면 문지기만 돌아서 AI 비용은 0이에요. 예약 실행은 사슬이 끊겼을 때 다시 잇는 예비예요.

멈추는 법 (감독):
- GitHub → Actions → 'Forecast on new AI tournament questions' → '…' → Disable workflow
- 또는 저장소 Settings → Secrets and variables → Actions → Variables 에 NUNCHI_RELAY = off
- 지금 도는 실행을 Cancel 하면 그 실행은 다음 주자를 부르지 않아요.

Actions에서 저장소 부품 없이 파이썬 표준 라이브러리만으로 돌아요.
    python3 bot/relay.py

환경 변수
- GITHUB_REPOSITORY, GITHUB_RUN_ID, GITHUB_REF: GitHub가 넣어 줘요
- GH_TOKEN(또는 GITHUB_TOKEN): GitHub가 실행마다 주는 임시 열쇠. 화면에 찍지 않아요
- RELAY_WORKFLOW: 다시 부를 워크플로 파일 이름
- RELAY_EVERY_MINUTES: 실행 시작부터 다음 실행까지 간격(분). 10~50만 받아요
"""
from __future__ import annotations

import json
import math
import os
import sys
import time
import urllib.error
import urllib.request
from datetime import datetime, timedelta, timezone
from typing import Callable, Mapping, Optional

KST = timezone(timedelta(hours=9), "KST")
MAIN_REF = "refs/heads/main"
DEFAULT_EVERY_MINUTES = 30
MIN_EVERY_MINUTES = 10  # 이보다 잦으면 실행 기록만 늘어요
MAX_EVERY_MINUTES = 50  # 확인 간격이 1시간(F085 시험 기준)을 넘지 않게 여유를 둬요
MIN_SLEEP_SECONDS = 60
DISPATCH_TRIES = 3
RETRY_PAUSE_SECONDS = 15
# 끝나지 않은 실행 상태. 이런 실행이 있으면 그 실행이 이어 달려요.
ACTIVE_STATUSES = {"queued", "pending", "waiting", "requested", "in_progress"}

Api = Callable[[str, str, Optional[dict]], "tuple[int, object]"]


def kst(moment: datetime) -> str:
    return moment.astimezone(KST).strftime("%m-%d %H:%M KST")


def parse_time(text) -> Optional[datetime]:
    """GitHub 시각 글('2026-12-08T10:51:02Z')을 읽어요. 못 읽으면 None."""
    if not text or not isinstance(text, str):
        return None
    try:
        moment = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        return None
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=timezone.utc)
    return moment


def every_minutes(raw) -> tuple[int, Optional[str]]:
    """간격 설정을 읽어요. 비었으면 기본값, 이상하면 기본값과 경고 한 줄."""
    if raw is None or str(raw).strip() == "":
        return DEFAULT_EVERY_MINUTES, None
    try:
        value = int(str(raw).strip())
    except ValueError:
        value = None
    if value is None or not MIN_EVERY_MINUTES <= value <= MAX_EVERY_MINUTES:
        return DEFAULT_EVERY_MINUTES, (
            f"간격 설정 {raw!r}은 {MIN_EVERY_MINUTES}~{MAX_EVERY_MINUTES}분 밖이라 "
            f"기본 {DEFAULT_EVERY_MINUTES}분을 써요"
        )
    return value, None


def plan_sleep(started_at: datetime, now: datetime, every: int) -> int:
    """실행 시작부터 every분이 될 때까지 남은 초. 최소 1분, 최대 every분."""
    target = started_at + timedelta(minutes=every)
    seconds = math.ceil((target - now).total_seconds())
    return max(MIN_SLEEP_SECONDS, min(seconds, every * 60))


def other_active_runs(runs, self_id) -> list:
    """이 실행이 아닌, 아직 끝나지 않은 실행들."""
    me = str(self_id)
    return [r for r in runs or [] if str(r.get("id")) != me and r.get("status") in ACTIVE_STATUSES]


def github_api(token: str, base: str = "https://api.github.com") -> Api:
    """GitHub REST 호출. (HTTP 상태, JSON 몸통)을 돌려줘요. 연결 오류는 상태 0."""

    def call(method: str, path: str, body: Optional[dict]):
        data = json.dumps(body).encode() if body is not None else None
        req = urllib.request.Request(base + path, data=data, method=method)
        req.add_header("Accept", "application/vnd.github+json")
        req.add_header("Authorization", f"Bearer {token}")
        req.add_header("X-GitHub-Api-Version", "2022-11-28")
        req.add_header("User-Agent", "nunchi-bot-relay")
        if data is not None:
            req.add_header("Content-Type", "application/json")
        try:
            with urllib.request.urlopen(req, timeout=30) as resp:
                raw = resp.read()
                return resp.status, (json.loads(raw) if raw else None)
        except urllib.error.HTTPError as err:
            raw = err.read() or b""
            try:
                parsed = json.loads(raw) if raw else None
            except ValueError:
                parsed = {"message": raw[:200].decode("utf-8", "replace")}
            return err.code, parsed
        except (urllib.error.URLError, TimeoutError, OSError) as err:
            return 0, {"message": str(err)}

    return call


def _message(body) -> str:
    if isinstance(body, dict) and body.get("message"):
        return str(body["message"])[:200]
    return ""


def relay(
    env: Mapping[str, str],
    api: Api,
    sleep: Callable[[float], object] = time.sleep,
    now: Callable[[], datetime] = lambda: datetime.now(timezone.utc),
    log: Callable[[str], object] = lambda line: print(line, flush=True),
) -> int:
    """기다렸다가 다음 실행을 불러요. 0 = 정상(불렀거나 부를 필요 없음), 1 = 실패."""
    repo = env.get("GITHUB_REPOSITORY", "")
    workflow = env.get("RELAY_WORKFLOW", "")
    token = env.get("GH_TOKEN") or env.get("GITHUB_TOKEN")
    if not repo or not workflow or not token:
        log("설정이 빠졌어요 (GITHUB_REPOSITORY, RELAY_WORKFLOW, GH_TOKEN 중). 다음 실행을 부르지 않아요.")
        return 1
    ref = env.get("GITHUB_REF", "")
    if ref != MAIN_REF:
        log(f"main 가지가 아닌 실행({ref or '알 수 없음'})이라 다음 주자를 부르지 않아요.")
        return 0

    every, warning = every_minutes(env.get("RELAY_EVERY_MINUTES"))
    if warning:
        log(warning)

    run_id = env.get("GITHUB_RUN_ID", "")
    started = None
    if run_id:
        status, body = api("GET", f"/repos/{repo}/actions/runs/{run_id}", None)
        if status == 200 and isinstance(body, dict):
            started = parse_time(body.get("run_started_at"))
    if started is None:
        started = now()
        log("이번 실행의 시작 시각을 못 읽어서 지금부터 기다려요.")

    seconds = plan_sleep(started, now(), every)
    next_at = now() + timedelta(seconds=seconds)
    log(f"이번 실행 시작 {kst(started)}. {every}분 간격을 맞추려고 {seconds}초 기다린 뒤 {kst(next_at)}쯤 다음 주자를 불러요.")
    sleep(seconds)

    status, body = api("GET", f"/repos/{repo}/actions/workflows/{workflow}/runs?per_page=20", None)
    if status == 200 and isinstance(body, dict):
        others = other_active_runs(body.get("workflow_runs"), run_id)
        if others:
            names = ", ".join(f"#{r.get('id')}({r.get('status')}, {r.get('event', '?')})" for r in others)
            log(f"다른 실행 {names}이 이미 기다리거나 돌고 있어서 부르지 않아요. 그 실행이 이어 달려요.")
            return 0
    else:
        log(f"다른 실행 확인에 실패했어요(HTTP {status}). 겹치면 GitHub가 하나만 남기니 그래도 불러요.")

    for attempt in range(1, DISPATCH_TRIES + 1):
        status, body = api("POST", f"/repos/{repo}/actions/workflows/{workflow}/dispatches", {"ref": "main"})
        if status in (200, 204):
            log(f"다음 주자를 불렀어요 ({kst(now())}, {workflow}, main).")
            return 0
        log(f"다음 주자 부르기 실패 {attempt}/{DISPATCH_TRIES}: HTTP {status} {_message(body)}".rstrip())
        if attempt < DISPATCH_TRIES:
            sleep(RETRY_PAUSE_SECONDS)
    log("다음 주자를 부르지 못했어요. 예약 실행이 다시 이을 때까지 확인이 빠질 수 있어요.")
    return 1


def main() -> int:
    env = dict(os.environ)
    token = env.get("GH_TOKEN") or env.get("GITHUB_TOKEN") or ""
    base = env.get("GITHUB_API_URL") or "https://api.github.com"
    return relay(env, github_api(token, base=base))


if __name__ == "__main__":
    sys.exit(main())
