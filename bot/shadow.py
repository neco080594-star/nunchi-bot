"""그림자 예측 (F087): 제출 없이 지금 봇의 예측만 받아 두기.

    uv run python -m bot.shadow --records <기록 폴더> --summary zero_latest.md --commit <커밋>

제0호 봉인 예측(predictions/2026-12-05-zero.json)은 Metaculus 컵 문제 8개에 낸 기준선이에요.
실전 스위치가 off라 봇은 이 문제들에 예측한 적이 없어서, 마감 전에 봇 예측을 받아 두지 않으면
'감독 대 봇' 비교를 영영 못 해요(마감 뒤에 받으면 미래 엿보기, 9조).

- 문제 번호는 봉인 파일에서 읽기만 해요(파일은 안 바꿔요).
- 진짜 봇(main.py의 build_bot, 같은 모델·설정)으로 예측하되 Metaculus 제출·댓글은 꺼요.
  설정이 켜져 있어도 끄고, 그래도 Metaculus에 무언가 올리려 하면 막고 실패로 적어요.
- 기록 폴더에 이미 기록이 있는 문제는 다시 돌리지 않아요.
- 마감이 지난(또는 열려 있지 않은) 문제는 돌리지 않고 '놓침'으로 적어요.
  돌리는 사이 마감이 지나도 '놓침'이에요(예측 시각이 마감보다 앞서야 해요).
- 마감이 이른 문제부터 한 문제씩 해요. 한 번 실행 비용 상한(bot/config.py)에 닿으면
  남은 문제는 기록 없이 '다음 실행'으로 남겨요. 다음 실행이 이어서 해요.
- 문제마다 기록 두 개: <번호>.json(최종 예측 그대로, 예측 시각, 커밋, 비용)과
  <번호>.md(봇이 실제로 한 추론 그대로).
"""
from __future__ import annotations

import argparse
import asyncio
import json
import logging
import os
import sys
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Callable, Iterator
from urllib.parse import urlparse

ROOT = Path(__file__).resolve().parent.parent
ZERO_FILE = ROOT / "predictions" / "2026-12-05-zero.json"
LIVE_FILE = ROOT / "config" / "live.txt"
RECORD_FORMAT = "nunchi-shadow-v1"
KST = timezone(timedelta(hours=9))

logger = logging.getLogger(__name__)

Fetcher = Callable[[int], object]
Clock = Callable[[], datetime]

_STATUS_LABELS = {
    "forecast": "예측함",
    "missed": "놓침",
    "waiting": "다음 실행 (비용 상한)",
    "failed": "실패",
}
_KIND_LABELS = {
    "binary": "예/아니오",
    "numeric": "숫자",
    "discrete": "단계형",
    "multiple_choice": "객관식",
    "date": "날짜",
}


# ---- 제출 막기 -----------------------------------------------------------------------


class PublishBlocked(RuntimeError):
    """그림자 예측 중에 Metaculus에 무언가 올리려 했어요."""


_READ_METHODS = {"GET", "HEAD", "OPTIONS"}


def _is_metaculus(url: object) -> bool:
    host = (urlparse(str(url)).hostname or "").lower()
    return host == "metaculus.com" or host.endswith(".metaculus.com")


@contextmanager
def block_publishing() -> Iterator[list[str]]:
    """이 안에서는 Metaculus로 가는 쓰기 요청(POST·PUT·PATCH·DELETE)을 막고 목록에 적어요.

    forecasting-tools의 MetaculusClient는 예측·댓글을 requests로 올려요. requests의 모든 요청은
    Session.request를 지나서, 그 한 곳만 지키면 돼요. 읽기(GET)와 다른 곳(AI 회사) 요청은 그대로예요.
    """
    import requests

    attempts: list[str] = []
    real_request = requests.sessions.Session.request

    def guarded_request(self, method, url, *args, **kwargs):
        if str(method).upper() not in _READ_METHODS and _is_metaculus(url):
            attempts.append(f"{str(method).upper()} {url}")
            raise PublishBlocked(f"그림자 예측은 Metaculus에 올리지 않아요: {method} {url}")
        return real_request(self, method, url, *args, **kwargs)

    requests.sessions.Session.request = guarded_request  # type: ignore[method-assign]
    try:
        yield attempts
    finally:
        requests.sessions.Session.request = real_request  # type: ignore[method-assign]


