"""모델 고르기 시험: Claude 키가 있으면 Claude, OpenRouter 키만 있으면 템플릿 기본값."""
from bot import config
from bot.llm_setup import choose_llms, describe_llms


def test_claude_key_picks_claude_models():
    llms = choose_llms({"ANTHROPIC_API_KEY": "sk-test-not-real"})
    assert llms is not None
    assert llms["default"].model == "anthropic/claude-sonnet-5-5"
    assert llms["parser"].model == "anthropic/claude-haiku-5-5"
    assert llms["summarizer"].model == "anthropic/claude-haiku-5-5"
    assert llms["researcher"] == config.CLAUDE_RESEARCHER == "keenable"  # Keenable 검색 (F025)
    assert llms["query_writer"].model == "anthropic/claude-haiku-5-5"  # 검색어 AI (F024)
    assert llms["base_rate"].model == "anthropic/claude-sonnet-5-5"  # 기준 확률 AI (F027)
    assert llms["base_rate"] is not llms["default"]  # 계량기가 목적을 따로 세게 다른 객체
    assert llms["fallback_researcher"].model == "anthropic/claude-sonnet-5-5"  # 검색 실패 때 대신 조사 (F029)
    assert set(llms) == {
        "default", "researcher", "summarizer", "parser", "query_writer", "base_rate", "fallback_researcher"
    }


def test_claude_wins_when_both_keys_exist():
    llms = choose_llms(
        {"ANTHROPIC_API_KEY": "sk-test-not-real", "OPENROUTER_API_KEY": "sk-or-test"}
    )
    assert llms is not None
    assert llms["default"].model == config.CLAUDE_FORECAST_MODEL


def test_openrouter_only_keeps_template_defaults():
    assert choose_llms({"OPENROUTER_API_KEY": "sk-or-test"}) is None


def test_placeholder_claude_key_counts_as_missing():
    assert choose_llms({"ANTHROPIC_API_KEY": "REPLACE_ME"}) is None
    assert choose_llms({"ANTHROPIC_API_KEY": "   "}) is None


def test_describe_llms_mentions_mode():
    assert "템플릿" in describe_llms(None)
    text = describe_llms(choose_llms({"ANTHROPIC_API_KEY": "sk-test-not-real"}))
    assert "claude-sonnet-5-5" in text and "claude-haiku-5-5" in text
