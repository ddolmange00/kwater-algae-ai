# -*- coding: utf-8 -*-
"""All.tif 모자이크가 각 수질 측정소를 덮는지 자동 판정 + 덮으면 그 지점 반사율 추출.
사용법:  python 매칭체크.py [All.tif경로]   (기본: data/01_raw/All.tif)
앞으로 받을 22/23 All.tif마다 이 스크립트를 돌리면, 학습(눈금보정)에 쓸 수 있는지 즉시 알 수 있음."""
import rasterio, numpy as np, sys, math
from rasterio.windows import Window

# 측정 지점(경도, 위도) — 밴드순서 1=Blue 2=Green 3=Red 4=RedEdge 5=NIR
STATIONS = {
 "회남 수질측정망(3008B30, 월1회 Chl-a)": (127.5526, 36.4331),
 "회남 조류경보(3008G30, 주1회 +세포수)": (127.552433, 36.431817),
 "문의 조류경보(3008G50)": (127.501975, 36.508008),
 "추동 조류경보(3008G40)": (127.492347, 36.374867),
}

def check(tif):
    with rasterio.open(tif) as s:
        L,B,R,T = s.bounds.left,s.bounds.bottom,s.bounds.right,s.bounds.top
        nd = s.nodata
        print(f"■ 영상: {tif}")
        print(f"  모자이크 범위: 경도 {L:.5f}~{R:.5f} · 위도 {B:.5f}~{T:.5f}")
        print(f"  {'─'*60}")
        any_in = False
        for name,(lon,lat) in STATIONS.items():
            if not (L<=lon<=R and B<=lat<=T):
                # 영상 중심에서 거리(대략 km)
                cx,cy=(L+R)/2,(B+T)/2
                dkm = math.hypot((lon-cx)*88.9,(lat-cy)*111.0)
                print(f"  ✗ 밖  | {name}  (영상서 약 {dkm:.1f}km)")
                continue
            row,col = s.index(lon,lat)
            win = Window(col-2, row-2, 5, 5)  # 5x5 창
            arr = s.read(window=win, boundless=True, fill_value=nd).astype('float64')
            valid = np.all(arr!=nd,axis=0) & np.all(np.isfinite(arr),axis=0)
            if valid.sum()==0:
                print(f"  △ 경계 | {name}  범위 안이나 유효픽셀 없음")
                continue
            m = [float(np.median(arr[b][valid])) for b in range(arr.shape[0])]
            ndci = (m[3]-m[2])/(m[3]+m[2]+1e-6)
            ndwi = (m[1]-m[4])/(m[1]+m[4]+1e-6)
            any_in = True
            print(f"  ✓ 안!  | {name}")
            print(f"         반사율 median B={m[0]:.3f} G={m[1]:.3f} R={m[2]:.3f} RE={m[3]:.3f} NIR={m[4]:.3f}")
            print(f"         NDCI={ndci:.3f}  NDWI={ndwi:.3f}(>0=물)  → 이 값이 그날 Chl-a 실측과 짝지어 '눈금보정' 1쌍")
        print(f"  {'─'*60}")
        print("  판정: " + ("★ 측정소 덮음 → 눈금보정(학습) 가능" if any_in
              else "✗ 어떤 측정소도 안 덮음 → 이 영상만으론 절대 Chl-a 눈금보정 불가(상대분포도/문헌눈금 대안)"))

if __name__=="__main__":
    tif = sys.argv[1] if len(sys.argv)>1 else "data/01_raw/All.tif"
    check(tif)
