#!/bin/bash
# 녹조 라벨링 웹앱 실행 — Finder에서 이 파일을 더블클릭하면 됩니다.
# (터미널 창이 뜨고, 브라우저에 라벨링 화면이 자동으로 열립니다)

BASE="$(cd "$(dirname "$0")" && pwd)"
TOOLS="$BASE/녹조라벨링_도구/tools"
DATA="$BASE/팀원_라벨링_5종"
PORT=8765

if [ ! -f "$TOOLS/webapp.py" ]; then
  echo "오류: 라벨링 도구를 찾을 수 없습니다: $TOOLS/webapp.py"
  read -n 1 -s -r -p "아무 키나 누르면 닫힙니다..."
  exit 1
fi

if [ ! -d "$DATA" ]; then
  echo "오류: 데이터 폴더를 찾을 수 없습니다: $DATA"
  read -n 1 -s -r -p "아무 키나 누르면 닫힙니다..."
  exit 1
fi

# 같은 포트를 쓰던 이전 서버가 남아 있으면 정리(포트 충돌 방지)
lsof -tiTCP:$PORT -sTCP:LISTEN 2>/dev/null | xargs kill -9 2>/dev/null

echo "===================================="
echo "   녹조 라벨링 웹앱"
echo "===================================="
echo "  주소:  http://127.0.0.1:$PORT"
echo "  데이터: $DATA"
echo ""
echo "  ※ 이 터미널 창을 닫으면 저장이 안 됩니다."
echo "     종료하려면: Ctrl + C"
echo "===================================="
echo ""

cd "$TOOLS" || exit 1
python3 webapp.py --root "$DATA" --port $PORT
