/* 지도 — 기상청 「날씨지도」 자리.
 *
 * 원본 실측:
 *   .map-layer-buttons a    padding:10px; 500 14px; #fff; rgba(0,0,0,.7); radius:5px
 *   .map-layer-buttons a.on rgba(0,154,225,1); 700; + span:after 1px 흰 밑줄
 *   왼쪽 아래 갱신시각, 오른쪽 아래 줌·축척, 지도 위 노란 관측 말풍선
 *
 * 바탕지도는 진단 뷰어와 같은 VWorld 를 쓴다(`greenalgae/viewer/web/app.js:tiles`) —
 * 두 화면이 다른 바탕을 쓰면 같은 자리가 달라 보인다. */
'use strict';

var map = null, ovLayer = null, rgbLayer = null;
var gHot = null, gSite = null;
var gFrameHi = null;                         /* 드론 원본 사진 — 보고 있는 한 장의 발자국 강조 */
var frameList = { date: null, data: null };  /* /api/frames 목록 (촬영일마다 한 번) */
var baseLayers = {}, labelLayer = null, fitted = false;

/* ── 배경지도 ────────────────────────────────────────────────────────
 * 배경을 고르는 기준은 예쁨이 아니라 **판정 오버레이가 읽히는가** 다.
 * 우리 램프가 파랑→청록→연두→주황→빨강인데, 위성사진의 물이 청록색이라
 * 램프의 낮은 쪽과 색이 섞인다. 그래서 어두운 판·밝은 판을 같이 둔다.
 * 2026-08-24 에 대청호 회남수역 실측 비교 — 근거는 web/docs/UI.md.
 *
 * ⚠ maxNative 를 꼭 준다. Esri 는 이 지역 z19 부터 "Map data not yet available"
 *   **회색 단색 타일**을 200 으로 돌려준다(평균 RGB 205·표준편차 5). maxNative 를
 *   안 걸면 확대했을 때 지도가 통째로 회색이 된다 — Leaflet 이 z18 을 늘리게 둔다.
 */
var VW = 'https://xdworld.vworld.kr/2d/{L}/service/{z}/{x}/{y}.{E}';
function vw(layer, ext) { return VW.replace('{L}', layer).replace('{E}', ext); }

var ESRI = 'https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/{z}/{y}/{x}';
/* 2026-08-26 Esri 가 기본, VWorld 는 legacy (사용자 결정). 일반·야간 배경은 걷었다. */
var BASES = [
  { id: 'esri',  name: 'Esri 위성', url: ESRI, maxNative: 18, cite: 'Esri, Maxar, Earthstar Geographics' },
  { id: 'sat',   name: 'VWorld 위성 (legacy)', url: vw('Satellite', 'jpeg'), maxNative: 19,
    cite: '국토교통부 VWorld', legacy: true },
  { id: 'sathy', name: 'VWorld 위성 + 지명 (legacy)', url: vw('Satellite', 'jpeg'), maxNative: 19,
    labels: vw('Hybrid', 'png'), cite: '국토교통부 VWorld', legacy: true },
  { id: 'none',  name: '없음', url: null, cite: null },
];
function baseSpec(id) {
  return BASES.filter(function (b) { return b.id === (id || S.base); })[0] || BASES[0];
}
function tiles(spec) {
  return L.tileLayer(spec.url, { maxZoom: 21, maxNativeZoom: spec.maxNative || 19 });
}

function rgCenter() { var r = S.cfg && S.cfg.region; return (r && r.center) || [36.436, 127.579]; }
function rgZoom(d) { var r = S.cfg && S.cfg.region; return (r && r.zoom) || d; }

function initMap() {
  /* zoomSnap 0.25 — 촬영 구역은 좁고 길어서 정수 줌으로 맞추면 한 단계를 통째로
   * 손해 본다(20220812 는 14.87 이 맞는데 14 로 내려가 화면의 1/3 만 쓴다).
   * 0 으로 두면 타일이 늘 흐려지므로 1/4 단계로 끊는다. */
  map = L.map('map', {
    zoomControl: false, attributionControl: false,
    zoomSnap: 0.25, zoomDelta: 0.5,
  }).setView(rgCenter(), rgZoom(14));
  /* 겹치는 순서를 못 박는다 — 바탕 < 드론 RGB < 지명 < 판정 < 말풍선.
   * 지명을 판정 **아래**에 두는 것은 의도다. 위에 두면 글자가 녹조 덩어리를
   * 가리는데, 판정은 반투명이라 아래에 둬도 지명이 비쳐 읽힌다. */
  map.createPane('rgbPane').style.zIndex = 350;
  map.createPane('labelPane').style.zIndex = 400;
  map.createPane('gradePane').style.zIndex = 450;
  map.createPane('framePane').style.zIndex = 460;     /* 보고 있는 사진의 발자국 — 판정 위 */
  map.getPane('labelPane').style.pointerEvents = 'none';
  map.getPane('framePane').style.pointerEvents = 'none';
  gHot = L.layerGroup().addTo(map);
  gSite = L.layerGroup().addTo(map);
  gFrameHi = L.layerGroup().addTo(map);
  map.on('click', onMapClick);

  on($('site-add-cancel'), 'click', stopSiteAdd);
  on($('zin'), 'click', function () { map.zoomIn(); });
  on($('zout'), 'click', function () { map.zoomOut(); });
  on($('zfull'), 'click', function () { toggleMapFull(); });
  on(document, 'keydown', function (e) {
    if (e.key === 'Escape' && document.querySelector('.mapbox.mapbox-full')) toggleMapFull(false);
  });
  on($('fit-btn'), 'click', fitBounds);
  on($('q-btn'), 'click', doSearch);
  on($('q'), 'keydown', function (e) { if (e.key === 'Enter') doSearch(); });
}

