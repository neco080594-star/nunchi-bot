"""과거 문제 수집 스크립트 시험 (F011).

backtest/collect.py는 Metaculus에서 이미 해결된 문제를 받아 backtest/questions/에
문제마다 파일 하나로 저장해요. 인터넷 없이 시험하려고, 가짜 문제(F009 파일)를
'해결된 상태'로 바꾼 글 묶음을 가짜 API(FakeApi)로 돌려줘요.

확인하는 것:
- 부탁한 개수만큼 저장하고, 저장한 파일에 필요한 칸이 빠짐없이 있다.
- 봇에게 줄 문제 원문(post)에는 정답 칸이 비어 있고, 정답은 따로 둔다 (미래 엿보기 막기).
- 묶음 문제, 날짜형, 취소·애매 해결, 숨겨진 본문(토큰 없음), 이상한 정답은 저장하지 않고 까닭을 센다.
- 진짜 API에 토큰을 머리글로만 보내고, 파일·요약에는 토큰·본문·정답 값을 쓰지 않는다.
- 모은 문제 파일은 공개 저장소에 올라가지 않게 git이 무시한다.
"""
import copy
import json
import subprocess
from pathlib import Path

import pytest
from forecasting_tools import BinaryQuestion, MultipleChoiceQuestion, NumericQuestion
from forecasting_tools.data_models.data_organizer import DataOrganizer
from forecasting_tools.data_models.questions import DiscreteQuestion

from backtest import collect
from bot import fixtures

ROOT = Path(__file__).resolve().parent.parent

FAKE_TOKEN = "FAKE-METACULUS-TOKEN-0000"


def resolved_post(kind: str, post_id: int, resolution: str, **question_changes) -> dict:
    """F009 가짜 문제를 '해결된 문제'로 바꿔요. 번호와 정답은 시험마다 정해요."""
    post = fixtures.load_fixture_post_json(kind)
    question = post["question"]
    post["id"] = post_id
    question["id"] = post_id + 100
    question["post_id"] = post_id
    for target in (post, question):
        target["status"] = "resolved"
        target["open_time"] = "2026-11-20T03:00:00Z"
        target["scheduled_close_time"] = "2026-11-20T06:00:00Z"
        target["actual_close_time"] = "2026-11-20T06:00:00Z"
        target["scheduled_resolve_time"] = "2026-12-01T00:00:00Z"
        target["actual_resolve_time"] = "2026-11-28T12:00:00Z"
    post["resolved"] = True
    question["resolution_set_time"] = "2026-11-28T12:30:00Z"
    question["resolution"] = resolution
    question["my_forecasts"] = {"history": [], "latest": None}
    post["key_factors"] = [{"text": "after-close community note"}]
    question.update(question_changes)
    return post


def hidden_post(kind: str, post_id: int) -> dict:
    """로그인 안 한 요청에 Metaculus가 주는 모양: 본문·해결 기준·세부 조건·정답이 비어 있어요."""
    post = resolved_post(kind, post_id, "yes")
    for key in ("description", "resolution_criteria", "fine_print", "resolution"):
        post["question"][key] = None
    post["user_permission"] = "forecaster"
    return post


def group_post(post_id: int) -> dict:
    return {"id": post_id, "title": "Group of questions", "status": "resolved",
            "group_of_questions": {"questions": []}}


def four_good_posts() -> list[dict]:
    return [
        resolved_post("binary", 910001, "no"),
        resolved_post("numeric", 910002, "523456.0"),
        resolved_post("discrete", 910003, "7"),
        resolved_post("multiple_choice", 910004, "Orange Party"),
    ]


class FakeApi:
    """Metaculus 글 목록 API 흉내. offset·limit로 잘라서 돌려주고, 부른 기록을 남겨요."""

    def __init__(self, posts: list[dict]):
        self.posts = posts
        self.calls: list[tuple[int, int]] = []

    def __call__(self, offset: int, limit: int) -> dict:
        self.calls.append((offset, limit))
        page = copy.deepcopy(self.posts[offset: offset + limit])
        has_more = offset + limit < len(self.posts)
        return {"results": page, "next": "https://example.invalid/next" if has_more else None}


def run(posts, count, tmp_path, **kwargs):
    api = FakeApi(posts)
    result = collect.collect(count=count, out_dir=tmp_path, fetch_page=api, **kwargs)
    return api, result


