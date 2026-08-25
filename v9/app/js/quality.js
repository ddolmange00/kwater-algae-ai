/* 판정 신뢰도 — 기상청 「대기질정보」 도넛 셋 자리.
 *
 * 이 자리를 찾은 것이 이 화면의 핵심이다. 색인의 `quality` 블록이 정확히 셋이고,
 * 셋 다 "이 판정을 얼마나 믿을 수 있나"를 잰다 — 대기질과 같은 역할이다.
 * 지금까지 이 값들은 경보 탭 안에 글로 묻혀 있어서 아무도 안 봤다.
 *
 * ⚠ 레퍼런스와 **다르게** 만든 곳: 기상청 도넛은 등급 PNG 5장(ic_bg_air_lvl_00~04)
 *   중 한 장을 고르는 그림이라 값에 따라 차오르지 않는다. 우리 값은 연속이므로
 *   SVG 링이 **실제 비율만큼** 찬다. 76px 크기와 4색 팔레트는 원본 그대로다. */
'use strict';

var Q_SPEC = [
  {
    key: 'shore', lbl: '물가 편중', unit: '%',
    read: function (q, b) { return b.shore_share; },
    fill: function (v) { return v; },
    text: function (v) { return (v * 100).toFixed(0); },
    th: [0.15, 0.25, 0.40], higherBetter: false,
    scale: ['~15%', '~25%', '~40%', '40%~'],
    title: '물가 편중',
    help: '· 물가 한 줄은 물·육지 혼합 화소 · 육지 식생의 RedEdge 유입으로 값 상승<br>'
        + '· 대응 대상 중 물가 띠 비율이 높을수록 경계 오탐 가능성 증가<br>'
        + '· 출동 좌표는 물가 제외 기준으로 산출',
  },
  {
    key: 'count', lbl: '겹침 장수', unit: '장',
    read: function (q) { return q.count_median; },
    fill: function (v) { return Math.min(1, v / 18); },
    text: function (v) { return String(v); },
    th: [15, 12, 8], higherBetter: true,
    scale: ['15장~', '12~14', '8~11', '~7장'],
    title: '겹침 장수',
    help: '· 수면 화소당 중첩 프레임 수 (중앙값)<br>'
        + '· 중첩이 많을수록 태양반사·물결 잡음 감소 (1/√n)<br>'
        + '· 적으면 한두 프레임에 값이 좌우됨',
  },
  {
    key: 'cov', lbl: '촬영 커버리지', unit: '%',
    read: function (q) { return q.cov_frac; },
    fill: function (v) { return v; },
    text: function (v) { return (v * 100).toFixed(0); },
    th: [0.90, 0.75, 0.55], higherBetter: true,
    scale: ['90%~', '75~89', '55~74', '~54%'],
    title: '촬영 커버리지',
    help: '· 계획 범위 중 합성에 포함된 비율<br>'
        + '· 낮으면 일부 수역 미촬영<br>'
        + '· 미촬영 구역은 「녹조 없음」이 아니라 「미관측」',
  },
];

function ring(fillFrac, color, big, small) {
  var R = 32, C = 2 * Math.PI * R;
  var on = Math.max(0, Math.min(1, fillFrac)) * C;
  return '<svg class="q-ring" viewBox="0 0 76 76" role="img">'
    + '<circle class="track" cx="38" cy="38" r="' + R + '"/>'
    + '<circle class="bar" cx="38" cy="38" r="' + R + '" stroke="' + color + '"'
    + ' stroke-dasharray="' + on.toFixed(1) + ' ' + (C - on).toFixed(1) + '"/>'
    + '<text class="v" x="38" y="36" text-anchor="middle">' + esc(big) + '</text>'
    + '<text class="u" x="38" y="50" text-anchor="middle">' + esc(small) + '</text>'
    + '</svg>';
}

function renderQuality() {
  var st = S.st, b = blk();
  if (!st || !b) return;
  var q = st.quality || {}, box = clear($('q-row'));

  Q_SPEC.forEach(function (spec) {
    var v = spec.read(q, b);
    var lv = qLevel(v, spec.th, spec.higherBetter);
    var item = el('div', 'q-item');

    if (v == null) {
      item.innerHTML = ring(0, 'var(--grid)', '—', spec.unit)
        + '<span class="q-lbl">' + esc(spec.lbl) + '</span>'
        + '<span class="q-lvl" style="color:var(--ink-3)">기록 없음</span>';
      box.appendChild(item);
      return;
    }

    item.innerHTML = ring(spec.fill(v), QC[lv], spec.text(v), spec.unit)
      + '<span class="q-lbl">' + esc(spec.lbl)
      + '<button class="q-help" data-q="' + spec.key + '" aria-label="'
      + esc(spec.lbl) + ' 설명">?</button></span>'
      + '<span class="q-lvl" style="color:' + QC[lv] + '">' + QN[lv] + '</span>';

    /* 도움말 팝오버 — 원본 .cmp-air-legend .shadow-box */
    var pop = el('div', 'q-pop');
    pop.hidden = true;
    pop.innerHTML = '<h5>' + esc(spec.title) + '</h5><p>' + esc(spec.help) + '</p>'
      + '<ul class="q-scale">' + spec.scale.map(function (s, i) {
          return '<li><i style="background:' + QC[i] + '"></i>' + QN[i]
               + '<br>' + esc(s) + '</li>';
        }).join('') + '</ul>';
    item.appendChild(pop);
    on(item.querySelector('.q-help'), 'click', function (e) {
      e.stopPropagation();
      var wasOpen = !pop.hidden;
      document.querySelectorAll('.q-pop').forEach(function (p) { p.hidden = true; });
      pop.hidden = wasOpen;
    });
    box.appendChild(item);
  });

  /* 출처 줄 — 원본 「구로구측소 13:00 기준 / 제공: 한국환경공단」 */
  var f = st.flight;
  $('q-src').innerHTML =
    esc((st.source || 'v1') + ' 반사율 산출') + ' · '
    + esc(ymd(st.date) + (f && f.start ? ' ' + hm(f.start) : '') + ' 촬영 기준')
    + (isDemo() ? ' <span class="sample">표본</span>' : '')
    + '<br>제공: 서울시립대학교 · 한국수자원공사';
}

document.addEventListener('click', function () {
  document.querySelectorAll('.q-pop').forEach(function (p) { p.hidden = true; });
});
