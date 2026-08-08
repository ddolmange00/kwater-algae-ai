"""raw DN -> 절대반사율 모델 파이프라인.

  python -m kwater_refl inspect  --date <경로>   # All.tif 검수·밴드순서
  python -m kwater_refl captures --date <경로>   # 캡처 목록 (파일 열지 않음)
  python -m kwater_refl fit      --date <경로>   # 짝 표본 -> 계수 적합
  python -m kwater_refl evaluate --date <경로>   # 홀드아웃 검증
  python -m kwater_refl apply    --date <경로>   # 최종 모델로 반사율 산출
  python -m kwater_refl all      --date <경로>   # 위 전부

--date 는 Blue/Green/Red/Rededge/Nir 와 Analysis/All.tif 를 담은 폴더다.
"""
from __future__ import annotations

import argparse
import json
import sys
import traceback
import warnings
from pathlib import Path

import numpy as np
import rasterio
from rasterio.errors import NotGeoreferencedWarning

from . import capture as cap_mod
from . import evaluate as ev_mod
from . import fit as fit_mod
from . import match as match_mod
from . import ortho as ortho_mod
from . import pairs as pairs_mod
from .meta import BAND_ORDER
from .models import MODEL_NAMES, apply_capture, describe

FINAL_MODEL = "M8_best"

#: uint16 저장 시 반사율에 곱하는 배율. 0.0001 단위까지 담긴다.
#: 모델 자체의 중앙 상대오차가 13.5% 이므로 이 양자화 오차는 무시할 수준이다.
REFL_SCALE = 10000.0
UINT16_NODATA = 65535


def _quiet() -> None:
    warnings.filterwarnings("ignore", category=NotGeoreferencedWarning)
    warnings.filterwarnings("ignore", message=".*ExtraSamples.*")
    for s in (sys.stdout, sys.stderr):
        try:
            s.reconfigure(encoding="utf-8", errors="replace")
        except Exception:  # noqa: BLE001
            pass


def find_ortho(d: Path) -> Path | None:
    for name in ("All.tif", "all.tif", "ALL.tif", "All.TIF"):
        p = d / "Analysis" / name
        if p.exists():
            return p
    return None


def out_dir(d: Path, out_root: Path | None) -> Path:
    o = (out_root / d.name) if out_root else (d / "refl_out")
    o.mkdir(parents=True, exist_ok=True)
    return o


def _info(d: Path, o: Path, args, verbose: bool = True):
    cached = o / "ortho_info.json"
    if cached.exists() and not args.refresh:
        raw = json.loads(cached.read_text(encoding="utf-8"))
        info = ortho_mod.OrthoInfo(**raw)
        if verbose:
            print(f"  [캐시] {cached}  밴드순서={info.band_index} "
                  f"신뢰도={info.confidence}")
        return info
    p = find_ortho(d)
    if p is None:
        raise SystemExit(f"Analysis/All.tif 없음: {d}")
    info = ortho_mod.inspect(p, verbose=verbose)
    if args.band_index:
        info.band_index = json.loads(args.band_index)
        info.confidence = "manual"
        print(f"  [수동] 밴드순서 = {info.band_index}")
    ortho_mod.save_info(info, cached)
    return info


# --------------------------------------------------------------- 명령
def cmd_inspect(d: Path, args) -> None:
    print(f"\n===== {d.name} : All.tif 검수 =====")
    o = out_dir(d, args.out)
    _info(d, o, args)
    print(f"  -> {o / 'ortho_info.json'}")


def cmd_captures(d: Path, args) -> None:
    print(f"\n===== {d.name} : 캡처 스캔 =====")
    caps = cap_mod.scan_date(d)
    o = out_dir(d, args.out)
    cap_mod.save_index(caps, o / "captures.json")
    sel = cap_mod.select(caps, args.n_captures)
    f, t = cap_mod.split_fit_test(sel, args.test_frac)
    print(f"  선택 {len(sel)}개 -> 적합 {len(f)} · 홀드아웃 {len(t)}")
    print(f"  적합    : {', '.join(c.stem for c in f[:8])}"
          f"{' ...' if len(f) > 8 else ''}")
    print(f"  홀드아웃: {', '.join(c.stem for c in t[:8])}"
          f"{' ...' if len(t) > 8 else ''}")
    print(f"  -> {o / 'captures.json'}")


