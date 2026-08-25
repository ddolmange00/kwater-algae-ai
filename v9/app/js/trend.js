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
  { key: 'shore',  lbl: '물가',   h: 30 },
  { key: 'count',  lbl: '겹침',   h: 30 },
  { key: 'cov',    lbl: '커버',   h: 30 },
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

    var sl = qLevel(r.shore_share, Q_SPEC[0].th, false);
    col.appendChild(cell('', '<span style="color:' + QC[sl] + '">'
      + pct(r.shore_share) + '</span>'));
    var cl = qLevel(r.count_median, Q_SPEC[1].th, true);
    col.appendChild(cell('', '<span style="color:' + QC[cl] + '">'
      + (r.count_median == null ? '—' : r.count_median) + '</span>'));
    var vl = qLevel(r.cov_frac, Q_SPEC[2].th, true);
    col.appendChild(cell('', '<span style="color:' + QC[vl] + '">'
      + pct(r.cov_frac) + '</span>'));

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
    chartBox.innerHTML = '<div class="empty"><b>그릴 촬영일이 없습니다</b>'
      + '촬영일이 둘 이상 쌓이면 선이 그려집니다.</div>';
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
      '<p class="tbl-note">촬영일이 하나뿐이라 선이 아니라 점입니다. '
      + '<b>「어제보다 나빠졌나」가 이 화면의 본질</b>인데, 그것은 촬영일이 둘 이상이라야 '
      + '보입니다 — <code>python v8/build.py &lt;날짜&gt;</code> 로 더 구우십시오.</p>');
  }
}
