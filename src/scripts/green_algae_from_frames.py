#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""낱장 5밴드 원본 프레임 → 녹조 영상(NDCI 히트맵). All.tif(정사합성) 불필요.

우리 팀 비학습 베이스라인:
  ① 밴드 경량 방사보정  rad = (DN - BlackLevel) / (ExposureTime * ISO/100)   ← 밴드 노출·게인차 제거
  ② NDWI 물분리        NDWI = (Green - NIR)/(Green + NIR),  물 = NDWI > 0
  ③ 물에만 녹조지수      NDCI = (RedEdge - Red)/(RedEdge + Red)               (육지 = NaN)
  ④ 컬러 히트맵 PNG 저장 (육지 = 투명)

- 팀원(Haejyn) 레포의 make_dataset 교사 파이프라인과 '같은 로직'이지만, 우리 데이터 경로 +
  rasterio(이미 설치됨, tifffile 불필요)로 구현. 지수는 밴드 '비율'이라 별도 스케일링 불필요.
- 원본 프레임은 좌표가 없으므로(비정사) 결과는 '낱장 히트맵'. 진짜 분포도 지도로 합치려면
  이후 스티칭이 필요(= 팀원 방식과 동일 한계).

사용:
  python scripts/green_algae_from_frames.py 20220812            # 전체
  python scripts/green_algae_from_frames.py 20220812 --limit 8  # 앞 8캡처만(빠른 확인)
  python scripts/green_algae_from_frames.py 20220819 --npy      # NDCI 값(.npy)도 저장
