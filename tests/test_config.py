"""설정값 모으기 시험 (F008).

봇의 설정값(모델 이름, 예측 횟수, 비용 상한, 확률 자르기 범위, 대회 주소 등)은
bot/config.py 한곳에만 있어야 해요. main.py에 숫자나 참·거짓 값을 직접 적으면,
나중에 설정을 바꿀 때 한 군데를 놓치기 쉬워요. main.py는 config 값을 가져다 조립만 해요.
"""
from __future__ import annotations

import ast
import asyncio
import re
from pathlib import Path

import pytest
from forecasting_tools import BinaryPrediction, BinaryQuestion, GeneralLlm

from bot import config

ROOT = Path(__file__).resolve().parent.parent
MAIN_PY = ROOT / "main.py"
MODES = ("tournament", "metaculus_cup", "test_questions")


# ---- main.py 글자 검사 -------------------------------------------------------


def _main_tree() -> ast.Module:
    return ast.parse(MAIN_PY.read_text(encoding="utf-8"))


def _docstring_ids(tree: ast.AST) -> set[int]:
    """파일·클래스·함수 맨 위 설명글(docstring). 템플릿 사용 예시라 검사에서 빼요."""
    ids: set[int] = set()
    for node in ast.walk(tree):
        if isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)):
            first = node.body[0] if node.body else None
            if (
                isinstance(first, ast.Expr)
                and isinstance(first.value, ast.Constant)
                and isinstance(first.value.value, str)
            ):
                ids.add(id(first.value))
    return ids


def _subscript_ids(tree: ast.AST) -> set[int]:
    """목록[-1] 같은 자리 번호. 설정값이 아니라서 검사에서 빼요."""
    ids: set[int] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Subscript):
            ids.update(id(inner) for inner in ast.walk(node.slice))
    return ids


def test_main_has_no_number_settings():
    tree = _main_tree()
    skip = _subscript_ids(tree)
    found = [
        f"{node.lineno}번째 줄 {node.value!r}"
        for node in ast.walk(tree)
        if isinstance(node, ast.Constant)
        and isinstance(node.value, (int, float))
        and not isinstance(node.value, bool)
        and id(node) not in skip
    ]
    assert found == [], "main.py에 숫자 설정값이 직접 있어요. bot/config.py로 옮겨요: " + ", ".join(found)


# 설정이 아니라 프로그램 동작 방식인 것: 한 문제가 실패해도 나머지를 계속(return_exceptions),
# 키 검사를 엄격하게(strict).
_ALLOWED_TRUE_FALSE_KEYWORDS = {"return_exceptions", "strict"}


def test_main_has_no_true_false_settings():
    found: list[str] = []
    for node in ast.walk(_main_tree()):
        if (
            isinstance(node, (ast.Assign, ast.AnnAssign))
            and isinstance(node.value, ast.Constant)
            and isinstance(node.value.value, bool)
        ):
            found.append(f"{node.lineno}번째 줄 (= {node.value.value})")
        if (
            isinstance(node, ast.keyword)
            and isinstance(node.value, ast.Constant)
            and isinstance(node.value.value, bool)
            and node.arg not in _ALLOWED_TRUE_FALSE_KEYWORDS
        ):
            found.append(f"{node.value.lineno}번째 줄 ({node.arg}={node.value.value})")
    assert found == [], "main.py에 참·거짓 설정값이 직접 있어요. bot/config.py로 옮겨요: " + ", ".join(found)


def test_bot_is_built_with_values_from_config():
    calls = [
        node
        for node in ast.walk(_main_tree())
        if isinstance(node, ast.Call)
        and isinstance(node.func, ast.Name)
        and node.func.id == "FallTemplateBot2026"
    ]
    assert calls, "main.py에서 봇을 만드는 곳(FallTemplateBot2026(...))을 못 찾았어요"
    for call in calls:
        literal = [kw.arg for kw in call.keywords if isinstance(kw.value, ast.Constant)]
        assert literal == [], f"봇을 만들 때 값이 직접 적힌 설정: {literal}"


_MODEL_NAME = re.compile(r"claude|gpt-|gemini|sonnet|haiku|deepseek|grok|llama|mistral", re.I)


