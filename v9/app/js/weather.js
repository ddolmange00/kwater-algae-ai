/* 기상 — 기상청 (v9/api/weather.py). 날씨누리를 흉내 낸 화면에 **진짜 날씨** 가 처음 들어온 자리.
 *
 * 세 군데에 곁들인다. 판정·경보 숫자는 하나도 안 바꾼다 — 방향과 꼬리표만.
 *
 *   전망 · 예측    실황 한 줄 + 3일 카드(하늘·기온·비·바람·**비행 적기 창**) + 녹조 신호(↗ ↘) — wxBlock()
 *   권고 타일      「촬영 적기」 — 3일 안 가장 좋은 창                                        — wxTile()
 *   비행별 기록    그날 기상(ASOS) 한 줄 + 꼬리표 (탁수 · 강풍 → 과소평가 · 흐림 · 잔잔)      — wxStatsRow()
 *   현황 히어로    촬영 시각 줄에 그날 날씨                                                    — wxFlightline()
 *   설정           서비스키 · ASOS 지점 · 연결 시험 · 기준표                                   — renderWeatherCfg()
 *
 * 키가 없으면 「기상 없음 · 설정 › 기상청 API」 한 줄만 — 있는 척 그리지 않는다. */
'use strict';

var WX_TTL = 10 * 60 * 1000;      /* 화면 쪽 재요청 간격 — 서버도 10분 캐시 */

function loadWeather(force) {
  var fresh = S.weather && S._wxAt && (Date.now() - S._wxAt) < WX_TTL;
  if (fresh && !force) return Promise.resolve(S.weather);
  if (S._wxLoading) return S._wxLoading;
  S._wxLoading = get('api/weather' + (force ? '?refresh=1' : '')).then(function (w) {
    S.weather = w; S._wxAt = Date.now(); S._wxLoading = null; return w;
  }, function (e) { S._wxLoading = null; S.weather = { ok: false, error: String(e.message || e) }; S._wxAt = Date.now(); return S.weather; });
  return S._wxLoading;
}
function loadWxFlights() {
  if (S.wxFlights) return Promise.resolve(S.wxFlights);
  if (S._wxfLoading) return S._wxfLoading;
  S._wxfLoading = get('api/weather/flights').then(function (w) { S.wxFlights = w; S._wxfLoading = null; return w; },
    function (e) { S._wxfLoading = null; S.wxFlights = { flights: {}, error: String(e.message || e) }; return S.wxFlights; });
  return S._wxfLoading;
}
/* 아직 없으면 불러오고 cb 로 다시 그리게 한다. 있으면 true. */
function wxEnsure(cb) {
  if (S.weather && S._wxAt && (Date.now() - S._wxAt) < WX_TTL) return true;
  loadWeather().then(function () { if (cb) cb(); });
  return !!S.weather;
}
function wxfEnsure(cb) {
  if (S.wxFlights) return true;
  loadWxFlights().then(function () { if (cb) cb(); });
  return false;
}

/* ── 낱말 ─────────────────────────────────────────────────────────── */
var SKY_ICON = { 1: '☀', 3: '⛅', 4: '☁' };
function skyTxt(sky, pty) { return pty ? (pty === 3 ? '눈' : pty === 4 ? '소나기' : '비') : ({ 1: '맑음', 3: '구름많음', 4: '흐림' }[sky] || ''); }
function skyIcon(sky, pty) { return pty ? '🌧' : (SKY_ICON[sky] || '☀'); }
function wxDay(d) {
  var t = new Date(); var today = t.getFullYear() + ('0' + (t.getMonth() + 1)).slice(-2) + ('0' + t.getDate()).slice(-2);
  var n = daysBetween(today, d);
  return n === 0 ? '오늘' : n === 1 ? '내일' : n === 2 ? '모레' : md(d);
}
/* 저작자표시 — 공공데이터포털 이용허락(공공누리 제1유형). 기상 자료가 보이는 곳마다 붙인다 */
function wxCredit() { return '<div class="wx-credit">자료: <b>기상청</b> 단기예보 · 지상관측(ASOS) — 공공데이터포털 · 공공누리 제1유형(저작자표시)</div>'; }
function wxSetup() { return '<a href="#weather" class="wx-setup">설정 › 기상청 API</a>'; }
function bindWxSetup(box) {
  Array.prototype.forEach.call(box.querySelectorAll('.wx-setup'), function (a) { on(a, 'click', function (e) { e.preventDefault(); setPage('weather'); }); });
}

