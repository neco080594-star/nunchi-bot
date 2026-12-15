"""시험 실행 결과 파일(latest.md)을 써요 (F006).

builder_test.yaml이 봇을 시험 구역에서 돌린 뒤 이 파일을 스크립트로 실행해요.
    python3 bot/run_report.py
지금 폴더의 run.log(봇 출력)와 환경 변수를 읽어 latest.md를 만들어요.
다음 세션의 AI 직원과 감독은 이 파일만 보고 판단해요.

Actions에서는 저장소 부품 없이 파이썬 3.11 표준 라이브러리만으로 돌아요.
그래서 다른 저장소 모듈이나 바깥 패키지를 불러오지 않아요.

환경 변수
- SHA, COMMIT_MSG: 어느 커밋의 시험인지 (COMMIT_MSG가 없으면 손 실행)
- OUTCOME: 봇 실행 단계의 결과 (success / failure / 빈 값)
- MISSING: 없는 키 이름들 (있으면 봇을 돌리지 않았어요)
- SECONDS_TAKEN: 봇 실행에 걸린 초
- STARTED_AT: 워크플로가 시작한 시각 (유닉스 초)
- RUN_QUESTIONS_FILE: 봇이 쓴 문제별 기록 파일 이름 (없으면 run_questions.json, F081)
- 비밀값 이름들(SECRET_NAMES): 로그에 섞였을 때 가리려고 읽어요
"""
from __future__ import annotations

import json
import os
import re
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Mapping, Optional

# 한국은 서머타임이 없어서 늘 UTC+9예요.
KST = timezone(timedelta(hours=9), "KST")
LOG_TAIL_LINES = 150
UNKNOWN = "알 수 없음"

# 문제별 기록 (F081). 봇 쪽은 bot/question_lines.py가 같은 이름과 모양으로 써요.
QUESTIONS_ENV = "RUN_QUESTIONS_FILE"
DEFAULT_QUESTIONS_FILE = "run_questions.json"
QUESTIONS_FORMAT = "nunchi-run-questions-v1"
TITLE_LIMIT = 60
_KIND_LABELS = {
    "binary": "예/아니오",
    "numeric": "숫자",
    "discrete": "단계형",
    "multiple_choice": "객관식",
    "date": "날짜",
}

SECRET_NAMES = (
    "METACULUS_TOKEN",
    "PERPLEXITY_API_KEY",
    "EXA_API_KEY",
    "OPENAI_API_KEY",
    "OPENROUTER_API_KEY",
    "ANTHROPIC_API_KEY",
    "ASKNEWS_CLIENT_ID",
    "ASKNEWS_SECRET",
    "ASKNEWS_API_KEY",
    "KEENABLE_API_KEY",
)

# 봇 출력에서 읽는 줄들 (main.py의 print_run_summary_banner, bot/cost_guard.py).
_PUBLISH = re.compile(r"Running mode=\S+, publish=(yes|no)")
# 요약 상자의 줄은 앞이 띄어쓰기로 들여 써 있어요. 템플릿 로그의 '✅ URL:'·'❌ Exception:' 줄은
# 들여쓰기가 없어서 세지 않아요. (\s는 줄바꿈까지 삼켜 빈 줄 다음 줄을 잘못 세서 안 써요.)
_SUCCESS_LINE = re.compile(r"^[ \t]+✅ https?://\S+(.*)$", re.MULTILINE)
_FAILED_LINE = re.compile(r"^[ \t]+❌ \w+: ", re.MULTILINE)
_MINOR_ERRORS = re.compile(r"\(with (\d+) minor error\(s\)\)")
_BANNER_HEADLINE = re.compile(
    r"(🎉  Bot \S+|⚠️   Partial —|❌  All \d+ attempt\(s\) failed|ℹ️   No new questions)"
)
_COST = re.compile(r"💰 이번 실행 AI 비용: (\$[0-9.]+)")
_SKIPPED_SOME = re.compile(r"비용 상한으로 건너뛴 문제 (\d+)개")
_SKIPPED_NONE = re.compile(r"비용 상한으로 건너뛴 문제: 없음")
# 검색 결과 수 (F025). 봇 쪽은 bot/search_queries.py search_count_line이 같은 모양으로 써요.
#   '🔎 검색 결과 수: <문제 주소> · 검색어 4개 · 결과 37개 (10·9·10·8)'  (모르는 검색어는 '?')
#   오류로 실패한 검색어는 '×'예요(F029).
_SEARCH_LINE = re.compile(
    r"🔎 검색 결과 수: (?P<label>\S+) · 검색어 (?P<n>\d+)개 · 결과 (?:\d+개|알 수 없음) \((?P<per>[0-9?×·]*)\)"
)
# 검색이 실패해 AI 단독 조사로 넘어간 문제 (F029). 봇 쪽은 bot/search_fallback.py가 같은 모양으로 써요.
#   '🛟 AI 단독 조사: <문제 주소> · 까닭: 검색어 4개 모두 오류 (URLError 4번) · 조사 글 2,345글자'
#   '🛟 AI 단독 조사 실패: <문제 주소> · 까닭: … · 오류 종류: 내용'
_FALLBACK_LINE = re.compile(r"🛟 AI 단독 조사(?P<failed> 실패)?: (?P<rest>\S+ · 까닭: .*)$", re.MULTILINE)

