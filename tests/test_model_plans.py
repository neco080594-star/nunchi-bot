"""크레딧 범위에 맞춰 모델을 고르는 설정값 (F033).

bot/config.py의 한 줄 `MODEL_PLAN = "standard"`만 바꾸면 봇이 쓰는 모델 묶음이 통째로 바뀌어요.
- "economy"(아끼기): 모든 자리를 Haiku로. 크레딧이 모자랄 때.
- "standard"(보통): 지금 설정(예측·기준 확률·대신 조사 Sonnet, 검색어·요약·답 해석 Haiku). 기본값.
- "premium"(크게): 예측·기준 확률·대신 조사를 Opus로. 크레딧이 넉넉할 때.
묶음마다 문제당 비용을 추정해서(시험 실행으로 잰 standard 값 × 가격 비율) 로그 '🧩 모델 묶음 (F033)' 한 줄에 적어요.

F033 시험 조건은 '설정만 바꿔 모델이 바뀌는 시험 통과'예요. 그래서 저장소를 임시 폴더에 복사하고
bot/config.py의 MODEL_PLAN 한 줄만 바꾼 뒤 다른 파이썬으로 진짜 봇 흐름(가짜 AI, 인터넷 없음)을 돌려,
봇이 실제로 부른 모델과 공개 댓글의 모델 이름표(F032)가 바뀌는지 봐요.
"""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import textwrap
from pathlib import Path

import pytest

from bot import config
from bot import model_plans as mp
from bot.llm_setup import choose_llms

ROOT = Path(__file__).resolve().parent.parent
CLAUDE_ENV = {"ANTHROPIC_API_KEY": "sk-test-not-real"}
SONNET = "anthropic/claude-sonnet-5-5"
HAIKU = "anthropic/claude-haiku-5-5"
OPUS = "anthropic/claude-opus-5-5"
PLAN_LINE = 'MODEL_PLAN = "standard"'
LINE_MARK = "🧩 모델 묶음 (F033): "

# 묶음마다 자리별로 기대하는 모델 (choose_llms의 자리 이름 기준)
EXPECTED_SLOTS = {
    "economy": {"default": HAIKU, "base_rate": HAIKU, "fallback_researcher": HAIKU,
                "summarizer": HAIKU, "parser": HAIKU, "query_writer": HAIKU},
    "standard": {"default": SONNET, "base_rate": SONNET, "fallback_researcher": SONNET,
                 "summarizer": HAIKU, "parser": HAIKU, "query_writer": HAIKU},
    "premium": {"default": OPUS, "base_rate": OPUS, "fallback_researcher": OPUS,
                "summarizer": HAIKU, "parser": HAIKU, "query_writer": HAIKU},
}


# ---- 기본값은 지금 동작 그대로 ------------------------------------------------


def test_default_plan_is_standard_and_keeps_current_models():
    assert config.MODEL_PLAN == "standard"
    assert config.CLAUDE_FORECAST_MODELS == (SONNET,)
    assert config.CLAUDE_FORECAST_MODEL == SONNET
    assert config.CLAUDE_HELPER_MODEL == HAIKU
    assert config.CLAUDE_BASE_RATE_MODEL == SONNET
    assert config.CLAUDE_FALLBACK_RESEARCH_MODEL == SONNET
    assert config.CLAUDE_RESEARCHER == "keenable"
    llms = choose_llms(CLAUDE_ENV)
    assert {p: getattr(llm, "model", llm) for p, llm in llms.items() if p != "researcher"} == EXPECTED_SLOTS["standard"]


def test_config_line_is_written_exactly_once():
    """시험(아래)이 이 한 줄만 바꿔서 묶음을 바꿔요. 줄 모양이 바뀌면 여기서 먼저 알려 줘요."""
    text = (ROOT / "bot" / "config.py").read_text(encoding="utf-8")
    assert text.count(PLAN_LINE) == 1


# ---- 묶음 목록 검사 ------------------------------------------------------------


def test_plans_offered():
    assert set(config.MODEL_PLANS) == {"economy", "standard", "premium"}
    assert mp.check_plans(config.MODEL_PLANS) == []


