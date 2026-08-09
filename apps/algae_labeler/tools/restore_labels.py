# -*- coding: utf-8 -*-
"""팀이 만들어 둔 라벨을 라벨링 앱이 읽는 자리로 되돌린다 + 그때 쓴 임계값을 역산한다.

    python tools/restore_labels.py            # 복원 + 임계 역산
    python tools/restore_labels.py --dry      # 뭘 할지만 보여주고 실행 안 함

왜 임계값을 역산하나
--------------------
앱은 저장할 때 **`edit`(사람이 칠한 것) + 그 촬영일 임계값** 을 합쳐 `label` 을 만든다.
공유받은 zip 에는 `label.npy` 와 `edit.npy` 만 있고 **임계값이 담긴 `_meta.json` 이 없다.**
임계값을 모르는 채로 다시 열면 앱이 새 기본값(그 날 p90)으로 자동판정을 다시 그리므로,
저장하는 순간 **기존 라벨이 다른 것으로 덮인다.**

그래서 저장된 label 을 가장 잘 재현하는 임계값을 찾아 `_meta.json` 에 써 둔다.

    edit==0 & valid 인 화소에서는  label == algae_rule.algae_mask(NDCI, region, t)
    → 이 등식이 가장 잘 맞는 t 를 고른다.

폴더 이름 규칙 (공유 zip)
-------------------------
    원본_20260805/2022/0812/IMG_0082_label.npy   → 20220812
    수정_팀원B/20920/IMG_0004_label.npy          → 20220920   ('2' + '0920')
    수정_팀원B/30904/...                          → 20230904   ('3' + '0904')
"""
import argparse
import json
import os
import re
import shutil
import sys

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import algae_rule                                  # noqa: E402

PROJ = os.path.dirname(os.path.dirname(os.path.dirname(HERE)))
SRC = os.path.join(PROJ, "data", "04_labels")
DST = os.path.join(PROJ, "data", "02_interim")

# 임계 후보 — NDCI 는 -1~1 이고 실측 p90 이 -0.05~+0.15 범위에 있다.
CANDIDATES = np.round(np.arange(-0.30, 0.451, 0.01), 3)
PROBE_FRAMES = 5          # 촬영일당 임계 역산에 쓸 프레임 수 (많을수록 느리다)


def folder_to_date(root_name, rel):
    """공유 zip 의 폴더 이름 → 촬영일 8자리.

    실제로 들어온 형태 (사람마다 다르다):
        2022/0812             → 20220812   (원본 배포본: 연도/월일 2단계)
        20220831              → 20220831   (그대로)
        20220920_label        → 20220920   (뒤에 접미사가 붙은 것)
        20920 / 30904         → 20220920 / 20230904   ('연도 끝자리 + 월일')
    """
    parts = [p for p in rel.replace("\\", "/").split("/") if p and p != "."]
    if not parts:
        return None
    if len(parts) == 2 and len(parts[0]) == 4 and parts[0].isdigit():   # 2022/0812
        return parts[0] + parts[1]
    name = parts[-1]
    m = re.search(r"(20[12]\d[01]\d[0-3]\d)", name)     # 20220920_label 등
    if m:
        return m.group(1)
    if len(name) == 5 and name.isdigit():               # 20920 / 30904
        return "202" + name[0] + name[1:]
    return None


def collect():
    """{촬영일: [(label경로, edit경로, 프레임id), ...]} — 뒤에 온 것이 앞을 덮는다(수정본 우선)."""
    found = {}
    for root_name in sorted(os.listdir(SRC)) if os.path.isdir(SRC) else []:
        base = os.path.join(SRC, root_name)
        if not os.path.isdir(base):
            continue
        for dp, _, fs in os.walk(base):
            labs = sorted(f for f in fs if f.endswith("_label.npy"))
            if not labs:
                continue
            date = folder_to_date(root_name, os.path.relpath(dp, base))
            if not date:
                print(f"  [건너뜀] 촬영일을 못 읽었다: {dp}")
                continue
            for f in labs:
                fid = f[:-len("_label.npy")]          # IMG_0082
                e = os.path.join(dp, fid + "_edit.npy")
                found.setdefault(date, {})[fid] = (
                    os.path.join(dp, f), e if os.path.exists(e) else None)
    return found


