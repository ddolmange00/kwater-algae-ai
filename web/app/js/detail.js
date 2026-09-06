/* 대응 대상 목록 · 핫스팟 상세 · 출동 지시.
 *
 * 화면이 값을 보여 주기만 하면 모니터가 되고, 여기서 배를 띄울 수 있어야 대응이 된다.
 * 그 경계가 이 파일이다.
 *
 * **좌표는 사람이 옮겨 적지 않는다.** 핫스팟의 lat/lon 을 그대로 지시에 싣는다 —
 * 옮겨 적는 순간 판정과 지시가 다른 곳을 가리키고, 나중에 대응 효과를 못 되짚는다.
 * 그리고 그 좌표는 **물가를 깎은 판정**에서 나온 것이다(`grade.SHORE_M`): 물가 혼합화소
 * 오탐으로 헛출동시키는 비용이 연안 녹조를 조금 놓치는 비용보다 크기 때문이다. */
'use strict';

/* ── 대응 대상 목록 ─────────────────────────────────────────────── */
function renderHotList() {
  var b = blk(), sc = scaleOf(), box = $('hot-list');
  /* 순위는 색인이 매긴다 (greenalgae/service/index/zones.py:prioritize — ha × 짙기(p50)). 화면은 그 순서로만 */
  /* 붙어 있는 구역은 한 건으로 — 색인이 아니라 서버가 설정값(k)으로 묶어 준다
     (greenalgae/service/index/clusters.py · 설정 › 판정·경보 기준에서 조절). */
  var rows = ((b && (b.clusters || b.hotspots)) || []).slice()
    .sort(function (x, y) { return (x.priority || 99) - (y.priority || 99); });
  $('hot-count').textContent = rows.length ? rows.length + '곳' : '';

  if (!rows.length) {
    box.innerHTML = '<div class="empty"><b>대응 대상 구역 없음</b>'
      + (b && b.act_ha > 0
        ? '짙음 이상 ' + ha(b.act_ha) + ' ha · 출동 규모의 연속 구역 없음 · 물가 '
          + S.cfg.shore_m + ' m 제외 시 ' + ha(b.act_inner_ha) + ' ha'
        : '해당 촬영일 짙음 이상 없음') + '</div>';
    return;
  }

  /* 번호 대신 그 자리 사진 — 어디인지는 그림이 말한다. 다섯 뒤는 접는다 */
  var SHOW = 5, more = rows.length > SHOW && !S.hotAll;
  var html = '<div class="cards hot">' + rows.slice(0, more ? SHOW : rows.length).map(function (h, i) {
    var c = gradeHex(h.grade, sc, S.cfg.ramp), pr = h.priority || (i + 1);
    /* 스컴 구역 — 같은 ha 라도 대응이 다르다 (뜬 것은 걷어내고, 풀린 것은 지켜본다) */
    var tags = ((h.n_zone || 1) > 1 ? '<span class="tag grp">' + h.n_zone + '곳 묶음</span>' : '')
      + (h.is_scum ? '<span class="tag scum">스컴 ' + Math.round(h.scum_share * 100) + '%</span>' : '')
      + (h.shore_only ? '<span class="tag warn">물가 걸침</span>' : '')
      + (h.suspect ? '<span class="tag sus">오탐 가능성 ' + esc(h.suspect) + '</span>' : '');
    var r = Math.max(120, Math.min(600, Math.round((h.radius_m || 150) * 1.8)));
    return '<button class="card' + (pr <= 3 ? ' top' : '') + '" data-h="' + esc(h.id) + '" style="--c:' + c + '">'
      + '<span class="pic"><img alt="" loading="lazy" src="api/preview?date=' + esc(S.date) + '&w=136&h=76&lat=' + h.lat + '&lon=' + h.lon + '&r=' + r + '" onerror="this.parentNode.classList.add(\'none\')"><i class="ph">—</i></span>'
      + '<span class="body"><span class="t">' + esc(S.cfg.grade_names[h.grade]) + ' · ' + ha(h.ha) + ' ha' + tags + '</span>'
      + '<span class="d">짙기 <b>' + Math.round((h.intensity || 0) * 100) + '%</b> · 반경 약 ' + (h.radius_m || '—') + ' m · 지수 중앙 '
      + fixVal(h.value && h.value.p50, sc) + ' · 최고 ' + fixVal(h.value && h.value.max, sc) + ' · 겹침 ' + (h.count_median || '—') + '장'
      + (h.scum_ha != null && h.scum_ha > 0 ? ' · 수면 집적 ' + ha(h.scum_ha) + ' ha' : '')
      + ((h.n_zone || 1) > 1 ? ' · ' + (h.members || []).join(', ') : '') + '</span></span>'
      + '<span class="n">' + pr + '<small>순위</small></span></button>';
  }).join('') + '</div>'
    + (rows.length > SHOW ? '<button class="btn btn-sm hot-more" id="hot-more">' + (more ? rows.length - SHOW + '곳 더 보기' : '접기') + '</button>' : '');
  box.innerHTML = html;
  on($('hot-more'), 'click', function () { S.hotAll = !S.hotAll; renderHotList(); });

  Array.prototype.forEach.call(box.querySelectorAll('[data-h]'), function (btn) {
    on(btn, 'click', function () {
      var h = rows.filter(function (x) { return x.id === btn.dataset.h; })[0];
      if (h) openHotspot(h);
    });
  });
}