# AskNews 뉴스 (F036). 봇 쪽은 bot/asknews_news.py가 같은 모양으로 써요.
#   '📰 AskNews (F036): <문제 주소> · 결과 7개 · 검색어 '…''
#   '📰 AskNews (F036): <문제 주소> · 건너뜀 · 키 없음 (…)'  (까닭: 키 없음 / 채점이라 안 부름 / 설정 꺼짐)
#   '📰 AskNews (F036): <문제 주소> · 오류 · 종류: 내용 · Keenable 결과만 씀'
_NEWS_LINE = re.compile(
    r"📰 AskNews \(F036\): (?P<label>\S+) · (?P<kind>결과 (?P<n>\d+)개|건너뜀|오류) · (?P<rest>.*)$", re.MULTILINE
)

# 해설 댓글 (F095). 봇 쪽은 bot/comment.py Comment.log_line이 같은 모양으로 써요.
#   '💬 해설 댓글: <문제 주소> · 21,345글자 (상한 50,000) · 차례 맞음 · 예측 추론 5개 · 조사 칸: …'
_COMMENT_LINE = re.compile(
    r"💬 해설 댓글: (?P<label>\S+) · (?P<chars>[0-9,]+)글자 \(상한 (?P<max>[0-9,]+)\) · 차례 (?P<order>\S+)(?P<rest>.*)$",
    re.MULTILINE,
)
# 템플릿(forecast_bot.py log_report_summary)이 댓글 차례가 어긋났을 때 찍는 글
_FIRST_RATIONALE_FAILED = "Failed to get first rationale"
# 시험 문제 차례 (F098). 봇 쪽은 bot/question_order.py describe_order가 같은 모양으로 써요.
#   '🧭 시험 문제 차례 (F098): 지난 시험 실행 기록 13개 · 43324 날짜(12-08 19:04) → 43325 예/아니오(12-11 22:09) → …'
_ORDER_LINE = re.compile(r"🧭 시험 문제 차례 \(F098\): (?P<rest>.*)$", re.MULTILINE)
# 모델별 답 (F032). 봇 쪽은 bot/model_answers.py answers_line이 같은 모양으로 써요.
#   '🤖 모델별 답 (F032): <문제 주소> · 예측 5개 · 모델 2개 · [모델A 3개] F1 10.0% | F3 30.0% | F5 50.0% ·
#    [모델B 2개] F2 40.0% | F4 90.0% · 실패 1번: [모델C] RuntimeError 1번'
_MODEL_LINE = re.compile(
    r"🤖 모델별 답 \(F032\): (?P<label>\S+) · 예측 (?P<n>\d+)개 · 모델 (?P<m>\d+)개 · (?P<rest>.*)$", re.MULTILINE
)
_MODEL_GROUP = re.compile(r"\[([^\[\]]+?) (\d+)개\]")
_MODEL_FAILED = re.compile(r" · 실패 (\d+)번: .*$")
# 예/아니오 범위 (F037). 봇 쪽은 bot/binary_limits.py question_line이 같은 모양으로 써요.
#   '🔒 예/아니오 범위 (F037): <문제 주소> · 예측 5개 · 잘림 4개 (아래 2·위 2) · F1 0.3%→2.0% | … ·
#    최종 50.0% · 범위 2%~98%'  (기록을 못 찾은 예측이 있으면 끝에 ' · 답 기록 없음 n개')
_LIMIT_LINE = re.compile(
    r"🔒 예/아니오 범위 \(F037\): (?P<label>\S+) · 예측 (?P<n>\d+)개 · 잘림 (?P<cut>\d+)개 "
    r"\(아래 (?P<low>\d+)·위 (?P<high>\d+)\) · (?P<rest>.*?) · 범위 (?P<range>\S+)(?: · 답 기록 없음 (?P<missing>\d+)개)?$",
    re.MULTILINE,
)
# 범위 밖 지점 (F040). 봇 쪽은 bot/numeric_tails.py _rescued가 같은 모양으로 써요.
#   '📐 범위 밖 지점 (F040): <문제 주소> · 템플릿 검사: 범위에서 너무 먼 지점 · 위 경계 밖 지점 2개(95%=110, 99%=350)
#    빼고 경계 100에 94.99% 점'  (예측마다 한 줄)
_BOUNDS_LINE = re.compile(r"📐 범위 밖 지점 \(F040\): (?P<label>\S+) · (?P<rest>.*)$", re.MULTILINE)


