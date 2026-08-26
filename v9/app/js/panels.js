/* 가까운 감시지점 표 · 경보 · 대응 · 정보.
 *
 * 표는 기상청 basic.css 의 `.table-col` 을 그대로 옮겼다 —
 * border-top:3px solid #000 / th border-bottom:1px solid #000 / td 격자 #e0e6ef.
 * 그 3px 검은 윗선 하나가 「관공서 표」 느낌의 8할이다. */
'use strict';

/* ── 가까운 감시지점 (원본 「가까운 관측지점 [실황][극값]」) ─────────── */
function renderSites() {
  var b = blk(), sc = scaleOf(), box = $('site-tbl');
  var rows = (b && b.sites) || [];
  if (!rows.length) {
    box.innerHTML = '<div class="empty"><b>등록된 감시지점이 없습니다</b>'
      + 'v8/data/&lt;판정&gt;/config/sites.json 에 좌표 등록 시 표시</div>';
    return;
  }
  var isNow = S.siteView === 'now';
  var head = isNow
    ? ['지점', '지수', '등급', '대응 ha', '거리']
    : ['지점', '최고 지수', '심각 ha', '가장 가까운 심각', '거리'];

  var html = '<table class="tbl"><thead><tr>'
    + head.map(function (h) { return '<th scope="col">' + esc(h) + '</th>'; }).join('')
    + '</tr></thead><tbody>';

  rows.forEach(function (s) {
    var g = s.grade || 0;
    var c = gradeHex(g, sc, S.cfg.ramp);
    var name = esc(s.name) + (s.sample ? ' <span class="sample">표본</span>' : '');
    html += '<tr><th scope="row" class="lbl" style="text-align:left">' + name
      + '<br><small style="color:var(--ink-3);font-weight:400">' + esc(s.kind || '') + '</small></th>';
    if (isNow) {
      html += '<td>' + fixVal(s.value && s.value.p50, sc) + '</td>'
        + '<td><span class="lv" style="background:' + c + '">'
        + esc(S.cfg.grade_names[g]) + '</span></td>'
        + '<td>' + ha(s.act_ha) + '</td>';
    } else {
      html += '<td>' + fixVal(s.value && s.value.max, sc) + '</td>'
        + '<td class="' + (s.severe_ha > 0 ? 'up' : '') + '">' + ha(s.severe_ha) + '</td>'
        + '<td>' + (s.severe_m == null ? '—' : s.severe_m + ' m') + '</td>';
    }
    html += '<td>' + (s.radius_m ? '반경 ' + s.radius_m + ' m' : '—') + '</td></tr>';
  });
  html += '</tbody></table>';
  box.innerHTML = html
    + '<p class="tbl-note">※ 지점 반경 내 물 화소 기준 · 대응 ha: 짙음 이상 · 심각: 최상위 등급</p>';
}

