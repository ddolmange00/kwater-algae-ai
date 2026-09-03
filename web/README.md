# web — 녹조누리

기상청 **날씨누리**(weather.go.kr)의 정보 위계와 컴포넌트 문법을 그대로 옮긴 녹조 대응 화면입니다.

```bash
python web/serve.py                    →  http://127.0.0.1:8014/   (AI 판정 · 기본)
python web/serve.py --primary ndci     →  http://127.0.0.1:8015/   (규칙식 · legacy)
```

루트의 **`녹조누리.bat`** 을 더블클릭해도 됩니다.

---

## greenalgae 을 대체하지 않습니다

굽기·판정·눈금·경보는 전부 greenalgae 것을 **import 해서** 씁니다. web 가 갖는 것은 화면 한 겹입니다.

```
greenalgae/service/grade.py     눈금 · 색 · 기준선     ← import (복사하지 않는다)
greenalgae/service/methods.py   판정 레지스트리        ← import
greenalgae/service/alert/rules  경보 규칙              ← import
greenalgae/service/ops/store    인력 · 장비 · 지시     ← import
greenalgae/data/<판정>/         색인 · 경보 · 현장자료 ← 같은 폴더를 읽는다

web/api/                 색인 → 화면 페이로드 (읽기)
web/app/                 화면
```

`web/` 를 통째로 지워도 greenalgae 은 그대로 돕니다. 반대로 greenalgae 의 눈금을 고치면 web 화면도 같이
바뀝니다 — **두 화면이 서로 다른 자를 쓰는 일이 없습니다.**

| | 화면 | 포트 |
|---|---|---|
| **web** | **녹조누리** — 현장 · 산출 · 모델(라벨링·학습) · 설정 · 도움말 · 정보 | 8014 · 8015 |

## 서버 하나 · 화면 하나 (2026-08-26)

라벨링(:8765) · 학습(:8770) · 진단 뷰어(:8011)가 각자 서버였던 것을 이 하나로 합쳤다.

```
web/api/server.py        /api/label/…  → greenalgae/learn/webapp.dispatch
                        /api/train/…  → greenalgae/learn/trainapp.dispatch
                        /api/viewer/… → greenalgae/viewer/server.dispatch
                        /api/jobs     → web/api/registry (전처리·AI 사전 라벨·학습·산출 한 목록)
                        /api/pipeline · /api/settings · /api/models   산출 단계표 · 설정 · 모델 목록
web/app/index.html       레일(현장·산출·모델·설정·정보) + 사이드바 + 판(pane) 열여덟
web/app/js/nav.js        갈래·화면·주소(#화면/인자)      pages.js  새 화면들      jobsui.js  진행 표시
web/app/label.html · train.html · viewer.html          세 앱의 body 조각 (fetch 로 판에 넣는다)
web/app/js/label/ · train/ · viewer/                   IIFE · 전역은 LABEL · TRAIN · VIEWER 뿐
web/app/css/label.css · train.css · viewer.css         .pg-<앱> 아래로 가둔 CSS
web/app/css/kit.scoped.css · components.scoped.css     생성 파일 — python web/tools/cssscope.py --build
```

**한 DOM 에 앱 넷을 얹는 규칙** — 각 앱의 CSS 는 판 뿌리(`.pg-label` 등) 아래로, 녹조누리
자기 컴포넌트는 `.nr` 아래로 가둔다 (`web/tools/cssscope.py`). 가두지 않으면 지도 칩의
`position:absolute` 가 라벨링 도구막대 위에 얹힌다 — 실측한 일이다. 각 앱 JS 는
`window.<APP> = {mount(root), show(), hide(), open(x)}` 만 내놓고, DOM 조회는 판 안에서만,
전역 리스너는 `active` 로 막는다. 판은 숨겨도 떼지 않는다 — 캔버스에 칠하던 것이 남는다.

**지역(수역)은 프로필이 정한다** — `config/regions.json` (`greenalgae/regions.py`). 지역마다 원본 · 자세 · 산출 ·
색인 · 학습셋 · 스컴 마스크 폴더가 갈리고, 자동 배치(`regions/<id>/…`)와 직접 지정 둘 다 된다.
`greenalgae/paths.py` 는 활성 지역의 값을 상수로 굳히므로 **전환 = 서버 재시작**이다: 상단 지역 칩 →
피커 → `/api/region/switch` → 서버가 종료 코드 3 → `web/serve.py` 감독 루프가 같은 창에서 다시
띄움 → 화면은 `/api/config.started` 가 바뀌면 새로고침 (3~5초). 진행 중 작업이 있으면 거절한다.
설정 › 지역에서 추가·편집·삭제·뿌리 폴더를 바꾸고, 모델(`runs/`)은 지역 공통이다.

