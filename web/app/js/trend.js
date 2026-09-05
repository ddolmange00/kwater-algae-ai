/* 면적 추이 — 기상청 「시간별 예보」 자리.
 *
 * 원본은 왼쪽 라벨 기둥 + 가로 스크롤 슬라이더이고, 기온 한 줄만 Highcharts 라인이며
 * 나머지(체감·강수확률·바람·습도)는 글자 행이다. 맨 아래에 영향 색 띠가 깔린다.
 * 보기 모드가 셋이다 — 복합 / 차트만 / 표만 (.view-composite/.view-chart/.view-table).
 *
 * 우리는 차트를 **SVG 로 직접 그린다.** Highcharts 를 안 쓰는 이유는 둘이다:
 * 수자원공사 PC 는 사내망이라 CDN 을 못 받고, 점이 다섯 개면 라이브러리가 할 일이 없다.
 *
 * 차트와 아래 표는 **열 중심이 맞아야** 한다 — 안 맞으면 어느 점이 어느 날인지
 * 눈으로 못 잇는다. 그래서 둘이 같은 열 폭을 쓰고 가로 스크롤을 공유한다. */
'use strict';

var TREND_ROWS = [
  { key: 'head',   lbl: '날짜',   h: 42 },
  { key: 'act',    lbl: '대응',   h: 30 },
  { key: 'severe', lbl: '심각',   h: 30 },
  { key: 'vmax',   lbl: '최고',   h: 30 },
  { key: 'alert',  lbl: '경보',   h: 30 },
];

function px(name, fallback) {
  var v = getComputedStyle(document.documentElement).getPropertyValue(name).trim();
  var n = parseFloat(v);
  return isNaN(n) ? fallback : n;
}
function gutter() { return px('--w-lbl', 64); }

/**
 * 열 폭 — 남는 폭이 있으면 나눠 갖고, 좁으면 최소폭을 지키고 가로로 넘긴다.
 *
 * 원본은 열 폭이 고정이라 넓은 화면에서 오른쪽이 휑하게 남는다. 촬영일이 다섯인
 * 우리는 그 여백이 화면의 절반이 되므로 채운다. **차트와 표가 같은 값을 써야**
 * 점과 날짜가 세로로 이어진다 — 그래서 함수 하나로 둔다.
 */
function fitColW(n, wrapEl) {
  var min = window.innerWidth <= 960 ? 78 : 92;
  var avail = (wrapEl ? wrapEl.clientWidth : window.innerWidth) - gutter() - 2;
  if (!n || avail <= 0) return min;
  return Math.max(min, Math.floor(avail / n));
}

/** 사람이 읽는 눈금 간격 — 1·2·2.5·5 × 10ⁿ 중 raw 이상인 가장 작은 것. */
function niceStep(raw) {
  if (!(raw > 0)) return 1;
  var p = Math.pow(10, Math.floor(Math.log(raw) / Math.LN10));
  var m = raw / p;
  var f = m <= 1 ? 1 : m <= 2 ? 2 : m <= 2.5 ? 2.5 : m <= 5 ? 5 : 10;
  return f * p;
}

/* ── 차트 ────────────────────────────────────────────────────────── */
function trendChart(rows, cw) {
  var g = gutter(), W = g + rows.length * cw, H = 210;
  var top = 26, bot = 172;

  var kinds = S.trendKind === 'both' ? ['act', 'severe']
            : [S.trendKind];
  var COLOR = { act: '#0b5fa5', severe: '#e52b27' };
  var NAME  = { act: '대응 대상', severe: '심각' };

  var all = [];
  kinds.forEach(function (k) {
    rows.forEach(function (r) { all.push(r[k === 'act' ? 'act_ha' : 'severe_ha'] || 0); });
  });
  /* 눈금은 사람이 읽는 수로 끊는다. 최댓값을 5로 올림해 4등분하면 22.5·7.5 같은
   * 수가 나와 축이 읽히지 않는다 — 1·2·2.5·5 계열에서 간격을 먼저 고르고
   * 그 배수로 위를 정한다. */
  var peak = Math.max.apply(null, all.concat([0.4]));
  var step = niceStep(peak / 4);
  var ticks = Math.max(2, Math.ceil(peak / step));
  var hi = step * ticks;

  function X(i) { return g + i * cw + cw / 2; }
  function Y(v) { return bot - (v / hi) * (bot - top); }

  var s = '<svg class="chart" viewBox="0 0 ' + W + ' ' + H + '" width="' + W + '" height="' + H
        + '" role="img" aria-label="촬영일별 면적 추이">';

  /* 가로 눈금 — step 단위로 (개수는 값 범위가 정한다) */
  var nd = step >= 1 ? 0 : step >= 0.1 ? 1 : 2;
  for (var t = 0; t <= ticks; t++) {
    var v = step * t, y = Y(v);
    s += '<line class="axis" x1="' + g + '" y1="' + y.toFixed(1) + '" x2="' + W
       + '" y2="' + y.toFixed(1) + '"' + (t ? ' stroke-dasharray="2 3"' : '') + '/>';
    s += '<text class="glabel" x="' + (g - 6) + '" y="' + (y + 3.5).toFixed(1)
       + '" text-anchor="end">' + v.toFixed(nd) + '</text>';
  }
  s += '<text class="glabel" x="' + (g - 6) + '" y="' + (top - 10)
     + '" text-anchor="end">ha</text>';

  kinds.forEach(function (k) {
    var f = k === 'act' ? 'act_ha' : 'severe_ha';
    var pts = rows.map(function (r, i) { return [X(i), Y(r[f] || 0)]; });
    var d = pts.map(function (p, i) {
      return (i ? 'L' : 'M') + p[0].toFixed(1) + ' ' + p[1].toFixed(1);
    }).join(' ');
    if (pts.length > 1) {
      s += '<path class="area" d="' + d + ' L' + pts[pts.length - 1][0].toFixed(1)
         + ' ' + bot + ' L' + pts[0][0].toFixed(1) + ' ' + bot + ' Z" fill="'
         + COLOR[k] + '"/>';
    }
    s += '<path class="line" d="' + d + '" stroke="' + COLOR[k] + '"/>';
    pts.forEach(function (p, i) {
      var val = rows[i][f] || 0;
      s += '<circle class="pt" cx="' + p[0].toFixed(1) + '" cy="' + p[1].toFixed(1)
         + '" r="4.5" fill="' + COLOR[k] + '"/>';
      if (kinds.length === 1 || k === 'act') {
        s += '<text class="ptlbl" x="' + p[0].toFixed(1) + '" y="'
           + (p[1] - 10).toFixed(1) + '">' + ha(val) + '</text>';
      }
    });
  });

  /* 범례 */
  var lx = g + 4;
  kinds.forEach(function (k) {
    s += '<rect x="' + lx + '" y="' + (H - 20) + '" width="12" height="3" rx="1.5" fill="'
       + COLOR[k] + '"/>'
       + '<text class="glabel" x="' + (lx + 17) + '" y="' + (H - 14) + '">'
       + NAME[k] + '</text>';
    lx += 78;
  });
  s += '</svg>';
  return s;
}

