# -*- coding: utf-8 -*-
"""호수 초안 마스크 — 위성 배경에서 **색과 질감**으로 물을 가른다.

`mask.py` 는 사람이 빈 종이에 호수를 그리게 한다. 회남 하나가 81 ha 다. 여기는 그
빈 종이를 **초안으로 채워** 사람이 다듬기만 하면 되게 한다. 실측(2026-08-26)으로
사람이 승인한 마스크의 **99.0 %** 를 덮었고 놓친 것은 0.79 ha 였다.

계산은 순수하다 — 파일도 경로도 모르고 배열만 받는다. 배경을 굽는 것은 `basemap.py`,
좌표로 저장하는 것은 `mask.py:ingest` 와 같은 `raster.write_mask` 다.

## 왜 색만으로는 안 되나

`(B−R)/(B+R)` 에 Otsu 임계 하나면 덮음 97.8 % 가 나온다. 그런데 **북사면 그늘진
활엽수림이 같이 걸린다** — 어둡고 채도가 낮아 물과 색이 겹친다. 게다가 그 숲은 호수와
이어져 있어서 덩어리 필터로도 안 떨어진다.

가르는 축은 **질감**이다. 국소 표준편차(휘도, 7×7)를 재면 물 0.0053 · 육지 0.0509 로
**9.6 배** 벌어진다. 그늘이어도 우듬지 결은 남기 때문이다.

## 그런데 질감을 그냥 곱하면 안 된다 — 여기서 한 번 틀렸다

7×7 창이 물가에서 육지를 물어 거칠어진다. 그래서 곱하는 순간 **물가 띠가 깎인다** —
덮음이 97.8 → 96.3 % 로 떨어졌다. 없애려던 오탐보다 손해가 컸다.

매트는 물가 5~15 m 띠에 산다. 그 띠를 깎는 것은 이 도구가 존재하는 이유를 스스로
무너뜨리는 일이다 (마스크가 2.88 ha 깎여 매트가 통째로 죽은 적이 있다).

**해법은 재구성이다** — `detect.py:find()` 의 ④ 와 같은 논리다. 질감은 속살에서만
판정하고, 거기서 물가 쪽으로 되불리되 색 마스크 밖으로는 못 나가게 한다. 물가 띠는
확실한 물에서 몇 화소 안이라 되살아나고, 숲 속살은 어느 물에서도 멀어서 안 돌아온다.

    색만                 130.9 ha   덮음 97.83 %
    색 × 질감            114.7 ha   덮음 96.28 %   ← 물가를 깎았다
    색 × 질감 → 되불림   121.3 ha   덮음 97.79 %   ← 오탐 9.5 ha 만 사라졌다

## 넉넉한 쪽으로 틀린다

오차 방향이 비대칭이다. **넉넉하면** 육지가 딸려와 오탐이 되고 화면의 「오탐 가능성」이
짚어준다 — 잡힌다. **빡빡하면** 매트가 조용히 죽는다 — 아무도 안 알려준다.

그래서 기본값은 넉넉한 쪽이다. 초안이 사람 승인본보다 큰 것은 결함이 아니라 설계다.
"""
from __future__ import annotations

import numpy as np

# ── 기본값 — 회남 실측에서 왔다. 수역마다 물색이 다르므로 인자로 뺀다 ──────
TEXTURE_K = 7       # 국소 표준편차 창 (화소). 클수록 잘 갈리지만 물가를 더 문다
REGROW_PX = 8       # 속살에서 물가 쪽으로 되불릴 거리 (화소)
CORE_HA = 0.10      # 속살로 인정할 최소 덩어리
MIN_HA = 0.05       # 최종 마스크에 남길 최소 덩어리
CLOSE_PX = 5        # 닫기 구조요소 (다리·좁은 목을 잇는다)
SMOOTH_PX = 2.0     # 절단선을 매끈하게 — 가우시안 σ(화소). 나무 그늘이 만드는 1~3 px 잔물결을 편다
SHADOW_LUM = 0.75   # 본체에서 떨어진 덩어리는 밝기 중앙값이 본체의 이 배 미만이면 그늘이다
HOLE_HA = 0.01      # 물 안의 구멍은 이보다 작으면 메운다 (배·부표·잡음). 크면 섬이다 — 남긴다
ISLAND_LUM = 1.3    # 큰 구멍이라도 물보다 이 배 이상 밝지 않고 매끈하면 물이다 (파도·잡음)