def _ndci(x):
    r, re_ = x[2], x[3]
    den = re_ + r
    out = np.zeros_like(den, np.float32)
    m = np.abs(den) > 1e-9
    out[m] = (re_[m] - r[m]) / den[m]
    return np.clip(out, -1.0, 1.0)


def recover_threshold(date, items):
    """저장된 label 을 가장 잘 재현하는 임계값. 전처리 프레임이 없으면 None."""
    ddir = os.path.join(DST, date)
    probes = []
    for fid, (lp, ep) in sorted(items.items()):
        xp = os.path.join(ddir, fid + "_x.npy")
        vp = os.path.join(ddir, fid + "_valid.npy")
        if os.path.exists(xp) and os.path.exists(vp):
            probes.append((fid, lp, ep, xp, vp))
        if len(probes) >= PROBE_FRAMES:
            break
    if not probes:
        return None, 0

    best_t, best_score = None, -1.0
    scores = np.zeros(len(CANDIDATES))
    for fid, lp, ep, xp, vp in probes:
        x = np.load(xp).astype(np.float32)
        valid = np.load(vp).astype(bool)
        label = np.load(lp)
        edit = np.load(ep).astype(np.uint8) if ep else np.zeros(valid.shape, np.uint8)
        ndci = _ndci(x)
        region = (edit != 1) & valid
        cmp_at = (edit == 0) & valid                 # 자동판정이 그대로 남은 화소만 비교
        if cmp_at.sum() < 1000:
            continue
        truth = label[cmp_at] == 1
        for i, t in enumerate(CANDIDATES):
            pred = algae_rule.algae_mask(ndci, region, float(t))[cmp_at]
            scores[i] += float((pred == truth).mean())
    if scores.max() <= 0:
        return None, len(probes)
    best_t = float(CANDIDATES[int(scores.argmax())])
    best_score = float(scores.max() / max(len(probes), 1))
    return (best_t, best_score), len(probes)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry", action="store_true", help="실행하지 않고 계획만 출력")
    ap.add_argument("--no-threshold", action="store_true", help="임계 역산 건너뛰기(빠름)")
    a = ap.parse_args()

    found = collect()
    if not found:
        print(f"!! 라벨을 못 찾았다: {SRC}")
        return

    print(f"{'촬영일':<10}{'라벨':>6}{'전처리':>8}{'복사':>6}   임계 역산")
    print("-" * 64)
    total_copied = 0
    for date in sorted(found):
        items = found[date]
        ddir = os.path.join(DST, date)
        pre = (len([f for f in os.listdir(ddir) if f.endswith("_x.npy")])
               if os.path.isdir(ddir) else 0)

        copied = 0
        if not a.dry and pre:
            os.makedirs(ddir, exist_ok=True)
            for fid, (lp, ep) in items.items():
                if not os.path.exists(os.path.join(ddir, fid + "_x.npy")):
                    continue                          # 전처리 안 된 프레임은 건너뛴다
                shutil.copy2(lp, os.path.join(ddir, fid + "_label.npy"))
                if ep:
                    shutil.copy2(ep, os.path.join(ddir, fid + "_edit.npy"))
                copied += 1
        total_copied += copied

        note = "전처리 먼저" if not pre else ("(dry)" if a.dry else "")
        if pre and not a.dry and not a.no_threshold:
            got, n = recover_threshold(date, items)
            if got:
                t, acc = got
                note = f"t={t:+.3f}  일치 {acc*100:.1f}%  (프레임 {n}장)"
                mp = os.path.join(ddir, "_meta.json")
                meta = json.load(open(mp, encoding="utf-8")) if os.path.exists(mp) else {}
                meta.setdefault("brush", {})["threshold"] = t
                meta["threshold_recovered"] = {"value": t, "agreement": round(acc, 4),
                                               "probe_frames": n}
                json.dump(meta, open(mp, "w", encoding="utf-8"),
                          ensure_ascii=False, indent=2)
            else:
                note = "역산 실패 (비교할 화소 부족)"
        print(f"{date:<10}{len(items):>6}{pre:>8}{copied:>6}   {note}")

    print("-" * 64)
    print(f"복사한 프레임 {total_copied}장 → {DST}")
    if a.dry:
        print("(--dry 였다. 실제로는 아무것도 쓰지 않았다)")


if __name__ == "__main__":
    main()
