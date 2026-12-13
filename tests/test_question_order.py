"""시험 실행 문제 차례 (F098).

까닭: 시험 실행은 비용 상한(1달러) 때문에 한 번에 약 3문제만 해요(문제당 약 0.32달러). 시험 구역 문제는
늘 같은 차례로 와서 F027 뒤 세 번 모두 46224(숫자)·46223(객관식)·45517(단계형)만 했고, 예/아니오(43327)는
12-12 19:09 뒤, 날짜형(43324)은 12-08 뒤 실제 AI로 한 번도 안 돌았어요.

고친 것(bot/question_order.py, main.py forecast_on_tournament): 시험 실행이면
1. 지난 시험 실행 기록(test-results 가지 runs/*.md의 '문제별 요약' 표)에서 문제마다 마지막으로 해 본 때를 읽고,
2. 가장 오래 안 해 본 유형부터(한 번도 안 해 본 유형이 맨 앞, 같으면 예/아니오 → 숫자 → 객관식 → 단계형 → 날짜),
3. 한 바퀴에 유형마다 한 문제씩(그 유형에서 가장 오래 안 해 본 문제부터) 줄 세워요.

손 계산은 각 시험 위에 적었어요. 시각은 runs 파일 이름의 시각(UTC)이에요.
"""
from __future__ import annotations

import asyncio
import json
import logging
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace

import pytest
import yaml
from forecasting_tools import DateQuestion, ForecastReport, MonetaryCostManager

from bot import config
from bot import question_order as qo
from bot import run_report
from bot.cost_guard import RunCostGuard
from bot.dryrun import block_network
from bot.fake_llm import FakeLlm, fake_llms
from bot.fixtures import load_fixture_question
from bot.question_lines import save_from_env

ROOT = Path(__file__).resolve().parent.parent
REAL_RUNS = ROOT / "tests" / "fixtures" / "f098" / "runs"
WORKFLOWS = ROOT / ".github" / "workflows"
MODES = ("tournament", "metaculus_cup", "test_questions")
FIVE_KINDS = {"binary", "numeric", "discrete", "multiple_choice", "date"}


def _utc(text: str) -> datetime:
    return datetime.strptime(text, "%Y%m%d-%H%M").replace(tzinfo=timezone.utc)


def _q(post_id: int, kind: str):
    """차례만 보는 시험용 문제 모양(번호와 유형만)."""
    return SimpleNamespace(id_of_post=post_id, question_type=kind, page_url=f"https://www.metaculus.com/questions/{post_id}")


def _ids(questions) -> list[int]:
    return [q.id_of_post for q in questions]


# ---- 지난 기록 읽기 ------------------------------------------------------------------

RUN_TEXT = """# 시험 실행 결과

- 실행 시작: 2026-12-13 13:20 KST (2026-12-13 04:20 UTC)

## 결과 요약

| [111](https://www.metaculus.com/questions/111/) | 숫자 | 제출함 | 표 밖이라 안 셈 | - | - |

## 문제별 요약 (예측 3줄, 실패 1줄, 건너뜀 2줄)

| 번호 | 유형 | 상태 | 최종 예측 | 비용 | 제목 |
| --- | --- | --- | --- | --- | --- |
| [46224](https://www.metaculus.com/questions/46224/) | 숫자 | 제출함 | 10%=7.75e+06 | $0.364 | What will net outlays… |
| [46223](https://www.metaculus.com/questions/46223/) | 객관식 | 제출함 (작은 오류 1건) | Democratic Party 65.8% | $0.276 | Which party… |
| [45517](https://www.metaculus.com/questions/45517/) | 단계형 | 만듦 (제출 안 함) | 10%=0.17 | $0.322 | What will… |
| [43327](https://www.metaculus.com/questions/43327/) | - | 실패 (ValueError: 무엇) | - | - | - |
| - | - | 실패 (까닭 모름) | - | - | - |
| [43325](https://www.metaculus.com/questions/43325/) | - | 건너뜀 (비용 상한) | - | - | - |
| [43324](https://www.metaculus.com/questions/43324/) | - | 건너뜀 (비용 상한) | - | - | - |

## 로그 끝부분 (최대 150줄)

| [222](https://www.metaculus.com/questions/222/) | 숫자 | 제출함 | 로그 속이라 안 셈 | - | - |
"""


