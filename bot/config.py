"""눈치봇 설정값.

모델 이름, 예측 횟수, 비용 상한, 확률 자르기 범위, 대회 주소를 한곳에 모아 둬요.
값을 바꿀 때는 이 파일만 고치면 돼요. main.py에는 설정값을 직접 적지 않아요
(tests/test_config.py가 지켜요).

값을 일부러 바꿀 때는 tests/test_config.py의 test_config_keeps_template_behavior도
같이 고치고, PROGRESS.md에 왜 바꿨는지 적어요. 점수에 영향을 주는 값은 채점으로 확인해요.
"""
from __future__ import annotations

# ---- 예측 방식 ---------------------------------------------------------------
# 문제 하나에 조사를 몇 번 하고, 조사 하나로 예측을 몇 번 할지. 지금은 템플릿 기본(1 × 5).
# 예측 5번의 중앙값(예/아니오)이나 평균(숫자형)이 최종 예측이 돼요.
RESEARCH_REPORTS_PER_QUESTION = 1
PREDICTIONS_PER_RESEARCH_REPORT = 5
# 조사 원문 대신 요약본으로 예측할지. 템플릿 기본은 원문(False).
USE_RESEARCH_SUMMARY_TO_FORECAST = False
# AI 답을 형식(확률, 분포)으로 바꿀 때 몇 번 맞춰 볼지.
STRUCTURE_OUTPUT_VALIDATION_SAMPLES = 2
# 문제를 한 번에 몇 개씩 다룰지. 문제 하나를 조사부터 예측·제출까지 통째로 세요(F093, main.py 문제 문).
# 1이면 한 문제씩 차례로라 한 번 실행 총비용이 '상한 + 문제 하나 비용'을 넘지 않아요.
# 2 이상이면 동시에 도는 문제만큼 더 넘을 수 있어요.
MAX_CONCURRENT_QUESTIONS = 1

# 예/아니오 확률을 이 범위로 잘라요(F037, bot/binary_limits.py). 설계서 2장 5조 그대로 2%~98%.
# 템플릿은 1%~99%였어요. 예측 하나하나를 자르고, 잘린 예측은 공개 댓글 예측 줄에 까닭을 적어요.
# 설계서: 채점으로 조정 가능, 조정은 감독 승인 후.
BINARY_PROBABILITY_MIN = 0.02
BINARY_PROBABILITY_MAX = 0.98

# 예/아니오 예측을 '현상 유지' 쪽으로 살짝 당길지(F038, bot/status_quo.py). 기본은 꺼짐(False)이에요.
# 설계서 4장 보정 줄: '현상 유지 쪽으로 살짝 당기기, 채점으로 효과 확인 후에만 켬'. 켜려면 채점(F039)과 감독 승인이 먼저예요.
# 켜면: 예측 AI가 추론 글 (b)에 적은 '아무것도 안 바뀌면 나올 결과'(Yes/No)를 읽어, 예측 하나하나를 그쪽으로 옮긴 뒤
# 위 범위(2%~98%)로 잘라요. (b)에서 Yes/No를 못 읽으면 그 예측은 그대로예요. 옮긴 예측은 공개 댓글 예측 줄에 까닭을 적어요.
# 예/아니오 문제만이에요(숫자형·객관식·날짜형, 조건부 문제의 예/아니오 부분은 그대로).
STATUS_QUO_NUDGE = False
# 당기는 세기: 현상 유지 반대쪽 결과의 승산(확률 ÷ (1 - 확률))에 곱하는 수. 1이면 그대로, 작을수록 세게 당겨요.
# 0.8이면(현상 유지 = 아니오일 때) 50% → 44.4%, 30% → 25.5%, 10% → 8.2%, 90% → 87.8%. 0보다 크고 1 이하여야 해요.
STATUS_QUO_NUDGE_ODDS_FACTOR = 0.8

