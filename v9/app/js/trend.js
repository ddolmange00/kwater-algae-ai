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

/* ── 전망 · 통계·예측 ───────────────────────────────────────────────
 * 자료는 /api/trend (v9/api/trend.py) 하나. 날씨를 모르니 「예측」이 아니라 「예상」이고
 * 범위로만 낸다. 현황 아래 「전망」(비행 카드 줄 + 예상 카드 + 권고)과 「통계·예측」 화면이
 * 같은 값을 읽는다. 날씨누리 「일별 예보」 자리 — 왼쪽이 과거, 오른쪽 끝이 예상. */
function loadTrend() { return get('api/trend').then(function (t) { S.trend = t; return t; }); }

/* 덩어리 표식 — 넓이가 곧 크기. 바깥 원 = 짙음이상, 속 원 = 심각. 색은 그날 최고 등급 */
function blobGlyph(act, severe, maxAct, color, dashed) {
  var R = 44, r1 = Math.max(9, Math.sqrt((act || 0) / (maxAct || 1)) * R), r2 = Math.max(0, Math.sqrt((severe || 0) / (maxAct || 1)) * R);
  return '<svg class="fc-glyph" viewBox="0 0 100 100" aria-hidden="true">'
    + '<circle cx="50" cy="50" r="' + r1.toFixed(1) + '" fill="' + color + '" fill-opacity="' + (dashed ? '.18' : '.28') + '" stroke="' + color + '" stroke-width="2"' + (dashed ? ' stroke-dasharray="5 4"' : '') + '/>'
    + (r2 > 1 ? '<circle cx="50" cy="50" r="' + r2.toFixed(1) + '" fill="var(--danger)" fill-opacity="' + (dashed ? '.35' : '.8') + '"' + (dashed ? ' stroke="var(--danger)" stroke-dasharray="4 3"' : '') + '/>' : '')
    + '</svg>';
}

function forecastCards(t, count) {
  var rows = (t.series || []).slice(-count), sc = scaleOf();
  var fc = t.forecast, yr = t.latest ? t.latest.slice(0, 4) : '';
  var dlabel = function (d) { return d.slice(0, 4) === yr ? md(d) : d.slice(2, 4) + '.' + md(d); };   /* 해가 다르면 22.8.31 */
  var maxAct = Math.max.apply(null, rows.map(function (r) { return r.act; }).concat([fc ? fc.act.hi : 0, 0.1]));
  var html = rows.map(function (r, i) {
    var last = i === rows.length - 1;
    var c = gradeHex(r.grade_max || 0, sc, S.cfg.ramp);
    return '<button class="fc-card' + (last ? ' now' : '') + '" data-d="' + esc(r.date) + '" title="' + ymd(r.date) + ' 현황">'
      + '<span class="fc-d"><b>' + dlabel(r.date) + '</b><small>' + weekday(r.date) + (last ? ' · 최신' : '') + '</small></span>'
      + blobGlyph(r.act, r.severe, maxAct, c)
      + '<span class="fc-g"><i style="background:' + c + '"></i>' + esc(S.cfg.grade_names[r.grade_max || 0]) + '</span>'
      + '<span class="fc-n"><b>' + ha(r.act) + '</b><small>ha</small></span>'
      + '<span class="fc-s">심각 <b>' + ha(r.severe) + '</b></span>'
      + '<span class="fc-a">' + (r.alert ? '<span class="lv" style="background:var(--lv-' + esc(r.alert) + ')">' + esc(r.alert) + (r.alert_n ? ' ' + r.alert_n : '') + '</span>' : '<span class="dim">경보 없음</span>') + '</span>'
      + '</button>';
  }).join('');
  html += '<span class="fc-arrow" aria-hidden="true">' + ico('chev') + '</span>';
  if (fc) {
    var mid = (fc.act.lo + fc.act.hi) / 2, mids = (fc.severe.lo + fc.severe.hi) / 2;
    var g = mids >= 0.5 ? 4 : mid >= 0.5 ? 3 : 0;
    var c2 = gradeHex(g, sc, S.cfg.ramp);
    var DIR = { up: ['↗', '확산 중'], down: ['↘', '줄어드는 중'], flat: ['→', '비슷'] }[fc.dir || 'flat'];
    html += '<div class="fc-card fc-fore ' + (fc.dir || 'flat') + '">'
      + '<span class="fc-d"><b>+' + fc.days + '일</b><small>예상</small></span>'
      + blobGlyph(mid, mids, maxAct, c2, true)
      + '<span class="fc-g dir"><b>' + DIR[0] + '</b>' + DIR[1] + '</span>'
      + '<span class="fc-n"><b>' + ha(fc.act.lo) + '~' + ha(fc.act.hi) + '</b><small>ha</small></span>'
      + '<span class="fc-s">심각 <b>' + ha(fc.severe.lo) + '~' + ha(fc.severe.hi) + '</b></span>'
      + '<span class="fc-a"><span class="dim">' + (fc.confidence === 'mid' ? '비행 3회 추세' : '비행 2회 · 단순 연장') + '</span></span>'
      + '</div>';
  } else {
    html += '<div class="fc-card fc-fore none"><span class="fc-d"><b>예상</b><small>없음</small></span>'
      + '<span class="fc-why">' + esc(t.forecast_why || (t.max_days || 30) + '일 안 비행 2회부터') + '</span></div>';
  }
  return '<div class="fc-row">' + html + '</div>';
}

