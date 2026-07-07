#!/usr/bin/env python
# -*- coding: utf-8 -*-
# 페이지3 흐름 + 밴드 경량 방사보정으로 임시정답 라벨 생성 + 학습용 npz 패키징
#   보정: rad = (DN - BlackLevel) / (ExposureTime * (ISO/100))   ← 밴드 게인차 제거
#   ① 5밴드 raw → 보정  ② NDWI 물분리  ③ 물에만 녹조지수  ④ (x, y, cal) 저장
# 사용법: python make_dataset.py <날짜 예:20230814>
import sys, io, os, glob, csv, time
import numpy as np, tifffile
import matplotlib; matplotlib.use("Agg")
import matplotlib, matplotlib.colors as mcolors
from matplotlib import image as mpimg
sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8')

DATE = sys.argv[1] if len(sys.argv) > 1 else "20230814"
ROOT = r"D:\수자원공사_프로젝트\(대청회남) 2023년 다중분광영상"
BASE = os.path.join(ROOT, DATE)
OUT  = rf"D:\수자원공사_프로젝트\dataset\{DATE}"
PREV = os.path.join(OUT, "_preview")
os.makedirs(PREV, exist_ok=True)

SUF = {"Blue":"1","Green":"2","Red":"3","Nir":"4","Rededge":"5"}
ORDER = ["Blue","Green","Red","Rededge","Nir"]   # x 채널 순서 (B,G,R,RE,NIR)
NDWI_THR = 0.0
VMIN, VMAX = -0.4, 0.4
cmap = matplotlib.colormaps["RdYlGn"]; norm = mcolors.Normalize(VMIN, VMAX)

cids = [os.path.basename(f).split("_")[1]
        for f in sorted(glob.glob(os.path.join(BASE, "Blue", "IMG_*_1.tif")))]
print(f"[{DATE}] 캡처 {len(cids)}개 → {OUT}  (밴드 경량 방사보정 적용)")

def load(cid, band):
    """반환: (raw uint16 img, BlackLevel, ExposureTime[s], ISO)"""
    p = os.path.join(BASE, band, f"IMG_{cid}_{SUF[band]}.tif")
    if not os.path.exists(p): return None
    with tifffile.TiffFile(p) as t:
        pg = t.pages[0]
        img = pg.asarray()
        ex = dict(pg.tags["ExifTag"].value)
        et = ex["ExposureTime"]; et = et[0]/et[1]
        iso = ex.get("ISOSpeed", 100)
        bl = pg.tags["BlackLevel"].value if "BlackLevel" in pg.tags else 0
        bl = float(np.mean(bl))
    return img.astype(np.uint16), bl, et, float(iso)

rep=[]; t0=time.time(); ok=0
for i,cid in enumerate(cids,1):
    loaded = {b: load(cid,b) for b in ORDER}
    if any(v is None for v in loaded.values()):
        rep.append([cid,"MISSING","",""]); continue

    x = np.stack([loaded[b][0] for b in ORDER], 0).astype(np.uint16)   # (5,H,W) raw
    # cal[ch] = [BlackLevel, ExposureTime*gain]
    cal = np.array([[loaded[b][1], loaded[b][2]*(loaded[b][3]/100.0)] for b in ORDER], np.float32)  # (5,2)

    # 밴드 경량 방사보정
    def rad(band):
        bl, eg = cal[ORDER.index(band)]
        return (loaded[band][0].astype(np.float64) - bl) / eg
    G, NIR, R, RE = rad("Green"), rad("Nir"), rad("Red"), rad("Rededge")

    # ② 수체 분리 (보정된 밴드 기준)
    ndwi = np.where((G+NIR)!=0, (G-NIR)/(G+NIR), -1.0)
    water = ndwi > NDWI_THR
    # ③ 물에만 녹조지수 (보정된 밴드 기준, 육지=NaN)
    idx = np.where((RE+R)!=0, (RE-R)/(RE+R), np.nan)
    y = np.where(water, idx, np.nan).astype(np.float16)

    np.savez_compressed(os.path.join(OUT, f"IMG_{cid}.npz"), x=x, y=y, cal=cal)

    # 미리보기 PNG (육지=투명, 물=지수색)
    rgba = cmap(norm(np.nan_to_num(y.astype(np.float32), nan=VMIN)))
    rgba[...,3] = water.astype(np.float32)
    mpimg.imsave(os.path.join(PREV, f"IMG_{cid}_label.png"), rgba)

    wf = 100.0*water.mean()
    mean_idx = float(np.nanmean(idx[water].astype(np.float32))) if water.any() else float("nan")
    rep.append([cid,"OK",f"{wf:.1f}", f"{mean_idx:.3f}"])
    ok+=1
    if i%25==0 or i==len(cids): print(f"  {i}/{len(cids)}  (경과 {time.time()-t0:.1f}s)")

with open(os.path.join(OUT,"_인벤토리.csv"),"w",newline="",encoding="utf-8-sig") as f:
    w=csv.writer(f)
    w.writerow([f"# {DATE} 학습데이터셋: x=5밴드raw(5,H,W)uint16, y=녹조지수라벨(H,W)float16(육지=NaN), cal=(5,2)[BL,exp*gain]"])
    w.writerow([f"# 밴드 경량보정 rad=(DN-BL)/(exp*ISO/100) 후: NDWI>{NDWI_THR} 물분리 → 물에만 (RedEdge-Red)/(RedEdge+Red)"])
    w.writerow(["capture","status","물비율%","물영역_지수평균"]); w.writerows(rep)

dt=time.time()-t0
sz=sum(os.path.getsize(os.path.join(OUT,f)) for f in os.listdir(OUT) if f.endswith('.npz'))
print(f"\n완료 {ok}/{len(cids)}장, {dt:.1f}s | npz 총 {sz/1e6:.0f}MB")
