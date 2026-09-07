# -*- coding: utf-8 -*-
"""프레임 미리 읽기 — 합성 루프가 다음 프레임을 요청하기 전에 스레드가 먼저 읽어 둔다.

## 왜 (2026-09-07 실측 · 20220916 · RTX 5070 Ti 노트북)

합성(build.py)은 프레임을 **네 번** 훑는다 — 1차 합성 · 정제 · 보기용 RGB 선택 · 보기용 RGB 합성.
매 순회가 `frames.read(name)` 으로 시작하고, 그 읽기 한 장이 285 ms 다
(tifffile 5장 + 반사율 + 밴드정합 warpPerspective 5회 + 왜곡보정 remap 5회 — 전부 CPU).
투영·보간 커널은 이미 GPU 인데(ortho.py `device()`), 읽기가 직렬이라 GPU 가 그동안 놀았다.
읽기는 GIL 을 놓는 연산(tifffile·cv2)이라 스레드로 겹치면 4개에서 65 ms/장 이 됐다(4.4배).

## 무엇을 보장하나 — **결과는 바이트 단위로 같다**

바꾸는 것은 "언제 읽는가"뿐이다. 순회하는 쪽(ortho.mosaic · blend._clip_pass · rgbview)은
한 줄도 안 고쳤고, 누적 순서·부동소수 연산 순서가 그대로다. 읽기 자체는 결정적이라
스레드에서 읽어도 같은 배열이 나온다. 검증 = 같은 촬영일을 두 경로로 구워 전 산출물 비교
(build.py `--out` 을 달리 주면 된다).

## 어떻게

`undistorted()` 와 같은 방식 — `frames.read` 를 감싼다. 순회 순서(`order` · 네 루프 모두
`sorted(shots)`)를 알고 있으므로, `read(name)` 이 오면 그 뒤 `depth` 장을 스레드풀에 올린다.
같은 이름이 다시 오면(다음 순회) 다시 당긴다. 순서에서 건너뛴 이름(발자국 없음 등)의
future 는 현재 위치보다 앞이면 버린다 — 메모리는 depth 장(장당 25 MB)을 넘지 않는다.

첫 장은 동기로 읽는다 — 반사율 산출기의 게으른 상태(캡처 색인·워프·유효마스크)가
첫 읽기에서 채워지므로, 그것을 스레드 여럿이 동시에 만들지 않게 한다.

    ALGAE_READAHEAD=0   끄면 예전 직렬 읽기 그대로 (비교·문제 추적용)
    ALGAE_READAHEAD=N   스레드 수 (기본 4 — 8은 더 느렸다: 126 ms/장)
"""
from __future__ import annotations

import os
import threading
from concurrent.futures import ThreadPoolExecutor

DEFAULT_WORKERS = 4
DEPTH_PER_WORKER = 2        # 스레드 수 × 이만큼을 앞서 읽는다


def workers():
    v = os.environ.get("ALGAE_READAHEAD", str(DEFAULT_WORKERS))
    try:
        return max(0, int(v))
    except ValueError:
        return DEFAULT_WORKERS


class ReadAhead:
    def __init__(self, frames, order, n_workers):
        self._inner = frames.read
        self._order = list(order)
        self._pos = {n: i for i, n in enumerate(self._order)}
        self._depth = n_workers * DEPTH_PER_WORKER
        self._pool = ThreadPoolExecutor(max_workers=n_workers, thread_name_prefix="readahead")
        self._fut = {}
        self._lock = threading.Lock()
        self._primed = False

    def _schedule(self, idx):
        """idx 뒤 depth 장을 올린다. idx 앞에 남은(건너뛴) future 는 버린다."""
        for name in self._order[idx + 1: idx + 1 + self._depth]:
            if name not in self._fut:
                self._fut[name] = self._pool.submit(self._inner, name)
        for name in [n for n in self._fut if self._pos.get(n, idx + 1) < idx]:
            self._fut.pop(name).cancel()

    def read(self, name):
        if not self._primed:                      # 첫 장은 동기 — 게으른 상태를 한 스레드가 채운다
            self._primed = True
            arr = self._inner(name)
            idx = self._pos.get(name)
            if idx is not None:
                with self._lock:
                    self._schedule(idx)
            return arr
        with self._lock:
            fut = self._fut.pop(name, None)
            idx = self._pos.get(name)
            if idx is not None:
                self._schedule(idx)
        if fut is None:                           # 순서 밖 이름 — 그냥 읽는다
            return self._inner(name)
        return fut.result()

    def close(self):
        with self._lock:
            for f in self._fut.values():
                f.cancel()
            self._fut.clear()
        self._pool.shutdown(wait=False)


def wrap(frames, order, log=None):
    """`frames.read` 를 미리 읽기로 바꾼다. 돌려주는 것은 같은 frames 객체(끄는 손잡이는 .readahead)."""
    n = workers()
    if n <= 0:
        return frames
    ra = ReadAhead(frames, order, n)
    frames.read = ra.read
    frames.readahead = ra
    if log:
        log(f"      미리 읽기 — 스레드 {n}개 · {ra._depth}장 앞서 (ALGAE_READAHEAD=0 이면 끔)")
    return frames
