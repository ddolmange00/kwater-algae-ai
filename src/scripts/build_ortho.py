# -*- coding: utf-8 -*-
"""raw 촬영일 폴더 → 정사영상 1장 (OpenDroneMap 일괄 실행)

    uv run python src/scripts/build_ortho.py --dry                    # 계획만 출력
    uv run python src/scripts/build_ortho.py --dates 20220819         # 1개 촬영일
    uv run python src/scripts/build_ortho.py --dates 20220819 20220831
    uv run python src/scripts/build_ortho.py --all                    # 24일 전량
    uv run python src/scripts/build_ortho.py --all --force            # 이미 있어도 재생성

왜 이 스크립트가 필요한가
------------------------
지금 우리 파이프라인은 K-water가 납품한 `All.tif`(이미 스티칭된 정사영상)에 의존한다.
그러면 **신규 촬영분이 들어와도 우리가 처리할 수 없다** — 남이 만들어준 정사영상이
있어야만 돌아가는 서비스가 된다.

이 스크립트는 그 의존을 끊는다. 입력은 드론이 찍은 개별 사진(raw 프레임)뿐이고,
출력은 좌표가 박힌 정사영상 한 장이다. 사람 개입 0회.

    data/01_raw/<촬영일>/{Blue,Green,Red,Nir,Rededge}/IMG_XXXX_N.tif   (프레임 수천 장)
        ↓  OpenDroneMap (Docker) — SfM으로 사진들의 3차원 위치를 풀고 지도에 눕힘
    data/03_derived/ortho_odm/<촬영일>_odm.tif                          (정사영상 1장)

용어
----
- **정사영상(orthophoto)** : 사진을 지도처럼 위에서 곧게 내려다본 형태로 펴서
  좌표계에 붙인 것. 여러 장을 이어붙여 한 장으로 만든 것이 orthomosaic.
- **SfM (Structure from Motion)** : 겹쳐 찍은 사진들에서 카메라 위치와 지형 형상을
  동시에 역산하는 기법. ODM 내부(OpenSfM)가 이걸 한다.
- **GSD** : 화소 하나가 지상에서 몇 m인지. 작을수록 고해상도.

ODM 옵션 — 왜 이 조합인가 (2026-08-09 실측 근거, 추측 아님)
------------------------------------------------------------
    --radiometric-calibration camera   반사율로 산출. raw 파일에 MicaSense 보정계수가
                                       실제로 들어있는 것을 확인했다.
                                       ⚠ `camera+sun` 은 금지 — ODM은 `Camera:HorizontalIrradiance`
                                       를 찾는데 우리 파일엔 `DLS:` 네임스페이스뿐이고,
                                       일사량 정규화를 넣으면 All.tif 재현이 오히려 나빠졌다.
    --fast-orthophoto                  밀집 3D 재구성을 건너뛴다. 우리는 3D 모델이 필요 없고
                                       시간·RAM이 크게 준다.
    --crop 0                           ★ 가장 중요. ODM 기본값 `--crop 3` 은 점군 외곽에서
                                       3m 안쪽으로 정사영상을 잘라낸다. 그 결과 피복률이
                                       66%까지 떨어졌다(All.tif 대비). 0으로 끄면 96.9%.
                                       실측: 20220812 전체피복 66.37% → 96.91%,
                                             수체피복 61.11% → 98.21%.
    (--auto-boundary 미사용)           카메라 GPS 껍데기(hull)로 한 번 더 잘라낸다.
                                       재구성 성공률에는 영향이 0이고 잘라내기만 한다.
    (--split 미사용)                   ⚠ 절대 쓰지 말 것. 서브모델 분할이 오히려 폭주한다
                                       (문헌 사례: 393장이 72시간). 우리 실측 피크 RAM은
                                       7.63/15.27 GiB로 분할 없이 여유가 있다.

잔여 프레임(2019년 낙동강) 걸러내기 — ⚠ EXIF 시각은 UTC다
----------------------------------------------------------
모든 촬영일 폴더의 `IMG_0000` ~ `IMG_0002` 는 2019-07-22 또는 2019-08-26 낙동강에서
찍힌 남은 프레임이다. GPS가 경남(위도 35.03)이라 대청호(36.43)와 400km 떨어져 있다 —
그대로 넣으면 SfM이 말이 안 되는 위치의 사진을 붙이려다 실패하거나 지오레퍼런싱을 흔든다.

"앞 3장"으로 하드코딩하지 않고 **EXIF 촬영일시가 폴더 날짜와 다른 프레임을 전부** 제외한다.
잔재가 뒤쪽에 섞여 있어도 잡히고, 3장이 아닌 날짜에도 대응된다.

⚠ **여기에 함정이 있다. MicaSense EXIF의 DateTimeOriginal 은 UTC 기준이다.**
오전 비행(KST 08:00~09:00)은 UTC로 **전날 23시대**가 되어, EXIF 날짜를 폴더 이름과
그냥 비교하면 그날 프레임이 통째로 탈락한다. 실측(24일 전수):

    폴더 20220920 → EXIF 174장이 전부 '2022:09:19'  (KST 08:06~08:30)
    폴더 20221011 → EXIF 179장이 전부 '2022:10:10'  (KST 08:33~08:55)

단순 비교로는 20220916·20220920·20221011·20221015·20221017 다섯 날이 0~15캡처로
붕괴한다. 그래서 **EXIF 시각에 +9시간(KST 변환)을 한 뒤** 폴더 날짜와 비교한다.
이렇게 하면 24일 전부 "제외 = 정확히 3캡처(2019년)" 로 깨끗하게 떨어진다.

디스크
------
촬영일당 중간산출물이 7~10 GB 나온다. 성공하면 즉시 지운다(`--keep` 로 유지 가능).
raw 프레임은 복사하지 않고 **하드링크**로 작업폴더에 건다 — 0 byte, 수 초.
(Git Bash의 `ln` 이나 `cp` 는 Windows에서 실제 복사가 되니 쓰지 않는다.)
"""
from __future__ import annotations

