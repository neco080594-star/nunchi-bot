"""채점 실행기 (F016): 봇을 문제 세트에 돌려 문제별·전체 점수표를 만들어요.

    uv run python -m backtest.run --dry-run                       # 가짜 문제 4개, 가짜 AI
    uv run python -m backtest.run --dry-run --questions backtest/questions   # 모은 문제, 가짜 AI

- 문제는 backtest/collect.py가 저장하는 모양(nunchi-backtest-question/1) 그대로 읽어요.
  진짜 문제를 받을 길이 열리면(BLOCKED.md 질문 3) 같은 코드로 채점해요.
- 봇에게는 정답 없는 원문(record["post"])만 줘요. 원문에 정답이 있거나, 정답이 채점할 수 없는
  값(취소·애매·빈칸)이면 봇을 돌리기 전에 멈춰요. 돈 들여 예측한 뒤에 알면 늦어서요.
- 점수는 backtest/scoring.py의 대회 방식 기준 점수예요. 세 유형 모두 0점 = 아무것도 모르는 예측,
  높을수록 좋아요. 예/아니오는 Brier·로그 점수도 같이 적어요.
- 점수표는 두 파일이에요: scores.md(사람이 읽음), scores.json(다음 채점과 비교할 때 씀).
  정답 값과 문제 본문은 적지 않아요 (로그인해야 보이는 내용, BLOCKED.md 질문 2).
- 미래 엿보기 방지(F017): 문제마다 조사 기준 날짜(마감 시각, 해결이 더 이르면 해결 시각)를 문제 객체에
  붙여 봇에게 줘요. 봇의 조사 단계는 그 뒤 날짜의 검색 결과를 빼고, 날짜로 거를 수 없는 조사 도구면
  멈춰요(bot/leak_guard.py). 기준 날짜를 못 읽으면 봇을 돌리기 전에 멈춰요.
- AI 사용량(F020): 문제마다 AI를 부른 횟수(목적별)와 추정 비용을 점수표에 적어요(bot/call_meter.py).
  실패한 문제에 쓴 것도 적어요. 봇이 사용량을 알려 주지 않으면(그냥 예측 목록) 칸은 '-'예요.
- 지금은 --dry-run(가짜 AI, 인터넷·키·비용 없음)만 돼요. 진짜 AI 채점은 Actions 채점(F018)과
  채점용 비용 상한 결정(BLOCKED.md 질문 3) 다음에 열어요.
"""
from __future__ import annotations

import argparse
import copy
import json
import logging
import os
import sys
from dataclasses import asdict, dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path
from statistics import fmean
from typing import Callable

from backtest import scoring
from backtest.collect import FORMAT as QUESTION_FORMAT
from backtest.collect import QUESTION_URL, RECORD_FIELDS, TYPES

SCORES_FORMAT = "nunchi-backtest-scores/1"
DEFAULT_OUT_DIR = Path(__file__).resolve().parent / "results"

# 문제마다의 상태
SCORED = "scored"
FORECAST_FAILED = "forecast_failed"
SCORE_FAILED = "score_failed"
_STATUS_LABELS = {SCORED: "채점함", FORECAST_FAILED: "예측 실패", SCORE_FAILED: "채점 실패"}
_TYPE_LABELS = {"binary": "예/아니오", "numeric": "숫자", "discrete": "단계형", "multiple_choice": "객관식"}

# 건식 실행용 가짜 문제 4개(tests/fixtures)에 붙이는 지어낸 정답
FIXTURE_ANSWERS = {
    "binary": "no",
    "numeric": "523000.0",
    "discrete": "3",
    "multiple_choice": "Green Party",
}
FIXTURE_SET_LABEL = "가짜 문제 4개 (tests/fixtures, 정답은 지어낸 것)"


@dataclass
class ForecastBatch:
    """봇이 돌려준 예측과 AI 사용량 (F020).

    reports: 문제 순서 그대로의 예측 보고서(또는 오류).
    usage: 글 번호 → 계량기(bot/call_meter.py CallMeter: 목적별 호출 수 calls, 추정 비용 cost_usd).
    unattributed_calls: 어느 문제에도 안 잡힌 AI 호출 수 (0이어야 정상).
    tracked_cost_usd: 템플릿 비용 계산기가 잰 실행 전체 비용. 계량기 합과 맞춰 봐요(모르면 None).
    """

    reports: list
    usage: dict | None = None
    unattributed_calls: int = 0
    tracked_cost_usd: float | None = None


