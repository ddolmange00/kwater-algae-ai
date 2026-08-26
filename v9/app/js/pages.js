/* 새 화면들 — 산출(촬영일 · 실행 로그 · 판정 방법) · 모델 목록 · 설정 넷 · 설치 안내,
 * 그리고 도구 판 셋(라벨링 · 학습 · 진단 뷰어)을 셸에 붙이는 일.
 *
 * 값 옆에 사유를 적는다 (MOOD ⑧). 설정은 **읽기만** 한다 — 임계값을 화면에서 고치게
 * 하면 명령으로 돌린 색인과 화면이 다른 자를 쓰게 된다. 대신 어느 파일인지를 적는다. */
'use strict';

/* ── 불러오기 ────────────────────────────────────────────────────── */
function loadPipeline() { return get('api/pipeline').then(function (p) { S.pipe = p; return p; }); }
function loadSettings() {
  if (S.settings) return Promise.resolve(S.settings);
  return get('api/settings').then(function (s) { S.settings = s; return s; });
}
function loadModels() { return get('api/models').then(function (m) { S.models = m; return m; }); }

/* ── 도구 판 — 라벨링 · 학습 · 진단 뷰어 ──────────────────────────
 * 각 앱은 window.LABEL / TRAIN / VIEWER 로 {mount, show, hide, open} 만 내놓는다.
 * mount 는 한 번, show/hide 는 화면을 오갈 때마다. 판은 숨겨도 떼지 않는다 —
 * 캔버스에 칠하던 것이 남아야 한다. */
var APPS = {};
function ensureApp(name) {
  var A = window[name];
  if (!A) return Promise.reject(new Error(name + ' 없음'));
  if (!APPS[name]) {
    var id = { LABEL: 'label', TRAIN: 'train', VIEWER: 'viewer' }[name];
    APPS[name] = Promise.resolve(A.mount($('pane-' + id))).catch(function (e) {
      $('pane-' + id).innerHTML = '<div class="empty" style="margin:40px auto;max-width:560px">'
        + '<b>화면을 불러오지 못했습니다</b>' + esc(String(e.message || e)) + '</div>';
      throw e;
    });
  }
  return APPS[name];
}
function appEnter(name, id) {
  return function (arg) {
    ensureApp(name).then(function () {
      if (S.tab !== id) return;
      window[name].show();
      if (arg) window[name].open(arg);
    }).catch(function () { /* 위에서 적었다 */ });
  };
}
function appLeave(name) {
  return function () { if (APPS[name] && window[name]) window[name].hide(); };
}

/* ── 산출 › 촬영일 ────────────────────────────────────────────────── */
var _pipeTimer = null;
function renderPipelinePage() {
  if (S.tab === 'dates') renderDates();
  if (S.tab === 'joblog') renderJoblog();
  clearTimeout(_pipeTimer);
  if (S.pipe && S.pipe.job && S.pipe.job.state === 'running' && (S.tab === 'dates' || S.tab === 'joblog')) {
    _pipeTimer = setTimeout(function () { loadPipeline().then(renderPipelinePage); }, 1500);
  }
}

function mark(ok, label) {
  return ok ? '<span class="st-ok" title="' + esc(label) + ' 있음">✓</span>'
            : '<span class="st-no" title="' + esc(label) + ' 없음">–</span>';
}

function renderDates() {
  var box = $('dates-body'), p = S.pipe;
  if (!p) return;
  var job = p.job || {}, busy = job.state === 'running';
  var ai = p.primary === 'ai';
  $('dates-sub').textContent = '주 판정 ' + (ai ? 'AI' : '규칙식') + ' · 폴더에서 그대로 읽음 · 명령으로 돌린 것도 같이 표시';
  $('dates-state').innerHTML = busy
    ? '<b class="run">' + esc(job.date + ' ' + job.label) + ' 진행 중…</b>'
    : job.state === 'error' ? '<b class="err">마지막 실행 실패</b> · <a href="#joblog" style="text-decoration:underline">로그</a>'
    : '';

  if (!p.dates.length) {
    box.innerHTML = '<div class="empty"><b>촬영일 없음</b>'
      + '원본 폴더(설정 › 폴더·포트)에 YYYYMMDD 폴더를 넣으면 여기에 표시</div>';
    return;
  }
  var html = '<table class="tbl"><thead><tr>'
    + '<th>촬영일</th><th>원본</th><th>자세</th><th>산출</th><th>AI 판정</th><th>색인</th><th>경보</th><th>스컴</th><th>다음 단계</th>'
    + '</tr></thead><tbody>';
  p.dates.forEach(function (d) {
    var next = '', why = '';
    if (!d.bake) {
      if (d.sfm) next = btnRun('build', d.date, '산출', busy);
      else why = d.raw ? '자세 없음 · python v8/pose/sfm.py ' + d.date : '원본 없음';
    } else if (ai && !d.ai) {
      next = btnRun('infer', d.date, 'AI 판정', busy);
    } else if (!d.index) {
      next = btnRun('index', d.date, '색인', busy);
    } else {
      next = '<a class="btn btn-sm" href="#now">현황</a> '
        + (d.ai ? '' : btnRun('infer', d.date, 'AI 판정', busy, true) + ' ')
        + btnRun('index', d.date, '다시 색인', busy, true);
    }
    html += '<tr><td class="num"><b>' + esc(ymd(d.date)) + '</b></td>'
      + '<td>' + (d.raw ? '<span class="st-ok">✓</span> <span class="dim">' + d.frames + '장</span>' : mark(false, '원본')) + '</td>'
      + '<td>' + mark(d.sfm, '자세') + '</td>'
      + '<td>' + mark(d.bake, '산출') + (d.bake && !d.rgb ? ' <span class="dim">RGB 없음</span>' : '') + '</td>'
      + '<td>' + mark(d.ai, 'AI 판정') + '</td>'
      + '<td>' + mark(d.index, '색인') + '</td>'
      + '<td>' + mark(d.alert, '경보') + '</td>'
      + '<td>' + (d.scum ? '<span class="st-part" title="스컴 보정 적용됨">보정</span>' : mark(false, '스컴 보정')) + '</td>'
      + '<td class="act">' + (next || '<span class="dim">' + esc(why) + '</span>') + '</td></tr>';
  });
  html += '</tbody></table>'
    + '<p class="tbl-note">· 순서: 원본 → 자세(SfM) → 산출(정사영상·지수) → AI 판정 → 색인·경보<br>'
    + '· 자세 산출은 명령 전용 (시간이 김 · GPU 필요) · 나머지는 이 표에서 실행 · 한 번에 하나<br>'
    + '· 스컴 보정: 현장 › 대응 › 스컴 후처리</p>';
  box.innerHTML = html;
  Array.prototype.forEach.call(box.querySelectorAll('[data-run]'), function (b) {
    on(b, 'click', function () {
      var kind = b.dataset.run, date = b.dataset.date;
      var name = { build: '산출', infer: 'AI 판정', index: '색인' }[kind];
      var why = {
        build: ['정사영상 · 물 마스크(NDWI) · 지수(NDCI) 산출', '수십 분 · GPU 권장 · python v8/build.py ' + date],
        infer: ['AI 판정 · 1.5~3분 · GPU', '판정 모델: 설정 › 폴더·포트 「판정 모델」'],
        index: ['색인 · 경보 재계산 · 수 초', '끝나면 현황·경보가 새로 읽힘'],
      }[kind];
      NURI.ask({ title: ymd(date) + ' ' + name, lines: why.concat(['한 번에 하나 · 진행은 산출 › 실행 로그 · 레일 「진행」']),
                 ok: name + ' 시작' }).then(function (yes) {
        if (!yes) return;
        post('api/run', { kind: kind, date: date }).then(function (r) {
          if (r.error) NURI.notify(r.error, { err: true });
          else NURI.notify(ymd(date) + ' ' + name + ' 시작', { action: { label: '실행 로그', fn: function () { setPage('joblog'); } } });
          loadPipeline().then(renderPipelinePage);
          pollJobs();
        });
      });
    });
  });
}
function btnRun(kind, date, label, busy, quiet) {
  return '<button class="btn btn-sm' + (quiet ? '' : ' btn-go') + '" data-run="' + kind + '" data-date="' + date + '"'
    + (busy ? ' disabled title="다른 작업 진행 중"' : '') + '>' + esc(label) + '</button>';
}

