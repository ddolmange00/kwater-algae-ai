/* 학습 마법사 — 녹조누리 「모델 › 학습」 판. 서버는 greenalgae/learn/trainapp.py (녹조누리가
   /api/train/* 로 위임한다).

   greenalgae/learn/web_train/app.js 를 한 판(pane) 안으로 옮긴 것이다. 달라진 것은 넷뿐이다:
     · 전역이 없다 — 전부 이 IIFE 안이고, 밖으로 나가는 것은 window.TRAIN 하나
     · DOM 은 판 뿌리(root) 아래에서만 찾는다 — 셸에 같은 id 가 있어도 안 섞인다
     · api 경로는 상대경로 api/train/… — 한 서버 아래 네 앱이 산다
     · 상태 폴링은 show() 에서 켜고 hide() 에서 끈다 — 학습은 서버에서 계속 돌고,
       다른 화면에 있는 동안은 셸의 작업 표시가 대신 본다

   상태는 셋뿐이다: setup(고르기) · run(돌리는 중) · done(적용).
   판을 떠났다 돌아와도 학습은 계속 돌고 있으므로, show() 마다 api/train/status 를 물어
   돌고 있으면 곧바로 run 화면으로 간다. */
(function () {
  'use strict';

  var root = null, active = false, mounted = false;

  const $ = s => root.querySelector(s);
  const $$ = s => [...root.querySelectorAll(s)];
  /* 캔버스는 var() 를 못 읽는다 — 그릴 때마다 계산된 토큰 값을 꺼내 쓴다.
     판 뿌리에서 읽어야 이 판의 지면(토큰) 값이 나온다. */
  const tok = n => getComputedStyle(root).getPropertyValue(n).trim() || '#888';
  const api = (p, o) => fetch(p, o).then(r => r.json());
  const fmt = (v, n = 4) => (v === null || v === undefined || isNaN(v)) ? '—' : (+v).toFixed(n);
  const esc2 = t => String(t == null ? '' : t)
    .replace(/[&<>"]/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c]));

  const S = {
    screen: 'setup', root: null, dates: {}, roles: {}, preset: 'normal',
    presets: {}, logN: 0, timer: null, envTimer: null, envDone: false,
    lastName: null, activeIou: null, env: null, split: null,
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
    const pg = $('#' + name + ' .wz-page');
    if (pg) pg.scrollTop = 0;
  }

  /* ══════════ ① 준비 ══════════ */
  /* 지금 판정이 쓰는 모델 — 학습 화면의 비교문("현재 모델 대비 0.0142 우수")이
     이것을 기준으로 삼는다. 없으면 비교문이 조용히 빠진다. */
  async function loadActive() {
    try {
      const { runs } = await api('api/train/runs');
      const cur = (runs || []).find(r => r.active);
      S.activeIou = cur ? cur.iou : null;
      if (cur) $('#activeName').textContent = cur.name;
    } catch (e) { /* 없으면 비교문만 안 뜬다 */ }
  }

  async function loadEnv() {
    S.envTimer = null;
    const e = await api('api/train/env');
    if (e.state === 'probing') {
      if (active) S.envTimer = setTimeout(loadEnv, 700);   /* 숨은 동안은 show() 가 다시 묻는다 */
      return;
    }
    S.envDone = true;
    S.env = e;
    const f = [];
    f.push(e.cuda ? '<b>' + esc2(e.name) + '</b>' + (e.vram_gb ? ' · ' + e.vram_gb + ' GB' : '') : '<b>CPU</b>');
    if (e.torch) f.push('torch ' + esc2(e.torch)); else f.push('torch 없음');
    if (!e.cuda) f.push(e.torch ? 'GPU 없음' : '정보 › 설치 마법사');
    $('#envLine').innerHTML = f.join(' · ');
    renderCard();
  }

  async function loadPresets() {
    const r = await api('api/train/presets');
    S.presets = r.presets;
    S.bench = r.bench || null;
    $('#presets').innerHTML = Object.entries(presets).map(([k, p]) => `
      <div class="pre${k === S.preset ? ' on' : ''}" data-k="${k}">
        <b>${p.label}</b><span>최대 ${p.epochs} epoch</span>
      </div>`).join('');
    $$('.pre').forEach(el => el.onclick = () => {
      S.preset = el.dataset.k;
      $$('.pre').forEach(x => x.classList.toggle('on', x === el));
      syncEpochHint();
      renderCard();
    });
    syncEpochHint();
    /* 클래스를 바꾸면 무엇이 달라지는지 그 자리에서 말한다 — 고르고 나서
       「이게 뭐였지」 하고 문서를 찾지 않게. */
    const note = $('#clsNote');
    const onCls = () => {
      const c = parseInt($('#classes').value, 10) || 2;
      note.hidden = false;
      note.textContent = c >= 3
        ? '라벨 그대로 학습 · 클래스 가중치는 학습 날짜의 라벨 빈도에서 자동 계산 (드문 그림자를 안 배우는 것을 막는다). 정한 값은 학습 기록 첫 줄에 찍힌다. 옛 2-클래스 라벨이 섞이면 시작이 거절된다.'
        : '녹조 유·무만 학습 · 육지와 그림자는 「녹조 아님」으로 접힌다 (라벨 파일은 안 바뀐다).';
      renderCard();
    };
    $('#classes').onchange = onCls;
    $('#epochs').oninput = renderCard;
    onCls();
    renderCard();
  }

  /* 프리셋 값을 epoch 칸에 힌트로 넣는다 — 비워 두면 그 값이 쓰인다. */
  function syncEpochHint() {
    const pre = (S.presets && S.presets[S.preset]) || {};
    const box = $('#epochs');
    if (box) box.placeholder = (pre.epochs || 40) + ' (프리셋 값)';
  }

  async function loadDates() {
    const r = await api('api/train/dates');
    S.dates = r.dates;
    if (!S.root || !r.roots.includes(S.root)) S.root = r.roots[0];
    $('#rootPick').innerHTML = r.roots.map(x =>
      `<button data-r="${esc2(x)}" title="${esc2(x)}" class="${x === S.root ? 'on' : ''}">${esc2(x.split(/[\\/]/).filter(Boolean).pop() || x)}</button>`).join('');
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
      /* 녹조 비율을 모르면 라벨이 가장 많이 찍힌 두 날 — 라벨이 덜 된 날을 검증으로 두면 성적이 뜻을 잃는다 */
      const withAlgae = ds.filter(d => (d.algae ?? 0) > 3).slice(0, 2);
      const pick = withAlgae.length >= 2 ? withAlgae
        : ds.filter(d => (d.labeled || 0) > 0).slice().sort((a, b) => (b.labeled || 0) - (a.labeled || 0)).slice(0, 2);
      if (pick[0]) roles[pick[0].date] = 'val';
      if (pick[1]) roles[pick[1].date] = 'test';
    }
    return roles;
  }

  function renderDates() {
    const ds = (S.dates[S.root] || []).filter(d => d.ready);
    const un = (S.dates[S.root] || []).filter(d => !d.ready);
    if (!Object.keys(S.roles).length) S.roles = defaultRoles(ds);
    const ROLES = [['train', '학습', 'tr'], ['val', '검증', 'va'], ['test', '시험', 'te']];
    const ymd = d => d.slice(0, 4) + '.' + d.slice(4, 6) + '.' + d.slice(6);
    $('#dateList').innerHTML = ds.map(d => {
      const r = S.roles[d.date] || 'train';
      const pct = d.captures ? Math.round(100 * (d.labeled || 0) / d.captures) : 0;
      return `<tr data-d="${d.date}" class="${r === 'val' ? 'va' : r === 'test' ? 'te' : 'tr'}">
        <td class="d">${ymd(d.date)}</td><td class="n">${d.captures}</td>
        <td class="m"><b>${d.labeled || 0}</b> / ${d.captures}<span class="pb"><i style="width:${pct}%"></i></span>${d.algae !== null ? ' · 녹조 ' + d.algae + '%' : ''}</td>
        <td class="u"><span class="seg">${ROLES.map(([k, lab, c]) =>
          `<button data-r="${k}" class="${c}${r === k ? ' on' : ''}">${lab}</button>`).join('')}</span></td>
      </tr>`;
    }).join('') + un.map(d => `<tr class="off">
        <td class="d">${ymd(d.date)}</td><td class="n">${d.captures ?? '—'}</td><td class="m">라벨 없음</td><td class="m u">제외</td></tr>`).join('');
    $('#dateN').textContent = ds.length + '일';
    $$('#dateList tr[data-d] .seg button').forEach(b => b.onclick = () => {
      S.roles[b.closest('tr').dataset.d] = b.dataset.r;
      renderDates();
    });
    summarize(ds);
  }

  /* 분할 요약 — 표 밑 한 줄 + 오른쪽 요약 판 */
  function summarize(ds) {
    const by = k => ds.filter(d => (S.roles[d.date] || 'train') === k);
    const [tr, va, te] = ['train', 'val', 'test'].map(by);
    const cap = a => a.reduce((s, d) => s + d.captures, 0);
    S.split = {
      tr, va, te, nTr: cap(tr), nVa: cap(va), nTe: cap(te), days: ds.length,
      labelled: ds.reduce((s, d) => s + (d.labeled || 0), 0),
      total: ds.reduce((s, d) => s + d.captures, 0),
    };
    $('#splitSummary').innerHTML = [['tr', '학습', tr], ['va', '검증', va], ['te', '시험', te]].map(([c, k, a]) =>
      `<span><i class="sw ${c}"></i>${k} <b>${a.length}일 · ${cap(a)}장</b></span>`).join('');
    renderCard();
  }

  /* 이 PC 에서 얼마나 걸리나 — 서버 trainapp.estimate() 와 같은 식(실측 상수).
     누르기 전에 「밤에 걸어야 하는 일인가」를 알아야 한다. */
  function etaSec() {
    const b = S.bench, sp = S.split;
    if (!b || !sp) return null;
    const pre = (S.presets && S.presets[S.preset]) || {};
    const steps = Math.max(1, Math.floor(sp.nTr * (pre.ppi || 4) / (b.bs || 8)));
    const per = steps * b.sec_step + sp.nVa * b.sec_val;
    return { per: per, total: per * epochOf() + sp.nTr * b.sec_stat };
  }

  /* 실제로 쓰일 epoch — 칸을 비우면 프리셋 값. 요약과 확인창이 같은 값을 봐야 한다. */
  function epochOf() {
    const v = parseInt(($('#epochs') || {}).value, 10);
    const pre = (S.presets && S.presets[S.preset]) || {};
    return (isFinite(v) && v > 0) ? Math.min(v, 500) : (pre.epochs || 40);
  }

  /* 오른쪽 요약 판 — 고른 것 전부가 한 판에. 「학습 시작」을 누르기 전에 무엇을 고른 건지 여기서 읽는다. */
  function renderCard() {
    const sp = S.split;
    if (!sp || !mounted) return;
    const { tr, va, te, nTr, nVa, nTe } = sp;
    $('#heroBig').innerHTML = `${nTr}<small>장</small>`;
    const preLabel = (S.presets && S.presets[S.preset]) || {};
    $('#heroPreset').textContent = (preLabel.label || '') + ' · ' + epochOf() + ' epoch';
    $('#heroStack').innerHTML = [['tr', nTr], ['va', nVa], ['te', nTe]].map(([c, n]) =>
      `<i class="${c}" style="flex:${n}"></i>`).join('');
    $('#heroTrio').innerHTML = [['tr', '학습', tr], ['va', '검증', va], ['te', '시험', te]].map(([c, k, a]) =>
      `<span><i class="sw ${c}"></i>${k} <b>${a.length}일</b></span>`).join('');

    const pre = (S.presets && S.presets[S.preset]) || {};
    const archSel = $('#arch');
    const arch = archSel.options[archSel.selectedIndex] ? archSel.options[archSel.selectedIndex].text : archSel.value;
    const e = S.env || {};
    const rows = [
      ['검증 캡처', String(nVa)], ['시험 캡처', String(nTe)],
      ['라벨', sp.total ? (sp.labelled < sp.total * 0.3
        ? `<span class="down">${sp.labelled} / ${sp.total}장</span>` : `${sp.labelled} / ${sp.total}장`) : '—'],
      ['학습량', `${epochOf()} epoch` + (pre.label ? ` · ${esc2(pre.label)}` : '')],
      ['클래스', ($('#classes') && $('#classes').value === '4')
        ? '4 · 물 · 녹조 · 육지 · 그림자' : '2 · 녹조 유·무'],
      ['구조', esc2(arch)],
      ['실행', S.envDone ? (e.cuda ? 'GPU' : 'CPU') : '확인 중'],
    ];
    const et = etaSec();
    if (et) rows.push(['예상 시간', `<b>${hhmm(et.total)}</b> · ${hhmm(et.per)}/epoch`]);
    $('#heroRows').innerHTML = rows.map(([k, v]) => `<div class="r"><span>${k}</span><b>${v}</b></div>`).join('');

    const tag = $('#heroTag');
    tag.hidden = false;
    tag.textContent = (nTr >= 400 ? '✓ 자료 넉넉' : nTr >= 150 ? '자료 보통' : '자료 부족')
      + (va.length && te.length ? ' · 검증 · 시험 있음' : '');
    tag.style.color = nTr >= 400 ? 'var(--ok)' : nTr >= 150 ? 'var(--warn)' : 'var(--danger)';
    const bad = !tr.length ? '학습 촬영일 없음'
      : !va.length ? '검증 촬영일 1일 이상 필요'
        : !te.length ? '시험 촬영일 1일 이상 필요' : '';
    $('#startErr').textContent = bad;
    $('#startBtn').disabled = !!bad;
  }

  async function startRun() {
    const ds = (S.dates[S.root] || []).filter(d => d.ready);
    const pick = k => ds.filter(d => (S.roles[d.date] || 'train') === k).map(d => d.date);
    const tr = pick('train'), va = pick('val'), te = pick('test');
    const pre = (S.presets && S.presets[S.preset]) || {};
    const epochs = epochOf();
    const classes = parseInt($('#classes').value, 10) || 2;
    const yes = await NURI.ask({
      title: '학습 시작',
      lines: ['학습 ' + tr.length + '일 · 검증 ' + va.length + '일 · 시험 ' + te.length + '일'
                + ' (' + ds.reduce((a, d) => a + (d.captures || 0), 0) + '캡처)',
              '최대 ' + epochs + ' epoch · ' + classes + '클래스 · ' + ($('#arch').value || 'unet'),
              classes >= 3 ? '가중치는 라벨 빈도로 자동 (그림자가 0.5%%라 없으면 안 배운다)'
                           : '녹조 유·무 이진 — 육지·그림자 라벨은 물로 접힌다',
              (function () { const t = etaSec(); return t
                  ? '예상 ' + hhmm(t.total) + ' (epoch 당 ' + hhmm(t.per) + ') — 이 PC 실측 기준'
                  : '몇 시간'; })(),
              'runs/' + ($('#runName').value.trim() || '(자동)')],
      ok: '학습 시작',
    });
    if (!yes) return;
    $('#startBtn').disabled = true;
    const r = await api('api/train/start', {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        root: S.root, val_dates: pick('val'), test_dates: pick('test'),
        preset: S.preset, arch: $('#arch').value, name: $('#runName').value,
        epochs: epochs, classes: classes,
      })
    });
    if (r.error) { $('#startErr').textContent = r.error; $('#startBtn').disabled = false; return; }
    S.logN = 0; $('#log').textContent = '';
    go('run'); poll();
  }

  /* ══════════ ② 진행 ══════════ */
  function hhmm(sec) {
    if (sec === null || sec === undefined || !isFinite(sec)) return '—';
    const s = Math.max(0, Math.round(sec));
    const h = Math.floor(s / 3600), m = Math.floor(s % 3600 / 60);
    return h ? `${h}시간 ${m}분` : (m ? `${m}분 ${s % 60}초` : `${s}초`);
  }

  async function poll() {
    S.timer = null;
    if (!active) return;                       /* 숨은 판은 묻지 않는다 — show() 가 다시 잇는다 */
    const st = await api('api/train/status?from=' + S.logN);
    if (!active) return;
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

    /* 비교문 — **지금 판정이 쓰는 모델**이 기준이다. 학습을 왜 돌리는지가 그 한 줄이다. */
    const cmpEl = $('#runCmp');
    if (b && S.activeIou != null) {
      const g = b.iou - S.activeIou;
      cmpEl.innerHTML = Math.abs(g) < 5e-4
        ? '현재 모델과 <b>동등</b>'
        : `현재 모델 대비 <b class="${g > 0 ? 'up' : 'down'}">${Math.abs(g).toFixed(4)}</b> `
          + (g > 0 ? '우수' : '열세');
    } else if (b) {
      cmpEl.innerHTML = '<span class="dim">비교할 활성 모델 없음</span>';
    } else {
      cmpEl.innerHTML = '<span class="dim">첫 채점 대기 중…</span>';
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
    if (!W) return;                            /* 판이 숨어 있으면 폭이 0 — 그리지 않는다 */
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

    g.strokeStyle = tok('--line'); g.lineWidth = 1;
    g.fillStyle = tok('--ink-3'); g.font = '10px ' + tok('--font');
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
    $('#doneTitle').textContent = st.state === 'error' ? '학습 중단 (오류)'
      : st.state === 'stopped' ? '학습 중지 · 최고 성적 모델 보존'
        : '학습 완료';
    $('#doneSub').textContent = b
      ? `${st.name} · ${st.done} 에폭 · ${hhmm(st.elapsed)} · 최고 성적 epoch ${b.epoch}`
      : `${st.name} · 기록된 에폭 없음`;

    const { runs, active: activeCk } = await api('api/train/runs');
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
               ${g >= 0 ? '▲' : '▼'} ${Math.abs(g).toFixed(4)} · 현재 모델 대비</span>`;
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
        ? `현재 모델(<b>${cur.name}</b>)과 동등`
        : `현재 모델(<b>${cur.name}</b>) 대비 `
          + `<b class="${g > 0 ? 'up' : 'down'}">${Math.abs(g).toFixed(4)}</b> `
          + (g > 0 ? '우수' : '열세');
    } else {
      dc.innerHTML = '<span class="dim">비교할 활성 모델 없음</span>';
    }
    const dt = $('#doneTag');
    dt.hidden = nv == null;
    if (nv != null) {
      const better = ov == null || nv > ov;
      dt.textContent = better ? '적용 권장' : '현재 모델 유지 권장';
      dt.style.background = better ? 'var(--ok)' : 'var(--warn)';
    }

    /* 비교 표 — 날씨누리 표 문법 (border-top 3px) */
    $('#compare').innerHTML = cur
      ? `<table class="tbl"><thead><tr><th>지표</th><th>${esc2(st.name)}</th>` +
        `<th>${esc2(cur.name)} <small>현재</small></th><th>차</th></tr></thead><tbody>` +
        cells.map(([lab, k]) => {
          const v = mine ? mine[k] : (b ? b[k] : null);
          const o = cur[k];
          const g = (v != null && o != null) ? v - o : null;
          const cls = g == null ? '' : g > 5e-4 ? 'up' : g < -5e-4 ? 'down' : '';
          return `<tr><th scope="row" class="lbl">${lab}</th><td>${fmt(v, 4)}</td>` +
                 `<td>${fmt(o, 4)}</td><td class="${cls}">` +
                 (g == null ? '—' : (g >= 0 ? '+' : '') + g.toFixed(4)) + '</td></tr>';
        }).join('') + '</tbody></table>' +
        '<p class="tbl-note">시험일 성적 (학습 중 미사용 촬영일) · 검증일 성적은 에폭 선택에 쓰여 과대평가 경향</p>'
      : '<div class="empty"><b>비교 대상 없음</b>판정에 적용된 모델 없음</div>';
    $('#applyBtn').disabled = !mine;
    $('#applyBtn').onclick = async () => {
      if (!(await askApply(st.name))) return;
      const r = await api('api/train/apply', {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ name: st.name })
      });
      $('#applyMsg').textContent = r.error ? r.error
        : '적용 완료 · 다음 AI 판정부터 반영';
      NURI.notify(r.error || ('판정 모델 적용 · ' + st.name + ' · 다음 AI 판정부터 반영'), { err: !!r.error });
      loadRuns();
    };
    void activeCk;
    loadRuns();
    go('done');
  }

  async function loadRuns() {
    const { runs, active: activeCk } = await api('api/train/runs');
    $('#activeName').textContent = (runs.find(r => r.active) || {}).name
      || String(activeCk || '').split(/[\\/]/).slice(-2)[0] || '없음';
    $('#runList').innerHTML = runs.map(r => `
      <div class="rrow ${r.active ? 'cur' : ''}">
        <span class="nm">${esc2(r.name)}</span>
        <span class="mt">${new Date(r.mtime * 1000).toLocaleDateString('ko-KR',
          { year: '2-digit', month: '2-digit', day: '2-digit' })}</span>
        <span class="sc">
          <span><i>IoU</i>${fmt(r.iou, 4)}</span><span><i>Dice</i>${fmt(r.dice, 4)}</span>
          <span><i>P</i>${fmt(r.precision, 3)}</span><span><i>R</i>${fmt(r.recall, 3)}</span>
          <span><i>epoch</i>${r.epoch ?? '—'}</span>
        </span>
        ${r.active ? '<span class="badge">적용 중</span>'
        : `<button data-n="${esc2(r.name)}">적용</button>`}
      </div>`).join('');
    $$('.rrow button').forEach(b => b.onclick = async () => {
      if (!(await askApply(b.dataset.n))) return;
      const r = await api('api/train/apply', {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ name: b.dataset.n })
      });
      NURI.notify(r.error || ('판정 모델 적용 · ' + b.dataset.n + ' · 다음 AI 판정부터 반영'), { err: !!r.error });
      loadRuns();
    });
  }

  /* 판정 모델을 바꾸는 일 — runs/active.txt 한 줄이지만 다음 판정부터 결과가 달라진다 */
  function askApply(name) {
    return NURI.ask({
      title: '판정에 적용 · ' + name,
      lines: ['다음 AI 판정부터 이 모델 사용', '되돌리기 가능'],
      ok: '적용',
    });
  }

  /* ══════════ 배선 ══════════ */
  function wire() {
    $('#startBtn').onclick = startRun;
    $('#autoSplit').onclick = () => {
      S.roles = defaultRoles((S.dates[S.root] || []).filter(d => d.ready));
      renderDates();
    };
    $('#arch').onchange = renderCard;
    $('#stopBtn').onclick = async () => {
      const yes = await NURI.ask({ title: '학습 중지',
        lines: ['저장된 epoch 유지 · 재개 불가'],
        ok: '중지', danger: true });
      if (yes) api('api/train/stop', { method: 'POST' });
    };
  }

  /* 판이 다시 보일 때 — 서버에 학습이 돌고 있으면 run 화면으로, 끝났는데 run 화면이면
     완료 화면으로. 숨어 있던 동안의 로그는 ?from= 로 이어 받는다. */
  async function resume() {
    if (!mounted || !active) return;
    if (!S.envDone && !S.envTimer) loadEnv();
    const st = await api('api/train/status');
    if (!active) return;
    if (!st.state || st.state === 'idle') return;
    if (st.running) {
      if (S.screen !== 'run') { go('run'); }
      if (!S.timer) poll();
    } else if (S.screen === 'run') {
      poll();                                  /* 한 번 더 물어 showDone 으로 */
    }
  }

  /* ══════════ 공개 표면 ══════════ */
  async function mount(el) {
    root = el;
    root.innerHTML = await fetch('train.html').then(r => r.text());
    wire();
    mounted = true;
    loadEnv(); loadPresets(); loadRuns(); loadActive();
    await loadDates();
    const st = await api('api/train/status');
    if (st.state && st.state !== 'idle') {
      go('run');
      if (active) poll();                      /* 숨은 채로 올라왔으면 show() 가 잇는다 */
    }
  }

  function show() {
    active = true;
    resume();
  }

  function hide() {
    active = false;
    clearTimeout(S.timer); S.timer = null;
    clearTimeout(S.envTimer); S.envTimer = null;
  }

  function open() {
    /* 마법사는 단계가 곧 상태다 — 밖에서 열 자리가 따로 없다. 보이게만 한다. */
    if (mounted && active) resume();
  }

  window.TRAIN = { mount, show, hide, open };
})();
