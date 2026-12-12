"""채점 실행기 시험 (F016).

`uv run python -m backtest.run --dry-run` 이 봇을 문제 세트에 돌려 문제별·전체 점수표 파일을 만드는지 봐요.

- 문제는 backtest/collect.py가 저장하는 모양(nunchi-backtest-question/1) 그대로 받아요.
  진짜 문제를 받을 길이 열리면 같은 코드로 바로 채점해요.
- 건식 실행은 가짜 문제 4개(tests/fixtures)에 지어낸 정답을 붙여 써요:
  예/아니오 'no', 숫자 523000, 단계형 3, 객관식 'Green Party'.
- 봇에게는 정답을 주지 않아요. 원문에 정답이 들어 있으면 돌리기 전에 멈춰요.

기대값은 주석의 손 계산 그대로예요(소수 40자리 계산으로 다시 맞춤). 코드로 기대값을 만들지 않아요.
- 예/아니오 기준 점수 = 100 × (log₂ 일어난 쪽 확률 + 1), Brier = (p - 결과)², 로그 = ln(일어난 쪽 확률)
- 숫자·단계형 기준 점수 = 50 × ln(정답 칸 확률 ÷ 기준 확률)
- 객관식 기준 점수 = 100 × ln(정답 확률 × N) ÷ ln N
"""
from __future__ import annotations

import copy
import json
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

from backtest import run as bt
from backtest.collect import FORMAT as QUESTION_FORMAT

ROOT = Path(__file__).resolve().parent.parent

# ---- 손으로 만든 예측 (가짜 봇이 이렇게 말했다고 쳐요) ------------------------------------

# 숫자형 가짜 문제: 범위 10만~90만, 200칸, 아래 닫힘·위 열림 → 기준 확률 0.95 ÷ 200 = 0.00475.
# 앞 100칸에 0.0025씩(합 0.25), 뒤 100칸에 0.007씩(합 0.7), 범위 위 0.05.
NUMERIC_CDF = [0.0025 * i for i in range(101)] + [0.25 + 0.007 * i for i in range(1, 101)]
# 단계형 가짜 문제: 0~12개, 13칸, 위 열림 → 기준 확률 0.95 ÷ 13.
# 값 3(넷째 칸)에 0.4, 나머지 12칸에 0.55/12씩, 범위 위 0.05.
_OTHER = 0.55 / 12
DISCRETE_CDF = [0.0]
for _k in range(1, 14):
    DISCRETE_CDF.append(DISCRETE_CDF[-1] + (0.4 if _k == 4 else _OTHER))

HAND_PREDICTIONS = {
    "binary": 0.8,
    "numeric": NUMERIC_CDF,
    "discrete": DISCRETE_CDF,
    "multiple_choice": {"Blue Party": 0.4, "Green Party": 0.3, "Orange Party": 0.2, "Other": 0.1},
}

# 가짜 정답 (binary 'no', 숫자 523000, 단계형 3, 객관식 Green Party)일 때 손 계산
HAND_SCORES = {
    # 80%인데 '아니오': 100 × (log₂ 0.2 + 1) = 100 × (-2.321928 + 1)
    "binary": -132.19280949,
    # 523000은 위치 (523000-100000)/800000 = 0.52875 → 107번째 칸(뒤 100칸 쪽), 칸 확률 0.007
    # 50 × ln(0.007 ÷ 0.00475) = 50 × ln(1.473684) = 50 × 0.387766
    "numeric": 19.38827655,
    # 값 3 → 칸 확률 0.4: 50 × ln(0.4 ÷ (0.95/13)) = 50 × ln(5.473684) = 50 × 1.699952
    "discrete": 84.99759600,
    # Green 0.3: 100 × ln(1.2) ÷ ln 4 = 100 × 0.263034 ÷ 2
    "multiple_choice": 13.15172029,
}
# 네 점수의 평균: (-132.192809 + 19.388277 + 84.997596 + 13.151720) ÷ 4
HAND_MEAN = -3.66380416


def _hand_report(question):
    return SimpleNamespace(prediction=copy.deepcopy(HAND_PREDICTIONS[question.question_type]), errors=[])