import argparse
import datetime as _dt
import json
import os
import re
import shutil
import subprocess
import sys
import time

# ── 경로 (이 파일이 src/scripts/ 에 있으므로 dirname 3번이 프로젝트 루트) ──
PROJ = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
RAW_DIR = os.environ.get("ALGAE_FRAMES", os.path.join(PROJ, "data", "01_raw"))
OUT_DIR = os.path.join(PROJ, "data", "03_derived", "ortho_odm")
# 중간산출물 위치. 10GB씩 쓰므로 여유 있는 볼륨으로 바꾸고 싶으면 환경변수로.
WORK_ROOT = os.environ.get("ALGAE_ODM_WORK", os.path.join(PROJ, "data", "03_derived", "_odm_work"))

N_BANDS = 5
# 밴드 접미사: _1=Blue _2=Green _3=Red _4=NIR _5=RedEdge
# ⚠ All.tif 규약(b4=RedEdge, b5=NIR)과 4·5가 반대다. 여기서는 파일을 옮기기만 하고
#   밴드 해석은 ODM이 EXIF/XMP의 Camera:BandName 으로 직접 한다 — 폴더명·접미사에 의존하지 않는다.
# 폴더 이름(Blue/Green/Red/Nir/Rededge)도 하드코딩하지 않는다 — 납품마다 철자가
# 흔들릴 수 있어서(`Rededge` vs `Rededke`) **접미사 `_N` 로 폴더를 찾아낸다**.
ODM_IMAGE = "opendronemap/odm:latest"

ODM_ARGS = [
    "--project-path", "/datasets",
    "--radiometric-calibration", "camera",
    "--fast-orthophoto",
    "--crop", "0",
]
# 산출물이 이 옵션 조합으로 만들어졌음을 매니페스트에 남긴다.
# 옵션이 바뀌면 이 문자열도 바뀌므로, 예전 옵션으로 만든 tif 를 구분할 수 있다.
RECIPE = "odm_camera_fastortho_crop0_v1"

# ── 레시피 실험 (환경변수) ────────────────────────────────────────────────
# 수면에서 정사영상이 뭉개지는 문제(반변동도 실측: 0.5m 이웃상관이 All.tif 의 2배)를
# 옵션을 바꿔가며 비교하기 위한 통로다. 산출물 이름이 달라져 **운영본을 덮지 않는다.**
#
#     ODM_VARIANT=cutline \
#     ODM_ARGS_OVERRIDE="--radiometric-calibration camera --fast-orthophoto --crop 0 --orthophoto-cutline" \
#     uv run python src/scripts/build_ortho.py --dates 20220916
#         → data/03_derived/ortho_odm/20220916_cutline.tif
#
# 아무것도 안 주면 TAG="odm" 이라 기존 동작과 **바이트 단위로 동일**하다.
TAG = os.environ.get("ODM_VARIANT", "odm").strip() or "odm"
_override = os.environ.get("ODM_ARGS_OVERRIDE", "").strip()
if _override:
    ODM_ARGS = ["--project-path", "/datasets"] + _override.split()
    RECIPE = f"odm_variant_{TAG}"

# ── 자세 전용 모드 (--pose-only) ───────────────────────────────────────────
# 우리 파이프라인이 ODM 에서 실제로 쓰는 것은 **SfM 자세뿐**이다.
# 메쉬·텍스처·DEM·직교보정은 `make_ortho.py` 가 평면 투영으로 대신한다.
#   → `--end-with opensfm` 으로 그 뒤 단계를 통째로 건너뛴다.
#   → 산출은 정사영상이 아니라 `data/03_derived/pose/<촬영일>.json` (규격 A) 이다.
POSE_ARGS = ["--project-path", "/datasets", "--radiometric-calibration", "camera",
             "--end-with", "opensfm"]
POSE_RECIPE = "odm_pose_v1"
POSE_DIR = os.path.join(PROJ, "data", "03_derived", "pose")

# ── 자세 속도 조절 (환경변수) ──────────────────────────────────────────────
# 실측: `--end-with opensfm` 으로 뒤 단계를 다 잘라도 23.7분이었다(20230914, 265캡처).
#       메쉬·텍스처·직교보정은 원래 싼 단계이고 **SfM 자체가 병목**이다.
#       → 줄이려면 SfM 을 손대는 수밖에 없다.
#
#   POSE_PRIMARY_ONLY=1   주밴드(Green, `_2`)만 스테이징한다. 이미지가 1/5 로 줄고,
#                         ODM 의 밴드정합(ECC) 단계가 통째로 사라진다.
#                         ⚠ 우리는 Green 자세만 쓰고(나머지는 XMP RigRelatives 로 유도),
#                           밴드정합은 preprocess.py 가 이미 했으므로 잃는 것이 없다.
#   POSE_QUALITY=medium   `--feature-quality`. 목표 격자가 9.2m 라 cm 급 정확도가 필요 없다.
#                         ⚠ 낮추면 재구성 실패 위험 — 재구성률·GPS잔차를 보고 정할 것.
POSE_PRIMARY_ONLY = os.environ.get("POSE_PRIMARY_ONLY", "").strip() in ("1", "true", "yes")
POSE_QUALITY = os.environ.get("POSE_QUALITY", "").strip()
if POSE_QUALITY:
    POSE_ARGS = POSE_ARGS + ["--feature-quality", POSE_QUALITY]
