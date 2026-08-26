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

/* ── 통계·예측 ─────────────────────────────────────────────────────
 * 자료는 /api/trend (v9/api/trend.py) 하나. 날씨를 모르니 「예측」이 아니라 「예상」이고
 * 범위로만 낸다. 30일 안 비행 3회부터. 현황판 아래 띠와 「통계·예측」 화면이 같은 값을 읽는다. */
function loadTrend() { return get('api/trend').then(function (t) { S.trend = t; return t; }); }

function rateTxt(v) { return (v > 0 ? '+' : '') + v.toFixed(1) + ' <small>ha/일</small>'; }
function reachTxt(r) {
  if (!r) return '<span class="dim">—</span>';
  if (r.state === 'already') return '이미 넘음';
  if (r.state === 'days') return r.days + ' <small>일</small>';
  return '<span class="dim">줄어드는 중</span>';
}
function spark(rows) {
  if (!rows || rows.length < 2) return '';
  var W = 300, H = 40, n = rows.length, peak = Math.max.apply(null, rows.map(function (r) { return r.act; }).concat([0.1]));
  var pts = rows.map(function (r, i) { return [(i / (n - 1)) * (W - 8) + 4, H - 4 - (r.act / peak) * (H - 12)]; });
  var d = pts.map(function (p, i) { return (i ? 'L' : 'M') + p[0].toFixed(1) + ' ' + p[1].toFixed(1); }).join(' ');
  return '<svg class="tr-spark" viewBox="0 0 ' + W + ' ' + H + '" preserveAspectRatio="none" aria-label="최근 비행 짙음이상 면적">'
    + '<path d="' + d + '" fill="none" stroke="var(--sky)" stroke-width="2"/>'
    + pts.map(function (p, i) { return '<circle cx="' + p[0].toFixed(1) + '" cy="' + p[1].toFixed(1) + '" r="' + (i === n - 1 ? 3.5 : 2.5) + '" fill="' + (i === n - 1 ? 'var(--sky)' : '#fff') + '" stroke="var(--sky)" stroke-width="1.5"/>'; }).join('')
    + '</svg>';
}

/* 현황판 아래 띠 — 마크업은 여기서 만든다 (.col-info 의 flightline 뒤). */
function renderTrendStrip() {
  var fl = $('flightline');
  if (!fl) return;
  var box = $('trend-strip');
  if (!box) { box = el('section', 'tr-strip'); box.id = 'trend-strip'; fl.insertAdjacentElement('afterend', box); }
  var t = S.trend;
  if (!t) { loadTrend().then(renderTrendStrip); return; }
  var h = '<div class="tr-h"><h2>추세</h2><a href="#stats" class="tr-more">통계·예측 ›</a></div>';
  if (!t.n || t.n < 2) { box.innerHTML = h + '<div class="tr-empty">비행 2회부터 표시</div>'; return; }
  var rate = t.rate ? rateTxt(t.rate.act) + ' <small>짙음이상</small>'
                    : '<span class="dim">' + esc(t.rate_why || '—') + '</span>';
  var fc = t.forecast ? ha(t.forecast.severe.lo) + '~' + ha(t.forecast.severe.hi) + ' <small>ha 심각 · ' + t.forecast.days + '일 뒤</small>'
                      : '<span class="dim">' + t.max_days + '일 안 비행 3회부터</span>';
  var rs = t.reach && t.reach.severe;
  box.innerHTML = h + '<ul class="tr-tiles">'
    + '<li><span class="k">변화율</span><b>' + rate + '</b></li>'
    + '<li><span class="k">다음 비행 예상</span><b>' + fc + '</b></li>'
    + '<li><span class="k">2단계 도달 <small>(심각 ' + (rs ? rs.thr : 3) + ' ha)</small></span><b>' + reachTxt(rs) + '</b></li></ul>'
    + spark(t.series);
  on(box.querySelector('.tr-more'), 'click', function (e) { e.preventDefault(); setPage('stats'); });
}
hook(renderTrendStrip);

/* 화면 — 판은 여기서 만들고, 면적 추이 차트는 이력에서 이리로 옮긴다 (이력은 기록만 남는다).
 * 마크업은 index.html 이 갖는 것이 맞지만 지금은 다른 손이 그 파일을 고치고 있어 자리만 옮긴다. */
function ensureStatsPane() {
  if ($('pane-stats')) return;
  var pane = el('div', 'tabpane nr'); pane.id = 'pane-stats'; pane.hidden = true;
  pane.innerHTML = '<section class="sec" style="margin-top:18px"><div class="sec-head"><h2>다음 비행 예상</h2><span class="sub">추세 연장 · 날씨를 모르니 범위로만</span></div><div id="st-forecast"></div></section>'
    + '<section class="sec"><div class="sec-head"><h2>덩어리 지속</h2><span class="sub">같은 자리 · 몇 비행 연속</span></div><div id="st-persist"></div></section>'
    + '<section class="sec"><div class="sec-head"><h2>작년 이맘때</h2><span class="sub">같은 시기 ±20일</span></div><div id="st-yoy"></div></section>';
  $('pane-hist').insertAdjacentElement('afterend', pane);
  var chart = $('trend-chart') && $('trend-chart').closest('section');
  if (chart) pane.insertAdjacentElement('afterbegin', chart);
}

