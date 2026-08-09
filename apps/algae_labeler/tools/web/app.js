/* ══════════════════════════════════════════════════════════════
   녹조 라벨링 — 프론트엔드 (두 화면 · 이진 3-상태)   docs/DESIGN.md §2

     왼쪽  참조  : 원본 배경만 (RGB / Red / RedEdge / 위색)
     오른쪽 라벨 : 같은 이미지 + 녹조 라벨. 여기서 칠한다.

   사람은 최소한만 칠하고, 물의 녹조 유무는 NDCI 임계값이 자동으로 정한다.
     자동(안 칠함) → NDCI>임계 ? 녹조(초록) : 없음(배경)
     녹조 있음      → 초록 고정 (놓친 녹조·스컴)
     녹조 없음      → 없음 고정 (육지·나무·정반사)
     학습 제외      → 하양 (땅↔물·스컴↔땅 경계)

   NDCI = (RedEdge−Red)/(RedEdge+Red). 셰이더가 밴드에서 직접 계산한다 (NDWI 안 씀).
   ══════════════════════════════════════════════════════════════ */

const $ = s => document.querySelector(s);
const ST = { AUTO: 0, NO: 1, YES: 2, IGNORE: 3 };

const BRUSH = {
  yes:    { st: ST.YES, key: 'a', name: '녹조 있음', col: '#3cf15c',
    ex: '이 화소를 <b>녹조(1)</b>로 고정한다. 임계값과 무관.<br>놓친 녹조 · 스컴처럼 자동이 못 잡은 곳에.' },
  no:     { st: ST.NO, key: 'n', name: '녹조 없음', col: '#3ca3ff',
    ex: '이 화소를 <b>녹조 아님(0)</b>으로 고정한다.<br>육지 · 나무 · 정반사 · 그림자가 녹조로 잡힌 곳에.' },
  ignore: { st: ST.IGNORE, key: 'x', name: '학습 제외', col: '#ffffff',
    ex: '<b>학습·평가에서 제외(255)</b>된다.<br>땅↔물 · 스컴↔땅 <b>경계를 두껍게</b> 칠해 애매한 화소를 뺀다.' },
  auto:   { st: ST.AUTO, key: 'r', name: '자동 (임계값)', col: '#5e5e63',
    ex: '칠한 걸 지운다 → <b>NDCI 임계값 규칙</b>으로 되돌아간다.<br>임계 위=녹조, 아래=없음.' },
};

/* 배경 — 왼쪽에서 고르면 양쪽이 같이 바뀐다 */
const BG = [['자연색 RGB', 0], ['Red', 1], ['RedEdge', 2], ['위색 (NIR)', 3]];

const HINT = {
  hand: '끌어서 화면을 옮긴다', brush: '오른쪽에서 칠한다',
  lasso: '자유롭게 감싸고 놓으면 안쪽이 칠해진다',
  poly: '점을 찍어 잇는다 · 더블클릭 또는 Enter 로 닫기 · Esc 취소',
  rect: '끌어서 놓으면 사각형이 한 번에 칠해진다',
  fill: '경계로 둘러싸인 안쪽을 한 번에 채운다 (페인트 통)',
};

const S = {
  date: null, caps: [], idx: 0, cap: null,
  brush: 'yes', tool: 'brush', shape: 1, radius: 16,
  peek: false, showOrig: false, dirty: false, undo: [], redo: [],
  view: { x0: 0, y0: 0, scale: 1 }, thresh: 0.10,
  path: null, poly: null, drag: false, pan: null, mouse: null, pre: null,
  mode: 'picker',        // picker | work | grid — 단축키가 이걸로 갈린다
  from: 'picker',        // 편집 화면을 어디서 열었나 (돌아갈 곳)
};
let RL = null, RR = null;

/* ══════════ 촬영일 ══════════ */
const sleep = ms => new Promise(r => setTimeout(r, ms));
const algaeCls = a => a >= 25 ? 'hi' : a >= 8 ? 'mid' : a >= 1 ? 'lo' : 'no';

async function boot() {
  const [dates, raws] = await Promise.all([
    fetch('/api/dates').then(r => r.json()).catch(() => []),
    fetch('/api/raw').then(r => r.json()).catch(() => []),
  ]);

  /* ① 전처리 끝난 촬영일 — 누르면 바로 라벨링 */
  const list = $('#dateList'); list.innerHTML = '';
  for (const d of dates) {
    const el = document.createElement('div');
    el.className = 'date-card';
    el.innerHTML = `<div><div class="d">${d.date}</div>
      <div class="m">${d.captures}캡처 · 라벨 완료 <b>${d.done}</b></div></div>
      <div class="bar"><i style="width:${d.captures ? 100 * d.done / d.captures : 0}%"></i></div>
      <span class="chip ${algaeCls(d.algae)}">녹조 ${d.algae.toFixed(1)}% · ${d.algae_tag}</span>`;
    el.onclick = () => openDate(d.date);
    list.appendChild(el);
  }
  $('#nReady').textContent = dates.length ? `${dates.length}개` : '';
  $('#secReady').classList.toggle('hidden', !dates.length);

  /* ② 원본 촬영일 — 여기서 전처리를 돌린다 (진행률 표시) */
  const rl = $('#rawList'); rl.innerHTML = '';
  for (const r of raws) {
    const ok = r.preprocessed > 0;
    const el = document.createElement('div');
    el.className = 'date-card raw' + (ok ? ' ok' : '');
    el.innerHTML = `<div class="rawinfo">
        <div class="d">${r.date}</div>
        <div class="m">원본 ${r.raw_captures}장 · ${ok
          ? `전처리됨 <b>${r.preprocessed}</b>캡처` : '전처리 필요'}</div>
        <div class="prog hidden"><div class="pbar"><i></i></div><div class="ptxt"></div></div>
      </div>
      <span class="chip ${algaeCls(r.algae)}">녹조 ${r.algae.toFixed(1)}% · ${r.algae_tag}</span>
      <button class="pill ${ok ? '' : 'primary'} btn-pre">${ok ? '다시 전처리' : '전처리 시작'}</button>`;
    el.querySelector('.btn-pre').onclick = e => { e.stopPropagation(); startPre(r.date, el); };
    rl.appendChild(el);
    if (r.job && r.job.state === 'running') pollJob(r.date, el);   // 새로고침해도 이어서 표시
  }
  $('#nRaw').textContent = raws.length ? `${raws.length}개` : '';
  $('#secRaw').classList.toggle('hidden', !raws.length);

  reviewCard();

  const empty = !dates.length && !raws.length;
  $('#pickEmpty').classList.toggle('hidden', !empty);
  if (empty) $('#pickEmpty').textContent =
    '전처리된 데이터도, 원본 촬영일 폴더도 찾지 못했다. webapp 을 --root(결과) · --raw(원본) 경로와 함께 실행할 것.';
}

async function startPre(date, el) {
  const btn = el.querySelector('.btn-pre');
  btn.disabled = true; btn.textContent = '시작 중…';
  let j;
  try { j = await fetch(`/api/preprocess/${date}`, { method: 'POST' }).then(r => r.json()); }
  catch { btn.disabled = false; btn.textContent = '전처리 시작'; return toast('시작 실패'); }
  if (j.state === 'busy') {
    toast(j.msg || '다른 전처리가 진행 중이다');
    btn.disabled = false; btn.textContent = '전처리 시작';
    return;
  }
  pollJob(date, el);
}

const STAGE = { start: '준비 중', index: '촬영시각으로 캡처 묶는 중', align: '밴드 정합 계산 중',
  capture: '캡처 처리', done: '완료', error: '오류' };

