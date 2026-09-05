# real-real-check-final-version — final 위에 무엇을 바꿨나 (2026-09-05)

> 기준: 팀원 `final` **7b61991** (2026-09-05 · HAEJUN 커밋 21개까지).
> 이 브랜치 = `final` + ①검수 수정 + ②`alert/denominator-and-card-trim-20260905`(kappa) 병합.
> `final`·alert 브랜치 자체는 손대지 않았다. 검수 절차·근거는 상위 저장소
> `문서/분석/녹조누리_final_전수검수_20260905.md`.

## 커밋 순서

| 커밋 | 무엇 |
|---|---|
| 60403e1 | fix(preprocess) float16 범위를 넘은 반사율이 조용히 +inf 로 저장되던 것 |
| 2b47f1a | fix(preprocess) 다시 구울 때 사람이 정한 임계값(`_meta.json` brush.threshold)을 지우지 않는다 |
| d236042 | fix(label) 깨진 캡처 하나(NaN)가 JSON 에 실려 라벨링 화면이 통째로 죽던 것 — 서버 `_json` 이 NaN 을 null 로 |
| fe51fde | audit(final) 아래 「검수 수정」 전부 |
| 73168c1 | merge `team/alert/denominator-and-card-trim-20260905` (충돌 없음) |
| cd0a9f2 | docs(scum) 삭제 사실 반영 |

## 검수 수정 (fe51fde) — 왜 · 무엇

### 실행하면 죽던 것

| 파일 | 증상 | 처리 |
|---|---|---|
| `greenalgae/scum/apply.py` | 팀원이 `detect.find` 서명을 `(algae, red, green, ndci)` 로 바꿨는데 옛 인자(`prob=`·`lake=`)로 불러 **TypeError**. 게다가 새 규칙에선 스컴이 늘 AI 판정 안이라 `overlay` 가 채울 곳이 없다(no-op) | **삭제** — 옛 규칙(판정에 심기) 전용 |
| `greenalgae/scum/excludes.py` | apply 전용(심은 스컴의 날짜별 제외) | **삭제** |
| `greenalgae/scum/delta.py` | apply 를 불러서 **물 마스크 편집기 저장(`mask.py --load`)이 죽었다** | 색인과 같은 규칙(AI 녹조 ∩ 마스크 ∩ RedEdge/Green ≥ 0.15)으로 재작성. 자기대조 20230904 14.70→14.70 ha = 색인 `scum.ha` 와 일치. `--white`·`--exg`·매트 열 제거 |
| `greenalgae/formula.py` | `'%s' % (a, b)` 자리 1개에 인자 2개(TypeError) + 옛 `find` 서명 | 수정. `_scum_variant` 실측 found 14.697 ha · filled 0 (새 규칙에선 두 판이 같아야 정상) |

### 화면에서 체감되던 것

| 파일 | 증상 | 처리 |
|---|---|---|
| `greenalgae/service/index/siteplan.py` | 설정 › 감시구역을 열면 **76~100 초** — `suggest` 가 후보 5곳마다 `summarize` 를 다시 불러 24일 ai.tif 를 144번 읽었다 | 짙음이상·심각 화소의 **좌표만** 촬영일별로 캐시(`_sparse`) + `suggest` 결과 메모. 첫 24 s → 이후 0 s. 값은 옛 계산과 동일(3일 대조) |
| `web/app/js/pages.js` 구역 묶기 슬라이더 | `ck.min \|\| 1`·`ck.k \|\| 1.3` — **0 이 사라진다**(min 0 → 1, k=0「안 묶음」→ 1.3 표시) | null 검사로 교체. 안내문의 「기본 1.3」도 실제값(1.0)으로 |

### 죽은 코드 제거

- JS: `stTiles`·`KC_ICON`(pages.js) · `usableMethods`(state.js) · `timeline`·`flightCard`·`horizonCard`·`bindCards`(trend.js) · `signed`·`valueHex`(util.js) · `wxWhy`(weather.js)
- Python: `trend._predict`(옛 예측구간) · `jobs.command` 의 `"restore"` 분기(KINDS 에 없음) · `rgbtiles.has_view` · `grade.hex_at`
- 미사용 import: build.py `prob_tif` · verify.py `BANDS` · sfm.py `json` · model.py `F` · label_gui.py `F_M` · maptool/reflect.py `sys`·지역 `cv2` · rgbtiles.py `math`
- 미사용 지역변수: sfm.py `f_px,cx,cy` · ortho.py `want_rgb` · siteplan.py `scale`·`a` · basemap.py `exc` · weather.py `e` · merge_relabel.py 자리 없는 f-string

