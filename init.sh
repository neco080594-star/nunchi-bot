#!/usr/bin/env bash
# 기본 시험: 의존성 설치, 문법 검사, 단위 시험, 워크플로 문법, 실전 스위치 확인.
# AI 직원은 출근하면 이걸 먼저 돌려요. 실패하면 새 일보다 이것부터 고쳐요.
set -euo pipefail
cd "$(dirname "$0")"

if ! command -v uv >/dev/null 2>&1; then
  python3 -m pip install --quiet uv --break-system-packages 2>/dev/null || python3 -m pip install --quiet uv
fi

echo "[1/5] 의존성 설치"
uv sync --locked --quiet

echo "[2/5] 문법 검사"
targets="main.py bot_helpers.py"
[ -d bot ] && targets="$targets bot"
[ -d backtest ] && targets="$targets backtest"
uv run python -m compileall -q $targets >/dev/null

echo "[3/5] 단위 시험"
if [ -d tests ]; then
  uv run pytest -q
else
  echo "  tests/ 없음 (F002에서 만들 예정)"
fi

echo "[4/5] 워크플로 문법"
for f in .github/workflows/*.yaml; do
  uv run --with pyyaml python -c "import sys, yaml; yaml.safe_load(open(sys.argv[1], encoding='utf-8'))" "$f"
done

echo "[5/5] 실전 스위치"
live="$(tr -d '[:space:]' < config/live.txt 2>/dev/null || echo missing)"
echo "  config/live.txt = ${live}"
case "$live" in
  on|off) ;;
  *) echo "  실전 스위치 값이 on/off가 아니에요 (파일이 없거나 오타). 기본값은 off예요."; exit 1 ;;
esac

echo "init.sh OK"