def saved_files(tmp_path: Path) -> list[Path]:
    return sorted(tmp_path.glob("*.json"))


# ---------- 저장 ----------

def test_saves_requested_number_of_questions_one_file_each(tmp_path):
    _, result = run(four_good_posts(), 3, tmp_path)
    assert [r["post_id"] for r in result.saved] == [910001, 910002, 910003]
    assert [p.name for p in saved_files(tmp_path)] == ["910001.json", "910002.json", "910003.json"]


def test_saved_file_has_every_field(tmp_path):
    run(four_good_posts(), 4, tmp_path)
    files = saved_files(tmp_path)
    assert len(files) == 4
    for path in files:
        record = json.loads(path.read_text(encoding="utf-8"))
        assert record["format"] == "nunchi-backtest-question/1"
        assert set(collect.RECORD_FIELDS) <= set(record), path.name
        for key in collect.RECORD_FIELDS:
            assert record[key] not in (None, ""), f"{path.name}: {key} 칸이 비었어요"
        question = record["post"]["question"]
        for key in ("title", "description", "resolution_criteria"):
            assert isinstance(question[key], str) and question[key].strip()
        assert isinstance(question["fine_print"], str)
        assert record["url"] == f"https://www.metaculus.com/questions/{record['post_id']}/"


def test_record_values_match_the_api(tmp_path):
    _, result = run(four_good_posts(), 4, tmp_path)
    by_id = {r["post_id"]: r for r in result.saved}
    numeric = by_id[910002]
    assert numeric["question_id"] == 910102
    assert numeric["type"] == "numeric"
    assert numeric["resolution"] == "523456.0"
    assert numeric["open_time"] == "2026-11-20T03:00:00Z"
    assert numeric["close_time"] == "2026-11-20T06:00:00Z"
    assert numeric["resolve_time"] == "2026-11-28T12:00:00Z"
    assert by_id[910004]["resolution"] == "Orange Party"
    assert by_id[910001]["resolution"] == "no"


def test_close_time_is_the_actual_close_when_it_closed_early(tmp_path):
    """일찍 해결돼서 일찍 닫힌 문제는 실제 닫힌 시각이 기준이에요. 예정 마감을 쓰면
    닫힌 뒤(답이 알려진 뒤)의 정보가 채점에 섞일 수 있어요."""
    post = resolved_post("binary", 910012, "yes", actual_close_time="2026-11-20T04:30:00Z",
                         scheduled_close_time="2026-11-25T06:00:00Z")
    _, result = run([post], 1, tmp_path)
    assert result.saved[0]["close_time"] == "2026-11-20T04:30:00Z"


def test_close_time_falls_back_to_scheduled_close(tmp_path):
    post = resolved_post("binary", 910011, "yes", actual_close_time=None,
                         scheduled_close_time="2026-11-21T06:00:00Z")
    _, result = run([post], 1, tmp_path)
    assert result.saved[0]["close_time"] == "2026-11-21T06:00:00Z"


# ---------- 정답 숨기기 (미래 엿보기 막기) ----------

def test_bot_facing_post_has_no_answer(tmp_path):
    _, result = run(four_good_posts(), 4, tmp_path)
    for record in result.saved:
        post = record["post"]
        question = post["question"]
        assert question["resolution"] is None
        assert question["actual_resolve_time"] is None
        assert question["resolution_set_time"] is None
        assert question["status"] == "closed"
        assert post["status"] == "closed"
        assert post["resolved"] is False
        assert post["actual_resolve_time"] is None
        assert "aggregations" not in question  # 모두의 예측(커뮤니티 예측)도 빼요
        assert "my_forecasts" not in question  # 우리 봇이 예전에 낸 예측도 빼요
        assert "key_factors" not in post       # 마감 뒤에 달릴 수 있는 사용자 글
        assert record["resolution"] is not None


def test_blinding_does_not_change_the_api_object():
    post = resolved_post("binary", 910021, "yes")
    original = copy.deepcopy(post)
    collect.blind_post(post)
    assert post == original


def test_bot_reads_the_saved_post_like_a_live_question(tmp_path):
    _, result = run(four_good_posts(), 4, tmp_path)
    expected = {910001: BinaryQuestion, 910002: NumericQuestion,
                910003: DiscreteQuestion, 910004: MultipleChoiceQuestion}
    for record in result.saved:
        q = DataOrganizer.get_question_from_post_json(record["post"])
        assert type(q) is expected[record["post_id"]]
        assert q.resolution_string is None
        assert q.actual_resolution_time is None
        source = record["post"]["question"]
        assert q.question_text == source["title"]
        assert q.background_info == source["description"]
        assert q.resolution_criteria == source["resolution_criteria"]
        assert q.fine_print == source["fine_print"]


