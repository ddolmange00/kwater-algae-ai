# -*- coding: utf-8 -*-
"""캡처 매니페스트 — "이 5개 파일이 한 캡처다"를 **데이터로 고정**한다.

    python tools/manifest.py                 # 전 촬영일
    python tools/manifest.py 20221011        # 한 촬영일

## 왜 필요한가 (DATA.md ⑤)

원본의 **`Rededge`/`Blue`/`Green` 폴더 파일 번호가 다른 밴드와 어긋난 촬영일이 있다.**
같은 번호인데 **다른 캡처**다. 12일 중 4일, 2,286캡처 중 718캡처(31%).

```
IMG_0091   Blue/Green/Red/NIR   23:44:53.842   lat 36.431988  lon 127.583049
           Rededge              23:44:38.845   lat 36.432026  lon 127.581855
                                 └ 15초 전 · 107m 떨어진 다른 지점
```

파일 번호로 5밴드를 모으면 **NDCI 가 100m 떨어진 두 장소를 빼는 셈**이 된다.
밴드 정합으로도 못 고친다 — 겹치는 영역이 없다.
**레거시 `make_dataset.py` 가 정확히 이 실수를 했다.**

## 대처

**원본은 건드리지 않는다** (K-water 납품물 65GB. 게다가 오프셋이 날짜 안에서 가변이라
단순 리넘버링도 불가능하다).

대신 **EXIF 촬영시각으로 묶은 결과를 CSV 로 박아둔다.**
`manifests/<date>.csv` 는 git 에 커밋된다 — 나중에 누가 봐도 "왜 이 파일들이 짝인지" 가 남는다.
K-water 에 보고할 근거자료가 그대로 된다.

## 검증

한 캡처의 5밴드는 **GPS 가 같아야 한다.** 실측:

    파일번호로 묶으면   정상 8일 0.0m  /  어긋난 4일 79~167m  🔴
    촬영시각으로 묶으면  12일 전부 0.0m                       ✅
"""
import argparse
import csv
import os
import sys

import numpy as np
import tifffile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from tools import micasense
from tools.micasense import BAND_ORDER, BAND_SUFFIX

COLS = ["capture", "datetime", "epoch", "lat", "lon", "alt_m",
        "gps_spread_m", "numbering_ok", "blue", "green", "red", "rededge", "nir"]

GPS_TOL_M = 2.0     # 같은 캡처의 5밴드 GPS 이격 허용치. 렌즈는 몇 cm 떨어져 있을 뿐이다.
M_PER_DEG = 110950.0


def _gps_alt(path):
    with tifffile.TiffFile(path) as t:
        tg = t.pages[0].tags
        if "GPSTag" not in tg:
            return None, float("nan")
        g = dict(tg["GPSTag"].value)

    def dms(v):
        return v[0] / v[1] + v[2] / v[3] / 60.0 + v[4] / v[5] / 3600.0

    lat, lon = dms(g["GPSLatitude"]), dms(g["GPSLongitude"])
    if g.get("GPSLatitudeRef") == "S":
        lat = -lat
    if g.get("GPSLongitudeRef") == "W":
        lon = -lon
    alt = micasense._ratio(g["GPSAltitude"]) if "GPSAltitude" in g else float("nan")
    return (lat, lon), alt


def _spread_m(pts):
    lat = np.array([p[0] for p in pts])
    lon = np.array([p[1] for p in pts])
    y = (lat - lat.mean()) * M_PER_DEG
    x = (lon - lon.mean()) * M_PER_DEG * np.cos(np.radians(lat.mean()))
    return float(np.hypot(y, x).max() * 2)


def build(date_dir: str, tol: float = micasense.CAPTURE_TOL):
    """촬영시각으로 5밴드를 묶고, GPS 로 검증한 행들을 만든다."""
    rows, bad = [], []
    for e in micasense.match_captures(date_dir, tol):
        cid = e["cid"]
        pts, alts = [], []
        for b in BAND_ORDER:
            p, a = _gps_alt(e[b])
            if p:
                pts.append(p)
            alts.append(a)
        if len(pts) < 5:
            bad.append((cid, "GPS 없음"))
            continue
        spread = _spread_m(pts)
        if spread > GPS_TOL_M:
            bad.append((cid, f"GPS 이격 {spread:.1f}m"))
            continue

        nums = {b: os.path.basename(e[b]).split("_")[1] for b in BAND_ORDER}
        ok = all(n == cid for n in nums.values())
        rows.append({
            "capture": cid,
            "datetime": _dt(e["Red"]),
            "epoch": f"{e['t']:.3f}",
            "lat": f"{np.mean([p[0] for p in pts]):.7f}",
            "lon": f"{np.mean([p[1] for p in pts]):.7f}",
            "alt_m": f"{np.nanmedian(alts):.1f}",
            "gps_spread_m": f"{spread:.2f}",
            "numbering_ok": "1" if ok else "0",
            **{b.lower(): os.path.relpath(e[b], date_dir).replace("\\", "/") for b in BAND_ORDER},
        })
    return rows, bad