/* ── 다시 볼 곳 — 판정이 아니라 표시 ────────────────────────────────
 * 짙음이상인데 물가에만 있고 작아서 출동 목록에서 뺀 덩어리 (zones.suspects).
 * 버렸다는 것을 남기는 자리다 — 여기서 고칠 것은 없고, 눌러서 눈으로 본다.
 * 「그 날만 제외」는 스컴 후처리와 함께 없어졌다 (2026-09-04). */
function renderSuspects() {
  var sec = $('sus-sec'), box = $('sus-list'), st = S.st;
  if (!sec) return;
  var rows = (st && st.suspects) || [];
  var show = rows.length && S.method === 'ai';
  sec.hidden = !show;
  if (!show) return;
  var sum = rows.reduce(function (a, u) { return a + (+u.ha || 0); }, 0);
  $('sus-count').textContent = rows.length + '곳 · 합 ' + sum.toFixed(2) + ' ha';
  box.innerHTML = '<div class="sus-rows">' + rows.map(function (u) {
    /* 둘레를 못 재면 jump 가 없다 — 없는 값을 0.00 으로 지어내지 않는다 */
    var jp = u.jump == null ? '<span class="dim">둘레 못 잼</span>'
      : '둘레와 지수 차 ' + (+u.jump).toFixed(2)
        + ' <span class="dim">(안 ' + (+u.inside).toFixed(2) + ' · 밖 ' + (+u.around).toFixed(2) + ')</span>';
    return '<div class="sus-row" data-s="' + esc(u.id) + '">'
      + '<span class="id">' + esc(u.id) + '</span>'
      + '<span class="body"><b>' + (+u.ha).toFixed(2) + ' ha</b> · 물가 '
      + Math.round((u.shore_frac || 0) * 100) + '% · ' + jp + '</span>'
      + '<span class="acts"><button class="btn btn-sm" data-look="' + esc(u.id) + '">지도</button></span>'
      + '</div>';
  }).join('') + '</div>'
    + '<p class="tbl-note">※ 출동 대상이 아닙니다 — 물가 ' + 10 + ' m 를 깎으면 남지 않고 '
    + '0.30 ha 도 안 돼 구역 목록에서 뺀 것입니다. 물가 혼합화소 오탐일 수 있어 '
    + '<b>눈으로 한 번 보라</b>는 표시입니다.</p>';

  var find = function (id) { return rows.filter(function (u) { return u.id === id; })[0]; };
  Array.prototype.forEach.call(box.querySelectorAll('[data-look]'), function (b) {
    on(b, 'click', function () {
      var u = find(b.dataset.look);
      if (u && window.map) { map.setView([u.lat, u.lon], Math.max(map.getZoom(), 17)); }
    });
  });
}

