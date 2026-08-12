# -*- coding: utf-8 -*-
"""반사판(교정판) → 절대 보정계수 C_band.

    C_band = ρ_panel · E_horiz(패널촬영) / (π · L_panel)
    ρ(x)   = π · L(x) / E_horiz(x) · C_band

패널이 절대 스케일을, DLS 가 프레임 간 조도 변동을 담당한다. 패널만 쓰면 촬영 시각의
조도로 고정돼 비행 중 구름·태양고도 변화를 놓치고, DLS 만 쓰면 절대값이 안 맞는다.

★ 정사영상과의 정합이 전혀 필요 없다. 낱장 한 장(패널 촬영)만 있으면 된다.

사용:
    python v2/radiometry/panel.py data/raw_kwater/daecheong_hoenam_2022/20220812
"""
import glob
import json
import os
import sys

import cv2
import numpy as np

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from radiometry.meta import BANDS, find_captures, read_band, read_meta, scan   # noqa: E402
from radiometry.radiance import radiance                                       # noqa: E402

CALIB_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "calib")

# 20220812 패널(RP06-2202484-OB) 인쇄 검교정표를 판독한 값.
#   466nm 46.9% · 531nm 47.0% · 650nm 47.0% · 705nm 46.9% · 740nm 46.9%
# 표의 파장은 패널 자체의 검교정 파장이고 카메라 밴드(475/560/668/717/840)와 다르다.
# 다만 466~740nm 에서 46.9~47.0% 로 평탄하므로 밴드별 최근접 값을 그대로 쓴다.
# ※ NIR(840nm)은 표 범위 밖이라 외삽이다. 이런 회색판은 설계상 근적외까지 평탄하지만,
#   패널 검교정서가 따로 있으면 그 값으로 덮어쓸 것.
DEFAULT_PANEL_REFLECTANCE = {
    "Blue": 0.469, "Green": 0.470, "Red": 0.470, "RedEdge": 0.469, "NIR": 0.469,
}

# 검출 파라미터 — 20220812 에서 5밴드 모두 197×195px, 내부 CV 2.0~2.4% 로 검출 확인.
_CV_THRESHOLDS = (0.030, 0.035, 0.045, 0.060)   # 느슨해지는 순. 먼저 걸리는 쪽을 채택
_MIN_AREA = 12_000        # 교정면 최소 넓이(px)
_MIN_SIDE = 80            # 최소 변 길이(px)
_ASPECT = (0.65, 1.55)    # 가로/세로 비 — 기울여 찍혀도 이 범위
_FILL = 0.80              # 넓이/외접사각형 — '꽉 찬' 사각형만
_ERODE = 17               # 가장자리 배제 (테두리·그림자 오염 제거)


def find_panel_square(dn, verbose=False):
    """패널의 균일 회색 교정면 검출 → (mask, bbox, cv).  못 찾으면 (None, None, None).

    교정면은 '크고 · 정사각형에 가깝고 · 꽉 찬 · 균일한' 유일한 영역이다.
    QR 라벨은 더 밝지만 QR 무늬 때문에 큰 균일 덩어리를 못 만든다 → 자연히 탈락한다.
    밴드마다 렌즈 시차로 위치가 다르므로(저고도 촬영이라 수십 px) 고정 ROI 를 쓰면 안 된다.
    """
    a = np.asarray(dn, np.float32)
    k = 11
    mu = cv2.blur(a, (k, k))
    sd = np.sqrt(np.maximum(cv2.blur(a * a, (k, k)) - mu * mu, 0))
    local_cv = sd / np.maximum(mu, 1)

    for thr in _CV_THRESHOLDS:
        m = cv2.morphologyEx((local_cv < thr).astype(np.uint8),
                             cv2.MORPH_OPEN, np.ones((11, 11), np.uint8))
        n, lab, st, _ = cv2.connectedComponentsWithStats(m, 8)
        best = None
        for i in range(1, n):
            x, y, w, h, area = st[i]
            if area < _MIN_AREA or w < _MIN_SIDE or h < _MIN_SIDE:
                continue
            if not (_ASPECT[0] < w / h < _ASPECT[1]):
                continue
            if area / (w * h) < _FILL:
                continue
            sel = cv2.erode((lab == i).astype(np.uint8), np.ones((_ERODE, _ERODE), np.uint8))
            if sel.sum() < 2000:
                continue
            vals = a[sel.astype(bool)]
            cv_ = float(np.std(vals) / max(np.mean(vals), 1e-9))
            if verbose:
                print(f"        후보 thr={thr} bbox=({x},{y},{w},{h}) area={area} cv={cv_:.4f}")
            if best is None or cv_ < best[2]:
                best = (sel.astype(bool), (int(x), int(y), int(w), int(h)), cv_)
        if best is not None:
            return best
    return None, None, None


