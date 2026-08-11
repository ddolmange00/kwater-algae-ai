/**
 * PPT 출력기 — slides.json → PPT초안.pptx (편집 가능한 파워포인트)
 *
 * 실행 : node src/scripts/build_deck_pptx.js
 * 입력 : 문서/발표/ppt초안/slides.json
 * 출력 : 문서/발표/ppt초안/PPT초안.pptx
 *
 * 디자인 = 플랫 컨설팅 브리핑 스타일
 *   · 회색 상자 최소화 — 흰 바탕 + 헤어라인 + 포인트 룰
 *   · 표 = 상단 굵은 네이비 룰 + 헤더 볼드 + 행 헤어라인 (채움 없음)
 *   · 카드 = 흰 배경 + 상단 색 룰
 *   · 용어 각주(glossary) = 푸터 위 한 줄
 */
const pptxgen = require("pptxgenjs");
const fs = require("fs");
const path = require("path");

const PROJ = path.resolve(__dirname, "..", "..");
const DRAFT = path.join(PROJ, "문서", "기획·발표", "ppt초안");
const SPEC = JSON.parse(fs.readFileSync(path.join(DRAFT, "slides.json"), "utf-8"));
let OUT = path.join(DRAFT, "PPT초안.pptx");
if (process.env.DECK_SLICE) {
  const [a, b] = process.env.DECK_SLICE.split(",").map(Number);
  SPEC.slides = SPEC.slides.slice(a, b);
  OUT = path.join(require("os").tmpdir(), "deck_slice.pptx");
}

// ── 토큰 ──────────────────────────────────────────────────────
const NAVY = "16324B", INK = "1E2A36", BODY = "46525C", MUTE = "8A949C";
const TEAL = "127C86", TEALD = "0D5A62";
const RED = "C0392B", REDSOFT = "FBF0EE", GREEN = "1F9D6B";
const PANEL = "F7F9FA", LINE = "E2E7EB", WHITE = "FFFFFF";
const F = "맑은 고딕";
const M = 0.62, PW = 13.333, PH = 7.5, CW = PW - M * 2;
const Y_BODY = 1.62, Y_MAX = 6.72;

const pres = new pptxgen();
pres.layout = "LAYOUT_WIDE";
pres.author = SPEC.meta.team;
pres.title = SPEC.meta.title;

let pageNo = 0;

// ── 유틸 ──────────────────────────────────────────────────────
function md(text, opt = {}) {
  const runs = [];
  String(text).split("\n").forEach((line, li, arr) => {
    let rest = line;
    while (rest.length) {
      const m = rest.match(/\*\*(.+?)\*\*/);
      if (!m) { runs.push({ text: rest, options: { ...opt } }); break; }
      if (m.index > 0) runs.push({ text: rest.slice(0, m.index), options: { ...opt } });
      runs.push({ text: m[1], options: { ...opt, bold: true, color: opt.color || NAVY } });
      rest = rest.slice(m.index + m[0].length);
    }
    if (!line.length) runs.push({ text: "", options: { ...opt } });
    if (li !== arr.length - 1 && runs.length) runs[runs.length - 1].options.breakLine = true;
  });
  return runs;
}

function imgPath(rel) {
  const p = path.join(PROJ, rel);
  return fs.existsSync(p) ? p : null;
}

/** 이미지 — 헤어라인 프레임 · 캡션 좌측 소형 */
function fig(s, rel, x, y, w, h, caption) {
  if (h < 0.4) h = 0.4;   // 최소 높이 가드
  const capH = caption ? 0.24 : 0;
  s.addShape(pres.ShapeType.rect, { x, y, w, h: h - capH,
    fill: { color: WHITE }, line: { color: LINE, width: 0.75 } });
  const p = imgPath(rel);
  if (p) {
    s.addImage({ path: p, x: x + 0.05, y: y + 0.05,
      w: w - 0.1, h: h - 0.1 - capH,
      sizing: { type: "contain", w: w - 0.1, h: h - 0.1 - capH } });
  } else {
    s.addText("이미지 없음: " + rel, { x, y: y + h / 2 - 0.2, w, h: 0.4,
      align: "center", fontFace: F, fontSize: 10, color: RED });
  }
  if (caption) {
    s.addText(caption, { x: x + 0.02, y: y + h - capH + 0.02, w: w - 0.04, h: capH,
      align: "left", fontFace: F, fontSize: 8.5, color: MUTE, margin: 0 });
  }
}

