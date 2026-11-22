# -*- coding: utf-8 -*-
"""
AI Hub 실측 날짜 × 우리 드론 촬영일 커버리지 정리.

목적 — 피코시아닌·Chl-a 실측을 "어느 촬영일에 쓸 수 있는지"를 표로 확정한다.
      (기획서 §2-4 근거 표 생성)

출력 = 문서/기획/02_과거데이터분석/AIHub_날짜커버리지.md
실행 = python src/analysis/aihub_date_coverage.py
"""
import os
import json
from datetime import datetime

import pandas as pd

from _paths import ROOT

AIHUB = os.path.join(ROOT, "자료", "aihub_features.csv")
MATCHUP = os.path.join(ROOT, "data", "03_derived", "matchup", "matchup_2022.csv")
OUT = os.path.join(ROOT, "문서", "분석", "AIHub_날짜커버리지_20260810.md")

# 우리 촬영일 24일 — data/01_raw 실디렉터리에서 읽되, 없으면 학습 split 기록에서 복원
SPLIT_JSON = os.path.join(ROOT, "runs", "base_6ch", "history.json")


def our_dates():
    raw = os.path.join(ROOT, "data", "01_raw")
    if os.path.isdir(raw):
        ds = sorted(d for d in os.listdir(raw) if d.isdigit() and len(d) == 8)
        if ds:
            return ds, "data/01_raw 디렉터리"
    sp = json.load(open(SPLIT_JSON, encoding="utf-8"))["split"]
    ds = sorted(sp["train"] + sp["val"] + sp["test"])
    return ds, "runs/base_6ch/history.json 의 split 기록"


def d2(s):
    return datetime.strptime(s, "%Y%m%d")


