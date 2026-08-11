# -*- coding: utf-8 -*-
"""자세(SfM) — ODM 에서 **자세만** 받아 규격 A 로 저장한다.

우리가 ODM 에서 실제로 쓰는 것은 카메라 자세 하나뿐이다.
메쉬·텍스처·DEM·직교보정은 `ortho.py` 가 평면 투영으로 대신하므로 돌릴 이유가 없다.

★ 최적화 — 주밴드만 넣는다 (2026-08-11 실측, 20230914 · 265캡처)
================================================================
| 조건 | 소요 | 자세 | 재구성 | GPS잔차 중앙 |
|---|---|---|---|---|
| 5밴드 전량 + 기본 품질 | 23.7분 | 265장 | 98.2% | 10.2 m |
| **주밴드(Green)만** | **4.6분** | **265장** | **98.2%** | **9.3 m** |
| 주밴드만 + feature-quality medium | 1.9분 | 256장 | 94.8% | 8.8 m |

**주밴드만으로 5.2배 빨라지는데 정확도 손실이 0이다** — 자세 수·재구성률이 똑같고
GPS 잔차는 오히려 줄었다. ODM 에 5밴드를 주면 밴드정합(ECC)에 20분을 쓰는데,
그 정합은 `preprocess.py` 가 이미 했고 우리는 Green 자세만 쓴다(나머지 밴드는 XMP
`RigRelatives` 로 유도 — 실측 0.02~0.25°, 기선 2cm 라 372m 상공에서 시차는 화소 이하).
= **순수 낭비였다.**

`feature-quality medium` 은 **쓰지 않는다.** 재구성률이 3.4%p 떨어지고 자세 9장을
잃는다. 주밴드만으로 이미 목표(20분)를 크게 밑돌므로 정확도를 팔 이유가 없다.

왜 SfM 이 필요한가 — raw 에 카메라 자세가 없다
---------------------------------------------
XMP 의 `Camera:IrradianceYaw/Pitch/Roll` 과 `DLS:Yaw/Pitch/Roll` 은 **조도센서 자세**다.
카메라 자세로 대신 쓰면 잔차 22.2° = 비행고도 372m 에서 지상 **152m** 오차다(실측).
GPS 는 정확도 1.0m 로 충분하지만 자세가 없어 GPS 만으로는 불가능하다.

품질 게이트
----------
    재구성률 < 0.90        자세를 못 푼 것 — 그 촬영일은 쓸 수 없다
    GPS잔차 p90 > 30 m     위치가 흔들린다 — 판정 격자(9.2m)를 넘는다
"""
from __future__ import annotations

import sys as _sys      # cp949 콘솔에서 유니코드 출력에 죽지 않게 (실측: ✅ 하나로 12일치 처리가 실패)
if hasattr(_sys.stdout, "reconfigure"):
    _sys.stdout.reconfigure(encoding="utf-8", errors="replace")

import datetime as _dt
import json
import os
import re
import shutil
import subprocess
import sys
import time

import numpy as np

PROJ = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
RAW_DIR = os.environ.get("ALGAE_FRAMES", os.path.join(PROJ, "data", "01_raw"))
WORK_ROOT = os.environ.get("ALGAE_ODM_WORK",
                           os.path.join(PROJ, "data", "03_derived", "_odm_work"))
POSE_DIR = os.path.join(PROJ, "data", "03_derived", "pose")

ODM_IMAGE = "opendronemap/odm:latest"
PRIMARY_SUFFIX = 2                 # Green — ODM 이 SfM 을 푸는 밴드
RECIPE = "pose_primary_v1"
ODM_ARGS = ["--project-path", "/datasets",
            "--radiometric-calibration", "camera",
            "--end-with", "opensfm"]

RECON_MIN = 0.90                   # 재구성률 하한
GPS_P90_MAX = 30.0                 # GPS 잔차 p90 상한 (m)
GPS_SHOT_MAX = 40.0                # 이보다 어긋난 **프레임**은 합성에서 뺀다
                                   #   정상 촬영일의 p90 이 11~27 m 라 그 위쪽을 잡는다