function bullets(s, arr, x, y, w, h, size = 12) {
  if (!arr || !arr.length) return y;
  if (h < 0.25) return y;   // 공간 부족 시 렌더 생략 (음수 높이 방지)
  const runs = [];
  arr.forEach((b, i) => {
    const r = md(b, { fontSize: size });
    r[0].options.bullet = { code: "2013", indent: 12 };   // – 대시 불릿 (컨설팅)
    r.forEach(q => { q.options.fontSize = size; });
    r[r.length - 1].options.paraSpaceAfter = 7;
    if (i !== arr.length - 1) r[r.length - 1].options.breakLine = true;
    runs.push(...r);
  });
  s.addText(runs, { x, y, w, h, margin: 0, valign: "top",
    fontFace: F, color: BODY, lineSpacingMultiple: 1.24 });
  return y + h;
}

/** 컨설팅 표 — 상단 굵은 룰 · 헤더 볼드 · 행 헤어라인 · 채움 없음 */
function table(s, t, x, y, w, opt = {}) {
  if (!t) return y;
  const lens = t.head.map((h, c) =>
    Math.max(String(h).length, ...t.rows.map(r => String(r[c] || "").length)));
  const tot = lens.reduce((a, b) => a + b, 0);
  let colW = lens.map(l => Math.max(0.75, (l / tot) * w));
  const sc = w / colW.reduce((a, b) => a + b, 0);
  colW = colW.map(c => c * sc);
  const rows = [
    t.head.map(h => ({ text: String(h), options: {
      bold: true, color: NAVY, fontSize: opt.hsize || 10.5, align: "center",
      valign: "middle", fill: { color: "EDF1F4" } } })),
    ...t.rows.map((r, ri) => r.map((c, ci) => ({
      text: md(String(c), { fontSize: opt.size || 10.5 }),
      options: { align: ci === 0 ? "left" : "center", valign: "middle",
        fill: { color: ri % 2 ? PANEL : WHITE } } }))),
  ];
  s.addTable(rows, { x, y, w, colW, fontFace: F, color: BODY,
    border: { type: "solid", color: LINE, pt: 0.5 },
    rowH: opt.rowH || 0.34, autoPage: false, margin: 0.05 });
  // 헤더 상단 굵은 네이비 룰 (플랫 컨설팅 느낌)
  s.addShape(pres.ShapeType.rect, { x, y, w, h: 0.03, fill: { color: NAVY } });
  return y + (t.rows.length + 1) * (opt.rowH || 0.34) + 0.06;
}

/** 콜아웃 — 좌측 색 바 + 텍스트 (배경 최소) */
function calloutBox(s, text, y, tone = "teal") {
  if (!text) return y;
  const bar = tone === "red" ? RED : TEAL;
  const col = tone === "red" ? "8C2E20" : TEALD;
  const lines = Math.max(1, Math.ceil(text.length / 110));
  const h = 0.14 + lines * 0.23;
  const yy = Math.min(y + 0.10, Y_MAX - h);
  s.addShape(pres.ShapeType.rect, { x: M, y: yy, w: 0.05, h, fill: { color: bar } });
  s.addText(md(text, { fontSize: 10.5, color: col }), {
    x: M + 0.2, y: yy, w: CW - 0.3, h, margin: 0, valign: "middle",
    fontFace: F, color: col, lineSpacingMultiple: 1.18 });
  return yy + h;
}

/** 수식·구조 블록 — 옅은 패널 + 좌측 네이비 바 */
function formulaBox(s, text, x, y, w, h, size = 9.5) {
  s.addShape(pres.ShapeType.rect, { x, y, w, h,
    fill: { color: PANEL }, line: { type: "none" } });
  s.addShape(pres.ShapeType.rect, { x, y, w: 0.045, h, fill: { color: NAVY } });
  const runs = String(text).split("\n").map((ln, i, a) => ({
    text: ln || " ", options: { breakLine: i !== a.length - 1 } }));
  s.addText(runs, { x: x + 0.2, y: y + 0.1, w: w - 0.36, h: h - 0.2, margin: 0,
    fontFace: "Consolas", fontSize: size, color: INK,
    lineSpacingMultiple: 1.18, valign: "top" });
  return y + h;
}