/* ── 아래 표 ─────────────────────────────────────────────────────── */
function trendGrid(rows, cw) {
  var box = clear($('trend-grid'));
  var tpl = TREND_ROWS.map(function (r) { return r.h + 'px'; }).join(' ');

  var lbl = el('div', 'fcol lbl');
  lbl.style.gridTemplateRows = tpl;
  TREND_ROWS.forEach(function (r) {
    var u = (r.key === 'act' || r.key === 'severe') ? '<small>ha</small>' : '';
    lbl.appendChild(cell('', esc(r.lbl) + u));
  });
  box.appendChild(lbl);

  var sc = scaleOf();
  rows.forEach(function (r) {
    var col = el('div', 'fcol data click' + (r.date === S.date ? ' now' : ''));
    col.style.gridTemplateRows = tpl;
    col.style.width = cw + 'px';
    col.appendChild(cell('head', md(r.date) + '<small>(' + weekday(r.date) + ')</small>'));
    col.appendChild(cell('', ha(r.act_ha)));
    col.appendChild(cell(r.severe_ha > 0 ? '' : 'dim', ha(r.severe_ha)));
    col.appendChild(cell('', fixVal(r.value && r.value.max, sc)));

    col.appendChild(cell('', r.alert
      ? '<span class="lvband" style="background:var(--lv-' + r.alert + ')">'
        + esc(r.alert) + '</span>'
      : '<span class="lvband none">—</span>'));

    on(col, 'click', function () { goDate(r.date); });
    box.appendChild(col);
  });
}

/* 면적 추이의 구간 — **자료에 있는 연도**로 만든다.
 *
 * 통계 화면의 「올해 · 최근 30일」을 그대로 쓸 수는 없었다. 여기 자료는 2022 년
 * 11 일자에 2023 년 1 일자라, 「올해」를 누르면 점이 하나만 남는다.
 *
 * 그리고 연도를 나눌 실익이 크다 — 20230904 하나가 48 ha 라 눈금이 60 까지 늘어나
 * 2022 년 값(0.17~8.30)이 전부 바닥에 깔린다. 해를 갈라 봐야 그 해의 오르내림이
 * 보인다. 촬영일이 한 해뿐이면 버튼을 아예 안 그린다. */
function trendYears(rows) {
  var ys = [];
  rows.forEach(function (r) {
    var y = String(r.date).slice(0, 4);
    if (ys.indexOf(y) < 0) ys.push(y);
  });
  return ys.sort().reverse();
}

function renderTrendRange(rows) {
  var box = $('trend-range');
  if (!box) return;
  var ys = trendYears(rows);
  if (ys.length < 2) { box.hidden = true; box.innerHTML = ''; return; }
  box.hidden = false;
  var cur = S.trendRange || 'all';
  if (cur !== 'all' && ys.indexOf(cur) < 0) { cur = S.trendRange = 'all'; }
  box.innerHTML = ['all'].concat(ys).map(function (v) {
    return '<button data-v="' + v + '"' + (v === cur ? ' class="on"' : '') + '>'
      + (v === 'all' ? '전체' : v + '년') + '</button>';
  }).join('');
  Array.prototype.forEach.call(box.children, function (b) {
    on(b, 'click', function () { S.trendRange = b.dataset.v; renderTrend(); });
  });
}

function trendRows(rows) {
  var v = S.trendRange || 'all';
  return v === 'all' ? rows
    : rows.filter(function (r) { return String(r.date).slice(0, 4) === v; });
}

function renderTrend() {
  var all = (S.series && S.series.series) || [];
  renderTrendRange(all);
  var rows = trendRows(all);
  var chartBox = $('trend-chart'), gridWrap = $('trend-grid-wrap');

  if (!rows.length) {
    chartBox.innerHTML = '<div class="empty"><b>촬영일 없음</b>'
      + '촬영일 2일 이상 시 추이 표시</div>';
    gridWrap.hidden = true;
    return;
  }

  var showChart = S.trendView !== 'table';
  var showTable = S.trendView !== 'chart';
  var cw = fitColW(rows.length, gridWrap.parentNode || gridWrap);

  if (showChart) {
    chartBox.innerHTML = '<div class="gridwrap" id="trend-chart-scroll" '
      + 'style="border-bottom:0">' + trendChart(rows, cw) + '</div>';
  } else {
    chartBox.innerHTML = '';
  }
  gridWrap.hidden = !showTable;
  if (showTable) trendGrid(rows, cw);

  /* 차트와 표의 가로 스크롤을 묶는다 — 열이 어긋나면 점과 날짜가 안 이어진다 */
  var a = $('trend-chart-scroll'), b = gridWrap;
  if (a && b && showTable) {
    var lock = false;
    function sync(from, to) {
      return function () {
        if (lock) return;
        lock = true; to.scrollLeft = from.scrollLeft;
        requestAnimationFrame(function () { lock = false; });
      };
    }
    a.addEventListener('scroll', sync(a, b));
    b.addEventListener('scroll', sync(b, a));
    requestAnimationFrame(function () { a.scrollLeft = b.scrollLeft = b.scrollWidth; });
  } else if (b && showTable) {
    requestAnimationFrame(function () { b.scrollLeft = b.scrollWidth; });
  }

  if (rows.length === 1) {
    chartBox.insertAdjacentHTML('beforeend',
      '<p class="tbl-note">촬영일 1일 · 추이(비행 간 증감)는 촬영일 2일 이상 시 표시 · '
      + '추가 산출: <code>python greenalgae/build.py &lt;날짜&gt;</code></p>');
  }
}

/* ── 통계 · 예측 ─────────────────────────────────────────────────────
 * 자료는 /api/trend (web/api/trend.py) 하나. 통계는 비행마다 잰 값 그대로(날짜가 열),
 * 예측은 그 값으로 내린 판단(중기예보 결 — 실측 셋 | 오늘 | 예상 셋) 이다. 현황 아래
 * 「전망」은 예측 화면의 요약이다. 판 마크업은 여기서 만든다 (index.html 은 다른 손이 고치는 중). */
/* 보고 있는 촬영일을 넘긴다 (2026-09-05). 안 넘기면 서버가 언제나 마지막 촬영일로
 * 답해서, 날짜를 옮겨도 예측·도달·지속이 한 글자도 안 바뀌었다. 날짜가 바뀌면
 * 받아 둔 값도 버려야 한다 — 안 그러면 첫 번째 날짜 것이 계속 붙어 있는다. */
