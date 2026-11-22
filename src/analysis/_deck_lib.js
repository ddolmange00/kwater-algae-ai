/**
 * 발표 덱 공통 뼈대 — 흑백 · 큰 그림 · 표는 가로선만
 *
 *   const D = require("./_deck_lib")({ out, title });
 *   const { S, kicker, title, table, card, pic } = D;
 *   ... 슬라이드 작성 ...
 *   D.finish();                     // 저장 + 그림 품질 보고
 *
 * `make_deck_0814.js`(중간발표 전체)와 `make_deck_분석요약.js`(분석 10장)가
 * 이 파일 하나를 공유한다. 양식을 바꿀 일이 생기면 **여기만** 고친다.
 *
 * ── 디자인 규약 (2026-08-12 전면 개정) ──────────────────────
 *   ① **흑백만.** 유채색 0. 강조는 색이 아니라 굵기·크기·여백으로 준다.
 *   ② **소제목은 글자만.** 알약 박스·테두리·배경 없음.
 *   ③ **그림은 크게.** 작아지면 페이지를 나눈다(`figurePage`).
 *   ④ **아이콘은 선화 한 벌**(`make_icons.py`). 목차·섹션 간지에만.
 *   ⑤ 장식 스트라이프·밑줄 금지. 구분이 필요하면 가는 선 하나.
 *
 * ── 그림 자리 규격 ─────────────────────────────────────────
 *   `pic()` 이 그림 자리 크기(inch)를 모아 두고 `finish({ slotsFile })` 이 내보낸다.
 *   그림 스크립트가 그 크기 그대로 만들므로 PPT 안에서 늘어나지 않는다.
 *     실행 순서 = 덱 스크립트 → make_figures_*.py → 덱 스크립트(다시)
 *   ⚠ `slotsFile` 은 **덱 하나만** 지정한다. 둘이 같은 파일을 쓰면 서로 덮어쓴다.
 */
const pptxgen = require("pptxgenjs");
const path = require("path");
const fs = require("fs");

const ROOT = path.resolve(__dirname, "..", "..");
const FIG = path.join(ROOT, "자료", "발표그림");

// ── 색 · 글꼴 ───────────────────────────────────────────────
const C = {
  bg: "FFFFFF",
  ink: "111111",      // 제목 · 소제목 · 강조
  body: "444444",     // 본문
  mute: "888888",     // 캡션 · 보조
  line: "DDDDDD",     // 구분선 · 표 테두리
  fill: "F2F2F2",     // 연한 면
  white: "FFFFFF",
};
const F = "Malgun Gothic";
const W = 13.333, H = 7.5;
const M = 0.75;                  // 좌우 여백

/**
 * 덱 하나를 만든다.
 *   opt.out     저장 경로 (필수)
 *   opt.title   발표 제목 · opt.author 작성자
 */
