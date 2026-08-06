# -*- coding: utf-8 -*-
r"""자체 모자이크 — 겹치는 프레임들을 하나의 지오레퍼런싱된 지도로 합친다.

    python v1/tools/mosaic.py 20221013 --out ./mosaic
    python v1/tools/mosaic.py 20221013 --source heat --preds preds/v1 --cell 1.0

왜 이렇게 하는가 (실측 근거는 docs/MOSAIC.md):
    · GPS+자세 메타만으로는 못 붙인다. 짐벌이 없어 직선 구간에서도 총기울기 중앙 13.6°,
      p90 25.6° — 378m 고도에서 나디르로 가정하면 지상오차 91~181m다.
    · 대신 영상은 잘 붙는다. Green 밴드 SIFT로 인접 프레임 RANSAC inlier 중앙 421개,
      88.6%의 쌍이 inlier 50개 이상. 호모그래피 이동량과 GPS 이동량이 중앙 -1.4m로 일치한다.
    → 그래서 상대기하는 전부 영상이 정하고, GPS는 결과를 지도 위에 올리는 앵커로만 쓴다.

파이프라인
    ① 프레임    촬영시각 120초 갭으로 지상패널·2019 잔여 제외 (preprocess.py 와 같은 규칙)
    ② 매칭      SIFT → 시간인접(i±1,i±2) + GPS 근접쌍(측선 간 루프) → RANSAC 호모그래피
    ③ 번들조정  프레임별 '수면평면 호모그래피' 8dof 를 매칭점 재투영오차로 동시 추정
                기준 프레임 고정으로 게이지 고정, GPS 는 약한 prior 로 사영 드리프트만 억제
    ④ 지도정렬  투영 중심 ↔ GPS 로 2D 상사변환(축척·회전·평행이동) → UTM 52N 절대좌표
    ⑤ 합성      격자에 리샘플 후 **픽셀별 중앙값**. 중복도가 중앙 11겹이라 소수 프레임에만
                나타나는 태양반사(sun glint)가 중앙값에서 통계적으로 지워진다.

중요한 두 가지 보정
    렌즈왜곡    XMP PerspectiveDistortion(k1=-0.108) 을 펴지 않으면 모서리에서 ~26px(지상 7m)
                밀린다. 특징점도 리샘플도 전부 왜곡보정 좌표계에서 한다.
    수면평면    특징점은 육상(높은 곳)에서 나오는데 우리가 필요한 건 수면이다. 물가 특징점에
                가중치를 줘 호모그래피 평면을 수면 높이로 당긴다 (--shore-tau, 0 이면 끔).

출력  <out>/<date>/frames.json · matches.npz · poses.npz
      <out>/<date>/<source>_median.tif   GeoTIFF (EPSG:32652 UTM 52N, --cell m 격자)
      <out>/<date>/<source>_median.png   확인용 퀵룩
"""
import argparse
import glob
import json
import math
import os
import re
import sys
import time

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))   # v1/tools/ → 저장소 루트
DEFAULT_RAW = os.path.join(ROOT, "(대청회남) 2022년 다중분광영상")

PANEL_GAP_SEC = 120        # 이 간격 이상 떨어진 캡처 덩어리는 비행 본체가 아니다 (지상 패널)
MIN_FLIGHT_ALT = 300.0     # 이보다 낮은 GPS 고도는 지상 촬영으로 본다 (비행 중앙 ~478m)
PIXEL_PITCH_MM = 3.75e-3   # RedEdge-M 화소 피치
EPSG_UTM52N = 32652

SIGMA_MATCH = 0.5          # 매칭점 재투영 오차 표준편차 (m) — 영상 기하를 신뢰한다
SIGMA_GPS = 100.0          # GPS prior 표준편차 (m) — 약하게. 기울기 때문에 GPS 위치는
                           #   광축이 수면에 닿는 점과 최대 ~180m 어긋난다. 절대위치를 맞추는
                           #   용도가 아니라 사영 드리프트(bowl 현상)만 억제하는 용도다.


# ══════════════════════════════════════════════════════════════════════
#  ① 프레임 메타
# ══════════════════════════════════════════════════════════════════════
def _dms(v):
    return v[0] / v[1] + v[2] / v[3] / 60 + v[4] / v[5] / 3600


def read_frame_meta(path):
    """Green 밴드 TIFF 하나에서 GPS·시각·렌즈 파라미터를 읽는다. 픽셀은 안 읽는다."""
    import tifffile
    with tifffile.TiffFile(path) as t:
        pg = t.pages[0]
        g = pg.tags["GPSTag"].value
        ex = pg.tags["ExifTag"].value
        xmp = pg.tags["XMP"].value
        xmp = xmp.decode("utf-8", "ignore") if isinstance(xmp, bytes) else str(xmp)

        def gx(tag, cast=float):
            m = re.search(rf"<{tag}>([^<]+)</", xmp)
            return cast(m.group(1)) if m else None

        def gseq(tag):
            m = re.search(rf"<{tag}>\s*<rdf:Seq>(.*?)</rdf:Seq>", xmp, re.S)
            return [float(x) for x in re.findall(r"<rdf:li>([^<]+)</", m.group(1))] if m else []

        ts = "%s.%s" % (ex.get("DateTimeOriginal", ""), str(ex.get("SubsecTime", ""))[:6])
        pp = gx("Camera:PrincipalPoint", str) or ""
        pp = [float(v) for v in pp.split(",")] if "," in pp else [None, None]
        return dict(
            path=path,
            name=re.search(r"(IMG_\d+)", os.path.basename(path), re.I).group(1).upper(),
            ts=ts,
            lat=_dms(g["GPSLatitude"]) * (1 if g["GPSLatitudeRef"] == "N" else -1),
            lon=_dms(g["GPSLongitude"]) * (1 if g["GPSLongitudeRef"] == "E" else -1),
            alt=g["GPSAltitude"][0] / g["GPSAltitude"][1],
            f_mm=gx("Camera:PerspectiveFocalLength"),
            pp_mm=pp,
            dist=gseq("Camera:PerspectiveDistortion"),      # [k1,k2,k3,t1,t2] (Pix4D 순서)
            W=pg.imagewidth, H=pg.imagelength,
        )


