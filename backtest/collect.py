"""해결된 Metaculus 문제 모으기 (F011).

    uv run python -m backtest.collect --count 5

Metaculus 글 목록 API에서 이미 해결된 문제(예/아니오, 숫자, 단계형, 객관식)를 최근 해결 순으로 받아
backtest/questions/<글 번호>.json 에 하나씩 저장해요. 파일 하나에 들어가는 것:

- post: 봇에게 줄 문제 원문(API 글 묶음 그대로). 단, 정답·해결 시각·모두의 예측은 비워요.
  진짜 봇과 같은 길(DataOrganizer.get_question_from_post_json)로 문제 객체가 돼요.
- resolution: 정답 (채점할 때만 봐요. 봇에게 주지 않아요)
- open_time, close_time(마감), resolve_time(해결): 미래 엿보기를 막을 기준 날짜

주의: Metaculus는 로그인하지 않은 요청에는 해결된 문제의 본문, 해결 기준, 세부 조건, 정답을
비워서 줘요. 봇 계정 토큰으로 받은 목록도 비어 왔어요(2026-12-07). 그래서 목록에서 비어 온 글은
공식 성적 리뷰 도구처럼 글 하나 주소(/api/posts/<번호>/)로 몇 번 더 받아 봐요. 그래도 비어 있으면
저장하지 않고 '숨겨짐'으로 세요.
같은 까닭으로, 모은 파일은 공개 저장소에 올리지 않아요(.gitignore). 화면 출력과 요약 파일에도
제목·번호·날짜·글자 수만 적고, 본문과 정답 값은 적지 않아요.
"""
from __future__ import annotations

import argparse
import copy
import json
import math
import os
import sys
import time
from collections import Counter
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Callable

import requests

API_URL = "https://www.metaculus.com/api/posts/"
QUESTION_URL = "https://www.metaculus.com/questions/{post_id}/"
DEFAULT_OUT_DIR = Path(__file__).resolve().parent / "questions"
FORMAT = "nunchi-backtest-question/1"

# 대회에 나오고 우리가 채점하는 유형 4가지 (설계서 4장)
TYPES: tuple[str, ...] = ("binary", "numeric", "discrete", "multiple_choice")

# 저장 파일의 맨 위 칸. 전부 비어 있으면 안 돼요.
RECORD_FIELDS: tuple[str, ...] = (
    "format", "post_id", "question_id", "type", "title", "url",
    "open_time", "close_time", "resolve_time", "resolution", "collected_at", "post",
)

# 건너뛴 까닭 (요약에 세어서 적어요)
SKIP_GROUP = "묶음·조건부 문제"
SKIP_TYPE = "채점 안 하는 유형"
SKIP_NOT_RESOLVED = "아직 해결 안 됨"
SKIP_UNSCORABLE = "취소·애매로 해결(채점 불가)"
SKIP_HIDDEN = "본문·정답이 숨겨짐(토큰 필요)"
SKIP_MISSING = "칸 빠짐"
SKIP_BAD_ANSWER = "정답 모양이 이상함"
SKIP_UNREADABLE = "봇이 못 읽음"

# 봇에게 줄 원문에서 빼는 칸: 마감 뒤에 생기거나 답을 알려 줄 수 있는 것
DROP_FROM_QUESTION = ("aggregations", "my_forecasts")
DROP_FROM_POST = ("key_factors",)

# 목록에서 비어 온 글을 글 하나 주소로 다시 받는 횟수 상한 (계속 비어 오면 더 묻지 않아요)
MAX_DETAIL_TRIES = 5

PageFetcher = Callable[[int, int], dict]
PostFetcher = Callable[[int], dict]


@dataclass
class CollectResult:
    saved: list[dict] = field(default_factory=list)
    skipped: Counter = field(default_factory=Counter)
    scanned: int = 0
    pages: int = 0
    detail_tries: int = 0
    detail_filled: int = 0
    hidden_permissions: Counter = field(default_factory=Counter)