**설치는 마법사가 한다** — 정보 › 설치 마법사 (`web/api/setup.py`). 파이썬·.venv·numpy 까지는
`설치.bat`, 나머지 묶음(판정·산출 / 학습·AI 판정 / 그림 / 자료 처리)은 화면에서 pip 작업으로.
묶음의 진실은 `pyproject.toml` extras 하나(tomllib). GPU 는 `nvidia-smi` 로 보고 torch 판
(cu124 · cu121 · cpu)을 고른다. 환경 확인 → 구성 선택 → 설치(묶음/개별 · 실패 사유) → 검증(실제 import).
pip 가 없는 .venv 면 ensurepip 로 먼저 넣는다 (실측). 덜 깔린 것이 있으면 상단에 띠가 뜬다.

**작업은 서버 안에서 돈다.** 어느 화면을 보든 계속 돌고, 레일 맨 아래 「진행 N」과 팝오버가
`/api/jobs` 를 3초마다 읽어 보여 준다. 끝나면 토스트 한 줄, 산출물이 바뀐 화면은 다시 읽는다.

옛 대응 화면(`greenalgae/serve.py` :8012)은 2026-08-25 에
[`archive/greenalgae-service-screen/`](../archive/greenalgae-service-screen/) 으로 물러났습니다.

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
| (진짜 날씨) | — | 현장 › **날씨** — 실황 · 3일 촬영 창 · 시간별 72시간(촬영 품질 띠) · 지난 비행 날씨 | `/api/weather` |
| 특보 배지 | 전국특보 발효중 | 경보 N건 발효중 | `alert/rules.py` |

**드론 원본은 두 겹이다 (2026-08-27).** 칩을 켜면 판정 아래 정사영상이 깔리고, 그 위에 사진
발자국(흰 사각형)이 뜬다. 정사영상은 판정과 같은 규칙으로 합친 그림이라 **수면이 뭉개진다** —
한 화소를 덮는 12~18장을 4~5분에 걸쳐 평균한 것이니 물결·스컴 무늬가 남을 수 없고
(`greenalgae/compose/rgbbest.py`), 자세가 조금만 틀려도 번짐이 된다. 그래서 "저기 실제로 무엇이 떠
있나" 는 그 그림으로 못 가린다. **지도를 클릭하면 그 자리를 찍은 원본 사진 한 장**이 뜬다 —
왜곡보정·밴드정합만 하고 합성·평균·이음이 없는 1280×960 프레임, 십자선이 클릭한 자리, ◀ ▶ 로
같은 자리를 찍은 다른 사진(정면순), **AI 판정 겹치기**로 판정 굽기가 그 프레임에 남긴 확률
(같은 모델·같은 τ · 재추론 없음)을 그 위에 본다. 판정은 손대지 않는다 — 보는 것만 바뀐다.
자세(`sfm/<날짜>/poses.npz`)가 없는 촬영일은 사진을 못 찾는다 (`web/api/frames.py`).

**깔리는 정사영상도 보기용 판으로 바꿨다 (2026-08-27).** `greenalgae/compose/rgbview.py` 가 Metashape
「mosaic」 모드를 화면용으로 흉내낸다 — 화소마다 가장 정면인 **한 장**만 쓰고 이음새(±9 m)에서만
섞는다 · 프레임 밝기를 판정용 평균에 맞춘다 · 태양반사(평균의 1.6배 넘는 Green)는 그 프레임에서
빼고 다음 장이 채운다 · 0.5 m 격자. 외주 All.tif 와 20220831 수면 250 m 창을 대조한 국소대비:
All.tif(0.25 m) 1.71 % · **보기용 1.50 %** · 판정용 평균 0.94 %. 합성(`greenalgae/build.py`)에 붙어 있어 새로
구우면 같이 나오고, 옛 굽기는 산출 › 촬영일 표의 「보기용 RGB」 단추(3~5분)로 만든 뒤 「다시 색인」.