# ---- 제출과 기록 -------------------------------------------------------------
# Metaculus에 예측과 해설을 올릴지. 시험 구역에 올리려면 True여야 해요.
# 진짜 대회에 올릴지는 config/live.txt 스위치(워크플로의 문지기)가 따로 정해요.
PUBLISH_REPORTS_TO_METACULUS = True
# 예측 보고서를 파일로 저장할 폴더. None이면 저장하지 않아요.
FOLDER_TO_SAVE_REPORTS_TO: str | None = None
# 해설 댓글 끝에 모델 이름·비용 같은 부가 정보를 붙일지.
EXTRA_METADATA_IN_EXPLANATION = True

# ---- 실행 모드별 -------------------------------------------------------------
# 이미 예측한 문제를 건너뛸지. 정규 대회는 건너뛰고, 컵과 시험 구역은 다시 예측해요.
SKIP_PREVIOUSLY_FORECASTED_BY_MODE: dict[str, bool] = {
    "tournament": True,
    "metaculus_cup": False,
    "test_questions": False,
}
# 받은 문제를 '오래 안 해 본 유형부터, 유형마다 한 문제씩' 다시 줄 세울지 (F098, bot/question_order.py).
# 시험 실행은 비용 상한 때문에 한 번에 약 3문제만 해서, 차례가 늘 같으면 같은 3문제만 돌아요.
# 실전(대회·컵)은 차례를 안 바꿔요(템플릿 그대로).
COVERAGE_ORDER_BY_MODE: dict[str, bool] = {
    "tournament": False,
    "metaculus_cup": False,
    "test_questions": True,
}
# 기록이 같을 때(예: 모두 처음) 유형 차례. 예/아니오가 대회에서 가장 많아서 맨 앞이에요.
COVERAGE_TYPE_ORDER: tuple[str, ...] = ("binary", "numeric", "multiple_choice", "discrete", "date")
# 시험 구역(모든 문제 유형이 있는 연습용 대회) 이름.
TEST_TOURNAMENT_ID = "bot-testing-area"
# 실행 요약 끝에 보여 줄 대회 주소. 시즌이 바뀌면 같이 바꿔요.
TOURNAMENT_URLS: dict[str, str] = {
    "tournament": "https://www.metaculus.com/tournament/fall-futureeval-2026/",
    "metaculus_cup": "https://www.metaculus.com/tournament/metaculus-cup-fall-2026/",
    "test_questions": "https://www.metaculus.com/tournament/bot-testing-area/",
}

# ---- 조사 (smart-searcher를 조사 도구로 고를 때만 쓰여요. 지금은 안 씀) -------
SMART_SEARCHER_TEMPERATURE = 0
SMART_SEARCHER_NUM_SEARCHES = 2
SMART_SEARCHER_SITES_PER_SEARCH = 10
SMART_SEARCHER_USE_ADVANCED_FILTERS = False

# ---- 검색어 (F024, bot/search_queries.py) ----------------------------------
# 조사 도구가 keenable일 때, 문제마다 AI(query_writer)가 검색어를 만들고 하나씩 검색해요.
# Claude 설정의 조사 도구가 keenable이라(F025, CLAUDE_RESEARCHER) 실전·시험 실행에서 쓰여요.
SEARCH_QUERIES_MIN = 3
SEARCH_QUERIES_MAX = 5
# 이보다 긴 줄은 검색어가 아니라 설명 글로 보고 버려요.
SEARCH_QUERY_MAX_CHARS = 150
# 검색어가 SEARCH_QUERIES_MIN개보다 적게 나오면 모두 몇 번까지 물을지(첫 번째 포함).
SEARCH_QUERY_ATTEMPTS = 2

# ---- 조사 글 길이 (F094, bot/research_budget.py) -------------------------------
# 예측 부탁 글에 넣는 조사 글(검색 결과를 이은 글) 전체 길이의 상한(글자). 넘으면 결과마다 설명을 같은
# 길이로 잘라요. 검색 원문을 다 넣었더니 문제당 58,000~116,000글자, 비용 약 0.57~0.98달러였어요(12-11·12-12
# 시험 실행). 그때 센 값으로는 조사 글 1글자에 약 0.000008달러(예측 5번 합, 추정)예요. 그 6문제 검색 결과를
# 다시 틀어 보니 15,000글자면 문제당 약 0.20~0.31달러(추정, 넉넉히 잡은 값)예요. 0 이하면 상한이 꺼져요.
RESEARCH_MAX_CHARS = 15_000
# 결과 설명을 이보다 짧게 자르지 않아요. 더 잘라야 상한에 맞으면, 대신 검색어마다 순위가 낮은 결과(10위, 9위, …)부터 빼요.
RESEARCH_MIN_SNIPPET_CHARS = 300

