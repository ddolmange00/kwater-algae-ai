/* 작업 표시 — 레일 맨 아래 고리 · 팝오버 · 끝났다는 토스트.
 *
 * 전처리·AI 사전 라벨·학습·산출은 전부 서버 안에서 돈다. 어느 화면을 보고 있든 계속
 * 돌지만, 보이지 않으면 사람은 「멈췄나」 하고 다시 누른다. 그래서 `/api/jobs` 하나를
 * 3초마다 읽어 레일 아래에 「N」과 고리를 띄우고, 끝나면 한 줄 토스트로 알린다.
 *
 * 화면 쪽은 기억을 두 가지만 갖는다 — 어느 작업을 「돌고 있다」고 봤는지(끝남 감지용),
 * 어느 끝난 작업을 사람이 지웠는지. 서버가 진실이고 화면은 그것을 그린다. */
'use strict';

var JOBS = { list: [], running: 0, seen: {}, dismissed: {}, timer: null, open: false, err: false,
             fold: localStorage.getItem('jobdock.fold') === '1',
             closed: false };   /* × 로 닫음 — 새 작업이 시작되면 저절로 다시 뜬다 */

var JOB_STATE = { running: '진행 중', done: '끝남', error: '실패', stopped: '중지', busy: '대기', idle: '' };

function pollJobs() {
  clearTimeout(JOBS.timer);
  get('api/jobs').then(function (r) {
    var list = r.jobs || [];
    list.forEach(function (j) {
      var prev = JOBS.seen[j.id];
      if (prev === 'running' && j.state !== 'running') jobFinished(j);
      /* 처음 보는 작업이 걸렸다 — 닫아 둔 진행 창을 다시 연다 (2026-08-31) */
      if (prev === undefined && (j.state === 'running' || j.state === 'busy')) JOBS.closed = false;
      JOBS.seen[j.id] = j.state;
    });
    JOBS.list = list; JOBS.running = r.running || 0; JOBS.err = false;
    renderJobsRail(); renderJobsPop(); renderDock(); renderSide();
    JOBS.timer = setTimeout(pollJobs, JOBS.running ? 2500 : 8000);
  }).catch(function () {
    JOBS.err = true;
    renderJobsRail();
    JOBS.timer = setTimeout(pollJobs, 6000);
  });
}

function visibleJobs() {
  return JOBS.list.filter(function (j) { return j.state !== 'idle' && !JOBS.dismissed[j.id]; });
}

/* ── 레일 고리 ───────────────────────────────────────────────────── */
function renderJobsRail() {
  var b = $('rail-jobs');
  var vis = visibleJobs();
  var run = vis.filter(function (j) { return j.state === 'running'; });
  var bad = vis.filter(function (j) { return j.state === 'error'; });
  b.hidden = !vis.length;
  if (!vis.length) return;
  var wait = vis.filter(function (j) { return j.state === 'busy'; });
  var first = run[0], pct = first && first.pct != null ? first.pct : null;
  var C = 2 * Math.PI * 12;
  b.classList.toggle('err', !run.length && !!bad.length);
  b.classList.toggle('on', JOBS.open);
  var ring = b.querySelector('.ring');
  ring.classList.toggle('spin', !!run.length && pct == null);
  var fg = ring.querySelector('.fg');
  fg.setAttribute('stroke-dasharray',
    run.length ? (pct == null ? C * 0.3 : C * pct / 100) + ' ' + C : C + ' ' + C);
  b.querySelector('.n').textContent = run.length ? run.length + (wait.length ? '+' + wait.length : '') : vis.length;
  b.querySelector('.lbl').textContent = run.length ? '진행' : bad.length ? '실패' : '끝남';
  b.title = run.length
    ? run.map(function (j) { return j.label + ' ' + (j.target || ''); }).join(' · ')
      + (wait.length ? ' · 대기 ' + wait.length : '')
    : '끝난 작업 ' + vis.length;
}

