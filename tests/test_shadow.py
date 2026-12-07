"""제0호 그림자 예측 시험 (F087).

제0호 봉인 예측(predictions/2026-12-05-zero.json)의 컵 문제 8개에, 마감 전에 지금 봇의 예측을
'제출 없이' 받아 두는 장치(bot/shadow.py)와 그걸 돌리는 워크플로(zero_shadow.yaml)를 봐요.

지켜야 할 것
- Metaculus에 예측·댓글을 올리지 않아요. 설정(config)이 제출 켜짐이어도 꺼요. 그래도 올리려 하면
  막는 장치가 잡고 실패로 적어요.
- 마감이 지난 문제는 돌리지 않고 '놓침'으로 적어요. 돌리는 사이 마감이 지나도 '놓침'이에요.
- 이미 기록이 있는 문제는 다시 돌리지 않아요(돈 아낌, 첫 예측 시각 지킴).
- 마감이 이른 문제부터 해요. 한 번 실행 비용 상한(1달러)에 닿으면 남은 문제는 다음 실행으로 넘겨요.
- 워크플로는 커밋 메시지에 [zero]가 있거나 손으로 누를 때만 돌아요.

시험은 인터넷과 진짜 키 없이, 가짜 문제 4개와 가짜 AI(bot/fake_llm.py)로 해요.
기대값(35%, 4:3:2:1 등)은 가짜 AI 규칙으로 손으로 계산한 값이에요.
"""
from __future__ import annotations

import hashlib
import json
import re
from datetime import datetime, timezone
from pathlib import Path

import pytest
import requests
import yaml
from forecasting_tools import MetaculusClient
from forecasting_tools.data_models.questions import QuestionState

from bot import config, fixtures, shadow
from bot.cost_guard import CostLimitReached, RunCostGuard
from bot.dryrun import block_network
from bot.fake_llm import fake_llms

ROOT = Path(__file__).resolve().parent.parent
WORKFLOWS = ROOT / ".github" / "workflows"
WORKFLOW = WORKFLOWS / "zero_shadow.yaml"
ZERO_FILE = ROOT / "predictions" / "2026-12-05-zero.json"
# predictions/README.md에 적힌 봉인 지문. 읽기만 하고 절대 바꾸지 않아요.
ZERO_SHA256 = "4f52ff5f400c53e687f98cfa8abf016bcbe9b52d443e6a76b308a53dddd7b054"
# 봉인 파일에 적힌 순서 그대로 (손으로 옮겨 적음).
ZERO_IDS = [46801, 46800, 45216, 46720, 46333, 46310, 46082, 45619]

NOW = datetime(2026, 12, 8, 0, 0, tzinfo=timezone.utc)
LATE = datetime(2031, 1, 1, tzinfo=timezone.utc)  # 가짜 문제 마감(2029년)보다 뒤
MARK = "[zero]"

BINARY, NUMERIC, DISCRETE, MC = 900001, 900002, 900003, 900004


# ---- 도우미 -------------------------------------------------------------------------


class Fetcher:
    """번호를 받으면 가짜 문제를 돌려줘요. 부른 번호를 기록해요. 모르는 번호면 실패해요."""

    def __init__(self, questions):
        self.by_id = {q.id_of_post: q for q in questions}
        self.calls: list[int] = []

    def __call__(self, post_id: int):
        self.calls.append(post_id)
        if post_id not in self.by_id:
            raise LookupError(f"{post_id}번 문제가 없어요")
        return self.by_id[post_id]


def questions(*kinds: str):
    return [fixtures.load_fixture_question(kind) for kind in kinds]


def run(folder: Path, qs, post_ids=None, *, now=None, guard=None, fetch=None, llms=None):
    llms = llms or fake_llms()
    fetch = fetch or Fetcher(qs)
    with block_network() as attempts:
        result = shadow.run_shadow(
            post_ids if post_ids is not None else [q.id_of_post for q in qs],
            folder,
            fetch=fetch,
            llms=llms,
            commit="abc1234",
            now=now or (lambda: NOW),
            cost_guard=guard,
        )
    return result, llms, fetch, attempts


def record(folder: Path, post_id: int) -> dict:
    return json.loads((folder / f"{post_id}.json").read_text(encoding="utf-8"))


def item(result, post_id: int):
    (found,) = [i for i in result.items if i.post_id == post_id]
    return found


def total_calls(llms) -> int:
    return sum(llm.calls for llm in llms.values())