function renderStats() {
  var t = S.trend;
  if (!t) return;
  var tile = function (k, v, sub) {
    return '<div class="st-tile"><span class="k">' + k + '</span><span class="v">' + v + (sub ? ' <small>' + sub + '</small>' : '') + '</span></div>';
  };

  /* 예상 */
  var f = $('st-forecast'), html = '';
  if (!t.n || t.n < 2) {
    html = '<div class="st-empty">비행 2회부터 표시 · 지금 ' + (t.n || 0) + '회</div>';
  } else {
    html += '<div class="st-tiles">';
    if (t.rate) {
      html += tile('변화율 · 짙음이상', rateTxt(t.rate.act), t.rate.days + '일간 · ' + ymd(t.rate.from) + ' 대비')
            + tile('변화율 · 심각', rateTxt(t.rate.severe));
    } else {
      html += tile('변화율', '<span class="dim">' + esc(t.rate_why || '—') + '</span>');
    }
    if (t.forecast) {
      html += tile(t.forecast.days + '일 뒤 예상 · 짙음이상', ha(t.forecast.act.lo) + '~' + ha(t.forecast.act.hi), 'ha')
            + tile(t.forecast.days + '일 뒤 예상 · 심각', ha(t.forecast.severe.lo) + '~' + ha(t.forecast.severe.hi), 'ha');
    } else {
      html += tile('다음 비행 예상', '<span class="dim">' + esc(t.forecast_why || '비행 3회부터') + '</span>');
    }
    var rs = t.reach && t.reach.severe;
    html += tile('2단계 도달', reachTxt(rs), '심각 ' + (rs ? rs.thr : 3) + ' ha');
    (t.reach && t.reach.sites || []).forEach(function (s) {
      html += tile('감시지점 접근', reachTxt(s), s.m + ' m → ' + s.thr + ' m');
    });
    html += '</div>';
    html += '<p class="st-note">'
      + (t.forecast ? '근거 비행 ' + t.forecast.basis.map(ymd).join(' · ') + ' — 직선 연장과 마지막 두 비행 기울기, 둘 사이를 범위로. '
                    : '')
      + '추세는 ' + t.max_days + '일 안 비행만 잇는다.</p>';
  }
  f.innerHTML = html;

  /* 덩어리 지속 */
  var pbox = $('st-persist'), sc = scaleOf();
  if (!t.persist || !t.persist.length) {
    pbox.innerHTML = '<div class="st-empty">최신 비행에 덩어리 없음</div>';
  } else {
    var byNo = t.persist.slice().sort(function (a, b) { return +hotNo(a.id) - +hotNo(b.id); });
    pbox.innerHTML = '<ul class="st-list">' + byNo.map(function (h) {
      var d = h.delta;
      return '<li class="st-row"><span class="no" style="background:' + gradeHex(h.grade || 3, sc, S.cfg.ramp) + '">' + esc(hotNo(h.id)) + '</span>'
        + '<b>' + esc(S.cfg.grade_names[h.grade] || '') + ' · ' + ha(h.ha) + ' ha</b>'
        + '<span class="runs">' + h.runs + '비행 연속</span>'
        + '<span class="sub">' + (d == null ? '직전 비행에 없던 자리' : (d > 0 ? '커지는 중 +' : d < 0 ? '줄어드는 중 ' : '그대로 ') + (d ? ha(d) + ' ha' : '')) + '</span>'
        + '<span class="act"><button class="btn btn-sm" data-go="' + h.lat + ',' + h.lon + '">지도</button></span></li>';
    }).join('') + '</ul>';
    Array.prototype.forEach.call(pbox.querySelectorAll('[data-go]'), function (b) {
      on(b, 'click', function () {
        var ll = b.dataset.go.split(',').map(Number);
        setPage('now');
        setTimeout(function () { if (window.map) map.setView(ll, 16); }, 120);
      });
    });
  }

  /* 작년 이맘때 */
  var y = $('st-yoy');
  if (!t.yoy) {
    y.innerHTML = '<div class="st-empty">같은 시기 전년 비행 없음</div>';
  } else {
    var sgn = function (v) { return (v > 0 ? '+' : '') + ha(v); };
    y.innerHTML = '<div class="st-tiles">'
      + tile(ymd(t.yoy.date) + ' 짙음이상', ha(t.yoy.act), 'ha')
      + tile(ymd(t.cur.date) + ' 짙음이상', ha(t.cur.act), 'ha · ' + sgn(t.yoy.d_act))
      + tile(ymd(t.yoy.date) + ' 심각', ha(t.yoy.severe), 'ha')
      + tile(ymd(t.cur.date) + ' 심각', ha(t.cur.severe), 'ha · ' + sgn(t.yoy.d_severe))
      + '</div>';
  }
}

PAGES.stats.enter = function () {
  ensureStatsPane();
  $('pane-stats').hidden = false;           /* 판이 방금 생겼으면 setPage 의 토글을 놓쳤다 */
  loadTrend().then(function () { renderStats(); renderTrendStrip(); setTimeout(renderTrend, 30); });
};
