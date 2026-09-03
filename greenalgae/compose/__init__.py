# -*- coding: utf-8 -*-
"""굽기 — raw 사진 + 자세 → 지도에 얹을 GeoTIFF.

    from greenalgae.compose import run
    run("20230831")            →  greenalgae/out/20230831/{map_rgb,score}.tif · meta.json

단계별 파일이 하나씩이다. 순서는 `run.py` 가, 판단은 각 파일이 갖는다.

    pose.py     ① 자세        poses.npz → shots·cam (좌표·카메라 규약을 여기서 맞춘다)
    source.py     프레임 소스   반사율(map-tool) + 왜곡보정
    select.py     프레임 선별   v1 규칙 — map-tool 에 없는 단계인 이유가 파일에 있다
    plane.py    ② 수면 평면    map-tool 물화소 NCC 스윕
    run.py      ③④ 조립       판정·합성은 map-tool 코드를 그대로 부른다
"""
from .run import run    # noqa: F401
