"""어떤 AI 모델을 쓸지 정해요.

- ANTHROPIC_API_KEY가 있으면: Claude 설정 (bot/config.py의 모델 이름. 어느 묶음을 쓸지는 MODEL_PLAN 한 줄, F033
  bot/model_plans.py). 조사 도구는 Keenable 검색(F025)이라
  AI 객체가 아니라 도구 이름 글자 'keenable'이에요. 예측 모델은 목록(CLAUDE_FORECAST_MODELS)이라 여럿일 수 있어요(F031).
- 없으면: None을 돌려줘서 공식 템플릿 기본값(OpenRouter 등)이 그대로 돌게 해요.
"""
from __future__ import annotations

import os
from typing import Mapping

from forecasting_tools import GeneralLlm

from bot import config
from bot import model_mix

# .env.template에 들어 있는 자리표시 값. 이 값이면 키가 없는 것으로 봐요.
_PLACEHOLDER_VALUES = {"", "1234567890", "REPLACE_ME", "your-token-here", "your-api-key-here"}


def has_real_key(name: str, env: Mapping[str, str] | None = None) -> bool:
    env = os.environ if env is None else env
    return (env.get(name) or "").strip() not in _PLACEHOLDER_VALUES


def choose_llms(env: Mapping[str, str] | None = None) -> dict[str, GeneralLlm | str] | None:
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

    # 예측 모델(F031): 목록의 첫 모델은 'default', 둘째부터 'forecaster_2', 'forecaster_3', … 자리예요.
    # 같은 모델을 두 번 적어도 자리마다 새 객체라 계량기가 따로 세요. 예측마다 누가 맡는지는 bot/model_mix.py.
    models = tuple(config.CLAUDE_FORECAST_MODELS)
    if not models:
        raise ValueError("bot/config.py CLAUDE_FORECAST_MODELS가 비어 있어요. 예측 모델을 하나 이상 적어요.")
    forecasters = {
        model_mix.forecaster_purpose(position): forecast_llm(model)
        for position, model in enumerate(models, start=1)
    }
    return {
        **forecasters,
        # 조사 도구(F025): Keenable 검색. 템플릿 run_research의 'keenable' 갈래가 검색어 AI로 검색어를 만들어
        # 하나씩 검색해요. 키가 없어도 돼요.
        "researcher": config.CLAUDE_RESEARCHER,
        "summarizer": helper_llm(),
        "parser": helper_llm(),
        # 검색어 만들기(F024). 조사 도구가 keenable일 때만 불려요. 요약과 같은 모델이지만 다른 객체라
        # 계량기(call_meter)가 목적을 따로 세요.
        "query_writer": helper_llm(),
        # 기준 확률(F027). 조사 뒤, 예측 전에 한 번 불려요. 예측과 같은 모델이지만 다른 객체라 계량기가 따로 세요.
        "base_rate": forecast_llm(config.CLAUDE_BASE_RATE_MODEL),
        # 검색이 실패하면 대신 조사하는 검색 없는 AI(F029). 검색이 잘 되면 안 불려요. 다른 객체라 계량기가 따로 세요.
        "fallback_researcher": forecast_llm(config.CLAUDE_FALLBACK_RESEARCH_MODEL),
    }


def ai_model_names(llms: Mapping[str, GeneralLlm | str]) -> list[str]:
    """AI 객체의 모델 이름만 모아요(가격표 확인용). 조사 도구 'keenable' 같은 이름 글자는 AI가 아니라 빼요(F025)."""
    return [llm.model for llm in llms.values() if isinstance(llm, GeneralLlm)]


def describe_llms(llms: dict[str, GeneralLlm | str] | None) -> str:
    if llms is None:
        return "템플릿 기본 모델 (ANTHROPIC_API_KEY 없음)"
    # 조사 도구처럼 AI 객체가 아닌 이름 글자는 그대로 적어요.
    parts = [f"{purpose}={getattr(llm, 'model', llm)}" for purpose, llm in llms.items()]
    return "Claude 설정: " + ", ".join(parts)