# 봇 자리: 문제 목록을 받아 예측 목록(사용량 모름)이나 ForecastBatch를 돌려줘요.
Forecaster = Callable[[list], "list | ForecastBatch"]

# 계량기 합과 템플릿 비용 계산기 합이 이보다 많이 다르면 점수표에 '주의'를 적어요.
COST_MISMATCH_USD = 0.01


@dataclass
class ScoreRow:
    post_id: int
    type: str
    title: str
    close_time: str
    status: str
    prediction: str = ""
    baseline_score: float | None = None
    brier: float | None = None
    log_score: float | None = None
    note: str = ""
    llm_calls: int | None = None  # 이 문제에서 AI를 부른 횟수 (모르면 None)
    llm_calls_by_purpose: dict[str, int] | None = None
    cost_usd: float | None = None  # 이 문제의 추정 AI 비용(달러)


@dataclass
class BacktestRun:
    rows: list[ScoreRow]
    mode: str
    question_set: str
    created_at: datetime = field(default_factory=lambda: datetime.now(timezone.utc))
    unattributed_calls: int = 0
    tracked_cost_usd: float | None = None

    @property
    def ok(self) -> bool:
        return bool(self.rows) and all(row.status == SCORED for row in self.rows)

    def usage_summary(self) -> dict | None:
        """AI 사용량 합계 (F020). 사용량을 아는 문제가 하나도 없으면 None."""
        known = [row for row in self.rows if row.llm_calls is not None]
        if not known:
            return None
        by_purpose: dict[str, int] = {}
        for row in known:
            for purpose, n in (row.llm_calls_by_purpose or {}).items():
                by_purpose[purpose] = by_purpose.get(purpose, 0) + n
        question_calls = sum(row.llm_calls for row in known)
        cost = sum(row.cost_usd or 0.0 for row in known)
        return {
            "calls": question_calls + self.unattributed_calls,
            "calls_by_purpose": by_purpose,
            "cost_usd": cost,
            "mean_calls_per_question": question_calls / len(known),
            "mean_cost_per_question": cost / len(known),
            "unattributed_calls": self.unattributed_calls,
            "tracked_cost_usd": self.tracked_cost_usd,
            "questions_without_usage": len(self.rows) - len(known),
        }

    def summary(self) -> dict:
        scored = [row for row in self.rows if row.status == SCORED]
        by_type = {}
        for kind in TYPES:
            rows = [row for row in scored if row.type == kind]
            entry = {"count": len(rows), "mean_baseline": _mean(r.baseline_score for r in rows)}
            if kind == "binary" and rows:
                entry["mean_brier"] = _mean(r.brier for r in rows)
                entry["mean_log"] = _mean(r.log_score for r in rows)
            by_type[kind] = entry
        return {
            "total": len(self.rows),
            "scored": len(scored),
            "forecast_failed": sum(row.status == FORECAST_FAILED for row in self.rows),
            "score_failed": sum(row.status == SCORE_FAILED for row in self.rows),
            "mean_baseline": _mean(r.baseline_score for r in scored),
            "by_type": by_type,
            "llm_usage": self.usage_summary(),
        }


def _mean(values) -> float | None:
    values = list(values)
    return fmean(values) if values else None


# ---- 문제 세트 -------------------------------------------------------------------------


def fixture_records() -> list[dict]:
    """가짜 문제 4개를 collect.py 저장 모양으로 만들어요. 정답은 FIXTURE_ANSWERS(지어낸 것)예요."""
    from bot.fixtures import FIXTURE_KINDS, load_fixture_post_json

    records = []
    for kind in FIXTURE_KINDS:
        post = load_fixture_post_json(kind)
        question = post["question"]
        records.append(
            {
                "format": QUESTION_FORMAT,
                "post_id": post["id"],
                "question_id": question["id"],
                "type": question["type"],
                "title": question["title"],
                "url": QUESTION_URL.format(post_id=post["id"]),
                "open_time": question["open_time"],
                "close_time": question["scheduled_close_time"],
                "resolve_time": question.get("scheduled_resolve_time") or question["scheduled_close_time"],
                "resolution": FIXTURE_ANSWERS[kind],
                "collected_at": "fixture",
                "post": post,
            }
        )
    return records


