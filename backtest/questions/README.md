# 과거 문제 모음 (backtest/questions)

과거 문제 채점에 쓸, 이미 해결된 Metaculus 문제를 모으는 곳이에요 (F011).

## 모으기

```bash
METACULUS_TOKEN=... uv run python -m backtest.collect --count 5
# 요약 파일도 만들려면: --summary collect_latest.md
```

- 최근에 해결된 문제부터 예/아니오·숫자·단계형·객관식 4가지만 받아요.
- 문제 하나가 파일 하나예요: `<글 번호>.json`
- 묶음 문제, 날짜형, 취소·애매로 끝난 문제, 칸이 빠진 문제, 정답 모양이 이상한 문제는 저장하지 않고 까닭만 세요.
- 부탁한 개수를 못 채우면 종료 코드 1로 끝나요.

## 파일 모양

| 칸 | 뜻 |
| --- | --- |
| `format` | `nunchi-backtest-question/1` |
| `post_id`, `question_id` | 글 번호, 문제 번호 |
| `type` | binary, numeric, discrete, multiple_choice |
| `title`, `url` | 제목, 주소 |
| `open_time`, `close_time`, `resolve_time` | 열림, 마감, 해결 시각(UTC). 채점할 때 `close_time` 뒤의 정보는 쓰면 안 돼요 (미래 엿보기 금지) |
| `resolution` | 정답. 채점할 때만 봐요 |
| `collected_at` | 모은 시각 |
| `post` | 봇에게 줄 문제 원문(API 글 묶음). 정답, 해결 시각, 모두의 예측, 우리 봇의 예전 예측, 마감 뒤 사용자 글(key factors)은 지웠어요 |

`post`는 진짜 봇이 문제를 받을 때와 같은 길로 읽혀요:
`DataOrganizer.get_question_from_post_json(record["post"])`

## 왜 저장소에 안 올리나

Metaculus는 로그인하지 않은 사람에게 해결된 문제의 본문, 해결 기준, 세부 조건, 정답을 비워서 보여 줘요
(2026-12-07 확인: 열린 문제는 보이고 해결된 문제는 모두 비어 있음). 일부러 막아 둔 내용으로 보여서,
공개 저장소인 여기에는 `*.json`을 올리지 않아요(`.gitignore`). 채점은 GitHub Actions 안에서 토큰으로
그때그때 모아서 해요. 올려도 되는지는 감독 확인을 기다려요 (BLOCKED.md).

같은 까닭으로 화면 출력과 요약 파일에는 번호·유형·날짜·제목·글자 수만 적고 본문과 정답 값은 적지 않아요.
