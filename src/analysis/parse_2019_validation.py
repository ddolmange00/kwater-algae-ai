# -*- coding: utf-8 -*-
"""2019 보고서 §5.3.3 — 채수 실측 vs 녹조분포도 예측 대조표(표 5-10~5-17) 파싱·평가.

    python src/analysis/parse_2019_validation.py

왜 필요한가
-----------
이 표가 **선행 알고리즘의 실제 성능**이다. 보고서가 앞에서 제시한 R²(적합값)가 아니라,
실제로 만들어진 녹조분포도가 채수 지점에서 얼마나 맞았는지의 기록이다.
우리 모델을 비교할 **baseline** 이 여기서 나온다.

추출 방법
---------
pypdf 의 텍스트 추출은 숫자를 구분자 없이 이어붙여(`DC0114.014.7…`) 끊는 위치가
유일하지 않다. 그래서 **pdfplumber 의 표 인식**을 쓴다. 표 구조(4열)가 그대로 보존된다.
"""

import json
import os
import warnings

import numpy as np
import pandas as pd
import pdfplumber

warnings.filterwarnings("ignore")

from _paths import DERIVED, ROOT  # noqa: E402

PDF = os.path.join(ROOT, "문서", "참고자료", "2019_무인항공모니터링",
                   "2019 댐하천 및 하천 무인항공 모니터링 용역 보고서.pdf")
OUT = os.path.join(DERIVED, "ref2019")
SCAN = range(150, 172)          # 표 5-9 ~ 5-17 이 있는 구간 (0-base)

SITE_NAME = {"BH": "보현산댐(지천)", "CJ": "충주댐(제천천)", "DC": "대청댐(소옥천)",
             "GR": "고령교", "KJ": "강정고령보", "SC": "신천합류",
             "SM": "사문진교", "YS": "용소천합류"}


def num(x):
    try:
        return float(str(x).replace(",", "").strip())
    except (TypeError, ValueError):
        return np.nan


def main():
    os.makedirs(OUT, exist_ok=True)
    rows = []
    with pdfplumber.open(PDF) as pdf:
        for i in SCAN:
            if i >= len(pdf.pages):
                break
            for t in pdf.pages[i].extract_tables() or []:
                if not t or len(t[0]) < 3:
                    continue
                head = " ".join(str(c) for c in t[0] if c)
                if "수질조사" not in head:
                    continue
                # 열 위치 (표 5-9 는 3열, 5-10~17 은 4열)
                has_cycle = "회차" in head
                for r in t[1:]:
                    r = [str(c).strip() if c else "" for c in r]
                    if has_cycle and len(r) >= 4:
                        cyc, sid, obs, pred = num(r[0]), r[1], num(r[2]), num(r[3])
                    elif not has_cycle and len(r) >= 3:
                        cyc, sid, obs, pred = 10, r[0], num(r[1]), num(r[2])
                    else:
                        continue
                    if "-" not in sid or not np.isfinite(obs) or not np.isfinite(pred):
                        continue
                    pref = sid.split("-")[0].upper()
                    if pref not in SITE_NAME:
                        continue
                    rows.append({"site": pref, "site_kr": SITE_NAME[pref],
                                 "id": sid, "cycle": int(cyc) if np.isfinite(cyc) else -1,
                                 "obs": obs, "pred": pred})

    df = pd.DataFrame(rows).drop_duplicates(subset=["site", "id", "cycle"])
    df.to_csv(os.path.join(OUT, "validation_2019.csv"), index=False, encoding="utf-8-sig")
    print(f"파싱 {len(df):,}쌍 · 지점 {df.site.nunique()}개 · 회차 {df.cycle.nunique()}개")
    print(f"저장: {OUT}/validation_2019.csv\n")
    if not len(df):
        return

    def metrics(g):
        o, p = g.obs.values, g.pred.values
        ss = float(np.sum((o - p) ** 2))
        denom = float(np.sum((o - o.mean()) ** 2))
        return pd.Series({
            "n": len(o), "실측중앙": np.median(o), "실측최대": o.max(),
            "RMSE": np.sqrt(ss / len(o)), "MAE": np.mean(np.abs(o - p)),
            "R2": 1 - ss / denom if denom > 0 else np.nan,
            "상관": np.corrcoef(o, p)[0, 1] if o.std() > 0 and p.std() > 0 else np.nan,
        })

    print("=" * 96)
    print("선행(2019) 알고리즘 실제 성능 — 채수 실측 vs 녹조분포도 예측")
    print("=" * 96)
    print(df.groupby("site_kr").apply(metrics).round(3).to_string())
    print("-" * 96)
    tot = metrics(df).round(3)
    print("전체 :", {k: round(float(v), 3) for k, v in tot.items()})

    print("\n" + "=" * 96)
    print("농도 구간별 — '심각한 부분을 잡는가'")
    print("=" * 96)
    df["구간"] = pd.cut(df.obs, [0, 10, 25, 50, 100, 1e9],
                      labels=["~10", "10~25", "25~50", "50~100", "100+"], right=False)
    g = df.groupby("구간", observed=True).apply(lambda x: pd.Series({
        "n": len(x), "실측평균": x.obs.mean(), "예측평균": x.pred.mean(),
        "예측/실측 중앙": np.median(x.pred / x.obs),
        "과소예측률": (x.pred < x.obs).mean(),
    })).round(3)
    print(g.to_string())

    print("\n" + "=" * 96)
    print("대청댐만 (우리 수계) — 고농도 실패 사례")
    print("=" * 96)
    dc = df[df.site == "DC"].nlargest(8, "obs")[["cycle", "id", "obs", "pred"]]
    dc["예측/실측"] = (dc.pred / dc.obs).round(3)
    print(dc.to_string(index=False))

    json.dump({"per_site": df.groupby("site_kr").apply(metrics).round(4).to_dict(),
               "overall": {k: float(v) for k, v in tot.items()},
               "by_bin": g.to_dict()},
              open(os.path.join(OUT, "validation_summary.json"), "w", encoding="utf-8"),
              ensure_ascii=False, indent=2, default=float)
    print(f"\n요약: {OUT}/validation_summary.json")


if __name__ == "__main__":
    main()
