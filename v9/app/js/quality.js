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
    help: 'NDWI 경계는 화소 하나 단위라 물가 한 줄은 물과 육지가 섞입니다. 섞인 화소는 '
        + '육지 식생의 RedEdge 가 들어와 값이 치솟습니다. 대응 대상 중 이 띠 안에 든 '
        + '비율이 높을수록, 잡힌 것이 실제 녹조가 아니라 경계 오탐일 가능성이 큽니다. '
        + '출동 좌표는 언제나 깎은 쪽에서 뽑습니다.',
  },
  {
    key: 'count', lbl: '겹침 장수', unit: '장',
    read: function (q) { return q.count_median; },
    fill: function (v) { return Math.min(1, v / 18); },
    text: function (v) { return String(v); },
    th: [15, 12, 8], higherBetter: true,
    scale: ['15장~', '12~14', '8~11', '~7장'],
    title: '겹침 장수',
    help: '한 수면 화소를 몇 장의 프레임이 덮었는가(중앙값)입니다. 겹칠수록 태양반사와 '
        + '물결 잡음이 1/√n 로 줄어 값이 안정됩니다. 적으면 그날 그 자리의 값이 '
        + '우연히 찍힌 한두 장에 좌우됩니다.',
  },
  {
    key: 'cov', lbl: '촬영 커버리지', unit: '%',
    read: function (q) { return q.cov_frac; },
    fill: function (v) { return v; },
    text: function (v) { return (v * 100).toFixed(0); },
    th: [0.90, 0.75, 0.55], higherBetter: true,
    scale: ['90%~', '75~89', '55~74', '~54%'],
    title: '촬영 커버리지',
    help: '계획한 범위 중 실제로 자세가 풀려 합성에 들어간 비율입니다. 낮으면 '
        + '수역 일부가 아예 안 찍힌 것이므로, "거기에 녹조가 없다"가 아니라 '
        + '"거기를 못 봤다"로 읽어야 합니다.',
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
    esc((st.source || 'v1') + ' 반사율 굽기') + ' · '
    + esc(ymd(st.date) + (f && f.start ? ' ' + hm(f.start) : '') + ' 촬영 기준')
    + (isDemo() ? ' <span class="sample">표본</span>' : '')
    + '<br>제공: 서울시립대학교 · 한국수자원공사';
}

document.addEventListener('click', function () {
  document.querySelectorAll('.q-pop').forEach(function (p) { p.hidden = true; });
});
