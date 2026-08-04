# -*- coding: utf-8 -*-
"""정사영상(All.tif) 전체에 대한 녹조지수 매핑 유틸.

낱장 raw 대신 이미 정사보정된 정사 모자이크(All.tif, 5밴드 반사율, EPSG:4326)에
학습된 2-헤드 U-Net을 **겹침 타일 추론**으로 적용해 전 수역 녹조지수 맵을 만든다.

핵심 함수
- read_multiband_geotiff : All.tif → (5,H,W) float32 + 유효마스크 + 지오태그
- tiled_infer            : 큰 래스터를 겹침 타일 + 코사인 페더 블렌딩으로 이어붙여 추론
- write_geotiff          : 원본 지오태그를 복제한 단일밴드 GeoTIFF 저장(지리참조 보존)

모델 입력 규약: All.tif는 반사율(0~1)로 밴드가 이미 상호 비교 가능하고, 물 반사율
(~0.02–0.06)이 학습 입력 범위와 겹친다. 모델은 GroupNorm이라 전역 스케일에 견고 →
반사율을 그대로(무효=0) 넣고, 추론 후 NDCI와의 상관으로 도메인 전이를 검증한다.
"""
import numpy as np

# ── GeoTIFF 지오태그(정사영상 지리참조) 코드 ──
_GEO_SPECS = [
    (33550, 12),  # ModelPixelScaleTag  (double)
    (33922, 12),  # ModelTiepointTag    (double)
    (34735, 3),   # GeoKeyDirectoryTag  (short)
    (34736, 12),  # GeoDoubleParamsTag  (double)
    (34737, 2),   # GeoAsciiParamsTag   (ascii)
]


def read_multiband_geotiff(path, nodata=-32767.0):
    """All.tif → (bands (C,H,W) float32, valid (H,W) bool, geo dict).

    geo: {'lon0','lat0','dlon','dlat'} — 좌상단 경위도 + 픽셀당 도(°).
    """
    import tifffile
    with tifffile.TiffFile(path) as t:
        pg = t.pages[0]
        arr = pg.asarray()                       # (H,W,C) 또는 (C,H,W)
        scale = pg.tags[33550].value if 33550 in pg.tags else (0, 0, 0)
        tie = pg.tags[33922].value if 33922 in pg.tags else (0, 0, 0, 0, 0, 0)
        nod = pg.tags[42113].value if 42113 in pg.tags else None
    if nod is not None:
        try: nodata = float(nod)
        except (TypeError, ValueError): pass
    if arr.ndim == 3 and arr.shape[2] <= 8:      # (H,W,C) planar=1
        arr = np.transpose(arr, (2, 0, 1))
    arr = arr.astype(np.float32)
    valid = np.all(arr != nodata, axis=0) & np.all(np.isfinite(arr), axis=0)
    geo = {"lon0": float(tie[3]), "lat0": float(tie[4]),
           "dlon": float(scale[0]), "dlat": float(scale[1])}
    return arr, valid, geo


def geotags_for_write(src_path):
    """원본 GeoTIFF의 지오태그를 tifffile write용 extratags 리스트로 추출."""
    import tifffile
    out = []
    with tifffile.TiffFile(src_path) as t:
        pg = t.pages[0]
        for code, ttype in _GEO_SPECS:
            if code not in pg.tags:
                continue
            v = pg.tags[code].value
            if ttype == 2:                        # ascii
                if isinstance(v, bytes): v = v.decode("latin1")
                if not v.endswith("\x00"): v = v + "\x00"
                out.append((code, 2, len(v), v, True))
            else:
                v = tuple(v) if isinstance(v, (list, tuple, np.ndarray)) else (v,)
                out.append((code, ttype, len(v), v, True))
    return out


def write_geotiff(path, band, geotags, nodata=-9999.0):
    """단일밴드 float32 GeoTIFF 저장 + 지오태그 복제(지리참조 동일).

    geotags: geotags_for_write(원본)로 미리 읽어둔 리스트(원본 재오픈 회피 → 메모리 안전).
    문자열 경로를 주면 그 자리에서 읽는다(하위호환).
    """
    import tifffile
    extratags = geotags_for_write(geotags) if isinstance(geotags, str) else list(geotags)
    ascii_nod = str(nodata) + "\x00"
    extratags.append((42113, 2, len(ascii_nod), ascii_nod, True))   # GDAL_NODATA
    data = np.ascontiguousarray(band.astype(np.float32))
    tifffile.imwrite(path, data, photometric="minisblack",
                     compression="zlib", predictor=3, extratags=extratags)