/* ── 경보 ────────────────────────────────────────────────────────── */
function renderAlerts() {
  var st = S.st, evs = (st && st.alerts) || [];
  $('alert-when').textContent = st ? ymd(st.date) + ' 기준' : '';

  /* 레벨 넷의 수 — 무엇이 급한지가 숫자 넷으로 먼저 읽혀야 한다 */
  var LV = (S.cfg.levels || []).slice().reverse();          /* 위험 → 확인 */
  var cnt = {};
  evs.forEach(function (e) { cnt[e.level] = (cnt[e.level] || 0) + 1; });
  $('alert-sum').innerHTML = LV.map(function (l) {
    return '<div class="al-tile' + (cnt[l] ? ' has' : '') + '" style="--c:var(--lv-' + esc(l) + ')">'
      + '<span class="k">' + esc(l) + '</span><b class="num">' + (cnt[l] || 0) + '<small>건</small></b></div>';
  }).join('');

  var box = $('alert-list');
  if (!evs.length) {
    box.innerHTML = '<div class="al-list"><div class="al-none">발령된 경보 없음</div></div>';
  } else {
    var rank = {}; LV.forEach(function (l, i) { rank[l] = i; });
    var rows = evs.slice().sort(function (a, b) { return (rank[a.level] || 0) - (rank[b.level] || 0); });
    box.innerHTML = '<div class="al-list">' + rows.map(function (e, i) {
      var t = e.target || {};
      return '<div class="al-row" style="--c:var(--lv-' + esc(e.level) + ')">'
        + '<span class="al-lv">' + esc(e.level) + '</span>'
        + '<span class="al-body"><b>' + esc(e.title) + '</b><span>' + esc(e.detail || '') + '</span></span>'
        + (t.lat != null ? '<button class="btn btn-sm" data-al="' + i + '">지도</button>' : '')
        + '</div>';
    }).join('') + '</div>';
    Array.prototype.forEach.call(box.querySelectorAll('[data-al]'), function (b) {
      on(b, 'click', function () {
        var t = rows[+b.dataset.al].target;
        setPage('now');
        setTimeout(function () { if (window.map) map.setView([t.lat, t.lon], 16); }, 120);
      });
    });
  }

  /* 「판정을 믿기 전에 볼 것」 — 품질 도넛 셋을 글로 다시 푼다 */
  var b = blk(), q = (st && st.quality) || {}, out = [];
  if (b && b.shore_share >= 0.25) {
    out.push(['물가 편중 ' + pct(b.shore_share),
      '대응 대상 ' + ha(b.act_ha) + ' ha 중 ' + ha(b.act_ha - (b.act_inner_ha || 0))
      + ' ha 가 물가 ' + S.cfg.shore_m + ' m 이내 · 실제 연안 녹조 여부를 원본 RGB '
      + '(지도 칩 「드론 원본」)로 확인']);
  }
  if (q.count_median != null && q.count_median < 12) {
    out.push(['겹침 ' + q.count_median + '장',
      '수면 화소당 프레임 수 부족 · 태양반사·물결 미제거로 값 불안정']);
  }
  if (q.cov_frac != null && q.cov_frac < 0.9) {
    out.push(['촬영 커버리지 ' + pct(q.cov_frac),
      '계획 범위의 ' + pct(1 - q.cov_frac) + ' 합성 미포함 · 미촬영 구역은 「녹조 없음」이 아니라 「미관측」']);
  }
  Object.keys((st && st.skipped) || {}).forEach(function (k) {
    var m = methodSpec(k);
    out.push([(m ? m.short : k) + ' 판정 제외', st.skipped[k]]);
  });

  $('alert-caveat').innerHTML = out.length
    ? '<div class="cards">' + out.map(function (r) {
        return '<div class="card"><span class="rank" style="background:var(--lv-확인)">!</span>'
          + '<span class="body"><span class="t">' + esc(r[0]) + '</span>'
          + '<span class="d">' + esc(r[1]) + '</span></span></div>';
      }).join('') + '</div>'
    : '<div class="empty">확인 사항 없음</div>';
}

/* ── 대응 ────────────────────────────────────────────────────────── */
function renderOps() {
  var o = S.ops || { crew: [], assets: [], tickets: [] };
  var box = $('ops-body'), v = S.opsView;
  var rows = v === 'ticket' ? o.tickets : v === 'crew' ? o.crew : o.assets;

  if (!rows || !rows.length) {
    box.innerHTML = '<div class="empty"><b>' + (v === 'ticket' ? '출동 지시 없음' : v === 'crew' ? '등록된 인력 없음' : '등록된 장비 없음') + '</b>'
      + (v === 'ticket' ? '현황 › 대응 대상에서 작성' : '설정 › 담당자·장비에서 추가') + '</div>';
    return;
  }
  var STCOL = { 대기: 'var(--lv-주의)', 진행: 'var(--sky)', 완료: 'var(--q2)' };
  box.innerHTML = '<div class="cards">' + rows.map(function (r) {
    var isTicket = v === 'ticket';
    var t = isTicket ? (r.work || '작업 미정') : (r.name || r.id || '—');
    var d = isTicket
      ? [r.source, r.ha != null ? ha(r.ha) + ' ha' : null,
         r.lat != null ? r.lat.toFixed(5) + ', ' + r.lon.toFixed(5) : null,
         assigneeName(r.assignee), r.memo, r.date ? ymd(r.date) + ' 판정' : null]
        .filter(Boolean).map(esc).join(' · ')
      : [r.status, r.kind, r.role, r.note].filter(Boolean).map(esc).join(' · ');
    /* 지시는 누를 수 있어야 한다 — 상태를 바꾸는 유일한 길이다.
       인력·장비는 여기서 못 바꾸므로 그냥 div 다 (누를 수 있어 보이면 안 된다). */
    return '<' + (isTicket ? 'button' : 'div') + ' class="card"'
      + (isTicket ? ' data-tk="' + esc(r.id) + '"' : '') + '>'
      + '<span class="rank" style="background:'
      + (isTicket ? (STCOL[r.status] || 'var(--ink-3)') : 'var(--sky)') + '">'
      + esc((r.id || '?').replace(/[^0-9]/g, '').slice(-2) || '·') + '</span>'
      + '<span class="body"><span class="t">' + esc(t)
      + (r.sample ? ' <span class="sample">표본</span>' : '')
      + (r.demo ? ' <span class="sample">표본 판정</span>' : '') + '</span>'
      + '<span class="d">' + d + '</span></span>'
      + (isTicket ? '<span class="n" style="font-size:13px;color:'
          + (STCOL[r.status] || 'var(--ink-3)') + '">' + esc(r.status || '')
          + '<small>' + esc(r.id || '') + '</small></span>' : '')
      + '</' + (isTicket ? 'button' : 'div') + '>';
  }).join('') + '</div>';

  /* 지시를 누르면 상태를 바꾼다 — 예전에는 이 화면이 만들기만 하고
     대기 → 진행 → 완료로 넘길 방법이 없었다 (v8 화면에만 있었다). */
  if (v === 'ticket') {
    Array.prototype.forEach.call(box.querySelectorAll('[data-tk]'), function (b) {
      on(b, 'click', function () {
        var t = rows.filter(function (x) { return x.id === b.dataset.tk; })[0];
        if (t) openTicket(t);
      });
    });
  }
}