def _get_json(url: str, params, token: str | None, timeout: int) -> dict:
    """GET 한 번. 토큰은 머리글로만 보내요(주소에 넣지 않아요). 바쁘면(429, 5xx) 두 번 더 해요."""
    headers = {"Accept-Language": "en"}
    if token:
        headers["Authorization"] = f"Token {token}"
    attempts = 3
    for attempt in range(attempts):
        response = requests.get(url, params=params, headers=headers, timeout=timeout)
        busy = response.status_code == 429 or response.status_code >= 500
        if busy and attempt < attempts - 1:
            time.sleep(10 * (attempt + 1))
            continue
        response.raise_for_status()
        return response.json()
    raise RuntimeError("unreachable")


def fetch_page_from_api(offset: int, limit: int, token: str | None, timeout: int = 30) -> dict:
    """해결된 문제 목록 한 쪽을 받아요."""
    params: list[tuple[str, object]] = [
        ("statuses", "resolved"),
        ("order_by", "-actual_resolve_time"),
        ("with_cp", "false"),
        ("limit", limit),
        ("offset", offset),
    ] + [("forecast_type", kind) for kind in TYPES]
    return _get_json(API_URL, params, token, timeout)


def fetch_post_from_api(post_id: int, token: str | None, timeout: int = 30) -> dict:
    """글 하나를 받아요 (/api/posts/<번호>/). 공식 성적 리뷰 도구가 해결된 문제를 받는 길이에요."""
    return _get_json(f"{API_URL}{int(post_id)}/", None, token, timeout)


def _blank(value) -> bool:
    return value is None or (isinstance(value, str) and not value.strip())


def _is_number(text: str) -> bool:
    try:
        return math.isfinite(float(text))
    except (TypeError, ValueError):
        return False


def check_post(post: dict) -> str | None:
    """저장해도 되는 문제면 None, 아니면 건너뛸 까닭을 돌려줘요."""
    question = post.get("question")
    if not isinstance(question, dict):
        return SKIP_GROUP
    kind = question.get("type")
    if kind not in TYPES:
        return SKIP_TYPE
    if question.get("status") != "resolved":
        return SKIP_NOT_RESOLVED
    hidden_keys = ("description", "resolution_criteria", "fine_print", "resolution")
    if all(question.get(key) is None for key in hidden_keys):
        return SKIP_HIDDEN
    for key in ("title", "description", "resolution_criteria"):
        if _blank(question.get(key)):
            return f"{SKIP_MISSING}: {key}"
    if not isinstance(question.get("fine_print"), str):  # 세부 조건은 빈 글이어도 돼요
        return f"{SKIP_MISSING}: fine_print"
    for key in ("open_time", "actual_resolve_time"):
        if _blank(question.get(key)):
            return f"{SKIP_MISSING}: {key}"
    if _blank(question.get("actual_close_time")) and _blank(question.get("scheduled_close_time")):
        return f"{SKIP_MISSING}: close_time"
    if kind in ("numeric", "discrete"):
        scaling = question.get("scaling") or {}
        for key in ("range_min", "range_max"):
            if scaling.get(key) is None:
                return f"{SKIP_MISSING}: scaling.{key}"
    if kind == "multiple_choice" and not question.get("options"):
        return f"{SKIP_MISSING}: options"

    answer = question.get("resolution")
    if answer in ("annulled", "ambiguous"):
        return SKIP_UNSCORABLE
    if not isinstance(answer, str) or not answer.strip():
        return SKIP_BAD_ANSWER
    if kind == "binary" and answer not in ("yes", "no"):
        return SKIP_BAD_ANSWER
    if kind == "multiple_choice" and answer not in question["options"]:
        return SKIP_BAD_ANSWER
    if kind in ("numeric", "discrete") and not (
        answer in ("above_upper_bound", "below_lower_bound") or _is_number(answer)
    ):
        return SKIP_BAD_ANSWER
    return None


def blind_post(post: dict) -> dict:
    """봇에게 줄 원문을 만들어요. 정답과 해결 소식을 지운 복사본이에요(원본은 그대로)."""
    blinded = copy.deepcopy(post)
    question = blinded["question"]
    for key in DROP_FROM_QUESTION:
        question.pop(key, None)
    for key in DROP_FROM_POST:
        blinded.pop(key, None)
    for target in (blinded, question):
        target["status"] = "closed"
        target["actual_resolve_time"] = None
    question["resolution"] = None
    question["resolution_set_time"] = None
    blinded["resolved"] = False
    return blinded


