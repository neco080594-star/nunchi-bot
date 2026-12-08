"""대회 워크플로가 '새 문제 확인'을 얼마나 자주 했는지 재요 (F085 판정 도구).

F085 시험 기준: Actions 기록에서 연속 24시간 동안 '새 문제 확인'(문지기 포함) 간격이 모두 1시간 이하,
그동안 실전 스위치 off라 대회 예측·AI 비용 0.
덤으로 '3시간 창 맞춤'도 세요: 대회 문제가 열린 뒤 마감 15분 전까지 확인이 한 번이라도 있었나.
실전 스위치가 off일 때는 "켜 두었다면 잡았을 문제"라는 뜻이에요.

쓰는 법 (작업 공간, 비용 0):
    uv run python -m bot.relay_check --fetch                 # 최근 48시간
    uv run python -m bot.relay_check --fetch --since 2026-12-05T00:00:00Z
    uv run python -m bot.relay_check --runs runs.json --jobs jobs.json --questions q.json

- '확인' = 문지기(gate) 일이 성공한 실행. 시각은 gate가 끝난 때(스위치를 읽은 때)예요.
- GitHub 기록은 gh 명령으로, 대회 문제는 Metaculus 공개 API(로그인 없음)로 받아요.
"""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
import urllib.request
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Optional

KST = timezone(timedelta(hours=9), "KST")
REPO = "neco080594-star/nunchi-bot"
WORKFLOW = "run_bot_on_tournament.yaml"
# 봇 tournament 모드가 도는 두 대회 (forecasting_tools MetaculusClient의
# CURRENT_AI_COMPETITION_ID, CURRENT_MINIBENCH_ID). 시즌이 바뀌면 시험이 알려 줘요.
TOURNAMENTS = ("33121", "minibench")
POSTS_URL = "https://www.metaculus.com/api/posts/?tournaments={t}&limit=100&offset={o}&order_by=-open_time"

MAX_GAP = timedelta(minutes=60)
NEED = timedelta(hours=24)
MARGIN = timedelta(minutes=15)  # 봇이 한 번 도는 데 몇 분 걸려서, 마감 15분 전까지 확인해야 잡은 걸로 봐요

UNKNOWN = "모름"
CAUGHT = "잡음"
MISSED = "놓침"
WAITING = "열림(아직 확인 전)"


def parse_time(text) -> Optional[datetime]:
    if not text or not isinstance(text, str):
        return None
    try:
        moment = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        return None
    return moment if moment.tzinfo else moment.replace(tzinfo=timezone.utc)


def kst(moment: Optional[datetime]) -> str:
    return moment.astimezone(KST).strftime("%m-%d %H:%M") if moment else "-"


