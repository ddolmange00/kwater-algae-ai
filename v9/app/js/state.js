/* 상태 한 벌. 화면 조각들이 전부 이것 하나를 본다.
 *
 * 조작부를 두 벌 만들면 값이 갈라진다 — v8 이 `ctlHTML`/`bindCtl` 한 벌로 푼 문제와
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
  settings: null,     /* /api/settings — 경로·임계값·감시지점 (읽기) */
  models: null,       /* /api/models */
  regions: null,      /* /api/regions — 지역 목록 · 통계 */
  setup: null,        /* /api/setup — 설치 상태 */
  setupPick: { profile: 'all', variant: null, open: {} },
  method: null,       /* 지금 보는 판정 (ndci · ai · chla) */
  shore: '0',         /* '0' 그대로 · '10' 물가 10 m 제외 */
  base: 'sat',        /* 배경 — 목록은 mapview.js:BASES (sat·sathy·base·night·esri·none) */
  rgb: false,         /* 드론 원본 RGB 를 판정 아래 깔까 */
  spots: true,        /* 핫스팟 말풍선 */
  sites: true,        /* 감시지점 말풍선 */
  opacity: 0.85,

  trendKind: 'act',   /* act · severe · both */
  trendView: 'both',  /* both · chart · table */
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
/** 이 촬영일에서 쓸 수 있는 판정만. 색인이 뺀 것(`skipped`)은 여기서 빠진다. */
function usableMethods() {
  if (!S.cfg || !S.st) return [];
  return S.cfg.methods.filter(function (m) { return !!S.st.methods[m.id]; });
}
function skipReason(mid) {
  return (S.st && S.st.skipped && S.st.skipped[mid]) || null;
}
function isDemo() { return !!(S.st && S.st.demo); }

/** 그리기 훅 등록 — 각 조각이 자기를 어떻게 다시 그리는지만 안다. */
function hook(fn) { S._hooks.push(fn); }
function render() {
  for (var i = 0; i < S._hooks.length; i++) {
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
function loadOps() {
  return get('api/ops').then(function (o) { S.ops = o; return o; }).catch(function () {
    S.ops = { crew: [], assets: [], tickets: [] };
    return S.ops;
  });
}
function loadDate(d) {
  return get('api/status?date=' + encodeURIComponent(d)).then(function (st) {
    S.st = st;
    S.date = d;
    /* 이 촬영일에 없는 판정을 보고 있었으면 주 판정으로 되돌린다 */
    if (!st.methods[S.method]) S.method = st.primary;
    /* 물가 깎은 그림이 없으면 안 깎은 쪽으로 */
    var png = (blk() || {}).png || {};
    if (S.shore !== '0' && !png[S.shore]) S.shore = '0';
    return st;
  });
}
