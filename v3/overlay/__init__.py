# -*- coding: utf-8 -*-
"""⑤ 지도에 얹기 — 구운 GeoTIFF 를 위성지도 위에 올린다.

    from v3.overlay import serve
    serve()                    →  http://127.0.0.1:8011/

    layers.py   무엇을 얹나 — 레이어 레지스트리 (파일이 있으면 뜬다)
    render.py   어떻게 그리나 — 색·투명도 (rasterio 를 모른다)
    server.py   HTTP 라우팅 (그림도 목록도 모른다)

얹는 방식(`maptool` / `warp`)은 좌표 문제라 `v3/raster.py` 에 있다.
"""
from .server import serve    # noqa: F401