/** 카드 — 흰 배경 + 상단 색 룰 (플랫) */
function cardBox(s, c, x, y, w, h, opt = {}) {
  s.addShape(pres.ShapeType.rect, { x, y, w, h,
    fill: { color: WHITE }, line: { color: LINE, width: 0.75 } });
  s.addShape(pres.ShapeType.rect, { x, y, w, h: 0.035, fill: { color: opt.bar || TEAL } });
  let ty = y + 0.14;
  if (opt.badge) {
    s.addShape(pres.ShapeType.rect, { x: x + 0.18, y: ty + 0.01, w: 0.27, h: 0.24,
      fill: { color: NAVY } });
    s.addText(opt.badge, { x: x + 0.18, y: ty + 0.01, w: 0.27, h: 0.24, margin: 0,
      align: "center", valign: "middle", fontFace: F, fontSize: 10, bold: true, color: WHITE });
  }
  s.addText(md(c.t, { fontSize: opt.tsize || 11.5 }), {
    x: x + (opt.badge ? 0.56 : 0.2), y: ty, w: w - (opt.badge ? 0.74 : 0.38), h: 0.3,
    margin: 0, fontFace: F, bold: true, color: NAVY, valign: "top" });
  ty += 0.36;
  s.addText(md(c.b, { fontSize: opt.bsize || 10 }), {
    x: x + 0.2, y: ty, w: w - 0.38, h: y + h - ty - 0.1, margin: 0,
    fontFace: F, color: BODY, lineSpacingMultiple: 1.22, valign: "top" });
}

// ── 공통 프레임 ────────────────────────────────────────────────
function head(s, sl) {
  s.addShape(pres.ShapeType.rect, { x: 0, y: 0, w: PW, h: 0.045, fill: { color: NAVY } });
  s.addShape(pres.ShapeType.rect, { x: 0, y: 0, w: 2.4, h: 0.045, fill: { color: TEAL } });
  if (sl.kicker) {
    s.addShape(pres.ShapeType.rect, { x: M, y: 0.33, w: 0.045, h: 0.2, fill: { color: TEAL } });
    s.addText(sl.kicker, { x: M + 0.14, y: 0.3, w: 4, h: 0.26, margin: 0,
      fontFace: F, fontSize: 10.5, bold: true, color: TEAL, charSpacing: 1.6, valign: "middle" });
  }
  if (sl.sec) {
    s.addText(sl.sec, { x: PW - M - 2.2, y: 0.3, w: 2.2, h: 0.26, margin: 0,
      align: "right", fontFace: F, fontSize: 9.5, bold: true, color: "C3CCD3",
      charSpacing: 2, valign: "middle" });
  }
  s.addText(sl.title, { x: M, y: 0.6, w: CW, h: 0.6, margin: 0, valign: "top",
    fontFace: F, fontSize: 21.5, bold: true, color: NAVY });
  s.addShape(pres.ShapeType.rect, { x: M, y: 1.32, w: CW, h: 0.012, fill: { color: LINE } });
  s.addShape(pres.ShapeType.rect, { x: M, y: 1.312, w: 0.55, h: 0.03, fill: { color: TEAL } });
}

function foot(s, sl) {
  pageNo += 1;
  if (sl && sl.glossary) {
    s.addText("※ 용어  " + sl.glossary, { x: M, y: 6.80, w: CW, h: 0.22, margin: 0,
      fontFace: F, fontSize: 8.5, color: MUTE, italic: false });
  }
  s.addShape(pres.ShapeType.rect, { x: M, y: 7.06, w: CW, h: 0.01, fill: { color: LINE } });
  const left = sl && sl.source ? "출처  " + sl.source
                               : `${SPEC.meta.team} · K-water 녹조 탐지 AI`;
  s.addText(left, { x: M, y: 7.12, w: CW - 0.8, h: 0.24, margin: 0,
    fontFace: F, fontSize: 8, color: MUTE });
  s.addText(String(pageNo), { x: PW - M - 0.6, y: 7.12, w: 0.6, h: 0.24, margin: 0,
    align: "right", fontFace: F, fontSize: 8.5, color: MUTE });
}

// ── 레이아웃 ──────────────────────────────────────────────────
const L = {};

L["text"] = (s, sl) => bullets(s, sl.bullets, M, Y_BODY + 0.12, CW, 4.4, 13);

L["table"] = (s, sl) => {
  let y = table(s, sl.table, M, Y_BODY + 0.1, CW, { size: 11, hsize: 11, rowH: 0.42 });
  return bullets(s, sl.bullets, M, y + 0.14, CW, Y_MAX - y - 0.2, 12);
};