def test_main_has_no_model_names_or_tournament_addresses():
    tree = _main_tree()
    docstrings = _docstring_ids(tree)
    found = [
        f"{node.lineno}번째 줄 {node.value!r}"
        for node in ast.walk(tree)
        if isinstance(node, ast.Constant)
        and isinstance(node.value, str)
        and id(node) not in docstrings
        and (
            _MODEL_NAME.search(node.value)
            or "://" in node.value
            or "bot-testing-area" in node.value
        )
    ]
    assert found == [], "main.py에 모델 이름이나 대회 주소가 직접 있어요. bot/config.py로 옮겨요: " + ", ".join(found)


# ---- 옮긴 뒤에도 봇 동작이 같은지 --------------------------------------------


def test_config_keeps_template_behavior():
    """F008은 설정값의 자리만 옮겨요. 값은 옮기기 전 main.py와 같아야 해요.

    나중에 값을 일부러 바꿀 때(예: F037 확률 2%~98%)는 이 시험도 같이 고치고,
    PROGRESS.md에 왜 바꿨는지 적어요.
    """
    assert config.RESEARCH_REPORTS_PER_QUESTION == 1
    assert config.PREDICTIONS_PER_RESEARCH_REPORT == 5
    assert config.USE_RESEARCH_SUMMARY_TO_FORECAST is False
    assert config.PUBLISH_REPORTS_TO_METACULUS is True
    assert config.FOLDER_TO_SAVE_REPORTS_TO is None
    assert config.EXTRA_METADATA_IN_EXPLANATION is True
    assert config.SKIP_PREVIOUSLY_FORECASTED_BY_MODE == {
        "tournament": True,
        "metaculus_cup": False,
        "test_questions": False,
    }
    assert config.MAX_CONCURRENT_QUESTIONS == 1
    assert config.STRUCTURE_OUTPUT_VALIDATION_SAMPLES == 2
    assert (config.BINARY_PROBABILITY_MIN, config.BINARY_PROBABILITY_MAX) == (0.02, 0.98)
    assert config.TEST_TOURNAMENT_ID == "bot-testing-area"
    assert config.TOURNAMENT_URLS == {
        "tournament": "https://www.metaculus.com/tournament/fall-futureeval-2026/",
        "metaculus_cup": "https://www.metaculus.com/tournament/metaculus-cup-fall-2026/",
        "test_questions": "https://www.metaculus.com/tournament/bot-testing-area/",
    }
    assert config.SMART_SEARCHER_TEMPERATURE == 0
    assert config.SMART_SEARCHER_NUM_SEARCHES == 2
    assert config.SMART_SEARCHER_SITES_PER_SEARCH == 10
    assert config.SMART_SEARCHER_USE_ADVANCED_FILTERS is False
    assert config.RUN_COST_LIMIT_USD == 1.0


def test_every_mode_has_skip_setting_and_address():
    assert set(config.SKIP_PREVIOUSLY_FORECASTED_BY_MODE) == set(MODES)
    assert set(config.TOURNAMENT_URLS) == set(MODES)


class _FakeLlm(GeneralLlm):
    """인터넷 없이 정해진 글을 돌려주는 가짜 AI."""

    def __init__(self, text: str = "Probability: 30%") -> None:
        super().__init__(model="anthropic/claude-sonnet-5-5")
        self.fake_text = text

    async def invoke(self, prompt, *args, **kwargs) -> str:  # type: ignore[override]
        return self.fake_text


def _fake_llms(researcher: str | GeneralLlm | None = None) -> dict:
    return {
        "default": _FakeLlm(),
        "researcher": researcher if researcher is not None else _FakeLlm("research"),
        "summarizer": _FakeLlm("summary"),
        "parser": _FakeLlm("{}"),
    }


def _question() -> BinaryQuestion:
    return BinaryQuestion(
        question_text="Will test event happen?",
        page_url="https://example.org/questions/1",
        id_of_question=1,
        id_of_post=1,
    )