/* ── 모달 ────────────────────────────────────────────────────────── */
function openModal(html, wide) {
  var card = $('modal-card');
  card.innerHTML = html;
  card.classList.toggle('wide', !!wide);       /* 사진 모달(mapview.js:openFrame)만 넓게 */
  $('modal').hidden = false;
  var x = card.querySelector('.x');
  if (x) on(x, 'click', closeModal);
}
function closeModal() {
  $('modal').hidden = true;
  /* 연 쪽이 정리할 것이 있으면 한 번 부른다 (지도 위 강조 등) — 닫는 길이 셋(✕·바깥·Esc)이라 여기서 */
  if (S.onModalClose) { var f = S.onModalClose; S.onModalClose = null; try { f(); } catch (e) { console.error(e); } }
}

function openHotspot(h) {
  var sc = scaleOf(), c = gradeHex(h.grade, sc, S.cfg.ramp);
  focusHotspot(h);
  openModal(
    '<div class="mo-head"><span class="lv" style="background:' + c + '">'
    + esc(S.cfg.grade_names[h.grade]) + '</span>'
    + '<h3>' + esc(hotNo(h.id)) + '번 · ' + ha(h.ha) + ' ha</h3>'
    + '<button class="x" aria-label="닫기">✕</button></div>'
    + '<div class="mo-body"><dl class="kv">'
    + kv('투입 우선순위', (h.priority || '—') + '순위 · 점수 ' + (h.score != null ? (+h.score).toFixed(2) : '—') + ' (면적 × 짙기)'
         + (h.shore_only ? ' · 물가에 걸친 덩어리' : '') + (h.suspect ? ' · 오탐 가능성 ' + h.suspect + ' 겹침' : ''))
    + kv('짙기 (눈금 안 위치)', Math.round((h.intensity || 0) * 100) + '%')
    + kv('좌표', h.lat.toFixed(6) + ', ' + h.lon.toFixed(6))
    + kv('넓이', ha(h.ha) + ' ha (반경 약 ' + (h.radius_m || '—') + ' m)')
    + kv('지수 중앙', fixVal(h.value && h.value.p50, sc))
    + kv('지수 최고', fixVal(h.value && h.value.max, sc))
    + kv('겹침 장수', (h.count_median || '—') + ' 장')
    + kv('관측 표준편차', (h.std_median == null ? '—' : h.std_median))
    + kv('판정', methodSpec().label)
    + kv('촬영일', ymd(S.date))
    + '</dl>'
    + '<div class="callout">좌표 산출 기준: <b>물가 ' + S.cfg.shore_m + ' m 제외</b> 판정 · '
    + '지도 표시는 미제외 값이므로 구역이 다소 넓게 보임</div>'
    + '</div>'
    + '<p class="ph-fail" id="hs-fail" hidden></p>'
    + '<div class="mo-foot"><button class="no" onclick="closeModal()">닫기</button>'
    + '<button class="no" id="hs-photo">원본 사진 · AI 겹쳐 보기</button>'
    + '<button class="go" id="mk-ticket">출동 지시 만들기</button></div>');
  on($('mk-ticket'), 'click', function () { openTicketForm(h); });
  /* 「지도에 칠해진 색」만 보고 배를 띄울지 정하는 것과, 그 자리를 찍은 원본 한 장에
     AI 판정을 겹쳐 보고 정하는 것은 다른 판단이다 (mapview.js openFrameAt). */
  on($('hs-photo'), 'click', function () {
    var b = $('hs-photo');
    b.disabled = true; b.textContent = '사진 찾는 중…';
    openFrameAt(h.lat, h.lon, function () { openHotspot(h); }, function (msg) {
      b.disabled = false; b.textContent = '원본 사진 · AI 겹쳐 보기';
      var f = $('hs-fail'); if (f) { f.textContent = msg; f.hidden = false; }
    });
  });

  function kv(k, v) { return '<dt>' + esc(k) + '</dt><dd>' + esc(v) + '</dd>'; }
}

