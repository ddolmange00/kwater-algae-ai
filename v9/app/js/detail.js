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
  var rows = (b && b.hotspots) || [];
  $('hot-count').textContent = rows.length ? rows.length + '곳' : '';

  if (!rows.length) {
    box.innerHTML = '<div class="empty"><b>대응 대상 구역 없음</b>'
      + (b && b.act_ha > 0
        ? '짙음 이상 ' + ha(b.act_ha) + ' ha · 출동 규모의 연속 구역 없음 · 물가 '
          + S.cfg.shore_m + ' m 제외 시 ' + ha(b.act_inner_ha) + ' ha'
        : '해당 촬영일 짙음 이상 없음') + '</div>';
    return;
  }

  box.innerHTML = '<div class="cards">' + rows.map(function (h, i) {
    var c = gradeHex(h.grade, sc, S.cfg.ramp);
    return '<button class="card" data-h="' + esc(h.id) + '">'
      + '<span class="rank" style="background:' + c + '">' + esc(hotNo(h.id)) + '</span>'
      + '<span class="body"><span class="t">' + esc(S.cfg.grade_names[h.grade])
      + ' · ' + ha(h.ha) + ' ha</span>'
      + '<span class="d">반경 약 ' + (h.radius_m || '—') + ' m · 지수 중앙 '
      + fixVal(h.value && h.value.p50, sc) + ' · 최고 '
      + fixVal(h.value && h.value.max, sc) + ' · 겹침 ' + (h.count_median || '—') + '장</span></span>'
      + '<span class="n">' + (i + 1) + '<small>순위</small></span></button>';
  }).join('') + '</div>';

  Array.prototype.forEach.call(box.querySelectorAll('[data-h]'), function (btn) {
    on(btn, 'click', function () {
      var h = rows.filter(function (x) { return x.id === btn.dataset.h; })[0];
      if (h) openHotspot(h);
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
    + '<div class="mo-foot"><button class="no" onclick="closeModal()">닫기</button>'
    + '<button class="go" id="mk-ticket">출동 지시 만들기</button></div>');
  on($('mk-ticket'), 'click', function () { openTicketForm(h); });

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
 * v8 화면(:8012)을 따로 열어야 했는데, 지시를 보는 곳과 넘기는 곳이 다르면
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
    + '<div class="mo-foot"><button class="no" onclick="closeModal()">닫기</button>'
    + '<button class="go" id="tk-up">저장</button></div>');

  if (t.lat != null) focusHotspot({ lat: t.lat, lon: t.lon });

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
