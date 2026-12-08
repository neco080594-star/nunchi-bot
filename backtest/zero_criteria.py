"""제0호 8문제 판정 근거 (F089).

    uv run python -m backtest.zero_criteria               # 검사만 (빠진 것, 정답 칸, 표 맞춤)
    uv run python -m backtest.zero_criteria --write-md    # 읽기 쉬운 표 다시 만들기
    uv run python -m backtest.zero_criteria --check-live  # Metaculus 공개 정보와 맞춰 보기

왜 있나: Metaculus는 마감된 문제의 해결 기준·세부 조건을 로그인 없이 비워서 주고, 해결된 문제의
정답도 비워서 줘요(BLOCKED 질문 3). 그래서 제0호 8문제가 마감되기 전에 '무엇으로 정답을
가리는지'를 우리 말로 요약해 predictions/zero_criteria.json에 남겨요. 제0호 대 봇 채점(F090)이
여기 정답 칸을 읽어요.

규칙
- 원문 문단을 옮기지 않아요(이 저장소는 공개, 질문 2). 주소와 선택지 이름을 빼고 원문과
  40글자 넘게 그대로 겹치는 줄은 --check-live가 잡아요.
- 요약은 그 문제 마감 전에 커밋하고 마감 뒤에는 고치지 않아요(9조). 늦으면 missed=true.
- 정답 칸(answer, answer_source, answer_checked)은 해결 예정 시각이 지난 뒤, 공개 출처로
  확인한 것만 세 칸 함께 채워요. 정답 꼴: 객관식은 선택지 이름 그대로, 예/아니오는
  '예'·'아니오', 단계형은 정수, 어느 유형이든 취소면 '무효'.
- 이 파일은 표준 라이브러리만 써요.
"""
from __future__ import annotations

import argparse
import difflib
import html
import json
import re
import sys
import urllib.request
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Callable

ROOT = Path(__file__).resolve().parent.parent
CRITERIA_FILE = ROOT / "predictions" / "zero_criteria.json"
CRITERIA_MD = ROOT / "predictions" / "zero_criteria.md"
ZERO_FILE = ROOT / "predictions" / "2026-12-05-zero.json"
FORMAT = "nunchi-zero-criteria-v1"
KST = timezone(timedelta(hours=9))
MAX_OVERLAP = 40  # 주소·선택지 이름을 빼고 원문과 그대로 겹쳐도 되는 최대 글자 수
API_URL = "https://www.metaculus.com/api/posts/{}/"

TYPES = ("multiple_choice", "discrete", "binary")
TYPE_LABELS = {"multiple_choice": "객관식", "discrete": "단계형", "binary": "예/아니오"}
ANSWER_KEYS = ("answer", "answer_source", "answer_checked")
VOID = "무효"
BINARY_ANSWERS = ("예", "아니오")
_SEP = "￿"  # 주소·선택지 이름을 지운 자리. 원문에 없는 글자라 겹침이 여기서 끊겨요.
# 이보다 짧은 선택지 이름('4' 같은)은 지우지 않아요. 짧아서 40글자를 못 넘기고,
# 지우면 숫자마다 줄이 끊겨 검사가 느슨해져요.
_MIN_STRIP = 5

Fetch = Callable[[int], dict]


# ---- 읽기 ----------------------------------------------------------------------------


def load(path: Path = CRITERIA_FILE) -> dict:
    return json.loads(Path(path).read_text(encoding="utf-8"))


def parse_time(value) -> datetime:
    """시간대가 붙은 ISO 시각만 받아요. 시간대가 없으면 한국인지 UTC인지 몰라서 오류예요."""
    if not isinstance(value, str) or not value:
        raise ValueError(f"시각이 아니에요: {value!r}")
    text = value[:-1] + "+00:00" if value.endswith("Z") else value
    moment = datetime.fromisoformat(text)
    if moment.tzinfo is None:
        raise ValueError(f"시간대가 없어요: {value!r}")
    return moment


