"""제0호 8문제 판정 근거 시험 (F089).

Metaculus는 마감된 문제의 해결 기준·세부 조건을 로그인 없이 비워서 줘요(리뷰어 12-09 확인).
그래서 마감 전에 '무엇으로 정답을 가리는지'를 우리 말로 요약해 predictions/zero_criteria.json에
남기고, 정답 칸은 해결 예정 시각이 지난 뒤 공개 출처로 확인한 것만 채워요.

지키는 것
- 봉인 파일(predictions/2026-12-05-zero.json)의 8문제가 모두 있고, 문제마다 해결 출처 주소,
  무엇을 세는지, 경계·취소 처리, 마감·해결 예정 시각이 있어요.
- 정답은 해결 예정 시각 뒤에만 적을 수 있고, 정답·출처 주소·확인 날짜를 함께 적어요.
- 요약은 원문을 옮기지 않아요(주소·선택지 이름을 빼고 40글자 넘게 그대로 겹치면 잡아요).
- 요약은 그 문제 마감 전에 커밋돼 있고, 마감 뒤에 바뀌지 않아요(미래 엿보기 금지, 9조).
- 읽기 쉬운 표(predictions/zero_criteria.md)는 JSON에서 만든 그대로예요.

인터넷 없이 돌아요. Metaculus와 맞춰 보는 부분은 가짜 응답으로 시험해요.
"""
from __future__ import annotations

import copy
import json
import subprocess
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from backtest import zero_criteria as zc

ROOT = Path(__file__).resolve().parent.parent
ZERO_FILE = ROOT / "predictions" / "2026-12-05-zero.json"
CRITERIA_FILE = ROOT / "predictions" / "zero_criteria.json"
CRITERIA_MD = ROOT / "predictions" / "zero_criteria.md"
KST = timezone(timedelta(hours=9))

# 리뷰어가 12-09 00:45(KST)에 따로 적어 둔 마감 시각(features.json F089 설명, 손으로 옮김).
REVIEWER_CLOSE_KST = {
    46801: "2026-12-10 08:59",
    46800: "2026-12-10 21:00",
    45216: "2026-12-15 02:30",
    45619: "2026-12-15 10:00",
    46310: "2026-12-16 18:00",
    46720: "2026-12-18 09:00",
    46333: "2026-12-25 08:59",
    46082: "2026-12-31 16:59",
}

BEFORE_ALL = datetime(2026, 12, 9, 4, 0, tzinfo=KST)
AFTER_ALL = datetime(2027, 2, 1, tzinfo=KST)


# ---- 가짜 자료 -----------------------------------------------------------------------


def fake_question(qid=900001, qtype="multiple_choice", **over):
    q = {
        "id": qid,
        "title_ko": "가짜 문제",
        "type": qtype,
        "url": f"https://www.metaculus.com/questions/{qid}/",
        "close": "2026-12-10T08:59:00+09:00",
        "resolve": "2026-12-11T21:00:00+09:00",
        "sources": ["https://example.org/results"],
        "what": ["가짜 시장에서 12월에 팔린 사과 수를 세요."],
        "edge": ["시장이 문을 닫으면 무효예요."],
        "missed": False,
        "answer": None,
        "answer_source": None,
        "answer_checked": None,
    }
    if qtype == "multiple_choice":
        q["options"] = ["Less than 4", "4", "5 or more"]
    elif qtype == "discrete":
        q["range"] = {"min": 0, "max": 10, "open_lower": False, "open_upper": False}
    q.update(over)
    return q


def fake_data(*questions):
    return {
        "format": zc.FORMAT,
        "about": "가짜",
        "read_at": "2026-12-09T03:44:00+09:00",
        "questions": list(questions) or [fake_question()],
    }


def problems_of(data, now=BEFORE_ALL, ids=None):
    """가짜 자료 검사. ids를 안 주면 가짜 자료에 있는 번호를 기대해요(봉인 8문제 대신)."""
    if ids is None:
        ids = [q["id"] for q in data["questions"]]
    return zc.validate(data, now=now, expected_ids=ids)


# ---- 진짜 파일 -----------------------------------------------------------------------


def test_real_file_covers_the_eight_sealed_questions():
    zero = json.loads(ZERO_FILE.read_text(encoding="utf-8"))
    data = zc.load(CRITERIA_FILE)
    ids = [q["id"] for q in data["questions"]]
    assert sorted(ids) == sorted(q["id"] for q in zero["q"])
    assert len(ids) == len(set(ids)) == 8