@dataclass
class LogSummary:
    """봇 출력에서 뽑은 결과 요약. 찾지 못한 값은 None(알 수 없음)이에요."""

    published: Optional[bool] = None
    succeeded: Optional[int] = None
    failed: Optional[int] = None
    with_minor_errors: Optional[int] = None
    cost_usd: Optional[str] = None
    cost_skipped: Optional[int] = None


def format_time(moment: datetime) -> str:
    """'2026-12-06 13:10 KST (2026-12-06 04:10 UTC)' 꼴로 써요."""
    kst = moment.astimezone(KST).strftime("%Y-%m-%d %H:%M")
    utc = moment.astimezone(timezone.utc).strftime("%Y-%m-%d %H:%M")
    return f"{kst} KST ({utc} UTC)"


def _parse_epoch(value: str) -> Optional[datetime]:
    value = (value or "").strip()
    if not value.isdigit():
        return None
    return datetime.fromtimestamp(int(value), tz=timezone.utc)


def summarize_log(log: str) -> LogSummary:
    summary = LogSummary()
    publish = _PUBLISH.findall(log)
    if publish:
        summary.published = publish[-1] == "yes"
    # 봇이 끝까지 가서 마지막 요약을 찍었을 때만 개수를 믿어요.
    # 요약이 없으면 '0건'이 아니라 '알 수 없음'이에요.
    if _BANNER_HEADLINE.search(log):
        successes = _SUCCESS_LINE.findall(log)
        summary.succeeded = len(successes)
        summary.failed = len(_FAILED_LINE.findall(log))
        summary.with_minor_errors = sum(1 for rest in successes if _MINOR_ERRORS.search(rest))
    costs = _COST.findall(log)
    if costs:
        summary.cost_usd = costs[-1]
    skipped = _SKIPPED_SOME.findall(log)
    if skipped:
        summary.cost_skipped = int(skipped[-1])
    elif _SKIPPED_NONE.search(log):
        summary.cost_skipped = 0
    return summary


def _mask(text: str, env: Mapping[str, str]) -> str:
    for name in SECRET_NAMES:
        value = env.get(name, "")
        if len(value) >= 6:
            text = text.replace(value, "[가림]")
    return text


def _count(value: Optional[int], unit: str) -> str:
    return UNKNOWN if value is None else f"{value}{unit}"


def _verdict(summary: LogSummary, outcome: str, missing: str) -> str:
    if missing:
        return f"키가 없어 봇을 돌리지 않음 ({missing})"
    if summary.succeeded is None:
        return f"봇이 마지막 요약까지 가지 못함 (결과: {outcome}). 아래 로그를 보세요"
    action = "제출" if summary.published is not False else "건식으로 만듦"
    return f"예측 {summary.succeeded}건 {action}, 실패 {summary.failed}건"


