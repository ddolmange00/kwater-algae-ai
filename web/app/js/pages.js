/* 새 화면들 — 산출(촬영일 · 실행 로그 · 판정 방법) · 모델 목록 · 설정 넷 · 설치 안내,
 * 그리고 도구 판 셋(라벨링 · 학습 · 진단 뷰어)을 셸에 붙이는 일.
 *
 * 설정은 **읽기만** 한다 — 임계값을 화면에서 고치게 하면 명령으로 돌린 색인과
 * 화면이 다른 자를 쓰게 된다. 대신 어느 파일인지를 적는다. */
'use strict';

/* ── 설정 화면 공용 — 요약 타일 ──────────────────────────────────── */
/* 요약 카드 — 아이콘 · 이름 · 값. 아이콘은 이름으로 고른다 (t.ic 로 직접 줄 수도) */
var KC_ICON = {
  '대응 대상': 'flag', '심각': 'bell', '물가 제외': 'waves', '경보 레벨': 'bell', '주 판정': 'nodes',
  '활성 지역': 'globe', '지역': 'globe', 'Root path': 'folder', '포트': 'nodes', '폴더': 'folder', 'Python': 'terminal',
  '인력': 'users', '작업 중': 'play', '장비': 'cube', '오늘': 'calendar', '최근 300건 사용자': 'users', '마지막': 'terminal',
};
function stTiles(items) {
  return '<div class="sk-grid">' + items.map(function (t) {
    var ic = t.ic || KC_ICON[t.k] || (/^\d/.test(t.k) ? 'pin' : 'grid');
    return '<div class="sk"' + (t.c ? ' style="--c:' + t.c + '"' : '') + '><span class="ic">' + ico(ic) + '</span><div class="tx">'
      + '<span class="k">' + esc(t.k) + '</span>'
      + '<b class="' + (t.sm ? 'sm' : 'num') + '">' + (t.html ? t.v : esc(t.v)) + '</b>' + (t.s ? '<span class="s">' + esc(t.s) + '</span>' : '') + '</div></div>';
  }).join('') + '</div>';
}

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
        + '<b>화면 불러오기 실패</b>' + esc(String(e.message || e)) + '</div>';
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
/* ── 산출 › 촬영일 ───────────────────────────────────────────────────
 *
 * 표 하나가 두 가지를 한다 — 「어디까지 왔나」와 「지금 무엇을 하나」.
 *
 * 2026-08-31 이전에는 행마다 「전부 실행」·「다음 단계」 단추만 있었고, 하나를 누르면
 * 서버가 한 번에 하나만 돌리므로 **다른 행 단추가 전부 비활성**이 됐다. 촬영일 24개를
 * 처리가 촬영일 수만큼의 기다림이 된 것이다. 게다가 진행은 오른쪽 아래 진행 창에만 있어서,
 * 어느 줄이 도는지 눈이 표와 창을 오갔다.
 *
 * 지금은 셋을 바꿨다:
 *   ① 행 앞 체크상자 → 여럿 골라 「선택 실행」 → 서버 대기열이 **순서대로** 돌린다
 *   ② 도는 줄·대기 줄은 그 자리에서 단계(2/5 합성)와 막대를 보여 준다 (단추 자리에)
 *   ③ 단계별 실행(SfM·합성·RGB·판정·색인)은 ⋯ 안으로 접었다 — 평소엔 「전부 실행」 하나
 *
 * 못 돌릴 단계는 회색으로 두고 사유를 `title` 에 적는다 (`whyNot`). 서버도 같은 사유를
 * 본다 (`web/api/jobs.py:why_not`) — 화면이 막지 못한 것은 서버가 한 줄로 돌려준다.
 */
var _pipeTimer = null;
var DSEL = {};            /* 고른 촬영일 */
var DOPEN = null;         /* ⋯ 를 펴 둔 촬영일 */
var _dsig = null;         /* 표 뼈대가 바뀌었나 — 바뀔 때만 통째로 다시 그린다 */

function renderPipelinePage() {
  if (S.tab === 'dates') renderDates();
  if (S.tab === 'joblog') renderJoblog();
  clearTimeout(_pipeTimer);
  var p = S.pipe, busy = p && ((p.job && p.job.state === 'running') || (p.queue || []).length);
  if (busy && (S.tab === 'dates' || S.tab === 'joblog')) {
    _pipeTimer = setTimeout(function () { loadPipeline().then(renderPipelineTick); }, 1500);
  }
}

/* 도는 동안의 되풀이 — 표를 통째로 다시 그리면 체크·⋯ 가 풀리고 깜빡인다.
   뼈대(단계 ✓ 모양)가 그대로면 진행 칸만 갈아 끼운다. */
function renderPipelineTick() {
  if (S.tab === 'joblog') { renderJoblog(); }
  if (S.tab === 'dates') {
    if (dateSig() === _dsig) tickDates();
    else renderDates();
  }
  clearTimeout(_pipeTimer);
  var p = S.pipe, busy = p && ((p.job && p.job.state === 'running') || (p.queue || []).length);
  if (busy && (S.tab === 'dates' || S.tab === 'joblog')) {
    _pipeTimer = setTimeout(function () { loadPipeline().then(renderPipelineTick); }, 1500);
  }
}

function dateSig() {
  var p = S.pipe;
  if (!p) return '';
  return p.dates.map(function (d) {
    return d.date + (d.raw ? 1 : 0) + (d.sfm ? 1 : 0) + (d.bake ? 1 : 0) + (d.rgbview ? 1 : 0)
         + (d.ai ? 1 : 0) + (d.index ? 1 : 0) + (d.alert ? 1 : 0);
  }).join('|') + '#' + (p.model ? 1 : 0) + p.primary;
}

function dlabel(d) { return /^\d{8}$/.test(d || '') ? ymd(d) : (d || ''); }

function mark(ok, label) {
  return ok ? '<span class="st-ok" title="' + esc(label) + ' 있음">✓</span>'
            : '<span class="st-no" title="' + esc(label) + ' 없음">–</span>';
}

/* ── 못 돌리는 이유 — 없으면 null ────────────────────────────────────
 * 서버 `web/api/jobs.py:why_not` 과 같은 판정이다. 화면은 단추를 회색으로 두고 이
 * 문장을 `title` 로 붙이고, 서버는 같은 문장을 눌렀을 때 돌려준다. */
function whyNot(kind, d, p) {
  if ((kind === 'sfm' || kind === 'build') && !d.raw) return '원본 폴더 없음 (설정 › 폴더·포트)';
  /* SfM 의 확인용 지도(render)가 전처리 캡처를 읽는다 — 없으면 poses.npz 만 남기고 죽는다 */
  if (kind === 'sfm' && !d.pre) return '전처리 캡처 없음 — 모델 › 라벨링에서 전처리 먼저';
  if (kind === 'build' && !d.sfm) return 'SfM 자세 먼저';
  if ((kind === 'infer' || kind === 'index' || kind === 'rgbview') && !d.bake) return '합성 먼저';
  if (kind === 'infer' && !p.model) return 'AI 모델 없음 — 모델 › 학습에서 만든 뒤';
  return null;
}

var STEP_NAME = { sfm: 'SfM 자세', build: '합성', rgbview: '보기용 RGB', infer: 'AI 판정',
                  index: '색인' };

function renderDates() {
  var box = $('dates-body'), p = S.pipe;
  if (!p) return;
  var ai = p.primary === 'ai';
  $('dates-sub').textContent = '주 판정 ' + (ai ? 'AI' : '규칙식');
  _dsig = dateSig();

  if (!p.dates.length) {
    box.innerHTML = '<div class="empty"><b>촬영일 없음</b>'
      + '원본 폴더(설정 › 폴더·포트)에 YYYYMMDD 폴더를 넣으면 여기에 표시</div>';
    paintDatesState();
    return;
  }

  var html = '';
  /* 안내줄 — 전제가 없어 빠지는 단계를 표 위에서 먼저 알린다 */
  if (ai && !p.model) {
    html += '<div class="callout warn">AI 모델 없음 — AI 판정 뺌 · '
      + '찾은 자리 <code>' + esc(p.ckpt || 'runs/…/best.pt') + '</code> '
      + '<button class="btn btn-sm" data-page="train">학습으로 →</button> '
      + '<button class="btn btn-sm" data-page="models">모델 목록 →</button></div>';
  }

  html += '<div class="dt-bar">'
    + '<label class="dt-ck"><input type="checkbox" id="dt-all"><span>전체</span></label>'
    + '<b id="dt-seln">선택 없음</b>'
    + '<button class="btn btn-sm btn-go" id="dt-go" disabled>선택 실행</button>'
    + '<button class="btn btn-sm" id="dt-none" disabled>선택 해제</button>'
    + '<span class="grow"></span><span id="dt-qinfo" class="dim"></span>'
    + '<button class="btn btn-sm" id="dt-qclear" hidden>대기열 비우기</button>'
    + '</div>';

  html += '<table class="tbl dt"><thead><tr>'
    + '<th class="dt-c"></th><th>촬영일</th><th>원본</th><th title="라벨링 전처리 — SfM 확인용 지도의 재료">전처리</th><th>SfM</th><th>합성</th>'
    + '<th>AI 판정</th><th>색인</th><th>경보</th><th>진행 · 다음</th>'
    + '</tr></thead><tbody>';
  p.dates.forEach(function (d) {
    html += '<tr data-row="' + esc(d.date) + '">'
      + '<td class="dt-c"><input type="checkbox" data-sel="' + esc(d.date) + '"'
          + (d.raw ? '' : ' disabled title="원본 폴더 없음"')
          + (DSEL[d.date] && d.raw ? ' checked' : '') + '></td>'
      + '<td class="num"><b>' + esc(ymd(d.date)) + '</b></td>'
      + '<td>' + (d.raw ? '<span class="st-ok">✓</span> <span class="dim">' + d.frames + '장</span>' : mark(false, '원본')) + '</td>'
      + '<td>' + (d.pre ? '<span class="st-ok">✓</span> <span class="dim">' + d.pre + '장</span>'
                        : '<span class="st-no" title="라벨링 전처리 안 됨 — SfM 확인용 지도가 이것을 읽는다">–</span>') + '</td>'
      + '<td>' + mark(d.sfm, 'SfM') + '</td>'
      + '<td>' + mark(d.bake, '합성')
          + (d.bake && !d.rgb ? ' <span class="dim">RGB 없음</span>'
             : d.bake && !d.rgbview ? ' <span class="dim" title="보기용 RGB 없음 — ⋯ 에서 실행">보기용 –</span>' : '') + '</td>'
      + '<td>' + mark(d.ai, 'AI 판정') + '</td>'
      + '<td>' + mark(d.index, '색인') + '</td>'
      + '<td>' + mark(d.alert, '경보') + '</td>'
      + '<td class="act dt-next" data-next="' + esc(d.date) + '">' + nextCell(d, p) + '</td>'
      + '</tr>';
  });
  html += '</tbody></table>';
  box.innerHTML = html;
  wireDates(box, p);
  paintDatesState();
}

/* ── 진행 칸 — 도는 중 · 대기 중 · 다음에 할 것 ──────────────────── */
function nextCell(d, p) {
  var job = p.job || {};
  if (job.state === 'running' && job.date === d.date) {
    var n = (job.steps || []).length, i = job.step || 0;
    var pct = n > 1 ? Math.round(Math.max(0, i - 1) / n * 100) : 0;
    return '<div class="dt-run"><b>' + esc(job.label || '진행 중') + '</b>'
      + '<span class="bar' + (n > 1 ? '' : ' ind') + '"><i style="width:' + (n > 1 ? pct : 30) + '%"></i></span></div>';
  }
  var qi = 0, q = p.queue || [];
  for (var k = 0; k < q.length; k++) if (q[k].target === d.date) { qi = k + 1; break; }
  if (qi) {
    return '<div class="dt-wait"><b>대기 ' + qi + '번째</b>'
      + '<button class="btn btn-sm" data-unq="' + esc(q[qi - 1].id) + '">빼기</button></div>';
  }
  if (!d.raw) return '<span class="dim">원본 없음</span>';

  var plan = d.plan || [];
  /* 단계 사슬은 단추의 title 로 — 줄마다 같은 사슬을 되풀이하면 표가 두 배로 길어진다 */
  var chain = plan.map(function (k) { return STEP_NAME[k] || k; }).join(' → ');
  var brief = plan.length === 1 ? STEP_NAME[plan[0]] || plan[0]
            : plan.length + '단계 · ' + (STEP_NAME[plan[0]] || plan[0]) + '부터';
  var block = plan.length ? whyNot(plan[0], d, p) : null;   /* 첫 단계가 막혔으면 시작도 못 한다 */
  var main = !plan.length
    ? '<a class="btn btn-sm" href="#now">현황</a><small class="dt-plan">모든 단계 완료</small>'
    : block
    ? '<button class="btn btn-sm" disabled title="' + esc(block) + '">전부 실행</button>'
      + '<small class="dt-plan warn" title="' + esc(block) + '">' + esc(block) + '</small>'
    : '<button class="btn btn-sm btn-go" data-auto="' + esc(d.date) + '" title="' + esc(chain) + '">전부 실행</button>'
      + '<small class="dt-plan" title="' + esc(chain) + '">' + esc(brief) + '</small>';
  return '<div class="dt-main">' + main
    + '<button class="dt-more' + (DOPEN === d.date ? ' on' : '') + '" data-more="' + esc(d.date) + '" title="단계별 실행">⋯</button></div>'
    + stepPanel(d, p);
}

