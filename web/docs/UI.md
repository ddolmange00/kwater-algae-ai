# 화면 — 기상청 날씨누리에서 무엇을 가져왔나

2026-08-24 에 `www.weather.go.kr/w/index.do` 와 그 스타일시트·AJAX 조각을 받아 **직접 재서**
옮겼습니다. 아래 값은 추정이 아니라 원본 CSS 에서 뽑은 것입니다.

받은 것:

```
styles.css               Tailwind 빌드 (헤더·푸터)  → brand · grayscale · 컨테이너 폭
css-2021/common-ui.css   레거시 컴포넌트 432 KB     → 히어로 · 도넛 · 칩 · 슬라이더
css-2021/basic.css       표 스타일                  → .table-col 격자
/w/wnuri-fct2021/main/current-weather.do    히어로 + 대기질 실제 마크업
/w/wnuri-fct2021/main/digital-forecast.do   일별예보 + 시간별예보 실제 마크업
```

---

## 1. 원본은 두 세대가 겹쳐 있다

```
header / footer  →  Tailwind (2024+)   .max-w-7xl .lg:basis-[unset] .text-brand
     본문        →  2021 레거시         .cmp-cur-weather .cmp-dfs-slider .item-lbl
```

"위아래는 현대적인데 가운데는 옛날 표" 로 보이던 것이 이것입니다. **우리는 한 벌로 씁니다** —
저쪽의 이음매를 따라 할 이유가 없습니다.

원본 스택: jQuery 3.5 · Mustache · **Highcharts**(시간별 차트) · **OpenLayers 6.5**(지도, iframe) ·
iScroll · slick.

---

## 2. 실측 토큰 → `app/css/tokens.css`

| 항목 | 원본 실측 | 우리 |
|---|---|---|
| 본문 글꼴 | `Pretendard GOV` 400~900 (자체 호스팅 subset woff2) | `Pretendard` — 웹폰트는 안 받는다(사내망) |
| 아이콘 | Material Symbols Outlined | 인라인 SVG |
| 브랜드 남색 | `#0b1f65` | `--brand` |
| 시그니처 하늘색 | `#009ae1` | `--sky` |
| 섹션 헤더 회색 | `#EEF2F7` | `--sky-soft` |
| 탭 비활성 / 테두리 | `#DAE0E8` / `#B9C5D3` | `--tab-off` / `--tab-line` |
| 표 격자 | `#e0e6ef` | `--grid` |
| 히어로 구분선 | `#D4D4D4` | `--rule` |
| 회색 2 / 5 | `#535353` / `#f4f5f6` | `--ink-2` / `--page-2` |
| 최저 / 최고 | `#16a7ef` / `#f21b2a` | `--down` / `--up` |
| 대기질 4단계 | `#1787FF · #4DBD78 · #F29D52 · #E52B27` | `--q1~q4` (그대로) |
| 컨테이너 | **1280px** (`max-w-7xl`) | `--w-page` |
| 브레이크포인트 | 640/768/1024/1280 + **960**(레거시) | 960 · 560 |
| 모서리 | 칩·박스 **5px**, 표 **0** | `--r-chip` · 표 각짐 |

---

## 3. 컴포넌트 — 원본 셀렉터와 우리 자리

### ① 히어로 `.cmp-cur-weather`

```css
.tmp   { font-size:50px; line-height:68px; font-weight:500 }
.tmp small { font-size:.5em; vertical-align:super }
.chill { font-size:20px }        .w-txt { font-size:21px; text-align:center }
.wrap-2 li { width:calc(99.9%/3) }
.wrap-2 li:before { width:1px; height:44px; background:#D4D4D4 }   /* 세로 구분선 */
```

| 원본 | 우리 | 필드 |
|---|---|---|
| **33.5℃** | **대응 대상 면적 ha** | `act_ha` |
| 체감(33.6℃) | 심각(N ha) | `severe_ha` |
| 어제보다 1℃ 높아요 | 지난 비행보다 N ha 넓어요 | `delta.act_ha` · `delta.days` |
| 습도 / 바람 / 1시간강수량 | 물 면적 / 최고 지수 / 물가 편중 | `water_ha` · `value.max` · `shore_share` |
| 일출 / 일몰 | 이륙 / 착륙 / 프레임 / 해상도 | `flight` · `res_m` |

`wbg BGDB00` — 원본은 날씨코드로 히어로 배경이 바뀝니다. 우리도 최고 등급을 알약으로 답니다.

**왜 면적인가.** 지수 중앙값(p50)은 무차원이라 상황실이 크기를 못 가늠하고, 절대 농도로도
못 바꿉니다(반사율이 상대값 — `docs/REFLECT.md`). 면적은 ha 라는 아는 단위이고 배·인력과
바로 이어집니다.

### ② 대기질 도넛 → **판정 신뢰도** (가장 잘 맞은 자리)