function boundsLL() {
  var b = S.st && S.st.bounds;              /* [서, 남, 동, 북] */
  return b && b.length === 4 ? [[b[1], b[0]], [b[3], b[2]]] : null;
}
function fitBounds() {
  var b = boundsLL();
  /* 촬영 구역이 지도를 꽉 채우면 호수 어디인지 안 보인다 — 여백을 두고 한 단 물러선다 */
  if (b) map.fitBounds(b, { padding: [40, 40], maxZoom: 15.5 });
}

/* ── 칩 ──────────────────────────────────────────────────────────── */
function chip(label, isOn, onClick, disabledWhy, small) {
  var b = el('button', 'chip' + (isOn ? ' on' : '') + (small ? ' sm' : ''));
  b.innerHTML = '<span>' + esc(label) + '</span>';
  if (disabledWhy) { b.disabled = true; b.title = disabledWhy; }
  else on(b, 'click', onClick);
  return b;
}

function renderChips() {
  var row1 = clear($('chips-method')), row2 = clear($('chips-layer'));
  var M = S.st.methods || {};
  /* 판정 칩은 **하나**다 — 「AI」를 켜고 끈다.
   *
   * 하나로 줄였다 — 4-클래스 모델이 물·육지·그림자를 직접 가른다. */
  var aiId = M.ai ? 'ai' : (M.ai_raw ? 'ai_raw' : 'ai');
  var aiOn = !S.noneOn && String(S.method || '').indexOf('ai') === 0;
  row1.appendChild(chip('AI', aiOn, function () {
    if (aiOn) { S.noneOn = true; } else { S.method = aiId; S.noneOn = false; }
    render();
  }, M[aiId] ? null : (skipReason('ai') || 'AI 판정 없음')));

  /* 레이어 — 위성사진(배경 고르기) · 드론 원본 · 핫스팟. 감시구역은 늘 그린다 */
  row2.appendChild(baseChip());
  row2.appendChild(chip('드론 원본', S.rgb, function () {
    S.rgb = !S.rgb; render();
  }, (S.st.rgb_png || S.st.source === 'real') ? null : '원본 RGB 없음', true));
  row2.appendChild(chip('핫스팟', S.spots, function () { S.spots = !S.spots; render(); }, null, true));
  row2.appendChild(chip('+ 지점', false, function () { startSiteAdd(); }, null, true));
}

/* 배경 고르기 — 다섯을 칩으로 늘어놓으면 지도를 가린다. 칩 하나에 목록을 단다.
   (기상청도 레이어가 많은 화면은 칩 대신 패널로 뺀다) */
function baseChip() {
  var spec = baseSpec();
  var wrap = el('span');
  wrap.style.position = 'relative';

  var b = el('button', 'chip sm' + (spec.url ? ' on' : ''));
  b.innerHTML = '<span>위성사진' + (spec.id === 'none' ? ' · 없음' : spec.legacy ? ' · legacy' : '') + ' ▾</span>';
  wrap.appendChild(b);

  var pop = el('div', 'basepick');
  pop.hidden = true;
  BASES.forEach(function (o) {
    var it = el('button', 'basepick-i' + (o.id === spec.id ? ' on' : ''));
    it.innerHTML = '<b>' + esc(o.name) + '</b>'
      + (o.note ? '<i>' + esc(o.note) + '</i>' : '');
    on(it, 'click', function (e) {
      e.stopPropagation();
      S.base = o.id;
      render();
    });
    pop.appendChild(it);
  });
  wrap.appendChild(pop);

  on(b, 'click', function (e) {
    e.stopPropagation();
    var was = !pop.hidden;
    document.querySelectorAll('.basepick').forEach(function (p) { p.hidden = true; });
    pop.hidden = was;
  });
  return wrap;
}

/* ── 그림 ────────────────────────────────────────────────────────── */
function drawBase() {
  var spec = baseSpec();
  /* 레이어는 **처음 고를 때 만든다** — 다섯을 미리 만들면 안 보는 배경까지 타일을 받는다 */
  BASES.forEach(function (b) {
    var on_ = (b.id === spec.id) && !!b.url;
    if (on_ && !baseLayers[b.id]) baseLayers[b.id] = tiles(b);
    var L_ = baseLayers[b.id];
    if (!L_) return;
    if (on_) { if (!map.hasLayer(L_)) L_.addTo(map); }
    else if (map.hasLayer(L_)) map.removeLayer(L_);
  });

  /* 지명 오버레이 (위성+지명) */
  if (labelLayer) { map.removeLayer(labelLayer); labelLayer = null; }
  if (spec.labels) {
    labelLayer = L.tileLayer(spec.labels, {
      maxZoom: 21, maxNativeZoom: spec.maxNative || 19, pane: 'labelPane',
    }).addTo(map);
  }
}