# ---- AskNews 뉴스 (F036, bot/asknews_news.py) -------------------------------------------------------
# 키(ASKNEWS_CLIENT_ID+ASKNEWS_SECRET 또는 ASKNEWS_API_KEY)가 있을 때만 AskNews 뉴스 검색을 문제당 한 번 하고,
# 결과를 조사 글의 Keenable 결과 뒤에 붙여요. 키가 없거나 채점(기준 날짜 있음)이면 부르지 않고 로그에 '건너뜀'을 남겨요.
# False면 키가 있어도 안 불러요.
ASKNEWS_ENABLED = True
# 한 번에 받을 기사 수(템플릿 AskNews 조사의 큰 쪽 검색과 같아요).
ASKNEWS_ARTICLES = 10
# AskNews 검색 방식: "news knowledge"는 지난 약 160일 뉴스, "latest news"는 지난 48시간(템플릿 설명).
ASKNEWS_STRATEGY = "news knowledge"
# 이보다 오래 걸리면 AskNews 없이 Keenable 결과만으로 계속해요(초).
ASKNEWS_TIMEOUT_SECONDS = 60

# ---- 날짜 붙은 조사 요약 (F026, bot/result_dates.py, bot/dated_summary.py) --------------------------
# 검색 결과마다 날짜 줄을 넣고, 조사 요약(댓글의 Research Summary)은 '[날짜] 소식 (주소)' 항목 목록으로 받아요.
# 요약 항목 수 상한(요약 AI에게 부탁만 하고 검사하지 않아요. 자동 목록은 이만큼까지 적어요).
DATED_SUMMARY_MAX_ITEMS = 12
# 요약 AI가 날짜 규칙을 어기면 모두 몇 번까지 물을지(첫 번째 포함). 끝내 어기면 코드가 만든 날짜 목록을 써요.
# 요약은 Haiku라 한 번 더 물어도 문제당 약 0.001달러(추정)예요.
DATED_SUMMARY_ATTEMPTS = 2

# ---- 조사 요약 길이 (F028, bot/summary_cap.py) ------------------------------------------------------------
# 조사 요약(댓글의 Research Summary, 요약으로 예측하는 설정이면 예측 AI가 읽는 글) 전체 길이의 상한(글자).
# 넘으면 위에서부터 줄을 통째로 남기고(항목은 통째로만, 새것부터라 오래된 항목이 빠져요) '몇 항목을 뺐는지' 한 줄을 붙여요.
# 12-13 시험 실행 두 번의 실제 날짜 요약 6개는 2,342~3,148글자(항목 11~12개)라 그대로예요. 검색 없는 AI 조사의
# 템플릿 문단 요약(12-05~12-08) 32개는 1,261~2,398글자, 날짜 요약 전 검색 원문의 템플릿 요약은 최대 8,119글자였어요.
# 0 이하면 상한이 꺼져요. 요약 AI에게 상한을 말하지는 않아요(부탁 글은 F026 그대로, 항목 12개까지만 부탁).
RESEARCH_SUMMARY_MAX_CHARS = 4_000