@pytest.mark.parametrize("name", ["economy", "standard", "premium"])
def test_resolve_gives_every_slot(name):
    plan = mp.resolve(name)
    assert set(plan) == set(mp.SLOTS)
    assert isinstance(plan["forecast"], tuple) and plan["forecast"]
    expected = EXPECTED_SLOTS[name]
    assert plan["forecast"] == (expected["default"],)
    assert plan["base_rate"] == expected["base_rate"]
    assert plan["fallback_research"] == expected["fallback_researcher"]
    assert plan["helper"] == expected["parser"]


def test_unknown_plan_name_lists_choices():
    with pytest.raises(ValueError) as info:
        mp.resolve("cheap")
    message = str(info.value)
    assert "cheap" in message
    for name in ("economy", "standard", "premium"):
        assert name in message


@pytest.mark.parametrize(
    "broken, words",
    [
        ({"x": {"forecast": (SONNET,), "base_rate": SONNET, "helper": HAIKU}}, "fallback_research"),
        ({"x": {"forecast": (), "base_rate": SONNET, "fallback_research": SONNET, "helper": HAIKU}}, "forecast"),
        ({"x": {"forecast": SONNET, "base_rate": SONNET, "fallback_research": SONNET, "helper": HAIKU}}, "forecast"),
        ({"x": {"forecast": (SONNET,), "base_rate": "", "fallback_research": SONNET, "helper": HAIKU}}, "base_rate"),
        ({"x": {"forecast": (SONNET, 3), "base_rate": SONNET, "fallback_research": SONNET, "helper": HAIKU}}, "forecast"),
        ({"x": {"forecast": (SONNET,), "base_rate": SONNET, "fallback_research": SONNET, "helper": HAIKU, "extra": HAIKU}}, "extra"),
    ],
)
def test_check_plans_catches_broken_plan(broken, words):
    problems = mp.check_plans(broken)
    assert problems, broken
    assert any(words in p for p in problems), problems


# ---- 가격: 비용 상한이 세는 값과 같은 값 -----------------------------------------


@pytest.mark.parametrize("model", sorted({m for plan in config.MODEL_PLANS.values() for m in mp.plan_model_names(plan)}))
def test_every_plan_model_has_a_known_price(model):
    """가격을 모르면 비용 상한이 비싸게(5·25달러) 쳐요. 묶음의 모델은 모두 가격을 알아야 해요."""
    import litellm

    known_to_litellm = sum(litellm.cost_per_token(model=model, prompt_tokens=1000, completion_tokens=1000)) > 0
    assert known_to_litellm or model in config.MODEL_PRICES_PER_MTOK


def test_counted_prices_are_what_the_cost_guard_counts():
    """가격(100만 토큰당 달러)은 비용 상한(litellm)이 세는 값이에요. Claude 가격 문서(2026-12-14 확인)와 같아요:
    Sonnet 5.5 2·10, Opus 5.5 4·20, Haiku 5.5 0.1·0.5(10만 토큰 이하 글. 넘으면 0.5·2.5라 봇 글 크기로 물어요)."""
    assert mp.counted_price(SONNET) == pytest.approx((2.0, 10.0))
    assert mp.counted_price(OPUS) == pytest.approx((4.0, 20.0))
    assert mp.counted_price(HAIKU) == pytest.approx((0.1, 0.5))


def test_counted_price_uses_short_prompt_tier():
    """Actions에서는 litellm이 최신 가격표를 받아 와서 Haiku 5.5에 '10만 토큰 넘는 글' 값(0.5·2.5)까지 있어요
    (2026-12-14 이 작업 공간에서 확인). 봇 글 크기로 물어야 실제로 세는 값(0.1·0.5)이 나와요. 같은 모양의 가짜 모델로 봐요."""
    import litellm

    model = "anthropic/f033-tier-test-model"
    litellm.register_model({model: {
        "input_cost_per_token": 1e-7, "output_cost_per_token": 5e-7,
        "input_cost_per_token_above_100k_tokens": 5e-7, "output_cost_per_token_above_100k_tokens": 2.5e-6,
        "litellm_provider": "anthropic", "mode": "chat",
    }})
    assert mp.counted_price(model) == pytest.approx((0.1, 0.5))


# ---- 문제당 비용 추정 (손 계산) --------------------------------------------------
# 기준: standard 묶음 실제 시험 실행 평균 C = 0.32달러. 큰 자리(예측·기준 확률)와 도우미(Haiku) 몫으로 나누고,
# 도우미 몫 h는 0 ~ h_max. h_max = s / (1 + s), s = 도우미 가격 / 큰 자리 가격(standard) = 0.1/2 = 0.05 → 1/21.
# (도우미가 읽고 쓰는 양이 큰 자리보다 많지 않다는 가정)