/* ── 작업 줄 ─────────────────────────────────────────────────────────
 * 팝오버와 오른쪽 아래 진행 창이 **같은 줄**을 그린다. 한쪽에만 「중단」이
 * 있거나 진행률이 다르면 사람은 어느 쪽이 맞는지 따지게 된다. 둘은 자리만
 * 다른 같은 창이다. */
function jobRowsHTML(vis) {
  if (!vis.length) return '<div class="jobs-none">작업 없음</div>';
  return vis.map(function (j) {
    var st = j.state === 'running' ? 'run' : j.state === 'error' ? 'err'
           : j.state === 'busy' ? 'wait' : 'ok';
    var pct = j.pct != null ? j.pct : null;
    return '<div class="job" data-j="' + esc(j.id) + '">'
      + '<span class="t">' + esc(j.label) + '<small>' + esc(j.target || '') + '</small></span>'
      + '<span class="st ' + st + '">' + (j.state === 'running' && pct != null ? pct.toFixed(0) + '%'
          : esc(JOB_STATE[j.state] || j.state)) + '</span>'
      + (j.msg ? '<span class="m" title="' + esc(j.msg) + '">' + esc(j.msg) + '</span>' : '')
      + (j.state === 'running'
          ? '<span class="bar' + (pct == null ? ' ind' : '') + '"><i style="width:' + (pct == null ? 30 : pct) + '%"></i></span>'
          : '')
      + '<span class="acts">'
      + (j.page ? '<button class="btn btn-sm" data-go="' + esc(j.page) + '" data-arg="' + esc(j.target || '') + '">보기</button>' : '')
      + (j.cancel ? '<button class="btn btn-sm' + (j.state === 'busy' ? '' : ' btn-danger') + '" data-cancel="' + esc(j.id) + '">'
          + (j.state === 'busy' ? '빼기' : '중단') + '</button>' : '')
      /* 대기 줄은 지울 수 없다 — 숨겨도 차례가 오면 돈다. 빼려면 「빼기」 */
      + (j.state !== 'running' && j.state !== 'busy'
          ? '<button class="btn btn-sm" data-dismiss="' + esc(j.id) + '">지우기</button>' : '')
      + '</span></div>';
  }).join('');
}

/* 줄 안의 단추 — 보기 · 중단 · 지우기. 팝오버든 진행 창이든 같게 붙인다. */
function wireJobActions(root) {
  Array.prototype.forEach.call(root.querySelectorAll('[data-go]'), function (b) {
    on(b, 'click', function () {
      JOBS.open = false; renderJobsPop(); renderJobsRail();
      var pg = b.dataset.go, arg = b.dataset.arg;
      /* 라벨링·뷰어는 그 날짜로, 나머지는 화면만 */
      setPage(pg, pg === 'label' && /^\d{8}$/.test(arg) ? arg : null);
    });
  });
  Array.prototype.forEach.call(root.querySelectorAll('[data-cancel]'), function (b) {
    on(b, 'click', function () {
      var j = JOBS.list.filter(function (x) { return x.id === b.dataset.cancel; })[0] || {};
      var wait = j.state === 'busy';
      NURI.ask({
        title: wait ? '대기열에서 빼기' : '작업 중단',
        lines: [(j.label || '작업') + ' ' + (j.target || ''),
                wait ? '아직 시작 안 함 · 다시 넣을 수 있음'
                     : j.kind === 'train' ? '저장된 epoch 유지 · 재개 불가' : '다시 시작 가능'],
        ok: wait ? '빼기' : '중단', danger: !wait,
      }).then(function (yes) {
        if (!yes) return;
        post('api/jobs/cancel', { id: b.dataset.cancel }).then(function (r) {
          if (r.error) showToast(r.error, null, true);
          pollJobs();
        });
      });
    });
  });
  Array.prototype.forEach.call(root.querySelectorAll('[data-dismiss]'), function (b) {
    on(b, 'click', function () {
      JOBS.dismissed[b.dataset.dismiss] = true;
      renderJobsPop(); renderJobsRail(); renderDock(); renderSide();
    });
  });
}