# ---------- 건너뛰기 ----------

def test_skips_group_posts_and_types_we_do_not_score(tmp_path):
    date_post = resolved_post("binary", 910031, "2026-11-25", type="date")
    posts = [group_post(910030), date_post] + four_good_posts()
    _, result = run(posts, 4, tmp_path)
    assert [r["post_id"] for r in result.saved] == [910001, 910002, 910003, 910004]
    assert result.skipped[collect.SKIP_GROUP] == 1
    assert result.skipped[collect.SKIP_TYPE] == 1


@pytest.mark.parametrize("resolution", ["annulled", "ambiguous"])
def test_skips_annulled_and_ambiguous(tmp_path, resolution):
    posts = [resolved_post("binary", 910041, resolution)] + four_good_posts()
    _, result = run(posts, 4, tmp_path)
    assert 910041 not in [r["post_id"] for r in result.saved]
    assert result.skipped[collect.SKIP_UNSCORABLE] == 1


def test_skips_unresolved(tmp_path):
    post = resolved_post("binary", 910042, "yes")
    post["question"]["status"] = "closed"
    _, result = run([post], 1, tmp_path)
    assert result.saved == []
    assert result.skipped[collect.SKIP_NOT_RESOLVED] == 1


@pytest.mark.parametrize(
    "kind, resolution",
    [
        ("binary", "maybe"),
        ("multiple_choice", "Purple Party"),  # 선택지에 없음
        ("numeric", "about 5"),
        ("discrete", ""),
    ],
)
def test_skips_answers_we_cannot_score(tmp_path, kind, resolution):
    _, result = run([resolved_post(kind, 910050, resolution)], 1, tmp_path)
    assert result.saved == []
    assert result.skipped[collect.SKIP_BAD_ANSWER] == 1
    assert saved_files(tmp_path) == []


@pytest.mark.parametrize("resolution", ["above_upper_bound", "below_lower_bound", "-3.5"])
def test_accepts_out_of_range_numeric_answers(tmp_path, resolution):
    _, result = run([resolved_post("numeric", 910051, resolution)], 1, tmp_path)
    assert [r["resolution"] for r in result.saved] == [resolution]


@pytest.mark.parametrize(
    "field, value",
    [("description", ""), ("resolution_criteria", "   "), ("title", None),
     ("fine_print", None), ("open_time", None)],
)
def test_skips_question_with_a_missing_field(tmp_path, field, value):
    post = resolved_post("binary", 910060, "yes", **{field: value})
    _, result = run([post], 1, tmp_path)
    assert result.saved == []
    assert result.skipped[f"{collect.SKIP_MISSING}: {field}"] == 1


def test_skips_numeric_without_range(tmp_path):
    post = resolved_post("numeric", 910061, "500000")
    post["question"]["scaling"]["range_max"] = None
    _, result = run([post], 1, tmp_path)
    assert result.saved == []
    assert result.skipped[f"{collect.SKIP_MISSING}: scaling.range_max"] == 1


def test_skips_question_the_bot_cannot_read(tmp_path, monkeypatch):
    def broken_reader(post_json):
        raise ValueError("bot cannot parse this")

    monkeypatch.setattr(DataOrganizer, "get_question_from_post_json", broken_reader)
    _, result = run([resolved_post("binary", 910065, "yes")], 1, tmp_path)
    assert result.saved == []
    assert result.skipped[collect.SKIP_UNREADABLE] == 1
    assert saved_files(tmp_path) == []


def test_hidden_text_is_not_saved_and_points_to_the_token(tmp_path):
    posts = [hidden_post("binary", 910070 + i) for i in range(3)]
    _, result = run(posts, 2, tmp_path)
    assert result.saved == []
    assert result.skipped[collect.SKIP_HIDDEN] == 3
    assert saved_files(tmp_path) == []
    assert "METACULUS_TOKEN" in collect.explain(result, token_present=False)
    with_token = collect.explain(result, token_present=True)
    assert "토큰이 있는데도" in with_token and "넣고" not in with_token