/* ── 산출 › 실행 로그 ─────────────────────────────────────────────── */
function renderJoblog() {
  var p = S.pipe, job = (p && p.job) || {};
  var st = $('joblog-state'), log = $('joblog-log');
  if (!job.state || job.state === 'idle') {
    st.innerHTML = '실행한 작업 없음 · 산출 › 촬영일 에서 시작';
    log.hidden = true;
    return;
  }
  var cls = job.state === 'running' ? 'run' : job.state === 'done' ? 'ok' : 'err';
  st.innerHTML = '<b class="' + cls + '">' + esc(JOB_STATE[job.state] || job.state) + '</b> · '
    + esc(job.label + ' ' + job.date) + (job.rc != null && job.rc !== 0 ? ' · 종료 코드 ' + job.rc : '');
  log.hidden = false;
  var atEnd = log.scrollTop + log.clientHeight >= log.scrollHeight - 8;
  log.textContent = (job.log || []).join('\n') || '(출력 없음)';
  if (atEnd || job.state === 'running') log.scrollTop = log.scrollHeight;
}

/* ── 산출 › 판정 방법 ────────────────────────────────────────────── */
function renderMethods() {
  var box = $('methods-body');
  if (!S.cfg) return;
  var rows = S.cfg.methods.map(function (m) {
    var sc = m.scale;
    return '<tr><th scope="row" class="lbl" style="text-align:left">' + esc(m.label)
      + (m.id === S.cfg.primary ? ' <span class="lv" style="background:var(--sky)">주 판정</span>' : '') + '</th>'
      + '<td class="path">' + esc(m.file || '') + '</td>'
      + '<td>' + esc(m.unit || '—') + '</td>'
      + '<td style="text-align:left;font-family:var(--font);font-size:13.5px;line-height:1.6">' + esc(m.note || '')
      + (sc ? '<br><span class="dim">눈금 ' + esc(sc.range[0]) + ' ~ ' + esc(sc.range[1]) + ' · 기준선 '
          + sc.ticks.map(function (t) { return t.v; }).join(' / ') + '</span>' : '') + '</td></tr>';
  }).join('');
  box.innerHTML = '<table class="tbl left"><thead><tr><th>판정</th><th>산출 파일</th><th>단위</th><th>설명</th></tr></thead>'
    + '<tbody>' + rows + '</tbody></table>'
    + '<h3 style="margin:26px 0 8px;font-size:17px;font-weight:800">산출 순서</h3>'
    + '<div class="callout">'
    + '① 자세 · <span class="cmd">python v8/pose/sfm.py &lt;날짜&gt;</span> · 6자유도 SfM · 프레임 위치·자세<br>'
    + '② 산출 · <span class="cmd">python v8/build.py &lt;날짜&gt;</span> · 반사율 → 정사영상 · 물 마스크(NDWI) · 지수(NDCI)<br>'
    + '③ AI 판정 · <span class="cmd">python v8/detect/infer.py &lt;날짜&gt;</span> · 판정 모델(설정 › 폴더 「판정 모델」)<br>'
    + '④ 색인·경보 · <span class="cmd">python v8/index.py</span> · 등급 면적 · 핫스팟 · 감시지점 · 경보 규칙<br>'
    + '· ②③④ 는 산출 › 촬영일 표에서 실행 가능 · 명령과 같은 스크립트를 하위 프로세스로 호출</div>';
}

/* ── 모델 › 모델 목록 ────────────────────────────────────────────── */
function renderModels() {
  var box = $('models-body'), m = S.models;
  if (!m) return;
  $('models-sub').textContent = 'runs/<이름>/best.json · 판정 적용은 모델 › 학습 ③';
  if (!m.models.length) {
    box.innerHTML = '<div class="empty"><b>학습된 모델 없음</b>' + esc(m.dir) + ' 아래 &lt;이름&gt;/best.pt · 모델 › 학습 에서 생성</div>';
    return;
  }
  var f3 = function (v) { return v == null ? '—' : (+v).toFixed(3); };
  box.innerHTML = '<table class="tbl"><thead><tr><th>모델</th><th>구조</th><th>epoch</th><th>τ</th><th>IoU</th><th>Dice</th>'
    + '<th>정밀도</th><th>재현율</th><th>판정 적용</th></tr></thead><tbody>'
    + m.models.map(function (r) {
      return '<tr' + (r.active ? ' style="background:var(--sky-dim)"' : '') + '>'
        + '<th scope="row" class="lbl" style="text-align:left">' + esc(r.name)
        + (r.exists ? '' : ' <span class="sample">best.pt 없음</span>') + '</th>'
        + '<td>' + esc(r.arch || '—') + '</td><td>' + (r.epoch == null ? '—' : r.epoch) + '</td>'
        + '<td>' + (r.tau == null ? '—' : r.tau) + '</td>'
        + '<td><b>' + f3(r.iou) + '</b></td><td>' + f3(r.dice) + '</td><td>' + f3(r.precision) + '</td><td>' + f3(r.recall) + '</td>'
        + '<td>' + (r.active ? '<span class="lv" style="background:var(--ok)">적용 중</span>' : '<span class="dim">—</span>') + '</td></tr>';
    }).join('')
    + '</tbody></table>'
    + '<p class="tbl-note">· 적용 중 모델: <span class="cmd">' + esc(m.active) + '</span> (runs/active.txt)<br>'
    + '· IoU·Dice: 검증 촬영일 기준 · 시험일 성적은 학습 ③ 화면<br>'
    + '· 적용 변경 후 AI 판정을 다시 산출해야 화면에 반영 (산출 › 촬영일 「AI 판정」)</p>';
}

