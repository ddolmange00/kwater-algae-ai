/* 녹조 학습 웹앱 — 화면. 서버는 trainapp.py.
   상태는 셋뿐이다: setup(고르기) · run(돌리는 중) · done(적용).
   앱을 닫았다 열어도 학습은 계속 돌고 있으므로, 뜨자마자 /api/status 를 물어
   돌고 있으면 곧바로 run 화면으로 간다. */
const $ = s => document.querySelector(s);

/* 캔버스는 var() 를 못 읽는다 — 그릴 때마다 계산된 토큰 값을 꺼내 쓴다.
   곡선 색이 범례(.chartkey .ln)와 갈리면 무엇이 무엇인지 못 읽는다. */
const tok = n => getComputedStyle(document.body).getPropertyValue(n).trim() || '#888';
const $$ = s => [...document.querySelectorAll(s)];
const api = (p, o) => fetch(p, o).then(r => r.json());
const fmt = (v, n = 4) => (v === null || v === undefined || isNaN(v)) ? '—' : (+v).toFixed(n);
const esc2 = t => String(t == null ? '' : t)
  .replace(/[&<>"]/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c]));
const pct = v => (v === null || v === undefined) ? '—' : (100 * v).toFixed(1) + '%';

const S = {
  screen: 'setup', root: null, dates: {}, roles: {}, preset: 'normal',
  presets: {}, logN: 0, timer: null, lastName: null, activeIou: null,
};

/* ══════════ 화면 전환 ══════════ */
function go(name) {
  S.screen = name;
  ['setup', 'run', 'done'].forEach(k => $('#' + k).classList.toggle('hidden', k !== name));
  const order = ['setup', 'run', 'done'], i = order.indexOf(name);
  $$('.steps li').forEach((li, k) => {
    li.classList.toggle('on', k === i);
    li.classList.toggle('past', k < i);
  });
  window.scrollTo(0, 0);
}

/* ══════════ ① 준비 ══════════ */
/* 지금 판정이 쓰는 모델 — 학습 화면의 비교문("지금 모델보다 +0.0142 좋습니다")이
   이것을 기준으로 삼는다. 없으면 비교문이 조용히 빠진다. */
async function loadActive() {
  try {
    const { runs } = await api('/api/runs');
    const cur = (runs || []).find(r => r.active);
    S.activeIou = cur ? cur.iou : null;
    if (cur) $('#activeName').textContent = cur.name;
  } catch (e) { /* 없으면 비교문만 안 뜬다 */ }
}

async function loadEnv() {
  const e = await api('/api/env');
  if (e.state === 'probing') return setTimeout(loadEnv, 700);
  $('#gpuName').textContent = e.name || 'CPU';
  $('#gpuSub').textContent = e.cuda
    ? '이 PC 의 GPU 로 학습합니다 — 서버가 필요 없습니다'
    : (e.note || 'GPU 없음');
  const f = [];
  if (e.vram_gb) f.push(['GPU 메모리', e.vram_gb + ' GB']);
  f.push(['연산', e.cuda ? (e.bf16 ? 'CUDA · bf16' : 'CUDA · fp16') : 'CPU']);
  if (e.torch) f.push(['torch', e.torch]);
  f.push(['자료 전송', '없음 — 이 PC 안에서만']);
  $('#envFacts').innerHTML = f.map(([k, v]) =>
    `<span class="g">${k} <b>${v}</b></span>`).join('');
  if (!e.cuda) $('#gpu').style.opacity = .7;
}

async function loadPresets() {
  const { presets } = await api('/api/presets');
  S.presets = presets;
  $('#presets').innerHTML = Object.entries(presets).map(([k, p]) => `
    <div class="pre${k === S.preset ? ' on' : ''}" data-k="${k}">
      <div class="t"><b>${p.label}</b><span>최대 ${p.epochs} 에폭</span></div>
      <div class="n">${p.note}</div>
    </div>`).join('');
  $$('.pre').forEach(el => el.onclick = () => {
    S.preset = el.dataset.k;
    $$('.pre').forEach(x => x.classList.toggle('on', x === el));
  });
}

async function loadDates() {
  const r = await api('/api/dates');
  S.dates = r.dates;
  if (!S.root || !r.roots.includes(S.root)) S.root = r.roots[0];
  $('#rootPick').innerHTML = r.roots.map(x =>
    `<button data-r="${x}" class="${x === S.root ? 'on' : ''}">${x}</button>`).join('');
  $$('#rootPick button').forEach(b => b.onclick = () => { S.root = b.dataset.r; S.roles = {}; loadDates(); });
  renderDates();
}

/* 기본 분할 — 중간발표와 같은 자리(val 20220920·20230910 / test 20220831·20230919).
   그 날짜가 없으면 녹조가 있는 날 중 최신 둘을 검증·시험으로 둔다. 녹조가 아예 없는
   날만 검증셋이 되면 IoU 가 뜻을 잃는다. */
function defaultRoles(ds) {
  const roles = {};
  ds.forEach(d => roles[d.date] = 'train');
  const want = { '20220920': 'val', '20230910': 'val', '20220831': 'test', '20230919': 'test' };
  let used = 0;
  ds.forEach(d => { if (want[d.date]) { roles[d.date] = want[d.date]; used++; } });
  if (used < 2) {
    const withAlgae = ds.filter(d => (d.algae ?? 0) > 3).slice(0, 2);
    if (withAlgae[0]) roles[withAlgae[0].date] = 'val';
    if (withAlgae[1]) roles[withAlgae[1].date] = 'test';
  }
  return roles;
}

function renderDates() {
  const ds = (S.dates[S.root] || []).filter(d => d.ready);
  const un = (S.dates[S.root] || []).filter(d => !d.ready);
  if (!Object.keys(S.roles).length) S.roles = defaultRoles(ds);
  const label = { train: '학습', val: '검증', test: '시험' };
  $('#dateList').innerHTML = ds.map(d => {
    const r = S.roles[d.date] || 'train';
    return `<div class="dcard" data-d="${d.date}" data-role="${r}">
      <span class="role">${label[r]}</span>
      <div class="d">${d.date.slice(0, 4)}.${d.date.slice(4, 6)}.${d.date.slice(6)}</div>
      <div class="m">${d.captures} 캡처
        ${d.algae !== null ? `<span class="algae">녹조 ${d.algae}% ${d.algae_tag}</span>` : ''}</div>
    </div>`;
  }).join('') + un.map(d => `<div class="dcard off">
      <div class="d">${d.date}</div><div class="m">라벨 없음 — 라벨링부터</div></div>`).join('');
  $$('#dateList .dcard[data-d]').forEach(el => el.onclick = () => {
    const nxt = { train: 'val', val: 'test', test: 'train' };
    S.roles[el.dataset.d] = nxt[S.roles[el.dataset.d] || 'train'];
    renderDates();
  });
  summarize(ds);
}

function summarize(ds) {
  const by = k => ds.filter(d => (S.roles[d.date] || 'train') === k);
  const [tr, va, te] = ['train', 'val', 'test'].map(by);
  const cap = a => a.reduce((s, d) => s + d.captures, 0);
  $('#splitSummary').innerHTML =
    `학습 <b>${tr.length}일 · ${cap(tr)}캡처</b>　검증 <b>${va.length}일 · ${cap(va)}캡처</b>` +
    `　시험 <b>${te.length}일 · ${cap(te)}캡처</b>`;

  /* ── 히어로 — 녹조누리의 「33.5℃ 체감(33.6℃)」 자리.
     그 자리에 무엇을 놓느냐가 화면의 첫 결정이다. 학습에서 사람이 먼저 알아야 할
     하나는 **모델이 볼 캡처가 몇 장인가** 다 — 라벨을 더 칠할지 말지가 여기서 갈린다. */
  const nTr = cap(tr), nVa = cap(va), nTe = cap(te);
  $('#heroBig').innerHTML = `${nTr}<small>캡처</small>`;
  $('#heroSide').innerHTML = nVa ? `검증(<b>${nVa}</b>)` : '';

  const labelled = ds.reduce((s, d) => s + (d.labeled || 0), 0);
  const total = ds.reduce((s, d) => s + d.captures, 0);
  const cmp = $('#heroCmp');
  if (!total) cmp.innerHTML = '<span class="dim">촬영일이 없습니다</span>';
  else if (labelled < total * 0.3)
    cmp.innerHTML = `칠한 것이 <b class="down">${labelled}장</b> 뿐입니다 — 라벨링을 더 하십시오`;
  else cmp.innerHTML = `${ds.length}일 중 <b>${tr.length + va.length + te.length}일</b>을 씁니다`;

  const tag = $('#heroTag');
  tag.hidden = false;
  tag.textContent = nTr >= 400 ? '자료 넉넉' : nTr >= 150 ? '자료 보통' : '자료 부족';
  tag.style.background = nTr >= 400 ? 'var(--ok)' : nTr >= 150 ? 'var(--warn)' : 'var(--danger)';

  $('#heroTrio').innerHTML = [
    ['학습', tr.length, 'tr'], ['검증', va.length, 'va'], ['시험', te.length, 'te'],
  ].map(([k, n, c]) =>
    `<li><span class="k"><i class="sw ${c}"></i>${k}</span>` +
    `<span class="v num">${n}<small>일</small></span></li>`).join('');
  const bad = !tr.length ? '학습에 쓸 날짜가 없습니다.'
    : !va.length ? '검증 날짜를 하나 이상 고르십시오.'
      : !te.length ? '시험 날짜를 하나 이상 고르십시오.' : '';
  $('#startErr').textContent = bad;
  $('#startBtn').disabled = !!bad;
}

$('#startBtn').onclick = async () => {
  const ds = (S.dates[S.root] || []).filter(d => d.ready);
  const pick = k => ds.filter(d => (S.roles[d.date] || 'train') === k).map(d => d.date);
  $('#startBtn').disabled = true;
  const r = await api('/api/start', {
    method: 'POST', headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({
      root: S.root, val_dates: pick('val'), test_dates: pick('test'),
      preset: S.preset, arch: $('#arch').value, name: $('#runName').value,
    })
  });
  if (r.error) { $('#startErr').textContent = r.error; $('#startBtn').disabled = false; return; }
  S.logN = 0; $('#log').textContent = '';
  go('run'); poll();
};

/* ══════════ ② 진행 ══════════ */
$('#stopBtn').onclick = () => api('/api/stop', { method: 'POST' });

function hhmm(sec) {
  if (sec === null || sec === undefined || !isFinite(sec)) return '—';
  const s = Math.max(0, Math.round(sec));
  const h = Math.floor(s / 3600), m = Math.floor(s % 3600 / 60);
  return h ? `${h}시간 ${m}분` : (m ? `${m}분 ${s % 60}초` : `${s}초`);
}

async function poll() {
  const st = await api('/api/status?from=' + S.logN);
  if (st.state === 'idle') { go('setup'); return; }
  S.lastName = st.name;
  $('#runName2').textContent = st.name;
  const tag = $('#runState');
  tag.className = 'wz-tag';
  tag.style.background = st.state === 'running' ? 'var(--sky)'
    : st.state === 'done' ? 'var(--ok)'
      : st.state === 'error' ? 'var(--danger)' : 'var(--ink-3)';
  tag.textContent = { running: '학습 중', done: '완료',
    stopped: '중지됨', error: '오류' }[st.state] || st.state;
  $('#barFill').style.width = (100 * st.done / Math.max(st.total, 1)) + '%';
  $('#runEpoch').textContent = `에폭 ${st.done} / ${st.total}`;
  $('#runElapsed').textContent = '경과 ' + hhmm(st.elapsed);
  $('#runEta').textContent = st.running && st.eta ? '남은 시간 약 ' + hhmm(st.eta) : '';

  const b = st.best, rows = st.rows || [];
  const last = rows[rows.length - 1];
  $('#kIou').textContent = b ? fmt(b.iou, 4) : '—';
  $('#kIouEp').textContent = b ? `epoch ${b.epoch}` : '';
  $('#kDice').textContent = b ? fmt(b.dice, 4) : '—';
  $('#kTau').textContent = last ? fmt(last.tau, 2) : '—';
  $('#kSec').innerHTML = (st.per_epoch ? Math.round(st.per_epoch) : '—') + '<small>초</small>';

  /* 녹조누리의 「어제보다 1℃ 높아요」 자리 — 여기서는 **지금 판정이 쓰는 모델**이
     기준이다. 학습을 왜 돌리는지가 그 한 줄이다. */
  const cmpEl = $('#runCmp');
  if (b && S.activeIou != null) {
    const g = b.iou - S.activeIou;
    cmpEl.innerHTML = Math.abs(g) < 5e-4
      ? '지금 쓰는 모델과 <b>비슷합니다</b>'
      : `지금 쓰는 모델보다 <b class="${g > 0 ? 'up' : 'down'}">${Math.abs(g).toFixed(4)}</b> `
        + (g > 0 ? '좋습니다' : '나쁩니다');
  } else if (b) {
    cmpEl.innerHTML = '<span class="dim">견줄 활성 모델이 없습니다</span>';
  } else {
    cmpEl.innerHTML = '<span class="dim">첫 채점을 기다리는 중…</span>';
  }

  if (st.log && st.log.length) {
    const el = $('#log'), atEnd = el.scrollTop + el.clientHeight >= el.scrollHeight - 24;
    el.textContent += st.log.join('\n') + '\n';
    S.logN = st.log_n;
    if (atEnd) el.scrollTop = el.scrollHeight;
  }
  drawLines($('#chartIou'), rows,
    [['iou', tok('--sky')], ['dice', tok('--ok')], ['recall', tok('--sp-val')]], 0, 1);
  drawLines($('#chartLoss'), rows, [['loss', tok('--warn')]], null, null);

  if (st.running) { S.timer = setTimeout(poll, 1500); return; }
  showDone(st);
}

/* 라이브 곡선 — 라이브러리 없이 canvas 로 그린다. 값은 metrics.csv 그대로다. */
function drawLines(cv, rows, series, ymin, ymax) {
  const dpr = window.devicePixelRatio || 1;
  const W = cv.clientWidth, H = 220;
  cv.width = W * dpr; cv.height = H * dpr;
  const g = cv.getContext('2d');
  g.setTransform(dpr, 0, 0, dpr, 0, 0);
  g.clearRect(0, 0, W, H);
  const P = { l: 42, r: 12, t: 12, b: 24 };
  const vals = rows.flatMap(r => series.map(([k]) => r[k])).filter(v => v !== null && !isNaN(v));
  if (!vals.length) return;
  let lo = ymin !== null ? ymin : Math.min(...vals) * .95;
  let hi = ymax !== null ? ymax : Math.max(...vals) * 1.05;
  if (hi - lo < 1e-6) hi = lo + 1;
  const n = Math.max(rows.length, 2);
  const X = i => P.l + (W - P.l - P.r) * i / (n - 1);
  const Y = v => H - P.b - (H - P.t - P.b) * (v - lo) / (hi - lo);

  g.strokeStyle = '#242429'; g.lineWidth = 1;
  g.fillStyle = '#6a6a74'; g.font = '10px ui-sans-serif,system-ui';
  for (let k = 0; k <= 4; k++) {
    const v = lo + (hi - lo) * k / 4, y = Y(v);
    g.beginPath(); g.moveTo(P.l, y); g.lineTo(W - P.r, y); g.stroke();
    g.fillText(v.toFixed(2), 6, y + 3);
  }
  series.forEach(([key, col]) => {
    g.strokeStyle = col; g.lineWidth = 2; g.beginPath();
    let started = false;
    rows.forEach((r, i) => {
      const v = r[key]; if (v === null || isNaN(v)) return;
      started ? g.lineTo(X(i), Y(v)) : (g.moveTo(X(i), Y(v)), started = true);
    });
    g.stroke();
  });
  // 최고점 표시 — 어느 에폭이 best.pt 인지가 이 화면의 결론이다.
  if (series[0][0] === 'iou') {
    let bi = -1, bv = -1;
    rows.forEach((r, i) => { if ((r.iou ?? -1) > bv) { bv = r.iou; bi = i; } });
    if (bi >= 0) {
      g.fillStyle = tok('--sky');
      g.beginPath(); g.arc(X(bi), Y(bv), 4, 0, 7); g.fill();
      g.fillStyle = tok('--ink'); g.font = '600 11px ' + tok('--font');
      g.fillText('★ ' + bv.toFixed(4), Math.min(X(bi) + 8, W - 70), Y(bv) - 8);
    }
  }
}

/* ══════════ ③ 완료 ══════════ */
async function showDone(st) {
  const b = st.best;
  $('#doneTitle').textContent = st.state === 'error' ? '학습이 중간에 멈췄습니다'
    : st.state === 'stopped' ? '중지했습니다 — 여기까지의 최고 모델이 남았습니다'
      : '학습이 끝났습니다';
  $('#doneSub').textContent = b
    ? `${st.name} · ${st.done} 에폭 · ${hhmm(st.elapsed)} · 최고 성적은 epoch ${b.epoch}`
    : `${st.name} · 기록된 에폭이 없습니다`;

  const { runs, active } = await api('/api/runs');
  const cur = runs.find(r => r.active);
  const mine = runs.find(r => r.name === st.name);
  const cells = [['val IoU', 'iou'], ['Dice', 'dice'], ['Precision', 'precision'], ['Recall', 'recall']];
  $('#bigNums').innerHTML = cells.map(([lab, k]) => {
    const v = mine ? mine[k] : (b ? b[k] : null);
    const o = cur && cur.name !== st.name ? cur[k] : null;
    let d = '';
    if (v !== null && o !== null && o !== undefined) {
      const g = v - o;
      d = `<span class="delta ${g > .0005 ? 'up' : g < -.0005 ? 'down' : 'same'}">
             ${g >= 0 ? '▲' : '▼'} ${Math.abs(g).toFixed(4)} · 지금 쓰는 모델 대비</span>`;
    }
    return `<div class="bn"><label>${lab}</label><b>${fmt(v, 4)}</b>${d}</div>`;
  }).join('');
  /* 히어로 — 새 모델의 성적, 그리고 지금 쓰는 모델과의 차 */
  const nv = mine ? mine.iou : (b ? b.iou : null);
  const ov = cur && cur.name !== st.name ? cur.iou : null;
  $('#doneBig').textContent = fmt(nv, 4);
  $('#doneSide').innerHTML = b ? `epoch <b>${b.epoch}</b>` : '';
  const dc = $('#doneCmp');
  if (nv != null && ov != null) {
    const g = nv - ov;
    dc.innerHTML = Math.abs(g) < 5e-4
      ? `지금 쓰는 <b>${cur.name}</b> 과 비슷합니다`
      : `지금 쓰는 <b>${cur.name}</b> 보다 `
        + `<b class="${g > 0 ? 'up' : 'down'}">${Math.abs(g).toFixed(4)}</b> `
        + (g > 0 ? '좋습니다' : '나쁩니다');
  } else {
    dc.innerHTML = '<span class="dim">견줄 활성 모델이 없습니다</span>';
  }
  const dt = $('#doneTag');
  dt.hidden = nv == null;
  if (nv != null) {
    const better = ov == null || nv > ov;
    dt.textContent = better ? '적용할 만합니다' : '지금 모델이 낫습니다';
    dt.style.background = better ? 'var(--ok)' : 'var(--warn)';
  }

  /* 견주기 표 — 날씨누리 표 문법 (border-top 3px) */
  $('#compare').innerHTML = cur
    ? `<table class="tbl"><thead><tr><th>지표</th><th>${esc2(st.name)}</th>` +
      `<th>${esc2(cur.name)} <small>지금</small></th><th>차</th></tr></thead><tbody>` +
      cells.map(([lab, k]) => {
        const v = mine ? mine[k] : (b ? b[k] : null);
        const o = cur[k];
        const g = (v != null && o != null) ? v - o : null;
        const cls = g == null ? '' : g > 5e-4 ? 'up' : g < -5e-4 ? 'down' : '';
        return `<tr><th scope="row" class="lbl">${lab}</th><td>${fmt(v, 4)}</td>` +
               `<td>${fmt(o, 4)}</td><td class="${cls}">` +
               (g == null ? '—' : (g >= 0 ? '+' : '') + g.toFixed(4)) + '</td></tr>';
      }).join('') + '</tbody></table>' +
      '<p class="tbl-note">시험일 성적입니다 — 학습 중 한 번도 열지 않은 날. ' +
      '검증일 성적은 매 에폭 골라 쓰느라 이미 조금 좋게 나옵니다.</p>'
    : '<div class="empty"><b>견줄 모델이 없습니다</b>지금 판정에 적용된 모델이 없습니다.</div>';
  $('#applyBtn').disabled = !mine;
  $('#applyBtn').onclick = async () => {
    const r = await api('/api/apply', {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ name: st.name })
    });
    $('#applyMsg').textContent = r.error ? r.error
      : '적용했습니다 — 다음 「녹조누리」 실행부터 이 모델이 판정합니다.';
    loadRuns();
  };
  loadRuns();
  go('done');
}

