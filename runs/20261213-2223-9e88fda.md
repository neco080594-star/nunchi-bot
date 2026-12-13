# 시험 실행 결과

- 실행 시작: 2026-12-14 07:21 KST (2026-12-13 22:21 UTC)
- 요약 작성: 2026-12-14 07:23 KST (2026-12-13 22:23 UTC)
- 커밋: 9e88fda12474cd1294e02dc2fb449352a0d13d8b
- 커밋 메시지: F098 진행: 시험 실행이 받은 문제를 '가장 오래 안 해 본 유형부터, 한 바퀴에 유형마다 한 문제씩' 다시 줄 세움. 비용 상한 1달러에 문제당 약 0.32달러라 한 번에 약 3문제만 하는데 시험 구역 차례가 늘 같아서 세 번 연속 46224·46223·45517만 하고 예/아니오(12-12 뒤)·날짜형(12-08 뒤)이 실제 AI로 안 돌았기 때문. 워크플로가 test-results의 runs/*.md를 받아 오고(새 단계, 못 받아도 봇은 돎), bot/question_order.py가 '문제별 요약' 표에서 문제마다 마지막으로 해 본 때(제출·실패 = 해 봄, 건너뜀 = 안 해 봄, 파일 이름 시각)를 읽어 처음인 유형 먼저·오래된 유형부터·같으면 예/아니오→숫자→객관식→단계형→날짜(COVERAGE_TYPE_ORDER), 유형 안은 오래 안 한 문제부터. 시험 실행만(COVERAGE_ORDER_BY_MODE), 실전·건식 실행은 차례 그대로, 로그 '🧭' 한 줄과 latest.md '문제 차례 (F098)' 칸. 실제 기록 13개로 다음 차례 43324 날짜 → 43325 예/아니오 → 43322 숫자(처음) → …. 새 시험 34개(빈 껍데기로 28개 실패 확인), 건식 실행 이어 세 번(9문제·0.32달러·상한 1달러)에 다섯 유형 모두·첫 실행 예/아니오, 차례 안 바꾸면 같은 3문제만(대조), 틀린 복사본 17가지 모두 잡음, 따로 만든 점검(다른 계산 방식, 진짜 runs 21개 파일) 통과·틀린 복사본 11가지 잡음, 워크플로 새 단계 명령 직접 확인, 건식 채점 +15.0 그대로, 파이썬 3.11 같음, 시험 1678개 통과. 실제 시험 실행에서 예/아니오가 들어가는지 보려고 [test]
- 결과: success
- 걸린 시간(초): 138
- 없는 키: 없음

## 결과 요약

- 한 줄 판정: 예측 3건 제출, 실패 0건
- 성공한 예측: 3건 (시험 구역에 제출함)
- 실패한 문제: 0건
- 작은 오류가 붙은 예측: 0건
- 이번 실행 AI 비용: $0.9685
- 비용 상한으로 건너뛴 문제: 7개

## 검색 (F025)

- 한 줄 판정: 검색 결과 140개 (검색한 문제 3개, 검색어 14개, 결과 0개인 검색어 0개)

- https://www.metaculus.com/questions/43324 · 검색어 4개 · 결과 40개 (10·10·10·10)
- https://www.metaculus.com/questions/43325 · 검색어 5개 · 결과 50개 (10·10·10·10·10)
- https://www.metaculus.com/questions/43322 · 검색어 5개 · 결과 50개 (10·10·10·10·10)

## 검색 실패 (F029)

- 한 줄 판정: AI 단독 조사로 넘어간 문제 0개

## 해설 댓글 (F095)

- 한 줄 판정: 해설 댓글 3개 · 차례 맞음 3개 · 상한 넘음 0개 · 'Failed to get first rationale' 0번 · 가장 긴 댓글 23,828글자 (상한 50,000)

- https://www.metaculus.com/questions/43324 · 23,828글자 (상한 50,000) · 차례 맞음 · 예측 추론 5개 · 조사 칸: 검색어 4개·출처 28/28개
- https://www.metaculus.com/questions/43325 · 17,554글자 (상한 50,000) · 차례 맞음 · 예측 추론 5개 · 조사 칸: 검색어 5개·출처 25/25개
- https://www.metaculus.com/questions/43322 · 21,582글자 (상한 50,000) · 차례 맞음 · 예측 추론 5개 · 조사 칸: 검색어 5개·출처 25/25개

## 문제 차례 (F098)

- 지난 시험 실행 기록 13개 · 43324 날짜(12-08 19:04) → 43325 예/아니오(12-11 22:09) → 43322 숫자(처음) → 46223 객관식(12-13 13:23) → 43321 단계형(처음) → 43325 예/아니오(12-11 22:09) → 43323 숫자(12-08 19:04) → 45517 단계형(12-13 13:23) → 43327 예/아니오(12-12 19:11) → 46224 숫자(12-13 13:23)

## 문제별 요약 (예측 3줄, 실패 0줄, 건너뜀 7줄)

- 맞춰 보기 (위 결과 요약과): 예측 3줄 = 3건, 실패 0줄 = 0건, 건너뜀 7줄 = 7개 → 맞음

| 번호 | 유형 | 상태 | 최종 예측 | 비용 | 제목 |
| --- | --- | --- | --- | --- | --- |
| [43324](https://www.metaculus.com/questions/43324/) | 날짜 | 제출함 | 10%=2027-05-28, 20%=2027-05-28, 40%=2027-05-28, 60%=2027-05-28, 80%=2027-05-28, 90%=2027-05-28 | $0.309 | When will martial law be lifted in at least 3/4 of Ukraine? |
| [43325](https://www.metaculus.com/questions/43325/) | 예/아니오 | 제출함 | 3.0% | $0.259 | Will the sitting U.S. president’s net worth reach ≥4x its va… |
| [43322](https://www.metaculus.com/questions/43322/) | 숫자 | 제출함 | 10%=3.64478, 20%=3.78665, 40%=3.92681, 60%=4.03906, 80%=4.19436, 90%=4.3375 | $0.400 | What will the average interest rate on the US federal govern… |
| [46223](https://www.metaculus.com/questions/46223/) | - | 건너뜀 (비용 상한) | - | - | - |
| [43321](https://www.metaculus.com/questions/43321/) | - | 건너뜀 (비용 상한) | - | - | - |
| [43325](https://www.metaculus.com/questions/43325/) | - | 건너뜀 (비용 상한) | - | - | - |
| [43323](https://www.metaculus.com/questions/43323/) | - | 건너뜀 (비용 상한) | - | - | - |
| [45517](https://www.metaculus.com/questions/45517/) | - | 건너뜀 (비용 상한) | - | - | - |
| [43327](https://www.metaculus.com/questions/43327/) | - | 건너뜀 (비용 상한) | - | - | - |
| [46224](https://www.metaculus.com/questions/46224/) | - | 건너뜀 (비용 상한) | - | - | - |

## 로그 끝부분 (최대 150줄)

```
Further notes: Trump's wealth is volatile, but it would need to rise about 55–70% in two years from a currently declining position. DJT's market cap is only about $885M, so even a doubling of the stock adds only a few hundred million dollars. The crypto holdings (World Liberty Financial, $TRUMP coin) are the main source of upside. A crypto bull run could add a few billion, but the Forbes peak of $7.3B came during a strong crypto period. Reaching $10.4B would require a larger boom than the last one. The question also covers only 2027–2028, and the 2026 midterm losses may weaken political deal flow.

I put the probability at about 3%.

Probability: 3%

-------------------------------------------------------------------------------------------


URL: https://www.metaculus.com/questions/43322
Errors: []
<<<<<<<<<<<<<<<<<<<< Summary >>>>>>>>>>>>>>>>>>>>>
# SUMMARY
*Question*: What will the average interest rate on the US federal government's total debt be at the end of these fiscal years? (FY 2028 (ending Sep 30, 2028))
*Final Prediction*: Probability distribution:
- 10.00% chance of value below 3.644782
- 20.00% chance of value below 3.786652
- 40.00% chance of value below 3.926808
- 60.00% chance of value below 4.039057
- 80.00% chance of value below 4.194358
- 90.00% chance of value below 4.3375
*Total Cost*: $0.3999 (estimated)
*Time Spent*: 0.6 minutes
*LLMs*: `{'default': {'original_model': 'anthropic/claude-sonnet-5-5', 'allowed_tries': 2, 'model': 'anthropic/claude-sonnet-5-5', 'temperature': 0.3, 'timeout': 120}, 'researcher': 'keenable', 'summarizer': {'original_model': 'anthropic/claude-haiku-5-5', 'allowed_tries': 2, 'model': 'anthropic/claude-haiku-5-5', 'temperature': 0.3, 'timeout': 120}, 'parser': {'original_model': 'anthropic/claude-haiku-5-5', 'allowed_tries': 2, 'model': 'anthropic/claude-haiku-5-5', 'temperature': 0.3, 'timeout': 120}, 'query_writer': {'original_model': 'anthropic/claude-haiku-5-5', 'allowed_tries': 2, 'model': 'anthropic/claude-haiku-5-5', 'temperature': 0.3, 'timeout': 120}, 'base_rate': {'original_model': 'anthropic/claude-sonnet-5-5', 'allowed_tries': 2, 'model': 'anthropic/claude-sonnet-5-5', 'temperature': 0.3, 'timeout': 120}, 'fallback_researcher': {'original_model': 'anthropic/claude-sonnet-5-5', 'allowed_tries': 2, 'model': 'anthropic/claude-sonnet-5-5', 'temperature': 0.3, 'timeout': 120}}`
*Bot Name*: FallTemplateBot2026

## Report 1 Summary
### Forecasts
*Forecaster 1*: Probability distribution:
- 10.00% chance of value below 3.62
- 20.00% chance of value below 3.78
- 40.00% chance of value below 3.93
- 60.00% chance of value below 4.05
- 80.00% chance of value below 4.2
- 90.00% chance of value below 4.35
*Forecaster 2*: Probability distribution:
- 10.00% chance of value below 3.63
- 20.00% chance of value below 3.78
- 40.00% chance of value below 3.93
- 60.00% chance of value below 4.04
- 80.00% chance of value below 4.2
- 90.00% chance of value below 4.35
*Forecaster 3*: Probability distribution:
- 10.00% chance of value below 3.66
- 20.00% chance of value below 3.81
- 40.00% chance of value below 3.94
- 60.00% chance of value below 4.05
- 80.00% chance of value below 4.21
- 90.00% chance of value below 4.35
*Forecaster 4*: Probability distribution:
- 10.00% chance of value below 3.66
- 20.00% chance of value below 3.81
- 40.00% chance of value below 3.93
- 60.00% chance of value below 4.02
- 80.00% chance of value below 4.16
- 90.00% chance of value below 4.29
*Forecaster 5*: Probability distribution:
- 10.00% chance of value below 3.67
- 20.00% chance of value below 3.79
- 40.00% chance of value below 3.92
- 60.00% chance of value below 4.02
- 80.00% chance of value below 4.18
- 90.00% chance of value below 4.32

### Research Summary
- [2026-12-08] Bloomberg reported that David Rosenberg predicts the 10-year US Treasury yield will fall to 4% by the end of 2027 as the economy weakens and the Federal Reserve is forced to cut rates (https://bloomberg.com/news/articles/2026-12-08/rosenberg-sees-10-year-at-4-by-end-of-2027-as-fed-forced-to-cut)
- [2026-12-06] PolicyQuant reported that gross federal debt reached $40.81 trillion and the weighted average Treasury rate was 3.627% as of Nov 30, with an implied annual gross interest run-rate near $1.48 trillion (https://policyquant.com/news/us-national-debt-crosses-40-81-trillion-treasury-rates-december-2026)
- [2026-12-01] Page Twenty One reported that the Treasury paid about $1.36 trillion in gross interest on US debt in fiscal 2026, and that the average rate on US debt has risen to about 3.5% since early 2022 (https://pagetwentyone.com/post/us-debt-interest-1-36-trillion)
- [2026-11-06] The Joint Economic Committee reported that as of October 2026 the average interest rate on total marketable national debt was 3.570 percent, up from 3.393 percent a year earlier (https://jec.senate.gov/public/vendor/_accounts/JEC-R/debt/Monthly%20Debt%20Update%20(PDF).pdf)
- [2026-11-04] Econotimes reported that the Treasury Borrowing Advisory Committee said coupon increases may be appropriate in fiscal 2027's second half, with added issuance generally focused on two- to 10-year maturities (https://econotimes.com/U-S-Treasury-Holds-Note-Sizes-Steady-Shifts-Seven-Year-Sale-Schedule-1771022)
- [2026-10-31] TFTC reported that the average interest rate on all US interest-bearing debt was 3.580% in October 2026, compared with 3.355% a year earlier (https://tftc.io/federal-interest-expense/average-rate)
- [2026-10-29] Morningstar expects the Federal Reserve to return to rate cuts in 2027, ultimately lowering the federal-funds rate to 2.5%-2.75% by the end of 2028 (https://global.morningstar.com/en-eu/markets/there-are-three-paths-forward-ai-boom-two-them-lead-lower-interest-rates)
- [2026-02-11] The CBO's 2026-2036 outlook projects federal debt held by the public rising from 101 percent of GDP in 2026 to 120 percent in 2036, and says interest rates are expected to decline this year and then stabilize (https://cbo.gov/publication/62105)
- [2026-02-11] The CBO baseline projects gross federal debt of $63.7 trillion (136.4 percent of GDP) in 2036, up from $38.6 trillion (123.1 percent of GDP) at the time (https://budget.house.gov/imo/media/doc/cbo_baseline_february_2026.pdf)
- [fetched 2026-12-11] Treasury Rate Watch showed the average interest rate across all interest-bearing US federal debt at 3.627% in November 2026, up 0.28 percentage points from a year earlier (https://treasuryratewatch.com)
- [fetched 2026-12-04] Global Debt Clock data showed a FY2026 public interest figure of $1,068,464,267,662 and an all-debt average rate of 3.58% as of 2026-10-31, versus 3.355% a year earlier (https://global-debt-clock.com/data/us-interest.json)
- [fetched 2026-10-14] The Treasury fiscal data API listed a 3.870% average interest rate for Treasury Bills as of 2026-09-30 (https://api.fiscaldata.treasury.gov/services/api/fiscal_service/v2/accounting/od/avg_interest_rates?filter=record_date:eq:2026-09-30&page%5Bsize%5D=100)


<<<<<<<<<<<<<<<<<<<< First Rationale >>>>>>>>>>>>>>>>>>>>>
## R1: Forecaster 1 Reasoning
(a) About 21.5 months remain until forecasting closes (Sep 27, 2028), and the value is known on Sep 30, 2028.

(b) If nothing changed, the rate would stay at about 3.63% (November 2026 reading).

(c) If the current trend continued, the rate has risen about 0.27 pp over the past year (3.355% to 3.627%). Another 21 months at roughly 0.2 to 0.25 pp per year gives about 4.0%. Maturing debt is being refinanced at higher rates. About 34% of marketable debt matures within 12 months at a 3.52% coupon, against roughly 4.3% on new issuance. The 2020-21 low-coupon debt is also rolling off.

(d) Expert and market views:
- The CBO's 2024 outlook (3.3–3.5%) looks stale, since the rate is already above it.
- Markets show the Fed at 4.0% after a hike, with the 10-year yield near 4.9%.
- Morningstar expects Fed cuts in 2027–28, and Rosenberg expects the 10-year to fall to 4% by the end of 2027.
- New issuance rates of about 4–5% exceed the current average, so upward drift is likely whatever the Fed does.

(e) Low outcome: a recession brings sharp Fed cuts and a bill rate near 2%. Bills reprice quickly, and heavy bill issuance pulls the average down to about 3.5%.

(f) High outcome: inflation persists and the Fed keeps hiking. The 10-year goes to 5.5–6%, and refinancing pushes the average to about 4.6–5%.

Probability below 0.0 %: 0%
Percentile 1: 3.3
Percentile 5: 3.5
Percentile 10: 3.62
Percentile 20: 3.78
Percentile 40: 3.93
Percentile 60: 4.05
Percentile 80: 4.2
Percentile 90: 4.35
Percentile 95: 4.5
Percentile 99: 4.85
Probability above 10.0 %: 0%

-------------------------------------------------------------------------------------------

Bot: FallTemplateBot2026
✅ URL: https://www.metaculus.com/questions/43324 | Minor Errors: 0
✅ URL: https://www.metaculus.com/questions/43325 | Minor Errors: 0
✅ URL: https://www.metaculus.com/questions/43322 | Minor Errors: 0

Stats for passing reports:
Total cost estimated: $0.96850
Average cost per question: $0.32283
Average time spent per question: 0.5483 minutes
Note: LLM costs are calculated via litellm, and models or search tools not supported by litellm will not be tracked. See what is supported here: https://models.litellm.ai/. 
----------------------------------------------------------------------------------------------------



🤖  Running mode=test_questions, publish=yes


================================================================================
🎉  Bot submitted 3 forecast(s).

  ✅ https://www.metaculus.com/questions/43324
  ✅ https://www.metaculus.com/questions/43325
  ✅ https://www.metaculus.com/questions/43322

  Tournament: https://www.metaculus.com/tournament/bot-testing-area/
================================================================================

================================================================================
💰 이번 실행 AI 비용: $0.9685 (한 번 상한 $1.00, 한 달 목표 $60)
⏭️  비용 상한으로 건너뛴 문제 7개:
  - https://www.metaculus.com/questions/46223
  - https://www.metaculus.com/questions/43321
  - https://www.metaculus.com/questions/43325
  - https://www.metaculus.com/questions/43323
  - https://www.metaculus.com/questions/45517
  - https://www.metaculus.com/questions/43327
  - https://www.metaculus.com/questions/46224
================================================================================
```