function drawRGB() {
  if (rgbLayer) { map.removeLayer(rgbLayer); rgbLayer = null; }
  if (!S.rgb || !S.st.rgb_png) return Promise.resolve();
  var b = S.st.rgb_bounds || S.st.bounds;
  /* 보기용 0.5 m 판(compose/rgbview.py)이 있으면 타일로 — 1400px PNG 한 장은 2 m/px 라
   * 구워 둔 수면 무늬가 다 사라진다. z18 이 0.48 m/px 로 원본과 맞고 그 위는 서버가 늘린다 */
  if (S.st.rgb_tiles) {
    rgbLayer = L.tileLayer('api/rgbtile?date=' + S.date + '&z={z}&x={x}&y={y}', {
      pane: 'rgbPane', tileSize: 256, maxZoom: 21, maxNativeZoom: 20, minZoom: 10,
      bounds: L.latLngBounds([[b[1], b[0]], [b[3], b[2]]]), updateWhenZooming: false, keepBuffer: 4,
    }).addTo(map);
    return Promise.resolve();
  }
  return fetch('api/overlay?kind=rgb&date=' + S.date).then(function (r) {
    if (!r.ok) return;
    var hb = r.headers.get('X-Bounds');
    if (hb) { try { b = JSON.parse(hb); } catch (e) { /* 헤더가 없으면 색인 값 */ } }
    return r.blob().then(function (blob) {
      rgbLayer = L.imageOverlay(URL.createObjectURL(blob),
        [[b[1], b[0]], [b[3], b[2]]], { pane: 'rgbPane' }).addTo(map);
    });
  }).catch(function () { /* 그림이 없으면 조용히 넘어간다 */ });
}

/* ── 드론 원본 **사진** — 합성하지 않은 한 장 ────────────────────────────
 * 위의 rgbLayer(정사영상)는 판정과 같은 규칙으로 합친 그림이라 수면이 뭉개진다 — 한 화소를
 * 덮는 12~18장을 4~5분에 걸쳐 평균한 것이니 물결·스컴 무늬가 남을 수 없고(greenalgae/compose/
 * rgbbest.py), 자세가 조금만 틀려도 번짐이 된다. 그래서 "저기 실제로 무엇이 떠 있나" 는
 * 그 그림으로 못 가린다. 여기서는 지도를 누르면 그 자리를 찍은 프레임을 자세로 찾아
 * **원본 사진 그대로** 띄운다 (web/api/frames.py). 판정은 손대지 않는다 — 보는 것만 바뀐다. */
function loadFrames() {
  if (frameList.date === S.date) return Promise.resolve(frameList.data);
  frameList = { date: S.date, data: null };
  return get('api/frames?date=' + S.date).then(function (j) {
    if (frameList.date === S.date) frameList.data = j;
    return j;
  }).catch(function () { return null; });
}

/* 칩 셋째 줄 — 안내 한 줄 (칩과 같은 검정 띠, 누를 수 없다). 가운데 띠로 띄웠더니 칩을 가렸다 */
function frameHint(text) {
  var row = clear($('chips-hint'));
  if (text) row.appendChild(el('span', 'chip sm note', esc(text)));
}

/* 발자국 250개를 전부 그렸더니 흰 격자가 지도를 덮었다 (사용자 요청으로 뺌 · 2026-08-27).
 * 클릭하면 어느 사진이든 나오므로 미리 보여 줄 필요가 없다 — 보고 있는 한 장만 노란 테두리로. */
function drawFrames() {
  var box = map.getContainer().parentNode;
  if (!S.rgb) {
    gFrameHi.clearLayers();
    frameHint(null);
    box.classList.remove('framepick');
    return Promise.resolve();
  }
  frameHint('사진 목록 읽는 중…');
  return loadFrames().then(function (j) {
    if (frameList.date !== S.date || !S.rgb) return;
    if (!j) {
      /* 원본 사진 폴더가 이 PC 에 없다(2026-09-10 디스크 확보) — 그래도 클릭은 살려 둔다.
         openFrameComposite() 가 합성 정사영상에서 그 지점을 잘라 대신 보여준다. */
      frameHint('지도를 클릭 → 합성 사진으로 봅니다 (원본이 이 PC 에 없음 · 지도·판정은 정상)');
      box.classList.add('framepick');
      return;
    }
    frameHint('지도를 클릭 → 그 자리를 찍은 원본 사진 한 장 (' + j.n + '장 · 합성 없음)');
    box.classList.add('framepick');
  });
}

function onMapClick(e) {
  if (!S.rgb || S.siteAdd) return;
  var ll = e.latlng;
  if (!frameList.data) { openFrameComposite(ll.lat, ll.lng); return; }   /* 원본 없음 — 합성으로 */
  get('api/frames/at?date=' + S.date + '&lat=' + ll.lat.toFixed(7) + '&lon=' + ll.lng.toFixed(7))
    .then(function (r) {
      if (!r || !r.n) {
        frameHint('이 자리를 찍은 사진이 없습니다 — 드론이 지나간 범위 안을 클릭');
        return;
      }
      openFrame(r, 0);
    }).catch(function () { openFrameComposite(ll.lat, ll.lng); });
}