/* 이 값이 어느 촬영일 기준인가. 서버가 `asof` 로 알려 준다 — 없으면 옛 동작(최신). */
function asOf(t) { return (t && (t.asof || t.latest)) || ''; }

function loadTrend() {
  var d = S.date || '';
  if (S.trend && S.trendFor === d) return Promise.resolve(S.trend);
  return get('api/trend' + (d ? '?date=' + encodeURIComponent(d) : ''))
    .then(function (t) { S.trend = t; S.trendFor = d; return t; });
}

/* 구역 표식 — 넓이가 곧 크기. 바깥 원 = 짙음이상, 속 원 = 심각. 색은 그날 최고 등급 */
function blobGlyph(act, severe, maxAct, color, dashed, size) {
  var R = 44, r1 = Math.max(9, Math.sqrt((act || 0) / (maxAct || 1)) * R), r2 = Math.max(0, Math.sqrt((severe || 0) / (maxAct || 1)) * R);
  return '<svg class="fc-glyph" viewBox="0 0 100 100" style="width:' + (size || 84) + 'px;height:' + (size || 84) + 'px" aria-hidden="true">'
    + '<circle cx="50" cy="50" r="' + r1.toFixed(1) + '" fill="' + color + '" fill-opacity="' + (dashed ? '.18' : '.28') + '" stroke="' + color + '" stroke-width="2"' + (dashed ? ' stroke-dasharray="5 4"' : '') + '/>'
    + (r2 > 1 ? '<circle cx="50" cy="50" r="' + r2.toFixed(1) + '" fill="var(--danger)" fill-opacity="' + (dashed ? '.35' : '.8') + '"' + (dashed ? ' stroke="var(--danger)" stroke-dasharray="4 3"' : '') + '/>' : '')
    + '</svg>';
}
function lvBadge(alert, n) {
  return alert ? '<span class="lv" style="background:var(--lv-' + esc(alert) + ')">' + esc(alert) + (n ? ' · ' + n + '건' : '') + '</span>' : '<span class="dim">경보 없음</span>';
}
function dateLabel(d, yr) { return d.slice(0, 4) === yr ? md(d) : d.slice(2, 4) + '.' + md(d); }
var VD = { worse2: ['↗', 'worse'], worse1: ['↗', 'worse1'], same: ['→', 'same'], better: ['↘', 'better'], unknown: ['?', 'none'] };
function confTxt(v) { return v === 'high' ? '신뢰 높음' : v === 'mid' ? '신뢰 보통' : v === 'low' ? '신뢰 낮음' : '판단 보류'; }
function goMap(lat, lon) { setPage('now'); setTimeout(function () { if (window.map) map.setView([lat, lon], 16); }, 120); }

/* 비행 카드 — 실측 */
function flightCard(r, maxAct, sc, yr, last) {
  var c = gradeHex(r.grade_max || 0, sc, S.cfg.ramp);
  return '<button class="fc-card' + (last ? ' now' : '') + '" data-d="' + esc(r.date) + '" title="' + ymd(r.date) + ' 현황">'
    + '<span class="fc-d"><b>' + dateLabel(r.date, yr) + '</b><small>' + weekday(r.date) + (last ? ' · 최신' : '') + '</small></span>'
    + blobGlyph(r.act, r.severe, maxAct, c)
    + '<span class="fc-g"><i style="background:' + c + '"></i>' + esc(S.cfg.grade_names[r.grade_max || 0]) + '</span>'
    + '<span class="fc-n"><b>' + ha(r.act) + '</b><small>ha</small></span>'
    + '<span class="fc-s">심각 <b>' + ha(r.severe) + '</b></span>'
    + '<span class="fc-a">' + lvBadge(r.alert, r.alert_n) + '</span></button>';
}
/* 예상 카드 — 멀수록 옅게. usable 아니면 「비행 1회 더」 */
function horizonCard(h, i, fc, maxAct, sc) {
  var cls = 'fc-card fc-fore h' + i + (h.usable ? '' : ' none');
  if (!h.usable) {
    return '<div class="' + cls + '"><span class="fc-d"><b>+' + h.days + '일</b><small>' + md(h.date) + ' · 예상</small></span>'
      + '<span class="fc-why">범위가 너무 넓다<br><b>비행 1회 더</b> 쌓이면 다시 판단</span></div>';
  }
  var g = h.severe.mid >= 0.5 ? 4 : h.act.mid >= 0.5 ? 3 : 0, c = gradeHex(g, sc, S.cfg.ramp);
  var DIR = { up: ['↗', '확산'], down: ['↘', '감소'], flat: ['→', '비슷'] }[fc.dir || 'flat'];
  return '<div class="' + cls + ' ' + (fc.dir || 'flat') + '"><span class="fc-d"><b>+' + h.days + '일</b><small>' + md(h.date) + ' · 예상</small></span>'
    + blobGlyph(h.act.mid, h.severe.mid, maxAct, c, true)
    + '<span class="fc-g dir"><b>' + DIR[0] + '</b>' + DIR[1] + '</span>'
    + '<span class="fc-n"><b>' + ha(h.act.lo) + '~' + ha(h.act.hi) + '</b><small>ha</small></span>'
    + '<span class="fc-s">심각 <b>' + ha(h.severe.lo) + '~' + ha(h.severe.hi) + '</b></span>'
    + '<span class="fc-a"><span class="dim">' + (fc.model === 'exp' ? fc.level + ' % 구간' : '단순 연장') + '</span></span></div>';
}
function timeline(t, past, future) {
  var rows = (t.series || []).slice(-past), sc = scaleOf(), yr = asOf(t).slice(0, 4), fc = t.forecast;
  var hs = fc ? fc.horizons.slice(0, future) : [];
  var maxAct = Math.max.apply(null, rows.map(function (r) { return r.act; }).concat(hs.filter(function (h) { return h.usable; }).map(function (h) { return h.act.mid; }), [0.1]));
  var html = rows.map(function (r, i) { return flightCard(r, maxAct, sc, yr, i === rows.length - 1); }).join('');
  html += '<div class="fc-today" aria-hidden="true"><span>오늘</span><i></i></div>';
  if (fc) html += hs.map(function (h, i) { return horizonCard(h, i, fc, maxAct, sc); }).join('');
  else html += '<div class="fc-card fc-fore none"><span class="fc-d"><b>예상</b><small>없음</small></span><span class="fc-why">' + esc(t.forecast_why || (t.max_days || 30) + '일 안 비행 2회부터') + '</span></div>';
  return '<div class="fc-row">' + html + '</div>';
}
function bindCards(box) {
  Array.prototype.forEach.call(box.querySelectorAll('.fc-card[data-d]'), function (b) { on(b, 'click', function () { goDate(b.dataset.d); }); });
}
var ADV_ICON = { go: 'flag', plan: 'flag', watch: 'flag', ok: 'check', flight: 'play', site: 'pin', zone: 'pin', crew: 'users', yoy: 'calendar' };
function adviceTiles(t, extra) {
  return '<div class="fc-adv">' + (extra || '') + (t.advice || []).map(function (a) {
    return '<div class="fc-tile' + (a.level ? ' hot' : '') + '"' + (a.level ? ' style="--c:var(--lv-' + esc(a.level) + ')"' : '') + '>'
      + '<span class="ic">' + ico(ADV_ICON[a.kind] || 'flag') + '</span>'
      + '<span class="tx"><span class="k">' + esc(a.title) + '</span><b>' + esc(a.text) + '</b></span></div>';
  }).join('') + '</div>';
}