def test_measured_cost_is_the_standard_estimate():
    assert config.MODEL_PLAN_MEASURED == "standard"
    assert config.MODEL_PLAN_MEASURED_COST_PER_QUESTION_USD == pytest.approx(0.32)
    assert mp.estimate_cost_per_question("standard") == pytest.approx((0.32, 0.32))


def test_economy_estimate_by_hand():
    # 큰 자리 비율 0.1/2 = 0.05, 도우미 비율 1
    # 낮은 끝: h = 0 → 0.32 × 0.05 = 0.016, 높은 끝: h = 1/21 → 0.32 × (20/21 × 0.05 + 1/21) = 0.32 × 2/21 = 0.030476…
    assert mp.estimate_cost_per_question("economy") == pytest.approx((0.016, 0.32 * 2 / 21))


def test_premium_estimate_by_hand():
    # 큰 자리 비율 4/2 = 2 → 낮은 끝 h = 1/21: 0.32 × (20/21 × 2 + 1/21) = 0.32 × 41/21 = 0.624761…, 높은 끝 h = 0: 0.64
    assert mp.estimate_cost_per_question("premium") == pytest.approx((0.32 * 41 / 21, 0.64))


def test_mixed_forecast_plan_estimate_by_hand(monkeypatch):
    """예측 모델 둘(F031): Sonnet·Opus 차례로 5번 = Sonnet 3번, Opus 2번 → 평균 가격 (3×2 + 2×4)/5 = 2.8 → 비율 1.4.
    기준 확률은 Sonnet(비율 1). 큰 자리 비율 1~1.4.
    낮은 끝 = 0.32 × min(1, 20/21×1 + 1/21) = 0.32, 높은 끝 = 0.32 × max(1.4, 20/21×1.4 + 1/21 = 1.381) = 0.448."""
    plans = dict(config.MODEL_PLANS)
    plans["mix"] = {"forecast": (SONNET, OPUS), "base_rate": SONNET, "fallback_research": SONNET, "helper": HAIKU}
    monkeypatch.setattr(config, "MODEL_PLANS", plans)
    assert mp.estimate_cost_per_question("mix") == pytest.approx((0.32, 0.448))


def test_estimates_are_ordered():
    economy = mp.estimate_cost_per_question("economy")
    standard = mp.estimate_cost_per_question("standard")
    premium = mp.estimate_cost_per_question("premium")
    assert economy[1] < standard[0] <= standard[1] < premium[0]


def test_fallback_model_does_not_move_the_estimate(monkeypatch):
    """대신 조사(F029)는 검색이 실패할 때만 불려서(최근 시험 실행 0번) 추정에 넣지 않아요."""
    plans = dict(config.MODEL_PLANS)
    plans["odd"] = dict(plans["standard"], fallback_research=OPUS)
    monkeypatch.setattr(config, "MODEL_PLANS", plans)
    assert mp.estimate_cost_per_question("odd") == pytest.approx((0.32, 0.32))


# ---- 로그 한 줄 -----------------------------------------------------------------


def test_describe_standard():
    line = mp.describe_plan("standard")
    assert line.startswith(LINE_MARK + "standard")
    assert f"예측 {SONNET} ×5" in line
    assert f"기준 확률 {SONNET}" in line
    assert f"대신 조사 {SONNET}" in line
    assert f"도우미 {HAIKU}" in line
    assert "문제당 약 $0.32 (시험 실행 평균)" in line
    assert "한 번 상한 $1.00에 약 3문제" in line  # 1 / 0.32 = 3.1
    assert "한 달 목표 $60에 약 187문제" in line  # 60 / 0.32 = 187.5


def test_describe_economy_shows_range():
    line = mp.describe_plan("economy")
    assert line.startswith(LINE_MARK + "economy")
    assert f"예측 {HAIKU} ×5" in line
    assert "문제당 약 $0.02~$0.03 (추정)" in line
    assert "한 번 상한 $1.00에 약 32~62문제" in line  # 1/0.030476 = 32.8, 1/0.016 = 62.5
    assert "한 달 목표 $60에 약 1968~3750문제" in line  # 60/0.030476 = 1968.75, 60/0.016 = 3750