def test_real_file_is_valid_now():
    data = zc.load(CRITERIA_FILE)
    assert zc.validate(data, now=datetime.now(timezone.utc)) == []


def test_real_file_has_no_answers_before_resolution_times():
    # 해결 예정 시각이 아직 안 온 문제는 정답 칸 세 개가 모두 비어 있어요.
    # (뒷 세션이 해결 뒤에 정답을 채워도 이 시험은 그대로 통과해요.)
    now = datetime.now(timezone.utc)
    data = zc.load(CRITERIA_FILE)
    for q in data["questions"]:
        if now < zc.parse_time(q["resolve"]):
            assert [q[k] for k in zc.ANSWER_KEYS] == [None, None, None], q["id"]


def test_real_close_times_match_reviewer_list():
    data = zc.load(CRITERIA_FILE)
    got = {q["id"]: zc.parse_time(q["close"]).astimezone(KST).strftime("%Y-%m-%d %H:%M")
           for q in data["questions"]}
    assert got == REVIEWER_CLOSE_KST


def test_real_types_match_sealed_shapes():
    # 봉인 파일·그림자 예측 기록과 같은 유형 (손으로 옮김).
    data = zc.load(CRITERIA_FILE)
    types = {q["id"]: q["type"] for q in data["questions"]}
    assert types == {
        46801: "multiple_choice", 46800: "multiple_choice", 45216: "multiple_choice",
        46310: "multiple_choice", 45619: "discrete", 46333: "discrete",
        46720: "binary", 46082: "binary",
    }


def test_real_markdown_is_rendered_from_json():
    data = zc.load(CRITERIA_FILE)
    assert CRITERIA_MD.read_text(encoding="utf-8") == zc.render_md(data)


def test_real_summaries_never_copy_long_runs_of_their_own_urls_text():
    # 원문 없이 할 수 있는 만큼: 요약 줄 안에 영어가 40글자 넘게 이어지지 않아요.
    # (원문과의 진짜 겹침 검사는 --check-live가 Metaculus 공개 정보로 해요.)
    data = zc.load(CRITERIA_FILE)
    for q in data["questions"]:
        for line in zc.summary_lines(q):
            cleaned = zc.strip_allowed(line, q.get("options") or [])
            assert zc.longest_ascii_run(cleaned) <= zc.MAX_OVERLAP, (q["id"], line)


# ---- validate: 빠진 것 잡기 ------------------------------------------------------------


def test_fake_file_is_valid():
    assert problems_of(fake_data()) == []


@pytest.mark.parametrize("field", ["sources", "what", "edge"])
def test_empty_required_list_is_a_problem(field):
    data = fake_data(fake_question(**{field: []}))
    assert any(field in p for p in problems_of(data))


def test_source_must_be_a_web_address():
    data = fake_data(fake_question(sources=["FIDE 공식 발표"]))
    assert any("sources" in p for p in problems_of(data))


@pytest.mark.parametrize("field", ["close", "resolve"])
def test_missing_or_naive_time_is_a_problem(field):
    assert problems_of(fake_data(fake_question(**{field: None})))
    assert problems_of(fake_data(fake_question(**{field: "2026-12-10T08:59:00"})))  # 시간대 없음


def test_resolve_before_close_is_a_problem():
    data = fake_data(fake_question(resolve="2026-12-09T08:59:00+09:00"))
    assert any("resolve" in p for p in problems_of(data))


def test_multiple_choice_needs_distinct_options():
    assert problems_of(fake_data(fake_question(options=[])))
    assert problems_of(fake_data(fake_question(options=["A"])))
    assert problems_of(fake_data(fake_question(options=["A", "B", "A"])))


def test_discrete_needs_a_range():
    q = fake_question(qtype="discrete")
    del q["range"]
    assert problems_of(fake_data(q))
    bad = fake_question(qtype="discrete", range={"min": 5, "max": 5, "open_lower": False, "open_upper": False})
    assert problems_of(fake_data(bad))


def test_binary_has_no_options_or_range():
    assert problems_of(fake_data(fake_question(qtype="binary"))) == []
    assert problems_of(fake_data(fake_question(qtype="binary", options=["Yes", "No"])))


def test_unknown_type_is_a_problem():
    assert problems_of(fake_data(fake_question(qtype="date")))


def test_duplicate_ids_are_a_problem():
    data = fake_data(fake_question(qid=1), fake_question(qid=1))
    assert any("두 번" in p for p in problems_of(data))


