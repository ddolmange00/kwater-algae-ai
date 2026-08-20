# -*- coding: utf-8 -*-
"""샘플 현장 자료 — **전부 지어낸 값이다.** 실제 자료가 들어오면 이 파일을 지운다.

받아야 할 것 세 가지가 아직 없다.

    감시지점  취수탑·상수원 보호구역 좌표          → config/sites.json
    인력      대응반 편성·연락망                   → ops/crew.json
    장비      조류제거선·살수장치·물순환장치 좌표  → ops/assets.json

지어낸 값이 화면에서 진짜처럼 보이면 안 되므로 모든 행에 `"sample": true` 를 박고,
앱은 그것을 **샘플 배지**로 그린다. 좌표는 20230831 비행 범위 안의 물 위에서 골랐다
(반경 안에 물이 없으면 지점 통계가 비어 화면이 이상해진다).
"""
from __future__ import annotations

from . import store

SITES = [
    {"id": "S1", "name": "회남 취수탑", "kind": "취수탑",
     "lat": 36.441018, "lon": 127.576220, "radius_m": 300, "sample": True,
     "note": "샘플 좌표 — 실제 취수탑 위치로 교체해야 합니다"},
    {"id": "S2", "name": "회남수역 상류 감시점", "kind": "감시점",
     "lat": 36.436664, "lon": 127.573210, "radius_m": 300, "sample": True},
    {"id": "S3", "name": "회남대교 하류 감시점", "kind": "감시점",
     "lat": 36.433083, "lon": 127.572282, "radius_m": 300, "sample": True},
]

CREW = [
    {"id": "C1", "name": "대응 1반", "role": "수거·방제", "people": 4, "boat": "조류제거선 1호",
     "status": "대기", "lat": 36.440300, "lon": 127.575200, "tel": "내선 1201", "sample": True},
    {"id": "C2", "name": "대응 2반", "role": "살수·순환", "people": 3, "boat": None,
     "status": "대기", "lat": 36.436100, "lon": 127.572600, "tel": "내선 1202", "sample": True},
    {"id": "C3", "name": "수질 점검반", "role": "채수·측정", "people": 2, "boat": "점검선",
     "status": "대기", "lat": 36.433800, "lon": 127.571900, "tel": "내선 1211", "sample": True},
    {"id": "C4", "name": "장비 정비반", "role": "장비 점검", "people": 2, "boat": None,
     "status": "대기", "lat": 36.434900, "lon": 127.578000, "tel": "내선 1220", "sample": True},
]

ASSETS = [
    {"id": "A1", "name": "조류제거선 1호", "kind": "조류제거선", "state": "가동",
     "lat": 36.440300, "lon": 127.575200, "sample": True},
    {"id": "A2", "name": "살수장치 A", "kind": "살수장치", "state": "정지",
     "lat": 36.437600, "lon": 127.574400, "sample": True},
    {"id": "A3", "name": "물순환장치 B", "kind": "물순환장치", "state": "가동",
     "lat": 36.435200, "lon": 127.573100, "sample": True},
    {"id": "A4", "name": "수면차단막 C", "kind": "수면차단막", "state": "설치",
     "lat": 36.432600, "lon": 127.571400, "sample": True},
]


def run(force=False, log=print):
    for name, rows in (("sites", SITES), ("crew", CREW), ("assets", ASSETS)):
        if force or not store.load(name):
            store.save(name, rows)
            log("  샘플 %s %d건" % (name, len(rows)))
    if force or store.load("tickets") == []:
        store.save("tickets", store.load("tickets") or [])