POSE_PRIMARY_SUFFIX = 2                     # Green — ODM 이 SfM 을 푸는 밴드


# ══════════════════════════════════════════════════════════════════════
# 1. 프레임 수집 — 촬영일이 다른 잔여 프레임 제외
# ══════════════════════════════════════════════════════════════════════
def _exif_datetime(path: str):
    """TIFF에서 DateTimeOriginal(없으면 DateTime)을 'YYYY:MM:DD hh:mm:ss' 로 반환."""
    import tifffile

    with tifffile.TiffFile(path) as tf:
        tags = {t.name: t.value for t in tf.pages[0].tags.values()}
        exif = tags.get("ExifTag")
        if isinstance(exif, dict):
            dt = exif.get("DateTimeOriginal") or exif.get("DateTimeDigitized")
            if dt:
                return dt
        return tags.get("DateTime")


def band_dirs(date_dir: str) -> dict:
    """접미사 `_1`~`_5` 로 밴드 폴더를 찾아낸다 (폴더 이름에 의존하지 않는다).

    반환 = {1: '<...>/Blue', 2: '<...>/Green', ...}
    `Analysis` 처럼 프레임이 아닌 폴더는 자동으로 걸러진다.
    """
    found = {}
    for name in sorted(os.listdir(date_dir)):
        sub = os.path.join(date_dir, name)
        if not os.path.isdir(sub):
            continue
        for f in os.listdir(sub):
            m = re.fullmatch(r"IMG_\d+_([1-9])\.tif", f, re.IGNORECASE)
            if m:
                found.setdefault(int(m.group(1)), sub)
                break  # 폴더당 파일 하나만 보면 어느 밴드인지 알 수 있다
    missing = [i for i in range(1, N_BANDS + 1) if i not in found]
    if missing:
        raise FileNotFoundError(
            f"밴드 폴더를 못 찾음 (접미사 {missing}): {date_dir}\n"
            f"  찾은 것 = { {i: os.path.basename(p) for i, p in sorted(found.items())} }")
    return found


def collect_frames(date: str):
    """촬영일 폴더에서 유효 프레임 목록을 만든다.

    반환 = (keep_paths, drop_stems, stats)
      keep_paths  : 작업폴더로 옮길 파일 경로 (5밴드 전부)
      drop_stems  : 제외된 캡처 ID (예: IMG_0000)
      stats       : 진단용 dict
    """
    ddir = os.path.join(RAW_DIR, date)
    if not os.path.isdir(ddir):
        raise FileNotFoundError(f"raw 폴더 없음: {ddir}")
    bands = band_dirs(ddir)

    # 1번 밴드(Blue)로 캡처 목록을 만들고, 그 캡처의 EXIF 날짜만 읽는다.
    # 5밴드는 같은 순간에 찍히므로 밴드마다 읽을 이유가 없다(5배 절약).
    bdir = bands[1]
    blues = sorted(f for f in os.listdir(bdir) if f.lower().endswith(".tif"))

    keep_stems, drop, kst_times = [], [], []
    for f in blues:
        stem = f.rsplit("_", 1)[0]  # IMG_0000_1.tif → IMG_0000
        raw = str(_exif_datetime(os.path.join(bdir, f)))
        try:
            # EXIF는 UTC → +9h 로 한국시각(KST)으로 바꾼 뒤 폴더 날짜와 비교한다.
            # (이 +9h 가 없으면 오전 비행일이 통째로 탈락한다 — 모듈 docstring 참조)
            kst = _dt.datetime.strptime(raw, "%Y:%m:%d %H:%M:%S") + _dt.timedelta(hours=9)
        except (ValueError, TypeError):
            drop.append((stem, f"시각 파싱 실패: {raw}"))
            continue
        if kst.strftime("%Y%m%d") == date:
            keep_stems.append(stem)
            kst_times.append(kst)
        else:
            drop.append((stem, f"{raw} UTC → KST {kst:%Y-%m-%d %H:%M}"))

    # 캡처마다 5밴드가 다 있는지 확인. 하나라도 빠지면 그 캡처를 통째로 버린다
    # (밴드가 결손된 캡처는 ODM의 멀티스펙트럴 밴드 정렬을 깨뜨린다).
    keep_paths, incomplete = [], []
    for stem in keep_stems:
        group = []
        for i in range(1, N_BANDS + 1):
            p = os.path.join(bands[i], f"{stem}_{i}.tif")
            if os.path.isfile(p):
                group.append(p)
        if len(group) == N_BANDS:
            keep_paths.extend(group)
        else:
            incomplete.append(stem)

    stats = {
        "captures_found": len(blues),
        "captures_used": len(keep_stems) - len(incomplete),
        "frames_used": len(keep_paths),
        "dropped_wrong_date": [s for s, _ in drop],
        "dropped_wrong_date_detail": drop[:5],
        "dropped_incomplete_bands": incomplete,
        # 비행 시각대(KST). 태양고도 → 수면반사(sun glint) 위험과 직결되므로 남긴다.
        "kst_span": (f"{min(kst_times):%Y-%m-%d %H:%M}~{max(kst_times):%H:%M}"
                     if kst_times else None),
    }
    return keep_paths, [s for s, _ in drop], stats