L["image-right"] = (s, sl) => {
  const lw = 5.85, rx = M + lw + 0.3, rw = CW - lw - 0.3;
  let y = Y_BODY + 0.08;
  if (sl.table) y = table(s, sl.table, M, y, lw, { size: 10, hsize: 10, rowH: 0.33 });
  y = bullets(s, sl.bullets, M, y + 0.1, lw, Y_MAX - y - 0.3, 11.5);
  fig(s, sl.image, rx, Y_BODY + 0.08, rw, sl.callout ? 4.35 : 4.95, sl.caption);
  return Math.max(y, Y_BODY + (sl.callout ? 4.45 : 5.05));
};

L["image-full"] = (s, sl) => {
  const nb = (sl.bullets || []).length;
  const bh = nb * 0.35 + 0.08;
  const gl = sl.glossary ? 0.1 : 0;
  const ih = Y_MAX - Y_BODY - bh - (sl.callout ? 0.7 : 0.1) - gl - 0.12;
  fig(s, sl.image, M, Y_BODY + 0.08, CW, ih, sl.caption);
  return bullets(s, sl.bullets, M, Y_BODY + 0.2 + ih, CW, bh, 11.5);
};

L["formula"] = (s, sl) => {
  const lines = String(sl.formula || "").split("\n").length;
  const fh = Math.min(0.26 + lines * 0.24, 3.6);
  let y = formulaBox(s, sl.formula, M, Y_BODY + 0.08, CW, fh, 10.5);
  return bullets(s, sl.bullets, M, y + 0.18, CW, Y_MAX - y - 0.3, 12);
};

L["formula-image"] = (s, sl) => {
  const lw = 6.7, rx = M + lw + 0.3, rw = CW - lw - 0.3;
  const lines = String(sl.formula || "").split("\n").length;
  const fh = Math.min(0.24 + lines * 0.23, 3.3);
  formulaBox(s, sl.formula, M, Y_BODY + 0.08, lw, fh, 9.5);
  fig(s, sl.image, rx, Y_BODY + 0.08, rw, fh, sl.caption);
  const y = Y_BODY + 0.08 + fh;
  return bullets(s, sl.bullets, M, y + 0.16, CW, Y_MAX - y - 0.3, 11.5);
};

L["cards"] = (s, sl) => {
  const cs = sl.cards || [], n = cs.length;
  const w = (CW - 0.24 * (n - 1)) / n, h = sl.callout ? 3.5 : 4.2;
  cs.forEach((c, i) => cardBox(s, c, M + i * (w + 0.24), Y_BODY + 0.1, w, h,
    { tsize: 12, bsize: 10.5 }));
  return Y_BODY + 0.1 + h;
};

L["icons"] = (s, sl) => {
  const cs = sl.cards || [];
  const cols = 3, w = (CW - 0.24 * (cols - 1)) / cols;
  const rows = Math.ceil(cs.length / cols);
  const h = Math.min(1.6, (4.85 - 0.2 * (rows - 1)) / rows);
  cs.forEach((c, i) => {
    cardBox(s, c, M + (i % cols) * (w + 0.24),
      Y_BODY + 0.1 + Math.floor(i / cols) * (h + 0.2), w, h, { tsize: 12, bsize: 10 });
  });
  return Y_BODY + 0.1 + rows * (h + 0.2);
};

/** 용어 — 헤어라인 행 2열 (상자 없음) */
L["terms"] = (s, sl) => {
  const cs = sl.cards || [];
  const cols = 2, w = (CW - 0.5) / 2;
  const rows = Math.ceil(cs.length / cols);
  const h = (Y_MAX - Y_BODY - 0.1) / rows;
  cs.forEach((c, i) => {
    const cx = M + (i % cols) * (w + 0.5), cy = Y_BODY + 0.08 + Math.floor(i / cols) * h;
    s.addText(c.t, { x: cx, y: cy + 0.04, w, h: 0.26, margin: 0,
      fontFace: F, fontSize: 11.5, bold: true, color: NAVY });
    s.addText(md(c.b, { fontSize: 9.5 }), { x: cx, y: cy + 0.32, w, h: h - 0.4, margin: 0,
      fontFace: F, color: BODY, lineSpacingMultiple: 1.18, valign: "top" });
    if (Math.floor(i / cols) < rows - 1)
      s.addShape(pres.ShapeType.rect, { x: cx, y: cy + h - 0.03, w, h: 0.008,
        fill: { color: LINE } });
  });
  return Y_MAX;
};

