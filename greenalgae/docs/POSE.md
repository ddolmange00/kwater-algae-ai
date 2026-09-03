# ② 자세 — 6dof SfM

`v1/tools/` → `v3/pose/` → `greenalgae/pose/` 로 **그대로** 옮겨 왔습니다. 알고리즘은 바뀌지 않았습니다.

```bash
cd greenalgae/pose
python sfm.py 20230831 --raw ../../data/raw_kwater/daecheong_hoenam_2022 --out ../../sfm
```

`sfm/<날짜>/poses.npz` 에 `R`(3x3) · `C`(UTM 52N 절대) · `idx` · `X`(3D 점) 를 남깁니다.
그 규약을 `greenalgae/pose/load.py` 가 읽습니다.

| 파일 | 역할 |
|---|---|
| `sfm.py` | 트랙 → 초기 자세 → 번들조정 → 정사보정 렌더 |
| `mosaic.py` | 프레임 메타 · 카메라 모델 · UTM · 호모그래피 모자이크 (sfm.py 가 가져다 씀) |

> `mosaic.py` 의 프레임 메타·카메라 모델은 `greenalgae/capture.py` 로도 흡수돼 있습니다 (식 동일).
> 합성 쪽은 `capture.py` 를, 자세 솔버는 자기 `mosaic.py` 를 씁니다 — 솔버를 건드리지
> 않으려고 일부러 갈라 뒀습니다.

## 왜 ODM(Docker) 을 안 쓰나

map-tool 은 이 자리에서 ODM 을 돌립니다. 우리는 이미 푼 자세가 있어 필요 없습니다.
map-tool 쪽 자체 solver 는 ODM 대조 66.7 m 로 미완성입니다 (그쪽 `docs/Docker제거_계획.md`).

## 한계

선회 중 크게 기운 프레임까지 풀어 줍니다 (20230831 최대 65.5°). ODM 은 그런 프레임을
아예 못 풀어서 map-tool 에는 기울기 게이트가 없는데, 우리는 필요합니다 —
거르는 규칙은 `greenalgae/compose/select.py` 에 있습니다.
