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
  { k: 'hand', n: '라벨링' },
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
  if (r.done >= r.captures) return { label: '열기', act: 'open' };
  if (r.done > 0) return { label: '이어서 작업', act: 'open', go: true };
  return { label: '라벨링 시작', act: 'open', go: true };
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
    return '<i class="' + (on ? 'on' : '') + '">' + s.n + '</i>';
  }).join('') + '</span>';
}

/* 색은 app.js 의 `algaeCls` 를 쓴다 — 등급 낱말(약함·보통·심함)을 정하는 눈금과
   같은 눈금이어야 한다. 예전에 여기서 10/5 로 따로 잘랐다가 「보통」이 빨강으로
   나왔다 — 색과 낱말이 다른 것을 말하면 둘 다 못 믿는다. */

/* ── 상태 타일 — 몇 일이 어느 단계에 있나. 누르면 표가 그 상태만 남는다 ── */
var STAGE_NAME = { raw: '원본 · 대기', pre: '전처리됨', hand: '진행 중', done: '완료' };

function renderTiles() {
  var box = $('#tiles'); if (!box) return;
  var agg = { raw: { n: 0, cap: 0, done: 0, raw: 0 }, pre: { n: 0, cap: 0, done: 0, raw: 0 },
              hand: { n: 0, cap: 0, done: 0, raw: 0 }, done: { n: 0, cap: 0, done: 0, raw: 0 } };
  DAYS.rows.forEach(function (r) {
    var a = agg[dayStage(r)]; a.n++; a.cap += r.captures || 0; a.done += r.done || 0; a.raw += r.raw_captures || 0;
  });
  Object.keys(agg).forEach(function (k) {
    var t = box.querySelector('.tile[data-f="' + k + '"]'); if (!t) return;
    var a = agg[k];
    t.querySelector('.v b').textContent = a.n;
    t.querySelector('.s').textContent =
      k === 'raw'  ? (a.n ? '원본 ' + a.raw + '장 · 전처리 필요' : '전처리 필요 없음')
    : k === 'pre'  ? (a.n ? a.cap + '캡처 · 라벨 전' : '—')
    : k === 'hand' ? (a.n ? a.cap + '캡처 · 라벨 ' + a.done : '—')
    :                (a.n ? a.cap + '캡처 · 라벨 ' + a.done : '—');
    t.classList.toggle('zero', !a.n);
  });
  Array.prototype.forEach.call(box.querySelectorAll('.tile'), function (t) {
    t.classList.toggle('on', t.dataset.f === DAYS.filter);
  });
}

