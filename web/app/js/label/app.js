/* 녹조누리 한 판 안의 라벨링 — app.js (greenalgae/learn/web/app.js 를 옮긴 것)
   전역에 남는 것은 window.LABEL { mount, show, hide, open } 뿐이다. */
(function () {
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

const L = window.LABEL._;                   /* gl.js · days.js 와 나누는 것 */
let root = null;                             /* 판 뿌리 (#pane-label) — mount 가 준다 */
const $ = s => root.querySelector(s);        /* 판 안에서만 찾는다 — 셸의 #map 같은 것을 못 건드린다 */
const $$ = s => root.querySelectorAll(s);
/* days.js 가 주는 것 (호출 시점에 찾는다 — 파일 순서가 gl → days → app 이라 이미 있다) */
const DAYS = L.DAYS;
const mergeDays = (a, b) => L.mergeDays(a, b), wireDays = () => L.wireDays(),
      renderDays = () => L.renderDays(), pollDays = () => L.pollDays(),
      loadAIModels = () => L.loadAIModels(), loadFolders = () => L.loadFolders();
// 값은 greenalgae/learn/codes.py 와 짝이다 — 한쪽만 고치면 라벨이 조용히 어긋난다.
const ST = { AUTO: 0, WATER: 1, YES: 2, IGNORE: 3, LAND: 4, SHADOW: 5 };

const BRUSH = {
  yes:    { st: ST.YES, key: 'a', name: '녹조 있음', col: '#3cf15c',
    ex: '<b>녹조(1)</b> 고정 · 임계값 무관<br>자동 판정이 놓친 녹조·스컴' },
  no:     { st: ST.WATER, key: 'n', name: '물', col: '#3ca3ff',
    ex: '<b>물 · 녹조 없음(0)</b> 고정<br>정반사 오탐 — <b>육지·그림자는 제 붓으로</b>' },
  land:   { st: ST.LAND, key: 'g', name: '육지', col: '#c9a227',
    ex: '<b>육지(2)</b> 고정<br>뭍 · 숲 · 농지 · 도로 — 물이 아닌 곳' },
  shadow: { st: ST.SHADOW, key: 's', name: '그림자', col: '#8b9099',
    ex: '<b>그림자(3)</b> 고정<br>산·구름 그늘이 진 <b>수면</b> — 물이지만 어둡다<br>물로 칠하면 「어두운 물 = 녹조 아님」을 배워 짙은 스컴을 놓친다' },
  ignore: { st: ST.IGNORE, key: 'x', name: '학습 제외', col: '#ffffff',
    ex: '<b>학습·평가 제외(255)</b><br>물·육지 경계, 스컴·육지 경계를 두껍게' },
  auto:   { st: ST.AUTO, key: 'r', name: '자동', col: '#5e5e63',
    ex: '수동 라벨 삭제 · <b>NDCI 임계값</b> 규칙으로 복귀<br>임계값 이상 녹조 · 미만 없음' },
};

/* 배경 — 왼쪽에서 고르면 양쪽이 같이 바뀐다 */
const BG = [['자연색 RGB', 0], ['Red', 1], ['RedEdge', 2], ['위색 (NIR)', 3]];

const HINT = {
  hand: '드래그: 화면 이동', brush: '오른쪽 화면에서 라벨링',
  lasso: '드래그로 영역 지정 · 놓으면 내부 채움',
  poly: '클릭으로 꼭짓점 추가 · 더블클릭/Enter 닫기 · Esc 취소',
  rect: '드래그로 사각형 지정',
  fill: '닫힌 영역 일괄 채움',
};

const S = {
  date: null, caps: [], idx: 0, cap: null,
  brush: 'yes', tool: 'brush', shape: 1, radius: 16,
  peek: false, showOrig: false, dirty: false, undo: [], redo: [],
  view: { x0: 0, y0: 0, scale: 1 }, thresh: 0.10,
  path: null, poly: null, drag: false, pan: null, mouse: null, pre: null,
  susp: [], capFilter: 'all',          // 라벨 의심 목록 · 캡처 목록 탭 (전체/의심)
};
let RL = null, RR = null;

/* ══════════ 촬영일 ══════════ */
const sleep = ms => new Promise(r => setTimeout(r, ms));
const algaeCls = a => a >= 25 ? 'hi' : a >= 8 ? 'mid' : a >= 1 ? 'lo' : 'no';

async function boot() {
  const [dates, raws, sus, allJobs] = await Promise.all([
    fetch('api/label/dates').then(r => r.json()).catch(() => []),
    fetch('api/label/raw').then(r => r.json()).catch(() => []),
    fetch('api/label/suspects').then(r => r.json()).catch(() => ({ items: [] })),
    fetch('api/jobs').then(r => r.json()).catch(() => ({ jobs: [] })),
  ]);
  S.susp = sus.items || [];

  /* 슬라이더 배선 — boot 이 화면을 다시 그릴 때마다 한 번만 붙는다 */
  const _sl = $('#sStride');
  if (_sl && !_sl.dataset.wired) {
    _sl.dataset.wired = '1';
    _sl.oninput = () => setStride(_sl.value);
  }

  /* 전처리 간격 — 프레임 중첩이 70~80% 라 1 로 두면 같은 그림이 서너 장씩 들어간다.
   예전에는 앱이 1 로 못 박혀 있어서 고르려면 전처리.bat 을 따로 써야 했다
   (그 실행기는 2026-08-25 에 archive/bat/ 으로 물러났다). */
function setStride(v) {
  S.stride = Math.max(1, Math.min(8, +v || 4));
  const sl = $('#sStride'); if (sl) sl.value = S.stride;
  const b = $('#strideV'); if (b) b.textContent = S.stride;
  const n = $('#strideNote');
  if (n) n.innerHTML = S.stride === 1
    ? '<b>전체 사용</b> · 중첩 프레임 포함'
    : `<b>${S.stride}장당 1장</b> · 원본 200장 기준 약 ${Math.round(200 / S.stride)}캡처`;
}

/* 히어로 — 녹조누리의 「33.5℃ 체감(33.6℃)」 자리.
   그 자리에 무엇을 놓느냐가 화면의 첫 결정이다. 라벨링에서 사람이 먼저 알아야 할
   하나는 **얼마나 칠했나** 다 — 학습을 돌릴지 더 칠할지가 그 숫자에서 갈린다. */
function fillHero(dates, raws) {
  const big = $('#heroBig'); if (!big) return;
  const done = dates.reduce((s, d) => s + (d.done || 0), 0);
  const cap  = dates.reduce((s, d) => s + (d.captures || 0), 0);
  const ai   = dates.reduce((s, d) => s + (d.ai || 0), 0);
  const left = cap - done;
  const frac = cap ? done / cap : 0;

  big.textContent = cap ? done.toLocaleString() : '—';
  $('#heroOf').textContent = cap ? `/ ${cap.toLocaleString()}장` : '전처리된 촬영일 없음';
  $('#heroBar').style.width = (100 * frac).toFixed(1) + '%';
  $('#heroPct').textContent = cap ? (100 * frac).toFixed(0) + '%' : '—';

  const tag = $('#heroTag');
  tag.hidden = !cap;
  if (cap) {
    tag.className = 'stb ' + (frac >= .95 ? 'st-done' : frac >= .4 ? 'st-hand' : 'st-pre');
    tag.textContent = frac >= .95 ? '학습 가능' : frac >= .4 ? '진행 중' : '라벨 부족';
  }
  $('#heroTrio').innerHTML = [
    ['잔여', cap ? left.toLocaleString() : '—', cap ? '장' : ''],
    ['AI 사전', ai || '—', ai ? '장' : ''],
    ['촬영일', dates.length, '일'],
  ].map(t => `<li><span class="k">${t[0]}</span><span class="v num">${t[1]}` +
             (t[2] ? `<small>${t[2]}</small>` : '') + '</span></li>').join('');
}

/* 촬영일 목록은 days.js 가 그린다 — 두 응답(/api/dates · /api/raw)을 날짜로
     합쳐 한 줄씩. 예전에는 여기서 목록 둘을 따로 그렸고, 같은 날이 양쪽에 나와
     한 촬영일이 두 번 떴다. */

  /* ③ 원본 폴더 — 현재 경로 표시 + 상태 안내 */
  let cfg = {};
  try { cfg = await fetch('api/label/config').then(r => r.json()); } catch {}
  const inp = $('#rawPath'), note = $('#rawPathNote');
  if (cfg.raw && document.activeElement !== inp) inp.value = cfg.raw;
  if (S.stride == null) setStride(cfg.stride || 4);
  note.classList.remove('ok', 'warn');
  if (raws.length) {
    note.classList.add('ok');
    note.textContent = `촬영일 폴더 ${raws.length}개 확인`;
  } else if (cfg.raw_exists) {
    note.classList.add('warn');
    note.textContent = '날짜 폴더(20220812 …) 없음 · 상위/하위 폴더 확인';
  } else {
    note.textContent = '';
  }

  fillHero(dates, raws);

  /* 촬영일 목록 — 두 응답을 날짜로 합쳐 한 줄씩 그린다 (days.js) */
  DAYS.rows = mergeDays(dates, raws);
  /* 새로고침해도 AI 사전 라벨의 실행·대기 상태가 카드에서 사라지지 않게 한다. */
  (allJobs.jobs || []).forEach(j => {
    if (j.kind !== 'ai') return;
    const row = DAYS.rows.find(x => x.date === j.target);
    if (!row) return;
    row.aiJob = j.state === 'busy' ? 'queued' : j.state;
    row.aiMsg = j.msg || '';
  });
  wireDays();
  renderDays();
  pollDays();
  loadAIModels();
  loadFolders();

  const empty = !dates.length && !raws.length;
  $('#pickEmpty').classList.toggle('hidden', !empty);
  if (empty) $('#pickEmpty').textContent =
    '전처리 자료·원본 촬영일 폴더 없음 · 아래 [파일]에서 원본 폴더 지정';
}

/* ══════════ 원본 폴더 고르기 ══════════ */
async function applyRaw(path) {
  path = (path != null ? path : $('#rawPath').value).trim();
  if (!path) return toast('폴더 경로 입력 또는 [폴더 찾기] 선택');
  const btn = $('#btnApplyRaw'); btn.disabled = true;
  let j;
  try {
    j = await fetch('api/label/raw', {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ path }),
    }).then(r => r.json());
  } catch { btn.disabled = false; return toast('요청 실패'); }
  btn.disabled = false;
  if (!j.ok) return toast(j.error || '폴더를 열 수 없음');
  toast(j.warn || `원본 폴더 적용 · 촬영일 ${j.dates.length}개`);
  boot();
}