def _selected(d: Path, args):
    caps = cap_mod.scan_date(d, verbose=False)
    sel = cap_mod.select(caps, args.n_captures)
    return cap_mod.split_fit_test(sel, args.test_frac)


def cmd_fit(d: Path, args) -> None:
    print(f"\n===== {d.name} : 계수 적합 =====")
    o = out_dir(d, args.out)
    info = _info(d, o, args, verbose=False)
    fit_caps, test_caps = _selected(d, args)
    npz = o / "pairs_fit.npz"
    if args.final:
        # 검증이 끝난 뒤의 **최종 계수**는 홀드아웃까지 포함해 다시 적합한다.
        # 홀드아웃은 성능을 정직하게 재기 위한 장치였지 버리는 데이터가 아니다.
        # 표준 절차 = 홀드아웃으로 모델을 고른 다음, 고른 모델을 전량으로 재적합.
        tnpz = o / "pairs_test.npz"
        if not (npz.exists() and tnpz.exists()):
            raise SystemExit("--final 은 pairs_fit.npz 와 pairs_test.npz 가 "
                             "둘 다 있어야 합니다 (fit·evaluate 먼저 실행)")
        a = dict(np.load(npz, allow_pickle=False))
        b = dict(np.load(tnpz, allow_pickle=False))
        data = {}
        for k in a:
            if k == "stems":
                data[k] = np.concatenate([a[k], b[k]])
            elif k.endswith("_cap"):
                # 캡처 번호가 겹치지 않도록 홀드아웃 쪽을 뒤로 민다
                off = int(a[k].max()) + 1 if a[k].size else 0
                data[k] = np.concatenate([a[k], b[k] + off])
            else:
                data[k] = np.concatenate([a[k], b[k]])
        fit_caps = fit_caps + test_caps
        print(f"  [최종] 적합 + 홀드아웃 전량 재적합 "
              f"(밴드당 {data[f'{BAND_ORDER[0]}_y'].size:,}개 짝)")
    elif args.reuse_pairs and npz.exists():
        print(f"  [재사용] {npz} — 정합·표본추출 건너뜀")
        data = dict(np.load(npz, allow_pickle=False))
    else:
        print(f"  적합 캡처 {len(fit_caps)}개 — 정합 후 짝 표본 추출")
        data, _ = pairs_mod.build(fit_caps, find_ortho(d), info, npz,
                                  ground_elev_m=args.ground_elev,
                                  subsample=args.subsample, block=args.block)
    if data[f"{BAND_ORDER[0]}_y"].size == 0:
        print("  [!] 짝 표본 0개 — 정합이 전부 실패했습니다. 계수 적합 불가")
        return
    coefs, diags = fit_mod.fit_all(data)
    name = "coefficients_final.json" if args.final else "coefficients.json"
    fit_mod.save(coefs, diags, o / name,
                 extra={"date_dir": str(d), "band_index": info.band_index,
                        "ground_elev_m": args.ground_elev,
                        "final_refit": bool(args.final),
                        "fit_captures": [c.stem for c in fit_caps]})
    print(f"\n  -> {o / name}")


def cmd_evaluate(d: Path, args) -> None:
    print(f"\n===== {d.name} : 홀드아웃 검증 =====")
    o = out_dir(d, args.out)
    cpath = o / "coefficients.json"
    if not cpath.exists():
        raise SystemExit(f"계수 파일 없음: {cpath} — fit 먼저 실행")
    info = _info(d, o, args, verbose=False)
    coefs = fit_mod.load(cpath)
    _, test_caps = _selected(d, args)
    npz = o / "pairs_test.npz"
    if args.reuse_pairs and npz.exists():
        print(f"  [재사용] {npz} — 정합·표본추출 건너뜀")
        data = dict(np.load(npz, allow_pickle=False))
    else:
        print(f"  홀드아웃 캡처 {len(test_caps)}개")
        data, _ = pairs_mod.build(test_caps, find_ortho(d), info, npz,
                                  ground_elev_m=args.ground_elev,
                                  subsample=args.subsample, block=args.block)
    if data[f"{BAND_ORDER[0]}_y"].size == 0:
        print("  [!] 홀드아웃 짝 표본 0개 — 검증 불가")
        return
    res = ev_mod.evaluate(data, coefs)
    ev_mod.save(res, o / "evaluation.json")
    print(f"\n  -> {o / 'evaluation.json'}")


