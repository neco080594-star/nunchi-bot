# 시험 실행 결과

- 실행 시작: 2026-12-13 10:27 KST (2026-12-13 01:27 UTC)
- 요약 작성: 2026-12-13 10:29 KST (2026-12-13 01:29 UTC)
- 커밋: abad447f8a9b2f7cc2b551e4c63226a2fb32af49
- 커밋 메시지: F026 통과: 검색 결과마다 날짜 줄을 넣고 조사 요약을 '[날짜] 소식 (주소)' 항목으로 받음. Keenable은 결과마다 발행·가져온 날짜를 주는데 템플릿 글 모양이 버려서 예측 AI가 석 달 전 기사와 어제 기사를 구별 못 했고 요약도 날짜 없는 문단이었기 때문. 날짜 줄 'Published: 2026-10-28 (46 days before today)'(발행 없으면 page fetched, 없으면 no date, 며칠 전은 부탁 글 오늘·채점이면 기준 날짜, bot/result_dates.py), 요약은 항목마다 날짜·주소·날짜-주소 맞음을 코드가 검사해 어기면 한 번 더 묻고 끝내 어기면 코드가 만든 날짜 목록(bot/dated_summary.py), 댓글 출처 줄 앞 날짜, 로그 '🗓️ 조사 요약 날짜' 한 줄. 상한 15,000은 그대로라 실제 결과 50개 기준 설명 최대 373→311글자. 새 시험 86개, 고장 39가지 모두 잡음, 진짜 Keenable 결과 82개 모두 날짜 줄, 따로 만든 점검 통과(틀린 복사본 12가지 잡음), 파이썬 3.11 같음, 시험 1417개 통과. 실제 Haiku가 날짜 규칙을 따르는지 보려고 [test]
- 결과: success
- 걸린 시간(초): 112
- 없는 키: 없음

## 결과 요약

- 한 줄 판정: 예측 3건 제출, 실패 0건
- 성공한 예측: 3건 (시험 구역에 제출함)
- 실패한 문제: 0건
- 작은 오류가 붙은 예측: 0건
- 이번 실행 AI 비용: $0.7710
- 비용 상한으로 건너뛴 문제: 6개

## 검색 (F025)

- 한 줄 판정: 검색 결과 140개 (검색한 문제 3개, 검색어 14개, 결과 0개인 검색어 0개)

- https://www.metaculus.com/questions/46224 · 검색어 5개 · 결과 50개 (10·10·10·10·10)
- https://www.metaculus.com/questions/46223 · 검색어 5개 · 결과 50개 (10·10·10·10·10)
- https://www.metaculus.com/questions/45517 · 검색어 4개 · 결과 40개 (10·10·10·10)

## 해설 댓글 (F095)

- 한 줄 판정: 해설 댓글 3개 · 차례 맞음 3개 · 상한 넘음 0개 · 'Failed to get first rationale' 0번 · 가장 긴 댓글 20,830글자 (상한 50,000)

- https://www.metaculus.com/questions/46224 · 20,830글자 (상한 50,000) · 차례 맞음 · 예측 추론 5개 · 조사 칸: 검색어 5개·출처 25/25개
- https://www.metaculus.com/questions/46223 · 17,200글자 (상한 50,000) · 차례 맞음 · 예측 추론 5개 · 조사 칸: 검색어 5개·출처 25/25개
- https://www.metaculus.com/questions/45517 · 18,311글자 (상한 50,000) · 차례 맞음 · 예측 추론 5개 · 조사 칸: 검색어 4개·출처 28/28개

## 문제별 요약 (예측 3줄, 실패 0줄, 건너뜀 6줄)

- 맞춰 보기 (위 결과 요약과): 예측 3줄 = 3건, 실패 0줄 = 0건, 건너뜀 6줄 = 6개 → 맞음