def test_describe_premium():
    line = mp.describe_plan("premium")
    assert f"예측 {OPUS} ×5" in line
    assert "문제당 약 $0.62~$0.64 (추정)" in line
    assert "한 번 상한 $1.00에 약 1~1문제" not in line
    assert "한 번 상한 $1.00에 약 1문제" in line  # 1/0.64 = 1.56, 1/0.62476 = 1.60
    assert "한 달 목표 $60에 약 93~96문제" in line  # 60/0.64 = 93.75, 60/0.62476 = 96.04


def test_describe_mixed_forecast_counts(monkeypatch):
    plans = dict(config.MODEL_PLANS)
    plans["mix"] = {"forecast": (SONNET, OPUS), "base_rate": SONNET, "fallback_research": SONNET, "helper": HAIKU}
    monkeypatch.setattr(config, "MODEL_PLANS", plans)
    assert f"예측 {SONNET} ×3 + {OPUS} ×2" in mp.describe_plan("mix")


def test_describe_never_breaks_the_bot(monkeypatch):
    def broken(model):
        raise RuntimeError("price table down")

    monkeypatch.setattr(mp, "counted_price", broken)
    line = mp.describe_plan("standard")
    assert line.startswith(LINE_MARK + "standard")
    assert "비용 추정 못 함 (RuntimeError)" in line
    assert mp.describe_plan("nope").startswith(LINE_MARK + "nope")


def test_main_logs_the_plan_line():
    """실전·시험 실행(main.py)이 모델을 고른 뒤 이 줄을 로그에 남겨요."""
    text = (ROOT / "main.py").read_text(encoding="utf-8")
    main_block = text[text.index('if __name__ == "__main__":'):]
    assert "describe_plan(bot_config.MODEL_PLAN)" in main_block
    assert main_block.index("choose_llms()") < main_block.index("describe_plan(bot_config.MODEL_PLAN)")


# ---- 설정 한 줄만 바꿔서 진짜 봇 흐름 돌리기 (다른 파이썬) ----------------------------

_SCRIPT = textwrap.dedent(
    """
    import asyncio, json, re, sys
    from bot.dryrun import block_network

    with block_network() as attempts:
        import main as bot_main
        from bot import config, model_plans
        from bot.cost_guard import ensure_prices_known
        from bot.fake_llm import FakeLlm, fake_llms
        from bot.fixtures import load_all_fixture_questions
        from bot.llm_setup import ai_model_names, choose_llms
        from forecasting_tools import GeneralLlm

        real = choose_llms({"ANTHROPIC_API_KEY": "sk-test-not-real"})
        ensure_prices_known(ai_model_names(real))

        class NamedFake(FakeLlm):
            # 가짜 답을 하지만 이름은 설정이 고른 진짜 모델 이름이에요.
            def __init__(self, purpose, model):
                super().__init__(purpose)
                self.model = model

        llms = fake_llms()  # 조사 자리(검색)는 가짜 조사 글
        for purpose, llm in real.items():
            if isinstance(llm, GeneralLlm):
                llms[purpose] = NamedFake(purpose, llm.model)
        bot = bot_main.build_bot("test_questions", llms)
        bot.publish_reports_to_metaculus = False
        bot.folder_to_save_reports_to = None
        reports = asyncio.run(bot.forecast_questions(load_all_fixture_questions(), return_exceptions=True))

    calls = {}
    for purpose, llm in llms.items():
        if llm.calls:
            calls.setdefault(llm.model, {})[purpose] = llm.calls
    labels = []
    failures = []
    for report in reports:
        if isinstance(report, BaseException):
            failures.append(repr(report))
        else:
            labels += re.findall(r"\\(model: ([^)]+)\\)", report.explanation)
    print("RESULT " + json.dumps({
        "plan": config.MODEL_PLAN,
        "slots": {p: getattr(l, "model", l) for p, l in real.items()},
        "calls": calls,
        "labels": labels,
        "failures": failures,
        "network": list(attempts),
        "line": model_plans.describe_plan(config.MODEL_PLAN),
    }, ensure_ascii=False))
    """
)


def _copy_repo(tmp_path: Path) -> Path:
    copy = tmp_path / "repo"
    shutil.copytree(
        ROOT,
        copy,
        ignore=shutil.ignore_patterns(".git", ".venv", "__pycache__", ".pytest_cache", "*.pyc"),
    )
    return copy