def test_hidden_permission_is_reported(tmp_path):
    posts = [hidden_post("binary", 910075 + i) for i in range(2)]
    _, result = run(posts, 1, tmp_path)
    assert result.hidden_permissions == {"forecaster": 2}
    assert "user_permission" in collect.explain(result, token_present=True)
    assert "forecaster 2개" in collect.explain(result, token_present=True)


# ---------- 목록에서 비어 오면 글 하나씩 다시 받기 ----------
# 공식 성적 리뷰 도구(metaculus-bot-review)는 해결된 문제를 목록이 아니라
# 글 하나 주소(/api/posts/<번호>/)로 받아요. 목록에서 비어 오면 그 주소로 한 번 더 받아 봐요.

def test_hidden_in_list_is_fetched_again_by_its_own_address(tmp_path):
    listed = [hidden_post("binary", 910001), resolved_post("numeric", 910002, "523456.0")]
    asked = []

    def fetch_post(post_id):
        asked.append(post_id)
        return resolved_post("binary", post_id, "no")

    _, result = run(listed, 2, tmp_path, fetch_post=fetch_post)
    assert [r["post_id"] for r in result.saved] == [910001, 910002]
    assert [r["resolution"] for r in result.saved] == ["no", "523456.0"]
    assert asked == [910001]
    assert (result.detail_tries, result.detail_filled) == (1, 1)
    assert result.skipped[collect.SKIP_HIDDEN] == 0


def test_detail_is_only_asked_for_hidden_posts(tmp_path):
    asked = []
    _, result = run(four_good_posts(), 4, tmp_path, fetch_post=lambda pid: asked.append(pid))
    assert asked == []
    assert len(result.saved) == 4


def test_detail_tries_are_capped_when_they_stay_hidden(tmp_path):
    listed = [hidden_post("binary", 913000 + i) for i in range(30)]
    asked = []

    def fetch_post(post_id):
        asked.append(post_id)
        return hidden_post("binary", post_id)

    _, result = run(listed, 5, tmp_path, fetch_post=fetch_post, max_detail_tries=3)
    assert asked == [913000, 913001, 913002]  # 끝없이 묻지 않아요
    assert (result.detail_tries, result.detail_filled) == (3, 0)
    assert result.skipped[collect.SKIP_HIDDEN] == 30
    assert "3번" in collect.explain(result, token_present=True)


def test_detail_for_a_different_post_is_not_used(tmp_path):
    _, result = run([hidden_post("binary", 910001)], 1, tmp_path,
                    fetch_post=lambda pid: resolved_post("binary", pid + 1, "yes"))
    assert result.saved == []
    assert result.skipped[collect.SKIP_HIDDEN] == 1


# ---------- 쪽 넘기기 ----------

def test_stops_asking_once_it_has_enough(tmp_path):
    posts = four_good_posts() * 1
    api, result = run(posts, 2, tmp_path, page_size=2)
    assert len(result.saved) == 2
    assert api.calls == [(0, 2)]


def test_turns_pages_until_enough(tmp_path):
    posts = [hidden_post("binary", 910080 + i) for i in range(3)] + four_good_posts()
    api, result = run(posts, 4, tmp_path, page_size=3)
    assert len(result.saved) == 4
    assert api.calls == [(0, 3), (3, 3), (6, 3)]
    assert result.scanned == 7


def test_stops_at_last_page_or_page_limit(tmp_path):
    api, result = run(four_good_posts(), 10, tmp_path, page_size=3)
    assert len(result.saved) == 4
    assert api.calls == [(0, 3), (3, 3)]  # 다음 쪽이 없으면 멈춰요

    many_hidden = [hidden_post("binary", 911000 + i) for i in range(50)]
    api, result = run(many_hidden, 5, tmp_path, page_size=4, max_pages=3)
    assert len(api.calls) == 3  # 끝없이 묻지 않아요
    assert result.saved == []


def test_same_post_on_two_pages_is_saved_once(tmp_path):
    good = four_good_posts()
    posts = [good[0], good[1], good[1], good[2]]
    _, result = run(posts, 3, tmp_path, page_size=2)
    assert [r["post_id"] for r in result.saved] == [910001, 910002, 910003]


# ---------- 진짜 API 부르기 (requests를 가짜로 바꿔서) ----------

class FakeResponse:
    def __init__(self, status_code=200, payload=None):
        self.status_code = status_code
        self._payload = payload if payload is not None else {"results": [], "next": None}

    def raise_for_status(self):
        if self.status_code >= 400:
            raise RuntimeError(f"HTTP {self.status_code}")

    def json(self):
        return self._payload


