import argparse
import asyncio
import logging
from datetime import datetime, timezone
from typing import Literal

import dotenv

# Runtime helpers (env validation, banners, dependency-warning suppression).
from bot_helpers import (
    check_environment,
    print_run_summary_banner,
    print_startup_banner,
    silence_noisy_dependencies,
)

silence_noisy_dependencies()

from forecasting_tools import (
    AskNewsSearcher,
    BinaryQuestion,
    ForecastBot,
    ForecastReport,
    GeneralLlm,
    MetaculusClient,
    MetaculusQuestion,
    MultipleChoiceQuestion,
    NumericDistribution,
    NumericQuestion,
    DateQuestion,
    DatePercentile,
    Percentile,
    ConditionalQuestion,
    ConditionalPrediction,
    PredictionTypes,
    PredictionAffirmed,
    BinaryPrediction,
    PredictedOptionList,
    ReasonedPrediction,
    SmartSearcher,
    clean_indents,
    structure_output,
)
from integrations.keenable_searcher import KeenableSearcher

# 눈치봇 부품 (bot/ 폴더)
from bot import config as bot_config
from bot import base_rate
from bot.comment import ForecastPiece, ReportPiece, build_comment, log_comment, template_metadata
from bot.cost_guard import RunCostGuard, ensure_prices_known
from bot import dated_summary
from bot import summary_cap
from bot.leak_guard import (
    CutoffKeenableSearcher,
    check_researcher_allowed,
    prompt_now,
    prompt_today,
    research_cutoff_for,
)
from bot.llm_setup import ai_model_names, choose_llms, describe_llms
from bot.model_plans import describe_plan
from bot import model_answers
from bot import model_mix
from bot import numeric_tails
from bot import readable_tails
from bot.question_context import not_resolved_notice, question_context, time_left_context
from bot.question_lines import save_from_env as save_question_lines
from bot import question_order
from bot import asknews_news, search_fallback
from bot import binary_limits
from bot import status_quo

dotenv.load_dotenv()
logger = logging.getLogger(__name__)


