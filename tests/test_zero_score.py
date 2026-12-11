"""제0호 대 봇 채점표 시험 (F090).

제0호 봉인 예측(predictions/2026-12-05-zero.json)과 그림자 봇 예측(test-results 가지 zero/<번호>.json,
F087)을 같은 식으로 채점해요. 정답은 판정 근거 파일(predictions/zero_criteria.json, F089)의 정답 칸이에요.

- 질문 꼴 점수 = 100 − 100 × (p − 정답)². p는 제0호 질문 꼴('ask')에 대한 확률, 정답은 예 1·아니오 0.
- 선택지 전체 점수 = 100 × ln(정답 칸 확률 × 칸 수) ÷ ln(칸 수) (backtest/scoring.py 객관식 기준 점수).
  제0호에 선택지 전체 분포(dist)가 있는 6문제만 해요. 단계형은 제0호가 나눈 칸으로 봇 분포를 묶어요.

시험에 쓰는 봇 예측은 test-results 가지(f001bad)의 zero/<번호>.json을 그대로 옮긴 것이에요
(tests/fixtures/zero_shadow/). 기대값은 계산기로 따로 계산해 숫자로 적었어요.
"""
from __future__ import annotations

import copy
import hashlib
import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from backtest import zero_score as zs

ROOT = Path(__file__).resolve().parent.parent
ZERO_FILE = ROOT / "predictions" / "2026-12-05-zero.json"
CRITERIA_FILE = ROOT / "predictions" / "zero_criteria.json"
SHADOW_DIR = ROOT / "tests" / "fixtures" / "zero_shadow"
KST = timezone(timedelta(hours=9))

SEALED_SHA256 = "4f52ff5f400c53e687f98cfa8abf016bcbe9b52d443e6a76b308a53dddd7b054"
SEALED_IDS = {46801, 46800, 45216, 46720, 46333, 46310, 46082, 45619}
BEFORE_ALL = datetime(2026, 12, 9, 10, 0, tzinfo=KST)
AFTER_ALL = datetime(2027, 2, 1, tzinfo=KST)


def zero_data() -> dict:
    return json.loads(ZERO_FILE.read_text(encoding="utf-8"))


def criteria() -> dict:
    return json.loads(CRITERIA_FILE.read_text(encoding="utf-8"))


def shadows() -> dict:
    return zs.load_shadows(SHADOW_DIR)


def blank_criteria() -> dict:
    """진짜 판정 근거 파일에서 정답 칸만 비운 것. 뒷 세션이 정답을 채워도 이 시험들은 그대로예요."""
    data = criteria()
    for q in data["questions"]:
        for key in ("answer", "answer_source", "answer_checked"):
            q[key] = None
    return data


def with_answers(answers: dict) -> dict:
    data = blank_criteria()
    for q in data["questions"]:
        if q["id"] in answers:
            q["answer"] = answers[q["id"]]
            q["answer_source"] = "https://example.com/answer"
            q["answer_checked"] = "2027-01-31"
    return data


def scored(answers: dict, *, records=None, now=AFTER_ALL) -> dict:
    return zs.score(zero_data(), with_answers(answers), shadows() if records is None else records, now=now)


def row(result: dict, post_id: int) -> dict:
    found = [r for r in result["rows"] if r["id"] == post_id]
    assert len(found) == 1
    return found[0]


# ---- 봉인 지문 --------------------------------------------------------------------------


def test_sealed_file_fingerprint_is_unchanged():
    assert hashlib.sha256(ZERO_FILE.read_bytes()).hexdigest() == SEALED_SHA256
    assert zs.ZERO_SHA256 == SEALED_SHA256


def test_tampered_sealed_file_is_refused(tmp_path):
    tampered = tmp_path / "zero.json"
    tampered.write_bytes(ZERO_FILE.read_bytes().replace(b'"p":0.53', b'"p":0.63'))
    assert tampered.read_bytes() != ZERO_FILE.read_bytes()
    with pytest.raises(ValueError, match="지문"):
        zs.load_sealed(tampered)
    assert zs.load_sealed(ZERO_FILE)["q"][0]["id"] == 46801