async function loadRuns() {
  const { runs, active } = await api('/api/runs');
  $('#activeName').textContent = (runs.find(r => r.active) || {}).name || active.split(/[\\/]/).slice(-2)[0];
  $('#runList').innerHTML = runs.map(r => `
    <div class="rrow ${r.active ? 'cur' : ''}">
      <span class="nm">${r.name}</span>
      <span class="mt">${new Date(r.mtime * 1000).toLocaleDateString('ko-KR',
        { year: '2-digit', month: '2-digit', day: '2-digit' })}</span>
      <span class="sc">
        <span><i>IoU</i>${fmt(r.iou, 4)}</span><span><i>Dice</i>${fmt(r.dice, 4)}</span>
        <span><i>P</i>${fmt(r.precision, 3)}</span><span><i>R</i>${fmt(r.recall, 3)}</span>
        <span><i>epoch</i>${r.epoch ?? '—'}</span>
      </span>
      ${r.active ? '<span class="badge">판정에 사용 중</span>'
      : `<button data-n="${r.name}">이 모델로 바꾸기</button>`}
    </div>`).join('');
  $$('.rrow button').forEach(b => b.onclick = async () => {
    await api('/api/apply', {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ name: b.dataset.n })
    });
    loadRuns();
  });
}

/* ══════════ 시작 ══════════ */
(async function () {
  loadEnv(); loadPresets(); loadRuns(); loadActive();
  await loadDates();
  const st = await api('/api/status');
  if (st.state && st.state !== 'idle') { go('run'); poll(); }
})();