/* ── 설정 › 판정·경보 기준 ───────────────────────────────────────── */
function renderRules() {
  var box = $('rules-body'), s = S.settings;
  if (!s || !S.cfg) return;
  var g = s.grade, html = '';
  html += '<h3>등급 눈금</h3>';
  S.cfg.methods.forEach(function (m) {
    var sc = m.scale;
    if (!sc) return;
    html += '<p class="tbl-note" style="margin:6px 0 4px"><b>' + esc(m.label) + '</b> · 범위 ' + esc(sc.range[0]) + ' ~ ' + esc(sc.range[1]) + '</p>'
      + '<table class="tbl"><thead><tr><th>등급</th><th>기준선</th><th>대응</th></tr></thead><tbody>'
      + sc.ticks.map(function (t, i) {
        var gi = i + 1;
        return '<tr><th scope="row" class="lbl"><span class="lv" style="background:' + gradeHex(gi, sc, S.cfg.ramp) + '">'
          + esc(S.cfg.grade_names[gi]) + '</span></th><td>' + esc(t.v) + ' 이상</td>'
          + '<td>' + (gi >= g.severe ? '심각' : gi >= g.act ? '대응 대상' : '—') + '</td></tr>';
      }).join('') + '</tbody></table>'
      + (sc.basis ? '<p class="tbl-note">근거: ' + esc(sc.basis) + '</p>' : '');
  });
  html += '<div class="callout">· 대응 대상 등급 ' + g.act + ' (' + esc(g.names[g.act]) + ') 이상 · 심각 등급 ' + g.severe
    + ' (' + esc(g.names[g.severe]) + ')<br>· 물가 제외 폭 ' + g.shore_m + ' m · 지시 좌표는 물가 제외 판정에서 산출<br>'
    + '· 수정 위치 <span class="cmd">' + esc(g.where) + '</span> · 수정 후 <span class="cmd">python v8/index.py --all</span></div>';

  html += '<h3>경보 규칙</h3>'
    + '<p class="tbl-note" style="margin:6px 0 4px">레벨 ' + s.alert.levels.map(function (l) {
        return '<span class="lv" style="background:var(--lv-' + esc(l) + ')">' + esc(l) + '</span>';
      }).join(' ') + ' · 주 판정 하나만 판단</p>'
    + '<table class="tbl left"><thead><tr><th>임계값</th><th>값</th><th>뜻</th></tr></thead><tbody>'
    + s.alert.thresholds.map(function (t) {
      return '<tr><td class="path">' + esc(t[0]) + '</td><td class="num"><b>' + esc(t[1]) + '</b> ' + esc(t[2]) + '</td>'
        + '<td style="font-family:var(--font)">' + esc(t[3]) + '</td></tr>';
    }).join('') + '</tbody></table>'
    + '<div class="callout">· 수정 위치 <span class="cmd">' + esc(s.alert.where) + '</span> · 수정 후 <span class="cmd">' + esc(s.alert.rebuild) + '</span> (저장된 사건 재판정)<br>'
    + '· 법정 조류경보와 무관 · 본 시스템 내부 경보</div>';

  html += '<h3>스컴 후처리</h3>'
    + '<dl class="kv"><dt>가시광 흰색 임계</dt><dd>' + s.scum.white + ' · 낮출수록 넓게 탐지</dd>'
    + '<dt>보정 판정값</dt><dd>' + s.scum.value + ' · 심각 등급 이상</dd>'
    + '<dt>고정마스크 지역</dt><dd>' + esc(s.scum.region) + ' · 도로·호수 마스크 (사람이 그림)</dd>'
    + '<dt>수정 위치</dt><dd>' + esc(s.scum.where) + '</dd></dl>';
  box.innerHTML = html;
}

/* ── 설정 › 폴더·포트 ────────────────────────────────────────────── */
function renderPaths() {
  var box = $('paths-body'), s = S.settings;
  if (!s) return;
  box.innerHTML = '<dl class="kv"><dt>지역</dt><dd>' + esc(s.region ? s.region.name + ' (' + s.region.id + ')' : '—')
    + ' · 바꾸려면 상단 지역 칩 또는 설정 › 지역</dd>'
    + '<dt>주 판정</dt><dd>' + esc(s.primary) + ' · 포트 ' + location.port
    + ' · 바꾸려면 <span class="cmd">녹조누리.bat ai</span> (AI · :8015)</dd>'
    + '<dt>파이썬</dt><dd>' + esc(s.python) + '</dd>'
    + '<dt>서버</dt><dd>하나 · 현장·산출·모델·설정 전부 이 주소 · 학습·전처리는 서버 안에서 진행</dd></dl>'
    + '<table class="tbl left" style="margin-top:18px"><thead><tr><th>용도</th><th>경로</th><th>있음</th><th>바꾸는 법</th></tr></thead><tbody>'
    + s.paths.map(function (p) {
      return '<tr><th scope="row" class="lbl">' + esc(p[0]) + '</th><td class="path">' + esc(p[1]) + '</td>'
        + '<td style="text-align:center">' + mark(p[2], p[0]) + '</td>'
        + '<td class="dim">' + (p[3] ? (p[3].indexOf('/') >= 0 ? esc(p[3]) : '환경변수 ' + esc(p[3])) : '고정 (v8/paths.py)') + '</td></tr>';
    }).join('') + '</tbody></table>'
    + '<p class="tbl-note">· 경로는 저장소 기준 상대경로 · 원본 폴더는 <span class="cmd">python v9/serve.py --raw &lt;경로&gt;</span> 또는 라벨링 화면 「원본 폴더 변경」<br>'
    + '· 학습셋 폴더 <span class="cmd">--label-root</span> · 판정 모델은 모델 › 학습 ③ 「판정에 적용」</p>';
}

/* ── 설정 › 감시지점 ─────────────────────────────────────────────── */
function renderSitesCfg() {
  var box = $('sites-body'), s = S.settings;
  if (!s) return;
  if (!s.sites.length) {
    box.innerHTML = '<div class="empty"><b>등록된 감시지점 없음</b>v8/data/&lt;판정&gt;/config/sites.json 에 좌표 등록 시 표시</div>';
    return;
  }
  box.innerHTML = '<table class="tbl"><thead><tr><th>ID</th><th>이름</th><th>종류</th><th>위도</th><th>경도</th><th>반경</th><th>비고</th></tr></thead><tbody>'
    + s.sites.map(function (x) {
      return '<tr><td>' + esc(x.id) + '</td><th scope="row" class="lbl" style="text-align:left">' + esc(x.name)
        + (x.sample ? ' <span class="sample">표본</span>' : '') + '</th><td>' + esc(x.kind || '—') + '</td>'
        + '<td>' + (x.lat != null ? x.lat.toFixed(6) : '—') + '</td><td>' + (x.lon != null ? x.lon.toFixed(6) : '—') + '</td>'
        + '<td>' + (x.radius_m ? x.radius_m + ' m' : '—') + '</td>'
        + '<td class="dim" style="font-family:var(--font)">' + esc(x.note || '') + '</td></tr>';
    }).join('') + '</tbody></table>'
    + '<p class="tbl-note">· 파일 <span class="cmd">v8/data/' + esc(s.primary) + '/config/sites.json</span> · 좌표 WGS84<br>'
    + '· 수정 후 <span class="cmd">python v8/index.py --all</span> → 감시지점 표·경보(위험 규칙) 재계산<br>'
    + '· 표본 = 지어낸 좌표 · 실제 취수탑·감시점으로 교체 필요</p>';
}

