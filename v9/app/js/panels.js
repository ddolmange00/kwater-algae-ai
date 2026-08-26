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

  var box = $('alert-list');
  if (!evs.length) {
    box.innerHTML = '<div class="empty"><b>발령된 사건이 없습니다</b>'
      + '해당 촬영일 경보 규칙 해당 없음</div>';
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
    : '<div class="empty">품질 특이사항 없음</div>';
}

/* ── 대응 ────────────────────────────────────────────────────────── */
function renderOps() {
  var o = S.ops || { crew: [], assets: [], tickets: [] };
  var box = $('ops-body'), v = S.opsView;
  var rows = v === 'ticket' ? o.tickets : v === 'crew' ? o.crew : o.assets;

  if (!rows || !rows.length) {
    box.innerHTML = '<div class="empty"><b>등록된 자료가 없습니다</b>'
      + (v === 'ticket'
        ? '핫스팟에서 출동 지시 작성 시 표시'
        : 'v8/data/&lt;판정&gt;/ops/ 에 실제 대장 등록 시 표본 대체') + '</div>';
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
    + '<ul><li>진단 뷰어: 당일 물 화소 2~98% 분위수로 색범위 결정 (단일 영상 판독용)</li>'
    + '<li>녹조누리: <b>고정 눈금</b> · 비행 간 증감 비교가 목적이므로 날짜별 재정규화 없음</li></ul>'
    + '<table class="tbl"><thead><tr><th>등급</th><th>기준선</th><th>이 날 면적</th><th>대응</th></tr></thead>'
    + '<tbody>' + scaleRows + '</tbody></table>'
    + '<p class="tbl-note">근거: ' + esc(sc.basis) + '</p>'

    + '<div class="callout">· 지도 표시: 고정 구간 <b>연속 램프</b>(파랑→빨강)<br>'
    + '· 대응 판단: <b>기준선 2개</b>(대응 대상 · 심각)<br>'
    + '· 등급별 단색 표시는 경계 부근 분포를 계단형으로 왜곡하므로 미사용</div>'

    + '<h3>등급의 한계</h3>'
    + '<ul>'
    + '<li><b>농도 아님</b> · v1 반사율은 상대값 · 실측 채수값 회귀 보정 전까지 순서 비교만 가능 · '
    + 'mg/m³ · cells/mL 환산 불가</li>'
    + '<li><b>법정 조류경보 단계 아님</b> · 조류경보(관심·경계·조류대발생)는 채수 지점 남조류 세포수 '
    + '2회 연속 기준 · 본 시스템은 면적·분포 정보</li>'
    + '<li><b>판정 수정 불가</b> · 쓰기 가능 영역은 대응(ops) 뿐</li>'
    + '</ul>'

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
    + '</dl>'

    + '<h3>화면 설계 근거</h3>'
    + '<ul><li>기상청 날씨누리(weather.go.kr)의 정보 위계·컴포넌트 구성 참고 · '
    + '큰 숫자 → 보조지표 → 지도 → 이력 → 품질 → 출처 순</li>'
    + '<li>색상: 서울시립대학교 전용색 (<code>v8/webkit/tokens.css</code>) · 근거 <code>v9/docs/UI.md</code></li>'
    + '<li>정부상징·기상청 로고·날씨 아이콘 미사용 · 「예보」「특보」 등 기상 용어 미사용</li></ul>';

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
      ? job.date + ' ' + (job.label || '작업') + ' 진행 중…'
      : job.state === 'error' ? '마지막 실행 실패' : '';
    var scumJob = ['scum', 'restore'].indexOf(job.kind) >= 0;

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
            ? '스컴 보정 적용됨 · 되돌리기 시 보정 이전으로 복귀'
            : '가시광 흰색 ∩ 호수 − 도로 기준 탐지 · 누락 구역만 보정'))
        + '</span></span>'
        + (d.can
            ? '<span style="display:flex;gap:6px">'
              + '<button class="btn btn-sm" data-scum="' + esc(d.date) + '"'
              + (running ? ' disabled' : '') + '>'
              + (d.done ? '재실행' : '보정 실행') + '</button>'
              + (d.done
                  ? '<button class="btn btn-sm btn-danger" data-undo="' + esc(d.date) + '"'
                    + (running ? ' disabled' : '') + '>되돌리기</button>'
                  : '')
              + '</span>'
            : '')
        + '</div>';
    }).join('') + '</div>';

    if (!(r.dates || []).length) {
      box.innerHTML = '<div class="empty"><b>산출된 촬영일 없음</b>'
        + 'python v8/build.py &lt;날짜&gt; → python v8/detect/infer.py &lt;날짜&gt; 순서로 실행 시 표시</div>';
    }

    Array.prototype.forEach.call(box.querySelectorAll('[data-scum],[data-undo]'), function (b) {
      on(b, 'click', function () {
        var undo = b.hasAttribute('data-undo');
        var date = undo ? b.dataset.undo : b.dataset.scum;
        var go = undo
          ? NURI.ask({ title: ymd(date) + ' 스컴 보정 되돌리기',
                       lines: ['보정 이전 판정(ai_orig.tif)으로 복귀', '색인 · 경보 재계산', '「재실행」으로 다시 보정 가능'],
                       ok: '되돌리기', danger: true })
          : NURI.ask({ title: ymd(date) + ' 스컴 보정',
                       lines: ['가시광 흰색 ∩ 호수 − 도로 구역을 판정에 심음', '몇 번을 돌려도 결과 동일 · 되돌리기 가능', '수 초 ~ 1분'],
                       ok: '보정 실행' });
        go.then(function (yes) { if (yes) startScum(date, undo); });
      });
    });

    var log = $('scum-log');
    if (scumJob && job.log && job.log.length) {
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
      reloadAfterJob();
    }
    box.dataset.was = running ? 'running' : '';
  }).catch(function () {
    box.innerHTML = '<div class="empty">스컴 상태 조회 실패</div>';
  });
}

function startScum(date, restore) {
  post('api/scum', { date: date, restore: !!restore }).then(function (r) {
    if (r.error) NURI.notify(r.error, { err: true });
    renderScum();
    pollJobs();
  });
}