function createDeck(opt = {}) {
  const pres = new pptxgen();
  pres.layout = "LAYOUT_WIDE";
  pres.author = opt.author || "팀 기전기전";
  pres.title = opt.title || "";

let N = 0;
const missing = [];
const slots = {};

function fig(rel) {
  const p = path.join(FIG, rel);
  if (!fs.existsSync(p)) { missing.push(rel); return null; }
  return p;
}

/** PNG/JPG 헤더에서 픽셀 크기 — 자리에 비율을 맞춰 넣기 위함 */
function imgSize(p) {
  try {
    const b = fs.readFileSync(p);
    if (b.toString("hex", 0, 8) === "89504e470d0a1a0a") {
      return { w: b.readUInt32BE(16), h: b.readUInt32BE(20) };
    }
    if (b[0] === 0xFF && b[1] === 0xD8) {           // JPEG
      let i = 2;
      while (i < b.length - 8) {
        if (b[i] !== 0xFF) { i++; continue; }
        const m = b[i + 1];
        if (m >= 0xC0 && m <= 0xCF && m !== 0xC4 && m !== 0xC8 && m !== 0xCC) {
          return { h: b.readUInt16BE(i + 5), w: b.readUInt16BE(i + 7) };
        }
        i += 2 + b.readUInt16BE(i + 2);
      }
    }
  } catch { /* 크기를 못 읽으면 자리 그대로 쓴다 */ }
  return null;
}

// ── 기본 뼈대 ──────────────────────────────────────────────
function S(notes) {
  const s = pres.addSlide();
  s.background = { color: C.bg };
  N += 1;
  s.addText(String(N), {
    x: W - 0.8, y: H - 0.48, w: 0.45, h: 0.3, align: "right",
    fontFace: F, fontSize: 9, color: C.mute,
  });
  if (notes) s.addNotes(notes);
  return s;
}

/** 소제목 — 박스 없이 글자만 (구 알약 eyebrow 폐기) */
function kicker(s, text, x = M, y = 0.5) {
  s.addText(text, {
    x, y, w: 9, h: 0.28, margin: 0,
    fontFace: F, fontSize: 11, color: C.mute, charSpacing: 1.5,
  });
}

function title(s, text, opt = {}) {
  s.addText(text, {
    x: opt.x ?? M, y: opt.y ?? 0.88, w: opt.w ?? (W - M * 2), h: opt.h ?? 0.8,
    margin: 0, valign: "top",
    fontFace: F, fontSize: opt.size || 30, color: C.ink,
  });
}

function lead(s, text, opt = {}) {
  s.addText(text, {
    x: opt.x ?? M, y: opt.y ?? 1.78, w: opt.w ?? (W - M * 2), h: opt.h ?? 0.44,
    margin: 0, valign: "top", lineSpacingMultiple: 1.2,
    fontFace: F, fontSize: opt.size || 13.5, color: C.body,
  });
}

function caption(s, text, x, y, w) {
  s.addText(text, {
    x, y, w, h: 0.3, margin: 0, fontFace: F, fontSize: 10, color: C.mute,
  });
}

function rule(s, x, y, w) {
  s.addShape(pres.ShapeType.line, { x, y, w, h: 0, line: { color: C.line, width: 1 } });
}

/** 사진 자리 — 아직 캡처가 없는 곳 */
function photo(s, x, y, w, h, what) {
  s.addShape(pres.ShapeType.rect, {
    x, y, w, h, fill: { color: C.white },
    line: { color: C.line, width: 1, dashType: "dash" },
  });
  s.addText([
    { text: "사진 자리", options: { fontSize: 11, color: C.ink, bold: true, breakLine: true } },
    { text: what, options: { fontSize: 10, color: C.mute } },
  ], {
    x: x + 0.15, y, w: w - 0.3, h, align: "center", valign: "middle", margin: 0,
    fontFace: F, lineSpacingMultiple: 1.25,
  });
}

/**
 * 그림 품질 하한 — 이보다 더 늘리면 글자·선이 뭉갠다.
 * 원본이 작은 그림(문헌 스캔·외부 캡처)을 페이지 폭에 억지로 맞추지 않기 위한 상한이다.
 */
const MIN_DPI = 170;
const quality = [];      // 빌드 끝에 한 번에 보고한다

/** 상자 안에서 그림이 실제로 차지할 크기 — 비율 유지 + 원본 해상도 상한 */
function fitBox(rel, boxW, boxH, minDpi = MIN_DPI) {
  const p = fig(rel);
  const px = p ? imgSize(p) : null;
  if (!px) return { w: boxW, h: boxH, dpi: 0, px: null };
  const ar = px.w / px.h;
  let w = boxW, h = boxW / ar;
  if (h > boxH) { h = boxH; w = boxH * ar; }
  const capW = px.w / minDpi, capH = px.h / minDpi;
  if (w > capW) { w = capW; h = w / ar; }
  if (h > capH) { h = capH; w = h * ar; }
  return { w, h, dpi: px.w / w, px };
}

/** 그림 — 자리 크기를 규격으로 내보내고, 비율·해상도를 지켜 가운데 놓는다 */
function pic(s, rel, x, y, w, h, opt = {}) {
  slots[rel.replace(/\\/g, "/")] = { w: +w.toFixed(3), h: +h.toFixed(3) };
  const p = fig(rel);
  if (!p) { photo(s, x, y, w, h, `그림 없음: ${rel}`); return; }
  const floor = opt.minDpi ?? MIN_DPI;
  const f = fitBox(rel, w, h, floor);
  const ix = x + (w - f.w) / 2;
  const iy = opt.top ? y : y + (h - f.h) / 2;
  s.addImage({ path: p, x: ix, y: iy, w: f.w, h: f.h });
  quality.push({
    slide: N, rel, floor, dpi: Math.round(f.dpi),
    fill: +((f.w * f.h) / (w * h)).toFixed(2),
    shown: `${f.w.toFixed(2)}x${f.h.toFixed(2)}`,
  });
}

/** 아이콘 — 선화 PNG */
function icon(s, name, x, y, size) {
  const p = fig(`아이콘/${name}.png`);
  if (!p) return;
  s.addImage({ path: p, x, y, w: size, h: size });
}

/**
 * 표 — 가로선만 쓰는 신문식. 문자열 앞의 `*` 는 굵게.
 *   opt.hi = 강조 행(연한 면 + 굵게) · 반환값 = 표 아래 y
 *
 * 격자를 다 그리면 칸이 감옥처럼 보인다. 헤더 아래 굵은 선 하나,
 * 행 사이 가는 선 하나만 두고 세로선은 없앤다.
 */
const NO = { type: "none" };
function table(s, head, rows, opt = {}) {
  const line = (pt, color) => ({ type: "solid", color, pt });
  const cell = (v, o = {}, bd = null) => {
    let t = String(v), star = false;
    if (t.startsWith("*")) { t = t.slice(1); star = true; }
    return {
      text: t,
      options: {
        fontFace: F, fontSize: opt.size || 11.5, color: C.body,
        ...o, bold: star || !!o.bold, border: bd,
      },
    };
  };
  const body = [];
  if (head) {
    // 헤더 — 위 가는 선, 아래 굵은 선
    const bd = [line(0.75, C.line), NO, line(1.5, C.ink), NO];
    body.push(head.map((h) => cell(h, { bold: true, color: C.ink }, bd)));
  }
  rows.forEach((r, i) => {
    const hi = (opt.hi || []).includes(i);
    const last = i === rows.length - 1;
    const bd = [NO, NO, line(last ? 1.0 : 0.75, last ? C.mute : C.line), NO];
    body.push(r.map((v, j) => cell(v, {
      bold: hi || j === 0,
      color: C.ink,
      fill: hi ? { color: C.fill } : undefined,
    }, bd)));
  });
  const w = opt.w ?? (W - M * 2);
  let colW = opt.colW;
  if (colW) {
    const sum = colW.reduce((a, b) => a + b, 0);
    if (Math.abs(sum - w) > 0.01) colW = colW.map((c) => (c * w) / sum);
  }
  const rowH = opt.rowH || 0.36;
  const y = opt.y ?? 2.1;
  s.addTable(body, {
    x: opt.x ?? M, y, w, colW, rowH, valign: "middle", margin: [4, 6, 4, 6],
    autoPage: false,
  });
  return y + rowH * body.length;
}

/** 카드 — 테두리 하나. 강조가 필요하면 dark */
function card(s, x, y, w, h, head, lines, opt = {}) {
  const dark = !!opt.dark;
  s.addShape(pres.ShapeType.rect, {
    x, y, w, h,
    fill: { color: dark ? C.ink : (opt.plain ? C.white : C.fill) },
    line: { color: dark ? C.ink : C.line, width: 1 },
  });
  const ink = dark ? C.white : C.ink;
  const bd = dark ? "CCCCCC" : C.body;
  const runs = [];
  if (head) {
    runs.push({ text: head, options: { fontSize: opt.headSize || 14, color: ink, bold: true, breakLine: true, paraSpaceAfter: 6 } });
  }
  (Array.isArray(lines) ? lines : [lines]).filter(Boolean).forEach((t, i, a) => {
    runs.push({
      text: t, options: {
        fontSize: opt.size || 11.5, color: bd,
        bullet: opt.bullet ? { code: "2022", indent: 12 } : false,
        breakLine: i < a.length - 1, paraSpaceAfter: 3,
      },
    });
  });
  s.addText(runs, {
    x: x + 0.25, y: y + 0.16, w: w - 0.5, h: h - 0.32,
    margin: 0, valign: "top", fontFace: F, lineSpacingMultiple: 1.2,
  });
}

/** 번호 항목 — 회색 번호 + 제목 + 본문 */
function numItem(s, n, head, bodyText, x, y, w, h) {
  s.addText(String(n).padStart(2, "0"), {
    x, y: y + 0.02, w: 0.65, h: 0.5, margin: 0,
    fontFace: F, fontSize: 20, color: C.mute,
  });
  s.addText([
    { text: head, options: { fontSize: 14.5, color: C.ink, bold: true, breakLine: true, paraSpaceAfter: 4 } },
    { text: bodyText, options: { fontSize: 11.5, color: C.body } },
  ], {
    x: x + 0.72, y, w: w - 0.72, h, margin: 0, valign: "top",
    fontFace: F, lineSpacingMultiple: 1.2,
  });
}

/** 대형 숫자 */
function stat(s, x, y, w, big, label, desc) {
  s.addText(big, {
    x, y, w, h: 1.0, margin: 0, valign: "bottom",
    fontFace: F, fontSize: 44, color: C.ink,
  });
  s.addText(label, {
    x, y: y + 1.04, w, h: 0.3, margin: 0,
    fontFace: F, fontSize: 12.5, color: C.ink, bold: true,
  });
  if (desc) {
    s.addText(desc, {
      x, y: y + 1.38, w, h: 0.9, margin: 0, valign: "top", lineSpacingMultiple: 1.2,
      fontFace: F, fontSize: 10.5, color: C.body,
    });
  }
}

/** 섹션 간지 — 검정 전면. 아이콘은 흰 판 위에 얹는다(선화가 검정이라) */
function section(s, no, big, sub, iconName) {
  s.addShape(pres.ShapeType.rect, { x: 0, y: 0, w: W, h: H, fill: { color: C.ink }, line: { color: C.ink } });
  s.addText(no, {
    x: M + 0.35, y: 2.55, w: 8, h: 0.34, margin: 0,
    fontFace: F, fontSize: 13, color: "999999", charSpacing: 3,
  });
  s.addText(big, {
    x: M + 0.35, y: 2.98, w: 8.6, h: 1.1, margin: 0,   // 오른쪽 아이콘과 겹치지 않게
    fontFace: F, fontSize: 42, color: C.white,
  });
  s.addText(sub, {
    x: M + 0.35, y: 4.2, w: 8.2, h: 1.0, margin: 0, lineSpacingMultiple: 1.3,
    fontFace: F, fontSize: 13.5, color: "BBBBBB",
  });
  // 흰색 아이콘 세트를 검정 위에 바로 얹는다.
  // 흰 판을 깔고 검정 아이콘을 올렸더니 스티커처럼 떠 보였다.
  if (iconName && fig(`아이콘/흰/${iconName}.png`)) {
    icon(s, `흰/${iconName}`, W - M - 2.6, 2.75, 2.1);
  }
}

/**
 * 그림 한 장짜리 페이지 — 그림을 최대한 크게, 남는 자리는 글이 쓴다.
 *
 * 억지로 페이지 폭에 늘리지 않는다.
 *   ① 원본 해상도를 넘겨 확대하지 않는다 (`fitBox`)
 *   ② 비율이 안 맞아 **옆이 크게 남으면** 설명을 그 자리에 세로로 넣는다.
 *      설명을 늘 아래로만 밀면 그림이 작아지는데 옆은 통째로 비어 버린다.
 *   ③ 옆이 조금만 남으면 종전대로 가운데 두고 설명은 아래.
 */
function figurePage(s, kick, ttl, rel, note, srcNote) {
  kicker(s, kick);
  title(s, ttl);
  const top = 1.78, bot = 6.95;
  const availW = W - M * 2, availH = bot - top;
  const f = fitBox(rel, availW, availH);
  const slack = availW - f.w;

  // 옆이 2.8인치 이상 남으면 설명을 그 자리에 세운다.
  // (그림은 페이지 높이를 전부 쓰므로 아래로 미는 것보다 오히려 커진다)
  if (note && slack >= 2.8) {
    pic(s, rel, M, top, f.w, availH, { top: true });
    const tx = M + f.w + 0.5, tw = W - M - tx;
    s.addText(note, {
      x: tx, y: top + 0.06, w: tw, h: availH - 0.7, margin: 0, valign: "top",
      lineSpacingMultiple: 1.3, fontFace: F, fontSize: 12, color: C.ink,
    });
    if (srcNote) caption(s, srcNote, tx, top + availH - 0.32, tw);
    return;
  }

  // 옆이 얼마 안 남는다 — 가운데 크게 두고 설명은 아래
  const ih = note ? 4.72 : availH;
  pic(s, rel, M, top, availW, ih, { top: true });
  if (note) {
    rule(s, M, top + ih + 0.14, availW);
    s.addText(note, {
      x: M, y: top + ih + 0.26, w: availW - (srcNote ? 3.6 : 0), h: 0.6,
      margin: 0, lineSpacingMultiple: 1.2, fontFace: F, fontSize: 12, color: C.ink,
    });
    if (srcNote) caption(s, srcNote, W - M - 3.5, top + ih + 0.32, 3.5);
  } else if (srcNote) {
    caption(s, srcNote, M, top + ih + 0.1, 8);
  }
}

/** 가로 흐름 — 박스 여러 개를 화살표로 잇는다. hot 인덱스는 검정 반전 */
function flowRow(s, items, y, h, opt = {}) {
  const x0 = opt.x ?? M, tw = opt.w ?? (W - M * 2), gap = opt.gap ?? 0.3;
  const n = items.length;
  const bw = (tw - gap * (n - 1)) / n;
  items.forEach((t, i) => {
    const x = x0 + i * (bw + gap);
    const hot = (opt.hi || []).includes(i);
    s.addShape(pres.ShapeType.rect, {
      x, y, w: bw, h,
      fill: { color: hot ? C.ink : C.white }, line: { color: hot ? C.ink : C.line, width: 1 },
    });
    s.addText(t, {
      x: x + 0.08, y, w: bw - 0.16, h, align: "center", valign: "middle", margin: 0,
      fontFace: F, fontSize: opt.size || 11.5, color: hot ? C.white : C.ink,
      bold: hot, lineSpacingMultiple: 1.15,
    });
    if (i < n - 1) {
      s.addText("→", {
        x: x + bw, y, w: gap, h, align: "center", valign: "middle", margin: 0,
        fontFace: F, fontSize: 13, color: C.mute,
      });
    }
  });
  return y + h;
}

/** 판정 배지 — 해소 / 부분 해소 / 미해소 */
function badge(s, x, y, w, h, text, dark) {
  s.addShape(pres.ShapeType.rect, {
    x, y, w, h,
    fill: { color: dark ? C.ink : C.white }, line: { color: C.ink, width: 1 },
  });
  s.addText(text, {
    x, y, w, h, align: "center", valign: "middle", margin: 0,
    fontFace: F, fontSize: 11, color: dark ? C.white : C.ink, bold: true,
  });
}

/** 그림 + 오른쪽 설명 — 그림을 키우고 글은 좁게 */
function figureSide(s, kick, ttl, rel, lines, opt = {}) {
  kicker(s, kick);
  title(s, ttl);
  const top = opt.top ?? 1.85, bot = opt.bot ?? 6.6;
  const iw = opt.iw ?? 8.4;
  pic(s, rel, M, top, iw, bot - top);
  const tx = M + iw + 0.45, tw = W - M - tx;
  let y = top;
  lines.forEach((L) => {
    card(s, tx, y, tw, L[2], L[0], L[1] ? [L[1]] : [], { headSize: L[3] || 13.5, size: 11 });
    y += L[2] + 0.2;
  });
  if (opt.note) caption(s, opt.note, M, bot + 0.12, iw);
}

/* ══════════════════════════════════════════════════════════
   저장 · 보고
   ══════════════════════════════════════════════════════════ */

/**
 * 파일로 쓰고 그림 품질을 보고한다.
 *   fin.slotsFile 을 주면 그림 자리 규격을 그 경로로 내보낸다.
 *
 * 파일을 PowerPoint 로 열어 둔 채 다시 만들면 EBUSY 로 죽는다 —
 * 그럴 때는 덱 스크립트가 환경변수로 다른 이름을 받는다.
 */
function finish(fin = {}) {
  const OUT = opt.out;
  fs.mkdirSync(path.dirname(OUT), { recursive: true });
  if (fin.slotsFile) {
    fs.writeFileSync(fin.slotsFile, JSON.stringify(slots, null, 1), "utf-8");
  }
  return pres.writeFile({ fileName: OUT }).then(() => {
    console.log(`저장 ${N}장 → ${OUT}`);
    if (fin.slotsFile) console.log(`그림 자리 규격 ${Object.keys(slots).length}건`);
    if (missing.length) {
      console.log(`\n없는 그림 ${[...new Set(missing)].length}건 (자리만 남김):`);
      [...new Set(missing)].forEach((m) => console.log(`   ${m}`));
    }

    // ── 그림 품질 — 조용히 넘기지 않고 매 빌드마다 보고한다 ──
    // 사진처럼 하한을 일부러 낮춘 자리(minDpi)는 경고하지 않는다 — 의도한 예외다.
    const blur = quality.filter((q) => q.dpi > 0 && q.dpi < Math.min(150, q.floor));
    // 비율이 안 맞아 상자가 남는 것 자체는 흠이 아니다 (그림은 이미 최대 크기다).
    // 문제는 **그림이 실제로 작게 나오는 것** — 가로 4.6인치 미만이면 발표장에서 안 읽힌다.
    const gap = quality.filter((q) => q.fill < 0.62 && parseFloat(q.shown) < 4.6);
    if (blur.length) {
      console.log(`\n⚠ 해상도 부족 ${blur.length}건 (150 DPI 미만 — 화면에서 뭉갠다):`);
      blur.forEach((q) => console.log(`   ${q.slide}쪽 ${q.dpi} DPI  ${q.shown}in  ${q.rel}`));
    }
    if (gap.length) {
      console.log(`\n⚠ 자리 여백 과다 ${gap.length}건 (그림이 상자의 70% 미만 — 비율이 안 맞는 자리):`);
      gap.forEach((q) => console.log(`   ${q.slide}쪽 채움 ${q.fill}  ${q.shown}in  ${q.rel}`));
    }
    if (!blur.length && !gap.length) console.log("\n그림 품질 이상 없음");
  });
}

  return {
    pres, C, F, W, H, M, ROOT, FIG,
    fig, imgSize, fitBox,
    S, kicker, title, lead, caption, rule, photo, pic, icon,
    table, card, numItem, stat, section, figurePage, flowRow, badge, figureSide,
    slots, missing, quality, finish,
    get count() { return N; },
  };
}

module.exports = createDeck;