# ---- 기준 확률 (F027, bot/base_rate.py) ----------------------------------------------------------
# 조사 뒤, 예측 전에 AI(자리 이름 base_rate)에게 '비슷한 과거 사례가 얼마나 자주 일어났나'(바깥 시각)를 따로 물어
# 조사 글 끝에 'BASE RATE STEP' 칸으로 붙여요. 예측 5번이 그 칸을 같이 읽어요. False면 이 단계를 건너뛰어요.
BASE_RATE_STEP = True
# 부탁 글에 적는 낱말 수 상한(부탁만 해요). 검사는 아래 글자 수로 해요.
BASE_RATE_MAX_WORDS = 200
# 답 전체 길이 상한(글자). 넘으면 규칙 어김으로 보고 한 번 더 물어요. 200낱말이면 보통 약 1,200~1,500글자(추정).
BASE_RATE_MAX_CHARS = 2_500
# 답 모양(네 칸)이 틀리면 모두 몇 번까지 물을지(첫 번째 포함). 끝내 틀리면 '기준 확률 없음' 두 줄만 붙여요.
BASE_RATE_ATTEMPTS = 2

# ---- 해설 댓글 (F095, bot/comment.py) ---------------------------------------------------------
# 예측마다 시험 구역(나중엔 대회)에 공개로 올리는 해설 댓글 전체 길이의 상한(글자). 템플릿은 150,000글자를 넘으면
# 앞 2,000글자만 남겨서 봇 추론이 통째로 빠졌어요. 지금 모양이면 보통 약 15,000~25,000글자(추정: 추론 5개 ×
# 약 1,300~2,100글자 + 조사 요약 + 출처 약 30줄). 넘으면 출처 목록 → 조사 요약 → 예측 추론 차례로 줄여요.
COMMENT_MAX_CHARS = 50_000
# 검색 모양이 아닌 조사 글(AI가 쓴 조사)을 댓글에 넣는 최대 길이. 검색 결과는 제목·주소만 넣어서 이 값을 안 써요.
COMMENT_RESEARCH_TEXT_MAX_CHARS = 10_000
# 출처 줄 하나에 넣는 결과 제목의 최대 길이(넘으면 낱말 사이에서 자르고 '…').
COMMENT_SOURCE_TITLE_MAX_CHARS = 120

# ---- 숫자형·단계형 분포 꼬리 (F096, bot/numeric_tails.py) ---------------------------------------
# 예측 부탁 글에서 받는 백분위 지점. 템플릿은 10~90 여섯 개만 받아서, 열린 경계 밖에 5%씩을 박고 직선으로
# 이었어요. 1·5·95·99를 더 받고, 열린 경계마다 '경계 밖 확률' 한 줄(Probability below/above)도 받아요.
NUMERIC_PERCENTILES: tuple[int, ...] = (1, 5, 10, 20, 40, 60, 80, 90, 95, 99)
# 경계 밖 확률이 백분위와 어긋날 때 경계 점을 이웃 백분위에서 이만큼 띄워요(템플릿 간격 검사 5e-05보다 크게).
NUMERIC_OUTSIDE_MARGIN = 1e-4
# 제출 정리 전 분포의 칸마다 최소 증가. 정리가 칸마다 0.01/(칸 수-1)을 더 깔아서(201칸이면 5e-05, Metaculus 최소),
# 실제로 나가는 증가는 그보다 이만큼(× 약 0.99) 커요. 소수 반올림에도 Metaculus 최소 아래로 안 내려가게 여유를 둬요.
NUMERIC_MIN_STEP = 2e-6
# (F097 전에 있던 NUMERIC_DECLARED_GAP은 뺐어요. 맞춤이 칸 높이를 정리 함수에 바로 넘겨서 점 간격이 필요 없어요.)
# 열린 경계 밖 확률을 Metaculus 최소(0.1%)보다 이만큼 크게 둬요. 소수 계산 오차(약 1e-16)로 0.1% 아래가 되지 않게요.
NUMERIC_EDGE_MARGIN = 1e-7
# 제출 정리(최소 확률 깔기)를 거친 뒤 목표와 같아지게 맞추는 되풀이 최대 횟수. 보통 2~3번이면 맞아요.
NUMERIC_FIT_ROUNDS = 8
# 제출 분포가 '규칙이 허락하는 목표'(F097 rule_feasible)와 칸마다 이 차이 안이면 맞춤이 따라갔다고 봐요.
# 그때만 로그에 '(Metaculus 최소 확률 규칙 때문)'을 적고, 넘으면 '맞춤이 못 따라간 차이'를 따로 적어요.
NUMERIC_FIT_TOLERANCE = 1e-6

