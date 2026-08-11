# -*- coding: utf-8 -*-
"""학습용 데이터 패키지 생성 — 흩어진 npy 5,200×3개를 memmap 2개로 합친다.

    python src/scripts/make_dataset.py                    # 전체 생성
    python src/scripts/make_dataset.py --labels-only      # 라벨(y)만 다시 생성
    python src/scripts/make_dataset.py --stride 3         # 프레임 솎기 (기본 1 = 전부)
    python src/scripts/make_dataset.py --dry              # 계획만 출력

왜 합치나
---------
학습은 학교 GPU 서버(UBAI)에서 돌린다. 파일 15,600개를 개별 전송하면 느리고,
서버에서 랜덤 액세스할 때도 파일 핸들이 많아진다.
→ **큰 파일 2개**로 합치면 전송이 빠르고 `np.memmap` 으로 메모리에 다 안 올려도 된다.

    x.f16   (N, 5, 880, 1200) float16   반사율 원본        ~55GB   ← 라벨 기준과 무관
    y.u8    (N,    880, 1200) uint8     0/1/255            ~5.5GB  ← 임계 바뀌면 이것만 재생성
    index.json                          프레임 목록·촬영일·분할·통계·생성조건

**x 와 y 를 분리한 게 핵심이다.** 라벨 임계는 아직 확정 중이라 바뀔 수 있는데,
용량의 90% 를 차지하는 x 는 그 영향을 받지 않는다. 한 번 올리면 재전송이 필요 없다.

NDCI 는 저장하지 않는다 — 밴드에서 학습 때 계산한다.
용량이 20% 늘 이유가 없고, 6ch/5ch A/B 를 같은 데이터로 돌릴 수 있다.
"""
import argparse
import json
import os
import sys
import time

import numpy as np

PROJ = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
SRC = os.path.join(PROJ, "data", "02_interim")
OUT_DEFAULT = os.path.join(PROJ, "data", "06_dataset", "algae_v1")

H, W, C = 880, 1200, 5          # 프레임 규격 (밴드정합 40px crop 후 고정)

# 촬영일 분할 — 문서/설계/학습_파이프라인_설계.md §3-2
# 괄호는 녹조 강도(물 NDCI p99×100). 연도와 강도가 골고루 섞이게 골랐다.
SPLIT = {
    "val":  ["20220819", "20221019", "20230910", "20231012"],
    "test": ["20220920", "20221013", "20230904", "20231009"],
}


def split_of(date):
    for k in ("val", "test"):
        if date in SPLIT[k]:
            return k
    return "train"


def collect(stride):
    """(촬영일, 프레임base) 목록. stride 는 촬영일 **안에서만** 적용한다."""
    items = []
    for d in sorted(os.listdir(SRC)):
        p = os.path.join(SRC, d)
        if not os.path.isdir(p):
            continue
        bases = sorted(f[:-len("_x.npy")] for f in os.listdir(p) if f.endswith("_x.npy"))
        bases = [b for b in bases
                 if os.path.exists(os.path.join(p, b + "_label.npy"))]
        for b in bases[::stride]:
            items.append((d, os.path.join(p, b)))
    return items