def load_records(folder: Path) -> list[dict]:
    """collect.py가 저장한 문제 파일(*.json)을 글 번호 순으로 읽어요. 다른 파일은 무시해요."""
    records = []
    for path in sorted(Path(folder).glob("*.json")):
        record = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(record, dict) or record.get("format") != QUESTION_FORMAT:
            raise ValueError(f"{path.name}: format이 {QUESTION_FORMAT!r}가 아니에요")
        missing = [key for key in RECORD_FIELDS if key not in record]
        if missing:
            raise ValueError(f"{path.name}: 칸이 빠졌어요: {', '.join(missing)}")
        records.append(record)
    if not records:
        raise ValueError(f"{folder} 폴더에 채점할 문제 파일(*.json)이 없어요")
    return sorted(records, key=lambda r: r["post_id"])


def question_from_record(record: dict):
    """봇에게 줄 문제 객체를 만들어요. 원문에 정답이 있으면 멈춰요."""
    from forecasting_tools.data_models.data_organizer import DataOrganizer

    post_id = record.get("post_id")
    if record["post"].get("question", {}).get("resolution") is not None:
        raise ValueError(f"{post_id}번: 봇에게 줄 원문에 정답이 들어 있어요")
    question = DataOrganizer.get_question_from_post_json(record["post"])
    if question.resolution_string is not None:
        raise ValueError(f"{post_id}번: 봇에게 줄 문제 객체에 정답이 들어 있어요")
    if question.question_type != record["type"]:
        raise ValueError(f"{post_id}번: 문제 유형이 달라요 (파일 {record['type']!r}, 원문 {question.question_type!r})")
    return question


def research_cutoff_of_record(record: dict) -> datetime:
    """조사 기준 날짜 (F017): 마감 시각. 해결이 더 이르면 해결 시각(해결 뒤 자료에는 정답이 있어서)."""
    from bot import leak_guard

    try:
        cutoff = leak_guard.parse_cutoff(record.get("close_time"))
        resolve = record.get("resolve_time")
        if resolve is not None and resolve != "":
            cutoff = min(cutoff, leak_guard.parse_cutoff(resolve))
    except ValueError as error:
        raise ValueError(f"{record.get('post_id')}번: 조사 기준 날짜를 읽을 수 없어요: {error}") from None
    return cutoff


def _check_answer(record: dict) -> None:
    answer = record.get("resolution")
    if not isinstance(answer, str) or not answer.strip() or answer in ("annulled", "ambiguous"):
        raise ValueError(f"{record.get('post_id')}번: 채점할 수 있는 정답이 없어요: {answer!r}")


# ---- 채점 -----------------------------------------------------------------------------


def score_prediction(kind: str, prediction, answer, question) -> dict:
    """유형에 맞는 점수 함수로 채점해요. 점수를 낼 수 없으면 ValueError."""
    if kind == "binary":
        return {
            "baseline_score": scoring.binary_baseline_score(prediction, answer),
            "brier": scoring.brier_score(prediction, answer),
            "log_score": scoring.log_score(prediction, answer),
        }
    if kind in ("numeric", "discrete"):
        cdf = [p.percentile for p in prediction.cdf] if hasattr(prediction, "cdf") else prediction
        return {"baseline_score": scoring.numeric_baseline_score(cdf, answer, question)}
    if kind == "multiple_choice":
        return {"baseline_score": scoring.multiple_choice_baseline_score(prediction, answer, question)}
    raise ValueError(f"채점하지 않는 문제 유형이에요: {kind!r}")


def _one_line(text: str, limit: int = 160) -> str:
    return " ".join(str(text).split())[:limit]


def _first_cause(error: BaseException) -> BaseException:
    while getattr(error, "exceptions", None):
        error = error.exceptions[0]  # type: ignore[attr-defined]
    return error