class FallTemplateBot2026(ForecastBot):
    """
    This is the template bot for the Fall 2026 FutureEval Bot Tournament.
    This is a copy of what is used by Metaculus to run the Metac Bots in our benchmark, provided as a template for new bot makers.
    This template is given as-is, and is use-at-your-own-risk.
    We have covered most test cases in forecasting-tools it may be worth double checking key components locally.
    So far our track record has been 1 mentionable bug per season (affecting forecasts for 1-2% of total questions)

    This bot is identical to SummerTemplateBot2026.

    The main entry point of this bot is `bot.forecast_on_tournament(tournament_id)` in the parent class.
    See the script at the bottom of the file for more details on how to run the bot.
    Ignoring the finer details, the general flow is:
    - Load questions from Metaculus
    - For each question
        - Execute run_research a number of times equal to research_reports_per_question
        - Execute respective run_forecast function `predictions_per_research_report * research_reports_per_question` times
        - Aggregate the predictions
        - Submit prediction (if publish_reports_to_metaculus is True)
    - Return a list of ForecastReport objects

    Alternatively, you can use the MetaculusClient to make a custom filter of questions to forecast on
    and forecast them with `bot.forecast_questions(questions)`

    Only the research and forecast functions need to be implemented in ForecastBot subclasses,
    though you may want to override other ForecastBot functions.
    In this example, you can change the prompts to be whatever you want since,
    structure_output uses an LLM to intelligently reformat the output into the needed structure.

    By default (i.e. 'tournament' mode), when you run this script, it will forecast on any open questions in the
    primary bot tournament and MiniBench. If you want to forecast on only one or the other, you can remove one
    of them from the 'tournament' mode code at the bottom of the file.

    You can experiment with what models work best with your bot by using the `llms` parameter when initializing the bot.
    You can initialize the bot with any number of models. For example,
    ```python
    my_bot = MyBot(
        ...
        llms={  # choose your model names or GeneralLlm llms here, otherwise defaults will be chosen for you
            "default": GeneralLlm(
                model="openrouter/openai/gpt-4o", # "anthropic/claude-sonnet-4-20250514", etc (see docs for litellm)
                temperature=0.3,
                timeout=40,
                allowed_tries=2,
            ),
            "summarizer": "openai/gpt-4o-mini",
            "researcher": "asknews/news-summaries",
            "parser": "openai/gpt-4o-mini",
        },
    )
    ```

    Then you can access the model in custom functions like this:
    ```python
    research_strategy = self.get_llm("researcher", "model_name")
    if research_strategy == "asknews/news-summaries":
        ...
    # OR
    summarizer = await self.get_llm("summarizer", "llm").invoke(prompt)
    # OR
    reasoning = await self.get_llm("default", "llm").invoke(prompt)
    ```

    If you end up having trouble with rate limits and want to try a more sophisticated rate limiter try:
    ```python
    from forecasting_tools import RefreshingBucketRateLimiter
    rate_limiter = RefreshingBucketRateLimiter(
        capacity=2,
        refresh_rate=1,
    ) # Allows 1 request per second on average with a burst of 2 requests initially. Set this as a class variable
    await self.rate_limiter.wait_till_able_to_acquire_resources(1) # 1 because it's consuming 1 request (use more if you are adding a token limit)
    ```
    Additionally OpenRouter has large rate limits immediately on account creation
    """

    # 눈치봇: 설정값은 bot/config.py에 있어요.
    _max_concurrent_questions = bot_config.MAX_CONCURRENT_QUESTIONS
    _concurrency_limiter = asyncio.Semaphore(_max_concurrent_questions)
    _structure_output_validation_samples = bot_config.STRUCTURE_OUTPUT_VALIDATION_SAMPLES
    # 눈치봇: 한 번 실행의 AI 비용 상한 (아래 실행부에서 넣어 줘요). None이면 상한 없음.
    cost_guard: RunCostGuard | None = None
    # 눈치봇(F093): 문제 하나를 조사부터 제출까지 통째로 지키는 문. 이벤트 루프마다 새로 만들어요
    # (대회 모드는 asyncio.run을 두 번 해요).
    _question_gate: asyncio.Semaphore | None = None
    _question_gate_loop: asyncio.AbstractEventLoop | None = None
    # 눈치봇(F098): 시험 실행이면 받은 문제를 '오래 안 해 본 유형부터' 다시 줄 세워요(bot/question_order.py).
    # build_bot이 모드 설정(COVERAGE_ORDER_BY_MODE)으로 정해요(None이면 차례 그대로).
    # 기록은 넣어 주지 않으면 폴더(환경 변수 PAST_TEST_RUNS_DIR)에서 읽어요.
    coverage_order: bool | None = None
    coverage_history: question_order.RunHistory | None = None
    # forecast_on_tournament가 켜고, 다음 forecast_questions 한 번이 쓰고 꺼요.
    _order_next_batch: bool | None = None

    @classmethod
    def _llm_config_defaults(cls) -> dict[str, str | GeneralLlm | None]:
        # 눈치봇: 검색어 AI(query_writer, F024)의 기본값은 템플릿의 요약 AI와 같은 설정이에요.
        # 다른 자리는 템플릿 그대로예요. 계량기가 목적을 따로 세게 새 객체로 받아요.
        # 기준 확률 AI(base_rate, F027)의 기본값은 템플릿의 예측 AI(default)와 같은 설정이에요.
        # 검색이 실패하면 대신 조사하는 AI(fallback_researcher, F029)의 기본값도 템플릿의 예측 AI와 같은 설정이에요.
        defaults = super()._llm_config_defaults()
        defaults["query_writer"] = super()._llm_config_defaults()["summarizer"]
        defaults["base_rate"] = super()._llm_config_defaults()["default"]
        defaults["fallback_researcher"] = super()._llm_config_defaults()["default"]
        return defaults

    ##################################### QUESTION ORDER ###############################

    async def forecast_on_tournament(  # type: ignore[override]
        self,
        tournament_id: int | str,
        return_exceptions: bool = False,
    ) -> list[ForecastReport] | list[ForecastReport | BaseException]:
        # 눈치봇(F098): 템플릿 길 그대로(대회 문제 받기 → forecast_questions)인데, 시험 실행이면 이 길로 받은
        # 문제 묶음의 차례만 forecast_questions 첫머리에서 바꿔요. 비용 상한(1달러)에 약 3문제만 해서
        # 늘 같은 3문제만 돌던 것을 고쳐요. 문제를 직접 넘기는 길(건식 실행 등)은 차례를 안 바꿔요.
        self._order_next_batch = bool(self.coverage_order)
        try:
            return await super().forecast_on_tournament(tournament_id, return_exceptions)
        finally:
            self._order_next_batch = None

    async def forecast_questions(  # type: ignore[override]
        self,
        questions,
        return_exceptions: bool = False,
    ) -> list[ForecastReport] | list[ForecastReport | BaseException]:
        if self._order_next_batch:
            self._order_next_batch = None
            history = self.coverage_history or question_order.load_history_from_env()
            questions = question_order.order_for_coverage(questions, history.last_tried)
            logger.info(question_order.describe_order(questions, history))
        return await super().forecast_questions(questions, return_exceptions)

    ##################################### QUESTION GATE ################################

    def _current_question_gate(self) -> asyncio.Semaphore:
        loop = asyncio.get_running_loop()
        if self._question_gate is None or self._question_gate_loop is not loop:
            self._question_gate = asyncio.Semaphore(self._max_concurrent_questions)
            self._question_gate_loop = loop
        return self._question_gate

    async def _run_individual_question(self, question: MetaculusQuestion) -> ForecastReport:
        # 눈치봇(F093): 템플릿은 조사만 한 문제씩 하고, 돈이 드는 예측 5번은 여러 문제가 동시에 돌아서
        # 비용이 늦게 쌓였어요(12-11 시험 실행: 상한 1달러에 3.99달러). 그래서 문제 하나를 조사부터
        # 제출까지 통째로 이 문 안에서 해요(설정 MAX_CONCURRENT_QUESTIONS개씩, 지금 1).
        # 문에 들어간 뒤 비용 상한을 봐요: 상한에 닿았거나, 문제당 평균으로 이번 문제까지 더하면
        # 상한을 넘을 것 같으면 건너뛰어요(CostLimitReached, bot/cost_guard.py).
        # 눈치봇(F031): 문제마다 예측 차례(어느 모델이 몇 번째 예측을 맡을지)를 처음부터 세요(bot/model_mix.py).
        # 눈치봇(F032): 문제마다 '어느 모델이 어느 예측을 냈는지' 기록도 새로 시작해요(bot/model_answers.py).
        # 눈치봇(F037): 문제마다 예/아니오 예측의 '잘리기 전 값' 기록도 새로 시작해요(bot/binary_limits.py).
        # 눈치봇(F038): 문제마다 '현상 유지 쪽으로 당기기 전 값' 기록도 새로 시작해요(bot/status_quo.py, 기본 꺼짐).
        async with self._current_question_gate():
            with model_mix.question_slots(), model_answers.question_records(), binary_limits.question_records(), \
                    status_quo.question_records():
                if self.cost_guard is None:
                    return await super()._run_individual_question(question)
                with self.cost_guard.track_question(question.page_url):
                    return await super()._run_individual_question(question)

    ##################################### MODEL MIX ####################################

    async def _make_prediction(self, question: MetaculusQuestion, research: str):  # type: ignore[override]
        # 눈치봇(F031): 예측 모델이 여럿이면(bot/config.py CLAUDE_FORECAST_MODELS) 예측마다 돌아가며 맡아요.
        # 차례는 await 전에 받아서, 예측 5번이 동시에 돌아도 시작 차례대로 0·1·2·3·4예요. 모델 하나면 늘 'default'.
        # 눈치봇(F032): 만든 예측 객체(실패면 오류 종류)와 맡은 모델 이름을 문제별 기록에 적어요. 보고서가 이걸로
        # 예측마다 모델 이름을 붙여요(끝난 차례로 짐작하지 않아요). 기록은 예측을 바꾸지 않아요.
        purposes = model_mix.forecast_purposes(self._llms)
        slot = model_mix.next_slot()
        purpose = model_mix.purpose_for_slot(purposes, slot)
        model = self._model_name(purpose)
        with model_mix.forecasting_with(purpose):
            try:
                prediction = await super()._make_prediction(question, research)
            except Exception as error:
                model_answers.record_failure(slot, purpose, model, error)
                raise
        model_answers.record(slot, purpose, model, prediction)
        return prediction

    def _model_name(self, purpose: str) -> str:
        """예측 자리의 모델 이름(F032). 못 찾아도 예측은 멈추지 않아요."""
        try:
            llm = self.get_llm(purpose, "llm")
            return str(getattr(llm, "model", llm))
        except Exception:  # noqa: BLE001 - 이름표일 뿐이라 예측을 막지 않아요
            return model_answers.NOT_RECORDED

    def _forecast_llm(self) -> GeneralLlm:
        """지금 예측이 맡은 모델(F031). 예측 글을 받는 네 곳이 'default' 대신 이걸 불러요."""
        return self.get_llm(model_mix.current_purpose(), "llm")

    ##################################### AGGREGATION ##################################

    async def _aggregate_predictions(
        self,
        predictions: list[PredictionTypes],
        question: MetaculusQuestion,
    ) -> PredictionTypes:
        # 눈치봇(F096): 숫자형·단계형은 템플릿처럼 '정리된 분포의 중앙값을 또 정리'하지 않아요. 정리를 두 번 거쳐
        # 봇이 말한 값보다 분포가 밀렸어요(46224: 10% 지점 7,600,000 → 실제로 올라간 값 6,916,551). 예측마다
        # 봇이 뜻한 누적 분포(정리 전)를 칸별로 합친 것을 목표로, 정리를 한 번 거친 뒤 목표와 같아지게 맞춰서 내요.
        # 눈치봇(F030): 숫자형·단계형의 칸별 합치기는 평균(분포 평균)이에요. F096 때는 중앙값이었어요(bot/config.py
        # NUMERIC_AGGREGATION). 날짜형(F091)은 중앙값 그대로예요(DATE_AGGREGATION). 맞추다 실패하면 템플릿 길로 같은 방식을 써요.
        # 예/아니오(다섯 확률의 중앙값)·객관식(선택지마다 평균)은 템플릿 그대로예요.
        if numeric_tails.is_tail_question(question) and predictions and all(
            isinstance(p, NumericDistribution) for p in predictions
        ):
            try:
                final, target = numeric_tails.faithful_aggregate(predictions, question)
                numeric_tails.log_summary(question, len(predictions), final, target)
                return final
            except Exception as error:
                logger.warning(
                    f"📐 숫자 분포 맞춤 실패, 템플릿 방식(칸별 {numeric_tails.method_word(question)})으로 합쳐요: "
                    f"{question.page_url} · {type(error).__name__}: {' '.join(str(error).split())[:200]}"
                )
            return numeric_tails.simple_aggregate(predictions, question)
        return await super()._aggregate_predictions(predictions, question)

    ##################################### COMMENT ######################################

    def _create_unified_explanation(
        self,
        question: MetaculusQuestion,
        research_prediction_collections: list,
        aggregated_prediction: PredictionTypes,
        final_cost: float,
        time_spent_in_minutes: float,
    ) -> str:
        # 눈치봇(F095): 템플릿 댓글(_create_comment)은 검색 원문을 통째로 넣고 들여쓰기 정리를 해서, 원문 속
        # '   # 제목' 줄이 맨 위 제목이 되어 차례가 깨졌어요(시험 실행마다 'Failed to get first rationale').
        # 150,000글자를 넘으면 앞 2,000글자만 남기도 했어요. 그래서 댓글은 bot/comment.py가 만들어요:
        # 조사 칸은 검색어와 결과 제목·주소만, 끼워 넣는 글의 제목은 한 단계 아래로, 길이는 COMMENT_MAX_CHARS 이하.
        # 차례(SUMMARY·RESEARCH·FORECASTS)와 머리 정보는 템플릿과 같아요. 템플릿이 이 함수를 바꿔 쓰라고 남겨 뒀어요.
        from forecasting_tools.data_models.data_organizer import DataOrganizer

        # 눈치봇(F032): 예측마다 그 예측을 실제로 만든 모델 이름을 붙여요(예측 줄 '*Forecaster k* (model: …): 답',
        # 추론 제목 '## R1: Forecaster k Reasoning (model: …)'). 기록에서 못 찾으면 'not recorded'.
        # 눈치봇(F099): 예측 글은 readable_tails.readable로 만들어요. 숫자형·단계형·날짜형에서 경계 밖 확률이 커서
        # 10~90% 지점이 분포에 안 닿으면 템플릿 글은 경계 값으로 잘라 '90% chance of value below <경계>'처럼 제출과 다른
        # 확률을 적었어요. 이제 그 지점은 빼고 '30.00% chance of value above <경계> (outside the upper bound)'로 적어요.
        # 보통 예측(지점이 모두 닿음)과 예/아니오·객관식은 템플릿 글 그대로예요.
        # 눈치봇(F037): 예/아니오 예측이 범위(2%~98%) 밖이라 잘렸으면 예측 줄 끝에
        # '(answer read as 0.3%, kept within the bot's 2%–98% range)'를 붙여요. 추론 글은 그대로예요.
        # 눈치봇(F038): 현상 유지 당기기가 켜져 있고(기본 꺼짐) 그 예측을 당겼으면 예측 줄 끝에
        # '(answer read as 30.0%, nudged toward its stated status quo (No))'를 붙여요(잘렸으면 두 까닭을 함께).
        report_type = DataOrganizer.get_report_type_for_question_type(type(question))
        makers = iter(self._who_made(research_prediction_collections))
        reports = [
            ReportPiece(
                research=collection.research_report,
                summary=collection.summary_report,
                forecasts=[
                    ForecastPiece(
                        self._with_range_note(
                            question, p, readable_tails.readable(report_type, p.prediction_value)
                        ),
                        p.reasoning,
                        model=model_answers.model_label(next(makers)),
                    )
                    for p in collection.predictions
                ],
            )
            for collection in research_prediction_collections
        ]
        metadata = template_metadata(
            final_cost,
            time_spent_in_minutes,
            self.make_llm_dict(),
            self.__class__.__name__,
            enabled=self.extra_metadata_in_explanation,
        )
        comment = build_comment(
            question.question_text,
            readable_tails.readable(report_type, aggregated_prediction),
            metadata,
            reports,
        )
        log_comment(comment, question.page_url)
        # 눈치봇(F032): 문제마다 모델별 답 한 줄(시험 실행 기록 latest.md '모델별 답' 칸이 읽어요). 못 만들어도 댓글은 그대로.
        try:
            logger.info(model_answers.answers_line(question, research_prediction_collections))
        except Exception as error:  # noqa: BLE001 - 기록 줄일 뿐이라 보고서를 막지 않아요
            logger.warning(f"{model_answers.LINE_MARK} {question.page_url} · 줄을 못 만듦: {type(error).__name__}: {error}")
        # 눈치봇(F037): 예/아니오 문제마다 '잘린 예측' 한 줄(latest.md '예/아니오 범위' 칸이 읽어요). 못 만들어도 댓글은 그대로.
        if isinstance(question, BinaryQuestion):
            try:
                logger.info(
                    binary_limits.collections_line(
                        question.page_url, research_prediction_collections, aggregated_prediction
                    )
                )
            except Exception as error:  # noqa: BLE001 - 기록 줄일 뿐이라 보고서를 막지 않아요
                logger.warning(
                    f"{binary_limits.LINE_MARK} {question.page_url} · 줄을 못 만듦: {type(error).__name__}: {error}"
                )
        # 눈치봇(F038): 현상 유지 당기기가 켜져 있으면 예/아니오 문제마다 '당긴 예측' 한 줄. 꺼져 있으면(기본) 줄이 없어요.
        if isinstance(question, BinaryQuestion) and status_quo.enabled():
            try:
                logger.info(
                    status_quo.collections_line(
                        question.page_url, research_prediction_collections, aggregated_prediction
                    )
                )
            except Exception as error:  # noqa: BLE001 - 기록 줄일 뿐이라 보고서를 막지 않아요
                logger.warning(
                    f"{status_quo.LINE_MARK} {question.page_url} · 줄을 못 만듦: {type(error).__name__}: {error}"
                )
        return comment.text

    def _with_range_note(self, question: MetaculusQuestion, prediction, text: str) -> str:
        """댓글 예측 줄 글(F037·F038). 당기거나(F038) 잘린(F037) 예/아니오 예측만 덧말을 붙여요. 찾다가 문제가 생기면 글 그대로예요."""
        if not isinstance(question, BinaryQuestion):
            return text
        try:
            return status_quo.with_note(text, question.page_url, prediction)
        except Exception as error:  # noqa: BLE001 - 덧말일 뿐이라 댓글을 막지 않아요
            logger.warning(f"{binary_limits.LINE_MARK} {question.page_url} · 덧말을 못 붙임: {type(error).__name__}: {error}")
            return text

    def _who_made(self, collections: list) -> list:
        """댓글 차례대로 예측마다 기록(F032). 찾다가 문제가 생기면 모두 '기록 없음'으로 두고 댓글은 만들어요."""
        flat = [p for collection in collections for p in collection.predictions]
        try:
            return model_answers.who_made(flat)
        except Exception as error:  # noqa: BLE001
            logger.warning(f"{model_answers.LINE_MARK} 모델 기록을 못 찾음: {type(error).__name__}: {error}")
            return [None] * len(flat)

    ##################################### RESEARCH #####################################

    async def run_research(self, question: MetaculusQuestion) -> str:
        async with self._concurrency_limiter:
            # 눈치봇: 비용 상한은 문제 문(_run_individual_question)에서 이미 봤어요(F093).
            research = ""
            researcher = self.get_llm("researcher")
            # 눈치봇: 미래 엿보기 방지(F017). 채점 중이면 문제에 붙은 기준 날짜(마감)를 조사에 넘겨요.
            # 날짜로 거를 수 없는 조사 도구면 여기서 멈춰요. 실전(열린 문제)은 None이라 그대로예요.
            cutoff = research_cutoff_for(question)
            if cutoff is not None:
                check_researcher_allowed(researcher)
                # 기준 확률 AI(F027)도 날짜로 거를 수 없는 검색 AI면 검색 전에 멈춰요.
                if bot_config.BASE_RATE_STEP:
                    check_researcher_allowed(self.get_llm("base_rate", "llm"))
                # 예측 모델(F031)이 여럿이어도 모두 검색 없는 AI여야 해요. 하나라도 검색 AI면 조사 전에 멈춰요.
                for purpose in model_mix.forecast_purposes(self._llms):
                    check_researcher_allowed(self.get_llm(purpose, "llm"))

            prompt = self._get_research_prompt(question, researcher)

            if isinstance(researcher, GeneralLlm):
                research = await researcher.invoke(prompt)
            elif (
                researcher == "asknews/news-summaries"
                or researcher == "asknews/deep-research/low-depth"
                or researcher == "asknews/deep-research/medium-depth"
                or researcher == "asknews/deep-research/high-depth"
            ):
                research = await AskNewsSearcher().call_preconfigured_version(
                    researcher, prompt
                )
            elif researcher.startswith("smart-searcher"):
                model_name = researcher.removeprefix("smart-searcher/")
                searcher = SmartSearcher(
                    model=model_name,
                    temperature=bot_config.SMART_SEARCHER_TEMPERATURE,
                    num_searches_to_run=bot_config.SMART_SEARCHER_NUM_SEARCHES,
                    num_sites_per_search=bot_config.SMART_SEARCHER_SITES_PER_SEARCH,
                    use_advanced_filters=bot_config.SMART_SEARCHER_USE_ADVANCED_FILTERS,
                )
                research = await searcher.invoke(prompt)
            elif researcher == "keenable":
                searcher = KeenableSearcher() if cutoff is None else CutoffKeenableSearcher(cutoff)
                # 눈치봇: 제목 한 줄 대신, 검색어 AI가 만든 검색어 3~5개로 하나씩 검색해요
                # (F024, bot/search_queries.py). 채점이면 검색어 AI도 날짜로 거를 수 없는 검색 AI인지 봐요.
                # 검색이 실패하면(검색어 AI 실패, 쓸 만한 결과 0개) 검색 없는 AI(fallback_researcher)가 이
                # 부탁 글로 조사해요(F029, bot/search_fallback.py). 채점이면 그 AI도 검색 전에 봐요.
                query_writer = self.get_llm("query_writer", "llm")
                fallback_llm = self.get_llm("fallback_researcher", "llm")
                if cutoff is not None:
                    check_researcher_allowed(query_writer)
                    check_researcher_allowed(fallback_llm)
                # 문제마다 '검색 결과 수' 로그 한 줄을 남겨요(F025, 시험 실행 기록의 '검색' 칸).
                # 결과마다 날짜 줄을 넣어요(F026, bot/result_dates.py). '며칠 전'은 부탁 글의 '오늘'과
                # 같은 순간(채점이면 기준 날짜 바로 앞)에서 세요.
                # 키가 있으면 AskNews 뉴스 검색 묶음 하나를 조사 글 끝에 더해요(F036, bot/asknews_news.py).
                # 키가 없거나 채점이면 부르지 않고 로그에 '📰 … 건너뜀' 한 줄만 남겨요.
                research = await search_fallback.research_with_fallback(
                    question,
                    searcher=searcher,
                    query_writer=query_writer,
                    fallback_llm=fallback_llm,
                    prompt=prompt,
                    label=question.page_url,
                    today=prompt_now(question),
                    news=asknews_news.NewsSearch(cutoff),
                )
            elif not researcher or researcher == "None" or researcher == "no_research":
                research = ""
            else:
                research = await self.get_llm("researcher", "llm").invoke(prompt)
            # 눈치봇(F027): 조사 글 끝에 기준 확률 칸(비슷한 과거 사례가 얼마나 자주 일어났나)을 붙여요.
            # 예측 5번이 그 칸을 같이 읽어요(bot/base_rate.py). 기준 확률 AI가 실패해도 예측은 해요.
            if bot_config.BASE_RATE_STEP:
                found = await base_rate.find_base_rate(question, research, self.get_llm("base_rate", "llm"))
                base_rate.log_result(found, question.page_url)
                research = base_rate.attach(research, found)
            logger.info(f"Found Research for URL {question.page_url}:\n{research}")
            return research

    async def summarize_research(self, question: MetaculusQuestion, research: str) -> str:
        # 눈치봇(F026): 결과마다 날짜 줄이 붙은 검색 조사 글이면, 요약을 '[날짜] 소식 (주소)' 항목 목록으로 받아요
        # (bot/dated_summary.py). 항목마다 날짜·주소가 조사 글 속 결과와 맞는지 검사하고, 어기면 한 번 더 묻고,
        # 끝내 어기면 코드가 만든 날짜 목록을 써요. 템플릿 요약은 1~2문단이라 어느 소식이 언제 것인지 없었어요.
        # 검색 모양이 아닌 조사 글(AI가 쓴 조사)이나 요약을 끈 경우는 템플릿 그대로예요.
        # 눈치봇(F027): 조사 글 끝의 기준 확률 칸은 떼고 요약해요(칸은 따로 남아 예측과 댓글이 읽어요).
        # 요약으로 예측하는 설정이면 요약 끝에 그 칸을 다시 붙여서 예측이 기준 확률을 잃지 않게 해요.
        # 눈치봇(F028): 어느 길로 나온 요약이든 길이 상한(RESEARCH_SUMMARY_MAX_CHARS)을 걸어요. 넘으면 위에서부터 줄을
        # 통째로 남기고 '몇 항목을 뺐는지' 한 줄을 붙여요(bot/summary_cap.py). 기준 확률 칸은 상한 밖이에요(F027이 따로 막음).
        search_part, base_rate_section = base_rate.split(research)
        summary = await self._summarize_search_part(question, search_part)
        capped = summary_cap.cap_summary(summary)
        summary_cap.log_cap(capped, question.page_url)
        summary = capped.text
        if base_rate_section is not None and self.use_research_summary_to_forecast:
            summary = base_rate.join_section(summary, f"{base_rate.SECTION_HEAD}\n{base_rate_section}")
        return summary

    async def _summarize_search_part(self, question: MetaculusQuestion, research: str) -> str:
        results = dated_summary.dated_results(research) if self.enable_summarize_research else None
        if not results:
            return await super().summarize_research(question, research)
        logger.info(f"Summarizing research for question: {question.page_url}")
        summary = await dated_summary.summarize(
            question.question_text,
            research,
            self.get_llm("summarizer", "llm"),
            results=results,
            raise_errors=self.use_research_summary_to_forecast,
        )
        dated_summary.log_summary(summary, question.page_url)
        return summary.text

    @staticmethod
    def _get_research_prompt(
        question: MetaculusQuestion, researcher: str | GeneralLlm
    ) -> str:
        if GeneralLlm.to_model_name(researcher) == "asknews/news-summaries":
            return question.question_text

        # 눈치봇: 문제는 제목·유형·배경·해결 기준·세부 조건·날짜를 한 덩어리로 넣어요
        # (F021, bot/question_context.py). 예측 부탁 글 네 가지도 같은 덩어리를 써요.
        # 바로 뒤에 오늘 날짜와 마감·해결 예정까지 남은 기간을 붙여요(F022). 예측 부탁 글도 같아요.
        # 그 뒤에 '아직 안 끝났으니 끝났다고 가정하지 말 것' 한 줄을 붙여요(F023). 예측 부탁 글은 끝 문장만 달라요.
        prompt = clean_indents(
            f"""
            You are an assistant to a superforecaster.
            The superforecaster will give you a question they intend to forecast on.
            To be a great assistant, you generate a concise but detailed rundown of the most relevant news, including if the question would resolve Yes or No based on current information.
            You do not produce forecasts yourself.

            {question_context(question)}

            {time_left_context(question)}

            {not_resolved_notice("research")}
            """
        )
        return prompt

    ##################################### BINARY QUESTIONS #####################################

    async def _run_forecast_on_binary(
        self, question: BinaryQuestion, research: str
    ) -> ReasonedPrediction[float]:
        prompt = clean_indents(
            f"""
            You are a professional forecaster interviewing for a job.

            Your interview question is:
            {question_context(question)}

            {time_left_context(question)}

            {not_resolved_notice("forecast")}

            The resolution criteria above have not yet been satisfied.


            Your research assistant says:
            {research}

            Today is {prompt_today(question)}.

            Before answering you write:
            (a) The time left until the outcome to the question is known.
            (b) The status quo outcome if nothing changed.
            (c) A brief description of a scenario that results in a No outcome.
            (d) A brief description of a scenario that results in a Yes outcome.

            You write your rationale remembering that good forecasters put extra weight on the status quo outcome since the world changes slowly most of the time.
            {self._get_conditional_disclaimer_if_necessary(question)}

            The last thing you write is your final answer as: "Probability: ZZ%", 0-100
            """
        )

        return await self._binary_prompt_to_forecast(question, prompt)

    async def _binary_prompt_to_forecast(
        self,
        question: BinaryQuestion,
        prompt: str,
    ) -> ReasonedPrediction[float]:
        reasoning = await self._forecast_llm().invoke(prompt)
        logger.info(f"Reasoning for URL {question.page_url}: {reasoning}")
        parsing_instructions = clean_indents(
            f"""
            The text given to you is trying to give a probability forecast for a binary question.
            {self._create_resolved_question_parsing_message()}
            """
        )
        binary_prediction: BinaryPrediction = await structure_output(
            reasoning,
            BinaryPrediction,
            model=self.get_llm("parser", "llm"),
            num_validation_samples=self._structure_output_validation_samples,
            additional_instructions=parsing_instructions,
        )
        # 눈치봇(F038): 현상 유지 당기기가 켜져 있으면(bot/config.py STATUS_QUO_NUDGE, 기본 꺼짐) 예측 글 (b)에 적은
        # 현상 유지 결과(Yes/No) 쪽으로 옮겨요(bot/status_quo.py). 꺼져 있거나 조건부 문제의 부분이면 그대로예요.
        # 눈치봇(F037): 그다음 예측 하나하나를 설계서 범위 2%~98%(bot/config.py)로 잘라요. 템플릿은 1%~99%였어요.
        # 잘리기 전 값은 문제별 기록에 적어 두고, 댓글 예측 줄과 로그 '🔒 예/아니오 범위' 줄이 써요.
        raw_pred = binary_prediction.prediction_in_decimal
        nudged_pred = status_quo.apply(
            question.page_url, reasoning, raw_pred, conditional=question.conditional_type is not None
        )
        decimal_pred = binary_limits.limit(nudged_pred)
        binary_limits.remember(question.page_url, reasoning, nudged_pred, decimal_pred)

        logger.info(
            f"Forecasted URL {question.page_url} with prediction: {decimal_pred}."
        )
        return ReasonedPrediction(prediction_value=decimal_pred, reasoning=reasoning)

    ##################################### MULTIPLE CHOICE QUESTIONS #####################################

    async def _run_forecast_on_multiple_choice(
        self, question: MultipleChoiceQuestion, research: str
    ) -> ReasonedPrediction[PredictedOptionList]:
        prompt = clean_indents(
            f"""
            You are a professional forecaster interviewing for a job.

            Your interview question is:
            {question_context(question)}

            {time_left_context(question)}

            {not_resolved_notice("forecast")}

            The options are: {question.options}


            Your research assistant says:
            {research}

            Today is {prompt_today(question)}.

            Before answering you write:
            (a) The time left until the outcome to the question is known.
            (b) The status quo outcome if nothing changed.
            (c) A description of a scenario that results in an unexpected outcome.

            {self._get_conditional_disclaimer_if_necessary(question)}
            You write your rationale remembering that (1) good forecasters put extra weight on the status quo outcome since the world changes slowly most of the time, and (2) good forecasters leave some moderate probability on most options to account for unexpected outcomes.

            The last thing you write is your final probabilities for the N options in this order {question.options} as:
            Option_A: Probability_A
            Option_B: Probability_B
            ...
            Option_N: Probability_N
            """
        )
        return await self._multiple_choice_prompt_to_forecast(question, prompt)

    async def _multiple_choice_prompt_to_forecast(
        self,
        question: MultipleChoiceQuestion,
        prompt: str,
    ) -> ReasonedPrediction[PredictedOptionList]:
        parsing_instructions = clean_indents(
            f"""
            Make sure that all option names are one of the following:
            {question.options}

            The text you are parsing may prepend these options with some variation of "Option" which you should remove if not part of the option names I just gave you.
            Additionally, you may sometimes need to parse a 0% probability. Please do not skip options with 0% but rather make it an entry in your final list with 0% probability.
            {self._create_resolved_question_parsing_message()}
            """
        )
        reasoning = await self._forecast_llm().invoke(prompt)
        logger.info(f"Reasoning for URL {question.page_url}: {reasoning}")
        predicted_option_list: PredictedOptionList = await structure_output(
            text_to_structure=reasoning,
            output_type=PredictedOptionList,
            model=self.get_llm("parser", "llm"),
            num_validation_samples=self._structure_output_validation_samples,
            additional_instructions=parsing_instructions,
        )

        logger.info(
            f"Forecasted URL {question.page_url} with prediction: {predicted_option_list}."
        )
        return ReasonedPrediction(
            prediction_value=predicted_option_list, reasoning=reasoning
        )

    ##################################### NUMERIC QUESTIONS #####################################

    async def _run_forecast_on_numeric(
        self, question: NumericQuestion, research: str
    ) -> ReasonedPrediction[NumericDistribution]:
        upper_bound_message, lower_bound_message = (
            self._create_upper_and_lower_bound_messages(question)
        )
        prompt = clean_indents(
            f"""
            You are a professional forecaster interviewing for a job.

            Your interview question is:
            {question_context(question)}

            {time_left_context(question)}

            {not_resolved_notice("forecast")}

            Units for answer: {question.unit_of_measure if question.unit_of_measure else "Not stated (please infer this)"}

            Your research assistant says:
            {research}

            Today is {prompt_today(question)}.

            {lower_bound_message}
            {upper_bound_message}

            Formatting Instructions:
            - Please notice the units requested and give your answer in these units (e.g. whether you represent a number as 1,000,000 or 1 million).
            - Never use scientific notation.
            - Always start with a smaller number (more negative if negative) and then increase from there. The value for percentile 10 should always be less than the value for percentile 20, and so on.
            {numeric_tails.tail_instructions(question)}

            Before answering you write:
            (a) The time left until the outcome to the question is known.
            (b) The outcome if nothing changed.
            (c) The outcome if the current trend continued.
            (d) The expectations of experts and markets.
            (e) A brief description of an unexpected scenario that results in a low outcome.
            (f) A brief description of an unexpected scenario that results in a high outcome.

            {self._get_conditional_disclaimer_if_necessary(question)}
            You remind yourself that good forecasters are humble and set wide 90/10 confidence intervals to account for unknown unknowns.

            The last thing you write is your final answer as:
            "
            {numeric_tails.final_answer_block(question)}
            "
            """
        )
        return await self._numeric_prompt_to_forecast(question, prompt)

    async def _numeric_prompt_to_forecast(
        self,
        question: NumericQuestion,
        prompt: str,
    ) -> ReasonedPrediction[NumericDistribution]:
        reasoning = await self._forecast_llm().invoke(prompt)
        logger.info(f"Reasoning for URL {question.page_url}: {reasoning}")
        parsing_instructions = clean_indents(
            f"""
            The text given to you is trying to give a forecast distribution for a numeric question.
            - This text is trying to answer the numeric question: "{question.question_text}".
            {self._create_single_distribution_parsing_message(question)}
            {self._create_resolved_question_parsing_message()}
            - When parsing the text, please make sure to give the values (the ones assigned to percentiles) in terms of the correct units.
            - The units for the forecast are: {question.unit_of_measure}
            - Your work will be shown publicly with these units stated verbatim after the numbers your parse.
            - As an example, someone else guessed that the answer will be between {question.lower_bound} {question.unit_of_measure} and {question.upper_bound} {question.unit_of_measure}, so the numbers parsed from an answer like this would be verbatim "{question.lower_bound}" and "{question.upper_bound}".
            - If the answer doesn't give the answer in the correct units, you should parse it in the right units. For instance if the answer gives numbers as $500,000,000 and units are "B $" then you should parse the answer as 0.5 (since $500,000,000 is $0.5 billion).
            - If percentiles are not explicitly given (e.g. only a single value is given) please don't return a parsed output, but rather indicate that the answer is not explicitly given in the text.
            - Turn any values that are in scientific notation into regular numbers.
            {numeric_tails.parser_note()}
            """
        )
        percentile_list: list[Percentile] = await structure_output(
            reasoning,
            list[Percentile],
            model=self.get_llm("parser", "llm"),
            additional_instructions=parsing_instructions,
            num_validation_samples=self._structure_output_validation_samples,
        )
        # 눈치봇(F096): 봇이 말한 백분위에 열린 경계의 '경계 밖 확률' 점을 더해요(백분위와 어긋나면 백분위가 먼저).
        # 템플릿은 경계 밖에 '가장 낮은(높은) 지점의 반'(보통 5%)을 박았어요. 경계 밖 줄이 없으면 템플릿과 같아요.
        prediction = numeric_tails.forecast_distribution(percentile_list, question, reasoning)
        logger.info(
            f"Forecasted URL {question.page_url} with prediction: {prediction.declared_percentiles}."
        )
        return ReasonedPrediction(prediction_value=prediction, reasoning=reasoning)

    ##################################### DATE QUESTIONS #####################################

    async def _run_forecast_on_date(
        self, question: DateQuestion, research: str
    ) -> ReasonedPrediction[NumericDistribution]:
        upper_bound_message, lower_bound_message = (
            self._create_upper_and_lower_bound_messages(question)
        )
        prompt = clean_indents(
            f"""
            You are a professional forecaster interviewing for a job.

            Your interview question is:
            {question_context(question)}

            {time_left_context(question)}

            {not_resolved_notice("forecast")}

            Your research assistant says:
            {research}

            Today is {prompt_today(question)}.

            {lower_bound_message}
            {upper_bound_message}

            Formatting Instructions:
            - This is a date question, and as such, the answer must be expressed in terms of dates.
            - The dates must be written in the format of YYYY-MM-DD. If hours matter, please append the date with the hour in UTC and military time: YYYY-MM-DDTHH:MM:SSZ. No other formatting is allowed.
            - Always start with a lower date chronologically and then increase from there.
            - Do NOT forget this. The dates must be written in chronological order starting at the earliest time at percentile {bot_config.NUMERIC_PERCENTILES[0]} and increasing from there.
            {numeric_tails.tail_instructions(question)}

            Before answering you write:
            (a) The time left until the outcome to the question is known.
            (b) The outcome if nothing changed.
            (c) The outcome if the current trend continued.
            (d) The expectations of experts and markets.
            (e) A brief description of an unexpected scenario that results in a low outcome.
            (f) A brief description of an unexpected scenario that results in a high outcome.

            {self._get_conditional_disclaimer_if_necessary(question)}
            You remind yourself that good forecasters are humble and set wide 90/10 confidence intervals to account for unknown unknowns.

            The last thing you write is your final answer as:
            "
            {numeric_tails.final_answer_block(question)}
            "
            """
        )
        forecast = await self._date_prompt_to_forecast(question, prompt)
        return forecast

    async def _date_prompt_to_forecast(
        self,
        question: DateQuestion,
        prompt: str,
    ) -> ReasonedPrediction[NumericDistribution]:
        reasoning = await self._forecast_llm().invoke(prompt)
        logger.info(f"Reasoning for URL {question.page_url}: {reasoning}")
        parsing_instructions = clean_indents(
            f"""
            The text given to you is trying to give a forecast distribution for a date question.
            - This text is trying to answer the question: "{question.question_text}".
            {self._create_single_distribution_parsing_message(question)}
            {self._create_resolved_question_parsing_message()}
            - As an example, someone else guessed that the answer will be between {question.lower_bound} and {question.upper_bound}, so the numbers parsed from an answer like this would be verbatim "{question.lower_bound}" and "{question.upper_bound}".
            - The output is given as dates/times please format it into a valid datetime parsable string. Assume midnight UTC if no hour is given.
            - If percentiles are not explicitly given (e.g. only a single value is given) please don't return a parsed output, but rather indicate that the answer is not explicitly given in the text.
            {numeric_tails.parser_note()}
            """
        )
        date_percentile_list: list[DatePercentile] = await structure_output(
            reasoning,
            list[DatePercentile],
            model=self.get_llm("parser", "llm"),
            additional_instructions=parsing_instructions,
            num_validation_samples=self._structure_output_validation_samples,
        )

        percentile_list = [
            Percentile(
                percentile=percentile.percentile,
                value=percentile.value.timestamp(),
            )
            for percentile in date_percentile_list
        ]
        # 눈치봇(F091): 숫자형(F096)처럼 열린 경계의 '경계 밖 확률' 점을 더하고, 오늘이 든 제출 칸 끝에 '오늘 점'을 넣어요.
        # 템플릿은 백분위가 경계 날짜에 겹치면 경계 뒤 확률이 줄고(43324: 봇 글 90~95% → 제출 79%), 아래 경계와
        # 첫 지점을 직선으로 이어 이미 지난 날짜에 확률이 갔어요(43324: 약 10%). 봇이 말한 지점은 그대로예요.
        prediction = numeric_tails.forecast_distribution(percentile_list, question, reasoning)
        logger.info(
            f"Forecasted URL {question.page_url} with prediction: {prediction.declared_percentiles}."
        )
        return ReasonedPrediction(prediction_value=prediction, reasoning=reasoning)

    def _create_resolved_question_parsing_message(self) -> str:
        return "- If the text concludes that the question has already resolved *in the past* (i.e. it treats the question as decided rather than something to forecast), please DO NOT return a parsed output, even if a final forecast is also given. Instead indicate that the answer is not explicitly given in the text.\n"

    def _create_single_distribution_parsing_message(
        self, question: NumericQuestion | DateQuestion
    ) -> str:
        message = (
            "- The text may contain multiple percentile distributions (e.g. forecasts for several related questions/entities, or intermediate drafts before a final answer). You must return exactly ONE distribution: the single final distribution that answers the question stated above.\n"
            "- Never merge or concatenate percentile lists that refer to different entities, options, or scenarios. Each percentile should appear at most once in your output.\n"
            "- If there are multiple final distributions and you cannot tell which one answers the question stated above, do not guess or combine them. Instead indicate that the answer is not explicitly given in the text."
        )
        if question.group_question_option is not None:
            message += (
                f'\n- This question is specifically about "{question.group_question_option}" (one subquestion within a group of related questions). '
                f'If the text gives distributions for multiple subjects, return only the distribution for "{question.group_question_option}".'
            )
        return message

    def _create_upper_and_lower_bound_messages(
        self, question: NumericQuestion | DateQuestion
    ) -> tuple[str, str]:
        if isinstance(question, NumericQuestion):
            if question.nominal_upper_bound is not None:
                upper_bound_number = question.nominal_upper_bound
            else:
                upper_bound_number = question.upper_bound
            if question.nominal_lower_bound is not None:
                lower_bound_number = question.nominal_lower_bound
            else:
                lower_bound_number = question.lower_bound
            unit_of_measure = question.unit_of_measure
        elif isinstance(question, DateQuestion):
            upper_bound_number = question.upper_bound.date().isoformat()
            lower_bound_number = question.lower_bound.date().isoformat()
            unit_of_measure = ""
        else:
            raise ValueError()

        if question.open_upper_bound:
            upper_bound_message = f"The question creator thinks the number is likely not higher than {upper_bound_number} {unit_of_measure}."
        else:
            upper_bound_message = f"The outcome can not be higher than {upper_bound_number} {unit_of_measure}."

        if question.open_lower_bound:
            lower_bound_message = f"The question creator thinks the number is likely not lower than {lower_bound_number} {unit_of_measure}."
        else:
            lower_bound_message = f"The outcome can not be lower than {lower_bound_number} {unit_of_measure}."
        return upper_bound_message, lower_bound_message

    ##################################### CONDITIONAL QUESTIONS #####################################

    async def _run_forecast_on_conditional(
        self, question: ConditionalQuestion, research: str
    ) -> ReasonedPrediction[ConditionalPrediction]:
        parent_info, full_research = await self._get_question_prediction_info(
            question.parent, research, "parent"
        )
        child_info, full_research = await self._get_question_prediction_info(
            question.child, research, "child"
        )
        yes_info, full_research = await self._get_question_prediction_info(
            question.question_yes, full_research, "yes"
        )
        no_info, full_research = await self._get_question_prediction_info(
            question.question_no, full_research, "no"
        )
        full_reasoning = clean_indents(
            f"""
            ## Parent Question Reasoning
            {parent_info.reasoning}
            ## Child Question Reasoning
            {child_info.reasoning}
            ## Yes Question Reasoning
            {yes_info.reasoning}
            ## No Question Reasoning
            {no_info.reasoning}
        """
        )
        full_prediction = ConditionalPrediction(
            parent=parent_info.prediction_value,  # type: ignore
            child=child_info.prediction_value,  # type: ignore
            prediction_yes=yes_info.prediction_value,  # type: ignore
            prediction_no=no_info.prediction_value,  # type: ignore
        )
        return ReasonedPrediction(
            reasoning=full_reasoning, prediction_value=full_prediction
        )

    async def _get_question_prediction_info(
        self, question: MetaculusQuestion, research: str, question_type: str
    ) -> tuple[ReasonedPrediction[PredictionTypes | PredictionAffirmed], str]:
        from forecasting_tools.data_models.data_organizer import DataOrganizer

        previous_forecasts = question.previous_forecasts
        if (
            question_type in ["parent", "child"]
            and previous_forecasts
            and question_type not in self.force_reforecast_in_conditional
        ):
            # TODO: add option to not affirm current parent/child forecasts, create new forecast
            previous_forecast = previous_forecasts[-1]
            current_utc_time = datetime.now(timezone.utc)
            if (
                previous_forecast.timestamp_end is None
                or previous_forecast.timestamp_end > current_utc_time
            ):
                pretty_value = DataOrganizer.get_readable_prediction(previous_forecast)  # type: ignore
                prediction = ReasonedPrediction(
                    prediction_value=PredictionAffirmed(),
                    reasoning=f"Already existing forecast reaffirmed at {pretty_value}.",
                )
                return (prediction, research)  # type: ignore
        info = await self._make_prediction(question, research)
        full_research = self._add_reasoning_to_research(research, info, question_type)
        return info, full_research  # type: ignore

    def _add_reasoning_to_research(
        self,
        research: str,
        reasoning: ReasonedPrediction[PredictionTypes],
        question_type: str,
    ) -> str:
        from forecasting_tools.data_models.data_organizer import DataOrganizer

        question_type = question_type.title()
        return clean_indents(
            f"""
            {research}
            ---
            ## {question_type} Question Information
            You have previously forecasted the {question_type} Question to the value: {DataOrganizer.get_readable_prediction(reasoning.prediction_value)}
            This is relevant information for your current forecast, but it is NOT your current forecast, but previous forecasting information that is relevant to your current forecast.
            The reasoning for the {question_type} Question was as such:
            ```
            {reasoning.reasoning}
            ```
            This is absolutely essential: do NOT use this reasoning to re-forecast the {question_type} question.
            """
        )

    def _get_conditional_disclaimer_if_necessary(
        self, question: MetaculusQuestion
    ) -> str:
        if question.conditional_type not in ["yes", "no"]:
            return ""
        return clean_indents(
            """
            As you are given a conditional question with a parent and child, you are to only forecast the **CHILD** question, given the parent question's resolution.
            You never re-forecast the parent question under any circumstances, but you use probabilistic reasoning, strongly considering the parent question's resolution, to forecast the child question.
            """
        )