def sealed_ids(path: Path = ZERO_FILE) -> list[int]:
    return [q["id"] for q in json.loads(Path(path).read_text(encoding="utf-8"))["q"]]


def summary_fields(q: dict) -> dict:
    """정답 칸을 뺀 나머지(마감 뒤에 바뀌면 안 되는 부분)."""
    return {k: v for k, v in q.items() if k not in ANSWER_KEYS}


def summary_view(data: dict) -> dict:
    return {q.get("id"): summary_fields(q) for q in data.get("questions", [])}


def summary_lines(q: dict) -> list[str]:
    """우리가 쓴 글 줄(제목, 무엇을 세나, 경계·취소). 원문 겹침 검사 대상이에요."""
    lines = [q["title_ko"]] if isinstance(q.get("title_ko"), str) else []
    for key in ("what", "edge"):
        lines += [x for x in q.get(key) or [] if isinstance(x, str)]
    return lines


# ---- 검사 ----------------------------------------------------------------------------


def _is_url(value) -> bool:
    return isinstance(value, str) and re.fullmatch(r"https?://\S+", value) is not None


def _text_list(value) -> bool:
    return isinstance(value, list) and bool(value) and all(isinstance(x, str) and x.strip() for x in value)


def validate(data: dict, now: datetime | None = None, expected_ids=None) -> list[str]:
    """문제 목록을 돌려줘요. 빈 목록이면 통과예요."""
    now = now or datetime.now(timezone.utc)
    problems: list[str] = []
    if data.get("format") != FORMAT:
        problems.append(f"format이 {FORMAT}가 아니에요: {data.get('format')!r}")
    questions = data.get("questions")
    if not isinstance(questions, list) or not questions:
        return problems + ["questions가 비어 있어요"]

    seen: set = set()
    for q in questions:
        qid = q.get("id")
        if qid in seen:
            problems.append(f"번호 {qid}가 두 번 있어요")
        seen.add(qid)
        problems += [f"{qid}: {p}" for p in _question_problems(q, now)]

    expected = sealed_ids() if expected_ids is None else list(expected_ids)
    problems += [f"번호 {i}가 빠졌어요(제0호 문제)" for i in expected if i not in seen]
    problems += [f"번호 {i}는 제0호 문제가 아니에요" for i in seen if i not in expected]
    return problems


def _question_problems(q: dict, now: datetime) -> list[str]:
    out: list[str] = []
    if not isinstance(q.get("id"), int):
        out.append("id가 정수가 아니에요")
    if not (isinstance(q.get("title_ko"), str) and q["title_ko"].strip()):
        out.append("title_ko가 비어 있어요")
    if not _is_url(q.get("url")):
        out.append("url이 주소가 아니에요")
    if not (isinstance(q.get("sources"), list) and q["sources"] and all(_is_url(s) for s in q["sources"])):
        out.append("sources(해결 출처 주소)가 비었거나 주소가 아닌 것이 있어요")
    for key in ("what", "edge"):
        if not _text_list(q.get(key)):
            out.append(f"{key}가 비어 있어요")
    if not isinstance(q.get("missed", False), bool):
        out.append("missed는 true/false예요")

    close = resolve = None
    for key in ("close", "resolve"):
        try:
            moment = parse_time(q.get(key))
        except (ValueError, TypeError) as err:
            out.append(f"{key} 시각을 못 읽어요({err})")
            continue
        if key == "close":
            close = moment
        else:
            resolve = moment
    if close and resolve and resolve < close:
        out.append("resolve(해결 예정)가 close(마감)보다 앞서요")

    qtype = q.get("type")
    if qtype not in TYPES:
        out.append(f"type이 {TYPES} 가운데 하나가 아니에요: {qtype!r}")
    out += _shape_problems(q, qtype)
    out += _answer_problems(q, qtype, resolve, now)
    return out


