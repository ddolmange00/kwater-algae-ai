# -*- coding: utf-8 -*-
"""정합 실패 프레임을 GPS 로 보간한다.

    python src/analysis/frame_align_interp.py --sample 20
    python src/analysis/frame_align_interp.py                 # 전량

왜 필요한가
-----------
프레임을 기관 All.tif 에 직접 정합하면 오차 0.5~1.1 m 로 정확하지만,
**물만 있는 프레임은 특징점이 없어 실패한다**(24일 실측 성공률 78.3%,
실패 프레임의 물 비율 중앙 0.54~1.00). 그런데 우리가 라벨을 옮기려는 게 바로 물이라,
실패분을 버리면 호수 중앙이 비어 **물가 편중된 정답 맵**이 된다.

보간 원리
---------
촬영은 연속 비행이라 GPS 가 있다. 성공한 프레임들로
    (위경도) → (All.tif 픽셀좌표)  상사변환
을 최소제곱으로 풀고, 실패 프레임의 GPS 를 그 변환에 넣어 **중심 위치**를 얻는다.
회전·축척은 시간상 가장 가까운 성공 프레임의 H 에서 가져온다
(같은 측선에서는 기체 자세가 거의 유지되므로).

⚠️ 보간된 H 는 직접 정합보다 부정확하다. 결과에 `방법: 보간` 으로 표시하고,
   나중에 채점할 때 구분할 수 있게 남긴다.
"""

import argparse
import glob
import json
import os
import re
import sys

import numpy as np

import warnings
warnings.filterwarnings("ignore")

from _paths import DERIVED, RAW, ROOT  # noqa: E402

ALIGN = os.path.join(DERIVED, "frame_align")


def read_gps(date):
    """Green 밴드 EXIF 에서 프레임별 GPS. 2019 반사패널 이미지는 제외한다."""
    import tifffile

    def dms(v):
        v = list(v)
        return v[0] / v[1] + (v[2] / v[3]) / 60 + (v[4] / v[5]) / 3600

    out = {}
    for p in sorted(glob.glob(os.path.join(RAW, date, "Green", "*.tif"))):
        fid = re.sub(r"_\d+\.tif$", "", os.path.basename(p))
        try:
            with tifffile.TiffFile(p) as t:
                g = t.pages[0].tags.get(34853)
                e = t.pages[0].tags.get(34665)
                if not g:
                    continue
                v = g.value
                dt = (e.value.get("DateTimeOriginal") if e else "") or ""
                if dt[:4] == "2019" and date[:4] != "2019":
                    continue                      # 반사패널 이미지
                a = v["GPSAltitude"]
                out[fid] = {"lat": dms(v["GPSLatitude"]), "lon": dms(v["GPSLongitude"]),
                            "alt": (a[0] / a[1] if isinstance(a, (tuple, list)) else float(a)),
                            "dt": dt}
        except Exception:
            continue
    return out


def center_px(H, w=1200, h=880):
    """프레임 중심이 All.tif 픽셀에서 어디로 가는가."""
    c = np.array([[w / 2, h / 2, 1.0]]).T
    p = np.asarray(H, float) @ c
    return float(p[0, 0] / p[2, 0]), float(p[1, 0] / p[2, 0])


def fit_similarity(src, dst):
    """(N,2)→(N,2) 상사변환 (회전+등방축척+평행이동) 최소제곱."""
    src = np.asarray(src, float); dst = np.asarray(dst, float)
    ms, md = src.mean(0), dst.mean(0)
    S, D = src - ms, dst - md
    H = S.T @ D
    U, _, Vt = np.linalg.svd(H)
    R = Vt.T @ U.T
    if np.linalg.det(R) < 0:
        Vt[-1] *= -1; R = Vt.T @ U.T
    s = (D * (S @ R.T)).sum() / max((S ** 2).sum(), 1e-12)
    t = md - s * (R @ ms)
    return s, R, t