/** 목차 — 번호 + 텍스트 + 헤어라인 (상자 없음) */
L["toc"] = (s, sl) => {
  const it = sl.toc || [];
  const h = (Y_MAX - Y_BODY - 0.1) / it.length;
  it.forEach((x, i) => {
    const y = Y_BODY + 0.06 + i * h;
    s.addText(x.no, { x: M + 0.1, y: y + h / 2 - 0.35, w: 1.0, h: 0.7, margin: 0,
      fontFace: F, fontSize: 30, bold: true, color: TEAL, valign: "middle" });
    s.addText(x.t, { x: M + 1.5, y: y + h / 2 - 0.42, w: CW - 1.9, h: 0.36, margin: 0,
      fontFace: F, fontSize: 15, bold: true, color: NAVY, valign: "bottom" });
    s.addText(x.b, { x: M + 1.5, y: y + h / 2 + 0.02, w: CW - 1.9, h: 0.4, margin: 0,
      fontFace: F, fontSize: 10.5, color: BODY, valign: "top" });
    if (i < it.length - 1)
      s.addShape(pres.ShapeType.rect, { x: M, y: y + h - 0.02, w: CW, h: 0.008,
        fill: { color: LINE } });
  });
  return Y_MAX;
};

L["num-list"] = (s, sl) => {
  const cs = sl.cards || [];
  const bot = sl.callout ? 5.75 : Y_MAX;
  const h = (bot - Y_BODY - 0.18 * (cs.length - 1) - 0.15) / cs.length;
  cs.forEach((c, i) => cardBox(s, c, M, Y_BODY + 0.1 + i * (h + 0.18), CW, h,
    { badge: String(i + 1), tsize: 12, bsize: 10 }));
  return Y_BODY + 0.1 + cs.length * (h + 0.18);
};

L["banner-cards"] = (s, sl) => {
  s.addShape(pres.ShapeType.rect, { x: M, y: Y_BODY + 0.08, w: CW, h: 0.56,
    fill: { color: NAVY } });
  s.addText(sl.banner || "", { x: M, y: Y_BODY + 0.08, w: CW, h: 0.56, margin: 0,
    align: "center", valign: "middle", fontFace: F, fontSize: 14.5, bold: true, color: WHITE });
  const cs = sl.cards || [], n = cs.length;
  const w = (CW - 0.24 * (n - 1)) / n, h = sl.callout ? 2.85 : 3.6;
  cs.forEach((c, i) => cardBox(s, c, M + i * (w + 0.24), Y_BODY + 0.86, w, h,
    { tsize: 12, bsize: 10.5, bar: /범위 밖/.test(c.t) ? RED : GREEN }));
  return Y_BODY + 0.86 + h;
};

L["stats"] = (s, sl) => {
  const st = sl.stats || [], n = st.length;
  const w = CW / n;
  st.forEach((x, i) => {
    const cx = M + i * w;
    s.addShape(pres.ShapeType.rect, { x: cx, y: Y_BODY + 0.1, w: w - 0.35, h: 0.03,
      fill: { color: TEAL } });
    s.addText(x.v, { x: cx, y: Y_BODY + 0.2, w: w - 0.3, h: 0.52, margin: 0,
      fontFace: F, fontSize: 27, bold: true, color: NAVY });
    s.addText(x.l, { x: cx, y: Y_BODY + 0.74, w: w - 0.35, h: 0.55, margin: 0,
      fontFace: F, fontSize: 9.5, color: BODY, lineSpacingMultiple: 1.18 });
  });
  let y = Y_BODY + 1.42;
  const nb = (sl.bullets || []).length;
  const bh = nb * 0.32 + 0.1;
  if (sl.image) {
    const ih = Y_MAX - y - bh - 0.2;
    fig(s, sl.image, M + 2.4, y, CW - 4.8, ih, sl.caption);
    y += ih + 0.12;
  }
  return bullets(s, sl.bullets, M, y + 0.05, CW, Math.max(0.3, Y_MAX - y - 0.1), 11);
};

function flowRow(s, arr, y, h = 0.6) {
  const n = arr.length;
  const aw = 0.42, bw = (CW - aw * (n - 1)) / n;
  arr.forEach((t, i) => {
    const x = M + i * (bw + aw);
    s.addShape(pres.ShapeType.rect, { x, y, w: bw, h,
      fill: { color: WHITE }, line: { color: TEAL, width: 1 } });
    s.addText(t, { x, y, w: bw, h, margin: 0.04, align: "center", valign: "middle",
      fontFace: F, fontSize: 11.5, bold: true, color: TEALD });
    if (i < n - 1) s.addText("›", { x: x + bw - 0.02, y, w: aw + 0.04, h, margin: 0,
      align: "center", valign: "middle", fontFace: F, fontSize: 17, bold: true, color: TEAL });
  });
  return y + h;
}