/* ── 전망 · 예측 — 실황 + 3일 + 신호 ────────────────────────────────── */
function wxBlock(cb) {
  if (!wxEnsure(cb)) return '<div class="wx wx-none"><span class="ic">' + ico('sun') + '</span>기상 불러오는 중…</div>';
  var w = S.weather;
  if (!w.key) return '<div class="wx wx-none"><span class="ic">' + ico('sun') + '</span>기상 없음 · 서비스키 → ' + wxSetup() + '</div>';
  if (!w.ok) return '<div class="wx wx-none"><span class="ic">' + ico('sun') + '</span>기상청 응답 없음 · ' + esc(w.error || '') + ' · ' + wxSetup() + '</div>';
  var n = w.now, html = '<div class="wx">';
  /* 실황 */
  if (n) {
    html += '<div class="wx-now"><span class="wx-ic">' + skyIcon(n.sky, n.pty) + '</span>'
      + '<span class="wx-t"><b class="num">' + (n.t != null ? n.t.toFixed(1) : '—') + '</b><small>℃</small></span>'
      + '<span class="wx-g">바람 <b>' + esc(n.wd_txt || '') + ' ' + (n.ws != null ? n.ws.toFixed(1) : '—') + '</b><small>m/s</small></span>'
      + '<span class="wx-g">1시간 비 <b>' + (n.rn1 != null ? n.rn1 : 0) + '</b><small>mm</small></span>'
      + '<span class="wx-g">습도 <b>' + (n.reh != null ? Math.round(n.reh) : '—') + '</b><small>%</small></span>'
      + '<span class="wx-g">' + esc(skyTxt(n.sky, n.pty) || '') + '</span>'
      + '<span class="wx-src">실황 ' + esc((n.base || '').slice(8, 10)) + ':00 · 격자 ' + w.grid.nx + ',' + w.grid.ny + (w.stale ? ' · ' + esc(w.stale) : '') + '</span></div>';
  }
  /* 3일 */
  var byd = {}; (w.windows || []).forEach(function (x) { byd[x.date] = x; });
  html += '<div class="wx-days">' + (w.days || []).slice(0, 3).map(function (d) {
    var win = byd[d.date];
    var winHtml = !win ? '' : win.quality === 'no'
      ? '<span class="wx-win no">촬영 창 없음<small>' + esc(win.why || '') + '</small></span>'
      : '<span class="wx-win ' + win.quality + '">촬영 ' + win.from + '~' + win.to + '시 <b>' + (win.quality === 'good' ? '좋음' : '가능') + '</b>'
        + '<small>바람 ≤' + win.ws_max.toFixed(0) + ' m/s · ' + esc(skyTxt(win.sky, 0)) + '</small></span>';
    return '<div class="wx-day"><span class="wx-d"><b>' + wxDay(d.date) + '</b><small>' + md(d.date) + '(' + weekday(d.date) + ')</small></span>'
      + '<span class="wx-sky"><i>' + skyIcon(d.sky, 0) + '</i>' + esc(skyTxt(d.sky, 0)) + '</span>'
      + '<span class="wx-tt"><b class="num hi">' + (d.tmax != null ? Math.round(d.tmax) : '—') + '°</b> / <b class="num lo">' + (d.tmin != null ? Math.round(d.tmin) : '—') + '°</b></span>'
      + '<span class="wx-r">비 <b>' + d.pop + '</b>% ' + (d.pcp >= 0.5 ? '<b>' + d.pcp.toFixed(0) + '</b> mm' : '') + '</span>'
      + '<span class="wx-w">바람 <b>' + (d.ws_day != null ? d.ws_day.toFixed(1) : (d.ws_max != null ? d.ws_max.toFixed(1) : '—')) + '</b> m/s ' + esc(d.wd_txt || '') + (d.ws_max != null ? ' <small>최대 ' + d.ws_max.toFixed(0) + '</small>' : '') + '</span>'
      + winHtml + '</div>';
  }).join('') + '</div>';
  /* 녹조 신호 */
  var s = w.signal;
  if (s) {
    var A = { up: ['↗', 'up'], up1: ['↗', 'up1'], down: ['↘', 'down'], flat: ['→', 'flat'] }[s.dir] || ['→', 'flat'];
    html += '<div class="wx-sig ' + A[1] + '"><b>' + A[0] + '</b><span>날씨 → <strong>' + esc(s.text) + '</strong></span>'
      + (s.why.length ? '<small>' + s.why.map(esc).join(' · ') + '</small>' : '<small>고온·무풍·강우·강풍 어느 것도 아님</small>')
      + '<small class="note">' + esc(s.note) + ' · 숫자는 안 바꾼다 — 방향만</small></div>';
  }
  return html + wxCredit() + '</div>';
}