/* 사진 모달 — 한 장 · 십자선은 클릭한 자리 · ◀ ▶ 로 같은 자리를 찍은 다른 사진 */
var frameAi = false;
/* back — 이 사진을 **어디서 열었나**. 주면 「◀ 돌아가기」가 서고, 누르면 그 판으로
 * 되돌아간다. 지도에서 연 경우(back 없음)에는 안 세운다.
 * 출동 지시 흐름에서 사진을 열면 지시 판이 덮이는데, 돌아갈 길이 없으면 핫스팟을
 * 지도에서 다시 찾아 눌러야 한다 — 그 자리가 어디였는지 기억해야 하는 일이 된다. */
function openFrame(r, i, back) {
  var f = r.frames[i], list = frameList.data || {}, hasAi = !!list.ai;
  var px = (f.u / (r.w - 1) * 100).toFixed(2), py = (f.v / (r.h - 1) * 100).toFixed(2);
  var src = 'api/frame?date=' + S.date + '&name=' + encodeURIComponent(f.name);
  var stem = f.name.replace(/_\d\.tif$/, '');
  openModal(
    '<div class="mo-head"><span class="lv" style="background:var(--ink-3)">원본 사진</span>'
    + '<h3>' + esc(stem) + (f.t ? ' · ' + esc(f.t) : '') + '</h3>'
    + '<span class="ph-n">이 자리를 찍은 ' + r.n + '장 중 ' + (i + 1) + '번째 · 정면순</span>'
    + '<button class="x" aria-label="닫기">✕</button></div>'
    + '<div class="mo-body">'
    + '<div class="ph-wrap"><div class="ph" id="ph"><img class="ph-img" id="ph-img" src="' + src + '" alt="' + esc(stem) + '">'
    + '<span class="ph-wait" id="ph-wait">사진 불러오는 중 — 촬영일의 첫 장은 밴드 정합 계산으로 10초쯤 걸립니다</span>'
    + (hasAi ? '<img class="ph-ai" id="ph-ai" src="' + src + '&kind=ai" alt=""' + (frameAi ? '' : ' hidden') + '>' : '')
    + '<i class="ph-x" style="left:' + px + '%;top:' + py + '%"></i></div></div>'
    + '<div class="ph-bar">'
    + (back ? '<button class="chip sm" id="ph-back">◀ 돌아가기</button>' : '')
    + '<button class="chip sm" id="ph-prev"' + (i ? '' : ' disabled') + '>◀ 이전</button>'
    + '<button class="chip sm" id="ph-next"' + (i + 1 < r.frames.length ? '' : ' disabled') + '>다음 ▶</button>'
    + (hasAi ? '<button class="chip sm' + (frameAi ? ' on' : '') + '" id="ph-ai-btn"><span>AI 판정 겹치기</span></button>' : '')
    + '<span class="ph-meta">시선 ' + Math.round(Math.acos(Math.min(1, f.view)) * 180 / Math.PI) + '° · '
    + '십자선 = 클릭한 자리 (' + r.lat.toFixed(5) + ', ' + r.lon.toFixed(5) + ')</span>'
    + '</div>'
    + '<div class="callout">왜곡보정·밴드정합만 한 <b>원본 한 장</b> — 합성·평균·이음 없음. 색은 밴드별 스트레치라 색상비는 참고용. '
    + (hasAi ? 'AI 겹치기는 이 한 장에 대한 AI 판정(확률 τ ' + (list.tau != null ? list.tau : '—') + ' 이상)을 <b>지도와 같은 눈금</b>으로 칠한 것 — 색은 그 자리 NDCI(파랑 옅음 → 빨강 심각), <b>보라 = 스컴</b>(지도 스컴 레이어와 같은 기준). 지도의 판정은 여러 장을 합친 것이라 조금 다를 수 있음.' : '')
    + '</div></div>', true);

  /* 지도 — 보고 있는 사진의 발자국 + 클릭 자리 */
  gFrameHi.clearLayers();
  if (f.quad) {
    L.polygon(f.quad.map(function (p) { return [p[1], p[0]]; }), {
      pane: 'framePane', interactive: false, color: '#ffd400', weight: 2.5, opacity: 0.95, fill: false,
    }).addTo(gFrameHi);
  }
  L.circleMarker([r.lat, r.lon], {
    pane: 'framePane', interactive: false, radius: 6, color: '#ffd400', weight: 2.5, fillColor: '#000', fillOpacity: .6,
  }).addTo(gFrameHi);

  var img = $('ph-img');
  function loaded() { var w = $('ph-wait'); if (w) w.hidden = true; }
  if (img.complete && img.naturalWidth) loaded();
  else { on(img, 'load', loaded); on(img, 'error', function () { var w = $('ph-wait'); if (w) w.textContent = '사진을 못 읽었습니다 (원본 폴더·자세 확인)'; }); }
  on($('ph-prev'), 'click', function () { if (i > 0) openFrame(r, i - 1, back); });
  on($('ph-next'), 'click', function () { if (i + 1 < r.frames.length) openFrame(r, i + 1, back); });
  if (back) on($('ph-back'), 'click', function () { closeModal(); back(); });
  on($('ph-ai-btn'), 'click', function () {
    frameAi = !frameAi;
    $('ph-ai').hidden = !frameAi;
    $('ph-ai-btn').classList.toggle('on', frameAi);
  });
  function keys(e) {
    if (e.key === 'ArrowLeft' && i > 0) { e.preventDefault(); openFrame(r, i - 1, back); }
    else if (e.key === 'ArrowRight' && i + 1 < r.frames.length) { e.preventDefault(); openFrame(r, i + 1, back); }
    else if ((e.key === 'a' || e.key === 'A') && $('ph-ai-btn')) $('ph-ai-btn').click();
  }
  /* 다음 장으로 넘길 때 openModal 이 앞 장을 덮으므로 closeModal 이 안 불린다 — 앞 장의 정리를 여기서 */
  if (S.onModalClose) { var prev = S.onModalClose; S.onModalClose = null; prev(); }
  document.addEventListener('keydown', keys);
  S.onModalClose = function () {
    document.removeEventListener('keydown', keys);
    gFrameHi.clearLayers();
  };
}


