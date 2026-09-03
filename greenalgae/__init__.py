# -*- coding: utf-8 -*-
"""녹조 판정 파이프라인 — 코드는 여기 한 벌이다.

    raw 5밴드 TIFF ──▶ 반사율 ──▶ 자세 ──▶ 합성 ──▶ AI 판정 ──▶ 후처리 ──▶ 색인 ──▶ 화면

    reflect/   ① 반사율   v1 방사보정 + 밴드정합            docs/REFLECT.md
    pose/      ② 자세     6dof SfM → sfm/<날짜>/poses.npz   docs/POSE.md
    compose/   ③ 합성     겹침 평균 + 수면평면 → out/       docs/MAPPING.md
    detect/    ④ AI 판정  v1 1차 U-Net 게이트 × NDCI        docs/DETECT.md
    scum/      ⑤ 후처리   판정이 비워 둔 흰 스컴을 채운다   docs/SCUM.md
    service/   ⑤ 서비스   고정 눈금 · 경보 · 출동 지시      docs/SERVICE.md
    viewer/    진단 뷰어  그날 분위수로 한 장을 잘 보이게
    learn/     학습 체인  전처리 · 라벨링 · 학습 · 평가

    raster.py  GeoTIFF 입출력 (rasterio 를 아는 곳은 여기뿐)
    paths.py   경로 · 좌표계 · 손잡이 (여기서만 정한다)

단계는 **파일로만 만난다** (`out/<날짜>/*.tif` · `data/<판정>/`). 굽는 쪽과 화면 쪽이
서로를 임포트하지 않는다 — 예전에 그 둘이 폴더로 갈려 상수가 네 벌이 됐던 자리다.

진입점 — `build`(굽기) · `detect/infer`(판정) · `scum/apply`(후처리) ·
`index`(색인·경보) · `serve`(서비스) · `view`(진단 뷰어).
"""