def _rodrigues(rv):
    rv = np.asarray(rv, float)
    th = float(np.linalg.norm(rv))
    if th < 1e-12:
        return np.eye(3)
    k = rv / th
    K = np.array([[0, -k[2], k[1]], [k[2], 0, -k[0]], [-k[1], k[0], 0]])
    return np.eye(3) + np.sin(th) * K + (1 - np.cos(th)) * (K @ K)


# ══════════════════════════════════════════════════════════════════════
def load_pose(date: str):
    """규격 A(pose/<날짜>.json) → (카메라, 자세, reference_lla, meta)."""
    p = os.path.join(POSE_DIR, f"{date}.json")
    if not os.path.exists(p):
        raise FileNotFoundError(
            f"자세가 없다: {p}\n"
            f"  만들기 = python -m algae_ortho --date {date}   (자동으로 먼저 푼다)")
    d = json.load(open(p, encoding="utf-8"))
    shots = {k: {"R": np.asarray(v["R"], float), "C": np.asarray(v["C"], float)}
             for k, v in d["shots"].items()}
    return d["camera"], shots, d["reference_lla"], d


def has_pose(date: str) -> bool:
    return os.path.isfile(os.path.join(POSE_DIR, f"{date}.json"))


def _fill_resid_from_exif(meta: dict) -> int:
    """자세 파일에 프레임별 GPS 잔차를 채운다 (EXIF 좌표 ↔ SfM 위치).

    ODM 이 쓴 것과 같은 ENU 규약 — 원점은 자세 파일의 `reference_lla`.
    """
    import pyproj
    import tifffile

    date, ref = meta.get("date"), meta.get("reference_lla") or {}
    shots = meta.get("shots") or {}
    if not date or "latitude" not in ref:
        return 0
    ddir = os.path.join(RAW_DIR, date)
    if not os.path.isdir(ddir):
        return 0
    paths = {}
    for sub in sorted(os.listdir(ddir)):
        d2 = os.path.join(ddir, sub)
        if os.path.isdir(d2):
            for f in os.listdir(d2):
                if f in shots:
                    paths[f] = os.path.join(d2, f)
    geod = pyproj.Geod(ellps="WGS84")
    n = 0
    for name, p in paths.items():
        try:
            with tifffile.TiffFile(p) as tf:
                tg = {t.name: t.value for t in tf.pages[0].tags.values()}
            gp = tg.get("GPSTag") if isinstance(tg.get("GPSTag"), dict) else {}

            def dms(v, r):
                if not isinstance(v, (list, tuple)) or len(v) < 6:
                    return None
                x = v[0] / v[1] + v[2] / v[3] / 60.0 + v[4] / v[5] / 3600.0
                return -x if str(r).upper() in ("S", "W") else x

            lat = dms(gp.get("GPSLatitude"), gp.get("GPSLatitudeRef"))
            lon = dms(gp.get("GPSLongitude"), gp.get("GPSLongitudeRef"))
            if lat is None or lon is None:
                continue
            az, _, d = geod.inv(ref["longitude"], ref["latitude"], lon, lat)
            a = np.deg2rad(az)
            C = np.asarray(shots[name]["C"], float)
            shots[name]["gps_resid"] = round(
                float(np.hypot(d * np.sin(a) - C[0], d * np.cos(a) - C[1])), 2)
            n += 1
        except Exception:
            continue
    return n


