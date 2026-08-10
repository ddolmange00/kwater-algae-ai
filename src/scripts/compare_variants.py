# -*- coding: utf-8 -*-
"""임계 4벌 학습 결과를 **공정하게** 비교한다.

    python src/scripts/compare_variants.py --runs runs
    python src/scripts/compare_variants.py --runs runs_ubai --epoch best

⚠️ 왜 IoU 를 그대로 비교하면 안 되나
------------------------------------
"판정영역 전부 양성" 이라고만 찍는 사소한 예측기의 IoU 는 **그 라벨의 유병률과 같다**(항등식).
    IoU = TP/(TP+FP+FN),  FN=0 이므로  = TP/(TP+FP) = 양성 비율

따라서 상위 20%(p80) 라벨은 **아무것도 안 해도 IoU 가 높게 나온다.**
p80 모델의 IoU 가 p95 보다 높다고 더 나은 게 아니다.

그래서 세 축으로 본다:

| 축 | 뜻 | 좋은 방향 |
|---|---|---|
| **배수** | 모델 IoU ÷ 사소한 예측기 IoU | 클수록 — 모델이 실제로 한 일 |
| Recall | 심각 구간을 얼마나 놓치지 않았나 | 과제 1순위 지표 |
| Precision | 오탐 | 과제 3순위 |

**배수가 1.0 이면 모델이 아무 일도 안 한 것**이다(물 전체를 찍은 것과 같다).
"""
import argparse
import glob
import json
import os

PROJ = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
DATA = os.path.join(PROJ, "data", "06_dataset", "algae_v1")
VARIANTS = ["p95", "p90", "p85", "p80"]
PCT = {"p95": 5, "p90": 10, "p85": 15, "p80": 20}


def prevalence():
    """각 벌의 유병률 = 사소한 예측기 IoU. variants.json 에 기록돼 있다."""
    p = os.path.join(DATA, "variants.json")
    if not os.path.exists(p):
        return {}
    j = json.load(open(p, encoding="utf-8"))
    return {k: v["algae_pct_of_valid"] / 100.0
            for k, v in (j.get("variants") or {}).items()}


def load_run(runs, name, pick):
    p = os.path.join(runs, name, "history.json")
    if not os.path.exists(p):
        return None
    h = json.load(open(p, encoding="utf-8")).get("history") or []
    if not h:
        return None
    return max(h, key=lambda r: r["iou"]) if pick == "best" else h[-1]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--runs", default="runs")
    ap.add_argument("--epoch", default="best", choices=["best", "last"])
    a = ap.parse_args()

    prev = prevalence()
    rows = []
    for v in VARIANTS:
        m = load_run(a.runs, v, a.epoch)
        if m is None:
            print(f"  [없음] {a.runs}/{v}/history.json")
            continue
        base = prev.get(v)
        rows.append((v, m, base))

    if not rows:
        print("\n비교할 학습 결과가 없다. 먼저 4벌을 학습할 것:")
        print("  sbatch --reservation=ai_project_3 src/scripts/ubai_train.sh")
        return

    print(f"\n임계 4벌 비교  ({a.epoch} 에폭 · {a.runs}/)")
    print("=" * 78)
    print(f'{"벌":<6}{"상위%":>6}{"사소IoU":>9}{"모델IoU":>9}{"배수":>7}'
          f'{"Recall":>9}{"Prec":>8}{"ep":>5}')
    print("-" * 78)
    for v, m, base in rows:
        mult = (m["iou"] / base) if base else float("nan")
        print(f'{v:<6}{PCT[v]:>5}%{(base if base else 0):>9.4f}{m["iou"]:>9.4f}'
              f'{mult:>7.2f}{m["recall"]:>9.4f}{m["precision"]:>8.4f}{m["epoch"]:>5}')
    print("-" * 78)

    ok = [r for r in rows if r[2]]
    if ok:
        best_m = max(ok, key=lambda r: r[1]["iou"] / r[2])
        best_r = max(rows, key=lambda r: r[1]["recall"])
        print(f"\n배수 최고   {best_m[0]} ({best_m[1]['iou']/best_m[2]:.2f}배)"
              f"   ← 모델이 실제로 가장 많은 일을 한 임계")
        print(f"재현율 최고 {best_r[0]} ({best_r[1]['recall']:.4f})"
              f"   ← 과제 1순위 지표(심각 구간을 안 놓침)")
        if best_m[0] != best_r[0]:
            print("\n  ※ 둘이 다르다 — 배수는 '모델이 한 일', 재현율은 '놓치지 않음'이다.")
            print("     과제 정의상 ①재현율이 1순위이므로 재현율을 우선하되,")
            print("     배수가 1.0 에 가까우면 그 임계는 라벨이 너무 헐거운 것이다.")
    if any(r[2] is None for r in rows):
        print("\n  [주의] variants.json 이 없어 일부 벌의 배수를 못 냈다.")
        print("         make_threshold_variants.py 를 먼저 돌릴 것.")

    print("\n[아직 안 한 것] AI Hub 실측점 기준 평가 — 라벨과 독립이라 가장 공정하다.")
    print("  프레임에 실측점을 투영해야 하고(같은 날 정합 성공률 78%), 별도 작업이다.")


if __name__ == "__main__":
    main()
