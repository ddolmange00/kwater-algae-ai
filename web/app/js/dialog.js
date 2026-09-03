/* 다이얼로그 · 토스트 — 앱 전체가 같은 문법으로 묻고 알린다.
 *
 * 브라우저 기본 confirm()/alert() 은 스타일이 없고, 사유·걸리는 시간·되돌리기 가능
 * 여부를 못 적으며, 크롬이 반복되면 억제한다. 몇 분짜리 산출을 한 줄 confirm 으로
 * 시작하면 무엇을 눌렀는지 남지 않는다. 그래서 하나로 모은다:
 *
 *     NURI.ask({title, lines, ok, danger})        → Promise<bool>     확인
 *     NURI.choose({title, lines, buttons})        → Promise<id|null>  셋 이상 갈림
 *     NURI.pick({title, lines, items})            → Promise<id|null>  목록에서 하나
 *     NURI.form({title, fields, ok})              → Promise<obj|null> 입력
 *     NURI.notify(text, {action, err})                                토스트 (jobsui.js:showToast)
 *
 * 모양은 녹조누리 모달(.mo-head 2px 선 · 개조식 본문 · [취소][실행])과 같다 — 출동 지시
 * 모달과 같은 문법이어야 한 앱으로 읽힌다. 라벨링·학습·뷰어 모듈도 window.NURI 로 쓴다.
 * Esc = 취소 · Enter = 기본 단추. */
'use strict';