def test_parse_run_file_counts_tried_rows_only_inside_the_table():
    # 제출함·작은 오류·만듦·실패는 '해 봄', 건너뜀은 '안 해 봄'. 표 밖(111, 222)과 번호 없는 줄은 안 셈.
    when, tried = qo.parse_run_file("20261213-0423-08a6177.md", RUN_TEXT)
    assert when == _utc("20261213-0423")
    assert tried == {46224, 46223, 45517, 43327}


@pytest.mark.parametrize(
    "name",
    [
        "backtest-20261208-0053-8dd6f0f.md",
        "collect-20261206-2200-7fbc522.md",
        "zero-20261207-1911-601a388.md",
        "zero-score-20261212-1249-4dd5d20.md",
        "latest.md",
        "20261213-0423-08a6177.txt",
        "2026121-0423-08a6177.md",
    ],
)
def test_parse_run_file_ignores_files_that_are_not_test_runs(name):
    assert qo.parse_run_file(name, RUN_TEXT) is None


def test_load_history_keeps_latest_time_per_question(tmp_path):
    (tmp_path / "20261212-1011-07ff2e0.md").write_text(RUN_TEXT, encoding="utf-8")
    later = RUN_TEXT.replace("[45517](https://www.metaculus.com/questions/45517/) | 단계형 | 만듦 (제출 안 함)",
                          "[45517](https://www.metaculus.com/questions/45517/) | - | 건너뜀 (비용 상한)")
    (tmp_path / "20261213-0423-08a6177.md").write_text(later, encoding="utf-8")
    (tmp_path / "backtest-20261214-0000-aaaaaaa.md").write_text(RUN_TEXT, encoding="utf-8")
    history = qo.load_history(tmp_path)
    assert history.runs_read == 2
    # 45517은 나중 실행에서 건너뛰었으니 앞 실행 시각 그대로.
    assert history.last_tried == {
        46224: _utc("20261213-0423"),
        46223: _utc("20261213-0423"),
        45517: _utc("20261212-1011"),
        43327: _utc("20261213-0423"),
    }


@pytest.mark.parametrize("folder", [None, "", "/no/such/folder/f098"])
def test_load_history_without_folder_is_empty_with_reason(folder):
    history = qo.load_history(folder)
    assert history.last_tried == {}
    assert history.runs_read == 0
    assert history.note


def test_load_history_from_env_reads_the_folder_name(tmp_path):
    (tmp_path / "20261213-0423-08a6177.md").write_text(RUN_TEXT, encoding="utf-8")
    history = qo.load_history_from_env({qo.ENV_NAME: str(tmp_path)})
    assert history.runs_read == 1
    assert qo.load_history_from_env({}).runs_read == 0


def test_real_test_runs_give_the_last_tried_time_of_each_question():
    # test-results 가지 runs/*.md 13개에서 표 부분만 옮긴 것(tests/fixtures/f098/runs). 12-08 전 5개는 표가 없음.
    history = qo.load_history(REAL_RUNS)
    assert history.runs_read == 13
    assert history.last_tried == {
        46224: _utc("20261213-0423"),
        46223: _utc("20261213-0423"),
        45517: _utc("20261213-0423"),
        43327: _utc("20261212-1011"),  # 07ff2e0 (12-12 19:09 KST)
        43325: _utc("20261211-1309"),  # cd97e29 (12-11)
        43324: _utc("20261208-1004"),  # f9a27ca (12-08)
        43323: _utc("20261208-1004"),
    }  # 43322·43321은 표가 있는 실행에서 한 번도 안 함


# ---- 줄 세우기 -----------------------------------------------------------------------

# 시험 구역 9문제 모양: 숫자·객관식·단계형·예/아니오·묶음 예/아니오·날짜형·숫자·묶음 숫자·단계형
NINE = [
    (980001, "numeric"),
    (980002, "multiple_choice"),
    (980003, "discrete"),
    (980004, "binary"),
    (980005, "binary"),
    (980006, "date"),
    (980007, "numeric"),
    (980008, "numeric"),
    (980009, "discrete"),
]