/* ── 설정 › 담당자·장비 ──────────────────────────────────────────── */
function renderCrewCfg() {
  var box = $('crew-body'), o = S.ops || { crew: [], assets: [] };
  var stc = { 대기: 'var(--lv-주의)', 이동: 'var(--sky)', 작업: 'var(--ok)', 복귀: 'var(--ink-3)' };
  var crew = (o.crew || []).map(function (c) {
    return '<tr><td>' + esc(c.id) + '</td><th scope="row" class="lbl" style="text-align:left">' + esc(c.name || '—')
      + (c.sample ? ' <span class="sample">표본</span>' : '') + '</th>'
      + '<td>' + esc(c.role || '—') + '</td><td>' + (c.people != null ? c.people + '명' : '—') + '</td>'
      + '<td>' + esc(c.boat || '—') + '</td><td>' + esc(c.tel || '—') + '</td>'
      + '<td><span class="lv" style="background:' + (stc[c.status] || 'var(--ink-3)') + '">' + esc(c.status || '—') + '</span>'
      + (c.reported_at ? '<br><span class="dim">' + esc(String(c.reported_at).slice(5, 16).replace('T', ' ')) + '</span>' : '') + '</td></tr>';
  }).join('');
  var assets = (o.assets || []).map(function (a) {
    return '<tr><td>' + esc(a.id) + '</td><th scope="row" class="lbl" style="text-align:left">' + esc(a.name || '—')
      + (a.sample ? ' <span class="sample">표본</span>' : '') + '</th>'
      + '<td>' + esc(a.kind || '—') + '</td><td>' + esc(a.state || a.status || '—') + '</td>'
      + '<td>' + (a.lat != null ? a.lat.toFixed(4) + ', ' + a.lon.toFixed(4) : '—') + '</td></tr>';
  }).join('');
  box.innerHTML = '<h3>인력</h3>'
    + (crew ? '<table class="tbl"><thead><tr><th>ID</th><th>반</th><th>역할</th><th>인원</th><th>선박</th><th>연락</th><th>상태</th></tr></thead><tbody>' + crew + '</tbody></table>'
            : '<div class="empty">등록된 인력 없음</div>')
    + '<h3 style="margin-top:26px">장비</h3>'
    + (assets ? '<table class="tbl"><thead><tr><th>ID</th><th>장비</th><th>종류</th><th>상태</th><th>위치</th></tr></thead><tbody>' + assets + '</tbody></table>'
              : '<div class="empty">등록된 장비 없음</div>')
    + '<p class="tbl-note">· 파일 <span class="cmd">v8/data/&lt;판정&gt;/ops/crew.json · assets.json</span> · 상황실이 직접 편집<br>'
    + '· 상태 보고(대기·이동·작업·복귀)는 현장 › 대응 › 인력 · 표본은 실자료 등록 시 대체</p>';
}

/* ── 정보 › 설치·실행 ────────────────────────────────────────────── */
function renderInstall() {
  $('install-body').innerHTML =
    '<h3>설치 (PC 당 한 번)</h3>'
    + '<ul><li><span class="cmd">설치.bat</span> · 가상환경(.venv) + numpy → 녹조누리 실행 · 나머지는 <b>정보 › 설치 마법사</b> (GPU 에 맞는 torch 판)</li>'
    + '<li><span class="cmd">설치.bat 전부</span> · 화면 없이 전부 (CPU 판 torch) · <span class="cmd">설치.bat 라벨링</span> · numpy 만</li>'
    + '<li>파이썬 3.10 이상 · "Add python to PATH" 체크</li></ul>'
    + '<h3>실행</h3>'
    + '<table class="tbl left"><thead><tr><th>실행기</th><th>화면</th><th>주소</th></tr></thead><tbody>'
    + '<tr><td class="path">녹조누리.bat</td><td>규칙식 판정 · 현장·산출·모델·설정 전부</td><td class="path">http://127.0.0.1:8014/</td></tr>'
    + '<tr><td class="path">녹조누리.bat ai</td><td>AI 판정 (경보·지시가 AI 를 따름)</td><td class="path">http://127.0.0.1:8015/</td></tr>'
    + '<tr><td class="path">녹조누리.bat demo</td><td>표본 재생성 후 실행</td><td class="path">http://127.0.0.1:8014/</td></tr>'
    + '<tr><td class="path">밴드비교.bat</td><td>두 지점 raw 5밴드 스펙트럼 (별도 도구)</td><td class="path">http://127.0.0.1:8830/</td></tr>'
    + '</tbody></table>'
    + '<div class="callout">· 서버 하나 · 라벨링·학습·진단 뷰어 포함 · 검은 창을 닫으면 돌던 학습·산출도 멈춤<br>'
    + '· 2026-08-26 이전의 라벨링.bat · 학습.bat · 진단뷰어.bat 은 없어짐 (모델 메뉴로 이동)</div>'
    + '<h3>자료 폴더</h3>'
    + '<ul><li>원본 <span class="cmd">data/raw_kwater/&lt;지역&gt;/&lt;YYYYMMDD&gt;/{Blue,Green,Red,Rededge,Nir}/*.tif</span></li>'
    + '<li>학습셋 <span class="cmd">dataset/&lt;YYYYMMDD&gt;/</span> · 라벨링 화면 「전처리」가 생성</li>'
    + '<li>산출 <span class="cmd">v8/out/&lt;YYYYMMDD&gt;/</span> · 색인 <span class="cmd">v8/data/&lt;판정&gt;/index/</span></li>'
    + '<li>모델 <span class="cmd">runs/&lt;이름&gt;/best.pt</span> · 적용 중 모델 <span class="cmd">runs/active.txt</span></li></ul>'
    + '<h3>명령 (화면 없이)</h3>'
    + '<ul><li><span class="cmd">python v9/serve.py --raw D:/원본 --label-root ./dataset</span> · 폴더 지정 실행</li>'
    + '<li><span class="cmd">python v8/build.py &lt;날짜&gt;</span> → <span class="cmd">python v8/detect/infer.py &lt;날짜&gt;</span> → <span class="cmd">python v8/index.py</span></li>'
    + '<li>규칙 수정 후 <span class="cmd">python v8/index.py --all</span> (저장된 경보 재작성)</li></ul>';
}

/* ── 지역 — 칩 · 피커 · 전환 · 설정 표 ─────────────────────────────
 * 지역(수역)은 서버의 config/regions.json 이 정한다. 바꾸면 서버가 종료 코드 3 으로
 * 나가고 감독 루프가 다시 띄운다 — 화면은 덮개를 띄우고 /api/config 의 started 가
 * 바뀔 때까지 기다렸다가 새로고침한다. */
function loadRegions() { return get('api/regions').then(function (r) { S.regions = r; return r; }); }

