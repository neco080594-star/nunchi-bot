"""여러 모델의 답 합치기 (F031).

시험 조건: 가짜 모델 2개로 합친 결과가 나옴.

- 예측 모델 목록은 bot/config.py CLAUDE_FORECAST_MODELS예요. 예측 5번(PREDICTIONS_PER_RESEARCH_REPORT) 중
  i번째(0부터)는 목록의 i % 길이 번째 모델이 해요. 모델 둘이면 A·B·A·B·A(A 3번, B 2번).
- 모델 자리 이름: 첫 모델은 템플릿 자리 'default', 둘째부터 'forecaster_2', 'forecaster_3', …
- 모든 모델의 답은 지금 합치기(예/아니오 중앙값, 숫자형 칸별 평균, 객관식 선택지별 평균)로 하나가 돼요.
- 모델이 하나(지금 설정)면 예측 5번 모두 그 모델이라 동작이 그대로예요.

기대값은 손으로 계산할 수 있게 골랐어요(아래 각 시험 설명).
"""
from __future__ import annotations

import asyncio
import re

import numpy as np
import pytest
from forecasting_tools import GeneralLlm, NumericDistribution, PredictedOptionList
from forecasting_tools.data_models.data_organizer import DataOrganizer

from bot import config
from bot import model_mix
from bot.dryrun import block_network
from bot.fake_llm import FakeLlm, fake_llms
from bot.fixtures import load_fixture_post_json, load_fixture_question
from bot.leak_guard import LeakGuardError, set_research_cutoff
from bot.llm_setup import choose_llms


class ScriptedModel(FakeLlm):
    """예측 자리 하나. 예측 부탁에는 정해 둔 답 글을 차례로 돌려줘요(부른 차례대로, 끝나면 처음부터)."""

    def __init__(self, purpose: str, answers: list[str]) -> None:
        super().__init__(purpose)
        self.answers = list(answers)

    async def _mockable_direct_call_to_model(self, prompt):  # type: ignore[override]
        response = await super()._mockable_direct_call_to_model(prompt)
        response.data = self.answers[(self.calls - 1) % len(self.answers)]
        return response


class BrokenModel(FakeLlm):
    """부를 때마다 실패하는 예측 모델."""

    async def _mockable_direct_call_to_model(self, prompt):  # type: ignore[override]
        self.calls += 1
        raise RuntimeError("model B is down")


def _run(questions, models: dict):
    """main.py 봇을 가짜 AI로 돌려요. models는 예측 자리 이름 → 가짜 모델. 제출은 꺼요."""
    with block_network() as attempts:
        import main as bot_main

        llms = fake_llms()
        llms.update(models)
        bot = bot_main.build_bot("test_questions", llms)
        bot.publish_reports_to_metaculus = False
        bot.folder_to_save_reports_to = None
        reports = asyncio.run(bot.forecast_questions(list(questions), return_exceptions=True))
    assert attempts == []
    for report in reports:
        assert not isinstance(report, BaseException), report
    return reports


# ---- 예/아니오: 두 모델 답 다섯 개의 중앙값 ---------------------------------------------------------


def _binary(tag: str, percent: float) -> str:
    return f"(a) scripted answer from {tag}.\n(b) status quo.\n\nProbability: {percent}%"


def test_two_fake_models_binary_gives_the_median_of_both_models_answers():
    # A가 1·3·5번째 예측에서 10·30·50%, B가 2·4번째에서 40·90%를 말해요.
    # 다섯 답 10·40·30·90·50 → 차례로 10·30·40·50·90 → 중앙값 40%(B의 답).
    # A만 쓰면 중앙값 30%, B만 쓰면 65%라서 둘 다와 달라요(손 계산).
    a = ScriptedModel("default", [_binary("A", p) for p in (10, 30, 50)])
    b = ScriptedModel("forecaster_2", [_binary("B", p) for p in (40, 90)])
    [report] = _run([load_fixture_question("binary")], {"default": a, "forecaster_2": b})
    assert report.prediction == pytest.approx(0.40, abs=1e-12)
    assert (a.calls, b.calls) == (3, 2)
    assert report.errors == []


def test_one_model_setting_keeps_all_five_forecasts_on_default():
    # 지금 설정(모델 하나)이면 예측 5번 모두 'default' 자리예요. 템플릿과 같아요.
    a = ScriptedModel("default", [_binary("A", p) for p in (10, 20, 30, 60, 90)])
    [report] = _run([load_fixture_question("binary")], {"default": a})
    assert a.calls == config.PREDICTIONS_PER_RESEARCH_REPORT == 5
    assert report.prediction == pytest.approx(0.30, abs=1e-12)


