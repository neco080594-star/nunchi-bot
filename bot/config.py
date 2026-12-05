"""눈치봇 설정값.

모델 이름과 비용 상한을 한곳에 모아 둬요. 값을 바꿀 때는 이 파일만 고치면 돼요.
(다른 설정값은 F008에서 여기로 더 모아요.)
"""
from __future__ import annotations

# ---- 모델 (ANTHROPIC_API_KEY가 있을 때 쓰는 Claude 설정) --------------------
# 감독 지시(2026-12-05): 예측은 Sonnet, 요약·답 해석은 Haiku.
CLAUDE_FORECAST_MODEL = "anthropic/claude-sonnet-5-5"
CLAUDE_HELPER_MODEL = "anthropic/claude-haiku-5-5"
# 검색 도구를 붙이기 전(F025)까지는 AI가 아는 지식만으로 조사해요.
CLAUDE_RESEARCH_MODEL = CLAUDE_FORECAST_MODEL

FORECAST_TEMPERATURE = 0.3
HELPER_TEMPERATURE = 0.3
LLM_TIMEOUT_SECONDS = 120
LLM_ALLOWED_TRIES = 2

# ---- 비용 ------------------------------------------------------------------
# 한 번 실행에 AI 비용이 이 금액(달러)을 넘으면 새 문제를 시작하지 않고 건너뛰어요.
# 0 이하로 두면 상한이 꺼져요.
RUN_COST_LIMIT_USD = 1.0
# 한 달 목표(달러). 지금은 실행 요약에 참고로만 보여 줘요.
MONTHLY_COST_TARGET_USD = 60.0

# 비용 계산용 가격표 (달러 / 100만 토큰: 입력, 출력).
# litellm 가격표에 이미 있는 모델은 litellm 값을 그대로 써요.
# 없는 모델만 이 값으로 등록해서, 비용이 0으로 잘못 잡히지 않게 해요.
# 출처: Claude 가격 문서 (2026-12-05 확인). Haiku는 10만 토큰 이하 프롬프트 기준.
MODEL_PRICES_PER_MTOK: dict[str, tuple[float, float]] = {
    "anthropic/claude-sonnet-5-5": (2.0, 10.0),
    "anthropic/claude-haiku-5-5": (0.10, 0.50),
}
# 가격을 모르는 모델은 비싸게 쳐요. 상한이 늦게 걸리는 것보다 일찍 걸리는 게 나아요.
UNKNOWN_MODEL_PRICE_PER_MTOK: tuple[float, float] = (5.0, 25.0)