class RecordingForecaster:
    """손으로 만든 예측을 돌려주고, 받은 문제를 적어 두는 가짜 봇."""

    def __init__(self, make_report=_hand_report):
        self.make_report = make_report
        self.seen: list = []

    def __call__(self, questions):
        self.seen.extend(questions)
        return [self.make_report(q) for q in questions]


def _row(run, post_id):
    for row in run.rows:
        if row.post_id == post_id:
            return row
    raise AssertionError(f"{post_id}번 줄이 점수표에 없어요")


# ---- 가짜 문제 세트 -----------------------------------------------------------------


def test_fixture_records_use_collect_format_with_made_up_answers():
    records = bt.fixture_records()
    assert [r["post_id"] for r in records] == [900001, 900002, 900003, 900004]
    assert [r["type"] for r in records] == ["binary", "numeric", "discrete", "multiple_choice"]
    assert [r["resolution"] for r in records] == ["no", "523000.0", "3", "Green Party"]
    for record in records:
        assert record["format"] == QUESTION_FORMAT
        assert record["post"]["question"]["resolution"] is None  # 원문에는 정답이 없어요
        assert record["close_time"]
        assert record["title"] == record["post"]["question"]["title"]


def test_fixture_records_are_fresh_copies():
    first = bt.fixture_records()
    first[0]["resolution"] = "yes"
    first[0]["post"]["question"]["title"] = "바뀜"
    second = bt.fixture_records()
    assert second[0]["resolution"] == "no"
    assert second[0]["post"]["question"]["title"] != "바뀜"


# ---- 문제별 점수 (손 계산) ------------------------------------------------------------


@pytest.fixture(scope="module")
def hand_run():
    return bt.run_backtest(bt.fixture_records(), RecordingForecaster(), mode="test", question_set="손 계산")


@pytest.mark.parametrize(
    "post_id, kind", [(900001, "binary"), (900002, "numeric"), (900003, "discrete"), (900004, "multiple_choice")]
)
def test_each_question_gets_hand_calculated_baseline_score(hand_run, post_id, kind):
    row = _row(hand_run, post_id)
    assert row.type == kind
    assert row.status == bt.SCORED
    assert row.baseline_score == pytest.approx(HAND_SCORES[kind], abs=1e-6)


def test_binary_row_also_has_brier_and_log_score(hand_run):
    row = _row(hand_run, 900001)
    assert row.brier == pytest.approx(0.64)  # (0.8 - 0)²
    assert row.log_score == pytest.approx(-1.60943791)  # ln 0.2


def test_non_binary_rows_have_no_brier_or_log(hand_run):
    for post_id in (900002, 900003, 900004):
        row = _row(hand_run, post_id)
        assert row.brier is None and row.log_score is None


def test_overall_mean_is_mean_of_question_scores(hand_run):
    summary = hand_run.summary()
    assert summary["total"] == 4
    assert summary["scored"] == 4
    assert summary["forecast_failed"] == 0
    assert summary["score_failed"] == 0
    assert summary["mean_baseline"] == pytest.approx(HAND_MEAN, abs=1e-6)
    assert hand_run.ok


def test_means_by_type_average_only_that_type():
    # 예/아니오 문제 2개: 80%에 '예'(+67.807195)와 '아니오'(-132.192809) → 평균 -32.192809
    # Brier (0.04 + 0.64) ÷ 2 = 0.34, 로그 (ln 0.8 + ln 0.2) ÷ 2 = (-0.223144 - 1.609438) ÷ 2 = -0.916291
    records = bt.fixture_records()
    yes_record = copy.deepcopy(records[0])
    yes_record["post_id"] = 900011
    yes_record["resolution"] = "yes"
    run = bt.run_backtest([records[0], yes_record, records[3]], RecordingForecaster(), mode="test", question_set="x")
    by_type = run.summary()["by_type"]
    assert by_type["binary"]["count"] == 2
    assert by_type["binary"]["mean_baseline"] == pytest.approx(-32.19280949, abs=1e-6)
    assert by_type["binary"]["mean_brier"] == pytest.approx(0.34)
    assert by_type["binary"]["mean_log"] == pytest.approx(-0.91629073, abs=1e-6)
    assert by_type["multiple_choice"]["count"] == 1
    assert by_type["multiple_choice"]["mean_baseline"] == pytest.approx(13.15172029, abs=1e-6)
    # 없는 유형은 0개, 평균 없음
    assert by_type["numeric"] == {"count": 0, "mean_baseline": None}
    # 전체 평균: (-132.192809 + 67.807191 + 13.151720) ÷ 3 = -17.077966
    assert run.summary()["mean_baseline"] == pytest.approx(-17.07796623, abs=1e-6)


