# -*- coding: utf-8 -*-
"""dataset/ 실측 통계 → dataset/README.md (Hugging Face 데이터셋 카드).

    python v1/tools/make_dataset_card.py

라벨이 바뀌면 녹조 비율도 바뀐다. 카드를 손으로 고치면 반드시 어긋나므로
데이터에서 직접 뽑아 쓴다.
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

```python
from huggingface_hub import snapshot_download

train = snapshot_download("{repo}", repo_type="dataset")                      # main = 학습용
old   = snapshot_download("{repo}", repo_type="dataset", revision="{legacy}") # 예전 라벨
```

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


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", default="./dataset")
    ap.add_argument("--repo", default="Haejyn/kwater-drone-multispectral-chla-mapping")
    ap.add_argument("--legacy", default="legacy-v1")
    a = ap.parse_args()

    man_p = os.path.join(a.data, "_relabel_manifest.json")
    man = json.load(open(man_p, encoding="utf-8")) if os.path.exists(man_p) else {}
    touched = set(man.get("dates", {}))

    rows, threshes = [], set()
    for d in sorted(x for x in os.listdir(a.data) if x.isdigit() and len(x) == 8):
        labs = sorted(glob.glob(os.path.join(a.data, d, "IMG_*_label.npy")))
        if not labs:
            continue
        mp = os.path.join(a.data, d, "_meta.json")
        if os.path.exists(mp):
            t = json.load(open(mp, encoding="utf-8")).get("brush", {}).get("threshold")
            if t is not None:
                threshes.add(round(float(t), 4))
        yes = ig = px = 0
        for p in labs:
            l = np.load(p)
            yes += int((l == 1).sum()); ig += int((l == 255).sum()); px += l.size
        rows.append((d, len(labs), 100.0 * yes / max(px - ig, 1), 100.0 * ig / px,
                     len(man.get("dates", {}).get(d, {}).get("captures", []))))
        print(f"  {d}: {len(labs):4d}캡처 녹조 {rows[-1][2]:5.2f}% 제외 {rows[-1][3]:4.1f}%")

    if len(threshes) != 1:
        print(f"\n[!] 임계값이 하나가 아니다: {sorted(threshes)} — 카드를 쓰기 전에 통일할 것")
        return
    thresh = f"{next(iter(threshes)):+.2f}".replace("+", "+")

    body = ["| 촬영일 | 캡처 | 녹조 비율 | 학습제외 | 재라벨 수정 |",
            "|---|---:|---:|---:|---:|"]
    for d, n, y, g, fixed in rows:
        body.append(f"| `{d}` | {n} | {y:.2f}% | {g:.1f}% | "
                    f"{str(fixed) + '캡처' if fixed else '—'} |")
    tot = sum(r[1] for r in rows)
    body.append(f"| **합계** | **{tot}** | | | **{sum(r[4] for r in rows)}캡처** |")

    txt = (HEAD.format(repo=a.repo, legacy=a.legacy, thresh=thresh)
           + "\n".join(body) + "\n" + FOOT)
    out = os.path.join(a.data, "README.md")
    open(out, "w", encoding="utf-8").write(txt)
    print(f"\n{len(rows)}개 촬영일 · {tot}캡처 · 임계 {thresh} · 재라벨 {len(touched)}일")
    print(f"→ {out}")


if __name__ == "__main__":
    main()