var ADV_ICON = { go: 'flag', plan: 'flag', watch: 'flag', ok: 'check', flight: 'play', site: 'pin', spot: 'mark', zone: 'pin', yoy: 'calendar' };
function adviceTiles(t) {
  return '<div class="fc-adv">' + (t.advice || []).map(function (a) {
    return '<div class="fc-tile' + (a.level ? ' hot' : '') + '"' + (a.level ? ' style="--c:var(--lv-' + esc(a.level) + ')"' : '') + '>'
      + '<span class="ic">' + ico(ADV_ICON[a.kind] || 'flag') + '</span>'
      + '<span class="tx"><span class="k">' + esc(a.title) + '</span><b>' + esc(a.text) + '</b></span></div>';
  }).join('') + '</div>';
}

var VD = { worse2: ['↗', 'worse'], worse1: ['↗', 'worse1'], same: ['→', 'same'], better: ['↘', 'better'], unknown: ['?', 'none'] };
function verdictLine(t) {
  var v = t.verdict;
  if (!v) return '';
  var d = VD[v.level] || VD.unknown;
  return '<div class="fc-verdict ' + d[1] + '"><b>' + d[0] + '</b><span>' + esc(v.horizon) + '은 <strong>' + esc(v.text) + '</strong></span>'
    + (v.why && v.why.length ? '<small>' + esc(v.why[0]) + '</small>' : '') + '</div>';
}
function verdictBox(t) {
  var v = t.verdict;
  if (!v) return '';
  var d = VD[v.level] || VD.unknown, fc = t.forecast;
  return '<div class="st-verdict ' + d[1] + '">'
    + '<div class="vh"><b class="arrow">' + d[0] + '</b><div><span class="h">' + esc(v.horizon) + '은</span><strong>' + esc(v.text) + '</strong></div>'
    + '<span class="conf">' + (v.confidence === 'mid' ? '신뢰 보통' : v.confidence === 'low' ? '신뢰 낮음' : '판단 보류') + (v.conf_text ? ' · ' + esc(v.conf_text) : '') + '</span></div>'
    + (fc ? '<div class="vn"><span>짙음이상 <b>' + ha(fc.act.lo) + '~' + ha(fc.act.hi) + '</b> ha</span><span>심각 <b>' + ha(fc.severe.lo) + '~' + ha(fc.severe.hi) + '</b> ha</span>'
          + (t.reach && t.reach.severe ? '<span>2단계 <b>' + reachTxt(t.reach.severe).replace(/<[^>]+>/g, '') + '</b></span>' : '') + '</div>' : '')
    + (v.why && v.why.length ? '<ul class="vw">' + v.why.map(function (w) { return '<li>' + esc(w) + '</li>'; }).join('') + '</ul>' : '')
    + '</div>';
}
function reachTxt(r) {
  if (!r) return '—';
  if (r.state === 'already') return '이미 넘음';
  if (r.state === 'days') return r.days + '일 뒤';
  return '줄어드는 중';
}