def test_numeric_prediction_object_with_cdf_is_read_like_the_template():
    # 봇의 숫자형 예측은 분포 객체예요. [p.percentile for p in 분포.cdf]를 점수에 넣어야 해요.
    def report(question):
        if question.question_type == "numeric":
            cdf = [SimpleNamespace(percentile=v, value=0.0) for v in NUMERIC_CDF]
            return SimpleNamespace(prediction=SimpleNamespace(cdf=cdf), errors=[])
        return _hand_report(question)

    run = bt.run_backtest(bt.fixture_records(), RecordingForecaster(report), mode="test", question_set="x")
    assert _row(run, 900002).baseline_score == pytest.approx(HAND_SCORES["numeric"], abs=1e-6)


# ---- 정답을 봇에게 주지 않기 ------------------------------------------------------------


def test_bot_gets_question_objects_without_answers():
    forecaster = RecordingForecaster()
    bt.run_backtest(bt.fixture_records(), forecaster, mode="test", question_set="x")
    assert [q.id_of_post for q in forecaster.seen] == [900001, 900002, 900003, 900004]
    assert all(q.resolution_string is None for q in forecaster.seen)


def test_record_whose_post_contains_the_answer_is_refused_before_the_bot_runs():
    records = bt.fixture_records()
    records[1]["post"]["question"]["resolution"] = "523000.0"
    forecaster = RecordingForecaster()
    with pytest.raises(ValueError, match="정답"):
        bt.run_backtest(records, forecaster, mode="test", question_set="x")
    assert forecaster.seen == []  # 한 문제도 봇에게 가지 않았어요


def test_raw_post_with_answer_is_refused_even_if_the_parser_drops_it(monkeypatch):
    # 문제 객체는 원문을 통째로(api_json) 들고 다녀요. 읽는 부품이 정답을 빼먹어도 원문 쪽 정답을 막아야 해요.
    from forecasting_tools.data_models.data_organizer import DataOrganizer

    real = DataOrganizer.get_question_from_post_json

    def drops_answer(post):
        clean = copy.deepcopy(post)
        clean["question"]["resolution"] = None
        return real(clean)

    monkeypatch.setattr(DataOrganizer, "get_question_from_post_json", staticmethod(drops_answer))
    records = bt.fixture_records()
    records[0]["post"]["question"]["resolution"] = "no"
    with pytest.raises(ValueError, match="정답"):
        bt.question_from_record(records[0])


def test_parsed_question_with_answer_is_refused(monkeypatch):
    # 원문은 깨끗한데 문제 객체에 정답이 들어가는 경우도 막아요.
    from forecasting_tools.data_models.data_organizer import DataOrganizer

    real = DataOrganizer.get_question_from_post_json

    def adds_answer(post):
        question = real(post)
        question.resolution_string = "no"
        return question

    monkeypatch.setattr(DataOrganizer, "get_question_from_post_json", staticmethod(adds_answer))
    with pytest.raises(ValueError, match="정답"):
        bt.question_from_record(bt.fixture_records()[0])


def test_record_type_must_match_the_post():
    records = bt.fixture_records()
    records[0]["type"] = "numeric"
    forecaster = RecordingForecaster()
    with pytest.raises(ValueError, match="유형"):
        bt.run_backtest(records, forecaster, mode="test", question_set="x")
    assert forecaster.seen == []


@pytest.mark.parametrize("bad_answer", ["annulled", "ambiguous", None, ""])
def test_unscorable_answer_is_refused_before_the_bot_runs(bad_answer):
    # 취소·애매·빈 정답은 채점할 수 없어요. 돈 들여 예측한 뒤에 알면 늦어요.
    records = bt.fixture_records()
    records[2]["resolution"] = bad_answer
    forecaster = RecordingForecaster()
    with pytest.raises(ValueError, match="정답"):
        bt.run_backtest(records, forecaster, mode="test", question_set="x")
    assert forecaster.seen == []