```css
.air-lvv-wrap { width:76px; height:76px; background:url(ic_bg_air_lvl_0N.png) center/cover }
.air-lvv-wrap.air-lvv-0 ~ .air-lvv-4 { /* 등급 PNG 5장 중 한 장 */ }
.air-legend li.air-legend-1:after { background:#1787FF }   /* 좋음 */
```

색인의 `quality` 블록이 정확히 셋이고 셋 다 "이 판정을 얼마나 믿을 수 있나"를 잽니다.

| 도넛 | 필드 | 방향 | 경계 (좋음→매우나쁨) |
|---|---|---|---|
| 물가 편중 | `shore_share` | 작을수록 좋음 | 0.15 / 0.25 / 0.40 |
| 겹침 장수 | `quality.count_median` | 클수록 좋음 | 15 / 12 / 8 |
| 촬영 커버리지 | `quality.cov_frac` | 클수록 좋음 | 0.90 / 0.75 / 0.55 |

> ⚠ **의도한 차이.** 원본 도넛은 PNG 5장 중 한 장을 고르는 그림이라 값에 따라 차오르지
> 않습니다. 우리 값은 연속이므로 SVG 링이 **실제 비율만큼** 찹니다. 76px 크기와 4색
> 팔레트는 원본 그대로입니다.

지금까지 이 값들은 경보 탭 안에 글로 묻혀 있어서 아무도 안 봤습니다.

### ③ 지도 레이어 칩 `.map-layer-buttons`

```css
a       { padding:10px; font:500 14px; color:#fff; background:rgba(0,0,0,.7); border-radius:5px }
a.on    { background:rgba(0,154,225,1); font-weight:700 }
a.on span:after { left:10px; right:10px; bottom:6px; height:1px; background:#fff }
```

마지막 줄의 **1px 흰 밑줄**이 활성 표시의 정체입니다. `[규칙식][Chl-a][AI][판정 없음]` +
`[물가 10m 제외][드론 원본][핫스팟][감시지점][위성]` 에 그대로 씁니다.

### ④ 표 `.table-col` (basic.css)

```css
.table-col    { border-top:3px solid #000 }
.table-col th { border-bottom:1px solid #000; font-size:18px; font-weight:700 }
.table-col td { border-bottom:1px solid #e0e6ef; font-size:17px }
th, td        { padding:15px 5px; text-align:center }
```

**`border-top:3px solid #000`** — 한국 공공 웹 표의 서명 같은 것입니다. 이 한 줄이
"관공서 표" 느낌의 8할입니다.

### ⑤ 일별·시간별 예보 → **비행 이력 · 면적 추이**

원본은 「고정 라벨 열 + 가로 스크롤 데이터 열」이고, 라벨 열을 이렇게 만듭니다:

```css
.item-lbl { position:absolute; left:0; top:0; width:55px; padding-top:60px; z-index:2 }
.item-lbl li:nth-child(1) { line-height:25px  }   /* 시각   */
.item-lbl li:nth-child(3) { line-height:110px }   /* 아이콘 */
.item-lbl li:nth-child(8) { height:80px       }   /* 바람   */
```

행 높이를 `nth-child` 로 하나씩 하드코딩해 오른쪽 열과 픽셀을 맞춥니다. 어긋나면 밀립니다.

> **우리는 CSS Grid 로 대체했습니다.** 모든 열이 같은 `grid-template-rows` 를 쓰고 라벨 열만
> `position:sticky; left:0` 입니다. 행을 하나 늘려도 안 깨집니다.

탭 헤드 실측: `.dfs-tab{background:#EEF2F7;height:60px}` ·
`.dfs-tab-head{width:680px}` · `li{min-width:130px;font-size:20px;background:#DAE0E8}` ·
`a{border:1px solid #B9C5D3;line-height:46px}` · 보기 모드 버튼 38×38.

**보기 모드가 셋입니다** — 복합 / 차트만 / 표만 (`.view-composite` `.view-chart` `.view-table`).
추이 화면에 그대로 뒀습니다.

---

## 4. 예보가 없다 — 시간축을 뒤집었다

날씨누리 세로 길이의 절반이 예보인데 **우리는 예보를 하지 않습니다.** 기상 자료(풍향·일사)가
안 들어와 집적 예상 방향도 못 냅니다(`greenalgae/docs/SERVICE.md` 「아직 없는 것」).

| | 안 | 대가 |
|---|---|---|
| A | 자리를 비우고 지도만 크게 | 레퍼런스 뼈대가 무너지고 화면이 휑함 |
| **B** | **시간축을 뒤집는다 — 「예보」 → 「비행 이력」** | **채택.** 왼쪽이 과거·오른쪽 끝이 최신. 레이아웃 100% 재사용, 지어낸 값 0 |
| C | 풍향·일사로 집적 예상 | 자료가 없어 지금은 불가 |

기상 자료가 붙으면 C 를 **오른쪽에 덧붙일** 자리가 그대로 남습니다.