def test_api_call_sends_token_only_in_header_and_asks_for_resolved_types(monkeypatch):
    calls = []

    def fake_get(url, params=None, headers=None, timeout=None):
        calls.append((url, params, headers, timeout))
        return FakeResponse()

    monkeypatch.setattr(collect.requests, "get", fake_get)
    collect.fetch_page_from_api(offset=40, limit=20, token=FAKE_TOKEN)
    url, params, headers, timeout = calls[0]
    assert url == "https://www.metaculus.com/api/posts/"
    assert ("statuses", "resolved") in params
    assert ("offset", 40) in params and ("limit", 20) in params
    assert sorted(v for k, v in params if k == "forecast_type") == sorted(collect.TYPES)
    assert ("order_by", "-actual_resolve_time") in params
    assert headers["Authorization"] == f"Token {FAKE_TOKEN}"
    assert FAKE_TOKEN not in url and FAKE_TOKEN not in json.dumps(params)
    assert timeout

    calls.clear()
    collect.fetch_page_from_api(offset=0, limit=20, token=None)
    assert "Authorization" not in calls[0][2]


def test_single_post_call_uses_its_own_address_and_header_token(monkeypatch):
    calls = []

    def fake_get(url, params=None, headers=None, timeout=None):
        calls.append((url, params, headers, timeout))
        return FakeResponse(200, {"id": 46753})

    monkeypatch.setattr(collect.requests, "get", fake_get)
    assert collect.fetch_post_from_api(46753, token=FAKE_TOKEN) == {"id": 46753}
    url, params, headers, timeout = calls[0]
    assert url == "https://www.metaculus.com/api/posts/46753/"
    assert headers["Authorization"] == f"Token {FAKE_TOKEN}"
    assert FAKE_TOKEN not in url and FAKE_TOKEN not in json.dumps(params)
    assert timeout


def test_api_call_retries_when_busy(monkeypatch):
    replies = [FakeResponse(429), FakeResponse(503), FakeResponse(200, {"results": [1], "next": None})]
    monkeypatch.setattr(collect.requests, "get", lambda *a, **k: replies.pop(0))
    monkeypatch.setattr(collect.time, "sleep", lambda s: None)
    assert collect.fetch_page_from_api(offset=0, limit=5, token=None)["results"] == [1]


# ---------- 실행 명령 (main) ----------