/* 예측 「왜 그렇게 보나」 한 줄 — 날씨 신호 */
function wxWhy() {
  var s = S.weather && S.weather.ok && S.weather.signal;
  if (!s) return '';
  var A = { up: '↗', up1: '↗', down: '↘', flat: '→' }[s.dir] || '→';
  return '<li class="wx-why"><i style="background:var(--sky)"></i><span>날씨 ' + A + ' ' + esc(s.text) + (s.why.length ? ' — ' + s.why.map(esc).join(' · ') : '') + ' <small>(기상청 3일 예보 · 방향만 · 기온은 수온 대리값)</small></span></li>';
}

/* 권고 타일 「촬영 적기」 — adviceTiles(.fc-tile) 또는 예측 「할 일」(.fp-todo) 과 같은 꼴 */
function wxTile(cls) {
  var w = S.weather;
  if (!w || !w.ok) return '';
  var wins = (w.windows || []).filter(function (x) { return x.quality !== 'no'; });
  var text, sub;
  if (wins.length) {
    var best = wins.filter(function (x) { return x.quality === 'good'; })[0] || wins[0];
    text = wxDay(best.date) + ' ' + best.from + '~' + best.to + '시 · ' + (best.quality === 'good' ? '좋음' : '가능');
    sub = '바람 ≤' + best.ws_max.toFixed(0) + ' m/s · ' + skyTxt(best.sky, 0) + ' · ' + best.hours + '시간';
  } else {
    var why = (w.windows || []).map(function (x) { return x.why; }).filter(Boolean);
    text = '3일 안 창 없음'; sub = why.length ? why[0] : '';
  }
  if (cls === 'fp-todo') {
    return '<div class="fp-todo"><span class="ic">' + ico('sun') + '</span><div class="tx"><span class="k">촬영 적기</span><b>' + esc(text) + '</b>' + (sub ? '<small>' + esc(sub) + '</small>' : '') + '</div></div>';
  }
  return '<div class="fc-tile"><span class="ic">' + ico('sun') + '</span><span class="tx"><span class="k">촬영 적기</span><b>' + esc(text) + '</b>'
    + (sub ? '<small class="wx-sub">' + esc(sub) + '</small>' : '') + '</span></div>';
}

/* ── 비행별 기록 — 그날 기상 한 줄 ─────────────────────────────────── */
var WX_FLAG = { rain: 'rain', wind: 'wind', cloud: 'cloud', calm: 'calm' };
function wxFlagPills(st) {
  return (st && st.flags || []).map(function (f) {
    return '<span class="wx-flag ' + (WX_FLAG[f.k] || '') + '" title="' + esc(f.d) + '">' + (f.k === 'calm' ? '' : '⚠ ') + esc(f.t) + '</span>';
  }).join('');
}
function wxStatsRow(rows, lbl, col, cb) {
  var w = S.wxFlights;
  if (!wxfEnsure(cb)) return lbl('날씨') + rows.map(function (r, i) { return col(i, 'wx', '<small>불러오는 중…</small>'); }).join('');
  var st = w.station || {};
  var head = '날씨<small>' + (st.name ? '기상청 ASOS ' + esc(st.name) + ' · ' + st.km + ' km' : '') + '</small>';
  if (w.error && !Object.keys(w.flights || {}).length) {
    return lbl(head) + rows.map(function (r, i) { return col(i, 'wx', '<small>' + (w.error === '서비스키 없음' ? '키 없음 · ' + wxSetup() : esc(w.error)) + '</small>'); }).join('');
  }
  return lbl(head) + rows.map(function (r, i) {
    var x = (w.flights || {})[r.date];
    if (!x) return col(i, 'wx', '<small>자료 없음</small>');
    return col(i, 'wx', '<span class="wx-line"><b class="num">' + (x.t_avg != null ? x.t_avg.toFixed(0) : '—') + '</b><small>℃</small> · <b class="num">' + (x.ws_avg != null ? x.ws_avg.toFixed(1) : '—') + '</b><small>m/s</small>'
      + (x.rain >= 1 ? ' · 비 <b class="num">' + x.rain.toFixed(0) + '</b><small>mm</small>' : '')
      + (x.rain_prev >= 1 ? ' · 전일 <b class="num">' + x.rain_prev.toFixed(0) + '</b><small>mm</small>' : '') + '</span>'
      + '<small>' + (x.cloud != null ? '구름 ' + x.cloud.toFixed(0) + '/10 · ' : '') + (x.sun_hr != null ? '일조 ' + x.sun_hr.toFixed(1) + 'h · ' : '') + '최대풍 ' + (x.ws_max != null ? x.ws_max.toFixed(0) : '—') + ' ' + esc(x.wd_txt || '') + '</small>'
      + '<span class="wx-flags">' + wxFlagPills(x) + '</span>');
  }).join('');
}