def test_empty_question_set_is_refused():
    with pytest.raises(ValueError, match="문제"):
        bt.run_backtest([], RecordingForecaster(), mode="test", question_set="x")


# ---- 실패한 문제 ----------------------------------------------------------------------


def test_failed_forecast_is_listed_and_left_out_of_means():
    def report(question):
        if question.question_type == "numeric":
            return RuntimeError("AI가 답을 안 함")
        return _hand_report(question)

    run = bt.run_backtest(bt.fixture_records(), RecordingForecaster(report), mode="test", question_set="x")
    row = _row(run, 900002)
    assert row.status == bt.FORECAST_FAILED
    assert row.baseline_score is None
    assert "AI가 답을 안 함" in row.note
    summary = run.summary()
    assert summary["scored"] == 3
    assert summary["forecast_failed"] == 1
    # (-132.192809 + 84.997596 + 13.151720) ÷ 3 = -11.347831
    assert summary["mean_baseline"] == pytest.approx(-11.34783107, abs=1e-6)
    assert not run.ok


def test_prediction_that_cannot_be_scored_is_listed_as_score_failure():
    def report(question):
        if question.question_type == "multiple_choice":
            # 선택지 하나가 빠진 예측
            return SimpleNamespace(prediction={"Blue Party": 0.5, "Green Party": 0.5}, errors=[])
        return _hand_report(question)

    run = bt.run_backtest(bt.fixture_records(), RecordingForecaster(report), mode="test", question_set="x")
    row = _row(run, 900004)
    assert row.status == bt.SCORE_FAILED
    assert row.baseline_score is None
    assert row.note
    assert run.summary()["score_failed"] == 1
    assert not run.ok


def test_minor_errors_are_noted_but_still_scored():
    def report(question):
        r = _hand_report(question)
        if question.question_type == "binary":
            r.errors = ["예측 5번 중 1번 실패"]
        return r

    run = bt.run_backtest(bt.fixture_records(), RecordingForecaster(report), mode="test", question_set="x")
    row = _row(run, 900001)
    assert row.status == bt.SCORED
    assert row.baseline_score == pytest.approx(HAND_SCORES["binary"], abs=1e-6)
    assert "작은 오류 1건" in row.note


def test_forecaster_must_answer_every_question():
    with pytest.raises(RuntimeError, match="4"):
        bt.run_backtest(
            bt.fixture_records(), lambda questions: [_hand_report(questions[0])], mode="test", question_set="x"
        )


# ---- 문제 폴더 읽기 (backtest/collect.py 저장 모양) ----------------------------------------


def _write_records(folder: Path, records):
    for record in records:
        (folder / f"{record['post_id']}.json").write_text(json.dumps(record, ensure_ascii=False), encoding="utf-8")


def test_load_records_reads_collect_files_sorted_by_post_id(tmp_path):
    records = bt.fixture_records()
    _write_records(tmp_path, reversed(records))
    (tmp_path / "README.md").write_text("설명", encoding="utf-8")  # json이 아닌 파일은 무시
    loaded = bt.load_records(tmp_path)
    assert [r["post_id"] for r in loaded] == [900001, 900002, 900003, 900004]
    assert loaded == records


def test_load_records_sorts_by_number_not_file_name(tmp_path):
    # 파일 이름 순서로는 '100.json'이 '99.json'보다 앞이에요. 글 번호(숫자) 순서여야 해요.
    first, second = bt.fixture_records()[:2]
    first["post_id"], second["post_id"] = 100, 99
    _write_records(tmp_path, [first, second])
    assert [r["post_id"] for r in bt.load_records(tmp_path)] == [99, 100]


def test_load_records_refuses_unknown_format(tmp_path):
    record = bt.fixture_records()[0]
    record["format"] = "something-else/1"
    _write_records(tmp_path, [record])
    with pytest.raises(ValueError, match="format"):
        bt.load_records(tmp_path)


def test_load_records_refuses_missing_field(tmp_path):
    record = bt.fixture_records()[0]
    del record["close_time"]
    _write_records(tmp_path, [record])
    with pytest.raises(ValueError, match="close_time"):
        bt.load_records(tmp_path)