def test_cli_stops_on_tampered_sealed_file(tmp_path, capsys):
    tampered = tmp_path / "zero.json"
    tampered.write_bytes(ZERO_FILE.read_bytes().replace(b'"p":0.4,', b'"p":0.5,'))
    assert tampered.read_bytes() != ZERO_FILE.read_bytes()
    code = zs.main(["--zero", str(tampered), "--shadow-dir", str(SHADOW_DIR), "--out", str(tmp_path / "out")])
    assert code != 0
    assert "지문" in capsys.readouterr().err
    assert not (tmp_path / "out" / "zero_score.md").exists()


# ---- 짝 지은 표 (제0호 한국어 선택지 ↔ 봇 영어 선택지, 단계형 칸) ---------------------------


def test_pairs_cover_exactly_the_eight_sealed_questions():
    assert set(zs.PAIRS) == SEALED_IDS
    assert {q["id"] for q in zero_data()["q"]} == SEALED_IDS


def test_zero_ask_p_equals_its_own_dist_on_the_yes_side():
    """짝 표가 틀리면(예: '6개 이상'에 5개를 넣음) 제0호 p와 제0호 분포 합이 어긋나요."""
    checked = 0
    for q in zero_data()["q"]:
        if q["dist"] is None:
            continue
        dist = zs.zero_dist(q["id"], q)
        yes = zs.yes_labels(q["id"])
        assert yes and set(yes) < set(dist)
        assert sum(dist[label] for label in yes) == pytest.approx(q["p"], abs=1e-9), q["id"]
        assert sum(dist.values()) == pytest.approx(1.0, abs=1e-9)
        checked += 1
    assert checked == 6


def test_option_names_match_criteria_and_bot_exactly():
    records = shadows()
    for q in criteria()["questions"]:
        if q["type"] != "multiple_choice":
            continue
        zero_q = next(z for z in zero_data()["q"] if z["id"] == q["id"])
        assert set(zs.zero_dist(q["id"], zero_q)) == set(q["options"])
        bot_names = [o["name"] for o in records[q["id"]]["prediction"]["options"]]
        assert set(zs.bot_dist(q["id"], records[q["id"]]["prediction"])) == set(bot_names) == set(q["options"])


@pytest.mark.parametrize("post_id", [45619, 46333])
def test_integer_buckets_hold_each_value_exactly_once(post_id):
    rng = next(q for q in criteria()["questions"] if q["id"] == post_id)["range"]
    for value in range(rng["min"] - 20, rng["max"] + 21):
        assert len([label for label in zs.PAIRS[post_id]["zero"] if zs.bucket_has(post_id, label, value)]) == 1, value


def test_answer_in_two_buckets_is_refused(monkeypatch):
    """짝 표 칸이 겹치면 정답 칸을 하나로 못 정해요. 조용히 앞 칸을 고르지 않고 멈춰요."""
    broken = copy.deepcopy(zs.PAIRS)
    broken[46333]["zero"]["69 이상"] = (68, None)  # '68' 칸과 겹침
    monkeypatch.setattr(zs, "PAIRS", broken)
    with pytest.raises(ValueError, match="하나로"):
        zs.answer_label(46333, 68)
    assert zs.answer_label(46333, 70) == "69 이상"


def test_binary_questions_have_no_dist():
    for q in zero_data()["q"]:
        if zs.PAIRS[q["id"]]["kind"] == "binary":
            assert q["dist"] is None


# ---- 봇의 질문 꼴 확률 (실제 기록된 예측) -----------------------------------------------


@pytest.mark.parametrize(
    "post_id, expected, tol",
    [
        (46801, 0.2775, 1e-9),  # 선택지 6·7·8 합 (0.1175 + 0.09 + 0.07)
        (46800, 0.256, 1e-9),  # San Antonio Spurs
        (45216, 0.47, 1e-9),  # Javokhir Sindarov
        (46310, 0.158, 1e-9),  # Zero, including trace
        (46720, 0.38, 1e-9),
        (46082, 0.02, 1e-9),
        (46333, 0.1076, 5e-5),  # 1 − 65.5까지 누적(0.892352671)
        (45619, 0.5989, 5e-5),  # 1 − 4.5까지 누적(0.4010854545)
    ],
)
def test_bot_ask_p_from_recorded_predictions(post_id, expected, tol):
    assert zs.bot_ask_p(post_id, shadows()[post_id]["prediction"]) == pytest.approx(expected, abs=tol)