def run_date(date, tag):
    p = os.path.join(ALIGN, f"{date}{tag}.json")
    if not os.path.isfile(p):
        return None
    doc = json.load(open(p, encoding="utf-8"))
    fr = doc["frames"]
    gps = read_gps(date)

    ok = {k: v for k, v in fr.items() if v.get("상태") == "성공" and k in gps}
    bad = [k for k, v in fr.items() if v.get("상태") != "성공" and k in gps]
    if len(ok) < 4 or not bad:
        doc["interp"] = {"성공": len(ok), "보간대상": len(bad), "보간": 0,
                         "사유": "앵커 부족" if len(ok) < 4 else "보간 대상 없음"}
        json.dump(doc, open(p, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
        return doc["interp"]

    # ① GPS → All.tif 픽셀 상사변환 (성공 프레임으로 학습)
    keys = sorted(ok)
    src = np.array([[gps[k]["lon"], gps[k]["lat"]] for k in keys])
    dst = np.array([center_px(ok[k]["H"]) for k in keys])
    s, R, t = fit_similarity(src, dst)
    pred = (s * (src @ R.T)) + t
    res = np.linalg.norm(pred - dst, axis=1)
    med_res = float(np.median(res))

    # ② 실패 프레임: 중심은 GPS 예측, 회전·축척은 가장 가까운 성공 프레임에서
    order = sorted(fr.keys())
    idx_ok = {k: i for i, k in enumerate(order) if k in ok}
    n_int = 0
    for k in bad:
        g = np.array([[gps[k]["lon"], gps[k]["lat"]]])
        cx, cy = ((s * (g @ R.T)) + t)[0]
        i = order.index(k)
        near = min(idx_ok, key=lambda kk: abs(idx_ok[kk] - i))
        Hn = np.asarray(ok[near]["H"], float)
        # 이웃 H 의 중심을 예측 위치로 평행이동만 바꾼다
        nx, ny = center_px(Hn)
        Hi = Hn.copy()
        Hi[0, 2] += (cx - nx) * Hn[2, 2]
        Hi[1, 2] += (cy - ny) * Hn[2, 2]
        fr[k]["H"] = Hi.tolist()
        fr[k]["상태"] = "보간"
        fr[k]["보간기준"] = near
        fr[k]["보간거리"] = int(abs(idx_ok[near] - i))
        n_int += 1

    doc["interp"] = {"성공": len(ok), "보간대상": len(bad), "보간": n_int,
                     "GPS적합_잔차중앙px": round(med_res, 1),
                     "GPS적합_잔차중앙m": round(med_res * 0.255, 1)}
    doc["summary"]["사용가능"] = len(ok) + n_int
    doc["summary"]["사용가능%"] = round((len(ok) + n_int) / max(doc["summary"]["대상"], 1) * 100, 1)
    json.dump(doc, open(p, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    return doc["interp"]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("dates", nargs="*")
    ap.add_argument("--sample", type=int, default=0)
    a = ap.parse_args()
    tag = f"_s{a.sample}" if a.sample else ""
    dates = a.dates or sorted(
        re.sub(r"_s\d+$", "", os.path.splitext(f)[0])
        for f in os.listdir(ALIGN) if f.endswith(".json"))
    dates = sorted(set(dates))

    tot = dict(ok=0, bad=0, int_=0)
    for i, d in enumerate(dates, 1):
        r = run_date(d, tag)
        if not r:
            print(f"[{i}/{len(dates)}] {d} — 정합 결과 없음"); continue
        tot["ok"] += r["성공"]; tot["bad"] += r["보간대상"]; tot["int_"] += r.get("보간", 0)
        print(f"[{i}/{len(dates)}] {d}  직접 {r['성공']} · 보간 {r.get('보간',0)}/{r['보간대상']}"
              + (f"  · GPS적합 잔차 {r.get('GPS적합_잔차중앙m','-')}m" if "GPS적합_잔차중앙m" in r else "")
              , flush=True)
    n = tot["ok"] + tot["bad"]
    print(f"\n전체 {n}장 — 직접 {tot['ok']} + 보간 {tot['int_']} = "
          f"{tot['ok']+tot['int_']} ({(tot['ok']+tot['int_'])/max(n,1)*100:.1f}%)")


if __name__ == "__main__":
    main()