/* ── 현황 — 왼쪽(지도 아래) 「최근 비행 · 예상」 표 · 오른쪽(현황판 아래) 「예측」 문장 ─────
 * 둘 다 통계·예측 화면의 요약이다. 같은 표 부품(kg)을 쓴다. */
function renderForecast() {
  var t = S.trend;
  // 받아 둔 것이 **다른 촬영일 것**이면 그리지 말고 다시 받는다 — 날짜를 옮겼는데
  // 예측만 옛 날짜 것으로 남아 있으면 어느 쪽이 맞는지 화면에서 가릴 수 없다.
  if (!t || S.trendFor !== (S.date || '')) { loadTrend().then(renderForecast); return; }
  var hotSec = $('hot-list') && $('hot-list').closest('section'), siteSec = $('site-tbl') && $('site-tbl').closest('section');
  var L = $('now-stats');
  if (!L && hotSec) { L = el('section', 'sec'); L.id = 'now-stats'; hotSec.insertAdjacentElement('afterend', L); }
  if (L) {
    var head = '<div class="kg-sec"><h2>최근 비행 · 예상</h2><a href="#stats" class="fc-more">통계 ' + ico('chev') + '</a></div>';
    if (!t.n) { L.innerHTML = head + '<div class="empty"><b>비행 없음</b>산출 › 촬영일에서 전처리·산출하면 채워집니다</div>'; }
    else {
      var past = (t.series || []).slice(-3), fc = t.forecast, h0 = fc && fc.horizons[0], yr = asOf(t).slice(0, 4);
      var cols = past.map(function (r) { return { kind: 'real', r: r }; }); if (h0) cols.push({ kind: 'fore', h: h0 });
      var n = cols.length, LBL = 86, wrap = el('div', 'kg-wrap'); L.innerHTML = head; L.appendChild(wrap);
      var cw = kgCols(wrap, n, LBL), sty = ' style="grid-template-columns:' + LBL + 'px repeat(' + n + ',' + cw + 'px)"';
      var g = '<div class="kg kg-sm"' + sty + '>';
      g += kgRow('구분', cols.map(function (c, i) { return c.kind === 'real' ? kgHead(c.r.date, weekday(c.r.date) + (i === past.length - 1 ? ' · 최신' : c.r.date.slice(0, 4) !== yr ? ' · ' + (yr - c.r.date.slice(0, 4)) + '년 전' : ''), i === past.length - 1)
        : { html: '<b>+' + c.h.days + '일</b><small>예상</small>', cls: 'head fore' + (c.h.usable ? '' : ' weak') }; }), 'head');
      g += '<div class="kg-l tall">짙음이상 <small>ha</small></div><div class="kg-c line" style="grid-column: 2 / span ' + n + '">'
        + kgLine(cols.map(function (c) { return c.kind === 'real' ? { v: c.r.act } : c.h.usable ? { fore: true, lo: c.h.act.lo, mid: c.h.act.mid, hi: c.h.act.hi } : null; }), cw, '#005EB8', 96) + '</div>';
      g += kgRow('심각 <small>ha</small>', cols.map(function (c) { return c.kind === 'real' ? '<b class="red">' + ha(c.r.severe) + '</b>' : { html: c.h.usable ? '<b class="red">' + ha(c.h.severe.lo) + '~' + ha(c.h.severe.hi) + '</b>' : '<span class="dim">—</span>', cls: 'fore' }; }));
      g += kgRow('단계', cols.map(function (c) {
        if (c.kind === 'real') return { html: '<i style="background:' + (c.r.alert ? 'var(--lv-' + esc(c.r.alert) + ')' : 'var(--soft)') + '"></i><span>' + esc(c.r.alert || '') + '</span>', cls: 'band' };
        var lv = !c.h.usable ? null : c.h.severe.mid >= 3 ? '2단계' : c.h.act.mid >= 20 ? '1단계' : null;
        return { html: '<i style="background:' + (lv ? 'var(--lv-' + lv + ')' : 'var(--soft)') + ';opacity:.55"></i><span>' + (lv ? lv + ' 예상' : '') + '</span>', cls: 'band fore' };
      }), 'last');
      g += '</div>';
      wrap.innerHTML = g;
      var tl = el('div', 'kg-today'); tl.style.left = (LBL + past.length * cw) + 'px'; tl.innerHTML = '<span>오늘</span>';
      wrap.querySelector('.kg').appendChild(tl);
    }
    L.insertAdjacentHTML('beforeend', wxBlock(renderForecast)); bindWxSetup(L);   /* 기상청 실황 · 3일 · 촬영 창 (weather.js) */
    on(L.querySelector('.fc-more'), 'click', function (e) { e.preventDefault(); setPage('stats'); });
  }
  var R = $('now-forecast');
  if (!R && siteSec) { R = el('section', 'sec nf'); R.id = 'now-forecast'; siteSec.insertAdjacentElement('afterend', R); }
  if (!R) return;
  var v = t.verdict, fc2 = t.forecast, h1 = fc2 && fc2.horizons[0], us = h1 && h1.usable, d = v ? (VD[v.level] || VD.unknown) : VD.unknown;
  var html = '<div class="kg-sec"><h2>예측</h2><a href="#forecast" class="fc-more">자세히 ' + ico('chev') + '</a></div>';
  if (!t.n) html += '<div class="empty"><b>비행 없음</b>비행이 쌓이면 판단이 생깁니다</div>';
  else {
    var a0 = (t.advice || [])[0];
    html += '<div class="nf-v ' + d[1] + '"><p><b>' + esc(v ? v.horizon : '다음 비행') + '</b>은 <strong>' + esc(v ? v.text : '판단 보류') + '</strong></p>'
      + '<div class="nf-n"><span>짙음이상 <b class="blue">' + (us ? ha(h1.act.lo) + '~' + ha(h1.act.hi) : '—') + '</b><small>ha</small></span>'
      + '<span>심각 <b class="red">' + (us ? ha(h1.severe.lo) + '~' + ha(h1.severe.hi) : '—') + '</b><small>ha</small></span>'
      + '<span class="conf">' + confTxt(v && v.confidence) + '</span></div>'
      + (a0 ? '<div class="nf-a">' + (a0.level ? '<span class="kg-lv" style="background:var(--lv-' + esc(a0.level) + ')">' + esc(a0.level) + '</span>' : '') + '<b>' + esc(a0.title) + '</b><span>' + esc(a0.text) + '</span></div>' : '')
      + '</div>';
  }
  R.innerHTML = html;
  on(R.querySelector('.fc-more'), 'click', function (e) { e.preventDefault(); setPage('forecast'); });
}
hook(renderForecast);

