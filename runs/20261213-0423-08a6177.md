# 시험 실행 결과

- 실행 시작: 2026-12-13 13:20 KST (2026-12-13 04:20 UTC)
- 요약 작성: 2026-12-13 13:23 KST (2026-12-13 04:23 UTC)
- 커밋: 08a617724d11097e3dea1fec38be9b57e9639fa7
- 커밋 메시지: F027 통과: 조사 뒤·예측 전에 기준 확률 단계를 넣음. 설계서 4장 조사는 기준 확률(비슷한 과거 사례 빈도)을 찾으라는데 묻는 곳이 없어 예측 AI가 이번 일 사정부터 봤기 때문. 기준 확률 AI(base_rate, Claude면 Sonnet)가 문제 덩어리·남은 기간·아직 안 끝났음·조사 글을 보고 네 칸(Reference class / Past cases / Base rate / Why it may not fit)을 씀, Base rate는 유형별(예/아니오 퍼센트, 객관식 선택지별, 숫자 보통 범위, 날짜 보통 기간, 못 찾으면 unknown), 오늘 전 사례만·기억은 from memory. 코드가 네 칸·퍼센트·2,500글자를 검사해 어기면 한 번 더 묻고 끝내 어기면 '기준 확률 없음'만 붙이고 예측은 계속(bot/base_rate.py). 조사 글 끝 'BASE RATE STEP' 칸으로 예측 5번이 읽고, 요약은 칸을 떼고, 댓글은 조사 칸 끝 '### Base rate (outside view)'에 그대로, 채점이면 검색 AI 막기, 로그 '📚 기준 확률' 한 줄. 새 시험 63개(연결 없으면 봇 시험 7개 실패), 건식 4문제 모두 칸 채움, 따로 만든 점검 예측 부탁 글 20개 모두 채움·틀린 복사본 10가지 잡음, 문제당 호출 17→18번, 비용 약 +0.017달러(추정), 시험 1480개 통과. 실제 Sonnet이 네 칸 모양을 지키는지 보려고 [test]
- 결과: success
- 걸린 시간(초): 141
- 없는 키: 없음

## 결과 요약

- 한 줄 판정: 예측 3건 제출, 실패 0건
- 성공한 예측: 3건 (시험 구역에 제출함)
- 실패한 문제: 0건
- 작은 오류가 붙은 예측: 0건
- 이번 실행 AI 비용: $0.9613
- 비용 상한으로 건너뛴 문제: 6개

## 검색 (F025)

- 한 줄 판정: 검색 결과 140개 (검색한 문제 3개, 검색어 14개, 결과 0개인 검색어 0개)

- https://www.metaculus.com/questions/46224 · 검색어 5개 · 결과 50개 (10·10·10·10·10)
- https://www.metaculus.com/questions/46223 · 검색어 5개 · 결과 50개 (10·10·10·10·10)
- https://www.metaculus.com/questions/45517 · 검색어 4개 · 결과 40개 (10·10·10·10)

## 해설 댓글 (F095)

- 한 줄 판정: 해설 댓글 3개 · 차례 맞음 3개 · 상한 넘음 0개 · 'Failed to get first rationale' 0번 · 가장 긴 댓글 21,372글자 (상한 50,000)

- https://www.metaculus.com/questions/46224 · 21,372글자 (상한 50,000) · 차례 맞음 · 예측 추론 5개 · 조사 칸: 검색어 5개·출처 25/25개
- https://www.metaculus.com/questions/46223 · 18,956글자 (상한 50,000) · 차례 맞음 · 예측 추론 5개 · 조사 칸: 검색어 5개·출처 25/25개
- https://www.metaculus.com/questions/45517 · 18,980글자 (상한 50,000) · 차례 맞음 · 예측 추론 5개 · 조사 칸: 검색어 4개·출처 28/28개

## 문제별 요약 (예측 3줄, 실패 0줄, 건너뜀 6줄)

- 맞춰 보기 (위 결과 요약과): 예측 3줄 = 3건, 실패 0줄 = 0건, 건너뜀 6줄 = 6개 → 맞음