def search_section(log: str) -> list[str]:
    """latest.md의 '검색' 칸 (F025). 문제마다 검색어 수와 결과 수, 맨 위에 합계 한 줄."""
    found = [m for m in _SEARCH_LINE.finditer(log) if len(m.group("per").split("·")) == int(m.group("n"))]
    lines = ["## 검색 (F025)", ""]
    if not found:
        return lines + ["- 검색 기록 없음 (조사 도구가 검색을 쓰지 않았거나, 봇이 조사 전에 멈췄어요)"]
    counts = [c for m in found for c in m.group("per").split("·")]
    known = [int(c) for c in counts if c not in ("?", "×")]
    unknown = counts.count("?")
    failed = counts.count("×")
    total = f"{sum(known)}개" + (" 이상" if unknown else "")
    detail = f"검색한 문제 {len(found)}개, 검색어 {len(counts)}개, 결과 0개인 검색어 {known.count(0)}개"
    if unknown:
        detail += f", 결과 수를 모르는 검색어 {unknown}개"
    if failed:
        detail += f", 오류로 실패한 검색어 {failed}개"
    lines += [f"- 한 줄 판정: 검색 결과 {total} ({detail})", ""]
    lines += ["- " + m.group(0).split("검색 결과 수: ", 1)[1] for m in found]
    return lines


def fallback_section(log: str) -> list[str]:
    """latest.md의 '검색 실패' 칸 (F029). 검색이 실패해 AI 단독 조사로 넘어간 문제마다 한 줄, 맨 위에 합계 한 줄."""
    found = list(_FALLBACK_LINE.finditer(log))
    moved = [m for m in found if not m.group("failed")]
    failed = [m for m in found if m.group("failed")]
    verdict = f"AI 단독 조사로 넘어간 문제 {len(moved)}개"
    if failed:
        verdict += f" · AI 단독 조사도 실패한 문제 {len(failed)}개"
    lines = ["## 검색 실패 (F029)", "", f"- 한 줄 판정: {verdict}"]
    if not found:
        return lines
    return lines + [""] + [("- 실패: " if m.group("failed") else "- ") + m.group("rest") for m in found]


def news_section(log: str) -> list[str]:
    """latest.md의 'AskNews' 칸 (F036). 문제마다 AskNews를 불렀는지(결과 수)·건너뛰었는지(까닭)·오류였는지 한 줄,
    맨 위에 합계 한 줄. 건너뛴 까닭은 괄호 앞 글자(키 없음, 채점이라 안 부름, 설정 꺼짐)로 세요."""
    found = list(_NEWS_LINE.finditer(log))
    lines = ["## AskNews (F036)", ""]
    if not found:
        return lines + ["- AskNews 기록 없음 (F036 전 코드이거나, 조사 도구가 Keenable이 아니거나, 봇이 조사 전에 멈췄어요)"]
    called = [m for m in found if m.group("n") is not None]
    empty = sum(1 for m in called if int(m.group("n")) == 0)
    skipped: dict[str, int] = {}
    for m in found:
        if m.group("kind") == "건너뜀":
            reason = m.group("rest").split(" (", 1)[0].strip()
            skipped[reason] = skipped.get(reason, 0) + 1
    errors = sum(1 for m in found if m.group("kind") == "오류")
    asked = f"부른 문제 {len(called)}개" + (f", 결과 0개인 문제 {empty}개" if empty else "")
    verdict = f"문제 {len(found)}개 · AskNews 결과 {sum(int(m.group('n')) for m in called)}개 ({asked})"
    skips = sum(skipped.values())
    verdict += f" · 건너뜀 {skips}문제"
    if skips:
        verdict += " (" + ", ".join(f"{reason} {n}" for reason, n in skipped.items()) + ")"
    verdict += f" · 오류 {errors}문제"
    lines += [f"- 한 줄 판정: {verdict}", ""]
    lines += ["- " + m.group(0).split("AskNews (F036): ", 1)[1] for m in found]
    return lines


def order_section(log: str) -> list[str]:
    """latest.md의 '문제 차례' 칸 (F098). 이번 실행이 어떤 차례로 문제를 했는지(마지막 줄)."""
    found = list(_ORDER_LINE.finditer(log))
    lines = ["## 문제 차례 (F098)", ""]
    if not found:
        return lines + ["- 차례 기록 없음 (F098 전 코드이거나, 봇이 문제를 받기 전에 멈췄어요)"]
    return lines + ["- " + found[-1].group("rest").strip()]