/* ── 좌표 하나로 그 자리 사진 열기 ──────────────────────────────────
 *
 * 지도를 눌러 여는 길(onMapClick)과 같은 것을 **좌표만 알면** 열 수 있게 뺀 것이다.
 * 출동 지시 판(detail.js)이 이것을 쓴다 — 대응할 자리를 정할 때 「지도에 칠해진
 * 색」만 보고 정하는 것과, 그 자리를 찍은 **원본 한 장에 AI 판정을 겹쳐** 보고
 * 정하는 것은 다른 판단이다.
 *
 * 사진 목록을 먼저 받는 이유 — 「AI 판정 겹치기」 단추가 설지, τ 가 얼마인지가
 * 그 목록에 있다. 지도를 RGB 로 켠 적이 없으면 아직 안 받아 두었다. */
function openFrameAt(lat, lon, back, onFail) {
  return loadFrames().then(function () {
    return get('api/frames/at?date=' + S.date + '&lat=' + (+lat).toFixed(7)
               + '&lon=' + (+lon).toFixed(7));
  }).then(function (r) {
    if (!r || !r.n) {
      if (onFail) onFail('이 자리를 찍은 원본 사진이 없습니다 — 드론이 지나간 범위 밖입니다');
      return null;
    }
    openFrame(r, 0, back);
    return r;
  }).catch(function () {
    openFrameComposite(lat, lon, back);         /* 원본 폴더가 없는 PC — 합성 사진으로 대신 연다 */
    return null;
  });
}

/* 좌표 하나로 여는 **합성** 사진 판 — openFrame() 의 원본-없음 대체.
 * 원본 사진 폴더가 이 PC 에 없을 때(2026-09-10 디스크 정리) 여러 장을 합친
 * 정사영상에서 이 자리만 잘라 큰 판으로 연다. AI 판정도 지도가 쓰는 것과 같은
 * 구운 그림을 그대로 잘라 겹친다(frames.composite_ai_crop) — 새로 계산하지 않는다. */
function openFrameComposite(lat, lon, back) {
  var q = 'date=' + S.date + '&lat=' + (+lat).toFixed(7) + '&lon=' + (+lon).toFixed(7);
  var src = 'api/frame/composite?' + q;
  openModal(
    '<div class="mo-head"><span class="lv" style="background:var(--ink-3)">합성 사진</span>'
    + '<h3>원본 사진 없음 — 합성으로 대신 봄</h3>'
    + '<button class="x" aria-label="닫기">✕</button></div>'
    + '<div class="mo-body">'
    + '<div class="ph-wrap"><div class="ph" id="ph">'
    + '<img class="ph-img" id="ph-img" src="' + src + '" alt="">'
    + '<span class="ph-wait" id="ph-wait">사진 불러오는 중…</span>'
    + '<img class="ph-ai" id="ph-ai" src="' + src + '&kind=ai" alt=""' + (frameAi ? '' : ' hidden') + '>'
    + '</div></div>'
    + '<div class="ph-bar">'
    + (back ? '<button class="chip sm" id="ph-back">◀ 돌아가기</button>' : '')
    + '<button class="chip sm' + (frameAi ? ' on' : '') + '" id="ph-ai-btn"><span>AI 판정 겹치기</span></button>'
    + '</div>'
    + '<div class="callout">원본 사진 폴더가 이 PC 에 없어 여러 장을 합친 정사영상에서 이 자리만 잘라 보여줍니다. '
    + 'AI 겹치기는 지도와 같은 판정 그림을 그대로 잘라 겹친 것 — 지도와 같은 판정입니다.</div>'
    + '</div></div>', true);

  gFrameHi.clearLayers();
  L.circleMarker([lat, lon], {
    pane: 'framePane', interactive: false, radius: 6, color: '#ffd400', weight: 2.5, fillColor: '#000', fillOpacity: .6,
  }).addTo(gFrameHi);

  var img = $('ph-img'), aiImg = $('ph-ai'), btn = $('ph-ai-btn');
  function loaded() { var w = $('ph-wait'); if (w) w.hidden = true; }
  if (img.complete && img.naturalWidth) loaded();
  else {
    on(img, 'load', loaded);
    on(img, 'error', function () { var w = $('ph-wait'); if (w) w.textContent = '사진을 못 읽었습니다'; });
  }
  on(aiImg, 'error', function () {
    btn.disabled = true; btn.title = 'AI 겹치기 없음 — 이 자리는 판정 그림 밖'; aiImg.hidden = true;
  });
  if (back) on($('ph-back'), 'click', function () { closeModal(); back(); });
  on(btn, 'click', function () {
    frameAi = !frameAi;
    aiImg.hidden = !frameAi;
    btn.classList.toggle('on', frameAi);
  });
  if (S.onModalClose) { var prev = S.onModalClose; S.onModalClose = null; prev(); }
  S.onModalClose = function () { gFrameHi.clearLayers(); };
}