def test_expected_ids_must_all_be_there():
    data = fake_data(fake_question(qid=1))
    assert problems_of(data, ids=[1]) == []
    assert any("2" in p for p in problems_of(data, ids=[1, 2]))
    assert any("3" in p for p in problems_of(fake_data(fake_question(qid=1), fake_question(qid=3)), ids=[1]))


def test_real_ids_default_to_the_sealed_file():
    # expected_ids를 안 주면 봉인 파일 8문제를 기대해요. 가짜 한 문제는 모자라요.
    assert zc.validate(fake_data(), now=BEFORE_ALL)


def test_wrong_format_is_a_problem():
    data = fake_data()
    data["format"] = "something-else"
    assert problems_of(data)


# ---- validate: 정답 칸 ---------------------------------------------------------------


def answered(qtype="multiple_choice", answer="4", **over):
    fields = {
        "answer": answer,
        "answer_source": "https://example.org/results/2026",
        "answer_checked": "2026-12-12",
    }
    fields.update(over)
    return fake_question(qtype=qtype, **fields)


def test_answer_after_resolution_with_source_is_fine():
    assert problems_of(fake_data(answered()), now=AFTER_ALL) == []


def test_answer_before_resolution_time_is_a_problem():
    probs = problems_of(fake_data(answered()), now=datetime(2026, 12, 11, 20, 59, tzinfo=KST))
    assert any("해결 예정" in p for p in probs)


def test_answer_needs_source_and_date():
    assert problems_of(fake_data(answered(answer_source=None)), now=AFTER_ALL)
    assert problems_of(fake_data(answered(answer_source="뉴스")), now=AFTER_ALL)
    assert problems_of(fake_data(answered(answer_checked=None)), now=AFTER_ALL)
    q = fake_question(answer=None, answer_source="https://example.org", answer_checked="2026-12-12")
    assert any("함께" in p for p in problems_of(fake_data(q), now=AFTER_ALL))  # 반쯤 채움


def test_answer_checked_before_resolution_day_is_a_problem():
    assert problems_of(fake_data(answered(answer_checked="2026-12-10")), now=AFTER_ALL)


def test_multiple_choice_answer_must_be_an_option():
    assert problems_of(fake_data(answered(answer="6")), now=AFTER_ALL)
    assert problems_of(fake_data(answered(answer="5 or more")), now=AFTER_ALL) == []


def test_binary_answer_is_yes_no_or_void():
    for good in ("예", "아니오", "무효"):
        assert problems_of(fake_data(answered("binary", good)), now=AFTER_ALL) == []
    assert problems_of(fake_data(answered("binary", "Yes")), now=AFTER_ALL)


def test_discrete_answer_is_an_integer_inside_closed_bounds():
    assert problems_of(fake_data(answered("discrete", 7)), now=AFTER_ALL) == []
    assert problems_of(fake_data(answered("discrete", 11)), now=AFTER_ALL)
    assert problems_of(fake_data(answered("discrete", 6.5)), now=AFTER_ALL)
    assert problems_of(fake_data(answered("discrete", "7")), now=AFTER_ALL)
    open_up = {"min": 50, "max": 80, "open_lower": True, "open_upper": True}
    assert problems_of(fake_data(answered("discrete", 83, range=open_up)), now=AFTER_ALL) == []
    assert problems_of(fake_data(answered("discrete", 47, range=open_up)), now=AFTER_ALL) == []


def test_void_is_allowed_for_every_type():
    for qtype in ("multiple_choice", "discrete", "binary"):
        assert problems_of(fake_data(answered(qtype, "무효")), now=AFTER_ALL) == []


# ---- 원문 겹침 검사 ------------------------------------------------------------------

ORIGINAL = (
    "This question resolves as the total number of apples sold at the "
    "[Village Market](https://market.example.org/) during December 2026."
)


# 원문 'the total number…'에서 'total'부터. 앞 글자를 ':'로 둬서 원문의 띄어쓰기와 안 이어져요.
COPY_FROM = "total number of apples sold at the Village Market during December 2026."


def test_long_verbatim_copy_is_caught():
    line = "사과 수:" + COPY_FROM[:41]  # 41글자 그대로
    assert zc.longest_overlap(line, ORIGINAL, allowed=[]) == 41
    assert len(zc.overlap_problems({"id": 1, "what": [line], "edge": ["x"]}, ORIGINAL)) == 1