async function browseRaw() {
  const btn = $('#btnBrowse'), old = btn.textContent;
  btn.disabled = true; btn.textContent = '창 여는 중…';
  try {
    const j = await fetch('api/label/browse', { method: 'POST' }).then(r => r.json());
    if (j.error) toast(j.error);
    else if (j.path) { $('#rawPath').value = j.path; await applyRaw(j.path); }
  } catch { toast('폴더 창 열기 실패 · 경로 직접 입력'); }
  finally { btn.disabled = false; btn.textContent = old; }
}

/* 전처리·AI 사전 라벨을 시작하고 진행을 지켜보는 일은 days.js 로 옮겼다 —
   옛 함수들은 카드 DOM(`el.querySelector('.btn-pre')`)에 매여 있어서 새 줄에서는
   못 쓴다. 단계 이름표만 남겨 days.js 가 쓴다. */
const STAGE = { start: '준비 중', index: '캡처 묶는 중', align: '밴드 정합 중',
  capture: '캡처 처리', done: '완료', error: '오류' };

async function openDate(date, cid) {
  S.date = date;
  S.caps = await (await fetch(`api/label/captures/${date}`)).json();
  if (!S.caps.length) return toast('캡처 없음 · 전처리 후 라벨링');
  $('#picker').classList.add('hidden');
  $('#work').classList.remove('hidden');
  /* 셸에 알린다 — 작업 화면이 열리면 2차 사이드바를 접어 캔버스를 넓힌다 (nav.js) */
  if (root) root.dispatchEvent(new CustomEvent('nuri:work', { bubbles: true }));
  $('#dateName').textContent = date;
  const n = S.susp.filter(s => s.date === date).length;
  $('#segCap').classList.toggle('hidden', !n);
  $('#nSusDate').textContent = n;
  if (!n) setCapFilter('all');
  fetch(`api/label/aijob/${date}`).then(r => r.json())
    .then(j => { if (j.state === 'running' && S.date === date) aiPoll(); })
    .catch(() => {});                   // 새로고침해도 돌던 추론을 이어서 보여준다
  if (!RR) initGL();
  const i = cid ? S.caps.findIndex(c => c.cid === cid) : 0;
  await loadCap(Math.max(0, i));
}

