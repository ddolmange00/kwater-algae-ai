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
      + 'v8/data/&lt;판정&gt;/config/sites.json 에 취수탑·감시지점 좌표를 넣으면 여기에 뜹니다.</div>';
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
    + '<p class="tbl-note">※ 지점 반경 안의 물 화소만 세어 낸 값입니다. '
    + '「대응 ha」 는 짙음 이상, 「심각」 은 최상위 등급입니다.</p>';
}

/* ── 경보 ────────────────────────────────────────────────────────── */
function renderAlerts() {
  var st = S.st, evs = (st && st.alerts) || [];
  $('alert-when').textContent = st ? ymd(st.date) + ' 기준' : '';

  var box = $('alert-list');
  if (!evs.length) {
    box.innerHTML = '<div class="empty"><b>발령된 사건이 없습니다</b>'
      + '이 촬영일은 경보 규칙(v8/service/alert/rules.py)에 걸린 것이 없습니다.</div>';
  } else {
    box.innerHTML = '<div class="cards">' + evs.map(function (e) {
      return '<div class="card"><span class="lv" style="background:var(--lv-'
        + esc(e.level) + ');min-width:44px;text-align:center">' + esc(e.level) + '</span>'
        + '<span class="body"><span class="t">' + esc(e.title) + '</span>'
        + '<span class="d">' + esc(e.detail || '') + '</span></span></div>';
    }).join('') + '</div>';
  }

  /* 「판정을 믿기 전에 볼 것」 — 품질 도넛 셋을 글로 다시 푼다 */
  var b = blk(), q = (st && st.quality) || {}, out = [];
  if (b && b.shore_share >= 0.25) {
    out.push(['물가 편중 ' + pct(b.shore_share),
      '대응 대상 ' + ha(b.act_ha) + ' ha 중 ' + ha(b.act_ha - (b.act_inner_ha || 0))
      + ' ha 가 물가 ' + S.cfg.shore_m + ' m 띠 안입니다. 실제 연안 녹조인지 경계 '
      + '혼합화소 오탐인지 원본 RGB 로 가르십시오 — 지도 칩 「드론 원본」.']);
  }
  if (q.count_median != null && q.count_median < 12) {
    out.push(['겹침 ' + q.count_median + '장',
      '한 수면 화소를 덮은 프레임이 적습니다. 태양반사·물결이 안 지워져 값이 흔들립니다.']);
  }
  if (q.cov_frac != null && q.cov_frac < 0.9) {
    out.push(['촬영 커버리지 ' + pct(q.cov_frac),
      '계획 범위의 ' + pct(1 - q.cov_frac) + ' 가 합성에 안 들어갔습니다. '
      + '안 찍힌 곳은 「녹조 없음」이 아니라 「못 봄」입니다.']);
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
    : '<div class="empty">이 촬영일은 눈에 걸리는 품질 문제가 없습니다.</div>';
}

/* ── 대응 ────────────────────────────────────────────────────────── */
function renderOps() {
  var o = S.ops || { crew: [], assets: [], tickets: [] };
  var box = $('ops-body'), v = S.opsView;
  var rows = v === 'ticket' ? o.tickets : v === 'crew' ? o.crew : o.assets;

  if (!rows || !rows.length) {
    box.innerHTML = '<div class="empty"><b>등록된 자료가 없습니다</b>'
      + (v === 'ticket'
        ? '핫스팟에서 출동 지시를 만들면 여기에 쌓입니다.'
        : 'v8/data/&lt;판정&gt;/ops/ 에 실제 편성·장비 대장을 넣으면 표본이 밀려납니다.') + '</div>';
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
    '<h3>등급 눈금 — 고정입니다</h3>'
    + '<p>진단 뷰어는 색범위를 <b>그날 물화소 2~98% 분위수</b>로 잡습니다. 한 장을 잘 보이게 '
    + '하는 데는 옳지만, 모니터링은 「지난 비행보다 나빠졌나」가 본질이라 매일 다시 '
    + '정규화하면 어느 날이든 비슷해 보입니다. 그래서 서비스는 눈금을 못 박았습니다.</p>'
    + '<table class="tbl"><thead><tr><th>등급</th><th>기준선</th><th>이 날 면적</th><th>대응</th></tr></thead>'
    + '<tbody>' + scaleRows + '</tbody></table>'
    + '<p class="tbl-note">근거: ' + esc(sc.basis) + '</p>'

    + '<div class="callout">화면은 <b>연속</b>, 대응은 <b>기준선</b>입니다. 지도는 고정 구간을 '
    + '파랑→빨강 램프로 이어 칠하고, 그 위에 기준선 둘(대응 대상 · 심각)만 긋습니다. '
    + '등급으로 잘라 칠하면 경계 한 칸 차이가 색을 통째로 바꿔서, 실제로는 이어진 분포가 '
    + '계단으로 보입니다.</div>'

    + '<h3>이 등급이 <b>아닌</b> 것</h3>'
    + '<ul>'
    + '<li><b>농도가 아닙니다.</b> v1 반사율은 상대반사율이라 절대값이 물리량이 아닙니다. '
    + '실측 채수값과 회귀 보정을 붙이기 전까지 이 지수는 <b>순서만</b> 쓸 수 있습니다 — '
    + 'mg/m³ · cells/mL 로 환산하면 안 됩니다.</li>'
    + '<li><b>법정 조류경보 단계가 아닙니다.</b> 조류경보(관심·경계·조류대발생)는 채수 지점의 '
    + '남조류 세포수 2회 연속 기준입니다. 드론이 주는 것은 그 지점이 아니라 <b>면적과 분포</b>이고, '
    + '이 화면은 두 축을 섞지 않습니다.</li>'
    + '<li><b>판정을 사람이 고치지 못합니다.</b> 쓰기가 닿는 곳은 대응(ops) 뿐입니다.</li>'
    + '</ul>'

    + '<h3>이 판정은 무엇인가</h3>'
    + '<p>' + esc(methodSpec().note || '') + '</p>'

    + '<h3>자료 출처</h3>'
    + '<dl class="kv">'
    + row('촬영일', ymd(st.date) + '(' + weekday(st.date) + ')'
        + (isDemo() ? ' — 표본' : ''))
    + row('굽기', (st.source || 'v1') + ' 반사율')
    + row('해상도', (st.res_m != null ? st.res_m.toFixed(3) : '—') + ' m/화소')
    + row('물 면적', ha(st.water_ha) + ' ha')
    + row('겹침 중앙', (st.quality.count_median != null ? st.quality.count_median + ' 장' : '—'))
    + row('관측 표준편차 중앙', (st.quality.std_median != null ? st.quality.std_median : '—'))
    + row('물가 편중 배수', (st.quality.shore_ratio != null ? st.quality.shore_ratio + '배' : '—'))
    + row('촬영 커버리지', pct(st.quality.cov_frac))
    + row('쓴 프레임', (st.quality.frames_used != null ? st.quality.frames_used + ' 장' : '—'))
    + row('자료원', S.cfg.source === 'demo'
        ? '표본 (v9/demo/data) — 굽기가 들어오면 자동으로 밀려납니다'
        : 'v8/data/' + S.cfg.primary + '/index')
    + '</dl>'

    + '<h3>이 화면의 생김새는 어디서 왔나</h3>'
    + '<p>기상청 <b>날씨누리</b>(weather.go.kr)의 정보 위계와 컴포넌트 문법을 옮겼습니다. '
    + '큰 숫자 하나 → 보조지표 셋 → 지도 → 이력 → 품질 도넛 → 출처 순서가 그것입니다. '
    + '치수·색은 실제 스타일시트에서 재서 <code>v9/app/css/tokens.css</code> 에 적어 두었고, '
    + '무엇을 어떻게 바꿨는지는 <code>v9/docs/UI.md</code> 에 있습니다.</p>'
    + '<div class="callout warn">정부상징·기상청 로고·「날씨누리」 명칭과 날씨 아이콘 이미지는 '
    + '<b>가져오지 않았습니다.</b> 옮긴 것은 레이아웃·정보 위계·컴포넌트 문법입니다. '
    + '「예보」·「특보」 같은 기상 용어도 쓰지 않습니다 — 우리는 예보를 하지 않습니다.</div>';

  function row(k, v) { return '<dt>' + esc(k) + '</dt><dd>' + esc(v) + '</dd>'; }
}

/* ── 놓친 스컴 되찾기 ──────────────────────────────────────────────
 * 예전에는 녹조스컴.bat 으로만 돌릴 수 있었다. 그런데 「이 날은 흰 스컴이 빠졌네」를
 * 알아차리는 곳이 이 화면이라, 명령창을 따로 열게 하면 그 순간에 안 돌린다.
 *
 * 로직은 v8/scum/apply.py 를 **하위 프로세스로 그대로** 부른다 — 명령창으로 돌린
 * 결과와 화면으로 돌린 결과가 갈리면 안 된다. */
var _scumTimer = null;

function renderScum() {
  var box = $('scum-list');
  if (!box) return;
  get('api/scum').then(function (r) {
    var job = r.job || {}, running = job.state === 'running';

    $('scum-state').textContent = running
      ? job.date + ' ' + (job.mode === 'restore' ? '되돌리는' : '처리하는') + ' 중…'
      : job.state === 'error' ? '마지막 실행이 실패했습니다' : '';

    box.innerHTML = '<div class="cards">' + (r.dates || []).map(function (d) {
      var why = d.why;
      return '<div class="card">'
        + '<span class="rank" style="background:'
        + (d.done ? 'var(--q2)' : d.can ? 'var(--sky)' : 'var(--ink-3)') + '">'
        + (d.done ? '✓' : '·') + '</span>'
        + '<span class="body"><span class="t">' + esc(ymd(d.date))
        + (d.done ? ' <span class="lv" style="background:var(--q2)">후처리됨</span>' : '')
        + '</span><span class="d">'
        + esc(why || (d.done
            ? '판정에 스컴이 심어져 있습니다 — 되돌리면 후처리 이전으로 갑니다'
            : '가시광 흰색 ∩ 호수 − 도로 로 찾아 판정의 흰 구멍만 채웁니다'))
        + '</span></span>'
        + (d.can
            ? '<span style="display:flex;gap:6px">'
              + '<button class="btn btn-sm" data-scum="' + esc(d.date) + '"'
              + (running ? ' disabled' : '') + '>'
              + (d.done ? '다시 돌리기' : '되찾기') + '</button>'
              + (d.done
                  ? '<button class="btn btn-sm btn-danger" data-undo="' + esc(d.date) + '"'
                    + (running ? ' disabled' : '') + '>되돌리기</button>'
                  : '')
              + '</span>'
            : '')
        + '</div>';
    }).join('') + '</div>';

    if (!(r.dates || []).length) {
      box.innerHTML = '<div class="empty"><b>구워 둔 촬영일이 없습니다</b>'
        + 'python v8/build.py &lt;날짜&gt; → python v8/detect/infer.py &lt;날짜&gt; 순서로 구우면 여기에 뜹니다.</div>';
    }

    Array.prototype.forEach.call(box.querySelectorAll('[data-scum],[data-undo]'), function (b) {
      on(b, 'click', function () {
        var undo = b.hasAttribute('data-undo');
        var date = undo ? b.dataset.undo : b.dataset.scum;
        if (undo && !confirm(ymd(date) + ' 을 후처리 이전으로 되돌립니다. 계속할까요?')) return;
        startScum(date, undo);
      });
    });

    var log = $('scum-log');
    if (job.log && job.log.length) {
      log.hidden = false;
      log.textContent = job.log.join('\n');
      log.scrollTop = log.scrollHeight;
    } else if (!running) {
      log.hidden = true;
    }

    /* 돌고 있으면 계속 물어본다. 끝나면 색인이 새로 구워졌으니 화면을 다시 읽는다. */
    clearTimeout(_scumTimer);
    if (running) {
      _scumTimer = setTimeout(renderScum, 1500);
    } else if (box.dataset.was === 'running') {
      box.dataset.was = '';
      reloadAfterScum();
    }
    box.dataset.was = running ? 'running' : '';
  }).catch(function () {
    box.innerHTML = '<div class="empty">스컴 상태를 읽지 못했습니다.</div>';
  });
}

function startScum(date, restore) {
  post('api/scum', { date: date, restore: !!restore }).then(function (r) {
    if (r.error) alert(r.error);
    renderScum();
  });
}

/* 후처리가 끝나면 판정·색인이 바뀌어 있다 — 보고 있던 화면도 새로 읽어야 한다 */
function reloadAfterScum() {
  Promise.all([loadConfig(), loadSeries()])
    .then(function () { return loadDate(S.date); })
    .then(function () { fitted = false; render(); })
    .catch(function () { /* 색인이 아직 없으면 그대로 둔다 */ });
}
