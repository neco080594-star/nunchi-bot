# 막힌 것과 질문 (BLOCKED)

AI 직원이 혼자 풀 수 없는 일, 감독의 확인이 필요한 질문을 적어요. 감독이 답하면 그 아래에 `답:`을 달아요.

## 감독이 직접 할 일

1. **Metaculus 토큰 (필수)**
   - 할 일: Metaculus 가입 → 봇 계정 만들기 → 토큰 발급 → 이 저장소 Settings → Secrets and variables → Actions → New repository secret에 `METACULUS_TOKEN`으로 저장
   - 안내: https://www.metaculus.com/futureeval/participate/
   - 이게 없으면: 시험 구역에 예측을 올리는 live 기능을 진행할 수 없어요
   - 답: 2026-12-05 감독이 봇 계정을 만들고 `METACULUS_TOKEN`을 저장했다고 알려 줌. 저장 여부는 [test] 실행의 '빠진 키' 목록으로 확인해요
2. **참가 신청서와 AI 크레딧 신청 (필수)**
   - 할 일: 참가 신청서 필수 질문 3개 작성 (https://forms.gle/aQdYMq9Pisrf1v7d8). AI 사용 크레딧도 여기서 신청해요
   - 크레딧을 받으면: OpenRouter 키를 `OPENROUTER_API_KEY`로 Secrets에 저장
   - 이게 없으면: 봇이 AI를 부를 수 없어서 예측과 채점을 못 해요
   - 답: 2026-12-05 가을 시즌 무료 크레딧 신청은 이미 마감됐어요. 참가 신청서는 크레딧 '아니요'로 제출 완료(공개 봇 저장소 주소 포함). AI 키는 `ANTHROPIC_API_KEY`로 대신해요 (FEEDBACK.md 참고). 무료 크레딧은 다음 시즌 신청이 열리면 다시 신청해요
3. **`ANTHROPIC_API_KEY` 저장 (필수)**
   - 할 일: Claude Console에서 API 키를 만들어 이 저장소 Secrets에 `ANTHROPIC_API_KEY`로 저장
   - 이게 없으면: live 기능 시험을 못 해요. workspace 기능은 계속 진행해요

## AI 직원의 질문

(아직 없음)