def _sec(ts):
    m = re.match(r"(\d{4}):(\d+):(\d+) (\d+):(\d+):(\d+)\.(\d*)", ts)
    if not m:
        return None
    day = int(m.group(1)) * 10000 + int(m.group(2)) * 100 + int(m.group(3))
    s = int(m.group(4)) * 3600 + int(m.group(5)) * 60 + int(m.group(6)) + float("0." + (m.group(7) or "0"))
    return day * 86400.0 + s


def list_flight_frames(raw, date, band="Green"):
    """촬영일 폴더 → 비행 본체 프레임만 (시각순). 지상패널·다른 연도 잔여 프레임 제외."""
    # Windows 파일시스템은 대소문자를 구분하지 않아 *.tif 와 *.TIF 가 같은 파일을 둘 다 잡는다.
    # normcase 는 '키'로만 쓰고 경로 자체는 원본을 유지한다 (소문자로 바꾸면 IMG_ 파싱이 깨진다).
    seen = {}
    for pat in ("*.tif", "*.TIF"):
        for p in glob.glob(os.path.join(raw, date, band, pat)):
            seen.setdefault(os.path.normcase(os.path.abspath(p)), p)
    files = [seen[k] for k in sorted(seen)]
    if not files:
        raise SystemExit(f"Green TIFF 를 못 찾았다: {os.path.join(raw, date, band)}")

    fr = []
    for p in files:
        try:
            m = read_frame_meta(p)
        except Exception as e:
            print(f"  [메타 실패] {os.path.basename(p)}: {e}")
            continue
        m["t"] = _sec(m["ts"])
        if m["t"] is not None:
            fr.append(m)
    if not fr:
        raise SystemExit(f"촬영시각을 읽을 수 있는 프레임이 없다: {date}")
    fr.sort(key=lambda r: r["t"])

    # 촬영시각 갭으로 덩어리 분리 → 가장 큰 덩어리만 비행으로 본다 (make_algae_labels.drop_panels 규칙)
    runs, cur = [], [fr[0]]
    for a, b in zip(fr, fr[1:]):
        if b["t"] - a["t"] > PANEL_GAP_SEC:
            runs.append(cur)
            cur = []
        cur.append(b)
    runs.append(cur)
    main = max(runs, key=len)
    dropped = sum(len(r) for r in runs) - len(main)

    main = [m for m in main if m["alt"] >= MIN_FLIGHT_ALT]
    print(f"[프레임] 전체 {len(fr)} → 비행 본체 {len(main)}장 "
          f"(시간상 동떨어진 캡처 {dropped}장 제외)")
    return main


# ══════════════════════════════════════════════════════════════════════
#  ② 좌표계 · 카메라
# ══════════════════════════════════════════════════════════════════════
def utm52n(lat, lon):
    """WGS84 → UTM 52N (m). 외부 의존 없이 Krüger 급수로 직접 계산."""
    a, f = 6378137.0, 1 / 298.257223563
    e2, n = f * (2 - f), f / (2 - f)
    k0, lon0 = 0.9996, math.radians(129.0)
    A = a / (1 + n) * (1 + n ** 2 / 4 + n ** 4 / 64)
    al = [n / 2 - 2 * n ** 2 / 3 + 5 * n ** 3 / 16,
          13 * n ** 2 / 48 - 3 * n ** 3 / 5,
          61 * n ** 3 / 240]
    ph, la = math.radians(lat), math.radians(lon)
    t = math.sinh(math.atanh(math.sin(ph)) -
                  math.sqrt(e2) * math.atanh(math.sqrt(e2) * math.sin(ph)))
    xi = math.atan(t / math.cos(la - lon0))
    eta = math.atanh(math.sin(la - lon0) / math.sqrt(1 + t * t))
    E = 500000 + k0 * A * (eta + sum(al[j] * math.cos(2 * (j + 1) * xi) *
                                     math.sinh(2 * (j + 1) * eta) for j in range(3)))
    N = k0 * A * (xi + sum(al[j] * math.sin(2 * (j + 1) * xi) *
                           math.cosh(2 * (j + 1) * eta) for j in range(3)))
    return E, N


def camera_model(meta):
    """XMP → (K, dist). dist 는 OpenCV 순서 (k1,k2,p1,p2,k3)."""
    fpx = meta["f_mm"] / PIXEL_PITCH_MM
    cx, cy = meta["pp_mm"]
    if cx is None:
        cx, cy = meta["W"] / 2 * PIXEL_PITCH_MM, meta["H"] / 2 * PIXEL_PITCH_MM
    K = np.array([[fpx, 0, cx / PIXEL_PITCH_MM],
                  [0, fpx, cy / PIXEL_PITCH_MM],
                  [0, 0, 1]], np.float64)
    d = list(meta["dist"]) + [0.0] * 5
    k1, k2, k3, t1, t2 = d[:5]                      # Pix4D 순서
    return K, np.array([k1, k2, t1, t2, k3], np.float64)   # OpenCV 순서


def undistort_norm(pts_px, K, dist):
    """픽셀 좌표 (N,2) → 왜곡보정된 정규화 좌표 (N,2). 호모그래피는 이 좌표계에서 산다."""
    import cv2
    p = np.asarray(pts_px, np.float64).reshape(-1, 1, 2)
    return cv2.undistortPoints(p, K, dist).reshape(-1, 2)


def distort_to_px(xy_h, K, dist):
    """정규화 좌표 (N,2) → 왜곡 적용 → 픽셀 좌표 (N,2). 리샘플할 때 쓴다 (해석식, 반복 없음)."""
    k1, k2, p1, p2, k3 = dist
    x, y = xy_h[:, 0], xy_h[:, 1]
    r2 = x * x + y * y
    rad = 1 + k1 * r2 + k2 * r2 * r2 + k3 * r2 * r2 * r2
    xd = x * rad + 2 * p1 * x * y + p2 * (r2 + 2 * x * x)
    yd = y * rad + p1 * (r2 + 2 * y * y) + 2 * p2 * x * y
    return np.stack([K[0, 0] * xd + K[0, 2], K[1, 1] * yd + K[1, 2]], -1)


def apply_H(H, xy):
    """호모그래피 적용. xy (N,2) → (N,2)."""
    p = H[:2, :2] @ xy.T + H[:2, 2:3]
    w = H[2, :2] @ xy.T + H[2, 2]
    return (p / np.where(np.abs(w) < 1e-12, 1e-12, w)).T