def find_panel_capture(date_dir, min_drop_m=150.0, verbose=True):
    """촬영일 폴더에서 반사판 캡처 ID 를 찾는다. 없으면 None.

    판정은 두 단계다:
      1) 고도가 비행 고도보다 충분히 낮은 캡처만 후보 (패널은 지상에서 찍는다)
      2) 후보에서 실제로 교정면이 검출되는지 확인 → 가장 균일한 것을 채택

    ※ v1 의 drop_panels 처럼 '가장 큰 시간 구간만 남기기' 로는 안 된다. 비행 중 간격이
      벌어진 날(20220812)에는 멀쩡한 비행 캡처 79장이 통째로 패널로 오인된다.
      고도 + 실제 검출로 판정하면 그런 오인이 없다.
    """
    metas = scan(date_dir)
    if not metas:
        return None
    alts = [m["alt"] for m in metas.values() if m.get("alt")]
    if not alts:
        return None
    flight_alt = float(np.median(alts))

    cands = [(cid, m) for cid, m in metas.items()
             if m.get("alt") and m["alt"] < flight_alt - min_drop_m and m.usable]
    if verbose:
        print(f"  비행 중앙고도 {flight_alt:.1f}m · 저고도 후보 {len(cands)}개"
              f"{' ' + str([c for c, _ in cands]) if cands else ''}")
    if not cands:
        return None

    best = None
    for cid, m in cands:
        try:
            dn = read_band(m["path"])["dn"]
        except Exception:
            continue
        sel, bbox, cv_ = find_panel_square(dn)
        if sel is None:
            if verbose:
                print(f"    {cid}: 교정면 없음 → 패널 아님")
            continue
        if verbose:
            print(f"    {cid}: 교정면 검출 bbox={bbox} CV={cv_*100:.2f}%")
        if best is None or cv_ < best[1]:
            best = (cid, cv_)
    return best[0] if best else None


def panel_factors(date_dir, panel_cid=None, rho=None, verbose=True):
    """반사판 캡처 → {밴드: C_band}. 진단값도 함께 반환.

    반환: (C_band dict, 진단 dict).  패널을 못 찾으면 (None, 사유).
    """
    rho = dict(rho or DEFAULT_PANEL_REFLECTANCE)
    if panel_cid is None:
        panel_cid = find_panel_capture(date_dir, verbose=verbose)
    if panel_cid is None:
        return None, {"error": "반사판 캡처를 찾지 못했다"}

    caps = find_captures(date_dir)
    if panel_cid not in caps:
        return None, {"error": f"{panel_cid}: 5밴드가 다 모이지 않았다"}

    C, diag = {}, {}
    for band in BANDS:
        m = read_band(caps[panel_cid][band])
        if not m.usable:
            return None, {"error": f"{panel_cid}/{band}: 계수 부족 {m.missing}"}
        sel, bbox, cv_ = find_panel_square(m["dn"])
        if sel is None:
            return None, {"error": f"{panel_cid}/{band}: 교정면 검출 실패"}
        L = radiance(m)
        Lp = float(np.median(L[sel]))
        if Lp <= 0:
            return None, {"error": f"{panel_cid}/{band}: 패널 복사휘도가 0 이하"}
        C[band] = rho[band] * m["E_horiz"] / (np.pi * Lp)
        diag[band] = dict(bbox=bbox, px=int(sel.sum()), cv_pct=round(cv_ * 100, 2),
                          dn_median=float(np.median(m["dn"][sel])),
                          L_panel=Lp, E_horiz=m["E_horiz"], rho_panel=rho[band])

    diag["_panel_capture"] = panel_cid
    diag["_date"] = os.path.basename(os.path.normpath(date_dir))
    return C, diag


