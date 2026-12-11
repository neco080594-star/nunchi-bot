"""어떤 AI 모델을 쓸지 정해요.

- ANTHROPIC_API_KEY가 있으면: Claude 설정 (bot/config.py의 모델 이름).
- 없으면: None을 돌려줘서 공식 템플릿 기본값(OpenRouter 등)이 그대로 돌게 해요.
"""
from __future__ import annotations

import os
from typing import Mapping

from forecasting_tools import GeneralLlm

from bot import config

# .env.template에 들어 있는 자리표시 값. 이 값이면 키가 없는 것으로 봐요.
_PLACEHOLDER_VALUES = {"", "1234567890", "REPLACE_ME", "your-token-here", "your-api-key-here"}


def has_real_key(name: str, env: Mapping[str, str] | None = None) -> bool:
    env = os.environ if env is None else env
    return (env.get(name) or "").strip() not in _PLACEHOLDER_VALUES


def choose_llms(env: Mapping[str, str] | None = None) -> dict[str, GeneralLlm] | None:
    """Claude 키가 있으면 Claude 모델 묶음을, 없으면 None(템플릿 기본값)을 돌려줘요."""
    if not has_real_key("ANTHROPIC_API_KEY", env):
        return None

    def forecast_llm(model: str) -> GeneralLlm:
        return GeneralLlm(
            model=model,
            temperature=config.FORECAST_TEMPERATURE,
            timeout=config.LLM_TIMEOUT_SECONDS,
            allowed_tries=config.LLM_ALLOWED_TRIES,
        )

    def helper_llm() -> GeneralLlm:
        return GeneralLlm(
            model=config.CLAUDE_HELPER_MODEL,
            temperature=config.HELPER_TEMPERATURE,
            timeout=config.LLM_TIMEOUT_SECONDS,
            allowed_tries=config.LLM_ALLOWED_TRIES,
        )

    return {
        "default": forecast_llm(config.CLAUDE_FORECAST_MODEL),
        "researcher": forecast_llm(config.CLAUDE_RESEARCH_MODEL),
        "summarizer": helper_llm(),
        "parser": helper_llm(),
        # 검색어 만들기(F024). 조사 도구가 keenable일 때만 불려요. 요약과 같은 모델이지만 다른 객체라
        # 계량기(call_meter)가 목적을 따로 세요.
        "query_writer": helper_llm(),
    }


def describe_llms(llms: dict[str, GeneralLlm] | None) -> str:
    if llms is None:
        return "템플릿 기본 모델 (ANTHROPIC_API_KEY 없음)"
    parts = [f"{purpose}={llm.model}" for purpose, llm in llms.items()]
    return "Claude 설정: " + ", ".join(parts)