def test_short_option_names_do_not_cut_a_copied_line():
    # 선택지 '4'를 지우면 베낀 줄이 둘로 끊겨 40글자 밑으로 숨어요. 짧은 이름은 안 지워요.
    original = "Apples were sold at the market 4 times during the cold December of 2026."
    line = "메모: apples were sold at the market 4 times during the cold December"
    assert zc.longest_overlap(line, original, allowed=["4", "5"]) > 40


def test_bare_url_in_original_does_not_count():
    url = "https://www.weather.gov/wrh/Climate?wfo=okx&tab=nowdata"
    original = f"Use the table at {url} when it is consulted."
    assert zc.longest_overlap(f"출처는 {url} 이에요", original, allowed=[]) <= 40


def test_copied_title_is_caught():
    q = {"id": 3, "title_ko": "the total number of apples sold at the Village Market", "what": ["x"], "edge": ["y"]}
    assert len(zc.overlap_problems(q, ORIGINAL)) == 1


def test_forty_characters_are_allowed():
    line = "사과 수:" + COPY_FROM[:40]  # 40글자
    assert zc.longest_overlap(line, ORIGINAL, allowed=[]) == 40
    assert zc.overlap_problems({"id": 1, "what": [line], "edge": ["x"]}, ORIGINAL) == []


def test_overlap_ignores_case_spacing_and_markdown_links():
    line = "TOTAL NUMBER OF APPLES   SOLD AT THE VILLAGE MARKET DURING december"
    assert zc.longest_overlap(line, ORIGINAL, allowed=[]) > 40


def test_urls_and_option_names_do_not_count():
    long_option = "apples sold at the Village Market during December 2026"
    line = f"출처 https://market.example.org/ 선택지 '{long_option}'"
    assert zc.longest_overlap(line, ORIGINAL, allowed=[long_option]) <= 40
    assert zc.longest_overlap(line, ORIGINAL, allowed=[]) > 40


def test_overlap_problems_name_the_question_and_line():
    q = {"id": 7, "what": ["the total number of apples sold at the Village Market"], "edge": ["짧음"]}
    probs = zc.overlap_problems(q, ORIGINAL)
    assert len(probs) == 1 and "7" in probs[0]


# ---- Metaculus 공개 정보와 맞춰 보기 (가짜 응답) -----------------------------------------


def fake_post(q, **over):
    question = {
        "type": q["type"],
        "status": "open",
        "scheduled_close_time": zc.parse_time(q["close"]).astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "scheduled_resolve_time": zc.parse_time(q["resolve"]).astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "options": q.get("options"),
        "scaling": {"nominal_min": None, "nominal_max": None,
                    "open_lower_bound": False, "open_upper_bound": False},
        "resolution_criteria": ORIGINAL,
        "fine_print": "If the market is closed, this question will be annulled.",
    }
    if q["type"] == "discrete":
        r = q["range"]
        question["scaling"] = {"nominal_min": r["min"], "nominal_max": r["max"],
                               "open_lower_bound": r["open_lower"], "open_upper_bound": r["open_upper"]}
    question.update(over)
    return {"id": q["id"], "status": question["status"], "question": question}


def live(data, posts):
    return zc.check_live(data, fetch=lambda pid: posts[pid])


def test_live_check_passes_when_everything_matches():
    q = fake_question()
    problems, notes = live(fake_data(q), {q["id"]: fake_post(q)})
    assert problems == []


def test_live_check_catches_changed_options():
    q = fake_question()
    post = fake_post(q, options=["Less than 4", "4", "5", "6 or more"])
    problems, _ = live(fake_data(q), {q["id"]: post})
    assert any("options" in p for p in problems)


def test_live_check_catches_reordered_options():
    q = fake_question()
    post = fake_post(q, options=["4", "Less than 4", "5 or more"])
    assert live(fake_data(q), {q["id"]: post})[0]


def test_live_check_catches_moved_close_or_resolve_time():
    q = fake_question()
    assert live(fake_data(q), {q["id"]: fake_post(q, scheduled_close_time="2026-12-10T00:00:00Z")})[0]
    assert live(fake_data(q), {q["id"]: fake_post(q, scheduled_resolve_time="2026-12-12T12:00:00Z")})[0]


def test_live_check_catches_type_and_range_changes():
    q = fake_question(qtype="discrete")
    assert live(fake_data(q), {q["id"]: fake_post(q, type="numeric")})[0]
    post = fake_post(q)
    post["question"]["scaling"]["nominal_max"] = 12
    assert live(fake_data(q), {q["id"]: post})[0]
    post = fake_post(q)
    post["question"]["scaling"]["open_upper_bound"] = True
    assert live(fake_data(q), {q["id"]: post})[0]