def _shape_problems(q: dict, qtype) -> list[str]:
    out: list[str] = []
    options, rng = q.get("options"), q.get("range")
    if qtype == "multiple_choice":
        if not (isinstance(options, list) and len(options) >= 2 and all(isinstance(o, str) and o for o in options)):
            out.append("options(선택지)가 2개 이상 있어야 해요")
        elif len(set(options)) != len(options):
            out.append("options에 같은 이름이 두 번 있어요")
    elif "options" in q:
        out.append("객관식이 아닌데 options가 있어요")
    if qtype == "discrete":
        ok = (
            isinstance(rng, dict)
            and all(isinstance(rng.get(k), int) and not isinstance(rng.get(k), bool) for k in ("min", "max"))
            and all(isinstance(rng.get(k), bool) for k in ("open_lower", "open_upper"))
        )
        if not ok:
            out.append("range(min, max 정수와 open_lower, open_upper)가 있어야 해요")
        elif rng["min"] >= rng["max"]:
            out.append("range의 min이 max보다 작아야 해요")
    elif "range" in q:
        out.append("단계형이 아닌데 range가 있어요")
    return out


def _answer_problems(q: dict, qtype, resolve: datetime | None, now: datetime) -> list[str]:
    values = [q.get(k) for k in ANSWER_KEYS]
    if all(v is None for v in values):
        return []
    if any(v is None for v in values):
        return ["정답 칸은 answer, answer_source, answer_checked를 함께 채워요"]
    out: list[str] = []
    answer = q["answer"]
    if resolve is not None and now < resolve:
        out.append(f"해결 예정 시각({_kst(resolve)}) 전에는 정답을 적지 않아요")
    if not _is_url(q["answer_source"]):
        out.append("answer_source는 확인한 공개 출처 주소예요")
    try:
        checked = date.fromisoformat(q["answer_checked"])
    except (TypeError, ValueError):
        out.append("answer_checked는 YYYY-MM-DD 날짜예요")
    else:
        if resolve is not None and checked < resolve.astimezone(KST).date():
            out.append("answer_checked가 해결 예정 날짜보다 앞서요")
    if answer == VOID:
        return out
    if qtype == "multiple_choice" and answer not in (q.get("options") or []):
        out.append(f"정답 {answer!r}가 선택지에 없어요")
    elif qtype == "binary" and answer not in BINARY_ANSWERS:
        out.append(f"예/아니오 정답은 {BINARY_ANSWERS} 또는 '{VOID}'예요: {answer!r}")
    elif qtype == "discrete":
        rng = q.get("range") or {}
        if not isinstance(answer, int) or isinstance(answer, bool):
            out.append(f"단계형 정답은 정수예요: {answer!r}")
        elif (answer < rng.get("min", answer) and not rng.get("open_lower")) or (
            answer > rng.get("max", answer) and not rng.get("open_upper")
        ):
            out.append(f"정답 {answer}가 닫힌 범위 밖이에요")
    return out


# ---- 원문 겹침 -----------------------------------------------------------------------


def _clean(text: str) -> str:
    text = re.sub(r"\[([^\]]*)\]\([^)]*\)", r"\1", text)  # [글](주소) → 글
    text = re.sub(r"https?://\S+", _SEP, text)
    text = html.unescape(text).replace("\\", "").replace("*", "").replace("`", "")
    return text


def strip_allowed(line: str, allowed) -> str:
    """주소와 (5글자 이상) 선택지 이름을 끊는 자리로 바꿔요."""
    text = _clean(line)
    for name in sorted((a for a in allowed if len(a) >= _MIN_STRIP), key=len, reverse=True):
        text = re.sub(re.escape(name), _SEP, text, flags=re.IGNORECASE)
    return text


def _norm(text: str) -> str:
    return re.sub(r"\s+", " ", text.lower())