async function pollJob(date, el) {
  const wrap = el.querySelector('.prog'), bar = el.querySelector('.pbar'),
        fill = el.querySelector('.pbar i'), txt = el.querySelector('.ptxt'),
        btn = el.querySelector('.btn-pre');
  wrap.classList.remove('hidden');
  btn.disabled = true; btn.textContent = '전처리 중…';
  for (;;) {
    let j;
    try { j = await fetch(`/api/job/${date}`).then(r => r.json()); }
    catch { await sleep(900); continue; }

    if (j.state === 'error') {
      wrap.classList.add('err'); bar.classList.remove('indet'); fill.style.width = '100%';
      txt.textContent = `오류 — ${j.error || j.msg || ''}`;
      btn.disabled = false; btn.textContent = '다시 시도';
      return;
    }
    const pct = j.total ? Math.round(100 * j.done / j.total) : null;
    bar.classList.toggle('indet', pct === null);          // 단계 시작 전엔 불확정 막대
    fill.style.width = (pct === null ? 100 : pct) + '%';
    if (j.state === 'done') {
      bar.classList.remove('indet'); fill.style.width = '100%';
      txt.textContent = j.msg || '완료';
      await sleep(800);
      return boot();                                      // 목록 새로고침 → 라벨링 가능으로 이동
    }
    txt.textContent = pct === null
      ? `${STAGE[j.stage] || '준비 중'}…`
      : `${STAGE[j.stage] || ''}  ${j.done} / ${j.total}  (${pct}%)`;
    await sleep(700);
  }
}

async function openDate(date) {
  S.from = 'picker';
  await openWork(date, null);
}

/* 편집 화면 열기 — 촬영일 선택·격자 양쪽에서 쓴다.
   ★ 순서가 중요하다: #work 를 먼저 보이고 나서 loadCap 을 부른다.
     fit() 이 wrapR.clientWidth 를 읽는데 display:none 이면 0 이 들어와 뷰가 깨진다. */
async function openWork(date, cid) {
  await loadReview().catch(() => {});     // 저장된 라벨 수치를 옆에 띄우기 위해 (1회만 로드)
  if (S.date !== date || !S.caps.length) {
    S.date = date;
    S.caps = await (await fetch(`/api/captures/${date}`)).json();
  }
  let i = 0;
  if (cid) { const k = S.caps.findIndex(c => c.cid === cid); if (k >= 0) i = k; }
  S.mode = 'work';
  $('#picker').classList.add('hidden');
  $('#grid').classList.add('hidden');
  $('#work').classList.remove('hidden');
  $('#dateName').textContent = date;
  if (!RR) initGL();
  await loadCap(i);
}

/* ══════════ 캡처 ══════════ */
async function loadCap(i) {
  if (S.dirty) await save(true);
  S.idx = (i + S.caps.length) % S.caps.length;
  const cid = S.caps[S.idx].cid, base = `/api/cap/${S.date}/${cid}`;
  const bin = async (u, T) => new T(await (await fetch(u)).arrayBuffer());
  const [info, bands, valid, edit] = await Promise.all([
    (await fetch(base + '/info')).json(),
    bin(base + '/bands', Uint16Array), bin(base + '/valid', Uint8Array),
    bin(base + '/edit', Uint8Array),
  ]);
  S.cap = { ...info, bands, valid, edit: Uint8Array.from(edit) };
  // NDCI 를 한 번 계산해 둔다 (라벨 카운트·커서 표시용). 셰이더는 별도로 밴드에서 계산.
  const N = info.w * info.h, s = info.bandScale, nd = new Float32Array(N);
  for (let k = 0; k < N; k++) {
    const R = bands[2 * N + k] * s, RE = bands[3 * N + k] * s, d = RE + R;
    nd[k] = d > 1e-9 ? (RE - R) / d : 0;
  }
  S.cap.ndci = nd;
  S.undo = []; S.redo = []; S.poly = null; S.path = null;
  $('#sThresh').value = info.threshold;
  $('#sAlpha').value = Math.round((info.alpha ?? 0.55) * 100);
  S.thresh = info.threshold;
  // 판정 기준 — 절대 NDCI 값이 아니라 '그 날 물 화소 상위 몇 %' 로 읽는다
  S.ndciQ = info.ndciQ || {};
  S.pHi = info.pHi ?? 95;
  S.pLo = info.pLo ?? 85;
  syncSliders();
  RL.setCapture(S.cap); RR.setCapture(S.cap);
  fit();
  buildCapList();
  $('#capName').textContent = `IMG_${cid}`;
  $('#capIdx').textContent = `${S.idx + 1} / ${S.caps.length}`;
  markDirty(false); counts();
}

function buildCapList() {
  const el = $('#capList'); el.innerHTML = '';
  S.caps.forEach((c, i) => {
    const d = document.createElement('div');
    d.className = 'cap-item' + (c.done ? ' done' : '') + (i === S.idx ? ' on' : '');
    d.innerHTML = `<span class="dot"></span><span>IMG_${c.cid}</span>` +
      (c.edited ? `<span class="n">${Math.round(c.edited / 1000)}k</span>` : '');
    d.onclick = () => loadCap(i);
    el.appendChild(d);
  });
  const done = S.caps.filter(c => c.done).length;
  $('#sideProg').textContent = `${done} / ${S.caps.length}`;
  // 선택 캡처를 목록 '안에서만' 스크롤 (scrollIntoView 는 패널 전체를 밀어 붓 팔레트를 가린다)
  const on = el.querySelector('.on');
  if (on) el.scrollTop = Math.max(0, on.offsetTop - el.clientHeight / 2 + on.offsetHeight / 2);
}

/* ══════════════════════════════════════════════════════════════
   격자 검수 — 5,200장 전수 육안

   한 장씩 열면 장당 5초라도 8시간이다. 그래서 여기서는
     ① 저장된 라벨을 그린 썸네일(180×132 webp)을 한 화면에 수십 장 깔고
     ② Space 한 번에 '정상 + 다음' 으로 넘기고
     ③ 이상한 것만 Enter 로 편집 화면에 열어 붓으로 고친다.

   썸네일·의심도 순서는 make_review_index.py 가 미리 만들어 둔 것을 그대로 쓴다.
   판정은 서버(review_state.json)에 바로 적혀 껐다 켜도 이어서 한다.
   ══════════════════════════════════════════════════════════════ */
const AXTXT = {
  C1: '물가 띠 — 물/육지 경계에 붙은 실선',
  C2: '고립 물체 — 물 한가운데 섬을 녹조로 찍었을 가능성',
  C3: '가장자리 — 정합 crop 잔재가 녹조로',
  C4: '파편 — 1~2px 실오라기·잔조각',
  C5: '경계선 — 임계 바로 위라 근거가 약함',
  C6: '제외 과다 — 정반사·헤이즈 의심',
  C7: '불안정 — 조각정리가 많이 버림',
};

const G = {
  all: [], map: {}, view: [], dates: [], judge: {},
  page: 0, per: 120, cur: 0, size: 180,
  sort: 'sus', date: '', filt: 'all',
  undo: [], pend: {}, tmr: null, loaded: false,
  seen: new Set(), seenTmr: 0, seenBound: 0,   // 화면에 통째로 뜬 적 있는 타일 (Shift+Space 가 이것만 처리)
};
const gKey = f => f.d + '/' + f.c;
const gPct = v => (v * 100 < 0.01 && v > 0) ? '<0.01%' : (v * 100).toFixed(2) + '%';

async function loadReview() {
  if (G.loaded) return true;
  const [idx, st] = await Promise.all([
    fetch('/api/review/index').then(r => r.json()).catch(() => ({})),
    fetch('/api/review/state').then(r => r.json()).catch(() => ({ 판정: {} })),
  ]);
  if (!idx['있음']) { G.note = idx['안내'] || '검수 색인이 없다'; return false; }
  G.all = idx['프레임']; G.dates = idx['촬영일'] || []; G.stale = idx['옛썸네일'] || 0;
  G.judge = st['판정'] || {};
  G.map = {};
  G.all.forEach(f => G.map[gKey(f)] = f);
  G.loaded = true;
  return true;
}