/* 이전/다음 — '의심' 탭에서는 의심 캡처 사이만 오간다 */
function stepCap(dir) {
  if (S.capFilter !== 'sus') return loadCap(S.idx + dir);
  const idxs = S.caps.map((c, i) =>
    S.susp.some(s => s.date === S.date && s.cid === c.cid) ? i : -1).filter(i => i >= 0);
  if (!idxs.length) return loadCap(S.idx + dir);
  let k = idxs.findIndex(i => i >= S.idx);
  if (k < 0) k = 0;
  if (idxs[k] === S.idx) k += dir; else if (dir < 0) k -= 1;
  loadCap(idxs[(k + idxs.length) % idxs.length]);
}

function setCapFilter(v) {
  S.capFilter = v;
  $$('#segCap button')
    .forEach(b => b.classList.toggle('on', b.dataset.v === v));
  $('#susNote').classList.toggle('hidden', v !== 'sus');
  if (S.caps.length) buildCapList();
}

/* ══════════ 캡처 ══════════ */
async function loadCap(i) {
  if (S.dirty) await save(true);
  S.idx = (i + S.caps.length) % S.caps.length;
  const cid = S.caps[S.idx].cid, base = `api/label/cap/${S.date}/${cid}`;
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
  $('#sAlpha').value = Math.round((info.alpha ?? 0.65) * 100);
  S.thresh = info.threshold;
  syncSliders();
  RL.setCapture(S.cap); RR.setCapture(S.cap);
  fit();
  buildCapList();
  /* 못 쓰는 캡처 — 원본에 방사보정 정보가 없어 반사율이 통째로 깨진 것.
     예전에는 응답이 무효 JSON 이라 여기까지 오지도 못하고 화면이 회색으로 굳었다.
     이제는 그려지되(검은 화면) 왜 그런지 말한다 — 넘겨도 소용없는 날짜가 있다. */
  $('#capName').textContent = `IMG_${cid}` + (info.broken ? ' · 사용 불가' : '');
  if (info.broken) toast('이 캡처는 원본 방사보정 정보가 없어 못 씁니다 (반사율 전체 손상)');
  $('#capIdx').textContent = `${S.idx + 1} / ${S.caps.length}`;
  $('#btnAI').classList.toggle('hidden', !info.ai);      // 평가 이미지 있는 캡처만
  if (!$('#aiview').classList.contains('hidden')) {
    if (info.ai) aiShow(); else aiClose();               // 뷰어 열어둔 채 이동하면 따라온다
  }
  markDirty(false); counts();
}

