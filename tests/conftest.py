"""시험 공통 설정. 시험은 인터넷과 진짜 키 없이 돌아가야 해요."""
import os
import sys
from pathlib import Path

# 저장소 맨 위 폴더를 import 경로에 넣어서 `bot`, `main`을 불러올 수 있게 해요.
ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

# litellm이 시작할 때 인터넷에서 가격표를 받지 않고, 패키지에 든 가격표를 쓰게 해요.
os.environ.setdefault("LITELLM_LOCAL_MODEL_COST_MAP", "True")

# AskNews 키(F036)가 시험 환경에 있으면 봇 시험이 진짜 AskNews를 부를 수 있어요. 시험은 키 없이 돌아요
# (키 있는 경우는 tests/test_asknews_news.py가 가짜 AskNews로 따로 봐요).
for _name in ("ASKNEWS_CLIENT_ID", "ASKNEWS_SECRET", "ASKNEWS_API_KEY"):
    os.environ.pop(_name, None)