def duration(span: timedelta) -> str:
    minutes = int(span.total_seconds() // 60)
    hours, minutes = divmod(minutes, 60)
    return f"{hours}시간 {minutes}분" if hours else f"{minutes}분"


# ---------------------------------------------------------------------------
# 확인 목록


@dataclass(frozen=True)
class Check:
    run_id: int
    at: datetime
    event: str
    forecast: str  # forecast_job 결론: skipped / success / failure … / 모름
    relay: str  # relay 일 결론 / 없음 / 모름


def _job(jobs, name):
    for job in jobs or []:
        if job.get("name") == name:
            return job
    return None


def checks_from(runs, jobs_by_run) -> list[Check]:
    """실행 기록에서 문지기가 스위치를 읽은 실행만 골라 시각 순으로."""
    jobs_by_run = {str(k): v for k, v in (jobs_by_run or {}).items()}
    checks = []
    for run in runs or []:
        run_id = run.get("id")
        jobs = jobs_by_run.get(str(run_id))
        if jobs is None:
            started = parse_time(run.get("run_started_at"))
            if not started or run.get("conclusion") in ("cancelled", "skipped"):
                continue
            checks.append(Check(run_id, started, run.get("event", "?"), UNKNOWN, UNKNOWN))
            continue
        gate = _job(jobs, "gate")
        if not gate or gate.get("conclusion") != "success":
            continue
        at = parse_time(gate.get("completed_at")) or parse_time(gate.get("started_at"))
        if not at:
            continue
        forecast = _job(jobs, "forecast_job")
        relay = _job(jobs, "relay")
        checks.append(Check(
            run_id, at, run.get("event", "?"),
            (forecast.get("conclusion") or "도는 중") if forecast else UNKNOWN,
            (relay.get("conclusion") or "도는 중") if relay else "없음",
        ))
    return sorted(checks, key=lambda c: c.at)


# ---------------------------------------------------------------------------
# 판정


@dataclass
class Verdict:
    met: bool
    max_gap: Optional[timedelta]
    over: list = field(default_factory=list)  # (앞 확인, 뒤 확인, 간격)
    stretch_start: Optional[datetime] = None
    stretch_end: Optional[datetime] = None
    stretch_length: timedelta = timedelta(0)
    forecasts_ran: list = field(default_factory=list)
    unknown: list = field(default_factory=list)
    since_last: Optional[timedelta] = None


def judge(checks: list[Check], now: datetime, max_gap: timedelta = MAX_GAP, need: timedelta = NEED) -> Verdict:
    if not checks:
        return Verdict(met=False, max_gap=None)
    gaps = [(a, b, b.at - a.at) for a, b in zip(checks, checks[1:])]
    over = [g for g in gaps if g[2] > max_gap]
    best = (0, 0)
    start = 0
    for i in range(1, len(checks)):
        if checks[i].at - checks[i - 1].at > max_gap:
            start = i
        if checks[i].at - checks[start].at > checks[best[1]].at - checks[best[0]].at:
            best = (start, i)
    stretch = checks[best[0]: best[1] + 1]
    length = stretch[-1].at - stretch[0].at
    ran = [c.run_id for c in stretch if c.forecast not in ("skipped", UNKNOWN)]
    unknown = [c.run_id for c in stretch if c.forecast == UNKNOWN]
    return Verdict(
        met=length >= need and not ran and not unknown,
        max_gap=max((g[2] for g in gaps), default=timedelta(0)),
        over=over,
        stretch_start=stretch[0].at,
        stretch_end=stretch[-1].at,
        stretch_length=length,
        forecasts_ran=ran,
        unknown=unknown,
        since_last=now - checks[-1].at,
    )


# ---------------------------------------------------------------------------
# 3시간 창 맞춤


@dataclass(frozen=True)
class Row:
    qid: int
    title: str
    tournament: str
    open: datetime
    close: datetime
    first_check: Optional[datetime]
    state: str


def questions_from_posts(posts, tournament: str) -> list[dict]:
    out = []
    for post in posts or []:
        opened = parse_time(post.get("open_time"))
        closes = parse_time(post.get("scheduled_close_time"))
        if not opened or not closes or closes <= opened:
            continue
        out.append({"id": post.get("id"), "title": post.get("title") or "", "open": opened,
                    "close": closes, "tournament": tournament})
    return out


def coverage(questions, checks: list[Check], now: datetime, since: Optional[datetime] = None,
             margin: timedelta = MARGIN) -> list[Row]:
    """문제마다 열린 뒤 (마감-15분) 전까지 첫 확인. 우리가 재기 시작하기 전에 끝난 문제는 빼요."""
    if since is None:
        if not checks:
            return []
        since = checks[0].at
    rows = []
    for q in sorted(questions, key=lambda x: x["open"]):
        last_ok = q["close"] - margin
        if last_ok <= since or q["open"] > now:
            continue
        inside = [c.at for c in checks if q["open"] <= c.at <= last_ok]
        if inside:
            state = CAUGHT
        elif last_ok > now:
            state = WAITING
        else:
            state = MISSED
        rows.append(Row(q["id"], q["title"], q["tournament"], q["open"], q["close"],
                        inside[0] if inside else None, state))
    return rows


# ---------------------------------------------------------------------------
# 보고서


def render(checks: list[Check], v: Verdict, rows: list[Row], now: datetime) -> str:
    lines = ["# 대회 워크플로 새 문제 확인 간격 (F085)", "", f"- 잰 시각: {kst(now)} KST"]
    if not checks:
        lines += ["- 확인 기록이 없어요.", "- 판정: 아직"]
        return "\n".join(lines) + "\n"
    events: dict[str, int] = {}
    for c in checks:
        events[c.event] = events.get(c.event, 0) + 1
    by_event = ", ".join(f"{name} {n}번" for name, n in sorted(events.items()))
    lines += [
        f"- 기간: {kst(checks[0].at)} ~ {kst(checks[-1].at)} KST",
        f"- 확인 횟수: {len(checks)}번 ({by_event})",
        f"- 가장 긴 간격: {duration(v.max_gap or timedelta(0))}, 1시간 넘는 간격 {len(v.over)}개",
        f"- 마지막 확인 뒤 지금까지: {duration(v.since_last or timedelta(0))}",
        f"- 1시간 이하로 이어진 가장 긴 구간: {kst(v.stretch_start)} ~ {kst(v.stretch_end)} KST ({duration(v.stretch_length)})",
        f"- 그 구간에서 예측이 돈 실행: {len(v.forecasts_ran)}번"
        + (f" (#{', #'.join(map(str, v.forecasts_ran))})" if v.forecasts_ran else "")
        + (f", 예측 여부 모름 {len(v.unknown)}번" if v.unknown else ""),
    ]
    relay_bad = [c.run_id for c in checks if c.relay not in ("success", "skipped", "없음", "도는 중", UNKNOWN)]
    if relay_bad:
        lines.append(f"- 이어달리기 일이 실패한 실행: {len(relay_bad)}번 (#{', #'.join(map(str, relay_bad))})")
    if v.met:
        lines.append(f"- 판정: F085 시험 조건 충족 (연속 {duration(v.stretch_length)} 동안 모두 1시간 이하, 예측 0번)")
    else:
        why = []
        if v.stretch_length < NEED:
            why.append(f"연속 구간 {duration(v.stretch_length)} < 24시간")
        if v.forecasts_ran:
            why.append("구간 안에서 예측이 돎")
        if v.unknown:
            why.append("예측 여부를 모르는 실행이 있음")
        lines.append(f"- 판정: 아직 ({', '.join(why)})")

    done = [r for r in rows if r.state in (CAUGHT, MISSED) and r.close - MARGIN <= now]
    caught = sum(1 for r in done if r.state == CAUGHT)
    waiting = [r for r in rows if r not in done]
    lines += [
        "",
        "## 3시간 창 맞춤 (문제가 열린 뒤 마감 15분 전까지 확인이 한 번이라도 있었나)",
        "",
        f"- 끝난 문제 {len(done)}개 중 잡음 {caught}개, 놓침 {len(done) - caught}개"
        + (f" (지금 열린 문제 {len(waiting)}개 따로)" if waiting else ""),
    ]
    if rows:
        lines += ["", "| 번호 | 대회 | 열림(KST) | 마감(KST) | 첫 확인(KST) | 결과 |", "| --- | --- | --- | --- | --- | --- |"]
        for r in rows:
            lines.append(f"| {r.qid} | {r.tournament} | {kst(r.open)} | {kst(r.close)} | {kst(r.first_check)} | {r.state} |")
    if v.over:
        lines += ["", "## 1시간 넘는 간격", "", "| 앞 확인(KST) | 뒤 확인(KST) | 간격 |", "| --- | --- | --- |"]
        for a, b, gap in v.over:
            lines.append(f"| {kst(a.at)} | {kst(b.at)} | {duration(gap)} |")
    return "\n".join(lines) + "\n"


# ---------------------------------------------------------------------------
# 받아 오기 (작업 공간에서만, 시험에서는 안 씀)


def _gh(path: str):
    out = subprocess.run(["gh", "api", path], capture_output=True, text=True, timeout=60, check=True)
    return json.loads(out.stdout)


def fetch_runs(repo: str, workflow: str, since: datetime) -> list[dict]:
    runs, page = [], 1
    while True:
        body = _gh(f"repos/{repo}/actions/workflows/{workflow}/runs?per_page=100&page={page}")
        batch = body.get("workflow_runs") or []
        runs += [r for r in batch if (parse_time(r.get("created_at")) or since) >= since]
        oldest = parse_time(batch[-1].get("created_at")) if batch else None
        if len(batch) < 100 or (oldest and oldest < since):
            return runs
        page += 1


def fetch_jobs(repo: str, runs: list[dict]) -> dict:
    jobs = {}
    for run in runs:
        if run.get("conclusion") == "cancelled" and not run.get("run_started_at"):
            continue
        jobs[str(run["id"])] = _gh(f"repos/{repo}/actions/runs/{run['id']}/jobs?per_page=30").get("jobs") or []
    return jobs


def fetch_posts(tournament: str, since: datetime) -> list[dict]:
    posts, offset = [], 0
    while True:
        req = urllib.request.Request(POSTS_URL.format(t=tournament, o=offset),
                                     headers={"User-Agent": "nunchi-bot relay check"})
        with urllib.request.urlopen(req, timeout=30) as resp:
            body = json.loads(resp.read())
        batch = body.get("results") or []
        posts += batch
        oldest = parse_time(batch[-1].get("open_time")) if batch else None
        if not body.get("next") or not batch or (oldest and oldest < since - timedelta(days=1)):
            return posts
        offset += 100


def _load(path: Optional[str]):
    return json.loads(Path(path).read_text(encoding="utf-8")) if path else None


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="대회 워크플로 새 문제 확인 간격 재기 (F085)")
    ap.add_argument("--fetch", action="store_true", help="GitHub(gh)와 Metaculus 공개 API에서 받아요")
    ap.add_argument("--repo", default=REPO)
    ap.add_argument("--workflow", default=WORKFLOW)
    ap.add_argument("--since", help="이 시각 뒤 기록만 (기본: --fetch면 48시간 전)")
    ap.add_argument("--now", help="지금 시각 (시험용)")
    ap.add_argument("--runs", help="GitHub 실행 목록 JSON ({workflow_runs:[…]} 또는 […])")
    ap.add_argument("--jobs", help="실행 번호 → 일 목록 JSON")
    ap.add_argument("--questions", help="대회 → Metaculus 글 목록 JSON")
    ap.add_argument("--save", help="받은 원자료를 이 폴더에 저장")
    ap.add_argument("--strict", action="store_true", help="조건을 못 채우면 종료 코드 1")
    args = ap.parse_args(argv)

    now = parse_time(args.now) if args.now else datetime.now(timezone.utc)
    since = parse_time(args.since) if args.since else None
    if args.fetch:
        since = since or now - timedelta(hours=48)
        runs = fetch_runs(args.repo, args.workflow, since)
        jobs = fetch_jobs(args.repo, runs)
        posts = {t: fetch_posts(t, since) for t in TOURNAMENTS}
        if args.save:
            out = Path(args.save)
            out.mkdir(parents=True, exist_ok=True)
            (out / "runs.json").write_text(json.dumps(runs), encoding="utf-8")
            (out / "jobs.json").write_text(json.dumps(jobs), encoding="utf-8")
            (out / "questions.json").write_text(json.dumps(posts), encoding="utf-8")
    else:
        raw = _load(args.runs) or []
        runs = raw.get("workflow_runs", []) if isinstance(raw, dict) else raw
        jobs = _load(args.jobs) or {}
        posts = _load(args.questions) or {}
        if since:
            runs = [r for r in runs if (parse_time(r.get("created_at")) or since) >= since]

    checks = checks_from(runs, jobs)
    questions = [q for t, items in posts.items() for q in questions_from_posts(items, t)]
    verdict = judge(checks, now)
    rows = coverage(questions, checks, now, since=since)
    print(render(checks, verdict, rows, now), end="")
    return 1 if args.strict and not verdict.met else 0


if __name__ == "__main__":
    sys.exit(main())