def make_record(post: dict, collected_at: str) -> dict:
    question = post["question"]
    return {
        "format": FORMAT,
        "post_id": post["id"],
        "question_id": question["id"],
        "type": question["type"],
        "title": question["title"],
        "url": QUESTION_URL.format(post_id=post["id"]),
        "open_time": question["open_time"],
        "close_time": question.get("actual_close_time") or question["scheduled_close_time"],
        "resolve_time": question["actual_resolve_time"],
        "resolution": question["resolution"],
        "collected_at": collected_at,
        "post": blind_post(post),
    }


def _bot_can_read(record: dict) -> bool:
    """진짜 봇과 같은 길로 문제 객체가 되는지, 그 객체에 정답이 없는지 봐요."""
    from forecasting_tools.data_models.data_organizer import DataOrganizer

    try:
        q = DataOrganizer.get_question_from_post_json(record["post"])
    except Exception:
        return False
    return q.resolution_string is None and q.question_text == record["title"]


def collect(
    count: int,
    out_dir: Path,
    fetch_page: PageFetcher,
    *,
    page_size: int = 50,
    max_pages: int = 10,
    now: datetime | None = None,
    fetch_post: PostFetcher | None = None,
    max_detail_tries: int = MAX_DETAIL_TRIES,
) -> CollectResult:
    """해결된 문제를 count개 모을 때까지 쪽을 넘기며 받아 out_dir에 저장해요.

    fetch_post가 있으면, 목록에서 비어 온 글을 글 하나 주소로 다시 받아 봐요(최대 max_detail_tries번).
    """
    collected_at = (now or datetime.now(timezone.utc)).strftime("%Y-%m-%dT%H:%M:%SZ")
    result = CollectResult()
    seen: set[int] = set()
    out_dir = Path(out_dir)
    for page in range(max_pages):
        data = fetch_page(page * page_size, page_size)
        result.pages += 1
        posts = data.get("results") or []
        for post in posts:
            post_id = post.get("id")
            if post_id in seen:
                continue
            seen.add(post_id)
            result.scanned += 1
            reason = check_post(post)
            if reason == SKIP_HIDDEN and fetch_post and result.detail_tries < max_detail_tries:
                result.detail_tries += 1
                detail = fetch_post(post_id)
                if isinstance(detail, dict) and detail.get("id") == post_id:
                    detail_reason = check_post(detail)
                    if detail_reason != SKIP_HIDDEN:
                        result.detail_filled += 1
                        post, reason = detail, detail_reason
            if reason == SKIP_HIDDEN:
                result.hidden_permissions[str(post.get("user_permission"))] += 1
            record = None
            if reason is None:
                record = make_record(post, collected_at)
                if not _bot_can_read(record):
                    reason = SKIP_UNREADABLE
            if reason is not None:
                result.skipped[reason] += 1
                continue
            out_dir.mkdir(parents=True, exist_ok=True)
            path = out_dir / f"{post_id}.json"
            path.write_text(json.dumps(record, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
            result.saved.append(record)
            print(f"저장: {post_id} {record['type']} 마감 {record['close_time'][:10]} "
                  f"해결 {record['resolve_time'][:10]} {record['title'][:70]}")
            if len(result.saved) >= count:
                return result
        if not posts or not data.get("next"):
            break
    return result


def explain(result: CollectResult, token_present: bool) -> str:
    """사람이 읽을 한 줄 판정."""
    lines = [f"저장 {len(result.saved)}개, 훑은 글 {result.scanned}개, 받은 쪽 {result.pages}개"]
    for reason, n in sorted(result.skipped.items()):
        lines.append(f"건너뜀 - {reason}: {n}개")
    if result.detail_tries:
        lines.append(
            f"목록에서 비어 온 글을 글 하나 주소로 하나씩 다시 받기: {result.detail_tries}번 시도, "
            f"{result.detail_filled}번 채워짐"
        )
    if result.hidden_permissions:
        marks = ", ".join(f"{k} {n}개" for k, n in sorted(result.hidden_permissions.items()))
        lines.append(f"숨겨진 글의 권한 표시(user_permission): {marks}")
    if result.skipped.get(SKIP_HIDDEN):
        if token_present:
            lines.append(
                "참고: 토큰이 있는데도 본문·정답이 비어 왔어요. 이 계정으로는 해결된 문제 내용을 "
                "받을 수 없는 것 같아요. BLOCKED.md를 봐요."
            )
        else:
            lines.append(
                "참고: 토큰이 없어서 본문·정답이 비어 왔어요. Metaculus는 로그인 안 한 요청에 해결된 "
                "문제 내용을 숨겨요. METACULUS_TOKEN을 넣고(GitHub Actions) 다시 돌려요."
            )
    return "\n".join(lines)


def write_summary(path: Path, result: CollectResult, count: int, token_present: bool,
                  started: datetime) -> None:
    """test-results 가지에 올릴 요약. 공개되니까 본문과 정답 값은 적지 않아요."""
    kst = timezone(timedelta(hours=9))
    sha = os.environ.get("GITHUB_SHA", "")
    lines = [
        "# 과거 문제 수집 결과",
        "",
        f"- 실행 시작: {started.astimezone(kst):%Y-%m-%d %H:%M} KST ({started:%Y-%m-%d %H:%M} UTC)",
        f"- 커밋: {sha or '알 수 없음'}",
        f"- METACULUS_TOKEN: {'있음' if token_present else '없음'}",
        f"- 부탁: {count}개",
        f"- 저장: {len(result.saved)}개",
        f"- 판정: {'성공' if len(result.saved) >= count else '모자람'}",
        "",
        "## 까닭과 숫자",
        "",
        *[f"- {line}" for line in explain(result, token_present).splitlines()],
        "",
        "## 저장한 문제",
        "",
        "본문과 정답 값은 공개 저장소라 적지 않아요. 글자 수와 '정답 있음'으로 칸이 찼는지만 보여요.",
        "",
        "| 글 번호 | 유형 | 열림(UTC) | 마감(UTC) | 해결(UTC) | 배경 글자 | 해결 기준 글자 | 세부 조건 글자 | 정답 | 제목 |",
        "| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |",
    ]
    for record in result.saved:
        q = record["post"]["question"]
        title = record["title"].replace("|", "/")[:80]
        lines.append(
            f"| {record['post_id']} | {record['type']} | {record['open_time'][:16]} | "
            f"{record['close_time'][:16]} | {record['resolve_time'][:16]} | "
            f"{len(q['description'])} | {len(q['resolution_criteria'])} | {len(q['fine_print'])} | "
            f"{'있음' if record['resolution'] else '없음'} | {title} |"
        )
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    Path(path).write_text("\n".join(lines) + "\n", encoding="utf-8")


def _count(text: str) -> int:
    value = int(text)
    if not 1 <= value <= 500:
        raise argparse.ArgumentTypeError("1~500 사이로 적어요")
    return value


def main(argv: list[str] | None = None,
         fetch: Callable[[int, int, str | None], dict] = fetch_page_from_api,
         fetch_post: Callable[[int, str | None], dict] = fetch_post_from_api) -> int:
    parser = argparse.ArgumentParser(description="해결된 Metaculus 문제를 backtest/questions/에 모아요")
    parser.add_argument("--count", type=_count, default=5, help="모을 문제 수 (기본 5)")
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT_DIR, help="저장 폴더")
    parser.add_argument("--summary", type=Path, default=None, help="요약 파일(마크다운) 경로")
    args = parser.parse_args(argv)

    started = datetime.now(timezone.utc)
    token = os.environ.get("METACULUS_TOKEN") or None
    page_size = min(100, max(20, args.count * 2))
    max_pages = max(5, math.ceil(args.count * 4 / page_size))
    result = collect(
        count=args.count,
        out_dir=args.out,
        fetch_page=lambda offset, limit: fetch(offset, limit, token),
        fetch_post=lambda post_id: fetch_post(post_id, token),
        page_size=page_size,
        max_pages=max_pages,
        now=started,
    )
    print(explain(result, token_present=token is not None))
    if args.summary:
        write_summary(args.summary, result, args.count, token is not None, started)
    return 0 if len(result.saved) >= args.count else 1


if __name__ == "__main__":
    sys.exit(main())