/* ══════════ AI 결과 뷰어 (전수 평가 6패널) ══════════ */
function aiShow() {
  if (!S.cap || !S.cap.ai) return;
  $('#aiTitle').textContent = `AI 결과 — ${S.date} · IMG_${S.cap.cid}`;
  $('#aiImg').src = `api/label/aiimg/${S.date}/${S.cap.cid}`;
  $('#aiImg').classList.remove('zoom');
  $('#aiview').classList.remove('hidden');
}
function aiClose() { $('#aiview').classList.add('hidden'); }
function aiToggle() {
  $('#aiview').classList.contains('hidden') ? aiShow() : aiClose();
}

/* ══════════ AI 사전 라벨 (육지 = 녹조 없음 · 테두리 = 학습 제외) ══════════
   모델 값은 육지·테두리에만 쓴다. 물의 녹조 유무는 여기서도 NDCI 임계값이 정한다.
   서버가 _edit.npy 를 직접 고쳐 쓰므로, 돌리기 전에 저장하고 끝나면 다시 읽는다. */
/* 모델 목록을 받아 상단 바에 채운다.

   실패를 뭉뚱그리지 않는 게 핵심이다. '모델 없음' 한 줄로 끝내면 옛 서버가 떠 있는
   건지 · 폴더가 빈 건지 · 체크포인트가 깨진 건지 구분할 수 없다. 원인별로 다른
   문장을 띄우고, 못 읽는 체크포인트는 목록에 회색으로 남겨 이유를 붙인다. */
async function aiLoadModels() {
  if (S.aiLoaded) return;
  S.aiLoaded = true;
  const sel = $('#aiModel');
  sel.innerHTML = '';

  let j = null, err = '';
  try {
    const r = await fetch('api/label/models');
    if (r.status === 404)
      err = 'AI 기능 없는 서버 · 서버 재시작 필요';
    else if (!r.ok) err = `모델 목록 수신 실패 (HTTP ${r.status})`;
    else j = await r.json();
  } catch (e) {
    err = `서버 연결 실패 (${e.message}) · 서버 실행 여부 확인`;
  }
  j = j || {};
  console.log('[AI] /api/models', j);          // 원인 추적용 — F12 콘솔에 원본이 남는다

  const all = j.models || [];
  const good = all.filter(m => !m.error), bad = all.filter(m => m.error);
  for (const m of good) {
    const bits = [m.arch];
    if (m.iou != null) bits.push(`IoU ${m.iou.toFixed(3)}`);
    if (m.tau != null) bits.push(`τ ${m.tau}`);
    const o = new Option(`${m.name} · ${bits.join(' · ')}`, m.path);
    o.title = m.path;
    sel.add(o);
  }
  for (const m of bad) {                       // 못 읽는 것도 숨기지 않는다
    const o = new Option(`${m.name} (읽기 실패)`, '');
    o.disabled = true; o.title = m.error;
    sel.add(o);
  }
  const last = localStorage.getItem('aiModel');
  if (last && good.some(m => m.path === last)) sel.value = last;
  sel.onchange = () => localStorage.setItem('aiModel', sel.value);
  if (good.length && !last) localStorage.setItem('aiModel', sel.value);

  const dev = j.device || '';                  // 바에는 GPU/CPU 만 — 장치명은 툴팁으로
  $('#aiDev').textContent = good.length && dev ? (/^cpu$/i.test(dev) ? 'CPU' : 'GPU') : '';
  $('#aiDev').title = dev;

  if (!err && !good.length) {
    if (bad.length) err = `체크포인트 읽기 실패 · ${bad[0].name}: ${bad[0].error}`;
    else if (j.error) err = j.error;
    else err = `모델 없음 · ${j.dir || 'runs'}/<이름>/best.pt 배치 후 서버 재시작`;
  } else if (!err && bad.length) {
    err = `${bad.length}개 읽기 실패 (${bad.map(m => m.name).join(', ')}) · 나머지 사용 가능`;
  }
  S.aiErr = err;
  if (err && !good.length) toast(err);          // 놓칠 수 없게 한 번 띄운다
  S.aiNone = !good.length;
  aiNote();
  aiBusy(false);
}

