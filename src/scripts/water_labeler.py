#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""물/육지/null 라벨러 — 드론 5밴드 낱장 프레임에 '물마스크'를 빠르게 칠하는 napari 도구.

개발: K-water 드론 녹조탐지 AI (계획 A = 사람은 물/육지/null만 칠하고, 녹조·Chl-a는 계산으로 파생).

■ 왜 이 도구인가
  몇백 장을 빈 화면에 붓질하면 지친다. 그래서 "NDWI가 물/육지를 미리 90% 칠해두고,
  사람은 틀린 곳(색 비슷한 육지·경계)과 애매/빛반사(null)만 손본다".
  기존 green_algae_from_frames.py 의 밴드매핑(SUF)·방사보정(_blacklevel/_num)·NDWI 공식을
  '그대로 재사용'한다(로직 이원화 금지 = SSOT).

■ 산출물 (한 프레임당)
  IMG_<cid>_watermask.png  (uint8)  값 규약:  0=육지  1=물  2=null(무시)
    → (A) Chl-a 회귀를 물(==1)에서만 돌림
    → (B) 학습기계1 녹조 세그 후보 = 물 안 NDCI>0, null(==2)은 손실에서 무시(ignore_index)

■ napari 내부 라벨값(편집용, 화면에서만): 1=육지  2=물  3=null   (napari는 0을 '미지정 배경'으로 다뤄
  칠할 수 없어서, 편집 중엔 1/2/3을 쓰고 저장할 때 위 디스크 규약 0/1/2로 되돌린다.)

■ 사용법 (맥 데스크톱에서 창으로 뜸)
    .venv/bin/python scripts/water_labeler.py 20220812
        20220812 = 프레임이 든 날짜 폴더 (기본 경로 = 프로젝트 루트/<날짜>, 플랫 IMG_<cid>_<N>.tif)
    .venv/bin/python scripts/water_labeler.py 20220812 --root "data/01_raw/202208120819"   # 다른 위치
    .venv/bin/python scripts/water_labeler.py 20220812 --selftest   # 창 없이 데이터·저장 로직만 검증

■ 개념(중요): 모든 픽셀은 물·육지·null 중 '딱 하나'. 색을 겹겹이 쌓는 게 아니다.
    → 틀린 곳은 '지우기'가 아니라, 맞는 색을 골라 그 위에 덧칠하면 덮어써진다(지우개 불필요).

■ 창 안 조작 — 오른쪽 '라벨링' 패널로 (초보자용). 키보드도 병행 가능.
    ① 무엇을 칠할까: 🟦 물 / 🟫 육지 / 🟥 null 중 선택
    ② 어떻게 칠할까:
        · 붓     = 드래그해 칠하기 (붓 크기 슬라이더)
        · 채우기 = 붙어있는 같은 영역을 클릭 한 번에 채움
        · 선긋기 = 클릭으로 꼭짓점 찍고 → 더블클릭으로 완성·채움 (우클릭=마지막 점 취소)
    보기: [색 진하기] 0=사진만 ~ 100=진하게 · [지금 고른 색만 보기]로 물만/육지만 대조
    틀린 곳은 지우개 말고 맞는 색으로 덧칠(덮어써짐) · 되돌리기=⌘Z(맥) · 휠=확대/축소
    [◀ 이전][다음 ▶ 저장][저장]  ·  키보드: D다음 A이전 S저장 · 1물 2육지 3null
    ※ 키가 안 먹으면 그림(캔버스)을 한 번 클릭해 포커스를 준 뒤 누르세요.