def _feather(tile, overlap):
    """타일 경계를 부드럽게 잇는 2D 코사인(Hann) 가중치 (tile,tile)."""
    w = np.ones(tile, np.float32)
    if overlap > 0:
        r = np.arange(overlap, dtype=np.float32)
        ramp = 0.5 - 0.5 * np.cos(np.pi * (r + 1) / (overlap + 1))
        w[:overlap] = ramp
        w[-overlap:] = ramp[::-1]
    return np.outer(w, w).astype(np.float32)


def tiled_infer(model, bands, valid, tile=512, overlap=64, device="cpu",
                tta=False, clip=4.0, progress=None):
    """겹침 타일 + 페더 블렌딩으로 큰 입력 (C,H,W)을 이어붙여 추론.

    입력 정규화(무효=0, nan→0, [0,clip] 클립)는 **타일 단위로** 처리 → 전체 복사본을
    만들지 않아 메모리 안전. 반환: index (H,W) float32, water_prob (H,W) float32.
    """
    import torch
    C, H, W = bands.shape
    stride = tile - overlap
    acc_i = np.zeros((H, W), np.float32)
    acc_w = np.zeros((H, W), np.float32)
    acc_n = np.zeros((H, W), np.float32)
    fw = _feather(tile, overlap)

    tops = list(range(0, max(1, H - overlap), stride))
    lefts = list(range(0, max(1, W - overlap), stride))
    total = len(tops) * len(lefts); done = 0

    model.eval()
    with torch.no_grad():
        for top in tops:
            top = min(top, max(0, H - tile))
            for left in lefts:
                left = min(left, max(0, W - tile))
                raw = bands[:, top:top + tile, left:left + tile]
                vm = valid[top:top + tile, left:left + tile]
                patch = np.clip(np.nan_to_num(raw, nan=0.0), 0.0, clip).astype(np.float32)
                patch = patch * vm[None]         # 무효=0
                ph, pw = patch.shape[1], patch.shape[2]
                if (ph, pw) != (tile, tile):      # 가장자리 패딩
                    pad = np.zeros((C, tile, tile), np.float32)
                    pad[:, :ph, :pw] = patch; patch = pad
                t = torch.from_numpy(patch)[None].to(device)
                wl, idx = _forward(model, t, tta)
                wp = torch.sigmoid(wl)[0, 0].cpu().numpy()
                iv = idx[0, 0].cpu().numpy()
                fwt = fw[:ph, :pw]
                acc_i[top:top + ph, left:left + pw] += iv[:ph, :pw] * fwt
                acc_w[top:top + ph, left:left + pw] += wp[:ph, :pw] * fwt
                acc_n[top:top + ph, left:left + pw] += fwt
                done += 1
                if progress and (done % 20 == 0 or done == total):
                    progress(done, total)
    n = np.maximum(acc_n, 1e-6)
    return acc_i / n, acc_w / n


def _forward(model, t, tta):
    """단일/뒤집기4종 평균 추론. 반환: (water_logit, index) 텐서."""
    import torch
    if not tta:
        return model(t)
    ws, iss = [], []
    for fh in (False, True):
        for fv in (False, True):
            tt = t
            if fh: tt = torch.flip(tt, dims=[3])
            if fv: tt = torch.flip(tt, dims=[2])
            wl, idx = model(tt)
            if fh: wl = torch.flip(wl, dims=[3]); idx = torch.flip(idx, dims=[3])
            if fv: wl = torch.flip(wl, dims=[2]); idx = torch.flip(idx, dims=[2])
            ws.append(wl); iss.append(idx)
    return torch.stack(ws).mean(0), torch.stack(iss).mean(0)


def ndci_direct(bands, valid):
    """검증용: All.tif 밴드에서 직접 NDCI=(RE-R)/(RE+R). bands=(5,H,W) [B,G,R,RE,NIR]."""
    R, RE = bands[2], bands[3]
    den = RE + R
    nd = np.where((den != 0) & valid, (RE - R) / np.where(den == 0, 1, den), np.nan)
    return nd.astype(np.float32)
