"""가짜 문제 데이터 불러오기 (F009).

tests/fixtures/questions/ 에 문제 유형마다 파일이 하나씩 있어요.
파일은 Metaculus가 실제로 돌려주는 글 묶음(API JSON) 모양이라, 진짜 봇이 문제를 받을 때와
같은 길(DataOrganizer.get_question_from_post_json)로 문제 객체를 만들어요.
인터넷과 키 없이 시험하고, 건식 실행(F010)할 때 써요.
"""
from __future__ import annotations

import json
from pathlib import Path

from forecasting_tools import MetaculusQuestion
from forecasting_tools.data_models.data_organizer import DataOrganizer

FIXTURE_DIR = Path(__file__).resolve().parent.parent / "tests" / "fixtures" / "questions"

# 대회에 나오는 문제 유형 4가지. 이 순서대로 불러와요.
FIXTURE_KINDS: tuple[str, ...] = ("binary", "numeric", "discrete", "multiple_choice")


def fixture_path(kind: str) -> Path:
    if kind not in FIXTURE_KINDS:
        raise ValueError(
            f"모르는 문제 유형이에요: {kind!r}. 쓸 수 있는 유형: {', '.join(FIXTURE_KINDS)}"
        )
    return FIXTURE_DIR / f"{kind}.json"


def load_fixture_post_json(kind: str) -> dict:
    """가짜 문제 파일 원문(API JSON)을 읽어요. 부를 때마다 새로 읽어요."""
    with fixture_path(kind).open(encoding="utf-8") as f:
        return json.load(f)


def load_fixture_question(kind: str) -> MetaculusQuestion:
    """가짜 문제 파일 하나를 문제 객체로 만들어요. 파일 속 유형이 이름과 다르면 실패해요."""
    post_json = load_fixture_post_json(kind)
    file_kind = post_json.get("question", {}).get("type")
    if file_kind != kind:
        raise ValueError(
            f"{kind}.json 안의 문제 유형이 {file_kind!r}이에요. {kind!r}여야 해요."
        )
    return DataOrganizer.get_question_from_post_json(post_json)


def load_all_fixture_questions() -> list[MetaculusQuestion]:
    """4가지 유형 가짜 문제를 정해진 순서(예/아니오, 숫자, 단계형, 객관식)로 불러요."""
    return [load_fixture_question(kind) for kind in FIXTURE_KINDS]