async function openGrid() {
  if (S.dirty) await save(true);
  if (!await loadReview()) return toast(G.note || '검수 색인이 없다');
  S.mode = 'grid';
  $('#picker').classList.add('hidden');
  $('#work').classList.add('hidden');
  $('#grid').classList.remove('hidden');
  if (!$('#gDate').options.length) {
    const sel = $('#gDate');
    sel.add(new Option(`전체 (${G.all.length.toLocaleString()}장)`, ''));
    for (const d of G.dates) sel.add(new Option(`${d.date} · ${d.frames}장`, d.date));
  }
  gridBuild();
}

function closeGrid() {
  gFlush();
  S.mode = 'picker';
  $('#grid').classList.add('hidden');
  $('#picker').classList.remove('hidden');
  boot();
}

/* 필터·정렬 적용 → 현재 보고 있는 목록(G.view) 재계산 */
function gridBuild(keepKey) {
  const j = G.judge;
  G.view = G.all.filter(f => {
    if (G.date && f.d !== G.date) return false;
    const v = j[gKey(f)] || 0;
    return G.filt === 'all' ? true : G.filt === 'todo' ? !v : G.filt === 'ok' ? v === 1 : v === 2;
  });
  if (G.sort === 'date') G.view.sort((a, b) => a.d === b.d ? (a.c < b.c ? -1 : 1) : (a.d < b.d ? -1 : 1));
  else if (G.sort === 'algae') G.view.sort((a, b) => b.pa - a.pa);
  else G.view.sort((a, b) => a.o - b.o);

  G.per = G.size >= 240 ? 60 : 120;
  let cur = 0;
  if (keepKey) { const k = G.view.findIndex(f => gKey(f) === keepKey); if (k >= 0) cur = k; }
  G.cur = Math.min(Math.max(cur, 0), Math.max(0, G.view.length - 1));
  G.page = Math.floor(G.cur / G.per);
  gridRender();
}

function gridRender() {
  const wrap = $('#gridWrap');
  wrap.style.setProperty('--tw', G.size + 'px');
  const nPage = Math.max(1, Math.ceil(G.view.length / G.per));
  G.page = Math.min(Math.max(G.page, 0), nPage - 1);
  const a = G.page * G.per, b = Math.min(a + G.per, G.view.length);

  let h = '';
  for (let i = a; i < b; i++) {
    const f = G.view[i], v = G.judge[gKey(f)] || 0;
    const tip = `${f.d} / IMG_${f.c}\n녹조 ${f.n.toLocaleString()}px` +
      ` (학습화소의 ${(f.pa * 100).toFixed(2)}%)\n학습 제외 ${(f.pi * 100).toFixed(1)}%\n` +
      (f.ax ? `의심 축 ${f.ax} — ${AXTXT[f.ax]}\n` : '어느 축에도 안 걸림\n') +
      `의심도 ${f.o.toLocaleString()}위 / 5,200`;
    h += `<div class="tile${v ? ' j' + v : ''}${i === G.cur ? ' cur' : ''}${f.old ? ' old' : ''}"
      data-i="${i}" data-k="${gKey(f)}" title="${tip}${f.old ? '\n⚠ 이 그림은 지금 저장된 라벨보다 옛것이다' : ''}">
      <img class="th" loading="lazy" width="180" height="132" alt=""
           src="/api/review/thumb/${f.d}/${f.t}">
      ${f.ax ? `<span class="tax ${f.ax}">${f.ax}</span>` : ''}
      ${f.old ? '<span class="told" title="라벨이 밖에서 바뀌었다">옛그림</span>' : ''}
      <span class="tjm">${v === 1 ? '✓' : v === 2 ? '!' : ''}</span>
      <div class="tbar"><b>${f.d}</b><span>${f.c}</span>
        <em title="녹조 화소 ${f.n.toLocaleString()}">${gPct(f.pa)}</em></div>
      <div class="tact">
        <button data-j="1" title="정상 (1)">정상</button>
        <button data-j="2" title="문제 (2)">문제</button>
        <button data-j="9" title="편집 화면에서 열기 (Enter)">열기</button>
      </div></div>`;
  }
  wrap.innerHTML = h || '<div class="gempty">이 조건에 맞는 프레임이 없다.</div>';
  if (!G.seenBound) {                    // 스크롤할 때마다 '본 것' 을 갱신 (한 번만 붙인다)
    G.seenBound = 1;
    wrap.addEventListener('scroll', gridSeenSoon, { passive: true });
    addEventListener('resize', gridSeenSoon);
  }

  // 밖에서 라벨이 바뀐 프레임이 있으면 숨기지 말고 말한다 (조용한 옛그림 방지)
  const sw = $('#gStale');
  sw.classList.toggle('hidden', !G.stale);
  if (G.stale) sw.innerHTML = `⚠ <b>${G.stale.toLocaleString()}장</b>의 썸네일이 지금 저장된 라벨보다 옛것이다` +
    ` (이 앱 밖에서 라벨이 바뀌었다 — 옛 창·restore_labels.py·zip 반입).` +
    ` 그 칸에는 <b>옛그림</b> 표시가 붙는다. 다시 만들려면:` +
    ` <code>uv run python apps/algae_labeler/tools/make_review_index.py --workers 12</code>`;

  $('#gPage').textContent = `${G.page + 1} / ${nPage} 페이지  ·  ${(a + 1).toLocaleString()}–${b.toLocaleString()} / ${G.view.length.toLocaleString()}`;
  $('#gCount').textContent = `${G.view.length.toLocaleString()}장 표시  ·  전체 ${G.all.length.toLocaleString()}장`;
  gridProg();
  gridScrollCur();
  gridMarkSeen();          // 지금 화면에 뜬 것을 즉시 '봤다' 로 기록
}

function gridProg() {
  const tot = G.all.length || 1;
  let ok = 0, bad = 0;
  for (const k in G.judge) { if (G.judge[k] === 1) ok++; else if (G.judge[k] === 2) bad++; }
  const done = ok + bad;
  $('#gBar').style.width = (100 * ok / tot) + '%';
  $('#gBarBad').style.width = (100 * bad / tot) + '%';
  $('#gProg').innerHTML = `검수 <b>${done.toLocaleString()}</b> / ${tot.toLocaleString()}` +
    ` (${(100 * done / tot).toFixed(1)}%)　·　정상 ${ok.toLocaleString()}　·　` +
    `<i class="bad">문제 ${bad.toLocaleString()}</i>　·　남은 ${(tot - done).toLocaleString()}장`;
}

function gridScrollCur() {
  const el = $('#gridWrap').querySelector('.tile.cur');
  if (!el) return;
  const w = $('#gridWrap'), top = el.offsetTop, bot = top + el.offsetHeight;
  if (top < w.scrollTop) w.scrollTop = top - 8;
  else if (bot > w.scrollTop + w.clientHeight) w.scrollTop = bot - w.clientHeight + 8;
}

function gridCols() {
  const c = getComputedStyle($('#gridWrap')).gridTemplateColumns;
  return Math.max(1, (c || '').split(' ').filter(s => s).length);
}

/* 커서 이동 — 페이지 경계를 넘으면 페이지도 같이 넘어간다 */
function gridMove(d) {
  if (!G.view.length) return;
  const n = Math.min(Math.max(G.cur + d, 0), G.view.length - 1);
  if (n === G.cur) return;
  const oldPage = Math.floor(G.cur / G.per);
  G.cur = n;
  const p = Math.floor(n / G.per);
  if (p !== oldPage) { G.page = p; return gridRender(); }
  const w = $('#gridWrap');
  w.querySelectorAll('.tile.cur').forEach(e => e.classList.remove('cur'));
  const el = w.querySelector(`.tile[data-i="${n}"]`);
  if (el) el.classList.add('cur');
  gridScrollCur();
}