def test_load_records_refuses_empty_folder(tmp_path):
    with pytest.raises(ValueError, match="문제"):
        bt.load_records(tmp_path)


# ---- 점수표 파일 ----------------------------------------------------------------------


def test_write_outputs_makes_markdown_and_json_score_tables(hand_run, tmp_path):
    paths = bt.write_outputs(hand_run, tmp_path / "out")
    md = (tmp_path / "out" / "scores.md").read_text(encoding="utf-8")
    data = json.loads((tmp_path / "out" / "scores.json").read_text(encoding="utf-8"))
    assert set(paths) == {tmp_path / "out" / "scores.md", tmp_path / "out" / "scores.json"}

    # 사람이 읽는 표: 전체 평균, 유형별 줄, 문제마다 한 줄
    assert "-3.7" in md  # 전체 평균 기준 점수
    for post_id in (900001, 900002, 900003, 900004):
        assert f"| {post_id} |" in md
    for label in ("예/아니오", "숫자", "단계형", "객관식"):
        assert label in md
    assert "+85.0" in md and "-132.2" in md and "+19.4" in md and "+13.2" in md

    # 기계가 읽는 표: 다음 채점과 비교할 때 씀
    assert data["format"] == bt.SCORES_FORMAT
    assert data["mode"] == "test"
    assert data["summary"]["mean_baseline"] == pytest.approx(HAND_MEAN, abs=1e-6)
    assert [row["post_id"] for row in data["rows"]] == [900001, 900002, 900003, 900004]
    assert data["rows"][0]["baseline_score"] == pytest.approx(HAND_SCORES["binary"], abs=1e-6)


def test_score_tables_do_not_publish_the_answers(hand_run, tmp_path):
    # 정답은 로그인해야 보이는 내용이라 점수표에 적지 않아요 (BLOCKED.md 질문 2).
    bt.write_outputs(hand_run, tmp_path)
    md = (tmp_path / "scores.md").read_text(encoding="utf-8")
    data = json.loads((tmp_path / "scores.json").read_text(encoding="utf-8"))
    assert "523000" not in md and "523000" not in json.dumps(data)
    assert all("resolution" not in row and "answer" not in row for row in data["rows"])
    assert "정답" not in md.split("## 문제별 점수")[1].splitlines()[2]  # 문제별 표 머리줄에 정답 칸 없음


def test_markdown_lists_failed_questions_with_reason(tmp_path):
    def report(question):
        if question.question_type == "discrete":
            return RuntimeError("가짜 실패")
        return _hand_report(question)

    run = bt.run_backtest(bt.fixture_records(), RecordingForecaster(report), mode="test", question_set="x")
    md = bt.format_markdown(run)
    assert "예측 실패" in md
    assert "가짜 실패" in md
    assert "3 / 4" in md


# ---- 건식 실행 (진짜 봇 흐름 + 가짜 AI) ---------------------------------------------------


@pytest.fixture(scope="module")
def dry_run():
    # 진짜 봇(main.py)이 가짜 AI로 4문제를 예측하고 채점해요. 몇 초 걸려서 한 번만 돌려요.
    return bt.run_backtest(bt.fixture_records(), bt.dryrun_forecaster, mode="dryrun", question_set="가짜 문제 4개")


def test_dry_run_scores_all_four_fixture_questions(dry_run):
    assert [row.status for row in dry_run.rows] == [bt.SCORED] * 4
    assert dry_run.ok


def test_dry_run_binary_score_matches_hand_calculation(dry_run):
    # 가짜 AI는 35%, 정답 '아니오' → 일어난 쪽 0.65
    row = _row(dry_run, 900001)
    assert row.baseline_score == pytest.approx(37.85116233, abs=1e-6)  # 100 × (log₂ 0.65 + 1)
    assert row.brier == pytest.approx(0.1225)  # 0.35²
    assert row.log_score == pytest.approx(-0.43078292)  # ln 0.65


def test_dry_run_multiple_choice_score_matches_hand_calculation(dry_run):
    # 가짜 AI는 4:3:2:1 → Green 0.3 → 100 × ln 1.2 ÷ ln 4
    assert _row(dry_run, 900004).baseline_score == pytest.approx(13.15172029, abs=1e-6)