def test_bot_bucket_dist_from_cdf():
    dist = zs.bot_dist(46333, shadows()[46333]["prediction"])
    assert dist["64 이하"] == pytest.approx(0.8657333549, abs=1e-9)  # 64.5까지 누적 (범위 아래 포함)
    assert dist["65 (지금 그대로)"] == pytest.approx(0.892352671 - 0.8657333549, abs=1e-9)
    assert dist["69 이상"] == pytest.approx(1 - 0.9037230968, abs=1e-9)  # 1 − 68.5까지 누적, 범위 위 포함
    assert sum(dist.values()) == pytest.approx(1.0, abs=1e-9)


# ---- 손 계산 예시 -----------------------------------------------------------------------


def test_hand_example_46801_yes():
    r = row(scored({46801: "6"}), 46801)
    assert r["state"] == "채점" and r["truth"] is True
    assert r["zero_p"] == pytest.approx(0.53)
    assert round(r["zero_score"], 2) == 77.91  # 100 − 100 × 0.47²
    assert round(r["bot_score"], 2) == 47.80  # 100 − 100 × 0.7225²


def test_hand_example_46801_no():
    r = row(scored({46801: "Less than 4"}), 46801)
    assert r["truth"] is False
    assert round(r["zero_score"], 2) == 71.91
    assert round(r["bot_score"], 2) == 92.30


@pytest.mark.parametrize("answer, truth", [("4", False), ("5", False), ("6", True), ("7", True), ("8", True)])
def test_46801_yes_means_six_or_more(answer, truth):
    assert row(scored({46801: answer}), 46801)["truth"] is truth


def test_hand_example_46720_binary_yes():
    r = row(scored({46720: "예"}), 46720)
    assert round(r["zero_score"], 2) == 81.51  # 100 − 100 × 0.43²
    assert round(r["bot_score"], 2) == 61.56  # 100 − 100 × 0.62²
    assert r["zero_dist_score"] is None and r["bot_dist_score"] is None


def test_hand_example_46720_binary_no():
    r = row(scored({46720: "아니오"}), 46720)
    assert r["truth"] is False
    assert round(r["zero_score"], 2) == 67.51  # 100 − 100 × 0.57²
    assert round(r["bot_score"], 2) == 85.56  # 100 − 100 × 0.38²


def test_full_distribution_46801_answer_6():
    r = row(scored({46801: "6"}), 46801)
    assert round(r["zero_dist_score"], 2) == 20.35  # 100 × ln(0.24 × 6) ÷ ln 6
    assert round(r["bot_dist_score"], 2) == -19.51  # 100 × ln(0.1175 × 6) ÷ ln 6


def test_zero_percent_on_the_answer_is_cut_at_0_1_percent():
    """제0호는 76ers에 0%를 줬어요. 그대로면 ln(0) = −무한대라, Metaculus가 받는 가장 작은 값 0.1%로 봐요."""
    r = row(scored({46800: "Philadelphia 76ers"}), 46800)
    assert round(r["zero_dist_score"], 2) == -285.53  # 100 × ln(0.001 × 6) ÷ ln 6
    assert round(r["bot_dist_score"], 2) == -34.39  # 100 × ln(0.09 × 6) ÷ ln 6
    assert any("0.1%" in note for note in r["notes"])
    assert round(r["zero_score"], 2) == 79.75  # 스퍼스 우승 아님: 100 − 100 × 0.45²
    assert round(r["bot_score"], 2) == 93.45  # 100 − 100 × 0.256²


def test_discrete_45619_answer_5():
    r = row(scored({45619: 5}), 45619)
    assert r["truth"] is True
    assert round(r["zero_score"], 2) == 64.00  # 100 − 100 × 0.6²
    assert round(r["bot_score"], 2) == 83.91
    assert round(r["zero_dist_score"], 2) == 19.80  # 100 × ln(0.21 × 7) ÷ ln 7
    assert round(r["bot_dist_score"], 2) == 16.73  # 5개 칸 = 0.5989 − 0.4011


def test_discrete_46333_above_buckets_answer_70():
    r = row(scored({46333: 70}), 46333)
    assert r["truth"] is True
    assert round(r["zero_score"], 2) == 55.11
    assert round(r["bot_score"], 2) == 20.37
    assert round(r["zero_dist_score"], 2) == -40.96  # '69 이상' 0.08
    assert round(r["bot_dist_score"], 2) == -30.63  # '69 이상' = 1 − 0.9037230968 (68.5까지 누적)