def comment_section(log: str) -> list[str]:
    """latest.md의 '해설 댓글' 칸 (F095). 문제마다 댓글 길이와 차례, 맨 위에 합계 한 줄."""
    found = list(_COMMENT_LINE.finditer(log))
    failed = log.count(_FIRST_RATIONALE_FAILED)
    lines = ["## 해설 댓글 (F095)", ""]
    if not found:
        return lines + [
            f"- 한 줄 판정: 해설 댓글 기록 없음 (봇이 댓글을 만들기 전에 멈췄거나 예측이 없었어요), "
            f"'{_FIRST_RATIONALE_FAILED}' {failed}번"
        ]
    ok = sum(1 for m in found if m.group("order").startswith("맞음"))
    longest = max(found, key=lambda m: int(m.group("chars").replace(",", "")))
    over = sum(1 for m in found if int(m.group("chars").replace(",", "")) > int(m.group("max").replace(",", "")))
    verdict = (
        f"해설 댓글 {len(found)}개 · 차례 맞음 {ok}개 · 상한 넘음 {over}개 · "
        f"'{_FIRST_RATIONALE_FAILED}' {failed}번 · 가장 긴 댓글 {longest.group('chars')}글자 (상한 {longest.group('max')})"
    )
    lines += [f"- 한 줄 판정: {verdict}", ""]
    lines += ["- " + m.group(0).split("해설 댓글: ", 1)[1] for m in found]
    return lines


def model_section(log: str) -> list[str]:
    """latest.md의 '모델별 답' 칸 (F032). 문제마다 모델별 답 한 줄, 맨 위에 모델별 예측 수·실패 합계 한 줄.

    모델별 수의 합이 그 줄의 예측 수와 다르면(답 글에 '[… n개]' 같은 글자가 섞이는 등) 판정 끝에 주의를 붙여요.
    """
    found = list(_MODEL_LINE.finditer(log))
    lines = ["## 모델별 답 (F032)", ""]
    if not found:
        return lines + ["- 모델별 답 기록 없음 (F032 전 코드이거나, 봇이 예측까지 가지 못했어요)"]
    per_model: dict[str, int] = {}
    predictions = failed = mismatched = 0
    for m in found:
        rest = m.group("rest")
        fail = _MODEL_FAILED.search(rest)
        answers = rest[: fail.start()] if fail else rest
        groups = _MODEL_GROUP.findall(answers)
        n = int(m.group("n"))
        predictions += n
        failed += int(fail.group(1)) if fail else 0
        for model, count in groups:
            per_model[model] = per_model.get(model, 0) + int(count)
        if sum(int(count) for _, count in groups) != n:
            mismatched += 1
    models = ", ".join(f"{model} {count}개" for model, count in per_model.items())
    verdict = f"문제 {len(found)}개 · 예측 {predictions}개 · 모델 {len(per_model)}개 ({models}) · 실패 {failed}번"
    if mismatched:
        verdict += f" · 주의: 모델별 수의 합이 예측 수와 다른 문제 {mismatched}개"
    lines += [f"- 한 줄 판정: {verdict}", ""]
    lines += ["- " + m.group(0).split("모델별 답 (F032): ", 1)[1] for m in found]
    return lines


def limit_section(log: str) -> list[str]:
    """latest.md의 '예/아니오 범위' 칸 (F037). 예/아니오 문제마다 잘린 예측 한 줄, 맨 위에 합계 한 줄."""
    found = list(_LIMIT_LINE.finditer(log))
    lines = ["## 예/아니오 범위 (F037)", ""]
    if not found:
        return lines + ["- 예/아니오 범위 기록 없음 (F037 전 코드이거나, 이번 실행에 예/아니오 문제가 없었어요)"]
    total = sum(int(m.group("n")) for m in found)
    cut = sum(int(m.group("cut")) for m in found)
    low = sum(int(m.group("low")) for m in found)
    high = sum(int(m.group("high")) for m in found)
    missing = sum(int(m.group("missing") or 0) for m in found)
    ranges = sorted({m.group("range") for m in found})
    verdict = (
        f"예/아니오 문제 {len(found)}개 · 예측 {total}개 · 범위({', '.join(ranges)})로 잘린 예측 {cut}개 "
        f"(아래 {low}·위 {high})"
    )
    if missing:
        verdict += f" · 답 기록 없음 {missing}개"
    lines += [f"- 한 줄 판정: {verdict}", ""]
    lines += ["- " + m.group(0).split("예/아니오 범위 (F037): ", 1)[1] for m in found]
    return lines