def test_without_history_kinds_go_in_type_order_one_per_round():
    # 기록이 없으면 모두 '처음'. 유형 차례 예/아니오 → 숫자 → 객관식 → 단계형 → 날짜로 한 바퀴씩.
    # 1바퀴: 980004 980001 980002 980003 980006 / 2바퀴: 980005 980007 980009 / 3바퀴: 980008
    ordered = qo.order_for_coverage([_q(i, k) for i, k in NINE], {})
    assert _ids(ordered) == [980004, 980001, 980002, 980003, 980006, 980005, 980007, 980009, 980008]


def test_oldest_kind_first_then_oldest_question_in_it():
    t1, t2 = _utc("20261214-0100"), _utc("20261214-0400")
    # 1번 실행 뒤(980004·980001·980002 = t1): 처음인 단계형·날짜 먼저, 그다음 t1 유형들은 유형 차례.
    after_one = {980004: t1, 980001: t1, 980002: t1}
    ordered = qo.order_for_coverage([_q(i, k) for i, k in NINE], after_one)
    assert _ids(ordered)[:3] == [980003, 980006, 980005]
    assert _ids(ordered) == [980003, 980006, 980005, 980007, 980002, 980009, 980004, 980008, 980001]
    # 2번 실행 뒤(980003·980006·980005 = t2): 숫자·객관식(t1)이 먼저, 예/아니오 안에서는 t1인 980004가 먼저.
    after_two = {**after_one, 980003: t2, 980006: t2, 980005: t2}
    ordered = qo.order_for_coverage([_q(i, k) for i, k in NINE], after_two)
    assert _ids(ordered) == [980007, 980002, 980004, 980009, 980006, 980008, 980005, 980003, 980001]


def test_real_history_puts_date_and_binary_before_the_three_usual_questions():
    # 실제 기록: 날짜 12-08 < 예/아니오 12-12 < 숫자·객관식·단계형 12-13(같은 실행 → 유형 차례).
    # 1바퀴: 43324 날짜, 43325 예/아니오(12-11, 43327은 12-12), 43322 숫자(처음), 46223 객관식, 43321 단계형(처음)
    # 2바퀴: 43325 둘째(같은 묶음), 43323 숫자(12-08), 45517 단계형 / 3바퀴: 43327, 46224
    history = qo.load_history(REAL_RUNS)
    area = [
        _q(46224, "numeric"), _q(46223, "multiple_choice"), _q(45517, "discrete"), _q(43327, "binary"),
        _q(43325, "binary"), _q(43325, "binary"), _q(43324, "date"), _q(43323, "numeric"),
        _q(43322, "numeric"), _q(43321, "discrete"),
    ]
    ordered = qo.order_for_coverage(area, history.last_tried)
    assert _ids(ordered) == [43324, 43325, 43322, 46223, 43321, 43325, 43323, 45517, 43327, 46224]
    assert {q.question_type for q in ordered[:2]} == {"date", "binary"}


def test_order_keeps_every_question_once_and_same_objects():
    questions = [_q(i, k) for i, k in NINE] + [_q(43325, "binary"), _q(5, "conditional")]
    ordered = qo.order_for_coverage(questions, {980001: _utc("20261214-0100")})
    assert sorted(map(id, ordered)) == sorted(map(id, questions))
    assert len(ordered) == len(questions)
    # 모르는 유형(conditional)은 '처음'인 유형들 중 맨 끝: 예/아니오·객관식·단계형·날짜 다음, 기록 있는 숫자 앞.
    assert [q.question_type for q in ordered[:6]] == [
        "binary", "multiple_choice", "discrete", "date", "conditional", "numeric",
    ]


def test_same_group_subquestions_keep_their_api_order():
    a, b = _q(43325, "binary"), _q(43325, "binary")
    a.label, b.label = "a", "b"
    ordered = qo.order_for_coverage([a, _q(1, "numeric"), b], {})
    assert [getattr(q, "label", "-") for q in ordered] == ["a", "-", "b"]


def test_empty_list_stays_empty():
    assert qo.order_for_coverage([], {}) == []


def test_type_order_comes_from_config():
    assert config.COVERAGE_TYPE_ORDER == ("binary", "numeric", "multiple_choice", "discrete", "date")
    ordered = qo.order_for_coverage([_q(1, "numeric"), _q(2, "date")], {}, type_order=("date", "numeric"))
    assert _ids(ordered) == [2, 1]