# ══════════════════════════════════════════════════════════════════════
#  ③ 특징점 매칭 그래프
# ══════════════════════════════════════════════════════════════════════
def _prep_gray(path, scale):
    import cv2
    import tifffile
    a = tifffile.imread(path).astype(np.float32)
    if scale != 1.0:
        a = cv2.resize(a, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA)
    lo, hi = np.percentile(a, (1, 99))
    return (np.clip((a - lo) / max(hi - lo, 1e-6), 0, 1) * 255).astype(np.uint8)


def build_matches(frames, scale=0.5, nfeat=3000, ratio=0.75, ransac=3.0,
                  min_inl=30, max_pts=60, neigh_time=2, neigh_gps=6, gps_radius=250.0):
    """프레임 쌍 매칭 → [(i, j, pts_i, pts_j)]. 좌표는 왜곡보정된 정규화 좌표.

    후보 쌍은 두 종류다.
      · 시간 인접 (i, i±1, i±2)      — 74% 중첩이라 확실히 겹친다. i±2 는 매칭 실패 시 우회로.
      · GPS 근접 (반경 gps_radius)   — 측선 간 루프. 이게 있어야 사영 드리프트가 닫힌다.
    """
    import cv2
    n = len(frames)
    K, dist = camera_model(frames[0])

    print(f"[매칭] SIFT 검출 — {n}장 (축소 {scale}, 최대 {nfeat}점)")
    sift = cv2.SIFT_create(nfeatures=nfeat)
    kps, dess = [], []
    t0 = time.time()
    for i, fr in enumerate(frames):
        kp, des = sift.detectAndCompute(_prep_gray(fr["path"], scale), None)
        kps.append(np.array([k.pt for k in kp], np.float64) / scale if kp else np.zeros((0, 2)))
        dess.append(des if des is not None else np.zeros((0, 128), np.float32))
        if (i + 1) % 40 == 0 or i + 1 == n:
            print(f"   검출 {i+1}/{n}  ({time.time()-t0:.0f}s)")

    xy = np.array([utm52n(fr["lat"], fr["lon"]) for fr in frames])
    cand = set()
    for i in range(n):
        for d in range(1, neigh_time + 1):
            if i + d < n:
                cand.add((i, i + d))
        dd = np.hypot(*(xy - xy[i]).T)
        dd[i] = np.inf
        near = np.argsort(dd)[:neigh_gps]
        for j in near:
            if dd[j] < gps_radius:
                cand.add((min(i, int(j)), max(i, int(j))))
    cand = sorted(cand)
    print(f"[매칭] 후보 쌍 {len(cand)}개 (시간인접 + GPS {gps_radius:.0f}m 이내 최근접 {neigh_gps})")

    bf = cv2.BFMatcher()
    out, t0 = [], time.time()
    for c, (i, j) in enumerate(cand, 1):
        if len(dess[i]) < 10 or len(dess[j]) < 10:
            continue
        good = [m for m, nn in bf.knnMatch(dess[i], dess[j], k=2)
                if m.distance < ratio * nn.distance]
        if len(good) < 8:
            continue
        src = kps[i][[m.queryIdx for m in good]]
        dst = kps[j][[m.trainIdx for m in good]]
        H, mask = cv2.findHomography(src.reshape(-1, 1, 2), dst.reshape(-1, 1, 2),
                                     cv2.RANSAC, ransac)
        if H is None:
            continue
        keep = mask.ravel().astype(bool)
        if keep.sum() < min_inl:
            continue
        a, b = src[keep], dst[keep]
        if len(a) > max_pts:                       # 화면 전체에 고르게 남기려고 격자 샘플
            gx = (a[:, 0] / (frames[i]["W"] / 4)).astype(int)
            gy = (a[:, 1] / (frames[i]["H"] / 4)).astype(int)
            sel, seen = [], {}
            for idx, key in enumerate(zip(gx, gy)):
                seen.setdefault(key, []).append(idx)
            per = max(1, max_pts // max(len(seen), 1))
            for v in seen.values():
                sel += v[:per]
            sel = np.array(sel[:max_pts])
            a, b = a[sel], b[sel]
        out.append((i, j, undistort_norm(a, K, dist), undistort_norm(b, K, dist)))
        if c % 100 == 0 or c == len(cand):
            print(f"   매칭 {c}/{len(cand)}  채택 {len(out)}쌍  ({time.time()-t0:.0f}s)")

    inl = np.array([len(p[2]) for p in out])
    print(f"[매칭] 채택 {len(out)}/{len(cand)}쌍  점수 중앙 {np.median(inl):.0f}개")
    return out


def match_cache_save(path, pairs):
    np.savez_compressed(
        path,
        ij=np.array([[p[0], p[1]] for p in pairs], np.int32),
        cnt=np.array([len(p[2]) for p in pairs], np.int32),
        a=np.concatenate([p[2] for p in pairs]).astype(np.float32),
        b=np.concatenate([p[3] for p in pairs]).astype(np.float32))


def match_cache_load(path):
    z = np.load(path)
    off = np.r_[0, np.cumsum(z["cnt"])]
    return [(int(z["ij"][k, 0]), int(z["ij"][k, 1]),
             z["a"][off[k]:off[k + 1]].astype(np.float64),
             z["b"][off[k]:off[k + 1]].astype(np.float64))
            for k in range(len(z["cnt"]))]


# ══════════════════════════════════════════════════════════════════════
#  ④ 초기화 + 번들 조정
# ══════════════════════════════════════════════════════════════════════
def spanning_init(n, pairs):
    """매칭 그래프의 최대신장트리를 따라 변환을 곱해 초기값을 만든다.

    ※ 여기서 쌓는 것은 호모그래피가 아니라 **상사변환**(회전+등방축척+평행이동)이다.
      사영항(h31,h32)까지 체인으로 곱하면 오차가 지수적으로 증폭돼 모자이크가 그릇처럼
      휘고(bowl 현상) 축척이 수십 배로 튄다 — 실제로 그렇게 했더니 축척이 378 m/단위여야
      할 자리에 7.85 가 나왔다. 상사변환은 축척 오차가 곱해질 뿐이라 훨씬 얌전하다.
      사영항은 번들조정이 매칭점을 보고 채워 넣는다.

    트리에 안 붙는 프레임은 None 으로 두고 이후 단계에서 뺀다.
    """
    import cv2
    adj = {}
    for k, (i, j, a, b) in enumerate(pairs):
        M, _ = cv2.estimateAffinePartial2D(a.reshape(-1, 1, 2), b.reshape(-1, 1, 2),
                                           method=cv2.LMEDS)
        if M is None:
            continue
        Hij = np.eye(3)
        Hij[:2] = M
        adj.setdefault(i, []).append((j, len(a), Hij))
        adj.setdefault(j, []).append((i, len(a), np.linalg.inv(Hij)))

    deg = {i: sum(w for _, w, _ in v) for i, v in adj.items()}
    if not deg:
        raise SystemExit("매칭된 쌍이 없다.")
    root = max(deg, key=deg.get)

    # Prim: 이미 붙은 집합에서 가중치(=inlier 수)가 가장 큰 간선을 골라 확장한다.
    #   adj[i] 의 (j, w, Hij) 에서 Hij 는 'i 좌표 → j 좌표'. 우리가 쌓는 H[j] 는
    #   'j 좌표 → 모자이크 좌표' 이므로 H[j] = H[i] @ inv(Hij) 다.
    import heapq
    H = [None] * n
    H[root] = np.eye(3)
    heap = [(-w, root, j, Hij) for j, w, Hij in adj.get(root, [])]
    heapq.heapify(heap)
    while heap:
        _, i, j, Hij = heapq.heappop(heap)
        if H[j] is not None:
            continue
        H[j] = H[i] @ np.linalg.inv(Hij)
        for k, w, Hjk in adj.get(j, []):
            if H[k] is None:
                heapq.heappush(heap, (-w, j, k, Hjk))

    linked = [i for i in range(n) if H[i] is not None]
    if len(linked) < n:
        print(f"[초기화] 매칭 그래프에 안 붙는 프레임 {n-len(linked)}장 제외")
    return H, root, linked


def similarity_to_gps(H, frames, idx):
    """투영된 광축점 ↔ GPS 로 2D 상사변환(축척·회전·평행이동)을 맞춰 모자이크를 지도에 올린다.

    기울기 때문에 프레임 하나하나는 GPS 와 최대 ~180m 어긋나지만, 기울기 방향이 프레임마다
    달라 전역 4파라미터 적합에서는 평균화된다. 반사(mirror) 여부는 잔차로 판정한다.
    """
    src = np.array([apply_H(H[i], np.zeros((1, 2)))[0] for i in idx])
    dst = np.array([utm52n(frames[i]["lat"], frames[i]["lon"]) for i in idx])
    best = None
    for flip in (1, -1):
        s = src * [1, flip]
        sm, dm = s.mean(0), dst.mean(0)
        s0, d0 = s - sm, dst - dm
        num = (s0[:, 0] * d0[:, 1] - s0[:, 1] * d0[:, 0]).sum()
        den = (s0 * d0).sum()
        th = math.atan2(num, den)
        sc = math.hypot(den, num) / max((s0 ** 2).sum(), 1e-12)
        R = sc * np.array([[math.cos(th), -math.sin(th)], [math.sin(th), math.cos(th)]])
        t = dm - R @ sm
        res = np.hypot(*((s @ R.T + t) - dst).T)
        if best is None or np.median(res) < best[0]:
            best = (np.median(res), flip, R, t)
    med, flip, R, t = best
    M = np.eye(3)
    M[:2, :2] = R @ np.diag([1, flip])
    M[:2, 2] = t
    print(f"[지도정렬] 축척 {math.hypot(R[0,0],R[1,0]):.2f} m/단위  "
          f"반사 {'예' if flip < 0 else '아니오'}  GPS 잔차 중앙 {med:.1f} m")
    return [None if h is None else M @ h for h in H]


def bundle(H, frames, pairs, idx, weights=None, sigma_gps=SIGMA_GPS,
           max_nfev=300, verbose=2):
    """프레임별 호모그래피를 매칭점 재투영오차로 동시 최적화한다.

    파라미터: 프레임당 8개 (h33=1 로 정규화).
    잔차:  매칭점  (H_i·a - H_j·b) / SIGMA_MATCH   ← 상대 기하는 전적으로 여기서 나온다
           GPS     (H_i·0 - gps_i) / sigma_gps      ← 약하게. 게이지를 잡고 사영 드리프트
                                                       (bowl 현상)만 억제하는 용도다.
    """
    from scipy.optimize import least_squares
    from scipy.sparse import csr_matrix

    pos = {f: k for k, f in enumerate(idx)}
    m = len(idx)
    pairs = [(i, j, a, b) for (i, j, a, b) in pairs if i in pos and j in pos]
    if weights is None:
        weights = [np.ones(len(a)) for _, _, a, _ in pairs]

    gps = np.array([utm52n(frames[i]["lat"], frames[i]["lon"]) for i in idx])

    # h33=1 로 정규화 (신장트리 체인의 곱은 h33 이 1이 아니다)
    H0 = np.stack([H[i] / H[i][2, 2] for i in idx])
    scale = np.abs(H0[:, :2, :2]).mean()               # h31,h32 를 다른 항과 비슷한 크기로

    # 매칭점을 하나의 평평한 배열로 — resid 를 완전 벡터화해야 번들이 현실적인 시간에 끝난다
    A = np.concatenate([a for _, _, a, _ in pairs])
    B = np.concatenate([b for _, _, _, b in pairs])
    PI = np.concatenate([np.full(len(a), pos[i]) for i, _, a, _ in pairs])
    PJ = np.concatenate([np.full(len(a), pos[j]) for _, j, a, _ in pairs])
    WT = np.concatenate(weights) / SIGMA_MATCH
    npt = len(A)

    P0 = np.concatenate([H0[:, 0, :3], H0[:, 1, :3], H0[:, 2, :2] * scale], axis=1)

    def unpack(p):
        q = p.reshape(m, 8)
        Hs = np.zeros((m, 3, 3))
        Hs[:, 0, :3] = q[:, 0:3]
        Hs[:, 1, :3] = q[:, 3:6]
        Hs[:, 2, :2] = q[:, 6:8] / scale
        Hs[:, 2, 2] = 1.0
        return Hs

    def _proj(Hs, P, xy):
        x, y = xy[:, 0], xy[:, 1]
        w = Hs[P, 2, 0] * x + Hs[P, 2, 1] * y + 1.0
        w = np.where(np.abs(w) < 1e-9, 1e-9, w)
        return ((Hs[P, 0, 0] * x + Hs[P, 0, 1] * y + Hs[P, 0, 2]) / w,
                (Hs[P, 1, 0] * x + Hs[P, 1, 1] * y + Hs[P, 1, 2]) / w)

    def resid(p):
        Hs = unpack(p)
        ax, ay = _proj(Hs, PI, A)
        bx, by = _proj(Hs, PJ, B)
        cx, cy = _proj(Hs, np.arange(m), np.zeros((m, 2)))
        return np.concatenate([(ax - bx) * WT, (ay - by) * WT,
                               (cx - gps[:, 0]) / sigma_gps,
                               (cy - gps[:, 1]) / sigma_gps])

    # 야코비안 희소구조: 매칭 잔차는 두 프레임(16열), GPS 잔차는 한 프레임(8열)에만 의존
    def _rows(r0_, cols):
        rr = np.repeat(np.arange(len(cols[0])) + r0_, len(cols))
        cc = np.concatenate([c[:, None] for c in cols], 1).ravel()
        return rr, cc

    ci8 = (PI[:, None] * 8 + np.arange(8)).ravel()
    cj8 = (PJ[:, None] * 8 + np.arange(8)).ravel()
    ck8 = (np.arange(m)[:, None] * 8 + np.arange(8)).ravel()
    rows = np.concatenate([
        np.repeat(np.arange(npt), 16),                            # dx  ← i,j
        np.repeat(np.arange(npt, 2 * npt), 16),                   # dy  ← i,j
        np.repeat(np.arange(2 * npt, 2 * npt + m), 8),            # gps x
        np.repeat(np.arange(2 * npt + m, 2 * npt + 2 * m), 8)])   # gps y
    ij16 = np.concatenate([ci8.reshape(-1, 8), cj8.reshape(-1, 8)], 1).ravel()
    cols = np.concatenate([ij16, ij16, ck8, ck8])
    S = csr_matrix((np.ones(len(rows), np.int8), (rows, cols)),
                   shape=(2 * npt + 2 * m, m * 8))

    def report(p, tag):
        """가중치를 뺀 '진짜' 재투영오차(미터)와 GPS 잔차를 따로 본다."""
        Hs = unpack(p)
        ax, ay = _proj(Hs, PI, A)
        bx, by = _proj(Hs, PJ, B)
        e = np.hypot(ax - bx, ay - by)
        cx, cy = _proj(Hs, np.arange(m), np.zeros((m, 2)))
        g = np.hypot(cx - gps[:, 0], cy - gps[:, 1])
        print(f"   {tag}  재투영 중앙 {np.median(e):6.2f} m  p90 {np.percentile(e,90):7.2f} m"
              f"   |  GPS 잔차 중앙 {np.median(g):6.1f} m")

    print(f"[번들] 프레임 {m}장 · 쌍 {len(pairs)} · 매칭점 {npt} · 파라미터 {m*8}")
    report(P0.ravel(), "초기")
    t0 = time.time()
    sol = least_squares(resid, P0.ravel(), jac_sparsity=S, x_scale="jac",
                        loss="huber", f_scale=3.0, method="trf",
                        max_nfev=max_nfev, verbose=verbose)
    Hs = unpack(sol.x)
    print(f"[번들] 완료 {time.time()-t0:.0f}s")
    report(sol.x, "조정후")

    out = [None] * len(H)
    for k, i in enumerate(idx):
        out[i] = Hs[k]
    return out


def crop_offset(frame, arr_hw):
    """dataset/*_x.npy 는 밴드정합 후 테두리를 잘라낸다(ALIGN_CROP). 원본 TIFF 좌표와의 차이."""
    return (frame["H"] - arr_hw[0]) // 2, (frame["W"] - arr_hw[1]) // 2


def shore_weights(frames, pairs, dataset_dir, tau):
    """물가 특징점에 가중치를 준다 — 호모그래피 평면을 수면 높이로 당기기 위해서.

    특징점은 대부분 육상(높은 곳)에서 나온다. 그 점들로만 평면을 맞추면 평면이 지형 중간
    높이에 앉고, 정작 필요한 수면은 프레임마다 시차로 어긋난다. 호숫가 특징점은 수면과
    같은 높이이므로, 물마스크까지의 거리로 가중치를 주면 평면이 수면으로 내려온다.
    tau=0 이면 이 보정을 끈다 (전부 1.0).
    """
    if tau <= 0:
        return None
    import cv2
    K, dist = camera_model(frames[0])
    cache = {}

    def dmap(i):
        if i in cache:
            return cache[i]
        p = os.path.join(dataset_dir, f"{frames[i]['name']}_x.npy")
        if os.path.exists(p):
            x = np.load(p).astype(np.float32)                 # (5,h,w) crop 된 크기
            den = x[1] + x[4]
            ndwi = np.where(np.abs(den) > 1e-9, (x[1] - x[4]) / np.where(den == 0, 1, den), -1)
            water = (ndwi > 0).astype(np.uint8)
            # 원시 NDWI 마스크는 잘게 부서져 있어(잔물결·반사) 거리변환이 어디서나 0에 가깝다.
            # 형태학적 열기/닫기로 정리해야 '호숫가'가 실제 호안선을 뜻하게 된다.
            ker = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (15, 15))
            water = cv2.morphologyEx(water, cv2.MORPH_OPEN, ker)
            water = cv2.morphologyEx(water, cv2.MORPH_CLOSE, ker)
            if 0 < water.mean() < 1:
                # 호안선까지의 거리. 물 안에서는 dt(water), 뭍에서는 dt(~water) 가 그 값이고
                # 나머지 하나는 0 이라 그냥 더하면 된다. (최솟값을 쓰면 항상 0 이 된다)
                d = (cv2.distanceTransform(water, cv2.DIST_L2, 5) +
                     cv2.distanceTransform(1 - water, cv2.DIST_L2, 5)).astype(np.float32)
            else:
                d = np.full(water.shape, 1e4, np.float32)     # 전부 물이거나 전부 뭍 → 단서 없음
            cache[i] = (d, crop_offset(frames[i], d.shape))
        else:
            cache[i] = (None, (0, 0))
        if len(cache) > 40:
            cache.pop(next(iter(cache)))
        return cache[i]

    print(f"[가중치] 물가 근접도로 매칭점 가중 (tau={tau:.0f}px, 0이면 끔)")
    ws, miss = [], 0
    for (i, j, a, b) in pairs:
        d, (oy, ox) = dmap(i)
        if d is None:
            ws.append(np.ones(len(a)))
            miss += 1
            continue
        px = distort_to_px(a, K, dist)                        # 정규화 → 왜곡 픽셀 (원본 TIFF 좌표)
        r = np.clip((px[:, 1] - oy).astype(int), 0, d.shape[0] - 1)
        c = np.clip((px[:, 0] - ox).astype(int), 0, d.shape[1] - 1)
        ws.append(np.exp(-d[r, c] / tau) * 0.9 + 0.1)         # 육상 깊은 점도 완전히 죽이진 않는다
    if miss:
        print(f"   dataset/*_x.npy 없어 가중치 못 준 쌍 {miss}개 → 1.0")
    allw = np.concatenate(ws)
    print(f"   가중치 분포  p10 {np.percentile(allw,10):.2f}  p50 {np.percentile(allw,50):.2f}  "
          f"p90 {np.percentile(allw,90):.2f}")
    return ws