def _prediction_text(prediction) -> str:
    from bot.dryrun import _short_prediction

    if isinstance(prediction, dict):
        return ", ".join(f"{name} {p * 100:.1f}%" for name, p in prediction.items())
    if isinstance(prediction, list):
        return f"누적 분포 {len(prediction)}칸"
    return _short_prediction(prediction)


def _score_row(record: dict, question, report, usage=None) -> ScoreRow:
    row = ScoreRow(
        post_id=record["post_id"],
        type=record["type"],
        title=record["title"],
        close_time=record["close_time"],
        status=SCORED,
    )
    if usage is not None:  # 실패한 문제도 쓴 만큼 적어요
        row.llm_calls = usage.total_calls
        row.llm_calls_by_purpose = dict(usage.calls)
        row.cost_usd = usage.cost_usd
    if isinstance(report, BaseException):
        cause = _first_cause(report)
        row.status = FORECAST_FAILED
        row.note = _one_line(f"{type(cause).__name__}: {cause}")
        return row
    prediction = report.prediction
    try:
        row.prediction = _one_line(_prediction_text(prediction), 120)
    except Exception:  # 보여 주기용 글이 실패해도 채점은 해요
        row.prediction = "?"
    try:
        scores = score_prediction(record["type"], prediction, record["resolution"], question)
    except ValueError as error:
        row.status = SCORE_FAILED
        row.note = _one_line(str(error))
        return row
    row.baseline_score = scores["baseline_score"]
    row.brier = scores.get("brier")
    row.log_score = scores.get("log_score")
    if report.errors:
        row.note = f"작은 오류 {len(report.errors)}건"
    return row


def run_backtest(records: list[dict], forecaster: Forecaster, *, mode: str, question_set: str) -> BacktestRun:
    """문제 세트를 봇(forecaster)에게 정답 없이 주고, 받은 예측을 정답과 맞춰 채점해요."""
    if not records:
        raise ValueError("채점할 문제가 없어요")
    from bot import leak_guard

    # 봇을 돌리기 전에 모든 문제를 먼저 검사해요.
    for record in records:
        _check_answer(record)
    # 문제별 AI 사용량(F020)을 글 번호로 나눠서, 같은 글이 두 번 있으면 어느 줄 것인지 알 수 없어요.
    post_ids = [record.get("post_id") for record in records]
    repeated = sorted({post for post in post_ids if post_ids.count(post) > 1}, key=str)
    if repeated:
        raise ValueError(f"같은 글이 두 번 이상 있어요: {', '.join(map(str, repeated))}")
    cutoffs = [research_cutoff_of_record(record) for record in records]
    questions = [question_from_record(record) for record in records]
    # 미래 엿보기 방지(F017): 봇의 조사 단계가 문제마다 이 날짜 뒤 자료를 빼요.
    for question, cutoff in zip(questions, cutoffs):
        leak_guard.set_research_cutoff(question, cutoff)
    answer = forecaster(questions)
    batch = answer if isinstance(answer, ForecastBatch) else ForecastBatch(reports=list(answer))
    reports = list(batch.reports)
    if len(reports) != len(questions):
        raise RuntimeError(f"봇이 {len(questions)}문제 중 {len(reports)}개만 답했어요")
    usage = batch.usage
    rows = [
        _score_row(record, q, report, None if usage is None else usage.get(record["post_id"]))
        for record, q, report in zip(records, questions, reports)
    ]
    return BacktestRun(
        rows=rows,
        mode=mode,
        question_set=question_set,
        unattributed_calls=batch.unattributed_calls,
        tracked_cost_usd=batch.tracked_cost_usd,
    )


def dryrun_forecaster(questions: list) -> ForecastBatch:
    """건식 실행(F010)으로 예측해요: 진짜 봇 흐름 + 가짜 AI, 인터넷 막음, 제출 안 함.

    문제마다 AI 호출 수와 비용도 돌려줘요(F020). 가짜 AI가 스스로 센 횟수와 문제별 계량기 합이 다르면
    그 차이를 '어느 문제에도 안 잡힌 호출'로 적어요.
    """
    from bot import dryrun

    result = dryrun.run_dryrun(questions)
    if result.network_attempts:
        raise RuntimeError(f"건식 실행 중 인터넷 연결 시도가 있었어요: {result.network_attempts[:3]}")
    if result.published:
        raise RuntimeError("건식 실행인데 예측 제출이 켜져 있었어요")
    metered = sum(usage.total_calls for usage in result.question_usage.values())
    return ForecastBatch(
        reports=result.reports,
        usage=result.question_usage,
        unattributed_calls=sum(result.llm_calls.values()) - metered,
        tracked_cost_usd=result.cost_usd,
    )