function renderRegion() {
  var r = S.cfg && S.cfg.region;
  var chip = $('region-chip');
  if (chip) chip.innerHTML = ico('pin') + '<span>' + esc(r ? r.name : '지역 —') + '</span>' + ico('chev');
  var sr = $('side-region');
  if (sr) sr.textContent = r ? r.name + ' · 드론 다중분광' : '드론 다중분광 녹조 대응';
}
function wireRegionChip() {
  on($('region-chip'), 'click', openRegionPicker);
  on($('region-add'), 'click', function () { editRegion(null); });
}
function regionSub(x) {
  var st = x.stats || {};
  return '원본 ' + st.raw + '일 · 산출 ' + st.out + '일 · 색인 ' + st.index + '일 · 학습셋 ' + st.dataset + '일'
    + (x.mode === 'auto' ? ' · 자동 배치' : '');
}
function openRegionPicker() {
  loadRegions().then(function (r) {
    return NURI.pick({
      title: '지역',
      text: '고르면 서버가 다시 뜸 (3~5초) · 진행 중 작업이 있으면 전환 불가',
      items: r.regions.map(function (x) {
        return { id: x.id, label: x.name, sub: regionSub(x), on: x.active };
      }),
      onLabel: '현재', extra: { id: '__cfg', label: '지역 설정' },
    });
  }).then(function (id) {
    if (!id) return;
    if (id === '__cfg') return setPage('regions');
    if (S.regions && id === S.regions.active) return;
    switchRegion(id);
  });
}
function switchRegion(id) {
  var r = (S.regions.regions || []).filter(function (x) { return x.id === id; })[0];
  if (!r) return;
  NURI.ask({
    title: '지역 전환 · ' + r.name,
    lines: ['서버 다시 시작 · 3~5초 · 화면 자동 새로고침',
            '진행 중 작업(전처리 · AI 사전 라벨 · 학습 · 산출)이 있으면 전환 불가',
            '원본 · 산출 · 색인 · 학습셋이 ' + (r.base || r.data) + ' 기준으로 바뀜'],
    ok: '전환',
  }).then(function (yes) {
    if (!yes) return;
    post('api/region/switch', { id: id }).then(function (res) {
      if (res.error) return NURI.notify(res.error, { err: true });
      waitRestart('지역 전환 중…', (S.cfg.region || {}).name + ' → ' + r.name);
    });
  });
}
/* 서버가 다시 뜰 때까지 — /api/config 의 started 가 바뀌면 새로 뜬 것 */
function waitRestart(title, msg) {
  var was = S.cfg && S.cfg.started;
  $('switching-t').textContent = title;
  $('switching-m').textContent = msg || '';
  $('switching').hidden = false;
  var t0 = Date.now();
  (function tick() {
    if (Date.now() - t0 > 60000) {
      $('switching-t').textContent = '서버가 다시 뜨지 않음';
      $('switching-m').textContent = '검은 창(녹조누리.bat)을 확인 · 직접 새로고침';
      return;
    }
    fetch('api/config', { cache: 'no-store' }).then(function (r) { return r.ok ? r.json() : null; })
      .then(function (c) {
        if (c && c.started && c.started !== was) { location.reload(); return; }
        setTimeout(tick, 700);
      }).catch(function () { setTimeout(tick, 700); });
  })();
}

/* ── 설정 › 지역 ─────────────────────────────────────────────────── */
function renderRegions() {
  var box = $('regions-body'), R = S.regions;
  if (!R) return;
  var html = '<div class="rg-root"><b>자동 배치 뿌리</b>'
    + '<input id="rg-root" value="' + esc(R.regions_root) + '" spellcheck="false">'
    + '<button class="btn btn-sm" id="rg-root-browse">찾기…</button>'
    + '<button class="btn btn-sm btn-go" id="rg-root-save">저장</button></div>'
    + '<p class="rg-note">· 자동 배치 지역은 <span class="cmd">' + esc(R.regions_root) + '/&lt;id&gt;/{raw · sfm · out · data · dataset}</span> — 폴더에 원본을 넣으면 산출 › 촬영일에 뜸<br>'
    + '· 직접 지정 지역은 경로를 하나씩 적음 (대청호는 예전 폴더 그대로)'
    + (R.env_override ? '<br>· <b>환경변수 ALGAE_REGION=' + esc(R.env_override) + '</b> 이 활성 지역을 덮어쓰는 중' : '') + '</p>'
    + '<table class="tbl left"><thead><tr><th>지역</th><th>방식</th><th>원본</th><th>자세</th><th>산출</th><th>색인</th><th>학습셋</th><th>위치</th><th></th></tr></thead><tbody>';
  R.regions.forEach(function (x) {
    var st = x.stats || {}, ex = st.exists || {};
    var cell = function (k, n) { return '<td style="text-align:center">' + (ex[k] ? '<b class="num">' + n + '</b>' : '<span class="st-no" title="폴더 없음">–</span>') + '</td>'; };
    html += '<tr' + (x.active ? ' style="background:var(--sky-dim)"' : '') + '>'
      + '<th scope="row" class="lbl"><b>' + esc(x.name) + '</b>' + (x.active ? ' <span class="lv" style="background:var(--ok)">활성</span>' : '')
      + '<br><span class="dim" style="font-family:var(--font-mono)">' + esc(x.id) + '</span></th>'
      + '<td>' + (x.mode === 'auto' ? '자동' : '직접') + '</td>'
      + cell('raw', st.raw + '일') + cell('sfm', st.sfm + '일') + cell('out', st.out + '일') + cell('data', st.index + '일') + cell('dataset', st.dataset + '일')
      + '<td class="path" title="' + esc(x.base || x.raw) + '">' + esc(shortPathN(x.base || x.raw, 46)) + '</td>'
      + '<td class="act"><button class="btn btn-sm" data-edit="' + esc(x.id) + '">편집</button> '
      + (x.active ? '' : '<button class="btn btn-sm btn-go" data-switch="' + esc(x.id) + '">전환</button> '
                        + '<button class="btn btn-sm btn-danger" data-del="' + esc(x.id) + '">삭제</button>')
      + '</td></tr>';
  });
  html += '</tbody></table><p class="tbl-note">· 파일 <span class="cmd">' + esc(R.file) + '</span> · 본보기 config/regions.example.json<br>'
    + '· 전환·경로 수정은 서버 재시작(3~5초) · 진행 중 작업이 있으면 불가 · 모델(runs/)은 지역 공통</p>';
  box.innerHTML = html;
  on($('rg-root-browse'), 'click', function () { browseFolder().then(function (p) { if (p) $('rg-root').value = p; }); });
  on($('rg-root-save'), 'click', function () { saveRegions({ regions_root: $('rg-root').value.trim() }); });
  Array.prototype.forEach.call(box.querySelectorAll('[data-edit]'), function (b) {
    on(b, 'click', function () { editRegion(R.regions.filter(function (x) { return x.id === b.dataset.edit; })[0]); });
  });
  Array.prototype.forEach.call(box.querySelectorAll('[data-switch]'), function (b) {
    on(b, 'click', function () { switchRegion(b.dataset.switch); });
  });
  Array.prototype.forEach.call(box.querySelectorAll('[data-del]'), function (b) {
    on(b, 'click', function () {
      var x = R.regions.filter(function (y) { return y.id === b.dataset.del; })[0];
      NURI.ask({ title: '지역 삭제 · ' + x.name, lines: ['목록에서만 지움 · 폴더와 파일은 그대로', '다시 추가하면 같은 폴더를 다시 읽음'], ok: '삭제', danger: true })
        .then(function (yes) {
          if (!yes) return;
          saveRegions({ regions: R.regions.filter(function (y) { return y.id !== x.id; }).map(stripRegion) });
        });
    });
  });
}
function shortPathN(p, n) {
  p = String(p || '');
  if (p.length <= n) return p;
  var i = p.length - n, j = p.slice(i).search(/[\\/]/);
  return '… ' + p.slice(j >= 0 ? i + j : i);
}
/* 서버가 저장할 모양만 — 통계·절대경로 같은 계산값은 뺀다 */
function stripRegion(x) {
  var o = { id: x.id, name: x.name, mode: x.mode || 'auto', center: x.center, zoom: x.zoom, algae: x.algae || {} };
  if (o.mode === 'custom') { ['raw', 'sfm', 'out', 'data', 'dataset', 'fixed'].forEach(function (k) { o[k] = x[k]; }); }
  else if (x.fixed) o.fixed = x.fixed;
  return o;
}
function browseFolder() { return post('api/browse').then(function (r) { return (r && r.path) || null; }); }