def _set_plan_line(copy: Path, new_line: str) -> None:
    """복사본의 bot/config.py에서 MODEL_PLAN 한 줄만 바꿔요. 다른 줄은 그대로인지 확인해요."""
    path = copy / "bot" / "config.py"
    before = path.read_text(encoding="utf-8").splitlines()
    after = [new_line if line == PLAN_LINE else line for line in before]
    changed = [i for i, (a, b) in enumerate(zip(before, after)) if a != b]
    assert len(before) == len(after) and len(changed) == (0 if new_line == PLAN_LINE else 1)
    path.write_text("\n".join(after) + "\n", encoding="utf-8")


def _run_python(copy: Path, code: str) -> subprocess.CompletedProcess:
    env = {k: v for k, v in os.environ.items() if k not in ("ANTHROPIC_API_KEY", "OPENROUTER_API_KEY", "PYTHONPATH")}
    env["LITELLM_LOCAL_MODEL_COST_MAP"] = "True"
    return subprocess.run(
        [sys.executable, "-c", code],
        cwd=copy,
        env=env,
        capture_output=True,
        text=True,
        timeout=300,
    )


def _result(proc: subprocess.CompletedProcess) -> dict:
    lines = [line for line in proc.stdout.splitlines() if line.startswith("RESULT ")]
    assert proc.returncode == 0 and len(lines) == 1, proc.stdout[-3000:] + proc.stderr[-3000:]
    return json.loads(lines[0][len("RESULT "):])


@pytest.mark.parametrize("plan", ["economy", "premium", "standard"])
def test_changing_only_the_config_line_switches_models_in_a_real_bot_run(tmp_path, plan):
    copy = _copy_repo(tmp_path)
    _set_plan_line(copy, f'MODEL_PLAN = "{plan}"')
    result = _result(_run_python(copy, _SCRIPT))
    expected = EXPECTED_SLOTS[plan]

    assert result["plan"] == plan
    assert result["failures"] == [] and result["network"] == []
    # ① 모델 고르기: 자리마다 묶음의 모델
    assert {p: m for p, m in result["slots"].items() if p != "researcher"} == expected
    assert result["slots"]["researcher"] == "keenable"
    # ② 진짜 봇 흐름에서 실제로 불린 모델: 예측(default)·기준 확률은 묶음의 큰 모델, 답 해석·요약·검색어는 도우미
    calls = result["calls"]
    assert calls[expected["default"]]["default"] == 4 * config.PREDICTIONS_PER_RESEARCH_REPORT
    assert calls[expected["base_rate"]]["base_rate"] == 4
    assert calls[expected["parser"]]["parser"] >= 4 * config.PREDICTIONS_PER_RESEARCH_REPORT
    assert calls[expected["summarizer"]]["summarizer"] >= 4
    called_models = set(calls) - {"dryrun/fake-researcher"}
    assert called_models == {expected["default"], expected["parser"]}
    # ③ 공개 댓글 이름표(F032): 문제 4개 × (예측 줄 5 + 추론 제목 5) 모두 묶음의 예측 모델
    assert len(result["labels"]) == 4 * 2 * config.PREDICTIONS_PER_RESEARCH_REPORT
    assert set(result["labels"]) == {expected["default"]}
    # ④ 로그 한 줄
    assert result["line"].startswith(LINE_MARK + plan)
    assert f"예측 {expected['default']} ×5" in result["line"]


def test_typo_in_plan_name_stops_with_clear_message(tmp_path):
    copy = _copy_repo(tmp_path)
    _set_plan_line(copy, 'MODEL_PLAN = "cheap"')
    proc = _run_python(copy, "import bot.config")
    assert proc.returncode != 0
    assert "MODEL_PLAN" in proc.stderr and "cheap" in proc.stderr
    assert "economy" in proc.stderr and "standard" in proc.stderr and "premium" in proc.stderr


def test_question_count_survives_float_error():
    """0.3 / 0.1 = 2.9999999999999996 (소수 오차). 문제 수는 3이어야 해요."""
    assert 0.3 / 0.1 < 3
    assert mp._count(0.3, 0.1) == 3
    assert mp._count(1.0, 0.32) == 3
    assert mp._count(1.0, 0.34) == 2