def test_describe_order_lists_kind_and_last_time_in_kst():
    history = qo.RunHistory(last_tried={43324: _utc("20261208-1004")}, runs_read=13)
    line = qo.describe_order([_q(43324, "date"), _q(43322, "numeric")], history)
    assert line.startswith(qo.LOG_MARK)
    assert "지난 시험 실행 기록 13개" in line
    assert "43324 날짜(12-08 19:04)" in line
    assert "43322 숫자(처음)" in line
    assert "→" in line
    empty = qo.describe_order([_q(1, "binary")], qo.RunHistory(note="기록 폴더 없음"))
    assert "지난 기록 없음 (기록 폴더 없음)" in empty and "1 예/아니오(처음)" in empty


# ---- 설정과 봇 연결 ------------------------------------------------------------------


def test_only_test_runs_reorder_questions():
    assert config.COVERAGE_ORDER_BY_MODE == {
        "tournament": False,
        "metaculus_cup": False,
        "test_questions": True,
    }
    assert set(config.COVERAGE_ORDER_BY_MODE) == set(MODES)


@pytest.fixture
def bot_main(monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-test-not-real")
    import main

    return main


@pytest.mark.parametrize("mode", MODES)
def test_build_bot_sets_coverage_order_from_config(bot_main, mode):
    bot = bot_main.build_bot(mode, fake_llms())
    assert bot.coverage_order is config.COVERAGE_ORDER_BY_MODE[mode]


class FakeClient:
    """Metaculus 대신 문제 목록을 돌려주는 가짜(인터넷 안 씀). 부를 때마다 새 복사본(진짜 API처럼)."""

    def __init__(self, questions) -> None:
        self.questions = questions
        self.asked: list = []

    def get_all_open_questions_from_tournament(self, tournament_id):
        self.asked.append(tournament_id)
        return [q.model_copy(deep=True) for q in self.questions]


class ChargingFakeLlm(FakeLlm):
    """가짜 AI인데 부를 때마다 정해 둔 비용을 템플릿 비용 계산기에 적어요(진짜 AI와 같은 자리)."""

    def __init__(self, purpose: str, per_call: float) -> None:
        super().__init__(purpose)
        self.per_call = per_call

    async def _mockable_direct_call_to_model(self, prompt):  # type: ignore[override]
        response = await super()._mockable_direct_call_to_model(prompt)
        MonetaryCostManager.increase_current_usage_in_parent_managers(self.per_call)
        return response.model_copy(update={"cost": self.per_call})


def _date_question(post_id: int) -> DateQuestion:
    return DateQuestion(
        question_text=f"Fictional date question {post_id}?",
        page_url=f"https://www.metaculus.com/questions/{post_id}/",
        id_of_question=post_id,
        id_of_post=post_id,
        lower_bound=datetime(2020, 1, 1, tzinfo=timezone.utc),
        upper_bound=datetime(2035, 1, 1, tzinfo=timezone.utc),
        open_lower_bound=False,
        open_upper_bound=True,
    )


def _nine_questions() -> list:
    questions = []
    for post_id, kind in NINE:
        question = _date_question(post_id) if kind == "date" else load_fixture_question(kind)
        question.id_of_post = post_id
        question.id_of_question = post_id
        question.page_url = f"https://www.metaculus.com/questions/{post_id}/"
        questions.append(question)
    return questions


QUESTION_COST = 0.32  # 문제당 가짜 비용 (기준 확률 AI 한 번에 모두 적음)


def _one_run(bot_main, questions, *, coverage: bool = True):
    """main.py 실행부와 같은 길: 봇 만들기 → 비용 상한으로 감싸 forecast_on_tournament → 건너뛴 문제 떼기."""
    llms = fake_llms()
    llms["base_rate"] = ChargingFakeLlm("base_rate", QUESTION_COST)
    bot = bot_main.build_bot("test_questions", llms)
    bot.publish_reports_to_metaculus = False
    bot.folder_to_save_reports_to = None
    bot.coverage_order = coverage
    bot.metaculus_client = FakeClient(questions)
    guard = RunCostGuard(config.RUN_COST_LIMIT_USD)
    bot.cost_guard = guard
    with block_network() as attempts:
        with guard:
            reports = asyncio.run(bot.forecast_on_tournament(config.TEST_TOURNAMENT_ID, return_exceptions=True))
    assert attempts == []
    assert bot.metaculus_client.asked == [config.TEST_TOURNAMENT_ID]
    kept, _skipped = guard.split_reports(reports)
    assert all(isinstance(r, ForecastReport) and not r.errors for r in kept), kept
    assert llms["base_rate"].calls == len(kept)
    return kept, guard


def _publish_run(tmp_path, runs_dir: Path, stamp: str, kept, guard, log: str) -> str:
    """Actions와 같은 길로 runs/<시각>-<커밋>.md를 써요: 문제별 기록(question_lines) → latest.md(run_report)."""
    questions_file = tmp_path / "run_questions.json"
    assert save_from_env(kept, guard.skipped, env={"RUN_QUESTIONS_FILE": str(questions_file)}) == questions_file
    text = run_report.build_report(
        log, {"OUTCOME": "success", "SHA": "abcdef1234567"}, now=_utc(stamp),
        questions_text=questions_file.read_text(encoding="utf-8"),
    )
    (runs_dir / f"{stamp}-abcdef1.md").write_text(text, encoding="utf-8")
    return text


def test_three_dry_runs_in_a_row_cover_all_five_kinds(bot_main, tmp_path, monkeypatch, caplog):
    # features.json F098 시험 조건: 9문제 모양, 문제당 0.32달러, 상한 1달러, 이어서 세 번.
    # 한 번에 3문제(0.32 → 0.64 → 0.96, 넷째는 0.96 + 0.32 = 1.28 > 1이라 건너뜀).
    # 1번: 980004 예/아니오·980001 숫자·980002 객관식 / 2번: 980003 단계형·980006 날짜·980005 예/아니오
    # 3번: 980007 숫자·980002 객관식·980004 예/아니오 (위 줄 세우기 손 계산과 같음)
    runs_dir = tmp_path / "runs"
    runs_dir.mkdir()
    monkeypatch.setenv(qo.ENV_NAME, str(runs_dir))
    questions = _nine_questions()
    expected = [
        [980004, 980001, 980002],
        [980003, 980006, 980005],
        [980007, 980002, 980004],
    ]
    kinds_seen: set[str] = set()
    for number, stamp in enumerate(["20261214-0100", "20261214-0400", "20261214-0700"]):
        caplog.clear()
        with caplog.at_level(logging.INFO):
            kept, guard = _one_run(bot_main, questions)
        assert [r.question.id_of_post for r in kept] == expected[number]
        assert len(guard.skipped) == 6
        assert guard.spent_usd == pytest.approx(0.96)
        lines = [r.getMessage() for r in caplog.records if r.getMessage().startswith(qo.LOG_MARK)]
        assert len(lines) == 1
        text = _publish_run(tmp_path, runs_dir, stamp, kept, guard, "\n".join(lines))
        assert "## 문제 차례 (F098)" in text
        kinds_seen |= {r.question.question_type for r in kept}
        if number == 0:
            assert "binary" in {r.question.question_type for r in kept}
            assert "지난 기록 없음" in lines[0]
        else:
            assert f"지난 시험 실행 기록 {number}개" in lines[0]
    assert kinds_seen == FIVE_KINDS


def test_without_f098_three_runs_repeat_the_same_three_questions(bot_main, tmp_path, monkeypatch):
    # 대조: 차례를 안 바꾸면(실전 모드와 같음) 세 번 모두 앞 3문제(숫자·객관식·단계형)만 하고
    # 예/아니오·날짜형은 한 번도 안 돌아요. 고치기 전 시험 실행이 이 모양이었어요.
    runs_dir = tmp_path / "runs"
    runs_dir.mkdir()
    monkeypatch.setenv(qo.ENV_NAME, str(runs_dir))
    questions = _nine_questions()
    seen = set()
    for stamp in ["20261214-0100", "20261214-0400", "20261214-0700"]:
        kept, guard = _one_run(bot_main, questions, coverage=False)
        assert [r.question.id_of_post for r in kept] == [980001, 980002, 980003]
        _publish_run(tmp_path, runs_dir, stamp, kept, guard, "")
        seen |= {r.question.question_type for r in kept}
    assert seen == {"numeric", "multiple_choice", "discrete"}


def test_tournament_mode_keeps_api_order_and_logs_nothing(bot_main, caplog, monkeypatch, tmp_path):
    monkeypatch.setenv(qo.ENV_NAME, str(REAL_RUNS))
    llms = fake_llms()
    bot = bot_main.build_bot("tournament", llms)
    bot.publish_reports_to_metaculus = False
    bot.skip_previously_forecasted_questions = False
    questions = _nine_questions()[:4]
    bot.metaculus_client = FakeClient(questions)
    with caplog.at_level(logging.INFO), block_network():
        reports = asyncio.run(bot.forecast_on_tournament(32813, return_exceptions=True))
    assert [r.question.id_of_post for r in reports] == [980001, 980002, 980003, 980004]
    assert not any(qo.LOG_MARK in r.getMessage() for r in caplog.records)


def test_history_object_given_to_the_bot_wins_over_the_folder(bot_main, monkeypatch):
    # 시험에서 기록을 바로 넣을 수 있게: coverage_history가 있으면 폴더를 안 읽어요.
    monkeypatch.setenv(qo.ENV_NAME, "/no/such/folder/f098")
    llms = fake_llms()
    bot = bot_main.build_bot("test_questions", llms)
    bot.publish_reports_to_metaculus = False
    t1 = _utc("20261214-0100")
    bot.coverage_history = qo.RunHistory(last_tried={980004: t1, 980001: t1, 980002: t1}, runs_read=1)
    bot.metaculus_client = FakeClient(_nine_questions())
    with block_network():
        reports = asyncio.run(bot.forecast_on_tournament("bot-testing-area", return_exceptions=True))
    assert [r.question.id_of_post for r in reports][:3] == [980003, 980006, 980005]


# ---- latest.md 칸과 워크플로 ---------------------------------------------------------


def test_latest_md_shows_the_order_line():
    line = "2026-12-14 06:00:00,000 - main - INFO - 🧭 시험 문제 차례 (F098): 지난 시험 실행 기록 13개 · 43324 날짜(12-08 19:04) → 43325 예/아니오(12-11 22:09)"
    text = run_report.build_report(line, {"OUTCOME": "success"}, now=_utc("20261214-0000"))
    section = text.split("## 문제 차례 (F098)", 1)[1].split("\n## ", 1)[0]
    assert "- 지난 시험 실행 기록 13개 · 43324 날짜(12-08 19:04) → 43325 예/아니오(12-11 22:09)" in section
    missing = run_report.build_report("", {"OUTCOME": "success"}, now=_utc("20261214-0000"))
    section = missing.split("## 문제 차례 (F098)", 1)[1].split("\n## ", 1)[0]
    assert "차례 기록 없음" in section


def _steps(path: Path) -> list[dict]:
    workflow = yaml.safe_load(path.read_text(encoding="utf-8"))
    (job,) = workflow["jobs"].values()
    return job["steps"]


def test_builder_workflow_fetches_past_runs_before_the_bot_runs():
    steps = _steps(WORKFLOWS / "builder_test.yaml")
    names = [s.get("name", "") for s in steps]
    fetch = names.index("Fetch past test runs")
    run = names.index("Run bot on test questions")
    assert fetch < run
    script = steps[fetch]["run"]
    assert "git fetch" in script and "test-results" in script and "runs" in script
    # 기록을 못 받아도 봇은 돌아야 해요(유형 차례만 씀).
    assert steps[fetch].get("continue-on-error") is True
    assert "runs" in steps[run]["env"][qo.ENV_NAME]
    assert steps[fetch]["run"].count("past_runs") >= 1 and "past_runs" in steps[run]["env"][qo.ENV_NAME]


@pytest.mark.parametrize("name", ["run_bot_on_tournament.yaml", "run_bot_on_metaculus_cup.yaml"])
def test_live_workflows_do_not_get_test_history(name):
    assert qo.ENV_NAME not in (WORKFLOWS / name).read_text(encoding="utf-8")