def test_discrete_46333_below_range_answer_45():
    """열린 아래 경계라 범위 밖 정답도 나올 수 있어요. '64 이하' 칸에 들어가요."""
    r = row(scored({46333: 45}), 46333)
    assert r["truth"] is False
    assert round(r["zero_score"], 2) == 89.11
    assert round(r["bot_score"], 2) == 98.84
    assert round(r["zero_dist_score"], 2) == -48.42
    assert round(r["bot_dist_score"], 2) == 91.95


# ---- 대기·무효·합계 ---------------------------------------------------------------------


def test_no_answers_means_all_waiting():
    result = zs.score(zero_data(), blank_criteria(), shadows(), now=BEFORE_ALL)
    assert [r["state"] for r in result["rows"]] == ["대기"] * 8
    assert all(r["zero_score"] is None and r["bot_score"] is None for r in result["rows"])
    assert result["totals"]["ask"]["n"] == 0
    assert result["totals"]["ask"]["lead"] == "-"
    assert result["totals"]["waiting"] == 8


def test_rows_are_in_resolve_order():
    result = zs.score(zero_data(), blank_criteria(), shadows(), now=BEFORE_ALL)
    assert [r["id"] for r in result["rows"]] == [46801, 46800, 45216, 46720, 46333, 46082, 46310, 45619]


def test_void_answer_is_left_out():
    result = scored({46720: "무효"})
    r = row(result, 46720)
    assert r["state"] == "무효"
    assert r["zero_score"] is None and r["bot_score"] is None
    assert result["totals"]["ask"]["n"] == 0
    assert result["totals"]["void"] == 1


def test_totals_average_only_scored_rows():
    result = scored({46801: "6", 46720: "예"})
    ask = result["totals"]["ask"]
    assert ask["n"] == 2
    assert round(ask["zero_avg"], 2) == 79.71  # (77.91 + 81.51) ÷ 2
    assert round(ask["bot_avg"], 2) == 54.68  # (47.799375 + 61.56) ÷ 2
    assert ask["lead"] == "제0호"
    dist = result["totals"]["dist"]
    assert dist["n"] == 1  # 46720은 분포가 없어요
    assert round(dist["zero_avg"], 2) == 20.35
    assert round(dist["bot_avg"], 2) == -19.51
    assert result["totals"]["waiting"] == 6


def test_real_criteria_file_scores_with_real_clock():
    """진짜 판정 근거 파일(채운 정답 포함)을 지금 시각으로 채점해도 멈추지 않아요.
    해결 예정 전에 적은 정답이나 선택지에 없는 정답이 들어가면 여기서 깨져요."""
    result = zs.score(zero_data(), criteria(), shadows(), now=datetime.now(KST))
    filled = [q["id"] for q in criteria()["questions"] if q.get("answer") is not None]
    assert sorted(r["id"] for r in result["rows"] if r["state"] != "대기") == sorted(filled)


def test_lead_goes_to_bot_when_bot_is_higher():
    assert scored({46801: "Less than 4"})["totals"]["ask"]["lead"] == "봇"


def test_answer_before_resolve_time_is_refused():
    """판정 근거 검사(F089)를 그대로 써요. 해결 예정 시각 전에 적은 정답으로는 채점하지 않아요."""
    with pytest.raises(ValueError, match="해결 예정"):
        zs.score(zero_data(), with_answers({46801: "6"}), shadows(), now=BEFORE_ALL)


def test_unknown_option_answer_is_refused():
    with pytest.raises(ValueError, match="선택지"):
        scored({46801: "Nine"})


# ---- 봇 예측이 없거나 늦은 문제 ---------------------------------------------------------


def test_missed_bot_record_is_not_scored_and_left_out_of_head_to_head():
    records = shadows()
    records[46801] = {**records[46801], "status": "missed", "prediction": None, "forecast_at": None}
    result = scored({46801: "6"}, records=records)
    r = row(result, 46801)
    assert r["bot_state"] == "놓침"
    assert round(r["zero_score"], 2) == 77.91
    assert r["bot_score"] is None and r["bot_dist_score"] is None
    assert result["totals"]["ask"]["n"] == 0
    assert result["totals"]["bot_unscored"] == 1


def test_bot_forecast_after_close_is_not_scored():
    """마감 뒤 예측은 정답을 엿볼 수 있어서(9조) 비교하지 않아요. 마감은 판정 근거 파일 기준이에요."""
    records = shadows()
    records[46801] = {**records[46801], "forecast_at": "2026-12-10T00:00:00+00:00"}  # 마감 12-09 23:59 UTC 뒤
    r = row(scored({46801: "6"}, records=records), 46801)
    assert r["bot_state"] == "마감 뒤"
    assert r["bot_score"] is None


