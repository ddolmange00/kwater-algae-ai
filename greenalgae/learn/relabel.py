# -*- coding: utf-8 -*-
"""edit.npy + NDCI 임계값 → label.npy 일괄 재생성 (webapp.py save_capture와 동일 로직).

    python greenalgae/learn/relabel.py 20220831 20220916 --thresh -0.03
    python greenalgae/learn/relabel.py --all --thresh -0.03

라벨은 (x, edit, 임계값)만으로 결정되므로 raw TIFF 없이 언제든 재생성 가능하다.
edit·label 코드는 `greenalgae/learn/codes.py` 한 곳에 있다 (0 물 · 1 녹조 · 2 육지 · 255 제외).
valid=False 는 무조건 255. 사람이 칠한 육지(edit 4)는 임계값을 바꿔도 그대로 남는다.
"""
import argparse
import glob
import os

import numpy as np

from greenalgae.learn import codes

IGNORE = codes.IGNORE


def ndci(x):
    """반사율 (5,H,W) [B,G,R,RE,NIR] → NDCI (H,W). webapp._ndci와 동일."""
    R, RE = x[2].astype(np.float32), x[3].astype(np.float32)
    den = RE + R
    out = np.zeros_like(den, np.float32)
    m = np.abs(den) > 1e-9
    out[m] = (RE[m] - R[m]) / den[m]
    return np.clip(out, -1.0, 1.0)


def relabel_capture(x_path, thresh):
    st = x_path[: -len("_x.npy")]
    x = np.load(x_path).astype(np.float32)
    valid = np.load(st + "_valid.npy").astype(bool)
    ep = st + "_edit.npy"
    edit = np.load(ep).astype(np.uint8) if os.path.exists(ep) else np.zeros(valid.shape, np.uint8)

    label = (ndci(x) > thresh).astype(np.uint8)
    codes.apply_edit(label, edit)
    label[~valid] = IGNORE
    np.save(st + "_label.npy", label)
    return label, os.path.exists(ep)


def main():
    ap = argparse.ArgumentParser(description="NDCI 임계값 + edit → label.npy 일괄 재생성")
    ap.add_argument("dates", nargs="*", help="촬영일 (예: 20220831). --all이면 생략")
    ap.add_argument("--all", action="store_true", help="dataset 아래 전체 날짜")
    ap.add_argument("--data", default="./dataset", help="dataset 루트 (기본 ./dataset)")
    ap.add_argument("--thresh", type=float, required=True, help="NDCI 임계값 (예: -0.03)")
    a = ap.parse_args()

    dates = sorted(d for d in os.listdir(a.data)
                   if os.path.isdir(os.path.join(a.data, d))) if a.all else a.dates
    if not dates:
        ap.error("날짜를 주거나 --all")

    for d in dates:
        files = sorted(glob.glob(os.path.join(a.data, d, "IMG_*_x.npy")))
        if not files:
            print(f"[skip] {d}: x.npy 없음")
            continue
        # 에디터가 같은 임계로 뜨도록 _meta.json 에도 기록한다. 안 하면 에디터가
        # 기본 +0.10 으로 뜨고, 그 상태로 저장하면 라벨이 +0.10 기준으로 되돌아간다.
        mp = os.path.join(a.data, d, "_meta.json")
        try:
            import json
            meta = json.load(open(mp, encoding="utf-8")) if os.path.exists(mp) else {}
            meta.setdefault("brush", {})["threshold"] = round(float(a.thresh), 4)
            json.dump(meta, open(mp, "w", encoding="utf-8"), ensure_ascii=False, indent=2)
        except Exception as e:
            print(f"  [경고] {d}: _meta.json 갱신 실패 ({e})")
        n_yes = n_ig = n_px = 0
        n_noedit = 0
        for f in files:
            label, has_edit = relabel_capture(f, a.thresh)
            n_yes += int((label == 1).sum())
            n_ig += int((label == IGNORE).sum())
            n_px += label.size
            n_noedit += (not has_edit)
        pct = 100.0 * n_yes / max(n_px - n_ig, 1)
        warn = f"  ⚠ edit 없는 캡처 {n_noedit}개(순수 자동라벨)" if n_noedit else ""
        print(f"{d}: {len(files)}캡처 재라벨(thresh={a.thresh:+.3f}) → "
              f"녹조 {pct:.2f}% (유효픽셀 기준), 제외 {100.0*n_ig/n_px:.1f}%{warn}")


if __name__ == "__main__":
    main()