function assigneeName(id) {
  if (!id) return null;
  var c = ((S.ops && S.ops.crew) || []).filter(function (x) { return x.id === id; })[0];
  return c ? (c.name || id) : id;
}

/* ── 정보 ────────────────────────────────────────────────────────── */
function renderInfo() {
  var st = S.st, sc = scaleOf(), b = blk();
  if (!st || !sc) return;

  var scaleRows = sc.ticks.map(function (t, i) {
    var g = i + 1;
    return '<tr><th scope="row" class="lbl"><span class="lv" style="background:'
      + gradeHex(g, sc, S.cfg.ramp) + '">' + esc(S.cfg.grade_names[g]) + '</span></th>'
      + '<td>' + esc(t.v) + ' 이상</td>'
      + '<td>' + ha(b.grade_ha[g]) + ' ha</td>'
      + '<td>' + (t.act ? '대응 대상' : '—') + '</td></tr>';
  }).join('');

  $('info-body').innerHTML =
    '<h3>등급 눈금 (고정)</h3>'
    + '<table class="tbl"><thead><tr><th>등급</th><th>기준선</th><th>이 날 면적</th><th>대응</th></tr></thead>'
    + '<tbody>' + scaleRows + '</tbody></table>'
    + '<p class="tbl-note">근거: ' + esc(sc.basis) + '</p>'


    + '<h3>판정 방법</h3>'
    + '<p>' + esc(methodSpec().note || '') + '</p>'

    + '<h3>자료 출처</h3>'
    + '<dl class="kv">'
    + row('촬영일', ymd(st.date) + '(' + weekday(st.date) + ')'
        + (isDemo() ? ' (표본)' : ''))
    + row('산출', (st.source || 'v1') + ' 반사율')
    + row('해상도', (st.res_m != null ? st.res_m.toFixed(3) : '—') + ' m/화소')
    + row('물 면적', ha(st.water_ha) + ' ha')
    + row('겹침 중앙', (st.quality.count_median != null ? st.quality.count_median + ' 장' : '—'))
    + row('관측 표준편차 중앙', (st.quality.std_median != null ? st.quality.std_median : '—'))
    + row('물가 편중 배수', (st.quality.shore_ratio != null ? st.quality.shore_ratio + '배' : '—'))
    + row('촬영 커버리지', pct(st.quality.cov_frac))
    + row('쓴 프레임', (st.quality.frames_used != null ? st.quality.frames_used + ' 장' : '—'))
    + row('자료원', S.cfg.source === 'demo'
        ? '표본 (v9/demo/data) · 실제 산출물 등록 시 자동 대체'
        : 'v8/data/' + S.cfg.primary + '/index')
    + '</dl>';

  function row(k, v) { return '<dt>' + esc(k) + '</dt><dd>' + esc(v) + '</dd>'; }
}