/* ── 통계 · 예측 — 날씨누리 예보 표 결 ────────────────────────────────
 * 열은 비행(과거)·예상(미래), 행은 지표. 가운데 선 그래프 한 줄, 맨 아래 단계 색 띠.
 * 카드도 그림도 없다 — 숫자는 표에서 정확히 읽힌다. */
function kgCols(box, n, lbl) {
  var avail = Math.max(300, (box.clientWidth || 1000) - lbl - 2);
  return Math.max(104, Math.min(240, Math.floor(avail / n)));
}
/* 한 줄 — 라벨 + 셀들. cells[i] = {html, cls} 또는 문자열 */
function kgRow(label, cells, cls, h) {
  var s = '<div class="kg-l' + (cls ? ' ' + cls : '') + '"' + (h ? ' style="height:' + h + 'px"' : '') + '>' + label + '</div>';
  cells.forEach(function (c) {
    var o = typeof c === 'string' ? { html: c } : c;
    s += '<div class="kg-c' + (o.cls ? ' ' + o.cls : '') + (cls ? ' ' + cls : '') + '"' + (h ? ' style="height:' + h + 'px"' : '') + '>' + o.html + '</div>';
  });
  return s;
}
/* 선 그래프 한 줄 — 점(실측) · 점선+띠(예상). vals[i] = {v} | {lo,mid,hi,fore:true} | null */
function kgLine(vals, cw, color, H) {
  var n = vals.length, W = n * cw; H = H || 120;
  var top = 22, bot = H - 22;
  var all = [];
  vals.forEach(function (x) { if (!x) return; if (x.fore) { all.push(x.hi); } else all.push(x.v); });
  var max = Math.max.apply(null, all.concat([0.1]));
  var X = function (i) { return i * cw + cw / 2; }, Y = function (v) { return bot - (v / max) * (bot - top); };
  var s = '<svg viewBox="0 0 ' + W + ' ' + H + '" width="' + W + '" height="' + H + '" class="kg-svg">';
  var real = [], fore = [];
  vals.forEach(function (x, i) { if (!x) return; (x.fore ? fore : real).push([i, x]); });
  /* 예상 띠 */
  if (fore.length) {
    var last = real.length ? real[real.length - 1] : null;
    var band = [];
    if (last) band.push([X(last[0]), Y(last[1].v)]);
    fore.forEach(function (f) { band.push([X(f[0]), Y(f[1].hi)]); });
    for (var k = fore.length - 1; k >= 0; k--) band.push([X(fore[k][0]), Y(fore[k][1].lo)]);
    if (last) band.push([X(last[0]), Y(last[1].v)]);
    s += '<path d="M' + band.map(function (p) { return p[0].toFixed(1) + ' ' + p[1].toFixed(1); }).join(' L') + ' Z" fill="' + color + '" fill-opacity=".12"/>';
    var dl = (last ? [[X(last[0]), Y(last[1].v)]] : []).concat(fore.map(function (f) { return [X(f[0]), Y(f[1].mid)]; }));
    s += '<path d="M' + dl.map(function (p) { return p[0].toFixed(1) + ' ' + p[1].toFixed(1); }).join(' L') + '" fill="none" stroke="' + color + '" stroke-width="2" stroke-dasharray="5 4"/>';
    fore.forEach(function (f) {
      s += '<circle cx="' + X(f[0]).toFixed(1) + '" cy="' + Y(f[1].mid).toFixed(1) + '" r="4" fill="#fff" stroke="' + color + '" stroke-width="2"/>'
        + '<text x="' + X(f[0]).toFixed(1) + '" y="' + (Y(f[1].hi) - 8).toFixed(1) + '" text-anchor="middle" class="kg-v fore">' + ha(f[1].lo) + '~' + ha(f[1].hi) + '</text>';
    });
  }
  if (real.length > 1) s += '<path d="M' + real.map(function (r) { return X(r[0]).toFixed(1) + ' ' + Y(r[1].v).toFixed(1); }).join(' L') + '" fill="none" stroke="' + color + '" stroke-width="2"/>';
  real.forEach(function (r, k) {
    var lastOne = k === real.length - 1;
    s += '<circle cx="' + X(r[0]).toFixed(1) + '" cy="' + Y(r[1].v).toFixed(1) + '" r="' + (lastOne ? 5 : 4) + '" fill="' + color + '"/>'
      + '<text x="' + X(r[0]).toFixed(1) + '" y="' + (Y(r[1].v) - 10).toFixed(1) + '" text-anchor="middle" class="kg-v' + (lastOne ? ' now' : '') + '">' + ha(r[1].v) + '</text>';
  });
  s += '</svg>';
  return s;
}
function kgHead(date, sub, now) {
  return { html: '<b>' + ymd(date) + '</b><small>' + sub + '</small>', cls: 'head' + (now ? ' now' : '') };
}
function lvCell(alert, n) {
  return alert ? '<span class="kg-lv" style="background:var(--lv-' + esc(alert) + ')">' + esc(alert) + (n ? ' ' + n : '') + '</span>' : '<span class="dim">—</span>';
}
function gradeCell(g, sc) {
  return '<i class="kg-dot" style="background:' + gradeHex(g || 0, sc, S.cfg.ramp) + '"></i>' + esc(S.cfg.grade_names[g || 0]);
}