# ---- 점수표 ---------------------------------------------------------------------------


def _fmt(value: float | None, spec: str) -> str:
    return "-" if value is None else format(value, spec)


def _usd(value: float | None) -> str:
    return "-" if value is None else f"${value:.4f}"


def _purpose_text(by_purpose: dict[str, int]) -> str:
    from bot.call_meter import PURPOSE_LABELS

    order = [p for p in PURPOSE_LABELS if p in by_purpose] + sorted(p for p in by_purpose if p not in PURPOSE_LABELS)
    return ", ".join(f"{PURPOSE_LABELS.get(p, p)} {by_purpose[p]}" for p in order)


def usage_line(run: BacktestRun) -> str:
    """점수표 맨 위의 'AI 사용' 한 줄 (F020)."""
    u = run.usage_summary()
    if u is None:
        return "- AI 사용: 이 봇은 AI 호출 수와 비용을 알려 주지 않았어요."
    text = (
        f"- AI 사용: 호출 {u['calls']}번(문제당 평균 {u['mean_calls_per_question']:.1f}번 · "
        f"{_purpose_text(u['calls_by_purpose'])}), 추정 비용 {_usd(u['cost_usd'])}"
        f"(문제당 평균 {_usd(u['mean_cost_per_question'])}). 실패한 문제에 쓴 것도 넣었어요. "
        "비용은 AI 응답에 붙은 가격표 계산값이라 청구서와 조금 다를 수 있어요."
    )
    if run.mode == "dryrun":
        text += " 건식 실행은 가짜 AI라 비용이 0이에요."
    if u["unattributed_calls"]:
        text += f" 어느 문제에도 안 잡힌 호출 {u['unattributed_calls']}번이 합계에 들어 있어요."
    if u["questions_without_usage"]:
        text += f" 사용량을 모르는 문제 {u['questions_without_usage']}개는 합계와 평균에서 빠졌어요."
    tracked = u["tracked_cost_usd"]
    if tracked is not None and abs(tracked - u["cost_usd"]) > COST_MISMATCH_USD:
        text += (
            f" 주의: 템플릿 비용 계산기는 {_usd(tracked)}를 쟀어요. "
            "계량기를 못 단 AI가 있어서 문제별 비용이 모자라요."
        )
    return text


