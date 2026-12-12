# 시험 실행 결과

- 실행 시작: 2026-12-12 13:05 KST (2026-12-12 04:05 UTC)
- 요약 작성: 2026-12-12 13:07 KST (2026-12-12 04:07 UTC)
- 커밋: 92ce9eeca25d9ecde99cf1a00373f167d31cc24e
- 커밋 메시지: F094 진행: 예측 부탁 글에 넣는 조사 글에 길이 상한 15,000글자(bot/config.py RESEARCH_MAX_CHARS). 검색 원문(문제당 58,000~116,000글자)이 예측 5번에 그대로 들어가 문제당 0.57~0.98달러였기 때문. 상한 안이면 글 그대로, 넘으면 제목·주소는 두고 결과 설명을 같은 길이까지만(짧은 것은 그대로, 낱말 사이에서 자르고 '…'), 300글자보다 짧아져야 하면 검색어마다 낮은 순위부터 뺌, 1위는 늘 남김(bot/research_budget.py, search_each가 Keenable 결과 목록을 받아 맞춤, 로그 '📏 조사 글 길이' 한 줄). 시험 30개(먼저 실패 확인, 손 계산 예시 5개), 진짜 봇 끝까지 5×10×5,000글자에 부탁 글 20개 모두 상한 이하·짧은 결과는 전과 같음, 고장 23가지 모두 잡음, 실제 6문제 다시 틀기를 따로 만든 점검으로 확인(틀린 복사본 9가지 모두 잡음, 고치기 전 코드는 6문제 모두 실패), 예상 문제당 0.20~0.31달러(추정), 파이썬 3.11 같음, 시험 1210개 통과. 판정은 다음 세션 [test]
- 결과: success
- 걸린 시간(초): 123
- 없는 키: 없음

## 결과 요약

- 한 줄 판정: 예측 3건 제출, 실패 0건
- 성공한 예측: 3건 (시험 구역에 제출함)
- 실패한 문제: 0건
- 작은 오류가 붙은 예측: 0건
- 이번 실행 AI 비용: $0.7664
- 비용 상한으로 건너뛴 문제: 6개

## 검색 (F025)

- 한 줄 판정: 검색 결과 140개 (검색한 문제 3개, 검색어 14개, 결과 0개인 검색어 0개)

- https://www.metaculus.com/questions/46224 · 검색어 5개 · 결과 50개 (10·10·10·10·10)
- https://www.metaculus.com/questions/46223 · 검색어 5개 · 결과 50개 (10·10·10·10·10)
- https://www.metaculus.com/questions/45517 · 검색어 4개 · 결과 40개 (10·10·10·10)

## 문제별 요약 (예측 3줄, 실패 0줄, 건너뜀 6줄)

- 맞춰 보기 (위 결과 요약과): 예측 3줄 = 3건, 실패 0줄 = 0건, 건너뜀 6줄 = 6개 → 맞음