@pytest.fixture(scope="module")
def four(tmp_path_factory):
    """가짜 문제 4개(예/아니오·숫자·단계형·객관식)를 한 번 돌려 같이 써요. 몇 초 걸려요."""
    folder = tmp_path_factory.mktemp("zero")
    qs = questions(*fixtures.FIXTURE_KINDS)
    result, llms, fetch, attempts = run(folder, qs)
    return folder, qs, result, llms, attempts


# ---- 문제 목록 -----------------------------------------------------------------------


def test_zero_ids_come_from_sealed_file_in_order():
    assert shadow.zero_post_ids() == ZERO_IDS
    assert shadow.zero_post_ids(ZERO_FILE) == ZERO_IDS


def test_sealed_file_is_untouched():
    shadow.zero_post_ids()
    assert hashlib.sha256(ZERO_FILE.read_bytes()).hexdigest() == ZERO_SHA256


def test_zero_ids_reject_bad_file(tmp_path):
    bad = tmp_path / "zero.json"
    bad.write_text(json.dumps({"q": [{"id": "46801"}]}), encoding="utf-8")
    with pytest.raises(ValueError):
        shadow.zero_post_ids(bad)
    bad.write_text(json.dumps({"q": []}), encoding="utf-8")
    with pytest.raises(ValueError):
        shadow.zero_post_ids(bad)


# ---- 예측 기록 -----------------------------------------------------------------------


def test_every_question_gets_a_record(four):
    folder, qs, result, _, attempts = four
    assert result.ok, [(i.post_id, i.status, i.note) for i in result.items]
    assert attempts == []  # 인터넷 연결 시도 없음
    for q in qs:
        assert item(result, q.id_of_post).status == "forecast"
        rec = record(folder, q.id_of_post)
        assert rec["format"] == shadow.RECORD_FORMAT
        assert rec["status"] == "forecast"
        assert rec["post_id"] == q.id_of_post
        assert rec["question_id"] == q.id_of_question
        assert rec["type"] == q.question_type
        assert rec["url"] == q.page_url
        assert rec["commit"] == "abc1234"
        assert rec["prediction"] is not None
        assert rec["summary"]
        assert rec["minor_errors"] == 0


def test_forecast_time_is_before_close(four):
    folder, qs, *_ = four
    for q in qs:
        rec = record(folder, q.id_of_post)
        forecast_at = datetime.fromisoformat(rec["forecast_at"])
        close_time = datetime.fromisoformat(rec["close_time"])
        assert forecast_at == NOW
        assert close_time == q.close_time
        assert forecast_at < close_time


def test_binary_record_keeps_probability(four):
    folder, *_ = four
    assert record(folder, BINARY)["prediction"] == {"kind": "binary", "probability": 0.35}


def test_multiple_choice_record_keeps_every_option_in_order(four):
    folder, qs, *_ = four
    (mc,) = [q for q in qs if q.id_of_post == MC]
    options = record(folder, MC)["prediction"]["options"]
    assert [o["name"] for o in options] == list(mc.options)
    assert [o["probability"] for o in options] == pytest.approx([0.4, 0.3, 0.2, 0.1])
    assert sum(o["probability"] for o in options) == pytest.approx(1.0)


# 가짜 문제 범위: 숫자 10만~90만(위쪽 열림), 단계형 0~12개. 가짜 AI는 범위의 10·20·40·60·80·90%
# 지점을 그 높이의 값으로 줘요. 예: 숫자 10% → 10만 + 80만 × 0.1 = 18만, 단계형 10% → 12 × 0.1 = 1.2.
# 단계형은 칸이 14개뿐이라 템플릿이 분포를 다듬으면서 0.3 안쪽으로 움직여요.
@pytest.mark.parametrize(
    "post_id, cdf_size, lower, upper, expected_values, tolerance",
    [
        (NUMERIC, 201, 100_000, 900_000, [180_000, 260_000, 420_000, 580_000, 740_000, 820_000], 2_000),
        (DISCRETE, 14, -0.5, 12.5, [1.2, 2.4, 4.8, 7.2, 9.6, 10.8], 0.3),
    ],
)
def test_numeric_record_keeps_whole_cdf(four, post_id, cdf_size, lower, upper, expected_values, tolerance):
    folder, *_ = four
    prediction = record(folder, post_id)["prediction"]
    assert prediction["kind"] == "numeric"
    cdf = prediction["cdf"]
    assert len(cdf) == cdf_size
    assert len(prediction["cdf_values"]) == cdf_size
    assert prediction["cdf_values"][0] == pytest.approx(lower)
    assert prediction["cdf_values"][-1] == pytest.approx(upper)
    assert all(0.0 <= p <= 1.0 for p in cdf)
    assert all(a <= b for a, b in zip(cdf, cdf[1:]))
    heights = [h for h, _ in prediction["percentiles"]]
    values = [v for _, v in prediction["percentiles"]]
    assert heights == pytest.approx([0.1, 0.2, 0.4, 0.6, 0.8, 0.9])
    assert values == pytest.approx(expected_values, abs=tolerance)