def test_live_check_catches_copied_summary_line():
    q = fake_question(what=["the total number of apples sold at the Village Market during December"])
    problems, _ = live(fake_data(q), {q["id"]: fake_post(q)})
    assert any("겹침" in p for p in problems)


def test_live_check_reads_fine_print_too():
    q = fake_question(edge=["if the market is closed, this question will be annulled"])
    assert live(fake_data(q), {q["id"]: fake_post(q)})[0]


def test_live_check_notes_hidden_text_instead_of_passing_silently():
    q = fake_question()
    post = fake_post(q, status="closed", resolution_criteria="", fine_print="")
    problems, notes = live(fake_data(q), {q["id"]: post})
    assert problems == []
    assert any("못" in n for n in notes)


def test_live_check_reports_fetch_failure():
    q = fake_question()

    def boom(pid):
        raise OSError("network down")

    problems, _ = zc.check_live(fake_data(q), fetch=boom)
    assert any("network down" in p for p in problems)


# ---- 마감 전에 커밋됐는지 (git 기록) -----------------------------------------------------


def _git(*args):
    return subprocess.run(["git", *args], cwd=ROOT, capture_output=True, text=True)


def test_summaries_were_committed_before_each_close_and_not_changed_after():
    if _git("rev-parse", "--is-inside-work-tree").stdout.strip() != "true":
        pytest.skip("git 저장소가 아니에요")
    if _git("rev-parse", "--is-shallow-repository").stdout.strip() == "true":
        pytest.skip("얕은 복사본이라 기록을 다 볼 수 없어요")
    rel = CRITERIA_FILE.relative_to(ROOT).as_posix()
    if _git("ls-files", "--error-unmatch", rel).returncode != 0:
        pytest.skip("아직 커밋 전이에요")
    head = _git("show", f"HEAD:{rel}")
    current = zc.load(CRITERIA_FILE)
    if head.returncode != 0 or zc.summary_view(json.loads(head.stdout)) != zc.summary_view(current):
        pytest.skip("요약을 고치는 중이에요(커밋 전). 커밋한 뒤 다시 검사해요")
    for q in current["questions"]:
        if q.get("missed"):
            continue
        close = zc.parse_time(q["close"]).isoformat()
        sha = _git("log", "-1", "--format=%H", f"--before={close}", "--", rel).stdout.strip()
        assert sha, f"{q['id']}: 마감({q['close']}) 전에 커밋된 요약이 없어요. 늦었으면 missed=true로 적어요"
        old = json.loads(_git("show", f"{sha}:{rel}").stdout)
        old_q = {x["id"]: x for x in old["questions"]}.get(q["id"])
        assert old_q is not None, f"{q['id']}: 마감 전 커밋에 이 문제가 없어요"
        assert zc.summary_fields(old_q) == zc.summary_fields(q), f"{q['id']}: 마감 뒤에 요약이 바뀌었어요"


def test_summary_fields_leave_out_only_the_answer_slots():
    q = answered()
    fields = zc.summary_fields(q)
    assert "answer" not in fields and "answer_source" not in fields and "answer_checked" not in fields
    assert fields["what"] == q["what"] and fields["close"] == q["close"]
    other = copy.deepcopy(q)
    other["answer"] = "5 or more"
    assert zc.summary_fields(other) == fields


# ---- 읽기 쉬운 표 ---------------------------------------------------------------------


def test_markdown_shows_what_a_judge_needs():
    q = fake_question(qid=46801)
    md = zc.render_md(fake_data(q))
    for text in ("46801", "가짜 문제", "12-10 08:59", "12-11 21:00", "https://example.org/results",
                 "Less than 4", "5 or more", "가짜 시장", "무효예요", "비어 있음"):
        assert text in md, text


def test_markdown_shows_filled_answers_and_missed_flag():
    md = zc.render_md(fake_data(answered(qid=5, answer="5 or more")))
    assert "| 5 or more |" in md and "정답: 5 or more" in md
    assert "https://example.org/results/2026" in md and "2026-12-12" in md
    md = zc.render_md(fake_data(fake_question(missed=True)))
    assert "(놓침)" in md and "놓침(마감 뒤에 적음)" in md


def test_markdown_shows_discrete_range_with_open_bounds():
    rng = {"min": 50, "max": 80, "open_lower": True, "open_upper": True}
    md = zc.render_md(fake_data(fake_question(qtype="discrete", range=rng)))
    assert "50" in md and "80" in md and "열림" in md
