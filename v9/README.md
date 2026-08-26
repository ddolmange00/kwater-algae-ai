# v9 — 녹조누리

기상청 **날씨누리**(weather.go.kr)의 정보 위계와 컴포넌트 문법을 그대로 옮긴 녹조 대응 화면입니다.

```bash
python v9/serve.py                    →  http://127.0.0.1:8014/   (AI 판정 · 기본)
python v9/serve.py --primary ndci     →  http://127.0.0.1:8015/   (규칙식 · legacy)
```

루트의 **`녹조누리.bat`** 을 더블클릭해도 됩니다.

---

## v8 을 대체하지 않습니다

굽기·판정·눈금·경보는 전부 v8 것을 **import 해서** 씁니다. v9 가 갖는 것은 화면 한 겹입니다.

```
v8/service/grade.py     눈금 · 색 · 기준선     ← import (복사하지 않는다)
v8/service/methods.py   판정 레지스트리        ← import
v8/service/alert/rules  경보 규칙              ← import
v8/service/ops/store    인력 · 장비 · 지시     ← import
v8/data/<판정>/         색인 · 경보 · 현장자료 ← 같은 폴더를 읽는다

v9/api/                 색인 → 화면 페이로드 (읽기)
v9/app/                 화면
```

`v9/` 를 통째로 지워도 v8 은 그대로 돕니다. 반대로 v8 의 눈금을 고치면 v9 화면도 같이
바뀝니다 — **두 화면이 서로 다른 자를 쓰는 일이 없습니다.**

| | 화면 | 포트 |
|---|---|---|
| **v9** | **녹조누리** — 현장 · 산출 · 모델(라벨링·학습) · 설정 · 도움말 · 정보 | 8014 · 8015 |

## 서버 하나 · 화면 하나 (2026-08-26)

라벨링(:8765) · 학습(:8770) · 진단 뷰어(:8011)가 각자 서버였던 것을 이 하나로 합쳤다.

```
v9/api/server.py        /api/label/…  → v8/learn/webapp.dispatch
                        /api/train/…  → v8/learn/trainapp.dispatch
                        /api/viewer/… → v8/viewer/server.dispatch
                        /api/jobs     → v9/api/registry (전처리·AI 사전 라벨·학습·산출 한 목록)
                        /api/pipeline · /api/settings · /api/models   산출 단계표 · 설정 · 모델 목록
v9/app/index.html       레일(현장·산출·모델·설정·정보) + 사이드바 + 판(pane) 열여덟
v9/app/js/nav.js        갈래·화면·주소(#화면/인자)      pages.js  새 화면들      jobsui.js  진행 표시
v9/app/label.html · train.html · viewer.html          세 앱의 body 조각 (fetch 로 판에 넣는다)
v9/app/js/label/ · train/ · viewer/                   IIFE · 전역은 LABEL · TRAIN · VIEWER 뿐
v9/app/css/label.css · train.css · viewer.css         .pg-<앱> 아래로 가둔 CSS
v9/app/css/kit.scoped.css · components.scoped.css     생성 파일 — python v9/tools/cssscope.py --build
```

**한 DOM 에 앱 넷을 얹는 규칙** — 각 앱의 CSS 는 판 뿌리(`.pg-label` 등) 아래로, 녹조누리
자기 컴포넌트는 `.nr` 아래로 가둔다 (`v9/tools/cssscope.py`). 가두지 않으면 지도 칩의
`position:absolute` 가 라벨링 도구막대 위에 얹힌다 — 실측한 일이다. 각 앱 JS 는
`window.<APP> = {mount(root), show(), hide(), open(x)}` 만 내놓고, DOM 조회는 판 안에서만,
전역 리스너는 `active` 로 막는다. 판은 숨겨도 떼지 않는다 — 캔버스에 칠하던 것이 남는다.