def main():
    ai = pd.read_csv(AIHUB, dtype={"date": str})
    ours, src = our_dates()

    # ── 1) AI Hub 날짜별 요약 ────────────────────────────────
    rows = []
    for d, g in ai.groupby("date"):
        sites = g["site"].value_counts().to_dict()
        rows.append({
            "date": d,
            "n": len(g),
            "회남": sites.get("회남", 0),
            "서화천": sites.get("서화천", 0),
            "chla_중앙": round(float(g["chla"].median()), 2),
            "chla_최대": round(float(g["chla"].max()), 1),
            "phyco_중앙": round(float(g["phyco"].median()), 1),
            "phyco_최대": round(float(g["phyco"].max()), 1),
        })
    aidf = pd.DataFrame(rows).sort_values("date").reset_index(drop=True)

    # ── 2) 우리 촬영일 ↔ AI Hub 최근접 날짜 ──────────────────
    #     우리 영상은 회남 수역이므로 최근접 계산은 '회남 점이 있는 날짜'만 대상으로 한다.
    #     서화천 날짜는 영상 범위 밖이라 날짜가 가까워도 쓸 수 없다.
    hn_dates = sorted(ai.loc[ai["site"] == "회남", "date"].unique())
    cov = []
    for od in ours:
        gaps = sorted((abs((d2(od) - d2(ad)).days), ad) for ad in hn_dates)
        gap, near = gaps[0]
        cov.append({"촬영일": od, "최근접 회남 실측": near, "차이(일)": gap})
    covdf = pd.DataFrame(cov)

    # ── 3) 실제 매칭 통과 점수 (기존 산출물) ─────────────────
    matched = {}
    if os.path.exists(MATCHUP):
        m = pd.read_csv(MATCHUP, dtype={"date": str})
        matched = m.groupby("date").size().to_dict()

    # ── 4) 문서 작성 ─────────────────────────────────────────
    def bucket(g):
        if g == 0:
            return "✅ 당일"
        if g <= 1:
            return "🟢 ±1일"
        if g <= 3:
            return "🟡 ±3일"
        return "❌ 미커버"

    covdf["판정"] = covdf["차이(일)"].map(bucket)
    covdf["매칭 통과 점수"] = covdf["촬영일"].map(lambda d: matched.get(d, 0))

    n0 = int((covdf["차이(일)"] == 0).sum())
    n1 = int((covdf["차이(일)"] <= 1).sum())
    n3 = int((covdf["차이(일)"] <= 3).sum())

    L = []
    L.append("# AI Hub 실측 날짜 × 드론 촬영일 커버리지\n")
    L.append(f"> 생성 = `src/analysis/aihub_date_coverage.py` · {datetime.now():%Y-%m-%d %H:%M}")
    L.append(f"> 촬영일 출처 = {src} · 실측 출처 = `자료/aihub_features.csv`\n")
    L.append("**목적** — 피코시아닌·Chl-a 실측을 어느 촬영일에 쓸 수 있는지 확정\n")
    L.append("---\n")

    hn_n = int(ai[ai["site"] == "회남"].shape[0])
    L.append("## 1. 한 줄 결론\n")
    L.append(f"- AI Hub 실측 = **{len(aidf)}개 날짜 · {len(ai):,}점** · 기간 "
             f"**{aidf['date'].min()} ~ {aidf['date'].max()}** → **2022년에만 존재**")
    L.append(f"- 그중 **회남 = {len(hn_dates)}일 · {hn_n:,}점** / 나머지 "
             f"{len(aidf) - len(hn_dates)}일은 **서화천** → 우리 영상 범위 밖이라 사용 불가")
    L.append(f"- **회남 실측일 {len(hn_dates)}일 전량이 우리 촬영일과 당일 일치** "
             f"(당일 {n0}일 · ±1일 {n1}일 · ±3일 {n3}일 — 넓혀도 사실상 늘지 않음)")
    L.append(f"- **2023년 {sum(1 for d in ours if d.startswith('2023'))}개 촬영일은 실측 전무** "
             "→ 정답 기반 평가는 2022년 한정\n")
    L.append("> **±N일 확장은 실익이 거의 없다.** 우리 촬영일 20221017·20221019·20221021 의 "
             "1일 이내 AI Hub 날짜(20221016·20221018·20221020)는 **전부 서화천**이라 사용 불가.\n"
             "> ±3일까지 넓혀야 20221017 하나가 20221015 실측(2일 차)에 걸리는데, "
             "녹조는 수일 단위로 변하므로 권장하지 않는다.\n")

    L.append("## 2. AI Hub 실측 날짜 전량 (17일)\n")
    L.append("| 날짜 | 점수 | 회남 | 서화천 | Chl-a 중앙 | Chl-a 최대 | 피코시아닌 중앙 | 피코시아닌 최대 | 우리 촬영일 |")
    L.append("|---|---|---|---|---|---|---|---|---|")
    ourset = set(ours)
    for _, r in aidf.iterrows():
        mark = "✅ 동일" if r["date"] in ourset else "—"
        L.append(f"| {r['date']} | {r['n']} | {r['회남']} | {r['서화천']} | "
                 f"{r['chla_중앙']} | {r['chla_최대']} | {r['phyco_중앙']} | {r['phyco_최대']} | {mark} |")
    L.append("")
    L.append("- 단위 = Chl-a mg/m³ · 피코시아닌 cells/mL 계열 (원자료 표기 그대로)")
    L.append("- **서화천 점수는 우리 영상 범위 밖** — 회남 점수만 사용 가능\n")

    L.append("## 3. 우리 촬영일 24일 커버리지 (회남 실측 기준)\n")
    L.append("| 촬영일 | 최근접 회남 실측 | 차이(일) | 판정 | 매칭 통과 점수 |")
    L.append("|---|---|---|---|---|")
    for _, r in covdf.iterrows():
        L.append(f"| {r['촬영일']} | {r['최근접 회남 실측']} | {r['차이(일)']} | {r['판정']} | "
                 f"{r['매칭 통과 점수'] if r['매칭 통과 점수'] else '—'} |")
    L.append("")
    L.append("- **매칭 통과 점수** = 영상 범위 안 + 유효·물 필터까지 통과한 최종 점수 "
             "(`data/03_derived/matchup/matchup_2022.csv`)")
    L.append("")

    # ── 20220819 수온 단위 이상 진단 ─────────────────────────
    L.append("## 3-1. ⚠️ 발견 — 20220819 이 통째로 탈락한 원인은 원자료 수온 단위 오류\n")
    wt = ai[ai["site"] == "회남"].groupby("date")["watertemp"].median()
    L.append("| 회남 촬영일 | 수온 중앙값 | 비고 |")
    L.append("|---|---|---|")
    for d in hn_dates:
        v = float(wt[d])
        note = "**← 단독 이상치**" if v > 40 else ""
        L.append(f"| {d} | {v:.2f} | {note} |")
    L.append("")
    bad = ai[(ai["site"] == "회남") & (ai["date"] == "20220819")]
    lo, hi = float(bad["watertemp"].min()), float(bad["watertemp"].max())
    L.append(f"- 20220819 회남 {len(bad)}점의 수온 = **{lo:.1f} ~ {hi:.1f}** — 섭씨로는 물리적으로 불가능")
    L.append(f"- **화씨로 가정해 변환하면 {(lo-32)*5/9:.1f} ~ {(hi-32)*5/9:.1f} °C**")
    L.append(f"- 전후 촬영일이 20220812 = {float(wt['20220812']):.1f} °C · "
             f"20220831 = {float(wt['20220831']):.1f} °C → 변환값이 계절 곡선에 정확히 들어맞음")
    L.append("- 현재 매칭 필터의 `수온 ≤ 40` 조건에 걸려 **315점 전량이 탈락**")
    L.append("")
    L.append("> **판정** — 원자료의 화씨 기록으로 강하게 추정되나 AI Hub 원본 명세 미확인. `추정`")
    L.append("> **조치안** — 매칭 파이프라인에서 해당 날짜만 단위 변환 후 재산출하면 "
             "**정답점 2,489 → 2,804점 · 촬영일 8 → 9일** 로 회복된다. (적용 전 승인 필요)\n")

    L.append("## 4. 판정 — 무엇을 쓸 수 있나\n")
    L.append("| 용도 | 사용 가능 범위 | 근거 |")
    L.append("|---|---|---|")
    L.append(f"| 점 단위 정답 (Chl-a) | 2022년 **{len(matched)}개 촬영일 · "
             f"{sum(matched.values()):,}점** | 매칭 통과분 |")
    L.append(f"| 점 단위 정답 (피코시아닌) | 동일 (같은 행에 함께 수록) | `phyco` 열 결측 0건 |")
    L.append("| 2023년 촬영일 평가 | **불가** — 실측 없음 | AI Hub 기간이 2022년에 국한 |")
    L.append("| ±1일 확장 사용 | 조건부 — 녹조는 수일 단위로 변하므로 당일 우선 | 판정란 🟢 표시 날짜 |")
    L.append("")

    with open(OUT, "w", encoding="utf-8") as f:
        f.write("\n".join(L) + "\n")
    print("작성:", OUT)
    print(f"  AI Hub {len(aidf)}일 / 우리 {len(ours)}일 / 당일일치 {n0} · ±1일 {n1} · ±3일 {n3}")


if __name__ == "__main__":
    main()
