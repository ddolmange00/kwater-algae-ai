/* 촬영일 목록 — 랜딩의 본업.
 *
 * ## 왜 다시 짰나
 *
 * 예전에는 목록이 둘이었다 — 「라벨링 가능」(/api/dates) 과 「원본 촬영일」(/api/raw).
 * 그런데 두 응답에 **같은 날이 겹쳐 나온다** (20221013·20221011·20221021 이 양쪽에).
 * 그래서 한 촬영일이 화면에 두 번 뜨고, 그 날에 대해 아는 것이 두 카드로 갈렸다.
 *
 * 사람은 목록이 아니라 **촬영일**로 생각한다. 그리고 촬영일에는 생애주기가 있다:
 *
 *     원본 → 전처리 → AI 사전 라벨 → 사람이 칠함 → 완료
 *
 * 그래서 한 줄에 모으고, 그 줄에 **지금 할 일 하나**를 둔다. 나머지 동작은 「⋯」다.
 *
 * ## 자료를 어떻게 합치나
 *
 *     /api/raw    raw_captures · preprocessed · job(전처리 진행)
 *     /api/dates  captures · done(칠한 수) · ai(AI 사전 깐 수) · root
 *     /api/aijob  AI 사전 라벨 진행
 *
 * 날짜를 열쇠로 합친다. 어느 쪽에만 있는 날도 있다 — 원본을 지웠거나(전처리만 남음),
 * 아직 전처리를 안 했거나(원본만).
 */
'use strict';

var DAYS = { rows: [], filter: 'all', sel: {}, timer: null };

/* ── 생애주기 ────────────────────────────────────────────────────── */
var STAGES = [
  { k: 'raw',  n: '원본' },
  { k: 'pre',  n: '전처리' },
  { k: 'ai',   n: 'AI 사전' },
  { k: 'hand', n: '칠하기' },
];

function dayStage(r) {
  if (!r.captures) return 'raw';
  if (r.done >= r.captures && r.captures > 0) return 'done';
  if (r.done > 0) return 'hand';
  return 'pre';
}

/** 그 줄에서 **지금 할 일 하나**. 여러 개를 나란히 두면 무엇부터인지 안 보인다. */
function nextAction(r) {
  if (r.preJob === 'running') return { label: '전처리 중…', busy: true };
  if (r.aiJob === 'running') return { label: 'AI 사전 라벨 중…', busy: true };
  if (!r.captures) return { label: '전처리 시작', act: 'pre', go: true };
  if (r.done >= r.captures) return { label: '다시 보기', act: 'open' };
  if (r.done > 0) return { label: '이어서 칠하기', act: 'open', go: true };
  return { label: '칠하기 시작', act: 'open', go: true };
}

/* ── 합치기 ──────────────────────────────────────────────────────── */
function mergeDays(dates, raws) {
  var by = {};
  function slot(d) {
    if (!by[d]) {
      by[d] = { date: d, raw_captures: 0, preprocessed: 0, captures: 0,
                done: 0, ai: 0, algae: 0, algae_tag: '?', root: null,
                preJob: 'idle', aiJob: 'idle', sus: 0, susLeft: 0 };
    }
    return by[d];
  }
  (raws || []).forEach(function (r) {
    var x = slot(r.date);
    x.raw_captures = r.raw_captures || 0;
    x.preprocessed = r.preprocessed || 0;
    x.algae = r.algae; x.algae_tag = r.algae_tag;
    x.preJob = (r.job && r.job.state) || 'idle';
  });
  (dates || []).forEach(function (d) {
    var x = slot(d.date);
    x.captures = d.captures || 0;
    x.done = d.done || 0;
    x.ai = d.ai || 0;
    x.root = d.root;
    if (d.algae != null) { x.algae = d.algae; x.algae_tag = d.algae_tag; }
  });
  (S.susp || []).forEach(function (s) {
    var x = by[s.date]; if (!x) return;
    x.sus++; if (!s.fixed) x.susLeft++;
  });

  var rows = Object.keys(by).map(function (k) { return by[k]; });
  /* 할 일이 남은 날을 위로. 그 안에서는 녹조가 짙은 날부터 — 급한 것이 위다. */
  rows.sort(function (a, b) {
    var pa = dayStage(a) === 'done' ? 1 : 0, pb = dayStage(b) === 'done' ? 1 : 0;
    return pa - pb || (b.algae || 0) - (a.algae || 0) || (a.date < b.date ? 1 : -1);
  });
  return rows;
}