# ══════════════════════════════════════════════════════════════════════
# 2. 스테이징 — 하드링크로 한 폴더에 전 밴드 모으기
# ══════════════════════════════════════════════════════════════════════
def stage(paths, images_dir: str) -> int:
    """ODM은 `<project>/images/` 한 폴더에 전 밴드가 섞여 있기를 요구한다.

    복사하면 촬영일당 3~4GB를 쓰고 몇 분 걸린다. 파일명이 `IMG_0003_1` ~ `_5` 로
    이미 유일하므로 **하드링크**면 충분하다 — 같은 NTFS 볼륨이면 0 byte, 즉시.
    다른 볼륨이면 링크가 안 되므로 복사로 자동 폴백한다.
    """
    os.makedirs(images_dir, exist_ok=True)
    linked = 0
    for src in paths:
        dst = os.path.join(images_dir, os.path.basename(src))
        if os.path.exists(dst):
            continue
        try:
            os.link(src, dst)
        except OSError:
            shutil.copy2(src, dst)
        linked += 1
    return linked


def unstage(paths, images_dir: str) -> int:
    """스테이징한 하드링크를 지운다.

    ⚠ 이게 왜 따로 필요한가 — **raw 원본이 읽기전용(ReadOnly)이라 하드링크도 읽기전용**이고,
    Windows 는 읽기전용 파일을 지우지 못한다. 그냥 `shutil.rmtree(ignore_errors=True)` 를
    쓰면 **조용히 실패해서 `images/` 가 통째로 남는다**(촬영일당 800~1,350개 × 24일).
    실제로 그렇게 남은 적이 있다.

    NTFS 는 파일 속성을 파일 하나에 저장하고 **모든 하드링크가 그 속성을 공유**한다.
    따라서 링크의 ReadOnly 를 끄면 raw 원본의 보호도 같이 풀린다 —
    그래서 **끄고 → 링크만 지우고 → 원본에 즉시 되돌린다**. 원래 읽기전용이 아니었던
    파일에는 손대지 않는다.
    """
    import stat as _stat

    removed = 0
    for src in paths:
        dst = os.path.join(images_dir, os.path.basename(src))
        if not os.path.exists(dst):
            continue
        was_ro = not (os.stat(src).st_mode & _stat.S_IWRITE)
        try:
            if was_ro:
                os.chmod(dst, _stat.S_IWRITE)   # 하드링크 = 원본과 같은 속성
            os.remove(dst)
            removed += 1
        except OSError:
            pass
        finally:
            if was_ro and os.path.exists(src):
                os.chmod(src, _stat.S_IREAD)    # 원본 보호 즉시 복구
    return removed


# ══════════════════════════════════════════════════════════════════════
# 3. ODM 실행
# ══════════════════════════════════════════════════════════════════════
def _run_odm_args(project_dir: str, log_path: str, args: list) -> int:
    """Docker로 ODM을 돌리고 로그를 파일에 남기면서 진행 단계를 화면에 찍는다.

    `-v <project_dir>:/datasets/code` 로 마운트하므로 컨테이너 안에서 프로젝트 이름은
    `code` 가 된다(`--project-path /datasets` 와 짝).
    """
    host = project_dir.replace("\\", "/")
    cmd = ["docker", "run", "--rm", "-v", f"{host}:/datasets/code", ODM_IMAGE] + args
    print("    $ " + " ".join(cmd))

    t0 = time.time()
    # ODM 로그는 수만 줄이라 전부 화면에 뿌리면 못 읽는다. 파일에는 전량 남기고,
    # 화면에는 ①단계 전환 배너 ②오류 만 찍는다.
    # ODM 3.6.1 배너 형식 = `[INFO]    Running <이름> stage` / `Finished <이름> stage`
    ansi_re = re.compile(r"\x1b\[[0-9;]*m")
    stage_re = re.compile(r"(Running|Finished) [\w_]+ stage")
    err_re = re.compile(r"(Traceback|\[ERROR\]|MemoryError|Killed|No such file)")
    with open(log_path, "w", encoding="utf-8", errors="replace") as lf:
        p = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                             text=True, encoding="utf-8", errors="replace", bufsize=1)
        for line in p.stdout:
            lf.write(line)
            clean = ansi_re.sub("", line).strip()
            if stage_re.search(clean) or err_re.search(clean):
                lf.flush()   # 중요한 지점마다 디스크로 내린다 — 중간에 죽어도 로그 끝이 남게
                print(f"      [{time.time() - t0:7.0f}s] {clean[:110]}", flush=True)
        p.wait()
    return p.returncode