function drawOverlay() {
  if (ovLayer) { map.removeLayer(ovLayer); ovLayer = null; }
  var b = blk(), png = (b || {}).png || {};
  if (S.noneOn || !b || !png[S.shore]) { renderMapNote(); return Promise.resolve(false); }

  return fetch('api/overlay?date=' + S.date + '&method=' + S.method + '&shore=' + S.shore)
    .then(function (r) {
      if (!r.ok) return false;
      var bb = JSON.parse(r.headers.get('X-Bounds') || 'null') || S.st.bounds;
      return r.blob().then(function (blob) {
        ovLayer = L.imageOverlay(URL.createObjectURL(blob),
          [[bb[1], bb[0]], [bb[3], bb[2]]],
          { opacity: S.opacity, pane: 'gradePane' }).addTo(map);
        return true;
      });
    }).catch(function () { return false; });
}

/* 관측 말풍선 — 원본의 노란 지점 라벨 (서수도 4.3㎧) */
/* 스컴 보라 — 등급 램프(하늘→연두→주황→빨강)에 없는 색이라야 한다.
   자홍(#E83E8C)은 심각 빨강과 붙어 보여서 옮겼다 (2026-09-05). */
var SCUM_C = '#7C4DFF';

/* 구역 표시는 **번호 하나**다. 말풍선(면적·짙기·집적률)을 원마다 띄우면 서로
   겹쳐 아무것도 안 읽힌다 — 숫자는 「어디부터 갈까」만 말하고, 나머지는 아래
   대응 대상 카드가 말한다. 색은 스컴이면 보라, 아니면 등급 색. */
function hotNum(n, cls) {
  return L.divIcon({
    className: 'leaflet-div-icon plain',
    iconSize: [26, 26], iconAnchor: [13, 13],
    html: '<div class="hotnum ' + cls + '">' + n + '</div>',
  });
}

function bubble(cls, top, bottom) {
  return L.divIcon({
    className: 'leaflet-div-icon plain',
    iconSize: null, iconAnchor: [34, 34],
    html: '<div class="bubble ' + cls + '"><b>' + esc(top) + '</b><i>' + esc(bottom) + '</i></div>',
  });
}