def test_explanation_is_the_bots_own_reasoning(four):
    folder, qs, *_ = four
    for q in qs:
        text = (folder / f"{q.id_of_post}.md").read_text(encoding="utf-8")
        assert "[DRY RUN] fake research" in text  # 봇이 실제로 받은 조사 글이 들어 있어요


def test_run_cost_and_limit_are_reported(four):
    _, _, result, *_ = four
    assert result.cost_limit_usd == config.RUN_COST_LIMIT_USD
    assert result.cost_usd == 0.0  # 가짜 AI는 0달러


# ---- 제출 막기 -----------------------------------------------------------------------


def test_nothing_is_published(four):
    _, _, result, *_ = four
    assert result.publish_attempts == []
    assert result.bot_publish_flag is False


def test_publish_is_forced_off_even_if_config_says_on(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "PUBLISH_REPORTS_TO_METACULUS", True)
    # 설정이 '이미 예측한 문제 건너뛰기'를 켜도, 그림자 예측은 건너뛰지 않아요.
    monkeypatch.setitem(config.SKIP_PREVIOUSLY_FORECASTED_BY_MODE, "metaculus_cup", True)
    bot = shadow.build_shadow_bot(fake_llms())
    assert bot.publish_reports_to_metaculus is False
    assert bot.skip_previously_forecasted_questions is False
    assert bot.folder_to_save_reports_to is None


def test_publish_guard_blocks_writes_to_metaculus():
    with block_network(), shadow.block_publishing() as attempts:
        with pytest.raises(shadow.PublishBlocked):
            requests.post("https://www.metaculus.com/api/questions/1/forecast/", json=[])
        client = MetaculusClient(
            token="not-a-real-token", sleep_seconds_between_requests=0, sleep_jitter_seconds=0
        )
        with pytest.raises(shadow.PublishBlocked):
            client.post_question_comment(post_id=1, comment_text="hello")
        with pytest.raises(shadow.PublishBlocked):
            client.post_binary_question_prediction(1, 0.5)
    assert len(attempts) == 3
    assert all("metaculus.com" in a for a in attempts)


def test_publish_guard_lets_reads_and_other_hosts_through(monkeypatch):
    seen = []

    def fake_request(self, method, url, *args, **kwargs):
        seen.append((method.upper(), url))
        return "passed"

    monkeypatch.setattr(requests.sessions.Session, "request", fake_request)
    with shadow.block_publishing() as attempts:
        assert requests.get("https://www.metaculus.com/api/posts/46801/") == "passed"
        assert requests.post("https://api.anthropic.com/v1/messages", json={}) == "passed"
    assert attempts == []
    assert seen == [
        ("GET", "https://www.metaculus.com/api/posts/46801/"),
        ("POST", "https://api.anthropic.com/v1/messages"),
    ]
    # 막는 장치를 나오면 원래대로 돌아와요.
    assert requests.sessions.Session.request is fake_request


def test_publish_attempt_inside_run_is_caught_and_fails(tmp_path, monkeypatch):
    """누가 실수로 제출을 켜도, 막는 장치가 잡고 실패로 적어요."""
    real_build = shadow.build_shadow_bot

    def leaky_build(llms):
        bot = real_build(llms)
        bot.publish_reports_to_metaculus = True
        # 토큰이 있는 것처럼 해서 진짜로 올리는 곳(requests)까지 가게 해요. 기다림은 0초.
        bot.metaculus_client = MetaculusClient(
            token="not-a-real-token", sleep_seconds_between_requests=0, sleep_jitter_seconds=0
        )
        return bot

    monkeypatch.setattr(shadow, "build_shadow_bot", leaky_build)
    result, *_ = run(tmp_path, questions("binary"))
    assert not result.ok
    assert item(result, BINARY).status == "failed"
    assert result.publish_attempts
    assert not (tmp_path / f"{BINARY}.json").exists()


# ---- 놓침·이미 있음·순서·비용 상한 ------------------------------------------------------


