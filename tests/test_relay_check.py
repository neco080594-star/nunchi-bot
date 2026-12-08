"""대회 워크플로 확인 간격 재기 시험 (F085 판정 도구, bot/relay_check.py).

F085 시험 기준: Actions 기록에서 연속 24시간 동안 '새 문제 확인'(문지기 포함) 간격이 모두 1시간 이하,
그동안 실전 스위치 off라 대회 예측·AI 비용 0. 이 도구가 그걸 숫자로 재고,
덤으로 '3시간 창 맞춤'(문제가 열린 동안 확인이 한 번이라도 있었나)도 세요.
진짜 GitHub·Metaculus 대신 손으로 만든 기록으로 돌려요.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest

from bot import relay_check as rc

UTC = timezone.utc
T0 = datetime(2026, 12, 9, 0, 0, tzinfo=UTC)


def iso(moment: datetime) -> str:
    return moment.strftime("%Y-%m-%dT%H:%M:%SZ")


def make_run(run_id, start, event="workflow_dispatch", conclusion="success", status="completed",
             forecast="skipped", relay="success", gate="success", with_jobs=True):
    run = {
        "id": run_id, "event": event, "status": status, "conclusion": conclusion,
        "created_at": iso(start), "run_started_at": iso(start),
    }
    jobs = None
    if with_jobs:
        jobs = [{"name": "gate", "conclusion": gate, "started_at": iso(start + timedelta(seconds=2)),
                 "completed_at": iso(start + timedelta(seconds=6))}]
        if forecast is not None:
            jobs.append({"name": "forecast_job", "conclusion": forecast,
                         "started_at": iso(start + timedelta(seconds=7)), "completed_at": iso(start + timedelta(seconds=7))})
        if relay is not None:
            jobs.append({"name": "relay", "conclusion": relay,
                         "started_at": iso(start + timedelta(seconds=8)), "completed_at": iso(start + timedelta(minutes=30))})
    return run, jobs


def build(specs):
    runs, jobs = [], {}
    for spec in specs:
        run, run_jobs = make_run(**spec)
        runs.append(run)
        if run_jobs is not None:
            jobs[str(run["id"])] = run_jobs
    return runs, jobs


def every(minutes, count, start=T0, **kw):
    return [dict(run_id=i + 1, start=start + timedelta(minutes=minutes * i), **kw) for i in range(count)]


# ---------------------------------------------------------------------------
# 확인 목록 만들기


def test_check_time_is_when_gate_finished():
    runs, jobs = build([dict(run_id=1, start=T0)])
    checks = rc.checks_from(runs, jobs)
    assert len(checks) == 1
    assert checks[0].at == T0 + timedelta(seconds=6)
    assert checks[0].forecast == "skipped" and checks[0].relay == "success"


def test_cancelled_before_start_is_not_a_check():
    runs, jobs = build([
        dict(run_id=1, start=T0),
        dict(run_id=2, start=T0 + timedelta(minutes=1), conclusion="cancelled", with_jobs=False),
    ])
    runs[1]["run_started_at"] = None
    assert [c.run_id for c in rc.checks_from(runs, jobs)] == [1]


def test_cancelled_run_without_job_info_is_not_a_check():
    """일 목록을 못 받았을 때, 취소된 실행은 시작 시각이 있어도 확인으로 치지 않아요."""
    runs, jobs = build([dict(run_id=1, start=T0, conclusion="cancelled", with_jobs=False)])
    assert rc.checks_from(runs, jobs) == []


def test_failed_gate_is_not_a_check():
    runs, jobs = build([dict(run_id=1, start=T0, gate="failure", conclusion="failure")])
    assert rc.checks_from(runs, jobs) == []


def test_run_without_job_info_uses_start_time_and_unknown_forecast():
    runs, jobs = build([dict(run_id=1, start=T0, with_jobs=False)])
    checks = rc.checks_from(runs, jobs)
    assert checks[0].at == T0 and checks[0].forecast == rc.UNKNOWN


def test_in_progress_run_counts_when_gate_done():
    runs, jobs = build([dict(run_id=1, start=T0, status="in_progress", conclusion=None, relay=None)])
    checks = rc.checks_from(runs, jobs)
    assert len(checks) == 1 and checks[0].relay == "없음"


def test_checks_are_sorted_by_time():
    runs, jobs = build([dict(run_id=2, start=T0 + timedelta(hours=1)), dict(run_id=1, start=T0)])
    assert [c.run_id for c in rc.checks_from(runs, jobs)] == [1, 2]


# ---------------------------------------------------------------------------
# 간격과 판정


def test_regular_relay_for_a_day_meets_the_bar():
    runs, jobs = build(every(31, 48))  # 31분 간격 48번 = 약 24시간 17분
    checks = rc.checks_from(runs, jobs)
    v = rc.judge(checks, now=checks[-1].at + timedelta(minutes=5))
    assert v.met
    assert v.max_gap == timedelta(minutes=31)
    assert v.stretch_length >= timedelta(hours=24)
    assert v.forecasts_ran == [] and v.unknown == []


def test_just_under_a_day_is_not_enough():
    runs, jobs = build(every(30, 48))  # 47×30분 = 23시간 30분
    checks = rc.checks_from(runs, jobs)
    v = rc.judge(checks, now=checks[-1].at)
    assert not v.met
    assert v.stretch_length == timedelta(hours=23, minutes=30)


def test_one_long_gap_breaks_the_stretch():
    specs = every(30, 30) + every(30, 30, start=T0 + timedelta(minutes=29 * 30 + 61))
    for i, spec in enumerate(specs):
        spec["run_id"] = i + 1
    runs, jobs = build(specs)
    checks = rc.checks_from(runs, jobs)
    v = rc.judge(checks, now=checks[-1].at)
    assert not v.met
    assert v.max_gap == timedelta(minutes=61)
    assert len(v.over) == 1
    assert v.stretch_length == timedelta(minutes=29 * 30)


def test_gap_of_exactly_one_hour_is_allowed():
    runs, jobs = build(every(60, 26))
    checks = rc.checks_from(runs, jobs)
    v = rc.judge(checks, now=checks[-1].at)
    assert v.met and v.over == []


def test_forecast_running_in_stretch_fails_the_bar():
    specs = every(30, 50)
    specs[10]["forecast"] = "success"
    runs, jobs = build(specs)
    checks = rc.checks_from(runs, jobs)
    v = rc.judge(checks, now=checks[-1].at)
    assert not v.met and v.forecasts_ran == [11]


def test_unknown_forecast_means_cannot_confirm():
    specs = every(30, 50)
    specs[3]["with_jobs"] = False
    runs, jobs = build(specs)
    checks = rc.checks_from(runs, jobs)
    v = rc.judge(checks, now=checks[-1].at)
    assert not v.met and v.unknown == [4]


def test_best_stretch_is_chosen_from_later_part():
    specs = every(30, 5) + every(30, 50, start=T0 + timedelta(hours=10))
    for i, spec in enumerate(specs):
        spec["run_id"] = i + 1
    runs, jobs = build(specs)
    checks = rc.checks_from(runs, jobs)
    v = rc.judge(checks, now=checks[-1].at)
    assert v.met
    assert v.stretch_start == checks[5].at


def test_since_last_check_is_reported():
    runs, jobs = build(every(30, 3))
    checks = rc.checks_from(runs, jobs)
    v = rc.judge(checks, now=checks[-1].at + timedelta(hours=3))
    assert v.since_last == timedelta(hours=3)


def test_no_checks_at_all():
    v = rc.judge([], now=T0)
    assert not v.met and v.stretch_length == timedelta(0) and v.max_gap is None


def test_today_history_shape_fails():
    """지금(12-05~12-09) 실제 예약 실행 간격(5~14시간)은 기준을 못 넘어요."""
    starts = ["2026-12-05T12:40:20", "2026-12-05T20:57:19", "2026-12-06T02:17:39", "2026-12-06T10:41:25",
              "2026-12-06T18:54:12", "2026-12-07T01:08:56", "2026-12-07T10:14:05", "2026-12-07T23:56:32",
              "2026-12-08T10:51:02"]
    specs = [dict(run_id=i + 1, start=datetime.fromisoformat(s).replace(tzinfo=UTC), event="schedule", relay=None)
             for i, s in enumerate(starts)]
    runs, jobs = build(specs)
    checks = rc.checks_from(runs, jobs)
    v = rc.judge(checks, now=datetime(2026, 12, 9, 0, 0, tzinfo=UTC))
    assert not v.met
    assert len(v.over) == 8
    assert v.max_gap > timedelta(hours=13)


# ---------------------------------------------------------------------------
# 3시간 창 맞춤


def q(qid, open_at, hours=3, tournament="33121"):
    return {"id": qid, "title": f"문제 {qid}", "open": open_at, "close": open_at + timedelta(hours=hours),
            "tournament": tournament}


def test_coverage_counts_check_inside_window_before_margin():
    runs, jobs = build([dict(run_id=1, start=T0 + timedelta(hours=1)), dict(run_id=2, start=T0 + timedelta(hours=5))])
    checks = rc.checks_from(runs, jobs)
    rows = rc.coverage([q(1, T0), q(2, T0 + timedelta(hours=2)), q(3, T0 + timedelta(hours=4, minutes=50))],
                       checks, now=T0 + timedelta(hours=10))
    states = {r.qid: r.state for r in rows}
    assert states == {1: rc.CAUGHT, 2: rc.MISSED, 3: rc.CAUGHT}


def test_check_in_last_fifteen_minutes_is_too_late():
    runs, jobs = build([dict(run_id=1, start=T0 - timedelta(hours=1)),
                        dict(run_id=2, start=T0 + timedelta(hours=2, minutes=50))])
    checks = rc.checks_from(runs, jobs)
    rows = rc.coverage([q(1, T0)], checks, now=T0 + timedelta(hours=10))
    assert rows[0].state == rc.MISSED


def test_open_question_states():
    runs, jobs = build([dict(run_id=1, start=T0 + timedelta(minutes=30))])
    checks = rc.checks_from(runs, jobs)
    now = T0 + timedelta(hours=1)
    rows = rc.coverage([q(1, T0), q(2, T0 + timedelta(minutes=45))], checks, now=now)
    states = {r.qid: r.state for r in rows}
    assert states == {1: rc.CAUGHT, 2: rc.WAITING}


def test_questions_before_first_check_are_left_out():
    runs, jobs = build([dict(run_id=1, start=T0 + timedelta(hours=10))])
    checks = rc.checks_from(runs, jobs)
    rows = rc.coverage([q(1, T0), q(2, T0 + timedelta(hours=9, minutes=30))], checks, now=T0 + timedelta(hours=20))
    assert [r.qid for r in rows] == [2]


def test_coverage_since_overrides_first_check():
    runs, jobs = build([dict(run_id=1, start=T0 + timedelta(hours=10))])
    checks = rc.checks_from(runs, jobs)
    rows = rc.coverage([q(1, T0)], checks, now=T0 + timedelta(hours=20), since=T0 - timedelta(hours=1))
    assert [r.state for r in rows] == [rc.MISSED]


def test_questions_from_posts_reads_post_times_and_skips_odd_ones():
    posts = [
        {"id": 5, "title": "A", "open_time": "2026-12-08T21:00:00Z", "scheduled_close_time": "2026-12-09T00:00:00Z"},
        {"id": 6, "title": "B", "open_time": None, "scheduled_close_time": "2026-12-09T00:00:00Z"},
        {"id": 7, "title": "C", "open_time": "2026-12-08T21:00:00Z", "scheduled_close_time": "2026-12-08T20:00:00Z"},
    ]
    got = rc.questions_from_posts(posts, "33121")
    assert [x["id"] for x in got] == [5]
    assert got[0]["open"] == datetime(2026, 12, 8, 21, tzinfo=UTC)


# ---------------------------------------------------------------------------
# 보고서


def test_report_mentions_verdict_and_numbers():
    runs, jobs = build(every(31, 48))
    checks = rc.checks_from(runs, jobs)
    now = checks[-1].at + timedelta(minutes=5)
    v = rc.judge(checks, now=now)
    rows = rc.coverage([q(1, T0 + timedelta(hours=2))], checks, now=now)
    text = rc.render(checks, v, rows, now=now)
    assert "충족" in text
    assert "48번" in text
    assert "31분" in text
    assert "1개 중 잡음 1개" in text
    assert "KST" in text


def test_report_lists_long_gaps_and_missed_questions():
    starts = [T0, T0 + timedelta(hours=8)]
    runs, jobs = build([dict(run_id=i + 1, start=s, event="schedule") for i, s in enumerate(starts)])
    checks = rc.checks_from(runs, jobs)
    now = T0 + timedelta(hours=9)
    v = rc.judge(checks, now=now)
    rows = rc.coverage([q(9, T0 + timedelta(hours=2))], checks, now=now)
    text = rc.render(checks, v, rows, now=now)
    assert "아직" in text
    assert "8시간 0분" in text
    assert "놓침" in text and "9" in text


def test_tournament_ids_match_the_bot():
    """봇이 tournament 모드로 도는 두 대회와 같은 곳을 재야 해요. 시즌이 바뀌면 이 시험이 알려 줘요."""
    from forecasting_tools import MetaculusClient

    assert rc.TOURNAMENTS == (str(MetaculusClient.CURRENT_AI_COMPETITION_ID), str(MetaculusClient.CURRENT_MINIBENCH_ID))


def test_duration_text():
    assert rc.duration(timedelta(minutes=31)) == "31분"
    assert rc.duration(timedelta(hours=13, minutes=42, seconds=50)) == "13시간 42분"
    assert rc.duration(timedelta(0)) == "0분"


def test_main_reads_files(tmp_path, capsys):
    import json

    runs, jobs = build(every(31, 48))
    (tmp_path / "runs.json").write_text(json.dumps({"workflow_runs": runs}), encoding="utf-8")
    (tmp_path / "jobs.json").write_text(json.dumps(jobs), encoding="utf-8")
    posts = [{"id": 1, "title": "A", "open_time": iso(T0 + timedelta(hours=1)),
              "scheduled_close_time": iso(T0 + timedelta(hours=4))}]
    (tmp_path / "q.json").write_text(json.dumps({"33121": posts}), encoding="utf-8")
    code = rc.main([
        "--runs", str(tmp_path / "runs.json"), "--jobs", str(tmp_path / "jobs.json"),
        "--questions", str(tmp_path / "q.json"), "--now", iso(T0 + timedelta(hours=25)),
    ])
    out = capsys.readouterr().out
    assert code == 0
    assert "충족" in out and "1개 중 잡음 1개" in out


def test_main_strict_returns_one_when_not_met(tmp_path):
    import json

    runs, jobs = build(every(30, 3))
    (tmp_path / "runs.json").write_text(json.dumps({"workflow_runs": runs}), encoding="utf-8")
    (tmp_path / "jobs.json").write_text(json.dumps(jobs), encoding="utf-8")
    assert rc.main(["--runs", str(tmp_path / "runs.json"), "--jobs", str(tmp_path / "jobs.json"),
                    "--now", iso(T0 + timedelta(hours=2)), "--strict"]) == 1