window.NURI = (function () {
  var box = null, sheet = null, resolveFn = null, prevFocus = null;

  function ensure() {
    if (box) return;
    box = $('dlg');
    sheet = box.querySelector('.sheet');
    on(box.querySelector('.mask'), 'click', function () { close(null); });
    on(sheet, 'click', function (e) {
      var t = e.target.closest('[data-x],[data-r],[data-pick]');
      if (!t || t.disabled) return;
      if (t.hasAttribute('data-x')) return close(null);
      if (t.hasAttribute('data-pick')) return close(t.dataset.pick);
      if (t.hasAttribute('data-r')) return close(t.dataset.r);
    });
    document.addEventListener('keydown', function (e) {
      if (box.hidden) return;
      if (e.key === 'Escape') { e.preventDefault(); close(null); }
      else if (e.key === 'Enter' && e.target.tagName !== 'TEXTAREA' && !e.target.closest('.dl-list')) {
        var d = sheet.querySelector('[data-r="1"],[data-default]');
        if (d && !d.disabled) { e.preventDefault(); d.click(); }
      }
    });
  }

  function open(html, ready) {
    ensure();
    if (resolveFn) close(null);                 /* 겹치면 앞 것을 닫는다 */
    prevFocus = document.activeElement;
    sheet.innerHTML = html;
    box.hidden = false;
    return new Promise(function (res) {
      resolveFn = res;
      if (ready) ready(sheet);
    });
  }

  function close(v) {
    if (!resolveFn) return;
    var r = resolveFn;
    resolveFn = null;
    box.hidden = true;
    sheet.innerHTML = '';
    if (prevFocus && prevFocus.focus) { try { prevFocus.focus(); } catch (e) { /* */ } }
    r(v);
  }

  function head(title) {
    return '<div class="mo-head"><h3>' + esc(title) + '</h3>'
      + '<button class="x" data-x aria-label="닫기">×</button></div>';
  }
  function lines(ls) {
    if (!ls || !ls.length) return '';
    return '<ul class="dl-lines">' + ls.map(function (l) {
      return '<li>' + (l && l.html != null ? l.html : esc(l)) + '</li>';
    }).join('') + '</ul>';
  }
  function body(o) {
    return '<div class="mo-body">' + (o.text ? '<p class="dl-text">' + esc(o.text) + '</p>' : '')
      + lines(o.lines) + (o.html || '') + '</div>';
  }
  function foot(btns) {
    return '<div class="mo-foot">' + btns.map(function (b) {
      return '<button class="' + (b.kind === 'danger' ? 'go danger' : b.kind === 'ghost' ? 'no' : 'go')
        + '" data-r="' + esc(b.id) + '"' + (b.def ? ' data-default' : '') + '>' + esc(b.label) + '</button>';
    }).join('') + '</div>';
  }

  /* 확인 — 예/아니오 */
  function ask(o) {
    return open(head(o.title) + body(o) + foot([
      { id: '0', label: o.cancel || '취소', kind: 'ghost' },
      { id: '1', label: o.ok || '실행', kind: o.danger ? 'danger' : 'go', def: true },
    ]), function (s) { var b = s.querySelector('[data-r="1"]'); if (b) b.focus(); })
      .then(function (v) { return v === '1'; });
  }

  /* 갈림 — 단추 셋 이상. buttons: [{id, label, kind}] */
  function choose(o) {
    return open(head(o.title) + body(o) + foot(o.buttons), function (s) {
      var b = s.querySelector('[data-default]') || s.querySelector('.mo-foot .go'); if (b) b.focus();
    });
  }

  /* 목록에서 하나 — items: [{id, label, sub, on, disabled, why}] */
  function pick(o) {
    var list = '<div class="dl-list">' + (o.items || []).map(function (it) {
      return '<button class="dl-item' + (it.on ? ' cur' : '') + '" data-pick="' + esc(it.id) + '"'
        + (it.disabled ? ' disabled title="' + esc(it.why || '') + '"' : '') + '>'
        + '<span class="dl-body"><span class="t">' + esc(it.label) + '</span>'
        + (it.sub ? '<span class="s">' + esc(it.sub) + '</span>' : '') + '</span>'
        + (it.on ? '<span class="lv" style="background:var(--ok)">' + esc(o.onLabel || '현재') + '</span>' : '')
        + '</button>';
    }).join('') + '</div>';
    return open(head(o.title) + '<div class="mo-body">' + (o.text ? '<p class="dl-text">' + esc(o.text) + '</p>' : '')
      + lines(o.lines) + list + '</div>'
      + '<div class="mo-foot"><button class="no" data-x>' + esc(o.cancel || '닫기') + '</button>'
      + (o.extra ? '<button class="go" data-r="' + esc(o.extra.id) + '">' + esc(o.extra.label) + '</button>' : '')
      + '</div>');
  }

  /* 입력 — fields: [{key, label, type: text|number|select|radio|path|check|textarea, value, hint,
   *                  placeholder, options: [{v, label}], browse: fn(cur) → Promise<path|null>}] */
  function form(o) {
    var html = head(o.title) + '<div class="mo-body">' + (o.text ? '<p class="dl-text">' + esc(o.text) + '</p>' : '')
      + lines(o.lines) + '<form class="dl-form" onsubmit="return false">';
    (o.fields || []).forEach(function (f) {
      var v = f.value == null ? '' : f.value;
      html += '<div class="mo-field' + (f.inline ? ' inline' : '') + '" data-k="' + esc(f.key) + '">'
        + (f.type !== 'check' ? '<label>' + esc(f.label) + (f.req ? ' <i class="req">*</i>' : '') + '</label>' : '');
      if (f.type === 'select') {
        html += '<select name="' + esc(f.key) + '">' + (f.options || []).map(function (op) {
          return '<option value="' + esc(op.v) + '"' + (String(op.v) === String(v) ? ' selected' : '') + '>' + esc(op.label) + '</option>';
        }).join('') + '</select>';
      } else if (f.type === 'radio') {
        html += '<div class="dl-radio">' + (f.options || []).map(function (op) {
          return '<label class="chk"><input type="radio" name="' + esc(f.key) + '" value="' + esc(op.v) + '"'
            + (String(op.v) === String(v) ? ' checked' : '') + '><span>' + esc(op.label) + '</span></label>';
        }).join('') + '</div>';
      } else if (f.type === 'check') {
        html += '<label class="chk"><input type="checkbox" name="' + esc(f.key) + '"' + (v ? ' checked' : '') + '><span>' + esc(f.label) + '</span></label>';
      } else if (f.type === 'textarea') {
        html += '<textarea name="' + esc(f.key) + '" placeholder="' + esc(f.placeholder || '') + '">' + esc(v) + '</textarea>';
      } else if (f.type === 'path') {
        html += '<div class="dl-path"><input type="text" name="' + esc(f.key) + '" value="' + esc(v) + '" spellcheck="false" placeholder="' + esc(f.placeholder || '') + '">'
          + '<button type="button" class="btn" data-browse="' + esc(f.key) + '">찾기…</button></div>';
      } else {
        html += '<input type="' + (f.type === 'number' ? 'number' : 'text') + '" name="' + esc(f.key) + '" value="' + esc(v) + '"'
          + (f.step ? ' step="' + f.step + '"' : '') + ' placeholder="' + esc(f.placeholder || '') + '" spellcheck="false">';
      }
      if (f.hint) html += '<p class="dl-hint">' + esc(f.hint) + '</p>';
      html += '</div>';
    });
    html += '<p class="mo-msg err" data-msg hidden></p></form></div>' + foot([
      { id: '0', label: o.cancel || '취소', kind: 'ghost' },
      { id: '1', label: o.ok || '저장', kind: o.danger ? 'danger' : 'go', def: true },
    ]);
    return new Promise(function (res) {
      open(html, function (s) {
        var first = s.querySelector('input,select,textarea'); if (first) first.focus();
        Array.prototype.forEach.call(s.querySelectorAll('[data-browse]'), function (b) {
          on(b, 'click', function () {
            var f = (o.fields || []).filter(function (x) { return x.key === b.dataset.browse; })[0];
            var inp = s.querySelector('[name="' + b.dataset.browse + '"]');
            if (f && f.browse) f.browse(inp.value).then(function (p) { if (p) inp.value = p; });
          });
        });
        /* 「저장」은 닫기 전에 검사한다 — 그래서 data-r 대신 직접 잡는다 */
        var ok = s.querySelector('[data-r="1"]');
        ok.removeAttribute('data-r');
        on(ok, 'click', function () {
          var vals = read(s, o.fields || []);
          var err = o.validate ? o.validate(vals) : null;
          var msg = s.querySelector('[data-msg]');
          if (err) { msg.textContent = err; msg.hidden = false; return; }
          close(vals);
        });
      }).then(function (v) { res(v && typeof v === 'object' ? v : null); });
    });
  }
  function read(s, fields) {
    var out = {};
    fields.forEach(function (f) {
      var el = s.querySelector('[name="' + f.key + '"]');
      if (f.type === 'radio') { var c = s.querySelector('[name="' + f.key + '"]:checked'); out[f.key] = c ? c.value : null; }
      else if (f.type === 'check') out[f.key] = !!(el && el.checked);
      else if (f.type === 'number') out[f.key] = el && el.value !== '' ? +el.value : null;
      else out[f.key] = el ? el.value.trim() : '';
    });
    return out;
  }

  function notify(text, opt) {
    opt = opt || {};
    if (typeof showToast === 'function') showToast(text, opt.action || null, !!opt.err);
    else console.log('[notify]', text);
  }

  return { ask: ask, choose: choose, pick: pick, form: form, notify: notify, close: close };
})();