/* ── 팝오버 ──────────────────────────────────────────────────────── */
function renderJobsPop() {
  var pop = $('jobs-pop');
  pop.hidden = !JOBS.open;
  if (!JOBS.open) return;
  var vis = visibleJobs();
  pop.innerHTML = '<h4>작업 <span class="dim" style="font-weight:500;color:var(--ink-3)">'
    + (JOBS.running ? '진행 ' + JOBS.running : '진행 중 없음') + '</span>'
    + (JOBS.closed && vis.length ? '<button class="btn btn-sm" id="jobs-reopen">진행 창 열기</button>' : '')
    + '<button class="x" id="jobs-x" aria-label="닫기">×</button></h4>'
    + jobRowsHTML(vis);
  on($('jobs-x'), 'click', function () { JOBS.open = false; renderJobsPop(); renderJobsRail(); });
  if ($('jobs-reopen')) on($('jobs-reopen'), 'click', function () {
    JOBS.closed = false; JOBS.open = false;
    renderJobsPop(); renderJobsRail(); renderDock();
  });
  wireJobActions(pop);
}

/* ── 오른쪽 아래 진행 창 ─────────────────────────────────────────────
 * 레일 고리는 「몇 개」만 말한다. 레일 팝오버는 눌러야 열린다. 무엇이 얼마나
 * 됐는지가 **누르지 않아도** 보여야 사람이 「멈췄나」 하고 같은 것을 다시
 * 누르지 않는다. 그래서 팝오버와 같은 줄을 오른쪽 아래에 늘 띄운다 —
 * 작업이 생기면 저절로 뜨고, 다 지우면 저절로 사라진다. 접은 상태는 기억한다. */
function renderDock() {
  var box = $('jobdock');
  if (!box) return;
  var vis = visibleJobs();
  box.hidden = !vis.length || JOBS.closed;
  if (box.hidden) return;
  var run = vis.filter(function (j) { return j.state === 'running'; });
  var bad = vis.filter(function (j) { return j.state === 'error'; });
  var wait = vis.filter(function (j) { return j.state === 'busy'; });

  box.classList.toggle('fold', JOBS.fold);
  box.classList.toggle('err', !run.length && !!bad.length);
  box.classList.toggle('idle', !run.length);
  $('jobdock-t').textContent = (run.length
    ? '진행 중 ' + run.length + (bad.length ? ' · 실패 ' + bad.length : '')
    : bad.length ? '실패 ' + bad.length : '끝남 ' + vis.length)
    + (wait.length ? ' · 대기 ' + wait.length : '');
  $('jobdock-fold').textContent = JOBS.fold ? '▴' : '▾';

  $('jobdock-body').innerHTML =
    (wait.length > 1 ? '<div class="jobs-bulk"><button class="btn btn-sm" id="jobdock-clear">대기 ' + wait.length + '개 비우기</button></div>' : '')
    + jobRowsHTML(vis);
  wireJobActions($('jobdock-body'));
  if ($('jobdock-clear')) on($('jobdock-clear'), 'click', clearQueue);
}

/* 대기열 비우기 — 도는 것은 그대로 둔다 (반쯤 쓰인 산출을 남기지 않는다) */
function clearQueue() {
  NURI.ask({ title: '대기열 비우기', lines: ['대기 중인 산출 작업 전부 제거', '지금 도는 것은 그대로 끝까지'], ok: '비우기', danger: true })
    .then(function (yes) {
      if (!yes) return;
      post('api/queue/clear', {}).then(function (r) {
        if (r && r.error) showToast(r.error, null, true);
        pollJobs();
        if (typeof loadPipeline === 'function' && (S.tab === 'dates' || S.tab === 'joblog')) {
          loadPipeline().then(renderPipelinePage);
        }
      });
    });
}