**지역(수역)은 프로필이 정한다** — `config/regions.json` (`v8/regions.py`). 지역마다 원본 · 자세 · 산출 ·
색인 · 학습셋 · 스컴 마스크 폴더가 갈리고, 자동 배치(`regions/<id>/…`)와 직접 지정 둘 다 된다.
`v8/paths.py` 는 활성 지역의 값을 상수로 굳히므로 **전환 = 서버 재시작**이다: 상단 지역 칩 →
피커 → `/api/region/switch` → 서버가 종료 코드 3 → `v9/serve.py` 감독 루프가 같은 창에서 다시
띄움 → 화면은 `/api/config.started` 가 바뀌면 새로고침 (3~5초). 진행 중 작업이 있으면 거절한다.
설정 › 지역에서 추가·편집·삭제·뿌리 폴더를 바꾸고, 모델(`runs/`)은 지역 공통이다.

**설치는 마법사가 한다** — 정보 › 설치 마법사 (`v9/api/setup.py`). 파이썬·.venv·numpy 까지는
`설치.bat`, 나머지 묶음(판정·산출 / 학습·AI 판정 / 그림 / 자료 처리)은 화면에서 pip 작업으로.
묶음의 진실은 `pyproject.toml` extras 하나(tomllib). GPU 는 `nvidia-smi` 로 보고 torch 판
(cu124 · cu121 · cpu)을 고른다. 환경 확인 → 구성 선택 → 설치(묶음/개별 · 실패 사유) → 검증(실제 import).
pip 가 없는 .venv 면 ensurepip 로 먼저 넣는다 (실측). 덜 깔린 것이 있으면 상단에 띠가 뜬다.

**작업은 서버 안에서 돈다.** 어느 화면을 보든 계속 돌고, 레일 맨 아래 「진행 N」과 팝오버가
`/api/jobs` 를 3초마다 읽어 보여 준다. 끝나면 토스트 한 줄, 산출물이 바뀐 화면은 다시 읽는다.

옛 대응 화면(`v8/serve.py` :8012)은 2026-08-25 에
[`archive/v8-service-screen/`](../archive/v8-service-screen/) 으로 물러났습니다.

---

## 화면

| 자리 | 원본 | 우리 | 자료 |
|---|---|---|---|
| 큰 숫자 | 33.5℃ 체감(33.6℃) | **대응 대상 ha** 심각(N ha) | `act_ha` · `severe_ha` |
| 비교문 | 어제보다 1℃ 높아요 | 지난 비행보다 N ha 넓어요 | `delta` |
| 3분할 | 습도 / 바람 / 강수 | 물 면적 / 최고 지수 / 물가 편중 | `water_ha` · `value.max` · `shore_share` |
| 일출·일몰 | 05:56 · 19:13 | 이륙 · 착륙 · 프레임 · 해상도 | `flight` · `res_m` |
| 도넛 셋 | PM2.5 / PM10 / O₃ | (2026-08-26 뺌 — 품질값은 현황 「촬영 정보」 표에) | — |
| 지도 | 날씨지도 + 칩 | 판정 래스터 + 핫스팟·감시지점 · **배경 5종** | `/api/overlay` |
| 관측지점 표 | 가까운 관측지점 | 가까운 감시지점 | `sites` |
| 일별 예보 | 10일 | **비행 이력** (과거 → 최신) | `/api/series` |
| 시간별 예보 | 48시간 + 차트 | **면적 추이** + 차트 | `/api/series` |
| 특보 배지 | 전국특보 발효중 | 경보 N건 발효중 | `alert/rules.py` |

**드론 원본은 두 겹이다 (2026-08-27).** 칩을 켜면 판정 아래 정사영상이 깔리고, 그 위에 사진
발자국(흰 사각형)이 뜬다. 정사영상은 판정과 같은 규칙으로 합친 그림이라 **수면이 뭉개진다** —
한 화소를 덮는 12~18장을 4~5분에 걸쳐 평균한 것이니 물결·스컴 무늬가 남을 수 없고
(`v8/compose/rgbbest.py`), 자세가 조금만 틀려도 번짐이 된다. 그래서 "저기 실제로 무엇이 떠
있나" 는 그 그림으로 못 가린다. **지도를 클릭하면 그 자리를 찍은 원본 사진 한 장**이 뜬다 —
왜곡보정·밴드정합만 하고 합성·평균·이음이 없는 1280×960 프레임, 십자선이 클릭한 자리, ◀ ▶ 로
같은 자리를 찍은 다른 사진(정면순), **AI 판정 겹치기**로 판정 굽기가 그 프레임에 남긴 확률
(같은 모델·같은 τ · 재추론 없음)을 그 위에 본다. 판정은 손대지 않는다 — 보는 것만 바뀐다.
자세(`sfm/<날짜>/poses.npz`)가 없는 촬영일은 사진을 못 찾는다 (`v9/api/frames.py`).