/* ── 그리기 ──────────────────────────────────────────────────────── */
function pipeHTML(r) {
  var st = dayStage(r);
  var reached = { raw: 1, pre: 2, ai: 2, hand: 3, done: 4 }[st] || 1;
  if (r.ai > 0 && reached < 3) reached = 3;
  return '<span class="pipe">' + STAGES.map(function (s, i) {
    var on = i < reached;
    return '<i class="' + (on ? 'on' : '') + '" title="' + s.n + '"></i>';
  }).join('') + '</span>';
}

/* 색은 app.js 의 `algaeCls` 를 쓴다 — 등급 낱말(약함·보통·심함)을 정하는 눈금과
   같은 눈금이어야 한다. 예전에 여기서 10/5 로 따로 잘랐다가 「보통」이 빨강으로
   나왔다 — 색과 낱말이 다른 것을 말하면 둘 다 못 믿는다. */

function renderDays() {
  var box = $('#dayList');
  if (!box) return;
  var rows = DAYS.rows.filter(function (r) {
    if (DAYS.filter === 'todo') return dayStage(r) !== 'done';
    if (DAYS.filter === 'done') return dayStage(r) === 'done';
    return true;
  });

  $('#nDays').textContent = DAYS.rows.length ? DAYS.rows.length + '일' : '';
  $('#pickEmpty').classList.toggle('hidden', !!DAYS.rows.length);
  if (!DAYS.rows.length) {
    $('#pickEmpty').textContent =
      '전처리된 자료도, 원본 촬영일 폴더도 없습니다. 아래 [원본 폴더]에서 폴더를 고르면 '
      + '여기서 바로 전처리할 수 있습니다.';
  }

  box.innerHTML = rows.map(function (r) {
    var st = dayStage(r), act = nextAction(r);
    var pct = r.captures ? Math.round(100 * r.done / r.captures) : 0;
    var busy = act.busy;
    var job = r.preJob === 'running' ? r.preMsg : r.aiJob === 'running' ? r.aiMsg : '';

    var bits = [];
    if (r.raw_captures) bits.push('원본 ' + r.raw_captures + '장');
    if (r.captures) bits.push('<b>' + r.captures + '</b>캡처');
    if (r.captures) bits.push('칠함 <b>' + r.done + '</b>');
    if (r.ai) bits.push('AI 사전 ' + r.ai);
    if (r.susLeft) bits.push('<em class="sus">의심 ' + r.susLeft + '</em>');

    return '<div class="day' + (busy ? ' busy' : '') + '" data-d="' + esc(r.date) + '">'
      + '<label class="day-pick"><input type="checkbox" data-sel="' + esc(r.date) + '"'
      + (DAYS.sel[r.date] ? ' checked' : '') + '></label>'
      + '<div class="day-id">'
      + '<div class="day-date">' + esc(r.date) + '</div>'
      + pipeHTML(r)
      + '</div>'
      + '<div class="day-mid">'
      + '<div class="day-bits">' + bits.join(' · ') + '</div>'
      + (r.captures
          ? '<div class="day-bar"><i style="width:' + pct + '%"></i></div>'
          : '<div class="day-bar empty"></div>')
      + (job ? '<div class="day-job">' + esc(job) + '</div>' : '')
      + '</div>'
      + '<span class="day-algae ' + algaeCls(r.algae) + '" title="촬영일의 녹조 면적 비율"><i></i>'
      + '<b>' + (r.algae == null ? '?' : r.algae.toFixed(1) + '%') + '</b>' + esc(r.algae_tag) + '</span>'
      + '<span class="day-st st-' + st + '">' + ({
          raw: '원본만', pre: '전처리됨', hand: '칠하는 중', done: '완료',
        }[st]) + '</span>'
      + '<div class="day-do">'
      + '<button class="btn btn-sm' + (act.go ? ' btn-go' : '') + '"'
      + (busy ? ' disabled' : ' data-act="' + act.act + '" data-d="' + esc(r.date) + '"')
      + '>' + esc(act.label) + '</button>'
      + '<button class="day-more" data-more="' + esc(r.date) + '" title="다른 작업">⋯</button>'
      + '</div>'
      + '</div>';
  }).join('');

  bindDays(box);
  syncBulk();
}