**원클릭 (2026-08-27).** 산출 › 촬영일 표의 「전부 실행」이 없는 단계만 골라 차례로 돈다 —
SfM 자세 → 합성 → AI 판정 → 색인 → 스컴 후처리 (`web/api/jobs.py:plan`). 앞 단계를 새로 하면 뒤도
다시 한다. 스컴 후처리는 **지역 물 마스크가 있을 때만** 끼우고, 없으면 표 위에 띠와 「물 마스킹으로 →」
단추가 뜬다. 한 단계가 실패하면 거기서 멈추고 실행 로그에 사유가 남는다.
SfM 은 20230831 기준 **약 10분 → 52 s** 다 — 번들조정을 `greenalgae/pose/bundle.py`(torch LM + Schur 보완)로
251 s → 27 s(GPU) / 45 s(CPU), 매칭을 torch 로 20 s → 6 s (트랙·관측 수는 cv2 판과 동일 · 자세 차이
중앙 0.13 m / 0.03°), 그리고 `load_tracks` 가 NpzFile 을 관측마다 다시 풀던 289 s 를 0.05 s 로.
`map_rgb_view.tif` 가 있는 촬영일은 화면이 1400 px PNG 대신 **타일**(`/api/rgbtile` ·
`web/api/rgbtiles.py` · z18 = 0.48 m/px)로 받는다. 판정 산출물(`map_rgb.tif` · `score.tif` · `ai.tif`)은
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
greenalgae/data/<판정>/index/*.json   색인 — 없으면 화면은 빈 상태로 뜬다 (표본은 두지 않는다)
```

섞지 않습니다. 진짜 촬영일 옆에 지어낸 촬영일이 서면 어느 쪽이 실제인지 화면에서 못 가립니다.

저장소에는 색인·경보·출동 지시 같은 표본 자료를 넣지 않습니다. 처음 실행하면 빈 상태이며,
실제 원본을 산출해야 화면이 채워집니다. 도움말 캡처나 교육이 필요할 때만 저장소 루트의
`더미 데이터 생성.bat`을 실행합니다. 생성물은 Git에서 제외되고 모든 레코드에 `dummy: true`,
색인에는 `source: "dummy"`가 붙습니다. 끝나면 `더미 데이터 생성.bat clean`으로 정리합니다.

```bash
python web/serve.py             # 색인이 없으면 빈 상태 — 산출 › 촬영일에서 구우면 채워진다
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
| `GET /api/rgbtile?date=&z=&x=&y=` | 보기용 RGB 타일 (`map_rgb_view.tif` 있는 촬영일 · 캐시 `web/_cache/tiles/rgb/`) |
| `GET /api/ops` | 인력 · 장비 · 지시 |
| `GET /api/scum` | 스컴 후처리 — 돌릴 수 있는 촬영일 + 진행 상황 |
| `GET /api/mask` | 물 마스크 · 위성 배경 · 초안 · 이력 · 최근 변경의 검출 델타 (모델 › 스컴 후처리) |
| `GET /api/mask/editor?mode=current\|draft&date=` | 마스크 편집기 HTML (새 창 · 저장은 `POST /api/mask`) |
| `POST /api/ticket` | 출동 지시 생성 · 변경 |
| `POST /api/crew` | 인력 상태 보고 |
| `POST /api/scum` | 스컴 후처리 시작 (`restore: true` 면 되돌리기) |
| `POST /api/mask` | 편집기가 그린 PNG → 스냅숏 · 저장 · 검출 델타 |
| `POST /api/mask/restore` | 마스크 스냅숏으로 되돌리기 (`which: last\|파일명`) |
| `POST /api/mask/bake` | 위성 배경 굽기 (작업 러너) |
| `POST /api/mask/apply` | 스컴 후처리 전체 재적용 (작업 러너 · 색인 재빌드) |
| `GET /api/weather` | 기상청 실황 · 72시간 · 3일 · **비행 적기 창** · 녹조 신호 (`?refresh=1` 캐시 무시) |
| `GET /api/weather/flights` | 색인된 비행일마다 그날 기상(ASOS 일자료) + 판정 꼬리표 (탁수 · 강풍 · 흐림 · 잔잔) |
| `POST /api/weather` | 서비스키 · ASOS 지점 저장 → `config/weather.json` (추적 안 함) |
| `POST /api/weather/test` | 연결 시험 — 실황 한 번 |

사람이 쓸 수 있는 곳은 둘입니다 — **`ops/`**(인력·장비·지시)와 **스컴 후처리**입니다.
두 번째는 판정 산출물(`greenalgae/out/<날짜>/ai.tif`)을 고치지만, 사람이 값을 정하는 것이 아니라
**정해진 규칙을 다시 돌리는 것**이라 「판정을 사람이 못 고친다」는 원칙을 깨지 않습니다.
되돌리기가 항상 가능하고(`ai_orig.tif`), 몇 번을 돌려도 결과가 같습니다.

### 기상청 (2026-08-27)

날씨누리를 흉내 낸 화면에 진짜 날씨가 들어왔습니다 — 공공데이터포털 서비스키 하나
(**설정 › 기상청 API** 에서 입력 · 단기예보 + ASOS 일자료 두 서비스 활용신청).
`web/api/weather.py` 가 실황·예보를 받아 캐시(실황 10분 · 예보 1시간 · ASOS 영구)하고,
화면은 세 군데에 **곁들입니다** — 판정·경보·예측 숫자는 하나도 바꾸지 않습니다.

| 어디 | 무엇 |
|---|---|
| 현장 › 날씨 | 날씨누리 「시간별 예보」 자리 그대로 — 실황 · 3일 카드 · 시간별 72시간(기온 선 · 강수확률 · 바람 · **촬영 품질 띠**) · 지난 비행 날씨 표 |
| 현황 › 전망 · 예측 | 실황 한 줄 · 3일 카드(하늘·기온·비·바람) · **촬영 적기 창**(바람 ≤ 4/6 m/s · 비 없음 · 9~16시) · 녹조 신호(고온·무풍 ↗ / 강우·강풍 ↘) |
| 통계 › 비행별 기록 | 그날 기온·바람·비·구름 + 꼬리표 — 비 직후 **탁수**, 강풍 직후 **과소평가 가능**, 흐림, 잔잔 |
| 현황 히어로 | 촬영 시각 줄에 그날 날씨 |

기상청은 담수 **수온을 주지 않습니다** — 기온은 대리값이고 화면에도 그렇게 적습니다.
수온·클로로필a 실측은 물환경정보시스템 조류경보제(회남 지점 · 주 1회)와 K-water 댐 수질에
있습니다 — 다음 결합 대상. 기준 상수는 `weather.py` 머리에 있고, 비행 이력과 대조해 맞춰 갑니다.

출동 지시의 좌표는 핫스팟에서 **그대로 실립니다** — 사람이 지도를 보고 옮겨 적지 않습니다.
옮겨 적는 순간 판정과 지시가 다른 곳을 가리키고, 나중에 대응 효과를 못 되짚습니다.
그 좌표는 **물가를 10 m 깎은** 판정에서 나온 것입니다.

---

## 파일

```
web/
  serve.py            진입점
  paths.py            greenalgae 경로를 그대로 쓰고 APP_DIR·PORT 만 새로 정한다
  api/
    payload.py        색인 → 화면 페이로드
    server.py         HTTP 라우팅
    weather.py        기상청 실황 · 예보 · ASOS — 비행 적기 창 · 녹조 신호 · 비행일 꼬리표
  app/
    index.html
    css/  tokens.css     ★ 실측 토큰 (근거는 docs/UI.md)
          base.css       리셋 · 머리 · GNB · 푸터
          components.css 히어로 · 도넛 · 칩 · 표 · 슬라이더 · 모달
          responsive.css 960 / 560 / 인쇄
    js/   util.js        DOM · 숫자 · 색
          state.js       상태 한 벌 + 그리기 훅
          hero.js        히어로 · 3분할 · 촬영시각
          weather.js     기상 — 전망 블록 · 촬영 적기 타일 · 비행별 날씨 줄 · 설정 › 기상청 API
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
  하나뿐입니다. `greenalgae/detect/infer.py` 로 AI 를 구우면 켜집니다.
- **웹폰트를 안 받습니다.** Pretendard 가 설치돼 있으면 쓰고 아니면 맑은 고딕으로 내려갑니다.
- Leaflet 과 VWorld 타일은 외부에서 받습니다(greenalgae 과 같은 의존).
