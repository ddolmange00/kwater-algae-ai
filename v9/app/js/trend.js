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

function renderTrend() {
  var rows = (S.series && S.series.series) || [];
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
      + '추가 산출: <code>python v8/build.py &lt;날짜&gt;</code></p>');
  }
}

/* ── 통계 · 예측 ─────────────────────────────────────────────────────
 * 자료는 /api/trend (v9/api/trend.py) 하나. 통계는 비행마다 잰 값 그대로(날짜가 열),
 * 예측은 그 값으로 내린 판단(중기예보 결 — 실측 셋 | 오늘 | 예상 셋) 이다. 현황 아래
 * 「전망」은 예측 화면의 요약이다. 판 마크업은 여기서 만든다 (index.html 은 다른 손이 고치는 중). */
function loadTrend() { return get('api/trend').then(function (t) { S.trend = t; return t; }); }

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
  var rows = (t.series || []).slice(-past), sc = scaleOf(), yr = t.latest ? t.latest.slice(0, 4) : '', fc = t.forecast;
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

/* ── 현황 — 왼쪽(지도 아래) 「최근 비행 · 예상」 · 오른쪽(현황판 아래) 「예측」 요약 ─────
 * 둘 다 통계·예측 화면의 요약이다. 카드는 통계로, 판정 상자는 예측으로 이어진다. */
function renderForecast() {
  var t = S.trend;
  if (!t) { loadTrend().then(renderForecast); return; }
  var legend = $('legend'), siteSec = $('site-tbl') && $('site-tbl').closest('section');
  /* 왼쪽 — 최근 비행 셋 | 오늘 | 예상 하나 */
  var L = $('now-stats');
  if (!L && legend) { L = el('section', 'sec fc'); L.id = 'now-stats'; legend.insertAdjacentElement('afterend', L); }
  if (L) {
    L.innerHTML = '<div class="sec-head"><h2>최근 비행 · 예상</h2><span class="sub">오늘 선 오른쪽은 추세 연장</span>'
      + '<div class="right"><a href="#stats" class="fc-more">통계 ' + ico('chev') + '</a></div></div>'
      + (t.n ? timeline(t, 3, 1) : '<div class="empty"><b>비행 없음</b>산출 › 촬영일에서 구우면 채워집니다</div>')
      + wxBlock(renderForecast);                              /* 기상청 실황 · 3일 · 촬영 창 · 녹조 신호 (weather.js) */
    bindCards(L); bindWxSetup(L);
    on(L.querySelector('.fc-more'), 'click', function (e) { e.preventDefault(); setPage('stats'); });
  }
  /* 오른쪽 — 판정 상자 + 할 일 셋 */
  var R = $('now-forecast');
  if (!R && siteSec) { R = el('section', 'sec nf'); R.id = 'now-forecast'; siteSec.insertAdjacentElement('afterend', R); }
  if (!R) return;
  var v = t.verdict, fc = t.forecast, h0 = fc && fc.horizons[0], us = h0 && h0.usable;
  var d = v ? (VD[v.level] || VD.unknown) : VD.unknown;
  var html = '<div class="sec-head"><h2>예측</h2><div class="right"><a href="#forecast" class="fc-more">자세히 ' + ico('chev') + '</a></div></div>';
  if (!t.n) {
    html += '<div class="empty"><b>비행 없음</b>비행이 쌓이면 판단이 생깁니다</div>';
  } else {
    html += '<div class="nf-card ' + d[1] + '">'
      + '<div class="nf-h"><b class="arrow">' + d[0] + '</b><div><span class="h">' + esc(v ? v.horizon : '다음 비행') + '은</span><strong>' + esc(v ? v.text : '판단 보류') + '</strong></div></div>'
      + '<div class="nf-n"><span>짙음이상 <b class="num">' + (us ? ha(h0.act.lo) + '~' + ha(h0.act.hi) : '—') + '</b><small>ha</small></span>'
      + '<span>심각 <b class="num red">' + (us ? ha(h0.severe.lo) + '~' + ha(h0.severe.hi) : '—') + '</b><small>ha</small></span>'
      + '<span class="conf">' + confTxt(v && v.confidence) + '</span></div>'
      + (v && v.why && v.why.length ? '<p class="nf-why">' + esc(v.why[0]) + '</p>' : '')
      + '</div>';
    html += '<div class="nf-todo">' + wxTile('fp-todo') + (t.advice || []).slice(0, 3).map(function (a) {
      return '<div class="fp-todo' + (a.level ? ' hot' : '') + '"' + (a.level ? ' style="--c:var(--lv-' + esc(a.level) + ')"' : '') + '>'
        + '<span class="ic">' + ico(ADV_ICON[a.kind] || 'flag') + '</span><div class="tx"><span class="k">' + esc(a.title) + '</span><b>' + esc(a.text) + '</b></div></div>';
    }).join('') + '</div>';
  }
  R.innerHTML = html;
  on(R.querySelector('.fc-more'), 'click', function (e) { e.preventDefault(); setPage('forecast'); });
}
hook(renderForecast);