def bounds_section(log: str) -> list[str]:
    """latest.md의 '범위 밖 지점' 칸 (F040). 템플릿 검사에 걸렸다가 범위 밖 지점을 정리해 살린 예측마다 한 줄."""
    found = list(_BOUNDS_LINE.finditer(log))
    lines = ["## 범위 밖 지점 (F040)", ""]
    if not found:
        return lines + [
            "- 한 줄 판정: 정리한 예측 0개 (모든 숫자형·단계형·날짜형 예측이 템플릿 검사를 그대로 지났거나, 이 칸 전 코드예요)"
        ]
    questions = {m.group("label") for m in found}
    lines += [f"- 한 줄 판정: 범위 밖 지점을 정리해 살린 예측 {len(found)}개 (문제 {len(questions)}개)", ""]
    lines += [f"- {m.group('label')} · {m.group('rest')}" for m in found]
    return lines


def load_question_rows(text: Optional[str]) -> tuple[Optional[list], str]:
    """봇이 쓴 문제별 기록을 읽어요. (줄 목록, 못 읽은 까닭)을 돌려줘요."""
    if text is None:
        return None, ""
    try:
        data = json.loads(text)
    except ValueError as error:
        return None, f"JSON이 아니에요: {error}"
    if not isinstance(data, dict) or data.get("format") != QUESTIONS_FORMAT:
        return None, f"모양이 달라요 ({QUESTIONS_FORMAT}이 아님)"
    rows = data.get("questions")
    if not isinstance(rows, list) or not all(isinstance(row, dict) for row in rows):
        return None, "문제 목록 모양이 달라요"
    return rows, ""


def _cell(value: object) -> str:
    return " ".join(str(value).split()).replace("|", "/")


def _title(value: object) -> str:
    text = _cell(value or "")
    return text if len(text) <= TITLE_LIMIT else text[:TITLE_LIMIT].rstrip() + "…"


def _row_status(row: dict, published: Optional[bool]) -> str:
    status = row.get("status")
    if status == "ok":
        label = {True: "제출함", False: "만듦 (제출 안 함)"}.get(published, "예측함")
        minor = row.get("minor_errors") or 0
        return f"{label} (작은 오류 {minor}건)" if minor else label
    if status == "skipped":
        return "건너뜀 (비용 상한)"
    return f"실패 ({row.get('note') or '까닭 모름'})"


def _question_line(row: dict, published: Optional[bool]) -> str:
    post_id = row.get("post_id")
    number = (
        f"[{post_id}](https://www.metaculus.com/questions/{post_id}/)"
        if isinstance(post_id, int) and not isinstance(post_id, bool)
        else "-"
    )
    kind = row.get("type")
    cost = row.get("cost_usd")
    cells = [
        number,
        _KIND_LABELS.get(kind, kind) if kind else "-",
        _row_status(row, published),
        row.get("prediction") or "-",
        f"${cost:.3f}" if isinstance(cost, (int, float)) and not isinstance(cost, bool) else "-",
        _title(row.get("title")) or "-",
    ]
    return "| " + " | ".join(_cell(c) for c in cells) + " |"


def _count_check(counts: Mapping[str, int], summary: LogSummary) -> str:
    """문제별 줄 수를 위 결과 요약(로그의 마지막 요약 상자)의 숫자와 맞춰 봐요."""
    parts, compared, differs = [], False, False
    for key, label, known, unit in (
        ("ok", "예측", summary.succeeded, "건"),
        ("failed", "실패", summary.failed, "건"),
        ("skipped", "건너뜀", summary.cost_skipped, "개"),
    ):
        have = counts[key]
        if known is None:
            parts.append(f"{label} {have}줄 (요약 없음)")
            continue
        compared = True
        differs = differs or have != known
        parts.append(f"{label} {have}줄 {'=' if have == known else '≠'} {known}{unit}")
    verdict = "주의: 다름" if differs else ("맞음" if compared else "맞춰 볼 숫자가 없음")
    return f"- 맞춰 보기 (위 결과 요약과): {', '.join(parts)} → {verdict}"