def build_bot(
    run_mode: Literal["tournament", "metaculus_cup", "test_questions"],
    llms: dict[str, str | GeneralLlm | None] | None,
) -> FallTemplateBot2026:
    """눈치봇: bot/config.py의 설정값으로 봇을 만들어요.

    모드마다 다른 값(이미 예측한 문제를 건너뛸지, 문제 차례를 바꿀지)도 config에서 가져와요.
    모르는 모드면 KeyError가 나요.
    """
    coverage_order = bot_config.COVERAGE_ORDER_BY_MODE[run_mode]
    bot = FallTemplateBot2026(
        research_reports_per_question=bot_config.RESEARCH_REPORTS_PER_QUESTION,
        predictions_per_research_report=bot_config.PREDICTIONS_PER_RESEARCH_REPORT,
        use_research_summary_to_forecast=bot_config.USE_RESEARCH_SUMMARY_TO_FORECAST,
        publish_reports_to_metaculus=bot_config.PUBLISH_REPORTS_TO_METACULUS,
        folder_to_save_reports_to=bot_config.FOLDER_TO_SAVE_REPORTS_TO,
        skip_previously_forecasted_questions=bot_config.SKIP_PREVIOUSLY_FORECASTED_BY_MODE[
            run_mode
        ],
        extra_metadata_in_explanation=bot_config.EXTRA_METADATA_IN_EXPLANATION,
        llms=llms,  # None이면 forecasting-tools가 키에 맞춰 기본 모델을 골라요.
    )
    bot.coverage_order = coverage_order
    return bot


