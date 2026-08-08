"""날짜 폴더 스캔 -> 캡처(5밴드 한 묶음) 목록.

폴더 구조 가정
    <date>/Blue|Green|Red|Rededge|Nir/IMG_XXXX_N.tif
    <date>/Analysis/All.tif

그룹핑 키를 왜 파일명으로 잡는가
--------------------------------
원칙적으로는 XMP 의 CaptureId 가 정답이다. 다만 이 데이터는 iCloud 에 있고
파일 하나를 여는 순간 전량 실체화가 일어난다 (실측 4.2 s/장 · 1040장이면
2.5 GB · 72분). 캡처 목록을 만들자고 전 파일을 열 수는 없다.

그래서 **목록은 파일명 stem(IMG_XXXX)으로 만들고, 실제로 읽는 캡처에 한해
CaptureId 일치를 검증**한다. load_capture() 가 그 검증을 수행하며 어긋나면
예외를 던진다. 값싼 경로로 목록을 만들고 비싼 검증은 쓰는 것에만 붙이는 구조다.
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass
from pathlib import Path

import numpy as np

from .meta import (BAND_DIRS, BAND_ORDER, BAND_TO_SUFFIX, BandMeta,
                   read_band_meta, read_raw)


@dataclass
class Capture:
    """5밴드 파일 경로 묶음. 이 단계에서는 아직 아무 파일도 열지 않았다."""

    stem: str                       # 'IMG_0100'
    paths: dict[str, Path]

    @property
    def complete(self) -> bool:
        return all(b in self.paths for b in BAND_ORDER)


def _band_dir(date_dir: Path, sub: str) -> Path | None:
    d = date_dir / sub
    if d.is_dir():
        return d
    cands = [p for p in date_dir.iterdir()
             if p.is_dir() and p.name.lower() == sub.lower()]
    return cands[0] if cands else None


def scan_date(date_dir: str | Path, verbose: bool = True) -> list[Capture]:
    """파일명만으로 캡처 목록을 만든다. 파일을 열지 않으므로 즉시 끝난다."""
    date_dir = Path(date_dir)
    by_stem: dict[str, dict[str, Path]] = {}
    for band, sub in BAND_DIRS.items():
        d = _band_dir(date_dir, sub)
        if d is None:
            if verbose:
                print(f"  [warn] 밴드 폴더 없음: {date_dir / sub}")
            continue
        suffix = BAND_TO_SUFFIX[band]
        seen = set()
        for pat in ("*.tif", "*.TIF", "*.tiff", "*.TIFF"):
            for f in sorted(d.glob(pat)):
                # 윈도우/맥 파일시스템 대소문자 미구분 -> 같은 파일 중복 방지
                norm = str(f).lower()
                if norm in seen:
                    continue
                seen.add(norm)
                m = re.match(r"^(.*)_(\d)$", f.stem)
                if not m or int(m.group(2)) != suffix:
                    continue
                by_stem.setdefault(m.group(1), {})[band] = f
    caps = [Capture(s, p) for s, p in sorted(by_stem.items())]
    if verbose:
        n_ok = sum(c.complete for c in caps)
        print(f"  캡처 {len(caps)}개 (완전 5밴드 {n_ok}개) — 파일 열지 않음")
    return caps


def select(caps: list[Capture], n: int | None = None, seed: int = 0
           ) -> list[Capture]:
    """비행 전체에 고르게 퍼지도록 캡처를 균등 간격으로 고른다.

    무작위 표본이 아니라 등간격인 이유: 비행 중 일사량·고도·수면 상태가
    서서히 변하므로, 등간격이 그 변화를 가장 고르게 담는다.
    """
    ok = [c for c in caps if c.complete]
    if n is None or n >= len(ok):
        return ok
    idx = np.linspace(0, len(ok) - 1, n).round().astype(int)
    return [ok[i] for i in dict.fromkeys(idx.tolist())]


def split_fit_test(caps: list[Capture], test_frac: float = 0.35
                   ) -> tuple[list[Capture], list[Capture]]:
    """**캡처 단위**로 적합/검증을 나눈다.

    화소 단위로 나누면 같은 캡처의 인접 화소가 양쪽에 들어가 누수가 된다
    (인접 화소는 거의 같은 값이라 검증이 통과할 수밖에 없다). 캡처 자체를
    통째로 갈라야 '처음 보는 장면'에 대한 성능이 측정된다.
    """
    step = max(2, int(round(1.0 / max(test_frac, 1e-6))))
    test = [c for i, c in enumerate(caps) if i % step == step // 2]
    fit = [c for c in caps if c not in test]
    return fit, test


#: 이 고도 아래는 비행 중이 아니라고 본다 (match.py 의 GSD 판정과 같은 문턱)
MIN_FLIGHT_AGL_M = 30.0


def is_flight(meta: dict[str, BandMeta], ground_elev_m: float) -> bool:
    """비행 중 촬영인가, 지상(반사판·시험) 촬영인가.

    이륙 전후 지상에서 찍힌 캡처는 수면이 아닌 것을 보고 있으므로 반사율
    통계에 섞이면 분포가 통째로 왜곡된다. 실측(20230816): 비행 캡처는 GPS
    고도 494~497 m 인데 IMG_0000/0001 은 18 m, IMG_0207 은 97 m 였고, 이들의
    반사율 중앙값이 정상 캡처의 2~4 배로 튀었다.

    값 자체는 유효하므로 **버리지 않고 표시만 한다.** 지상 촬영이 필요한
    용도(반사판 검증 등)가 따로 있기 때문이다.
    """
    alts = [m.alt for m in meta.values() if np.isfinite(m.alt)]
    if not alts:
        return True                      # 판정 근거가 없으면 배제하지 않는다
    return (float(np.mean(alts)) - ground_elev_m) >= MIN_FLIGHT_AGL_M


def load_capture(cap: Capture, verbose: bool = False
                 ) -> tuple[dict[str, np.ndarray], dict[str, BandMeta]]:
    """캡처 하나의 5밴드 DN 과 메타데이터를 읽는다.

    여기서 비로소 파일을 연다. CaptureId 와 BandName 일치를 검증한다.
    """
    dn, meta = {}, {}
    cids = {}
    for b in BAND_ORDER:
        p = cap.paths.get(b)
        if p is None:
            continue
        m = read_band_meta(p)
        if m.band_mismatch:
            raise ValueError(
                f"{p.name}: XMP BandName={m.band} 인데 파일명 접미사는 "
                f"{m.band_from_suffix} — 밴드가 뒤바뀐 파일")
        if not m.usable:
            raise ValueError(
                f"{p.name}: 모델 입력값 결손 (exp={m.exposure} gain={m.gain} "
                f"sens={m.sensitivity} irr={m.irradiance})")
        cids[b] = m.capture_id
        meta[b] = m
        dn[b] = read_raw(p)
    uniq = {c for c in cids.values() if c}
    if len(uniq) > 1:
        raise ValueError(f"{cap.stem}: 5밴드의 CaptureId 가 서로 다름 {cids}")
    if verbose:
        m0 = meta[BAND_ORDER[0]]
        print(f"    {cap.stem} CaptureId={m0.capture_id} "
              f"GPS=({m0.lat:.6f},{m0.lon:.6f},{m0.alt:.1f}m)")
    return dn, meta


def save_index(caps: list[Capture], path: str | Path) -> None:
    Path(path).write_text(json.dumps(
        [{"stem": c.stem, "complete": c.complete,
          "paths": {b: str(p) for b, p in c.paths.items()}} for c in caps],
        indent=1, ensure_ascii=False), encoding="utf-8")