def cmd_apply(d: Path, args) -> None:
    """최종 모델로 캡처별 절대반사율을 산출한다 (raw -> 반사율)."""
    print(f"\n===== {d.name} : {args.model} 적용 =====")
    print(f"  {args.model}: {describe(args.model)}")
    o = out_dir(d, args.out)
    coefs, cpath = None, None
    for cand in ("coefficients_final.json", "coefficients.json"):
        if (o / cand).exists():
            cpath = o / cand
            coefs = fit_mod.load(cpath)
            break
    print(f"  계수: {cpath if cpath else '없음(물리 모델만 사용 가능)'}")
    if args.dtype == "uint16":
        print(f"  저장: uint16 = 반사율 x{REFL_SCALE:.0f} "
              f"(정밀도 {1/REFL_SCALE:g} · 무효화소 {UINT16_NODATA})")
    caps = cap_mod.select(cap_mod.scan_date(d, verbose=False), args.n_apply)
    dst = o / f"refl_{args.model}"
    dst.mkdir(parents=True, exist_ok=True)
    print(f"  대상 캡처 {len(caps)}개 -> {dst}\n")
    rows = []
    for i, c in enumerate(caps, 1):
        try:
            dn, meta = cap_mod.load_capture(c)
            refl = apply_capture(dn, meta, args.model, coefs)
            stack = np.stack([refl[b] for b in BAND_ORDER]).astype(np.float32)
            med = {b: float(np.nanmedian(refl[b])) for b in BAND_ORDER}
            flight = cap_mod.is_flight(meta, args.ground_elev)
            payload = {"bands": np.array(BAND_ORDER),
                       "flight": np.array(flight),
                       "model": np.array(args.model),
                       "stem": np.array(c.stem)}
            if args.dtype == "uint16":
                q = np.rint(np.clip(stack, 0.0, (UINT16_NODATA - 1) / REFL_SCALE)
                            * REFL_SCALE)
                q = np.where(np.isfinite(stack), q, UINT16_NODATA)
                payload["refl_x10000"] = q.astype(np.uint16)
                payload["nodata"] = np.array(UINT16_NODATA, dtype=np.uint16)
                payload["scale"] = np.array(1.0 / REFL_SCALE, dtype=np.float32)
            else:
                payload["refl"] = stack
            np.savez_compressed(dst / f"{c.stem}.npz", **payload)
            alt = float(np.mean([m.alt for m in meta.values()]))
            rows.append({"stem": c.stem, "median": med, "flight": flight,
                         "alt_m": round(alt, 1)})
            print(f"  [{i:3}/{len(caps)}] {c.stem:10} " +
                  " ".join(f"{b[:2]}={med[b]:.4f}" for b in BAND_ORDER) +
                  ("" if flight else "   [지상촬영]"))
        except Exception as e:  # noqa: BLE001
            rows.append({"stem": c.stem, "error": f"{type(e).__name__}: {e}"})
            print(f"  [{i:3}/{len(caps)}] {c.stem:10} 실패 {e}")
    Path(o / f"apply_{args.model}.json").write_text(
        json.dumps(rows, indent=1, ensure_ascii=False), encoding="utf-8")
    done = [r for r in rows if "median" in r]
    ground = [r for r in done if not r.get("flight", True)]
    ok = [r for r in done if r.get("flight", True)]
    if ground:
        print(f"\n  [i] 지상 촬영 {len(ground)}개는 아래 분포에서 제외 "
              f"({', '.join(r['stem'] for r in ground[:6])}"
              f"{' ...' if len(ground) > 6 else ''}) — 파일은 그대로 저장됨")
    if ok:
        print(f"\n  비행 캡처 {len(ok)}개의 밴드 중앙값 분포")
        for b in BAND_ORDER:
            v = np.array([r["median"][b] for r in ok])
            v = v[np.isfinite(v)]
            if v.size:
                print(f"    {b:8} p50={np.median(v):.4f} "
                      f"(5~95%: {np.percentile(v,5):.4f} ~ {np.percentile(v,95):.4f})")
    print(f"\n  -> {dst}")


