/* 가까운 감시구역 표 · 경보 · 대응 · 정보.
 *
 * 표는 기상청 basic.css 의 `.table-col` 을 그대로 옮겼다 —
 * border-top:3px solid #000 / th border-bottom:1px solid #000 / td 격자 #e0e6ef.
 * 그 3px 검은 윗선 하나가 「관공서 표」 느낌의 8할이다. */
'use strict';

/* ── 가까운 감시구역 (원본 「가까운 관측지점 [실황][극값]」) ─────────── */
function renderSites() {
  var b = blk(), sc = scaleOf(), box = $('site-tbl');
  /* 목록은 설정이 진실, 지수·등급은 색인 블록에서 (같은 id). 색인 뒤에 추가한 지점은 값이 「—」 */
  var stat = {};
  ((b && b.sites) || []).forEach(function (x) { stat[x.id] = x; });
  var rows = (S.sitesCfg || []).map(function (s) { return Object.assign({}, stat[s.id] || {}, s); });
  if (!rows.length) {
    box.innerHTML = '<div class="empty"><b>감시구역 없음</b>설정 › 감시구역 · 지도 「+ 지점」</div>';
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
    var G = SITE_GROUPS[s.group] || SITE_GROUPS[2];
    html += '<tr><th scope="row" class="lbl" style="text-align:left">' + esc(s.name)
      + '<br><span class="sg sg-' + (s.group || 2) + '">' + esc(G.label) + '</span></th>';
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
  $('alert-when').textContent = st ? ymd(st.date) + ' 기준 · ' + evs.length + '건' : '';

  /* 레벨 보드 — 레벨이 열이다. 빈 레벨도 자리를 지켜 「없음」이 읽힌다 (시안 A) */
  var LV = (S.cfg.levels || []).slice().reverse();          /* 3단계 → 확인 */
  var CAP = { '3단계': '지금 출동', '2단계': '오늘 안에 계획', '1단계': '지켜봄', '확인': '판정을 믿기 전에' };
  var all = [];

  /* 사건은 두 갈래다 — 읽는 사람이 다르다.
       일자 경보  그날 수역 전체를 잰 것 · 판정을 믿을지까지  → 상황실이 먼저 본다
       구역 경보  어느 한 곳을 잰 것                          → 배를 낼 사람이 본다
     섞어 두면 「심각 18.6 ha」와 「심각 구역 2.4 ha」가 나란히 서서, 같은 자리를
     두 번 세는 것처럼 읽힌다. 가르는 자는 규칙 이름이다 (rules.py). */
  var ZONE_RULES = { hot_score: 1, hot_rest: 1 };
  function isZone(e) { return !!ZONE_RULES[e.rule]; }

  function board(rows0) {
    return '<div class="al-board">' + LV.map(function (l) {
    var rows = rows0.filter(function (e) { return e.level === l; });
    return '<div class="al-col" style="--c:var(--lv-' + esc(l) + ')">'
      + '<div class="al-col-h"><b>' + esc(l) + '</b><small>' + esc(CAP[l] || '') + '</small><span class="n num">' + rows.length + '</span></div>'
      + '<div class="al-col-b">' + (rows.length ? rows.map(function (e) {
        var i = all.push(e) - 1, t = e.target || {};
        var pv = 'api/preview?date=' + esc(st.date) + '&w=184&h=132' + (t.lat != null ? '&lat=' + t.lat + '&lon=' + t.lon + '&r=250' : '');
        /* 번호 뱃지 — 지도의 번호와 같은 것. 카드와 지도를 눈으로 잇는 끈이다
           (mapview.js:hotNum · 색도 같다: 스컴 보라 · 심각 빨강). */
        var no = e.no ? '<i class="hotnum ' + (e.scum ? 'scum' : 'severe') + '">' + e.no + '</i>' : '';
        return '<div class="al-card' + (e.scum ? ' scum' : '') + '">'
          + '<div class="pic">' + no + '<img alt="" loading="lazy" src="' + pv + '" onerror="this.parentNode.classList.add(' + "\'none\'" + ')"><span class="ph">—</span></div>'
          + '<div class="tx"><b>' + esc(e.title) + '</b>'
          /* 카드가 좁아 설명이 두 줄에서 잘린다 (shell.css `-webkit-line-clamp`).
             잘린 뒤가 기준값이라 「기준 15 ha 또는 15 %」가 안 보인다 — 커서를
             올리면 전문이 뜨게 title 을 붙인다. 제목도 길면 잘리므로 같이 준다. */
          + (e.detail ? '<p title="' + esc(e.title + ' — ' + e.detail) + '">' + esc(e.detail) + '</p>' : '')
          + (t.lat != null ? '<div class="foot"><button class="btn btn-sm" data-al="' + i + '">지도</button></div>' : '')
          + '</div></div>';
      }).join('') : '<div class="al-none">없음</div>') + '</div></div>';
    }).join('') + '</div>';
  }

  var dayEv = evs.filter(function (e) { return !isZone(e); });
  var zoneEv = evs.filter(isZone);
  var html =
      '<div class="al-grp"><h3>일자 경보 <small>그날 수역 전체 · 판정 신뢰</small>'
    + '<span class="n num">' + dayEv.length + '</span></h3>' + board(dayEv) + '</div>'
    + '<div class="al-grp"><h3>구역 경보 <small>출동할 곳</small>'
    + '<span class="n num">' + zoneEv.length + '</span></h3>' + board(zoneEv) + '</div>';
  var box = $('alert-list');
  box.innerHTML = html;
  Array.prototype.forEach.call(box.querySelectorAll('[data-al]'), function (b) {
    on(b, 'click', function () {
      var t = all[+b.dataset.al].target;
      setPage('now');
      setTimeout(function () { if (window.map) map.setView([t.lat, t.lon], 16); }, 120);
    });
  });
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
  var STCOL = { 대기: 'var(--lv-1단계)', 진행: 'var(--sky)', 완료: 'var(--q2)' };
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
      + '<span class="body"><span class="t">' + esc(t) + '</span>'
      + '<span class="d">' + d + '</span></span>'
      + (isTicket ? '<span class="n" style="font-size:13px;color:'
          + (STCOL[r.status] || 'var(--ink-3)') + '">' + esc(r.status || '')
          + '<small>' + esc(r.id || '') + '</small></span>' : '')
      + '</' + (isTicket ? 'button' : 'div') + '>';
  }).join('') + '</div>';

  /* 지시를 누르면 상태를 바꾼다 — 예전에는 이 화면이 만들기만 하고
     대기 → 진행 → 완료로 넘길 방법이 없었다 (greenalgae 화면에만 있었다). */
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
    + row('촬영일', ymd(st.date) + '(' + weekday(st.date) + ')')
    + row('산출', (st.source || 'v1') + ' 반사율')
    + row('해상도', (st.res_m != null ? st.res_m.toFixed(3) : '—') + ' m/화소')
    + row('물 면적', ha(st.water_ha) + ' ha')
    + row('겹침 중앙', (st.quality.count_median != null ? st.quality.count_median + ' 장' : '—'))
    + row('관측 표준편차 중앙', (st.quality.std_median != null ? st.quality.std_median : '—'))
    + row('물가 편중 배수', (st.quality.shore_ratio != null ? st.quality.shore_ratio + '배' : '—'))
    + row('촬영 커버리지', pct(st.quality.cov_frac))
    + row('쓴 프레임', (st.quality.frames_used != null ? st.quality.frames_used + ' 장' : '—'))
    + row('자료원', 'greenalgae/data/' + S.cfg.primary + '/index')
    + row('기상', '기상청 단기예보 · 지상관측(ASOS) — 공공데이터포털 · 공공누리 제1유형(저작자표시)')
    + '</dl>';

  function row(k, v) { return '<dt>' + esc(k) + '</dt><dd>' + esc(v) + '</dd>'; }
}