def drop_outliers(meta: dict, max_resid: float = GPS_SHOT_MAX, min_keep: float = 0.80):
    """GPS 와 크게 어긋난 프레임만 빼고 나머지를 살린다. (남은 장수, 뺀 장수, 사유)

    ★ 촬영일을 통째로 버리지 않는다
      20230910 은 GPS 잔차 중앙이 9.8 m 로 다른 날(7~11 m)과 같은데 p90 이 67 m 라
      품질 게이트에 걸려 통째로 탈락했다. 실제로는 **일부 프레임만 잘못 배치**된 것이고,
      그 프레임을 빼면 나머지로 정상 산출된다.
      (다른 촬영일도 최대 잔차는 100~470 m 로 흔히 튄다 — 최대값은 판정 기준이 못 된다)

    남는 장수가 min_keep 아래로 떨어지면 그건 일부가 아니라 전체 문제이므로 빼지 않는다.
    """
    shots = meta.get("shots") or {}
    have = [(k, v.get("gps_resid")) for k, v in shots.items() if v.get("gps_resid") is not None]
    if len(have) < 20:
        # 예전 자세 파일에는 프레임별 잔차가 없다. SfM 을 다시 돌리는 대신
        # **EXIF GPS 로 되살린다** — 자세는 그대로 두고 잔차만 계산하는 것이라 몇 초면 된다.
        n = _fill_resid_from_exif(meta)
        have = [(k, v.get("gps_resid")) for k, v in shots.items()
                if v.get("gps_resid") is not None]
        if len(have) < 20:
            return len(shots), 0, f"프레임별 잔차를 못 구했다 (EXIF 대조 {n}장)"
    bad = [k for k, d in have if d > max_resid]
    keep = len(shots) - len(bad)
    if not bad:
        return len(shots), 0, "이상 프레임 없음"
    if keep < len(shots) * min_keep:
        return len(shots), 0, (f"잔차 {max_resid:.0f} m 초과가 {len(bad)}장 "
                               f"({len(bad)/len(shots)*100:.0f}%) — 일부가 아니라 전체 문제")
    for k in bad:
        shots.pop(k, None)
    meta["n_shots"] = len(shots)
    meta["dropped_shots"] = len(bad)
    r = [d for k, d in have if d <= max_resid]
    meta["gps_residual_m"] = {"median": round(float(np.median(r)), 2),
                              "p90": round(float(np.percentile(r, 90)), 2),
                              "max": round(float(np.max(r)), 2)}
    return keep, len(bad), f"잔차 {max_resid:.0f} m 초과 {len(bad)}장 제외"


def check(meta: dict) -> tuple:
    """(통과여부, 사유). 자세를 못 푼 촬영일을 뒤 단계로 넘기지 않는다."""
    rec = (meta.get("sfm") or {}).get("reconstructed_ratio")
    g = (meta.get("gps_residual_m") or {}).get("p90")
    if rec is not None and rec < RECON_MIN:
        return False, f"재구성률 {rec*100:.1f}% < {RECON_MIN*100:.0f}%"
    if g is not None and g > GPS_P90_MAX:
        return False, f"GPS잔차 p90 {g:.1f} m > {GPS_P90_MAX:.0f} m"
    return True, "ok"


# ══════════════════════════════════════════════════════════════════════
def _collect(date: str):
    """촬영일 폴더에서 **주밴드** 프레임만 모은다 (EXIF 촬영일 불일치분 제외).

    ⚠ EXIF DateTimeOriginal 은 UTC 다. 오전 비행은 전날로 찍히므로 **+9시간(KST)** 한 뒤
      폴더 날짜와 비교한다. 이걸 안 하면 5개 촬영일이 통째로 탈락한다(실측).
    """
    import tifffile

    ddir = os.path.join(RAW_DIR, date)
    if not os.path.isdir(ddir):
        raise FileNotFoundError(f"raw 폴더 없음: {ddir}")
    keep, dropped = [], []
    pat = re.compile(rf"IMG_(\d+)_{PRIMARY_SUFFIX}\.tif$", re.I)
    for sub in sorted(os.listdir(ddir)):
        d2 = os.path.join(ddir, sub)
        if not os.path.isdir(d2):
            continue
        for f in sorted(os.listdir(d2)):
            if not pat.search(f):
                continue
            p = os.path.join(d2, f)
            try:
                with tifffile.TiffFile(p) as tf:
                    tg = {t.name: t.value for t in tf.pages[0].tags.values()}
                ex = tg.get("ExifTag") if isinstance(tg.get("ExifTag"), dict) else {}
                dt = ex.get("DateTimeOriginal") or tg.get("DateTime")
                kst = (_dt.datetime.strptime(dt, "%Y:%m:%d %H:%M:%S")
                       + _dt.timedelta(hours=9)).strftime("%Y%m%d") if dt else None
            except Exception:
                kst = None
            (keep if kst == date else dropped).append(p)
    return keep, dropped