function bindDays(box) {
  Array.prototype.forEach.call(box.querySelectorAll('[data-act]'), function (b) {
    on(b, 'click', function (e) {
      e.stopPropagation();
      var d = b.dataset.d;
      if (b.dataset.act === 'pre') startPreDay(d);
      else openDate(d);
    });
  });
  Array.prototype.forEach.call(box.querySelectorAll('[data-sel]'), function (c) {
    on(c, 'change', function () { DAYS.sel[c.dataset.sel] = c.checked; syncBulk(); });
  });
  Array.prototype.forEach.call(box.querySelectorAll('[data-more]'), function (b) {
    on(b, 'click', function (e) { e.stopPropagation(); moreMenu(b, b.dataset.more); });
  });
}

/* ── 「⋯」 — 자주 안 쓰는 것들 ──────────────────────────────────── */
function moreMenu(anchor, date) {
  document.querySelectorAll('.day-menu').forEach(function (m) { m.remove(); });
  var r = DAYS.rows.filter(function (x) { return x.date === date; })[0];
  if (!r) return;
  var m = el('div', 'day-menu');
  var items = [];
  if (r.raw_captures) items.push(['다시 전처리', function () { startPreDay(date); }]);
  if (r.captures) items.push(['AI 사전 라벨', function () { startAIDay(date); }]);
  if (r.captures) items.push(['칠하기 열기', function () { openDate(date); }]);
  m.innerHTML = items.map(function (it, i) {
    return '<button data-i="' + i + '">' + esc(it[0]) + '</button>';
  }).join('');
  Array.prototype.forEach.call(m.children, function (b) {
    on(b, 'click', function (e) { e.stopPropagation(); m.remove(); items[+b.dataset.i][1](); });
  });
  anchor.parentNode.appendChild(m);
}
document.addEventListener('click', function () {
  document.querySelectorAll('.day-menu').forEach(function (m) { m.remove(); });
});

/* ── 일괄 ────────────────────────────────────────────────────────── */
function syncBulk() {
  var picked = Object.keys(DAYS.sel).filter(function (k) { return DAYS.sel[k]; });
  var bar = $('#bulkBar');
  if (!bar) return;
  bar.hidden = !picked.length;
  $('#bulkN').textContent = picked.length + '개 선택';
  $('#bulkPre').disabled = !picked.length;
  $('#bulkAI').disabled = !picked.length;
}

function pickedDays() {
  return Object.keys(DAYS.sel).filter(function (k) { return DAYS.sel[k]; });
}

/* ── 작업 시작 ───────────────────────────────────────────────────── */
async function startPreDay(date) {
  markPending([date], false);   /* 방금 시작한 것은 아직 idle 일 수 있다 */
  renderDays();
  var r = await post('/api/preprocess/' + date, { stride: S.stride });
  if (r && r.state === 'busy') { alert(r.msg); boot(); return; }
  pollDays();
}

async function startAIDay(date) {
  markPending([date], true);
  renderDays();
  var r = await post('/api/ai/' + date, { model: S.aiModel || undefined, skip_done: true });
  if (r && r.state === 'busy') { alert(r.msg); boot(); return; }
  pollDays();
}