/* 통계 — 등급별 면적 (비행마다 가로 누적 막대) */
function gradeBars(t) {
  var rows = t.flights || [], sc = scaleOf();
  if (!rows.length) return '';
  var max = Math.max.apply(null, rows.map(function (r) { return r.judged || 0; }).concat([0.1]));
  return '<div class="st-bars">' + rows.map(function (r) {
    var g = r.grade_ha || [];
    return '<div class="st-bar"><span class="d">' + ymd(r.date) + '</span><span class="track">' + g.map(function (v, i) {
      if (!v) return '';
      return '<i style="width:' + (100 * v / max).toFixed(2) + '%;background:' + (i ? gradeHex(i, sc, S.cfg.ramp) : 'var(--line-2)') + '" title="' + esc(S.cfg.grade_names[i]) + ' ' + ha(v) + ' ha"></i>';
    }).join('') + '</span><span class="n">' + ha(r.judged) + '<small> ha</small></span></div>';
  }).join('') + '<div class="st-legend">' + S.cfg.grade_names.map(function (n, i) {
    return '<span><i style="background:' + (i ? gradeHex(i, sc, S.cfg.ramp) : 'var(--line-2)') + '"></i>' + esc(n) + '</span>';
  }).join('') + '</div></div>';
}

/* 통계 — 자주 생기는 자리. 감시구역이 없으면 「감시구역으로 등록」 — 인원을 미리 둘 곳은 통계가 가리킨다 */
function freqList(t) {
  var rows = t.frequent || [];
  if (!rows.length) return '<div class="st-empty">' + ((t.n || 0) < 2 ? '비행 2회부터 · 지금 ' + (t.n || 0) + '회' : '두 비행 이상 겹친 자리 없음') + '</div>';
  return '<ul class="st-list">' + rows.map(function (x, i) {
    var pctv = Math.round(x.share * 100);
    return '<li class="st-row fq' + (x.covered ? '' : ' cand') + '">'
      + '<span class="no" style="background:' + (x.covered ? 'var(--ink-3)' : 'var(--sky)') + '">' + (i + 1) + '</span>'
      + '<span class="fq-bar" title="' + x.total + '비행 중 ' + x.flights + '회"><i style="width:' + pctv + '%"></i></span>'
      + '<b>' + x.total + '비행 중 ' + x.flights + '회</b>'
      + '<span class="sub">평균 ' + ha(x.mean_ha) + ' ha · 최대 ' + ha(x.max_ha) + ' ha · 마지막 ' + ymd(x.last) + '</span>'
      + '<span class="act">' + (x.covered ? '<span class="fq-ok">' + ico('check') + '감시구역 「' + esc(x.covered) + '」</span>'
                                          : '<button class="btn btn-sm btn-go" data-reg="' + x.lat + ',' + x.lon + '">감시구역으로 등록</button>')
      + '<button class="btn btn-sm" data-go="' + x.lat + ',' + x.lon + '">지도</button></span></li>';
  }).join('') + '</ul>';
}

/* 통계 — 비행별 표 */
function flightTable(t) {
  var rows = (t.flights || []).slice().reverse();
  if (!rows.length) return '';
  var names = S.cfg.grade_names;
  var th = ['촬영일', '물 <small>ha</small>', '판정 <small>ha</small>'].concat(names.slice(1).map(function (n) { return n + ' <small>ha</small>'; }))
    .concat(['짙음이상 <small>ha</small>', '직전 대비', '구역', '최대 구역 <small>ha</small>', '겹침', '범위', '경보']);
  var td = function (v, cls) { return '<td class="' + (cls || 'num') + '">' + v + '</td>'; };
  return '<div class="tblwrap"><table class="tbl st-tbl"><thead><tr>' + th.map(function (h) { return '<th>' + h + '</th>'; }).join('') + '</tr></thead><tbody>'
    + rows.map(function (r) {
      var g = r.grade_ha || [];
      var d = r.d_act == null ? '<span class="dim">—</span>' : '<span class="' + (r.d_act > 0 ? 'up' : r.d_act < 0 ? 'down' : '') + '">' + (r.d_act > 0 ? '+' : '') + ha(r.d_act) + (r.days ? '<small> /' + r.days + '일</small>' : '') + '</span>';
      return '<tr class="click" data-d="' + esc(r.date) + '">' + td(ymd(r.date), 'd') + td(ha(r.water)) + td(ha(r.judged))
        + names.slice(1).map(function (n, i) { return td(ha(g[i + 1] || 0)); }).join('')
        + td('<b>' + ha(r.act) + '</b>') + td(d) + td(r.spots) + td(ha(r.spot_max))
        + td(r.count_median != null ? r.count_median + '<small>장</small>' : '—') + td(r.cov_frac != null ? pct(r.cov_frac) : '—')
        + td(r.alert ? '<span class="lv" style="background:var(--lv-' + esc(r.alert) + ')">' + esc(r.alert) + ' ' + r.alert_n + '</span>' : '<span class="dim">—</span>', '')
        + '</tr>';
    }).join('') + '</tbody></table></div>';
}