function drawMarkers() {
  gHot.clearLayers(); gSite.clearLayers();
  var b = blk(), sc = scaleOf();
  if (!b) return;

  if (S.spots) {
    /* **묶은 것만** 그린다 — 개별 구역까지 다 그리면 원과 말풍선이 겹쳐 못 읽는다.
       묶인 덩이는 하나의 원 하나의 말풍선이고, 낱개는 그 구역 그대로다
       (greenalgae/service/index/clusters.py:merge). 개별 좌표는 대응 대상 목록에서
       카드를 눌러 본다. */
    var hs = (b.clusters || b.hotspots || []).slice().sort(function (x, y) {
      return (x.is_scum ? 1 : 0) - (y.is_scum ? 1 : 0);   /* 스컴을 나중에 = 위에 */
    });
    hs.forEach(function (h) {
      var c = gradeHex(h.grade, sc, S.cfg.ramp);
      var r = Math.max(h.radius_m || 30, 25);
      var n = h.n_zone || 1;
      /* 묶인 덩이는 **감싸는 원**을 그 중심에 그린다 — 합친 면적으로 반경을 뽑으면
         퍼진 범위를 못 덮는다 (clusters.merge). 말풍선은 출동 좌표(lead)에 그대로 둔다. */
      var clat = (n > 1 && h.span_lat != null) ? h.span_lat : h.lat;
      var clon = (n > 1 && h.span_lon != null) ? h.span_lon : h.lon;
      if (h.is_scum) {
        /* 보라 겹띠 — 바깥에 옅은 후광, 안쪽에 굵은 실선. 채움도 보라로 바꾼다.
           등급 색을 잃지만, 스컴은 「등급이 뭐든 먼저 간다」가 맞다 (걷어내는 일이라
           배와 장비가 다르다). 등급은 말풍선과 카드가 여전히 말해 준다. */
        L.circle([clat, clon], { radius: r * 1.35, color: SCUM_C, weight: 2, opacity: 0.45,
          fillColor: SCUM_C, fillOpacity: 0.10, interactive: false }).addTo(gHot);
        L.circle([clat, clon], { radius: r, color: SCUM_C, weight: 4,
          fillColor: SCUM_C, fillOpacity: n > 1 ? 0.22 : 0.42,
          dashArray: n > 1 ? '10 6' : null }).addTo(gHot);
      } else {
        L.circle([clat, clon], { radius: r, color: c, weight: n > 1 ? 3 : 2,
          fillColor: c, fillOpacity: n > 1 ? 0.16 : 0.28,
          dashArray: n > 1 ? '10 6' : null }).addTo(gHot);
      }
      var pr = h.priority || 0;
      /* 번호는 **원 중앙**에 — 묶인 덩이는 감싸는 원의 중심이다 (lead 에 두면 원 가장자리에
         붙어 무엇을 가리키는지 안 보인다). 출동 좌표는 눌렀을 때 lead 로 간다. */
      L.marker([clat, clon], {
        icon: hotNum(pr || hotNo(h.id), (h.is_scum ? 'scum' : (h.grade >= S.cfg.severe ? 'severe' : ''))),
        zIndexOffset: h.is_scum ? 1000 : 0,
      }).addTo(gHot)
        .bindTooltip((pr ? pr + '순위 · ' : '') + ha(h.ha) + ' ha'
          + (n > 1 ? ' · ' + n + '곳 묶음' : '')
          + (h.is_scum ? ' · 스컴 ' + Math.round(h.scum_share * 100) + '%' : '')
          + (h.shore_only ? ' · 물가' : ''), { direction: 'top', offset: [0, -12] })
        .on('click', function () { openHotspot(h); });
    });
    /* 다시 볼 곳 — AI 판정일 때만. 출동 대상이 아니라 점선 원으로 얕게 얹는다
       (구역 원과 섞이면 안 된다). 「그 날만 제외」는 스컴과 함께 없어졌다. */
    if (S.method === 'ai' && S.st) {
      (S.st.suspects || []).forEach(function (u) {
        /* 「다시 볼 곳」은 회청색 — 예전 보라(#8E44AD)는 스컴 보라와 헷갈린다.
     출동 대상이 아니라 표시일 뿐이니 눈에 덜 띄는 쪽이 옳다. */
        L.circle([u.lat, u.lon], { radius: Math.max(u.radius_m || 8, 10), color: '#8C97A8', weight: 2, dashArray: '4 3', fillColor: '#8C97A8', fillOpacity: 0.15 }).addTo(gHot)
          .bindTooltip('다시 볼 곳 ' + u.id + ' · ' + (+u.ha).toFixed(2) + ' ha · 물가 '
            + Math.round((u.shore_frac || 0) * 100) + '%'
            + (u.jump == null ? '' : ' · 둘레 차 ' + (+u.jump).toFixed(2)), { direction: 'top' });
      });
    }
  }
  if (S.sites) {
    /* 목록은 설정(sites.json) 이 진실, 반경 안 등급은 색인 블록에서 (같은 id) */
    var stat = {};
    (b.sites || []).forEach(function (x) { stat[x.id] = x; });
    var list = S.sitesCfg || [];                 /* 설정에 없으면 안 그린다 — 색인 속 옛 표본은 무시 */
    list.forEach(function (s) {
      if (s.lat == null || s.lon == null) return;
      var G = SITE_GROUPS[s.group] || SITE_GROUPS[2], st = stat[s.id] || {};
      L.circle([s.lat, s.lon], {
        radius: s.radius_m || G.radius, color: G.hex, weight: 1.5, dashArray: '4 4',
        fillColor: G.hex, fillOpacity: 0.06,
      }).addTo(gSite);
      L.circleMarker([s.lat, s.lon], {
        radius: 6, color: G.hex, weight: 2.5, fillColor: '#fff', fillOpacity: 1,
      }).addTo(gSite);
      L.marker([s.lat, s.lon], {
        icon: bubble('site', s.name, st.grade != null ? S.cfg.grade_names[st.grade] : G.label),
      }).addTo(gSite);
    });
  }
}

/* ── 감시구역 추가 — 지도를 한 번 클릭하면 폼이 뜬다 ─────────────────── */
function startSiteAdd() {
  if (!map) return;
  S.siteAdd = true;
  $('site-add-bar').hidden = false;
  map.getContainer().parentNode.classList.add('adding');
  map.once('click', onSiteAddClick);
}
function stopSiteAdd() {
  S.siteAdd = false;
  $('site-add-bar').hidden = true;
  if (map) { map.off('click', onSiteAddClick); map.getContainer().parentNode.classList.remove('adding'); }
}
function onSiteAddClick(e) {
  stopSiteAdd();
  siteForm(null, e.latlng);
}

function renderMapNote() {
  var n = $('map-note'), b = blk();
  var msgs = [];
  if (S.noneOn) msgs.push('판정 레이어 숨김');
  else if (b && !((b.png || {})[S.shore])) {
    msgs.push('해당 촬영일·설정의 판정 영상 없음');
  }
  n.innerHTML = msgs.join(' ');
  n.hidden = !msgs.length;
}