def otsu(v):
    """Otsu 임계 — 두 무리로 갈랐을 때 무리 사이 분산이 최대가 되는 값.

    `skimage` 를 안 쓴다. 폐쇄망 납품에서 의존성 하나가 wheel 하나다 —
    이 스무 줄이면 되는 것을 위해 패키지를 늘리지 않는다.
    """
    v = np.asarray(v, np.float64).ravel()
    v = v[np.isfinite(v)]
    if v.size == 0:
        raise ValueError("빈 배열 — 임계를 못 정합니다")
    hist, edge = np.histogram(v, bins=256)
    hist = hist.astype(np.float64)
    mid = (edge[:-1] + edge[1:]) / 2
    w = hist.cumsum()                                  # 아래쪽 무리 무게
    m = (hist * mid).cumsum()                          # 아래쪽 무리 모멘트
    tot, mt = w[-1], m[-1]
    with np.errstate(invalid="ignore", divide="ignore"):
        between = (mt * w / tot - m) ** 2 / (w * (tot - w))
    i = int(np.nanargmax(between))
    return float((edge[i] + edge[i + 1]) / 2)


def water_index(rgb):
    """`(B−R)/(B+R)` — 물은 파랑이 빨강보다 세다.

    NIR 이 없는 렌더링 RGB 에서 쓸 수 있는 것 중 이것이 제일 낫다. 견줘 본 것들:

        (B−R)/(B+R)          IoU 0.687   ← 채택
        (B−R)/(B+R) − 채도    IoU 0.681
        (B−G)/(B+G)          IoU 0.373
        −휘도                 IoU 0.293   그늘진 숲이 통째로 걸린다
        −max(R,G,B)          IoU 0.289

    휘도 계열이 무너지는 이유가 그대로 이 모듈의 주제다 — **어둡다 ≠ 물이다.**
    """
    R, G, B = _rgb01(rgb)
    return (B - R) / (B + R + 1e-6)


def roughness(rgb, k=TEXTURE_K):
    """휘도의 국소 표준편차 — 물은 매끄럽고 우듬지는 거칠다.

    적분영상(uniform_filter) 두 번으로 `E[x²] − E[x]²` 를 낸다. 창 크기와 무관하게
    같은 값이 나오므로 큰 창에서도 싸다.
    """
    from scipy.ndimage import uniform_filter

    R, G, B = _rgb01(rgb)
    lum = 0.299 * R + 0.587 * G + 0.114 * B
    mu = uniform_filter(lum, k)
    var = uniform_filter(lum * lum, k) - mu * mu
    return np.sqrt(np.maximum(var, 0.0))