def format_markdown(run: BacktestRun) -> str:
    kst = timezone(timedelta(hours=9))
    s = run.summary()
    mode_text = {
        "dryrun": "건식 실행 (가짜 AI, 인터넷 없음, 제출 안 함). 점수는 장치 확인용이고 봇 실력이 아니에요.",
    }.get(run.mode, run.mode)
    lines = [
        "# 과거 문제 채점 결과",
        "",
        f"- 방식: {mode_text}",
        f"- 문제 세트: {run.question_set}",
        f"- 채점 시각: {run.created_at.astimezone(kst):%Y-%m-%d %H:%M} KST ({run.created_at:%Y-%m-%d %H:%M} UTC)",
        f"- 채점한 문제: {s['scored']} / {s['total']} "
        f"(예측 실패 {s['forecast_failed']}, 채점 실패 {s['score_failed']}. 실패한 문제는 평균에서 빠져요)",
        usage_line(run),
        "- 미래 엿보기 방지: 조사는 문제마다 마감 시각(해결이 더 이르면 해결 시각)까지의 검색 자료만 써요. "
        "예측 부탁 글의 '오늘'도 그 시각 바로 앞의 날짜예요. "
        "한계: AI가 학습으로 이미 아는 결과는 거를 수 없어요.",
        "",
        "## 전체 점수",
        "",
        "기준 점수: 0점 = 아무것도 모르는 고른 예측, 높을수록 좋아요. "
        "Brier는 낮을수록, 로그 점수는 0에 가까울수록 좋아요. 계산식은 backtest/README.md.",
        "",
        "| 묶음 | 채점한 문제 | 평균 기준 점수 | 평균 Brier | 평균 로그 점수 |",
        "| --- | --- | --- | --- | --- |",
        f"| 전체 | {s['scored']} | {_fmt(s['mean_baseline'], '+.1f')} | - | - |",
    ]
    for kind in TYPES:
        entry = s["by_type"][kind]
        lines.append(
            f"| {_TYPE_LABELS[kind]} | {entry['count']} | {_fmt(entry['mean_baseline'], '+.1f')} | "
            f"{_fmt(entry.get('mean_brier'), '.4f')} | {_fmt(entry.get('mean_log'), '.3f')} |"
        )
    lines += [
        "",
        "## 문제별 점수",
        "",
        "| 글 번호 | 유형 | 마감(UTC) | 봇 예측 | 기준 점수 | Brier | 로그 | AI 호출 | 추정 비용 | 상태 | 메모 | 제목 |",
        "| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |",
    ]
    for row in run.rows:
        cells = [
            str(row.post_id),
            _TYPE_LABELS.get(row.type, row.type),
            str(row.close_time)[:16],
            row.prediction or "-",
            _fmt(row.baseline_score, "+.1f"),
            _fmt(row.brier, ".4f"),
            _fmt(row.log_score, ".3f"),
            "-" if row.llm_calls is None else str(row.llm_calls),
            _usd(row.cost_usd),
            _STATUS_LABELS[row.status],
            row.note or "-",
            row.title[:80],
        ]
        lines.append("| " + " | ".join(cell.replace("|", "/") for cell in cells) + " |")
    return "\n".join(lines) + "\n"


def to_json(run: BacktestRun) -> dict:
    return {
        "format": SCORES_FORMAT,
        "mode": run.mode,
        "question_set": run.question_set,
        "created_at": run.created_at.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "summary": run.summary(),
        "rows": [asdict(row) for row in run.rows],
    }


def write_outputs(run: BacktestRun, out_dir: Path) -> list[Path]:
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    md_path = out_dir / "scores.md"
    json_path = out_dir / "scores.json"
    md_path.write_text(format_markdown(run), encoding="utf-8")
    json_path.write_text(json.dumps(to_json(run), ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return [md_path, json_path]


# ---- 명령줄 ---------------------------------------------------------------------------


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="봇을 과거 문제 세트에 돌려 점수표를 만들어요")
    parser.add_argument("--dry-run", action="store_true", help="가짜 AI로 돌려요 (인터넷·키·비용 없음)")
    parser.add_argument("--questions", type=Path, default=None,
                        help="문제 폴더 (backtest/collect.py 저장 모양). 없으면 가짜 문제 4개")
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT_DIR, help="점수표를 쓸 폴더")
    args = parser.parse_args(argv)

    if not args.dry_run:
        print("진짜 AI로 채점하는 길은 아직 닫혀 있어요. 미래 엿보기 방지(F017)는 됐고, Actions 채점(F018)과 "
              "채점용 비용 상한 결정 다음에 열어요. 지금은 --dry-run 으로 돌려요.")
        return 2

    # litellm이 시작할 때 인터넷에서 가격표를 받지 않게 하고, 토큰 없음 경고는 숨겨요 (bot/dryrun.py와 같음).
    os.environ.setdefault("LITELLM_LOCAL_MODEL_COST_MAP", "True")
    logging.basicConfig(level=logging.WARNING, format="%(levelname)s %(name)s: %(message)s")
    logging.getLogger("forecasting_tools.helpers.metaculus_client").setLevel(logging.ERROR)

    try:
        if args.questions:
            records = load_records(args.questions)
            question_set = f"{args.questions} 폴더의 {len(records)}문제"
        else:
            records = fixture_records()
            question_set = FIXTURE_SET_LABEL
        run = run_backtest(records, dryrun_forecaster, mode="dryrun", question_set=question_set)
    except (ValueError, RuntimeError) as error:
        print(f"채점 실행기 멈춤: {error}")
        return 1

    paths = write_outputs(run, args.out)
    print(format_markdown(run))
    print("점수표 파일: " + ", ".join(str(p) for p in paths))
    return 0 if run.ok else 1


if __name__ == "__main__":
    sys.exit(main())