---

## 5. 안 가져온 것

- **정부상징(태극)·기상청 로고·「날씨누리」 명칭** — 공공기관 상징입니다.
- **기상청 날씨 아이콘 이미지** — 등급 아이콘은 우리가 그리고, 색은 `grade.py` 가 줍니다.
- **「예보」·「특보」·「조류경보」** — 특히 조류경보는 법정 용어(관심·경계·조류대발생)라
  `SERVICE.md` 가 *"두 축을 절대 섞지 않는다"* 고 못 박은 부분입니다. 우리 경보는
  `확인/주의/경보/위험` 입니다.
- **Highcharts** — 사내망이라 CDN 을 못 받고, 점이 다섯이면 라이브러리가 할 일이 없습니다.
  SVG 를 직접 그립니다(`app/js/trend.js`).

옮긴 것은 **레이아웃 · 정보 위계 · 컴포넌트 문법**입니다.

---

## 6. 원본에 없는데 우리가 넣은 것

| | 왜 |
|---|---|
| 촬영일 넘기기 (`◀ 2023.10.12 ▶`) | 우리는 "지금"이 아니라 "그날"을 본다 |
| 다크 모드 | 상황실 야간 근무 |
| 열 폭 자동 채움 (`fitColW`) | 원본은 고정 폭이라 촬영일 다섯이면 오른쪽 절반이 빈다 |
| `zoomSnap: 0.25` | 촬영 구역이 좁고 길어 정수 줌으로는 한 단계를 통째로 손해 본다 |
| 해시 라우팅 (`#alert`) | 상황실이 「경보 화면」 링크를 붙여 보낼 수 있어야 한다 |
| 표본 배지 | 지어낸 값이 진짜로 보이면 안 된다 |
| 스크립트 오류 표시 | 반쯤 그려진 화면을 "녹조 없음" 으로 읽으면 안 된다 |


---

## 7. 배경지도 — 왜 다섯인가

2026-08-24 에 대청호 회남수역 같은 자리(z16~z17)를 제공자별로 실제로 받아 재고,
**20220812 판정을 얹어서** 골랐습니다. 배경을 고르는 기준은 예쁨이 아니라
**판정 오버레이가 읽히는가** 입니다 — 우리 램프가 파랑→청록→연두→주황→빨강인데
위성사진의 물이 청록색이라 램프의 낮은 쪽과 색이 섞입니다.

| id | 이름 | 판정 가독성 | 위치 파악 | 최대 줌 |
|---|---|---|---|---|
| `sat` | 위성 | △ 물이 청록이라 램프 낮은쪽과 섞임 | ✗ 지명 없음 | z19 (0.24 m) |
| `sathy` | 위성+지명 | △ (동일) | **◎** 도로·지명·시설 | z19 |
| `base` | 일반 | ○ | ○ 등고선·지명 | z19 |
| `night` | 야간 | **◎ 가장 또렷** | ○ | z19 |
| `esri` | Esri 대조 | ○ 물이 어두워 잘 튐 | ✗ | **z18** (0.48 m) |
| `none` | 없음 | — | — | — |

### 실측에서 걸러낸 것

- **OpenStreetMap** — `418 Access blocked`. 타일 서버 정책상 운영 서비스에서 직접
  쓰면 안 됩니다. 자체 호스팅이 아니면 후보가 아닙니다.
- **Sentinel-2 cloudless** — 원본 10 m 라 z17 에서 완전히 뭉개집니다.
- **Esri World Street / Topo** — 이 지역은 `Map data not yet available` 회색 타일입니다.
- **VWorld `gray`** — 이 엔드포인트에 없습니다 (404).
- **카카오 · 네이버 · 구글** — 자체 SDK 를 써야 해서 Leaflet 에 타일만 끌어다 쓸 수
  없습니다. 국내 지명이 필요하면 **VWorld Hybrid 로 대부분 해결**됩니다.

### ⚠ `maxNativeZoom` 을 반드시 준다

Esri 는 이 지역 **z19 부터 회색 단색 타일**(평균 RGB 205 · 표준편차 5)을 HTTP 200 으로
돌려줍니다. 실패가 아니라 "영상 없음" 이미지라 Leaflet 이 그대로 그립니다. `maxNative`
를 안 걸면 확대했을 때 **지도가 통째로 회색**이 됩니다. z18 을 늘려 쓰게 둡니다.

### 출처 표기는 지우지 말 것

VWorld(국토교통부)도 Esri 도 저작권 표시가 이용조건입니다. 지도 왼쪽 아래 촬영일 밑에
`배경 © …` 로 배경마다 바뀌게 넣었습니다 (`mapview.js:renderStamp`).

지금 쓰는 `xdworld.vworld.kr` 는 **키 없는 비공식 CDN** 입니다. 납품·대외 공개용이면
`api.vworld.kr` 에 키를 발급받아(무료) 정식 경로로 바꿔야 합니다.