def draft(rgb, res=1.0, *, color_t=None, texture_k=TEXTURE_K, texture_t=None,
          regrow=REGROW_PX, core_ha=CORE_HA, min_ha=MIN_HA, close_px=CLOSE_PX,
          smooth_px=SMOOTH_PX, shadow_lum=SHADOW_LUM, hole_ha=HOLE_HA, island_lum=ISLAND_LUM,
          log=None):
    """위성 RGB(H,W,3) → 호수 초안 마스크(H,W) 와 그 경위(dict).

        ① 색      idx = (B−R)/(B+R) ≥ Otsu                  넓게 잡는다
        ② 질감    sd  = 국소표준편차(휘도, k)  < Otsu        매끄러운 곳
        ③ 속살    ① ∩ ② 에서 core_ha 이상 덩어리만          확실한 물
        ④ 되불림  dilate(③, regrow) ∩ ①                     물가 띠를 살린다
        ⑤ 정리    닫기 → 작은 구멍만 채우기 → min_ha 이상만    잔조각·다리 · **섬은 남긴다**
        ⑥ 매끈    가우시안(σ=smooth_px) 뒤 0.5 절단              절단선의 잔물결을 편다
        ⑦ 그늘    본체가 아닌 덩어리 중 어두운 것을 버린다         숲 속 그늘 웅덩이

    ⑤의 **닫기**가 다리를 잇는다. 다리는 물 위를 가로지르는 고정물이라 색으로 물과
    갈리는데, 그러면 다리 아래 하류 수역이 별개 덩어리로 떨어져 나간다. 실제로 회남에서
    0.80 ha 가 그렇게 통째로 빠진 적이 있다 (최대 덩어리만 남기던 판).

    **구멍 채우기**는 물 위에 뜬 배·부표를 메운다 — 그런데 **섬도 구멍이다.** 회남 실측에서
    물 안 구멍 1,595개 중 100 m² 이상 6개는 전부 밝고 거친 섬(최대 0.15 ha)이었고 그 미만
    1,589개(합 0.36 ha)는 배·부표·잡음이었다. 그래서 `hole_ha` 미만만 메우고, 큰 구멍은
    **섬의 증거**(물보다 `island_lum` 배 이상 밝거나 질감이 거칠다)가 있을 때만 남긴다.
    증거 없이 크기만 큰 구멍(파도·잡음이 뭉친 것)은 메운다.

    ⑥이 있는 이유: 질감 임계는 화소 단위라 나무 그늘이 물가로 늘어진 곳에서 절단선이
    1~3 px 잔물결로 흔들린다. 사람이 그 위에서 2차 수정을 하는데, 잔물결은 고칠 것도
    아니면서 「엉성하다」는 인상을 준다. σ=2 가우시안 뒤 0.5 로 자르면 곡률 반경 몇 px
    아래의 굴곡만 펴지고 물가선 위치는 그대로다 (면적 변화 0.1 % 안팎).

    ⑦이 있는 이유 — 짙은 나무 그늘은 위성에서 **물보다 어둡고 더 푸르다.** 회남 실측:
    밝기 0.07~0.10 (물 0.15) · (B−R)/(B+R) 0.30~0.45 (물 0.28). ①색은 통과하고, 어두우면
    질감 표준편차도 같이 작아져 ②도 통과한다 — 밝기에 비례해 줄어드는 값이라서다.
    질감을 밝기로 나눠 봐도(변동계수) 거의 안 갈렸다 (군더더기 10.0 → 9.0 ha).

    가르는 것은 **본체와 떨어져 있고 어둡다**는 두 가지다. 숲 속 그늘 웅덩이는 호수와
    안 이어지고(이어지면 물이다), 본체 밝기의 0.75 배 미만이다. 회남에서 떨어진 덩어리
    10개 중 9개(5.1 ha)가 이 둘에 걸렸고 진짜 물인 하나(0.99 ha · 밝기 0.14)는 남았다.
    덮음은 그대로(99.0 %)였다. 본체에 붙은 그늘 혀는 밝은 물에서 되불려도 안 떨어져서
    사람 몫으로 둔다 — 물가라 매트 자리이기도 하다.

    `log` 를 주면 단계마다 면적을 흘린다 — 사람이 화면에서 「왜 이렇게 나왔나」를
    되짚을 수 있어야 한다.
    """
    from scipy.ndimage import (binary_closing, binary_dilation, gaussian_filter, label,
                               sum as ndsum, uniform_filter)

    say = log or (lambda *_: None)
    px2ha = res * res / 1e4
    ha = lambda m: float(m.sum()) * px2ha

    idx = water_index(rgb)
    color_t = otsu(idx) if color_t is None else float(color_t)
    color = idx >= color_t
    say("  ① 색   임계 %.4f → %.2f ha" % (color_t, ha(color)))

    sd = roughness(rgb, texture_k)
    texture_t = otsu(sd) if texture_t is None else float(texture_t)
    smooth = sd < texture_t
    say("  ② 질감 임계 %.4f → 매끄러운 곳 %.2f ha" % (texture_t, ha(smooth)))

    core = _keep(color & smooth, core_ha, px2ha)
    say("  ③ 속살 %.2f ha" % ha(core))

    # 섬의 증거 — 물보다 훨씬 밝거나 거칠다. 구멍을 메울지 남길지 이걸로 가른다 (⑤⑥⑦)
    R, G, B = _rgb01(rgb)
    mu = uniform_filter(0.299 * R + 0.587 * G + 0.114 * B, texture_k)
    water_lum = float(np.median(mu[core])) if core.any() else float(np.median(mu))
    island = (mu >= water_lum * island_lum) | (sd >= texture_t)
    fill = dict(hole_ha=hole_ha, island=island)

    if regrow > 0 and core.any():
        grown = binary_dilation(core, np.ones((3, 3), bool), iterations=int(regrow)) & color
    else:
        grown = core
    say("  ④ 물가 %d px 되불림 → %.2f ha" % (regrow, ha(grown)))

    m = binary_closing(grown, np.ones((close_px, close_px), bool))
    m = _keep(m, min_ha, px2ha, **fill)
    isl = _holes(m)
    say("  ⑤ 정리 → %.2f ha · 섬 %d개 %.3f ha 남김" % (ha(m), isl[0], isl[1] * px2ha))

    if smooth_px and smooth_px > 0:
        m = gaussian_filter(m.astype(np.float32), float(smooth_px)) > 0.5
        m = _keep(m, min_ha, px2ha, **fill)
        say("  ⑥ 매끈 σ=%.1f → %.2f ha" % (smooth_px, ha(m)))

    shadow_ha = 0.0
    if shadow_lum and m.any():
        lab, n = label(m, np.ones((3, 3), bool))
        sizes = ndsum(m, lab, range(1, n + 1))
        main = int(np.argmax(sizes)) + 1
        thr = float(np.median(mu[lab == main])) * float(shadow_lum)
        for i in range(1, n + 1):
            if i == main:
                continue
            sel = lab == i
            if float(np.median(mu[sel])) < thr:
                m[sel] = False
                shadow_ha += float(sel.sum()) * px2ha
        say("  ⑦ 그늘 — 본체 밝기 %.3f 의 %.2f 배 미만인 떨어진 덩어리 %.2f ha 뺌 → %.2f ha"
            % (thr / shadow_lum, shadow_lum, shadow_ha, ha(m)))

    lab, n = label(m, np.ones((3, 3), bool))
    sizes = ndsum(m, lab, range(1, n + 1)) * px2ha if n else np.array([])
    isl = _holes(m)
    report = {
        "islands": int(isl[0]), "islands_ha": round(float(isl[1]) * px2ha, 3),
        "color_t": color_t, "texture_t": texture_t,
        "texture_k": int(texture_k), "regrow": int(regrow),
        "core_ha": float(core_ha), "min_ha": float(min_ha), "smooth_px": float(smooth_px or 0),
        "shadow_lum": float(shadow_lum or 0), "shadow_dropped_ha": round(shadow_ha, 3),
        "hole_ha": float(hole_ha), "island_lum": float(island_lum),
        "area_color_ha": ha(color), "area_core_ha": ha(core), "area_ha": ha(m),
        "parts": int(n),
        "largest_ha": float(sizes.max()) if n else 0.0,
        "roughness_water": float(np.median(sd[m])) if m.any() else None,
        "roughness_land": float(np.median(sd[~m])) if (~m).any() else None,
    }
    return m, report