# ══════════════════════════════════════════════════════════════════════
# 4. 산출물 확인·정리
# ══════════════════════════════════════════════════════════════════════
def read_stats(project_dir: str) -> dict:
    """OpenSfM 통계에서 '몇 장이 실제로 재구성됐나'를 읽는다.

    재구성률이 낮으면(예: 90% 미만) 그날 영상이 흔들렸거나 겹침이 부족하다는 신호라
    산출물을 그대로 믿으면 안 된다. 그래서 매니페스트에 남긴다.
    """
    out = {}
    for rel in (os.path.join("opensfm", "stats", "stats.json"),
                os.path.join("odm_report", "stats.json")):
        p = os.path.join(project_dir, rel)
        if not os.path.isfile(p):
            continue
        try:
            with open(p, encoding="utf-8") as f:
                s = json.load(f)
        except Exception:
            continue
        rec = s.get("reconstruction_statistics", {})
        if rec:
            out["shots_reconstructed"] = rec.get("reconstructed_shots_count")
            out["shots_initial"] = rec.get("initial_shots_count")
        pf = s.get("point_features", {})
        if pf:
            out["detected_features_median"] = pf.get("detected", {}).get("median")
        break
    if out.get("shots_initial"):
        out["reconstructed_ratio"] = round(out["shots_reconstructed"] / out["shots_initial"], 4)
    return out


