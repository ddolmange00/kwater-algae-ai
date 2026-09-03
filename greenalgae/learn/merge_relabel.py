# -*- coding: utf-8 -*-
"""팀원 재라벨링 zip → dataset/ 의 edit.npy 갱신 + 임계값 통일 재라벨.

    python greenalgae/learn/merge_relabel.py "C:/.../녹조_재라벨링_팀원A.zip" \
                                     "C:/.../22,23년도 라벨링 수정 팀원B.zip"
    python greenalgae/learn/merge_relabel.py <zip> ... --apply        # 실제로 쓴다

기본은 시험실행이다. --apply 없이는 아무것도 건드리지 않는다.

받는 것은 edit.npy 뿐이다. 팀원들이 같이 보낸 label.npy 는 각자 다른 임계값
(0.01 / 0.04 / 0.1 / 0.4 / -0.1 ...)으로 만들어져 있어 그대로 쓰면 데이터셋이
섞인다. 라벨은 (x, edit, 임계값)만으로 결정되므로 edit 만 받고 -0.03 으로 다시 만든다.

★ 날짜는 폴더명이 아니라 _meta.json 의 "date" 를 믿는다.
  팀원B zip 은 폴더명 앞 "202" 세 글자가 잘려 있고(20920 = 20220920),
  그 중 "30904" 는 20230904 가 아니라 **20230914** 다. 두 날짜는 같은 지역을
  열흘 간격으로 찍은 거라 장면이 닮아, 폴더명만 믿고 합치면 티 없이 오염된다.
  그래서 아래 육지겹침 검사로 날짜가 맞는지 화소 단위로 한 번 더 확인한다.
"""
import argparse
import io
import json
import os
import re
import shutil
import sys
import zipfile
from collections import defaultdict

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from relabel import relabel_capture  # noqa: E402

try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:
    pass

ENTRY = re.compile(r"(?:^|/)([^/]+)/IMG_(\d+)_edit\.npy$")
SAMPLE = 8            # 날짜당 육지겹침 표본 수


def iter_members(path):
    """zip(중첩 포함) → (폴더명, cid, edit바이트, 폴더별 _meta.json) 스트림."""
    z = zipfile.ZipFile(path)
    inners = [n for n in z.namelist() if n.lower().endswith(".zip")]
    sources = [(None, z)] + [(n, zipfile.ZipFile(io.BytesIO(z.read(n)))) for n in inners]
    for tag, zf in sources:
        metas = {}
        for n in zf.namelist():
            if n.endswith("_meta.json"):
                folder = n.replace("\\", "/").rsplit("/", 1)[0]
                try:
                    metas[folder] = json.loads(zf.read(n))
                except Exception:
                    pass
        for n in zf.namelist():
            m = ENTRY.search(n.replace("\\", "/"))
            if not m:
                continue
            folder, cid = m.group(1), m.group(2)
            yield folder, cid, zf.read(n), metas.get(folder, {})


def resolve_date(folder, meta, data_root):
    """폴더명 대신 메타의 date 를 우선한다. 없으면 폴더명이 날짜꼴인지 본다."""
    d = str(meta.get("date") or "")
    if re.fullmatch(r"\d{8}", d):
        return d, "meta"
    if re.fullmatch(r"\d{8}", folder):
        return folder, "폴더명"
    if re.fullmatch(r"\d{5}", folder):                      # 20920 → 202+20920
        cand = "202" + folder
        if os.path.isdir(os.path.join(data_root, cand)):
            return cand, "폴더명복원"
    return None, "불명"


def alt_dates(folder, date, data_root):
    """폴더명이 메타의 date 와 다른 날짜를 가리키는가 — 진짜 위험은 여기뿐이다.

    팀원B zip 은 폴더명 앞 "202" 가 잘려 있다. 다섯 폴더는 복원하면 메타와 같은
    날짜가 나오지만 "30904" 만 20230904 를 가리키고 메타는 20230914 라 한다.
    이럴 때만 화소로 승부를 본다.
    """
    out = []
    for c in ({folder, "202" + folder} if re.fullmatch(r"\d{5}|\d{8}", folder) else ()):
        if re.fullmatch(r"\d{8}", c) and c != date and os.path.isdir(os.path.join(data_root, c)):
            out.append(c)
    return out