# ══════════════════════════════════════════════════════════════════════
# 속살
# ══════════════════════════════════════════════════════════════════════
def _rgb01(rgb):
    """(H,W,3+) uint8 이든 float 이든 0~1 세 채널로."""
    a = np.asarray(rgb)
    if a.ndim != 3 or a.shape[-1] < 3:
        raise ValueError("RGB (H,W,3) 이 아닙니다: %r" % (a.shape,))
    a = a[..., :3].astype(np.float32)
    if a.max() > 1.5:                     # uint8 로 들어왔다
        a = a / 255.0
    return a[..., 0], a[..., 1], a[..., 2]


def _keep(m, min_ha, px2ha, hole_ha=None, island=None):
    """구멍을 메우고 `min_ha` 이상 덩어리만 남긴다.

    **최대 덩어리만 남기지 않는다.** 다리로 끊긴 하류 수역, 지류 상류가 별개 덩어리로
    나오는데 그것도 호수다. 크기로 거르는 편이 안전하다 — 넉넉한 쪽으로 틀린다.

    구멍은 `hole_ha` 미만만 메운다 (`None` 이면 전부). 그 이상은 `island`(섬의 증거 · bool
    (H,W)) 가 구멍의 절반 이상에서 참일 때만 남기고, 아니면 메운다 — 섬은 남고 잡음은 메워진다.
    """
    from scipy.ndimage import binary_fill_holes, label, sum as ndsum

    if not m.any():
        return m
    lab, n = label(m, np.ones((3, 3), bool))
    sizes = ndsum(m, lab, range(1, n + 1)) * px2ha
    keep = np.zeros(n + 1, bool)
    keep[1:] = sizes >= min_ha
    m = keep[lab]
    filled = binary_fill_holes(m)
    if hole_ha is None:
        return filled
    holes = filled & ~m
    lab, n = label(holes, np.ones((3, 3), bool))
    if n == 0:
        return filled
    hsz = ndsum(holes, lab, range(1, n + 1)) * px2ha
    isl = (ndsum(island, lab, range(1, n + 1)) / np.maximum(ndsum(holes, lab, range(1, n + 1)), 1)
           if island is not None else np.ones(n))
    stay = np.zeros(n + 1, bool)                       # 남길 구멍 = 섬
    stay[1:] = (hsz >= hole_ha) & (isl >= 0.5)
    return filled & ~stay[lab]


def _holes(m):
    """(구멍 수, 구멍 화소 수) — 마스크 안에 남은 섬."""
    from scipy.ndimage import binary_fill_holes, label

    holes = binary_fill_holes(m) & ~m
    lab, n = label(holes, np.ones((3, 3), bool))
    return n, int(holes.sum())