/* ── 히어로 촬영 시각 줄 — 그날 날씨 ──────────────────────────────── */
function wxFlightline(box) {
  if (!S.date) return;
  if (!wxfEnsure(function () { if (typeof renderFlightline === 'function' && S.st) renderFlightline(); })) return;
  var w = S.wxFlights, x = w && w.flights && w.flights[S.date];
  if (!x) return;
  var s = el('span', 'g wx-fl');
  s.innerHTML = '<span aria-hidden="true">🌤</span>그날 <b>' + esc(x.summary || '') + '</b>' + wxFlagPills(x);
  s.title = '자료: 기상청 ASOS ' + ((w.station || {}).name || '') + ' 일자료 — 공공데이터포털 · 공공누리 제1유형(저작자표시)';
  box.appendChild(s);
}

/* ── 설정 › 기상청 API ─────────────────────────────────────────────── */
function renderWeatherCfg() {
  var box = $('weather-body'), w = S.weather;
  if (!box) return;
  if (!w) { box.innerHTML = '<div class="empty">불러오는 중…</div>'; return; }
  var n = w.now, st = w.station || {}, L = w.limits || {};
  var html = '<div class="pt-strip">'
    + '<span class="' + (w.key ? 'ok' : 'no') + '">' + ico('sliders') + '서비스키 <b>' + (w.key ? esc(w.key_masked) : '없음') + '</b></span>'
    + '<span>' + ico('globe') + '격자 <b>' + w.grid.nx + ', ' + w.grid.ny + '</b> <small>(' + w.grid.lat.toFixed(3) + ', ' + w.grid.lon.toFixed(3) + ')</small></span>'
    + '<span>' + ico('pin') + 'ASOS <b>' + esc(st.name || '—') + '</b> <small>' + (st.km != null ? st.km + ' km' : '') + (st.auto ? ' · 자동' : '') + '</small></span>'
    + '<span class="' + (w.ok ? 'ok' : 'no') + '">' + ico('sun') + (w.ok
      ? '실황 <b>' + (n && n.t != null ? n.t.toFixed(1) + ' ℃' : '—') + '</b> <small>' + (n ? esc(n.wd_txt || '') + ' ' + (n.ws != null ? n.ws.toFixed(1) : '') + ' m/s' : '') + '</small>'
      : '연결 <b>' + esc(w.error || '없음') + '</b>') + '</span>'
    + '</div>';

  /* 입력 */
  html += '<div class="wx-form">'
    + '<label class="wx-f"><span>서비스키 <small>공공데이터포털 일반 인증키 · Decoding (Encoding 도 됨)</small></span>'
    + '<input id="wx-key" type="text" spellcheck="false" autocomplete="off" placeholder="' + (w.key ? '비워 두면 그대로 (' + esc(w.key_masked) + ')' : '여기에 붙여넣기') + '"></label>'
    + '<label class="wx-f"><span>ASOS 지점 <small>지난 비행일 기상 · 가까운 순</small></span><select id="wx-stn"><option value="">자동 — 가장 가까운 곳</option>'
    + (w.stations || []).map(function (s) { return '<option value="' + s.id + '"' + (!st.auto && s.id === st.id ? ' selected' : '') + '>' + esc(s.name) + ' (' + s.id + ') · ' + s.km + ' km</option>'; }).join('')
    + '</select></label>'
    + '<div class="wx-btns"><button class="btn btn-primary" id="wx-save">저장 · 연결 시험</button><button class="btn" id="wx-test">연결 시험만</button><span class="wx-msg" id="wx-msg"></span></div>'
    + '</div>';

  /* 안내 — 개조식 */
  html += '<div class="pt-group"><h3>키 받기</h3><ol class="wx-steps">'
    + '<li><a href="https://www.data.go.kr/" target="_blank" rel="noopener">공공데이터포털</a> 회원가입 → 로그인</li>'
    + '<li><a href="https://www.data.go.kr/data/15084084/openapi.do" target="_blank" rel="noopener">기상청_단기예보 ((구)_동네예보) 조회서비스</a> → 활용신청 (실황 · 예보)</li>'
    + '<li><a href="https://www.data.go.kr/data/15059093/openapi.do" target="_blank" rel="noopener">기상청_지상(종관, ASOS) 일자료 조회서비스</a> → 활용신청 (비행일 기상)</li>'
    + '<li>마이페이지 › 인증키 → <b>일반 인증키 (Decoding)</b> 복사 → 위에 붙여넣기 → 저장</li>'
    + '<li>신청 직후 「등록되지 않은 서비스키」 → 1시간쯤 뒤 다시 · 개발계정 하루 10,000건 (이 화면은 실황 10분 · 예보 1시간 캐시)</li>'
    + '<li>이용허락 <b>공공누리 제1유형 · 저작자표시</b> → 기상 자료가 보이는 곳마다 「자료: 기상청」 표기 (자동)</li>'
    + '</ol><p class="wx-alt">환경변수 <code>KMA_SERVICE_KEY</code> 가 있으면 그것이 먼저 · 파일은 <code>config/weather.json</code> (추적 안 함)</p></div>';

  html += '<div class="pt-group"><h3>쓰는 곳</h3><ul class="wx-ul">'
    + '<li><b>현황 › 전망 · 예측</b> — 실황 · 3일 예보 · <b>비행 적기 창</b> · 녹조 신호(↗ ↘)</li>'
    + '<li><b>통계 › 비행별 기록</b> — 그날 기온 · 바람 · 비 · 구름 + 꼬리표</li>'
    + '<li><b>현황 히어로</b> — 촬영 시각 줄에 그날 날씨</li>'
    + '<li>경보 · 판정 · 예측 숫자 — <b>안 바꾼다</b>. 방향과 꼬리표만</li></ul></div>';

  html += '<div class="pt-group"><h3>기준</h3><div class="wx-lim">'
    + '<div><b>촬영 적기</b><span>바람 ≤ ' + L.wind_good + ' m/s → 좋음 · ≤ ' + L.wind_ok + ' → 가능 · 강수확률 ≤ ' + L.pop_max + ' % · 비 없음 · ' + L.hour_from + '~' + L.hour_to + '시 · 2시간부터</span></div>'
    + '<div><b>녹조 신호</b><span>고온(최고 30 ℃ · 낮 평균 27) + 무풍(낮 평균 ≤ 2.5 m/s) → ↗ · 3일 비 ≥ 20 mm 또는 최대풍 ≥ 7 m/s → ↘ (일시)</span></div>'
    + '<div><b>비행일 꼬리표</b><span>당일 비 ≥ 5 · 전일 ≥ 10 mm → 탁수 · 최대풍 ≥ 7 m/s → 스컴 흩어짐(과소평가) · 전운량 ≥ 8 → 흐림 · 평균풍 ≤ 2 → 잔잔</span></div>'
    + '<div><b>한계</b><span>담수 수온 없음 → 기온은 대리값 · 격자 5 km → 호수 국지풍 못 잡음 · 풍향은 경향</span></div>'
    + '</div><p class="wx-alt">기준 숫자는 <code>v9/api/weather.py</code> 머리 상수 · 비행 이력과 대조해 맞춰 갈 것</p></div>';

  box.innerHTML = html;
  var msg = $('wx-msg');
  function done(r) {
    S.weather = null; S._wxAt = 0; S.wxFlights = null;
    if (r && r.error && !r.ok) { msg.className = 'wx-msg no'; msg.textContent = r.error; }
    else if (r && r.ok) { msg.className = 'wx-msg ok'; msg.textContent = '연결됨 · ' + (r.now && r.now.t != null ? r.now.t.toFixed(1) + ' ℃ · ' + (r.now.wd_txt || '') + ' ' + (r.now.ws != null ? r.now.ws.toFixed(1) : '') + ' m/s' : '실황 없음'); }
    loadWeather(true).then(renderWeatherCfg).then(function () { var m = $('wx-msg'); if (m && msg.textContent) { m.className = msg.className; m.textContent = msg.textContent; } });
  }
  on($('wx-save'), 'click', function () {
    var k = $('wx-key').value.trim(), stn = $('wx-stn').value;
    if (!k && !w.key) { msg.className = 'wx-msg no'; msg.textContent = '서비스키 필요'; return; }
    msg.className = 'wx-msg'; msg.textContent = '저장 · 시험 중…';
    post('api/weather', { key: k || undefined, asos_stn: stn || null }).then(function (r) {
      if (r.error) { msg.className = 'wx-msg no'; msg.textContent = r.error; return; }
      return post('api/weather/test').then(done);
    });
  });
  on($('wx-test'), 'click', function () {
    msg.className = 'wx-msg'; msg.textContent = '시험 중…';
    post('api/weather/test').then(done);
  });
}
PAGES.weather.enter = function () { loadWeather(true).then(renderWeatherCfg); };

