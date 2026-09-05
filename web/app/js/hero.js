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

function renderPlace() {
  var st = S.st;
  var region = S.cfg && S.cfg.region;
  $('place-name').textContent = (st && st.region) || (region && region.name) || '—';
  var sel = $('d-sel');
  if (sel.dataset.n !== String((S.cfg.dates || []).length)) {
    clear(sel);
    (S.cfg.dates || []).forEach(function (d) {            /* 최신 먼저 */
      var o = el('option'); o.value = d;
      o.textContent = ymd(d) + '(' + weekday(d) + ')';
      sel.appendChild(o);
    });
    sel.dataset.n = String((S.cfg.dates || []).length);
  }
  sel.value = S.date || '';
  var i = (S.cfg.dates || []).indexOf(S.date);
  $('d-next').disabled = i <= 0;                          /* 최신 쪽 */
  $('d-prev').disabled = i < 0 || i >= (S.cfg.dates || []).length - 1;

  var f = st && st.flight;
  $('updated').innerHTML = !st
    ? '색인된 촬영일이 없습니다 — <b>산출 › 촬영일</b>에서 원본을 전처리하고 산출하면 채워집니다'
    : f && f.start
    ? '촬영 <b>' + ymd(st.date) + '(' + weekday(st.date) + ') ' + hm(f.start) + '</b> 기준'
    : '촬영일 <b>' + ymd(st.date) + '(' + weekday(st.date) + ')</b> · 색인 ' + nowStamp();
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