/* ⋯ — 단계별 실행. 평소엔 접혀 있다 (재처리·되돌리기는 자주 쓰는 길이 아니다) */
function stepPanel(d, p) {
  var order = ['sfm', 'build', 'rgbview', 'infer', 'index'];
  var h = '<div class="dt-steps" data-steps="' + esc(d.date) + '"' + (DOPEN === d.date ? '' : ' hidden') + '>';
  order.forEach(function (k) {
    var why = whyNot(k, d, p);
    var done = { sfm: d.sfm, build: d.bake, rgbview: d.rgbview, infer: d.ai, index: d.index }[k];
    h += '<button class="btn btn-sm" data-run="' + k + '" data-date="' + esc(d.date) + '"'
      + (why ? ' disabled title="' + esc(why) + '"' : done ? ' title="다시 처리"' : '')
      + '>' + esc(STEP_NAME[k]) + (done ? ' 다시' : '') + '</button>';
  });
  if (d.index) h += '<a class="btn btn-sm" href="#now">현황 보기</a>';
  return h + '</div>';
}

/* 표 위 상태줄 · 고른 개수 · 대기열 — 표를 다시 그리지 않고도 갱신된다 */
function paintDatesState() {
  var p = S.pipe; if (!p) return;
  var job = p.job || {}, q = p.queue || [];
  $('dates-state').innerHTML = job.state === 'running'
    ? '<b class="run">' + esc(dlabel(job.date) + ' · ' + (job.label || '진행 중')) + '</b>'
        + (q.length ? ' · <span class="dim">대기 ' + q.length + '</span>' : '')
        + ' · <a href="#joblog" style="text-decoration:underline">로그</a>'
    : job.state === 'error' ? '<b class="err">마지막 실행 실패</b> · <a href="#joblog" style="text-decoration:underline">로그</a>'
    : '';
  var sel = selDates();
  if ($('dt-seln')) {
    $('dt-seln').textContent = sel.length ? '선택 ' + sel.length + '일' : '선택 없음';
    $('dt-go').disabled = !sel.length;
    $('dt-none').disabled = !sel.length;
    var all = p.dates.filter(function (d) { return d.raw; });
    $('dt-all').checked = !!all.length && sel.length === all.length;
    $('dt-qinfo').textContent = q.length ? '대기 ' + q.length + '개' : '';
    $('dt-qclear').hidden = q.length < 2;
  }
}

/* 진행 칸만 갈아 끼운다 — 내용이 같은 칸은 건드리지 않는다 (⋯ 가 닫히지 않게) */
function tickDates() {
  var p = S.pipe; if (!p) return;
  var box = $('dates-body');
  p.dates.forEach(function (d) {
    var td = box.querySelector('[data-next="' + d.date + '"]');
    if (!td) return;
    var html = nextCell(d, p);
    if (td.innerHTML === html) return;
    td.innerHTML = html;
    wireDates(td, p);
  });
  paintDatesState();
}

function selDates() {
  var p = S.pipe;
  return (p ? p.dates : []).filter(function (d) { return d.raw && DSEL[d.date]; })
    .map(function (d) { return d.date; });
}

/* ── 배선 ────────────────────────────────────────────────────────── */
function wireDates(box, p) {
  Array.prototype.forEach.call(box.querySelectorAll('[data-page]'), function (b) {
    on(b, 'click', function () { setPage(b.dataset.page); });
  });
  Array.prototype.forEach.call(box.querySelectorAll('[data-sel]'), function (c) {
    on(c, 'change', function () {
      DSEL[c.dataset.sel] = c.checked;
      paintDatesState();
    });
  });
  if ($('dt-all') && box.contains($('dt-all'))) {
    on($('dt-all'), 'change', function () {
      var want = $('dt-all').checked;
      p.dates.forEach(function (d) { if (d.raw) DSEL[d.date] = want; });
      Array.prototype.forEach.call(box.querySelectorAll('[data-sel]'), function (c) {
        if (!c.disabled) c.checked = want;
      });
      paintDatesState();
    });
    on($('dt-none'), 'click', function () {
      DSEL = {};
      Array.prototype.forEach.call(box.querySelectorAll('[data-sel]'), function (c) { c.checked = false; });
      paintDatesState();
    });
    on($('dt-go'), 'click', runSelected);
    on($('dt-qclear'), 'click', clearQueue);
  }
  /* ⋯ — 한 번에 하나만 편다 */
  Array.prototype.forEach.call(box.querySelectorAll('[data-more]'), function (b) {
    on(b, 'click', function () {
      var d = b.dataset.more;
      DOPEN = DOPEN === d ? null : d;
      Array.prototype.forEach.call($('dates-body').querySelectorAll('[data-steps]'), function (x) {
        x.hidden = x.dataset.steps !== DOPEN;
      });
      Array.prototype.forEach.call($('dates-body').querySelectorAll('[data-more]'), function (x) {
        x.classList.toggle('on', x.dataset.more === DOPEN);
      });
    });
  });
  /* 대기열에서 빼기 */
  Array.prototype.forEach.call(box.querySelectorAll('[data-unq]'), function (b) {
    on(b, 'click', function () {
      post('api/jobs/cancel', { id: b.dataset.unq }).then(function (r) {
        if (r && r.error) NURI.notify(r.error, { err: true });
        loadPipeline().then(renderPipelinePage);
        pollJobs();
      });
    });
  });
  /* 원클릭 — 없는 단계만 순서대로 (jobs.plan). 확인 창에 단계와 소요 시간을 다 적는다 */
  Array.prototype.forEach.call(box.querySelectorAll('[data-auto]'), function (b) {
    on(b, 'click', function () {
      var date = b.dataset.auto;
      var d = p.dates.filter(function (x) { return x.date === date; })[0] || {};
      var steps = d.plan || [];
      var lines = steps.map(function (k, i) { return (i + 1) + '. ' + ((p.notes || {})[k] || STEP_NAME[k] || k); });
      if (!p.model && p.primary === 'ai') lines.push('※ AI 모델 없음 — AI 판정 뺌');
      if (busyNow()) lines.push('※ 다른 작업 진행 중 — 대기열 맨 뒤');
      NURI.ask({ title: ymd(date) + ' 전부 실행', lines: lines, ok: busyNow() ? '대기열에 넣기' : '시작' }).then(function (yes) {
        if (!yes) return;
        post('api/run', { kind: 'auto', date: date, queue: true }).then(function (r) {
          if (r.error) NURI.notify(r.error, { err: true });
          else NURI.notify(ymd(date) + (busyNow() ? ' 대기열 등록 · ' : ' 전부 실행 시작 · ') + steps.length + '단계',
                           { action: { label: '실행 로그', fn: function () { setPage('joblog'); } } });
          loadPipeline().then(renderPipelinePage);
          pollJobs();
        });
      });
    });
  });
  /* 단계 하나 — ⋯ 안의 단추들 */
  Array.prototype.forEach.call(box.querySelectorAll('[data-run]'), function (b) {
    on(b, 'click', function () {
      var kind = b.dataset.run, date = b.dataset.date, name = STEP_NAME[kind] || kind;
      var why = {
        sfm: ['프레임 위치·자세 복원 (poses.npz) — 특징점 매칭 → 번들조정 → 확인용 NDCI 지도', '약 1분 (torch · GPU 있으면 GPU) · 끝나면 「합성」'],
        build: ['프레임 → 정사영상 · 지수 · 보기용 RGB', '수십 분 · GPU 권장'],
        infer: ['AI 판정', '1.5~3분'],
        index: ['색인 · 경보 재계산', '수 초'],
        rgbview: ['화소마다 사진 한 장 · 이음새 페더 · 밝기 맞춤 · 0.5 m — 수면 무늬가 산다', '3~5분 · 끝나면 「다시 색인」'],
      }[kind] || [];
      if (busyNow()) why = why.concat(['※ 다른 작업 진행 중 — 대기열 맨 뒤']);
      NURI.ask({ title: ymd(date) + ' ' + name, lines: why, ok: busyNow() ? '대기열에 넣기' : name + ' 시작' }).then(function (yes) {
        if (!yes) return;
        post('api/run', { kind: kind, date: date, queue: true }).then(function (r) {
          if (r.error) NURI.notify(r.error, { err: true });
          else NURI.notify(ymd(date) + ' ' + name + (busyNow() ? ' 대기열 등록' : ' 시작'),
                           { action: { label: '실행 로그', fn: function () { setPage('joblog'); } } });
          loadPipeline().then(renderPipelinePage);
          pollJobs();
        });
      });
    });
  });
}

function busyNow() {
  var p = S.pipe;
  return !!(p && ((p.job && p.job.state === 'running') || (p.queue || []).length));
}

/* ── 선택 실행 — 여러 촬영일을 대기열에 순서대로 ────────────────────
 * 서버는 한 번에 하나만 돌린다(산출이 같은 파일을 만진다). 사람은 밤에 걸어 두고
 * 가고 싶다 — 그래서 「고르기」와 「돌리기」를 나눈다. */
function runSelected() {
  var p = S.pipe, sel = selDates();
  if (!sel.length) return;
  var rows = sel.map(function (dt) { return p.dates.filter(function (x) { return x.date === dt; })[0]; })
                .filter(Boolean);
  var todo = rows.filter(function (d) { return (d.plan || []).length; });
  var skip = rows.length - todo.length;
  if (!todo.length) {
    NURI.notify('고른 촬영일은 모든 단계가 이미 있습니다 — 다시 구우려면 ⋯ 에서 단계를 고르십시오', { err: true });
    return;
  }
  /* 오래된 날짜부터 — 표는 최신순이지만 산출은 시간순이 읽기 좋다 */
  todo = todo.slice().sort(function (a, b) { return a.date < b.date ? -1 : 1; });
  var lines = todo.slice(0, 8).map(function (d) {
    return ymd(d.date) + ' — ' + d.plan.map(function (k) { return STEP_NAME[k] || k; }).join(' → ');
  });
  if (todo.length > 8) lines.push('… 그 밖 ' + (todo.length - 8) + '일');
  lines.push('순서대로 하나씩 · 앞이 끝나면 다음');
  if (skip) lines.push('※ ' + skip + '일은 이미 다 됨 — 뺌');
  if (!p.model && p.primary === 'ai') lines.push('※ AI 모델 없음 — AI 판정 뺌');
  lines.push('중간에 하나가 실패해도 다음 촬영일은 계속');

  NURI.ask({ title: '선택 ' + todo.length + '일 전부 실행', lines: lines, ok: '대기열에 넣기' }).then(function (yes) {
    if (!yes) return;
    post('api/run', { kind: 'auto', dates: todo.map(function (d) { return d.date; }) }).then(function (r) {
      (r.errors || []).forEach(function (e) { NURI.notify(e, { err: true }); });
      if ((r.queued || []).length) {
        NURI.notify((r.queued || []).length + '일 실행 · 순서대로',
                    { action: { label: '실행 로그', fn: function () { setPage('joblog'); } } });
        DSEL = {};
      }
      loadPipeline().then(renderPipelinePage);   /* 되풀이 폴링도 여기서 다시 건다 */
      pollJobs();
    });
  });
}