def test_main_saves_writes_summary_and_hides_secrets_and_answers(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("METACULUS_TOKEN", FAKE_TOKEN)
    monkeypatch.setenv("GITHUB_SHA", "abc1234def")
    out = tmp_path / "questions"
    summary = tmp_path / "collect_latest.md"
    seen_tokens = []

    def fake_fetch(offset, limit, token):
        seen_tokens.append(token)
        return FakeApi(four_good_posts())(offset, limit)

    def no_detail(post_id, token):
        raise AssertionError("빈 글이 없으면 하나씩 다시 받지 않아요")

    code = collect.main(["--count", "4", "--out", str(out), "--summary", str(summary)],
                        fetch=fake_fetch, fetch_post=no_detail)
    assert code == 0
    assert seen_tokens and set(seen_tokens) == {FAKE_TOKEN}
    assert len(saved_files(out)) == 4
    text = summary.read_text(encoding="utf-8")
    for post_id in (910001, 910002, 910003, 910004):
        assert str(post_id) in text
    assert "저장: 4개" in text
    assert "abc1234" in text
    printed = capsys.readouterr().out
    # 공개되는 곳(요약 파일, Actions 기록)에는 토큰·본문·정답 값이 없어야 해요
    for public in (text, printed):
        assert FAKE_TOKEN not in public
        assert "523456" not in public and "Orange Party" not in public
        assert "fictional museum" not in public  # 숫자형 배경 글
    for path in saved_files(out):
        assert FAKE_TOKEN not in path.read_text(encoding="utf-8")


def test_main_fails_when_it_cannot_get_enough(tmp_path, monkeypatch, capsys):
    monkeypatch.delenv("METACULUS_TOKEN", raising=False)
    hidden = [hidden_post("binary", 912000 + i) for i in range(4)]

    def fake_fetch(offset, limit, token):
        assert token is None
        return FakeApi(hidden)(offset, limit)

    detail_asked = []

    def fake_fetch_post(post_id, token):
        assert token is None
        detail_asked.append(post_id)
        return hidden_post("binary", post_id)

    summary = tmp_path / "not-yet" / "s.md"  # 아직 없는 폴더여도 만들어요
    code = collect.main(["--count", "2", "--out", str(tmp_path / "q"), "--summary", str(summary)],
                        fetch=fake_fetch, fetch_post=fake_fetch_post)
    assert code == 1
    assert saved_files(tmp_path / "q") == []
    assert detail_asked and len(detail_asked) <= collect.MAX_DETAIL_TRIES
    assert "METACULUS_TOKEN" in capsys.readouterr().out
    text = summary.read_text(encoding="utf-8")
    assert "저장: 0개" in text
    assert "하나씩 다시 받기" in text


@pytest.mark.parametrize("bad", ["0", "-1", "abc", "501"])
def test_main_rejects_silly_counts(bad, tmp_path):
    with pytest.raises(SystemExit):
        collect.main(["--count", bad, "--out", str(tmp_path)], fetch=lambda *a: {"results": []},
                     fetch_post=lambda *a: {})


def test_default_folder_is_backtest_questions():
    assert collect.DEFAULT_OUT_DIR == ROOT / "backtest" / "questions"


# ---------- 공개 저장소 보호 ----------

def test_collected_question_files_are_not_committed():
    """해결된 문제의 본문·정답은 로그인해야 보여요. 공개 저장소에 올리지 않게 git이 무시해요."""
    ignored = subprocess.run(
        ["git", "check-ignore", "-q", "backtest/questions/46753.json"], cwd=ROOT
    )
    assert ignored.returncode == 0, "모은 문제 파일이 git에 올라갈 수 있어요"
    kept = subprocess.run(
        ["git", "check-ignore", "-q", "backtest/questions/README.md"], cwd=ROOT
    )
    assert kept.returncode == 1, "설명 파일(README.md)은 올라가야 해요"


# ---------- Actions 수집 워크플로 (토큰은 GitHub에만 있어서 실제 수집은 여기서 돌아요) ----------

COLLECT_WORKFLOW = ROOT / ".github" / "workflows" / "backtest_collect.yaml"
COLLECT_MARK = "[collect]"


def load_collect_workflow() -> dict:
    import yaml

    return yaml.safe_load(COLLECT_WORKFLOW.read_text(encoding="utf-8"))


def test_collect_workflow_runs_only_with_its_mark_or_by_hand():
    from test_workflow_triggers import job_runs, triggers

    workflow = load_collect_workflow()
    assert set(triggers(workflow)) == {"push", "workflow_dispatch"}
    assert (triggers(workflow)["push"] or {}).get("branches") == ["main"]
    jobs = workflow.get("jobs") or {}
    assert jobs
    for name, job in jobs.items():
        condition = job.get("if")
        assert condition and COLLECT_MARK in condition, f"job '{name}'에 {COLLECT_MARK} 조건이 없어요"
        assert job_runs(condition, "push", f"F011 진행 {COLLECT_MARK}")
        assert job_runs(condition, "workflow_dispatch", None)
        assert not job_runs(condition, "push", "평소 커밋")
        assert not job_runs(condition, "push", "봇 고침 [test]")


def test_collect_workflow_uses_no_ai_keys_and_never_runs_the_bot():
    (job,) = load_collect_workflow()["jobs"].values()
    assert set(job.get("env") or {}) == {"METACULUS_TOKEN"}, "AI 키를 주면 돈이 나갈 수 있어요"
    runs = [str(step.get("run", "")) for step in job.get("steps") or []]
    assert not any("main.py" in run or "main_with_no_framework" in run for run in runs)
    assert any("python -m backtest.collect" in run and "--summary collect_latest.md" in run
               for run in runs)


def test_collect_workflow_publishes_only_the_summary():
    """모은 문제 파일(본문·정답)은 공개 가지에 올리지 않고, 요약만 올려요."""
    (job,) = load_collect_workflow()["jobs"].values()
    publish = [s for s in job["steps"] if "test-results" in str(s.get("run", ""))]
    assert len(publish) == 1
    script = publish[0]["run"]
    assert "collect_latest.md" in script
    assert "backtest/questions" not in script and ".json" not in script
    assert "git add -A" not in script, "요약 말고 다른 파일이 딸려 올라갈 수 있어요"