def _stage(paths, images_dir):
    """하드링크로 스테이징 — 복사하면 촬영일당 수 GB·수 분이 든다."""
    os.makedirs(images_dir, exist_ok=True)
    n = 0
    for p in paths:
        dst = os.path.join(images_dir, os.path.basename(p))
        if os.path.exists(dst):
            continue
        try:
            os.link(p, dst)
        except OSError:
            shutil.copy2(p, dst)
        n += 1
    return n


def _run_odm(project_dir, log_path):
    host = project_dir.replace("\\", "/")
    cmd = ["docker", "run", "--rm", "-v", f"{host}:/datasets/code", ODM_IMAGE] + ODM_ARGS
    ansi = re.compile(r"\x1b\[[0-9;]*m")
    stage_re = re.compile(r"(Running|Finished) [\w_]+ stage")
    with open(log_path, "w", encoding="utf-8", errors="replace") as lf:
        p = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                             text=True, encoding="utf-8", errors="replace", bufsize=1)
        for line in p.stdout:
            lf.write(line)
            c = ansi.sub("", line).strip()
            if stage_re.search(c):
                print("      " + c[:100], flush=True)
        p.wait()
        return p.returncode


def _extract(project_dir, date, odm_sec, n_used):
    """reconstruction.json → 규격 A.

    z_hint(점군 z 분위수)를 같이 담는다 — 수위가 촬영일마다 다르므로
    `ortho.auto_plane_range` 가 이걸로 수면 탐색 범위를 자동으로 잡는다.
    """
    rp = os.path.join(project_dir, "opensfm", "reconstruction.json")
    if not os.path.isfile(rp):
        raise RuntimeError(f"SfM 산출이 없다: {rp}")
    rec = json.load(open(rp, encoding="utf-8"))[0]
    cam = list(rec["cameras"].values())[0]

    shots, resid, cz = {}, [], []
    for name, s in rec["shots"].items():
        R = _rodrigues(s["rotation"])
        C = -R.T @ np.asarray(s["translation"], float)
        shots[name] = {"R": [[float(v) for v in r] for r in R], "C": [float(v) for v in C]}
        cz.append(float(C[2]))
        if s.get("gps_position"):
            d = float(np.linalg.norm(C - np.asarray(s["gps_position"], float)))
            resid.append(d)
            # ★ 프레임별 잔차를 남긴다 — 촬영일 통계만 남기면 "몇 장이 튀었나"를
            #   알 수 없어 촬영일 통째로 버리게 된다 (20230910 이 그렇게 탈락했다).
            shots[name]["gps_resid"] = round(d, 2)
    pz = np.array([v["coordinates"][2] for v in (rec.get("points") or {}).values()], float)

    def q(a, p):
        return round(float(np.percentile(a, p)), 2) if np.size(a) else None

    # ODM 이 남긴 재구성 통계
    sfm = {}
    st = os.path.join(project_dir, "opensfm", "stats", "stats.json")
    if os.path.isfile(st):
        try:
            j = json.load(open(st, encoding="utf-8"))
            rp_ = j.get("reconstruction_statistics", {})
            sfm = {"shots_reconstructed": rp_.get("reconstructed_shots_count"),
                   "shots_initial": rp_.get("initial_shots_count")}
            if sfm["shots_initial"]:
                sfm["reconstructed_ratio"] = round(
                    sfm["shots_reconstructed"] / sfm["shots_initial"], 4)
        except Exception:
            pass
    if not sfm:
        sfm = {"shots_reconstructed": len(shots), "shots_initial": n_used,
               "reconstructed_ratio": round(len(shots) / max(n_used, 1), 4)}

    return {
        "date": date, "recipe": RECIPE,
        "created_at": _dt.datetime.now().isoformat(timespec="seconds"),
        "camera": {k: cam[k] for k in ("projection_type", "width", "height",
                                       "focal", "k1", "k2") if k in cam},
        "reference_lla": rec["reference_lla"], "shots": shots, "n_shots": len(shots),
        "sfm": sfm,
        "camera_z": {"p5": q(cz, 5), "median": q(cz, 50), "p95": q(cz, 95)},
        "z_hint": {"p1": q(pz, 1), "p5": q(pz, 5), "p25": q(pz, 25), "p50": q(pz, 50),
                   "n_points": int(pz.size)},
        "gps_residual_m": ({"median": q(resid, 50), "p90": q(resid, 90),
                            "max": q(resid, 100)} if resid else None),
        "elapsed_sec": {"odm": round(odm_sec, 1)},
    }