# ---- 여러 예측 합치기 (F030, bot/numeric_tails.py) -----------------------------------------------
# 예측 5번(PREDICTIONS_PER_RESEARCH_REPORT)을 하나로 합치는 방식.
# - 예/아니오: 다섯 확률의 중앙값(템플릿 그대로, 설계서 4장). 이 설정과 상관없어요.
# - 객관식: 선택지마다 평균(템플릿 그대로). 이 설정과 상관없어요.
# - 숫자형·단계형(NUMERIC_AGGREGATION)과 날짜형(DATE_AGGREGATION)은 아래 설정을 따라요.
#   "mean"   = 제출 칸마다 다섯 누적 분포의 평균(분포 평균, 다섯 분포를 똑같이 섞은 분포). 다섯 예측이 서로 다르면
#              모두의 생각을 담아 폭이 넓어지고, 한 예측만 맞았을 때도 그 자리에 확률이 남아요.
#   "median" = 제출 칸마다 중앙값(F096·F091까지의 방식, 템플릿 합치기와 같은 방식).
NUMERIC_AGGREGATION = "mean"
# 날짜형은 중앙값 그대로예요. F030은 숫자형만 바꾸라고 했고, 대회에 날짜형은 안 나와요(F044). 또 통과한 F091의 시험 조건
# (43324 실제 답 다섯 개 → 경계 뒤 79% 이상)이 중앙값 기준이라, 평균(78%)으로 바꾸면 그 조건이 깨져요.
DATE_AGGREGATION = "median"

# ---- 모델 (ANTHROPIC_API_KEY가 있을 때 쓰는 Claude 설정) --------------------
# 모델 묶음(F033, bot/model_plans.py). 크레딧(돈)에 맞춰 아래 한 줄만 바꾸면 모든 자리의 모델이 묶음째 바뀌어요.
#   "economy"  아끼기: 모든 자리를 Haiku로. 크레딧이 모자랄 때. 문제당 약 0.02~0.03달러(추정).
#   "standard" 보통: 감독 지시(2026-12-05) 그대로. 예측·기준 확률·대신 조사는 Sonnet, 검색어·요약·답 해석은 Haiku.
#              문제당 약 0.32달러(시험 실행 평균). 기본값이에요.
#   "premium"  크게: 예측·기준 확률·대신 조사를 Opus로. 크레딧이 넉넉할 때. 문제당 약 0.62~0.64달러(추정).
# 추정 = standard 실제 값 × 가격 비율(모델이 같은 양을 읽고 쓴다고 가정). 실행마다 로그 '🧩 모델 묶음 (F033)' 한 줄에 나와요.
# 가격(100만 토큰당 입력·출력, Claude 가격 문서 2026-12-14 확인): Haiku 5.5 0.1·0.5(10만 토큰 이하 글), Sonnet 5.5 2·10,
# Opus 5.5 4·20. Fable 5.2(8·40)는 같은 셈으로 문제당 약 1.23~1.28달러(추정)라 한 번 상한 1달러에 한 문제만 돌아서
# 묶음에 넣지 않았어요.
# standard 말고는 실제 AI로 아직 안 돌려 봤어요. 바꾸기 전에 시험 실행으로 답 모양(기준 확률 네 칸, 숫자형 백분위 줄)을
# 지키는지 보고, 점수가 어떤지는 채점(F034·F035)으로 봐요. 이름이 틀리면 봇이 시작하지 않고 고를 수 있는 이름을 알려 줘요.
MODEL_PLAN = "standard"
_SONNET = "anthropic/claude-sonnet-5-5"
_HAIKU = "anthropic/claude-haiku-5-5"
_OPUS = "anthropic/claude-opus-5-5"
# 묶음마다 자리 네 개:
# - forecast: 예측 모델 목록(F031, bot/model_mix.py). 예측 5번(PREDICTIONS_PER_RESEARCH_REPORT)을 목록 차례대로 돌아가며
#   맡아요: i번째 예측(0부터)은 목록의 i % 길이 번째 모델. 예: (A, B) → A·B·A·B·A, (A, A, B) → A·A·B·A·A.
#   모델이 섞여도 합치기는 그대로(예/아니오 중앙값, 숫자형 칸별 평균, 객관식 선택지별 평균)예요.
# - base_rate: 기준 확률 AI(F027). 비슷한 과거 사례를 떠올리고 세는 판단이라 예측과 같은 급의 모델이에요.
#   조사 글(상한 15,000글자)을 같이 읽어요. 시험 실행(08a6177, 같은 3문제)에서 문제당 0.2570 → 0.3204달러(약 25% 늘어남).
# - fallback_research: 검색이 실패하면(검색어 AI 실패, 쓸 만한 검색 결과 0개) 대신 조사하는 검색 없는 AI(F029,
#   bot/search_fallback.py). 검색이 잘 되면 안 불려요. 넘어가면 문제당 한 번, Sonnet이면 약 0.01~0.03달러(추정).
# - helper: 검색어(F024)·요약·답 해석. 쉬운 일이라 모든 묶음에서 Haiku예요.
# 새 모델을 넣으면 가격표(MODEL_PRICES_PER_MTOK, litellm이 모르는 모델만)도 확인해요(모르면 비싸게 쳐요).
MODEL_PLANS: dict[str, dict[str, tuple[str, ...] | str]] = {
    "economy": {"forecast": (_HAIKU,), "base_rate": _HAIKU, "fallback_research": _HAIKU, "helper": _HAIKU},
    "standard": {"forecast": (_SONNET,), "base_rate": _SONNET, "fallback_research": _SONNET, "helper": _HAIKU},
    "premium": {"forecast": (_OPUS,), "base_rate": _OPUS, "fallback_research": _OPUS, "helper": _HAIKU},
}
if MODEL_PLAN not in MODEL_PLANS:
    raise ValueError(
        f"bot/config.py MODEL_PLAN = {MODEL_PLAN!r}는 없는 묶음이에요. 고를 수 있는 값: {', '.join(MODEL_PLANS)}"
    )