def build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser("kwater_refl")
    ap.add_argument("cmd", choices=["inspect", "captures", "fit", "evaluate",
                                    "apply", "all"])
    ap.add_argument("--date", type=Path, required=True,
                    help="Blue/.../Nir 와 Analysis/All.tif 를 담은 폴더")
    ap.add_argument("--out", type=Path, default=None,
                    help="출력 루트 (기본: <date>/refl_out)")
    ap.add_argument("--n-captures", type=int, default=40,
                    help="적합·검증에 쓸 캡처 수. iCloud 등 원격 저장소에서는 "
                         "파일 실체화 비용이 크므로 전량 대신 등간격 표본을 쓴다")
    ap.add_argument("--test-frac", type=float, default=0.35,
                    help="홀드아웃 비율 (캡처 단위 분할)")
    ap.add_argument("--subsample", type=int, default=7,
                    help="짝 표본 솎기 간격")
    ap.add_argument("--block", type=int, default=1,
                    help="짝 표본 추출 전 블록평균 크기 (1=원해상도)")
    ap.add_argument("--ground-elev", type=float,
                    default=match_mod.DEFAULT_GROUND_ELEV_M,
                    help="지면(수면) 표고 m. 대청호 상시만수위 76.5")
    ap.add_argument("--band-index", type=str, default=None,
                    help='All.tif 밴드순서 수동 지정, 예 \'{"blue":1,"green":2,'
                         '"red":3,"rededge":4,"nir":5}\'')
    ap.add_argument("--model", type=str, default=FINAL_MODEL,
                    choices=MODEL_NAMES, help="apply 에서 쓸 모델")
    ap.add_argument("--n-apply", type=int, default=None,
                    help="apply 대상 캡처 수 (기본 전부)")
    ap.add_argument("--dtype", choices=["uint16", "float32"], default="uint16",
                    help="apply 저장 형식. uint16 = 반사율x10000 (기본, 용량 1/2). "
                         "float32 는 원값 그대로지만 캡처당 20MB 를 쓴다")
    ap.add_argument("--final", action="store_true",
                    help="fit 에서 홀드아웃까지 포함해 최종 계수를 재적합한다. "
                         "검증이 끝난 뒤에만 쓸 것 (coefficients_final.json)")
    ap.add_argument("--refresh", action="store_true",
                    help="ortho_info.json 캐시를 무시하고 다시 검수")
    ap.add_argument("--reuse-pairs", action="store_true",
                    help="이미 만든 pairs_*.npz 를 재사용 (정합·표본추출 생략). "
                         "원격 저장소에서 파일 실체화가 비싸므로 계수만 다시 "
                         "적합할 때 쓴다")
    return ap


def main(argv=None) -> int:
    _quiet()
    args = build_parser().parse_args(argv)
    d = Path(args.date)
    if not d.is_dir():
        raise SystemExit(f"폴더 없음: {d}")
    steps = {"inspect": [cmd_inspect], "captures": [cmd_captures],
             "fit": [cmd_fit], "evaluate": [cmd_evaluate],
             "apply": [cmd_apply],
             "all": [cmd_inspect, cmd_captures, cmd_fit, cmd_evaluate]}[args.cmd]
    for fn in steps:
        try:
            fn(d, args)
        except SystemExit:
            raise
        except Exception:  # noqa: BLE001
            print(f"[error] {fn.__name__}")
            traceback.print_exc(limit=4)
            return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