"""
import os, sys, glob, csv, time, argparse, re
import numpy as np
import rasterio
from rasterio.errors import NotGeoreferencedWarning
import warnings; warnings.filterwarnings("ignore", category=NotGeoreferencedWarning)
import matplotlib; matplotlib.use("Agg")
import matplotlib.colors as mcolors
from matplotlib import image as mpimg

# ---- 경로 ----
# 팀원이 다른 날짜 사진으로 테스트: 환경변수 ALGAE_FRAMES 로 프레임 루트 지정.
#   구조 = <ALGAE_FRAMES>/<YYYYMMDD>/{Blue,Green,Red,Rededge,Nir}/IMG_<cid>_<N>.tif
#   ★밴드 파일번호 규약(중요): 카메라 native라 _1=Blue _2=Green _3=Red _4=NIR _5=RedEdge (4·5 뒤바뀜).
# (미지정 시 로컬 개발 경로. iCloud 경로는 오프로드로 학습 중 소실 사고 있어 로컬 SSOT 사용.)
PROJ = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))  # src/scripts/ -> 프로젝트 루트
DATA_ROOT = os.environ.get("ALGAE_FRAMES") or os.path.join(PROJ, "data", "01_raw", "202208120819")
OUT_ROOT = os.path.join(PROJ, "data", "03_derived", "green_from_frames")

# ---- 규약(검증됨) ----
# 원본 프레임 파일명은 카메라 native 번호 → _4=NIR, _5=RedEdge (All.tif와 4·5 뒤바뀜)
SUF = {"Blue": "1", "Green": "2", "Red": "3", "Nir": "4", "Rededge": "5"}
ORDER = ["Blue", "Green", "Red", "Rededge", "Nir"]
NDWI_THR = 0.0
VMIN, VMAX = -0.4, 0.4          # 팀원과 동일 색범위(결과 직접 비교용)
DEFAULT_BLACKLEVEL = 4800.0     # MicaSense 기본값(태그 없을 때 폴백)

cmap = matplotlib.colormaps["RdYlGn"]      # 높을수록(=녹조↑) 초록, 낮으면 빨강
norm = mcolors.Normalize(VMIN, VMAX)

try:
    from PIL import Image
    _HAVE_PIL = True
except Exception:
    _HAVE_PIL = False


def _num(v):
    """rasterio EXIF 문자열('(0.0012375)' / '200')에서 숫자만 뽑기."""
    if v is None:
        return None
    m = re.search(r"-?\d+\.?\d*", str(v))
    return float(m.group()) if m else None


def _blacklevel(path):
    """BlackLevel: TIFF 태그 50714(PIL) 우선, 없으면 기본값."""
    if _HAVE_PIL:
        try:
            with Image.open(path) as im:
                bl = im.tag_v2.get(50714)  # DNG BlackLevel
            if bl is not None:
                arr = np.array(bl, dtype=np.float64).ravel()
                if arr.size:
                    return float(arr.mean())
        except Exception:
            pass
    return DEFAULT_BLACKLEVEL


def load_rad(date_dir, cid, band):
    """한 밴드 프레임 읽어 방사보정된 radiance 반환. 파일 없으면 None."""
    p = os.path.join(date_dir, band, f"IMG_{cid}_{SUF[band]}.tif")
    if not os.path.exists(p):
        return None
    with rasterio.open(p) as s:
        dn = s.read(1).astype(np.float64)
        ex = s.tags(ns="EXIF")
    et = _num(ex.get("EXIF_ExposureTime"))
    iso = _num(ex.get("EXIF_ISOSpeed")) or 100.0
    bl = _blacklevel(p)
    if not et or et <= 0:
        et = 1.0
    return (dn - bl) / (et * (iso / 100.0))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("date", help="비행일 폴더명 (예: 20220812, 20220819)")
    ap.add_argument("--limit", type=int, default=0, help="앞 N캡처만 처리(0=전체)")
    ap.add_argument("--npy", action="store_true", help="NDCI 값 배열(.npy)도 저장")
    a = ap.parse_args()

    date_dir = os.path.join(DATA_ROOT, a.date)
    if not os.path.isdir(date_dir):
        sys.exit(f"[에러] 날짜 폴더 없음: {date_dir}")

    out_dir = os.path.join(OUT_ROOT, a.date)
    os.makedirs(out_dir, exist_ok=True)

    # 캡처 id = Blue 폴더의 IMG_XXXX_1.tif 에서 추출
    cids = [os.path.basename(f).split("_")[1]
            for f in sorted(glob.glob(os.path.join(date_dir, "Blue", "IMG_*_1.tif")))]
    if a.limit:
        cids = cids[:a.limit]
    if not cids:
        sys.exit(f"[에러] Blue 프레임을 못 찾음: {date_dir}/Blue")

    bl_src = "TIFF태그50714(PIL)" if _HAVE_PIL else f"기본값 {DEFAULT_BLACKLEVEL:.0f}(PIL 없음)"
    print(f"[{a.date}] 캡처 {len(cids)}개 처리 → {out_dir}")
    print(f"  보정: rad=(DN-BlackLevel)/(노출*ISO/100)  | BlackLevel 출처: {bl_src}")

    rep = []
    t0 = time.time()
    ok = 0
    for i, cid in enumerate(cids, 1):
        rad = {b: load_rad(date_dir, cid, b) for b in ORDER}
        if any(v is None for v in rad.values()):
            rep.append([cid, "MISSING", "", ""])
            continue

        G, NIR, R, RE = rad["Green"], rad["Nir"], rad["Red"], rad["Rededge"]

        with np.errstate(divide="ignore", invalid="ignore"):  # 0/0 픽셀은 아래 where가 처리
            # ② 수체 분리
            ndwi = np.where((G + NIR) != 0, (G - NIR) / (G + NIR), -1.0)
            water = ndwi > NDWI_THR
            # ③ 물에만 녹조지수
            ndci = np.where((RE + R) != 0, (RE - R) / (RE + R), np.nan)
        y = np.where(water, ndci, np.nan)

        # ④ 컬러 히트맵 PNG (육지=흰색+투명 → PPT 등 흰 배경에 붙여도 깔끔)
        rgba = cmap(norm(np.nan_to_num(y, nan=VMIN)))
        rgba[~water] = [1.0, 1.0, 1.0, 0.0]
        rgba[..., 3] = water.astype(np.float32)
        mpimg.imsave(os.path.join(out_dir, f"IMG_{cid}_green.png"), rgba)
        if a.npy:
            np.save(os.path.join(out_dir, f"IMG_{cid}_ndci.npy"), y.astype(np.float16))

        wf = 100.0 * water.mean()
        mean_idx = float(np.nanmean(ndci[water])) if water.any() else float("nan")
        rep.append([cid, "OK", f"{wf:.1f}", f"{mean_idx:.3f}"])
        ok += 1
        if i % 25 == 0 or i == len(cids):
            print(f"  {i}/{len(cids)}  (경과 {time.time()-t0:.1f}s)")

    # 요약 CSV
    with open(os.path.join(out_dir, "_summary.csv"), "w", newline="", encoding="utf-8-sig") as f:
        w = csv.writer(f)
        w.writerow([f"# {a.date} 낱장프레임 녹조영상: NDWI>{NDWI_THR} 물분리 후 물에만 NDCI=(RedEdge-Red)/(RedEdge+Red)"])
        w.writerow(["capture", "status", "물비율%", "물영역_NDCI평균"])
        w.writerows(rep)

    n_water = [float(r[2]) for r in rep if r[1] == "OK"]
    print(f"\n완료 {ok}/{len(cids)}장  ({time.time()-t0:.1f}s)")
    if n_water:
        print(f"  물비율 평균 {np.mean(n_water):.1f}%  | 출력: {out_dir}")
    print("  ※ 낱장 히트맵입니다(좌표 없음). 진짜 분포도 지도는 이후 스티칭 필요.")


if __name__ == "__main__":
    main()