def land_mask(x):
    """NDWI <= 0 → 육지. eval_all.land_of 와 같은 정의."""
    g, nir = x[1].astype(np.float32), x[4].astype(np.float32)
    ndwi = np.where(np.abs(g + nir) > 1e-9, (g - nir) / (g + nir), 0.0)
    return ndwi <= 0.0


def land_iou(data_root, date, cid, edit):
    """IoU( 사람이 '녹조 아님'으로 칠한 곳 , 그 날짜 그 캡처의 육지 ).

    절대값으로 판정하면 안 된다. 수면만 찍힌 날은 팀원이 화면 대부분을 '녹조 아님'
    으로 칠하므로 육지와 겹칠 것이 애초에 없어 0.3 도 나온다(20220916). 오직
    같은 캡처를 **다른 날짜의 x 와** 비교했을 때의 대소로만 쓴다.
    """
    p = os.path.join(data_root, date, f"IMG_{cid}_x.npy")
    if not os.path.exists(p):
        return None
    brush = edit == 1
    if brush.sum() < 5000:
        return None
    land = land_mask(np.load(p))
    union = float((brush | land).sum())
    return float((brush & land).sum()) / union if union else None


def mean_iou(data_root, date, items, cids):
    vals = [v for v in (land_iou(data_root, date, c, items[c]) for c in cids) if v is not None]
    return float(np.mean(vals)) if vals else float("nan")


