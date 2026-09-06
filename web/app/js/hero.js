/* 히어로 — 기상청 「33.5℃ 체감(33.6℃) / 어제보다 1℃ 높아요」 자리.
 *
 * 그 자리에 무엇을 놓을 것인가가 이 화면의 첫 결정이었다. 온도는 "지금 이 순간
 * 하나"이고, 우리에게 그에 해당하는 하나는 **대응 대상 면적**이다 — 상황실이
 * 배를 몇 척 띄울지가 이 숫자 하나로 갈린다.
 *
 * 지수 중앙값(p50)이 아니라 면적을 고른 이유: 지수는 무차원이라 상황실이 크기를
 * 못 가늠하고, 절대 농도로도 못 바꾼다(반사율이 상대값이다 — docs/REFLECT.md).
 * 면적은 ha 라는 아는 단위이고 배·인력과 바로 연결된다.
 *
 * 실측 CSS: .tmp{50px/68px,w500} small{.5em super} .chill{20px} .w-txt{21px center}
 *           .wrap-2 li{width:calc(99.9%/3)} li:before{1px×44px #D4D4D4} */
'use strict';

/* 고르개에 서는 촬영일 — **색인된 것과 아직 안 구운 것을 함께**, 최신 먼저.
 *
 * 예전에는 색인된 날짜만 세웠다. 그래서 받은 그대로 열면 고르개가 비어 있고, 무엇을
 * 해야 하는지는 「산출 › 촬영일로 가라」는 글 한 줄뿐이었다. 찍어 온 날이 목록에
 * 보이고 그 자리에서 돌릴 수 있어야 한다. */
function allDates() {
  var c = S.cfg || {}, out = [];
  (c.dates || []).forEach(function (d) { out.push({ date: d, ready: true }); });
  (c.pending || []).forEach(function (d) { out.push({ date: d, ready: false }); });
  out.sort(function (a, b) { return a.date < b.date ? 1 : a.date > b.date ? -1 : 0; });
  return out;
}
function isPending(d) { return ((S.cfg && S.cfg.pending) || []).indexOf(d) >= 0; }

function renderPlace() {
  var st = S.st;
  var region = S.cfg && S.cfg.region;
  $('place-name').textContent = (st && st.region) || (region && region.name) || '—';
  var sel = $('d-sel'), all = allDates(), sig = all.map(function (x) {
    return x.date + (x.ready ? '' : '*');
  }).join(',');
  if (sel.dataset.sig !== sig) {
    clear(sel);
    all.forEach(function (x) {
      var o = el('option'); o.value = x.date;
      o.textContent = ymd(x.date) + '(' + weekday(x.date) + ')' + (x.ready ? '' : ' · 산출 전');
      sel.appendChild(o);
    });
    sel.dataset.sig = sig;
  }
  sel.value = S.date || '';
  var i = all.map(function (x) { return x.date; }).indexOf(S.date);
  $('d-next').disabled = i <= 0;                          /* 최신 쪽 */
  $('d-prev').disabled = i < 0 || i >= all.length - 1;

  var f = st && st.flight;
  $('updated').innerHTML = st
    ? (f && f.start
       ? '촬영 <b>' + ymd(st.date) + '(' + weekday(st.date) + ') ' + hm(f.start) + '</b> 기준'
       : '촬영일 <b>' + ymd(st.date) + '(' + weekday(st.date) + ')</b> · 색인 ' + nowStamp())
    /* 산출 전이면 여기는 비운다 — 바로 아래 실행 판이 같은 말을 더 크게 한다.
       두 줄이 같은 문장을 되풀이하면 둘 다 안 읽힌다 (renderNoData). */
    : S.date && isPending(S.date)
    ? ''
    : all.length
    ? '촬영일을 고르십시오'
    : '촬영일이 없습니다 — <b>산출 › 촬영일 › 원본 넣기</b>로 밴드 폴더를 넣으십시오';
}