def build_stats(out):
    """프레임별 밴드 평균·표준편차를 미리 재서 stats.f32 로 저장한다.

    왜 필요한가 (실측)
    -----------------
    학습은 512 크롭 한 장만 쓰는데, 표준화 통계를 내려고 **프레임 전체(10.6MB)** 를 읽고 있었다.
    쓰는 건 2.6MB 뿐이라 4배를 버린다. 실제로 이게 병목이었다 —
    같은 40스텝이 GPU 만 돌리면 10초, 실제 데이터로는 70초.

    통계를 미리 재두면 학습 때 **크롭 영역만** 읽으면 된다.
    유효화소(라벨 != 255) 기준으로 재야 학습 때와 같은 값이 나온다.
    """
    px, py = os.path.join(out, "x.f16"), os.path.join(out, "y.u8")
    for p in (px, py):
        if not os.path.exists(p):
            print(f"[중단] 없다: {p}")
            sys.exit(1)
    x = np.load(px, mmap_mode="r")
    y = np.load(py, mmap_mode="r")
    n, C_, H_, W_ = x.shape
    st = np.zeros((n, C_, 2), np.float32)
    t0 = time.time()
    for i in range(n):                       # 순차 접근 — 무작위보다 훨씬 빠르다
        v = np.asarray(y[i]) != 255
        f = np.asarray(x[i], dtype=np.float32)
        if not v.any():
            v = np.ones((H_, W_), bool)
        b = f[:, v]
        st[i, :, 0] = b.mean(1)
        st[i, :, 1] = b.std(1)
        if (i + 1) % 400 == 0 or i + 1 == n:
            el = time.time() - t0
            print(f"  [{i+1:>5}/{n}] {el:6.0f}s  (남은 시간 약 {el/(i+1)*(n-i-1):.0f}s)", flush=True)
    sp = os.path.join(out, "stats.f32")
    np.save(sp, st)
    if not os.path.exists(sp) and os.path.exists(sp + ".npy"):
        os.replace(sp + ".npy", sp)          # np.save 가 붙이는 확장자를 떼어 이름을 고정
    print(f"\n[완료] {time.time()-t0:.0f}s · stats.f32 {os.path.getsize(sp)/1e6:.1f} MB  (n={n})")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default=OUT_DEFAULT)
    ap.add_argument("--stride", type=int, default=1,
                    help="촬영일 안에서 N장마다 1장. 1 = 전부 (서버 스토리지 1TB 라 솎을 이유가 없다)")
    ap.add_argument("--labels-only", action="store_true",
                    help="y.u8 만 다시 만든다 (라벨 임계가 바뀌었을 때)")
    ap.add_argument("--stats", action="store_true",
                    help="stats.f32 만 만든다 (프레임별 밴드 평균·표준편차 — 학습 로딩 가속용)")
    ap.add_argument("--dry", action="store_true")
    a = ap.parse_args()

    if a.stats:
        return build_stats(a.out)

    items = collect(a.stride)
    n = len(items)
    gb_x = n * C * H * W * 2 / 1e9
    gb_y = n * H * W / 1e9
    dates = sorted({d for d, _ in items})

    print(f"프레임 {n:,}장 · 촬영일 {len(dates)}일 · stride {a.stride}")
    print(f"  x.f16  {gb_x:6.1f} GB   (N,{C},{H},{W}) float16")
    print(f"  y.u8   {gb_y:6.1f} GB   (N,{H},{W}) uint8")
    print(f"  합계   {gb_x + gb_y:6.1f} GB → {a.out}")
    cnt = {}
    for d, _ in items:
        cnt[split_of(d)] = cnt.get(split_of(d), 0) + 1
    print(f"  분할   train {cnt.get('train',0):,} · val {cnt.get('val',0):,} · test {cnt.get('test',0):,}")
    if a.dry:
        print("\n(--dry — 아무것도 쓰지 않았다)")
        return

    os.makedirs(a.out, exist_ok=True)
    px, py = os.path.join(a.out, "x.f16"), os.path.join(a.out, "y.u8")

    # --labels-only 는 y 만 새로 쓴다. 그런데 프레임이 하나라도 늘거나 줄면
    # 그 지점부터 x 와 y 의 짝이 한 칸씩 밀린다 — **오류 없이 조용히** 틀린 학습이 된다
    # (train_seg.py 가 같은 인덱스 j 로 x·y 양쪽을 읽는다).
    # 그러니 여기서 막는다.
    if a.labels_only:
        if not os.path.exists(px):
            print(f"[중단] x.f16 이 없다: {px}\n       --labels-only 없이 전체를 만들 것.")
            sys.exit(1)
        nx = np.load(px, mmap_mode="r").shape[0]
        if nx != n:
            print(f"[중단] 프레임 수가 x.f16 과 다르다 — x {nx:,} vs 지금 {n:,}\n"
                  f"       라벨만 갈아끼우면 x-y 짝이 어긋나 조용히 틀린 학습이 된다.\n"
                  f"       --labels-only 없이 전체를 다시 만들 것.")
            sys.exit(1)

    xm = None if a.labels_only else np.lib.format.open_memmap(
        px, mode="w+", dtype=np.float16, shape=(n, C, H, W))
    ym = np.lib.format.open_memmap(py, mode="w+", dtype=np.uint8, shape=(n, H, W))

    t0 = time.time()
    rows, bad = [], 0
    for i, (d, base) in enumerate(items):
        try:
            y = np.load(base + "_label.npy")
            if y.shape != (H, W):
                print(f"  [건너뜀] {base}: 라벨 크기 {y.shape}")
                bad += 1
                continue
            ym[i] = y
            if xm is not None:
                x = np.load(base + "_x.npy")
                if x.shape != (C, H, W):
                    print(f"  [건너뜀] {base}: 반사율 크기 {x.shape}")
                    bad += 1
                    continue
                xm[i] = x
            rows.append({
                "i": i, "date": d, "frame": os.path.basename(base),
                "split": split_of(d),
                "algae": round(float((y == 1).mean()), 6),
                "ignore": round(float((y == 255).mean()), 6),
            })
        except Exception as e:
            print(f"  [오류] {base}: {e}")
            bad += 1
        if (i + 1) % 250 == 0 or i + 1 == n:
            el = time.time() - t0
            print(f"  [{i+1:>5}/{n}] {el:6.0f}s  (남은 시간 약 {el/(i+1)*(n-i-1):.0f}s)")

    if xm is not None:
        xm.flush(); del xm
    ym.flush(); del ym

    idx = {
        "created": time.strftime("%Y-%m-%d %H:%M:%S"),
        "source": SRC,
        "shape": {"n": n, "c": C, "h": H, "w": W},
        "stride": a.stride,
        "split_dates": {"val": SPLIT["val"], "test": SPLIT["test"],
                        "train": [d for d in dates if split_of(d) == "train"]},
        "label_rule": "문서/기획/03_라벨링/현행_라벨링도구/라벨_공식_SSOT.md (NDWI>0 물 · 8px 완충 · NDCI>0 하한 + 촬영일 상위 5%)",
        "note": "x 는 반사율 원본(표준화·NDCI 계산은 학습 때). y 는 0/1/255, 255 는 손실에서 제외할 것.",
        "frames": rows,
    }
    json.dump(idx, open(os.path.join(a.out, "index.json"), "w", encoding="utf-8"),
              ensure_ascii=False, indent=1)

    print(f"\n[완료] {time.time()-t0:.0f}s · 실패 {bad}건")
    for f in ("x.f16", "y.u8", "index.json"):
        q = os.path.join(a.out, f)
        if os.path.exists(q):
            print(f"  {f:<12} {os.path.getsize(q)/1e9:7.2f} GB")


if __name__ == "__main__":
    main()
