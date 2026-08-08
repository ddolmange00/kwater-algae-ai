#!/bin/bash
# 대청호 녹조 뷰어 실행 — Finder에서 이 파일을 더블클릭하면 됩니다.
# (터미널 창이 뜨고, 브라우저가 자동으로 열립니다)

# 이 스크립트가 있는 폴더 기준으로 뷰어 폴더로 이동
BASE="$(cd "$(dirname "$0")" && pwd)"
VIEWER="$BASE/제작 자료/뷰어_2023-08-14"

if [ ! -f "$VIEWER/index.html" ]; then
  echo "오류: 뷰어 폴더를 찾을 수 없습니다: $VIEWER"
  echo "이 .command 파일은 '한국수자원공사프로젝트' 폴더 안에 있어야 합니다."
  read -n 1 -s -r -p "아무 키나 누르면 닫힙니다..."
  exit 1
fi

# 기존에 8900 포트를 쓰던 프로세스가 있으면 정리(포트 충돌 방지)
lsof -tiTCP:8900 -sTCP:LISTEN 2>/dev/null | xargs kill -9 2>/dev/null

echo "===================================="
echo "   대청호 회남 녹조 뷰어"
echo "===================================="
echo "  주소:  http://localhost:8900"
echo "  잠시 후 브라우저가 자동으로 열립니다."
echo ""
echo "  ※ 이 터미널 창을 닫으면 서버가 꺼집니다."
echo "     종료하려면: Ctrl + C"
echo "===================================="
echo ""

cd "$VIEWER" || exit 1

# 1.5초 뒤 브라우저 자동 열기(서버가 뜰 시간 확보)
( sleep 1.5; open "http://localhost:8900" ) &

# 서버 실행 (창을 닫거나 Ctrl+C 전까지 유지)
python3 -m http.server 8900