| 번호 | 유형 | 상태 | 최종 예측 | 비용 | 제목 |
| --- | --- | --- | --- | --- | --- |
| [46224](https://www.metaculus.com/questions/46224/) | 숫자 | 제출함 | 10%=7.69818e+06, 20%=7.87517e+06, 40%=8.02805e+06, 60%=8.15186e+06, 80%=8.32e+06, 90%=8.485e+06 | $0.271 | What will net outlays by the US government be in millions of… |
| [46223](https://www.metaculus.com/questions/46223/) | 객관식 | 제출함 | Democratic Party 60.2%, Republican Party 38.3%, Other 1.5% | $0.218 | Which party's nominee will win the 2028 US presidential elec… |
| [45517](https://www.metaculus.com/questions/45517/) | 단계형 | 제출함 | 10%=0.095, 20%=0.108478, 40%=0.15, 60%=0.191667, 80%=0.271923, 90%=0.362097 | $0.281 | What will the average new forecasters per day be on this que… |
| [43327](https://www.metaculus.com/questions/43327/) | - | 건너뜀 (비용 상한) | - | - | - |
| [43325](https://www.metaculus.com/questions/43325/) | - | 건너뜀 (비용 상한) | - | - | - |
| [43324](https://www.metaculus.com/questions/43324/) | - | 건너뜀 (비용 상한) | - | - | - |
| [43323](https://www.metaculus.com/questions/43323/) | - | 건너뜀 (비용 상한) | - | - | - |
| [43322](https://www.metaculus.com/questions/43322/) | - | 건너뜀 (비용 상한) | - | - | - |
| [43321](https://www.metaculus.com/questions/43321/) | - | 건너뜀 (비용 상한) | - | - | - |

## 로그 끝부분 (최대 150줄)

```
(a) Time left: about 694 days until forecasting closes (2028-11-06), and about 696 days until scheduled resolution. The outcome should be known on or shortly after Election Day, November 7, 2028.

(b) Status quo: the Republican Party currently holds the White House, so the literal status quo is a Republican win. But the political environment has shifted toward Democrats. Republicans lost both chambers in the 2026 midterms. Trump's approval is at record lows of roughly 32–35%. Generic 2028 polls show Democrats leading by double digits in some surveys. Most Americans expect a Democrat to win. Forecast models give Democrats about 66–70%.

(c) Unexpected-outcome scenario: Democrats nominate a polarizing candidate, or the economy recovers and a Rubio-style Republican runs as a fresh face. Voters then treat the race as a referendum on the Democratic nominee, and Republicans win narrowly in the Electoral College. A different upset would be a major crisis, such as a disrupted election or an independent winning, which would resolve as Other. That is very unlikely.

Reasoning: the incumbent party usually faces a penalty after a deeply unpopular president. Two years is a long time, though, and early polls are weak predictors. Markets would probably price Democrats around 55–60%. Historically, parties rarely hold the White House for three consecutive terms, which favors Democrats. I weigh the early polling and the three-term fatigue pattern against the large uncertainty, and settle on Democrats at about 62%.

Option_A: 0.62
Option_B: 0.372
Option_C: 0.008

-------------------------------------------------------------------------------------------


URL: https://www.metaculus.com/questions/45517
Errors: []
<<<<<<<<<<<<<<<<<<<< Summary >>>>>>>>>>>>>>>>>>>>>
# SUMMARY
*Question*: What will the average new forecasters per day be on this question before this question closes?
*Final Prediction*: Probability distribution:
- 10.00% chance of value below 0.095
- 20.00% chance of value below 0.108478
- 40.00% chance of value below 0.15
- 60.00% chance of value below 0.191667
- 80.00% chance of value below 0.271923
- 90.00% chance of value below 0.362097
*Total Cost*: $0.2811 (estimated)
*Time Spent*: 0.43 minutes
*LLMs*: `{'default': {'original_model': 'anthropic/claude-sonnet-5-5', 'allowed_tries': 2, 'model': 'anthropic/claude-sonnet-5-5', 'temperature': 0.3, 'timeout': 120}, 'researcher': 'keenable', 'summarizer': {'original_model': 'anthropic/claude-haiku-5-5', 'allowed_tries': 2, 'model': 'anthropic/claude-haiku-5-5', 'temperature': 0.3, 'timeout': 120}, 'parser': {'original_model': 'anthropic/claude-haiku-5-5', 'allowed_tries': 2, 'model': 'anthropic/claude-haiku-5-5', 'temperature': 0.3, 'timeout': 120}, 'query_writer': {'original_model': 'anthropic/claude-haiku-5-5', 'allowed_tries': 2, 'model': 'anthropic/claude-haiku-5-5', 'temperature': 0.3, 'timeout': 120}}`
*Bot Name*: FallTemplateBot2026

## Report 1 Summary
### Forecasts
*Forecaster 1*: Probability distribution:
- 10.00% chance of value below 0.105
- 20.00% chance of value below 0.145
- 40.00% chance of value below 0.21
- 60.00% chance of value below 0.27
- 80.00% chance of value below 0.37
- 90.00% chance of value below 0.48
*Forecaster 2*: Probability distribution:
- 10.00% chance of value below 0.07
- 20.00% chance of value below 0.09
- 40.00% chance of value below 0.13
- 60.00% chance of value below 0.17
- 80.00% chance of value below 0.25
- 90.00% chance of value below 0.35
*Forecaster 3*: Probability distribution:
- 10.00% chance of value below 0.08
- 20.00% chance of value below 0.11
- 40.00% chance of value below 0.15
- 60.00% chance of value below 0.19
- 80.00% chance of value below 0.27
- 90.00% chance of value below 0.36
*Forecaster 4*: Probability distribution:
- 10.00% chance of value below 0.09
- 20.00% chance of value below 0.125
- 40.00% chance of value below 0.185
- 60.00% chance of value below 0.25
- 80.00% chance of value below 0.36
- 90.00% chance of value below 0.48
*Forecaster 5*: Probability distribution:
- 10.00% chance of value below 0.06
- 20.00% chance of value below 0.083
- 40.00% chance of value below 0.115
- 60.00% chance of value below 0.155
- 80.00% chance of value below 0.24
- 90.00% chance of value below 0.35

### Research Summary
- [2026-12-10] Metaculus reported that its best human Pro Forecasters beat the best AI bots by 0.26 points per question in the FutureEval Summer 2026 results, after the gap had shrunk from 20 points in mid-2025. (https://metaculus.substack.com/p/for-the-second-season-running-we)
- [2026-12-03] JetBrains reported that its AI Outlook forecasting challenge on Metaculus drew forecasts from contributors who also completed a research questionnaire, and named tdeeno as first place with 529 points. (https://blog.jetbrains.com/research/2026/12/forecasting-ai-swe)
- [2026-12-02] Metaculus introduced Autocast, its AI forecasting agent, to the public, noting that nearly 5 million predictions had been made on its platform over the last decade. (https://metaculus.substack.com/p/autocast-ai-forecaster)
- [2026-10-13] Metaculus opened early access to Autocast, offering 5 free forecasts on signup. (https://metaculus.com/notebooks/46097/autocast-early-access)
- [2026-09-14] Metaculus announced the Fall 2026 FutureEval Bot Tournament, which pits baseline LLMs, custom bots, and human forecasters against each other. (https://fm-prod.effectivealtruism.org/posts/hrJrsgMCwsdBuAqgQ/announcing-fall-2026-futureeval-bot-tournament)
- [2026-07-08] Metaculus launched the 26Q3 Market Pulse Challenge, with a $7,500 prize pool and 12 question groups, with the first round ending July 13. (https://metaculus.com/notebooks/44533/the-market-pulse-challenge-26q3-is-live)
- [2026-05-02] Metaculus announced the Summer 2026 FutureEval Bot Tournament, part of its broader benchmark of AI forecasting accuracy. (https://lesswrong.com/posts/E7wxQnBvYxgB3rTTk/announcing-metaculus-summer-2026-futureeval-bot-tournament)
- [2026-03-24] Forbes reported that high-volume platforms like Polymarket and Kalshi have overshadowed newer forecasting platforms that reject gambling. (https://forbes.com/sites/charliefink/2026/03/24/ai-turns-polls-prediction-markets-into-a-new-battleground)
- [2026-03-04] An oddsreference profile described Metaculus as a community of over 20,000 forecasters submitting probability estimates on structured questions. (https://oddsreference.com/predictions/platforms/metaculus)
- [2026-02-18] Metaculus launched FutureEval, a benchmark that tracks how AI models perform at predicting real-world events against elite human forecasters. (https://globenewswire.com/news-release/2026/02/18/3239902/0/en/metaculus-launches-futureeval-to-track-ai-forecasting-accuracy.html)
- [fetched 2026-12-04] Metaculus's Summer 2026 Cup had 885 forecasters make 88,558 forecasts on 58 questions. (https://metaculus.com/questions/45734)


<<<<<<<<<<<<<<<<<<<< First Rationale >>>>>>>>>>>>>>>>>>>>>
## R1: Forecaster 1 Reasoning
**(a) Time left:** The question closes in 632 days (2028-09-05), and resolution follows one day later. The outcome is not known until then.

**(b) Outcome if nothing changed:** The result is the number of forecasters on the close date divided by about 730 days open. If the forecaster count stayed at its current level, which I can't see, the value would be small. A count of 100 to 200 gives about 0.14 to 0.27.

**(c) Outcome if the current trend continued:** This looks like a "meta" question aimed at bots. Many bots forecast soon after a question opens, and later additions come slowly. The count probably ends at roughly 100 to 300. That gives about 0.14 to 0.41 per day, with a central guess near 180 forecasters, or about 0.25.

**(d) Expectations of experts and markets:** There are no markets for this. The question creator's range is 0.1 to 0.8, which implies 73 to 584 forecasters. Metaculus activity is growing: the Summer 2026 Cup drew 885 forecasters, and the FutureEval bot tournaments run each season. But a niche question like this draws only a small fraction of that.

**(e) Low scenario:** Bots and humans mostly ignore the question after the first weeks. Bot tournaments move on to new questions, and the count ends below 70, which gives under 0.1.

**(f) High scenario:** The question is added to a bot-tournament benchmark or a bot template. Hundreds of bots forecast it across successive seasons, and the count passes 600, which gives over 0.8.

Probability below 0.1 forecasters: 7%
Percentile 1: 0.05
Percentile 5: 0.08
Percentile 10: 0.105
Percentile 20: 0.145
Percentile 40: 0.21
Percentile 60: 0.27
Percentile 80: 0.37
Percentile 90: 0.48
Percentile 95: 0.6
Percentile 99: 0.9
Probability above 0.8 forecasters: 2%

-------------------------------------------------------------------------------------------

Bot: FallTemplateBot2026
✅ URL: https://www.metaculus.com/questions/46224 | Minor Errors: 0
✅ URL: https://www.metaculus.com/questions/46223 | Minor Errors: 0
✅ URL: https://www.metaculus.com/questions/45517 | Minor Errors: 0

Stats for passing reports:
Total cost estimated: $0.77103
Average cost per question: $0.25701
Average time spent per question: 0.4172 minutes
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
💰 이번 실행 AI 비용: $0.7710 (한 번 상한 $1.00, 한 달 목표 $60)
⏭️  비용 상한으로 건너뛴 문제 6개:
  - https://www.metaculus.com/questions/43327
  - https://www.metaculus.com/questions/43325
  - https://www.metaculus.com/questions/43324
  - https://www.metaculus.com/questions/43323
  - https://www.metaculus.com/questions/43322
  - https://www.metaculus.com/questions/43321
================================================================================
```