def filter_poses(frames, H, idx, lo=0.6, hi=1.6):
    """풋프린트 면적이 비정상인 프레임을 뺀다.

    비행고도가 거의 일정하므로(표준편차 3m) 모든 프레임의 지상 풋프린트는 비슷해야 한다.
    매칭 이웃이 적어 약하게 구속된 프레임은 번들에서 축척이 흘러 쭈그러들거나 늘어나고,
    그대로 두면 잘못된 위치의 값이 중앙값에 섞인다. 중복도가 11겹이라 좀 빼도 구멍은 안 난다.
    """
    K, dist = camera_model(frames[0])
    W, Hh = frames[0]["W"], frames[0]["H"]
    cn = undistort_norm(np.array([[0, 0], [W - 1, 0], [W - 1, Hh - 1], [0, Hh - 1]],
                                 np.float64), K, dist)
    area = []
    for i in idx:
        g = apply_H(H[i], cn)
        x, y = g[:, 0], g[:, 1]
        area.append(0.5 * abs(np.dot(x, np.roll(y, -1)) - np.dot(y, np.roll(x, -1))))
    area = np.array(area)
    r = area / np.median(area)
    keep = [i for i, rr in zip(idx, r) if lo <= rr <= hi]
    print(f"[포즈검사] 풋프린트 중앙 {np.median(area)/1e4:.1f} ha · "
          f"면적비 {lo}~{hi} 유지 {len(keep)}/{len(idx)}장 ({len(idx)-len(keep)}장 제외)")
    return keep