function bindCards(box) {
  Array.prototype.forEach.call(box.querySelectorAll('.fc-card[data-d]'), function (b) {
    on(b, 'click', function () { goDate(b.dataset.d); });
  });
}

/* 현황 아래 「전망」 — 지도·현황판 아래 가로 전체. 마크업은 여기서 만든다 (.top2 뒤) */
function renderForecast() {
  var after = $('legend');                                   /* 지도 · 범례 바로 아래, 대응 대상 위 */
  if (!after) return;
  var box = $('forecast');
  if (!box) { box = el('section', 'sec fc'); box.id = 'forecast'; after.insertAdjacentElement('afterend', box); }
  var t = S.trend;
  if (!t) { loadTrend().then(renderForecast); return; }
  var head = '<div class="sec-head"><h2>전망</h2><span class="sub">최근 비행을 잇는다 · 예상은 범위</span>'
    + '<div class="right"><a href="#stats" class="fc-more">통계·예측 ' + ico('chev') + '</a></div></div>';
  if (!t.n) { box.innerHTML = head + '<div class="empty"><b>비행 없음</b>산출 › 촬영일에서 구우면 채워집니다</div>'; return; }
  box.innerHTML = head + verdictLine(t) + forecastCards(t, 4) + adviceTiles(t);
  bindCards(box);
  on(box.querySelector('.fc-more'), 'click', function (e) { e.preventDefault(); setPage('stats'); });
}
hook(renderForecast);

/* 통계·예측 화면 — 판은 여기서 만들고, 면적 추이 차트는 이력에서 이리로 옮긴다 (이력은 기록만 남는다).
 * 마크업은 index.html 이 갖는 것이 맞지만 지금은 다른 손이 그 파일을 고치고 있어 자리만 옮긴다. */
function ensureStatsPane() {
  if ($('pane-stats')) return;
  var pane = el('div', 'tabpane nr'); pane.id = 'pane-stats'; pane.hidden = true;
  pane.innerHTML = '<div class="st-part"><h2 class="st-h">예측 <small>아래 통계에서 내린 판단 · 날씨를 모르니 범위와 근거만</small></h2>'
    + '<section class="sec"><div id="st-forecast"></div></section></div>'
    + '<div class="st-part" id="st-stat"><h2 class="st-h">통계 <small>비행마다 잰 값 그대로</small></h2>'
    + '<section class="sec"><div class="sec-head"><h2>등급별 면적</h2><span class="sub">판정된 물을 등급으로 나눔</span></div><div id="st-bars"></div></section>'
    + '<section class="sec"><div class="sec-head"><h2>비행별 표</h2><span class="sub">최신이 위 · 누르면 그 비행으로</span></div><div id="st-table"></div></section>'
    + '<section class="sec"><div class="sec-head"><h2>자주 생기는 자리</h2><span class="sub">모든 비행의 구역을 자리로 묶음 · 감시구역이 없는 자리는 후보</span></div><div id="st-freq"></div></section>'
    + '<section class="sec"><div class="sec-head"><h2>같은 자리에 남은 녹조</h2><span class="sub">최신 비행의 구역이 이전 비행에도 있었나</span></div><div id="st-persist"></div></section>'
    + '<section class="sec"><div class="sec-head"><h2>작년 이맘때</h2><span class="sub">같은 시기 ±20일</span></div><div id="st-yoy"></div></section></div>';
  $('pane-hist').insertAdjacentElement('afterend', pane);
  var chart = $('trend-chart') && $('trend-chart').closest('section');
  if (chart) $('st-stat').insertBefore(chart, $('st-bars').closest('section'));
}

