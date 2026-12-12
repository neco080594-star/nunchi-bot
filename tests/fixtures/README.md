# 가짜 문제 데이터 (fixtures)

인터넷과 키 없이 봇을 시험할 때 쓰는 가짜 문제예요 (F009).

## questions/

| 파일 | 문제 유형 | 글 번호 | 내용 |
| --- | --- | --- | --- |
| binary.json | 예/아니오 | 900001 | 가상 도시 Nunchiville 지하철 2호선이 2030년 전에 개통할까 |
| numeric.json | 숫자 | 900002 | 가상 과학관의 2029년 방문객 수 (10만~90만, 위쪽 열림) |
| discrete.json | 단계형 숫자 | 900003 | 가상 팀의 2029년 지역 대회 금메달 수 (0~12개, 위쪽 열림) |
| multiple_choice.json | 객관식 | 900004 | 가상 도시 2029년 시의회 선거 1당 (선택지 4개) |

- 파일 모양은 Metaculus가 실제로 주는 글 묶음(API JSON)과 같아요. 그래서 진짜 봇과 같은 길로 읽혀요.
- 내용은 전부 지어낸 것이에요. 실제 세상 이야기가 아니라서 시간이 지나도 낡지 않아요.
- 번호는 90만 번대만 써서 진짜 문제(지금 4만 번대)와 겹치지 않아요.
- 모두 '열린 문제, 아직 아무도 예측 안 함, 해결 안 됨' 상태예요. 마감은 2029년이에요.
- 단계형 숫자는 결과 13가지(0~12)라 누적 분포가 14칸이에요. 보통 숫자형은 201칸이에요.

## 불러오기

```python
from bot.fixtures import load_fixture_question, load_all_fixture_questions

q = load_fixture_question("discrete")      # 하나
questions = load_all_fixture_questions()   # 4개, 예/아니오·숫자·단계형·객관식 순서
```

파일을 고치면 `uv run pytest -q tests/test_fixtures.py`로 확인해요.

## zero_shadow/

제0호 대 봇 채점표(F090) 시험용으로, `test-results` 가지(f001bad)의 그림자 봇 예측 `zero/<번호>.json` 8개를 그대로 옮긴 것이에요(F087, 실제 봇 예측, 제출 안 함).

## f096/

숫자형 꼬리 시험(F096, tests/test_numeric_tails.py)용이에요. `46224_reasoning.json`은 12-12 시험 실행(커밋 07ff2e0, Actions 실행 48961542672)
기록에서 꺼낸 46224번(미국 정부 순지출, 400만~1,000만, 두 경계 열림) **실제 AI 예측 답 다섯 개**예요(로그 순서, 글 그대로).
시험 구역에 공개 댓글로 올라간 봇 추론과 같은 글이고, 사람 이름·연락처는 없어요. 다섯 개 모두 끝에 'Percentile 10~90' 여섯 줄이 있어요.
