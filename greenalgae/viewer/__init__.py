# -*- coding: utf-8 -*-
"""⑤ 지도에 얹기 — 구운 GeoTIFF 를 위성지도 위에 올린다.

    layers.py   무엇을 얹나 — 레이어 레지스트리 (파일이 있으면 뜬다)
    render.py   어떻게 그리나 — 색·투명도 (rasterio 를 모른다)
    server.py   라우팅 함수 dispatch() — 녹조누리 서버가 /api/viewer/… 를 넘긴다

얹는 방식(`maptool` / `warp`)은 좌표 문제라 `greenalgae/raster.py` 에 있다.
화면은 web/app (녹조누리 「모델 › 진단 뷰어」) 에 있다 — 독립 서버·화면 폴더는 2026-08-26 에 물러났다.
"""
