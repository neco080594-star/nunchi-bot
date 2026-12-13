"""시험 실행 문제 차례 (F098).

까닭: 시험 실행은 비용 상한(1달러) 때문에 한 번에 약 3문제만 해요(문제당 약 0.32달러). 시험 구역 문제는
늘 같은 차례로 와서, F027 뒤 세 번 모두 같은 숫자·객관식·단계형 3문제만 했어요. 대회에서 가장 많은
예/아니오와 날짜형은 예측 흐름이 바뀐 뒤 실제 AI로 한 번도 안 돌았어요.

그래서 시험 실행(설정 COVERAGE_ORDER_BY_MODE)은 받은 문제를 이렇게 다시 줄 세워요.
1. 지난 시험 실행 기록(test-results 가지의 runs/<시각>-<커밋>.md '문제별 요약' 표)에서 문제마다 마지막으로
   해 본 때를 읽어요. 제출함·만듦·예측함·실패는 '해 봄', 건너뜀은 '안 해 봄'이에요.
   때는 파일 이름의 시각(UTC, 결과를 올린 시각)이에요. 묶음 문제는 글 번호 하나로 함께 세요.
2. 유형마다 '그 유형을 마지막으로 해 본 때' = 그 유형 문제들 중 가장 최근 때.
   한 번도 안 해 본 유형이 먼저, 그다음 오래된 유형부터. 같으면 설정 COVERAGE_TYPE_ORDER 차례
   (예/아니오 → 숫자 → 객관식 → 단계형 → 날짜, 모르는 유형은 맨 끝).
3. 한 바퀴에 유형마다 한 문제씩: 그 유형에서 가장 오래 안 해 본 문제(처음인 문제 먼저, 같으면 원래 차례).
   다 돌면 다음 바퀴.
기록을 못 읽으면(폴더 없음 등) 모두 '처음'으로 치고 유형 차례만 써요. 그래도 예/아니오가 맨 앞이에요.
문제 수·문제 내용·예측은 안 바뀌고 차례만 바뀌어요. 실전(대회·컵)은 설정이 꺼져 있어 그대로예요.
"""
from __future__ import annotations

import os
import re
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Mapping, Optional, Sequence

from bot import config

# 봇이 이 폴더에서 지난 시험 실행 기록(runs/*.md)을 읽어요. 시험 실행 워크플로(builder_test.yaml)만 줘요.
ENV_NAME = "PAST_TEST_RUNS_DIR"
LOG_MARK = "🧭 시험 문제 차례 (F098):"

KST = timezone(timedelta(hours=9), "KST")
# builder_test.yaml이 쓰는 이름: runs/<YYYYMMDD-HHMM UTC>-<커밋 7글자>.md (채점·수집·제0호 기록은 앞에 이름이 붙어 안 맞음)
_RUN_FILE = re.compile(r"^(?P<stamp>\d{8}-\d{4})-[0-9a-f]{7,40}\.md$")
# bot/run_report.py가 쓰는 '문제별 요약' 표 한 줄: | [번호](주소) | 유형 | 상태 | …
_ROW = re.compile(r"^\|\s*\[(?P<post>\d+)\]\([^)]*\)\s*\|[^|]*\|\s*(?P<status>[^|]*?)\s*\|")
_TABLE_HEAD = "## 문제별 요약"
_NOT_TRIED = "건너뜀"
_KIND_LABELS = {
    "binary": "예/아니오",
    "numeric": "숫자",
    "discrete": "단계형",
    "multiple_choice": "객관식",
    "date": "날짜",
}


@dataclass
class RunHistory:
    """지난 시험 실행 기록에서 읽은 것: 글 번호 → 마지막으로 해 본 때(UTC)."""

    last_tried: dict[int, datetime] = field(default_factory=dict)
    runs_read: int = 0
    note: str = ""  # 기록이 없을 때 까닭


