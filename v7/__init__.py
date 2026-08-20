# -*- coding: utf-8 -*-
"""녹조 오버레이 — map-tool 의 합성 방식으로 굽고, 위성지도 위에 얹는다.

    raw 사진 + 자세  ──compose──▶  GeoTIFF  ──overlay──▶  브라우저

    compose/      ①~④ 굽기 — 자세 · 프레임 · 선별 · 수면평면 · 판정 · 합성
    overlay/      ⑤ 얹기  — 레이어 · 그리기 · HTTP
    algae_ortho/  map-tool(`feature/map-tool` 브랜치)에서 가져온 것. **수정하지 않는다.**
    raster.py     GeoTIFF 입출력 (rasterio 를 아는 곳은 여기뿐)
    paths.py      경로·좌표계 상수

굽는 것과 얹는 것은 **파일로만 만난다**(`out/<날짜>/*.tif`). 서로를 임포트하지 않는다.
"""