/* ── 표 — 상태 띠 · 진행률 열 · 다음 할 일 하나 ─────────────────── */
function renderDays() {
  var box = $('#dayList');
  if (!box) return;
  var rows = DAYS.rows.filter(function (r) {
    return DAYS.filter === 'all' || dayStage(r) === DAYS.filter;
  });

  $('#nDays').textContent = DAYS.rows.length ? DAYS.rows.length + '일' : '';
  $('#pickEmpty').classList.toggle('hidden', !!DAYS.rows.length);
  if (!DAYS.rows.length) {
    $('#pickEmpty').textContent = '전처리 자료·원본 촬영일 폴더 없음 · 아래 [파일]에서 원본 폴더 지정';
    box.innerHTML = '';
    return;
  }

  var body = rows.map(function (r) {
    var st = dayStage(r), act = nextAction(r);
    var pct = r.captures ? Math.round(100 * r.done / r.captures) : 0;
    var busy = act.busy;
    var job = r.preJob === 'running' ? r.preMsg : r.aiJob === 'running' ? r.aiMsg : '';

    var bits = [];
    if (r.captures) bits.push('<b>' + r.captures + '</b>캡처');
    if (r.captures) bits.push('라벨 <b>' + r.done + '</b>');
    if (r.raw_captures) bits.push('원본 ' + r.raw_captures + '장');
    if (r.ai) bits.push('AI ' + r.ai);
    if (r.susLeft) bits.push('<em class="sus">의심 ' + r.susLeft + '</em>');

    return '<tr class="st-' + st + (busy ? ' busy' : '') + '" data-d="' + esc(r.date) + '">'
      + '<td class="sel"><input type="checkbox" data-sel="' + esc(r.date) + '"'
      + (DAYS.sel[r.date] ? ' checked' : '') + '></td>'
      + '<td class="band"></td>'
      + '<td><div class="date">' + esc(r.date) + '</div>' + pipeHTML(r) + '</td>'
      + '<td class="stx"><span class="stb st-' + st + '">' + STAGE_NAME[st] + '</span></td>'
      + '<td>'
      + (r.captures
          ? '<div class="pg"><div class="bar"><i style="width:' + pct + '%"></i></div>'
            + '<span class="pct">' + pct + '%</span></div>'
          : '<div class="pg"><div class="bar none"></div><span class="pct">—</span></div>')
      + (job ? '<div class="job">' + esc(job) + '</div>' : '')
      + '</td>'
      + '<td class="cnt">' + (bits.join(' · ') || '<span class="dim">전처리 전</span>') + '</td>'
      + '<td><span class="algae ' + algaeCls(r.algae) + '" title="촬영일의 녹조 면적 비율"><i></i>'
      + '<b>' + (r.algae == null ? '?' : r.algae.toFixed(1) + '%') + '</b>' + esc(r.algae_tag) + '</span></td>'
      + '<td class="act">'
      + '<button class="btn btn-sm' + (act.go ? ' btn-go' : '') + '"'
      + (busy ? ' disabled' : ' data-act="' + act.act + '" data-d="' + esc(r.date) + '"')
      + '>' + esc(act.label) + '</button>'
      + '<button class="day-more" data-more="' + esc(r.date) + '" title="다른 작업">⋯</button>'
      + '</td>'
      + '</tr>';
  }).join('');

  if (!rows.length) {
    body = '<tr class="none"><td colspan="8">' + esc(STAGE_NAME[DAYS.filter] || '') + ' 상태의 촬영일 없음</td></tr>';
  }

  box.innerHTML = '<table class="tb"><thead><tr>'
    + '<th class="sel"></th><th class="st"></th><th>촬영일</th><th>상태</th>'
    + '<th class="pgh">라벨 진행</th><th>캡처</th><th>녹조</th><th></th>'
    + '</tr></thead><tbody>' + body + '</tbody></table>';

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
  if (r.captures) items.push(['라벨링 열기', function () { openDate(date); }]);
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
        r.preMsg = j.state === 'error' ? ('오류: ' + (j.error || j.msg || ''))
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
  renderTiles(); renderDays();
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
    ? '경로 <code>' + esc((j.dir || '').split(/[\\\\/]/).slice(-2).join('/')) + '</code>'
    : '<b>runs/</b> 에 체크포인트 없음 · 학습 앱에서 먼저 생성';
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
      if (r && !r.ok) alert(r.error || '열 수 없음');
    });
  });
}

/* ── 배선 ────────────────────────────────────────────────────────── */
function wireDays() {
  var tl = $('#tiles');
  if (tl && !tl.dataset.wired) {
    tl.dataset.wired = '1';
    Array.prototype.forEach.call(tl.querySelectorAll('.tile'), function (t) {
      on(t, 'click', function () {
        var f = t.dataset.f;
        /* 켜진 타일을 다시 누르면 전체로 돌아간다 */
        DAYS.filter = (f !== 'all' && DAYS.filter === f) ? 'all' : f;
        renderTiles(); renderDays();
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
      if (!ds.length) { alert('선택한 촬영일에 원본 없음'); return; }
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
      if (!ds.length) { alert('선택한 촬영일에 전처리 캡처 없음'); return; }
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