# ────────────────────────────── 저장/불러오기 ──────────────────────────────
def calib_path(date):
    return os.path.join(CALIB_DIR, f"{date}.json")


def save_c_band(date, C, diag=None):
    os.makedirs(CALIB_DIR, exist_ok=True)
    p = calib_path(date)
    with open(p, "w", encoding="utf-8") as f:
        json.dump({"date": date, "C_band": C, "diag": diag or {}},
                  f, ensure_ascii=False, indent=2)
    return p


def load_c_band(date):
    """저장된 C_band. 없으면 None."""
    p = calib_path(date)
    if not os.path.exists(p):
        return None
    with open(p, encoding="utf-8") as f:
        return json.load(f)["C_band"]


def nearest_c_band(date):
    """해당 날짜 C_band 가 없으면 가장 가까운 날짜 것을 쓴다 → (C_band, 실제쓴날짜).

    패널을 못 찍은 날에 대한 대비책이다. 조도 변동은 DLS 가 따로 추적하므로 계수 자체는
    카메라 특성에 가깝지만, 날짜가 멀수록 신뢰도가 떨어진다는 점은 기록해 둘 것.
    """
    have = sorted(os.path.basename(p)[:-5] for p in glob.glob(os.path.join(CALIB_DIR, "*.json")))
    if not have:
        return None, None
    if date in have:
        return load_c_band(date), date
    try:
        near = min(have, key=lambda d: abs(int(d) - int(date)))
    except ValueError:
        return None, None
    return load_c_band(near), near


def main():
    import argparse
    ap = argparse.ArgumentParser(description="반사판 → 절대 보정계수 C_band")
    ap.add_argument("date_dir", help="촬영일 폴더 (Blue/Green/Red/Rededge/Nir 를 담고 있는)")
    ap.add_argument("--capture", help="반사판 캡처 ID 직접 지정 (예: IMG_0222)")
    ap.add_argument("--rho", type=float, help="패널 반사율을 전 밴드 동일값으로 덮어쓰기")
    ap.add_argument("--no-save", action="store_true")
    a = ap.parse_args()

    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except Exception:
        pass

    date = os.path.basename(os.path.normpath(a.date_dir))
    print(f"[{date}] 반사판 탐색 — {a.date_dir}")
    rho = {b: a.rho for b in BANDS} if a.rho else None
    C, diag = panel_factors(a.date_dir, a.capture, rho)
    if C is None:
        print(f"  실패: {diag.get('error')}")
        print("  → 패널을 못 찍은 날이면 nearest_c_band() 로 인접 날짜 계수를 쓸 것")
        return 1

    print(f"\n반사판 캡처: {diag['_panel_capture']}")
    print(f"{'밴드':9s} {'교정면 bbox':>22s} {'화소':>8s} {'CV%':>6s} "
          f"{'L_panel':>10s} {'E_horiz':>9s} {'C_band':>10s}")
    for b in BANDS:
        d = diag[b]
        print(f"{b:9s} {str(d['bbox']):>22s} {d['px']:8d} {d['cv_pct']:6.2f} "
              f"{d['L_panel']:10.5f} {d['E_horiz']:9.2f} {C[b]:10.2f}")

    boxes = [diag[b]["bbox"] for b in BANDS]
    ws = [w for _, _, w, _ in boxes]
    hs = [h for _, _, _, h in boxes]
    print(f"\n점검 · 교정면 크기가 밴드 간 일치하는가 (같은 물체여야 한다): "
          f"가로 {min(ws)}~{max(ws)}px · 세로 {min(hs)}~{max(hs)}px")
    print(f"점검 · 위치는 렌즈 시차만큼 달라야 정상: "
          f"x {min(x for x, _, _, _ in boxes)}~{max(x for x, _, _, _ in boxes)}")

    if not a.no_save:
        print(f"\n저장: {save_c_band(date, C, diag)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