@pytest.fixture
def main_module(monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-test-not-real")
    import main

    return main


@pytest.mark.parametrize("mode", MODES)
def test_build_bot_uses_config_values(main_module, mode):
    bot = main_module.build_bot(mode, llms=_fake_llms())
    assert bot.research_reports_per_question == config.RESEARCH_REPORTS_PER_QUESTION
    assert bot.predictions_per_research_report == config.PREDICTIONS_PER_RESEARCH_REPORT
    assert bot.use_research_summary_to_forecast == config.USE_RESEARCH_SUMMARY_TO_FORECAST
    assert bot.publish_reports_to_metaculus == config.PUBLISH_REPORTS_TO_METACULUS
    assert bot.folder_to_save_reports_to == config.FOLDER_TO_SAVE_REPORTS_TO
    assert bot.extra_metadata_in_explanation == config.EXTRA_METADATA_IN_EXPLANATION
    assert bot.skip_previously_forecasted_questions == config.SKIP_PREVIOUSLY_FORECASTED_BY_MODE[mode]
    assert bot._max_concurrent_questions == config.MAX_CONCURRENT_QUESTIONS
    assert bot._structure_output_validation_samples == config.STRUCTURE_OUTPUT_VALIDATION_SAMPLES


def test_build_bot_reads_config_each_time(main_module, monkeypatch):
    # config 값을 바꾸면 main.py를 고치지 않아도 봇이 바뀐 값을 따라야 해요.
    monkeypatch.setattr(config, "RESEARCH_REPORTS_PER_QUESTION", 2)
    monkeypatch.setattr(config, "PREDICTIONS_PER_RESEARCH_REPORT", 3)
    monkeypatch.setattr(
        config,
        "SKIP_PREVIOUSLY_FORECASTED_BY_MODE",
        {"tournament": False, "metaculus_cup": True, "test_questions": True},
    )
    bot = main_module.build_bot("tournament", llms=_fake_llms())
    assert bot.research_reports_per_question == 2
    assert bot.predictions_per_research_report == 3
    assert bot.skip_previously_forecasted_questions is False
    assert main_module.build_bot("metaculus_cup", llms=_fake_llms()).skip_previously_forecasted_questions is True


def test_build_bot_rejects_unknown_mode(main_module):
    with pytest.raises(KeyError):
        main_module.build_bot("no-such-mode", llms=_fake_llms())


def _binary_forecast(main_module, monkeypatch, raw: float) -> float:
    async def fake_structure_output(*args, **kwargs):
        return BinaryPrediction(prediction_in_decimal=raw)

    monkeypatch.setattr(main_module, "structure_output", fake_structure_output)
    bot = main_module.build_bot("test_questions", llms=_fake_llms())
    result = asyncio.run(bot._binary_prompt_to_forecast(_question(), "prompt"))
    return result.prediction_value


@pytest.mark.parametrize(
    "raw, expected",
    [(0.001, 0.02), (0.01, 0.02), (0.999, 0.98), (0.3, 0.3)],
)
def test_binary_probability_cut_to_config_range(main_module, monkeypatch, raw, expected):
    assert _binary_forecast(main_module, monkeypatch, raw) == pytest.approx(expected)


def test_binary_probability_range_follows_config(main_module, monkeypatch):
    monkeypatch.setattr(config, "BINARY_PROBABILITY_MIN", 0.05)
    monkeypatch.setattr(config, "BINARY_PROBABILITY_MAX", 0.95)
    assert _binary_forecast(main_module, monkeypatch, 0.001) == pytest.approx(0.05)
    assert _binary_forecast(main_module, monkeypatch, 0.999) == pytest.approx(0.95)


def test_smart_searcher_settings_come_from_config(main_module, monkeypatch):
    captured: dict = {}

    class FakeSearcher:
        def __init__(self, **kwargs) -> None:
            captured.update(kwargs)

        async def invoke(self, prompt: str) -> str:
            return "found"

    monkeypatch.setattr(main_module, "SmartSearcher", FakeSearcher)
    monkeypatch.setattr(config, "SMART_SEARCHER_NUM_SEARCHES", 7)
    # 이 시험은 조사 도구 설정만 봐요. 기준 확률 칸(F027)은 tests/test_base_rate.py가 봐요.
    monkeypatch.setattr(config, "BASE_RATE_STEP", False)
    bot = main_module.build_bot(
        "test_questions", llms=_fake_llms(researcher="smart-searcher/openai/gpt-4o-mini")
    )
    assert asyncio.run(bot.run_research(_question())) == "found"
    assert captured == {
        "model": "openai/gpt-4o-mini",
        "temperature": config.SMART_SEARCHER_TEMPERATURE,
        "num_searches_to_run": 7,
        "num_sites_per_search": config.SMART_SEARCHER_SITES_PER_SEARCH,
        "use_advanced_filters": config.SMART_SEARCHER_USE_ADVANCED_FILTERS,
    }