/* ── 통계 ─────────────────────────────────────────────────────────── */
function ensureStatsPane() {
  if ($('pane-stats')) return;
  var pane = el('div', 'tabpane nr'); pane.id = 'pane-stats'; pane.hidden = true;
  pane.innerHTML = '<div class="kg-head"><h1>통계</h1><span class="sub" id="sgt-top"></span>'
    + '<div class="tbl-seg" id="sgt-range"><button data-v="all" class="on">전체</button><button data-v="year">올해</button><button data-v="30d">최근 30일</button></div></div>'
    + '<section class="sec"><div class="kg-sec"><h2>비행별 요약</h2><span class="sub" id="sgt-sub"></span></div><div class="kg-wrap" id="kg-sum"></div></section>'
    + '<section class="sec"><div class="kg-sec"><h2>비행별 상세</h2></div><div class="kg-wrap" id="kg-detail"></div></section>'
    + '<section class="sec"><div class="kg-sec"><h2>자주 생기는 자리</h2><span class="sub" id="fq-sub"></span></div><div id="st-freq"></div></section>';
  $('pane-hist').insertAdjacentElement('afterend', pane);
  Array.prototype.forEach.call($('sgt-range').children, function (b) {
    on(b, 'click', function () {
      S.statsRange = b.dataset.v;
      Array.prototype.forEach.call($('sgt-range').children, function (x) { x.classList.toggle('on', x === b); });
      renderStatsGrid();
    });
  });
}
function statsRows(t) {
  var rows = t.flights || [], latest = t.latest || '';
  if (S.statsRange === 'year') rows = rows.filter(function (r) { return r.date.slice(0, 4) === latest.slice(0, 4); });
  if (S.statsRange === '30d') rows = rows.filter(function (r) { return daysBetween(r.date, latest) <= 30; });
  return rows;
}
function daysBetween(a, b) {
  var A = new Date(+a.slice(0, 4), +a.slice(4, 6) - 1, +a.slice(6)), B = new Date(+b.slice(0, 4), +b.slice(4, 6) - 1, +b.slice(6));
  return Math.round((B - A) / 86400000);
}
function renderStatsGrid() {
  var t = S.trend, sum = $('kg-sum'), det = $('kg-detail');
  if (!t || !sum) return;
  var rows = statsRows(t), sc = scaleOf(), yr = asOf(t).slice(0, 4), n = rows.length;
  $('sgt-sub').textContent = n ? n + '회' : '';
  $('sgt-top').textContent = t.latest ? ymd(rows[0] ? rows[0].date : t.latest) + ' ~ ' + ymd(t.latest) : '';
  if (!n) { sum.innerHTML = det.innerHTML = '<div class="empty"><b>비행 없음</b>' + (t.n ? '기간을 넓히십시오' : '산출 › 촬영일에서 전처리·산출하면 채워집니다') + '</div>'; return; }
  var LBL = 104, cw = kgCols(sum, n, LBL), sty = ' style="grid-template-columns:' + LBL + 'px repeat(' + n + ',' + cw + 'px)"';
  var subOf = function (r, i) { return weekday(r.date) + (i === n - 1 ? ' · 최신' : r.date.slice(0, 4) !== yr ? ' · ' + (yr - r.date.slice(0, 4)) + '년 전' : ''); };
  var maxJ = Math.max.apply(null, rows.map(function (r) { return r.judged; }).concat([0.1]));

  /* 요약 — 일별 예보 자리 */
  var h = '<div class="kg"' + sty + '>';
  h += kgRow('촬영일', rows.map(function (r, i) { return kgHead(r.date, subOf(r, i), i === n - 1); }), 'head');
  h += kgRow('등급', rows.map(function (r) { return gradeCell(r.grade_max, sc); }));
  h += kgRow('짙음이상 <small>ha</small>', rows.map(function (r) { return '<b class="blue">' + ha(r.act) + '</b>'; }));
  h += kgRow('심각 <small>ha</small>', rows.map(function (r) { return '<b class="red">' + ha(r.severe) + '</b>'; }));
  h += kgRow('직전 대비', rows.map(function (r) { return r.d_act == null ? '<span class="dim">—</span>' : '<b class="' + (r.d_act > 0 ? 'up' : r.d_act < 0 ? 'down' : '') + '">' + (r.d_act > 0 ? '+' : '') + ha(r.d_act) + '</b>' + (r.days ? '<small>/' + r.days + '일</small>' : ''); }));
  h += kgRow('경보', rows.map(function (r) { return lvCell(r.alert, r.alert_n); }), 'last');
  h += '</div>';
  sum.innerHTML = h;

  /* 상세 — 시간별 예보 자리 */
  var g = '<div class="kg"' + sty + '>';
  g += kgRow('촬영일', rows.map(function (r, i) { return kgHead(r.date, subOf(r, i), i === n - 1); }), 'head');
  g += kgRow('판정 사진', rows.map(function (r) { return { html: '<button class="kg-pic" data-d="' + esc(r.date) + '" title="' + ymd(r.date) + ' 현황"><img alt="" loading="lazy" src="api/preview?date=' + esc(r.date) + '&w=200&h=100" onerror="this.parentNode.classList.add(\'none\')"><span class="ph">—</span></button>', cls: 'pic' }; }), '', 84);
  g += '<div class="kg-l tall">짙음이상 <small>ha</small></div><div class="kg-c line" style="grid-column: 2 / span ' + n + '">' + kgLine(rows.map(function (r) { return { v: r.act }; }), cw, '#005EB8', 120) + '</div>';
  g += kgRow('심각 <small>ha</small>', rows.map(function (r) { return '<b class="red">' + ha(r.severe) + '</b>'; }));
  g += kgRow('등급 구성', rows.map(function (r) {
    var gh = r.grade_ha || [];
    return { html: '<span class="kg-bar" style="width:' + Math.round(100 * r.judged / maxJ) + '%">' + gh.map(function (v, k) { return v ? '<i style="width:' + (100 * v / (r.judged || 1)).toFixed(1) + '%;background:' + (k ? gradeHex(k, sc, S.cfg.ramp) : 'var(--line-2)') + '" title="' + esc(S.cfg.grade_names[k]) + ' ' + ha(v) + ' ha"></i>' : ''; }).join('') + '</span>', cls: 'bar' };
  }));
  g += kgRow('물 · 판정 <small>ha</small>', rows.map(function (r) { return ha(r.water) + ' <small>·</small> ' + ha(r.judged); }));
  g += kgRow('구역 · 최대 <small>ha</small>', rows.map(function (r) { return r.spots + ' <small>·</small> ' + ha(r.spot_max); }));
  g += kgRow('겹침 · 범위', rows.map(function (r) { return (r.count_median != null ? r.count_median : '—') + ' <small>·</small> ' + (r.cov_frac != null ? Math.round(r.cov_frac * 100) + '%' : '—'); }));
  g += wxKgRow(rows, renderStatsGrid);                     /* 그날 날씨 — 기상청 ASOS (weather.js) */
  g += kgRow('경보', rows.map(function (r) { return lvCell(r.alert, r.alert_n); }));
  g += kgRow('단계', rows.map(function (r) { return { html: r.alert ? '<span>' + esc(r.alert) + '</span>' : '', cls: 'band' + (r.alert ? ' on' : ''), }; }).map(function (c, i) { c.html = '<i style="background:' + (rows[i].alert ? 'var(--lv-' + esc(rows[i].alert) + ')' : 'var(--soft)') + '"></i>' + c.html; return c; }), 'last');
  g += '</div><div class="kg-legend">' + S.cfg.grade_names.map(function (nm, k) { return '<span><i style="background:' + (k ? gradeHex(k, sc, S.cfg.ramp) : 'var(--line-2)') + '"></i>' + esc(nm) + '</span>'; }).join('') + '<span class="sp"></span>' + (S.cfg.levels || []).slice().reverse().map(function (l) { return '<span><i style="background:var(--lv-' + esc(l) + ')"></i>' + esc(l) + '</span>'; }).join('') + '</div>';
  det.innerHTML = g;
  Array.prototype.forEach.call(det.querySelectorAll('.kg-pic'), function (b) { on(b, 'click', function () { goDate(b.dataset.d); }); });
}
/* 자주 생기는 자리 — 표 */
function freqList(t) {
  var rows = t.frequent || [];
  if (!rows.length) return '<div class="st-empty">' + ((t.n || 0) < 2 ? '비행 2회부터 · 지금 ' + (t.n || 0) + '회' : '두 비행 이상 겹친 자리 없음') + '</div>';
  return '<table class="tbl kg-tbl"><thead><tr><th></th><th class="l">위치</th><th class="l">좌표</th><th>비행 중 발생</th><th>평균 <small>ha</small></th><th>최대 <small>ha</small></th><th>마지막</th><th class="l">감시구역</th><th></th></tr></thead><tbody>'
    + rows.map(function (x, i) {
      return '<tr class="' + (x.covered ? '' : 'cand') + '"><td class="num"><b>' + (i + 1) + '</b></td><td class="l"><b>' + esc(x.where ? x.where.text : '') + '</b></td><td class="l mono">' + x.lat.toFixed(4) + ', ' + x.lon.toFixed(4) + '</td>'
        + '<td class="num"><span class="kg-mini"><i style="width:' + Math.round(x.share * 100) + '%"></i></span><b>' + x.flights + '</b> / ' + x.total + '</td>'
        + '<td class="num">' + ha(x.mean_ha) + '</td><td class="num">' + ha(x.max_ha) + '</td><td class="num">' + ymd(x.last) + '</td>'
        + '<td class="l">' + (x.covered ? '<span class="ok">' + esc(x.covered) + '</span>' : '<span class="no">없음 · 후보</span>') + '</td>'
        + '<td class="act">' + (x.covered ? '' : '<button class="btn btn-sm btn-go" data-reg="' + x.lat + ',' + x.lon + '">감시구역으로 등록</button>') + '<button class="btn btn-sm" data-go="' + x.lat + ',' + x.lon + '">지도</button></td></tr>';
    }).join('') + '</tbody></table>';
}
function renderStats() {
  var t = S.trend;
  if (!t) return;
  renderStatsGrid();
  var f = $('st-freq');
  $('fq-sub').textContent = (t.frequent || []).length ? (t.frequent || []).filter(function (x) { return !x.covered; }).length + '곳 감시구역 후보' : '';
  f.innerHTML = freqList(t);
  Array.prototype.forEach.call(f.querySelectorAll('[data-go]'), function (b) { on(b, 'click', function () { var ll = b.dataset.go.split(',').map(Number); goMap(ll[0], ll[1]); }); });
  Array.prototype.forEach.call(f.querySelectorAll('[data-reg]'), function (b) { on(b, 'click', function () { var ll = b.dataset.reg.split(',').map(Number); siteForm(null, { lat: ll[0], lng: ll[1] }); }); });
}
PAGES.stats.enter = function () {
  ensureStatsPane();
  $('pane-stats').hidden = false;
  loadTrend().then(function () { setTimeout(renderStats, 30); });
};

