# 시험 실행 결과

- 실행 시작: 2026-12-12 07:05 KST (2026-12-11 22:05 UTC)
- 요약 작성: 2026-12-12 07:06 KST (2026-12-11 22:06 UTC)
- 커밋: 88e8ac3d7fe833eea9b1b0102fda96bbe4e434d1
- 커밋 메시지: F093 진행: 한 번 실행 비용 상한(1달러)이 실제로 지켜지게 함. 템플릿은 조사만 한 문제씩 하고 돈이 드는 예측 5번은 여러 문제가 동시에 돌아 12-11 시험 실행이 3.99달러를 써서, 문제 하나를 조사부터 제출까지 통째로 한 문제씩 하고(main.py 문제 문, MAX_CONCURRENT_QUESTIONS) 상한 검사를 그 문에서 함. 리뷰어가 함께 고치라고 한 F084 방식도 넣음: 쓴 돈 + 문제당 평균 × (진행 중 + 이번 문제)가 상한을 넘으면 시작 안 함(bot/cost_guard.py). 총비용은 '상한 + 가장 비싼 문제 하나'를 못 넘음. 시험 25개(먼저 실패 확인, 고치기 전 0.80달러×10문제에 8.00달러), 0.80달러→1문제 0.80, 0.16달러→6문제 0.96(손 계산과 같음), 고장 14가지 모두 잡음, 따로 만든 점검 통과(고치기 전 코드는 실패), 파이썬 3.11 같음, 시험 1180개 통과. 판정은 다음 세션 [test]
- 결과: success
- 걸린 시간(초): 56
- 없는 키: 없음

## 결과 요약

- 한 줄 판정: 예측 1건 제출, 실패 0건
- 성공한 예측: 1건 (시험 구역에 제출함)
- 실패한 문제: 0건
- 작은 오류가 붙은 예측: 0건
- 이번 실행 AI 비용: $0.9147
- 비용 상한으로 건너뛴 문제: 8개

## 검색 (F025)

- 한 줄 판정: 검색 결과 50개 (검색한 문제 1개, 검색어 5개, 결과 0개인 검색어 0개)

- https://www.metaculus.com/questions/46224 · 검색어 5개 · 결과 50개 (10·10·10·10·10)

## 문제별 요약 (예측 1줄, 실패 0줄, 건너뜀 8줄)

- 맞춰 보기 (위 결과 요약과): 예측 1줄 = 1건, 실패 0줄 = 0건, 건너뜀 8줄 = 8개 → 맞음

