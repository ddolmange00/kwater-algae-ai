# -*- coding: utf-8 -*-
"""추론 + 최종 평가 (docs/DESIGN.md §6·§8).  ※ 이 파일에 수식은 없다.

    # 추론만
    python scripts/infer.py --ckpt runs/C/best.pt --data ./dataset/20221021 --out preds/C --tta

    # 테스트 날짜 최종 평가 (라벨이 있을 때) — ★ 마지막에 딱 한 번만 연다
    python scripts/infer.py --ckpt runs/C/best.pt --data ./dataset/20221021 --out preds/C --tta --eval

출력
    IMG_XXXX_heat.npy   float32  where(p > τ, c, NaN)    지수 (NDCI 공간)
    IMG_XXXX_prob.npy   float32  물 확률 (선택)
    IMG_XXXX_heat.png   히트맵 (선택)

µg/L 환산은 **모델 밖의 일**이다 (docs/DESIGN.md §6).
    --chla-a / --chla-b 를 주면  heat_ugL = exp(a·c + b)  를 함께 저장한다.
    실측 Chl-a 를 확보하면 a, b 만 다시 맞추면 된다 — **재학습 없이.**
"""
import argparse
import glob
import os
import sys

import numpy as np
import torch

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from greenalgae.dataset import GreenAlgaeSet, find_captures, sibling
from greenalgae.metrics import Evaluator, format_report
from greenalgae.model import get_model

VMIN, VMAX = -0.4, 0.6      # NDCI 공간 표시 범위


# ────────────────────────── forward ──────────────────────────
@torch.no_grad()
def _forward(model, x):
    out = model(x)
    return torch.sigmoid(out["water"].float()), out["index"].float()


@torch.no_grad()
def _forward_tta(model, x, tta: bool):
    """좌우/상하 뒤집기 4종 평균. 회전은 넣지 않는다 (분광은 안 건드리므로 안전)."""
    if not tta:
        return _forward(model, x)
    ps, cs = [], []
    for fh in (False, True):
        for fv in (False, True):
            xt = x
            if fh:
                xt = torch.flip(xt, dims=[3])
            if fv:
                xt = torch.flip(xt, dims=[2])
            p, c = _forward(model, xt)
            if fh:
                p, c = torch.flip(p, dims=[3]), torch.flip(c, dims=[3])
            if fv:
                p, c = torch.flip(p, dims=[2]), torch.flip(c, dims=[2])
            ps.append(p); cs.append(c)
    return torch.stack(ps).mean(0), torch.stack(cs).mean(0)


def _window(t: int, device) -> torch.Tensor:
    """타일 경계 이음매를 없애는 코사인 창."""
    w = torch.hann_window(t, periodic=False, device=device).clamp_min(1e-3)
    return w[:, None] * w[None, :]


def _starts(n: int, tile: int, step: int):
    """[0, step, ...] + 마지막 타일이 끝에 닿도록 보정. n >= tile 을 전제한다."""
    s = list(range(0, n - tile + 1, step))
    if s[-1] != n - tile:
        s.append(n - tile)
    return s


@torch.no_grad()
def predict(model, x, tau: float, tta: bool, tile: int, overlap: int):
    """x: (1,5,H,W) 표준화 완료.  반환: prob(H,W), index(H,W) numpy.

    tile=0 이면 전체 이미지를 한 번에 forward 한다 (fully-conv 라 동작은 한다).
    학습이 512 패치였으므로, **수용영역 문맥을 학습과 맞추려면 같은 크기로 타일링**하는 편이 안전하다.
    레거시는 전체 이미지를 한 번에 넣었다 (문맥이 달라진다).
    """
    _, _, H, W = x.shape
    if not tile:
        p, c = _forward_tta(model, x, tta)
        return p[0, 0].cpu().numpy(), c[0, 0].cpu().numpy()

    dev = x.device
    # 한 축이라도 타일보다 작으면 반사 패딩으로 키운 뒤, 마지막에 잘라낸다.
    ph, pw = max(0, tile - H), max(0, tile - W)
    if ph or pw:
        x = torch.nn.functional.pad(x, (0, pw, 0, ph), mode="reflect")
    Hp, Wp = H + ph, W + pw

    step = max(1, tile - overlap)
    acc_p = torch.zeros(Hp, Wp, device=dev)
    acc_c = torch.zeros(Hp, Wp, device=dev)
    acc_w = torch.zeros(Hp, Wp, device=dev)
    win = _window(tile, dev)

    for y in _starts(Hp, tile, step):
        for xx in _starts(Wp, tile, step):
            p, c = _forward_tta(model, x[:, :, y:y + tile, xx:xx + tile], tta)
            acc_p[y:y + tile, xx:xx + tile] += p[0, 0] * win
            acc_c[y:y + tile, xx:xx + tile] += c[0, 0] * win
            acc_w[y:y + tile, xx:xx + tile] += win
    acc_w = acc_w.clamp_min(1e-6)
    p = (acc_p / acc_w)[:H, :W]
    c = (acc_c / acc_w)[:H, :W]
    return p.cpu().numpy(), c.cpu().numpy()