/* ── 예측 — 판정 문장 · 근거 표 · 실측+예상 표 · 모형 표 · 권고 표 ─────────── */
function ensureForecastPane() {
  if ($('pane-forecast')) return;
  var pane = el('div', 'tabpane nr'); pane.id = 'pane-forecast'; pane.hidden = true;
  pane.innerHTML = '<div class="kg-head"><h1>예측</h1><span class="sub" id="fp-sub"></span></div>'
    + '<div id="fp-verdict"></div>'
    + '<section class="sec"><div class="kg-sec"><h2>실측 · 예상</h2></div><div class="kg-wrap" id="fp-grid"></div></section>'
    + '<div class="fp-two"><section class="sec"><div class="kg-sec"><h2>근거</h2><span class="sub" id="fp-model"></span></div><div id="fp-why"></div></section>'
    + '<section class="sec"><div class="kg-sec"><h2>권고</h2></div><div id="fp-todo"></div></section></div>';
  ($('pane-stats') || $('pane-hist')).insertAdjacentElement('afterend', pane);
}
function renderForecastPage() {
  var t = S.trend;
  if (!t) return;
  var v = t.verdict, fc = t.forecast, sc = scaleOf();
  /* 「무엇을 기준으로 낸 값인가」를 밝힌다. 예전에는 늘 최신 비행을 적었는데, 서버가
     날짜별로 답하게 된 뒤로는(2026-09-05) 8월을 보면서 「10월 비행 기준」이라 적혔다. */
  $('fp-sub').textContent = t.asof
    ? ymd(t.asof) + ' 비행 기준' + (t.latest && t.latest !== t.asof ? ' · 최신은 ' + ymd(t.latest) : '')
    : '';
  var box = $('fp-verdict');
  if (!t.n) { box.innerHTML = '<div class="empty"><b>비행 없음</b>산출 › 촬영일에서 전처리·산출하면 채워집니다</div>'; $('fp-grid').innerHTML = $('fp-why').innerHTML = $('fp-model').innerHTML = $('fp-todo').innerHTML = ''; return; }
  var d = v ? (VD[v.level] || VD.unknown) : VD.unknown, h0 = fc && fc.horizons[0], us = h0 && h0.usable;
  var rs = t.reach && t.reach.severe, sites = (t.reach && t.reach.sites) || [];
  box.innerHTML = '<div class="fp-v ' + d[1] + '"><div class="fp-vl"><span class="k">판정</span>'
    + '<p><b>' + esc(v ? v.horizon : '다음 비행') + '</b>은 <strong>' + esc(v ? v.text : '판단 보류') + '</strong>'
    + (v && v.sub ? ' <span class="dim">— ' + esc(v.sub) + '</span>' : '') + '</p>'
    + '<span class="conf">' + confTxt(v && v.confidence) + (v && v.conf_text ? ' · ' + esc(v.conf_text) : '') + '</span></div>'
    + '<dl class="fp-vn"><div><dt>짙음이상 예상</dt><dd class="blue">' + (us ? ha(h0.act.lo) + '~' + ha(h0.act.hi) : '—') + ' <small>ha</small></dd></div>'
    + '<div><dt>심각 예상</dt><dd class="red">' + (us ? ha(h0.severe.lo) + '~' + ha(h0.severe.hi) : '—') + ' <small>ha</small></dd></div>'
    + '<div><dt>2단계 <small>심각 ' + (rs ? rs.thr : 3) + ' ha</small></dt><dd>' + (rs ? (rs.state === 'already' ? '이미 넘음' : rs.state === 'days' ? rs.days + '일 뒤' : '줄어드는 중') : '—') + '</dd></div>'
    + '<div><dt>3단계 <small>감시구역 안 심각</small></dt><dd class="' + (sites.length ? '' : 'dim') + '">' + (sites.length ? (sites.some(function (x) { return x.state === 'already'; }) ? '감시구역 안' : sites.some(function (x) { return x.state === 'days'; }) ? Math.min.apply(null, sites.filter(function (x) { return x.state === 'days'; }).map(function (x) { return x.days; })) + '일 뒤 접근' : '접근 없음') : '감시구역 미등록') + '</dd></div></dl></div>';

  /* 실측 + 예상 표 */
  var grid = $('fp-grid'), past = (t.series || []).slice(-4), hs = fc ? fc.horizons : [];
  var cols = past.map(function (r) { return { kind: 'real', r: r }; }).concat(hs.map(function (h) { return { kind: 'fore', h: h }; }));
  var n = cols.length, LBL = 104, cw = kgCols(grid, n, LBL), yr = asOf(t).slice(0, 4);
  var sty = ' style="grid-template-columns:' + LBL + 'px repeat(' + n + ',' + cw + 'px)"';
  var todayAt = past.length;
  var cell = function (c, fnReal, fnFore, cls) { return { html: c.kind === 'real' ? fnReal(c.r) : fnFore(c.h), cls: (cls || '') + (c.kind === 'fore' ? ' fore' : '') }; };
  var g = '<div class="kg fp-kg"' + sty + ' data-today="' + todayAt + '">';
  g += kgRow('구분', cols.map(function (c, i) {
    return c.kind === 'real' ? kgHead(c.r.date, weekday(c.r.date) + (i === past.length - 1 ? ' · 최신' : c.r.date.slice(0, 4) !== yr ? ' · ' + (yr - c.r.date.slice(0, 4)) + '년 전' : ''), i === past.length - 1)
      : { html: '<b>+' + c.h.days + '일</b><small>' + md(c.h.date) + ' 예상</small>', cls: 'head fore' + (c.h.usable ? '' : ' weak') };
  }), 'head');
  g += '<div class="kg-l tall">짙음이상 <small>ha</small></div><div class="kg-c line" style="grid-column: 2 / span ' + n + '">'
    + kgLine(cols.map(function (c) { return c.kind === 'real' ? { v: c.r.act } : c.h.usable ? { fore: true, lo: c.h.act.lo, mid: c.h.act.mid, hi: c.h.act.hi } : null; }), cw, '#005EB8', 130) + '</div>';
  g += kgRow('짙음이상 <small>ha</small>', cols.map(function (c) { return cell(c, function (r) { return '<b class="blue">' + ha(r.act) + '</b>'; }, function (h) { return h.usable ? '<b class="blue">' + ha(h.act.lo) + '~' + ha(h.act.hi) + '</b>' : '<span class="dim">—</span>'; }); }));
  g += kgRow('심각 <small>ha</small>', cols.map(function (c) { return cell(c, function (r) { return '<b class="red">' + ha(r.severe) + '</b>'; }, function (h) { return h.usable ? '<b class="red">' + ha(h.severe.lo) + '~' + ha(h.severe.hi) + '</b>' : '<span class="dim">—</span>'; }); }));
  g += kgRow('단계', cols.map(function (c) {
    if (c.kind === 'real') return { html: '<i style="background:' + (c.r.alert ? 'var(--lv-' + esc(c.r.alert) + ')' : 'var(--soft)') + '"></i><span>' + esc(c.r.alert || '') + '</span>', cls: 'band' };
    var lv = !c.h.usable ? null : c.h.severe.mid >= 3 ? '2단계' : c.h.act.mid >= 20 ? '1단계' : null;
    return { html: '<i style="background:' + (lv ? 'var(--lv-' + lv + ')' : 'var(--soft)') + ';opacity:.55"></i><span>' + (lv ? lv + ' 예상' : c.h.usable ? '' : '비행 1회 더') + '</span>', cls: 'band fore' };
  }), 'last');
  g += '</div>';
  grid.innerHTML = g;
  /* 오늘 선 — 실측 마지막 열의 오른쪽 경계 */
  var tl = el('div', 'kg-today'); tl.style.left = (LBL + todayAt * cw) + 'px'; tl.innerHTML = '<span>오늘</span>';
  grid.querySelector('.kg').appendChild(tl);

  /* 근거 표 */
  var why = (v && v.why) || [];
  $('fp-why').innerHTML = why.length ? '<table class="tbl kg-tbl"><tbody>' + why.map(function (w, i) {
    return '<tr><th class="l">' + (i + 1) + '</th><td class="l">' + esc(w) + '</td></tr>';
  }).join('') + '</tbody></table>' : '<div class="st-empty">근거 없음 — 비행이 더 필요하다</div>';
  /* 모형 한 줄 */
  $('fp-model').textContent = fc
    ? (fc.model === 'exp' ? '지수 성장 모형 · 최근 ' + fc.n + '회 · ' + fc.level + ' % 예측구간 · R² ' + fc.stats.act.r2 : '단순 연장 · 비행 ' + fc.n + '회')
    : (t.forecast_why || '');
  /* 권고 표 */
  var todo = $('fp-todo');
  todo.innerHTML = '<table class="tbl kg-tbl"><tbody>' + (t.advice || []).slice(0, 4).map(function (a) {
    var act = '';
    if ((a.kind === 'go' || a.kind === 'plan') && a.hot) act = '<button class="btn btn-sm btn-go" data-go="' + a.hot.lat + ',' + a.hot.lon + '">지도에서 보기</button>';
    else if (a.kind === 'zone') act = '<button class="btn btn-sm" data-stats="1">통계에서 등록</button>';
    else if (a.kind === 'crew' && a.lat != null) act = '<button class="btn btn-sm" data-go="' + a.lat + ',' + a.lon + '">지도</button>';
    return '<tr><th class="l">' + esc(a.title) + '</th><td class="l">' + (a.level ? '<span class="kg-lv" style="background:var(--lv-' + esc(a.level) + ')">' + esc(a.level) + '</span> ' : '') + esc(a.text) + '</td><td class="act">' + act + '</td></tr>';
  }).join('') + '</tbody></table>';
  Array.prototype.forEach.call(todo.querySelectorAll('[data-go]'), function (b) { on(b, 'click', function () { var ll = b.dataset.go.split(',').map(Number); goMap(ll[0], ll[1]); }); });
  Array.prototype.forEach.call(todo.querySelectorAll('[data-stats]'), function (b) { on(b, 'click', function () { setPage('stats'); }); });
}
PAGES.forecast.enter = function () {
  ensureForecastPane();
  $('pane-forecast').hidden = false;
  loadTrend().then(function () { setTimeout(renderForecastPage, 30); });
};