"""
import os
import sys
import glob
import argparse
import warnings

import numpy as np
import rasterio
from rasterio.errors import NotGeoreferencedWarning
warnings.filterwarnings("ignore", category=NotGeoreferencedWarning)
from PIL import Image
from skimage.registration import phase_cross_correlation
from skimage.morphology import remove_small_objects, remove_small_holes
from scipy.ndimage import shift as nd_shift

# ── 기존 파이프라인에서 '그대로' 가져온다 (밴드매핑·방사보정·NDWI 임계) = SSOT ──
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from green_algae_from_frames import SUF, ORDER, NDWI_THR, _num, _blacklevel  # noqa: E402

PROJ = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))  # src/scripts/ -> 프로젝트 루트

# 라벨값 규약
DISK_LAND, DISK_WATER, DISK_NULL = 0, 1, 2       # 저장 파일(watermask.png)
EDIT_LAND, EDIT_WATER, EDIT_NULL = 1, 2, 3       # napari 편집 중(0=미지정 회피)
DISK2EDIT = {DISK_LAND: EDIT_LAND, DISK_WATER: EDIT_WATER, DISK_NULL: EDIT_NULL}

# 편집 클래스별 표시색 (SSOT — 초기 컬러맵과 '보기 토글'이 함께 참조)
BASE_COLORS = {
    EDIT_LAND:  (0.55, 0.35, 0.15),   # 육지=갈색
    EDIT_WATER: (0.10, 0.45, 0.90),   # 물=파랑
    EDIT_NULL:  (0.90, 0.10, 0.10),   # null=빨강
}


def load_rad_flat(date_dir, cid, band):
    """플랫 폴더(IMG_<cid>_<N>.tif)에서 한 밴드를 방사보정해 반환. 없으면 None.
    green_algae_from_frames.load_rad 과 '동일 공식'이되 경로만 플랫(밴드 하위폴더 없음)."""
    p = os.path.join(date_dir, f"IMG_{cid}_{SUF[band]}.tif")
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


def _stretch(x, lo=2, hi=98):
    """표시용 2~98퍼센타일 스트레치 → 0~1 float."""
    a, b = np.nanpercentile(x, lo), np.nanpercentile(x, hi)
    if not np.isfinite(a) or not np.isfinite(b) or b <= a:
        return np.zeros_like(x, dtype=np.float32)
    return np.clip((x - a) / (b - a), 0, 1).astype(np.float32)


def _align(src, ref):
    """MicaSense는 밴드마다 렌즈가 달라 수십 px 어긋나 찍힘 → Green 기준으로 위치이동 추정 후 정렬.
    (이걸 안 하면 R·G·B를 겹칠 때 경계에 무지개 색수차가 생겨 사진이 어지러움.)"""
    try:
        s, _, _ = phase_cross_correlation(ref, src, upsample_factor=10)
        return nd_shift(src, s, order=1, mode="nearest")
    except Exception:
        return src


def build_frame(date_dir, cid):
    """한 캡처 → (rgb[HxWx3 0~1], prefill_mask[HxW 편집값 1/2], ndwi). 밴드 결손이면 None.
    ★ 밴드 정렬(co-registration) 후 RGB·NDWI 계산 — Green 기준으로 Red·Blue·NIR을 맞춘다."""
    rad = {b: load_rad_flat(date_dir, cid, b) for b in ORDER}
    if any(v is None for v in rad.values()):
        return None
    G = rad["Green"]                    # 정렬 기준(이동 0)
    R = _align(rad["Red"], G)
    B = _align(rad["Blue"], G)
    NIR = _align(rad["Nir"], G)

    with np.errstate(divide="ignore", invalid="ignore"):
        ndwi = np.where((G + NIR) != 0, (G - NIR) / (G + NIR), -1.0)   # 정렬된 밴드로 물마스크
    water = ndwi > NDWI_THR
    # 얼룩 정리: 작은 물점·작은 구멍 제거 → 물/육지를 큰 덩어리로 만들어 '채우기(버킷)'가 매끄럽게.
    # (안 하면 물 2000+개, 육지 1800+개로 잘게 쪼개져 채우기가 얼룩마다 끊김. 바뀌는 픽셀 ~2%뿐)
    water = remove_small_objects(water, max_size=300)   # 300px 이하 물점 제거 (skimage≥0.26 인자명)
    water = remove_small_holes(water, max_size=300)      # 300px 이하 구멍 메움

    rgb = np.dstack([_stretch(R), _stretch(G), _stretch(B)])           # 정렬된 자연색(표시용)

    mask = np.where(water, EDIT_WATER, EDIT_LAND).astype(np.uint8)     # NDWI 프리필: 물=2, 육지=1
    return rgb, mask, ndwi


def mask_path(date_dir, cid):
    return os.path.join(date_dir, f"IMG_{cid}_watermask.png")


def load_or_prefill(date_dir, cid):
    """이미 저장된 마스크가 있으면 이어받기(편집값으로 변환), 없으면 NDWI 프리필."""
    built = build_frame(date_dir, cid)
    if built is None:
        return None
    rgb, prefill, ndwi = built
    p = mask_path(date_dir, cid)
    if os.path.exists(p):
        disk = np.array(Image.open(p))
        edit = np.zeros_like(disk, dtype=np.uint8)
        for d, e in DISK2EDIT.items():
            edit[disk == d] = e
        edit[edit == 0] = EDIT_NULL          # 규약 밖 값은 null로 안전 처리
        if edit.shape == prefill.shape:
            return rgb, edit, ndwi, True
    return rgb, prefill, ndwi, False


def save_mask(date_dir, cid, edit_mask):
    """편집값(1/2/3) → 디스크 규약(0/1/2)으로 되돌려 저장."""
    out = np.full(edit_mask.shape, DISK_NULL, dtype=np.uint8)   # 기본 null (미지정 0 포함)
    out[edit_mask == EDIT_LAND] = DISK_LAND
    out[edit_mask == EDIT_WATER] = DISK_WATER
    out[edit_mask == EDIT_NULL] = DISK_NULL
    Image.fromarray(out).save(mask_path(date_dir, cid))


def list_cids(date_dir):
    """플랫 폴더에서 캡처 id 목록 (Blue=_1.tif 기준)."""
    n = SUF["Blue"]
    return sorted(os.path.basename(f).split("_")[1]
                  for f in glob.glob(os.path.join(date_dir, f"IMG_*_{n}.tif")))


# ────────────────────────────── 헤드리스 자가검증 ──────────────────────────────
def selftest(date_dir):
    cids = list_cids(date_dir)
    print(f"[selftest] 날짜폴더: {date_dir}")
    print(f"[selftest] 캡처 {len(cids)}개: {cids[:8]}{' ...' if len(cids) > 8 else ''}")
    if not cids:
        sys.exit("[selftest][에러] 캡처를 못 찾음 (IMG_*_1.tif 없음)")
    cid = cids[0]
    got = load_or_prefill(date_dir, cid)
    if got is None:
        sys.exit(f"[selftest][에러] {cid}: 밴드 결손으로 프레임 구성 실패")
    rgb, mask, ndwi, resumed = got
    water_pct = 100.0 * (mask == EDIT_WATER).mean()
    print(f"[selftest] {cid}: RGB {rgb.shape} / 마스크 {mask.shape} "
          f"/ NDWI 물비율 {water_pct:.1f}% / 이어받기={resumed}")
    # 저장→재로드 왕복 검증 (라벨 하나 null로 찍어보고 규약대로 저장되는지)
    mask2 = mask.copy()
    mask2[:5, :5] = EDIT_NULL
    save_mask(date_dir, cid, mask2)
    disk = np.array(Image.open(mask_path(date_dir, cid)))
    vals = sorted(np.unique(disk).tolist())
    assert set(vals) <= {DISK_LAND, DISK_WATER, DISK_NULL}, f"규약 밖 값 저장됨: {vals}"
    assert (disk[:5, :5] == DISK_NULL).all(), "null 저장 왕복 실패"
    print(f"[selftest] 저장 왕복 OK — 파일값 {vals} (0=육지 1=물 2=null) → {mask_path(date_dir, cid)}")
    print("[selftest] 통과 ✅  (GUI는 맥에서 --selftest 없이 실행)")


# ────────────────────────────── napari GUI ──────────────────────────────
def launch(date_dir):
    import napari
    try:
        from napari.utils.colormaps import DirectLabelColormap
        _HAS_DIRECT = True
    except Exception:
        _HAS_DIRECT = False

    cids = list_cids(date_dir)
    if not cids:
        sys.exit(f"[에러] 캡처를 못 찾음: {date_dir} (IMG_*_1.tif 없음)")

    state = {"i": 0}
    ui = {}                                   # 패널 위젯 참조(있을 때만 _load/_refresh가 갱신)
    viewer = napari.Viewer(title="물 · 육지 · null 라벨러")

    got = load_or_prefill(date_dir, cids[0])
    if got is None:
        sys.exit(f"[에러] 첫 프레임 {cids[0]} 구성 실패(밴드 결손)")
    rgb, mask, _ndwi, _res = got
    img = viewer.add_image(rgb, name="드론사진", rgb=True)
    lbl = viewer.add_labels(mask, name="라벨(물/육지/null)", opacity=0.4)

    if _HAS_DIRECT:
        try:
            cd0 = {None: (0, 0, 0, 0), 0: (0, 0, 0, 0)}
            for _k, (_r, _g, _b) in BASE_COLORS.items():
                cd0[_k] = (_r, _g, _b, 1.0)
            lbl.colormap = DirectLabelColormap(color_dict=cd0)
        except Exception:
            pass
    lbl.mode = "paint"
    lbl.selected_label = EDIT_WATER
    lbl.brush_size = 100
    try:
        viewer.layers.selection.active = lbl      # 붓질이 곧바로 라벨 레이어에 먹도록
    except Exception:
        pass

    def _completed():
        return sum(1 for c in cids if os.path.exists(mask_path(date_dir, c)))

    def _say(msg):
        if ui.get("status") is not None:
            ui["status"].value = msg

    def _refresh():
        i = state["i"]
        done = os.path.exists(mask_path(date_dir, cids[i]))
        _say(f"{i+1} / {len(cids)}   ·   IMG_{cids[i]}   ·   {'저장됨 ✓' if done else '미저장'}")
        viewer.title = f"라벨러  [{i+1}/{len(cids)}] IMG_{cids[i]}"
        if ui.get("prog") is not None:
            ui["prog"].value = f"완료 {_completed()} / {len(cids)} 장"

    def _load(i):
        i = max(0, min(len(cids) - 1, i))
        got = load_or_prefill(date_dir, cids[i])
        if got is None:
            print(f"[건너뜀] {cids[i]}: 밴드 결손")
            _say(f"건너뜀: {cids[i]} 밴드 결손")
            return
        rgb2, mask2, _n, _r = got
        img.data = rgb2
        lbl.data = mask2                          # 붓 색·도구·보기 설정은 레이어 속성이라 그대로 유지
        state["i"] = i
        _refresh()
        viewer.reset_view()

    def _save():
        save_mask(date_dir, cids[state["i"]], lbl.data)
        _refresh()
        print(f"[저장] {mask_path(date_dir, cids[state['i']])}")

    def _next():
        _save()
        if state["i"] < len(cids) - 1:
            _load(state["i"] + 1)
        else:
            _say("마지막 프레임입니다 (저장됨)")

    def _prev():
        _save()
        if state["i"] > 0:
            _load(state["i"] - 1)
        else:
            _say("첫 프레임입니다 (저장됨)")

    def _set_class(v):
        v = int(v)
        lbl.selected_label = v
        if ui.get("cls") is not None and ui["cls"].value != v:
            ui["cls"].value = v                   # 키보드로 바꿔도 라디오가 따라오게(연동)

    def _set_tool(name):
        lbl.mode = name
        if ui.get("tool") is not None and ui["tool"].value != name:
            ui["tool"].value = name

    # ── 조작 패널 (magicgui) — 실패해도 키보드로 계속 동작 ──
    try:
        from magicgui.widgets import Container, PushButton, Label, Slider, RadioButtons, CheckBox

        ui["status"] = Label(value="")
        ui["prog"] = Label(value="")
        guide = Label(value="틀린 곳은 맞는 색으로 덧칠하면 덮어써집니다 (지우개 불필요)")

        h_draw = Label(value="■ 무엇을 칠할까")
        ui["cls"] = RadioButtons(
            choices=[("🟦  물", EDIT_WATER),
                     ("🟫  육지", EDIT_LAND),
                     ("🟥  null (애매·빛반사)", EDIT_NULL)],
            value=EDIT_WATER, label="",
        )

        h_tool = Label(value="■ 어떻게 칠할까")
        ui["tool"] = RadioButtons(
            choices=[("붓 (드래그)", "paint"),
                     ("채우기 (영역 클릭)", "fill"),
                     ("선긋기 (점 찍고 더블클릭)", "polygon")],
            value="paint", label="",
        )
        hint = Label(value="선긋기: 클릭으로 꼭짓점 → 더블클릭 완성 · 우클릭=점 취소")
        brush = Slider(label="붓 크기", min=5, max=500, value=100)
        b_undo = PushButton(text="되돌리기  (⌘Z)")
        b_redo = PushButton(text="다시")

        h_view = Label(value="■ 보기 (칠한 것 확인)")
        opacity = Slider(label="색 진하기  (0=사진만)", min=0, max=100, value=40)
        only_sel = CheckBox(value=False, text="지금 고른 색만 보기")

        h_nav = Label(value="■ 이동")
        b_prev = PushButton(text="◀  이전")
        b_next = PushButton(text="다음  ▶   (저장하고 넘김)")
        b_save = PushButton(text="저장")

        ui["cls"].changed.connect(lambda *a: _set_class(ui["cls"].value))
        ui["tool"].changed.connect(lambda *a: _set_tool(ui["tool"].value))
        brush.changed.connect(lambda *a: setattr(lbl, "brush_size", int(brush.value)))
        b_undo.clicked.connect(lambda *a: lbl.undo())
        b_redo.clicked.connect(lambda *a: lbl.redo())
        opacity.changed.connect(lambda *a: setattr(lbl, "opacity", opacity.value / 100.0))
        only_sel.changed.connect(lambda *a: setattr(lbl, "show_selected_label", bool(only_sel.value)))
        b_prev.clicked.connect(lambda *a: _prev())
        b_next.clicked.connect(lambda *a: _next())
        b_save.clicked.connect(lambda *a: _save())

        panel = Container(
            widgets=[ui["status"], ui["prog"], guide,
                     h_draw, ui["cls"],
                     h_tool, ui["tool"], hint, brush, b_undo, b_redo,
                     h_view, opacity, only_sel,
                     h_nav, b_prev, b_next, b_save],
            labels=False,
        )
        viewer.window.add_dock_widget(panel, area="right", name="라벨링")
    except Exception as e:
        print(f"[알림] 패널 생성 실패 → 키보드로 진행: {e}")

    _refresh()

    # ── 키보드 단축키(파워유저용) ──
    @viewer.bind_key("d", overwrite=True)
    def _k_next(v):
        _next()

    @viewer.bind_key("a", overwrite=True)
    def _k_prev(v):
        _prev()

    @viewer.bind_key("s", overwrite=True)
    def _k_save(v):
        _save()

    @viewer.bind_key("1", overwrite=True)
    def _k_water(v):
        _set_class(EDIT_WATER)

    @viewer.bind_key("2", overwrite=True)
    def _k_land(v):
        _set_class(EDIT_LAND)

    @viewer.bind_key("3", overwrite=True)
    def _k_null(v):
        _set_class(EDIT_NULL)

    print("─" * 64)
    print(" 물·육지·null 라벨러 — 오른쪽 '라벨링' 패널로 쓰세요")
    print("  ① 무엇을: 🟦물 / 🟫육지 / 🟥null   ② 어떻게: 붓 / 채우기 / 선긋기")
    print("  선긋기 = 클릭으로 꼭짓점 찍고 더블클릭 완성 (우클릭=점 취소)")
    print("  틀리면 맞는 색으로 덧칠 · 되돌리기 ⌘Z · '지금 고른 색만 보기'로 대조")
    print("  다음 ▶ 저장하고 넘김 (키보드 D/A/S · 1물 2육지 3null)")
    print(f"  프레임 {len(cids)}개 · 저장 = {date_dir}/IMG_<cid>_watermask.png")
    print("─" * 64)
    napari.run()


def main():
    ap = argparse.ArgumentParser(description="물/육지/null 라벨러 (napari)")
    ap.add_argument("date", help="프레임이 든 날짜 폴더명 (예: 20220812)")
    ap.add_argument("--root", default=PROJ,
                    help="날짜 폴더의 상위 경로 (기본=프로젝트 루트). 예: 'data/01_raw/202208120819'")
    ap.add_argument("--selftest", action="store_true", help="창 없이 데이터·저장 로직만 검증")
    a = ap.parse_args()

    root = a.root if os.path.isabs(a.root) else os.path.join(PROJ, a.root)
    date_dir = os.path.join(root, a.date)
    if not os.path.isdir(date_dir):
        sys.exit(f"[에러] 날짜 폴더 없음: {date_dir}")

    if a.selftest:
        selftest(date_dir)
    else:
        launch(date_dir)


if __name__ == "__main__":
    main()
