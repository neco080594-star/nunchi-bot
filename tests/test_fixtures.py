"""가짜 문제 데이터 시험 (F009).

tests/fixtures/questions/ 의 파일 4개(예/아니오, 숫자, 단계형 숫자, 객관식)를 읽어
봇이 쓰는 문제 객체로 만들 수 있는지 봐요. 파일은 Metaculus가 실제로 주는 글 묶음(API JSON)
모양이라, 진짜 봇과 같은 길(DataOrganizer.get_question_from_post_json)로 읽혀요.
기대값은 파일을 손으로 보고 적은 값이에요.
"""
from datetime import datetime

import pytest
from forecasting_tools import (
    BinaryQuestion,
    MultipleChoiceQuestion,
    NumericQuestion,
)
from forecasting_tools.data_models.questions import DiscreteQuestion, QuestionState

from bot import fixtures

KINDS = ["binary", "numeric", "discrete", "multiple_choice"]


def test_each_kind_has_its_own_file():
    for kind in KINDS:
        path = fixtures.fixture_path(kind)
        assert path.is_file(), f"{kind} 가짜 문제 파일이 없어요: {path}"
        assert path.parent.name == "questions"
        assert path.parent.parent.name == "fixtures"


def test_binary_fixture_becomes_binary_question():
    q = fixtures.load_fixture_question("binary")
    assert type(q) is BinaryQuestion
    assert q.get_question_type() == "binary"
    assert q.id_of_post == 900001
    assert q.id_of_question == 900101
    assert q.question_text == (
        "Will the fictional city of Nunchiville open its second subway line "
        "before January 1, 2030?"
    )
    assert q.page_url == "https://www.metaculus.com/questions/900001"
    # 아직 아무도 예측하지 않은 열린 문제예요.
    assert q.community_prediction_at_access_time is None
    assert q.previous_forecasts is None


def test_numeric_fixture_becomes_numeric_not_discrete():
    q = fixtures.load_fixture_question("numeric")
    assert type(q) is NumericQuestion
    assert q.get_question_type() == "numeric"
    assert q.id_of_post == 900002
    assert q.lower_bound == 100000.0
    assert q.upper_bound == 900000.0
    assert q.open_lower_bound is False
    assert q.open_upper_bound is True
    assert q.zero_point is None
    assert q.cdf_size == 201  # 보통 숫자형은 201칸
    assert q.unit_of_measure == "visitors"


def test_discrete_fixture_becomes_discrete_question_with_small_cdf():
    q = fixtures.load_fixture_question("discrete")
    assert type(q) is DiscreteQuestion
    assert q.get_question_type() == "discrete"
    assert q.id_of_post == 900003
    # 0~12개 금메달: 결과 13가지 → 누적 분포 14칸 (201칸이면 숫자형처럼 잘못 읽힌 것)
    assert q.cdf_size == 14
    assert q.nominal_lower_bound == 0
    assert q.nominal_upper_bound == 12
    # 단계형은 범위를 반 칸씩 넓혀서 0과 12도 칸 한가운데 오게 해요.
    assert q.lower_bound == -0.5
    assert q.upper_bound == 12.5
    assert q.open_lower_bound is False
    assert q.open_upper_bound is True
    assert q.unit_of_measure == "medals"


def test_multiple_choice_fixture_keeps_options_in_order():
    q = fixtures.load_fixture_question("multiple_choice")
    assert type(q) is MultipleChoiceQuestion
    assert q.get_question_type() == "multiple_choice"
    assert q.id_of_post == 900004
    assert q.options == ["Blue Party", "Green Party", "Orange Party", "Other"]
    assert q.option_is_instance_of == "Party"


@pytest.mark.parametrize("kind", KINDS)
def test_every_fixture_has_full_question_text_for_the_prompt(kind):
    q = fixtures.load_fixture_question(kind)
    # 설계서 원칙 3 '문제를 끝까지 읽기': 이 칸들이 비면 프롬프트에 None이 들어가요.
    for field in ["question_text", "background_info", "resolution_criteria", "fine_print"]:
        value = getattr(q, field)
        assert isinstance(value, str) and len(value.strip()) >= 20, f"{kind}.{field} 비었어요"
    assert q.state == QuestionState.OPEN
    assert q.already_forecasted is False
    assert q.tournament_slugs == ["bot-testing-area"]
    assert q.resolution_string is None  # 아직 해결 안 된 문제


@pytest.mark.parametrize("kind", KINDS)
def test_every_fixture_has_ordered_timezone_aware_dates(kind):
    q = fixtures.load_fixture_question(kind)
    dates = [q.published_time, q.open_time, q.close_time, q.scheduled_resolution_time]
    for d in dates:
        assert isinstance(d, datetime) and d.tzinfo is not None
    assert q.published_time <= q.open_time < q.close_time <= q.scheduled_resolution_time
    assert q.actual_resolution_time is None


def test_load_all_gives_one_question_per_kind_in_fixed_order():
    questions = fixtures.load_all_fixture_questions()
    assert [type(q) for q in questions] == [
        BinaryQuestion,
        NumericQuestion,
        DiscreteQuestion,
        MultipleChoiceQuestion,
    ]
    post_ids = [q.id_of_post for q in questions]
    question_ids = [q.id_of_question for q in questions]
    assert post_ids == [900001, 900002, 900003, 900004]
    assert len(set(question_ids)) == 4
    # 진짜 문제 번호(지금 4만 번대)와 겹치지 않게 90만 번대만 써요.
    assert all(900000 <= i < 1000000 for i in post_ids + question_ids)


def test_each_load_gives_a_fresh_object():
    # 한 시험이 문제 객체를 고쳐도 다음 시험에 새지 않아야 해요.
    first = fixtures.load_fixture_question("multiple_choice")
    first.options.append("Changed")
    first.question_text = "changed"
    second = fixtures.load_fixture_question("multiple_choice")
    assert second.options == ["Blue Party", "Green Party", "Orange Party", "Other"]
    assert second.question_text != "changed"


def test_unknown_kind_is_rejected_with_the_known_kinds():
    with pytest.raises(ValueError) as err:
        fixtures.load_fixture_question("date")
    message = str(err.value)
    for kind in KINDS:
        assert kind in message


def test_file_type_must_match_its_kind(tmp_path, monkeypatch):
    # numeric.json 안에 다른 유형이 들어가 있으면 조용히 넘어가지 않고 실패해요.
    import json

    data = fixtures.load_fixture_post_json("binary")
    (tmp_path / "numeric.json").write_text(json.dumps(data), encoding="utf-8")
    monkeypatch.setattr(fixtures, "FIXTURE_DIR", tmp_path)
    with pytest.raises(ValueError) as err:
        fixtures.load_fixture_question("numeric")
    assert "binary" in str(err.value) and "numeric" in str(err.value)