L["flow"] = (s, sl) => {
  let y = flowRow(s, sl.flow || [], Y_BODY + 0.12, 0.6) + 0.2;
  y = bullets(s, sl.bullets, M, y, CW, 0.8, 11.5) + 0.05;
  if (sl.summary) {
    const rows = sl.summary.rows.length;
    const h = 0.44 + rows * 0.3;
    s.addShape(pres.ShapeType.rect, { x: M, y, w: 0.05, h, fill: { color: NAVY } });
    s.addText(sl.summary.head, { x: M + 0.22, y: y + 0.06, w: CW - 0.4, h: 0.28, margin: 0,
      fontFace: F, fontSize: 11.5, bold: true, color: NAVY });
    const runs = sl.summary.rows.map((r, i) => ({ text: r,
      options: { breakLine: i !== rows - 1, paraSpaceAfter: 4 } }));
    s.addText(runs, { x: M + 0.22, y: y + 0.4, w: CW - 0.44, h: h - 0.48, margin: 0,
      fontFace: F, fontSize: 10.5, color: BODY, lineSpacingMultiple: 1.22, valign: "top" });
    y += h;
  }
  return y;
};

L["overview"] = (s, sl) => {
  const cs = sl.cards || [];
  const w = (CW - 0.26) / 2, h = 1.86;
  const bars = [TEAL, RED, NAVY, GREEN];
  cs.forEach((c, i) => {
    cardBox(s, c, M + (i % 2) * (w + 0.26), Y_BODY + 0.1 + Math.floor(i / 2) * (h + 0.18),
      w, h, { tsize: 12.5, bsize: 10, bar: bars[i % 4] });
  });
  const y = Y_BODY + 0.1 + 2 * (h + 0.18) + 0.08;
  return flowRow(s, sl.flow || [], y, 0.54);
};

L["process"] = (s, sl) => {
  const p = sl.process || { steps: [] };
  let y = Y_BODY + 0.1;
  const n = p.steps.length, aw = 0.4, bw = (CW - aw * (n - 1)) / n;
  p.steps.forEach((st, i) => {
    const x = M + i * (bw + aw);
    const hl = st.hl;
    s.addShape(pres.ShapeType.rect, { x, y, w: bw, h: 0.78,
      fill: { color: hl ? REDSOFT : WHITE },
      line: { color: hl ? RED : "C9D2D8", width: hl ? 1.25 : 0.75 } });
    s.addText([{ text: st.t, options: { bold: true, fontSize: 11,
                 color: hl ? RED : NAVY, breakLine: !!st.s } },
               ...(st.s ? [{ text: st.s, options: { fontSize: 9,
                 color: hl ? RED : MUTE, bold: hl } }] : [])],
      { x, y, w: bw, h: 0.78, margin: 0.04, align: "center", valign: "middle",
        fontFace: F, lineSpacingMultiple: 1.1 });
    if (i < n - 1) s.addText("›", { x: x + bw - 0.02, y, w: aw + 0.04, h: 0.78,
      margin: 0, align: "center", valign: "middle", fontFace: F, fontSize: 16,
      bold: true, color: TEAL });
  });
  y += 0.92;
  if (p.drop) {
    s.addShape(pres.ShapeType.rect, { x: M, y, w: 0.05, h: 0.4, fill: { color: RED } });
    s.addText("▲ " + p.drop, { x: M + 0.2, y, w: CW - 0.3, h: 0.4, margin: 0,
      valign: "middle", fontFace: F, fontSize: 10.5, color: "8C2E20" });
    y += 0.54;
  }
  if (sl.formula) {
    const lines = String(sl.formula).split("\n").length;
    const fh = 0.22 + lines * 0.25;
    y = formulaBox(s, sl.formula, M, y, CW, fh, 10.5) + 0.14;
  }
  return bullets(s, sl.bullets, M, y + 0.04, CW, Y_MAX - y - 0.2, 11.5);
};

