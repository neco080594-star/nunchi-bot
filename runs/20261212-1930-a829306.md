# 시험 실행 결과

- 실행 시작: 2026-12-13 04:28 KST (2026-12-12 19:28 UTC)
- 요약 작성: 2026-12-13 04:30 KST (2026-12-12 19:30 UTC)
- 커밋: a82930603ac817d18cccd62914cf6e8b9cb539d3
- 커밋 메시지: F096 통과: 숫자형·단계형 제출 분포가 봇이 말한 그대로 나가게 함(bot/numeric_tails.py). 템플릿은 열린 경계 밖에 5%씩을 박고 제출 정리를 두 번 해서 46224 실제 제출이 10% 지점 6,916,551·경계 밖 5.08%였기 때문. 부탁 글에 1·5·95·99% 지점과 열린 경계마다 경계 밖 확률 줄, 예측 하나는 백분위+경계 점(어긋나면 백분위 먼저), 합치기는 봇이 뜻한 분포의 칸별 중앙값을 정리 한 번 뒤 그대로 나오게 맞춤(실패하면 템플릿 방식), 보이는 최종 예측 = 제출 값, 로그 '📐 숫자 분포' 한 줄. 46224 실제 답 5개+새 값: 경계 밖 0.10%·0.10%, 10% 지점 7,600,000, 90% 8,604,286, 700만 아래 0.97%. 위 경계 밖 30% 답 → 30.00%(템플릿 20.9%). 시험 43개(먼저 실패 확인), 고장 30가지 모두 잡음, 따로 만든 점검 통과(틀린 복사본 9가지 잡음), 날짜형은 그대로, 파이썬 3.11 같음, 시험 1286개 통과. 실제 AI가 새 형식을 따르는지 보려고 [test]
- 결과: success
- 걸린 시간(초): 111
- 없는 키: 없음

## 결과 요약

- 한 줄 판정: 예측 3건 제출, 실패 0건
- 성공한 예측: 3건 (시험 구역에 제출함)
- 실패한 문제: 0건
- 작은 오류가 붙은 예측: 0건
- 이번 실행 AI 비용: $0.7753
- 비용 상한으로 건너뛴 문제: 6개

## 검색 (F025)

- 한 줄 판정: 검색 결과 150개 (검색한 문제 3개, 검색어 15개, 결과 0개인 검색어 0개)

- https://www.metaculus.com/questions/46224 · 검색어 5개 · 결과 50개 (10·10·10·10·10)
- https://www.metaculus.com/questions/46223 · 검색어 5개 · 결과 50개 (10·10·10·10·10)
- https://www.metaculus.com/questions/45517 · 검색어 5개 · 결과 50개 (10·10·10·10·10)

## 해설 댓글 (F095)

- 한 줄 판정: 해설 댓글 3개 · 차례 맞음 3개 · 상한 넘음 0개 · 'Failed to get first rationale' 0번 · 가장 긴 댓글 24,181글자 (상한 50,000)

- https://www.metaculus.com/questions/46224 · 24,181글자 (상한 50,000) · 차례 맞음 · 예측 추론 5개 · 조사 칸: 검색어 5개·출처 30/30개
- https://www.metaculus.com/questions/46223 · 18,479글자 (상한 50,000) · 차례 맞음 · 예측 추론 5개 · 조사 칸: 검색어 5개·출처 30/30개
- https://www.metaculus.com/questions/45517 · 18,427글자 (상한 50,000) · 차례 맞음 · 예측 추론 5개 · 조사 칸: 검색어 5개·출처 30/30개

## 문제별 요약 (예측 3줄, 실패 0줄, 건너뜀 6줄)

- 맞춰 보기 (위 결과 요약과): 예측 3줄 = 3건, 실패 0줄 = 0건, 건너뜀 6줄 = 6개 → 맞음