def test_closed_question_is_missed_and_not_run(tmp_path):
    result, llms, *_ = run(tmp_path, questions("binary"), now=lambda: LATE)
    assert result.ok
    assert item(result, BINARY).status == "missed"
    assert total_calls(llms) == 0
    rec = record(tmp_path, BINARY)
    assert rec["status"] == "missed"
    assert rec["prediction"] is None
    assert rec["forecast_at"] is None


def test_question_not_open_is_missed(tmp_path):
    (q,) = questions("binary")
    q.state = QuestionState.CLOSED
    result, llms, *_ = run(tmp_path, [q])
    assert item(result, BINARY).status == "missed"
    assert total_calls(llms) == 0


def test_question_closing_during_run_is_missed(tmp_path):
    llms = fake_llms()
    # AI가 한 번이라도 불린 뒤에는 마감이 지난 시각을 돌려줘요.
    clock = lambda: LATE if total_calls(llms) > 0 else NOW  # noqa: E731
    result, *_ = run(tmp_path, questions("binary"), now=clock, llms=llms)
    assert total_calls(llms) > 0
    assert item(result, BINARY).status == "missed"
    rec = record(tmp_path, BINARY)
    assert rec["status"] == "missed"
    assert rec["prediction"] is None


def test_recorded_question_is_not_fetched_or_run_again(tmp_path):
    first, *_ = run(tmp_path, questions("binary"))
    before = (tmp_path / f"{BINARY}.json").read_bytes()
    result, llms, fetch, _ = run(tmp_path, questions("binary", "multiple_choice"))
    assert item(result, BINARY).status == "already"
    assert item(result, MC).status == "forecast"
    assert fetch.calls == [MC]
    assert (tmp_path / f"{BINARY}.json").read_bytes() == before


def test_strange_file_in_records_folder_stops_the_run(tmp_path):
    """모르는 모양의 파일을 '이미 있음'으로 치면 그 문제를 영영 안 돌려서, 멈추고 알려요."""
    (tmp_path / f"{BINARY}.json").write_text(json.dumps({"post_id": BINARY}), encoding="utf-8")
    with pytest.raises(ValueError):
        shadow.load_records(tmp_path)
    with pytest.raises(ValueError):
        run(tmp_path, questions("binary"))


def test_missed_record_is_kept_on_next_run(tmp_path):
    run(tmp_path, questions("binary"), now=lambda: LATE)
    result, llms, fetch, _ = run(tmp_path, questions("binary"))
    assert item(result, BINARY).status == "already"
    assert fetch.calls == []
    assert record(tmp_path, BINARY)["status"] == "missed"


class StopAfterOne(RunCostGuard):
    """첫 문제를 시작한 뒤로는 상한에 닿은 것처럼 굴어요."""

    def __init__(self) -> None:
        super().__init__(1.0)
        self.started: list[str] = []

    @property
    def spent_usd(self) -> float:
        return 1.5 if self.started else 0.0

    def check(self, question_url: str) -> None:
        super().check(question_url)
        self.started.append(question_url)


def test_earliest_close_first_and_cost_limit_waits_for_next_run(tmp_path):
    # 넣는 순서는 숫자(2029-12-31), 객관식(2029-10-01), 단계형(2029-07-01). 마감 순으로는 단계형이 먼저.
    qs = questions("numeric", "multiple_choice", "discrete")
    guard = StopAfterOne()
    result, *_ = run(tmp_path, qs, guard=guard)
    assert guard.started == ["https://www.metaculus.com/questions/900003"]
    assert item(result, DISCRETE).status == "forecast"
    assert item(result, MC).status == "waiting"
    assert item(result, NUMERIC).status == "waiting"
    assert result.ok  # 비용 상한으로 넘긴 건 실패가 아니에요
    assert result.cost_usd == 1.5
    assert not (tmp_path / f"{MC}.json").exists()
    assert not (tmp_path / f"{NUMERIC}.json").exists()

    # 다음 실행: 남은 두 문제만 해요.
    again, llms, fetch, _ = run(tmp_path, questions("numeric", "multiple_choice", "discrete"))
    assert fetch.calls == [NUMERIC, MC]
    assert item(again, DISCRETE).status == "already"
    assert item(again, MC).status == "forecast"
    assert item(again, NUMERIC).status == "forecast"


class LimitInsideBot(RunCostGuard):
    """밖에서 볼 땐 괜찮은데, 봇이 조사를 시작하려 할 때 상한에 닿은 경우."""

    def check(self, question_url: str) -> None:
        raise CostLimitReached(f"상한: {question_url}")