| 번호 | 유형 | 상태 | 최종 예측 | 비용 | 제목 |
| --- | --- | --- | --- | --- | --- |
| [46224](https://www.metaculus.com/questions/46224/) | 숫자 | 제출함 | 10%=7.2231e+06, 20%=7.79524e+06, 40%=7.98755e+06, 60%=8.1322e+06, 80%=8.35272e+06, 90%=8.61203e+06 | $0.300 | What will net outlays by the US government be in millions of… |
| [46223](https://www.metaculus.com/questions/46223/) | 객관식 | 제출함 | Democratic Party 66.2%, Republican Party 32.5%, Other 1.3% | $0.216 | Which party's nominee will win the 2028 US presidential elec… |
| [45517](https://www.metaculus.com/questions/45517/) | 단계형 | 제출함 | 10%=0.095, 20%=0.095, 40%=0.141323, 60%=0.203307, 80%=0.317741, 90%=0.481324 | $0.251 | What will the average new forecasters per day be on this que… |
| [43327](https://www.metaculus.com/questions/43327/) | - | 건너뜀 (비용 상한) | - | - | - |
| [43325](https://www.metaculus.com/questions/43325/) | - | 건너뜀 (비용 상한) | - | - | - |
| [43324](https://www.metaculus.com/questions/43324/) | - | 건너뜀 (비용 상한) | - | - | - |
| [43323](https://www.metaculus.com/questions/43323/) | - | 건너뜀 (비용 상한) | - | - | - |
| [43322](https://www.metaculus.com/questions/43322/) | - | 건너뜀 (비용 상한) | - | - | - |
| [43321](https://www.metaculus.com/questions/43321/) | - | 건너뜀 (비용 상한) | - | - | - |

## 로그 끝부분 (최대 150줄)

```



<<<<<<<<<<<<<<<<<<<< First Rationale >>>>>>>>>>>>>>>>>>>>>
Failed to get first rationale: The indexes for the sections are probably off. Target section title should contain the word 'forecast'
-------------------------------------------------------------------------------------------


URL: https://www.metaculus.com/questions/45517
Errors: []
<<<<<<<<<<<<<<<<<<<< Summary >>>>>>>>>>>>>>>>>>>>>
# SUMMARY
*Question*: What will the average new forecasters per day be on this question before this question closes?
*Final Prediction*: Probability distribution:
- 10.00% chance of value below 0.095
- 20.00% chance of value below 0.095
- 40.00% chance of value below 0.141323
- 60.00% chance of value below 0.203307
- 80.00% chance of value below 0.317741
- 90.00% chance of value below 0.481324

*Total Cost*: $0.2508 (estimated)
*Time Spent*: 0.42 minutes
*LLMs*: `{'default': {'original_model': 'anthropic/claude-sonnet-5-5', 'allowed_tries': 2, 'model': 'anthropic/claude-sonnet-5-5', 'temperature': 0.3, 'timeout': 120}, 'researcher': 'keenable', 'summarizer': {'original_model': 'anthropic/claude-haiku-5-5', 'allowed_tries': 2, 'model': 'anthropic/claude-haiku-5-5', 'temperature': 0.3, 'timeout': 120}, 'parser': {'original_model': 'anthropic/claude-haiku-5-5', 'allowed_tries': 2, 'model': 'anthropic/claude-haiku-5-5', 'temperature': 0.3, 'timeout': 120}, 'query_writer': {'original_model': 'anthropic/claude-haiku-5-5', 'allowed_tries': 2, 'model': 'anthropic/claude-haiku-5-5', 'temperature': 0.3, 'timeout': 120}}`
*Bot Name*: FallTemplateBot2026


## Report 1 Summary
### Forecasts
*Forecaster 1*: Probability distribution:
- 10.00% chance of value below 0.03
- 20.00% chance of value below 0.05
- 40.00% chance of value below 0.08
- 60.00% chance of value below 0.12
- 80.00% chance of value below 0.2
- 90.00% chance of value below 0.32

*Forecaster 2*: Probability distribution:
- 10.00% chance of value below 0.06
- 20.00% chance of value below 0.09
- 40.00% chance of value below 0.15
- 60.00% chance of value below 0.21
- 80.00% chance of value below 0.34
- 90.00% chance of value below 0.52

*Forecaster 3*: Probability distribution:
- 10.00% chance of value below 0.06
- 20.00% chance of value below 0.09
- 40.00% chance of value below 0.14
- 60.00% chance of value below 0.2
- 80.00% chance of value below 0.31
- 90.00% chance of value below 0.45

*Forecaster 4*: Probability distribution:
- 10.00% chance of value below 0.05
- 20.00% chance of value below 0.08
- 40.00% chance of value below 0.12
- 60.00% chance of value below 0.16
- 80.00% chance of value below 0.25
- 90.00% chance of value below 0.38

*Forecaster 5*: Probability distribution:
- 10.00% chance of value below 0.06
- 20.00% chance of value below 0.1
- 40.00% chance of value below 0.17
- 60.00% chance of value below 0.25
- 80.00% chance of value below 0.4
- 90.00% chance of value below 0.6



### Research Summary
The research does not report daily new-forecaster counts for this question. Its closest data points are aggregate Metaculus participation figures. The State of Metaculus notes that the ACX 2025 tournament became its fastest-growing series ever, with over 3,000 forecasters, double the prior year's turnout. A Reddit post says a Bridgewater x Metaculus tournament brought about 3-4k new users, many of them university students, who often forecast on a popular AGI question. The Summer 2026 Metaculus Cup drew 885 forecasters who made 88,558 forecasts across 58 questions. An oddsreference profile describes a community of over 20,000 forecasters, and Metaculus's Autocast announcement cites nearly 5 million predictions over the past decade.

Other results cover Metaculus's AI forecasting work. Metaculus launched FutureEval to benchmark AI forecasting accuracy against human forecasters, and reports say the best human and AI forecasters were close in recent seasons. Mantic reportedly beat all human forecasters in the Summer 2026 Metaculus Cup and raised $25 million in seed funding. Several Metaculus tournaments are listed with start and close dates, including the Metaculus Cup Fall 2026 (closing Jan 01 2027) and the Fall 2026 FutureEval Bot Tournament (closing Jan 06 2027), but none report forecaster sign-up rates for them.

**Sources used:**
- https://metaculus.substack.com/p/autocast-ai-forecaster
- https://metaculus.substack.com/p/for-the-second-season-running-we
- https://metaculus.com/notebooks/42225/futureeval-measures-the-forecasting-accuracy-of-ai
- https://metaculus.com/notebooks/45615/announcement-of-futureeval-fall-2026
- https://globenewswire.com/news-release/2026/02/18/3239902/0/en/metaculus-launches-futureeval-to-track-ai-forecasting-accuracy.html
- https://x.com/metaculus/status/2128181328344396280
- https://metaculus.com/notebooks/42136/introducing-futureeval-our-new-home-for-ai-forecasting
- https://metaculus.substack.com/p/radiant-map-the-predictions-ai-forecasting
- https://metaculus.com/notebooks/34747/the-state-of-metaculus
- https://metaculus.medium.com/metaculus-year-in-review-2022-c92ff9cd87a0
- https://reddit.com/r/singularity/comments/1kkaxry/metaculus_agi_prediction_up_by_4_years_now_2034
- https://forbes.com/sites/charliefink/2026/03/24/ai-turns-polls-prediction-markets-into-a-new-battleground
- https://forum.effectivealtruism.org/posts/nYDrSmBPmSteERG8n/the-state-of-metaculus
- https://oddsreference.com/predictions/platforms/metaculus
- https://metaculus.com/notebooks/45734/announcing-the-metaculus-cup-summer-2026-winners
- https://metaculus.com/notebooks/41127/register-for-the-bridgewater-x-metaculus-forecasting-contest
- https://metaculus.com/tournament/metaculus-cup-fall-2026
- https://metaculus.com/tournament/summer-futureeval-2026
- https://metaculus.com/notebooks/41477/spring-2026-cup-announcement
- https://metaculus.com/aib/2026/spring
- https://metaculus.com/tournament/metaculus-cup-summer-2026
- https://metaculus.com/tournament/fall-futureeval-2026
- https://metaculus.com/notebooks/41524/bridgewater-x-metaculus-contest-2026-welcome-qa
- https://blog.mantic.com/p/mantic-raises-25mn-to-scale-superhuman
- https://live.euronext.com/en/financial-news/ai-startup-mantic-raises-25-million-superhuman-forecasting
- https://metaculus.com/notebooks/22479/metaculus-awarded-55m-grant-to-advance-forecasting-as-a-public-good
- https://musthave.ai/mantic-ai-forecasting-25m-metaculus
- https://finance.yahoo.com/technology/ai/articles/ai-startup-mantic-raises-25-101010662.html
- https://siliconvalleyweekly.com/ai-forecasting-startup-mantic-raises-25m-in-new-funding



<<<<<<<<<<<<<<<<<<<< First Rationale >>>>>>>>>>>>>>>>>>>>>
Failed to get first rationale: The indexes for the sections are probably off. Target section title should contain the word 'forecast'
-------------------------------------------------------------------------------------------

Bot: FallTemplateBot2026
✅ URL: https://www.metaculus.com/questions/46224 | Minor Errors: 0
✅ URL: https://www.metaculus.com/questions/46223 | Minor Errors: 0
✅ URL: https://www.metaculus.com/questions/45517 | Minor Errors: 0

Stats for passing reports:
Total cost estimated: $0.76636
Average cost per question: $0.25545
Average time spent per question: 0.4611 minutes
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
💰 이번 실행 AI 비용: $0.7664 (한 번 상한 $1.00, 한 달 목표 $60)
⏭️  비용 상한으로 건너뛴 문제 6개:
  - https://www.metaculus.com/questions/43327
  - https://www.metaculus.com/questions/43325
  - https://www.metaculus.com/questions/43324
  - https://www.metaculus.com/questions/43323
  - https://www.metaculus.com/questions/43322
  - https://www.metaculus.com/questions/43321
================================================================================
```