| 번호 | 유형 | 상태 | 최종 예측 | 비용 | 제목 |
| --- | --- | --- | --- | --- | --- |
| [46224](https://www.metaculus.com/questions/46224/) | 숫자 | 제출함 | 10%=7.2231e+06, 20%=7.79952e+06, 40%=8.00495e+06, 60%=8.15186e+06, 80%=8.35272e+06, 90%=8.61203e+06 | $0.915 | What will net outlays by the US government be in millions of… |
| [46223](https://www.metaculus.com/questions/46223/) | - | 건너뜀 (비용 상한) | - | - | - |
| [45517](https://www.metaculus.com/questions/45517/) | - | 건너뜀 (비용 상한) | - | - | - |
| [43327](https://www.metaculus.com/questions/43327/) | - | 건너뜀 (비용 상한) | - | - | - |
| [43325](https://www.metaculus.com/questions/43325/) | - | 건너뜀 (비용 상한) | - | - | - |
| [43324](https://www.metaculus.com/questions/43324/) | - | 건너뜀 (비용 상한) | - | - | - |
| [43323](https://www.metaculus.com/questions/43323/) | - | 건너뜀 (비용 상한) | - | - | - |
| [43322](https://www.metaculus.com/questions/43322/) | - | 건너뜀 (비용 상한) | - | - | - |
| [43321](https://www.metaculus.com/questions/43321/) | - | 건너뜀 (비용 상한) | - | - | - |

## 로그 끝부분 (최대 150줄)

```
*Bot Name*: FallTemplateBot2026


## Report 1 Summary
### Forecasts
*Forecaster 1*: Probability distribution:
- 10.00% chance of value below 7600000.0
- 20.00% chance of value below 7810000.0
- 40.00% chance of value below 8010000.0
- 60.00% chance of value below 8150000.0
- 80.00% chance of value below 8350000.0
- 90.00% chance of value below 8550000.0

*Forecaster 2*: Probability distribution:
- 10.00% chance of value below 7600000.0
- 20.00% chance of value below 7800000.0
- 40.00% chance of value below 8000000.0
- 60.00% chance of value below 8130000.0
- 80.00% chance of value below 8330000.0
- 90.00% chance of value below 8550000.0

*Forecaster 3*: Probability distribution:
- 10.00% chance of value below 7600000.0
- 20.00% chance of value below 7850000.0
- 40.00% chance of value below 8100000.0
- 60.00% chance of value below 8260000.0
- 80.00% chance of value below 8500000.0
- 90.00% chance of value below 8750000.0

*Forecaster 4*: Probability distribution:
- 10.00% chance of value below 7600000.0
- 20.00% chance of value below 7810000.0
- 40.00% chance of value below 8010000.0
- 60.00% chance of value below 8140000.0
- 80.00% chance of value below 8320000.0
- 90.00% chance of value below 8480000.0

*Forecaster 5*: Probability distribution:
- 10.00% chance of value below 7500000.0
- 20.00% chance of value below 7780000.0
- 40.00% chance of value below 8010000.0
- 60.00% chance of value below 8160000.0
- 80.00% chance of value below 8370000.0
- 90.00% chance of value below 8600000.0



### Research Summary
**Summary:**

The research centers on Congressional Budget Office (CBO) baseline projections as reported in the Joint Economic Committee's (JEC) Monthly Fiscal Update series from mid-2026 through the end of FY2026. The most recent 10-year projection cited in these updates forecasts total net outlays of $7.772 trillion in FY2027, $8.151 trillion in FY2028, and $8.340 trillion in FY2029, with deficits of $2.080 trillion in FY2028 and receipts of $6.071 trillion in FY2028. An earlier projection cited in a December JEC update gave $8.019 trillion for FY2028 net outlays and a $1.911 trillion deficit. CBO's February 2026 baseline, as summarized by the Committee for a Responsible Federal Budget (CRFB) and CBO's National Income and Product Accounts publication, projects spending rising from 23.1% of GDP ($7.0 trillion) in 2025 to 24.4% ($11.4 trillion) by 2036, with a deficit of $1.9 trillion in 2026 that grows thereafter. Actual FY2026 results reported by the Treasury's Monthly Treasury Statement show total outlays of $7.395.8 billion, receipts of $5.403.3 billion, and a deficit of $1.992.5 billion, up from $7.010 billion in outlays in FY2025.

The remaining research covers related topics that do not directly state FY2028 outlays: a Government Accountability Office (GAO) review finding that DOGE's claimed $110 billion in savings was incorrect or unsupported in many cases, GAO estimates of about $6.7 billion spent on the deferred resignation program, and congressional activity in late 2026 including a continuing resolution through March 19, 2027, a failed Senate "megabill" vote (45-50), and reconciliation packages (the Secure America Act signed June 10, 2026, and a proposed third budget resolution of roughly $95 billion).

**Sources used:**

*Joint Economic Committee (Monthly Fiscal Updates and press releases):*
- https://jec.senate.gov/public/vendor/_accounts/JEC-R/fiscal/Monthly%20Fiscal%20Update%20(PDF).pdf
- https://jec.senate.gov/public/index.cfm/newsroom?ID=3C735708-F711-4976-A827-F4A86157ECD2
- https://jec.senate.gov/posts_rep/fy2026-ends-with-1-992-trillion-deficit-12-23-percent-above-fy2025-27-percent-not-paid-by-revenues-1a06e325
- https://jec.senate.gov/public/index.cfm/republicans/2026/10/fy2026-ends-with-1-992-trillion-deficit-12-23-percent-above-fy2025-27-percent-not-paid-by-revenues
- https://jec.senate.gov/public/vendor/_accounts/JEC-R/fiscal/Monthly%20Fiscal%20Update%20mobile.html
- https://jec.senate.gov/public/vendor/_accounts/JEC-R/fiscal/Monthly%20Fiscal%20Update.html
- https://jec.senate.gov/public/index.cfm/republicans/2026/8/july-closes-with-432-billion-deficit-largest-monthly-deficit-since-march-2021
- https://jec.senate.gov/public/index.cfm/republicans/2026/9/august-amassed-167-billion-deficit-1-97-trillion-deficit-so-far-in-fy2026
- https://jec.senate.gov/public/index.cfm/republicans/2026/7/june-closes-with-120-billion-deficit-up-to-1-367-trillion-deficit-for-fy2026
- https://jec.senate.gov/public/index.cfm/republicans/2026/6/may-closes-with-293-billion-deficit-up-to-1-246-trillion-deficit-for-fy2026
- https://jec.senate.gov/public/index.cfm/republicans/2026/4/march-closes-with-164-10-billion-deficit-up-to-1-169-trillion-deficit-for-fy2026
- https://jec.senate.gov/public/index.cfm/republicans/2026/1/december-closes-with-144-75-billion-deficit-up-to-602-38-billion-deficit-for-fy2026
- https://jec.senate.gov/posts_rep/november-ends-with-173-3-billion-deficit-up-to-457-6-billion-deficit-for-fy2026-1b980625

*CBO and CRFB:*
- https://cbo.gov/publication/62876
- https://crfb.org/sites/default/files/media/documents/CRFB_CBO_February_2026_Budget_And_Economic_Outlook_4.pdf

*Treasury Monthly Treasury Statements:*
- https://fiscaldata.treasury.gov/static-data/published-reports/mts/MonthlyTreasuryStatement_202611.pdf
- https://fiscaldata.treasury.gov/static-data/published-reports/mts/MonthlyTreasuryStatement_202610.pdf
- https://fiscaldata.treasury.gov/static-data/published-reports/mts/MonthlyTreasuryStatement_202609.pdf
- https://fiscaldata.treasury.gov/static-data/published-reports/mts/MonthlyTreasuryStatement_202608.pdf
- https://fiscaldata.treasury.gov/static-data/published-reports/mts/MonthlyTreasuryStatement_202607.pdf
- https://fiscaldata.treasury.gov/static-data/published-reports/mts/MonthlyTreasuryStatement_202606.pdf
- https://citedcharts.com/04-where-tax-dollars-go
- https://independent.org/article/2026/10/26/what-federal-government-spent-2026

*DOGE and GAO reporting:*
- https://fortune.com/2026/12/08/elon-musk-doge-magic-money-computers-treasury-200-billion
- https://gao.gov/products/gao-26-108615
- https://cnn.com/2026/08/06/politics/doge-savings-gao-report-elon-musk
- https://cnbc.com/2026/08/06/doge-elon-musk-gao-government-cost-cuts.html
- https://time.com/article/2026/09/16/federal-spending-layoffs-deferred-resignation-opm-doge-gao-report
- https://cnn.com/2026/09/16/politics/trump-doge-gao-report
- https://bbc.com/news/articles/cvg0rg9wmvlo
- https://politico.com/news/2026/08/06/doge-savings-overstated-watchdog-report-01027797
- https://pbs.org/newshour/politics/a-year-after-trumps-doge-cuts-workers-whose-lives-were-upended-ask-what-was-saved
- https://fortune.com/2026/12/04/elon-musk-doge-department-of-energy-costs-deferred-resignation-program?rand=8593

*Congressional funding and reconciliation reporting:*
- https://theguardian.com/us-news/live/2026/dec/11/senate-shutdown-bill-funding-donald-trump-latest-news-updates
- https://cato.org/blog/congress-should-offset-any-new-lame-duck-spending-keep-snap-reform-schedule
- https://political.org/2026/12/09/senate-megabill-fails-45-50-as-house-passes-stopgap-leaving-government-funding-deadline-friday-in-doubt
- https://axios.com/2026/11/19/republicans-reconciliation-defense-spending
- https://politico.com/live-updates/2026/12/09/congress/house-passes-shutdown-patch-as-senate-negotiations-on-larger-package-flounder-01201983
- https://qz.com/congress-funding-deadline-reconciliation-dead-lame-duck-113026
- https://cnbc.com/2026/12/09/house-senate-government-shutdown.html?doc=108567856
- https://ballotpedia.org/Budget_reconciliation_in_U.S._Congress
- https://nlihc.org/resource/house-budget-committee-republicans-pass-resolution-third-reconciliation-package
- https://pwc.com/us/en/services/tax/library/house-passes-budget-resolution-without-tax-committee-instructions.html



<<<<<<<<<<<<<<<<<<<< First Rationale >>>>>>>>>>>>>>>>>>>>>
Failed to get first rationale: The indexes for the sections are probably off. Target section title should contain the word 'forecast'
-------------------------------------------------------------------------------------------

Bot: FallTemplateBot2026
✅ URL: https://www.metaculus.com/questions/46224 | Minor Errors: 0

Stats for passing reports:
Total cost estimated: $0.91469
Average cost per question: $0.91469
Average time spent per question: 0.5494 minutes
Note: LLM costs are calculated via litellm, and models or search tools not supported by litellm will not be tracked. See what is supported here: https://models.litellm.ai/. 
----------------------------------------------------------------------------------------------------



🤖  Running mode=test_questions, publish=yes


================================================================================
🎉  Bot submitted 1 forecast(s).

  ✅ https://www.metaculus.com/questions/46224

  Tournament: https://www.metaculus.com/tournament/bot-testing-area/
================================================================================

================================================================================
💰 이번 실행 AI 비용: $0.9147 (한 번 상한 $1.00, 한 달 목표 $60)
⏭️  비용 상한으로 건너뛴 문제 8개:
  - https://www.metaculus.com/questions/46223
  - https://www.metaculus.com/questions/45517
  - https://www.metaculus.com/questions/43327
  - https://www.metaculus.com/questions/43325
  - https://www.metaculus.com/questions/43324
  - https://www.metaculus.com/questions/43323
  - https://www.metaculus.com/questions/43322
  - https://www.metaculus.com/questions/43321
================================================================================
```
