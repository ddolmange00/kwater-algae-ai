/* 비행 이력 — 기상청 「일별 예보」 자리.
 *
 * ## 시간축을 뒤집었다
 *
 * 날씨누리 세로 길이의 절반이 예보인데 우리는 **예보가 없다.** 기상 자료(풍향·일사)가
 * 아직 안 들어와 집적 예상 방향도 못 낸다(docs/SERVICE.md 「아직 없는 것」).
 * 빈 자리로 두면 레퍼런스 뼈대가 무너지고, 없는 예보를 지어내면 거짓말이다.
 * 그래서 **왼쪽이 과거, 오른쪽 끝이 최신**인 이력으로 뒤집었다 — 레이아웃은 100%
 * 재사용하고 지어낸 값은 0 이다.
 *
 * ## 라벨 열 구현이 원본과 다르다
 *
 * 원본은 `.item-lbl` 을 `position:absolute` 로 띄우고 행 높이를 `li:nth-child(n)` 으로
 * 하나씩 하드코딩한다(25/55/110/30/36/40/30/80px). 픽셀이 어긋나면 라벨과 값이
 * 밀린다. 우리는 모든 열이 **같은 `grid-template-rows`** 를 쓰고 라벨 열만
 * `position:sticky` 로 붙인다 — 행을 하나 늘려도 안 깨진다. */
'use strict';

var HIST_ROWS = [
  { key: 'head',   lbl: '날짜',   h: 42 },
  { key: 'year',   lbl: '구분',   h: 24 },
  { key: 'grade',  lbl: '등급',   h: 56 },
  { key: 'act',    lbl: '대응',   h: 30 },
  { key: 'severe', lbl: '심각',   h: 30 },
  { key: 'shore',  lbl: '물가',   h: 30 },
  { key: 'alert',  lbl: '경보',   h: 30 },
];

function histTemplate() {
  return HIST_ROWS.map(function (r) { return r.h + 'px'; }).join(' ');
}

function cell(cls, html) {
  var c = el('div', 'c' + (cls ? ' ' + cls : ''));
  if (html != null) c.innerHTML = html;
  return c;
}

function renderHistory() {
  var box = clear($('hist'));
  var rows = (S.series && S.series.series) || [];
  var tpl = histTemplate();

  $('hist-count').textContent = rows.length
    ? '촬영일 ' + rows.length + '일' + (S.series.source === 'demo' ? ' · 표본' : '')
    : '';

  if (!rows.length) {
    box.parentNode.innerHTML =
      '<div class="empty"><b>아직 색인된 촬영일이 없습니다</b>'
      + 'python v8/build.py &lt;날짜&gt; 로 굽고 python v8/index.py 로 색인하면 여기에 쌓입니다.</div>';
    return;
  }

  /* 라벨 열 */
  var lbl = el('div', 'fcol lbl');
  lbl.style.gridTemplateRows = tpl;
  HIST_ROWS.forEach(function (r) {
    var unit = (r.key === 'act' || r.key === 'severe') ? '<small>ha</small>' : '';
    lbl.appendChild(cell('', esc(r.lbl) + unit));
  });
  box.appendChild(lbl);

  /* 자료 열 — 오래된 날부터 (series 가 그 순서로 온다) */
  var cw = fitColW(rows.length, box.parentNode);
  var prevYear = null;
  rows.forEach(function (r) {
    var col = el('div', 'fcol data click' + (r.date === S.date ? ' now' : ''));
    col.style.gridTemplateRows = tpl;
    col.style.width = cw + 'px';
    col.title = ymd(r.date) + ' 보기';

    col.appendChild(cell('head', md(r.date) + '<small>(' + weekday(r.date) + ')</small>'));

    var yr = r.date.slice(0, 4);
    col.appendChild(cell(prevYear === yr ? 'dim' : '',
      prevYear === yr ? '〃' : yr + '년'));
    prevYear = yr;

    var c = gradeHex(r.grade_max, scaleOf(S.st ? S.st.primary : null) || scaleOf(), S.cfg.ramp);
    col.appendChild(cell('icon',
      '<span class="gicon"><i class="dot" style="background:' + c + '"></i>'
      + '<span class="nm">' + esc(S.cfg.grade_names[r.grade_max]) + '</span></span>'));

    col.appendChild(cell('', ha(r.act_ha)));
    col.appendChild(cell(r.severe_ha > 0 ? '' : 'dim', ha(r.severe_ha)));
    col.appendChild(cell(r.shore_share >= 0.4 ? '' : 'dim', pct(r.shore_share)));

    var lv = r.alert;
    col.appendChild(cell('', lv
      ? '<span class="lvband" style="background:var(--lv-' + lv + ')">' + esc(lv) + '</span>'
      : '<span class="lvband none">—</span>'));

    on(col, 'click', function () { goDate(r.date); });
    box.appendChild(col);
  });

  /* 최신 열이 보이게 오른쪽 끝으로 */
  var wrap = box.parentNode;
  requestAnimationFrame(function () { wrap.scrollLeft = wrap.scrollWidth; });
}
