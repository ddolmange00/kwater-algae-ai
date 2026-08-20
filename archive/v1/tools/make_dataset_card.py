# -*- coding: utf-8 -*-
"""실측 통계 → dataset/README.md (Hugging Face 데이터셋 카드).

    python v1/tools/make_dataset_card.py

repo 에는 22일이 다 올라가 있지만 로컬 dataset/ 에는 학습용만 남아 있을 수 있다.
그래서 dataset/ 과 dataset_archive/ 를 **둘 다** 훑어 카드에는 전부 적는다.
어느 촬영일이 어느 그룹인지는 `_label_provenance.json` 이 정한다.

라벨이 바뀌면 녹조 비율도 바뀐다. 카드를 손으로 고치면 반드시 어긋나므로 데이터에서 뽑는다.
"""
import argparse
import glob
import json
import os
import sys

import numpy as np

try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:
    pass

HEAD = """---
license: cc-by-nc-4.0
task_categories:
  - image-segmentation
tags:
  - remote-sensing
  - multispectral
  - water-quality
  - drone
---

# K-water 드론 다중분광 녹조 데이터셋

대청호 회남수역을 MicaSense RedEdge-M(5밴드)으로 촬영한 드론 영상과, 수면 녹조
여부를 사람이 검수한 이진 라벨이다.

## 리비전 — 어느 것을 쓸지

| 리비전 | 내용 | 용도 |
|---|---|---|
| `main` | **재라벨링 반영본.** 학습은 이걸 쓴다. | 학습 · 평가 |
| `{legacy}` | 재라벨링 **이전** 라벨. 파일 그대로 박제. | 보존 · 비교 |

`{legacy}` 는 지우지 않고 남겨둔 예전 상태다. 학습에는 넣지 않는다.

## ★ 학습에 쓰는 촬영일은 일부다

`main` 에는 {n_all}일 {c_all:,}캡처가 전부 들어 있지만, **라벨 이력이 다르다.**
`_label_provenance.json` 이 이를 그룹으로 나누고, `training.use_groups` 가 학습 대상을 정한다.

{group_table}

기본값은 `use_groups = {use_groups}` 다 — 팀원이 **전 캡처를 열어본** 촬영일만 쓴다.
수정되지 않은 캡처도 "검수 통과"다: 팀원A 매니페스트는 `labeled 170 / included 64 /
unchanged 106` 처럼 **본 개수와 고친 개수를 따로** 적는다.

```python
from huggingface_hub import snapshot_download
import json, os

# ① 메타만 받아서 어느 촬영일이 필요한지 읽는다
root = snapshot_download("{repo}", repo_type="dataset", allow_patterns=["*.json", "*.md"])
prov = json.load(open(os.path.join(root, "_label_provenance.json"), encoding="utf-8"))
dates = sorted(d for g in prov["training"]["use_groups"] for d in prov["groups"][g]["dates"])

# ② 그 촬영일만 받는다 ({c_use:,}캡처 · 약 {gb_use:.1f} GiB)
path = snapshot_download("{repo}", repo_type="dataset",
                         allow_patterns=[f"{{d}}/*" for d in dates] + ["*.json", "*.md"])
```

저장소의 `v1/tools/fetch_dataset.py` 가 이 두 단계를 그대로 한다.

## 파일 구성

`<촬영일>/IMG_<번호>_<종류>.npy` — 캡처 하나당 4개 파일이 짝을 이룬다.

| 종류 | dtype · shape | 내용 |
|---|---|---|
| `x` | float16 (5, 880, 1200) | 반사율. 밴드 순서 **Blue, Green, Red, RedEdge, NIR** |
| `valid` | bool (880, 1200) | 5밴드 정합 후 전부 유효한 화소 |
| `edit` | uint8 (880, 1200) | 사람 붓질. 0=자동 · 1=녹조없음 · 2=녹조있음 · 3=학습제외 |
| `label` | uint8 (880, 1200) | **정답.** 0=없음 · 1=있음 · 255=학습제외 |

`_meta.json` 은 촬영일마다 1개이고, 그날 라벨을 만든 임계값이 `brush.threshold` 에 있다.

## 라벨 규칙

```
NDCI = (RedEdge - Red) / (RedEdge + Red)

label = (NDCI > {thresh})      # 자동 초안
label[edit == 1] = 0           # 사람이 '녹조 없음'
label[edit == 2] = 1           # 사람이 '녹조 있음'
label[edit == 3] = 255         # 학습에서 제외
label[~valid]    = 255
```

임계값은 **전 촬영일 {thresh} 로 통일**돼 있다. 라벨은 `(x, edit, 임계값)` 만으로
결정되므로 원본 TIFF 없이 언제든 다시 만들 수 있다 — 임계값을 바꿔 실험하려면
`edit.npy` 만 있으면 된다.

**255(학습제외)는 손실 계산에서 반드시 빼야 한다.** 그냥 0으로 두면 구름·그림자·
프레임 가장자리를 '녹조 없음'으로 배우게 된다.

## 촬영일별

녹조 비율은 **255를 뺀 학습대상 화소 기준**이다.

"""