function openTicketForm(h) {
  var works = (S.cfg.works || []).map(function (w) {
    return '<option value="' + esc(w) + '">' + esc(w) + '</option>';
  }).join('');
  var crew = [{ id: '', name: '(미배정)' }]
    .concat((S.ops && S.ops.crew) || [])
    .map(function (c) {
      return '<option value="' + esc(c.id) + '">' + esc(c.name || c.id) + '</option>';
    }).join('');

  openModal(
    '<div class="mo-head"><h3>출동 지시 — ' + esc(hotNo(h.id)) + '번 · ' + ha(h.ha) + ' ha</h3>'
    + '<button class="x" aria-label="닫기">✕</button></div>'
    + '<div class="mo-body">'
    + '<div class="callout">대상 ' + ha(h.ha) + ' ha · '
    + h.lat.toFixed(6) + ', ' + h.lon.toFixed(6)
    + ' · <b>판정값 그대로 기재</b> (수동 수정 불가)</div>'
    + '<div class="mo-field"><label for="tk-work">작업</label>'
    + '<select id="tk-work">' + works + '</select></div>'
    + '<div class="mo-field"><label for="tk-who">담당</label>'
    + '<select id="tk-who">' + crew + '</select></div>'
    + '<div class="mo-field"><label for="tk-memo">메모</label>'
    + '<textarea id="tk-memo" placeholder="현장 전달 사항"></textarea></div>'
    + '<p class="mo-msg" id="tk-msg"></p></div>'
    + '<div class="mo-foot"><button class="no" onclick="closeModal()">취소</button>'
    + '<button class="go" id="tk-send">발행</button></div>');

  on($('tk-send'), 'click', function () {
    var btn = this;
    btn.disabled = true;
    $('tk-msg').textContent = '보내는 중…';
    fetch('api/ticket', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        date: S.date, method: S.method, hotspot: h.id,
        work: $('tk-work').value,
        assignee: $('tk-who').value || null,
        memo: $('tk-memo').value,
      }),
    }).then(function (r) { return r.json(); }).then(function (t) {
      if (t.error) throw new Error(t.error);
      $('tk-msg').style.color = 'var(--q2)';
      $('tk-msg').textContent = t.id + ' 발행 완료 · 대응 탭에서 확인';
      return loadOps().then(function () {
        renderOps();
        setTimeout(function () { closeModal(); setTab('ops'); }, 900);
      });
    }).catch(function (e) {
      btn.disabled = false;
      $('tk-msg').style.color = 'var(--warn)';
      $('tk-msg').textContent = '발행 실패 · ' + (e.message || e);
    });
  });
}

document.addEventListener('keydown', function (e) {
  if (e.key === 'Escape') closeModal();
});
document.addEventListener('click', function (e) {
  if (e.target && e.target.id === 'modal-mask') closeModal();
});

/* ── 출동 지시 — 상태 바꾸기 ───────────────────────────────────────
 * 예전에는 이 화면이 지시를 **만들기만** 했다. 대기 → 진행 → 완료로 넘기려면
 * greenalgae 화면(:8012)을 따로 열어야 했는데, 지시를 보는 곳과 넘기는 곳이 다르면
 * 상황실이 두 화면을 오간다. API 는 이미 있었고 화면만 없었다. */