L["two-lists"] = (s, sl) => {
  const w = (CW - 0.3) / 2;
  const draw = (d, x, ok) => {
    const items = d.items.length;
    const h = 0.46 + items * 0.42;
    s.addShape(pres.ShapeType.rect, { x, y: Y_BODY + 0.08, w, h,
      fill: { color: WHITE }, line: { color: LINE, width: 0.75 } });
    s.addShape(pres.ShapeType.rect, { x, y: Y_BODY + 0.08, w, h: 0.035,
      fill: { color: ok ? GREEN : RED } });
    s.addText(d.head, { x: x + 0.2, y: Y_BODY + 0.2, w: w - 0.4, h: 0.28, margin: 0,
      fontFace: F, fontSize: 12, bold: true, color: ok ? "13724E" : RED });
    const runs = d.items.map((t, i) => ({ text: t, options: {
      bullet: { code: "2013", indent: 10 }, breakLine: i !== items - 1,
      paraSpaceAfter: 5 } }));
    s.addText(runs, { x: x + 0.2, y: Y_BODY + 0.52, w: w - 0.4, h: h - 0.62, margin: 0,
      fontFace: F, fontSize: 10, color: BODY, lineSpacingMultiple: 1.2, valign: "top" });
    return h;
  };
  const h1 = draw(sl.left, M, true);
  const h2 = draw(sl.right, M + w + 0.3, false);
  const y = Y_BODY + 0.08 + Math.max(h1, h2) + 0.18;
  return table(s, sl.table, M, y, CW, { size: 10, hsize: 10, rowH: 0.34 });
};

// ── 특수 슬라이드 ──────────────────────────────────────────────
function coverSlide(meta) {
  const s = pres.addSlide();
  s.background = { color: WHITE };
  s.addShape(pres.ShapeType.rect, { x: 0, y: 0, w: PW, h: 0.07, fill: { color: NAVY } });
  s.addShape(pres.ShapeType.rect, { x: 0, y: 0, w: 3.2, h: 0.07, fill: { color: TEAL } });
  s.addShape(pres.ShapeType.rect, { x: M, y: 1.72, w: 0.09, h: 0.09, fill: { color: TEAL } });
  s.addText(meta.event, { x: M + 0.2, y: 1.62, w: CW, h: 0.3, margin: 0,
    fontFace: F, fontSize: 12.5, bold: true, color: TEAL });
  s.addText(meta.title, { x: M, y: 2.25, w: CW, h: 1.0, margin: 0,
    fontFace: F, fontSize: 37, bold: true, color: NAVY });
  s.addText(meta.subtitle, { x: M, y: 3.35, w: CW, h: 0.35, margin: 0,
    fontFace: F, fontSize: 13.5, color: BODY });
  s.addShape(pres.ShapeType.rect, { x: M, y: 4.15, w: CW, h: 0.012, fill: { color: LINE } });
  s.addShape(pres.ShapeType.rect, { x: M, y: 4.14, w: 0.85, h: 0.03, fill: { color: TEAL } });
  s.addText([
    { text: meta.team, options: { bold: true, color: NAVY, fontSize: 13.5, breakLine: true } },
    { text: meta.members, options: { color: BODY, fontSize: 11.5, breakLine: true } },
    { text: meta.advisor, options: { color: BODY, fontSize: 11.5 } },
  ], { x: M, y: 4.45, w: 7.5, h: 1.1, margin: 0, fontFace: F, lineSpacingMultiple: 1.45 });
  s.addText(`${meta.date}\n${meta.occasion}`, { x: PW - M - 3.0, y: 4.45, w: 3.0, h: 0.8,
    margin: 0, align: "right", fontFace: F, fontSize: 11.5, color: MUTE,
    lineSpacingMultiple: 1.4 });
  pageNo += 1;
  return s;
}

