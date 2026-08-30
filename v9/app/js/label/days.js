/* 녹조누리 한 판 안의 라벨링 — days.js (v8/learn/web/days.js 를 옮긴 것)
   전역 없음. app.js 가 L.$·L.S·L.STAGE·L.openDate·L.boot 를 준다. */
(function () {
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
var L = window.LABEL._;                 /* app.js 와 나누는 것 — $·S·STAGE·openDate·boot */
function $(s) { return L.root.querySelector(s); }   /* 판 뿌리 안에서만 찾는다 */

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
                done: 0, ai: 0, aiWait: 0, algae: 0, algae_tag: '?', root: null,
                preJob: 'idle', aiJob: 'idle' };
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
    x.aiWait = d.ai_wait || 0;
    x.root = d.root;
    x.last = d.last || null;              /* 마지막 라벨 작성자 · 시각 */
    x.labelers = d.labelers || [];        /* [이름, 수] */
    if (d.algae != null) { x.algae = d.algae; x.algae_tag = d.algae_tag; }
  });
  var rows = Object.keys(by).map(function (k) { return by[k]; });
  /* 촬영일 순(오래된 것부터). 칸이 이미 단계를 갈라 주므로 여기서 또 완료를 뒤로
     밀 필요가 없다 — 칠하는 사람은 날짜 순서로 훑는 것이 편하다. */
  rows.sort(function (a, b) { return a.date < b.date ? -1 : a.date > b.date ? 1 : 0; });
  return rows;
}

/* ── 칸반 — 열이 곧 단계다 ──────────────────────────────────────
 *
 *     원본 · 대기        전처리 전 (captures 없음)
 *     라벨링 진행        전처리됨 · 진행 중
 *     완료               done ≥ captures
 *
 * 열 머리에 몇 일·몇 캡처가 있는지, 카드에는 다음 할 일 하나. */
var STAGE_NAME = { raw: '원본 · 대기', pre: '전처리됨', hand: '진행 중', done: '완료' };
var COL_OF = { raw: 'raw', pre: 'run', hand: 'run', done: 'done' };

/* 카드 — 세 줄. 날짜와 단추 / 라벨 몇 / 몇 · 녹조 / 막대.
   앞서 캡처·라벨·원본·AI·생애주기 낱말·배지·%·녹조 등급까지 다 실었더니 카드가
   글자 더미였다. 열이 이미 단계를 말하니 배지·낱말은 빼고, 원본 장수·AI 장수는
   「⋯」 뒤로 보낸다. 남는 것은 지금 결정에 필요한 셋 — 얼마나 했나, 녹조가 있나,
   무엇을 누르나. */
function cardHTML(r) {
  var st = dayStage(r), act = nextAction(r);
  var pct = r.captures ? Math.round(100 * r.done / r.captures) : 0;
  var busy = act.busy;
  var job = r.preJob === 'running' ? r.preMsg : r.aiJob === 'running' ? r.aiMsg : '';

  var meta = r.captures
    ? '<span>라벨 <b>' + r.done + '</b> / ' + r.captures + '</span>'
    : '<span>원본 <b>' + (r.raw_captures || 0) + '</b>장 · 전처리 전</span>';
  /* AI 가 깔았나 · 사람 손이 얼마나 남았나 — 다음 할 일이 한눈에 보여야 한다.
     「의심」(label_suspects.csv)은 뺐다. 라벨을 새로 칠하는 지금은 쓰지 않는다. */
  if (r.ai) {
    meta += '<em class="aidone" title="AI 사전 라벨 ' + r.ai + '장">AI 사전 ' + r.ai + '</em>';
    if (r.aiWait) meta += '<em class="aiwait" title="AI 는 깔았고 사람 검토가 남은 캡처">검토 대기 ' + r.aiWait + '</em>';
  }
  if (r.last && r.last.by) meta += '<span class="who" title="' + esc(r.last.at || '') + '">' + esc(r.last.by) + '</span>';

  return '<div class="kc st-' + st + (busy ? ' busy' : '') + '" data-d="' + esc(r.date) + '">'
    + '<div class="kc-h">'
    + '<input type="checkbox" data-sel="' + esc(r.date) + '"' + (DAYS.sel[r.date] ? ' checked' : '') + '>'
    + '<span class="date">' + esc(r.date) + '</span>'
    + '<span class="grow"></span>'
    + '<button class="btn btn-sm' + (act.go ? ' btn-go' : '') + '"'
    + (busy ? ' disabled' : ' data-act="' + act.act + '" data-d="' + esc(r.date) + '"')
    + '>' + esc(act.label) + '</button>'
    + '<button class="day-more" data-more="' + esc(r.date) + '" title="다른 작업">⋯</button>'
    + '</div>'
    + '<div class="kc-m">' + meta
    + '<span class="algae ' + L.algaeCls(r.algae) + '" title="녹조 면적 비율 · ' + esc(r.algae_tag) + '"><i></i>녹조 <b>'
    + (r.algae == null ? '?' : r.algae.toFixed(1) + '%') + '</b></span>'
    + (r.captures ? '<span class="pct">' + pct + '%</span>' : '')
    + '</div>'
    + (r.captures ? '<div class="bar"><i style="width:' + pct + '%"></i></div>' : '')
    + (job ? '<div class="job">' + esc(job) + '</div>' : '')
    + '</div>';
}