/* 판정 — 값 1정상 2문제 0지움. 서버 저장은 모아서(400ms) 보낸다. */
function gridJudge(i, v, batch) {
  const f = G.view[i];
  if (!f) return;
  const k = gKey(f), prev = G.judge[k] || 0;
  if (prev === v) v = 0;                       // 같은 걸 또 누르면 판정 지움
  if (prev === v) return;
  if (!batch) G.undo.push([[k, prev]]);
  else batch.push([k, prev]);
  gridSet(k, v);
}

function gridSet(k, v) {
  if (v) G.judge[k] = v; else delete G.judge[k];
  G.pend[k] = v;
  clearTimeout(G.tmr);
  G.tmr = setTimeout(gFlush, 400);
  const idx = G.view.findIndex(f => gKey(f) === k);
  const el = $('#gridWrap').querySelector(`.tile[data-i="${idx}"]`);
  if (el) {
    el.classList.remove('j1', 'j2');
    if (v) el.classList.add('j' + v);
    el.querySelector('.tjm').textContent = v === 1 ? '✓' : v === 2 ? '!' : '';
  }
  gridProg();
}

/* 화면에 실제로 다 보인 적 있는 타일만 기록한다.

   한 페이지는 120장인데 1920x1080 에서 완전히 보이는 것은 54장뿐이다(실측).
   페이지 전체를 '정상' 으로 찍으면 **눈에 뜬 적 없는 66장이 검수 완료로 기록된다** —
   전수 육안 검수라는 전제가 그 자리에서 깨진다. 그래서 본 것만 센다.

   IntersectionObserver 로 만들었다가 위치 계산으로 바꿨다 — 창이 화면에 안 그려지는 상태
   (원격·백그라운드 탭)에서는 관찰자 콜백이 아예 안 돌아 G.seen 이 영원히 비고,
   그러면 Shift+Space 가 아무것도 못 한다. 직접 재면 그 조건에서도 정확하다. */
function gridMarkSeen() {
  const w = $('#gridWrap');
  const wr = w.getBoundingClientRect();
  for (const t of w.querySelectorAll('.tile')) {
    const r = t.getBoundingClientRect();
    if (r.top >= wr.top - 1 && r.bottom <= wr.bottom + 1) G.seen.add(t.dataset.k);
  }
}

/* 스크롤 중에 매번 재면 무거우니 50ms 로 묶는다.
   requestAnimationFrame 을 쓰면 안 된다 — 창이 화면에 안 그려질 때 콜백이 통째로 멈춰
   스크롤해도 '봤다' 가 기록되지 않는다(실측: rAF 판은 스크롤 후에도 54 그대로). */
function gridSeenSoon() {
  if (G.seenTmr) return;
  G.seenTmr = setTimeout(() => { G.seenTmr = 0; gridMarkSeen(); }, 50);
}

function gridPageOk() {
  gridMarkSeen();          // ★ 누르는 그 순간의 화면을 먼저 반영한다.
                           //   스크롤 이벤트에만 기대면 이벤트가 안 오는 환경에서
                           //   '스크롤했는데도 안 본 것으로 남는' 반대 오류가 난다.
  const a = G.page * G.per, b = Math.min(a + G.per, G.view.length);
  const batch = [];
  let unseen = 0;
  for (let i = a; i < b; i++) {
    const k = gKey(G.view[i]);
    if (G.judge[k] || 0) continue;
    if (!G.seen.has(k)) { unseen++; continue; }       // 아직 눈에 안 뜬 것은 건드리지 않는다
    batch.push([k, 0]); gridSet(k, 1);
  }
  if (!batch.length) {
    return toast(unseen ? `아직 화면에 안 뜬 ${unseen}장이 남았다 — 스크롤해서 보고 다시 누를 것`
                        : '이 페이지는 이미 다 봤다');
  }
  G.undo.push(batch);
  toast(`${batch.length}장 정상 표시` + (unseen ? ` · 안 본 ${unseen}장은 남겨뒀다` : ''));
}

function gridUndo() {
  const b = G.undo.pop();
  if (!b) return toast('되돌릴 판정이 없다');
  for (const [k, v] of b) gridSet(k, v);
  toast(`${b.length}건 되돌림`);
}

async function gFlush() {
  const items = G.pend;
  if (!Object.keys(items).length) return;
  G.pend = {};
  try {
    const r = await fetch('/api/review/state',
      { method: 'POST', body: JSON.stringify({ '판정': items }) });
    if (!r.ok) throw 0;
    // 서버가 200 으로 거절할 수 있다 (판정 파일이 깨져 덮어쓰기를 거부한 경우).
    // 여기서 안 보면 "저장됐다" 고 믿고 8시간을 더 하게 된다.
    const j = await r.json().catch(() => ({ ok: true }));
    if (j.ok === false) { alert('판정이 저장되지 않았다\n\n' + (j.error || '')); throw 0; }
  } catch {
    // 실패한 것을 되돌려 넣고 **스스로 다시 시도한다**. 재시도 타이머가 없으면
    // 마지막 판정이 실패했을 때 다음 조작이 있을 때까지 그대로 사라진다.
    Object.assign(items, G.pend); G.pend = items;      // 나중 값이 이긴다
    clearTimeout(G.tmr);
    G.tmr = setTimeout(gFlush, 2000);
    toast('판정 저장 실패 — 2초 뒤 다시 시도한다');
  }
}

/* 저장 후 라벨이 바뀌면 그 칸 썸네일을 새 서명으로 갈아끼운다 (격자가 옛 그림을 안 보게) */
function gridPatch(date, cid, q) {
  if (!q) return;
  const f = G.map[date + '/' + cid];
  if (!f) return;
  Object.assign(f, q);
  const idx = G.view.indexOf(f);
  const img = idx >= 0 && $('#gridWrap').querySelector(`.tile[data-i="${idx}"] img`);
  if (img) img.src = `/api/review/thumb/${f.d}/${f.t}`;
}

function gridKey(e) {
  const k = e.key.toLowerCase();
  if (e.ctrlKey || e.metaKey) {
    if (k === 'z') { e.preventDefault(); gridUndo(); }
    return;
  }
  if (e.key === ' ') {
    e.preventDefault();
    if (e.shiftKey) return gridPageOk();
    gridJudge(G.cur, 1); return gridMove(1);
  }
  if (k === 'arrowright') { e.preventDefault(); return gridMove(1); }
  if (k === 'arrowleft') { e.preventDefault(); return gridMove(-1); }
  if (k === 'arrowdown') { e.preventDefault(); return gridMove(gridCols()); }
  if (k === 'arrowup') { e.preventDefault(); return gridMove(-gridCols()); }
  if (k === 'pagedown') { e.preventDefault(); G.page++; G.cur = Math.min(G.page * G.per, G.view.length - 1); return gridRender(); }
  if (k === 'pageup') { e.preventDefault(); G.page--; G.cur = Math.max(G.page * G.per, 0); return gridRender(); }
  if (k === 'home') { G.page = 0; G.cur = 0; return gridRender(); }
  if (k === 'end') { G.cur = G.view.length - 1; G.page = Math.floor(G.cur / G.per); return gridRender(); }
  if (k === 'enter') return gridOpen(G.cur);
  if (k === '1') return gridJudge(G.cur, 1);
  if (k === '2') return gridJudge(G.cur, 2);
  if (k === '0') return gridJudge(G.cur, 0);
  if (k === 'g' || k === 'escape') return closeGrid();
  if (k === '?' || k === '/') $('#help').classList.toggle('hidden');
}

async function gridOpen(i) {
  const f = G.view[i];
  if (!f) return;
  G.cur = i;
  S.from = 'grid';
  gFlush();
  await openWork(f.d, f.c);
}