def main():
    ap = argparse.ArgumentParser(description="재라벨링 zip 병합 + -0.03 통일 재라벨")
    ap.add_argument("zips", nargs="+", help="팀원 재라벨링 zip 경로")
    ap.add_argument("--data", default="./dataset", help="dataset 루트")
    ap.add_argument("--legacy", default="./dataset_legacy_labels",
                    help="덮어쓰기 전 기존 edit/label 을 보관할 곳")
    ap.add_argument("--thresh", type=float, default=-0.03, help="통일 임계값")
    ap.add_argument("--apply", action="store_true", help="실제로 파일을 쓴다")
    a = ap.parse_args()

    # ── 1. 수집 ────────────────────────────────────────────────────────────
    incoming = defaultdict(dict)     # date -> {cid: edit}
    origin, unknown, skipped = {}, [], []
    for zp in a.zips:
        src = os.path.basename(zp)
        for folder, cid, blob, meta in iter_members(zp):
            date, how = resolve_date(folder, meta, a.data)
            if not date:
                unknown.append((src, folder, cid))
                continue
            if not os.path.exists(os.path.join(a.data, date, f"IMG_{cid}_x.npy")):
                skipped.append((date, cid))       # 우리가 안 가진 캡처
                continue
            incoming[date][cid] = np.load(io.BytesIO(blob)).astype(np.uint8)
            origin[date] = (src, folder, how)

    if not incoming:
        ap.error("가져올 edit.npy 가 없다")

    # ── 2. 날짜 확인 (육지겹침) ────────────────────────────────────────────
    print("=== 날짜 확인 · 변경량 ===")
    print(f"{'날짜':>10s} {'캡처':>5s} {'출처폴더':>10s} {'판정':>10s} "
          f"{'변경':>5s} {'동일':>5s}  대조")
    suspect, plan = [], {}
    for date in sorted(incoming):
        src, folder, how = origin[date]
        items = sorted(incoming[date])
        chg = [c for c in items
               if not np.array_equal(incoming[date][c],
                                     np.load(os.path.join(a.data, date, f"IMG_{c}_edit.npy")))]
        plan[date] = chg

        note = "폴더명 일치"
        alts = alt_dates(folder, date, a.data)
        if alts:
            # 폴더명과 메타가 싸운다. 같은 edit 을 양쪽 날짜의 x 에 대보고 이긴 쪽을 쓴다.
            smp = items[:: max(1, len(items) // SAMPLE)][:SAMPLE]
            mine = mean_iou(a.data, date, incoming[date], smp)
            scores = [(mine, date)] + [(mean_iou(a.data, c, incoming[date], smp), c) for c in alts]
            best = max(scores, key=lambda t: (t[0] if t[0] == t[0] else -1))
            note = " ".join(f"{d}={v:.3f}" for v, d in scores)
            if best[1] != date:
                suspect.append(date)
                note += f"  -> {best[1]} 이 더 높다!"
        print(f"{date:>10s} {len(items):5d} {folder:>10s} {how:>10s} "
              f"{len(chg):5d} {len(items)-len(chg):5d}  {note}")

    if unknown:
        print(f"\n[!] 날짜 불명 {len(unknown)}건: {unknown[:5]}")
    if skipped:
        print(f"\n[*] 우리 dataset 에 없어 건너뜀 {len(skipped)}건: "
              f"{sorted(set(f'{d}/IMG_{c}' for d, c in skipped))}")
    if suspect:
        print(f"\n[!] 폴더명 쪽이 더 잘 맞는 날: {suspect} — 확인 전에는 --apply 금지")

    total = sum(len(v) for v in plan.values())
    print(f"\n갱신 대상 edit: {total}캡처 / 받은 {sum(len(v) for v in incoming.values())}캡처")
    if not a.apply:
        print("\n[시험실행] 아무것도 쓰지 않았다. 실제 반영하려면 --apply")
        return
    if suspect:
        print("\n[중단] 날짜 의심 건이 있어 쓰지 않는다.")
        return

    # ── 3. 기존 edit/label 보관 후 덮어쓰기 ────────────────────────────────
    kept = 0
    for date, cids in plan.items():
        ld = os.path.join(a.legacy, date)
        os.makedirs(ld, exist_ok=True)
        for cid in cids:
            st = os.path.join(a.data, date, f"IMG_{cid}_")
            for kind in ("edit", "label"):
                src_p = st + kind + ".npy"
                dst_p = os.path.join(ld, f"IMG_{cid}_{kind}.npy")
                if os.path.exists(src_p) and not os.path.exists(dst_p):
                    shutil.copy2(src_p, dst_p)
                    kept += 1
            np.save(st + "edit.npy", incoming[date][cid])
    print(f"기존 edit/label {kept}파일 보관 → {a.legacy}")

    # ── 4. 해당 날짜 전체 재라벨 (임계값 통일) ─────────────────────────────
    print(f"\n=== -0.03 재라벨 ===")
    for date in sorted(plan):
        d = os.path.join(a.data, date)
        mp = os.path.join(d, "_meta.json")
        meta = json.load(open(mp, encoding="utf-8")) if os.path.exists(mp) else {}
        meta.setdefault("brush", {})["threshold"] = round(float(a.thresh), 4)
        json.dump(meta, open(mp, "w", encoding="utf-8"), ensure_ascii=False, indent=2)
        yes = ig = px = 0
        xs = sorted(f for f in os.listdir(d) if f.endswith("_x.npy"))
        for f in xs:
            lb, _ = relabel_capture(os.path.join(d, f), a.thresh)
            yes += int((lb == 1).sum()); ig += int((lb == 255).sum()); px += lb.size
        print(f"  {date}: {len(xs)}캡처 → 녹조 {100.0*yes/max(px-ig,1):5.2f}% "
              f"· 제외 {100.0*ig/px:4.1f}%")

    # ── 5. 매니페스트 ──────────────────────────────────────────────────────
    man = {
        "threshold": a.thresh,
        "sources": [os.path.basename(z) for z in a.zips],
        "legacy_dir": a.legacy,
        "skipped_not_in_dataset": sorted(f"{d}/IMG_{c}" for d, c in skipped),
        "dates": {d: {"received": len(incoming[d]), "updated": len(plan[d]),
                      "captures": sorted(plan[d]), "source_zip": origin[d][0],
                      "source_folder": origin[d][1]} for d in sorted(plan)},
    }
    mp = os.path.join(a.data, "_relabel_manifest.json")
    json.dump(man, open(mp, "w", encoding="utf-8"), ensure_ascii=False, indent=2)
    print(f"\n매니페스트 → {mp}")


if __name__ == "__main__":
    main()