function renderDays() {
  var box = $('#dayList');
  if (!box) return;

  $('#nDays').textContent = DAYS.rows.length ? DAYS.rows.length + '일' : '';
  $('#pickEmpty').classList.toggle('hidden', !!DAYS.rows.length);
  box.classList.toggle('hidden', !DAYS.rows.length);
  if (!DAYS.rows.length) {
    $('#pickEmpty').textContent = '전처리 자료·원본 촬영일 폴더 없음 · 아래 [파일]에서 원본 폴더 지정';
    return;
  }

  var cols = { raw: [], run: [], done: [] };
  var agg = { raw: { n: 0, cap: 0, done: 0, raw: 0 }, run: { n: 0, cap: 0, done: 0, raw: 0 }, done: { n: 0, cap: 0, done: 0, raw: 0 } };
  DAYS.rows.forEach(function (r) {
    var c = COL_OF[dayStage(r)];
    cols[c].push(r);
    var a = agg[c]; a.n++; a.cap += r.captures || 0; a.done += r.done || 0; a.raw += r.raw_captures || 0;
  });
  var nRawDirs = DAYS.rows.filter(function (r) { return r.raw_captures; }).length;

  Object.keys(cols).forEach(function (c) {
    var col = box.querySelector('.kcol[data-col="' + c + '"]'); if (!col) return;
    var a = agg[c];
    col.querySelector('.cnt').textContent = a.n;
    col.querySelector('.kcol-s').textContent =
      c === 'raw' ? (a.n ? '원본 ' + a.raw + '장 · 전처리 필요' : '')
    : a.n ? a.cap + '캡처 · 라벨 ' + a.done : '';
    col.querySelector('.kcol-b').innerHTML = cols[c].length ? cols[c].map(cardHTML).join('')
      : '<div class="kcol-empty">' + (
          c === 'raw' ? (nRawDirs ? '원본 폴더의 촬영일 ' + nRawDirs + '개 모두 전처리 완료<br><span class="dim">새 촬영일 폴더를 넣으면 여기에 표시</span>'
                                  : '원본 폴더에 촬영일 없음')
        : c === 'run' ? '진행 중인 촬영일 없음'
        : '완료된 촬영일 없음') + '</div>';
  });

  bindDays(box);
  syncBulk();
}

