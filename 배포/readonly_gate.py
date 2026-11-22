# -*- coding: utf-8 -*-
"""녹조누리 공개용 읽기 전용 관문.

    python readonly_gate.py            127.0.0.1:8090 → 127.0.0.1:8014

왜 필요한가
-----------
녹조누리 서버는 인증이 없다(web/api/server.py 머리말이 그렇게 적고 있다). 그리고
POST 중에 서버 PC 자체를 조작하거나 원격 GUI 를 띄우는 것들이 있다:

    /api/setup/install    서버에 임의 패키지 설치
    /api/restart          서버 재시작
    /api/browse           OS 폴더 선택창을 서버 화면에 띄움
    /api/raw/prepare      서버 화면에 탐색기(explorer.exe)를 띄움
    /api/label/reveal     〃
    /api/label/browse     OS 폴더 선택창을 서버 화면에 띄움
    /api/label/raw        원본 데이터 폴더 경로 자체를 바꿈 (인프라 설정)
    /api/train/*          실제 모델 학습 시작·중단·적용 — 몇 시간 GPU 점유 + 운영 모델 교체

바깥에 그대로 열면 링크를 아는 누구나 이걸 부를 수 있다. 이 관문은 **GET·HEAD** 와
위 목록 밖의 **POST 전부**를 통과시키고(2026-09-18 대표님 명시 지시 — "설치·탐색·
재시작 빼고 나머지 전부 열어라"), 위 목록만 403 으로 끊는다. 원본 서버는 손대지
않는다 — 앞에 세우기만 한다.

허용한 POST 를 넘길 때는 브라우저가 보낸 `Origin`·`Host` 를 그대로 넘기지 않는다
(urllib 가 목적지 기준으로 새로 만든다) — 원본 서버의 CSRF 가드(127.0.0.1 바인드는
Host 가 loopback 이어야 통과)를 그대로 통과시키기 위해서다.

돌고 있는 산출 작업을 멈추지 않으려면 원본 서버를 다시 띄우면 안 되므로,
차단은 반드시 이 바깥층에서 한다.
"""
from __future__ import annotations

import os
import re
import sys
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

UP = os.environ.get("GATE_UPSTREAM", "http://127.0.0.1:8014")
PORT = int(os.environ.get("GATE_PORT", "8090"))
# 포트포워딩으로 바깥에 열 때는 0.0.0.0 이어야 공유기가 넘긴 요청을 받는다.
# 기본값을 127.0.0.1 로 두는 이유 = 실수로 열리지 않게 (여는 것은 명시적 선택이어야 한다)
HOST = os.environ.get("GATE_HOST", "127.0.0.1")
FULL_OPEN = os.environ.get("GATE_FULL_OPEN", "0").strip().lower() in {"1", "true", "yes", "on"}

# 응답을 그대로 넘기면 안 되는 것들 (연결 단위 헤더)
HOP = {"connection", "keep-alive", "transfer-encoding", "upgrade",
       "proxy-authenticate", "proxy-authorization", "te", "trailer"}

DENY_BODY = (
    '<!doctype html><meta charset="utf-8">'
    '<title>읽기 전용</title>'
    '<div style="font:16px/1.6 system-ui;padding:48px;max-width:40em;margin:auto">'
    '<h1 style="font-size:20px">이 조작은 여기서 못 합니다</h1>'
    '<p>패키지 설치·서버 재시작·PC 폴더 탐색·모델 학습 같은 조작은 운영 PC 에서만 '
    '됩니다. 그 외 보기·전처리·산출 실행·지시 등록은 이 링크로도 됩니다.</p></div>'
).encode("utf-8")


class Gate(BaseHTTPRequestHandler):
    server_version = "algae-readonly"
    protocol_version = "HTTP/1.1"

    def log_message(self, *a):
        pass

    def _deny(self):
        self.send_response(403)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(DENY_BODY)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(DENY_BODY)

    def _pass(self, want_body=True):
        self._proxy("GET", None, want_body)

    def _proxy(self, method, body, want_body=True):
        url = UP + self.path
        req = urllib.request.Request(url, data=body, method=method)
        # 브라우저가 준 것 중 안전한 것만 넘긴다 — Origin·Host 는 일부러 뺀다
        # (원본 서버 CSRF 가드가 Host==loopback 을 요구한다; urllib 기본값을 쓴다)
        for k in ("Accept", "Accept-Language", "Range", "If-None-Match", "If-Modified-Since", "X-Nuri-User"):
            v = self.headers.get(k)
            if v:
                req.add_header(k, v)
        if body is not None:
            ct = self.headers.get("Content-Type")
            if ct:
                req.add_header("Content-Type", ct)
        try:
            with urllib.request.urlopen(req, timeout=120) as r:
                body = r.read() if want_body else b""
                self.send_response(r.status)
                for k, v in r.headers.items():
                    if k.lower() in HOP or k.lower() == "content-length":
                        continue
                    self.send_header(k, v)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                if want_body:
                    self.wfile.write(body)
        except urllib.error.HTTPError as e:
            body = e.read() or b""
            self.send_response(e.code)
            self.send_header("Content-Type", e.headers.get("Content-Type", "text/plain"))
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
        except OSError:
            msg = "원본 서버에 연결하지 못했습니다".encode("utf-8")
            self.send_response(502)
            self.send_header("Content-Type", "text/plain; charset=utf-8")
            self.send_header("Content-Length", str(len(msg)))
            self.end_headers()
            self.wfile.write(msg)

    def do_GET(self):
        self._pass(True)

    def do_HEAD(self):
        self._pass(False)

    # PC 조작·원격 GUI·운영 모델 교체 부류만 막고, 나머지 POST 는 다 통과시킨다
    # (2026-09-18 대표님 지시 — 파일 머리말의 목록 참고)
    DENY_POST = {"/api/setup/install", "/api/restart", "/api/browse",
                 "/api/raw/prepare", "/api/label/reveal", "/api/label/browse",
                 "/api/label/raw"}
    DENY_POST_RE = re.compile(r"^/api/train(/.*)?$")

    def _proxy_write(self, method):
        length = int(self.headers.get("Content-Length") or 0)
        body = self.rfile.read(length) if length else b""
        self._proxy(method, body, True)

    def do_POST(self):
        if FULL_OPEN:
            return self._proxy_write("POST")
        path = self.path.split("?", 1)[0]
        if path in self.DENY_POST or self.DENY_POST_RE.match(path):
            return self._deny()
        self._proxy_write("POST")

    def do_PUT(self):
        if FULL_OPEN:
            return self._proxy_write("PUT")
        self._deny()

    def do_PATCH(self):
        if FULL_OPEN:
            return self._proxy_write("PATCH")
        self._deny()

    def do_DELETE(self):
        if FULL_OPEN:
            return self._proxy_write("DELETE")
        self._deny()

    def do_OPTIONS(self):
        if FULL_OPEN:
            return self._proxy_write("OPTIONS")
        self._deny()


def main():
    srv = ThreadingHTTPServer((HOST, PORT), Gate)
    mode = "시연 FULL OPEN" if FULL_OPEN else "제한 관문"
    print("%s  %s:%d  →  %s" % (mode, HOST, PORT, UP), flush=True)
    print("  모든 웹앱 요청 통과" if FULL_OPEN else "  GET·HEAD + POST 거의 전부 통과 · 설치·재시작·탐색·학습만 403", flush=True)
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        print("종료")


if __name__ == "__main__":
    main()
