/* 상태 한 벌. 화면 조각들이 전부 이것 하나를 본다.
 *
 * 조작부를 두 벌 만들면 값이 갈라진다 — greenalgae 이 `ctlHTML`/`bindCtl` 한 벌로 푼 문제와
 * 같다(docs/SERVICE.md). 여기서는 아예 상태를 하나만 두고, 바뀌면 `render()` 가
 * 관련 조각을 전부 다시 그린다. */
'use strict';

var S = {
  cfg: null,          /* /api/config — 눈금·등급·레벨 (서버가 진실) */
  series: null,       /* /api/series — 모든 촬영일 요약 */
  st: null,           /* /api/status — 지금 보는 촬영일 */
  ops: null,          /* /api/ops    — 인력·장비·지시 */

  date: null,         /* 지금 보는 촬영일 */
  tab: 'now',         /* 화면 id — nav.js:PAGES */
  cat: 'field',       /* 갈래 — field · make · model · setup · about */
  pipe: null,         /* /api/pipeline — 촬영일별 산출 단계 */
  settings: null,     /* /api/settings — 경로·임계값·감시구역 (읽기) */
  models: null,       /* /api/models */
  regions: null,      /* /api/regions — 지역 목록 · 통계 */
  setup: null,        /* /api/setup — 설치 상태 */
  sitesCfg: null,     /* /api/sites — 감시구역 목록 (경보 통계는 색인 블록 sites) */
  siteAdd: false,     /* 지도 클릭으로 지점 추가 중 */
  setupPick: { profile: 'all', variant: null, open: {} },
  method: null,       /* 지금 보는 판정 — 화면 칩은 ai(후처리 후) · ai_raw(후처리 전) 둘 */
  noneOn: false,      /* 「원본」 — 판정 레이어 숨김 */
  shore: '0',         /* '0' 그대로 · '10' 물가 10 m 제외 */
  base: 'esri',       /* 배경 — 목록은 mapview.js:BASES (esri 기본 · VWorld 는 legacy) */
  rgb: false,         /* 드론 원본 — 정사영상을 판정 아래 깔고, 지도 클릭 → 그 자리 원본 사진 한 장 */
  onModalClose: null, /* detail.js:closeModal 이 한 번 부르고 비운다 */
  spots: true,        /* 핫스팟 말풍선 */
  sites: true,        /* 감시구역 말풍선 */
  opacity: 0.85,

  trendKind: 'act',   /* act · severe · both */
  trendView: 'chart', /* both · chart · table — 표는 비행 이력 목록이 대신한다 */
  siteView: 'now',    /* now · max */
  opsView: 'ticket',

  _hooks: [],
};

/** 지금 촬영일의 주 판정 블록. */
function blk(mid) {
  if (!S.st) return null;
  return S.st.methods[mid || S.method || S.st.primary] || null;
}
/** 그 판정의 눈금 (`grade.spec`). */
function scaleOf(mid) {
  if (!S.cfg) return null;
  var m = S.cfg.methods.filter(function (x) { return x.id === (mid || S.method); })[0];
  return m ? m.scale : null;
}
function methodSpec(mid) {
  if (!S.cfg) return null;
  return S.cfg.methods.filter(function (x) { return x.id === (mid || S.method); })[0] || null;
}
function skipReason(mid) {
  return (S.st && S.st.skipped && S.st.skipped[mid]) || null;
}

/** 그리기 훅 등록 — 각 조각이 자기를 어떻게 다시 그리는지만 안다. */
/* nodataOk — 「아직 산출 전」 촬영일을 골랐을 때도 도는 조각.
 * 나머지는 안 돌린다: 그 조각들은 S.st 를 먹는데 지금 그것이 없다. 억지로 돌리면
 * 직전 촬영일 화면이 그대로 남아 이 날 것처럼 읽힌다 — 없는 것보다 나쁘다. */
function hook(fn, nodataOk) { if (nodataOk) fn.nodataOk = 1; S._hooks.push(fn); }
function render() {
  var none = !S.st;
  /* 표시는 #pane-now 에 단다 — 범위 클래스(.nr)가 거기 붙어 있어서,
     body 에 달면 범위를 씌운 규칙이 하나도 안 걸린다 (web/tools/cssscope.py). */
  var pane = document.getElementById('pane-now');
  if (pane) pane.classList.toggle('nodata', none);
  for (var i = 0; i < S._hooks.length; i++) {
    if (none && !S._hooks[i].nodataOk) continue;
    try { S._hooks[i](); } catch (e) { console.error('render hook', e); }
  }
}

/* ── 불러오기 ────────────────────────────────────────────────────── */
function loadConfig() {
  return get('api/config').then(function (c) {
    S.cfg = c;
    if (window.NURI) NURI.region = c.region;      /* 뷰어 같은 곁 모듈이 지도 중심을 읽는다 */
    S.method = S.method || c.primary;
    return c;
  });
}
function loadSeries() {
  return get('api/series').then(function (s) { S.series = s; return s; });
}
function loadSites() {
  return get('api/sites').then(function (r) { S.sitesCfg = r.sites || []; return S.sitesCfg; })
    .catch(function () { S.sitesCfg = S.sitesCfg || []; return S.sitesCfg; });
}
function loadOps() {
  return get('api/ops').then(function (o) { S.ops = o; return o; }).catch(function () {
    S.ops = { crew: [], assets: [], tickets: [] };
    return S.ops;
  });
}
/* 아직 색인이 없는 촬영일이면 서버가 404 를 낸다 — 그것은 오류가 아니라 상태다.
 * S.st 를 비우고 날짜만 옮긴다. 현황이 그 자리에 「실행」 판을 띄운다 (renderNoData). */
function loadDate(d) {
  return get('api/status?date=' + encodeURIComponent(d)).then(function (st) {
    S.st = st;
    S.date = d;
    /* 화면의 판정 칩은 AI 둘(후처리 후 ai · 전 ai_raw)뿐이다 — 보던 것이 없으면 AI 쪽으로 */
    if (!st.methods[S.method] || (S.method !== 'ai' && S.method !== 'ai_raw')) {
      S.method = st.methods.ai ? 'ai' : st.methods.ai_raw ? 'ai_raw' : st.primary;
      S.noneOn = !st.methods.ai && !st.methods.ai_raw;
    }
    /* 물가 깎은 그림이 없으면 안 깎은 쪽으로 */
    var png = (blk() || {}).png || {};
    if (S.shore !== '0' && !png[S.shore]) S.shore = '0';
    return st;
  }).catch(function (e) {
    /* 404 = 색인 없음 = 「산출 전」(상태). 그 밖(500 · 네트워크)은 오류다 — 산출 전으로
       둔갑시키면 상황실이 멀쩡한 촬영일을 다시 산출한다 (2026-09-06). */
    if (!/→ 404$/.test(String(e && e.message))) throw e;
    S.st = null;
    S.date = d;
    return null;
  });
}
