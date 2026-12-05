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