# 문제당 비용 추정의 기준(bot/model_plans.py estimate_cost_per_question). 실제 시험 실행에서 잰 값이에요:
# 08a6177(12-13 13:20 KST) 3문제 0.9613달러 = 0.3204, 9e88fda(12-14 07:21 KST) 3문제 0.9685달러 = 0.3228.
# 봇이 세는 값(litellm 가격표)이에요. 봇의 부탁 글은 10만 토큰보다 짧아서 Haiku도 0.1·0.5달러로 세요.
MODEL_PLAN_MEASURED = "standard"
MODEL_PLAN_MEASURED_COST_PER_QUESTION_USD = 0.32

# 고른 묶음을 자리별 이름으로 풀어 둬요. 봇(bot/llm_setup.py choose_llms)은 이 값을 읽어요.
CLAUDE_FORECAST_MODELS: tuple[str, ...] = tuple(MODEL_PLANS[MODEL_PLAN]["forecast"])
CLAUDE_FORECAST_MODEL = CLAUDE_FORECAST_MODELS[0]
CLAUDE_HELPER_MODEL = str(MODEL_PLANS[MODEL_PLAN]["helper"])
CLAUDE_BASE_RATE_MODEL = str(MODEL_PLANS[MODEL_PLAN]["base_rate"])
CLAUDE_FALLBACK_RESEARCH_MODEL = str(MODEL_PLANS[MODEL_PLAN]["fallback_research"])
# 조사 도구(F025): 키 없이 쓰는 Keenable 검색. 검색어 AI(query_writer, Haiku)가 문제마다 검색어
# 3~5개를 만들고 하나씩 검색해요(F024). 전에는 검색 없이 Sonnet이 아는 지식만으로 조사했어요. 묶음과 상관없어요.
CLAUDE_RESEARCHER = "keenable"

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
