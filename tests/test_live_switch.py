"""실전 스위치 시험 (F003).

config/live.txt는 on/off 둘 중 하나이고, 기본은 off예요.
on이 되려면 FEEDBACK.md '## 지시' 아래에 감독의 "실전 승인"이 있어야 해요 (CLAUDE.md 규칙).
"""
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
LIVE = ROOT / "config" / "live.txt"
FEEDBACK = ROOT / "FEEDBACK.md"


def read_switch(text: str) -> str:
    """대회 워크플로의 gate와 똑같이 읽어요: 모든 공백 문자를 지움 (tr -d '[:space:]')."""
    return "".join(text.split())


def has_live_approval(feedback: str) -> bool:
    """머리말 안내문에도 '실전 승인'이라는 말이 있어서, '## 지시' 아래만 봐요."""
    _, found, orders = feedback.partition("## 지시")
    return bool(found) and "실전 승인" in orders


def test_switch_file_exists():
    assert LIVE.is_file(), "config/live.txt가 없어요"


def test_switch_value_is_on_or_off():
    value = read_switch(LIVE.read_text(encoding="utf-8"))
    assert value in {"on", "off"}, f"config/live.txt 값이 on/off가 아니에요: {value!r}"


def test_switch_on_needs_supervisor_approval():
    value = read_switch(LIVE.read_text(encoding="utf-8"))
    if value == "on":
        assert has_live_approval(FEEDBACK.read_text(encoding="utf-8")), (
            "실전 스위치가 on인데 FEEDBACK.md 지시 칸에 감독의 '실전 승인'이 없어요"
        )


def test_approval_check_ignores_header_text():
    header = '# 감독 지시함\n실전 예측을 켜는 "실전 승인"도 여기에 적어요.\n\n## 지시\n\n'
    assert not has_live_approval(header + "- 2026-12-05 실전 스위치는 계속 off예요.\n")
    assert has_live_approval(header + "- 2026-12-19 실전 승인: MiniBench에 출전해요.\n")
    assert not has_live_approval("지시 칸이 없는 파일, 실전 승인")


def test_switch_reading_matches_gate():
    # gate는 공백·줄바꿈을 지우고 정확히 'on'일 때만 켜요. 대문자나 오타는 꺼진 것으로 봐요.
    assert read_switch("on\n") == "on"
    assert read_switch("  o n \r\n") == "on"
    assert read_switch("On\n") != "on"
    assert read_switch("off\n") == "off"