/* 바의 안내문 한 줄 — 모델 오류가 있으면 그게 먼저고, 없으면 지금 모드를 설명한다 */
function aiNote() {
  const note = $('#aiNote2'), ov = $('#aiMode').value === 'overwrite';
  const msg = S.aiErr ||
    (ov ? '덮어쓰기: 기존 라벨 삭제 후 AI 결과로 교체 (원본 .orig.npy 백업)'
        : '육지 → 녹조 없음 · 테두리 → 학습 제외 · 녹조는 임계값으로 판정');
  note.textContent = msg;
  note.title = msg;
  note.classList.toggle('warn', !!(S.aiErr || ov));
  $('#aibar').classList.toggle('danger', ov && !S.aiErr);
  $('#btnAIDate').classList.toggle('danger', ov);
  $('#btnAICap').classList.toggle('danger', ov);
  // 덮어쓰기는 '이미 라벨된 캡처'를 노리고 쓰는 것 — 건너뛰기와 같이 켤 수 없다
  $('#aiSkip').disabled = ov;
  $('#lblSkip').style.opacity = ov ? .35 : 1;
}

function aiBusy(running) {
  S.aiRunning = !!running;
  $('#aibar').classList.toggle('running', !!running);
  $('#btnAICap').disabled = $('#btnAIDate').disabled = !!(running || S.aiNone);
}

/* 이 캡처를 추론하는 동안 라벨 화면 위로 스캔 효과를 흘린다 ('샤르르') */
function aiScan(on) { $('#scan').classList.toggle('on', !!on); }
function aiFlash() {                     // 새 라벨이 깔리는 순간 한 번 반짝
  const f = $('#aiFlash');
  f.classList.remove('on'); void f.offsetWidth; f.classList.add('on');
  setTimeout(() => f.classList.remove('on'), 950);
}

async function aiRun(scope) {
  if (!S.date || !S.cap || S.aiRunning) return;
  const sel = $('#aiModel');
  if (!sel.value) return toast('선택 가능한 모델 없음 · runs/<이름>/best.pt 확인');
  const ov = $('#aiMode').value === 'overwrite';
  if (ov) {
    const yes = await NURI.ask({
      title: 'AI 결과로 덮어쓰기',
      lines: [`${S.date} · ${scope === 'cap' ? `IMG_${S.cap.cid} 1장` : `캡처 ${S.caps.length}장`}`,
              '기존 라벨 삭제 · 1회 백업 (복구 가능)'],
      ok: '덮어쓰기', danger: true,
    });
    if (!yes) return;
  }

  if (S.dirty) await save(true);          // 서버가 edit.npy 를 덮는다 → 먼저 내 것부터 저장
  const body = {
    model: sel.value,
    thresh: S.thresh,                     // 육지 판정 기준 = 지금 화면의 임계값
    tau: +$('#sAITau').value,             // 모델 확률 칼금 (체크포인트 값 대신 이걸 쓴다)
    radius: +$('#sAIR').value,
    overwrite: ov,
    skip_done: scope === 'date' && $('#aiSkip').checked,
    save_label: $('#aiLabel').checked,
  };
  if (scope === 'cap') body.cid = S.cap.cid;
  let j;
  try {
    j = await fetch(`api/label/ai/${S.date}`, {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(body),
    }).then(r => r.json());
  } catch { return toast('AI 추론 시작 실패'); }
  if (j.state === 'busy') return toast(j.msg || '다른 촬영일 AI 추론 진행 중');
  aiPoll(scope);
}

async function aiPoll(scope) {
  const bar = $('.ai-runbar'), fill = $('#aiRunFill'),
        pct$ = $('#aiRunPct'), msg$ = $('#aiRunMsg');
  const date = S.date, cap = scope === 'cap';
  const t0 = Date.now();
  $('#aibar').classList.remove('err');
  aiBusy(true);
  if (cap) aiScan(true);                  // 캔버스 스캔 (이 캡처)
  msg$.textContent = cap ? `IMG_${S.cap.cid} 추론 중…` : '모델 로딩 중…';
  pct$.textContent = '';

  let ok = true;
  for (;;) {
    let j;
    try { j = await fetch(`api/label/aijob/${date}`).then(r => r.json()); }
    catch { await sleep(900); continue; }

    if (j.state === 'error') {
      $('#aibar').classList.add('err');
      bar.classList.remove('indet'); fill.style.width = '100%';
      pct$.textContent = '오류'; msg$.textContent = j.error || j.msg || '';
      ok = false;
      break;
    }
    // 한 장짜리는 퍼센트가 0→100 으로 튀기만 한다 — 흐르는 막대가 더 정직하다
    const p = (j.total > 1) ? Math.round(100 * j.done / j.total) : null;
    bar.classList.toggle('indet', p === null);
    fill.style.width = (p === null ? 100 : p) + '%';
    pct$.textContent = p === null ? '' : `${p}%`;
    msg$.textContent = p === null ? `${j.msg || '준비 중'}…`
      : `${j.done} / ${j.total}장   ${j.msg || ''}`;
    if (j.state !== 'running') break;
    await sleep(!L.active ? 2000 : cap ? 350 : 700);
  }

  // 스캔이 깜빡이고 마는 걸 막는다 — 최소 0.8초는 보여 준다
  if (cap) { await sleep(Math.max(0, 800 - (Date.now() - t0))); aiScan(false); }
  aiBusy(false);
  if (!ok || S.date !== date) return;      // 오류이거나 그 사이 날짜를 옮겼으면 그대로
  S.caps = await (await fetch(`api/label/captures/${date}`)).json();
  await loadCap(S.idx);                    // 서버가 쓴 edit.npy 를 다시 읽어 화면에 반영
  aiFlash();
  toast(cap ? 'AI 사전 라벨 완료 · 육지·테두리 확인'
            : 'AI 사전 라벨 완료 · 캡처별 확인·수정');
}