def test_each_question_starts_again_at_the_first_model():
    # 문제 두 개를 한 번에 돌려도 문제마다 A·B·A·B·A예요(A 3 + 3 = 6번, B 2 + 2 = 4번).
    a = ScriptedModel("default", [_binary("A", 20)])
    b = ScriptedModel("forecaster_2", [_binary("B", 70)])
    first = load_fixture_question("binary")
    second_post = load_fixture_post_json("binary")
    second_post["id"] = second_post["id"] + 1
    second_post["question"]["id"] = second_post["question"]["id"] + 1
    second = DataOrganizer.get_question_from_post_json(second_post)
    reports = _run([first, second], {"default": a, "forecaster_2": b})
    assert (a.calls, b.calls) == (6, 4)
    # 20·70·20·70·20 → 중앙값 20%
    assert [r.prediction for r in reports] == [pytest.approx(0.20), pytest.approx(0.20)]


def test_listed_model_order_decides_who_forecasts_how_often():
    # 모델 셋이면 A·B·C·A·B: A 2번, B 2번, C 1번. 답 10·80·50·10·80 → 중앙값 50%(C의 답).
    a = ScriptedModel("default", [_binary("A", 10)])
    b = ScriptedModel("forecaster_2", [_binary("B", 80)])
    c = ScriptedModel("forecaster_3", [_binary("C", 50)])
    [report] = _run([load_fixture_question("binary")], {"default": a, "forecaster_2": b, "forecaster_3": c})
    assert (a.calls, b.calls, c.calls) == (2, 2, 1)
    assert report.prediction == pytest.approx(0.50, abs=1e-12)


def test_a_broken_second_model_leaves_the_first_models_forecasts():
    # B가 늘 실패하면 A의 세 답(10·30·50)만 남아 중앙값 30%. 실패 두 번은 작은 오류로 남고 예측은 나가요.
    a = ScriptedModel("default", [_binary("A", p) for p in (10, 30, 50)])
    b = BrokenModel("forecaster_2")
    [report] = _run([load_fixture_question("binary")], {"default": a, "forecaster_2": b})
    assert report.prediction == pytest.approx(0.30, abs=1e-12)
    assert a.calls == 3 and b.calls >= 2
    assert len(report.errors) == 2


# ---- 객관식: 선택지마다 평균 -----------------------------------------------------------------------


def _multiple_choice(tag: str, percents: list[float]) -> str:
    options = ["Blue Party", "Green Party", "Orange Party", "Other"]
    lines = [f"(a) scripted answer from {tag}."] + [f"{o}: {p}%" for o, p in zip(options, percents)]
    return "\n".join(lines)


def test_two_fake_models_multiple_choice_gives_the_mean_of_all_five():
    # A(3번): 70·20·5·5, B(2번): 10·20·40·30 → 선택지마다 (3×A + 2×B) / 5
    # Blue (210 + 20) / 5 = 46, Green 20, Orange (15 + 80) / 5 = 19, Other (15 + 60) / 5 = 15 (손 계산, 합 100).
    a = ScriptedModel("default", [_multiple_choice("A", [70, 20, 5, 5])])
    b = ScriptedModel("forecaster_2", [_multiple_choice("B", [10, 20, 40, 30])])
    [report] = _run([load_fixture_question("multiple_choice")], {"default": a, "forecaster_2": b})
    prediction = report.prediction
    assert isinstance(prediction, PredictedOptionList)
    got = {o.option_name: o.probability for o in prediction.predicted_options}
    assert got == {
        "Blue Party": pytest.approx(0.46, abs=1e-9),
        "Green Party": pytest.approx(0.20, abs=1e-9),
        "Orange Party": pytest.approx(0.19, abs=1e-9),
        "Other": pytest.approx(0.15, abs=1e-9),
    }
    assert (a.calls, b.calls) == (3, 2)


# ---- 숫자형: 제출 칸마다 다섯 누적 분포의 평균 ------------------------------------------------------

LOW, HIGH = 4_000_000.0, 10_000_000.0  # 46224 모양: 400만~1,000만, 두 경계 열림, 201칸(한 칸 30,000)
X = 7_990_000.0  # 4,000,000 + 133 × 30,000
X_INDEX = 133
BASE = {1: 7_100_000, 5: 7_350_000, 10: 7_600_000, 20: 7_800_000, 40: 8_000_000,
        60: 8_150_000, 80: 8_350_000, 90: 8_600_000, 95: 8_800_000, 99: 9_200_000}
# A는 20% 지점을 X로(+190,000), B는 60%·80% 지점의 가운데(70%)를 X로(8,250,000 → −260,000) 옮겨요.
SHIFT_A, SHIFT_B = 190_000, -260_000
HEIGHT_A, HEIGHT_B = 0.20, 0.70
MIX_AT_X = 0.40  # (3 × 0.20 + 2 × 0.70) / 5 = 2.0 / 5 (손 계산)