/* ── 현장 › 날씨 — 날씨누리 「시간별 예보」 자리 그대로 ──────────────────
 * 실황 · 3일(촬영 창 · 녹조 신호) · 시간별 72시간(열이 시각) · 지난 비행 날씨. 판정 숫자는 없다 — 날씨 화면이다. */
function ensureWxPane() {
  if ($('pane-wx')) return;
  var pane = el('div', 'tabpane nr'); pane.id = 'pane-wx'; pane.hidden = true;
  pane.innerHTML = '<div class="sgt-head"><h1>날씨</h1><span class="sub" id="wxp-sub"></span>'
    + '<div class="right" style="margin-left:auto"><button class="btn btn-sm" id="wxp-refresh">새로 받기</button></div></div>'
    + '<div id="wxp-top"></div>'
    + '<section class="sec"><div class="sec-head"><h2>시간별</h2><span class="sub">72시간 · 열이 시각 · 아래 띠는 촬영 품질 (초록 좋음 · 파랑 가능 · 빨강 불가 · 옅음 낮 아님)</span></div><div class="sgt-wrap" id="wxp-hours"></div></section>'
    + '<section class="sec"><div class="sec-head"><h2>지난 비행 날씨</h2><span class="sub" id="wxp-fsub">그날 ASOS 일자료 · 꼬리표는 판정 해석용</span></div><div class="tblwrap" id="wxp-flights"></div></section>'
    + '<p class="st-note" id="wxp-note"></p>';
  ($('pane-forecast') || $('pane-stats') || $('pane-hist')).insertAdjacentElement('afterend', pane);
  on($('wxp-refresh'), 'click', function () {
    $('wxp-refresh').disabled = true;
    loadWeather(true).then(function () { $('wxp-refresh').disabled = false; renderWxPage(); });
  });
}
function wd16js(deg) {
  if (deg == null) return '';
  var D = ['북', '북북동', '북동', '동북동', '동', '동남동', '남동', '남남동', '남', '남남서', '남서', '서남서', '서', '서북서', '북서', '북북서'];
  return D[Math.floor(((deg + 11.25) % 360) / 22.5) % 16];
}
var WXQ = { good: '좋음', ok: '가능', no: '불가', off: '낮 아님' };
/* 서버(weather.py _quality)와 같은 규칙 — 서버가 q 를 안 주는 옛 응답에도 띠가 그려지게 */
function wxQ(h, L) {
  if (h.q) return h.q;
  if (h.h < (L.hour_from || 9) || h.h > (L.hour_to || 16)) return 'off';
  var ws = h.ws || 0, pop = h.pop || 0;
  if (h.pty || pop > (L.pop_max || 40) || ws > (L.wind_ok || 6)) return 'no';
  return (ws <= (L.wind_good || 4) && (h.sky || 1) !== 4 && pop <= 30) ? 'good' : 'ok';
}
function wxHourGrid(w) {
  var hs = (w.hours || []).slice(0, 72);
  if (!hs.length) return '<div class="empty"><b>예보 없음</b></div>';
  var n = hs.length, CW = 58, LBL = 96, L = w.limits || {};
  var col = function (i, cls, html) {
    var h = hs[i];
    return '<div class="sgt-c wxh' + (h.h === 0 ? ' day0' : '') + (i === 0 ? ' now' : '') + (cls ? ' ' + cls : '') + '">' + html + '</div>';
  };
  var lbl = function (html, cls) { return '<div class="sgt-l' + (cls ? ' ' + cls : '') + '">' + html + '</div>'; };
  var html = '<div class="sgt" style="grid-template-columns:' + LBL + 'px repeat(' + n + ',' + CW + 'px)">';
  html += lbl('시각', 'head') + hs.map(function (h, i) {
    return col(i, 'head', '<small>' + (h.h === 0 || i === 0 ? wxDay(h.date) : '&nbsp;') + '</small><b class="num">' + h.h + '시</b>');
  }).join('');
  html += lbl('하늘') + hs.map(function (h, i) { return col(i, 'sky', '<i>' + skyIcon(h.sky, h.pty) + '</i>'); }).join('');
  /* 기온 — 선 */
  var ts = hs.map(function (h) { return h.t; }), tmin = Math.min.apply(null, ts), tmax = Math.max.apply(null, ts), H = 70, top = 22, bot = 60;
  var Y = function (v) { return tmax === tmin ? (top + bot) / 2 : bot - (v - tmin) / (tmax - tmin) * (bot - top); };
  var pts = hs.map(function (h, i) { return [i * CW + CW / 2, Y(h.t)]; });
  var svg = '<svg class="sgt-svg" width="' + (n * CW) + '" height="' + H + '" viewBox="0 0 ' + (n * CW) + ' ' + H + '">'
    + '<path d="M' + pts.map(function (p) { return p[0].toFixed(1) + ' ' + p[1].toFixed(1); }).join(' L') + '" fill="none" stroke="var(--danger)" stroke-width="2"/>'
    + pts.map(function (p, i) {
      return (i % 3 === 0 ? '<text x="' + p[0].toFixed(1) + '" y="' + (p[1] - 8).toFixed(1) + '" text-anchor="middle" class="wxh-t">' + Math.round(hs[i].t) + '°</text>' : '')
        + '<circle cx="' + p[0].toFixed(1) + '" cy="' + p[1].toFixed(1) + '" r="2.5" fill="var(--danger)"/>';
    }).join('') + '</svg>';
  html += lbl('기온 <small>℃</small>') + '<div class="sgt-c line" style="grid-column: 2 / span ' + n + '">' + svg + '</div>';
  html += lbl('강수확률 <small>%</small>') + hs.map(function (h, i) {
    return col(i, 'pop', '<span class="wxh-bar"><i style="height:' + Math.round((h.pop || 0) * 0.28) + 'px"></i></span><b class="num' + ((h.pop || 0) >= 60 ? ' blue' : '') + '">' + (h.pop != null ? h.pop : '—') + '</b>');
  }).join('');
  html += lbl('강수 <small>mm</small>') + hs.map(function (h, i) {
    return col(i, '', h.pcp >= 0.5 ? '<b class="num blue">' + (h.pcp % 1 ? h.pcp.toFixed(1) : h.pcp) + '</b>' : '<span class="dim">—</span>');
  }).join('');
  html += lbl('바람 <small>m/s</small>') + hs.map(function (h, i) {
    return col(i, 'wind', '<b class="num' + ((h.ws || 0) > (L.wind_ok || 6) ? ' red' : '') + '">' + (h.ws != null ? h.ws.toFixed(0) : '—') + '</b><small>' + esc(wd16js(h.wd)) + '</small>');
  }).join('');
  html += lbl('습도 <small>%</small>') + hs.map(function (h, i) {
    return col(i, '', '<span class="dim num">' + (h.reh != null ? Math.round(h.reh) : '—') + '</span>');
  }).join('');
  html += lbl('촬영', 'last') + hs.map(function (h, i) {
    var q = wxQ(h, L);
    return col(i, 'last q-' + q, '<i class="wxh-q" title="' + (WXQ[q] || '') + '"></i>');
  }).join('');
  return html + '</div>';
}
function wxFlightTable() {
  var w = S.wxFlights;
  if (!wxfEnsure(renderWxPage)) return '<div class="empty">불러오는 중…</div>';
  var dates = Object.keys(w.flights || {}).sort().reverse();
  if (!dates.length) return '<div class="empty"><b>' + (w.error ? esc(w.error) : '색인된 비행 없음') + '</b></div>';
  return '<table class="table-col"><thead><tr><th>촬영일</th><th>기온 평균 · 최고</th><th>바람 평균 · 최대</th><th>비 당일 · 전일 · 3일</th><th>구름 · 일조</th><th>해석</th></tr></thead><tbody>'
    + dates.map(function (d) {
      var x = w.flights[d];
      if (!x) return '<tr><td><b>' + ymd(d) + '</b></td><td colspan="5" class="dim">자료 없음 (어제·오늘은 다음 날 나온다)</td></tr>';
      return '<tr><td><b>' + ymd(d) + '</b><small> ' + weekday(d) + '</small></td>'
        + '<td class="num">' + (x.t_avg != null ? x.t_avg.toFixed(1) : '—') + ' · ' + (x.t_max != null ? x.t_max.toFixed(1) : '—') + ' ℃</td>'
        + '<td class="num">' + (x.ws_avg != null ? x.ws_avg.toFixed(1) : '—') + ' · ' + (x.ws_max != null ? x.ws_max.toFixed(1) : '—') + ' m/s ' + esc(x.wd_txt || '') + '</td>'
        + '<td class="num">' + (x.rain || 0).toFixed(0) + ' · ' + (x.rain_prev || 0).toFixed(0) + ' · ' + (x.rain_3d || 0).toFixed(0) + ' mm</td>'
        + '<td class="num">' + (x.cloud != null ? x.cloud.toFixed(0) + '/10' : '—') + ' · ' + (x.sun_hr != null ? x.sun_hr.toFixed(1) + ' h' : '—') + '</td>'
        + '<td><span class="wx-flags left">' + (wxFlagPills(x) || '<span class="dim">—</span>') + '</span></td></tr>';
    }).join('') + '</tbody></table>';
}
function renderWxPage() {
  if (!$('pane-wx') || $('pane-wx').hidden) return;
  var w = S.weather;
  if (!wxEnsure(renderWxPage) || !w) { $('wxp-top').innerHTML = '<div class="empty">불러오는 중…</div>'; return; }
  var base = (w.base && w.base.vfcst) || '';
  $('wxp-sub').textContent = w.ok
    ? (w.region || '') + ' · 격자 ' + w.grid.nx + ',' + w.grid.ny + (base ? ' · 발표 ' + base.slice(4, 6) + '.' + base.slice(6, 8) + ' ' + base.slice(8, 10) + '시' : '') + (w.stale ? ' · ' + w.stale : '')
    : '';
  $('wxp-top').innerHTML = wxBlock(renderWxPage);
  bindWxSetup($('wxp-top'));
  $('wxp-hours').innerHTML = w.ok ? wxHourGrid(w) : '';
  $('wxp-flights').innerHTML = wxFlightTable();
  var st = S.wxFlights && S.wxFlights.station;
  if (st) $('wxp-fsub').textContent = '기상청 ASOS ' + st.name + ' (' + st.id + ') · ' + st.km + ' km · 꼬리표는 판정 해석용';
  var L = w.limits || {};
  $('wxp-note').textContent = w.ok
    ? '촬영 창: 바람 ≤ ' + L.wind_good + ' m/s 좋음 · ≤ ' + L.wind_ok + ' 가능 · 강수확률 ≤ ' + L.pop_max + ' % · 비 없음 · ' + L.hour_from + '~' + L.hour_to + '시. 기온은 수온의 대리값 · 격자 5 km 라 호수 국지풍은 못 잡는다. 기준은 설정 › 기상청 API.'
    : '';
}
PAGES.wx.enter = function () {
  ensureWxPane();
  $('pane-wx').hidden = false;
  renderWxPage();
};