def longest_overlap(line: str, original: str, allowed) -> int:
    """요약 한 줄과 원문이 그대로(대소문자·띄어쓰기 무시) 겹치는 가장 긴 글자 수."""
    source = _norm(_clean(original))
    best = 0
    for piece in _norm(strip_allowed(line, allowed)).split(_SEP):
        if not piece:
            continue
        match = difflib.SequenceMatcher(None, piece, source, autojunk=False).find_longest_match(
            0, len(piece), 0, len(source)
        )
        best = max(best, match.size)
    return best


def longest_ascii_run(text: str) -> int:
    """영어(ASCII) 글자가 끊기지 않고 이어지는 가장 긴 길이. 원문이 영어라 겹침의 위 한계예요."""
    return max((len(m) for m in re.findall(r"[\x00-\x7f]+", text)), default=0)


def overlap_problems(q: dict, original: str) -> list[str]:
    allowed = q.get("options") or []
    out = []
    for line in summary_lines(q):
        size = longest_overlap(line, original, allowed)
        if size > MAX_OVERLAP:
            out.append(f"{q.get('id')}: 원문과 {size}글자 겹침(> {MAX_OVERLAP}): {line[:60]}")
    return out


# ---- Metaculus 공개 정보와 맞춰 보기 ----------------------------------------------------


def fetch_public(post_id: int) -> dict:
    """로그인 없이 공개 API를 읽어요(토큰 안 씀, 쓰기 없음)."""
    req = urllib.request.Request(API_URL.format(post_id), headers={"User-Agent": "nunchi-bot zero-criteria check"})
    with urllib.request.urlopen(req, timeout=30) as resp:
        return json.loads(resp.read().decode("utf-8"))


def check_live(data: dict, fetch: Fetch = fetch_public) -> tuple[list[str], list[str]]:
    """(문제 목록, 참고 목록). 유형·선택지·범위·마감·해결 예정 시각과 원문 겹침을 봐요."""
    problems: list[str] = []
    notes: list[str] = []
    for q in data.get("questions", []):
        qid = q.get("id")
        try:
            question = fetch(qid)["question"]
        except Exception as err:  # noqa: BLE001 - 어떤 실패든 적고 다음 문제로
            problems.append(f"{qid}: 공개 정보를 못 읽었어요({err})")
            continue
        if question.get("type") != q.get("type"):
            problems.append(f"{qid}: type이 달라요(우리 {q.get('type')}, Metaculus {question.get('type')})")
        if q.get("type") == "multiple_choice" and question.get("options") != q.get("options"):
            problems.append(f"{qid}: options가 달라요(우리 {q.get('options')}, Metaculus {question.get('options')})")
        if q.get("type") == "discrete":
            sc = question.get("scaling") or {}
            theirs = {"min": sc.get("nominal_min"), "max": sc.get("nominal_max"),
                      "open_lower": sc.get("open_lower_bound"), "open_upper": sc.get("open_upper_bound")}
            if theirs != q.get("range"):
                problems.append(f"{qid}: range가 달라요(우리 {q.get('range')}, Metaculus {theirs})")
        for ours, theirs in (("close", "scheduled_close_time"), ("resolve", "scheduled_resolve_time")):
            try:
                same = parse_time(q.get(ours)) == parse_time(question.get(theirs))
            except (ValueError, TypeError):
                same = False
            if not same:
                problems.append(f"{qid}: {ours} 시각이 달라요(우리 {q.get(ours)}, Metaculus {question.get(theirs)})")
        original = "\n".join(x for x in (question.get("resolution_criteria"), question.get("fine_print")) if x)
        if not original.strip():
            notes.append(f"{qid}: 원문이 비어 와서 겹침 검사를 못 했어요(상태 {question.get('status')})")
        else:
            problems += overlap_problems(q, original)
    return problems, notes


# ---- 읽기 쉬운 표 ---------------------------------------------------------------------


def _kst(moment: datetime) -> str:
    return moment.astimezone(KST).strftime("%Y-%m-%d %H:%M")