### 문서 정합

- `README.md`: ⑤ 단계를 「수면 집적(판정은 안 고친다)」으로 · `apply.py` 명령 제거 · 검증 두 판 설명 갱신 · 이 브랜치에 없는 `archive/` 링크 5개를 링크 아닌 글로
- `web/README.md`: 없는 라우트 `/api/scum`·`/api/mask*` 8줄 제거, 실제 있는 `/api/overlay?kind=scum`·`/api/raw/*`·`/api/trend`·`/api/cluster` 추가 · 원클릭 단계에서 「스컴 후처리」 제거 · 「사람이 쓸 수 있는 곳」 갱신
- `docs/FINAL.md`: Leaflet CDN 항목 → 로컬 사본으로 바뀌었음을 표기
- `greenalgae/docs/SCUM.md` · `greenalgae/scum/__init__.py`: 옛 흰색 기준 서술 위에 「2026-09-05 기준 변경」 머리말
- `greenalgae/docs/MAPPING.md`: `archive/` 링크 → 글
- `web/api/server.py` 머리말: 오늘 추가된 라우트(`/api/trend`·`/api/preview`·`/api/compare/png`·`/api/siteplan.csv`·`/api/raw/check`·`/api/raw/prepare`·`/api/cluster`) 보충 · 스컴 화면 서술 정정
- `alert/rules.py:cluster_k` 주석 기본 1.3 → 1.0 · `clusters.py` 표의 기본값 화살표 1.0 으로

## alert 브랜치 병합 (73168c1) — kappa 의 2ce5f92 그대로

- 2·1단계 면적 비율의 분모를 **물 전체**로 통일(전에는 판정된 물 — 20220812 「판정된 물의 80.6 %」→ 5.1 %)
- 감시구역 기반 경보 3종(`site_severe`·`site_near`·`site_act`) 제거 — K-water 가 취수탑·감시지점을 운영 기준으로 안 쓰기로 함. 감시구역 화면·표는 그대로
- 경보 카드 문구를 지금 값만 (`title` 로 전문 · hover 시 펼침)

## 실행 환경에서 같이 한 것 (코드 아님)

- 색인 24일을 `python greenalgae/index.py --all` 로 다시 구웠다 — 이 브랜치 코드 형식(`scum{ha, algae_ha, share, png}` · 구역 `is_scum` · 묶음 번호)
- 병합 뒤 경보를 24일 다시 판정(`rules.run`)

## 검증

```
compileall greenalgae web tools packaging   통과
pyflakes                                    잔여 0 (재수출·프로브 제외)
node --check web/app/js/**                  통과
JS 호출 엔드포인트 77 ↔ 서버 라우트          전부 존재 · 안 불리는 라우트 0
GET 55개                                    전부 200
delta.py 자기대조 / formula._scum_variant   색인 값과 일치 (14.70 · 14.697 ha)
siteplan coverage 새↔옛 3일                 MATCH · /api/siteplan 75.6 s → 23.7 s → 0.0 s
브라우저 데스크톱·폰(375px)                  구역 번호·스컴 보라·경보 배지 · 한 기둥 · 가로 스크롤 없음
병합 뒤 경보 (20220812)                      「심각 4.4 ha · 물 70.7 ha 의 6.2 % · 판정 5.9 ha」
```

**미확인**: `formula.py` 를 끝까지 돌리려면 회남식 굽기(`out_mt`)가 필요해 이 PC 에서는 못 돌렸다. 이 브랜치 코드로 build·infer 를 새로 돌려 보지는 않았다(색인만 재생성).

## 안 한 것 (목록만)

- `learn/label_gui.py`+`ui.py`(tkinter 라벨러 · 웹 라벨링으로 대체 · 어디서도 안 부름) · `compose/maptool/`(adapter 가 Frames 만 씀) · `methods.py` 의 `ai_raw`(apply 가 없으면 `ai_orig.tif` 는 안 생긴다) · 미사용 CSS 클래스 81개 — 삭제는 범위가 커 보류
- `fix/pipeline-mobile-trend-20260905b` 의 라벨 도구 6종(bd3a651)·PWA 아이콘(132d1b0)·방사 메타 레거시 단위(e03045c)는 넣지 않았다