function editRegion(x) {
  var isNew = !x;
  var cur = x || { mode: 'auto', center: [36.5, 127.5], zoom: 13 };
  NURI.form({
    title: isNew ? '지역 추가' : '지역 편집 · ' + cur.name,
    lines: isNew ? ['id 는 폴더 이름이 됨 · 영문 소문자 · 숫자 · _', '자동 배치: ' + (S.regions ? S.regions.regions_root : 'regions') + '/<id>/ 아래 폴더를 만들어 둠'] : null,
    fields: [
      { key: 'id', label: 'id', type: 'text', value: cur.id || '', placeholder: 'nakdong_gangjeong', req: true,
        hint: isNew ? '' : '바꾸면 다른 지역으로 취급 (폴더는 안 옮김)' },
      { key: 'name', label: '이름', type: 'text', value: cur.name || '', placeholder: '낙동강 강정고령보', req: true },
      { key: 'mode', label: '폴더 배치', type: 'radio', value: cur.mode || 'auto',
        options: [{ v: 'auto', label: '자동 (regions/<id>/…)' }, { v: 'custom', label: '직접 지정' }] },
      { key: 'lat', label: '지도 중심 위도', type: 'number', step: '0.0001', value: (cur.center || [])[0], inline: true },
      { key: 'lon', label: '경도', type: 'number', step: '0.0001', value: (cur.center || [])[1], inline: true },
      { key: 'zoom', label: '기본 줌', type: 'number', step: '1', value: cur.zoom || 13, inline: true, hint: '13~15 · 촬영 구역이 호수 어디인지 보이는 정도' },
    ],
    validate: function (v) {
      if (!/^[a-z][a-z0-9_]{1,31}$/.test(v.id)) return 'id: 영문 소문자로 시작 · 소문자·숫자·_ · 2~32자';
      if (!v.name) return '이름 필요';
      if (v.lat == null || v.lon == null) return '지도 중심 위도·경도 필요';
      return null;
    },
    ok: cur.mode === 'custom' || true ? '다음' : '저장',
  }).then(function (v) {
    if (!v) return;
    var out = { id: v.id, name: v.name, mode: v.mode, center: [v.lat, v.lon], zoom: v.zoom || 13, algae: cur.algae || {} };
    if (v.mode !== 'custom') return commitRegion(out, isNew ? null : cur.id);
    return NURI.form({
      title: '경로 · ' + v.name,
      lines: ['저장소 기준 상대경로 또는 절대경로 · 폴더는 미리 있어야 함(원본) · 산출 폴더는 자동 생성'],
      fields: [
        { key: 'raw', label: '원본 (날짜 폴더의 상위)', type: 'path', value: cur.raw || '', browse: browseFolder, req: true },
        { key: 'sfm', label: '자세 (sfm/<날짜>/poses.npz)', type: 'path', value: cur.sfm || '', browse: browseFolder, req: true },
        { key: 'out', label: '산출 (out/<날짜>/…)', type: 'path', value: cur.out || '', browse: browseFolder, req: true },
        { key: 'data', label: '색인·경보·현장 (data/<판정>/…)', type: 'path', value: cur.data || '', browse: browseFolder, req: true },
        { key: 'dataset', label: '학습셋 폴더들 (쉼표로 여럿)', type: 'text', value: (cur.dataset || []).join(', '), placeholder: 'dataset, dataset_pending' },
        { key: 'fixed', label: '스컴 고정마스크 (비우면 v8/scum/fixed/<id>)', type: 'path', value: cur.fixed || '', browse: browseFolder },
      ],
      validate: function (p) {
        for (var k of ['raw', 'sfm', 'out', 'data']) if (!p[k]) return k + ' 경로 필요';
        return null;
      },
      ok: '저장',
    }).then(function (p) {
      if (!p) return;
      out.raw = p.raw; out.sfm = p.sfm; out.out = p.out; out.data = p.data;
      out.dataset = p.dataset ? p.dataset.split(',').map(function (t) { return t.trim(); }).filter(Boolean) : ['dataset'];
      if (p.fixed) out.fixed = p.fixed;
      return commitRegion(out, isNew ? null : cur.id);
    });
  });
}
function commitRegion(out, replaceId) {
  var list = (S.regions.regions || []).map(stripRegion);
  if (replaceId) list = list.map(function (y) { return y.id === replaceId ? out : y; });
  else {
    if (list.some(function (y) { return y.id === out.id; })) return NURI.notify('같은 id 의 지역이 있음 · ' + out.id, { err: true });
    list.push(out);
  }
  var active = S.regions.active === replaceId ? out.id : S.regions.active;
  return saveRegions({ regions: list, active: active });
}
function saveRegions(patch) {
  var body = { regions_root: S.regions.regions_root, active: S.regions.active,
               regions: (S.regions.regions || []).map(stripRegion) };
  Object.keys(patch).forEach(function (k) { body[k] = patch[k]; });
  return post('api/regions', body).then(function (r) {
    if (r.error) return NURI.notify(r.error, { err: true });
    NURI.notify('지역 설정 저장됨');
    return loadRegions().then(renderRegions).then(function () {
      if (!r.restart_needed) return;
      return NURI.ask({ title: '서버 재시작', lines: [r.why, '3~5초 · 화면 자동 새로고침', '진행 중 작업이 있으면 나중에'], ok: '지금 재시작' })
        .then(function (yes) {
          if (!yes) return;
          post('api/restart', {}).then(function (rr) {
            if (rr.error) return NURI.notify(rr.error, { err: true });
            waitRestart('다시 뜨는 중…', '경로 반영');
          });
        });
    });
  });
}

/* ── 정보 › 설치 마법사 ─────────────────────────────────────────────
 * 파이썬은 설치.bat 이 깔고(.venv + numpy), 나머지는 여기서. 묶음의 진실은 pyproject.toml,
 * 설치는 pip 를 작업 러너로 (한 번에 하나 · 로그 · 레일 「진행」). 환경 검사는 서버가 한다. */
var _setupTimer = null;
function loadSetup(force) {
  return get('api/setup' + (force ? '?force=1' : '')).then(function (r) {
    S.setup = r;
    if (!S.setupPick.variant && r.env) S.setupPick.variant = r.env.gpu.variant;
    return r;
  });
}
function checkSetupBanner() {
  get('api/setup?quick=1').then(function (r) {
    var b = $('setup-banner');
    if (!b) return;
    var hide = false;
    try { hide = sessionStorage.getItem('nuri-setup-banner') === '1'; } catch (e) { /* */ }
    if (r.all_ok || hide || S.tab === 'wizard') { b.hidden = true; return; }
    b.innerHTML = '<b>설치 안 된 기능</b><span>' + esc(r.missing_groups.join(' · ')) + ' · 산출·판정·학습이 안 됨</span>'
      + '<button class="btn btn-go" id="setup-banner-go">설치 마법사</button>'
      + '<button class="x" id="setup-banner-x" aria-label="닫기">×</button>';
    b.hidden = false;
    on($('setup-banner-go'), 'click', function () { setPage('wizard'); });
    on($('setup-banner-x'), 'click', function () {
      b.hidden = true;
      try { sessionStorage.setItem('nuri-setup-banner', '1'); } catch (e) { /* */ }
    });
  }).catch(function () { /* 서버가 아직 없으면 조용히 */ });
}