# ────────────────────────── main ──────────────────────────
def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--ckpt", required=True)
    ap.add_argument("--data", required=True, help="IMG_XXXX_x.npy 가 있는 폴더 (하위 재귀)")
    ap.add_argument("--out", default="preds")
    ap.add_argument("--tta", action="store_true", help="뒤집기 4종 평균 (정확도↑, 느려짐)")
    ap.add_argument("--tile", type=int, default=512, help="0 = 전체 이미지 한 번에")
    ap.add_argument("--overlap", type=int, default=128)
    ap.add_argument("--tau", type=float, default=None, help="기본값 = 체크포인트에 저장된 τ")
    ap.add_argument("--png", action="store_true")
    ap.add_argument("--save-prob", action="store_true")
    ap.add_argument("--chla-a", type=float, default=None, help="heat_ugL = exp(a·c + b)")
    ap.add_argument("--chla-b", type=float, default=None)
    ap.add_argument("--eval", action="store_true", help="라벨이 있으면 §8 평가표를 낸다")
    a = ap.parse_args()

    os.makedirs(a.out, exist_ok=True)
    dev = "cuda" if torch.cuda.is_available() else "cpu"

    ck = torch.load(a.ckpt, map_location=dev, weights_only=False)
    model = get_model(ck["arch"], 5, ck["base"]).to(dev).eval()
    model.load_state_dict(ck["model"])
    mean, std = np.asarray(ck["mean"], np.float32), np.asarray(ck["std"], np.float32)
    tau = float(a.tau if a.tau is not None else ck["tau"])
    print(f"ckpt: {a.ckpt}  arch={ck['arch']} base={ck['base']} "
          f"variant={ck.get('variant', '?')}  τ={tau:.2f}")
    print(f"표준화 (학습 날짜 통계 재사용)  mean={np.round(mean, 4)}  std={np.round(std, 4)}")

    files = find_captures(a.data)
    if not files:
        files = sorted(glob.glob(os.path.join(a.data, "IMG_*_x.npy")))
    if not files:
        raise SystemExit(f"캡처를 못 찾았다: {a.data}")
    print(f"캡처 {len(files)}장  tile={a.tile} overlap={a.overlap} tta={a.tta}")

    if a.png:
        import matplotlib
        import matplotlib.colors as mcolors
        from matplotlib import image as mpimg
        cmap = matplotlib.colormaps["jet"]          # 파랑(낮음) → 빨강(높음). K-water 범례와 동일 계열
        norm = mcolors.Normalize(VMIN, VMAX)

    m3 = mean.reshape(5, 1, 1)
    s3 = np.maximum(std, 1e-6).reshape(5, 1, 1)

    for f in files:
        stem = os.path.basename(f)[: -len("_x.npy")]
        x = np.load(f).astype(np.float32)
        x = (x - m3) / s3                               # 학습과 동일한 표준화
        xt = torch.from_numpy(x)[None].to(dev)
        prob, idx = predict(model, xt, tau, a.tta, a.tile, a.overlap)

        water = prob > tau
        vp = sibling(f, "valid")
        if os.path.exists(vp):
            water &= np.load(vp)                        # 정합 가장자리 등 신뢰불가 제외
        heat = np.where(water, idx, np.nan).astype(np.float32)

        np.save(os.path.join(a.out, f"{stem}_heat.npy"), heat)
        if a.save_prob:
            np.save(os.path.join(a.out, f"{stem}_prob.npy"), prob.astype(np.float32))
        if a.chla_a is not None and a.chla_b is not None:
            ugl = np.exp(a.chla_a * heat + a.chla_b).astype(np.float32)   # 모델 밖의 환산
            np.save(os.path.join(a.out, f"{stem}_chla_ugL.npy"), ugl)
        if a.png:
            rgba = cmap(norm(np.nan_to_num(heat, nan=VMIN)))
            rgba[..., 3] = water.astype(np.float32)     # 물 아님 = 투명
            mpimg.imsave(os.path.join(a.out, f"{stem}_heat.png"), rgba)

    tag = " +TTA" if a.tta else ""
    print(f"추론 완료{tag}  {len(files)}장 → {a.out}")

    # ── 최종 평가 (§8). 라벨이 있어야 한다. test 날짜는 여기서 '한 번만' 연다. ──
    if a.eval:
        need = [sibling(files[0], k) for k in ("draft", "label", "edit", "valid")]
        if not all(os.path.exists(p) for p in need):
            print("\n[--eval] 라벨 파일이 없다 (draft/label/edit/valid). 평가를 건너뛴다.")
            return
        ds = GreenAlgaeSet(files, (mean, std), patch=None, train=False, variant="C")  # ★ 항상 C
        ev = Evaluator()
        with torch.no_grad():
            for i in range(len(ds)):
                b = {k: (v[None].to(dev) if torch.is_tensor(v) else v) for k, v in ds[i].items()}
                p, c = predict(model, b["x"], tau, a.tta, a.tile, a.overlap)
                out = {"water": torch.from_numpy(p).to(dev)[None, None],     # TTA 로 평균낸 '확률'
                       "index": torch.from_numpy(c).to(dev)[None, None]}
                ev.update(out, b, water_is_prob=True)

        print()
        print(format_report(ev.compute(tau), f"AI  (variant={ck.get('variant', '?')}, τ={tau:.2f})"))
        f = ev.formula()
        print(f"\n── 수식 초안 베이스라인")
        print(f"  마스크      IoU {f['mask']['iou']:.4f}  Dice {f['mask']['dice']:.4f}  "
              f"P {f['mask']['precision']:.4f}  R {f['mask']['recall']:.4f}")
        print(f"  ★ 지운 곳    FP율   {f['erased_fp_rate']:.4f}   ← 구조적으로 1.0")
        print(f"  ★ 살린 곳    Recall {f['restored_recall']:.4f}   ← 구조적으로 0.0 (자기가 지운 걸 못 찾는다)")
        print("\n※ 전체 수체 R²는 헤드라인이 아니다. ★ 두 줄에서 승부가 난다 (docs/DESIGN.md §8).")


if __name__ == "__main__":
    main()
