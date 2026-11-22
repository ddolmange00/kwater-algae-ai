#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
make_algae_labels.py
────────────────────────────────────────────────────────────────────────
5밴드 DN 폴더 → (DLS 반사율) → NDWI/NDCI → 녹조 후보 라벨(약지도) 일괄 생성

[입력]  파장별 5개 폴더 (Blue/Green/Red/Rededge/Nir). 각 폴더에 캡처 이미지들.
        - 캡처 매칭 키: 파일명 앞부분 IMG 번호 (예: IMG_0037_1.tif → IMG_0037)
        - 밴드 식별 우선순위:
            1순위  메타데이터 Camera:BandName   (가장 신뢰)
            2순위  파일명 끝숫자 (_1=Blue _2=Green _3=Red _4=NIR _5=RedEdge)
            3순위  폴더명
[처리]  DN → 반사율 = (BandSensitivity/게인)·(DN−BlackLevel)/노출 / DLS조도   (비네팅 생략)
        NDWI=(G−NIR)/(G+NIR) → 물마스크 / NDCI=(RE−R)/(RE+R) → 녹조지수
[출력]  캡처별로 OUT_DIR 에:
        - {IMG}_rgb.png         편집기 표시용 자연색
        - {IMG}_ndci.tif        NDCI 연속값(회색, 물영역만)
        - {IMG}_algae_mask.png  녹조 후보 이진 라벨(오탐 포함) ← 라벨 에디터 입력
        - (옵션) {IMG}_refl.tif  5밴드 반사율 스택(학습 입력용)
────────────────────────────────────────────────────────────────────────
사용:  python make_algae_labels.py --check   # 밴드 일치 검사만 (메타 vs 파일명 끝숫자)
       python make_algae_labels.py           # 검사 후 전체 처리