def _answer_cell(q: dict) -> str:
    if q.get("answer") is None:
        return "(비어 있음)"
    return str(q["answer"])


def render_md(data: dict) -> str:
    rows = []
    for q in data["questions"]:
        mark = " (놓침)" if q.get("missed") else ""
        rows.append(
            f"| [{q['id']}]({q['url']}) | {q['title_ko']}{mark} | {_kst(parse_time(q['close']))[5:]} | "
            f"{_kst(parse_time(q['resolve']))[5:]} | {_answer_cell(q)} |"
        )
    read_at = data.get("read_at")
    lines = [
        "# 제0호 8문제 판정 근거 (F089)",
        "",
        "> 이 파일은 `zero_criteria.json`에서 만들어요. 고칠 때는 JSON을 고치고",
        "> `uv run python -m backtest.zero_criteria --write-md`를 돌려요.",
        f"> {data.get('about', '')}",
        f"> Metaculus 공개 정보를 읽은 시각: {_kst(parse_time(read_at)) if read_at else '-'} (한국 시간)",
        "",
        "| 번호 | 문제 | 마감 | 해결 예정 | 정답 |",
        "| --- | --- | --- | --- | --- |",
        *rows,
    ]
    for q in data["questions"]:
        lines += ["", f"## {q['id']} · {q['title_ko']}", ""]
        status = " · **놓침(마감 뒤에 적음)**" if q.get("missed") else ""
        lines.append(
            f"- {TYPE_LABELS.get(q['type'], q['type'])} · 마감 {_kst(parse_time(q['close']))} · "
            f"해결 예정 {_kst(parse_time(q['resolve']))} (한국 시간){status}"
        )
        lines.append(f"- 문제: {q['url']}")
        lines.append("- 해결 출처: " + ", ".join(q["sources"]))
        if q.get("options"):
            lines.append("- 선택지(원문 이름 그대로): " + " · ".join(f"`{o}`" for o in q["options"]))
        if q.get("range"):
            r = q["range"]
            low = "열림(더 아래도 받음)" if r["open_lower"] else "닫힘"
            high = "열림(더 위도 받음)" if r["open_upper"] else "닫힘"
            lines.append(f"- 범위: {r['min']} ~ {r['max']} 정수 (아래 경계 {low}, 위 경계 {high})")
        lines.append("- 무엇을 세나:")
        lines += [f"  - {x}" for x in q["what"]]
        lines.append("- 경계·동점·취소:")
        lines += [f"  - {x}" for x in q["edge"]]
        source = q.get("answer_source") or "-"
        checked = q.get("answer_checked") or "-"
        lines.append(f"- 정답: {_answer_cell(q)} · 확인한 출처: {source} · 확인 날짜: {checked}")
    return "\n".join(lines) + "\n"


# ---- 명령 -----------------------------------------------------------------------------


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="제0호 8문제 판정 근거 검사 (F089)")
    parser.add_argument("--write-md", action="store_true", help="zero_criteria.md 다시 만들기")
    parser.add_argument("--check-live", action="store_true", help="Metaculus 공개 정보와 맞춰 보기")
    args = parser.parse_args(argv)

    data = load()
    if args.write_md:
        CRITERIA_MD.write_text(render_md(data), encoding="utf-8")
        print(f"썼어요: {CRITERIA_MD.relative_to(ROOT)}")
    problems = validate(data)
    if CRITERIA_MD.read_text(encoding="utf-8") != render_md(data):
        problems.append("zero_criteria.md가 JSON과 달라요(--write-md로 다시 만들어요)")
    notes: list[str] = []
    if args.check_live:
        live_problems, notes = check_live(data)
        problems += live_problems
    for n in notes:
        print(f"참고: {n}")
    for p in problems:
        print(f"문제: {p}")
    print("통과" if not problems else f"문제 {len(problems)}개")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