function bindGrid() {
  const wrap = $('#gridWrap');
  wrap.addEventListener('click', e => {
    const tile = e.target.closest('.tile');
    if (!tile) return;
    const i = +tile.dataset.i;
    G.cur = i;
    wrap.querySelectorAll('.tile.cur').forEach(x => x.classList.remove('cur'));
    tile.classList.add('cur');
    const btn = e.target.closest('button[data-j]');
    if (btn) {
      const j = +btn.dataset.j;
      return j === 9 ? gridOpen(i) : gridJudge(i, j);
    }
    gridJudge(i, 1);            // 그림을 그냥 누르면 = 정상 (대부분이 이 경우다)
  });
  wrap.addEventListener('dblclick', e => {
    const tile = e.target.closest('.tile');
    if (tile) gridOpen(+tile.dataset.i);
  });

  const keep = () => G.view.length ? gKey(G.view[G.cur]) : null;
  const sel = (id, set) => $(id).addEventListener('change', e => {
    const k = keep(); set(e.target.value); e.target.blur(); gridBuild(k);
  });
  sel('#gSort', v => G.sort = v);
  sel('#gDate', v => G.date = v);
  sel('#gFilt', v => G.filt = v);
  sel('#gSize', v => G.size = +v);

  $('#gPrev').onclick = () => { G.page--; G.cur = Math.max(G.page * G.per, 0); gridRender(); };
  $('#gNext').onclick = () => { G.page++; G.cur = Math.min(G.page * G.per, G.view.length - 1); gridRender(); };
  $('#gAllOk').onclick = gridPageOk;
  $('#gUndo').onclick = gridUndo;
  $('#gBack').onclick = closeGrid;
  $('#gHelp').onclick = () => $('#help').classList.remove('hidden');
  $('#cardReview').onclick = openGrid;
}

/* 촬영일 선택 화면의 검수 진행률 카드 */
async function reviewCard() {
  const ok = await loadReview();
  if (!ok) {
    $('#reviewSub').textContent = '색인이 없다 — make_review_index.py 를 먼저 돌릴 것';
    $('#reviewChip').textContent = '준비 안 됨';
    $('#cardReview').classList.add('off');
    return;
  }
  let done = 0, bad = 0;
  for (const k in G.judge) { done++; if (G.judge[k] === 2) bad++; }
  const tot = G.all.length;
  $('#reviewSub').innerHTML =
    `${tot.toLocaleString()}장 중 <b>${done.toLocaleString()}</b>장 검수 · 문제 <b>${bad.toLocaleString()}</b>장 · 남은 ${(tot - done).toLocaleString()}장`;
  $('#reviewBar').style.width = (100 * done / tot) + '%';
  $('#reviewChip').textContent = `${(100 * done / tot).toFixed(1)}%`;
}

/* ══════════ 렌더 ══════════ */
function initGL() {
  RL = new Renderer($('#cvL'), 0);
  RR = new Renderer($('#cvR'), 1);
  const sel = $('#bgSel');
  BG.forEach(([n, v]) => sel.add(new Option(n, v)));
  sel.value = 0;                     // 자연색 RGB (왼쪽=RGB, 오른쪽=RGB+라벨). 필요하면 RedEdge/위색으로 바꿔 대비를 본다
  sel.onchange = render;
  new ResizeObserver(render).observe($('#wrapL'));
  new ResizeObserver(render).observe($('#wrapR'));
  bindCanvas($('#wrapL'), false);
  bindCanvas($('#wrapR'), true);
}

function render() {
  if (!S.cap || !RR) return;
  const bg = +$('#bgSel').value;
  const alpha = (S.peek || S.showOrig) ? 0 : +$('#sAlpha').value / 100;   // 원본 보기·꾹(\) → 오버레이 끔
  RL.setView(S.view); RR.setView(S.view);
  RL.setParams({ bg, alpha: 0, thresh: S.thresh });
  RR.setParams({ bg, alpha, thresh: S.thresh });
  RL.draw(); RR.draw();
  drawOverlay();
  $('#zoom').textContent =
    `확대 ${S.view.scale.toFixed(1)}×　·　${['■', '●'][S.shape]} ${S.radius}px　·　되돌리기 ${S.undo.length}`;
}

/* 붓 커서 · 올가미 · 다각형 미리보기 (오른쪽 캔버스 위 SVG) */
function drawOverlay() {
  const ovl = $('#ovl'), col = BRUSH[S.brush].col;
  const box = $('#wrapR').getBoundingClientRect();
  const P = p => [(p.x - S.view.x0) * S.view.scale, (p.y - S.view.y0) * S.view.scale];
  let h = '';

  if (S.path && S.path.length > 1) {
    const d = S.path.map((p, i) => (i ? 'L' : 'M') + P(p).map(v => v.toFixed(1)).join(' ')).join(' ');
    h += `<path d="${d} Z" stroke="${col}"/>`;
  }
  if (S.poly && S.poly.length) {
    const pts = S.poly.slice();
    if (S.mouse) pts.push(S.mouse.img);
    const d = pts.map((p, i) => (i ? 'L' : 'M') + P(p).map(v => v.toFixed(1)).join(' ')).join(' ');
    h += `<path d="${d} Z" stroke="${col}"/>`;
    h += S.poly.map(p => { const [x, y] = P(p); return `<circle cx="${x}" cy="${y}" r="3.5" fill="${col}"/>`; }).join('');
  }
  if (S.rect0 && S.mouse) {
    const [t, b, l, r] = snapRect(S.rect0.y, S.mouse.img.y, S.rect0.x, S.mouse.img.x);
    const [x, y] = P({ x: l, y: t });
    h += `<rect x="${x}" y="${y}" width="${(r - l) * S.view.scale}" height="${(b - t) * S.view.scale}" stroke="${col}"/>`;
  }
  if (S.tool === 'brush' && S.mouse && !S.pan) {
    const [x, y] = [S.mouse.cx - box.left, S.mouse.cy - box.top];
    const r = S.radius * S.view.scale;
    h += S.shape === 1
      ? `<circle cx="${x}" cy="${y}" r="${r}" fill="none" stroke="${col}" stroke-width="2"/>`
      : `<rect x="${x - r}" y="${y - r}" width="${2 * r}" height="${2 * r}" fill="none" stroke="${col}" stroke-width="2"/>`;
  }
  ovl.innerHTML = h;
}

/* ══════════ 뷰 — 확대·이동 한계 ══════════ */
function viewMetrics() {
  const wrap = $('#wrapR');
  const cw = wrap.clientWidth || 1, ch = wrap.clientHeight || 1;
  const W = S.cap ? S.cap.w : 1, H = S.cap ? S.cap.h : 1;
  return { cw, ch, W, H, fit: Math.min(cw / W, ch / H) };
}
function clampScale() {
  const { fit } = viewMetrics();
  S.view.scale = Math.min(Math.max(S.view.scale, fit * 0.9), 80);
}
function clampPan() {
  const { cw, ch, W, H } = viewMetrics(), sc = S.view.scale;
  const vw = cw / sc, vh = ch / sc;
  S.view.x0 = (W <= vw) ? (W - vw) / 2 : Math.min(Math.max(S.view.x0, 0), W - vw);
  S.view.y0 = (H <= vh) ? (H - vh) / 2 : Math.min(Math.max(S.view.y0, 0), H - vh);
}
function clampView() { clampScale(); clampPan(); }

function fit() {
  const { cw, ch, W, H } = viewMetrics();
  const s = Math.min(cw / W, ch / H) * 0.98;
  S.view = { scale: s, x0: (W - cw / s) / 2, y0: (H - ch / s) / 2 };
  clampView(); render();
}

/* ══════════ 영역 계산 ══════════ */
function snapRect(y0, y1, x0, x1) {
  const t = Math.min(y0, y1), b = Math.max(y0, y1) + 1;
  const l = Math.min(x0, x1), r = Math.max(x0, x1) + 1;
  return [Math.max(t, 0), Math.min(b, S.cap.h), Math.max(l, 0), Math.min(r, S.cap.w)];
}