function renderStats() {
  var t = S.trend;
  if (!t) return;
  var f = $('st-forecast');
  if (!t.n) {
    f.innerHTML = '<div class="empty"><b>비행 없음</b>산출 › 촬영일에서 구우면 채워집니다</div>';
  } else {
    f.innerHTML = verdictBox(t) + forecastCards(t, 6) + adviceTiles(t)
      + '<p class="st-note">' + (t.forecast ? '근거 비행 ' + t.forecast.basis.map(ymd).join(' · ') + ' — '
        + (t.forecast.confidence === 'mid' ? '직선 연장과 마지막 두 비행 기울기 사이를 범위로.' : '마지막 두 비행 기울기를 절반~1.5배로 벌려 범위로.') + ' ' : '')
        + '추세는 ' + t.max_days + '일 안 비행만 잇는다 · 날씨·수온이 없어 그 이상은 하지 않는다.</p>';
    bindCards(f);
  }
  $('st-bars').innerHTML = gradeBars(t) || '<div class="st-empty">비행 없음</div>';
  $('st-freq').innerHTML = freqList(t);
  Array.prototype.forEach.call($('st-freq').querySelectorAll('[data-go]'), function (b) {
    on(b, 'click', function () {
      var ll = b.dataset.go.split(',').map(Number);
      setPage('now');
      setTimeout(function () { if (window.map) map.setView(ll, 16); }, 120);
    });
  });
  Array.prototype.forEach.call($('st-freq').querySelectorAll('[data-reg]'), function (b) {
    on(b, 'click', function () {
      var ll = b.dataset.reg.split(',').map(Number);
      siteForm(null, { lat: ll[0], lng: ll[1] });      /* 설정 › 감시구역과 같은 창 · 좌표만 미리 채운다 */
    });
  });
  $('st-table').innerHTML = flightTable(t) || '<div class="st-empty">비행 없음</div>';
  Array.prototype.forEach.call($('st-table').querySelectorAll('tr[data-d]'), function (tr) { on(tr, 'click', function () { goDate(tr.dataset.d); }); });

  var pbox = $('st-persist'), sc = scaleOf();
  if (!t.persist || !t.persist.length) {
    pbox.innerHTML = '<div class="st-empty">최신 비행에 구역 없음</div>';
  } else {
    var byNo = t.persist.slice().sort(function (a, b) { return +hotNo(a.id) - +hotNo(b.id); });
    pbox.innerHTML = '<ul class="st-list">' + byNo.map(function (h) {
      var d = h.delta;
      return '<li class="st-row"><span class="no" style="background:' + gradeHex(h.grade || 3, sc, S.cfg.ramp) + '">' + esc(hotNo(h.id)) + '</span>'
        + '<b>' + esc(S.cfg.grade_names[h.grade] || '') + ' · ' + ha(h.ha) + ' ha</b>'
        + '<span class="runs">' + (h.runs >= 2 ? h.runs + '비행째' : '이번 비행에 새로') + '</span>'
        + '<span class="sub">' + (d == null ? '' : (d > 0 ? '커지는 중 +' : d < 0 ? '줄어드는 중 ' : '그대로 ') + (d ? ha(d) + ' ha' : '')) + '</span>'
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

  var y = $('st-yoy');
  if (!t.yoy) {
    y.innerHTML = '<div class="st-empty">같은 시기 전년 비행 없음</div>';
  } else {
    var tile = function (k, v, sub) { return '<div class="st-tile"><span class="k">' + k + '</span><span class="v">' + v + (sub ? ' <small>' + sub + '</small>' : '') + '</span></div>'; };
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
  loadTrend().then(function () { renderStats(); renderForecast(); setTimeout(renderTrend, 30); });
};