# ══════════════════════════════════════════════════════════════════════
#  ⑤ 값 로드 + 격자 합성
# ══════════════════════════════════════════════════════════════════════
def load_value(frame, source, dataset_dir, preds_dir):
    """프레임 하나의 '합성할 값' (H,W) float32 + 유효마스크. 무효는 NaN.

    반사율이 아니라 지수/확률을 합성한다 — 반사율은 프레임별 DLS 조도차가 섞여 이음매가
    튀지만, NDCI 같은 밴드 비율은 조도에 불변이라 프레임 간 비교가 성립한다.
    """
    name = frame["name"]
    xp = os.path.join(dataset_dir, f"{name}_x.npy")
    vp = os.path.join(dataset_dir, f"{name}_valid.npy")
    valid = np.load(vp) if os.path.exists(vp) else None

    if source in ("ndci", "rgb", "ndwi"):
        if not os.path.exists(xp):
            return None, None
        x = np.load(xp).astype(np.float32)
        den = x[1] + x[4]
        ndwi = np.where(np.abs(den) > 1e-9, (x[1] - x[4]) / np.where(den == 0, 1, den), -1)
        if source == "ndwi":
            v = ndwi
        elif source == "rgb":
            v = x[[2, 1, 0]].transpose(1, 2, 0)              # 확인용 자연색
        else:
            d2 = x[3] + x[2]
            ndci = np.where(np.abs(d2) > 1e-9, (x[3] - x[2]) / np.where(d2 == 0, 1, d2), np.nan)
            v = np.where(ndwi > 0, np.clip(ndci, -1, 1), np.nan)   # 물에서만
    else:
        p = os.path.join(preds_dir or "", f"{name}_{source}.npy")
        if not os.path.exists(p):
            return None, None
        v = np.load(p).astype(np.float32)

    v = v.astype(np.float32)
    if valid is not None and valid.shape == v.shape[:2]:
        v = np.where(valid[..., None] if v.ndim == 3 else valid, v, np.nan)
    return v, crop_offset(frame, v.shape[:2])


