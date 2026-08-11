# -*- coding: utf-8 -*-
"""algae_ortho — raw 드론 사진 → **녹조 심각 구역 지도**.

    from algae_ortho import run_date
    out = run_date("20230914")          # 자세 → 판정 → 합성 → 격자 → 폴리곤

    # 또는 CLI
    uv run python -m algae_ortho --date 20230914


목적을 코드에 박는다 — 정교함이 아니라 **심각 구역의 위치**
==========================================================
이 패키지는 사진측량 산출물을 만들지 않는다. 만들려고 하면 느려지기만 한다.
목표는 하나다 — **"어디가 심각한가"를 9.2m 격자로, 빠르게.**

    ① 판정 해상도는 낮게      격자가 9.2m 인데 0.25m 로 합성할 이유가 없다.
                            1m 로 하면 화소 수가 1/16 이고 격자엔 9×9 화소가 든다.
    ② 전체 RGB 는 안 만든다   613MB·204초. 지도 배경은 저해상도 한 장이면 되고,
                            고해상도는 **클릭한 구역만** 그때 만든다(1~2초).
    ③ 이진화는 표출 직전에만  같은 NDCI 가 연속 AUC 0.8624 → 이진 0.5070 으로 무너진다.


ODM/SfM 에서 무엇을 보완했나 (전부 실측 근거)
============================================
| 문제 | ODM 기본 | 여기서 |
|---|---|---|
| 무특징 수면에서 메쉬가 틀어져 정사영상이 깨진다 | 성긴 3D 메쉬 + 삼각형마다 뷰 선택 | **수면=수평 평면**, 화소마다 직접 투영 (메쉬 없음) |
| 점군 이상치가 정사영상을 늘린다 | 점군으로 경계 산정 | 점군을 **안 쓴다** (20221021 종횡비 1.67 탈락 → 우리는 정상) |
| 겹친 사진이 자산이 아니라 이음매가 된다 | 뷰 하나 선택 | 물은 **전 뷰 가중평균** (겹침 7장 → 잡음 1/√7) |
| 육지에서 평면 가정이 깨져 이중상 | — | 육지는 **최선 뷰 하나만** |
| 밴드정합(ECC)에 20분을 쓴다 | 5밴드 전량 투입 | **주밴드만** 투입 — 정합은 `preprocess.py` 가 이미 했다 |
| 메쉬·텍스처·DEM·직교보정 | 전부 수행 | `--end-with opensfm` — **자세만** 받는다 |
| 수면 높이를 모른다 | DEM 으로 추정 | **평면 스윕 스테레오** (물 화소 NCC) — 외부 수위 자료 불필요 |

실측 수치
    ODM 정사영상 규칙 IoU 0.2739  vs  K-water All.tif 0.4333  (합성이 정보를 63% 로 깎는다)
    이음매 |∇NDCI| 꼬리비 ODM 7.8배  vs  All.tif 4.4배
    피복 우리 55.5%  vs  ODM 30.0%   (20221021 · ODM 이 품질게이트에서 버린 날)
    자세 소요 23.7분 (5밴드) → 주밴드만으로 단축 (실측 진행)


파이프라인 (대표님 구상 4단계와 1:1)
====================================
    1. 폴더에 raw 사진      →  frames.Frames
    2. 모델이 녹조 판단      →  pipeline.score_frames   (엔진 = rule | model)
    3. 합쳐서 2D 지도        →  ortho.mosaic            (@1m — 위치 파악에 충분)
    4. 클릭 → 위성 + RGB     →  ortho.crop_rgb          (그 구역만 @0.25m)

    그 사이에 **자세(SfM)** 가 들어간다 — raw 에 카메라 자세가 없어서다.
    (`Camera:IrradianceYaw` 등은 조도센서 자세다. 실측 잔차 22.2° = 지상 152m 로 못 쓴다)
"""

from .pose import ensure_pose, load_pose                        # noqa: F401
from .frames import Frames                                      # noqa: F401
from .ortho import (auto_plane_range, find_water_plane, mosaic,  # noqa: F401
                    crop_rgb, enu_to_utm_affine)
from .severity import severity_grid, to_polygons                 # noqa: F401
from .pipeline import run_date                                   # noqa: F401

__all__ = ["run_date", "ensure_pose", "load_pose", "Frames", "auto_plane_range",
           "find_water_plane", "mosaic", "crop_rgb", "enu_to_utm_affine",
           "severity_grid", "to_polygons"]

# ── 규격 상수 (바꾸면 검증이 무효가 된다 — 문서/설계/규격_v1_20260811.md) ──
GRID_M = 9.2          # 판정 격자. 정합오차 중앙 2.4m 를 견디는 최소 크기
                      #   (화소 라벨은 자기일치 IoU 0.22~0.45 로 실격 · 9.2m 에서 0.880)
SCORE_RES_M = 1.0     # 판정 합성 해상도. 격자 9.2m 에 9×9 화소면 충분하다
RGB_RES_M = 0.25      # 클릭 확대용 해상도 (그 구역만)
MAP_RES_M = 1.0       # 지도 배경 RGB 해상도
CELL_WATER_MIN = 0.5  # 셀이 물로 인정되는 최소 물화소 비율
UTM = "EPSG:32652"    # 내부 좌표계 (표출은 EPSG:4326)
