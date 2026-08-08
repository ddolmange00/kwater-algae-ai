# -*- coding: utf-8 -*-
"""우리 24개 촬영일의 촬영 시각·태양고도 분포 확인.

    python src/analysis/capture_times.py

왜 보는가
---------
2019 보고서는 촬영 시각이 07:00~18:40 으로 흩어져 있고 날씨도 제각각이다.
보고서 §7.2 는 *"태양고도에 따른 수면의 반사율"* 을 미해결 과제로 남겼고,
2018 원자료 재분석에서는 cycle 간 반사도 절대값이 11.5배 흔들렸다.
**우리 데이터도 같은 조건 편차를 안고 있는지** 원본 EXIF 로 직접 확인한다.

두 가지 함정을 처리한다
-----------------------
① **잔여 프레임** — `IMG_0000`·`IMG_0001` 등 일부 프레임에 **2019년 날짜**가 박혀 있다.
   이전 비행분이 지워지지 않고 섞인 것이다. 폴더 날짜와 EXIF 날짜가 다르면 버린다.

② **타임존** — EXIF `DateTimeOriginal` 은 **UTC** 다. GPSDateStamp/GPSTimeStamp 태그가
   파일에 없어 직접 확인은 불가하지만, 두 증거로 확정했다.

   - 20230919 기록 시각이 05:54~06:12 인데 9월 19일 대전 일출은 약 06:20 KST.
     일출 전에는 반사율 촬영이 성립하지 않는다.
   - 6개 촬영일(20220916·0920·1005·1011·1015·1017)은 EXIF 날짜가 폴더보다 하루 이르고,
     그 시각이 전부 **23시대**다. KST 23시는 야간이라 불가능하지만 **UTC+9 = 다음날 오전 8시대**면
     자연스럽다. 예) 20220916 폴더 → EXIF `2022:09:15 23:36` ~ `09:16 00:00` = KST 09-16 08:36~09:00

   **→ 폴더명(KST 날짜)이 정확하다.** 날짜 비교는 ±1일 허용으로 처리한다.
"""

import glob
import os
import re
import warnings

import numpy as np
import pandas as pd
import tifffile

warnings.filterwarnings("ignore")

from _paths import DERIVED, RAW  # noqa: E402

LAT, LON = 36.436, 127.580          # 대청호 회남 촬영 구역 중심
KST_OFFSET = 9


def solar_elevation(dt_kst, lat=LAT, lon=LON, tz=KST_OFFSET):
    """KST 기준 시각 → 태양고도(도)."""
    doy = dt_kst.dayofyear
    hour = dt_kst.hour + dt_kst.minute / 60 + dt_kst.second / 3600
    decl = 23.45 * np.sin(np.radians(360 * (284 + doy) / 365.0))
    B = np.radians(360 * (doy - 81) / 365.0)
    eot = 9.87 * np.sin(2 * B) - 7.53 * np.cos(B) - 1.5 * np.sin(B)
    lst = hour + (4 * (lon - 15 * tz) + eot) / 60.0
    hra = np.radians(15 * (lst - 12))
    la, de = np.radians(lat), np.radians(decl)
    return float(np.degrees(np.arcsin(np.sin(la) * np.sin(de) +
                                      np.cos(la) * np.cos(de) * np.cos(hra))))


def read_time(path):
    with tifffile.TiffFile(path) as t:
        s = t.pages[0].tags["ExifTag"].value.get("DateTimeOriginal")
    m = re.match(r"(\d{4}):(\d{2}):(\d{2})\s+(\d{2}):(\d{2}):(\d{2})", str(s or ""))
    return pd.Timestamp(*(int(x) for x in m.groups())) if m else None


def main():
    dates = sorted(d for d in os.listdir(RAW) if os.path.isdir(os.path.join(RAW, d)))
    rows, stale_total = [], 0

    for d in dates:
        fs = sorted(glob.glob(os.path.join(RAW, d, "Blue", "*.tif")))
        if not fs:
            continue
        ts, stale = [], 0
        for f in fs:
            t = read_time(f)
            if t is None:
                continue
            # ① 잔여 프레임 배제 — UTC 라 폴더 날짜보다 하루 이를 수 있으므로 ±1일 허용
            if abs((t.normalize() - pd.Timestamp(d)).days) > 1:
                stale += 1
                continue
            ts.append(t)
        if not ts:
            continue
        stale_total += stale
        t0, t1 = min(ts), max(ts)
        k0, k1 = t0 + pd.Timedelta(hours=KST_OFFSET), t1 + pd.Timedelta(hours=KST_OFFSET)
        rows.append({
            "date": d, "frames": len(fs), "stale": stale, "used": len(ts),
            "utc_start": t0.strftime("%H:%M"), "utc_end": t1.strftime("%H:%M"),
            "kst_start": k0.strftime("%H:%M"), "kst_end": k1.strftime("%H:%M"),
            "dur_min": round((t1 - t0).total_seconds() / 60, 1),
            "sun_kst": round(solar_elevation(k0), 1),        # UTC 가정 → KST 변환 후
            "sun_if_kst": round(solar_elevation(t0), 1),     # 기록값을 KST 로 본 경우
        })

    df = pd.DataFrame(rows)
    os.makedirs(DERIVED, exist_ok=True)
    df.to_csv(os.path.join(DERIVED, "capture_times.csv"), index=False, encoding="utf-8-sig")

    print("=" * 96)
    print("우리 24개 촬영일 — 촬영 시각과 태양고도 (대청호 회남 · EXIF DateTimeOriginal=UTC 판정)")
    print("=" * 96)
    print(f"{'촬영일':<10}{'프레임':>6}{'잔여':>5}{'사용':>5}"
          f"{'KST 시작':>9}{'종료':>7}{'소요분':>7}{'태양고도':>9}   (기록을 KST로 볼 때)")
    print("-" * 96)
    for _, r in df.iterrows():
        print(f"{r.date:<10}{r.frames:>6}{r.stale:>5}{r.used:>5}"
              f"{r.kst_start:>9}{r.kst_end:>7}{r.dur_min:>7.0f}{r.sun_kst:>9.1f}°"
              f"   {r.sun_if_kst:>6.1f}°")

    print("-" * 96)
    print(f"잔여(이전 비행) 프레임 총 {stale_total}장 — 폴더 날짜와 EXIF 날짜 불일치로 배제")
    print(f"촬영 시각(KST)   : {df.kst_start.min()} ~ {df.kst_start.max()}")
    print(f"태양고도         : {df.sun_kst.min():.1f}° ~ {df.sun_kst.max():.1f}°  "
          f"(차이 {df.sun_kst.max()-df.sun_kst.min():.1f}°)")
    print(f"비행 소요        : {df.dur_min.min():.0f} ~ {df.dur_min.max():.0f}분")
    neg = int((df.sun_if_kst < 0).sum())
    print(f"\n※ 기록값을 KST 로 보면 {neg}개 촬영일이 태양고도 음수(일출 전)가 되어 성립하지 않는다.")
    print("  → UTC 판정의 근거.")
    print(f"\n저장: {os.path.join(DERIVED, 'capture_times.csv')}")


if __name__ == "__main__":
    main()