function renderStamp() {
  var st = S.st, f = st.flight, cite = baseSpec().cite;
  $('map-stamp').innerHTML = esc(ymd(st.date) + '(' + weekday(st.date) + ')'
      + (f && f.start ? ' ' + hm(f.start) : '') + ' 촬영')
    /* 배경 출처 표기는 VWorld·Esri 모두 이용조건이다 — 지우지 말 것 */
    + (cite ? '<i class="cite">배경 © ' + esc(cite) + '</i>' : '');
}

/* 범례 컬러바 — 연속 램프 + 기준선 눈금 (화면은 연속, 대응은 기준선) */
function renderLegend() {
  var box = $('legend'), sc = scaleOf(), b = blk();
  if (!sc || !b || S.noneOn) { box.hidden = true; return; }
  box.hidden = false;
  var stops = S.cfg.ramp.map(function (r) {
    return r[1] + ' ' + (r[0] * 100).toFixed(0) + '%';
  }).join(', ');
  var ticks = sc.ticks.map(function (t) {
    return '<i class="tick" style="left:' + (t.t * 100).toFixed(2) + '%"><span>'
      + esc(t.name) + (t.act ? '·대응' : '') + '</span></i>';
  }).join('');
  box.innerHTML =
    '<span>' + esc(sc.range[0]) + '</span>'
    + '<span class="bar" style="background:linear-gradient(90deg,' + stops + ')">'
    + ticks + '</span>'
    + '<span>' + esc(sc.range[1]) + '</span>'
    + '<span style="margin-left:6px;white-space:nowrap">' + esc(methodSpec().short)
    + (sc.method === 'chla' ? ' µg/L' : '') + ' · 고정 눈금</span>'
    /* 스컴 구역이 있는 날만 범례에 세운다 — 없는 날 띄우면 「없음」을 못 읽는다 */
    /* 지도에 그린 것과 같은 수를 센다 — 묶은 뒤 기준이다 */
    + (((b.clusters || b.hotspots || []).filter(function (h) { return h.is_scum; }).length)
        ? '<span class="lg-scum" title="구역 면적의 40 % 이상이 수면 집적 — 먼저 걷어낼 곳">'
          + '<i></i>스컴 '
          + (b.clusters || b.hotspots || []).filter(function (h) { return h.is_scum; }).length + '곳</span>'
        : '');
  box.style.paddingBottom = '26px';
}

/* 지도 크게 — CSS 로 덮는다 (components.css:.mapbox-full 주석에 이유).
 *
 * `invalidateSize()` 를 **두 번** 부른다. 한 번만 부르면 예전 높이(폰 320px)로
 * 계산이 남아 아래쪽 타일과 번호가 통째로 안 보인다 — CSS 전이가 끝나기 전에
 * 재 버리기 때문이다. 다음 프레임과 260 ms 뒤에 각각 잰다. */
function toggleMapFull(want) {
  var box = document.querySelector('#map') && document.querySelector('#map').parentNode;
  if (!box) return;
  var on_ = want == null ? !box.classList.contains('mapbox-full') : !!want;
  box.classList.toggle('mapbox-full', on_);
  document.body.classList.toggle('map-full-on', on_);
  var b = $('zfull');
  if (b) b.title = on_ ? '지도 되돌리기 (Esc)' : '지도 크게 (Esc 로 되돌림)';
  if (!window.map) return;
  requestAnimationFrame(function () { map.invalidateSize(); });
  setTimeout(function () { map.invalidateSize(); }, 260);
}

function focusHotspot(h) {
  map.setView([h.lat, h.lon], Math.max(map.getZoom(), 16));
}

function doSearch() {
  var q = ($('q').value || '').trim();
  if (!q) return;
  var b = blk(); if (!b) return;
  /* 찾기는 묶기 전 구역도 받는다 — 「H7」로 찾는 사람이 있다 */
  var all = ((b.clusters || []).concat(b.hotspots || []))
    .map(function (h) { return { n: hotNo(h.id), lat: h.lat, lon: h.lon }; })
    .concat((S.sitesCfg || []).map(function (s) { return { n: s.name, lat: s.lat, lon: s.lon }; }));
  var hit = all.filter(function (x) { return x.n.indexOf(q) >= 0; })[0];
  if (hit) map.setView([hit.lat, hit.lon], 16);
  else $('q').setAttribute('placeholder', '「' + q + '」 검색 결과 없음');
}

function renderMap() {
  if (!map) initMap();
  renderChips();
  drawBase();
  if (!fitted) {                     /* 오버레이보다 먼저 — bounds 는 색인에 이미 있다 */
    map.invalidateSize();
    /* 판이 숨겨진 채(크기 0)로 맞추면 줌이 엉뚱하게 잡힌다 — 보일 때 다시 맞춘다 (pages.js:now.enter) */
    if (map.getSize().x > 0) { fitBounds(); fitted = true; }
  }
  drawMarkers();
  renderStamp();
  renderLegend();
  drawRGB();
  drawFrames();
  drawOverlay().then(renderMapNote);
}

/* 바깥을 누르면 배경 목록을 닫는다 (품질 도움말과 같은 태도) */
document.addEventListener('click', function () {
  document.querySelectorAll('.basepick').forEach(function (p) { p.hidden = true; });
});