def _numeric_question():
    post = load_fixture_post_json("numeric")
    q = post["question"]
    q["open_lower_bound"] = True
    q["open_upper_bound"] = True
    q["scaling"].update(
        range_min=LOW, range_max=HIGH, nominal_min=LOW, nominal_max=HIGH,
        open_lower_bound=True, open_upper_bound=True,
    )
    return DataOrganizer.get_question_from_post_json(post)


def _shifted(shift: float) -> dict[int, float]:
    return {p: v + shift for p, v in BASE.items()}


def _numeric(tag: str, stated: dict[int, float]) -> str:
    lines = [f"(a) scripted answer from {tag}.", "Probability below 4000000.0: 0%"]
    lines += [f"Percentile {p}: {v:.0f}" for p, v in stated.items()]
    lines += ["Probability above 10000000.0: 0%"]
    return "\n".join(lines)


def _meant(stated: dict[int, float], xs: np.ndarray) -> np.ndarray:
    """봇이 뜻한 누적 분포(경계 밖 0%, 점 사이 직선)를 저장소 코드 없이 직접 계산해요."""
    px = [LOW] + [stated[p] for p in sorted(stated)] + [HIGH]
    py = [0.0] + [p / 100 for p in sorted(stated)] + [1.0]
    return np.interp(xs, px, py)


def test_numeric_test_data_says_the_chosen_heights_at_x():
    assert float(_meant(_shifted(SHIFT_A), np.array([X]))[0]) == pytest.approx(HEIGHT_A)
    assert float(_meant(_shifted(SHIFT_B), np.array([X]))[0]) == pytest.approx(HEIGHT_B)


@pytest.fixture(scope="module")
def numeric_mix():
    a = ScriptedModel("default", [_numeric("A", _shifted(SHIFT_A))])
    b = ScriptedModel("forecaster_2", [_numeric("B", _shifted(SHIFT_B))])
    [report] = _run([_numeric_question()], {"default": a, "forecaster_2": b})
    return report, a, b


def test_two_fake_models_numeric_gives_the_pointwise_mean_at_x(numeric_mix):
    report, a, b = numeric_mix
    assert (a.calls, b.calls) == (3, 2)
    posted = report.prediction
    assert isinstance(posted, NumericDistribution)
    cdf = posted.get_cdf()
    assert cdf[X_INDEX].value == pytest.approx(X)
    assert cdf[X_INDEX].percentile == pytest.approx(MIX_AT_X, abs=1e-6)


def test_two_fake_models_numeric_matches_the_three_to_two_mix_in_the_middle(numeric_mix):
    report, _, _ = numeric_mix
    cdf = report.prediction.get_cdf()
    xs = np.array([p.value for p in cdf])
    heights = np.array([p.percentile for p in cdf])
    expected = (3 * _meant(_shifted(SHIFT_A), xs) + 2 * _meant(_shifted(SHIFT_B), xs)) / 5
    middle = (expected >= 0.05) & (expected <= 0.95)
    assert middle.sum() > 40
    assert float(np.max(np.abs(heights[middle] - expected[middle]))) < 1e-6
    # 꼬리는 Metaculus 최소 확률 때문에 조금 달라요(F097). 그래도 1%p 안이에요.
    assert float(np.max(np.abs(heights - expected))) < 0.01


# ---- 모델 자리 이름과 차례 --------------------------------------------------------------------------


def test_forecast_purposes_put_default_first_and_number_the_rest_in_order():
    llms = {
        "parser": 1, "forecaster_10": 1, "default": 1, "forecaster_3": 1, "forecaster_2": 1,
        "summarizer": 1, "forecaster_x": 1, "my_forecaster_4": 1,
    }
    assert model_mix.forecast_purposes(llms) == (
        "default", "forecaster_2", "forecaster_3", "forecaster_10"
    )


def test_forecast_purposes_without_extra_models_is_default_only():
    assert model_mix.forecast_purposes(fake_llms()) == ("default",)


def test_forecaster_purpose_names():
    assert [model_mix.forecaster_purpose(n) for n in (1, 2, 3)] == ["default", "forecaster_2", "forecaster_3"]
    with pytest.raises(ValueError):
        model_mix.forecaster_purpose(0)


def test_slots_count_up_within_a_question_and_start_again_for_the_next():
    async def take(n):
        return [model_mix.next_slot() for _ in range(n)]

    async def scenario():
        with model_mix.question_slots():
            first = await take(3)
            # 동시에 도는 작업(예측 5번이 이 모양)도 같은 셈을 이어 써요.
            more = await asyncio.gather(*(take(1) for _ in range(2)))
        with model_mix.question_slots():
            second = await take(2)
        outside = await take(2)
        return first, sorted(x for [x] in more), second, outside

    first, more, second, outside = asyncio.run(scenario())
    assert first == [0, 1, 2]
    assert more == [3, 4]
    assert second == [0, 1]
    assert outside == [0, 0]  # 문제 밖에서 부르면 늘 첫 모델