def render(frames, H, idx, source, dataset_dir, preds_dir, cell, tile=384, cache_n=64):
    """격자에 리샘플 후 픽셀별 중앙값.

    중앙값을 내려면 한 셀에 기여하는 모든 프레임 값을 동시에 들고 있어야 한다. 전체 격자로
    하면 (194, 1900, 1600) 이 되어 못 버티므로 타일 단위로 쪼갠다. 타일이 작을수록 메모리는
    줄지만 같은 프레임을 여러 타일에서 다시 읽게 되므로, 값 맵을 LRU 로 캐시한다.
    """
    import cv2
    K, dist = camera_model(frames[0])

    # 각 프레임의 지상 풋프린트 (코너 4점) → 전체 격자 범위
    corners, foot = {}, {}
    r_max = 0.0
    for i in idx:
        W, Hh = frames[i]["W"], frames[i]["H"]
        c = np.array([[0, 0], [W - 1, 0], [W - 1, Hh - 1], [0, Hh - 1]], np.float64)
        cn = undistort_norm(c, K, dist)
        r_max = max(r_max, np.hypot(*cn.T).max())
        g = apply_H(H[i], cn)
        corners[i] = g
        foot[i] = (g[:, 0].min(), g[:, 0].max(), g[:, 1].min(), g[:, 1].max())
    # 왜곡 다항식(k1r²+k2r⁴+k3r⁶)은 이미지 밖에서 단조롭지 않아 되접힌다. 프레임 밖 지상점이
    # 유효 픽셀 좌표로 매핑돼 지도에 활 모양 유령이 생기므로, 코너 반경 밖은 잘라낸다.
    r_lim = r_max * 1.02
    print(f"   왜곡 유효반경 r ≤ {r_lim:.3f} (정규화) — 밖은 되접힘이라 버린다")
    allc = np.concatenate([corners[i] for i in idx])
    x0, x1 = allc[:, 0].min(), allc[:, 0].max()
    y0, y1 = allc[:, 1].min(), allc[:, 1].max()
    Wg = int(math.ceil((x1 - x0) / cell))
    Hg = int(math.ceil((y1 - y0) / cell))
    print(f"[렌더] 격자 {Wg} x {Hg} @ {cell} m  ({(x1-x0)/1000:.2f} x {(y1-y0)/1000:.2f} km)")

    probe, _ = load_value(frames[idx[0]], source, dataset_dir, preds_dir)
    if probe is None:
        raise SystemExit(f"'{source}' 값 맵을 못 찾았다. --source / --preds 를 확인할 것.")
    nb = 1 if probe.ndim == 2 else probe.shape[2]

    out = np.full((Hg, Wg, nb), np.nan, np.float32)
    cnt = np.zeros((Hg, Wg), np.int16)
    spread = np.full((Hg, Wg), np.nan, np.float32)     # 겹친 프레임 간 사분위범위 = 품질 지표

    # 출력 셀이 원본 GSD 보다 크면 미리 평활해 면적평균 효과를 낸다 (에일리어싱 방지)
    gsd = np.median([np.hypot(*(corners[i][1] - corners[i][0])) / frames[i]["W"] for i in idx])
    ksz = max(1, int(round(cell / max(gsd, 1e-6))))
    print(f"   원본 GSD ~{gsd*100:.1f} cm → 사전 평활 커널 {ksz}px")

    cache = {}

    def val(i):
        if i not in cache:
            v, off = load_value(frames[i], source, dataset_dir, preds_dir)
            if v is not None and ksz > 1:
                m = np.isfinite(v).astype(np.float32)
                s = cv2.blur(np.nan_to_num(v, nan=0.0), (ksz, ksz))
                w = cv2.blur(m, (ksz, ksz))
                v = np.where(w > 0.35, s / np.maximum(w, 1e-6), np.nan).astype(np.float32)
            cache[i] = (v, off)
            if len(cache) > cache_n:
                cache.pop(next(iter(cache)))
        return cache[i]

    nt = 0
    for ty in range(0, Hg, tile):
        for tx in range(0, Wg, tile):
            th, tw = min(tile, Hg - ty), min(tile, Wg - tx)
            gx0, gx1 = x0 + tx * cell, x0 + (tx + tw) * cell
            gy1, gy0 = y1 - ty * cell, y1 - (ty + th) * cell     # 북쪽이 위
            hit = [i for i in idx
                   if not (foot[i][1] < gx0 or foot[i][0] > gx1
                           or foot[i][3] < gy0 or foot[i][2] > gy1)]
            nt += 1
            if not hit:
                continue

            X, Y = np.meshgrid(gx0 + (np.arange(tw) + .5) * cell,
                               gy1 - (np.arange(th) + .5) * cell)
            G = np.stack([X.ravel(), Y.ravel()], -1)
            stack = []
            for i in hit:
                v, (oy, ox) = val(i)
                if v is None:
                    continue
                Hi = np.linalg.inv(H[i])
                n_ = apply_H(Hi, G)                              # 지상 → 정규화 이미지
                inside = np.hypot(n_[:, 0], n_[:, 1]) <= r_lim   # 왜곡 되접힘 차단 (위 주석)
                px = distort_to_px(n_, K, dist)                  # → 왜곡 픽셀 (원본 TIFF 좌표)
                c = px[:, 0] - ox                                # → crop 된 배열의 좌표
                r = px[:, 1] - oy
                h_, w_ = v.shape[:2]
                ok = inside & (c >= 0) & (c <= w_ - 1) & (r >= 0) & (r <= h_ - 1)
                if ok.sum() < 16:
                    continue
                samp = np.full((th * tw, nb), np.nan, np.float32)
                vi = v if v.ndim == 3 else v[..., None]
                for b in range(nb):
                    s = cv2.remap(vi[..., b],
                                  np.where(ok, c, -1).astype(np.float32).reshape(th, tw),
                                  np.where(ok, r, -1).astype(np.float32).reshape(th, tw),
                                  cv2.INTER_LINEAR, borderMode=cv2.BORDER_CONSTANT,
                                  borderValue=np.nan)
                    samp[:, b] = s.ravel()
                stack.append(samp.reshape(th, tw, nb))
            if not stack:
                continue
            S = np.stack(stack)                                  # (n, th, tw, nb)
            with np.errstate(all="ignore"):
                out[ty:ty + th, tx:tx + tw] = np.nanmedian(S, axis=0)
                if len(stack) >= 4:                             # 겹침이 얕으면 산포는 무의미
                    q = np.nanpercentile(S[..., 0], (25, 75), axis=0)
                    spread[ty:ty + th, tx:tx + tw] = q[1] - q[0]
            cnt[ty:ty + th, tx:tx + tw] = np.isfinite(S[..., 0]).sum(0)
            if nt % 8 == 0:
                print(f"   타일 {nt}  겹침 중앙 {np.median(cnt[ty:ty+th, tx:tx+tw]):.0f}")

    ok = cnt > 0
    print(f"[렌더] 유효 셀 {ok.sum():,} ({100*ok.mean():.1f}%)  "
          f"중복도 중앙 {np.median(cnt[ok]) if ok.any() else 0:.0f}겹  최대 {cnt.max()}겹")
    sv = spread[np.isfinite(spread)]
    if sv.size:
        print(f"[품질] 겹친 프레임 간 사분위범위  p25 {np.percentile(sv,25):.4f}  "
              f"p50 {np.percentile(sv,50):.4f}  p75 {np.percentile(sv,75):.4f}"
              f"   ← 작을수록 정합·값이 서로 일치한다")
    return (out[..., 0] if nb == 1 else out), cnt, spread, (x0, y1, cell)