FOOT = """
> 한 촬영일 안의 프레임은 70~80%가 겹친다. 그래서 학습·검증·평가는 **촬영일 단위로**
> 갈라야 한다. 캡처 단위로 섞으면 같은 수면이 양쪽에 들어가 성능이 부풀려진다.

## 출처

K-water 대청호 회남수역 드론 관측. 라벨은 팀에서 직접 검수했다.
"""

LABEL = {"reviewed": "재검수", "new_unreviewed": "신규", "not_reviewed": "미검수"}


def scan(root):
    """<root>/<날짜>/ 를 훑어 (캡처수, 녹조%, 제외%, 임계값) 를 낸다."""
    out, ths = {}, set()
    if not os.path.isdir(root):
        return out, ths
    for d in sorted(x for x in os.listdir(root) if x.isdigit() and len(x) == 8):
        labs = sorted(glob.glob(os.path.join(root, d, "IMG_*_label.npy")))
        if not labs:
            continue
        mp = os.path.join(root, d, "_meta.json")
        if os.path.exists(mp):
            t = json.load(open(mp, encoding="utf-8")).get("brush", {}).get("threshold")
            if t is not None:
                ths.add(round(float(t), 4))
        yes = ig = px = 0
        for p in labs:
            l = np.load(p)
            yes += int((l == 1).sum()); ig += int((l == 255).sum()); px += l.size
        out[d] = (len(labs), 100.0 * yes / max(px - ig, 1), 100.0 * ig / px)
        print(f"  {d}: {len(labs):4d}캡처 녹조 {out[d][1]:5.2f}% 제외 {out[d][2]:4.1f}%")
    return out, ths


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", default="./dataset")
    ap.add_argument("--archive", default="./dataset_archive")
    ap.add_argument("--repo", default="Haejyn/kwater-drone-multispectral-chla-mapping")
    ap.add_argument("--legacy", default="legacy-v1")
    a = ap.parse_args()

    prov = json.load(open(os.path.join(a.data, "_label_provenance.json"), encoding="utf-8"))
    man_p = os.path.join(a.data, "_relabel_manifest.json")
    man = json.load(open(man_p, encoding="utf-8")) if os.path.exists(man_p) else {}

    print("=== dataset/ ===")
    s1, t1 = scan(a.data)
    print("=== dataset_archive/ ===")
    s2, t2 = scan(a.archive)
    stat = {**s2, **s1}
    threshes = t1 | t2
    if len(threshes) != 1:
        print(f"\n[!] 임계값이 하나가 아니다: {sorted(threshes)} — 통일 후 다시 실행할 것")
        return
    thresh = "%+.2f" % next(iter(threshes))

    grp_of = {d: g for g, v in prov["groups"].items() for d in v["dates"]}
    use = prov["training"]["use_groups"]
    val, test = prov["training"]["val"], prov["training"]["test"]

    gt = ["| 그룹 | 촬영일 | 캡처 | 학습 | 설명 |", "|---|---:|---:|:---:|---|"]
    for g, v in prov["groups"].items():
        gt.append(f"| `{g}` | {len(v['dates'])} | {v['captures']:,} | "
                  f"{'**쓴다**' if g in use else '안 쓴다' } | {v['desc']} |")
    c_use = sum(prov["groups"][g]["captures"] for g in use)
    c_all = sum(v["captures"] for v in prov["groups"].values())
    n_all = sum(len(v["dates"]) for v in prov["groups"].values())

    body = ["| 촬영일 | 이력 | 캡처 | 녹조 비율 | 학습제외 | 분할 | 재검수 수정 |",
            "|---|:---:|---:|---:|---:|:---:|---:|"]
    for d in sorted(stat):
        n, y, ig = stat[d]
        g = grp_of.get(d, "?")
        sp = "val" if d in val else "test" if d in test else ("train" if g in use else "—")
        fx = len(man.get("dates", {}).get(d, {}).get("captures", []))
        body.append(f"| `{d}` | {LABEL.get(g, g)} | {n} | {y:.2f}% | {ig:.1f}% | "
                    f"{sp} | {str(fx) + '개' if fx else '—'} |")
    body.append(f"| **합계** | | **{sum(v[0] for v in stat.values())}** | | | | "
                f"**{sum(v['updated'] for v in man.get('dates', {}).values())}개** |")

    txt = (HEAD.format(repo=a.repo, legacy=a.legacy, thresh=thresh,
                       group_table="\n".join(gt), use_groups=use,
                       n_all=n_all, c_all=c_all, c_use=c_use, gb_use=c_use * 13.1 / 1024)
           + "\n".join(body) + "\n" + FOOT)
    out = os.path.join(a.data, "README.md")
    open(out, "w", encoding="utf-8").write(txt)
    print(f"\n{len(stat)}개 촬영일 · {sum(v[0] for v in stat.values())}캡처 · 임계 {thresh}")
    print(f"학습 대상 그룹 {use} → {c_use:,}캡처")
    print(f"→ {out}")


if __name__ == "__main__":
    main()