def test_dry_run_numeric_and_discrete_scores_match_template_distribution(dry_run):
    # F096 뒤: 가짜 AI는 범위(아래 끝~위 끝)의 1·5·…·99% 지점을 고르게 말해서, 봇이 뜻한 분포는 범위 안에서
    # 고른 분포예요. 제출 분포가 봇이 뜻한 그대로라(정리 두 번 밀림 없음) 칸 확률을 손으로 셀 수 있어요.
    # 숫자 523000 칸(10만~90만, 200칸): 1/200 = 0.005 → 50 × ln(0.005 ÷ 0.00475) = +2.5647
    # 단계형 3 칸(0~12개, 13칸): 1/12 → 50 × ln((1/12) ÷ (0.95/13)) = +6.5668
    # (F096 전 템플릿 방식은 0.004990055 → +2.4651, 0.0830401 → +6.3905였어요.)
    assert _row(dry_run, 900002).baseline_score == pytest.approx(2.5646647, abs=1e-4)
    assert _row(dry_run, 900003).baseline_score == pytest.approx(6.5668001, abs=1e-4)


def test_dryrun_forecaster_refuses_network_attempts(monkeypatch):
    from bot import dryrun

    def leaky(questions):
        return dryrun.DryrunResult(questions=list(questions), reports=[], network_attempts=["connect x"])

    monkeypatch.setattr(dryrun, "run_dryrun", leaky)
    with pytest.raises(RuntimeError, match="인터넷"):
        bt.dryrun_forecaster(bt_questions())


def test_dryrun_forecaster_refuses_publishing(monkeypatch):
    from bot import dryrun

    def publishing(questions):
        return dryrun.DryrunResult(questions=list(questions), reports=[], published=True)

    monkeypatch.setattr(dryrun, "run_dryrun", publishing)
    with pytest.raises(RuntimeError, match="제출"):
        bt.dryrun_forecaster(bt_questions())


def bt_questions():
    return [bt.question_from_record(r) for r in bt.fixture_records()]


# ---- 명령줄 ---------------------------------------------------------------------------


def test_main_dry_run_writes_score_files(tmp_path, capsys):
    code = bt.main(["--dry-run", "--out", str(tmp_path)])
    assert code == 0
    assert (tmp_path / "scores.md").exists()
    assert (tmp_path / "scores.json").exists()
    out = capsys.readouterr().out
    assert "건식 실행" in out
    data = json.loads((tmp_path / "scores.json").read_text(encoding="utf-8"))
    assert data["mode"] == "dryrun"
    assert data["summary"]["scored"] == 4


def test_main_reads_question_folder(tmp_path):
    folder = tmp_path / "questions"
    folder.mkdir()
    _write_records(folder, bt.fixture_records()[:2])
    code = bt.main(["--dry-run", "--questions", str(folder), "--out", str(tmp_path / "out")])
    assert code == 0
    data = json.loads((tmp_path / "out" / "scores.json").read_text(encoding="utf-8"))
    assert [row["post_id"] for row in data["rows"]] == [900001, 900002]


def test_main_without_dry_run_does_not_run_the_real_ai(tmp_path, monkeypatch, capsys):
    # 진짜 AI 채점은 미래 엿보기 방지(F017)와 Actions 채점(F018) 다음에 열어요. 지금은 돈이 안 나가게 멈춰요.
    called = []
    monkeypatch.setattr(bt, "run_backtest", lambda *a, **k: called.append(1))
    code = bt.main(["--out", str(tmp_path)])
    assert code == 2
    assert called == []
    assert not (tmp_path / "scores.md").exists()
    assert "F017" in capsys.readouterr().out


def test_module_command_runs_without_network_or_keys(tmp_path):
    # 실제 명령 그대로: uv run python -m backtest.run --dry-run
    env = {k: v for k, v in __import__("os").environ.items() if "KEY" not in k and "TOKEN" not in k}
    proc = subprocess.run(
        [sys.executable, "-m", "backtest.run", "--dry-run", "--out", str(tmp_path)],
        cwd=ROOT,
        env=env,
        capture_output=True,
        text=True,
        timeout=300,
    )
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert (tmp_path / "scores.md").exists()
    assert "4 / 4" in (tmp_path / "scores.md").read_text(encoding="utf-8")