def test_bot_forecast_one_minute_before_close_is_scored():
    records = shadows()
    records[46801] = {**records[46801], "forecast_at": "2026-12-09T23:58:00+00:00"}
    r = row(scored({46801: "6"}, records=records), 46801)
    assert r["bot_state"] == "예측"
    assert round(r["bot_score"], 2) == 47.80


def test_missing_bot_record():
    records = shadows()
    del records[46720]
    r = row(scored({46720: "예"}, records=records), 46720)
    assert r["bot_state"] == "없음"
    assert r["bot_score"] is None


def test_bot_option_names_must_match():
    records = copy.deepcopy(shadows())
    records[46801]["prediction"]["options"][0]["name"] = "Fewer than 4"
    with pytest.raises(ValueError, match="선택지"):
        scored({46801: "6"}, records=records)


def test_load_shadows_reads_all_eight_records():
    records = shadows()
    assert set(records) == SEALED_IDS
    assert all(rec["status"] == "forecast" for rec in records.values())


def test_load_shadows_refuses_record_with_wrong_number(tmp_path):
    (tmp_path / "46801.json").write_text((SHADOW_DIR / "46800.json").read_text(encoding="utf-8"), encoding="utf-8")
    with pytest.raises(ValueError, match="46801"):
        zs.load_shadows(tmp_path)


# ---- 사람이 읽는 표와 명령 -------------------------------------------------------------


def test_md_shows_formula_fingerprint_totals_and_rows():
    text = zs.render_md(scored({46801: "6"}), commit="abc1234", now=AFTER_ALL)
    assert text.startswith("# 제0호 대 봇 채점표")
    assert "4f52ff5f" in text and "그대로" in text
    assert "100 − 100 × (p − 정답)²" in text
    assert "abc1234" in text
    assert "## 합계" in text and "## 문제별" in text
    line = next(line for line in text.splitlines() if line.startswith("| [46801]"))
    assert "77.91" in line and "47.80" in line and "20.35" in line and "-19.51" in line
    assert len([line for line in text.splitlines() if line.startswith("| [") and "| 대기 |" in line]) == 7
    assert "| 질문 꼴 | 1 | 77.91 | 47.80 | 제0호 |" in text


def test_cli_writes_md_and_json(tmp_path, capsys):
    blank = tmp_path / "criteria.json"
    blank.write_text(json.dumps(blank_criteria(), ensure_ascii=False), encoding="utf-8")
    out = tmp_path / "out"
    code = zs.main(
        ["--criteria", str(blank), "--shadow-dir", str(SHADOW_DIR), "--out", str(out), "--commit", "abc1234"],
        now=BEFORE_ALL,
    )
    assert code == 0
    data = json.loads((out / "zero_score.json").read_text(encoding="utf-8"))
    assert data["format"] == "nunchi-zero-score-v1"
    assert data["zero_sha256"] == SEALED_SHA256
    assert data["commit"] == "abc1234"
    assert len(data["rows"]) == 8
    assert (out / "zero_score.md").read_text(encoding="utf-8").startswith("# 제0호 대 봇 채점표")
    assert "대기 8" in capsys.readouterr().out


def test_cli_scores_filled_answers(tmp_path):
    filled = tmp_path / "criteria.json"
    filled.write_text(json.dumps(with_answers({46801: "6"}), ensure_ascii=False), encoding="utf-8")
    out = tmp_path / "out"
    code = zs.main(["--criteria", str(filled), "--shadow-dir", str(SHADOW_DIR), "--out", str(out)], now=AFTER_ALL)
    assert code == 0
    data = json.loads((out / "zero_score.json").read_text(encoding="utf-8"))
    assert data["totals"]["ask"]["n"] == 1
    assert round(data["totals"]["ask"]["zero_avg"], 2) == 77.91


def test_cli_stops_on_bad_answer(tmp_path, capsys):
    filled = tmp_path / "criteria.json"
    filled.write_text(json.dumps(with_answers({46801: "6"}), ensure_ascii=False), encoding="utf-8")
    code = zs.main(["--criteria", str(filled), "--shadow-dir", str(SHADOW_DIR), "--out", str(tmp_path / "o")], now=BEFORE_ALL)
    assert code != 0
    assert "해결 예정" in capsys.readouterr().err