function renderHero() {
  var b = blk(), sc = scaleOf(), st = S.st;
  if (!b) return;

  /* 「전체 8.30 ha 중 (심각 4.43 ha)」 — 두 숫자의 관계를 말로 잇는다.
   * 「8.30 ha 심각(4.43 ha)」는 8.30 이 심각 면적인지 전체인지 읽히지 않았다. */
  $('hero-pre').textContent = '전체';
  $('hero-val').innerHTML = '<span>' + ha(b.act_ha) + '</span><small>ha</small>';
  $('hero-side').innerHTML = '중 심각 <b>' + ha(b.severe_ha) + ' ha</b>';

  /* "어제보다 1℃ 높아요" 자리 — 우리는 이전 **비행**이 기준이다.
     하루 전이 아니라 며칠 전일 수 있으므로 간격을 같이 적는다. */
  var d = st.delta, cmp = $('hero-cmp');
  if (d && d.act_ha != null) {
    var up = d.act_ha > 0, same = Math.abs(d.act_ha) < 0.05;
    cmp.innerHTML = same
      ? '직전 비행과 <b>동등</b>'
      /* 숫자에 색을 안 입힌다 — 바로 위 히어로의 「심각 24.3 ha」가 빨강이라,
       * 증감까지 빨갛게 하면 둘 중 어느 것이 위험을 뜻하는지 읽히지 않는다.
       * 방향은 「증가/감소」라는 말이 이미 말해 준다. */
      : '직전 비행 대비 <b>' + ha(Math.abs(d.act_ha))
        + ' ha</b> ' + (up ? '증가' : '감소')
        + (d.days ? ' <span style="color:var(--ink-3);font-size:.72em">('
                    + d.days + '일 만)</span>' : '');
  } else {
    cmp.innerHTML = '<span style="color:var(--ink-3);font-size:.8em">'
      + '직전 비행 없음</span>';
  }

  /* 등급 알약 — 색인이 정한 그 날 등급(p90 · greenalgae/service/index/build.py). 화면이 다시 세지 않는다 */
  var gmax = 0;
  if (b.grade != null) gmax = b.grade;
  else b.grade_ha.forEach(function (v, i) { if (v >= 0.005) gmax = i; });
  var pill = $('hero-grade');
  pill.hidden = false;
  pill.textContent = S.cfg.grade_names[gmax];   /* 등급 이름 그대로 — 「최고」「가장」 같은 말을 붙이면 없는 단계처럼 읽힌다 */
  pill.style.background = gradeHex(gmax, sc, S.cfg.ramp);

  renderTrio();
  renderFlightline();
}

/* 3분할 — 원본 「습도 / 바람 / 1시간강수량」 */
function renderTrio() {
  var b = blk(), sc = scaleOf(), box = clear($('trio'));
  var rows = [
    { lbl: '물 면적', val: ha(b.water_ha), unit: 'ha',
      tip: '4-클래스 모델이 수면이라 한 화소 면적' },
    { lbl: '최고 지수', val: fixVal(b.value && b.value.max, sc), unit: sc.method === 'chla' ? 'µg/L' : '',
      tip: '물 화소 안 최댓값 (고정 눈금)' },
    { lbl: '물가 편중', val: pct(b.shore_share), unit: '',
      tip: '대응 대상 중 물가 ' + S.cfg.shore_m + ' m 이내 비율' },
  ];
  /* 수면 집적(스컴) — 잰 날만 세운다. 규칙식이 안 구워진 날은 잴 수가 없어 null 이고,
     그때 0 을 적으면 「스컴이 없었다」로 읽힌다 (greenalgae/scum/detect.py:find). */
  if (S.st && S.st.scum_ha != null) {
    rows.push({ lbl: '수면 집적', val: ha(S.st.scum_ha), unit: 'ha',
      tip: '수면에 뜬 짙은 집적(스컴·매트) — 모델은 수면이라 하고 NDWI 는 육지라 한 곳' });
  }
  rows.forEach(function (r) {
    var li = el('li');
    li.title = r.tip;
    li.innerHTML = '<span class="lbl">' + esc(r.lbl) + '</span>'
      + '<span class="val num">' + esc(r.val)
      + (r.unit ? '<small>' + esc(r.unit) + '</small>' : '') + '</span>';
    box.appendChild(li);
  });
}

/* 촬영 시각 줄 — 원본 「일출 05:56 · 일몰 19:13」 */
function renderFlightline() {
  var st = S.st, f = st.flight, box = clear($('flightline'));
  function g(icon, lbl, val) {
    var s = el('span', 'g');
    s.innerHTML = '<span aria-hidden="true">' + icon + '</span>' + esc(lbl)
                + ' <b>' + esc(val) + '</b>';
    box.appendChild(s);
  }
  if (f && f.start) {
    g('🛫', '이륙', hm(f.start));
    g('🛬', '착륙', hm(f.end));
    if (f.frames) g('🎞', '프레임', f.frames + '장');
  } else {
    g('🛰', '촬영시각', '기록 없음');
  }
  box.appendChild(el('span', 'spacer'));
  g('📐', '해상도', (st.res_m != null ? st.res_m.toFixed(2) : '—') + ' m/화소');

  if (f && f.clock_skew) {
    var w = el('span', 'g');
    w.style.color = 'var(--warn)';
    w.textContent = '⚠ 프레임 시각 중복 (카메라 시계 오차)';
    box.appendChild(w);
  }
  wxFlightline(box);                                     /* 그날 날씨 — 기상청 ASOS (weather.js) */
}