function sectionSlide(sl) {
  const s = pres.addSlide();
  s.background = { color: WHITE };
  s.addShape(pres.ShapeType.rect, { x: 0, y: 0, w: PW, h: 0.045, fill: { color: NAVY } });
  s.addShape(pres.ShapeType.rect, { x: 0, y: 0, w: 2.4, h: 0.045, fill: { color: TEAL } });
  const hasImg = sl.image && imgPath(sl.image);
  if (hasImg) {
    fig(s, sl.image, 7.5, 1.7, 5.2, 4.1, sl.caption);
  } else {
    s.addText(sl.no || "", { x: PW - 5.1, y: 1.4, w: 4.6, h: 4.6, margin: 0,
      align: "right", fontFace: F, fontSize: 200, bold: true, color: "F0F3F5" });
  }
  s.addShape(pres.ShapeType.rect, { x: M, y: 2.55, w: 0.09, h: 0.09, fill: { color: TEAL } });
  s.addText(`PART ${sl.no} · ${sl.kicker}`, { x: M + 0.2, y: 2.45, w: 6.5, h: 0.3, margin: 0,
    fontFace: F, fontSize: 12, bold: true, color: TEAL, charSpacing: 1.5 });
  s.addText(sl.title, { x: M, y: 2.95, w: hasImg ? 6.6 : 10.5, h: 0.85, margin: 0,
    fontFace: F, fontSize: 32, bold: true, color: NAVY });
  s.addShape(pres.ShapeType.rect, { x: M, y: 3.98, w: 0.55, h: 0.032, fill: { color: TEAL } });
  s.addText(sl.lead || "", { x: M, y: 4.22, w: hasImg ? 6.5 : 10.0, h: 1.1, margin: 0,
    fontFace: F, fontSize: 12.5, color: BODY, lineSpacingMultiple: 1.55 });
  pageNo += 1;
  s.addText(String(pageNo), { x: PW - M - 0.6, y: 7.12, w: 0.6, h: 0.24, margin: 0,
    align: "right", fontFace: F, fontSize: 8.5, color: MUTE });
  return s;
}

function closingSlide(sl, meta) {
  const s = pres.addSlide();
  s.background = { color: WHITE };
  s.addShape(pres.ShapeType.rect, { x: 0, y: 0, w: PW, h: 0.045, fill: { color: NAVY } });
  s.addShape(pres.ShapeType.rect, { x: 0, y: 0, w: 2.4, h: 0.045, fill: { color: TEAL } });
  s.addShape(pres.ShapeType.rect, { x: M, y: 0.62, w: 0.09, h: 0.09, fill: { color: TEAL } });
  s.addText(sl.title, { x: M + 0.2, y: 0.52, w: 8, h: 0.32, margin: 0,
    fontFace: F, fontSize: 13, bold: true, color: TEAL, charSpacing: 1.5 });
  let y = 1.18;
  (sl.items || []).forEach((x, i) => {
    s.addShape(pres.ShapeType.rect, { x: M, y: y + 0.03, w: 0.3, h: 0.27,
      fill: { color: NAVY } });
    s.addText(String(i + 1), { x: M, y: y + 0.03, w: 0.3, h: 0.27, margin: 0,
      align: "center", valign: "middle", fontFace: F, fontSize: 11, bold: true, color: WHITE });
    s.addText(x.t, { x: M + 0.48, y, w: CW - 0.6, h: 0.36, margin: 0,
      fontFace: F, fontSize: 15.5, bold: true, color: NAVY });
    s.addText(x.b, { x: M + 0.48, y: y + 0.38, w: CW - 0.6, h: 0.55, margin: 0,
      fontFace: F, fontSize: 11, color: BODY, lineSpacingMultiple: 1.25 });
    y += 1.16;
  });
  s.addShape(pres.ShapeType.rect, { x: M, y: y + 0.1, w: CW, h: 0.012, fill: { color: LINE } });
  s.addText(`감사합니다 · ${meta.team}`, { x: M, y: y + 0.25, w: 7, h: 0.35, margin: 0,
    fontFace: F, fontSize: 13, bold: true, color: NAVY });
  s.addText(meta.date, { x: PW - M - 3, y: y + 0.25, w: 3, h: 0.35, margin: 0,
    align: "right", fontFace: F, fontSize: 11, color: MUTE });
  pageNo += 1;
  return s;
}

// ── 메인 ──────────────────────────────────────────────────────
let miss = 0;
SPEC.slides.forEach(sl => {
  const t = sl.type || "content";
  let s;
  if (t === "cover") s = coverSlide(SPEC.meta);
  else if (t === "section") s = sectionSlide(sl);
  else if (t === "closing") s = closingSlide(sl, SPEC.meta);
  else {
    s = pres.addSlide();
    s.background = { color: WHITE };
    head(s, sl);
    const fn = L[sl.layout || "text"] || L["text"];
    const y = fn(s, sl);
    if (sl.callout) calloutBox(s, sl.callout, y,
      sl.callout.startsWith("⚠") ? "red" : "teal");
    foot(s, sl);
    if (sl.image && !imgPath(sl.image)) miss += 1;
  }
  if (sl.note) s.addNotes(sl.note);
});

pres.writeFile({ fileName: OUT }).then(() => {
  console.log("생성:", OUT);
  console.log(`  슬라이드 ${SPEC.slides.length}장 · 이미지 결손 ${miss}건`);
});
