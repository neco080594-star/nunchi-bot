# 감독 지시함 (FEEDBACK)

감독이 봇의 예측을 보고 남기는 한 줄 지시예요. AI 직원은 출근하면 맨 먼저 여기를 봐요.
반영한 줄 끝에는 `→ 반영함 (날짜)`를 붙여요. 실전 예측을 켜는 "실전 승인"도 여기에 적어요.

## 지시

- 2026-12-05 (감독 결정, Claude가 대신 적음) AI 키는 `ANTHROPIC_API_KEY`(Claude API)로 써요. 무료 크레딧 신청은 가을 시즌 마감이라 다음 시즌 신청이 열리면 다시 해요. 아래 순서로 해 주세요.
  1. `main.py`의 기본 모델을 Claude로 바꿔요. 예측은 `anthropic/claude-sonnet-5-5`, 요약·답 해석(parser, summarizer)은 `anthropic/claude-haiku-5-5`. `OPENROUTER_API_KEY`만 있을 때는 지금 설정이 그대로 돌게 두 경우 모두 되게 해요.
  2. 비용 상한을 코드에 넣어요. 한 번 실행에 AI 비용이 1달러를 넘으면 남은 문제는 건너뛰고 기록해요. 한 달 목표는 60달러 안이에요. 크레딧이 떨어지면 돈이 더 나가지는 않고 멈출 뿐이지만, 크레딧을 아껴 쓰기 위해서예요.
  3. SPEC.md 수정 승인: '키' 줄에 `ANTHROPIC_API_KEY`를 더하고, 마지막 '열린 질문'의 모델 줄을 "Claude 모델로 시작, 채점 점수와 비용으로 조정"으로 바꿔요.
  4. 감독이 `ANTHROPIC_API_KEY`를 Secrets에 넣으면 `[test]`로 시험 실행해요. 키가 아직 없으면 1·2번을 workspace 시험(pytest, 가짜 응답)으로 끝내 두고 시험 실행은 다음 출근에 해요.
  5. 실전 스위치(`config/live.txt`)는 계속 off예요.
