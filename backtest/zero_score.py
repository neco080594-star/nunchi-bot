"""제0호 대 봇 채점표 (F090).

    uv run python -m backtest.zero_score --shadow-dir <test-results 가지의 zero 폴더> --out <폴더>

제0호 봉인 예측(predictions/2026-12-05-zero.json)과 그림자 봇 예측(test-results 가지
zero/<번호>.json, F087)을 같은 식으로 채점해 zero_score.md(사람용 표)와 zero_score.json을 써요.
정답은 판정 근거 파일(predictions/zero_criteria.json, F089)의 정답 칸에서 읽어요. 정답 칸이 빈
문제는 '대기', '무효'면 채점하지 않아요. 판정 근거 검사(F089)를 먼저 돌려서, 해결 예정 시각 전에
적은 정답이나 선택지에 없는 정답이 있으면 채점하지 않고 멈춰요.

점수 두 가지
- 질문 꼴 점수 = 100 − 100 × (p − 정답)². p는 제0호 질문 꼴('ask', 예: 'GTA 6가 6개 이상')에 대한
  확률, 정답은 예 1·아니오 0. 봇 p도 같은 질문 꼴로 계산해요: 객관식은 해당 선택지 확률을 더하고,
  단계형은 누적 분포에서 경계 위쪽(46333 '66점 이상' = 1 − 65.5까지 누적), 예/아니오는 그대로.
- 선택지 전체 점수 = 100 × ln(정답 칸 확률 × 칸 수) ÷ ln(칸 수). backtest/scoring.py의 객관식 기준
  점수를 그대로 불러요. 제0호에 선택지 전체 분포(dist)가 있는 6문제만 해요. 단계형은 제0호가 나눈
  칸(예: '64 이하', '65', …, '69 이상')으로 봇 누적 분포를 묶어요. 정답 칸에 0%를 줬으면 ln(0)이라
  점수가 안 나와서, Metaculus가 받는 가장 작은 값 0.1%로 보고 표에 그렇게 적어요.

지키는 것
- 봉인 파일 지문(SHA-256)이 봉인 때와 다르면 채점하지 않아요.
- 봇 예측이 그 문제 마감(판정 근거 파일의 close) 뒤에 나왔으면 비교하지 않아요(9조).
- 합계는 제0호와 봇이 둘 다 점수를 받은 문제만 평균 내요.
- 이 파일은 표준 라이브러리와 backtest/scoring.py, backtest/zero_criteria.py만 써요.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import sys
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace

from backtest import zero_criteria as zc
from backtest.scoring import LOG_SCORE_MIN_PROB, multiple_choice_baseline_score

ZERO_FILE = zc.ZERO_FILE
CRITERIA_FILE = zc.CRITERIA_FILE
ZERO_SHA256 = "4f52ff5f400c53e687f98cfa8abf016bcbe9b52d443e6a76b308a53dddd7b054"
FORMAT = "nunchi-zero-score-v1"
SHADOW_FORMAT = "nunchi-shadow-v1"
_CDF_TOLERANCE = 1e-9

# 제0호 선택지(한국어) ↔ 봇 선택지(Metaculus 원문 이름), 단계형은 제0호가 나눈 칸(아래, 위, 없으면 열림).
# yes: 제0호 질문 꼴이 '예'가 되는 선택지, yes_min: 이 값 이상이면 '예'.
PAIRS: dict[int, dict] = {
    46801: {  # GTA 6가 8개 부문 중 6개 이상
        "kind": "options",
        "zero": {"4개 미만": "Less than 4", "4개": "4", "5개": "5", "6개": "6", "7개": "7", "8개 전부": "8"},
        "yes": ["6", "7", "8"],
    },
    46800: {  # 스퍼스가 NBA컵 우승
        "kind": "options",
        "zero": {
            "스퍼스": "San Antonio Spurs",
            "피스톤스": "Detroit Pistons",
            "셀틱스": "Boston Celtics",
            "매버릭스": "Dallas Mavericks",
            "76ers": "Philadelphia 76ers",
            "그 외 (호크스·그리즐리스·블레이저스)": "Another team",
        },
        "yes": ["San Antonio Spurs"],
    },
    45216: {  # 신다로프가 새 세계 챔피언
        "kind": "options",
        "zero": {"신다로프": "Javokhir Sindarov", "구케시 (현 챔피언)": "Gukesh Dommaraju"},
        "yes": ["Javokhir Sindarov"],
    },
    46310: {  # 센트럴파크 12월 적설 0 (흔적 포함)
        "kind": "options",
        "zero": {
            "0 (흔적 포함)": "Zero, including trace",
            "0~1인치": ">0 and <1 inch",
            "1~3인치": "≥1 and <3 inches",
            "3~6인치": "≥3 and <6 inches",
            "6~10인치": "≥6 and <10 inches",
            "10인치 이상": "10 inches or more",
        },
        "yes": ["Zero, including trace"],
    },
    45619: {  # 컵 최종 TOP 10에 봇 5개 이상
        "kind": "integer",
        "zero": {
            "0~1개": (None, 1),
            "2개": (2, 2),
            "3개": (3, 3),
            "4개": (4, 4),
            "5개": (5, 5),
            "6개": (6, 6),
            "7개 이상": (7, None),
        },
        "yes_min": 5,
    },
    46333: {  # 12-31 AI 지능지수 1위 66점 이상
        "kind": "integer",
        "zero": {
            "64 이하": (None, 64),
            "65 (지금 그대로)": (65, 65),
            "66": (66, 66),
            "67": (67, 67),
            "68": (68, 68),
            "69 이상": (69, None),
        },
        "yes_min": 66,
    },
    46720: {"kind": "binary"},  # 어벤져스 북미 개봉 주말 기록 경신
    46082: {"kind": "binary"},  # SSI 연내 일반 공개 모델
}


# ---- 읽기 ----------------------------------------------------------------------------


def load_sealed(path: Path = ZERO_FILE) -> dict:
    raw = Path(path).read_bytes()
    digest = hashlib.sha256(raw).hexdigest()
    if digest != ZERO_SHA256:
        raise ValueError(f"제0호 봉인 파일 지문이 달라요(봉인 {ZERO_SHA256[:8]}…, 지금 {digest[:8]}…). 채점하지 않아요")
    return json.loads(raw.decode("utf-8"))


def load_shadows(directory) -> dict[int, dict]:
    """test-results 가지 zero/<번호>.json들을 {번호: 기록}으로 읽어요."""
    records: dict[int, dict] = {}
    for path in sorted(Path(directory).glob("*.json")):
        if not path.stem.isdigit():
            continue
        post_id = int(path.stem)
        rec = json.loads(path.read_text(encoding="utf-8"))
        if rec.get("format") != SHADOW_FORMAT:
            raise ValueError(f"{path.name}: 그림자 예측 기록 형식이 아니에요({rec.get('format')!r})")
        if rec.get("post_id") != post_id:
            raise ValueError(f"{path.name}: 파일 이름은 {post_id}인데 기록 번호는 {rec.get('post_id')!r}예요")
        records[post_id] = rec
    return records


# ---- 짝 지은 표로 확률 구하기 ------------------------------------------------------------


def bucket_has(post_id: int, label: str, value: int) -> bool:
    low, high = PAIRS[post_id]["zero"][label]
    return (low is None or value >= low) and (high is None or value <= high)


def yes_labels(post_id: int) -> list[str]:
    """선택지 전체 분포에서 제0호 질문 꼴이 '예'인 칸 이름."""
    pair = PAIRS[post_id]
    if pair["kind"] == "options":
        return list(pair["yes"])
    if pair["kind"] == "integer":
        return [label for label, (low, _) in pair["zero"].items() if low is not None and low >= pair["yes_min"]]
    raise ValueError(f"{post_id}: 예/아니오 문제는 칸이 없어요")


def zero_dist(post_id: int, zero_q: dict) -> dict[str, float]:
    """제0호 분포(퍼센트)를 공통 칸 이름 {칸: 확률}로. 객관식은 봇 선택지 이름, 단계형은 제0호 칸 이름."""
    pair = PAIRS[post_id]
    pairs = zero_q.get("dist")
    if pair["kind"] == "binary" or pairs is None:
        raise ValueError(f"{post_id}: 제0호 선택지 전체 분포가 없어요")
    labels = [label for label, _ in pairs]
    if sorted(labels) != sorted(pair["zero"]):
        raise ValueError(f"{post_id}: 제0호 선택지가 짝 표와 달라요: {labels}")
    out = {}
    for label, percent in pairs:
        key = pair["zero"][label] if pair["kind"] == "options" else label
        out[key] = percent / 100.0
    return out


def _cdf_at(post_id: int, prediction: dict, x: float) -> float:
    for value, p in zip(prediction["cdf_values"], prediction["cdf"]):
        if abs(value - x) < _CDF_TOLERANCE:
            return float(p)
    raise ValueError(f"{post_id}: 봇 누적 분포에 {x} 지점이 없어요")


def _bot_options(post_id: int, prediction: dict) -> dict[str, float]:
    if prediction.get("kind") != "multiple_choice":
        raise ValueError(f"{post_id}: 봇 예측이 객관식이 아니에요({prediction.get('kind')!r})")
    probs = {o["name"]: float(o["probability"]) for o in prediction["options"]}
    if sorted(probs) != sorted(PAIRS[post_id]["zero"].values()):
        raise ValueError(f"{post_id}: 봇 선택지가 짝 표와 달라요: {sorted(probs)}")
    return probs


def bot_dist(post_id: int, prediction: dict) -> dict[str, float]:
    """봇 예측을 제0호와 같은 칸 {칸: 확률}로."""
    pair = PAIRS[post_id]
    if pair["kind"] == "options":
        return _bot_options(post_id, prediction)
    if pair["kind"] != "integer":
        raise ValueError(f"{post_id}: 예/아니오 문제는 칸이 없어요")
    out = {}
    for label, (low, high) in pair["zero"].items():
        upper = 1.0 if high is None else _cdf_at(post_id, prediction, high + 0.5)
        lower = 0.0 if low is None else _cdf_at(post_id, prediction, low - 0.5)
        out[label] = upper - lower
    return out


def bot_ask_p(post_id: int, prediction: dict) -> float:
    """봇 예측을 제0호 질문 꼴 '예' 확률로."""
    pair = PAIRS[post_id]
    if pair["kind"] == "binary":
        if prediction.get("kind") != "binary":
            raise ValueError(f"{post_id}: 봇 예측이 예/아니오가 아니에요({prediction.get('kind')!r})")
        return float(prediction["probability"])
    if pair["kind"] == "integer":
        return 1.0 - _cdf_at(post_id, prediction, pair["yes_min"] - 0.5)
    probs = _bot_options(post_id, prediction)
    return sum(probs[name] for name in pair["yes"])


def answer_truth(post_id: int, answer) -> bool:
    pair = PAIRS[post_id]
    if pair["kind"] == "binary":
        return answer == "예"
    if pair["kind"] == "integer":
        return answer >= pair["yes_min"]
    return answer in pair["yes"]


def answer_label(post_id: int, answer) -> str:
    pair = PAIRS[post_id]
    if pair["kind"] == "options":
        return answer
    found = [label for label in pair["zero"] if bucket_has(post_id, label, answer)]
    if len(found) != 1:
        raise ValueError(f"{post_id}: 정답 {answer}가 든 칸을 하나로 못 정해요: {found}")
    return found[0]


# ---- 점수 ----------------------------------------------------------------------------


def ask_score(p: float, truth: bool) -> float:
    return 100.0 - 100.0 * (p - (1.0 if truth else 0.0)) ** 2


def dist_score(dist: dict[str, float], label: str) -> tuple[float, bool]:
    """선택지 전체 점수와 0.1%로 잘랐는지. 정답 칸 확률만 점수에 들어가요."""
    question = SimpleNamespace(options=list(dist))
    p = dist[label]
    if p >= LOG_SCORE_MIN_PROB:
        return multiple_choice_baseline_score(dist, label, question), False
    rest = 1.0 - p
    adjusted = {
        name: LOG_SCORE_MIN_PROB if name == label else value * (1.0 - LOG_SCORE_MIN_PROB) / rest
        for name, value in dist.items()
    }
    return multiple_choice_baseline_score(adjusted, label, question), True


def _bot_state(rec: dict | None, close: datetime) -> str:
    if rec is None:
        return "없음"
    if rec.get("status") != "forecast" or not rec.get("prediction"):
        return "놓침"
    forecast_at = zc.parse_time(rec.get("forecast_at"))
    return "예측" if forecast_at < close else "마감 뒤"


def _average(values: list[float]) -> float | None:
    return sum(values) / len(values) if values else None


def _totals(pairs: list[tuple[float, float]]) -> dict:
    zero_avg = _average([z for z, _ in pairs])
    bot_avg = _average([b for _, b in pairs])
    if zero_avg is None:
        lead = "-"
    elif round(zero_avg, 2) > round(bot_avg, 2):
        lead = "제0호"
    elif round(zero_avg, 2) < round(bot_avg, 2):
        lead = "봇"
    else:
        lead = "같음"
    return {"n": len(pairs), "zero_avg": zero_avg, "bot_avg": bot_avg, "lead": lead}


def score(zero: dict, criteria: dict, shadows: dict[int, dict], now: datetime | None = None) -> dict:
    """문제마다 점수와 합계. 판정 근거 파일에 문제가 있으면 ValueError로 멈춰요."""
    now = now or datetime.now(timezone.utc)
    zero_by_id = {q["id"]: q for q in zero["q"]}
    problems = zc.validate(criteria, now=now, expected_ids=list(zero_by_id))
    if problems:
        raise ValueError("판정 근거 파일에 문제가 있어 채점하지 않아요: " + " / ".join(problems))
    if set(zero_by_id) != set(PAIRS):
        raise ValueError(f"짝 표의 문제 번호가 제0호와 달라요: {sorted(set(zero_by_id) ^ set(PAIRS))}")

    questions = sorted(criteria["questions"], key=lambda q: (zc.parse_time(q["resolve"]), q["id"]))
    rows = []
    for q in questions:
        post_id = q["id"]
        zero_q = zero_by_id[post_id]
        rec = shadows.get(post_id)
        bot_state = _bot_state(rec, zc.parse_time(q["close"]))
        prediction = rec["prediction"] if bot_state == "예측" else None
        has_dist = zero_q.get("dist") is not None
        row = {
            "id": post_id,
            "title_ko": q["title_ko"],
            "ask": zero_q["ask"],
            "resolve": q["resolve"],
            "answer": q.get("answer"),
            "state": "대기",
            "truth": None,
            "zero_p": float(zero_q["p"]),
            "bot_p": bot_ask_p(post_id, prediction) if prediction else None,
            "bot_state": bot_state,
            "zero_score": None,
            "bot_score": None,
            "zero_dist_score": None,
            "bot_dist_score": None,
            "notes": [],
        }
        # 짝 표가 봇 선택지·칸과 맞는지는 정답이 없어도 미리 확인해요.
        zero_d = zero_dist(post_id, zero_q) if has_dist else None
        bot_d = bot_dist(post_id, prediction) if (has_dist and prediction) else None
        if bot_state != "예측":
            row["notes"].append(f"봇 예측 {bot_state}")
        answer = q.get("answer")
        if answer == zc.VOID:
            row["state"] = "무효"
        elif answer is not None:
            row["state"] = "채점"
            truth = answer_truth(post_id, answer)
            row["truth"] = truth
            row["zero_score"] = ask_score(row["zero_p"], truth)
            if row["bot_p"] is not None:
                row["bot_score"] = ask_score(row["bot_p"], truth)
            if has_dist:
                label = answer_label(post_id, answer)
                row["zero_dist_score"], cut = dist_score(zero_d, label)
                if cut:
                    row["notes"].append(f"제0호가 정답 칸에 0%를 줘서 0.1%로 보고 계산")
                if bot_d is not None:
                    row["bot_dist_score"], cut = dist_score(bot_d, label)
                    if cut:
                        row["notes"].append(f"봇이 정답 칸에 0.1% 아래를 줘서 0.1%로 보고 계산")
        rows.append(row)

    both = [r for r in rows if r["zero_score"] is not None and r["bot_score"] is not None]
    both_dist = [r for r in rows if r["zero_dist_score"] is not None and r["bot_dist_score"] is not None]
    totals = {
        "ask": _totals([(r["zero_score"], r["bot_score"]) for r in both]),
        "dist": _totals([(r["zero_dist_score"], r["bot_dist_score"]) for r in both_dist]),
        "scored": sum(r["state"] == "채점" for r in rows),
        "waiting": sum(r["state"] == "대기" for r in rows),
        "void": sum(r["state"] == "무효" for r in rows),
        "bot_unscored": sum(r["state"] == "채점" and r["bot_score"] is None for r in rows),
    }
    return {"rows": rows, "totals": totals}


# ---- 표 ------------------------------------------------------------------------------


def _num(value) -> str:
    return "-" if value is None else f"{value:.2f}"


def _pct(value) -> str:
    return "-" if value is None else f"{value * 100:.1f}%"


def _answer_cell(row: dict) -> str:
    if row["state"] != "채점":
        return row["state"]
    return f"{row['answer']} ({'예' if row['truth'] else '아니오'})"


def render_md(result: dict, commit: str | None = None, now: datetime | None = None) -> str:
    now = now or datetime.now(timezone.utc)
    t = result["totals"]
    lines = [
        "# 제0호 대 봇 채점표 (F090)",
        "",
        f"- 채점 시각: {now.astimezone(zc.KST):%Y-%m-%d %H:%M} KST",
    ]
    if commit:
        lines.append(f"- 커밋: {commit}")
    lines += [
        f"- 제0호 봉인 지문: {ZERO_SHA256[:8]}… 그대로 (predictions/2026-12-05-zero.json)",
        "- 봇 예측: test-results 가지 zero/<번호>.json (F087 그림자 예측, 마감 전 기록만 비교)",
        "- 정답: predictions/zero_criteria.json 정답 칸 (F089, 해결 예정 시각 뒤 공개 출처로 확인한 것만)",
        "- 질문 꼴 점수 = 100 − 100 × (p − 정답)². p는 제0호 질문 꼴에 대한 확률, 정답은 예 1·아니오 0. "
        "50%면 늘 75점, 높을수록 좋아요.",
        "- 선택지 전체 점수 = 100 × ln(정답 칸 확률 × 칸 수) ÷ ln(칸 수). 고르게 주면 0점, 정답에 100%면 100점. "
        "제0호에 분포가 있는 6문제만, 단계형은 제0호가 나눈 칸으로 봇 분포를 묶어요.",
        "",
        "## 합계",
        "",
        "둘 다 점수를 받은 문제만 평균 내요.",
        "",
        "| 점수 | 채점한 문제 | 제0호 평균 | 봇 평균 | 앞섬 |",
        "| --- | --- | --- | --- | --- |",
    ]
    for key, name in (("ask", "질문 꼴"), ("dist", "선택지 전체")):
        s = t[key]
        lines.append(f"| {name} | {s['n']} | {_num(s['zero_avg'])} | {_num(s['bot_avg'])} | {s['lead']} |")
    lines += [
        "",
        f"- 채점 {t['scored']}개 · 대기 {t['waiting']}개 · 무효 {t['void']}개 · "
        f"정답은 있는데 봇 예측이 없어 빠진 문제 {t['bot_unscored']}개",
        "",
        "## 문제별 (해결 예정 순, 시각은 한국 시각)",
        "",
        "| 번호 | 해결 예정 | 질문 꼴 (제0호) | 정답 | 제0호 p | 봇 p | 제0호 점수 | 봇 점수 | 선택지 전체 (제0호 / 봇) | 메모 |",
        "| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |",
    ]
    for r in result["rows"]:
        resolve = zc.parse_time(r["resolve"]).astimezone(zc.KST)
        dist = "-" if r["zero_dist_score"] is None else f"{_num(r['zero_dist_score'])} / {_num(r['bot_dist_score'])}"
        notes = "; ".join(r["notes"]) or "-"
        lines.append(
            f"| [{r['id']}](https://www.metaculus.com/questions/{r['id']}/) | {resolve:%Y-%m-%d %H:%M} | {r['ask']} | "
            f"{_answer_cell(r)} | {_pct(r['zero_p'])} | {_pct(r['bot_p'])} | {_num(r['zero_score'])} | "
            f"{_num(r['bot_score'])} | {dist} | {notes} |"
        )
    return "\n".join(lines) + "\n"


# ---- 명령 ----------------------------------------------------------------------------


def main(argv=None, now: datetime | None = None) -> int:
    parser = argparse.ArgumentParser(description="제0호 대 봇 채점표 (F090)")
    parser.add_argument("--zero", default=str(ZERO_FILE), help="제0호 봉인 파일")
    parser.add_argument("--criteria", default=str(CRITERIA_FILE), help="판정 근거 파일(정답 칸)")
    parser.add_argument("--shadow-dir", required=True, help="그림자 봇 예측 폴더(zero/<번호>.json)")
    parser.add_argument("--out", required=True, help="zero_score.md·zero_score.json을 쓸 폴더")
    parser.add_argument("--commit", default=None, help="표에 적을 커밋")
    args = parser.parse_args(argv)
    now = now or datetime.now(timezone.utc)
    try:
        zero = load_sealed(Path(args.zero))
        result = score(zero, zc.load(Path(args.criteria)), load_shadows(args.shadow_dir), now=now)
    except (ValueError, KeyError, TypeError, OSError) as err:
        print(f"제0호 대 봇 채점 멈춤: {err}", file=sys.stderr)
        return 1
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    (out / "zero_score.md").write_text(render_md(result, commit=args.commit, now=now), encoding="utf-8")
    data = {
        "format": FORMAT,
        "scored_at": now.astimezone(zc.KST).isoformat(timespec="minutes"),
        "commit": args.commit,
        "zero_sha256": ZERO_SHA256,
        **result,
    }
    (out / "zero_score.json").write_text(json.dumps(data, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    t = result["totals"]
    print(
        f"제0호 대 봇 채점: 채점 {t['scored']} · 대기 {t['waiting']} · 무효 {t['void']} · "
        f"질문 꼴 평균 제0호 {_num(t['ask']['zero_avg'])} 대 봇 {_num(t['ask']['bot_avg'])} ({t['ask']['lead']})"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