/* ── 아직 산출 전인 촬영일 ────────────────────────────────────────────
 *
 * 찍어 온 날인데 아직 안 구운 것을 고르면, 본문 대신 이 판이 선다. 「산출 › 촬영일로
 * 가서 하십시오」라고 글로 미루지 않고 **여기서 바로 돌린다** — 상황실이 아침에 여는
 * 화면은 현황이고, 화면을 옮겨 다니게 하면 옮기다 만다.
 *
 * 본문(지도·히어로·목록)은 CSS 로 감춘다 (body.nodata). 지우지 않는 이유는 돌아올 때
 * 다시 그릴 것이 남아 있어야 해서다. */
var _ndTimer = null;

function ndPlanText(row) {
  var plan = (row && row.plan) || [];
  if (!plan.length) return '';
  return plan.map(function (k) { return (window.STEP_NAME && STEP_NAME[k]) || k; }).join(' → ');
}

function renderNoData() {
  var box = $('nodata-box');
  if (!box) return;
  clearTimeout(_ndTimer);
  if (S.st) { box.hidden = true; return; }
  box.hidden = false;

  var d = S.date || '';
  if (!d) {
    box.innerHTML = '<div class="empty"><b>촬영일이 없습니다</b>'
      + '<b>산출 › 촬영일 › 원본 넣기</b>에서 Blue · Green · Red · Rededge · Nir 다섯 폴더를 넣으십시오.</div>';
    return;
  }
  var p = S.pipe;
  if (!p) {
    box.innerHTML = '<div class="empty"><b>' + ymd(d) + ' — 아직 산출 전</b>불러오는 중…</div>';
    loadPipeline().then(renderNoData);
    return;
  }

  var row = (p.dates || []).filter(function (x) { return x.date === d; })[0] || {};
  var job = p.job || {}, q = p.queue || [];
  var running = job.state === 'running' && job.date === d;
  var qi = 0;
  for (var k = 0; k < q.length; k++) if (q[k].target === d) { qi = k + 1; break; }

  var head = '<div class="nd-head"><b>' + ymd(d) + '(' + weekday(d) + ')</b>'
    + '<span class="dim">아직 산출 전입니다</span></div>';

  if (running) {
    var n = (job.steps || []).length, i = job.step || 0;
    var pct = n > 1 ? Math.round(Math.max(0, i - 1) / n * 100) : 30;
    box.innerHTML = head
      + '<div class="dt-run"><b>' + esc(job.label || '진행 중') + '</b>'
      + '<span class="bar' + (n > 1 ? '' : ' ind') + '"><i style="width:' + pct + '%"></i></span></div>'
      + '<p class="dim">끝나면 이 화면이 저절로 채워집니다. <a href="#joblog">진행 기록</a></p>';
    _ndTimer = setTimeout(ndTick, 1500);
    return;
  }
  if (qi) {
    box.innerHTML = head + '<div class="dt-wait"><b>대기 ' + qi + '번째</b></div>';
    _ndTimer = setTimeout(ndTick, 1500);
    return;
  }
  if (!row.raw) {
    box.innerHTML = head
      + '<div class="empty"><b>원본이 없습니다</b>이 촬영일은 산출물만 남아 있습니다 — '
      + '<b>산출 › 촬영일</b>에서 상태를 보십시오.</div>';
    return;
  }

  var chain = ndPlanText(row);
  box.innerHTML = head
    + '<p class="nd-plan">할 일 ' + (row.frames ? '· 원본 ' + row.frames + '장 ' : '')
    + (chain ? '<b>' + esc(chain) + '</b>' : '') + '</p>'
    + '<button class="btn btn-pri" id="nd-run">이 촬영일 산출하기</button>'
    + '<p class="dim">몇 분에서 몇십 분 걸립니다. 도는 동안 다른 화면을 봐도 됩니다.</p>';
  on($('nd-run'), 'click', function () {
    var b = $('nd-run');
    b.disabled = true; b.textContent = '시작하는 중…';
    post('api/run', { kind: 'auto', date: d, queue: true })
      .then(function () { return loadPipeline(); })
      .then(renderNoData)
      .catch(function (e) {
        b.disabled = false; b.textContent = '이 촬영일 산출하기';
        box.insertAdjacentHTML('beforeend',
          '<p class="err">시작하지 못했습니다 — ' + esc(String((e && e.message) || e)) + '</p>');
      });
  });
}

/* 도는 동안의 되풀이. 그 날이 끝나면 색인 목록을 다시 받아 화면을 채운다. */
function ndTick() {
  var d = S.date;
  loadPipeline().then(function (p) {
    if (S.st || S.date !== d) return;
    var done = (p.dates || []).filter(function (x) { return x.date === d; })[0];
    if (done && done.index) {
      return loadConfig().then(function () { return loadDate(d); }).then(render);
    }
    renderNoData();
  }).catch(function () { _ndTimer = setTimeout(ndTick, 3000); });
}