def question_section(
    questions_text: Optional[str], summary: LogSummary, file_name: str
) -> list[str]:
    """latest.md의 '문제별 요약' 칸 (F081). 문제마다 번호, 유형, 상태, 최종 예측, 비용, 제목."""
    rows, problem = load_question_rows(questions_text)
    if rows is None:
        if problem:
            note = f"- 문제별 기록을 읽지 못했어요 ({file_name}: {problem})"
        else:
            note = (
                f"- 문제별 기록 파일({file_name})이 없어요. "
                "봇이 끝까지 가지 못했거나 돌지 않았어요. 아래 로그를 보세요"
            )
        return ["## 문제별 요약", "", note]
    counts = {key: sum(1 for row in rows if row.get("status") == key) for key in ("ok", "failed", "skipped")}
    lines = [
        f"## 문제별 요약 (예측 {counts['ok']}줄, 실패 {counts['failed']}줄, 건너뜀 {counts['skipped']}줄)",
        "",
    ]
    if not rows:
        return lines + ["- 이번 실행에서 다룬 문제가 없어요"]
    lines += [
        _count_check(counts, summary),
        "",
        "| 번호 | 유형 | 상태 | 최종 예측 | 비용 | 제목 |",
        "| --- | --- | --- | --- | --- | --- |",
    ]
    lines += [_question_line(row, summary.published) for row in rows]
    return lines


def build_report(
    log: str, env: Mapping[str, str], now: datetime, questions_text: Optional[str] = None
) -> str:
    log = _mask(log, env)
    missing = env.get("MISSING", "").strip()
    outcome = env.get("OUTCOME") or ("skipped" if missing else "unknown")
    commit_msg = _mask(env.get("COMMIT_MSG", ""), env)
    first_line = commit_msg.splitlines()[0] if commit_msg.strip() else "(수동 실행)"
    started = _parse_epoch(env.get("STARTED_AT", ""))
    summary = summarize_log(log)

    if summary.succeeded is None:
        succeeded = UNKNOWN
    elif summary.published is False:
        succeeded = f"{summary.succeeded}건 (건식 실행, 제출 안 함)"
    else:
        succeeded = f"{summary.succeeded}건 (시험 구역에 제출함)"

    tail = "\n".join(log.splitlines()[-LOG_TAIL_LINES:])
    lines = [
        "# 시험 실행 결과",
        "",
        f"- 실행 시작: {format_time(started) if started else UNKNOWN}",
        f"- 요약 작성: {format_time(now)}",
        f"- 커밋: {env.get('SHA', '')}",
        f"- 커밋 메시지: {first_line}",
        f"- 결과: {outcome}",
        f"- 걸린 시간(초): {env.get('SECONDS_TAKEN') or '-'}",
        f"- 없는 키: {missing or '없음'}",
        "",
        "## 결과 요약",
        "",
        f"- 한 줄 판정: {_verdict(summary, outcome, missing)}",
        f"- 성공한 예측: {succeeded}",
        f"- 실패한 문제: {_count(summary.failed, '건')}",
        f"- 작은 오류가 붙은 예측: {_count(summary.with_minor_errors, '건')}",
        f"- 이번 실행 AI 비용: {summary.cost_usd or UNKNOWN}",
        f"- 비용 상한으로 건너뛴 문제: {_count(summary.cost_skipped, '개')}",
        "",
        *search_section(log),
        "",
        *fallback_section(log),
        "",
        *news_section(log),
        "",
        *comment_section(log),
        "",
        *model_section(log),
        "",
        *limit_section(log),
        "",
        *bounds_section(log),
        "",
        *order_section(log),
        "",
        *(_mask(line, env) for line in question_section(questions_text, summary, _questions_file(env))),
        "",
        f"## 로그 끝부분 (최대 {LOG_TAIL_LINES}줄)",
        "",
        "```",
        tail,
        "```",
    ]
    return "\n".join(lines) + "\n"


def _questions_file(env: Mapping[str, str]) -> str:
    return (env.get(QUESTIONS_ENV) or "").strip() or DEFAULT_QUESTIONS_FILE


def _read_questions(path: Path) -> Optional[str]:
    """없으면 None, 있는데 못 읽으면 빈 글(→ '읽지 못했어요')이에요."""
    if not path.exists():
        return None
    try:
        return path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""


def main() -> None:
    log_path = Path("run.log")
    log = log_path.read_text(encoding="utf-8", errors="replace") if log_path.exists() else ""
    questions_text = _read_questions(Path(_questions_file(os.environ)))
    report = build_report(
        log, os.environ, now=datetime.now(timezone.utc), questions_text=questions_text
    )
    Path("latest.md").write_text(report, encoding="utf-8")


if __name__ == "__main__":
    main()