def parse_run_file(name: str, text: str) -> Optional[tuple[datetime, set[int]]]:
    """시험 실행 기록 파일 하나 → (그 실행 시각, 해 본 글 번호들). 시험 실행 파일이 아니면 None."""
    match = _RUN_FILE.match(name)
    if not match:
        return None
    when = datetime.strptime(match.group("stamp"), "%Y%m%d-%H%M").replace(tzinfo=timezone.utc)
    tried: set[int] = set()
    in_table = False
    for line in text.splitlines():
        if line.startswith("## "):
            in_table = line.startswith(_TABLE_HEAD)
            continue
        if not in_table:
            continue
        row = _ROW.match(line)
        if row and not row.group("status").startswith(_NOT_TRIED):
            tried.add(int(row.group("post")))
    return when, tried


def load_history(folder: Optional[str | Path]) -> RunHistory:
    """폴더 속 시험 실행 기록을 모두 읽어 글 번호마다 가장 최근에 해 본 때를 모아요. 못 읽어도 오류 없음."""
    if not folder:
        return RunHistory(note="기록 폴더를 안 받음")
    path = Path(folder)
    if not path.is_dir():
        return RunHistory(note=f"기록 폴더 없음: {path}")
    history = RunHistory()
    for file in sorted(path.iterdir()):
        if not file.is_file():
            continue
        try:
            text = file.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        parsed = parse_run_file(file.name, text)
        if parsed is None:
            continue
        when, tried = parsed
        history.runs_read += 1
        for post_id in tried:
            if post_id not in history.last_tried or history.last_tried[post_id] < when:
                history.last_tried[post_id] = when
    if history.runs_read == 0:
        history.note = "기록 폴더에 시험 실행 기록이 없음"
    return history


def load_history_from_env(env: Optional[Mapping[str, str]] = None) -> RunHistory:
    env = os.environ if env is None else env
    return load_history((env.get(ENV_NAME) or "").strip() or None)


def _kind(question) -> str:
    return getattr(question, "question_type", None) or "unknown"


def order_for_coverage(
    questions: Sequence,
    last_tried: Mapping[int, datetime],
    type_order: Optional[Sequence[str]] = None,
) -> list:
    """오래 안 해 본 유형부터, 한 바퀴에 유형마다 한 문제씩 줄 세워요. 같은 문제 객체를 그대로 돌려줘요."""
    type_order = tuple(config.COVERAGE_TYPE_ORDER if type_order is None else type_order)

    def when(question) -> Optional[datetime]:
        return last_tried.get(getattr(question, "id_of_post", None))

    groups: dict[str, list[tuple[int, object]]] = {}
    for index, question in enumerate(questions):
        groups.setdefault(_kind(question), []).append((index, question))

    def question_key(item: tuple[int, object]):
        index, question = item
        moment = when(question)
        return (moment is not None, moment or datetime.min.replace(tzinfo=timezone.utc), index)

    for members in groups.values():
        members.sort(key=question_key)

    def kind_key(kind: str):
        moments = [m for _, q in groups[kind] if (m := when(q)) is not None]
        latest = max(moments) if moments else None
        rank = type_order.index(kind) if kind in type_order else len(type_order)
        first_index = min(index for index, _ in groups[kind])
        return (latest is not None, latest or datetime.min.replace(tzinfo=timezone.utc), rank, first_index)

    kinds = sorted(groups, key=kind_key)
    ordered: list = []
    rounds = max((len(members) for members in groups.values()), default=0)
    for round_number in range(rounds):
        for kind in kinds:
            if round_number < len(groups[kind]):
                ordered.append(groups[kind][round_number][1])
    return ordered


def describe_order(ordered: Sequence, history: RunHistory) -> str:
    """로그 한 줄: 어디서 읽었는지와 새 차례(번호 유형(마지막으로 해 본 때, 한국 시각))."""
    if history.runs_read:
        source = f"지난 시험 실행 기록 {history.runs_read}개"
    else:
        source = f"지난 기록 없음 ({history.note or '까닭 모름'}) · 유형 차례만 씀"
    parts = []
    for question in ordered:
        kind = _kind(question)
        moment = history.last_tried.get(getattr(question, "id_of_post", None))
        stamp = moment.astimezone(KST).strftime("%m-%d %H:%M") if moment else "처음"
        parts.append(f"{getattr(question, 'id_of_post', '?')} {_KIND_LABELS.get(kind, kind)}({stamp})")
    return f"{LOG_MARK} {source} · " + (" → ".join(parts) if parts else "문제 없음")