# ---- 문제 목록과 기록 ------------------------------------------------------------------


def zero_post_ids(path: Path = ZERO_FILE) -> list[int]:
    """봉인 파일에 적힌 문제 번호를 적힌 순서대로 읽어요."""
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    ids = [entry.get("id") for entry in data.get("q") or []]
    if not ids or not all(isinstance(i, int) and not isinstance(i, bool) for i in ids):
        raise ValueError(f"{path}에서 문제 번호를 읽지 못했어요: {ids!r}")
    return ids


def load_records(folder: Path) -> dict[int, dict]:
    """기록 폴더의 <번호>.json을 읽어요. 폴더가 없으면 빈 기록이에요."""
    folder = Path(folder)
    records: dict[int, dict] = {}
    if not folder.is_dir():
        return records
    for path in sorted(folder.glob("*.json")):
        rec = json.loads(path.read_text(encoding="utf-8"))
        if rec.get("format") != RECORD_FORMAT or rec.get("status") not in ("forecast", "missed"):
            raise ValueError(f"그림자 예측 기록 모양이 아니에요: {path}")
        records[int(rec["post_id"])] = rec
    return records


def _utc(moment: datetime) -> datetime:
    return moment.replace(tzinfo=timezone.utc) if moment.tzinfo is None else moment.astimezone(timezone.utc)


def _iso(moment: datetime | None) -> str | None:
    return None if moment is None else _utc(moment).isoformat()


def prediction_to_dict(prediction) -> dict:
    """봇의 최종 예측을 그대로(선택지별 확률, 누적 분포 전체) 적어요."""
    from forecasting_tools import NumericDistribution, PredictedOptionList

    if isinstance(prediction, float):
        return {"kind": "binary", "probability": prediction}
    if isinstance(prediction, PredictedOptionList):
        return {
            "kind": "multiple_choice",
            "options": [
                {"name": o.option_name, "probability": o.probability}
                for o in prediction.predicted_options
            ],
        }
    if isinstance(prediction, NumericDistribution):
        # 누적 분포 전체(채점용)와, 사람이 읽기 쉬운 10·20·40·60·80·90% 지점 값을 함께 적어요.
        return {
            "kind": "numeric",
            "cdf": [p.percentile for p in prediction.cdf],
            "cdf_values": [p.value for p in prediction.cdf],
            "percentiles": [
                [p.percentile, p.value] for p in prediction.get_percentiles_at_target_heights()
            ],
        }
    return {"kind": "other", "text": str(prediction)}


def _base_record(question, commit: str, run_started_at: datetime) -> dict:
    return {
        "format": RECORD_FORMAT,
        "post_id": question.id_of_post,
        "question_id": question.id_of_question,
        "type": question.question_type,
        "title": question.question_text,
        "url": question.page_url,
        "close_time": _iso(question.close_time),
        "run_started_at": _iso(run_started_at),
        "commit": commit,
        "status": "missed",
        "forecast_at": None,
        "prediction": None,
        "summary": "",
        "cost_usd": None,
        "minor_errors": 0,
        "note": "",
    }