/* ── 산출 › 실행 로그 ─────────────────────────────────────────────── */
function renderJoblog() {
  var p = S.pipe, job = (p && p.job) || {};
  var st = $('joblog-state'), log = $('joblog-log');
  if (!job.state || job.state === 'idle') {
    st.innerHTML = '실행한 작업 없음';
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
  var ai = (S.cfg.methods.filter(function (m) { return m.id === 'ai'; })[0] || {}).scale || {};
  var ticks = (ai.ticks || []).map(function (t) { return t.v; });
  var names = S.cfg.grade_names || [];
  var ramp = S.cfg.ramp || [];
  var th = (S.settings && S.settings.alert && S.settings.alert.thresholds) || [];
  var T = {}; th.forEach(function (t) { T[t[0]] = t[1]; });
  var models = (S.models && S.models.models) || [];
  var act = models.filter(function (m) { return m.active; })[0];

  var flow = ['원본 5밴드', 'SfM', '합성', 'AI 판정', '색인 · 경보'];
  var html = '<div class="th-flow">' + flow.map(function (f, i) {
    return (i ? '<i>→</i>' : '') + '<b' + (i === 3 ? ' class="on"' : '') + '>' + esc(f) + '</b>';
  }).join('') + '</div><div class="th-grid">';

  html += '<section class="th"><h3>드론 5밴드 <small>Blue · Green · Red · RedEdge · NIR</small></h3><ul>'
    + '<li>촬영일당 프레임 수백 장 · 밴드마다 TIFF 1장 · 1 m/화소</li>'
    + '<li><b>반사율 v1</b> 보정 · 밴드 정합 — 같은 자리 5밴드가 한 화소로</li>'
    + '<li>녹조는 <b>RedEdge 상승 · Red 하락</b>으로 드러남 · 물은 NIR 이 낮음</li></ul></section>';

  html += '<section class="th"><h3>SfM <small>Structure from Motion</small></h3><ul>'
    + '<li>프레임 사이 <b>공통 특징점</b>으로 카메라 위치 · 자세(6자유도) 복원</li>'
    + '<li>GPS 만으로는 불가 — 짐벌 없는 기체의 자세각 오차가 지상에서 수십 m</li>'
    + '<li>결과 <span class="cmd">sfm/&lt;날짜&gt;/poses.npz</span> · 위치 정확도 약 4.5 m</li></ul></section>';

  html += '<section class="th"><h3>합성 <small>정사영상 · 지수</small></h3><ul>'
    + '<li>SfM 자세로 프레임을 지도 격자(UTM 52N · 1 m)에 투영</li>'
    + '<li>물: 겹친 프레임 <b>가중 평균</b> (태양반사 · 물결 완화) · 육지: 최선 뷰 1장</li>'
    + '<li>산출: <span class="cmd">map_rgb.tif</span> · <span class="cmd">score.tif</span>(NDCI)</li></ul></section>';

  html += '<section class="th"><h3>지수 <small>NDWI · NDCI</small></h3>'
    + '<span class="f">NDWI = (Green − NIR) / (Green + NIR) &gt; 0 → 물</span>'
    + '<span class="f">NDCI = (RedEdge − Red) / (RedEdge + Red) → 녹조 지수</span><ul>'
    + '<li>밴드 <b>비율</b>이라 반사율 절대값 오차에 강함</li>'
    + '<li>취약: 물가 혼합 화소(육지 식생의 RedEdge) → 물가 ' + (S.cfg.shore_m || 10) + ' m 편중 표시 · 출동 좌표는 물가 제외</li></ul></section>';

  html += '<section class="th wide"><h3>AI 판정 <small>U-Net · 5밴드 → 녹조 유 / 무</small></h3><div class="th-grid"><ul>'
    + '<li>입력 5밴드 캡처 · 출력 화소별 녹조 <b>유/무</b> (게이트) · 값은 NDCI 유지 → 규칙식과 <b>같은 눈금</b></li>'
    + '<li>학습 자료: 사람이 라벨링한 캡처 (녹조 있음 · 없음 · 학습 제외) · 촬영일 단위 분할(학습 · 검증 · 시험)</li>'
    + '<li>적용 중 모델 ' + (act ? '<b>' + esc(act.name) + '</b> · IoU ' + (+act.iou).toFixed(3) + ' · τ ' + act.tau : '—') + '</li></ul><ul>'
    + '<li>라벨링 → 학습 → 「판정에 적용」 → 다음 AI 판정부터 새 모델</li>'
    + '<li>τ(임계 확률) 는 검증셋에서 정해져 체크포인트에 저장</li>'
    + '<li>규칙식 대비: 새 녹조 구역을 <b>더 찾지 않고</b> 물가 오탐을 <b>걷어냄</b> (실측)</li></ul></div></section>';

  html += '<section class="th"><h3>등급 <small>고정 눈금 ' + esc(ai.range ? ai.range[0] + ' ~ ' + ai.range[1] : '') + '</small></h3>'
    + '<div class="th-scale">' + ticks.map(function (v, i) {
      var g = i + 1, c = gradeHex(g, ai, ramp);
      return '<span style="background:' + c + '">' + esc(names[g]) + ' ≥ ' + esc(v) + '</span>';
    }).join('') + '</div><ul>'
    + '<li>날짜가 달라도 같은 값 = 같은 색 (비행 간 증감 비교)</li>'
    + '<li><b>대응 대상</b> = 짙음 이상 · <b>심각</b> = 최상위 · 핫스팟은 대응 대상의 연속 구역</li>'
    + '<li>NDCI 는 상대값 · 농도(mg/m³ · cells/mL) 아님 · 법정 조류경보와 무관</li></ul></section>';

  html += '<section class="th"><h3>경보 <small>단계 넷</small></h3><ul>'
    + '<li><span class="lv" style="background:var(--lv-3단계)">3단계</span> 감시구역 반경 안 심각 ≥ ' + (T.SITE_SEVERE_HA != null ? T.SITE_SEVERE_HA : 0.1) + ' ha — 지금 출동</li>'
    + '<li><span class="lv" style="background:var(--lv-2단계)">2단계</span> 심각 ≥ ' + (T.SEVERE_HA != null ? T.SEVERE_HA : 3) + ' ha · 직전 대비 +' + (T.SURGE_PCT != null ? T.SURGE_PCT : 50) + '% · 지점 접근 ' + (T.SITE_NEAR_M != null ? T.SITE_NEAR_M : 500) + ' m — 오늘 안에 계획</li>'
    + '<li><span class="lv" style="background:var(--lv-1단계)">1단계</span> 대응 대상 ≥ ' + (T.ACT_HA != null ? T.ACT_HA : 20) + ' ha · 지점 반경 안 짙음 — 지켜봄</li>'
    + '<li><span class="lv" style="background:var(--lv-확인)">확인</span> 물가 편중 · 겹침 부족 · 커버리지 · 판정 간 불일치 — 판정을 믿기 전에 볼 것</li></ul></section>';

  html += '</div>';
  box.innerHTML = html;
}

/* ── 모델 › 모델 목록 ────────────────────────────────────────────── */
function renderModels() {
  var box = $('models-body'), m = S.models;
  if (!m) return;
  $('models-sub').textContent = '';
  if (m.error || !m.models) {
    S.models = null;                                   /* 오류는 캐시하지 않는다 — 다음 진입 때 다시 묻는다 */
    box.innerHTML = '<div class="roster-empty">' + esc(m.error || '모델 목록 읽기 실패 · 서버 재시작') + '</div>';
    return;
  }
  var f3 = function (v) { return v == null ? '—' : (+v).toFixed(3); };
  var act = m.models.filter(function (r) { return r.active; })[0];
  if (!m.models.length) {
    box.innerHTML = '<div class="roster-empty">학습된 모델 없음 · 모델 › 학습</div>';
    return;
  }
  var best = m.models.slice().sort(function (a, b) { return (b.iou || 0) - (a.iou || 0); })[0];
  var latest = m.models.slice().sort(function (a, b) { return (b.mtime || 0) - (a.mtime || 0); })[0];
  var kpi = function (ic, k, v, sub) {
    return '<div class="sk"><span class="ic">' + ico(ic) + '</span><div class="tx"><span class="k">' + esc(k) + '</span><b>' + v + '</b>' + (sub ? '<span class="s">' + esc(sub) + '</span>' : '') + '</div></div>';
  };
  var delta = function (r) {
    var d = act && r.iou != null && act.iou != null ? r.iou - act.iou : null;
    if (d == null) return '';
    if (r.active) return '<span class="dl base">기준</span>';
    return '<span class="dl ' + (Math.abs(d) < 5e-4 ? '' : d > 0 ? 'up' : 'down') + '">' + (d >= 0 ? '+' : '') + d.toFixed(3) + '</span>';
  };

  var mli = function (k, v) { return '<li><span class="k">' + esc(k) + '</span><span class="v">' + v + '</span></li>'; };
  var html = '';
  // 적용 중 배너 — 파랑 강조, 큰 IoU 하나, 인라인 지표
  if (act) {
    html += '<div class="md-active">'
      + '<div class="md-active-h">'
        + '<span class="md-badge">' + ico('check') + '적용 중</span>'
        + '<b class="md-name">' + esc(act.name) + '</b>'
        + '<span class="md-ver">' + esc(act.version || 'v?') + '</span>'
        + '<span class="md-meta">' + esc(act.trained || '—') + ' · ' + esc(act.arch || '—') + (act.base ? ' · base ' + act.base : '') + '</span>'
      + '</div>'
      + '<div class="md-active-b">'
        + '<div class="md-iou"><b class="num">' + f3(act.iou) + '</b><span>IoU</span></div>'
        + '<ul class="md-metrics">'
          + mli('Dice', f3(act.dice)) + mli('정밀도', f3(act.precision)) + mli('재현율', f3(act.recall))
          + mli('τ', act.tau != null ? act.tau : '—')
          + mli('epoch', (act.epoch != null ? act.epoch : '—') + (act.epochs ? '<small> / ' + act.epochs + '</small>' : ''))
          + mli('학습셋', (act.data_dates ? act.data_dates + '일' : '—') + (act.data_captures ? '<small> · ' + act.data_captures.toLocaleString() + '장</small>' : ''))
        + '</ul>'
      + '</div>'
      + '<div class="md-active-f"><span><i>검증</i>' + ((act.val_dates || []).length ? act.val_dates.map(ymd).join(' · ') : '—') + '</span>'
      + '<span><i>시험</i>' + ((act.test_dates || []).length ? act.test_dates.map(ymd).join(' · ') : '—') + '</span>'
      + '<span class="file"><i>파일</i><code title="' + esc(act.ckpt) + '">' + esc(shortPathN(act.ckpt, 48)) + '</code></span></div>'
      + '</div>';
  } else {
    html += '<div class="md-active"><div class="roster-empty" style="margin:0">적용 중인 모델 없음 · 아래 목록에서 「적용」</div></div>';
  }

  // KPI 스트립
  var kpi2 = function (ic, k, v, sub) {
    return '<div class="md-kpi2"><span class="ic">' + ico(ic) + '</span><div><span class="k">' + esc(k) + '</span>'
      + '<span class="v">' + v + (sub ? ' <small>' + esc(sub) + '</small>' : '') + '</span></div></div>';
  };
  html += '<div class="md-kpis">'
    + kpi2('cube', '모델', m.models.length + '<small>개</small>')
    + kpi2('bars', '최고 IoU', best ? f3(best.iou) : '—', best ? best.name : '')
    + kpi2('calendar', '최근 학습', latest ? (latest.trained || '—') : '—', latest ? latest.name : '')
    + '</div>';

  html += '<div class="md-h">' + ico('cube') + '<h3>전체 모델</h3><span class="n">' + m.models.length + '</span>'
    + '<div class="tbl-seg md-view"><button data-v="list"' + (S.modelView !== 'table' ? ' class="on"' : '') + '>목록</button><button data-v="table"' + (S.modelView === 'table' ? ' class="on"' : '') + '>표</button></div></div>';

  // 목록(줄) — 활성 행은 파랑 띠
  html += '<ul class="md-list"' + (S.modelView === 'table' ? ' hidden' : '') + '>' + m.models.map(function (r) {
    return '<li class="md-row' + (r.active ? ' cur' : '') + '">'
      + '<span class="md-rv">' + esc(r.version || '—') + '</span>'
      + '<div class="md-rmain"><div class="md-rt"><b>' + esc(r.name) + '</b>'
        + (r.active ? '<span class="apby">' + ico('check') + '적용 중</span>' : r.exists ? '' : '<span class="no">best.pt 없음</span>') + '</div>'
        + '<div class="md-rmetrics"><span>Dice <b>' + f3(r.dice) + '</b></span><span>정밀도 <b>' + f3(r.precision) + '</b></span><span>재현율 <b>' + f3(r.recall) + '</b></span><span>τ <b>' + (r.tau != null ? r.tau : '—') + '</b></span><span>' + esc(r.arch || '—') + ' · epoch ' + (r.epoch != null ? r.epoch : '—') + (r.epochs ? '/' + r.epochs : '') + '</span></div>'
      + '</div>'
      + '<div class="md-riou"><b class="num">' + f3(r.iou) + '</b><span class="k">IoU</span></div>'
      + delta(r)
      + '<span class="md-rbtn">' + (r.active || !r.exists ? '' : '<button class="btn btn-sm" data-apply="' + esc(r.name) + '">적용</button>') + '</span>'
    + '</li>';
  }).join('') + '</ul>';

  html += '<div class="md-tablewrap"' + (S.modelView === 'table' ? '' : ' hidden') + '>'
    + '<table class="tbl md-t"><thead><tr><th>버전</th><th>모델</th><th>학습일</th><th>구조</th><th>epoch</th><th>IoU</th><th>Δ IoU</th><th>Dice</th><th>정밀도</th><th>재현율</th><th>τ</th><th>상태</th></tr></thead><tbody>'
    + m.models.map(function (r) {
      var d = act && r.iou != null && act.iou != null ? r.iou - act.iou : null;
      return '<tr' + (r.active ? ' class="cur"' : '') + '>'
        + '<td class="num"><b>' + esc(r.version || '—') + '</b></td>'
        + '<th scope="row" class="lbl" style="text-align:left">' + esc(r.name) + (r.exists ? '' : ' <span class="sample">best.pt 없음</span>') + '</th>'
        + '<td class="num">' + esc(r.trained || '—') + '</td><td>' + esc(r.arch || '—') + '</td>'
        + '<td class="num">' + (r.epoch != null ? r.epoch : '—') + (r.epochs ? '<span class="dim"> / ' + r.epochs + '</span>' : '') + '</td>'
        + '<td class="num"><b>' + f3(r.iou) + '</b></td>'
        + '<td class="num ' + (d == null || Math.abs(d) < 5e-4 ? '' : d > 0 ? 'up' : 'down') + '">' + (d == null ? '—' : r.active ? '기준' : (d >= 0 ? '+' : '') + d.toFixed(3)) + '</td>'
        + '<td class="num">' + f3(r.dice) + '</td><td class="num">' + f3(r.precision) + '</td><td class="num">' + f3(r.recall) + '</td>'
        + '<td class="num">' + (r.tau != null ? r.tau : '—') + '</td>'
        + '<td>' + (r.active ? '<span class="lv" style="background:var(--sky)">적용 중</span>'
                    : r.exists ? '<button class="btn btn-sm" data-apply="' + esc(r.name) + '">적용</button>' : '<span class="dim">—</span>') + '</td></tr>';
    }).join('') + '</tbody></table></div>';
  box.innerHTML = html;

  Array.prototype.forEach.call(box.querySelectorAll('.md-view button'), function (b) {
    on(b, 'click', function () { S.modelView = b.dataset.v; renderModels(); });
  });
  Array.prototype.forEach.call(box.querySelectorAll('[data-apply]'), function (b) {
    on(b, 'click', function () {
      var name = b.dataset.apply;
      NURI.ask({ title: '판정에 적용 · ' + name, lines: ['다음 AI 판정부터 이 모델 사용', '되돌리기 가능'], ok: '적용' }).then(function (yes) {
        if (!yes) return;
        post('api/train/apply', { name: name }).then(function (r) {
          if (r.error) return NURI.notify(r.error, { err: true });
          NURI.notify('판정 모델 적용 · ' + name);
          loadModels().then(renderModels);
        });
      });
    });
  });
}

/* ── 모델 › 결과 비교 — 같은 촬영일을 모델끼리 나란히 ─────────────────
 * 판정을 다시 돌리면 색인이 덮인다. 그래서 색인이 끝날 때마다 그 요약을 모델 이름
 * 아래로도 남겨 둔다 (greenalgae/service/index/bymodel.py). 여기는 그것을 읽어
 * **촬영일 한 줄에 모델을 옆으로** 편다 — 같은 날을 두 모델이 어떻게 달리 봤는지가
 * 한눈에 보여야 고르기 쉽다. */
var CMP_F = [
  { k: 'act_ha',      label: '대응 대상' },   /* 짙음 이상 — 사람이 움직이는 면적 */
  { k: 'severe_ha',   label: '심각' },
  { k: 'shore_share', label: '물가 비중' },   /* 높으면 물가 오탐을 의심한다 */
];

function loadCompare() { return get('api/compare').then(function (r) { S.cmp = r; return r; }); }

function renderCompare() {
  var box = $('cmp-body'), c = S.cmp;
  if (!box) return;
  if (!c || !c.models.length) {
    $('cmp-sub').textContent = '';
    box.innerHTML = '<div class="empty"><b>견줄 것이 없습니다</b>'
      + '모델을 「판정에 적용」한 뒤 산출 › 촬영일에서 AI 판정·색인을 돌리면 '
      + '그 결과가 모델 이름으로 쌓입니다. 모델을 바꿔 다시 돌리면 옆에 나란히 붙습니다.</div>';
    return;
  }
  $('cmp-sub').textContent = '모델 ' + c.models.length + ' · 촬영일 ' + c.rows.length;

  var h = '<table class="tbl cmp"><thead><tr><th rowspan="2">촬영일</th>';
  c.models.forEach(function (m) { h += '<th colspan="' + CMP_F.length + '">' + esc(m) + '</th>'; });
  h += '</tr><tr>';
  c.models.forEach(function () {
    CMP_F.forEach(function (f) { h += '<th class="sub">' + f.label + '</th>'; });
  });
  h += '</tr></thead><tbody>';

  c.rows.forEach(function (r) {
    /* 그 촬영일에서 가장 큰 값에 표시 — 어느 모델이 더 많이 잡았는지가 비교의 핵심이다 */
    var best = {};
    CMP_F.forEach(function (f) {
      var v = c.models.map(function (m) { return (r.by[m] || {})[f.k]; })
                      .filter(function (x) { return typeof x === 'number'; });
      best[f.k] = v.length ? Math.max.apply(null, v) : null;
    });
    h += '<tr><td><b>' + ymd(r.date) + '</b></td>';
    c.models.forEach(function (m) {
      var b = r.by[m];
      CMP_F.forEach(function (f) {
        if (!b || b[f.k] === undefined || b[f.k] === null) { h += '<td class="dim">–</td>'; return; }
        var v = b[f.k], top = (best[f.k] !== null && v === best[f.k] && c.models.length > 1);
        h += '<td' + (top ? ' class="st-ok"' : '') + '>' + esc(String(v)) + '</td>';
      });
    });
    h += '</tr>';
  });
  h += '</tbody></table>';

  /* 판정 지도 — 모델별 썸네일을 한 줄에 */
  var withPng = c.rows.filter(function (r) {
    return c.models.some(function (m) { return (r.by[m] || {}).png; });
  });
  if (withPng.length) {
    h += '<div class="cmp-shots">';
    withPng.slice(0, 6).forEach(function (r) {
      h += '<div class="cmp-row"><b>' + ymd(r.date) + '</b><div class="cmp-imgs">';
      c.models.forEach(function (m) {
        if (!(r.by[m] || {}).png) return;
        h += '<figure><img loading="lazy" src="api/compare/png?model=' + encodeURIComponent(m)
           + '&date=' + encodeURIComponent(r.date) + '" alt="' + esc(m) + '">'
           + '<figcaption>' + esc(m) + '</figcaption></figure>';
      });
      h += '</div></div>';
    });
    h += '</div>';
  }
  box.innerHTML = h;
}

/* ── 자리 효율 — 감시구역을 거기 뒀다면 무엇을 잡았을까 ────────────────
 * 감시구역은 3단계 경보의 기준점인데(rules.py:site_severe), 어디에 둬야 잘 잡히는지는
 * 놓아 보기 전엔 알 수가 없었다. 지난 촬영일을 되짚어 담긴 면적과 「몇 번 3단계였을까」를
 * 센다. 서버는 greenalgae/service/index/siteplan.py.
 *
 * ⚠ 지난 날에 맞는 자리가 다음에도 맞는 보장은 없다 — 녹조는 옮겨 다닌다. 화면에도 적는다. */
function planR() { var e = $('plan-r'); return e ? parseInt(e.value, 10) || 300 : 300; }

function loadPlan() {
  return get('api/siteplan?r=' + planR() + '&n=5').then(function (r) { S.plan = r; return r; });
}

function renderPlan() {
  var box = $('plan-body'), p = S.plan;
  if (!box) return;
  if (!p) { box.innerHTML = '<div class="empty">재는 중…</div>'; return; }
  var nd = (p.dates || []).length;
  $('plan-sub').textContent = '지난 ' + nd + '개 촬영일 기준 · 반경 ' + p.radius_m + ' m';
  if (!nd) {
    box.innerHTML = '<div class="empty"><b>견줄 촬영일이 없습니다</b>'
      + '산출 › 촬영일에서 판정·색인을 먼저 돌리십시오.</div>';
    return;
  }

  var h = '';
  /* ① 등록된 구역 — 촬영일별로 접어서 요약 한 줄씩 */
  var byName = {};
  (p.sites || []).forEach(function (r) { (byName[r.name || '(이름없음)'] = byName[r.name || '(이름없음)'] || []).push(r); });
  var names = Object.keys(byName);
  if (names.length) {
    h += '<table class="tbl"><thead><tr><th>감시구역</th><th>3단계</th>'
       + '<th>심각 합계</th><th>가장 가까웠던 심각</th></tr></thead><tbody>';
    names.forEach(function (n) {
      var rs = byName[n];
      var l3 = rs.filter(function (x) { return x.level3; }).length;
      var sev = rs.reduce(function (a, x) { return a + (x.severe_ha || 0); }, 0);
      var near = rs.map(function (x) { return x.nearest_severe_m; })
                   .filter(function (x) { return x !== null && x !== undefined; });
      h += '<tr><td><b>' + esc(n) + '</b></td>'
         + '<td>' + l3 + ' / ' + rs.length + '일</td>'
         + '<td>' + sev.toFixed(2) + ' ha</td>'
         + '<td>' + (near.length ? Math.min.apply(null, near) + ' m' : '–') + '</td></tr>';
    });
    h += '</tbody></table>';
  } else {
    h += '<div class="callout">등록된 감시구역이 없습니다 — 위에서 지도로 추가하면 '
       + '그 자리가 지난 촬영일에 무엇을 잡았을지 여기에 나옵니다.</div>';
  }

  /* ② 후보 — 새로 놓을 수 있다면 */
  if ((p.suggest || []).length) {
    h += '<h3 class="plan-h">지난 촬영일이 가장 많이 몰린 자리</h3>'
       + '<table class="tbl"><thead><tr><th>#</th><th>좌표</th>'
       + '<th>심각 합계</th><th>3단계</th><th></th></tr></thead><tbody>';
    p.suggest.forEach(function (s, i) {
      h += '<tr><td>' + (i + 1) + '</td>'
         + '<td class="num">' + s.lat.toFixed(6) + ', ' + s.lon.toFixed(6) + '</td>'
         + '<td>' + s.severe_ha_sum.toFixed(2) + ' ha</td>'
         + '<td>' + s.level3_days + ' / ' + s.n_dates + '일</td>'
         + '<td><a class="btn btn-sm" href="api/siteplan.csv?lat=' + s.lat + '&lon=' + s.lon
         + '&r=' + p.radius_m + '&name=' + encodeURIComponent('후보' + (i + 1)) + '">CSV</a></td></tr>';
    });
    h += '</tbody></table>';
  }
  h += '<p class="mini">※ 지난 촬영일 기준입니다 — 녹조는 바람·수온을 따라 옮겨 다니므로 '
     + '다음에도 같은 자리가 맞는다는 뜻은 아닙니다. 촬영일이 적을수록 더 그렇습니다 '
     + '(지금 ' + nd + '일). 취수탑처럼 자리가 정해진 것은 <b>반경을 정하는 데</b> 쓰십시오.</p>';
  box.innerHTML = h;
}

function wirePlan() {
  var sel = $('plan-r');
  if (sel) sel.onchange = function () { S.plan = null; renderPlan(); loadPlan().then(renderPlan); };
  var b = $('plan-csv');
  if (b) b.onclick = function () { window.location = 'api/siteplan.csv?r=' + planR(); };
}

/* ── 설정 › 판정·경보 기준 ───────────────────────────────────────── */
function renderRules() {
  var box = $('rules-body'), st = S.settings;
  if (!st || !S.cfg) return;
  var g = st.grade, names = g.names || [];
  var pm = S.cfg.methods.filter(function (m) { return m.id === S.cfg.primary; })[0]
        || S.cfg.methods.filter(function (m) { return m.id === 'ai'; })[0] || {};
  var sc = pm.scale || scaleOf(), ticks = (sc && sc.ticks) || [];
  var hex = function (i) { return gradeHex(i, sc, S.cfg.ramp); };
  var bound = function (i) {            /* 등급 i 의 경계값 글 */
    if (i === 0) return ticks[0] ? '&lt; ' + esc(ticks[0].v) : '';
    return ticks[i - 1] ? '≥ ' + esc(ticks[i - 1].v) : '';
  };
  var kpi = function (ic, k, v) {
    return '<div class="rl-kpi"><span class="ic">' + ico(ic) + '</span><div><span class="k">' + esc(k) + '</span><span class="v">' + v + '</span></div></div>';
  };

  /* 요약 띠 — 한눈에 보는 넷 */
  var html = '<div class="rl-strip">'
    + kpi('sliders', '주 판정', esc(pm.short || pm.label || 'AI'))
    + kpi('bars', '대응 대상', esc(names[g.act] || '—') + ' <small>이상</small>')
    + kpi('flag', '심각', esc(names[g.severe] || '—'))
    + kpi('waves', '물가 제외', esc(g.shore_m) + ' <small>m</small>')
    + '</div>';

  /* 등급 — 색 띠는 얇게, 글자는 띠 아래 지면 위에. 목록은 위가 심각 */
  html += '<div class="rl-grid"><section class="rl-sec"><h3>' + ico('bars') + '등급'
    + '<small>' + esc(pm.label || 'AI') + (sc.range ? ' · ' + esc(sc.range[0]) + ' ~ ' + esc(sc.range[1]) + (pm.unit ? ' ' + esc(pm.unit) : '') : '') + '</small></h3>';
  html += '<div class="rl-band">' + names.map(function (n, i) { return '<span style="background:' + (i === 0 ? 'var(--line-2)' : hex(i)) + '"></span>'; }).join('') + '</div>'
    + '<div class="rl-band-l">' + names.map(function (n, i) { return '<span><b>' + esc(n) + '</b><small>' + bound(i) + '</small></span>'; }).join('') + '</div>';
  html += '<ul class="rl-grades">';
  for (var i = names.length - 1; i >= 0; i--) {
    html += '<li class="rl-g' + (i === 0 ? ' none' : '') + '"><i style="background:' + (i === 0 ? 'var(--line-2)' : hex(i)) + '"></i>'
      + '<span class="n">' + i + '</span><b>' + esc(names[i]) + '</b><span class="v">' + (bound(i) || '—') + '</span>'
      + '<span class="tags">' + (i === g.severe ? '<span class="tag danger">심각</span>' : '') + (i === g.act ? '<span class="tag">대응 대상</span>' : '') + '</span></li>';
  }
  html += '</ul>';

  html += '</section>';

  /* 경보 레벨 — 위가 위험. 색은 왼쪽 띠와 점, 글자는 지면 위 */
  var lv = (st.alert.levels || []).slice().reverse();
  var thr = st.alert.thresholds.map(function (t) {
    var m = /→\s*(\S+)$/.exec(t[3] || '');
    return { code: t[0], v: t[1], u: t[2], label: (t[3] || '').replace(/\s*→\s*\S+$/, ''), lv: m ? m[1] : '' };
  });
  html += '<section class="rl-sec"><h3>' + ico('bell') + '경보 단계<small>기준값 · 위가 급함</small></h3><div class="rl-levels">' + lv.map(function (l) {
    var rows = thr.filter(function (t) { return t.lv === l; });
    return '<div class="rl-lv" style="--c:var(--lv-' + esc(l) + ')"><div class="h"><i></i><b>' + esc(l) + '</b><span class="n">' + rows.length + '</span></div>'
      + (rows.length ? rows.map(function (t) {
        return '<div class="th" title="' + esc(t.code) + '"><span>' + esc(t.label) + '</span><b>' + esc(t.v) + (t.u ? ' <small>' + esc(t.u) + '</small>' : '') + '</b></div>';
      }).join('') : '<div class="th dim"><span>수치 기준 없음 · 규칙 판단</span></div>') + '</div>';
  }).join('');
  /* 레벨 표기가 없는 보조 기준 — 빠뜨리지 않고 맨 아래에 */
  var rest = thr.filter(function (t) { return lv.indexOf(t.lv) < 0; });
  if (rest.length) {
    html += '<div class="rl-lv" style="--c:var(--line-2)"><div class="h"><i></i><b>보조 기준</b><span class="n">' + rest.length + '</span></div>'
      + rest.map(function (t) {
        return '<div class="th" title="' + esc(t.code) + '"><span>' + esc(t.label) + '</span><b>' + esc(t.v) + (t.u ? ' <small>' + esc(t.u) + '</small>' : '') + '</b></div>';
      }).join('') + '</div>';
  }
  html += '</div></section></div>';

  /* 구역 묶기 — 현장이 바꾸는 값. 바꾸면 경보를 전부 다시 계산한다 */
  var ck = st.cluster || {};
  html += '<section class="rl-sec"><h3>' + ico('sliders') + '구역 묶기'
    + '<small>붙어 있는 구역을 한 건으로</small></h3>'
    + '<div class="ck-row"><label for="ck-k">여유 배수 <b>k</b></label>'
    + '<input type="range" id="ck-k" min="' + (ck.min || 1) + '" max="' + (ck.max || 2.5)
    + '" step="0.05" value="' + (ck.k || 1.3) + '">'
    + '<output id="ck-v" class="num">' + (ck.k || 1.3).toFixed(2) + '</output>'
    + '<button class="btn btn-sm" id="ck-save">적용</button>'
    + '<span class="ck-msg" id="ck-msg"></span></div>'
    + '<p class="tbl-note">두 구역의 <b>거리 &lt; k × (반경₁+반경₂)</b> 이면 한 덩이로 봅니다. '
    + '기본 ' + (ck.default || 1.3) + ' — 실측(4일)에서 1.0 은 거의 안 묶이고, '
    + '1.6 부터는 20230904 가 12곳 → 1덩이(39.9 ha)로 무너집니다. '
    + '바꾸면 <b>모든 촬영일의 경보를 다시 계산</b>합니다.</p></section>';

  /* 출처 — 값 옆에 어느 파일인지 */
  html += '<div class="rl-src">' + ico('terminal')
    + '<span>경보 기준 <code>' + esc(st.alert.where || '') + '</code></span>'
    + (st.alert.rebuild ? '<span>다시 계산 <code>' + esc(st.alert.rebuild) + '</code></span>' : '')
    + (ck.where ? '<span>구역 묶기 <code>' + esc(ck.where) + '</code></span>' : '')
    + '</div>';
  box.innerHTML = html;

  var sl = $('ck-k'), ov = $('ck-v'), msg = $('ck-msg');
  if (sl) {
    on(sl, 'input', function () { ov.textContent = (+sl.value).toFixed(2); });
    on($('ck-save'), 'click', function () {
      msg.textContent = '다시 계산 중…';
      post('api/cluster', { k: +sl.value }).then(function (r) {
        msg.textContent = r && r.error ? r.error
          : '적용됨 · 촬영일 ' + (r.dates || 0) + '일 경보 다시 계산';
        /* 설정과 지금 보던 날을 같이 새로 읽는다 — 안 그러면 화면이 옛 묶음을 그린다 */
        loadSettings();
        if (S.date) { loadDate(S.date).then(function () { render(); }); }
      }).catch(function () { msg.textContent = '실패'; });
    });
  }
}

/* ── 설정 › 폴더·포트 ────────────────────────────────────────────── */
function renderPaths() {
  var box = $('paths-body'), s = S.settings;
  if (!s) return;
  var miss = s.paths.filter(function (p) { return !p[2]; }).length;
  var GROUPS = [
    ['자료', ['원본', 'SfM', '합성', '색인', '경보', '현장 (인력·장비·지시)', '감시구역']],
    ['모델', ['모델', '판정 모델']],
  ];
  var used = {};
  var html = '<div class="pt-strip">'
    + '<span>' + ico('nodes') + '포트 <b>' + esc(location.port || '80') + '</b></span>'
    + '<span>' + ico('globe') + '지역 <b>' + esc(s.region ? s.region.name : '—') + '</b></span>'
    + '<span>' + ico('sliders') + '주 판정 <b>' + (s.primary === 'ai' ? 'AI' : esc(s.primary)) + '</b></span>'
    + '<span class="' + (miss ? 'no' : 'ok') + '">' + ico('folder') + '폴더 <b>' + (s.paths.length - miss) + ' / ' + s.paths.length + '</b></span>'
    + '<span class="py">' + ico('terminal') + 'Python <code title="' + esc(s.python) + '">' + esc(shortPathN(s.python, 44)) + '</code></span>'
    + '</div>';
  var row = function (p) {
    var isFile = /\.(json|pt|txt)$/i.test(p[1]);
    return '<div class="pt-row ' + (p[2] ? 'ok' : 'no') + '"><span class="ic">' + ico(isFile ? 'cube' : 'folder') + '</span>'
      + '<div class="tx"><b>' + esc(p[0]) + '</b><code>' + esc(p[1]) + '</code></div>'
      + (p[3] ? '<span class="env" title="환경변수">' + esc(p[3]) + '</span>' : '')
      + '<span class="pill ' + (p[2] ? 'ok' : 'no') + '">' + (p[2] ? '있음' : '없음') + '</span></div>';
  };
  GROUPS.forEach(function (gr) {
    var rows = s.paths.filter(function (p) { return gr[1].indexOf(p[0]) >= 0; });
    rows.forEach(function (p) { used[p[0]] = 1; });
    if (!rows.length) return;
    html += '<div class="pt-group"><h3>' + esc(gr[0]) + '<span class="n">' + rows.length + '</span></h3>' + rows.map(row).join('') + '</div>';
  });
  var rest = s.paths.filter(function (p) { return !used[p[0]]; });
  if (rest.length) html += '<div class="pt-group"><h3>기타<span class="n">' + rest.length + '</span></h3>' + rest.map(row).join('') + '</div>';
  box.innerHTML = html;
}

/* ── 감시구역 — 그룹 셋(임시) · 지도에서 클릭해 추가 ───────────────── */
var SITE_GROUPS = {
  1: { label: '핵심 시설', hex: '#E52B27', radius: 300 },   /* 취수탑 · 취수구 — 3단계 대상 */
  2: { label: '상시 감시', hex: '#B37700', radius: 300 },   /* 녹조 빈발 구역 */
  3: { label: '관찰',      hex: '#005EB8', radius: 200 },   /* 참고 지점 */
};

var siteMap = null;
function renderSitesCfg() {
  var box = $('sites-body'), list = S.sitesCfg || [];
  var cnt = function (g) { return list.filter(function (x) { return (x.group || 2) === g; }).length; };
  var html = '<div class="sm-wrap"><div class="sm-map" id="site-map"></div><div class="sm-side">'
    + '<div class="sm-legend">' + [1, 2, 3].map(function (g) {
      return '<div class="sm-lg"><i style="background:' + SITE_GROUPS[g].hex + '"></i><b>' + g + ' · ' + esc(SITE_GROUPS[g].label) + '</b><span class="n num">' + cnt(g) + '</span></div>';
    }).join('') + '</div>';
  if (list.length) {
    html += '<div class="sm-list">' + list.map(function (x) {
      var G = SITE_GROUPS[x.group] || SITE_GROUPS[2];
      return '<div class="sm-row" data-id="' + esc(x.id) + '"><i class="dot" style="background:' + G.hex + '"></i>'
        + '<div class="tx"><b>' + esc(x.name) + '</b><small>' + esc(G.label) + ' · 반경 ' + (x.radius_m || G.radius) + ' m' + (x.memo ? ' · ' + esc(x.memo) : '') + '</small></div>'
        + '<span class="act"><button class="btn btn-sm" data-sed="' + esc(x.id) + '">편집</button><button class="btn btn-sm btn-danger" data-sdel="' + esc(x.id) + '">삭제</button></span></div>';
    }).join('') + '</div>';
  } else {
    html += '<div class="sm-empty"><b>등록된 감시구역 없음</b><button class="btn btn-go btn-sm" id="site-add2">지도에서 추가</button></div>';
  }
  html += '</div></div>';
  box.innerHTML = html;

  /* 작은 지도 — 판이 다시 그려질 때마다 새로 만든다 (컨테이너가 바뀐다) */
  if (siteMap) { try { siteMap.remove(); } catch (e) { /* 이미 없음 */ } siteMap = null; }
  if (window.L) {
    siteMap = L.map('site-map', { zoomControl: true, attributionControl: false, zoomSnap: 0.25 }).setView(rgCenter(), rgZoom(13));
    L.tileLayer(ESRI, { maxNativeZoom: 18, maxZoom: 19 }).addTo(siteMap);
    var pts = [];
    list.forEach(function (x) {
      if (x.lat == null || x.lon == null) return;
      var G = SITE_GROUPS[x.group] || SITE_GROUPS[2];
      L.circle([x.lat, x.lon], { radius: x.radius_m || G.radius, color: G.hex, weight: 1.5, dashArray: '4 4', fillColor: G.hex, fillOpacity: 0.08 }).addTo(siteMap);
      L.circleMarker([x.lat, x.lon], { radius: 6, color: G.hex, weight: 2.5, fillColor: '#fff', fillOpacity: 1 }).addTo(siteMap)
        .bindTooltip(x.name, { permanent: true, direction: 'top', offset: [0, -8], className: 'sm-tip' });
      pts.push([x.lat, x.lon]);
    });
    setTimeout(function () {
      if (!siteMap) return;
      siteMap.invalidateSize();
      if (pts.length) siteMap.fitBounds(pts, { padding: [40, 40], maxZoom: 15.5 });
    }, 60);
  }

  var add = function () { setPage('now'); setTimeout(startSiteAdd, 200); };
  on($('site-add'), 'click', add);
  if ($('site-add2')) on($('site-add2'), 'click', add);
  var byId = function (id) { return list.filter(function (x) { return x.id === id; })[0]; };
  Array.prototype.forEach.call(box.querySelectorAll('.sm-row'), function (row) {
    on(row, 'click', function (ev) {
      if (ev.target.closest('button')) return;
      var x = byId(row.dataset.id);
      if (siteMap && x) siteMap.setView([x.lat, x.lon], 16);
      Array.prototype.forEach.call(box.querySelectorAll('.sm-row'), function (r) { r.classList.toggle('on', r === row); });
    });
  });
  Array.prototype.forEach.call(box.querySelectorAll('[data-sed]'), function (b) {
    on(b, 'click', function () { siteForm(byId(b.dataset.sed), null); });
  });
  Array.prototype.forEach.call(box.querySelectorAll('[data-sdel]'), function (b) {
    on(b, 'click', function () {
      var x = byId(b.dataset.sdel);
      NURI.ask({ title: '감시구역 삭제 · ' + x.name, lines: ['경보에는 다음 색인부터 반영'], ok: '삭제', danger: true })
        .then(function (yes) {
          if (!yes) return;
          post('api/sites', { id: x.id, delete: true }).then(function (r) {
            if (r.error) return NURI.notify(r.error, { err: true });
            afterSiteChange('삭제 · ' + x.name);
          });
        });
    });
  });
}
/* 새 지점(latlng 있음) 또는 편집(site 있음) */
function siteForm(site, latlng) {
  var isNew = !site, x = site || {};
  var lat = isNew ? latlng.lat : x.lat, lon = isNew ? latlng.lng : x.lon;
  NURI.form({
    title: isNew ? '감시구역 추가' : '감시구역 편집 · ' + x.name,
    lines: [lat.toFixed(5) + ', ' + lon.toFixed(5)],
    fields: [
      { key: 'name', label: '이름', type: 'text', value: x.name || '', placeholder: '회남 취수탑', req: true },
      { key: 'group', label: '그룹', type: 'radio', value: String(x.group || 2),
        options: [{ v: '1', label: '1 · 핵심 시설' }, { v: '2', label: '2 · 상시 감시' }, { v: '3', label: '3 · 관찰' }] },
      { key: 'radius_m', label: '반경 (m)', type: 'number', step: '50', value: x.radius_m || 300, inline: true },
      { key: 'memo', label: '메모', type: 'textarea', value: x.memo || '' },
    ],
    validate: function (v) { return v.name ? null : '이름 필요'; },
    ok: isNew ? '추가' : '저장',
  }).then(function (v) {
    if (!v) return;
    var body = { name: v.name, group: +v.group, radius_m: v.radius_m || SITE_GROUPS[+v.group].radius, memo: v.memo, lat: lat, lon: lon };
    if (!isNew) body.id = x.id;
    post('api/sites', body).then(function (r) {
      if (r.error) return NURI.notify(r.error, { err: true });
      afterSiteChange((isNew ? '추가 · ' : '저장 · ') + v.name);
    });
  });
}
function afterSiteChange(what) {
  loadSites().then(function () {
    if (S.tab === 'sites') renderSitesCfg();
    if (window.map && S.st) drawMarkers();
    NURI.notify('감시구역 ' + what, { action: { label: '색인 재실행', fn: function () {
      post('api/run', { kind: 'index', date: S.date }).then(function (r) {
        if (r.error) NURI.notify(r.error, { err: true }); else pollJobs();
      });
    } } });
  });
}

/* ── 설정 › 담당자·장비 — 표본 없이 비워 두고 담당자가 넣는다 ──────── */
var ROLES = ['수거·방제', '살수·순환', '채수·측정', '장비 점검', '기타'];
var CREW_ST = ['대기', '이동', '작업', '복귀'];
var ASSET_KINDS = ['조류제거선', '살수장치', '물순환장치', '수면차단막', '드론', '기타'];
var ASSET_ST = ['가동', '정지', '점검', '설치'];

function renderCrewCfg() {
  var box = $('crew-body'), o = S.ops || { crew: [], assets: [] };
  var crew = (o.crew || []).filter(function (c) { return !c.sample; });
  var assets = (o.assets || []).filter(function (a) { return !a.sample; });
  var stc = { 대기: 'var(--lv-1단계)', 이동: 'var(--sky)', 작업: 'var(--ok)', 복귀: 'var(--ink-3)' };
  var col = function (title, n, sub, addId, inner) {
    return '<div class="cr-col"><div class="hd"><h3>' + title + '</h3><span class="n num">' + n + '</span>' + (sub ? '<small>' + sub + '</small>' : '') + '<button class="btn btn-go btn-sm" id="' + addId + '">추가</button></div>' + inner + '</div>';
  };
  var people = crew.reduce(function (n, c) { return n + (+c.people || 0); }, 0);
  var crewHtml = crew.length ? crew.map(function (c) {
    var meta = [c.role, c.people != null && c.people !== '' ? c.people + '명' : '', c.boat, c.tel].filter(Boolean).map(esc).join(' · ');
    return '<div class="cr-card"><span class="av">' + esc(String(c.name || '?').slice(0, 1)) + '</span>'
      + '<div class="tx"><div class="nm"><b>' + esc(c.name || '—') + '</b><span class="lv" style="background:' + (stc[c.status] || 'var(--ink-3)') + '">' + esc(c.status || '대기') + '</span></div>'
      + '<div class="meta">' + (meta || '—') + '</div></div>'
      + '<span class="act"><button class="btn btn-sm" data-ed="' + esc(c.id) + '">편집</button><button class="btn btn-sm btn-danger" data-del="' + esc(c.id) + '">삭제</button></span></div>';
  }).join('') : '<div class="cr-empty">등록된 인력 없음</div>';
  var assetHtml = assets.length ? assets.map(function (a) {
    return '<div class="cr-card"><span class="av ic">' + ico('cube') + '</span>'
      + '<div class="tx"><div class="nm"><b>' + esc(a.name || '—') + '</b><span class="pill ' + (a.state === '가동' ? 'ok' : a.state === '점검' ? 'no' : '') + '">' + esc(a.state || '—') + '</span></div>'
      + '<div class="meta">' + esc(a.kind || '—') + (a.memo ? ' · ' + esc(a.memo) : '') + '</div></div>'
      + '<span class="act"><button class="btn btn-sm" data-aed="' + esc(a.id) + '">편집</button><button class="btn btn-sm btn-danger" data-adel="' + esc(a.id) + '">삭제</button></span></div>';
  }).join('') : '<div class="cr-empty">등록된 장비 없음</div>';
  box.innerHTML = '<div class="cr-board">'
    + col('인력', crew.length, people ? people + '명' : '', 'crew-add', crewHtml)
    + col('장비', assets.length, assets.length ? '가동 ' + assets.filter(function (a) { return a.state === '가동'; }).length : '', 'asset-add', assetHtml)
    + '</div>';

  on($('crew-add'), 'click', function () { crewForm(null); });
  on($('asset-add'), 'click', function () { assetForm(null); });
  Array.prototype.forEach.call(box.querySelectorAll('[data-ed]'), function (b) {
    on(b, 'click', function () { crewForm(crew.filter(function (c) { return c.id === b.dataset.ed; })[0]); });
  });
  Array.prototype.forEach.call(box.querySelectorAll('[data-aed]'), function (b) {
    on(b, 'click', function () { assetForm(assets.filter(function (a) { return a.id === b.dataset.aed; })[0]); });
  });
  Array.prototype.forEach.call(box.querySelectorAll('[data-del]'), function (b) {
    on(b, 'click', function () { rosterDelete('crew', b.dataset.del, '인력'); });
  });
  Array.prototype.forEach.call(box.querySelectorAll('[data-adel]'), function (b) {
    on(b, 'click', function () { rosterDelete('asset', b.dataset.adel, '장비'); });
  });
}
function opts(list, cur) { return list.map(function (v) { return { v: v, label: v }; }).concat(cur && list.indexOf(cur) < 0 ? [{ v: cur, label: cur }] : []); }
function crewForm(c) {
  var isNew = !c; c = c || {};
  NURI.form({
    title: isNew ? '인력 추가' : '인력 편집 · ' + c.name,
    fields: [
      { key: 'name', label: '이름 / 반', type: 'text', value: c.name || '', placeholder: '대응 1반', req: true },
      { key: 'role', label: '역할', type: 'select', value: c.role || ROLES[0], options: opts(ROLES, c.role) },
      { key: 'people', label: '인원', type: 'number', step: '1', value: c.people, inline: true },
      { key: 'boat', label: '선박 · 차량', type: 'text', value: c.boat || '' },
      { key: 'tel', label: '연락처', type: 'text', value: c.tel || '', placeholder: '내선 · 휴대전화' },
      { key: 'status', label: '상태', type: 'select', value: c.status || '대기', options: opts(CREW_ST, c.status) },
      { key: 'memo', label: '메모', type: 'textarea', value: c.memo || '' },
    ],
    validate: function (v) { return v.name ? null : '이름 필요'; },
    ok: isNew ? '추가' : '저장',
  }).then(function (v) {
    if (!v) return;
    if (!isNew) v.id = c.id;
    post('api/crew', v).then(function (r) {
      if (r.error) return NURI.notify(r.error, { err: true });
      NURI.notify((isNew ? '인력 추가 · ' : '인력 저장 · ') + v.name);
      loadOps().then(renderCrewCfg);
    });
  });
}
function assetForm(a) {
  var isNew = !a; a = a || {};
  NURI.form({
    title: isNew ? '장비 추가' : '장비 편집 · ' + a.name,
    fields: [
      { key: 'name', label: '장비명', type: 'text', value: a.name || '', placeholder: '조류제거선 1호', req: true },
      { key: 'kind', label: '종류', type: 'select', value: a.kind || ASSET_KINDS[0], options: opts(ASSET_KINDS, a.kind) },
      { key: 'state', label: '상태', type: 'select', value: a.state || ASSET_ST[0], options: opts(ASSET_ST, a.state) },
      { key: 'memo', label: '메모', type: 'textarea', value: a.memo || '' },
    ],
    validate: function (v) { return v.name ? null : '장비명 필요'; },
    ok: isNew ? '추가' : '저장',
  }).then(function (v) {
    if (!v) return;
    if (!isNew) v.id = a.id;
    post('api/asset', v).then(function (r) {
      if (r.error) return NURI.notify(r.error, { err: true });
      NURI.notify((isNew ? '장비 추가 · ' : '장비 저장 · ') + v.name);
      loadOps().then(renderCrewCfg);
    });
  });
}
function rosterDelete(kind, id, what) {
  NURI.ask({ title: what + ' 삭제 · ' + id, lines: ['목록에서 삭제'], ok: '삭제', danger: true }).then(function (yes) {
    if (!yes) return;
    post('api/' + kind, { id: id, delete: true }).then(function (r) {
      if (r.error) return NURI.notify(r.error, { err: true });
      loadOps().then(renderCrewCfg);
    });
  });
}

/* ── 설정 › 작업 기록 ─────────────────────────────────────────────── */
var AUDIT_ROWS = null;
function renderAudit() {
  var box = $('audit-body');
  box.innerHTML = '<p class="tbl-note">불러오는 중…</p>';
  get('api/audit?n=300').then(function (r) { AUDIT_ROWS = r.rows || []; paintAudit(); });
}
function paintAudit() {
  var box = $('audit-body'), rows = AUDIT_ROWS || [];
  var today = new Date().toISOString().slice(0, 10);
  var users = [];
  rows.forEach(function (x) { if (users.indexOf(x.user) < 0) users.push(x.user); });
  var sel = S.auditUser && users.indexOf(S.auditUser) >= 0 ? S.auditUser : '';
  var shown = sel ? rows.filter(function (x) { return x.user === sel; }) : rows;
  var hue = function (u) { var h = 0; String(u).split('').forEach(function (ch) { h = (h * 31 + ch.charCodeAt(0)) % 360; }); return 'hsl(' + h + ' 55% 42%)'; };
  var html = '<div class="au-bar"><div class="au-filter"><button data-u=""' + (sel ? '' : ' class="on"') + '>전체</button>'
    + users.map(function (u) { return '<button data-u="' + esc(u) + '"' + (u === sel ? ' class="on"' : '') + '><i style="background:' + hue(u) + '"></i>' + esc(u) + '</button>'; }).join('')
    + '</div><span class="au-sum">최근 <b>' + rows.length + '</b>건 · 오늘 <b>' + rows.filter(function (x) { return String(x.ts).slice(0, 10) === today; }).length + '</b>건</span></div>';
  if (!shown.length) { box.innerHTML = html + '<div class="roster-empty">기록 없음</div>'; return; }
  var days = [], byDay = {};
  shown.forEach(function (x) {
    var d = String(x.ts || '').slice(0, 10);
    if (!byDay[d]) { byDay[d] = []; days.push(d); }
    byDay[d].push(x);
  });
  html += days.map(function (d) {
    var list = byDay[d];
    return '<div class="au-day"><div class="au-dh"><b>' + esc(d.replace(/-/g, '.')) + '</b>' + (d === today ? '<span class="today">오늘</span>' : '') + '<span class="n">' + list.length + '건</span></div>'
      + list.map(function (x) {
        return '<div class="au-row"><span class="t">' + esc(String(x.ts || '').slice(11, 16)) + '</span>'
          + '<span class="av" style="background:' + hue(x.user) + '">' + esc(String(x.user || '?').slice(0, 1)) + '</span><span class="u">' + esc(x.user) + '</span>'
          + '<b class="a">' + esc(x.action) + '</b><span class="d">' + esc(x.detail || '') + '</span></div>';
      }).join('') + '</div>';
  }).join('');
  box.innerHTML = html;
  Array.prototype.forEach.call(box.querySelectorAll('.au-filter button'), function (b) {
    on(b, 'click', function () { S.auditUser = b.dataset.u; paintAudit(); });
  });
}

/* ── 스플래시 · 사용자 이름 ──────────────────────────────────────────
 * 로그인이 아니다 — 누가 했는지 기록에 남기려고 이름만 받는다. ?user=이름 으로 미리 줄 수도 있다. */
function initSplash() {
  var qs = new URLSearchParams(location.search).get('user');
  if (qs) { try { localStorage.setItem('nuri-user', qs.trim().slice(0, 20)); } catch (e) { /* */ } }
  var sp = $('splash');
  if (currentUser()) { sp.hidden = true; return; }
  sp.hidden = false;
  var input = $('splash-name'), photo = $('splash-user-photo'), icon = $('splash-user-icon');
  function previewProfile() {
    var name = (input.value || '').trim().slice(0, 20);
    photo.hidden = true; icon.hidden = false;
    photo.onload = function () { photo.hidden = false; icon.hidden = true; };
    photo.onerror = function () { photo.hidden = true; icon.hidden = false; };
    if (name) photo.src = 'api/member-photo?name=' + encodeURIComponent(name);
    else photo.removeAttribute('src');
  }
  on(input, 'input', previewProfile);
  previewProfile();
  setTimeout(function () { var i = $('splash-name'); if (i) i.focus(); }, 50);
  on($('splash-form'), 'submit', function (e) {
    e.preventDefault();
    var v = ($('splash-name').value || '').trim();
    if (!v) { $('splash-name').focus(); return; }
    try { localStorage.setItem('nuri-user', v.slice(0, 20)); } catch (err) { /* */ }
    sp.hidden = true;
    renderUser();
  });
}
function initUser() {
  renderUser();
  on($('rail-user'), 'click', function () {
    NURI.form({ title: '이름', fields: [{ key: 'name', label: '이름', type: 'text', value: currentUser(), req: true }],
                validate: function (v) { return v.name ? null : '이름 필요'; }, ok: '저장' })
      .then(function (v) {
        if (!v) return;
        try { localStorage.setItem('nuri-user', v.name.slice(0, 20)); } catch (e) { /* */ }
        renderUser();
      });
  });
}
function renderUser() {
  var b = $('rail-user'), u = currentUser(), name = $('rail-user-name');
  var photo = $('rail-user-photo'), icon = $('rail-user-icon');
  if (!b) return;
  if (name) name.textContent = u || '이름';
  b.title = (u || '이름 없음') + ' · 이름 바꾸기';
  if (!photo || !icon) return;
  photo.hidden = true;
  icon.hidden = false;
  photo.onload = function () { photo.hidden = false; icon.hidden = true; };
  photo.onerror = function () { photo.hidden = true; icon.hidden = false; };
  if (u) photo.src = 'api/member-photo?name=' + encodeURIComponent(u);
  else photo.removeAttribute('src');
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
    + (x.mode === 'auto' ? ' · 자동' : '');
}
function openRegionPicker() {
  loadRegions().then(function (r) {
    return NURI.pick({
      title: '지역',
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
    lines: ['서버 재시작 · 3~5초', '진행 중 작업이 있으면 불가'],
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
      $('switching-m').textContent = '녹조누리.bat 창 확인 · 새로고침';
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
  var rootOk = R.regions_root_exists !== false;
  /* 저장 폴더(root) — 자동 배치 지역이 놓이는 뿌리. 서버가 첫 실행 때 만든다 (greenalgae/regions.py:ensure) */
  var html = '<div class="rg-root">' + ico('folder') + '<b>저장 폴더</b>'
    + '<input id="rg-root" value="' + esc(R.regions_root) + '" spellcheck="false" title="' + esc(R.regions_root_abs || '') + '">'
    + '<span class="pill ' + (rootOk ? 'ok' : 'no') + '">' + (rootOk ? '있음' : '없음') + '</span>'
    + '<button class="btn btn-sm" id="rg-root-browse">찾기…</button>'
    + '<button class="btn btn-sm btn-go" id="rg-root-save">저장</button></div>'
    + (R.env_override ? '<p class="rg-note">환경변수 ALGAE_REGION=' + esc(R.env_override) + ' 적용 중 — 활성 지역보다 우선</p>' : '')
    + '<ul class="rg-list">';
  /* 지역 한 줄 — 이름 · 활성 · 촬영일/색인 수 · 경로. id 와 모드는 툴팁으로 */
  R.regions.forEach(function (x) {
    var st = x.stats || {}, where = x.base || x.raw || '';
    html += '<li class="rg-row' + (x.active ? ' cur' : '') + '">'
      + '<span class="ic">' + ico('globe') + '</span>'
      + '<div class="tx"><div class="hd"><b title="' + esc(x.id) + '">' + esc(x.name) + '</b>'
        + (x.active ? '<span class="apby">' + ico('check') + '활성</span>' : '')
        + '<button class="rg-ren" data-rename="' + esc(x.id) + '" title="이름 바꾸기">' + ico('pen') + '</button></div>'
      + '<div class="sub"><span>촬영일 <b>' + (st.raw || 0) + '</b>일</span><span>색인 <b>' + (st.index || 0) + '</b>일</span>'
        + '<code title="' + (x.mode === 'auto' ? '자동 배치 · ' : '직접 경로 · ') + esc(where) + '">' + esc(shortPathN(where, 56)) + '</code></div></div>'
      + '<span class="act">'
        + (x.active ? '' : '<button class="btn btn-sm btn-go" data-switch="' + esc(x.id) + '">전환</button>')
        + '<button class="btn btn-sm" data-edit="' + esc(x.id) + '">편집</button>'
        + (x.active ? '' : '<button class="btn btn-sm btn-danger" data-del="' + esc(x.id) + '">삭제</button>')
      + '</span></li>';
  });
  html += '</ul>';
  box.innerHTML = html;
  var byId = function (id) { return R.regions.filter(function (x) { return x.id === id; })[0]; };
  on($('rg-root-browse'), 'click', function () { browseFolder().then(function (p) { if (p) $('rg-root').value = p; }); });
  on($('rg-root-save'), 'click', function () { saveRegions({ regions_root: $('rg-root').value.trim() }); });
  Array.prototype.forEach.call(box.querySelectorAll('[data-rename]'), function (b) {
    on(b, 'click', function () { renameRegion(byId(b.dataset.rename)); });
  });
  Array.prototype.forEach.call(box.querySelectorAll('[data-edit]'), function (b) {
    on(b, 'click', function () { editRegion(byId(b.dataset.edit)); });
  });
  Array.prototype.forEach.call(box.querySelectorAll('[data-switch]'), function (b) {
    on(b, 'click', function () { switchRegion(b.dataset.switch); });
  });
  Array.prototype.forEach.call(box.querySelectorAll('[data-del]'), function (b) {
    on(b, 'click', function () {
      var x = byId(b.dataset.del);
      NURI.ask({ title: '지역 삭제 · ' + x.name, lines: ['목록에서만 삭제 · 폴더는 유지'], ok: '삭제', danger: true })
        .then(function (yes) {
          if (!yes) return;
          saveRegions({ regions: R.regions.filter(function (y) { return y.id !== x.id; }).map(stripRegion) });
        });
    });
  });
}
/* 이름만 바꾼다 — 경로는 「편집」. 이름은 화면 곳곳(사이드바·상단 칩)이 서버 상수로 읽어 재시작이 따른다 */
function renameRegion(x) {
  if (!x) return;
  NURI.form({
    title: '이름 · ' + x.name,
    fields: [{ key: 'name', label: '이름', type: 'text', value: x.name, placeholder: '낙동강 강정고령보', req: true }],
    validate: function (v) { return (v.name || '').trim() ? null : '이름 필요'; },
    ok: '저장',
  }).then(function (v) {
    if (!v) return;
    var o = stripRegion(x);
    o.name = v.name.trim();
    return commitRegion(o, x.id);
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
    fields: [
      { key: 'id', label: 'ID', type: 'text', value: cur.id || '', placeholder: 'nakdong_gangjeong', req: true },
      { key: 'name', label: '이름', type: 'text', value: cur.name || '', placeholder: '낙동강 강정고령보', req: true },
      { key: 'mode', label: '경로', type: 'radio', value: cur.mode || 'auto',
        options: [{ v: 'auto', label: '자동 (root/<id>/)' }, { v: 'custom', label: '직접 지정' }] },
      { key: 'lat', label: '위도', type: 'number', step: '0.0001', value: (cur.center || [])[0], inline: true },
      { key: 'lon', label: '경도', type: 'number', step: '0.0001', value: (cur.center || [])[1], inline: true },
      { key: 'zoom', label: '기본 줌', type: 'number', step: '1', value: cur.zoom || 13, inline: true },
    ],
    validate: function (v) {
      if (!/^[a-z][a-z0-9_]{1,31}$/.test(v.id)) return 'ID: 영문 소문자 · 숫자 · _ (2~32자)';
      if (!v.name) return '이름 필요';
      if (v.lat == null || v.lon == null) return '위도 · 경도 필요';
      return null;
    },
    ok: '다음',
  }).then(function (v) {
    if (!v) return;
    var out = { id: v.id, name: v.name, mode: v.mode, center: [v.lat, v.lon], zoom: v.zoom || 13, algae: cur.algae || {} };
    if (v.mode !== 'custom') return commitRegion(out, isNew ? null : cur.id);
    return NURI.form({
      title: '경로 · ' + v.name,
      fields: [
        { key: 'raw', label: '원본 (raw)', type: 'path', value: cur.raw || '', browse: browseFolder, req: true },
        { key: 'sfm', label: '자세 (sfm)', type: 'path', value: cur.sfm || '', browse: browseFolder, req: true },
        { key: 'out', label: '산출 (out)', type: 'path', value: cur.out || '', browse: browseFolder, req: true },
        { key: 'data', label: '데이터 (data)', type: 'path', value: cur.data || '', browse: browseFolder, req: true },
        { key: 'dataset', label: '학습셋 (dataset · 쉼표 구분)', type: 'text', value: (cur.dataset || []).join(', '), placeholder: 'dataset, dataset_pending' },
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
      return NURI.ask({ title: '서버 재시작', lines: [r.why, '3~5초'], ok: '재시작' })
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
    b.innerHTML = '<b>미설치</b><span>' + esc(r.missing_groups.join(' · ')) + '</span>'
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
    : st.all_ok ? '<b class="ok">전부 설치됨</b>' : '<b class="err">' + st.missing_groups.length + '그룹 미설치</b>';

  var okEnv = e.python && e.python.ok && e.pip && e.pip.ok && e.disk && e.disk.ok;
  var steps = [['환경', okEnv ? 'ok' : (e.python ? 'bad' : '')], ['구성', ''],
               ['설치', st.all_ok ? 'ok' : (need.length ? '' : 'ok')], ['검증', S.setupVerified ? 'ok' : '']];
  var html = '<ol class="wz-steps">' + steps.map(function (x, i) {
    return '<li class="' + x[1] + '"><i>' + (i + 1) + '</i>' + x[0] + '</li>';
  }).join('') + '</ol>';

  /* ① 환경 */
  var g = e.gpu || {};
  var row = function (k, v, ok) { return '<dt>' + k + '</dt><dd>' + (ok === true ? '<span class="st-ok">✓</span> ' : ok === false ? '<span class="st-part">!</span> ' : '') + v + '</dd>'; };
  html += '<div class="wz-sec"><h3>① 환경'
    + '<span class="right"><button class="btn btn-sm" id="setup-recheck">다시 확인</button></span></h3>'
    + (e.python ? '<dl class="kv">'
      + row('파이썬', esc(e.python.version) + ' · ' + esc(e.python.note) + '<br><span class="dim" style="font-family:var(--font-mono);font-size:12px">' + esc(e.python.exe) + '</span>', e.python.ok)
      + row('pip', e.pip.version ? esc(e.pip.version) : '없음 (설치 시 자동)', e.pip.ok)
      + row('GPU', g.present ? esc(g.name) + ' · 드라이버 ' + esc(g.driver) + (g.vram_gb ? ' · ' + g.vram_gb + ' GB' : '') + '<br>' + esc(g.note) : esc(g.note || '확인 안 됨'), g.present ? true : null)
      + row('디스크 여유', e.disk.free_gb + ' GB · ' + esc(e.disk.note), e.disk.ok)
      + row('인터넷 (PyPI)', e.internet ? '연결됨' : '연결 안 됨', e.internet)
      + '</dl>' : '<p class="tbl-note">확인 중…</p>') + '</div>';

  /* ② 구성 */
  html += '<div class="wz-sec"><h3>② 구성</h3><div class="prof">'
    + st.profiles.map(function (p) {
      var ids = p.groups.map(function (id) { return gById[id] ? gById[id].label : id; });
      return '<label class="' + (p.id === pick.profile ? 'on' : '') + '"><input type="radio" name="prof" value="' + p.id + '"' + (p.id === pick.profile ? ' checked' : '') + '>'
        + '<b>' + esc(p.label) + '</b><span>' + esc(p.why) + '</span><span>' + esc(ids.join(' · ')) + '</span></label>';
    }).join('') + '</div>'
    + '<div class="wz-var"><b>torch 빌드</b><select id="setup-variant">'
    + st.variants.map(function (v) { return '<option value="' + v + '"' + (v === pick.variant ? ' selected' : '') + '>' + v + (v === (g.variant || 'cpu') ? ' (감지됨)' : '') + '</option>'; }).join('')
    + '</select><span class="dim" style="font-size:12.5px">cu124 · cu121 = NVIDIA GPU · cpu = GPU 없음</span></div></div>';

  /* ③ 설치 */
  html += '<div class="wz-sec"><h3>③ 설치'
    + '<span class="right"><button class="btn btn-go" id="setup-all"' + (running || !need.length ? ' disabled' : '') + '>'
    + (need.length ? '선택 구성 설치 · ' + need.length + '그룹' : '설치 완료') + '</button></span></h3>'
    + '<table class="tbl left"><thead><tr><th>그룹</th><th>용도</th><th>패키지</th><th>상태</th><th></th></tr></thead><tbody>';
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
  html += '<div class="wz-sec"><h3>④ 검증'
    + '<span class="right"><button class="btn btn-go btn-sm" id="setup-verify"' + (running ? ' disabled' : '') + '>검증 실행</button></span></h3>'
    + '<div id="setup-verify-out">' + (S.setupVerify ? verifyTable(S.setupVerify) : '') + '</div></div>';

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
  return '<table class="tbl left"><thead><tr><th>모듈</th><th>결과</th><th>버전</th><th>비고</th></tr></thead><tbody>'
    + keys.map(function (k) {
      var x = r[k];
      return '<tr><td class="path">' + esc(k) + '</td><td>' + (x.ok ? '<span class="st-ok">✓</span>' : '<span class="st-part">실패</span>') + '</td>'
        + '<td class="num">' + esc(x.version || '—') + '</td>'
        + '<td class="dim">' + (x.ok ? (k === 'torch' ? (x.cuda ? 'CUDA · ' + esc(x.device) : 'CPU') : (x.sec != null ? x.sec + 's' : '')) : esc(x.error || '')) + '</td></tr>';
    }).join('') + '</tbody></table>';
}
/* 묶음을 순서대로 — 서버는 한 번에 하나만 돌린다 */
function installQueue(ids) {
  if (!ids.length) return;
  var names = ids.map(function (id) { return (S.setup.groups.filter(function (g) { return g.id === id; })[0] || {}).label || id; });
  NURI.ask({ title: '설치 · ' + names.join(' · '),
             lines: ['torch 빌드: ' + S.setupPick.variant, '그룹당 수 분'],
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
/* ── 현장 › 스컴 (수면 집적) ────────────────────────────────────────
 * AI 가 녹조라 한 화소 중 **수면에 떠서 뭉친 것**만 골라 보여준다.
 * 기준은 greenalgae/scum/detect.py:find — RedEdge/Green ≥ 0.15.
 * 「녹조가 몇 ha 냐」와 「그중 몇 ha 가 떠 있냐」는 출동 판단이 다르다. */
function renderScum() {
  var st = S.st, sc = st && st.scum, box = $('scum-body');
  if (!box) return;
  $('scum-sub').textContent = st ? ymd(st.date) + ' 기준' : '';
  if (!sc) {
    box.innerHTML = '<div class="empty"><b>이 날은 재지 않았습니다</b>'
      + '규칙식(NDCI) 굽기가 있어야 RedEdge 를 되살릴 수 있습니다 — 산출 › 촬영일에서 다시 구우십시오.</div>';
    return;
  }
  var on = S.scumOn !== 'off';
  var d = esc(st.date), t = (sc.t == null ? 0.15 : sc.t);
  /* 지도·경보와 **같은 목록**을 쓴다 — 묶은 뒤 기준이라야 번호가 맞는다
     (greenalgae/service/index/clusters.py). 겹침 40 % 이상이면 스컴 구역 */
  var hots = ((blk() || {}).clusters || (blk() || {}).hotspots) || [];
  var nHot = hots.length, nScum = hots.filter(function (h) { return h.is_scum; }).length;

  var html = '<ul class="trio" style="margin:6px 0 14px">'
    + '<li><span class="lbl">수면 집적</span><span class="val num">' + ha(sc.ha) + '<small>ha</small></span></li>'
    + '<li><span class="lbl">AI 녹조</span><span class="val num">' + ha(sc.algae_ha) + '<small>ha</small></span></li>'
    + '<li><span class="lbl">녹조 중 비율</span><span class="val num">' + (+sc.share).toFixed(1) + '<small>%</small></span></li>'
    + '<li><span class="lbl">스컴 구역</span><span class="val num">' + nScum + '<small>/ ' + nHot + '곳</small></span></li>'
    + '</ul>';

  /* 그림 — 등급 그림과 스컴 그림은 **같은 격자·같은 경계**로 구워져 그대로 포갠다 */
  html += '<div class="scum-fig">'
    + '<img alt="AI 녹조 등급" src="api/overlay?date=' + d + '&method=ai&shore=0">'
    + (on && sc.png ? '<img class="ov" alt="수면 집적" src="api/overlay?kind=scum&date=' + d + '">' : '')
    + '</div>'
    + '<p class="tbl-note">※ 밑그림은 AI 판정 등급(파랑 옅음 → 빨강 심각) · 보라가 수면 집적입니다. '
    + '기준 <code>RedEdge / Green ≥ ' + t + '</code> — 사람 라벨 4일치 32만 화소에서 잡았습니다 '
    + '(스컴은 보통 녹조보다 RedEdge 3.4배 · NIR 5.7배인데 가시광은 1.2~1.6배만 오릅니다).</p>';

  /* 촬영일 표 — 어느 날이 떠 있었나 */
  var rows = ((S.series && S.series.series) || []).slice().reverse()
    .filter(function (r) { return r.scum; });
  if (rows.length) {
    var mx = Math.max.apply(null, rows.map(function (r) { return r.scum.ha || 0; })) || 1;
    html += '<h3 class="plan-h">촬영일별</h3><div class="tblwrap"><table class="tbl"><thead><tr>'
      + '<th scope="col">촬영일</th><th scope="col">AI 녹조</th><th scope="col">수면 집적</th>'
      + '<th scope="col">비율</th><th scope="col"></th></tr></thead><tbody>'
      + rows.map(function (r) {
        var v = r.scum;
        return '<tr' + (r.date === st.date ? ' class="on"' : '') + '>'
          + '<th scope="row" class="lbl" style="text-align:left">' + ymd(r.date) + '</th>'
          + '<td class="num">' + ha(v.algae_ha) + ' ha</td>'
          + '<td class="num"><b>' + ha(v.ha) + ' ha</b></td>'
          + '<td class="num">' + (+v.share).toFixed(1) + ' %</td>'
          + '<td><span class="bar"><i style="width:' + Math.round(100 * (v.ha || 0) / mx)
          + '%;background:var(--scum,#E83E8C)"></i></span></td></tr>';
      }).join('') + '</tbody></table></div>';
  }
  if (nHot) {
    html += '<h3 class="plan-h">이 날 대응 대상 ' + nHot + '곳 중 스컴 ' + nScum + '곳</h3>'
      + '<div class="tblwrap"><table class="tbl"><thead><tr><th scope="col">번호</th>'
      + '<th scope="col">면적</th><th scope="col">수면 집적</th><th scope="col">겹침</th>'
      + '<th scope="col">구역</th></tr></thead><tbody>'
      + hots.slice().sort(function (x, y) { return (x.priority || 99) - (y.priority || 99); })
        .map(function (h) {
          var n = h.n_zone || 1;
          return '<tr><th scope="row" class="lbl" style="text-align:left">'
            + '<i class="hotnum ' + (h.is_scum ? 'scum' : 'severe') + '">' + (h.priority || '·') + '</i>'
            + '</th>'
            + '<td class="num">' + ha(h.ha) + ' ha</td>'
            + '<td class="num">' + ha(h.scum_ha || 0) + ' ha</td>'
            + '<td class="num">' + Math.round((h.scum_share || 0) * 100) + ' %</td>'
            + '<td class="dim">' + (n > 1 ? n + '곳 묶음 · ' : '') + esc((h.members || [h.id]).join(', '))
            + '</td></tr>';
        }).join('') + '</tbody></table></div>'
      + '<p class="tbl-note">※ 번호는 <b>현황 지도·경보와 같은 번호</b>입니다. '
      + '구역 면적의 <b>40 %</b> 이상이 수면 집적이면 스컴 구역(보라)입니다. '
      + '뜬 것은 걷어내고 풀린 것은 지켜보므로 같은 ha 라도 대응이 다르고, '
      + '그래서 <b>스컴과 스컴 아닌 구역은 한 덩이로 묶지 않습니다.</b></p>';
  }
  box.innerHTML = html;
}

function wireScum() {
  var seg = $('scum-seg');
  if (!seg || seg.dataset.on) return;
  seg.dataset.on = '1';
  Array.prototype.forEach.call(seg.children, function (b) {
    on(b, 'click', function () {
      Array.prototype.forEach.call(seg.children, function (x) { x.classList.remove('on'); });
      b.classList.add('on');
      S.scumOn = b.dataset.v;
      renderScum();
    });
  });
}

/* ── 산출 › 원본 넣기 ───────────────────────────────────────────────
 * 폴더 이름이 곧 밴드 식별자라, 하나라도 다르면 그 촬영일이 파이프라인에 **안 보인다**.
 * 「왜 목록에 없지」로 헤매게 되는데 원인은 폴더 이름 한 글자다 (web/api/rawcheck.py). */
function rawShow(r) {
  var box = $('raw-out');
  if (!box) return;
  if (r.error) { box.innerHTML = '<div class="empty"><b>' + esc(r.error) + '</b></div>'; return; }
  if (r.made) {                                   // 폴더 만들기 결과
    box.innerHTML = '<p class="tbl-note">' + esc(r.dir) + '<br>'
      + (r.made.length ? '새로 만든 폴더 <b>' + r.made.map(esc).join(' · ') + '</b><br>' : '')
      + esc(r.note) + (r.opened ? ' (탐색기를 열었습니다)' : '') + '</p>';
    return;
  }
  var rows = Object.keys(r.bands || {}).map(function (b) {
    return '<tr><th scope="row" class="lbl" style="text-align:left">' + esc(b) + '</th>'
      + '<td class="num">' + r.bands[b] + ' 장</td>'
      + '<td>' + (r.bands[b] ? '' : '<span class="tag warn">없음</span>') + '</td></tr>';
  }).join('');
  box.innerHTML = '<div class="tblwrap"><table class="tbl"><thead><tr>'
    + '<th scope="col">밴드</th><th scope="col">장수</th><th scope="col"></th>'
    + '</tr></thead><tbody>' + rows + '</tbody></table></div>'
    + '<p class="tbl-note">비행 중간 고도 <b>' + (r.alt_mid == null ? '—' : r.alt_mid + ' m') + '</b> '
    + '<span class="dim">— 첫 몇 장은 이륙 전 지상 보정판(18 m)이라 중간을 봅니다</span></p>'
    + (r.others && r.others.length
        ? '<p class="tbl-note">이름이 다른 폴더: ' + r.others.map(function (o) {
            return '<b>' + esc(o.name) + '</b>(' + o.n + '장)'
              + (o.means ? ' → 「' + esc(o.means) + '」 로 바꾸십시오' : ''); }).join(' · ') + '</p>'
        : '')
    + (r.ok ? '<p class="tbl-note"><b>쓸 수 있습니다</b> · 프레임 ' + r.frames + '장</p>'
            : '<div class="empty"><b>손볼 것 ' + r.problems.length + '가지</b>'
              + r.problems.map(esc).join('<br>') + '</div>');
}

function wireRaw() {
  var p = $('raw-prep');
  if (!p || p.dataset.on) return;
  p.dataset.on = '1';
  var val = function () { return ($('raw-date').value || '').trim(); };
  on(p, 'click', function () {
    post('api/raw/prepare', { date: val() }).then(rawShow).catch(function () {
      rawShow({ error: '실패' }); });
  });
  on($('raw-chk'), 'click', function () {
    get('api/raw/check?date=' + encodeURIComponent(val())).then(rawShow).catch(function () {
      rawShow({ error: '실패' }); });
  });
}

PAGES.scum.enter = function () { wireScum(); renderScum(); };
PAGES.hist.enter = function () { setTimeout(renderTrend, 30); };
PAGES.dates.enter = function () { loadPipeline().then(renderPipelinePage); wireRaw(); };
PAGES.dates.leave = function () { clearTimeout(_pipeTimer); };
PAGES.joblog.enter = PAGES.dates.enter;
PAGES.joblog.leave = PAGES.dates.leave;
PAGES.methods.enter = function () {
  Promise.all([loadSettings(), S.models ? Promise.resolve() : loadModels().catch(function () {})]).then(renderMethods);
};
PAGES.compare.enter = function () { loadCompare().then(renderCompare); };
PAGES.models.enter = function () { (S.models ? Promise.resolve(S.models) : loadModels()).then(renderModels); };
PAGES.rules.enter = function () { loadSettings().then(renderRules); };
PAGES.paths.enter = function () { loadSettings().then(renderPaths); };
PAGES.regions.enter = function () { loadRegions().then(renderRegions); };
PAGES.sites.enter = function () {
  loadSites().then(renderSitesCfg);
  wirePlan(); renderPlan(); loadPlan().then(renderPlan);   /* 재는 데 몇 초 걸린다 */
};
PAGES.crew.enter = function () { loadOps().then(renderCrewCfg); };
PAGES.audit.enter = function () { renderAudit(); on($('audit-refresh'), 'click', renderAudit); };
['g-start', 'g-field', 'g-make', 'g-model', 'g-setup', 'g-trouble'].forEach(function (id) {
  PAGES[id].enter = function () { renderGuide(id); };
});
PAGES.wizard.enter = function () { $('setup-banner').hidden = true; loadSetup().then(renderSetup); };
PAGES.wizard.leave = function () { clearTimeout(_setupTimer); };
PAGES.label.enter = appEnter('LABEL', 'label');   PAGES.label.leave = appLeave('LABEL');
PAGES.train.enter = appEnter('TRAIN', 'train');   PAGES.train.leave = appLeave('TRAIN');
if (PAGES.viewer) { PAGES.viewer.enter = appEnter('VIEWER', 'viewer'); PAGES.viewer.leave = appLeave('VIEWER'); }