/* ── 통계 — 날짜가 열, 지표가 행 (날씨누리 시간별 예보의 열 정렬) ───────── */
function ensureStatsPane() {
  if ($('pane-stats')) return;
  var pane = el('div', 'tabpane nr'); pane.id = 'pane-stats'; pane.hidden = true;
  pane.innerHTML = '<div class="sgt-head"><h1>통계</h1><span class="sub">비행마다 잰 값 그대로 · 날짜가 열</span>'
    + '<div class="tbl-seg" id="sgt-range"><button data-v="all" class="on">전체</button><button data-v="year">올해</button><button data-v="30d">최근 30일</button></div></div>'
    + '<section class="sec"><div class="sec-head"><h2>비행별 기록</h2><span class="sub" id="sgt-sub"></span></div><div class="sgt-wrap" id="sgt-grid"></div></section>'
    + '<section class="sec"><div class="sec-head"><h2>자주 생기는 자리</h2><span class="sub">모든 비행의 구역을 300 m 자리로 묶음 · 감시구역이 없는 자리는 후보</span></div><div id="st-freq"></div></section>';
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
  var t = S.trend, box = $('sgt-grid');
  if (!t || !box) return;
  var rows = statsRows(t), sc = scaleOf(), yr = t.latest ? t.latest.slice(0, 4) : '';
  $('sgt-sub').textContent = rows.length ? rows.length + '회 · 왼쪽이 과거' : '';
  if (!rows.length) { box.innerHTML = '<div class="empty"><b>비행 없음</b>' + (t.n ? '기간을 넓히십시오' : '산출 › 촬영일에서 구우면 채워집니다') + '</div>'; return; }
  var n = rows.length, LBL = 132, avail = Math.max(300, box.clientWidth - LBL - 2);
  var cw = Math.max(150, Math.min(280, Math.floor(avail / n)));
  var maxAct = Math.max.apply(null, rows.map(function (r) { return r.act; }).concat([0.1]));
  var maxJ = Math.max.apply(null, rows.map(function (r) { return r.judged; }).concat([0.1]));
  var col = function (i, cls, html) { return '<div class="sgt-c' + (i === n - 1 ? ' now' : '') + (cls ? ' ' + cls : '') + '">' + html + '</div>'; };
  var lbl = function (html, cls) { return '<div class="sgt-l' + (cls ? ' ' + cls : '') + '">' + html + '</div>'; };
  var html = '<div class="sgt" style="grid-template-columns:' + LBL + 'px repeat(' + n + ',' + cw + 'px)">';
  /* 촬영일 */
  html += lbl('촬영일', 'head') + rows.map(function (r, i) {
    return col(i, 'head', '<b class="num">' + ymd(r.date) + '</b><small>' + weekday(r.date) + (i === n - 1 ? ' · 최신' : r.date.slice(0, 4) !== yr ? ' · ' + (yr - r.date.slice(0, 4)) + '년 전' : '') + '</small>');
  }).join('');
  /* 판정 사진 */
  html += lbl('판정 사진') + rows.map(function (r, i) {
    return col(i, 'pic', '<button class="sgt-pic" data-d="' + esc(r.date) + '" title="' + ymd(r.date) + ' 현황"><img alt="" loading="lazy" src="api/preview?date=' + esc(r.date) + '&w=260&h=120" onerror="this.parentNode.classList.add(\'none\')"><span class="ph">—</span></button>');
  }).join('');
  /* 짙음이상 — 선이 열 위에 얹힌다 */
  var W = n * cw, H = 140, top = 26, bot = 118;
  var Y = function (v) { return bot - (v / maxAct) * (bot - top); };
  var pts = rows.map(function (r, i) { return [i * cw + cw / 2, Y(r.act)]; });
  var svg = '<svg viewBox="0 0 ' + W + ' ' + H + '" width="' + W + '" height="' + H + '" class="sgt-line">'
    + '<line x1="0" y1="' + bot + '" x2="' + W + '" y2="' + bot + '" stroke="var(--line)"/>'
    + (pts.length > 1 ? '<path d="M' + pts.map(function (p) { return p[0].toFixed(1) + ' ' + p[1].toFixed(1); }).join(' L') + ' L' + pts[n - 1][0].toFixed(1) + ' ' + bot + ' L' + pts[0][0].toFixed(1) + ' ' + bot + ' Z" fill="var(--sky)" fill-opacity=".08"/>'
      + '<path d="M' + pts.map(function (p) { return p[0].toFixed(1) + ' ' + p[1].toFixed(1); }).join(' L') + '" fill="none" stroke="var(--sky)" stroke-width="2.5"/>' : '')
    + pts.map(function (p, i) { return '<circle cx="' + p[0].toFixed(1) + '" cy="' + p[1].toFixed(1) + '" r="' + (i === n - 1 ? 6 : 5) + '" fill="var(--sky)"/>'
      + '<text x="' + p[0].toFixed(1) + '" y="' + (p[1] - 12).toFixed(1) + '" text-anchor="middle" class="sgt-v' + (i === n - 1 ? ' now' : '') + '">' + ha(rows[i].act) + '</text>'; }).join('')
    + '</svg>';
  html += lbl('짙음이상 <small>ha</small>') + '<div class="sgt-c line" style="grid-column: 2 / span ' + n + '">' + svg + '</div>';
  /* 심각 */
  html += lbl('심각 <small>ha</small>') + rows.map(function (r, i) { return col(i, '', '<b class="num red">' + ha(r.severe) + '</b>'); }).join('');
  /* 등급 구성 — 판정된 물을 등급으로 */
  html += lbl('등급 구성') + rows.map(function (r, i) {
    var g = r.grade_ha || [];
    return col(i, 'bar', '<span class="sgt-bar" style="width:' + Math.round(100 * r.judged / maxJ) + '%">' + g.map(function (v, k) {
      return v ? '<i style="width:' + (100 * v / (r.judged || 1)).toFixed(1) + '%;background:' + (k ? gradeHex(k, sc, S.cfg.ramp) : 'var(--line-2)') + '" title="' + esc(S.cfg.grade_names[k]) + ' ' + ha(v) + ' ha"></i>' : '';
    }).join('') + '</span><small>판정 ' + ha(r.judged) + ' ha</small>');
  }).join('');
  /* 구역 */
  html += lbl('구역 수 · 최대') + rows.map(function (r, i) { return col(i, '', '<b class="num">' + r.spots + '</b><small>곳 · </small><b class="num">' + ha(r.spot_max) + '</b><small>ha</small>'); }).join('');
  /* 품질 */
  html += lbl('겹침 · 범위') + rows.map(function (r, i) { return col(i, 'q', '<b class="num">' + (r.count_median != null ? r.count_median : '—') + '</b><small>장 · </small><b class="num">' + (r.cov_frac != null ? Math.round(r.cov_frac * 100) : '—') + '</b><small>%</small>'); }).join('');
  /* 날씨 — 기상청 ASOS 그날 일자료 (weather.js) */
  html += wxStatsRow(rows, lbl, col, renderStatsGrid);
  /* 경보 */
  html += lbl('경보', 'last') + rows.map(function (r, i) { return col(i, 'last', lvBadge(r.alert, r.alert_n)); }).join('');
  html += '</div><div class="sgt-legend">' + S.cfg.grade_names.map(function (nm, k) { return '<span><i style="background:' + (k ? gradeHex(k, sc, S.cfg.ramp) : 'var(--line-2)') + '"></i>' + esc(nm) + '</span>'; }).join('') + '</div>';
  box.innerHTML = html;
  Array.prototype.forEach.call(box.querySelectorAll('.sgt-pic'), function (b) { on(b, 'click', function () { goDate(b.dataset.d); }); });
}
/* 자주 생기는 자리 — 어디인지가 먼저 (썸네일 · 방위·거리) */
function freqList(t) {
  var rows = t.frequent || [];
  if (!rows.length) return '<div class="st-empty">' + ((t.n || 0) < 2 ? '비행 2회부터 · 지금 ' + (t.n || 0) + '회' : '두 비행 이상 겹친 자리 없음') + '</div>';
  return '<div class="fq-list">' + rows.map(function (x, i) {
    return '<div class="fq-row' + (x.covered ? '' : ' cand') + '">'
      + '<span class="fq-pic"><img alt="" loading="lazy" src="api/preview?date=' + esc(x.last) + '&w=200&h=120&lat=' + x.lat + '&lon=' + x.lon + '&r=300" onerror="this.parentNode.classList.add(\'none\')"><span class="no">' + (i + 1) + '</span></span>'
      + '<div class="fq-where"><b>' + esc(x.where ? x.where.text : '') + '</b><small>' + x.lat.toFixed(4) + ', ' + x.lon.toFixed(4) + '</small></div>'
      + '<div class="fq-stat"><div class="row"><span class="bar"><i style="width:' + Math.round(x.share * 100) + '%"></i></span><b class="num">' + x.total + '비행 중 ' + x.flights + '회</b></div>'
      + '<small>평균 ' + ha(x.mean_ha) + ' ha · 최대 ' + ha(x.max_ha) + ' ha · 마지막 ' + ymd(x.last) + '</small></div>'
      + '<div class="fq-site">' + (x.covered ? '감시구역 <b class="ok">「' + esc(x.covered) + '」 안</b>' : '감시구역 <b class="no">없음</b>') + '</div>'
      + '<div class="fq-act">' + (x.covered ? '' : '<button class="btn btn-sm btn-go" data-reg="' + x.lat + ',' + x.lon + '">감시구역으로 등록</button>') + '<button class="btn btn-sm" data-go="' + x.lat + ',' + x.lon + '">지도</button></div>'
      + '</div>';
  }).join('') + '</div>';
}
function renderStats() {
  var t = S.trend;
  if (!t) return;
  renderStatsGrid();
  var f = $('st-freq');
  f.innerHTML = freqList(t);
  Array.prototype.forEach.call(f.querySelectorAll('[data-go]'), function (b) { on(b, 'click', function () { var ll = b.dataset.go.split(',').map(Number); goMap(ll[0], ll[1]); }); });
  Array.prototype.forEach.call(f.querySelectorAll('[data-reg]'), function (b) { on(b, 'click', function () { var ll = b.dataset.reg.split(',').map(Number); siteForm(null, { lat: ll[0], lng: ll[1] }); }); });
}
PAGES.stats.enter = function () {
  ensureStatsPane();
  $('pane-stats').hidden = false;
  loadTrend().then(function () { setTimeout(renderStats, 30); });   /* 숨겨진 채로 잰 폭은 0 이다 */
};