| 번호 | 유형 | 상태 | 최종 예측 | 비용 | 제목 |
| --- | --- | --- | --- | --- | --- |
| [46224](https://www.metaculus.com/questions/46224/) | 숫자 | 제출함 | 10%=7.72e+06, 20%=7.88406e+06, 40%=8.03784e+06, 60%=8.1535e+06, 80%=8.33457e+06, 90%=8.5e+06 | $0.283 | What will net outlays by the US government be in millions of… |
| [46223](https://www.metaculus.com/questions/46223/) | 객관식 | 제출함 | Democratic Party 59.8%, Republican Party 38.8%, Other 1.4% | $0.216 | Which party's nominee will win the 2028 US presidential elec… |
| [45517](https://www.metaculus.com/questions/45517/) | 단계형 | 제출함 | 10%=0.103331, 20%=0.149118, 40%=0.22, 60%=0.291111, 80%=0.401452, 90%=0.502059 | $0.277 | What will the average new forecasters per day be on this que… |
| [43327](https://www.metaculus.com/questions/43327/) | - | 건너뜀 (비용 상한) | - | - | - |
| [43325](https://www.metaculus.com/questions/43325/) | - | 건너뜀 (비용 상한) | - | - | - |
| [43324](https://www.metaculus.com/questions/43324/) | - | 건너뜀 (비용 상한) | - | - | - |
| [43323](https://www.metaculus.com/questions/43323/) | - | 건너뜀 (비용 상한) | - | - | - |
| [43322](https://www.metaculus.com/questions/43322/) | - | 건너뜀 (비용 상한) | - | - | - |
| [43321](https://www.metaculus.com/questions/43321/) | - | 건너뜀 (비용 상한) | - | - | - |

## 로그 끝부분 (최대 150줄)

```
- 40.00% chance of value below 0.22
- 60.00% chance of value below 0.291111
- 80.00% chance of value below 0.401452
- 90.00% chance of value below 0.502059
*Total Cost*: $0.2767 (estimated)
*Time Spent*: 0.46 minutes
*LLMs*: `{'default': {'original_model': 'anthropic/claude-sonnet-5-5', 'allowed_tries': 2, 'model': 'anthropic/claude-sonnet-5-5', 'temperature': 0.3, 'timeout': 120}, 'researcher': 'keenable', 'summarizer': {'original_model': 'anthropic/claude-haiku-5-5', 'allowed_tries': 2, 'model': 'anthropic/claude-haiku-5-5', 'temperature': 0.3, 'timeout': 120}, 'parser': {'original_model': 'anthropic/claude-haiku-5-5', 'allowed_tries': 2, 'model': 'anthropic/claude-haiku-5-5', 'temperature': 0.3, 'timeout': 120}, 'query_writer': {'original_model': 'anthropic/claude-haiku-5-5', 'allowed_tries': 2, 'model': 'anthropic/claude-haiku-5-5', 'temperature': 0.3, 'timeout': 120}}`
*Bot Name*: FallTemplateBot2026

## Report 1 Summary
### Forecasts
*Forecaster 1*: Probability distribution:
- 10.00% chance of value below 0.1
- 20.00% chance of value below 0.13
- 40.00% chance of value below 0.18
- 60.00% chance of value below 0.23
- 80.00% chance of value below 0.31
- 90.00% chance of value below 0.4
*Forecaster 2*: Probability distribution:
- 10.00% chance of value below 0.11
- 20.00% chance of value below 0.17
- 40.00% chance of value below 0.25
- 60.00% chance of value below 0.32
- 80.00% chance of value below 0.43
- 90.00% chance of value below 0.54
*Forecaster 3*: Probability distribution:
- 10.00% chance of value below 0.1
- 20.00% chance of value below 0.13
- 40.00% chance of value below 0.18
- 60.00% chance of value below 0.23
- 80.00% chance of value below 0.31
- 90.00% chance of value below 0.4
*Forecaster 4*: Probability distribution:
- 10.00% chance of value below 0.1
- 20.00% chance of value below 0.15
- 40.00% chance of value below 0.22
- 60.00% chance of value below 0.29
- 80.00% chance of value below 0.4
- 90.00% chance of value below 0.5
*Forecaster 5*: Probability distribution:
- 10.00% chance of value below 0.16
- 20.00% chance of value below 0.2
- 40.00% chance of value below 0.26
- 60.00% chance of value below 0.32
- 80.00% chance of value below 0.41
- 90.00% chance of value below 0.51

### Research Summary
The research does not report the number of new forecasters per day on this question or on Metaculus overall. It contains several figures on forecaster participation in specific tournaments. The Metaculus Cup Summer 2026 drew 885 forecasters who made 88,558 forecasts on 58 questions, and the community outperformed guest forecaster Dylan Matthews. A Metaculus post reports that Astral Codex Ten 2025 became its fastest-growing series ever, with over 3,000 forecasters, roughly double the prior year's turnout. A Reddit comment says a Bridgewater tournament brought in about 3,000 to 4,000 new users, many of them university students. Other results cover the FutureEval bot benchmarks, including that 282 bots forecast on 326 questions between May 18 and Aug. 20 of the summer season.

The research also covers Metaculus's 2026 product and benchmark launches, including Autocast, an AI forecasting agent, and FutureEval, a benchmark comparing AI models with human Pro Forecasters. It also describes ongoing bot tournaments and the MiniBench series, which runs roughly every two weeks. Search results about Good Judgment and its Superforecaster and Good Judgment Open platforms did not include user-count data for a comparable period.

**Sources used:**
- https://metaculus.substack.com/p/autocast-ai-forecaster
- https://metaculus.substack.com/p/for-the-second-season-running-we
- https://metaculus.com/notebooks/42225/futureeval-measures-the-forecasting-accuracy-of-ai
- https://x.com/metaculus/status/2128181328344396280
- https://globenewswire.com/news-release/2026/02/18/3239902/0/en/metaculus-launches-futureeval-to-track-ai-forecasting-accuracy.html
- https://metaculus.com/notebooks/42136/introducing-futureeval-our-new-home-for-ai-forecasting
- https://metaculus.com/notebooks/34747/the-state-of-metaculus
- https://metaculus.medium.com/metaculus-year-in-review-2022-c92ff9cd87a0
- https://forbes.com/sites/charliefink/2026/03/24/ai-turns-polls-prediction-markets-into-a-new-battleground
- https://reddit.com/r/singularity/comments/1kkaxry/metaculus_agi_prediction_up_by_4_years_now_2034
- https://metaculus.com/notebooks/45734/announcing-the-metaculus-cup-summer-2026-winners
- https://deshittify.io/products/metaculus
- https://metaculus.com/notebooks/45615/announcement-of-futureeval-fall-2026
- https://metaculus.com/notebooks/43340/summer-futureeval-announcement
- https://metaculus.com/futureeval/minibench
- https://metaculus.com/tournaments?status=active
- https://metaculus.com/tournament/minibench-2026-05-04
- https://metaculus.com/tournament/metaculus-cup-summer-2026
- https://metaculus.com/notebooks/46787/futureeval-summer-2026-results
- https://lesswrong.com/posts/aE2tGcQ3gxgWRjkvf/futureeval-summer-2026-results-pros-beat-bots-gap-remains
- https://metaculus.com/futureeval/methodology
- https://metaculus.com/notebooks/38673/q1-ai-benchmarking-results
- https://metaculus.com/notebooks/28784/aibq3results
- https://goodjudgment.com/betterfuture
- https://goodjudgment.com/common-questions-good-judgment-superforecasters
- https://goodjudgment.com/futureofwork
- https://goodjudgment.substack.com/p/superforecasters-a-decade-of-stochastic
- https://goodjudgment.com/good_judgment_review_2021
- https://goodjudgment.com/wp-content/uploads/2021/10/Superforecasters-A-Decade-of-Stochastic-Dominance.pdf


<<<<<<<<<<<<<<<<<<<< First Rationale >>>>>>>>>>>>>>>>>>>>>
## R1: Forecaster 1 Reasoning
**(a) Time left:** The question closes on 2028-09-05, 632 days from today. Resolution is one day later.

**(b) Outcome if nothing changed:** The question has been open about 97 days. I don't know the current forecaster count. The final value is the closing forecaster count divided by roughly 730 days. A count of about 100 would give about 0.14.

**(c) Outcome if the current trend continued:** This looks like a question aimed at bots, so most forecasters are probably bots from the Metaculus FutureEval tournaments. The summer 2026 tournament had 282 bots. If a share of those, plus new bots each season, forecast this question, the final count could be 100–250. That gives about 0.14–0.34 per day. Human forecasters add a little more.

**(d) Expectations of experts and markets:** There is no market for this. The question creator's own range is 0.1 to 0.8, which is 73 to 584 forecasters. My central estimate sits in the lower part of that range.

**(e) Low-outcome scenario:** Bot developers mostly ignore the question, or the platform changes how forecasters are listed. Bot tournament activity could also shrink. The count would then stay under about 70, giving a value below 0.1.

**(f) High-outcome scenario:** The question is added to a large tournament, a new wave of bots arrives, or a promotion brings in many new users. The count could then pass 400–600, giving 0.6 or more.

Probability below 0.1 forecasters: 8%
Percentile 1: 0.04
Percentile 5: 0.07
Percentile 10: 0.1
Percentile 20: 0.13
Percentile 40: 0.18
Percentile 60: 0.23
Percentile 80: 0.31
Percentile 90: 0.4
Percentile 95: 0.5
Percentile 99: 0.72
Probability above 0.8 forecasters: 1.5%

-------------------------------------------------------------------------------------------

Bot: FallTemplateBot2026
✅ URL: https://www.metaculus.com/questions/46224 | Minor Errors: 0
✅ URL: https://www.metaculus.com/questions/46223 | Minor Errors: 0
✅ URL: https://www.metaculus.com/questions/45517 | Minor Errors: 0

Stats for passing reports:
Total cost estimated: $0.77527
Average cost per question: $0.25842
Average time spent per question: 0.4064 minutes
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
💰 이번 실행 AI 비용: $0.7753 (한 번 상한 $1.00, 한 달 목표 $60)
⏭️  비용 상한으로 건너뛴 문제 6개:
  - https://www.metaculus.com/questions/43327
  - https://www.metaculus.com/questions/43325
  - https://www.metaculus.com/questions/43324
  - https://www.metaculus.com/questions/43323
  - https://www.metaculus.com/questions/43322
  - https://www.metaculus.com/questions/43321
================================================================================
```