function polyMask(pts) {
  const c = S.cap;
  let t = 1e9, b = -1e9, l = 1e9, r = -1e9;
  for (const p of pts) { t = Math.min(t, p.y); b = Math.max(b, p.y); l = Math.min(l, p.x); r = Math.max(r, p.x); }
  t = Math.max(0, Math.floor(t)); b = Math.min(c.h - 1, Math.ceil(b));
  l = Math.max(0, Math.floor(l)); r = Math.min(c.w - 1, Math.ceil(r));
  if (b < t || r < l) return null;
  const W = r - l + 1;
  const m = new Uint8Array(W * (b - t + 1));
  for (let y = t; y <= b; y++) {
    const xs = [];
    for (let i = 0; i < pts.length; i++) {
      const a = pts[i], q = pts[(i + 1) % pts.length];
      const yy = y + 0.5;
      if ((a.y <= yy && q.y > yy) || (q.y <= yy && a.y > yy))
        xs.push(a.x + (yy - a.y) / (q.y - a.y) * (q.x - a.x));
    }
    xs.sort((p, q) => p - q);
    for (let i = 0; i + 1 < xs.length; i += 2) {
      const x0 = Math.max(l, Math.ceil(xs[i] - 0.5)), x1 = Math.min(r, Math.floor(xs[i + 1] - 0.5));
      for (let x = x0; x <= x1; x++) m[(y - t) * W + (x - l)] = 1;
    }
  }
  return { t, b: b + 1, l, r: r + 1, m, W };
}

function brushBox(ix, iy) {
  const c = S.cap, r = S.radius;
  const t = Math.max(0, iy - r), b = Math.min(c.h, iy + r + 1);
  const l = Math.max(0, ix - r), rr = Math.min(c.w, ix + r + 1);
  return (t >= b || l >= rr) ? null : { t, b, l, r: rr };
}
function inBrush(x, y, ix, iy) {
  const r = S.radius, dx = x - ix, dy = y - iy;
  return S.shape === 1 ? dx * dx + dy * dy <= r * r : Math.abs(dx) <= r && Math.abs(dy) <= r;
}

/* ══════════ 칠하기 (edit 상태만 기록) ══════════ */
function applyRegion(t, b, l, r, test) {
  const c = S.cap, W = c.w, st = BRUSH[S.brush].st;
  const w = r - l, eS = new Uint8Array((b - t) * w);
  let hit = false;
  for (let y = t; y < b; y++) for (let x = l; x < r; x++) {
    const i = y * W + x, j = (y - t) * w + (x - l);
    if (!c.valid[i] || (test && !test(x, y))) { eS[j] = c.edit[i]; continue; }
    hit = true; c.edit[i] = st; eS[j] = st;
  }
  if (!hit) return;
  RR.updateRect(l, t, w, b - t, eS);
  markDirty(true);
}

function applyMask(mk) {
  applyRegion(mk.t, mk.b, mk.l, mk.r, (x, y) => mk.m[(y - mk.t) * mk.W + (x - mk.l)] === 1);
}

/* 붓 한 번 찍기 + 획 보간 — 점 사이를 이어 칠해 진짜 붓처럼 연속으로 그린다 (빠르게 그어도 안 끊김). */
function brushStamp(px, py) {
  const bx = brushBox(px, py);
  if (bx) applyRegion(bx.t, bx.b, bx.l, bx.r, (x, y) => inBrush(x, y, px, py));
}
function brushStroke(a, b) {
  const dx = b.x - a.x, dy = b.y - a.y, dist = Math.hypot(dx, dy);
  const n = Math.max(1, Math.ceil(dist / Math.max(1, S.radius * 0.5)));   // 붓 반경 절반 간격으로 촘촘히
  for (let i = 1; i <= n; i++)
    brushStamp(Math.round(a.x + dx * i / n), Math.round(a.y + dy * i / n));
}

/* 페인트 통 — 클릭한 화소와 같은 상태의 연결영역을 선택 상태로 채운다 (경계·무효가 둑). */
function floodFill(sx, sy) {
  const c = S.cap, W = c.w, H = c.h;
  if (sx < 0 || sy < 0 || sx >= W || sy >= H) return;
  const si = sy * W + sx;
  if (!c.valid[si]) return;
  const target = c.edit[si], repl = BRUSH[S.brush].st;
  if (target === repl) return;
  const stack = [si];
  let minx = sx, maxx = sx, miny = sy, maxy = sy, hit = false;
  while (stack.length) {
    const i = stack.pop();
    if (c.edit[i] !== target || !c.valid[i]) continue;
    c.edit[i] = repl; hit = true;
    const y = (i / W) | 0, x = i - y * W;
    if (x < minx) minx = x; if (x > maxx) maxx = x; if (y < miny) miny = y; if (y > maxy) maxy = y;
    if (x > 0) stack.push(i - 1); if (x < W - 1) stack.push(i + 1);
    if (y > 0) stack.push(i - W); if (y < H - 1) stack.push(i + W);
  }
  if (!hit) return;
  const bw = maxx - minx + 1, bh = maxy - miny + 1, eS = new Uint8Array(bw * bh);
  for (let y = miny; y <= maxy; y++) for (let x = minx; x <= maxx; x++)
    eS[(y - miny) * bw + (x - minx)] = c.edit[y * W + x];
  RR.updateRect(minx, miny, bw, bh, eS);
  markDirty(true);
}

/* ══════════ 되돌리기 ══════════ */
function strokeBegin() { S.pre = S.cap.edit.slice(); }
function strokeEnd() {
  if (!S.pre) return;
  const c = S.cap, W = c.w, H = c.h, pre = S.pre; S.pre = null;
  let t = H, b = -1, l = W, r = -1;
  for (let y = 0; y < H; y++) for (let x = 0; x < W; x++) {
    const i = y * W + x;
    if (c.edit[i] !== pre[i]) { if (y < t) t = y; if (y > b) b = y; if (x < l) l = x; if (x > r) r = x; }
  }
  if (b < 0) return;
  b++; r++;
  const w = r - l, e = new Uint8Array((b - t) * w);
  for (let y = t; y < b; y++) for (let x = l; x < r; x++) e[(y - t) * w + (x - l)] = pre[y * W + x];
  S.undo.push({ t, b, l, r, e }); S.redo = [];
  if (S.undo.length > 60) S.undo.shift();
  counts();
}

function snapshot(t, b, l, r) {
  const c = S.cap, W = c.w, w = r - l, e = new Uint8Array((b - t) * w);
  for (let y = t; y < b; y++) for (let x = l; x < r; x++) e[(y - t) * w + (x - l)] = c.edit[y * W + x];
  return { t, b, l, r, e };
}
function restore(s) {
  const c = S.cap, W = c.w, w = s.r - s.l;
  for (let y = s.t; y < s.b; y++) for (let x = s.l; x < s.r; x++) c.edit[y * W + x] = s.e[(y - s.t) * w + (x - s.l)];
  RR.updateRect(s.l, s.t, w, s.b - s.t, s.e);
}
function undo() { if (!S.undo.length) return; const s = S.undo.pop(); S.redo.push(snapshot(s.t, s.b, s.l, s.r)); restore(s); markDirty(true); counts(); render(); }
function redo() { if (!S.redo.length) return; const s = S.redo.pop(); S.undo.push(snapshot(s.t, s.b, s.l, s.r)); restore(s); markDirty(true); counts(); render(); }