/* ── 예측 — 판정 · 실측 셋 | 오늘 | 예상 셋 · 왜 · 그래서 ────────────── */
function ensureForecastPane() {
  if ($('pane-forecast')) return;
  var pane = el('div', 'tabpane nr'); pane.id = 'pane-forecast'; pane.hidden = true;
  pane.innerHTML = '<div class="sgt-head"><h1>예측</h1><span class="sub" id="fp-sub"></span></div>'
    + '<div id="fp-verdict"></div>'
    + '<section class="sec"><div class="sec-head"><h2>비행 · 예상</h2><span class="sub">오늘 선 왼쪽은 잰 값, 오른쪽은 추세 연장 — 멀수록 폭이 넓어진다</span></div><div id="fp-timeline"></div></section>'
    + '<div class="fp-two"><section class="sec"><div class="sec-head"><h2>왜 그렇게 보나</h2><span class="sub">통계 화면의 숫자 그대로</span></div><ul class="fp-why" id="fp-why"></ul></section>'
    + '<section class="sec"><div class="sec-head"><h2>그래서 할 일</h2><span class="sub">권고 · 경보 규칙과 같은 자</span></div><div id="fp-todo"></div></section></div>'
    + '<p class="st-note" id="fp-note"></p>';
  ($('pane-stats') || $('pane-hist')).insertAdjacentElement('afterend', pane);
}
function renderForecastPage() {
  var t = S.trend;
  if (!t) return;
  var wxOk = S.weather && S.weather.ok;
  $('fp-sub').textContent = t.latest ? ymd(t.latest) + ' 비행 기준 · 통계에서 내린 판단 · ' + (wxOk ? '날씨는 방향만 · 값은 범위로' : '날씨를 모르니 범위로') : '';
  var v = t.verdict, fc = t.forecast, box = $('fp-verdict');
  if (!t.n) { box.innerHTML = '<div class="empty"><b>비행 없음</b>산출 › 촬영일에서 구우면 채워집니다</div>'; $('fp-timeline').innerHTML = ''; $('fp-why').innerHTML = ''; $('fp-todo').innerHTML = ''; $('fp-note').textContent = ''; return; }
  var d = v ? (VD[v.level] || VD.unknown) : VD.unknown, h0 = fc && fc.horizons[0], us = h0 && h0.usable;
  var rs = t.reach && t.reach.severe, sites = (t.reach && t.reach.sites) || [];
  box.innerHTML = '<div class="fp-verdict ' + d[1] + '">'
    + '<div class="fp-vh"><b class="arrow">' + d[0] + '</b><div><span class="h">' + esc(v ? v.horizon : '다음 비행') + '은</span><strong>' + esc(v ? v.text : '판단 보류') + '</strong>'
      + '<span class="conf">' + confTxt(v && v.confidence) + (v && v.conf_text ? ' · ' + esc(v.conf_text) : '') + '</span></div></div>'
    + '<div class="fp-vn">'
      + '<div><span class="k">짙음이상 예상</span><b class="num">' + (us ? ha(h0.act.lo) + '~' + ha(h0.act.hi) : '—') + '</b><small>ha</small></div>'
      + '<div><span class="k">심각 예상</span><b class="num red">' + (us ? ha(h0.severe.lo) + '~' + ha(h0.severe.hi) : '—') + '</b><small>ha</small></div>'
      + '<div><span class="k">2단계 (심각 ' + (rs ? rs.thr : 3) + ' ha)</span><b>' + (rs ? (rs.state === 'already' ? '이미 넘음' : rs.state === 'days' ? rs.days + '일 뒤' : '줄어드는 중') : '—') + '</b></div>'
      + '<div><span class="k">3단계 (감시구역 안 심각)</span><b class="' + (sites.length ? '' : 'dim') + '">' + (sites.length ? (sites.some(function (x) { return x.state === 'already'; }) ? '감시구역 안' : sites.some(function (x) { return x.state === 'days'; }) ? Math.min.apply(null, sites.filter(function (x) { return x.state === 'days'; }).map(function (x) { return x.days; })) + '일 뒤 접근' : '접근 없음') : '감시구역 미등록') + '</b></div>'
    + '</div></div>';
  $('fp-timeline').innerHTML = timeline(t, 3, 3) + wxBlock(renderForecastPage);
  bindCards($('fp-timeline')); bindWxSetup($('fp-timeline'));
  $('fp-why').innerHTML = ((v && v.why || []).map(function (w, i) {
    return '<li><i style="background:' + (i === 0 ? 'var(--danger)' : i === 1 ? 'var(--lv-2단계)' : 'var(--ink-3)') + '"></i><span>' + esc(w) + '</span></li>';
  }).join('') || '<li><span class="dim">근거 없음 — 비행이 더 필요하다</span></li>') + wxWhy();
  var todo = $('fp-todo');
  todo.innerHTML = wxTile('fp-todo') + (t.advice || []).map(function (a) {
    var act = '';
    if ((a.kind === 'go' || a.kind === 'plan') && a.hot) act = '<button class="btn btn-sm btn-go" data-go="' + a.hot.lat + ',' + a.hot.lon + '">지도에서 보기</button>';
    else if (a.kind === 'zone') act = '<button class="btn btn-sm" data-stats="1">통계에서 등록</button>';
    else if (a.kind === 'crew' && a.lat != null) act = '<button class="btn btn-sm" data-go="' + a.lat + ',' + a.lon + '">지도</button>';
    return '<div class="fp-todo' + (a.level ? ' hot' : '') + '"' + (a.level ? ' style="--c:var(--lv-' + esc(a.level) + ')"' : '') + '><span class="ic">' + ico(ADV_ICON[a.kind] || 'flag') + '</span>'
      + '<div class="tx"><span class="k">' + esc(a.title) + '</span><b>' + esc(a.text) + '</b>' + (a.sub ? '<small>' + esc(a.sub) + '</small>' : '') + '</div>' + (act ? '<span class="act">' + act + '</span>' : '') + '</div>';
  }).join('');
  Array.prototype.forEach.call(todo.querySelectorAll('[data-go]'), function (b) { on(b, 'click', function () { var ll = b.dataset.go.split(',').map(Number); goMap(ll[0], ll[1]); }); });
  Array.prototype.forEach.call(todo.querySelectorAll('[data-stats]'), function (b) { on(b, 'click', function () { setPage('stats'); }); });
  $('fp-note').textContent = fc
    ? (fc.model === 'exp'
        ? '모형: 지수 성장(로그 면적에 최소제곱 직선) · 최근 ' + fc.n + '회 · ' + fc.level + ' % 예측구간(t 분포) · R² ' + fc.stats.act.r2 + (fc.stats.act.significant ? ' · 기울기 유의' : ' · 기울기 유의하지 않음') + ' · 하루 ' + (fc.stats.act.growth_pct_day > 0 ? '+' : '') + fc.stats.act.growth_pct_day + ' %. '
        : '비행 2회라 마지막 두 비행 기울기를 절반~1.5배로 벌려 범위로 냈다 — 3회부터 지수 모형과 80 % 예측구간. ')
      + '추세는 ' + t.max_days + '일 안 비행만 잇는다 · ' + (wxOk ? '날씨는 기상청 3일 예보로 방향만 적는다 · 수온·유입량은 없어' : '바람·수온·유입량은 없어') + ' 그 이상은 하지 않는다.'
    : '';
}
PAGES.forecast.enter = function () {
  ensureForecastPane();
  $('pane-forecast').hidden = false;
  loadTrend().then(renderForecastPage);
};
