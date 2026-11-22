#!/usr/bin/env bash
# 서버에서 한 번만 돌린다 (우분투/데비안 계열 기준).
#
#     bash 서버_설치.sh
#
# 하는 일
#   /opt/algae 에 풀고 · 파이썬 가상환경(numpy·pillow) 만들고
#   systemd 로 둘을 띄운다:
#       algae-app    127.0.0.1:8014   녹조누리 본체
#       algae-gate   127.0.0.1:8090   읽기 전용 관문 (GET 만 통과)
#   그 앞은 Caddy 가 HTTPS 로 받는다 (Caddyfile 참고).
#
# 왜 관문을 끼우나
#   녹조누리에는 인증이 없고, POST 중에 서버를 조작하는 것들이 있다
#   (/api/setup/install · /api/restart · /api/run · /api/browse).
#   바깥에 그대로 열면 링크를 아는 누구나 부를 수 있다.

set -euo pipefail

APP=/opt/algae
SRC=$(cd "$(dirname "$0")" && pwd)

echo "== 1/5  풀기 =="
sudo mkdir -p "$APP"
sudo tar -xzf "$SRC/algae-viewer.tar.gz" -C "$APP"
sudo cp "$SRC/readonly_gate.py" "$APP/"

echo "== 2/5  파이썬 =="
sudo apt-get update -qq
sudo apt-get install -y -qq python3-venv python3-pip
sudo python3 -m venv "$APP/.venv"
sudo "$APP/.venv/bin/pip" install --quiet --upgrade pip
# numpy·pillow = 화면이 뜨는 최소.
# rasterio 는 드론 RGB 배경 타일에 필요하다 (rgbtiles.bounds_wgs84 가 쓴다).
# torch·opencv 는 넣지 않는다 — 서버는 판정·굽기를 하지 않는다.
sudo "$APP/.venv/bin/pip" install --quiet numpy pillow rasterio

echo "== 3/5  실행 계정 =="
id -u algae >/dev/null 2>&1 || sudo useradd --system --no-create-home --shell /usr/sbin/nologin algae
sudo chown -R algae:algae "$APP"

echo "== 4/5  systemd =="
sudo cp "$SRC/algae-app.service"  /etc/systemd/system/
sudo cp "$SRC/algae-gate.service" /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now algae-app algae-gate

echo "== 5/5  확인 =="
sleep 3
code=$(curl -s -o /dev/null -w '%{http_code}' http://127.0.0.1:8090/ || true)
deny=$(curl -s -o /dev/null -w '%{http_code}' -X POST -d '{}' http://127.0.0.1:8090/api/run || true)
echo "  GET  /          -> $code   (200 이어야 정상)"
echo "  POST /api/run   -> $deny   (403 이어야 정상)"
echo
if [ "$code" = "200" ] && [ "$deny" = "403" ]; then
  echo "됐습니다. 이제 Caddyfile 의 도메인을 서브도메인으로 바꿔 넣고 Caddy 를 띄우십시오:"
  echo "    sudo cp Caddyfile /etc/caddy/Caddyfile && sudo systemctl reload caddy"
else
  echo "확인 실패 — 로그를 보십시오:"
  echo "    journalctl -u algae-app -u algae-gate -n 50 --no-pager"
  exit 1
fi
