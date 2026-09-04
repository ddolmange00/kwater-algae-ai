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

/* 2026-08-26 — 열 격자 대신 **비행 카드**. 한 장에 그날 사진(판정 레이어 포함) ·
   등급 · 대응/심각 면적 · 직전 비행 대비 · 경보. 최신이 먼저다. */
function cell(cls, html) {
  var c = el('div', 'c' + (cls ? ' ' + cls : ''));
  if (html != null) c.innerHTML = html;
  return c;
}

function renderHistory() {
  var box = clear($('hist-grid'));
  var rows = (S.series && S.series.series) || [];

  $('hist-count').textContent = rows.length
    ? '촬영일 ' + rows.length + '일'
    : '';

  if (!rows.length) {
    box.innerHTML = '<div class="empty"><b>색인된 촬영일 없음</b>산출 › 촬영일에서 합성 · 색인</div>';
    return;
  }

  var sc = scaleOf(S.st ? S.st.primary : null) || scaleOf();
  var maxAct = Math.max.apply(null, rows.map(function (r) { return r.act_ha || 0; })) || 1;
  var html = '<div class="hl-head"><span></span><span>촬영일</span><span>등급</span><span>대응 <small>ha</small></span>'
    + '<span>심각 <small>ha</small></span><span>직전 대비</span><span>경보</span><span></span></div>';
  var year = null;
  for (var i = rows.length - 1; i >= 0; i--) {
    var r = rows[i], prev = rows[i - 1];
    var yr = r.date.slice(0, 4);
    if (yr !== year) { html += '<div class="hl-year">' + yr + '년</div>'; year = yr; }
    var g = r.grade != null ? r.grade : r.grade_max;            /* 색인이 정한 등급 — 현황 알약과 같은 값 */
    var c = gradeHex(g, sc, S.cfg.ramp);
    var d = prev ? r.act_ha - prev.act_ha : null;
    var dl = d == null ? '<span class="dim">첫 비행</span>'
      : Math.abs(d) < 0.005 ? '<span class="dim">같음</span>'
        : '<span class="' + (d > 0 ? 'up' : 'down') + '">' + (d > 0 ? '▲' : '▼') + ' ' + ha(Math.abs(d)) + '</span>';
    html += '<div class="hl-row' + (r.date === S.date ? ' now' : '') + '" data-d="' + esc(r.date) + '" title="' + ymd(r.date) + ' 현황">'
      + '<div class="pic"><img alt="" loading="lazy" src="api/preview?date=' + esc(r.date) + '&w=240&h=136" onerror="this.parentNode.classList.add(\'none\')"><span class="ph">—</span></div>'
      + '<div class="d"><b>' + ymd(r.date) + '</b><small>' + weekday(r.date) + '</small></div>'
      + '<div class="g"><i style="background:' + c + '"></i>' + esc(S.cfg.grade_names[g]) + (r.suspects ? ' <small class="susp" title="짙게 나왔지만 물가에만 있고 작아서 출동 목록에서 뺀 곳 '
        + r.suspects + '곳 — 판정이 아니라 표시입니다">다시 볼 곳 ' + r.suspects + '</small>' : '') + '</div>'
      + '<div class="n"><b class="num">' + ha(r.act_ha) + '</b><span class="bar"><i style="width:' + Math.round(100 * (r.act_ha || 0) / maxAct) + '%;background:var(--warn-deep)"></i></span></div>'
      + '<div class="n"><b class="num">' + ha(r.severe_ha) + '</b><span class="bar"><i style="width:' + Math.round(100 * (r.severe_ha || 0) / maxAct) + '%;background:var(--danger)"></i></span></div>'
      + '<div class="dl">' + dl + '</div>'
      + '<div class="al">' + alertPips(r) + '</div>'
      + '<div class="go">' + ico('chev') + '</div></div>';
  }
  box.innerHTML = html;
  Array.prototype.forEach.call(box.querySelectorAll('.hl-row'), function (row) {
    on(row, 'click', function () { goDate(row.dataset.d); });
  });
}


/* 이력표의 경보 — **상단 배지와 같은 모양**으로 단계마다 하나씩.
 *
 * 전에는 최고 단계 하나에 전체 건수를 붙였다 (「2단계 6」). 그 6건이 전부
 * 2단계인지 2단계 하나에 나머지가 확인인지 구별되지 않는다. 같은 날을 두 화면이
 * 다르게 부르지 않도록 배지와 같은 순서·같은 색을 쓴다 (app.js:LV_ORDER). */
function alertPips(r) {
  var n = r.alert_lv || (r.alert ? { [r.alert]: r.alert_n || 1 } : {});
  var on = (typeof LV_ORDER !== 'undefined' ? LV_ORDER : ['3단계', '2단계', '1단계', '확인'])
    .filter(function (lv) { return n[lv]; });
  if (!on.length) return '<span class="dim">—</span>';
  return on.map(function (lv) {
    return '<span class="lvpip sm" style="--pip:var(--lv-' + lv + ')" title="'
      + esc(lv + ' ' + n[lv] + '건') + '"><i></i><b>' + esc(lv) + ' ' + n[lv] + '</b></span>';
  }).join('');
}