def ensure_pose(date: str, force: bool = False, keep_work: bool = False) -> dict:
    """자세가 없으면 푼다. 있으면 그대로 읽는다. 반환 = 규격 A dict."""
    out = os.path.join(POSE_DIR, f"{date}.json")
    if os.path.exists(out) and not force:
        return json.load(open(out, encoding="utf-8"))

    t0 = time.time()
    keep, dropped = _collect(date)
    print(f"  자세 ① 주밴드 수집 {len(keep)}장 (촬영일 불일치 제외 {len(dropped)})",
          flush=True)
    if len(keep) < 20:
        raise RuntimeError(f"유효 캡처가 {len(keep)}개뿐 — 중단")

    project_dir = os.path.join(WORK_ROOT, date)
    images_dir = os.path.join(project_dir, "images")
    if os.path.isdir(project_dir):
        shutil.rmtree(project_dir, ignore_errors=True)
    _stage(keep, images_dir)
    print(f"  자세 ② ODM (--end-with opensfm · 주밴드만) …", flush=True)
    os.makedirs(POSE_DIR, exist_ok=True)
    log = os.path.join(POSE_DIR, f"{date}.log")
    t_odm = time.time()
    rc = _run_odm(project_dir, log)
    odm_sec = time.time() - t_odm
    if rc != 0:
        raise RuntimeError(f"ODM 실패 (rc={rc}) · 로그 {log} · 작업폴더 보존 {project_dir}")

    meta = _extract(project_dir, date, odm_sec, len(keep))
    meta["elapsed_sec"]["total"] = round(time.time() - t0, 1)
    with open(out, "w", encoding="utf-8") as f:
        json.dump(meta, f, ensure_ascii=False)
    if not keep_work:
        for p in keep:
            d = os.path.join(images_dir, os.path.basename(p))
            if os.path.exists(d):
                try:
                    os.chmod(d, 0o666)
                except OSError:
                    pass
                try:
                    os.remove(d)
                except OSError:
                    pass
        shutil.rmtree(project_dir, ignore_errors=True)

    ok, why = check(meta)
    r = meta.get("gps_residual_m") or {}
    print(f"  자세 ✅ {meta['n_shots']}장 · 재구성 "
          f"{(meta['sfm'].get('reconstructed_ratio') or 0)*100:.1f}% · "
          f"GPS잔차 중앙 {r.get('median')}m · {odm_sec/60:.1f}분"
          + ("" if ok else f"   ⚠ 품질 미달: {why}"), flush=True)
    return meta


if __name__ == "__main__":
    for d in sys.argv[1:]:
        ensure_pose(d, force=True)