| 번호 | 유형 | 상태 | 최종 예측 | 비용 | 제목 |
| --- | --- | --- | --- | --- | --- |
| [46224](https://www.metaculus.com/questions/46224/) | 숫자 | 제출함 | 10%=7.75e+06, 20%=7.914e+06, 40%=8.05e+06, 60%=8.14e+06, 80%=8.32e+06, 90%=8.464e+06 | $0.364 | What will net outlays by the US government be in millions of… |
| [46223](https://www.metaculus.com/questions/46223/) | 객관식 | 제출함 | Democratic Party 65.8%, Republican Party 33.2%, Other 1.0% | $0.276 | Which party's nominee will win the 2028 US presidential elec… |
| [45517](https://www.metaculus.com/questions/45517/) | 단계형 | 제출함 | 10%=0.178846, 20%=0.22875, 40%=0.289545, 60%=0.341154, 80%=0.421923, 90%=0.511667 | $0.322 | What will the average new forecasters per day be on this que… |
| [43327](https://www.metaculus.com/questions/43327/) | - | 건너뜀 (비용 상한) | - | - | - |
| [43325](https://www.metaculus.com/questions/43325/) | - | 건너뜀 (비용 상한) | - | - | - |
| [43324](https://www.metaculus.com/questions/43324/) | - | 건너뜀 (비용 상한) | - | - | - |
| [43323](https://www.metaculus.com/questions/43323/) | - | 건너뜀 (비용 상한) | - | - | - |
| [43322](https://www.metaculus.com/questions/43322/) | - | 건너뜀 (비용 상한) | - | - | - |
| [43321](https://www.metaculus.com/questions/43321/) | - | 건너뜀 (비용 상한) | - | - | - |

## 로그 끝부분 (최대 150줄)

```

(b) Status quo: the current trajectory points to a Democratic win. Trump's approval is about 35%, and Democrats lead the generic 2028 ballot by about 12 points in Emerson polling. Prediction markets put the Democratic Party at about 67%. Voters in the Politico poll also expect a Democrat to win. The incumbent party has held the White House in only 1 of 8 open-seat elections since 1952, the reference-class figure the base rate step supplied.

(c) Unexpected-outcome scenario: the Democrats nominate a divisive or weak candidate after a messy primary, and the economy recovers by 2028. Alternatively, an external shock helps the GOP, or Vance or Rubio runs as a fresh face distanced from Trump. Voters have swung back and forth between the parties, so a 12-point lead two years out is not decisive. "Other" could also happen if the election were not held or an independent won, but that is very unlikely.

The market's 67% looks a bit low given the polling and the base rate. Markets usually carry some Republican structural-advantage priors and long-shot bias. Polls this far out are weakly predictive, and the 2026 midterm results are not yet known to me, though the signals look strongly anti-Trump. I settle at about 68–70% for the Democrats, which sits between the market and the base rate.

Option_A: 0.69
Option_B: 0.30
Option_C: 0.01

-------------------------------------------------------------------------------------------


URL: https://www.metaculus.com/questions/45517
Errors: []
<<<<<<<<<<<<<<<<<<<< Summary >>>>>>>>>>>>>>>>>>>>>
# SUMMARY
*Question*: What will the average new forecasters per day be on this question before this question closes?
*Final Prediction*: Probability distribution:
- 10.00% chance of value below 0.178846
- 20.00% chance of value below 0.22875
- 40.00% chance of value below 0.289545
- 60.00% chance of value below 0.341154
- 80.00% chance of value below 0.421923
- 90.00% chance of value below 0.511667
*Total Cost*: $0.3218 (estimated)
*Time Spent*: 0.54 minutes
*LLMs*: `{'default': {'original_model': 'anthropic/claude-sonnet-5-5', 'allowed_tries': 2, 'model': 'anthropic/claude-sonnet-5-5', 'temperature': 0.3, 'timeout': 120}, 'researcher': 'keenable', 'summarizer': {'original_model': 'anthropic/claude-haiku-5-5', 'allowed_tries': 2, 'model': 'anthropic/claude-haiku-5-5', 'temperature': 0.3, 'timeout': 120}, 'parser': {'original_model': 'anthropic/claude-haiku-5-5', 'allowed_tries': 2, 'model': 'anthropic/claude-haiku-5-5', 'temperature': 0.3, 'timeout': 120}, 'query_writer': {'original_model': 'anthropic/claude-haiku-5-5', 'allowed_tries': 2, 'model': 'anthropic/claude-haiku-5-5', 'temperature': 0.3, 'timeout': 120}, 'base_rate': {'original_model': 'anthropic/claude-sonnet-5-5', 'allowed_tries': 2, 'model': 'anthropic/claude-sonnet-5-5', 'temperature': 0.3, 'timeout': 120}}`
*Bot Name*: FallTemplateBot2026

## Report 1 Summary
### Forecasts
*Forecaster 1*: Probability distribution:
- 10.00% chance of value below 0.18
- 20.00% chance of value below 0.23
- 40.00% chance of value below 0.29
- 60.00% chance of value below 0.34
- 80.00% chance of value below 0.42
- 90.00% chance of value below 0.51
*Forecaster 2*: Probability distribution:
- 10.00% chance of value below 0.2
- 20.00% chance of value below 0.25
- 40.00% chance of value below 0.31
- 60.00% chance of value below 0.36
- 80.00% chance of value below 0.44
- 90.00% chance of value below 0.54
*Forecaster 3*: Probability distribution:
- 10.00% chance of value below 0.17
- 20.00% chance of value below 0.22
- 40.00% chance of value below 0.28
- 60.00% chance of value below 0.33
- 80.00% chance of value below 0.41
- 90.00% chance of value below 0.5
*Forecaster 4*: Probability distribution:
- 10.00% chance of value below 0.17
- 20.00% chance of value below 0.22
- 40.00% chance of value below 0.28
- 60.00% chance of value below 0.34
- 80.00% chance of value below 0.43
- 90.00% chance of value below 0.53
*Forecaster 5*: Probability distribution:
- 10.00% chance of value below 0.18
- 20.00% chance of value below 0.23
- 40.00% chance of value below 0.29
- 60.00% chance of value below 0.34
- 80.00% chance of value below 0.41
- 90.00% chance of value below 0.49

### Research Summary
- [2026-12-04] Metaculus launched Autocast, an AI forecasting tool that uses several leading AI models to answer plain-English questions. (https://mlq.ai/news/new-metaculus-ai-forecaster-puts-odds-of-a-major-us-cyberattack-at-54)
- [2026-12-04] Metaculus opened Autocast to the public on December 2, assigning a 54% chance of a severe US cyberattack by 2031. (https://chipdispatch.com/articles/metaculus-autocast-assigns-54-odds-of-major-us-cyberattack)
- [2026-12-03] Metaculus released Autocast, an AI forecasting agent that generates predictions on arbitrary questions by querying frontier models. (https://ascii.co.uk/news/article/news-20261203-6341161c/metaculus-launches-autocast-ai-forecasting-agent-for-public-)
- [2026-12-02] Metaculus announced Autocast, its AI forecasting agent, which refines plain-English questions into resolvable ones and produces forecasts with reasoning and sources. (https://x.com/metaculus/status/2128181328344396280)
- [2026-09-18] The Summer 2026 Metaculus Cup concluded with 885 forecasters making 88,558 forecasts on 58 questions. (https://metaculus.com/notebooks/45734/announcing-the-metaculus-cup-summer-2026-winners)
- [2026-05-01] Metaculus announced the Summer 2026 FutureEval Bot Tournament, a bot-only competition to benchmark AI forecasting. (https://metaculus.com/notebooks/43340/summer-futureeval-announcement)
- [2026-03-24] Forbes reported that newer forecasting platforms rejecting gambling are treating prediction as a test of reasoning and calibration, though high-volume platforms like Polymarket and Kalshi attract more attention. (https://forbes.com/sites/charliefink/2026/03/24/ai-turns-polls-prediction-markets-into-a-new-battleground?ss=ai)
- [2026-03-04] Oddsreference describes Metaculus as a reputation-based forecasting platform with over 20,000 forecasters that operates without real-money trading. (https://oddsreference.com/predictions/platforms/metaculus)
- [2026-02-18] Metaculus launched FutureEval, a benchmark comparing how accurately AI models predict real-world events against elite human forecasters. (https://metaculus.com/notebooks/42225/futureeval-measures-the-forecasting-accuracy-of-ai)
- [2026-01-07] The Metaculus Cup Spring 2026 launched, releasing a few questions each week on current events and forecasting challenges. (https://metaculus.com/notebooks/41477/spring-2026-cup-announcement)
- [2025-05-11] A Reddit post said a Metaculus tournament brought in about 3-4k new users, many of them university students. (https://reddit.com/r/singularity/comments/1kkaxry/metaculus_agi_prediction_up_by_4_years_now_2034)
- [fetched 2026-12-06] The Metaculus bot testing area page lists a current estimate of 0.352 forecasters for this question. (https://metaculus.com/tournament/bot-testing-area)


<<<<<<<<<<<<<<<<<<<< First Rationale >>>>>>>>>>>>>>>>>>>>>
## R1: Forecaster 1 Reasoning
**(a) Time left:** The question closes in 632 days, on 2028-09-05, and resolves a day later. It is open for 730 days in total.

**(b) Outcome if nothing changed:** The community estimates on the visible versions are 0.327 and 0.352. That implies about 240–257 forecasters by close. These are community predictions, not actual counts.

**(c) Outcome if the current trend continued:** The Summer 2026 version ended near 156 forecasters, which is about 0.21 per day over 730 days. The Fall FutureEval bot tournament runs until January 2027 and probably brings in more bots, so I expect a final count of roughly 200–300. That gives about 0.27–0.41 per day. After the tournament ends, new forecasters should arrive only slowly.

**(d) Expectations of experts and markets:** The community estimate is about 0.33–0.35. The question creator bounds the answer between 0.1 and 0.8. The base-rate step centers it at 0.25–0.35.

**(e) Unexpected low outcome:** The bot tournament draws fewer bots than expected, and almost nobody finds the question afterward. The count stalls near 100, giving about 0.14 per day. Another route is a platform change that prunes or reclassifies forecaster counts.

**(f) Unexpected high outcome:** A new bot contest, an Autocast-driven promotion, or a wave of sign-ups from a large tournament pushes the count above 500. That gives about 0.7 per day or more.

Probability below 0.1 forecasters: 1%
Percentile 1: 0.09
Percentile 5: 0.14
Percentile 10: 0.18
Percentile 20: 0.23
Percentile 40: 0.29
Percentile 60: 0.34
Percentile 80: 0.42
Percentile 90: 0.51
Percentile 95: 0.6
Percentile 99: 0.85
Probability above 0.8 forecasters: 1.5%

-------------------------------------------------------------------------------------------

Bot: FallTemplateBot2026
✅ URL: https://www.metaculus.com/questions/46224 | Minor Errors: 0
✅ URL: https://www.metaculus.com/questions/46223 | Minor Errors: 0
✅ URL: https://www.metaculus.com/questions/45517 | Minor Errors: 0

Stats for passing reports:
Total cost estimated: $0.96125
Average cost per question: $0.32042
Average time spent per question: 0.5747 minutes
Note: LLM costs are calculated via litellm, and models or search tools not supported by litellm will not be tracked. See what is supported here: https://models.litellm.ai/. 
----------------------------------------------------------------------------------------------------



🤖  Running mode=test_questions, publish=yes


================================================================================
🎉  Bot submitted 3 forecast(s).

  ✅ https://www.metaculus.com/questions/46224
  ✅ https://www.metaculus.com/questions/46223
  ✅ https://www.metaculus.com/questions/45517

  Tournament: https://www.metaculus.com/tournament/bot-testing-area/
================================================================================

================================================================================
💰 이번 실행 AI 비용: $0.9613 (한 번 상한 $1.00, 한 달 목표 $60)
⏭️  비용 상한으로 건너뛴 문제 6개:
  - https://www.metaculus.com/questions/43327
  - https://www.metaculus.com/questions/43325
  - https://www.metaculus.com/questions/43324
  - https://www.metaculus.com/questions/43323
  - https://www.metaculus.com/questions/43322
  - https://www.metaculus.com/questions/43321
================================================================================
```