"""

import os, re, glob, sys
import numpy as np
import tifffile

# Windows 콘솔(cp949)에서 '—' 같은 문자 출력 시 UnicodeEncodeError 방지
try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:
    pass

# ══════════════ CONFIG (여기만 수정) ══════════════
FOLDERS = {                       # 폴더명 → 폴더가 담고 있다고 '주장'하는 밴드 (상대경로)
    "Blue":    r"Blue",
    "Green":   r"Green",
    "Red":     r"Red",
    "RedEdge": r"Rededge",
    "NIR":     r"Nir",
}
OUT_DIR      = r"out_labels\20220831"    # 출력 폴더
NDCI_THRESH   = 0.10      # 녹조 후보 임계 (물 영역에서 NDCI > 임계 → 녹조 후보)
                          #  ※ --stats 결과(물영역 NDCI p90≈0.157) 기준.
                          #    0.15=물화소 상위 10% / 0.10=18% / 0.20=6.6%
                          #    옅은 녹조까지 후보에 넣으려고 0.15 → 0.10 으로 낮춤(오탐도 함께 늘어남).
EXCLUDE      = set()      # 수동 제외 캡처명(보통 비워둔다. 아래 자동 검출이 처리한다)
PANEL_GAP_SEC = 120       # 이 간격 이상 떨어져 찍힌 캡처는 비행 본체가 아님 → 패널 촬영으로 보고 제외.
                          #  ※ 패널은 비행 전/후 지상에서 찍는다. 번호가 순서를 벗어나 있어(0831은
                          #    비행전 패널이 IMG_0175, 비행후가 IMG_0174) 번호로 거를 수 없다.
                          #    촬영시각으로 묶으면 비행 본체와 수 분씩 떨어진 덩어리로 확실히 분리된다.
                          #    회색 패널은 NDWI 물마스크를 98% 통과해 패널 표면이 녹조로 라벨링되므로
                          #    반드시 빼야 한다. (2019년 잔여 이미지 3장도 같은 규칙에 자동으로 걸린다)
ALIGN        = True       # 밴드 정합(co-registration). 카메라는 밴드마다 렌즈가 따로라 5장이 서로 어긋난다.
                          #  ※ 이 데이터: RedEdge가 Red 대비 세로 −27px, 가로 +2px 만큼 일관되게 밀려 있었음.
                          #    정합 없이 NDCI=(RE−R)/(RE+R) 를 계산하면 27px 떨어진 '다른 지점'끼리 빼는 셈이라
                          #    녹조 띠의 위치가 통째로 밀린다(정합 전후 마스크 IoU 0.05~0.57).
ALIGN_REF    = "Green"    # 정합 기준 밴드 (나머지 4밴드를 여기에 맞춤)
ALIGN_NCALIB = 8          # 워프 행렬을 추정할 캡처 수. 질감이 많은 캡처를 골라 쓴다.
                          #  ※ 수면만 있는 캡처는 질감이 없어 ECC가 수렴하지 못한다. 렌즈 간 기하는 비행 중
                          #    고정이므로, 질감 있는 캡처들에서 구한 워프의 중앙값을 전 캡처에 적용한다.
ALIGN_CROP   = 40         # 정합 후 가장자리 무효영역 잘라내기(px). 워프로 밀려 빈 화소가 생기는 테두리.
ALIGN_MAX_SHIFT = 60      # 물리적으로 가능한 렌즈 오프셋 상한(px). 이보다 큰 추정치는 오검출로 보고 버린다.
NDWI_THRESH   = 0.0       # 물마스크 임계 (NDWI > 임계 → 물)
MIN_WATER_FRAC = 0.20     # 물 비율이 이보다 낮은 캡처는 사실상 육상 → 통계에서 제외
HEATMAP_RANGE = (-0.10, 0.30)   # 히트맵 컬러 범위(NDCI). 전 캡처 동일 → 이미지 간 비교 가능
RGB_PCT       = (1, 99.5) # RGB 스트레치 퍼센타일 (lo, hi). hi를 낮추면 밝아짐
RGB_GAMMA     = 1.0       # RGB 감마(<1이면 어두운 영역을 밝게). 물이 어두우면 1/1.4 정도로
SAVE_REFL    = True       # True면 5밴드 상대반사율 스택(.tif)도 저장(학습 입력 X)
REFL_DTYPE   = np.float16 # 스택 dtype. float16이면 용량 절반(캡처당 21MB→10.5MB).
                          #  ※ 반사율 범위(0.05~3.0)에서 float16 유효숫자 3자리면 충분하고,
                          #    어차피 학습 전에 밴드별 표준화를 하므로 정밀도 손실이 없다.
RADIOMETRIC = "official"  # "official" = MicaSense 공식 모델(a1·a2·a3 + 비네팅 + 행 기울기 + π/E)
                          # "relative" = 구 방식(BandSensitivity·GLOBAL_SCALE) — 재현·대조용으로만
                          #  ※ 2026-08-10 전환. 근거 = raw 프레임 5,391장 중 4,939장(92%)이
                          #    RadiometricCalibration·VignettingPolynomial 을 실제로 보유(전수 스캔).
                          #    "표준 계수가 메타에 없다"는 기존 판단은 계수가 없는 2일 중 하나로만
                          #    검증한 결과였다 → 반증됨.
                          #  ※ 공식 계수가 없는 촬영일(20230814·20230816)은 자동으로 relative 로 폴백한다.
MAX_DN       = 65536.0    # 16bit 정규화 상수 (micasense imageprocessing 과 동일)
                          #  ── 전환 검증 (2026-08-10 · AI Hub 절대반사율 대조, 3개 촬영일 × 표본 7프레임) ──
                          #   물 화소 중앙 반사율을 AI Hub 실측과 나눈 배율의 밴드 간 변동계수:
                          #        공식 0.121 / 0.159 / 0.135      구방식 0.599 / 0.595 / 0.588
                          #   → 구방식은 밴드마다 배율이 2~23배로 제각각이라 밴드 간 관계가 깨져 있었다.
                          #     공식 모델은 전 밴드가 거의 같은 배율로 모여 매칭 1차관문(배율 CV ≤ 0.25)을 통과한다.
                          #   ※ 남은 것 — 절대 스케일이 실측의 약 1/77 수준이다(촬영일별 1/37~1/123).
                          #     전 밴드 공통 배율이라 NDCI·NDWI 에는 영향이 없다. 임의 상수로 덮지 않고
                          #     DLS 조도 단위·태양각 보정을 규명해 해결한다. `미해결`
GLOBAL_SCALE = 1e-5       # [relative 폴백 전용] 상대반사율 → 0~1 근처로 맞추는 전역 상수
                          #  (모든 밴드 동일 → NDCI/NDWI 불변)
                          #  ※ 이전 값 1e-17은 반사율을 1e-13 수준으로 만들어, 지수 분모의 epsilon(1e-9)이
                          #    분모를 완전히 지배 → NDCI/NDWI 비율이 뭉개졌었음. norm_diff()로 스케일 불변화.
IMG_REGEX    = r"(IMG_\d+)"      # 캡처 매칭 키 (파일명 앞부분)
SUFFIX_REGEX = r"IMG_\d+_(\d+)"  # 파일명 끝숫자 (밴드 2순위 단서)

SUFFIX_TO_BAND = {               # 파일명 끝숫자 → 밴드 (2순위)
    "1": "Blue",
    "2": "Green",
    "3": "Red",
    "4": "NIR",
    "5": "RedEdge",
}
# ═══════════════════════════════════════════════════

BANDS = ["Blue", "Green", "Red", "RedEdge", "NIR"]


def norm_band(name):
    """밴드명 표기 변형을 표준 5개 이름으로 정규화. 모르면 None."""
    if not name:
        return None
    k = re.sub(r"[\s_\-]", "", str(name)).lower()   # "Red edge" "red_edge" → "rededge"
    table = {
        "blue": "Blue",
        "green": "Green",
        "red": "Red",
        "rededge": "RedEdge",
        "nir": "NIR", "nearir": "NIR", "nearinfrared": "NIR",
    }
    return table.get(k)


# ── BandSensitivity 이상값 보정 ────────────────────────────────────────────
# 20230814·20230816 두 촬영일만 메타의 BandSensitivity 가 정상값의 약 3.6e9 배로
# 기록돼 있다 (Blue 1.70e+09 vs 정상 0.441). 그대로 쓰면 반사율이 1e10 규모가 되어
# float16 저장에서 전 화소가 inf 가 되고, 밴드마다 배율이 달라 NDCI 까지 틀어진다.
#
# BandSensitivity 는 카메라 고유 방사보정 계수라 촬영일이 달라도 같아야 한다.
# 실제로 정상 촬영일들은 연도별로 완전히 같은 값을 쓴다 (실측, 24일 전수):
#     2022 (10일): 0.409 0.467 0.194 0.179 0.359      ※ 20220812 만 0.424 0.480 0.205 0.191 0.381
#     2023  (9일): 0.441 0.514 0.227 0.200 0.387
# → 이상값이 감지되면 같은 연도의 정상 계수로 대체한다.
SENS_NORMAL = {
    "2022": {"Blue": 0.409, "Green": 0.467, "Red": 0.194, "RedEdge": 0.179, "NIR": 0.359},
    "2023": {"Blue": 0.441, "Green": 0.514, "Red": 0.227, "RedEdge": 0.200, "NIR": 0.387},
}
SENS_MAX = 1e3           # 정상은 0.1~1.0 — 이 값을 넘으면 메타 오류로 본다
_sens_warned = set()


def _fix_sens(sens, band_name, ts, path):
    """BandSensitivity 가 비정상이면 같은 연도의 정상 계수로 바꾼다."""
    if sens is None or sens <= SENS_MAX:
        return sens
    year = (ts or "")[:4]
    table = SENS_NORMAL.get(year)
    fixed = table.get(band_name) if (table and band_name) else None
    key = (year, band_name)
    if key not in _sens_warned:
        _sens_warned.add(key)
        if fixed:
            print(f"  [메타보정] {year} {band_name}: BandSensitivity {sens:.4g} "
                  f"→ {fixed} (같은 연도 정상 촬영일 값)")
        else:
            print(f"  !! BandSensitivity 이상({sens:.4g}) 인데 대체할 정상 계수가 없다: {path}")
    return fixed if fixed else sens


def read_meta(path):
    """픽셀은 읽지 않고 메타만 (밴드 검사용 · 빠름)."""
    with tifffile.TiffFile(path) as t:
        p = t.pages[0]
        xmp = ""
        if "XMP" in p.tags:
            v = p.tags["XMP"].value
            xmp = v.decode("utf-8", "ignore") if isinstance(v, bytes) else str(v)

        def gx(tag, cast=float, default=None):
            m = re.search(rf"<[^>]*:{tag}>([^<]+)</", xmp)
            return cast(m.group(1)) if m else default

        def gxlist(tag):
            """rdf:Seq 로 감싼 수치 배열 태그를 읽는다 (RadiometricCalibration 등).

            gx() 의 정규식은 `<tag>값</tag>` 단일 값만 잡으므로 이 형식을 놓친다.
            """
            m = re.search(rf"<[^>]*:{tag}[^>]*>(.*?)</[^>]*:{tag}>", xmp, re.S)
            if not m:
                return None
            vals = re.findall(r"<rdf:li[^>]*>([^<]+)</rdf:li>", m.group(1))
            if not vals:
                vals = re.sub(r"<[^>]+>", " ", m.group(1)).split()
            try:
                return [float(v) for v in vals]
            except ValueError:
                return None

        ex  = p.tags["ExifTag"].value
        te  = ex["ExposureTime"][0] / ex["ExposureTime"][1]
        iso = ex.get("ISOSpeed", ex.get("ISOSpeedRatings", 100))
        iso = iso[0] if isinstance(iso, (tuple, list)) else iso
        bl  = p.tags["BlackLevel"].value[0] if "BlackLevel" in p.tags else 0.0
        ts = "%s.%s" % (ex.get("DateTimeOriginal", ""), str(ex.get("SubsecTime", ""))[:6])
        name = gx("BandName", str)
        return dict(
            E=gx("SpectralIrradiance"),          # DLS 밴드 조도
            # 방사 보정계수 a1 — 메타 이상값은 같은 연도 정상 계수로 대체 (SENS_NORMAL 주석 참조)
            sens=_fix_sens(gx("BandSensitivity"), norm_band(name or ""), ts, path),
            name=name,                           # 메타 밴드명 (1순위 신뢰 대상)
            radcal=gxlist("RadiometricCalibration"),    # 공식 방사보정 (a1, a2, a3)
            vpoly=gxlist("VignettingPolynomial"),       # 비네팅 다항식 계수 (낮은 차수부터)
            vcenter=gxlist("VignettingCenter"),         # 비네팅 중심 (x, y)
            wl=gx("CentralWavelength"),          # 중심파장 (참고 · 교차검증용)
            ts=ts if ts.strip(". ") else None,   # 촬영시각 (캡처 그룹핑 키 — 파일번호보다 신뢰)
            te=te, iso=iso, bl=bl,
        )


def read_band(path):
    """한 밴드 tif에서 DN 배열 + 방사보정 파라미터 + 메타 BandName 읽기."""
    b = read_meta(path)
    b["dn"] = tifffile.imread(path).astype(np.float32)
    return b


def resolve_band(path, folder_band, meta_name):
    """밴드 식별: (1) 메타 BandName → (2) 파일명 끝숫자 → (3) 폴더명."""
    b = norm_band(meta_name)
    if b:
        return b, "meta"
    m = re.search(SUFFIX_REGEX, os.path.basename(path))
    if m and m.group(1) in SUFFIX_TO_BAND:
        return SUFFIX_TO_BAND[m.group(1)], "suffix"
    return norm_band(folder_band) or folder_band, "folder"


def suffix_band(path):
    """파일명 끝숫자로부터 추정한 밴드 (검사용). 모르면 None."""
    m = re.search(SUFFIX_REGEX, os.path.basename(path))
    return SUFFIX_TO_BAND.get(m.group(1)) if m else None


def build_index():
    """폴더 스캔 → {캡처명: {밴드: 경로}}. 그룹핑 키는 '파일번호'가 아니라 '촬영시각'.

    ※ 파일번호로 묶으면 안 된다. 20220831 Blue 폴더는 IMG_0003부터 번호가 한 칸 밀려 있어
      (Blue/IMG_0003 의 촬영시각 == Green/IMG_0004 의 촬영시각), 번호로 묶으면 Blue만 5초 뒤에
      찍힌 다른 장면이 들어온다. 그 5초 동안 드론이 전진해 장면이 ~300px 어긋난다.
      20220916은 정상이라, 날짜별로 오프셋을 하드코딩하면 다음 날짜에서 또 깨진다.
      촬영시각(DateTimeOriginal+SubsecTime)은 밴드 간 마이크로초까지 일치하므로 이걸 키로 쓴다.
      캡처명은 기준밴드(ALIGN_REF)의 파일번호를 그대로 써서 기존 출력 파일명과 호환을 유지한다.
    """
    groups, nums = {}, {}
    for folder_band, path in FOLDERS.items():
        files = sorted(glob.glob(os.path.join(path, "*.tif")) +
                       glob.glob(os.path.join(path, "*.TIF")))
        for f in files:
            m = re.search(IMG_REGEX, os.path.basename(f))
            if not m:
                continue
            try:
                meta = read_meta(f)
            except Exception:
                continue
            band, _ = resolve_band(f, folder_band, meta["name"])
            key = meta["ts"] or m.group(1)        # 시각이 없으면 파일번호로 폴백
            groups.setdefault(key, {})[band] = f
            nums.setdefault(key, {})[band] = m.group(1)

    index, crossed = {}, []
    for key, bands in groups.items():
        num = nums[key]
        name = num.get(ALIGN_REF) or sorted(num.values())[0]   # 캡처명 = 기준밴드의 파일번호
        if name in EXCLUDE:
            continue
        index[name] = bands
        if len(set(num.values())) > 1:            # 밴드마다 파일번호가 다른 캡처
            crossed.append((name, dict(num)))

    if crossed:
        print(f"[매칭] 촬영시각으로 그룹핑 — 밴드 간 파일번호가 어긋난 캡처 {len(crossed)}개 발견")
        for name, num in crossed[:3]:
            print(f"   예) 캡처 {name}: " + " ".join(f"{b}={n}" for b, n in sorted(num.items())))
        print("   → 파일번호로 묶었다면 다른 시각의 장면이 섞였을 것 (자동 교정됨)")

    return drop_panels(index, groups, nums)


def drop_panels(index, groups, nums):
    """비행 본체와 시간상 동떨어진 캡처(= 지상에서 찍은 패널)를 제외한다.

    촬영시각으로 정렬해 PANEL_GAP_SEC 이내로 이어지는 구간(run)들로 쪼갠 뒤, 가장 큰 구간만
    비행으로 보고 나머지를 버린다. 패널은 번호가 순서를 벗어나 있어(0831: 비행전=IMG_0175,
    비행후=IMG_0174) 번호로는 못 거르지만, 시각으로는 수 분씩 떨어진 덩어리로 깔끔히 분리된다.
    """
    import datetime

    def parse(k):
        try:
            return datetime.datetime.strptime(k.split(".")[0], "%Y:%m:%d %H:%M:%S")
        except Exception:
            return None

    # 캡처명 → 촬영시각
    stamped = []
    for key in groups:
        t = parse(key)
        num = nums[key]
        name = num.get(ALIGN_REF) or sorted(num.values())[0]
        if t is not None and name in index:
            stamped.append((t, name))
    if len(stamped) < 2:
        return index

    stamped.sort()
    runs, cur = [], [stamped[0]]
    for prev, cur_item in zip(stamped, stamped[1:]):
        if (cur_item[0] - prev[0]).total_seconds() > PANEL_GAP_SEC:
            runs.append(cur); cur = []
        cur.append(cur_item)
    runs.append(cur)

    main = max(runs, key=len)
    dropped = [n for r in runs if r is not main for _, n in r]
    for n in dropped:
        index.pop(n, None)
    for n in list(EXCLUDE):
        index.pop(n, None)

    if dropped:
        span = f"{main[0][0].time()}~{main[-1][0].time()}"
        print(f"[패널제외] 비행 본체 {len(main)}개 ({span}) · 시간상 동떨어진 캡처 {len(dropped)}개 제외")
        for r in runs:
            if r is main:
                continue
            print(f"   {[n for _, n in r]}  @ {r[0][0]}  (본체와 {PANEL_GAP_SEC}초 이상 떨어짐)")
    return index


def check_bands(index, verbose_limit=20):
    """
    밴드 일치 검사: 메타 BandName vs 파일명 끝숫자 매핑이 서로 맞는지.
    반환: (불일치 리스트, 메타 없는 파일 리스트)
    """
    print("=" * 68)
    print("[검사] 메타데이터 BandName ↔ 파일명 끝숫자 매핑 일치 여부")
    print("=" * 68)

    mismatch, no_meta, n = [], [], 0
    per_band_wl = {}          # 표준밴드 → 관측된 중심파장 집합 (교차검증)

    for img in sorted(index):
        for folder_band, path in sorted(index[img].items()):
            n += 1
            try:
                m = read_meta(path)
            except Exception as e:
                no_meta.append((path, f"읽기 실패: {e}"))
                continue
            meta = norm_band(m["name"])
            suf  = suffix_band(path)
            if meta is None:
                no_meta.append((path, f"BandName 없음/미인식 (raw={m['name']!r})"))
                continue
            per_band_wl.setdefault(meta, set()).add(m["wl"])
            if suf is not None and meta != suf:
                mismatch.append((path, folder_band, m["name"], meta, suf))

    print(f"검사한 파일: {n}개 (캡처 {len(index)}개)")

    # 캡처 그룹핑 확인 (5개 파일 · 끝숫자 1~5 전부)
    bad_group = []
    for img, d in sorted(index.items()):
        sufs = sorted(filter(None, (re.search(SUFFIX_REGEX, os.path.basename(p)).group(1)
                                    for p in d.values()
                                    if re.search(SUFFIX_REGEX, os.path.basename(p)))))
        if len(d) != 5 or sufs != ["1", "2", "3", "4", "5"]:
            bad_group.append((img, sorted(d), sufs))
    full = len(index) - len(bad_group)
    print(f"그룹핑: 5밴드(_1~_5) 완전한 캡처 {full}개 · 불완전 {len(bad_group)}개")
    for img, folders, sufs in bad_group[:verbose_limit]:
        print(f"   [불완전] {img}: 폴더={folders} 끝숫자={sufs}")

    # 메타 없음
    if no_meta:
        print(f"\n메타 BandName 없음/미인식: {len(no_meta)}개 → 끝숫자 매핑으로 대체됨")
        for p, why in no_meta[:verbose_limit]:
            print(f"   [메타없음] {p}: {why}")
    else:
        print("\n메타 BandName: 전 파일 인식 OK")

    # 불일치
    if mismatch:
        print(f"\n!! 불일치 {len(mismatch)}개 (메타 ≠ 끝숫자) — 메타 기준으로 처리됩니다")
        for p, fb, raw, meta, suf in mismatch[:verbose_limit]:
            print(f"   [불일치] {p}\n            폴더={fb} · 메타={raw}({meta}) · 끝숫자매핑={suf}")
        if len(mismatch) > verbose_limit:
            print(f"   ... 외 {len(mismatch) - verbose_limit}개")
    else:
        print("불일치: 없음 — 메타 BandName과 끝숫자 매핑(_1=Blue _2=Green _3=Red _4=NIR _5=RedEdge)이 전부 일치")

    # 중심파장 교차검증 (밴드가 뒤바뀌면 여기서도 티가 남)
    print("\n밴드별 중심파장(nm) — 메타 기준:")
    for b in BANDS:
        wls = sorted(w for w in per_band_wl.get(b, set()) if w is not None)
        print(f"   {b:8s}: {wls if wls else '(없음)'}")

    print("=" * 68)
    return mismatch, no_meta


def _vignette_map(b):
    """VignettingPolynomial + VignettingCenter → 화소별 비네팅 보정 배수.

    micasense imageprocessing 과 동일한 정의:
        계수는 낮은 차수부터 저장돼 있으므로 뒤집고 상수항 1.0 을 붙여 polyval 에 넣는다.
        보정 배수 = 1 / poly(r) · r = 비네팅 중심으로부터의 거리
    계수가 없으면 None (보정 생략).
    """
    poly, cen = b.get("vpoly"), b.get("vcenter")
    if not poly or not cen or len(cen) < 2:
        return None
    h, w = b["dn"].shape
    x, y = np.meshgrid(np.arange(w, dtype=np.float32),
                       np.arange(h, dtype=np.float32))
    r = np.hypot(x - float(cen[0]), y - float(cen[1]))
    p = np.array(list(poly)[::-1] + [1.0], dtype=np.float64)
    return (1.0 / np.polyval(p, r)).astype(np.float32)


def to_reflectance(b):
    """DN → 반사율. 실패 요소 있으면 None.

    RADIOMETRIC == "official" 이고 공식 계수가 있으면 MicaSense 공식 모델을 쓴다:
        V = 비네팅 보정          R = 1 / (1 + a2·y/te − a3·y)      ← 행(row) 노출 기울기 보정
        L = V·R·(DN − BlackLevel) / (gain·te) · a1 / 65536         ← 복사휘도
        ρ = π · L / E                                              ← 반사율 (E = DLS 밴드 조도)

    공식 계수가 없는 촬영일(20230814·20230816)은 구 방식(BandSensitivity)으로 폴백한다.
    """
    E = b["E"]
    if E in (None, 0):
        return None
    dn = b["dn"].astype(np.float32)
    te, bl = b["te"], b["bl"]
    g = b["iso"] / 100.0

    a = b.get("radcal")
    if RADIOMETRIC == "official" and a and len(a) >= 3 and te:
        a1, a2, a3 = float(a[0]), float(a[1]), float(a[2])
        V = _vignette_map(b)
        h = dn.shape[0]
        yy = np.arange(h, dtype=np.float32)[:, None]
        R = 1.0 / (1.0 + a2 * yy / te - a3 * yy)
        L = (V if V is not None else 1.0) * R * (dn - bl)
        np.clip(L, 0, None, out=L)
        L = L / (g * te) * a1 / MAX_DN
        return (np.pi * L / E).astype(np.float32)

    # ── 폴백: 상대보정 (공식 계수 없는 촬영일) ──
    if b["sens"] in (None, 0):
        return None
    L = (b["sens"] / g) * (dn - bl) / te
    return ((L / E) * GLOBAL_SCALE).astype(np.float32)


def norm_diff(a, b):
    """정규화 차분지수 (a-b)/(a+b). 분모가 0에 가까운 화소만 0으로.

    ※ 고정 epsilon을 더하면 반사율 스케일이 작을 때 분모를 지배해 지수가 뭉개진다.
       (이전 버그: refl~1e-13 인데 eps=1e-9 → NDCI가 사실상 부호만 남음)
       여기서는 분모로 나눌 수 있는 화소만 실제로 나눠 스케일 불변을 보장한다.
    """
    a = a.astype(np.float64)
    b = b.astype(np.float64)
    den = a + b
    out = np.zeros_like(den, dtype=np.float32)
    m = np.abs(den) > np.finfo(np.float32).tiny
    out[m] = ((a[m] - b[m]) / den[m]).astype(np.float32)
    return out


_WARPS = None      # {밴드: 3x3 호모그래피} — ALIGN_REF 좌표계로 보내는 변환. estimate_warps()가 채운다.


def _u8(a):
    """ECC 입력용 8bit 정규화 (1~99 퍼센타일)."""
    a = a.astype(np.float32)
    lo, hi = np.percentile(a, 1), np.percentile(a, 99)
    return (np.clip((a - lo) / (hi - lo + 1e-9), 0, 1) * 255).astype(np.uint8)


def _texture(a):
    """질감 점수(그래디언트 크기 평균). 수면만 있는 캡처는 낮게 나온다."""
    g = np.gradient(a.astype(np.float32))
    return float(np.hypot(g[0], g[1]).mean())


def estimate_warps(index, captures):
    """질감 있는 캡처들에서 밴드별 호모그래피를 구해 중앙값을 취한다.

    렌즈 간 기하는 비행 중 고정이므로 캡처마다 따로 풀 필요가 없다. 오히려 수면처럼 질감 없는
    장면에서 ECC를 돌리면 수렴하지 못하고 엉뚱한 변환을 뱉으므로, 질감 있는 캡처만 골라 쓴다.
    """
    global _WARPS
    import cv2

    # 1) 질감 점수로 정합용 캡처 고르기 (전 캡처를 다 읽지 않도록 균등 샘플)
    probe = captures[:: max(1, len(captures) // 30)][:30]
    scored = []
    for img in probe:
        try:
            paths = {resolve_band(p, fb, read_meta(p)["name"])[0]: p for fb, p in index[img].items()}
            if ALIGN_REF not in paths:
                continue
            scored.append((_texture(tifffile.imread(paths[ALIGN_REF])), img, paths))
        except Exception:
            continue
    scored.sort(reverse=True)
    calib = scored[:ALIGN_NCALIB]
    print(f"[정합] 워프 추정용 캡처 {len(calib)}개 (질감 상위): {[c[1] for c in calib]}")

    # 2) 1단계 — 위상상관으로 평행이동을 robust하게 추정 (캡처별 → 중앙값)
    #    ECC를 항등행렬에서 바로 돌리면 호모그래피가 발산한다(Blue가 (-65,+92)px로 튀었었음).
    #    렌즈 오프셋은 거의 순수 평행이동이므로 여기서 먼저 정확한 출발점을 잡는다.
    shifts = {b: [] for b in BANDS if b != ALIGN_REF}
    imgs8 = []
    for _, img, paths in calib:
        ref = _u8(tifffile.imread(paths[ALIGN_REF]))
        movs = {}
        han = cv2.createHanningWindow(ref.shape[::-1], cv2.CV_64F)   # 테두리 효과 억제
        rf = np.float64(ref)
        for b in shifts:
            mov = _u8(tifffile.imread(paths[b]))
            movs[b] = mov
            (dx, dy), resp = cv2.phaseCorrelate(rf, np.float64(mov), han)
            # 렌즈 오프셋은 물리적으로 수십 px 수준. 그보다 큰 값은 위상상관이 엉뚱한 봉우리를
            # 잡은 것이다(Blue가 +319px로 튀었었음). 범위를 벗어나면 버린다.
            if resp > 0.02 and abs(dx) <= ALIGN_MAX_SHIFT and abs(dy) <= ALIGN_MAX_SHIFT:
                shifts[b].append((dx, dy))
        imgs8.append((ref, movs))

    med = {}
    for b, s in shifts.items():
        if s:
            a = np.array(s)
            med[b] = (float(np.median(a[:, 0])), float(np.median(a[:, 1])))
            continue
        # 위상상관이 못 풀면 ECC 평행이동으로 재시도 (항등행렬에서 출발해도 안정적)
        print(f"  {b}: 위상상관 실패 → ECC 평행이동으로 재추정")
        cand = []
        for ref, movs in imgs8:
            try:
                w = np.array([[1, 0, 0], [0, 1, 0]], dtype=np.float32)
                cc, w = cv2.findTransformECC(
                    ref, movs[b], w, cv2.MOTION_TRANSLATION,
                    (cv2.TERM_CRITERIA_EPS | cv2.TERM_CRITERIA_COUNT, 500, 1e-7), None, 5)
                if cc > 0.2 and abs(w[0, 2]) <= ALIGN_MAX_SHIFT and abs(w[1, 2]) <= ALIGN_MAX_SHIFT:
                    cand.append((float(w[0, 2]), float(w[1, 2])))
            except cv2.error:
                continue
        if cand:
            a = np.array(cand)
            med[b] = (float(np.median(a[:, 0])), float(np.median(a[:, 1])))
        else:
            print(f"  !! {b}: 정합 실패 — 이 밴드는 보정 없이 처리됩니다")
            med[b] = (0.0, 0.0)

    # 3) 2단계 — 그 이동량에서 출발해 ECC(어파인)로 미세보정. 결과가 출발점에서 크게
    #    벗어나면(발산) 버리고 평행이동만 쓴다.
    crit = (cv2.TERM_CRITERIA_EPS | cv2.TERM_CRITERIA_COUNT, 200, 1e-6)
    _WARPS = {ALIGN_REF: np.eye(3, dtype=np.float32)}
    for b in shifts:
        dx, dy = med[b]
        refined, ok = [], 0
        for ref, movs in imgs8:
            w = np.array([[1, 0, dx], [0, 1, dy]], dtype=np.float32)
            try:
                cc, w2 = cv2.findTransformECC(ref, movs[b], w.copy(), cv2.MOTION_AFFINE, crit, None, 5)
            except cv2.error:
                continue
            drift = np.hypot(w2[0, 2] - dx, w2[1, 2] - dy)
            if cc > 0.3 and drift < 8:            # 출발점에서 8px 이상 튀면 발산으로 보고 버림
                refined.append(w2); ok += 1
        if refined:
            A = np.median(np.stack(refined), axis=0)
        else:
            A = np.array([[1, 0, dx], [0, 1, dy]], dtype=np.float32)
        W = np.eye(3, dtype=np.float32); W[:2] = A
        _WARPS[b] = W
        tag = f"ECC보정 {ok}/{len(imgs8)}" if refined else "평행이동만(ECC 실패)"
        print(f"  {b:8s}: 이동(dx,dy)=({W[0,2]:+6.1f},{W[1,2]:+6.1f})px   {tag}")
    return _WARPS


def apply_warps(refl):
    """밴드별 호모그래피 적용 + 테두리 무효영역 crop."""
    import cv2
    h, w = refl[ALIGN_REF].shape
    out = {}
    for b in BANDS:
        W = _WARPS.get(b, np.eye(3, dtype=np.float32))
        if np.allclose(W, np.eye(3)):
            out[b] = refl[b]
        else:
            out[b] = cv2.warpPerspective(refl[b], W, (w, h),
                                         flags=cv2.INTER_LINEAR | cv2.WARP_INVERSE_MAP,
                                         borderMode=cv2.BORDER_CONSTANT, borderValue=0)
    c = ALIGN_CROP
    return {b: v[c:h - c, c:w - c] for b, v in out.items()}


def load_capture(index, img):
    """캡처 하나 → 밴드별 반사율 dict (실패 시 None). ALIGN이면 정합·crop까지."""
    band = {}
    for fb, p in index[img].items():
        b = read_band(p)
        k, _ = resolve_band(p, fb, b["name"])
        band[k] = b
    if set(band) != set(BANDS):
        return None
    refl = {k: to_reflectance(band[k]) for k in BANDS}
    if any(v is None for v in refl.values()):
        return None
    if ALIGN and _WARPS is not None:
        refl = apply_warps(refl)
    return refl


def indices(refl):
    """반사율 → (NDWI, 물마스크, NDCI)."""
    ndwi  = norm_diff(refl["Green"], refl["NIR"])
    water = ndwi > NDWI_THRESH
    ndci  = norm_diff(refl["RedEdge"], refl["Red"])
    return ndwi, water, ndci


def ndci_stats(index):
    """물 영역 NDCI 분포 출력 → NDCI_THRESH 결정용."""
    captures = sorted(k for k, v in index.items() if len(v) == 5)
    PCT = [10, 25, 50, 75, 90, 95]
    rows, pool = [], []
    rng = np.random.default_rng(0)

    print("=" * 88)
    print("[분포] 물 영역 NDCI 퍼센타일")
    print("=" * 88)
    for i, img in enumerate(captures, 1):
        refl = load_capture(index, img)
        if refl is None:
            continue
        _, water, ndci = indices(refl)
        wf = float(water.mean())
        v = ndci[water]
        if v.size == 0:
            continue
        rows.append((img, wf, np.percentile(v, PCT)))
        if wf >= MIN_WATER_FRAC:
            pool.append(rng.choice(v, size=min(v.size, 20000), replace=False))
        if i % 25 == 0:
            print(f"  ...스캔 {i}/{len(captures)}", flush=True)

    print(f"\n{'IMG':<12}{'물%':>7}" + "".join(f"{f'p{p}':>9}" for p in PCT))
    for img, wf, q in rows:
        if wf < MIN_WATER_FRAC:
            continue
        print(f"{img:<12}{100*wf:>6.1f}%" + "".join(f"{x:>9.3f}" for x in q))

    land = [img for img, wf, _ in rows if wf < MIN_WATER_FRAC]
    print(f"\n[물 비율 {100*MIN_WATER_FRAC:.0f}% 미만 = 사실상 육상] {len(land)}개 (통계에서 제외)")

    allv = np.concatenate(pool)
    print("\n" + "=" * 88)
    print(f"[전체 통합] 물 캡처 {len(pool)}개 · 물영역 화소 샘플 {allv.size:,}개")
    print("=" * 88)
    for p in [1, 5, 10, 25, 50, 75, 90, 95, 99]:
        print(f"  p{p:<3}= {np.percentile(allv, p):+.4f}")
    print(f"  mean= {allv.mean():+.4f}   std= {allv.std():.4f}")
    print("\n  임계별 '녹조 후보'가 될 물화소 비율:")
    for t in [0.0, 0.02, 0.05, 0.08, 0.10, 0.12, 0.15, 0.18, 0.20, 0.25, 0.30]:
        print(f"    NDCI > {t:4.2f}  →  {100*(allv>t).mean():5.1f}%")
    print("=" * 88)
    return allv


def stretch8(x, mask=None, lo_p=2, hi_p=98, gamma=1/1.8):
    """퍼센타일 스트레치 + 감마 → 0~1.

    mask(물 영역)를 주면 그 영역 기준으로 lo/hi를 잡아 어두운 수면이 뭉개지지 않게 한다.
    감마(<1)는 어두운 쪽을 밝게 들어올린다.
    """
    v = x[mask] if (mask is not None and np.any(mask)) else x
    lo, hi = np.percentile(v, lo_p), np.percentile(v, hi_p)
    if hi <= lo:
        lo, hi = float(np.min(x)), float(np.max(x))
    y = np.clip((x - lo) / (hi - lo + 1e-12), 0, 1)
    return y ** gamma


def make_rgb(refl):
    """반사율 R/G/B → 자연색 8bit.

    1) 그레이월드 화이트밸런스: BandSensitivity가 밴드마다 달라 그대로 합치면 초록으로 쏠린다.
    2) 세 밴드 '공통' lo/hi로 스트레치: 밴드별로 따로 늘이면 밴드 비율(=색)이 깨져 무지개가 된다.
    """
    ch = [refl["Red"], refl["Green"], refl["Blue"]]
    mus = [float(x.mean()) for x in ch]
    m   = float(np.mean(mus))
    wb  = [x * (m / mu) if mu > 0 else x for x, mu in zip(ch, mus)]

    pool   = np.concatenate([x.ravel()[::7] for x in wb])   # 서브샘플로 퍼센타일
    lo, hi = np.percentile(pool, RGB_PCT)
    if hi <= lo:
        lo, hi = float(pool.min()), float(pool.max()) + 1e-12
    out = np.dstack([np.clip((x - lo) / (hi - lo), 0, 1) ** RGB_GAMMA for x in wb])
    return (out * 255).astype(np.uint8)


def colorize_ndci(ndci, water, vmin, vmax, base_gray=None):
    """물 영역 NDCI → 파랑(낮음)~초록~노랑~빨강(높음) 히트맵. 육지는 회색.

    컬러 범위는 HEATMAP_RANGE로 전 캡처 고정 → 이미지끼리 색을 직접 비교할 수 있다.
    """
    t = np.clip((ndci - vmin) / (vmax - vmin + 1e-12), 0, 1)
    stops = [0.00, 0.25, 0.50, 0.75, 1.00]           # 파랑 → 청록 → 초록 → 노랑 → 빨강
    r = np.interp(t, stops, [0.13, 0.10, 0.35, 0.99, 0.84])
    g = np.interp(t, stops, [0.29, 0.68, 0.74, 0.80, 0.15])
    b = np.interp(t, stops, [0.71, 0.72, 0.26, 0.15, 0.12])
    heat = np.dstack([r, g, b])

    # 육지: 원본 밝기의 흐린 회색(위치 파악용 배경)
    if base_gray is None:
        land = np.full_like(heat, 0.25)
    else:
        g8 = 0.25 + 0.45 * base_gray                  # 0.25~0.70 회색 (히트맵 색과 안 겹치게)
        land = np.dstack([g8, g8, g8])

    out = np.where(water[..., None], heat, land)
    return (np.clip(out, 0, 1) * 255).astype(np.uint8)


def add_colorbar(rgb8, vmin, vmax):
    """이미지 하단에 컬러바 + 눈금 라벨을 덧그린다."""
    from PIL import Image, ImageDraw
    im = Image.fromarray(rgb8)
    W, H = im.size
    bar_h, pad = max(10, H // 45), max(6, H // 90)
    canvas = Image.new("RGB", (W, H + bar_h + 3 * pad), (20, 20, 20))
    canvas.paste(im, (0, 0))

    x = np.linspace(0, 1, W)
    stops = [0.00, 0.25, 0.50, 0.75, 1.00]
    r = np.interp(x, stops, [0.13, 0.10, 0.35, 0.99, 0.84])
    g = np.interp(x, stops, [0.29, 0.68, 0.74, 0.80, 0.15])
    b = np.interp(x, stops, [0.71, 0.72, 0.26, 0.15, 0.12])
    bar = (np.clip(np.dstack([r, g, b]), 0, 1) * 255).astype(np.uint8)
    bar = np.repeat(bar, bar_h, axis=0)
    canvas.paste(Image.fromarray(bar), (0, H + pad))

    d = ImageDraw.Draw(canvas)
    y = H + pad + bar_h + 1
    d.text((4, y), f"NDCI {vmin:+.2f}", fill=(200, 200, 200))
    d.text((W // 2 - 40, y), f"algae threshold {NDCI_THRESH:+.2f}", fill=(230, 230, 230))
    d.text((W - 70, y), f"{vmax:+.2f}", fill=(200, 200, 200))
    # 임계 위치 표시
    tx = int(W * (NDCI_THRESH - vmin) / (vmax - vmin + 1e-12))
    if 0 <= tx < W:
        d.line([(tx, H + pad), (tx, H + pad + bar_h)], fill=(255, 255, 255), width=2)
    return np.array(canvas)


def process(index):
    os.makedirs(OUT_DIR, exist_ok=True)
    from PIL import Image

    captures = sorted(k for k, v in index.items() if len(v) == 5)
    vmin, vmax = HEATMAP_RANGE
    print(f"\n[처리] 완전한 캡처(5밴드) {len(captures)}개 · NDCI_THRESH={NDCI_THRESH}")
    if not captures:
        print("!! 5밴드가 모두 매칭된 캡처가 없습니다. 폴더 경로/파일명(IMG번호)을 확인하세요.")
        return

    ok, land_cnt = 0, 0
    for i, img in enumerate(captures, 1):
        try:
            refl = load_capture(index, img)
            if refl is None:
                print(f"  [건너뜀] {img}: 밴드 매핑 불완전 또는 조도/보정계수 메타 없음")
                continue

            ndwi, water, ndci = indices(refl)

            # 녹조 후보 라벨(물영역 & NDCI>임계) — 오탐 포함(약지도)
            algae = (water & (ndci > NDCI_THRESH)).astype(np.uint8) * 255

            # RGB: 그레이월드 WB + 공통 스트레치 (검게 뭉개짐/색 왜곡 방지)
            rgb8 = make_rgb(refl)
            Image.fromarray(rgb8).save(os.path.join(OUT_DIR, f"{img}_rgb.png"))

            # NDCI 연속값(물영역만) — 학습/분석용
            ndci_w = np.where(water, ndci, 0).astype(np.float32)
            tifffile.imwrite(os.path.join(OUT_DIR, f"{img}_ndci.tif"), ndci_w)

            # 녹조 강도 히트맵(눈으로 보는 용) — 컬러바 포함
            gray = stretch8(refl["Green"], gamma=1 / 1.6)
            heat = colorize_ndci(ndci, water, vmin, vmax, base_gray=gray)
            Image.fromarray(add_colorbar(heat, vmin, vmax)).save(
                os.path.join(OUT_DIR, f"{img}_ndci_heatmap.png"))

            # 편집기 배경용 히트맵 — 컬러바 없이 마스크와 '같은 크기'로.
            #  ※ 컬러바가 붙으면 세로가 길어져 마스크와 격자가 어긋난다. 배경은 마스크와
            #    화소 대 화소로 일치해야 하므로 배경용은 따로 낸다.
            Image.fromarray(heat).save(os.path.join(OUT_DIR, f"{img}_ndci_bg.png"))

            # 녹조 후보 이진 마스크(라벨 에디터 입력)
            Image.fromarray(algae).save(os.path.join(OUT_DIR, f"{img}_algae_mask.png"))

            # RedEdge 배경(편집기 표시용) — 반드시 여기서 내보낸다.
            #  ※ 편집기가 원본 밴드 폴더에서 직접 RedEdge를 읽으면 '정합 전 · crop 전' 영상이라
            #    마스크(정합 후, 1200x880)와 좌표계도 크기도 달라져 화면에서 어긋난다.
            #    배경은 마스크와 같은 파이프라인을 통과한 것이어야 한다.
            reg = stretch8(refl["RedEdge"], gamma=1 / 1.6)
            Image.fromarray((reg * 255).astype(np.uint8), "L").save(
                os.path.join(OUT_DIR, f"{img}_rededge.png"))

            if SAVE_REFL:
                # 채널 순서는 BANDS = [Blue, Green, Red, RedEdge, NIR] 고정. 학습 로더가 이 순서를 가정한다.
                stack = np.stack([refl[k] for k in BANDS]).astype(REFL_DTYPE)
                tifffile.imwrite(os.path.join(OUT_DIR, f"{img}_refl.tif"), stack)

            wf = float(water.mean())
            if wf < MIN_WATER_FRAC:
                land_cnt += 1
            ok += 1
            if i % 20 == 0 or i == len(captures):
                af = algae.mean() / 255
                frac = 100 * af / wf if wf > 0 else 0
                print(f"  진행 {i}/{len(captures)}  물 {100*wf:5.1f}% · "
                      f"녹조후보 {100*af:5.1f}%(화면) / {frac:5.1f}%(물 대비)")
        except Exception as e:
            print(f"  [오류] {img}: {e}")

    print(f"\n[완료] {ok}/{len(captures)} 캡처 처리 → {OUT_DIR}")
    print(f"  · 물 비율 {100*MIN_WATER_FRAC:.0f}% 미만(사실상 육상) 캡처 {land_cnt}개 — 라벨 가치 낮으니 제외 검토")
    print("  · {IMG}_ndci_heatmap.png 로 녹조 분포를 눈으로 확인 → 임계 재조정하려면 --stats")
    print("다음: 라벨 에디터로 *_algae_mask.png 의 오탐을 수정 → *_label.png 저장 → 학습")


def main():
    only_check = "--check" in sys.argv
    only_stats = "--stats" in sys.argv

    index = build_index()
    if not index:
        print("!! tif를 찾지 못했습니다. 스크립트를 20220831 폴더 안에서 실행하세요.")
        return

    captures_all = sorted(k for k, v in index.items() if len(v) == 5)
    if ALIGN and not only_check and captures_all:
        estimate_warps(index, captures_all)

    if only_stats:
        ndci_stats(index)
        return

    mismatch, no_meta = check_bands(index)

    if only_check:
        return
    if mismatch:
        print("\n!! 메타와 끝숫자 매핑이 다른 파일이 있습니다. 위 목록을 확인하세요.")
        print("   (메타 BandName을 신뢰해 처리합니다. 그대로 진행하려면 아래 계속 진행됨)")

    process(index)


if __name__ == "__main__":
    main()