def _write_record(folder: Path, rec: dict, explanation: str | None = None) -> None:
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"{rec['post_id']}.json"
    path.write_text(json.dumps(rec, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    if explanation is not None:
        (folder / f"{rec['post_id']}.md").write_text(explanation, encoding="utf-8")


# ---- 실행 ----------------------------------------------------------------------------


@dataclass
class ShadowItem:
    post_id: int
    status: str  # forecast, missed, waiting, failed, already
    note: str = ""
    close_time: datetime | None = None


@dataclass
class ShadowRun:
    post_ids: list[int]
    commit: str
    started_at: datetime
    items: list[ShadowItem] = field(default_factory=list)
    cost_usd: float = 0.0
    cost_limit_usd: float = 0.0
    publish_attempts: list[str] = field(default_factory=list)
    bot_publish_flag: bool = False

    @property
    def ok(self) -> bool:
        return (
            not any(i.status == "failed" for i in self.items)
            and not self.publish_attempts
            and not self.bot_publish_flag
        )


def build_shadow_bot(llms):
    """진짜 봇과 같은 설정으로 만들되, 제출·파일 저장·'이미 예측한 문제 건너뛰기'를 꺼요."""
    import main as bot_main

    bot = bot_main.build_bot("metaculus_cup", llms)
    bot.publish_reports_to_metaculus = False
    bot.folder_to_save_reports_to = None
    bot.skip_previously_forecasted_questions = False
    return bot


def _first_cause(error: BaseException) -> BaseException:
    while getattr(error, "exceptions", None):
        error = error.exceptions[0]  # type: ignore[attr-defined]
    return error


def _why(error: BaseException) -> str:
    cause = _first_cause(error)
    return f"{type(cause).__name__}: {' '.join(str(cause).split())[:160]}"


def _is_open(question, now: datetime) -> bool:
    from forecasting_tools.data_models.questions import QuestionState

    return question.state == QuestionState.OPEN and now < _utc(question.close_time)


def run_shadow(
    post_ids: list[int],
    records_dir: Path,
    *,
    fetch: Fetcher,
    llms,
    commit: str = "",
    now: Clock | None = None,
    cost_guard=None,
) -> ShadowRun:
    """기록이 없는 문제만 마감 순으로 제출 없이 예측해서 기록 폴더에 남겨요."""
    from bot import config
    from bot.cost_guard import RunCostGuard, contains_cost_limit
    from bot.dryrun import _short_prediction

    now = now or (lambda: datetime.now(timezone.utc))
    records_dir = Path(records_dir)
    run = ShadowRun(post_ids=list(dict.fromkeys(post_ids)), commit=commit, started_at=_utc(now()))
    done = load_records(records_dir)

    todo = []
    for post_id in run.post_ids:
        if post_id in done:
            run.items.append(ShadowItem(post_id, "already", close_time=_parse(done[post_id]["close_time"])))
            continue
        try:
            question = fetch(post_id)
        except Exception as error:  # 문제 하나를 못 받아도 나머지는 해요
            run.items.append(ShadowItem(post_id, "failed", f"문제 불러오기 실패 ({_why(error)})"))
            continue
        if getattr(question, "id_of_post", None) != post_id or question.close_time is None:
            run.items.append(
                ShadowItem(post_id, "failed", f"다른 문제나 마감 없는 문제가 왔어요 ({getattr(question, 'id_of_post', None)})")
            )
            continue
        if not _is_open(question, _utc(now())):
            rec = _base_record(question, commit, run.started_at)
            rec["note"] = f"돌리기 전에 이미 닫힘 (상태 {question.state.value})"
            _write_record(records_dir, rec)
            run.items.append(ShadowItem(post_id, "missed", rec["note"], _utc(question.close_time)))
            continue
        todo.append(question)

    todo.sort(key=lambda q: _utc(q.close_time))
    guard = cost_guard if cost_guard is not None else RunCostGuard(config.RUN_COST_LIMIT_USD)
    run.cost_limit_usd = guard.limit_usd
    bot = build_shadow_bot(llms)
    bot.cost_guard = guard

    async def forecast_in_order() -> None:
        for question in todo:
            post_id = question.id_of_post
            close_time = _utc(question.close_time)
            # 비용 상한은 봇이 문제를 시작하기 직전에 봐요(main.py _run_individual_question, F093).
            # 상한에 닿았거나 문제당 평균으로 넘을 것 같으면 CostLimitReached.
            (report,) = await bot.forecast_questions([question], return_exceptions=True)
            finished_at = _utc(now())
            if isinstance(report, BaseException):
                if contains_cost_limit(report):
                    run.items.append(ShadowItem(post_id, "waiting", "비용 상한 때문에 시작 안 함", close_time))
                else:
                    run.items.append(ShadowItem(post_id, "failed", _why(report), close_time))
                continue
            rec = _base_record(question, commit, run.started_at)
            rec["cost_usd"] = report.price_estimate
            rec["minor_errors"] = len(report.errors)
            if finished_at >= close_time:
                rec["note"] = f"예측이 마감 뒤에 끝남 ({_iso(finished_at)})"
                _write_record(records_dir, rec)
                run.items.append(ShadowItem(post_id, "missed", rec["note"], close_time))
                continue
            rec.update(
                status="forecast",
                forecast_at=_iso(finished_at),
                prediction=prediction_to_dict(report.prediction),
                summary=_short_prediction(report.prediction),
            )
            _write_record(records_dir, rec, explanation=report.explanation)
            run.items.append(ShadowItem(post_id, "forecast", "", close_time))

    with block_publishing() as attempts, guard:
        try:
            asyncio.run(forecast_in_order())
        finally:
            run.publish_attempts = list(attempts)
            run.cost_usd = guard.spent_usd
            run.bot_publish_flag = bool(bot.publish_reports_to_metaculus)
    return run


def _parse(text: str | None) -> datetime | None:
    return None if not text else _utc(datetime.fromisoformat(text))


# ---- 요약 ----------------------------------------------------------------------------


def _kst(moment: datetime | None, with_utc: bool = False) -> str:
    if moment is None:
        return "-"
    text = _utc(moment).astimezone(KST).strftime("%Y-%m-%d %H:%M")
    if with_utc:
        text += f" KST ({_utc(moment).strftime('%Y-%m-%d %H:%M')} UTC)"
    return text


def _cell(text: str) -> str:
    return " ".join(str(text).split()).replace("|", "/")


def format_summary(run: ShadowRun, records: dict[int, dict], live_value: str) -> str:
    """test-results 가지에 올릴 요약(zero_latest.md). 문제마다 한 줄, 마감 순이에요."""
    by_status: dict[str, int] = {}
    for i in run.items:
        by_status[i.status] = by_status.get(i.status, 0) + 1
    left = [p for p in run.post_ids if p not in records]
    rows = []
    for post_id in run.post_ids:
        rec = records.get(post_id)
        this_run = next((i for i in run.items if i.post_id == post_id), None)
        if rec is not None:
            close_time = _parse(rec["close_time"])
            status = _STATUS_LABELS[rec["status"]]
            kind = _KIND_LABELS.get(rec["type"], rec["type"])
            prediction = rec["summary"] or "-"
            when = _kst(_parse(rec["forecast_at"]))
            cost = "-" if rec["cost_usd"] is None else f"${rec['cost_usd']:.3f}"
            note = rec["note"]
            if this_run is not None and this_run.status == "already":
                note = (note + " · " if note else "") + "앞선 실행에서 기록"
        else:
            close_time = this_run.close_time if this_run else None
            status = _STATUS_LABELS.get(this_run.status, this_run.status) if this_run else "-"
            kind, prediction, when, cost = "-", "-", "-", "-"
            note = this_run.note if this_run else ""
        rows.append((close_time, post_id, kind, status, prediction, when, cost, note))
    far = datetime.max.replace(tzinfo=timezone.utc)
    rows.sort(key=lambda r: (r[0] or far, r[1]))

    if left:
        verdict = f"남은 문제 {len(left)}개 ({', '.join(map(str, left))}): 다음 [zero] 실행이 이어서 해요"
    else:
        verdict = f"{len(run.post_ids)}문제 모두 기록됨 (예측 또는 놓침)"
    counts = ", ".join(
        f"{label} {by_status.get(key, 0)}개"
        for key, label in (
            ("forecast", "예측"),
            ("missed", "놓침"),
            ("waiting", "다음 실행으로 넘김"),
            ("failed", "실패"),
            ("already", "이미 있음"),
        )
    )
    lines = [
        "# 제0호 그림자 예측 (Metaculus에 제출 안 함)",
        "",
        "제0호 봉인 예측(predictions/2026-12-05-zero.json)의 컵 문제마다, 마감 전에 지금 봇이 낸 예측을 모아 둬요(F087).",
        "정답이 나오면 제0호와 같은 식으로 채점해요. 봇의 추론 전문은 zero/<번호>.md에 있어요.",
        "",
        "## 이번 실행",
        "",
        f"- 시작: {_kst(run.started_at, with_utc=True)}",
        f"- 커밋: {run.commit or '-'}",
        f"- 한 줄 판정: {verdict}",
        f"- 이번 실행: {counts}",
        f"- 이번 실행 AI 비용: ${run.cost_usd:.4f} (한 번 상한 ${run.cost_limit_usd:.2f})",
        f"- Metaculus 제출·댓글 시도: {len(run.publish_attempts)}건 (막는 장치 켬, 봇 제출 설정 "
        f"{'켜짐' if run.bot_publish_flag else '꺼짐'})",
        f"- 실전 스위치(config/live.txt): {live_value}",
        "",
        "## 문제별 (마감 순, 시각은 한국 시각)",
        "",
        "| 번호 | 마감 | 유형 | 상태 | 봇 예측 | 예측 시각 | 비용 | 메모 |",
        "| --- | --- | --- | --- | --- | --- | --- | --- |",
    ]
    for close_time, post_id, kind, status, prediction, when, cost, note in rows:
        lines.append(
            f"| [{post_id}](https://www.metaculus.com/questions/{post_id}/) | {_kst(close_time)} | {kind} | "
            f"{status} | {_cell(prediction)} | {when} | {cost} | {_cell(note) or '-'} |"
        )
    for attempt in run.publish_attempts[:5]:
        lines.append(f"\n- 막은 제출 시도: {attempt}")
    return "\n".join(lines) + "\n"


# ---- 명령 ----------------------------------------------------------------------------


def _missing_keys() -> list[str]:
    from bot.llm_setup import has_real_key

    missing = []
    if not has_real_key("METACULUS_TOKEN"):
        missing.append("METACULUS_TOKEN")
    if not any(has_real_key(k) for k in ("ANTHROPIC_API_KEY", "OPENROUTER_API_KEY", "OPENAI_API_KEY")):
        missing.append("AI 키(ANTHROPIC_API_KEY 등)")
    return missing


def _live_value() -> str:
    try:
        return LIVE_FILE.read_text(encoding="utf-8").strip() or "(빈 파일)"
    except OSError:
        return "(파일 없음)"


def _write_failure(path: Path, commit: str, reason: str) -> None:
    path.write_text(
        "# 제0호 그림자 예측 (Metaculus에 제출 안 함)\n\n"
        f"- 시작: {_kst(datetime.now(timezone.utc), with_utc=True)}\n"
        f"- 커밋: {commit or '-'}\n"
        f"- 결과: 돌리지 못함 ({reason})\n",
        encoding="utf-8",
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="제출 없이 제0호 문제에 봇 예측 받아 두기 (F087)")
    parser.add_argument("--records", required=True, help="문제별 기록 폴더 (test-results 가지의 zero/)")
    parser.add_argument("--summary", required=True, help="요약 파일 (zero_latest.md)")
    parser.add_argument("--commit", default=os.environ.get("SHA", ""), help="지금 코드의 커밋")
    parser.add_argument("--ids-file", default=str(ZERO_FILE), help="문제 번호를 읽을 봉인 파일")
    args = parser.parse_args(argv)
    summary_path = Path(args.summary)

    missing = _missing_keys()
    if missing:
        _write_failure(summary_path, args.commit, f"없는 키: {', '.join(missing)}")
        print(f"없는 키: {', '.join(missing)}", file=sys.stderr)
        return 1

    from forecasting_tools import MetaculusClient

    from bot.cost_guard import ensure_prices_known
    from bot.llm_setup import ai_model_names, choose_llms, describe_llms

    llms = choose_llms()
    if llms is not None:
        ensure_prices_known(ai_model_names(llms))
    logger.info(f"눈치봇 모델: {describe_llms(llms)}")
    client = MetaculusClient()
    try:
        run = run_shadow(
            zero_post_ids(Path(args.ids_file)),
            Path(args.records),
            fetch=client.get_question_by_post_id,
            llms=llms,
            commit=args.commit,
        )
    except Exception as error:
        _write_failure(summary_path, args.commit, _why(error))
        raise
    text = format_summary(run, load_records(Path(args.records)), _live_value())
    summary_path.write_text(text, encoding="utf-8")
    print(text)
    return 0 if run.ok else 1


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s - %(name)s - %(levelname)s - %(message)s")
    raise SystemExit(main())