/* ── 진행 지켜보기 — 한 번에 하나만 도니까 가볍게 ────────────────── */
async function pollDays() {
  clearTimeout(DAYS.timer);
  var live = false;
  await Promise.all(DAYS.rows.map(async function (r) {
    if (r.preJob === 'running' || r.pending) {
      var j = await fetch('/api/job/' + r.date).then(function (x) { return x.json(); })
        .catch(function () { return null; });
      if (j) {
        r.preJob = j.state;
        /* 단계 이름 + 몇/몇. 「처리 중…」만 두면 멈춘 건지 도는 건지 모른다 */
        var nm = STAGE[j.stage] || '';
        r.preMsg = j.state === 'error' ? ('오류 — ' + (j.error || j.msg || ''))
          : j.total ? (nm + '  ' + j.done + ' / ' + j.total
                       + '  (' + Math.round(100 * j.done / j.total) + '%)')
          : (nm ? nm + '…' : (j.msg || ''));
      }
    }
    if (r.aiJob === 'running' || r.pendingAI) {
      var a = await fetch('/api/aijob/' + r.date).then(function (x) { return x.json(); })
        .catch(function () { return null; });
      if (a) {
        r.aiJob = a.state;
        r.aiMsg = a.total ? (a.done + ' / ' + a.total + ' · ' + (a.msg || '')) : (a.msg || '');
      }
    }
    if (r.preJob === 'running' || r.aiJob === 'running') live = true;
  }));
  renderDays();
  if (live) DAYS.timer = setTimeout(pollDays, 1200);
  else if (DAYS.wasLive) { DAYS.wasLive = false; boot(); }   /* 끝났으면 목록을 새로 읽는다 */
  DAYS.wasLive = live;
}

/* 방금 시작한 것은 아직 상태가 idle 일 수 있다 — 한 번은 물어보게 표시해 둔다 */
function markPending(dates, ai) {
  DAYS.rows.forEach(function (r) {
    if (dates.indexOf(r.date) < 0) return;
    if (ai) { r.pendingAI = true; r.aiJob = 'running'; }
    else { r.pending = true; r.preJob = 'running'; }
  });
}

/* ── 모델 고르기 ─────────────────────────────────────────────────── */
async function loadAIModels() {
  var sel = $('#aiModelPick');
  if (!sel) return;
  var j = await fetch('/api/models').then(function (r) { return r.json(); })
    .catch(function () { return { models: [] }; });
  var ms = j.models || [];
  sel.innerHTML = ms.length
    ? ms.map(function (m) {
        return '<option value="' + esc(m.path) + '">' + esc(m.name)
          + (m.iou ? ' · IoU ' + m.iou.toFixed(3) : '')
          + (m.tau != null ? ' · τ ' + m.tau : '') + '</option>';
      }).join('')
    : '<option value="">모델 없음</option>';
  S.aiModel = ms.length ? ms[0].path : '';
  sel.onchange = function () { S.aiModel = sel.value; };
  $('#aiModelNote').innerHTML = ms.length
    ? '<code>' + esc((j.dir || '').split(/[\\\\/]/).slice(-2).join('/')) + '</code> 에서 찾았습니다'
    : '<b>runs/</b> 에 학습된 체크포인트가 없습니다 — 학습.bat 으로 먼저 만드십시오';
}

/* ── 파일 — 쌓이는 자리 ──────────────────────────────────────────
 * 경로만 적어 두면 그 폴더가 실제로 있는지, 얼마나 들었는지 알 수 없어서 결국
 * 탐색기를 따로 연다. 상태(있음·개수·용량)와 여는 단추를 같이 둔다.
 */
/* 경로는 **앞을** 줄인다. 세 폴더가 같은 뿌리를 공유하니 앞부분은 다 같고,
   구별되는 것은 늘 꼬리다. CSS 말줄임(ltr)은 반대로 꼬리를 지우고, rtl 로 뒤집으면
   한글이 섞인 경로는 글자 순서까지 흐트러진다. 전체 경로는 title 에 남긴다. */