**깔리는 정사영상도 보기용 판으로 바꿨다 (2026-08-27).** `v8/compose/rgbview.py` 가 Metashape
「mosaic」 모드를 화면용으로 흉내낸다 — 화소마다 가장 정면인 **한 장**만 쓰고 이음새(±9 m)에서만
섞는다 · 프레임 밝기를 판정용 평균에 맞춘다 · 태양반사(평균의 1.6배 넘는 Green)는 그 프레임에서
빼고 다음 장이 채운다 · 0.5 m 격자. 외주 All.tif 와 20220831 수면 250 m 창을 대조한 국소대비:
All.tif(0.25 m) 1.71 % · **보기용 1.50 %** · 판정용 평균 0.94 %. 합성(`v8/build.py`)에 붙어 있어 새로
구우면 같이 나오고, 옛 굽기는 산출 › 촬영일 표의 「보기용 RGB」 단추(3~5분)로 만든 뒤 「다시 색인」.
`map_rgb_view.tif` 가 있는 촬영일은 화면이 1400 px PNG 대신 **타일**(`/api/rgbtile` ·
`v9/api/rgbtiles.py` · z18 = 0.48 m/px)로 받는다. 판정 산출물(`map_rgb.tif` · `score.tif` · `ai.tif`)은
그대로다 — 이 판은 화면과 색인 PNG 만 읽는다.

배경지도는 **위성 · 위성+지명 · 일반 · 야간 · Esri 대조 · 없음** 여섯을 지도 왼쪽 위 칩에서
고릅니다. 고르는 기준은 예쁨이 아니라 **판정이 읽히는가** 이고, 제공자별 실측 비교는
[`docs/UI.md`](docs/UI.md) §7 에 있습니다 — **야간**이 판정 가독성 1등, **위성+지명**이
위치 파악 1등입니다.

무엇을 재서 어떻게 옮겼는지는 **[`docs/UI.md`](docs/UI.md)** 에 있습니다 — 원본 CSS 셀렉터와
실측값이 그대로 적혀 있습니다.

**예보는 하지 않습니다.** 「일별 예보」 자리는 비행 이력으로 시간축을 뒤집었습니다 —
왼쪽이 과거, 오른쪽 끝이 최신입니다.

---

## 자료원 — 진짜가 있으면 진짜

```
v8/data/<판정>/index/*.json   색인 — 없으면 화면은 빈 상태로 뜬다 (표본은 두지 않는다)
```

섞지 않습니다. 진짜 촬영일 옆에 지어낸 촬영일이 서면 어느 쪽이 실제인지 화면에서 못 가립니다.

표본은 촬영일 다섯 개(`data/01_raw/` 에 원본이 실제로 있는 날)와 진짜 촬영 범위 좌표를 쓰고,
지어낸 것은 면적·지수 값뿐입니다. 전부 **표본** 배지가 붙고, **판정 래스터는 만들지 않습니다** —
없는 그림을 지어내면 "여기는 녹조가 없다" 로 읽히기 때문입니다.

```bash
python v9/serve.py             # 색인이 없으면 빈 상태 — 산출 › 촬영일에서 구우면 채워진다
```

---

## API