/* ── 끝났을 때 ───────────────────────────────────────────────────── */
function jobFinished(j) {
  var ok = j.state === 'done';
  var what = j.label + (j.target ? ' ' + j.target : '');
  var act = null;
  if (ok && j.page === 'label' && /^\d{8}$/.test(j.target || '')) {
    act = { label: '라벨링 열기', fn: function () { setPage('label', j.target); } };
  } else if (ok && j.page === 'train') {
    act = { label: '모델 목록', fn: function () { setPage('models'); } };
  } else if (ok && j.page === 'dates') {
    act = { label: j.kind === 'index' || j.kind === 'scum' || j.kind === 'restore' ? '현황 보기' : '촬영일 보기',
            fn: function () { setPage(j.kind === 'index' || j.kind === 'scum' || j.kind === 'restore' ? 'now' : 'dates'); } };
  } else if (ok && j.page === 'mask') {
    act = { label: j.kind === 'scum_all' ? '현황 보기' : '물 마스킹',
            fn: function () { setPage(j.kind === 'scum_all' ? 'now' : 'mask'); } };
  } else if (ok && j.page === 'wizard') {
    act = { label: '설치 마법사', fn: function () { setPage('wizard'); } };
  } else if (!ok) {
    act = { label: j.page === 'wizard' ? '설치 마법사' : '로그 보기',
            fn: function () { setPage(j.page === 'dates' ? 'joblog' : (j.page || 'joblog')); } };
  }
  showToast(what + (ok ? ' 완료' : j.state === 'stopped' ? ' 중지됨' : ' 실패' + (j.msg ? ' · ' + j.msg : '')), act, !ok && j.state !== 'stopped');

  /* 산출물이 바뀌었으면 보고 있던 화면도 새로 읽는다 */
  if (['build', 'infer', 'index', 'scum', 'restore', 'scum_all', 'mask_reset'].indexOf(j.kind) >= 0) {
    reloadAfterJob();
    if (S.tab === 'dates' || S.tab === 'joblog') loadPipeline().then(renderPipelinePage);
  }
  if (['scum', 'restore', 'scum_all', 'mask_bake', 'mask_cut', 'mask_reset'].indexOf(j.kind) >= 0 && S.tab === 'mask') {
    loadMask().then(renderMask);
  }
  if (j.kind === 'train') {
    S.models = null;
    if (S.tab === 'models') loadModels().then(renderModels);
  }
  if (j.kind === 'pip') {
    if (S.tab === 'wizard') loadSetup().then(renderSetup);
    checkSetupBanner();
  }
}

var _toastT = null;
function showToast(text, act, err) {
  var t = $('toast-j');
  t.className = 'toast-j' + (err ? ' err' : '');
  t.innerHTML = '<span>' + esc(text) + '</span>' + (act ? '<button>' + esc(act.label) + '</button>' : '');
  if (act) on(t.querySelector('button'), 'click', function () { t.hidden = true; act.fn(); });
  t.hidden = false;
  clearTimeout(_toastT);
  _toastT = setTimeout(function () { t.hidden = true; }, err ? 14000 : 9000);
}

/* 후처리·색인이 끝나면 판정·색인이 바뀌어 있다 — 보고 있던 화면도 새로 읽어야 한다 */
function reloadAfterJob() {
  Promise.all([loadConfig(), loadSeries()])
    .then(function () { return loadDate(S.date || S.cfg.dates[0]); })
    .then(function () { fitted = false; render(); })
    .catch(function () { /* 색인이 아직 없으면 그대로 둔다 */ });
}

function initJobsUI() {
  on($('rail-jobs'), 'click', function (e) {
    e.stopPropagation();
    JOBS.open = !JOBS.open;
    renderJobsPop(); renderJobsRail();
  });
  on($('jobs-pop'), 'click', function (e) { e.stopPropagation(); });
  on($('jobdock-h'), 'click', function () {
    JOBS.fold = !JOBS.fold;
    localStorage.setItem('jobdock.fold', JOBS.fold ? '1' : '0');
    renderDock();
  });
  on($('jobdock-x'), 'click', function (e) {
    e.stopPropagation();                 /* 머리줄 클릭(접기)과 겹치지 않게 */
    JOBS.closed = true;
    renderDock(); renderJobsRail();
  });
  document.addEventListener('click', function () {
    if (JOBS.open) { JOBS.open = false; renderJobsPop(); renderJobsRail(); }
  });
  pollJobs();
}