# ══════════════════════════════════════════════════════════════════════
#  ⑥ GeoTIFF
# ══════════════════════════════════════════════════════════════════════
def write_geotiff(path, arr, x0, y_top, cell, epsg=EPSG_UTM52N, nodata="nan"):
    """지오태그를 직접 써서 GeoTIFF 저장 (GDAL 의존 없음). x0,y_top = 좌상단 픽셀의 바깥 모서리."""
    import tifffile
    keys = [1, 1, 0, 4,
            1024, 0, 1, 1,          # GTModelType = projected
            1025, 0, 1, 1,          # GTRasterType = PixelIsArea
            3072, 0, 1, epsg,       # ProjectedCSType
            3076, 0, 1, 9001]       # ProjLinearUnits = metre
    extra = [(33550, "d", 3, (float(cell), float(cell), 0.0), True),
             (33922, "d", 6, (0.0, 0.0, 0.0, float(x0), float(y_top), 0.0), True),
             (34735, "H", len(keys), tuple(keys), True),
             (42113, "s", len(str(nodata)) + 1, str(nodata), True)]
    a = np.ascontiguousarray(arr, np.float32)
    kw = dict(photometric="minisblack") if a.ndim == 2 else dict(planarconfig="contig")
    tifffile.imwrite(path, a, compression="zlib", extratags=extra, **kw)
    print(f"[저장] {path}  {a.shape} float32  (EPSG:{epsg}, {cell} m)")