| | |
|---|---|
| `GET /api/config` | 눈금 · 등급 · 레벨 · 촬영일 목록 |
| `GET /api/series` | 모든 촬영일 요약 (비행 이력 · 추이) |
| `GET /api/status?date=` | 그 촬영일 전체 |
| `GET /api/overlay?date=&method=&shore=` | 판정 PNG (`kind=rgb` 면 원본 정사영상) |
| `GET /api/frames?date=` | 드론 원본 **사진** 목록 — 자세가 풀린 프레임의 발자국(위경도) · 시각 |
| `GET /api/frames/at?date=&lat=&lon=` | 그 지점을 찍은 프레임 (정면순) + 사진 속 화소 (u, v) |
| `GET /api/frame?date=&name=&kind=rgb\|ai` | 사진 한 장 JPEG · 그 프레임에 대한 AI 확률 PNG (굽기 캐시 · 재추론 없음) |
| `GET /api/rgbtile?date=&z=&x=&y=` | 보기용 RGB 타일 (`map_rgb_view.tif` 있는 촬영일 · 캐시 `v9/_cache/tiles/rgb/`) |
| `GET /api/ops` | 인력 · 장비 · 지시 |
| `GET /api/scum` | 스컴 후처리 — 돌릴 수 있는 촬영일 + 진행 상황 |
| `GET /api/mask` | 호수 마스크 · 위성 배경 · 초안 · 이력 · 최근 변경의 검출 델타 (모델 › 스컴 후처리) |
| `GET /api/mask/editor?mode=current\|draft&date=` | 마스크 편집기 HTML (새 창 · 저장은 `POST /api/mask`) |
| `POST /api/ticket` | 출동 지시 생성 · 변경 |
| `POST /api/crew` | 인력 상태 보고 |
| `POST /api/scum` | 스컴 후처리 시작 (`restore: true` 면 되돌리기) |
| `POST /api/mask` | 편집기가 그린 PNG → 스냅숏 · 저장 · 검출 델타 |
| `POST /api/mask/restore` | 마스크 스냅숏으로 되돌리기 (`which: last\|파일명`) |
| `POST /api/mask/bake` | 위성 배경 굽기 (작업 러너) |
| `POST /api/mask/apply` | 스컴 후처리 전체 재적용 (작업 러너 · 색인 재빌드) |

사람이 쓸 수 있는 곳은 둘입니다 — **`ops/`**(인력·장비·지시)와 **스컴 후처리**입니다.
두 번째는 판정 산출물(`v8/out/<날짜>/ai.tif`)을 고치지만, 사람이 값을 정하는 것이 아니라
**정해진 규칙을 다시 돌리는 것**이라 「판정을 사람이 못 고친다」는 원칙을 깨지 않습니다.
되돌리기가 항상 가능하고(`ai_orig.tif`), 몇 번을 돌려도 결과가 같습니다.

출동 지시의 좌표는 핫스팟에서 **그대로 실립니다** — 사람이 지도를 보고 옮겨 적지 않습니다.
옮겨 적는 순간 판정과 지시가 다른 곳을 가리키고, 나중에 대응 효과를 못 되짚습니다.
그 좌표는 **물가를 10 m 깎은** 판정에서 나온 것입니다.

---

## 파일

```
v9/
  serve.py            진입점
  paths.py            v8 경로를 그대로 쓰고 APP_DIR·PORT 만 새로 정한다
  api/
    payload.py        색인 → 화면 페이로드
    server.py         HTTP 라우팅
  app/
    index.html
    css/  tokens.css     ★ 실측 토큰 (근거는 docs/UI.md)
          base.css       리셋 · 머리 · GNB · 푸터
          components.css 히어로 · 도넛 · 칩 · 표 · 슬라이더 · 모달
          responsive.css 960 / 560 / 인쇄
    js/   util.js        DOM · 숫자 · 색
          state.js       상태 한 벌 + 그리기 훅
          hero.js        히어로 · 3분할 · 촬영시각
          mapview.js     Leaflet · 칩 · 말풍선 · 범례
          history.js     비행 이력
          trend.js       면적 추이 (SVG 차트)
          panels.js      감시지점 · 경보 · 대응 · 정보
          detail.js      대응 대상 목록 · 핫스팟 상세 · 출동 지시
          app.js         부트 · 탭 · 배선
  docs/UI.md          레퍼런스 해부 (실측 스펙)
```

---

## 아직 안 된 것

- **인증이 없습니다.** 기본 바인드가 `127.0.0.1` 인 이유입니다.
- **판정 비교 화면**(원본 「전국·폭염·태풍」 자리)이 비활성입니다 — 이 굽기에는 견줄 판정이
  하나뿐입니다. `v8/detect/infer.py` 로 AI 를 구우면 켜집니다.
- **웹폰트를 안 받습니다.** Pretendard 가 설치돼 있으면 쓰고 아니면 맑은 고딕으로 내려갑니다.
- Leaflet 과 VWorld 타일은 외부에서 받습니다(v8 과 같은 의존).