function renderSetup() {
  var box = $('setup-body'), st = S.setup;
  if (!st) return;
  var e = st.env || {}, job = st.job || {}, running = job.state === 'running' && job.kind === 'pip';
  var pick = S.setupPick;
  var prof = st.profiles.filter(function (p) { return p.id === pick.profile; })[0] || st.profiles[0];
  var gById = {}; st.groups.forEach(function (g) { gById[g.id] = g; });
  var need = prof.groups.map(function (id) { return gById[id]; }).filter(function (g) { return g && g.state !== 'ok'; });

  $('setup-state').innerHTML = running ? '<b class="run">' + esc(job.label) + ' 진행 중…</b>'
    : st.all_ok ? '<b class="ok">전부 설치됨</b>' : '<b class="err">' + st.missing_groups.length + '묶음 미설치</b>';

  var okEnv = e.python && e.python.ok && e.pip && e.pip.ok && e.disk && e.disk.ok;
  var steps = [['환경 확인', okEnv ? 'ok' : (e.python ? 'bad' : '')], ['구성 선택', ''],
               ['설치', st.all_ok ? 'ok' : (need.length ? '' : 'ok')], ['검증', S.setupVerified ? 'ok' : '']];
  var html = '<ol class="wz-steps">' + steps.map(function (x, i) {
    return '<li class="' + x[1] + '"><i>' + (i + 1) + '</i>' + x[0] + '</li>';
  }).join('') + '</ol>';

  /* ① 환경 */
  var g = e.gpu || {};
  var row = function (k, v, ok) { return '<dt>' + k + '</dt><dd>' + (ok === true ? '<span class="st-ok">✓</span> ' : ok === false ? '<span class="st-part">!</span> ' : '') + v + '</dd>'; };
  html += '<div class="wz-sec"><h3>① 환경 확인<span class="sub">이 PC</span>'
    + '<span class="right"><button class="btn btn-sm" id="setup-recheck">다시 확인</button></span></h3>'
    + (e.python ? '<dl class="kv">'
      + row('파이썬', esc(e.python.version) + ' · ' + esc(e.python.note) + '<br><span class="dim" style="font-family:var(--font-mono);font-size:12px">' + esc(e.python.exe) + '</span>', e.python.ok)
      + row('pip', e.pip.version ? esc(e.pip.version) : '없음 · <span class="cmd">python -m ensurepip</span>', e.pip.ok)
      + row('GPU', g.present ? esc(g.name) + ' · 드라이버 ' + esc(g.driver) + (g.vram_gb ? ' · ' + g.vram_gb + ' GB' : '') + '<br>' + esc(g.note) : esc(g.note || '확인 안 됨'), g.present ? true : null)
      + row('디스크 여유', e.disk.free_gb + ' GB · ' + esc(e.disk.note), e.disk.ok)
      + row('인터넷 (PyPI)', e.internet ? '연결됨' : '연결 안 됨 · 사내망 프록시 또는 오프라인 → 휠 파일로 설치', e.internet)
      + '</dl>' : '<p class="tbl-note">환경 확인 중…</p>') + '</div>';

  /* ② 구성 */
  html += '<div class="wz-sec"><h3>② 구성 선택<span class="sub">무엇을 쓸 PC 인가</span></h3><div class="prof">'
    + st.profiles.map(function (p) {
      var ids = p.groups.map(function (id) { return gById[id] ? gById[id].label : id; });
      return '<label class="' + (p.id === pick.profile ? 'on' : '') + '"><input type="radio" name="prof" value="' + p.id + '"' + (p.id === pick.profile ? ' checked' : '') + '>'
        + '<b>' + esc(p.label) + '</b><span>' + esc(p.why) + '</span><span>' + esc(ids.join(' · ')) + '</span></label>';
    }).join('') + '</div>'
    + '<div class="wz-var"><b>torch 판</b><select id="setup-variant">'
    + st.variants.map(function (v) { return '<option value="' + v + '"' + (v === pick.variant ? ' selected' : '') + '>' + v + (v === (g.variant || 'cpu') ? ' (감지됨)' : '') + '</option>'; }).join('')
    + '</select><span class="dim" style="font-size:12.5px">cu124 · cu121 = NVIDIA GPU (드라이버의 CUDA 판) · cpu = GPU 없음 (학습 느림)</span></div></div>';

  /* ③ 설치 */
  html += '<div class="wz-sec"><h3>③ 설치<span class="sub">한 번에 하나 · 진행은 아래 로그와 레일 「진행」</span>'
    + '<span class="right"><button class="btn btn-go" id="setup-all"' + (running || !need.length ? ' disabled' : '') + '>'
    + (need.length ? '선택 구성 설치 · ' + need.length + '묶음' : '선택 구성 설치됨') + '</button></span></h3>'
    + '<table class="tbl left"><thead><tr><th>묶음</th><th>용도</th><th>꾸러미</th><th>상태</th><th></th></tr></thead><tbody>';
  st.groups.forEach(function (gr) {
    var inProf = prof.groups.indexOf(gr.id) >= 0;
    var stTxt = gr.state === 'ok' ? '<span class="st-ok">✓ 설치됨</span>'
      : gr.state === 'part' ? '<span class="st-part">' + gr.n_ok + '/' + gr.n + '</span>'
      : '<span class="st-no">미설치</span>';
    if (running && job.date === gr.id) stTxt = '<span class="st-run">진행 중…</span>';
    html += '<tr' + (inProf ? '' : ' style="opacity:.6"') + '><th scope="row" class="lbl">' + esc(gr.label) + (gr.required ? ' <span class="lv" style="background:var(--ink-3)">필수</span>' : '') + '</th>'
      + '<td>' + esc(gr.why) + '</td>'
      + '<td><button class="btn btn-sm" data-open="' + gr.id + '">' + gr.n + '개 ' + (pick.open[gr.id] ? '▴' : '▾') + '</button>'
      + (pick.open[gr.id] ? '<ul class="pk-list">' + gr.packages.map(function (p) {
          return '<li><code>' + esc(p.spec) + '</code><span class="dim">' + (p.installed ? 'v' + esc(p.version) : '미설치') + '</span>'
            + '<button class="btn" data-pkg="' + esc(p.spec) + '"' + (running ? ' disabled' : '') + '>' + (p.installed ? '다시' : '설치') + '</button></li>';
        }).join('') + '</ul>' : '') + '</td>'
      + '<td>' + stTxt + '</td>'
      + '<td class="act"><button class="btn btn-sm' + (gr.state === 'ok' ? '' : ' btn-go') + '" data-group="' + gr.id + '"' + (running ? ' disabled' : '') + '>' + (gr.state === 'ok' ? '다시 설치' : '설치') + '</button></td></tr>';
  });
  html += '</tbody></table>';
  if (job.kind === 'pip' && job.state && job.state !== 'idle') {
    html += '<p class="jobstate" style="margin-top:12px"><b class="' + (running ? 'run' : job.state === 'done' ? 'ok' : 'err') + '">'
      + esc(JOB_STATE[job.state] || job.state) + '</b> · ' + esc(job.label) + '</p>'
      + (st.hint ? '<div class="callout warn">· 사유: ' + esc(st.hint) + '</div>' : '')
      + '<pre class="joblog" id="setup-log">' + esc((job.log || []).slice(-60).join('\n')) + '</pre>';
  }
  html += '</div>';

  /* ④ 검증 */
  html += '<div class="wz-sec"><h3>④ 검증<span class="sub">실제 import · torch 는 CUDA 까지</span>'
    + '<span class="right"><button class="btn btn-go btn-sm" id="setup-verify"' + (running ? ' disabled' : '') + '>검증 실행</button></span></h3>'
    + '<div id="setup-verify-out">' + (S.setupVerify ? verifyTable(S.setupVerify) : '<p class="tbl-note">선택 구성의 꾸러미를 하나씩 불러와 본다 (torch 는 몇 초)</p>') + '</div></div>';

  box.innerHTML = html;
  var log = $('setup-log'); if (log) log.scrollTop = log.scrollHeight;

  on($('setup-recheck'), 'click', function () { loadSetup(true).then(renderSetup); });
  Array.prototype.forEach.call(box.querySelectorAll('input[name="prof"]'), function (r) {
    on(r, 'change', function () { pick.profile = r.value; renderSetup(); });
  });
  on($('setup-variant'), 'change', function () { pick.variant = $('setup-variant').value; });
  Array.prototype.forEach.call(box.querySelectorAll('[data-open]'), function (b) {
    on(b, 'click', function () { pick.open[b.dataset.open] = !pick.open[b.dataset.open]; renderSetup(); });
  });
  Array.prototype.forEach.call(box.querySelectorAll('[data-group]'), function (b) {
    on(b, 'click', function () { installQueue([b.dataset.group]); });
  });
  Array.prototype.forEach.call(box.querySelectorAll('[data-pkg]'), function (b) {
    on(b, 'click', function () { installPackages([b.dataset.pkg]); });
  });
  on($('setup-all'), 'click', function () { installQueue(need.map(function (x) { return x.id; })); });
  on($('setup-verify'), 'click', function () {
    var names = [];
    prof.groups.forEach(function (id) { (gById[id] ? gById[id].packages : []).forEach(function (p) { if (names.indexOf(p['import']) < 0) names.push(p['import']); }); });
    $('setup-verify-out').innerHTML = '<p class="tbl-note">검증 중… (' + names.length + '개)</p>';
    post('api/setup/verify', { packages: names }).then(function (r) {
      S.setupVerify = r; S.setupVerified = Object.keys(r).every(function (k) { return r[k].ok; });
      renderSetup();
    });
  });

  clearTimeout(_setupTimer);
  if (running && S.tab === 'wizard') _setupTimer = setTimeout(function () { loadSetup().then(renderSetup); }, 1500);
}
function verifyTable(r) {
  var keys = Object.keys(r);
  return '<table class="tbl left"><thead><tr><th>모듈</th><th>결과</th><th>판</th><th>비고</th></tr></thead><tbody>'
    + keys.map(function (k) {
      var x = r[k];
      return '<tr><td class="path">' + esc(k) + '</td><td>' + (x.ok ? '<span class="st-ok">✓</span>' : '<span class="st-part">실패</span>') + '</td>'
        + '<td class="num">' + esc(x.version || '—') + '</td>'
        + '<td class="dim">' + (x.ok ? (k === 'torch' ? (x.cuda ? 'CUDA · ' + esc(x.device) : 'CPU 판 · GPU 미사용') : (x.sec != null ? x.sec + 's' : '')) : esc(x.error || '')) + '</td></tr>';
    }).join('') + '</tbody></table>';
}
/* 묶음을 순서대로 — 서버는 한 번에 하나만 돌린다 */
function installQueue(ids) {
  if (!ids.length) return;
  var names = ids.map(function (id) { return (S.setup.groups.filter(function (g) { return g.id === id; })[0] || {}).label || id; });
  NURI.ask({ title: '설치 · ' + names.join(' · '),
             lines: ['pip 로 순서대로 설치 · 묶음마다 수 분 (torch 는 3 GB)', 'torch 판: ' + S.setupPick.variant, '진행은 아래 로그와 레일 「진행」 · 다른 화면으로 옮겨도 계속'],
             ok: '설치 시작' }).then(function (yes) {
    if (!yes) return;
    var i = 0;
    (function next() {
      if (i >= ids.length) { loadSetup(true).then(renderSetup); checkSetupBanner(); return; }
      var id = ids[i++];
      post('api/setup/install', { group: id, variant: S.setupPick.variant }).then(function (r) {
        if (r.error) { NURI.notify(r.error, { err: true }); return; }
        pollJobs();
        (function wait() {
          get('api/setup?quick=1').then(function (st) {
            S.setup = Object.assign(S.setup || {}, st);
            if (S.tab === 'wizard') renderSetup();
            if (st.job && st.job.state === 'running') return setTimeout(wait, 1500);
            if (st.job && st.job.state === 'error') { NURI.notify(names[i - 1] + ' 설치 실패' + (st.hint ? ' · ' + st.hint : ''), { err: true, action: { label: '설치 마법사', fn: function () { setPage('wizard'); } } }); return; }
            next();
          });
        })();
      });
    })();
  });
}
function installPackages(specs) {
  post('api/setup/install', { packages: specs, variant: S.setupPick.variant }).then(function (r) {
    if (r.error) return NURI.notify(r.error, { err: true });
    pollJobs();
    loadSetup().then(renderSetup);
  });
}