function shortPath(p) {
  p = String(p || '');
  if (p.length <= 62) return p;
  var t = p.slice(-58), i = t.search(/[\\\/]/);   /* 폴더 경계에서 자른다 */
  return '… ' + (i >= 0 ? t.slice(i) : t);
}

async function loadFolders() {
  var box = $('#folderList');
  if (!box) return;
  var fs = await fetch('/api/folders').then(function (r) { return r.json(); })
    .catch(function () { return []; });
  box.innerHTML = (fs || []).map(function (f) {
    return '<div class="fol' + (f.exists ? '' : ' missing') + '">'
      + '<div class="fol-a">'
      + '<b>' + esc(f.name) + '</b>'
      + (f.gb != null ? '<span class="fol-gb">' + f.gb + ' GB</span>' : '')
      + '<div class="fol-note">' + esc(f.note) + '</div>'
      + '<div class="fol-path" title="' + esc(f.path) + '">' + esc(shortPath(f.path)) + '</div>'
      + '</div>'
      + '<button class="btn btn-sm" data-open="' + esc(f.path) + '"'
      + (f.exists ? '' : ' disabled') + '>열기</button>'
      + '</div>';
  }).join('');
  Array.prototype.forEach.call(box.querySelectorAll('[data-open]'), function (b) {
    on(b, 'click', async function () {
      var r = await post('/api/reveal', { path: b.dataset.open });
      if (r && !r.ok) alert(r.error || '열 수 없습니다');
    });
  });
}

/* ── 배선 ────────────────────────────────────────────────────────── */
function wireDays() {
  var f = $('#dayFilter');
  if (f && !f.dataset.wired) {
    f.dataset.wired = '1';
    Array.prototype.forEach.call(f.children, function (b) {
      on(b, 'click', function () {
        DAYS.filter = b.dataset.f;
        Array.prototype.forEach.call(f.children, function (x) {
          x.classList.toggle('on', x === b);
        });
        renderDays();
      });
    });
  }
  var all = $('#bulkAll');
  if (all && !all.dataset.wired) {
    all.dataset.wired = '1';
    on(all, 'change', function () {
      DAYS.rows.forEach(function (r) { DAYS.sel[r.date] = all.checked; });
      renderDays();
    });
    on($('#bulkPre'), 'click', function () {
      var ds = pickedDays().filter(function (d) {
        var r = DAYS.rows.filter(function (x) { return x.date === d; })[0];
        return r && r.raw_captures;
      });
      if (!ds.length) { alert('고른 날에 원본이 없습니다.'); return; }
      /* 서버가 한 번에 하나만 돌린다 — 순서대로 넣고 진행을 지켜본다 */
      markPending(ds, false);
      renderDays();
      ds.reduce(function (p, d) {
        return p.then(function () { return post('/api/preprocess/' + d, { stride: S.stride }); });
      }, Promise.resolve()).then(pollDays);
    });
    on($('#bulkAI'), 'click', function () {
      var ds = pickedDays().filter(function (d) {
        var r = DAYS.rows.filter(function (x) { return x.date === d; })[0];
        return r && r.captures;
      });
      if (!ds.length) { alert('고른 날에 전처리된 캡처가 없습니다.'); return; }
      markPending(ds, true);
      renderDays();
      ds.reduce(function (p, d) {
        return p.then(function () {
          return post('/api/ai/' + d, { model: S.aiModel || undefined, skip_done: true });
        });
      }, Promise.resolve()).then(pollDays);
    });
  }
}

/* app.js 가 안 갖고 있는 잔손 (app.js 는 $ 만 갖고 있다) */
function esc(t) {
  return String(t == null ? '' : t).replace(/[&<>"]/g, function (c) {
    return { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c];
  });
}
function post(u, body) {
  return fetch(u, {
    method: 'POST', headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(body || {}),
  }).then(function (r) { return r.json(); }).catch(function () { return null; });
}
function el(tag, cls) { var n = document.createElement(tag); if (cls) n.className = cls; return n; }
function on(n, ev, fn) { if (n) n.addEventListener(ev, fn); }