def _dt(path):
    with tifffile.TiffFile(path) as t:
        ex = dict(t.pages[0].tags["ExifTag"].value)
    return str(ex.get("DateTimeOriginal", ""))


def save(path: str, rows) -> None:
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=COLS)
        w.writeheader()
        w.writerows(rows)


def load(path: str):
    with open(path, encoding="utf-8") as f:
        return list(csv.DictReader(f))


def entries(date_dir: str, rows):
    """매니페스트 행 → micasense.read_matched() 가 받는 형태."""
    out = []
    for r in rows:
        e = {"cid": r["capture"], "t": float(r["epoch"]),
             "alt": float(r["alt_m"]), "dt": r["datetime"],
             "numbering_ok": r["numbering_ok"] == "1"}
        for b in BAND_ORDER:
            e[b] = os.path.join(date_dir, r[b.lower()].replace("/", os.sep))
        out.append(e)
    return out


def ensure(date_dir: str, mpath: str, tol: float = micasense.CAPTURE_TOL, quiet: bool = False):
    """매니페스트가 없으면 만들고, 있으면 읽는다. → entries"""
    if not os.path.exists(mpath):
        if not quiet:
            print(f"  매니페스트가 없다 → 생성: {mpath}")
        rows, bad = build(date_dir)
        if not rows:
            raise SystemExit(f"매칭된 캡처가 없다: {date_dir}")
        save(mpath, rows)
        if bad and not quiet:
            print(f"  ⚠️  제외 {len(bad)}장: " + ", ".join(f"IMG_{c}({w})" for c, w in bad[:5]))
    rows = load(mpath)
    mis = sum(1 for r in rows if r["numbering_ok"] == "0")
    if not quiet:
        sp = np.array([float(r["gps_spread_m"]) for r in rows])
        print(f"  매니페스트 {len(rows)}캡처   GPS 이격 최대 {sp.max():.2f}m (허용 {GPS_TOL_M}m)")
        if mis:
            print(f"  🔴 파일번호가 어긋난 캡처 {mis}장 ({100*mis/len(rows):.0f}%) "
                  f"— 번호로 묶었으면 밴드가 다른 지점이 됐다")
    return entries(date_dir, rows)


# ────────────────────────────── CLI ──────────────────────────────
DATES = ["20220812", "20220819", "20220831", "20220916", "20220920", "20221005",
         "20221011", "20221013", "20221015", "20221017", "20221019", "20221021"]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("dates", nargs="*", default=None)
    ap.add_argument("--raw", default="./data/raw_kwater/daecheong_hoenam_2022")
    ap.add_argument("--out", default="./manifests")
    a = ap.parse_args()
    dates = a.dates or DATES

    print("%-10s %7s %7s %9s %9s  %s" %
          ("촬영일", "캡처", "제외", "번호어긋", "GPS최대", "판정"))
    print("-" * 74)
    tot = mis_tot = 0
    for d in dates:
        dd = os.path.join(a.raw, d)
        if not os.path.isdir(dd):
            print("%-10s  폴더 없음" % d)
            continue
        rows, bad = build(dd)
        save(os.path.join(a.out, f"{d}.csv"), rows)
        mis = sum(1 for r in rows if r["numbering_ok"] == "0")
        sp = max(float(r["gps_spread_m"]) for r in rows) if rows else 0.0
        tot += len(rows)
        mis_tot += mis
        print("%-10s %7d %7d %9d %8.2fm  %s" %
              (d, len(rows), len(bad), mis, sp,
               "✅ 정상" if mis == 0 else "🔴 번호 어긋남 → 시각 매칭으로 교정"))

    print("-" * 74)
    print("합계 %d캡처 · 번호 어긋난 캡처 %d (%.1f%%)" % (tot, mis_tot, 100 * mis_tot / max(tot, 1)))
    print(f"\n매니페스트 → {a.out}/   (git 에 커밋한다. 원본은 건드리지 않는다)")


if __name__ == "__main__":
    main()