def test_cost_limit_raised_inside_bot_is_waiting_not_failure(tmp_path):
    result, *_ = run(tmp_path, questions("binary"), guard=LimitInsideBot(1.0))
    assert item(result, BINARY).status == "waiting"
    assert result.ok
    assert not (tmp_path / f"{BINARY}.json").exists()


def test_fetch_failure_is_failed_and_others_still_run(tmp_path):
    result, *_ = run(tmp_path, questions("binary"), post_ids=[123456, BINARY])
    assert not result.ok
    assert item(result, 123456).status == "failed"
    assert "LookupError" in item(result, 123456).note
    assert item(result, BINARY).status == "forecast"
    assert not (tmp_path / "123456.json").exists()


def test_wrong_question_returned_is_failed(tmp_path):
    (q,) = questions("binary")
    result, llms, *_ = run(tmp_path, [q], post_ids=[BINARY], fetch=lambda _post_id: questions("numeric")[0])
    assert item(result, BINARY).status == "failed"
    assert total_calls(llms) == 0
    assert not list(tmp_path.glob("*.json"))


class Ticking:
    """부를 때마다 1분씩 가는 시계."""

    def __init__(self) -> None:
        self.minutes = 0

    def __call__(self) -> datetime:
        moment = datetime(2026, 12, 8, 0, self.minutes, tzinfo=timezone.utc)
        self.minutes += 1
        return moment


def test_forecast_time_is_when_each_question_finished(tmp_path):
    run(tmp_path, questions("multiple_choice", "discrete"), now=Ticking())
    started_a = datetime.fromisoformat(record(tmp_path, DISCRETE)["run_started_at"])
    first = datetime.fromisoformat(record(tmp_path, DISCRETE)["forecast_at"])  # 마감이 더 일러서 먼저
    second = datetime.fromisoformat(record(tmp_path, MC)["forecast_at"])
    assert started_a < first < second


@pytest.mark.parametrize(
    "statuses, attempts, flag, expected",
    [
        (["forecast", "missed", "waiting", "already"], [], False, True),
        (["forecast", "failed"], [], False, False),
        (["forecast"], ["POST https://www.metaculus.com/api/comments/create/"], False, False),
        (["forecast"], [], True, False),
    ],
)
def test_run_ok_rules(statuses, attempts, flag, expected):
    result = shadow.ShadowRun(post_ids=[], commit="", started_at=NOW)
    result.items = [shadow.ShadowItem(i, s) for i, s in enumerate(statuses)]
    result.publish_attempts = attempts
    result.bot_publish_flag = flag
    assert result.ok is expected


def test_duplicate_ids_run_once(tmp_path):
    result, llms, fetch, _ = run(tmp_path, questions("binary"), post_ids=[BINARY, BINARY])
    assert fetch.calls == [BINARY]
    assert [i.post_id for i in result.items] == [BINARY]


# ---- 요약 파일 -----------------------------------------------------------------------


def test_summary_lists_every_question_with_status(tmp_path):
    guard = StopAfterOne()
    result, *_ = run(
        tmp_path, questions("numeric", "multiple_choice", "discrete"), post_ids=[NUMERIC, MC, DISCRETE, 123456], guard=guard
    )
    text = shadow.format_summary(result, shadow.load_records(tmp_path), live_value="off")
    for post_id in (NUMERIC, MC, DISCRETE, 123456):
        assert str(post_id) in text
    assert "예측함" in text
    assert "다음 실행" in text
    assert "실패" in text
    # 마감 시각은 한국 시각: 단계형 2029-07-01 00:00 UTC → 09:00 KST
    assert "2029-07-01 09:00" in text
    assert "abc1234" in text
    assert "$1.00" in text  # 한 번 상한
    assert "off" in text
    assert "제출·댓글 시도: 0건" in text
    assert "남은 문제 3개" in text


def test_summary_says_done_when_every_question_recorded(four):
    folder, qs, result, *_ = four
    text = shadow.format_summary(result, shadow.load_records(folder), live_value="off")
    assert "모두 기록됨" in text
    # 줄마다 봇 예측이 보여요 (예/아니오 35%).
    assert "35.0%" in text


def test_summary_rows_are_sorted_by_close_time(four):
    folder, _, result, *_ = four
    text = shadow.format_summary(result, shadow.load_records(folder), live_value="off")
    order = [int(n) for n in re.findall(r"^\| \[?(\d{6})", text, flags=re.M)]
    assert order == [DISCRETE, MC, BINARY, NUMERIC]