def describe_tif(path: str) -> dict:
    """산출 정사영상의 제원(크기·밴드·CRS·GSD·유효면적)을 읽는다."""
    import rasterio

    with rasterio.open(path) as ds:
        desc = list(ds.descriptions)
        info = {
            "width": ds.width, "height": ds.height, "count": ds.count,
            "dtype": str(ds.dtypes[0]), "crs": str(ds.crs),
            "gsd_m": round(abs(ds.transform.a), 6),
            "bounds": [round(v, 3) for v in ds.bounds],
            "band_desc": desc,
            "size_mb": round(os.path.getsize(path) / 1e6, 1),
        }
        # 유효 화소 비율 = "정사영상에 실제로 그림이 있는 면적". 피복률 판정의 근거다.
        # ODM 산출물은 마지막 밴드가 alpha(투명도)이고 description 이 비어 있다.
        # 그 규약이 아닐 경우엔 1번 밴드의 nodata 여부로 대신 판정한다.
        try:
            # 1/8 로 솎아 읽는다 — 원본이 1억 화소라 전량 읽으면 수 GB
            shape = (max(ds.height // 8, 1), max(ds.width // 8, 1))
            if ds.count >= 2 and desc[-1] in (None, "", "alpha", "Alpha"):
                info["valid_basis"] = f"alpha(band {ds.count})"
                arr = ds.read(ds.count, out_shape=shape)
                mask = arr > 0
            else:
                info["valid_basis"] = "band1 != nodata"
                arr = ds.read(1, out_shape=shape, masked=True)
                mask = ~arr.mask if arr.mask is not False else (arr != 0)
            valid = float(mask.mean())
            info["valid_frac"] = round(valid, 4)
            info["valid_km2"] = round(valid * ds.width * ds.height * abs(ds.transform.a) ** 2 / 1e6, 4)
        except Exception as e:
            info["valid_frac_error"] = repr(e)
    return info


def manifest_path(date: str) -> str:
    return os.path.join(OUT_DIR, f"{date}_{TAG}.json")


def is_done(date: str) -> bool:
    """이미 만들어졌는지 판정.

    ⚠ tif 존재만으로 판정하지 않는다 — 예전(auto-boundary·crop 3) 옵션으로 만든
    피복 66% 짜리 tif 가 같은 이름으로 남아 있으면 조용히 건너뛰게 된다.
    **현재 RECIPE + 현재 ODM_ARGS 로 만들었다는 매니페스트가 같이 있어야** 완료로 본다.
    """
    tif = os.path.join(OUT_DIR, f"{date}_{TAG}.tif")
    man = manifest_path(date)
    if not (os.path.isfile(tif) and os.path.isfile(man)):
        return False
    try:
        with open(man, encoding="utf-8") as f:
            m = json.load(f)
        # 이름(RECIPE)만 보지 않고 **실제 옵션 목록까지** 대조한다.
        # RECIPE 문자열을 안 바꾼 채 ODM_ARGS 만 고친 경우에도 구세대를 잡아내기 위해서다.
        return m.get("recipe") == RECIPE and m.get("odm_args") == ODM_ARGS
    except Exception:
        return False


# ══════════════════════════════════════════════════════════════════════
# 5. 촬영일 1개 처리
# ══════════════════════════════════════════════════════════════════════
def _rodrigues(rv):
    import numpy as np
    rv = np.asarray(rv, float)
    th = float(np.linalg.norm(rv))
    if th < 1e-12:
        return np.eye(3)
    k = rv / th
    K = np.array([[0, -k[2], k[1]], [k[2], 0, -k[0]], [-k[1], k[0], 0]])
    return np.eye(3) + np.sin(th) * K + (1 - np.cos(th)) * (K @ K)


def extract_pose(project_dir: str, date: str) -> dict:
    """opensfm/reconstruction.json → 규격 A (data/03_derived/pose/<촬영일>.json).

    같이 저장하는 것
      · 카메라 내부표정(원근 모델)
      · 캡처별 회전행렬 R(world→cam)·카메라중심 C  — 로드리게스를 미리 풀어 둔다
      · reference_lla (국소 ENU 원점)
      · **z_hint** = 점군 z 분위수 → `make_ortho.py` 가 수면 탐색 범위를 자동으로 잡는 데 쓴다
        (수위가 촬영일마다 다르므로 범위를 고정하면 다른 날짜에서 빗나간다)
      · gps_residual = |C − GPS| 분위수 → 자세 품질 판정
    """
    import numpy as np

    rp = os.path.join(project_dir, "opensfm", "reconstruction.json")
    if not os.path.isfile(rp):
        raise RuntimeError(f"SfM 산출이 없다: {rp}")
    with open(rp, encoding="utf-8") as f:
        rec = json.load(f)[0]
    cam = list(rec["cameras"].values())[0]

    shots, resid, cz = {}, [], []
    for name, s in rec["shots"].items():
        R = _rodrigues(s["rotation"])
        C = -R.T @ np.asarray(s["translation"], float)
        shots[name] = {"R": [[float(v) for v in row] for row in R],
                       "C": [float(v) for v in C]}
        cz.append(float(C[2]))
        g = s.get("gps_position")
        if g:
            resid.append(float(np.linalg.norm(C - np.asarray(g, float))))
    pts = rec.get("points") or {}
    pz = np.array([v["coordinates"][2] for v in pts.values()], float) if pts else np.array([])

    q = lambda a, p: (round(float(np.percentile(a, p)), 2) if a.size else None)
    out = {
        "date": date, "recipe": POSE_RECIPE,
        "created_at": _dt.datetime.now().isoformat(timespec="seconds"),
        "camera": {k: cam[k] for k in ("projection_type", "width", "height",
                                       "focal", "k1", "k2") if k in cam},
        "reference_lla": rec["reference_lla"],
        "shots": shots,
        "n_shots": len(shots),
        "camera_z": {"p5": q(np.array(cz), 5), "median": q(np.array(cz), 50),
                     "p95": q(np.array(cz), 95)},
        # 수면 탐색 범위 힌트 — 점군 하위 분위수가 수면·저지대에 가깝다
        "z_hint": {"p1": q(pz, 1), "p5": q(pz, 5), "p25": q(pz, 25), "p50": q(pz, 50),
                   "n_points": int(pz.size)},
        "gps_residual_m": {"median": q(np.array(resid), 50), "p90": q(np.array(resid), 90),
                           "max": q(np.array(resid), 100)} if resid else None,
    }
    return out


def build_pose_only(date: str, keep_work: bool = False) -> dict:
    """raw 촬영일 → SfM 자세만 (규격 S0). 정사영상은 make_ortho.py 가 만든다."""
    t_all = time.time()
    project_dir = os.path.join(WORK_ROOT, date)
    images_dir = os.path.join(project_dir, "images")

    print(f"  [1/4] 프레임 수집·검사 …")
    paths, dropped, fstats = collect_frames(date)
    print(f"        캡처 {fstats['captures_found']} 중 사용 {fstats['captures_used']}"
          f" (프레임 {fstats['frames_used']}장)")
    if fstats["captures_used"] < 20:
        raise RuntimeError(f"유효 캡처가 {fstats['captures_used']}개뿐 — 중단")

    if os.path.isdir(project_dir):
        shutil.rmtree(project_dir, ignore_errors=True)
    use = paths
    if POSE_PRIMARY_ONLY:
        use = [p for p in paths
               if re.search(rf"_{POSE_PRIMARY_SUFFIX}\.tif$", os.path.basename(p), re.I)]
        print(f"  [2/4] 스테이징 — **주밴드만** (POSE_PRIMARY_ONLY) "
              f"{len(paths)} → {len(use)}장")
    else:
        print(f"  [2/4] 스테이징(하드링크) …")
    n = stage(use, images_dir)
    print(f"        {n}개 링크 → {images_dir}")

    print(f"  [3/4] ODM 자세 풀이 (--end-with opensfm) …")
    t_odm = time.time()
    log_path = os.path.join(WORK_ROOT, f"{date}_pose.log")
    rc = _run_odm_args(project_dir, log_path, POSE_ARGS)
    odm_sec = time.time() - t_odm
    print(f"        종료코드 {rc} · {odm_sec / 60:.1f}분")
    if rc != 0:
        raise RuntimeError(f"ODM 실패 (rc={rc}). 로그: {log_path} · 작업폴더 보존: {project_dir}")

    pose = extract_pose(project_dir, date)
    stats = read_stats(project_dir)
    pose["sfm"] = stats
    pose["elapsed_sec"] = {"odm": round(odm_sec, 1), "total": round(time.time() - t_all, 1)}
    os.makedirs(POSE_DIR, exist_ok=True)
    pp = os.path.join(POSE_DIR, f"{date}.json")
    with open(pp, "w", encoding="utf-8") as f:
        json.dump(pose, f, ensure_ascii=False)
    shutil.move(log_path, os.path.join(POSE_DIR, f"{date}.log"))

    print(f"  [4/4] 정리 …")
    if keep_work:
        print(f"        --keep → 유지: {project_dir}")
    else:
        unstage(use, images_dir)
        shutil.rmtree(project_dir, ignore_errors=True)

    r = pose.get("gps_residual_m") or {}
    print(f"  ✅ {pp}  ({os.path.getsize(pp)/1e6:.1f} MB)")
    print(f"     자세 {pose['n_shots']}장 · 재구성 "
          f"{stats.get('reconstructed_ratio', 0) * 100:.1f}%"
          f" · GPS 잔차 중앙 {r.get('median')} m / p90 {r.get('p90')} m")
    print(f"     카메라 z 중앙 {pose['camera_z']['median']} m · "
          f"점군 z p5 {pose['z_hint']['p5']} · p50 {pose['z_hint']['p50']} m")
    print(f"     소요 {odm_sec/60:.1f}분  ← 자세 전용 (전체 파이프라인 대비)")
    return pose


def build_one(date: str, keep_work: bool = False) -> dict:
    t_all = time.time()
    project_dir = os.path.join(WORK_ROOT, date)
    images_dir = os.path.join(project_dir, "images")
    final_tif = os.path.join(OUT_DIR, f"{date}_{TAG}.tif")

    print(f"  [1/5] 프레임 수집·검사 …")
    paths, dropped, fstats = collect_frames(date)
    print(f"        캡처 {fstats['captures_found']} 중 사용 {fstats['captures_used']}"
          f" (프레임 {fstats['frames_used']}장)")
    if dropped:
        det = fstats["dropped_wrong_date_detail"]
        print(f"        제외(촬영일 불일치) {len(dropped)}캡처: {', '.join(dropped[:6])}"
              f"{' …' if len(dropped) > 6 else ''}  예) {det[0][0]}={det[0][1]}")
    if fstats["dropped_incomplete_bands"]:
        print(f"        제외(밴드 결손) {len(fstats['dropped_incomplete_bands'])}캡처")
    if fstats["captures_used"] < 20:
        raise RuntimeError(f"유효 캡처가 {fstats['captures_used']}개뿐 — 중단")

    # 이전 실패 잔재가 있으면 지우고 시작(재실행 안전).
    if os.path.isdir(project_dir):
        print(f"  [2/5] 이전 작업폴더 제거 …")
        shutil.rmtree(project_dir, ignore_errors=True)
    print(f"  [2/5] 스테이징(하드링크) …")
    t = time.time()
    n = stage(paths, images_dir)
    print(f"        {n}개 링크, {time.time() - t:.1f}s → {images_dir}")

    print(f"  [3/5] ODM 실행 (촬영일당 15~35분 소요) …")
    t_odm = time.time()
    log_path = os.path.join(WORK_ROOT, f"{date}_{TAG}.log")
    rc = _run_odm_args(project_dir, log_path, ODM_ARGS)
    odm_sec = time.time() - t_odm
    print(f"        종료코드 {rc} · {odm_sec / 60:.1f}분")

    src_tif = os.path.join(project_dir, "odm_orthophoto", "odm_orthophoto.tif")
    if rc != 0 or not os.path.isfile(src_tif):
        # 실패하면 작업폴더를 남긴다 — 로그를 봐야 원인을 찾는다.
        raise RuntimeError(f"ODM 실패 (rc={rc}). 로그: {log_path} · 작업폴더 보존: {project_dir}")

    print(f"  [4/5] 산출물 이동·검사 …")
    stats = read_stats(project_dir)
    os.makedirs(OUT_DIR, exist_ok=True)
    final_log = os.path.join(OUT_DIR, f"{date}_{TAG}.log")
    for p in (final_tif, final_log):
        # 덮어쓰기 전에 지운다. shutil.move 는 대상이 있으면 rename 이 실패해
        # 통째로 복사(600MB+)로 폴백하므로 느려진다.
        if os.path.exists(p):
            os.remove(p)
    shutil.move(src_tif, final_tif)          # 같은 볼륨이면 rename = 즉시
    shutil.move(log_path, final_log)
    info = describe_tif(final_tif)

    man = {
        "date": date, "recipe": RECIPE, "odm_image": ODM_IMAGE,
        "odm_args": ODM_ARGS,
        "created_at": _dt.datetime.now().isoformat(timespec="seconds"),
        "frames": fstats, "sfm": stats, "raster": info,
        "elapsed_sec": {"odm": round(odm_sec, 1), "total": round(time.time() - t_all, 1)},
    }
    with open(manifest_path(date), "w", encoding="utf-8") as f:
        json.dump(man, f, ensure_ascii=False, indent=2)

    print(f"  [5/5] 중간산출물 정리 …")
    if keep_work:
        print(f"        --keep → 유지: {project_dir}")
    else:
        # 하드링크 먼저 해제 (읽기전용이라 rmtree 가 못 지운다 — unstage 주석 참조).
        # 링크는 0 byte 라 용량 통계에서 빼야 "몇 GB 지웠다"가 거짓말이 되지 않는다.
        n_unlinked = unstage(paths, images_dir)
        sz = _dirsize(project_dir)          # 이제 ODM 산출물만 = 실제 차지하던 용량
        shutil.rmtree(project_dir, ignore_errors=True)
        if os.path.isdir(project_dir):      # 지웠다고 선언하기 전에 실제로 확인한다
            left = sum(len(f) for _, _, f in os.walk(project_dir))
            print(f"        ⚠ 정리 실패 — 파일 {left}개가 남았다: {project_dir}")
        else:
            print(f"        {sz / 1e9:.1f} GB 삭제 (하드링크 {n_unlinked}개 해제 포함)")

    print(f"  ✅ {final_tif}")
    print(f"     {info['width']}×{info['height']} · {info['count']}밴드 · {info['crs']}"
          f" · GSD {info['gsd_m']} m · 유효 {info.get('valid_km2', '?')} km²"
          f" · {info['size_mb']} MB")
    if stats.get("reconstructed_ratio") is not None:
        print(f"     재구성 {stats['shots_reconstructed']}/{stats['shots_initial']}"
              f" = {stats['reconstructed_ratio'] * 100:.2f}%")
    return man


def _dirsize(d: str) -> int:
    tot = 0
    for root, _, files in os.walk(d):
        for f in files:
            try:
                tot += os.path.getsize(os.path.join(root, f))
            except OSError:
                pass
    return tot


# ══════════════════════════════════════════════════════════════════════
# 6. main
# ══════════════════════════════════════════════════════════════════════
def all_dates() -> list:
    if not os.path.isdir(RAW_DIR):
        return []
    out = []
    for d in sorted(os.listdir(RAW_DIR)):
        if not (re.fullmatch(r"\d{8}", d) and os.path.isdir(os.path.join(RAW_DIR, d))):
            continue
        try:
            band_dirs(os.path.join(RAW_DIR, d))   # 5밴드 폴더가 다 있는 날만 대상
        except (FileNotFoundError, OSError):
            continue
        out.append(d)
    return out


def main():
    ap = argparse.ArgumentParser(
        description="raw 촬영일 폴더 → 정사영상 (OpenDroneMap 일괄)",
        formatter_class=argparse.RawDescriptionHelpFormatter)
    g = ap.add_mutually_exclusive_group(required=True)
    g.add_argument("--dates", nargs="+", metavar="YYYYMMDD", help="처리할 촬영일")
    g.add_argument("--all", action="store_true", help="raw 폴더의 촬영일 전량")
    ap.add_argument("--dry", action="store_true", help="계획만 출력하고 끝낸다")
    ap.add_argument("--force", action="store_true", help="이미 만들어졌어도 재생성")
    ap.add_argument("--keep", action="store_true", help="중간산출물(7~10GB)을 지우지 않는다")
    ap.add_argument("--pose-only", dest="pose_only", action="store_true",
                    help="SfM 자세만 푼다 (--end-with opensfm). 정사영상은 "
                         "make_ortho.py 가 만든다. 산출 = pose/<촬영일>.json (규격 A)")
    a = ap.parse_args()

    known = set(all_dates())
    dates = sorted(known) if a.all else list(a.dates)
    bad = [d for d in dates if d not in known]
    if bad:
        ap.error(f"raw 폴더에 없는 촬영일: {bad}\n  가능: {sorted(known)}")

    if a.pose_only:
        # 자세 모드의 완료 판정은 정사영상이 아니라 pose/<날짜>.json 이다.
        todo = dates if a.force else [
            d for d in dates if not os.path.isfile(os.path.join(POSE_DIR, f"{d}.json"))]
    else:
        todo = dates if a.force else [d for d in dates if not is_done(d)]
    skipped = [d for d in dates if d not in todo]

    print("=" * 74)
    print(f"raw      : {RAW_DIR}")
    print(f"작업      : {WORK_ROOT}   (촬영일당 7~10GB, 성공 시 삭제)")
    print(f"산출      : {POSE_DIR if a.pose_only else OUT_DIR}"
          + ("   (자세 전용 — 정사영상은 make_ortho.py 가 만든다)" if a.pose_only else ""))
    print(f"옵션      : {' '.join(POSE_ARGS if a.pose_only else ODM_ARGS)}   "
          f"[{POSE_RECIPE if a.pose_only else RECIPE}]")
    print(f"대상 {len(dates)}일 → 처리 {len(todo)}일 · 건너뜀 {len(skipped)}일")
    if skipped:
        print(f"  건너뜀(이미 완료): {', '.join(skipped)}")
    if todo:
        print(f"  처리: {', '.join(todo)}")
        lo, hi = len(todo) * 15, len(todo) * 35
        rng = f"{lo}~{hi}분" if hi < 90 else f"{lo / 60:.1f}~{hi / 60:.1f}시간"
        print(f"  예상 소요: 촬영일당 15~35분 → 총 {rng}")
    print("=" * 74)

    if a.dry:
        # --dry 에서도 프레임 집계는 실제로 해본다 — "돌려보니 캡처가 0개" 를
        # 몇 시간 뒤에 알게 되는 일을 막는다.
        for d in todo:
            try:
                _, dropped, st = collect_frames(d)
                print(f"  {d}: 캡처 {st['captures_found']} → 사용 {st['captures_used']}"
                      f" (프레임 {st['frames_used']}) · 제외 {len(dropped)}"
                      f" · KST {st['kst_span']}")
            except Exception as e:
                print(f"  {d}: ❌ {e}")
        return 0

    os.makedirs(WORK_ROOT, exist_ok=True)
    os.makedirs(POSE_DIR if a.pose_only else OUT_DIR, exist_ok=True)

    ok, fail, t0 = [], [], time.time()
    for i, d in enumerate(todo, 1):
        el = time.time() - t0
        eta = f" · 남은 예상 {(el / (i - 1)) * (len(todo) - i + 1) / 60:.0f}분" if i > 1 else ""
        print(f"\n{'─' * 74}\n[{i}/{len(todo)}] {d}  (경과 {el / 60:.0f}분{eta})\n{'─' * 74}")
        try:
            (build_pose_only if a.pose_only else build_one)(d, keep_work=a.keep)
            ok.append(d)
        except Exception as e:
            print(f"  ❌ 실패: {e}")
            fail.append((d, str(e)))

    print(f"\n{'=' * 74}\n완료 {len(ok)} · 실패 {len(fail)} · 총 {(time.time() - t0) / 60:.1f}분")
    for d, e in fail:
        print(f"  ❌ {d}: {e}")
    return 1 if fail else 0


if __name__ == "__main__":
    sys.exit(main())