/* ══════════ 마우스 ══════════ */
function bindCanvas(wrap, editable) {
  const toImgW = e => {
    const b = wrap.getBoundingClientRect();
    return { x: Math.floor(S.view.x0 + (e.clientX - b.left) / S.view.scale),
             y: Math.floor(S.view.y0 + (e.clientY - b.top) / S.view.scale) };
  };

  wrap.addEventListener('mousemove', e => {
    if (editable) { S.mouse = { cx: e.clientX, cy: e.clientY, img: toImgW(e) }; showCursor(S.mouse.img); }
    if (S.pan) {
      S.view.x0 = S.pan.x0 - (e.clientX - S.pan.cx) / S.view.scale;
      S.view.y0 = S.pan.y0 - (e.clientY - S.pan.cy) / S.view.scale;
      clampPan(); return render();
    }
    if (editable && S.drag) {
      const p = S.mouse.img;
      if (S.tool === 'brush') { if (S.lastBrush) brushStroke(S.lastBrush, p); else brushStamp(p.x, p.y); S.lastBrush = p; }
      else if (S.tool === 'lasso') {
        const last = S.path[S.path.length - 1];
        if (Math.abs(p.x - last.x) + Math.abs(p.y - last.y) > 1) S.path.push(p);
      }
    }
    render();
  });

  if (editable) wrap.addEventListener('mouseleave', () => { S.mouse = null; $('#cursor').textContent = ''; render(); });

  wrap.addEventListener('mousedown', e => {
    const panMode = e.button === 1 || e.ctrlKey || e.metaKey || S.space || S.tool === 'hand' || !editable;
    if (panMode) { S.pan = { cx: e.clientX, cy: e.clientY, x0: S.view.x0, y0: S.view.y0 }; e.preventDefault(); return; }
    if (e.button !== 0) return;
    const p = toImgW(e);
    if (S.tool === 'fill') { strokeBegin(); floodFill(p.x, p.y); strokeEnd(); return render(); }
    if (S.tool === 'poly') {
      if (!S.poly) { S.poly = []; strokeBegin(); }
      S.poly.push(p);
      return render();
    }
    S.drag = true;
    strokeBegin();
    if (S.tool === 'brush') { S.lastBrush = p; brushStamp(p.x, p.y); }
    else if (S.tool === 'lasso') S.path = [p];
    else if (S.tool === 'rect') S.rect0 = p;
    render();
  });

  if (editable) wrap.addEventListener('dblclick', () => { if (S.tool === 'poly') closePoly(); });

  wrap.addEventListener('wheel', e => {
    e.preventDefault();
    const b = wrap.getBoundingClientRect();
    const mx = e.clientX - b.left, my = e.clientY - b.top;
    const ix = S.view.x0 + mx / S.view.scale, iy = S.view.y0 + my / S.view.scale;
    S.view.scale *= (e.deltaY < 0 ? 1.15 : 1 / 1.15);
    clampScale();
    S.view.x0 = ix - mx / S.view.scale;
    S.view.y0 = iy - my / S.view.scale;
    clampPan();
    render();
  }, { passive: false });
}

window.addEventListener('mouseup', () => {
  if (S.pan) { S.pan = null; return; }
  if (!S.drag) return;
  S.drag = false; S.lastBrush = null;
  if (S.tool === 'lasso' && S.path && S.path.length > 2) {
    const mk = polyMask(S.path); if (mk) applyMask(mk);
    S.path = null;
  } else if (S.tool === 'rect' && S.rect0 && S.mouse) {
    const [t, b, l, r] = snapRect(S.rect0.y, S.mouse.img.y, S.rect0.x, S.mouse.img.x);
    applyRegion(t, b, l, r, null);
    S.rect0 = null;
  }
  strokeEnd();
  render();
});

function closePoly() {
  if (S.poly && S.poly.length > 2) { const mk = polyMask(S.poly); if (mk) applyMask(mk); }
  S.poly = null; strokeEnd(); render();
}

function showCursor(p) {
  const c = S.cap;
  if (!c || p.x < 0 || p.y < 0 || p.x >= c.w || p.y >= c.h) return $('#cursor').textContent = '';
  const i = p.y * c.w + p.x, nd = c.ndci[i], e = c.edit[i];
  let lab;
  if (!c.valid[i]) lab = '제외 (무효)';
  else if (e === ST.IGNORE) lab = '제외';
  else if (e === ST.NO) lab = '없음 (칠함)';
  else if (e === ST.YES) lab = '녹조 (칠함)';
  else lab = nd > S.thresh ? '녹조 (자동)' : '없음 (자동)';
  $('#cursor').textContent = `(${p.x}, ${p.y})   NDCI ${(nd >= 0 ? '+' : '') + nd.toFixed(3)}  →  ${lab}`;
}

/* ══════════ 저장 ══════════ */
function markDirty(v) {
  S.dirty = v;
  const b = $('#dirtyBadge');
  b.textContent = v ? '저장 안 됨' : (S.cap?.saved ? '저장됨' : '새 라벨');
  b.classList.toggle('dirty', v);
}
function counts() {
  const c = S.cap; if (!c) return;
  const e = c.edit, v = c.valid, nd = c.ndci, th = S.thresh;
  let y = 0, n = 0, g = 0;
  for (let i = 0; i < e.length; i++) {
    if (!v[i]) { g++; continue; }
    const s = e[i];
    const lab = s === ST.IGNORE ? 255 : s === ST.NO ? 0 : s === ST.YES ? 1 : (nd[i] > th ? 1 : 0);
    if (lab === 1) y++; else if (lab === 0) n++; else g++;
  }
  $('#cntYes').textContent = y.toLocaleString();
  $('#cntNo').textContent = n.toLocaleString();
  $('#cntIg').textContent = g.toLocaleString();
  savedNote(y, g);
}

/* 위 숫자는 '화면 오버레이' 기준이라 디스크에 저장된 라벨과 다르다.
   화면은 (7px 평균 NDCI > 임계) 만 보고, 저장 규칙(algae_rule.compute_label)은 거기에
   ① 하위 임계 아래위 구간을 255(학습 제외)로 빼고 ② 조각정리(열기·400px 미만 제거)를 더 한다.
   실측 차이: 20230907/0210 은 화면 제외 0.88% vs 저장 제외 71.19% (화소 일치율 29.4%).
   격자는 저장된 라벨을 그리므로, 두 화면이 어긋나 보이면 저장된 쪽이 정답이다. */
function savedNote(y, g) {
  const el = $('#savedNote');
  const f = G.map[S.date + '/' + (S.cap && S.cap.cid)];
  if (!f) return el.classList.add('hidden');
  const npx = S.cap.w * S.cap.h;
  const 큰차이 = (Math.abs(f.g - g) + Math.abs(f.n - y)) / npx > 0.05;
  el.classList.remove('hidden');
  el.classList.toggle('warn', 큰차이);
  el.innerHTML = `저장된 라벨(격자·학습이 쓰는 값): 녹조 <b>${f.n.toLocaleString()}</b>` +
    ` · 제외 <b>${f.g.toLocaleString()}</b> (${(f.pi * 100).toFixed(1)}%)` +
    (큰차이 ? '<br><b>위 숫자는 화면 오버레이 기준이라 저장값과 다르다</b> — 화면은 하위 임계 구간(255)과 조각정리를 반영하지 않는다. <b>저장된 쪽이 정답</b>이다.' : '');
}
async function save(silent) {
  if (!S.cap) return;
  const c = S.cap;
  const r = await fetch(`/api/cap/${S.date}/${c.cid}/save?thresh=${S.thresh}`,
    { method: 'POST', body: new Uint8Array(c.edit) });
  if (!r.ok) return toast('저장 실패');
  const j = await r.json();
  c.saved = true;
  S.caps[S.idx].done = true;
  S.caps[S.idx].edited = c.edit.reduce((a, v) => a + (v > 0 ? 1 : 0), 0);
  markDirty(false); buildCapList();
  gridPatch(S.date, c.cid, j.review);     // 격자 썸네일도 새 라벨로 갈아끼운다
  // 방금 저장으로 G.map 이 갱신됐으니 '저장된 라벨' 안내도 다시 그린다.
  // 안 그리면 저장 직후에 옛 숫자가 남아, 정답을 알려주는 패널이 거짓을 말한다.
  savedNote(+j.counts.yes, +j.counts.ig);
  if (!silent) toast(`저장됨 · 녹조 ${(+j.counts.yes).toLocaleString()}`);
}
let tT;
function toast(m) {
  const t = $('#toast'); t.textContent = m; t.classList.remove('hidden');
  clearTimeout(tT); tT = setTimeout(() => t.classList.add('hidden'), 1300);
}