function openTicket(t) {
  var st = S.cfg.ticket_status || ['대기', '진행', '완료'];
  var crew = [{ id: '', name: '(미배정)' }].concat((S.ops && S.ops.crew) || []);

  openModal(
    '<div class="mo-head"><span class="lv" style="background:var(--sky)">'
    + esc(t.id) + '</span><h3>' + esc(t.work || '작업 미정') + '</h3>'
    + '<button class="x" aria-label="닫기">✕</button></div>'
    + '<div class="mo-body"><dl class="kv">'
    + kv('대상', t.source || '지도 지정')
    + kv('좌표', t.lat == null ? '—' : t.lat.toFixed(6) + ', ' + t.lon.toFixed(6))
    + kv('넓이', t.ha == null ? '—' : ha(t.ha) + ' ha')
    + kv('판정일', t.date ? ymd(t.date) : '—')
    + kv('만든 때', (t.created_at || '').replace('T', ' ').slice(0, 16))
    + (t.done_at ? kv('완료', t.done_at.replace('T', ' ').slice(0, 16)) : '')
    + '</dl>'
    + '<div class="mo-field"><label for="tk-st">상태</label>'
    + '<select id="tk-st">' + st.map(function (x) {
        return '<option value="' + esc(x) + '"' + (x === t.status ? ' selected' : '')
             + '>' + esc(x) + '</option>';
      }).join('') + '</select></div>'
    + '<div class="mo-field"><label for="tk-who2">담당</label>'
    + '<select id="tk-who2">' + crew.map(function (c) {
        return '<option value="' + esc(c.id) + '"' + (c.id === t.assignee ? ' selected' : '')
             + '>' + esc(c.name || c.id) + '</option>';
      }).join('') + '</select></div>'
    + '<div class="mo-field"><label for="tk-memo2">메모</label>'
    + '<textarea id="tk-memo2">' + esc(t.memo || '') + '</textarea></div>'
    + '<p class="mo-msg" id="tk-msg2"></p></div>'
    /* 지우기는 **왼쪽 끝**에 둔다 — 저장 옆에 두면 잘못 누른다.
       잘못 발행한 지시를 「완료」로 덮으면 한 적 없는 작업이 한 것으로 남는다. */
    + '<div class="mo-foot"><button class="danger" id="tk-del">지우기</button>'
    + '<span style="flex:1"></span>'
    + (t.lat == null ? ''
       : '<button class="no" id="tk-photo">원본 사진 · AI 겹쳐 보기</button>')
    + '<button class="no" onclick="closeModal()">닫기</button>'
    + '<button class="go" id="tk-up">저장</button></div>');

  if (t.lat != null) focusHotspot({ lat: t.lat, lon: t.lon });

  /* 배를 보내기 전에 「거기 실제로 무엇이 떠 있나」를 한 번 본다. 지시가 다른 촬영일에
     만들어진 것이면 그 날로 먼저 옮긴다 — 사진은 촬영일마다 다르다. */
  if (t.lat != null) on($('tk-photo'), 'click', function () {
    var b = $('tk-photo'), back = function () { openTicket(t); };
    b.disabled = true; b.textContent = '사진 찾는 중…';
    var fail = function (msg) {
      b.disabled = false; b.textContent = '원본 사진 · AI 겹쳐 보기';
      $('tk-msg2').style.color = 'var(--ink-2)';
      $('tk-msg2').textContent = msg;
    };
    var go = function () { openFrameAt(t.lat, t.lon, back, fail); };
    if (t.date && t.date !== S.date) loadDate(t.date).then(function () { render(); go(); });
    else go();
  });

  on($('tk-del'), 'click', function () {
    NURI.ask({ title: esc(t.id) + ' 지시를 지웁니다',
               lines: [(t.work || '작업 미정') + (t.ha == null ? '' : ' · ' + ha(t.ha) + ' ha'),
                       '되돌릴 수 없습니다 · 작업 기록에는 남습니다'],
               ok: '지우기' }).then(function (yes) {
      if (!yes) return;
      $('tk-msg2').textContent = '지우는 중…';
      post('api/ticket', { id: t.id, delete: true }).then(function (r) {
        if (r.error) throw new Error(r.error);
        return loadOps().then(function () { renderOps(); closeModal(); });
      }).catch(function (e) {
        $('tk-msg2').style.color = 'var(--danger)';
        $('tk-msg2').textContent = String(e.message || e);
      });
    });
  });

  on($('tk-up'), 'click', function () {
    var btn = this;
    btn.disabled = true;
    $('tk-msg2').textContent = '보내는 중…';
    fetch('api/ticket', {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        id: t.id, status: $('tk-st').value,
        assignee: $('tk-who2').value || null, memo: $('tk-memo2').value,
      }),
    }).then(function (r) { return r.json(); }).then(function (r) {
      if (r.error) throw new Error(r.error);
      $('tk-msg2').style.color = 'var(--q2)';
      $('tk-msg2').textContent = r.status + ' 으로 변경';
      return loadOps().then(function () {
        renderOps();
        setTimeout(closeModal, 700);
      });
    }).catch(function (e) {
      btn.disabled = false;
      $('tk-msg2').style.color = 'var(--warn)';
      $('tk-msg2').textContent = '변경 실패 · ' + (e.message || e);
    });
  });

  function kv(k, v) { return '<dt>' + esc(k) + '</dt><dd>' + esc(v) + '</dd>'; }
}