async function aiStop() {
  if (!S.date) return;
  try { await fetch(`api/label/aijob/${S.date}/cancel`, { method: 'POST' }); } catch {}
  $('#aiRunMsg').textContent = '현재 캡처까지 처리 후 중지…';
}

function buildCapList() {
  const el = $('#capList'); el.innerHTML = '';
  const susOf = cid => S.susp.find(s => s.date === S.date && s.cid === cid);
  S.caps.forEach((c, i) => {
    const su = susOf(c.cid);
    if (S.capFilter === 'sus' && !su) return;
    const d = document.createElement('div');
    d.className = 'cap-item' + (c.done ? ' done' : '') + (i === S.idx ? ' on' : '');
    d.innerHTML = `<span class="dot"></span><span>IMG_${c.cid}</span>` +
      (c.ai ? '<span class="kbadge ai">AI</span>' : '') +
      (su ? `<span class="kbadge ${su.kind === 'miss_label' ? 'miss' : 'over'}${
        su.fixed ? ' fixed' : ''}">${su.fixed ? '✓ ' : ''}${
        su.kind === 'miss_label' ? '누락' : '과다'}</span>` : '') +
      (c.done && c.by ? `<span class="by" title="${c.at || ''}">${c.by}</span>` : '') +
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

/* ══════════ 렌더 ══════════ */
function initGL() {
  RL = new L.Renderer($('#cvL'), 0);
  RR = new L.Renderer($('#cvR'), 1);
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
  if (!L.active) return;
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
  else if (e === ST.WATER) lab = '없음 (수동)';
  else if (e === ST.YES) lab = '녹조 (수동)';
  else if (e === ST.LAND) lab = '육지 (수동)';
  else if (e === ST.SHADOW) lab = '그림자 (수동)';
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
  let y = 0, n = 0, g = 0, d = 0, sh = 0;
  for (let i = 0; i < e.length; i++) {
    if (!v[i]) { g++; continue; }
    const s = e[i];
    const lab = s === ST.IGNORE ? 255 : s === ST.WATER ? 0 : s === ST.YES ? 1
      : s === ST.LAND ? 2 : s === ST.SHADOW ? 3 : (nd[i] > th ? 1 : 0);
    if (lab === 1) y++; else if (lab === 0) n++; else if (lab === 2) d++;
    else if (lab === 3) sh++; else g++;
  }
  $('#cntYes').textContent = y.toLocaleString();
  $('#cntNo').textContent = n.toLocaleString();
  const el = $('#cntLand'); if (el) el.textContent = d.toLocaleString();
  const es = $('#cntShadow'); if (es) es.textContent = sh.toLocaleString();
  $('#cntIg').textContent = g.toLocaleString();
  fillPanelHero(y, n, g);
}

/* 패널 히어로 — 임계값을 밀 때 보는 숫자 하나.
   「학습에 들어가는 화소 중 녹조로 저장될 비율」이다. 제외(255)는 학습에서 빠지므로
   분모에서도 뺀다 — 안 그러면 경계를 넓게 칠할수록 비율이 저절로 내려간다. */
function fillPanelHero(y, n, g) {
  const big = $('#wpBig'); if (!big) return;
  const used = y + n, all = y + n + g;
  const pct = used ? 100 * y / used : 0;
  big.innerHTML = used ? `${pct.toFixed(1)}<small>%</small>` : '—<small>%</small>';
  $('#wpSide').innerHTML = used ? `녹조 <b>${y.toLocaleString()}</b>` : '';

  const cmp = $('#wpCmp');
  cmp.innerHTML = !used ? '<span class="dim">집계 대상 없음</span>'
    : pct >= 60 ? '<b class="hi">임계값 과소</b> · 수면 전체가 녹조로 판정'
      : pct < 0.5 ? '<b class="lo">녹조 판정 거의 없음</b> · 임계값 하향 검토'
        : `학습 대상 화소 <b>${used.toLocaleString()}</b> 중`;

  $('#wpTrio').innerHTML = [
    ['녹조', y, 'algae'], ['없음', n, 'noalgae'], ['제외', g, 'exclude'],
  ].map(t => `<li><span class="k"><i class="sw ${t[2]}"></i>${t[0]}</span>` +
    `<span class="v num">${(100 * t[1] / Math.max(all, 1)).toFixed(0)}<small>%</small></span></li>`
  ).join('');
}
async function save(silent) {
  if (!S.cap) return;
  const c = S.cap;
  const r = await fetch(`api/label/cap/${S.date}/${c.cid}/save?thresh=${S.thresh}`,
    { method: 'POST', body: new Uint8Array(c.edit) });
  if (!r.ok) return toast('저장 실패');
  const j = await r.json();
  c.saved = true;
  S.caps[S.idx].done = true;
  S.caps[S.idx].edited = c.edit.reduce((a, v) => a + (v > 0 ? 1 : 0), 0);
  const su = S.susp.find(s => s.date === S.date && s.cid === c.cid);
  if (su) su.fixed = true;                       // 의심 캡처를 저장하면 ✓ 처리
  markDirty(false); buildCapList();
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
  $$('.brush').forEach(b => {
    const on = b.dataset.k === k;
    b.classList.toggle('on', on);
    b.style.background = on ? BRUSH[k].col : '';
  });
  $('#brushExplain').innerHTML = BRUSH[k].ex;
  render();
}
function setTool(t) {
  S.tool = t; S.poly = null; S.path = null; S.rect0 = null;
  $$('.rtool[data-t]').forEach(b => b.classList.toggle('on', b.dataset.t === t));
  $('#rowShape').style.opacity = (t === 'brush' || t === 'rect') ? 1 : .35;
  $('#wrapR').style.cursor = t === 'hand' ? 'grab' : t === 'fill' ? 'cell' : 'crosshair';
  $('#hint').textContent = HINT[t] || '';
  render();
}
function syncSliders() {
  S.radius = +$('#sRad').value;
  $('#vRad').textContent = S.radius;
  $('#vAlpha').textContent = $('#sAlpha').value;
  $('#vAIR').textContent = $('#sAIR').value;
  $('#vAITau').textContent = (+$('#sAITau').value).toFixed(2);
  const th = +$('#sThresh').value;
  $('#vThresh').textContent = (th >= 0 ? '+' : '') + th.toFixed(3);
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
  $$('.rtool[data-t]').forEach(b => b.onclick = () => setTool(b.dataset.t));
  const seg = (id, cb) => $(id).querySelectorAll('button').forEach(b => b.onclick = () => {
    $(id).querySelectorAll('button').forEach(x => x.classList.remove('on'));
    b.classList.add('on'); cb(+b.dataset.v);
  });
  seg('#segShape', v => { S.shape = v; render(); });
  $('#sRad').addEventListener('input', () => { syncSliders(); render(); });
  $('#sAlpha').addEventListener('input', () => { syncSliders(); render(); });
  $('#sThresh').addEventListener('input', () => { S.thresh = +$('#sThresh').value; syncSliders(); counts(); render(); });
  $('#sAIR').value = localStorage.getItem('aiRadius') ?? 5;
  $('#sAIR').addEventListener('input', () => {
    syncSliders(); localStorage.setItem('aiRadius', $('#sAIR').value);
  });
  // τ 는 체크포인트에 든 값(모델마다 다르다) 대신 여기서 정한 값을 쓴다.
  $('#sAITau').value = localStorage.getItem('aiTau') ?? 0.8;
  $('#sAITau').addEventListener('input', () => {
    syncSliders(); localStorage.setItem('aiTau', $('#sAITau').value);
  });
  // 모드는 기억하지 않는다 — 덮어쓰기가 켜진 줄 모르고 누르는 사고를 막는다
  $('#aiMode').onchange = aiNote;
  $('#btnAICap').onclick = () => aiRun('cap');
  $('#btnAIDate').onclick = () => aiRun('date');
  $('#btnAIStop').onclick = aiStop;
  $('#btnPrev').onclick = () => stepCap(-1);
  $('#btnNext').onclick = () => stepCap(1);
  $$('#segCap button')
    .forEach(b => b.onclick = () => setCapFilter(b.dataset.v));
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
  $('#btnBack').onclick = async () => {
    if (S.dirty) await save(true);
    $('#work').classList.add('hidden'); $('#picker').classList.remove('hidden'); boot();
  };
  $('#btnBrowse').onclick = browseRaw;
  $('#btnApplyRaw').onclick = () => applyRaw();
  $('#rawPath').addEventListener('keydown', e => {
    if (e.key === 'Enter') { e.preventDefault(); applyRaw(); }
  });

  $('#btnHelp').onclick = () => $('#help').classList.remove('hidden');
  $('#btnHelpClose').onclick = () => $('#help').classList.add('hidden');
  $('#help').onclick = e => { if (e.target.id === 'help') $('#help').classList.add('hidden'); };

  $('#btnAI').onclick = aiToggle;
  /* AI 사전 라벨 줄 — 한 번씩 쓰는 일괄 작업이라 접어 둔다. 캔버스 도구에서
     가로 막대는 곧 그림이 줄어드는 것이다. */
  $('#btnAIBar').onclick = () => {
    const bar = $('#aibar'), open = bar.classList.toggle('folded') === false;
    $('#btnAIBar').setAttribute('aria-expanded', String(open));
  };
  $('#btnAIClose').onclick = aiClose;
  $('#aiview').onclick = e => { if (e.target.id === 'aiview') aiClose(); };
  $('#aiImg').onclick = () => $('#aiImg').classList.toggle('zoom');

  const TOOLKEY = { h: 'hand', b: 'brush', l: 'lasso', p: 'poly', m: 'rect', k: 'fill' };
  window.addEventListener('keydown', e => {
    if (!L.active) return;                     /* 다른 화면에서는 단축키가 죽어 있어야 한다 */
    if (e.target.tagName === 'INPUT' || e.target.tagName === 'SELECT'
        || e.target.tagName === 'TEXTAREA' || e.target.isContentEditable) return;
    if (e.key === ' ') { S.space = true; e.preventDefault(); return; }
    if (e.ctrlKey || e.metaKey) {
      const k = e.key.toLowerCase();
      if (k === 's') { e.preventDefault(); save(); }
      if (k === 'z') { e.preventDefault(); e.shiftKey ? redo() : undo(); }
      return;
    }
    const k = e.key.toLowerCase();
    if (k === 'arrowleft') stepCap(-1);
    else if (k === 'arrowright') stepCap(1);
    else if (k === 'enter') closePoly();
    else if (k === 'escape') {
      if (!$('#aiview').classList.contains('hidden')) return aiClose();
      S.poly = null; S.path = null; S.rect0 = null; S.pre = null; render();
    }
    else if (k === 'v') aiToggle();
    else if (k === '\\') { if (!S.peek) { S.peek = true; render(); } }
    else if (k === 'f') fit();
    else if (k === '?' || k === '/') $('#help').classList.toggle('hidden');
    else if (k === '[') { $('#sRad').value = Math.max(1, S.radius - 4); syncSliders(); render(); }
    else if (k === ']') { $('#sRad').value = Math.min(90, S.radius + 4); syncSliders(); render(); }
    else if (TOOLKEY[k]) setTool(TOOLKEY[k]);
    else for (const [n, b] of Object.entries(BRUSH)) if (b.key === k) setBrush(n);
  });
  window.addEventListener('keyup', e => {
    if (!L.active) return;
    if (e.key === ' ') S.space = false;
    if (e.key === '\\') { S.peek = false; render(); }
  });
  window.addEventListener('beforeunload', e => { if (S.dirty) { e.preventDefault(); e.returnValue = ''; } });
  syncSliders(); aiNote();          // 캡처를 열기 전에도 바의 숫자·안내가 맞게 보이도록
}

/* ══════════ 셸 접점 — 녹조누리 한 판(#pane-label) 안에서 산다 ══════════
   mount(root) 한 번 → 페이지를 오갈 때마다 show()/hide() → open(date) 는 깊은 링크.
   예전에는 파일 맨 아래에서 buildUI()·boot() 를 바로 불렀다 (자기 페이지가 있었으니까). */
let booted = false;
const onWork = () => !!root && !$('#work').classList.contains('hidden');

async function mount(el) {
  root = el; L.root = el; L.active = false;
  root.innerHTML = await (await fetch('label.html')).text();
  buildUI(); setBrush('yes'); setTool('brush');
  await boot(); booted = true;
  // 모델 목록은 바로 받아 둔다 — 상단 AI 바에 뜨고, 서버가 torch 를 미리 올려
  // 첫 추론이 곧장 시작된다. await 안 한다 (몇 초 걸린다).
  aiLoadModels();
}
function show() {
  L.active = true;
  if (!root || !booted) return;
  if (onWork()) { if (S.cap) { clampView(); render(); } }   // 판 크기가 바뀌었을 수 있다
  else boot();                                             // 그 사이 바뀐 진행을 다시 읽고 폴링을 다시 건다
}
function hide() {
  if (S.dirty && S.cap) {                       /* 셸에서 다른 화면으로 — 뒤로 단추와 같이 저장 */
    save(true).then(() => NURI.notify('라벨 저장됨 · ' + S.date + ' IMG_' + S.cap.cid));
  }
  L.active = false;
  if (L.DAYS) clearTimeout(L.DAYS.timer);                  // 랜딩 폴링만 끊는다 — 칠한 것은 그대로 남는다
}
async function open(date) {
  if (!root) return;
  if (date) return openDate(date);
  if (onWork()) {
    if (S.dirty) await save(true);
    $('#work').classList.add('hidden'); $('#picker').classList.remove('hidden');
  }
  return boot();
}

/* days.js 가 쓰는 것 · 셸이 쓰는 것 */
Object.assign(L, { $: $, S: S, STAGE: STAGE, openDate: openDate, boot: boot, algaeCls: algaeCls });
Object.assign(window.LABEL, { mount: mount, show: show, hide: hide, open: open });
})();