/* ══════════ UI ══════════ */
function setBrush(k) {
  S.brush = k;
  document.querySelectorAll('.brush').forEach(b => {
    const on = b.dataset.k === k;
    b.classList.toggle('on', on);
    b.style.background = on ? BRUSH[k].col : '';
  });
  $('#brushExplain').innerHTML = BRUSH[k].ex;
  render();
}
function setTool(t) {
  S.tool = t; S.poly = null; S.path = null; S.rect0 = null;
  document.querySelectorAll('.rtool[data-t]').forEach(b => b.classList.toggle('on', b.dataset.t === t));
  $('#rowShape').style.opacity = (t === 'brush' || t === 'rect') ? 1 : .35;
  $('#wrapR').style.cursor = t === 'hand' ? 'grab' : t === 'fill' ? 'cell' : 'crosshair';
  $('#hint').textContent = HINT[t] || '';
  render();
}
function syncSliders() {
  S.radius = +$('#sRad').value;
  $('#vRad').textContent = S.radius;
  $('#vAlpha').textContent = $('#sAlpha').value;
  const th = +$('#sThresh').value;
  $('#vThresh').textContent = (th >= 0 ? '+' : '') + th.toFixed(3);
  $('#vPct').textContent = pctLabel(th);
}

// 임계값이 그 촬영일 물 화소에서 '상위 몇 %' 인지 — 절대값은 날마다 기준선이 달라
// 그대로는 비교가 안 된다. 분위수로 보여야 촬영일 사이에서 같은 뜻이 된다.
function pctLabel(th) {
  const q = S.ndciQ;
  if (!q || !Object.keys(q).length) return '';
  let p = 100;
  for (let i = 1; i <= 99; i++) { if (th <= q[String(i)]) { p = i; break; } }
  const top = 100 - p;                       // 상위 몇 %
  const lo = Math.max(0, top + (S.pHi - S.pLo));   // 제외 구간의 아래 끝
  return `상위 ${top.toFixed(0)}% · 제외 ${top.toFixed(0)}~${lo.toFixed(0)}%`;
}

function buildUI() {
  const list = $('#brushList');
  for (const [k, b] of Object.entries(BRUSH)) {
    const el = document.createElement('button');
    el.className = 'brush'; el.dataset.k = k;
    el.innerHTML = `<i style="background:${b.col}"></i><span>${b.name}</span><kbd>${b.key.toUpperCase()}</kbd>`;
    el.onclick = () => setBrush(k);
    list.appendChild(el);
  }
  document.querySelectorAll('.rtool[data-t]').forEach(b => b.onclick = () => setTool(b.dataset.t));
  const seg = (id, cb) => $(id).querySelectorAll('button').forEach(b => b.onclick = () => {
    $(id).querySelectorAll('button').forEach(x => x.classList.remove('on'));
    b.classList.add('on'); cb(+b.dataset.v);
  });
  seg('#segShape', v => { S.shape = v; render(); });
  $('#sRad').addEventListener('input', () => { syncSliders(); render(); });
  $('#sAlpha').addEventListener('input', () => { syncSliders(); render(); });
  $('#sThresh').addEventListener('input', () => { S.thresh = +$('#sThresh').value; syncSliders(); counts(); render(); });
  $('#btnPrev').onclick = () => loadCap(S.idx - 1);
  $('#btnNext').onclick = () => loadCap(S.idx + 1);
  $('#btnSave').onclick = () => save();
  $('#btnUndo').onclick = undo;
  $('#btnRedo').onclick = redo;
  $('#btnFit').onclick = fit;
  $('#btnOrig').onclick = () => {
    S.showOrig = !S.showOrig;
    $('#btnOrig').classList.toggle('on', S.showOrig);
    $('#btnOrig').textContent = S.showOrig ? '라벨 보기' : '원본 보기';
    render();
  };
  $('#btnGrid').onclick = openGrid;
  $('#btnBack').onclick = async () => {
    if (S.dirty) await save(true);
    if (S.from === 'grid') return openGrid();          // 격자에서 왔으면 격자로 돌아간다
    S.mode = 'picker';
    $('#work').classList.add('hidden'); $('#picker').classList.remove('hidden'); boot();
  };
  $('#btnHelp').onclick = () => $('#help').classList.remove('hidden');
  $('#btnHelpClose').onclick = () => $('#help').classList.add('hidden');
  $('#help').onclick = e => { if (e.target.id === 'help') $('#help').classList.add('hidden'); };

  const TOOLKEY = { h: 'hand', b: 'brush', l: 'lasso', p: 'poly', m: 'rect', k: 'fill' };
  addEventListener('keydown', e => {
    if (e.target.tagName === 'INPUT' || e.target.tagName === 'SELECT') return;
    // 격자는 같은 리스너 안에서 갈라낸다. 리스너를 따로 붙이면 ←→ 가 격자 이동과
    // loadCap 양쪽에 걸려 두 번 발화한다.
    if (S.mode === 'grid') return gridKey(e);
    // G = 격자 (Ctrl/⌘ 가 눌렸으면 브라우저 단축키이므로 건드리지 않는다)
    if ((e.key === 'g' || e.key === 'G') && !e.ctrlKey && !e.metaKey) {
      e.preventDefault(); return openGrid();
    }
    if (e.key === ' ') { S.space = true; e.preventDefault(); return; }
    if (e.ctrlKey || e.metaKey) {
      const k = e.key.toLowerCase();
      if (k === 's') { e.preventDefault(); save(); }
      if (k === 'z') { e.preventDefault(); e.shiftKey ? redo() : undo(); }
      return;
    }
    const k = e.key.toLowerCase();
    if (k === 'arrowleft') loadCap(S.idx - 1);
    else if (k === 'arrowright') loadCap(S.idx + 1);
    else if (k === 'enter') closePoly();
    else if (k === 'escape') { S.poly = null; S.path = null; S.rect0 = null; S.pre = null; render(); }
    else if (k === '\\') { if (!S.peek) { S.peek = true; render(); } }
    else if (k === 'f') fit();
    else if (k === '?' || k === '/') $('#help').classList.toggle('hidden');
    else if (k === '[') { $('#sRad').value = Math.max(1, S.radius - 4); syncSliders(); render(); }
    else if (k === ']') { $('#sRad').value = Math.min(90, S.radius + 4); syncSliders(); render(); }
    else if (TOOLKEY[k]) setTool(TOOLKEY[k]);
    else for (const [n, b] of Object.entries(BRUSH)) if (b.key === k) setBrush(n);
  });
  addEventListener('keyup', e => {
    if (e.key === ' ') S.space = false;
    if (e.key === '\\') { S.peek = false; render(); }
  });
  addEventListener('beforeunload', e => {
    // 아직 안 보낸 판정이 있으면 창이 닫히기 전에 보낸다 (fetch 는 이 시점에 취소된다)
    if (Object.keys(G.pend).length && navigator.sendBeacon)
      navigator.sendBeacon('/api/review/state', JSON.stringify({ '판정': G.pend }));
    if (S.dirty) { e.preventDefault(); e.returnValue = ''; }
  });
  bindGrid();
}

buildUI(); setBrush('yes'); setTool('brush');
// 주소 끝에 #grid 를 붙이면 격자 검수로, #cap=<촬영일>/<cid> 면 그 프레임 편집 화면으로
// 바로 들어간다 (바탕화면 바로가기·검수 보고서에서 특정 프레임 바로 열기).
boot().then(() => {
  if (location.hash === '#grid') return openGrid();
  const m = location.hash.match(/^#cap=(\d+)\/(\w+)$/);
  if (m) openWork(m[1], m[2]);
});