/* ── 화면 훅 — 들어올 때 · 나갈 때 ──────────────────────────────── */
PAGES.now.enter = function () {
  if (!window.map) return;
  setTimeout(function () {
    map.invalidateSize();
    if (!fitted) { fitBounds(); fitted = true; }   /* 숨겨진 채 못 맞춘 첫 줌 */
  }, 30);
};
PAGES.hist.enter = function () { setTimeout(renderTrend, 30); };   /* 숨겨진 채로 잰 폭은 0 이다 */
PAGES.dates.enter = function () { loadPipeline().then(renderPipelinePage); };
PAGES.dates.leave = function () { clearTimeout(_pipeTimer); };
PAGES.joblog.enter = PAGES.dates.enter;
PAGES.joblog.leave = PAGES.dates.leave;
PAGES.methods.enter = renderMethods;
PAGES.models.enter = function () { (S.models ? Promise.resolve(S.models) : loadModels()).then(renderModels); };
PAGES.rules.enter = function () { loadSettings().then(renderRules); };
PAGES.paths.enter = function () { loadSettings().then(renderPaths); };
PAGES.regions.enter = function () { loadRegions().then(renderRegions); };
PAGES.sites.enter = function () { loadSettings().then(renderSitesCfg); };
PAGES.crew.enter = function () { loadOps().then(renderCrewCfg); };
PAGES.install.enter = renderInstall;
PAGES.wizard.enter = function () { $('setup-banner').hidden = true; loadSetup().then(renderSetup); };
PAGES.wizard.leave = function () { clearTimeout(_setupTimer); };
PAGES.label.enter = appEnter('LABEL', 'label');   PAGES.label.leave = appLeave('LABEL');
PAGES.train.enter = appEnter('TRAIN', 'train');   PAGES.train.leave = appLeave('TRAIN');
PAGES.viewer.enter = appEnter('VIEWER', 'viewer'); PAGES.viewer.leave = appLeave('VIEWER');