function bindDays(box) {
  Array.prototype.forEach.call(box.querySelectorAll('[data-act]'), function (b) {
    on(b, 'click', function (e) {
      e.stopPropagation();
      var d = b.dataset.d;
      if (b.dataset.act === 'pre') startPreDay(d);
      else L.openDate(d);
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
  L.root.querySelectorAll('.day-menu').forEach(function (m) { m.remove(); });
  var r = DAYS.rows.filter(function (x) { return x.date === date; })[0];
  if (!r) return;
  var m = el('div', 'day-menu');
  var facts = [];
  if (r.raw_captures) facts.push('원본 ' + r.raw_captures + '장');
  if (r.captures) facts.push('캡처 ' + r.captures + '장');
  if (r.ai) facts.push('AI 사전 ' + r.ai + '장');
  /* 서버는 한 번에 하나만 돌린다. 다른 날이 도는 중이면 눌러도 거절당하므로
     메뉴에서 아예 잠그고 어느 날이 도는지 적는다 — 눌러도 아무 일 없던 것이 이 때문이다. */
  var aiOn = DAYS.rows.filter(function (x) {
    return x.date !== date && (x.aiJob === 'running' || x.pendingAI);
  })[0];
  var preOn = DAYS.rows.filter(function (x) {
    return x.date !== date && (x.preJob === 'running' || x.pending);
  })[0];
  if (r.ai) facts.push(r.aiWait ? '검토 대기 ' + r.aiWait + '장' : '검토 완료');

  var items = [];
  if (r.raw_captures) {
    items.push(preOn ? [preOn.date + ' 전처리 중 — 잠김', null]
                     : ['다시 전처리', function () { startPreDay(date); }]);
  }
  if (r.captures) {
    items.push(aiOn ? [aiOn.date + ' AI 사전 라벨 중 — 잠김', null]
                    : ['AI 사전 라벨', function () { startAIDay(date); }]);
  }
  if (r.captures) items.push(['라벨링 열기', function () { L.openDate(date); }]);
  /* AI 자국만 걷어낸다 — 사람이 칠한 것은 남는다. 반경·모델을 바꿔 다시 깔 때 쓴다. */
  if (r.ai) {
    items.push(aiOn ? [aiOn.date + ' AI 사전 라벨 중 — 잠김', null]
                    : ['AI 사전 라벨 제거 (' + r.ai + '장)', function () { clearAIDay(date, r); }]);
  }
  if (r && r.labelers && r.labelers.length) {
    facts.push('라벨 ' + r.labelers.map(function (kv) { return kv[0] + ' ' + kv[1]; }).join(' · '));
  }
  m.innerHTML = (facts.length ? '<div class="day-menu-f">' + esc(facts.join(' · ')) + '</div>' : '')
    + items.map(function (it, i) {
      return '<button data-i="' + i + '"' + (it[1] ? '' : ' disabled class="off"') + '>'
        + esc(it[0]) + '</button>';
    }).join('');
  Array.prototype.forEach.call(m.querySelectorAll('button'), function (b) {
    on(b, 'click', function (e) {
      e.stopPropagation();
      var fn = items[+b.dataset.i][1];
      if (!fn) return;                       /* 잠긴 항목 — 닫지도 않는다 (왜 잠겼는지 읽게) */
      m.remove(); fn();
    });
  });
  anchor.parentNode.appendChild(m);
}
document.addEventListener('click', function () {
  if (!L.active || !L.root) return;          /* 이 판이 보일 때만 */
  L.root.querySelectorAll('.day-menu').forEach(function (m) { m.remove(); });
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
  var r = await post('api/label/preprocess/' + date, { stride: L.S.stride });
  if (r && r.state === 'busy') { NURI.notify(r.msg, { err: true }); L.boot(); return; }
  pollDays();
}

async function startAIDay(date) {
  /* 서버는 한 번에 하나만 돌린다 (webapp.py — 동시에 여럿이면 디스크·CPU 가 엉킨다).
     예전에는 눌러도 아무 일이 없는 것처럼 보였다 — busy 응답을 토스트 하나로만 알려서
     놓치기 쉬웠고, 카드도 그대로였다. 이제 눌리자마자 어느 날이 돌고 있는지 말하고,
     그 사이 다른 날의 [AI 사전 라벨] 은 눌리지 않게 한다. */
  var busyOn = DAYS.rows.filter(function (x) {
    return x.date !== date && (x.aiJob === 'running' || x.pendingAI);
  })[0];
  if (busyOn) {
    NURI.notify(busyOn.date + ' AI 사전 라벨이 진행 중입니다. 끝난 뒤 다시 눌러 주세요.',
                { err: true });
    return;
  }
  markPending([date], true);
  renderDays();
  var res = await post('api/label/ai/' + date, { model: L.S.aiModel || undefined, skip_done: true });
  if (res && res.state === 'busy') {
    markPending([date], true, false);       /* 낙관적으로 잠근 것을 되돌린다 */
    renderDays();
    NURI.notify(res.msg || '다른 작업이 진행 중입니다. 끝난 뒤 다시 시도하세요.', { err: true });
    L.boot();
    return;
  }
  pollDays();
}

async function clearAIDay(date, r) {
  var yes = await NURI.ask({
    title: 'AI 사전 라벨 제거',
    lines: [date + ' · AI 가 깐 ' + r.ai + '장',
            '사람이 칠한 것은 그대로 둡니다 — AI 자국만 걷어냅니다.',
            r.done ? '이미 저장한 라벨 ' + r.done + '장은 새 편집 상태로 다시 만듭니다.' : ''],
    ok: '제거', danger: true,
  });
  if (!yes) return;
  var res = await post('api/label/ai/' + date + '/clear', {});
  if (res && res.error) { NURI.notify(res.error, { err: true }); return; }
  if (res && res.state === 'busy') { NURI.notify(res.msg, { err: true }); return; }
  NURI.notify(res && res.msg ? res.msg : 'AI 사전 라벨 제거');
  L.boot();
}

/* ── 진행 지켜보기 — 한 번에 하나만 도니까 가볍게 ────────────────── */
async function pollDays() {
  clearTimeout(DAYS.timer);
  var live = false;
  await Promise.all(DAYS.rows.map(async function (r) {
    if (r.preJob === 'running' || r.pending) {
      var j = await fetch('api/label/job/' + r.date).then(function (x) { return x.json(); })
        .catch(function () { return null; });
      if (j) {
        r.preJob = j.state;
        /* 단계 이름 + 몇/몇. 「처리 중…」만 두면 멈춘 건지 도는 건지 모른다 */
        var nm = (L.STAGE || {})[j.stage] || '';
        r.preMsg = j.state === 'error' ? ('오류: ' + (j.error || j.msg || ''))
          : j.total ? (nm + '  ' + j.done + ' / ' + j.total
                       + '  (' + Math.round(100 * j.done / j.total) + '%)')
          : (nm ? nm + '…' : (j.msg || ''));
      }
    }
    if (r.aiJob === 'running' || r.pendingAI) {
      var a = await fetch('api/label/aijob/' + r.date).then(function (x) { return x.json(); })
        .catch(function () { return null; });
      if (a) {
        r.aiJob = a.state;
        r.aiMsg = a.total ? (a.done + ' / ' + a.total + ' · ' + (a.msg || '')) : (a.msg || '');
      }
    }
    if (r.preJob === 'running' || r.aiJob === 'running') live = true;
  }));
  renderDays();
  if (live && L.active) DAYS.timer = setTimeout(pollDays, 1200);
  else if (DAYS.wasLive) { DAYS.wasLive = false; L.boot(); }   /* 끝났으면 목록을 새로 읽는다 */
  DAYS.wasLive = live;
}

/* 방금 시작한 것은 아직 상태가 idle 일 수 있다 — 한 번은 물어보게 표시해 둔다 */
/* 눌린 즉시 카드를 잠근다 — 서버 답을 기다리는 사이에 또 눌리는 것을 막는다.
   서버가 「다른 것이 도는 중」이라고 하면 `on=false` 로 되돌린다. */
function markPending(dates, ai, on) {
  if (on === undefined) on = true;
  DAYS.rows.forEach(function (r) {
    if (dates.indexOf(r.date) < 0) return;
    if (ai) { r.pendingAI = on; r.aiJob = on ? 'running' : 'idle'; }
    else { r.pending = on; r.preJob = on ? 'running' : 'idle'; }
  });
}

/* ── 모델 고르기 ─────────────────────────────────────────────────── */
async function loadAIModels() {
  var sel = $('#aiModelPick');
  if (!sel) return;
  var j = await fetch('api/label/models').then(function (r) { return r.json(); })
    .catch(function () { return { models: [] }; });
  var ms = j.models || [];
  sel.innerHTML = ms.length
    ? ms.map(function (m) {
        return '<option value="' + esc(m.path) + '">' + esc(m.name)
          + (m.iou ? ' · IoU ' + m.iou.toFixed(3) : '')
          + (m.tau != null ? ' · τ ' + m.tau : '') + '</option>';
      }).join('')
    : '<option value="">모델 없음</option>';
  L.S.aiModel = ms.length ? ms[0].path : '';
  sel.onchange = function () { L.S.aiModel = sel.value; };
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

var FOLDER_SVG = '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" '
  + 'stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">'
  + '<path d="M3 6a2 2 0 0 1 2-2h4l2 2h8a2 2 0 0 1 2 2v10a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2z"/></svg>';

async function loadFolders() {
  var box = $('#folderList');
  if (!box) return;
  var fs = await fetch('api/label/folders').then(function (r) { return r.json(); })
    .catch(function () { return []; });
  box.innerHTML = (fs || []).map(function (f) {
    var m = /^(.*?)\s*\((.*)\)\s*$/.exec(f.name || '');      /* "원본 (드론 촬영)" → 이름 · 부제 */
    var title = m ? m[1] : f.name, sub = m ? m[2] : '';
    return '<div class="fol' + (f.exists ? '' : ' missing') + '">'
      + '<span class="fol-ico">' + FOLDER_SVG + '</span>'
      + '<div class="fol-a">'
      + '<div class="fol-t"><b>' + esc(title) + '</b>' + (sub ? '<em>' + esc(sub) + '</em>' : '') + '</div>'
      + '<div class="fol-note">' + esc(f.note) + '</div>'
      + '<div class="fol-path" title="' + esc(f.path) + '">' + esc(shortPath(f.path)) + '</div>'
      + '</div>'
      + '<span class="fol-gb">' + (f.gb != null ? f.gb + ' GB' : '') + '</span>'
      + '<button class="btn btn-sm" data-open="' + esc(f.path) + '"'
      + (f.exists ? '' : ' disabled') + '>열기</button>'
      + '</div>';
  }).join('');
  Array.prototype.forEach.call(box.querySelectorAll('[data-open]'), function (b) {
    on(b, 'click', async function () {
      var r = await post('api/label/reveal', { path: b.dataset.open });
      if (r && !r.ok) NURI.notify(r.error || '열 수 없음', { err: true });
    });
  });
}

/* ── 배선 ────────────────────────────────────────────────────────── */
function wireDays() {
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
      if (!ds.length) { NURI.notify('선택한 촬영일에 원본 없음', { err: true }); return; }
      NURI.ask({ title: '전처리 · ' + ds.length + '일',
                 lines: [ds.join(' · '), '간격 ' + L.S.stride + ' · 촬영일당 수 분'],
                 ok: '전처리 시작' }).then(function (yes) {
        if (!yes) return;
        /* 서버가 한 번에 하나만 돌린다 — 순서대로 넣고 진행을 지켜본다 */
        markPending(ds, false);
        renderDays();
        ds.reduce(function (p, d) {
          return p.then(function () { return post('api/label/preprocess/' + d, { stride: L.S.stride }); });
        }, Promise.resolve()).then(pollDays);
      });
    });
    on($('#bulkAI'), 'click', function () {
      var ds = pickedDays().filter(function (d) {
        var r = DAYS.rows.filter(function (x) { return x.date === d; })[0];
        return r && r.captures;
      });
      if (!ds.length) { NURI.notify('선택한 촬영일에 전처리 캡처 없음', { err: true }); return; }
      NURI.ask({ title: 'AI 사전 라벨 · ' + ds.length + '일',
                 lines: [ds.join(' · '), '모델 ' + (L.S.aiModel || '기본') + ' · 촬영일당 수 분'],
                 ok: 'AI 사전 라벨 시작' }).then(function (yes) {
        if (!yes) return;
        markPending(ds, true);
        renderDays();
        ds.reduce(function (p, d) {
          return p.then(function () {
            return post('api/label/ai/' + d, { model: L.S.aiModel || undefined, skip_done: true });
          });
        }, Promise.resolve()).then(pollDays);
      });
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

/* app.js 가 쓰는 것 */
Object.assign(L, { DAYS: DAYS, mergeDays: mergeDays, wireDays: wireDays, renderDays: renderDays,
                   pollDays: pollDays, loadAIModels: loadAIModels, loadFolders: loadFolders });
})();