if __name__ == "__main__":
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
    )

    parser = argparse.ArgumentParser(description="Run the template forecasting bot")
    parser.add_argument(
        "--mode",
        type=str,
        choices=["tournament", "metaculus_cup", "test_questions"],
        default="tournament",
        help="What to forecast on (default: tournament)",
    )
    args = parser.parse_args()
    run_mode: Literal["tournament", "metaculus_cup", "test_questions"] = args.mode

    check_environment(strict=True)
    publish_to_metaculus = bot_config.PUBLISH_REPORTS_TO_METACULUS
    print_startup_banner(run_mode, will_publish=publish_to_metaculus)

    # 눈치봇: ANTHROPIC_API_KEY가 있으면 Claude 모델(bot/config.py), 없으면 템플릿 기본값.
    llms = choose_llms()
    if llms is not None:
        ensure_prices_known(ai_model_names(llms))
        # 눈치봇(F033): 고른 모델 묶음(bot/config.py MODEL_PLAN)과 문제당 비용 추정 한 줄.
        logger.info(describe_plan(bot_config.MODEL_PLAN))
    logger.info(f"눈치봇 모델: {describe_llms(llms)}")

    # 눈치봇: 봇 설정값(예측 횟수, 이미 예측한 문제 건너뛰기 등)은 bot/config.py에 있어요.
    template_bot = build_bot(run_mode, llms)
    cost_guard = RunCostGuard(bot_config.RUN_COST_LIMIT_USD)
    template_bot.cost_guard = cost_guard

    # Dispatch on mode. Each branch produces a list of ForecastReport (or
    # exceptions, since return_exceptions=True) which then flows into the
    # summary printers below.
    client = MetaculusClient()
    # 눈치봇: 실행 전체를 비용 상한으로 감싸요. 대회 모드의 두 번 실행(정규+MiniBench)도
    # 한 번 실행으로 쳐서 상한을 함께 써요.
    with cost_guard:
        if run_mode == "tournament":
            seasonal_tournament_reports = asyncio.run(
                template_bot.forecast_on_tournament(
                    client.CURRENT_AI_COMPETITION_ID, return_exceptions=True
                )
            )
            minibench_reports = asyncio.run(
                template_bot.forecast_on_tournament(
                    client.CURRENT_MINIBENCH_ID, return_exceptions=True
                )
            )
            forecast_reports = seasonal_tournament_reports + minibench_reports
        elif run_mode == "metaculus_cup":
            # The Metaculus Cup may be uninitialized near the start of a season
            # (Jan/May/Sep). MetaculusClient.ACX_2025_TOURNAMENT = 32564 and
            # MetaculusClient.AI_2027_TOURNAMENT_ID = "ai-2027" are also valid
            # targets here.
            # 눈치봇: 컵은 이미 예측한 문제도 다시 예측해요 (bot/config.py).
            forecast_reports = asyncio.run(
                template_bot.forecast_on_tournament(
                    client.CURRENT_METACULUS_CUP_ID, return_exceptions=True
                )
            )
        elif run_mode == "test_questions":
            # The bot-testing-area tournament contains all question types and is
            # the recommended target for smoke-testing your bot.
            # https://www.metaculus.com/tournament/bot-testing-area/
            # 눈치봇: 시험 구역도 이미 예측한 문제를 다시 예측해요 (bot/config.py).
            forecast_reports = asyncio.run(
                template_bot.forecast_on_tournament(
                    bot_config.TEST_TOURNAMENT_ID, return_exceptions=True
                )
            )

    # 비용 상한으로 건너뛴 문제는 오류가 아니라 정해진 동작이라 따로 떼어 기록해요.
    forecast_reports, _cost_skipped = cost_guard.split_reports(forecast_reports)
    try:
        template_bot.log_report_summary(forecast_reports)
        print_run_summary_banner(
            forecast_reports,
            will_publish=publish_to_metaculus,
            tournament_url=bot_config.TOURNAMENT_URLS.get(run_mode),
        )
    finally:
        print(cost_guard.summary_text())
        # 눈치봇: 시험 실행 기록(latest.md)의 문제별 요약용 (F081). 시험 실행 워크플로만 켜요.
        save_question_lines(forecast_reports, cost_guard.skipped)