def quicklook(path, arr, cnt, spread, source, vmin=None, vmax=None):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    fig, ax = plt.subplots(1, 3, figsize=(24, 8))
    if arr.ndim == 3:
        lo, hi = np.nanpercentile(arr, (2, 98))
        ax[0].imshow(np.clip((arr - lo) / max(hi - lo, 1e-6), 0, 1))
    else:
        v = arr[np.isfinite(arr)]
        lo = vmin if vmin is not None else (np.percentile(v, 2) if v.size else 0)
        hi = vmax if vmax is not None else (np.percentile(v, 98) if v.size else 1)
        im = ax[0].imshow(arr, cmap="turbo", vmin=lo, vmax=hi)
        plt.colorbar(im, ax=ax[0], shrink=.7)
    ax[0].set_title(f"{source}  median mosaic")
    for a_, img, cm, ttl in ((ax[1], cnt, "magma", "overlap count"),
                             (ax[2], spread, "inferno", "inter-frame IQR (lower = better)")):
        im2 = a_.imshow(img, cmap=cm,
                        vmax=np.nanpercentile(spread, 95) if img is spread else None)
        plt.colorbar(im2, ax=a_, shrink=.7)
        a_.set_title(ttl)
    for a_ in ax:
        a_.axis("off")
    plt.tight_layout()
    plt.savefig(path, dpi=90)
    plt.close()
    print(f"[저장] {path}")


# ══════════════════════════════════════════════════════════════════════
def main():
    ap = argparse.ArgumentParser(description="드론 프레임 → 자체 모자이크 (지오레퍼런싱 지도)")
    ap.add_argument("dates", nargs="+")
    ap.add_argument("--raw", default=DEFAULT_RAW)
    ap.add_argument("--dataset", default="./dataset", help="전처리 산출물 루트")
    ap.add_argument("--preds", default=None, help="--source heat/prob 일 때 추론 결과 폴더")
    ap.add_argument("--out", default="./mosaic")
    ap.add_argument("--source", default="ndci",
                    choices=["ndci", "ndwi", "rgb", "heat", "prob", "mask"])
    ap.add_argument("--cell", type=float, default=1.0, help="출력 격자 (m)")
    ap.add_argument("--scale", type=float, default=0.5, help="특징점 검출 축소율")
    ap.add_argument("--nfeat", type=int, default=3000)
    ap.add_argument("--gps-radius", type=float, default=250.0, help="측선 간 후보쌍 반경 (m)")
    ap.add_argument("--shore-tau", type=float, default=150.0,
                    help="물가 가중치 감쇠 (px). 0 이면 끔")
    ap.add_argument("--sigma-gps", type=float, default=SIGMA_GPS)
    ap.add_argument("--max-iter", type=int, default=300, help="번들조정 최대 반복")
    ap.add_argument("--area-lo", type=float, default=0.6,
                    help="렌더에서 뺄 프레임 기준 — 풋프린트 면적비 하한")
    ap.add_argument("--area-hi", type=float, default=1.6, help="같은 기준 상한")
    ap.add_argument("--stage", default="all", choices=["all", "match", "solve", "render"])
    ap.add_argument("--rematch", action="store_true", help="매칭 캐시 무시하고 다시 계산")
    a = ap.parse_args()

    for date in a.dates:
        print(f"\n{'='*70}\n[{date}]\n{'='*70}")
        od = os.path.join(a.out, date)
        os.makedirs(od, exist_ok=True)
        ds_dir = os.path.join(a.dataset, date)

        frames = list_flight_frames(a.raw, date)
        json.dump(frames, open(os.path.join(od, "frames.json"), "w", encoding="utf-8"),
                  ensure_ascii=False, indent=1)

        mp = os.path.join(od, "matches.npz")
        if a.stage in ("all", "match") and (a.rematch or not os.path.exists(mp)):
            pairs = build_matches(frames, scale=a.scale, nfeat=a.nfeat,
                                  gps_radius=a.gps_radius)
            match_cache_save(mp, pairs)
        if a.stage == "match":
            continue
        pairs = match_cache_load(mp)
        print(f"[매칭] 캐시 {len(pairs)}쌍 로드")

        pp = os.path.join(od, "poses.npz")
        if a.stage in ("all", "solve") or not os.path.exists(pp):
            H, root, idx = spanning_init(len(frames), pairs)
            H = similarity_to_gps(H, frames, idx)
            w = shore_weights(frames, pairs, ds_dir, a.shore_tau)
            if w is not None:
                pos = set(idx)
                w = [wi for (i, j, _, _), wi in zip(pairs, w) if i in pos and j in pos]
            H = bundle(H, frames, pairs, idx, weights=w, sigma_gps=a.sigma_gps,
                       max_nfev=a.max_iter)
            H = similarity_to_gps(H, frames, idx)      # 조정 후 지도에 다시 앉힌다
            np.savez(pp, H=np.stack([H[i] for i in idx]), idx=np.array(idx))
        if a.stage == "solve":
            continue
        z = np.load(pp)
        idx = list(z["idx"])
        H = [None] * len(frames)
        for k, i in enumerate(idx):
            H[i] = z["H"][k]
        print(f"[포즈] {len(idx)}장 로드")
        idx = filter_poses(frames, H, idx, a.area_lo, a.area_hi)

        arr, cnt, spread, (x0, y_top, cell) = render(frames, H, idx, a.source, ds_dir,
                                                     a.preds, a.cell)
        base = os.path.join(od, f"{a.source}_median")
        write_geotiff(base + ".tif", arr, x0, y_top, cell)
        write_geotiff(base + "_count.tif", cnt.astype(np.float32), x0, y_top, cell)
        write_geotiff(base + "_spread.tif", spread, x0, y_top, cell)
        vr = (0.0, 0.30) if a.source in ("ndci", "heat") else (None, None)
        quicklook(base + ".png", arr, cnt, spread, a.source, *vr)


if __name__ == "__main__":
    main()