# ---- 명령 (키 없을 때) ----------------------------------------------------------------


def test_main_without_keys_writes_summary_and_fails(tmp_path, monkeypatch):
    for name in ("METACULUS_TOKEN", "OPENROUTER_API_KEY", "OPENAI_API_KEY", "ANTHROPIC_API_KEY"):
        monkeypatch.delenv(name, raising=False)
    summary = tmp_path / "zero_latest.md"
    with block_network() as attempts:
        code = shadow.main(
            ["--records", str(tmp_path / "zero"), "--summary", str(summary), "--commit", "abc1234"]
        )
    assert code == 1
    assert attempts == []  # 키가 없으면 아무 데도 연결하지 않아요
    text = summary.read_text(encoding="utf-8")
    assert "없는 키" in text
    assert "METACULUS_TOKEN" in text
    assert "abc1234" in text
    assert not (tmp_path / "zero").exists()


# ---- 워크플로 ------------------------------------------------------------------------

TERM_EVENT = re.compile(r"^github\.event_name\s*==\s*'([^']*)'$")
TERM_MESSAGE = re.compile(r"^contains\(\s*github\.event\.head_commit\.message\s*,\s*'([^']*)'\s*\)$")


def job_runs(condition: str, event_name: str, head_message: str | None) -> bool:
    """GitHub job if 조건 흉내 ('A || B' 꼴만). contains()는 대소문자를 가리지 않아요."""
    result = False
    for term in condition.split("||"):
        term = term.strip()
        if m := TERM_EVENT.match(term):
            result = result or event_name == m.group(1)
        elif m := TERM_MESSAGE.match(term):
            result = result or m.group(1).lower() in (head_message or "").lower()
        else:
            raise AssertionError(f"흉내 낼 수 없는 조건이에요: {term!r}")
    return result


def load(path: Path) -> dict:
    return yaml.safe_load(path.read_text(encoding="utf-8"))


def triggers(workflow: dict) -> dict:
    on = workflow.get("on", workflow.get(True))
    return dict(on or {})


def run_texts(job: dict) -> str:
    return "\n".join(str(step.get("run", "")) for step in job.get("steps") or [])


def shadow_jobs():
    for path in sorted(WORKFLOWS.glob("*.y*ml")):
        workflow = load(path)
        for name, job in (workflow.get("jobs") or {}).items():
            if "bot.shadow" in run_texts(job):
                yield path, workflow, name, job


def test_workflow_wakes_only_on_push_to_main_or_by_hand():
    on = triggers(load(WORKFLOW))
    assert set(on) == {"push", "workflow_dispatch"}  # 예약 실행(schedule) 없음
    assert (on["push"] or {}).get("branches") == ["main"]


@pytest.mark.parametrize(
    "event_name, message, expected",
    [
        ("push", "F087 진행: 그림자 예측 [zero]", True),
        ("push", "[ZERO] 대문자", True),
        ("push", "평소 커밋", False),
        ("push", "시험 실행 [test]", False),
        ("push", "수집 [collect]", False),
        ("push", "괄호 없는 zero 낱말", False),
        ("push", None, False),
        ("workflow_dispatch", None, True),
    ],
)
def test_workflow_gate_examples(event_name, message, expected):
    (job,) = (load(WORKFLOW).get("jobs") or {}).values()
    assert job_runs(job["if"], event_name, message) is expected


def test_zero_mark_does_not_start_test_run():
    builder = load(WORKFLOWS / "builder_test.yaml")
    for job in (builder.get("jobs") or {}).values():
        assert not job_runs(job["if"], "push", "F087 [zero]")


def test_every_shadow_job_is_gated_and_never_runs_main():
    found = list(shadow_jobs())
    assert [p.name for p, *_ in found] == ["zero_shadow.yaml"]
    for path, workflow, name, job in found:
        assert "schedule" not in triggers(workflow)
        condition = job.get("if") or ""
        assert MARK in condition
        assert not job_runs(condition, "push", "평소 커밋")
        text = run_texts(job)
        assert "main.py" not in text
        assert "--mode" not in text
        assert "live.txt" not in text  # 실전 스위치를 건드리지 않아요


def test_workflow_publishes_records_to_test_results():
    (job,) = (load(WORKFLOW).get("jobs") or {}).values()
    text = run_texts(job)
    assert "test-results" in text
    assert "zero_latest.md" in text
    assert "--records" in text
    assert "push --force" not in text and "push -f" not in text