# ---- 모델 목록 설정 → AI 자리 (bot/llm_setup.py) ---------------------------------------------------


def test_config_lists_one_forecast_model_so_behavior_is_unchanged():
    assert config.CLAUDE_FORECAST_MODELS == (config.CLAUDE_FORECAST_MODEL,)
    llms = choose_llms({"ANTHROPIC_API_KEY": "sk-test-not-real"})
    assert llms is not None
    assert model_mix.forecast_purposes(llms) == ("default",)
    assert llms["default"].model == config.CLAUDE_FORECAST_MODEL


def test_two_listed_models_become_default_and_forecaster_2(monkeypatch):
    monkeypatch.setattr(config, "CLAUDE_FORECAST_MODELS", ("anthropic/model-a", "anthropic/model-b"))
    llms = choose_llms({"ANTHROPIC_API_KEY": "sk-test-not-real"})
    assert llms is not None
    assert model_mix.forecast_purposes(llms) == ("default", "forecaster_2")
    assert llms["default"].model == "anthropic/model-a"
    assert llms["forecaster_2"].model == "anthropic/model-b"
    for purpose in ("default", "forecaster_2"):
        assert llms[purpose].litellm_kwargs["temperature"] == config.FORECAST_TEMPERATURE
    # 다른 자리는 그대로예요.
    assert llms["parser"].model == config.CLAUDE_HELPER_MODEL
    assert llms["base_rate"].model == config.CLAUDE_BASE_RATE_MODEL


def test_a_repeated_model_gets_its_own_seat_so_it_forecasts_more_often(monkeypatch):
    # 같은 모델을 두 번 적으면 다섯 번 중 더 많이 해요: A·A·B → A·A·B·A·A(A 4번, B 1번).
    monkeypatch.setattr(config, "CLAUDE_FORECAST_MODELS", ("anthropic/model-a", "anthropic/model-a", "anthropic/model-b"))
    llms = choose_llms({"ANTHROPIC_API_KEY": "sk-test-not-real"})
    assert llms is not None
    assert model_mix.forecast_purposes(llms) == ("default", "forecaster_2", "forecaster_3")
    assert llms["default"] is not llms["forecaster_2"]  # 계량기가 자리마다 따로 세게 다른 객체
    assert [llms[p].model for p in model_mix.forecast_purposes(llms)] == [
        "anthropic/model-a", "anthropic/model-a", "anthropic/model-b"
    ]


def test_an_empty_model_list_is_refused(monkeypatch):
    monkeypatch.setattr(config, "CLAUDE_FORECAST_MODELS", ())
    with pytest.raises(ValueError):
        choose_llms({"ANTHROPIC_API_KEY": "sk-test-not-real"})


def test_openrouter_only_still_keeps_template_defaults(monkeypatch):
    monkeypatch.setattr(config, "CLAUDE_FORECAST_MODELS", ("anthropic/model-a", "anthropic/model-b"))
    assert choose_llms({"OPENROUTER_API_KEY": "sk-or-test"}) is None


# ---- 채점(미래 엿보기 막기): 모든 예측 모델이 검색 없는 AI여야 해요 ----------------------------------


def test_backtest_refuses_a_second_forecast_model_that_searches_before_researching():
    with block_network():
        import main as bot_main

        llms = fake_llms()
        llms["forecaster_2"] = GeneralLlm(model="perplexity/sonar-pro")
        bot = bot_main.build_bot("test_questions", llms)
        bot.publish_reports_to_metaculus = False
        question = load_fixture_question("binary")
        set_research_cutoff(question, "2026-10-01T00:00:00Z")
        with pytest.raises(LeakGuardError):
            asyncio.run(bot.run_research(question))
    assert llms["researcher"].calls == 0  # 조사 전에 멈춰요


def test_main_forecasts_through_the_model_seat_not_a_fixed_default():
    # 예측 글을 받는 네 곳(예/아니오·객관식·숫자·날짜)이 'default'를 직접 부르지 않고 자리 차례를 따라요.
    from pathlib import Path

    text = (Path(__file__).resolve().parent.parent / "main.py").read_text(encoding="utf-8")
    code = re.sub(r'"""[\s\S]*?"""', "", text)  # 설명글(템플릿 사용 예시)은 빼요
    assert 'get_llm("default", "llm")' not in code
    assert code.count("self._forecast_llm()") == 4
