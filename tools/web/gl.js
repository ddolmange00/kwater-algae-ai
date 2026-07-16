/* ══════════════════════════════════════════════════════════════
   WebGL2 렌더러

   5밴드를 텍스처로 **한 번만** 올리고, 그 뒤로는 전부 셰이더에서 처리한다.
   → 색·확대·오버레이가 60fps 로 반응한다. numpy 재계산이 없다.

   ★ 분할 뷰: 한 캔버스에 경계선을 두고 왼쪽=초안 / 오른쪽=내 라벨.
     같은 픽셀을 같은 확대로 비교한다.

   ★ 편집한 곳은 **빗금**으로 긋는다. "데이터가 어떻게 되는지" 가 눈에 보여야 한다.
       지움      빨간 빗금  → 학습에서 '녹조 아님' 으로 배운다 (label = 없음)
       진하기    주황 채움  → 학습에서 이 값으로 배운다
       판단불가  회색 빗금  → 학습에서 아예 제외한다
   ══════════════════════════════════════════════════════════════ */

const VS = `#version 300 es
void main(){
  vec2 p = vec2((gl_VertexID<<1)&2, gl_VertexID&2);
  gl_Position = vec4(p*2.0-1.0, 0, 1);
}`;

const FS = `#version 300 es
precision highp float;
out vec4 outColor;

uniform sampler2D uBands;   // RGBA16F : B, G, R, RedEdge
uniform sampler2D uNir;     // R16F
uniform sampler2D uDraft;   // R32F  (NaN = 물 아님)
uniform sampler2D uValid;   // R8
uniform sampler2D uEdit;    // R8   (0..3)/255
uniform sampler2D uVal;     // R32F

uniform vec2  uTex, uCanvas, uOrigin;
uniform float uScale;
uniform int   uModeL, uModeR;   // 0 자연색 1 위색 2 NIR 3 NDCI 4 초안 5 내라벨
uniform float uSplit;           // 경계선 x (캔버스 픽셀). 0 이면 전체가 오른쪽 모드
uniform float uVmin, uVmax, uAlpha, uTint, uThresh;
uniform int   uGrid;
uniform float uLo[5], uHi[5];
uniform float uDpr;

vec3 jet(float t){
  t = clamp(t, 0.0, 1.0);
  return clamp(vec3(1.5-abs(4.0*t-3.0), 1.5-abs(4.0*t-2.0), 1.5-abs(4.0*t-1.0)), 0.0, 1.0);
}
float st(float v, int i){ return clamp((v-uLo[i])/max(uHi[i]-uLo[i],1e-6), 0.0, 1.0); }

vec3 base(int mode, vec4 b, float nir){
  float g = 0.8;
  if (mode == 1) return pow(vec3(st(nir,4), st(b.z,2), st(b.y,1)), vec3(g));   // 위색
  if (mode == 2) { float v = st(nir,4); return vec3(v); }                      // NIR
  if (mode == 3) return jet(((b.w-b.z)/max(b.w+b.z,1e-6) + 0.4));              // NDCI 전체
  return pow(vec3(st(b.z,2), st(b.y,1), st(b.x,0)), vec3(g));                  // 자연색
}

void main(){
  vec2 fc = gl_FragCoord.xy;
  vec2 img = uOrigin + vec2(fc.x, uCanvas.y - fc.y) / uScale;
  if (img.x < 0.0 || img.y < 0.0 || img.x >= uTex.x || img.y >= uTex.y){
    outColor = vec4(0.04,0.04,0.047,1.0); return;
  }
  int mode = (uSplit > 0.5 && fc.x < uSplit) ? uModeL : uModeR;

  vec2 uv = img / uTex;
  ivec2 px = ivec2(img);
  vec4  b     = texture(uBands, uv);
  float nir   = texture(uNir, uv).r;
  float draft = texelFetch(uDraft, px, 0).r;
  float vv    = texelFetch(uVal,   px, 0).r;
  float valid = texelFetch(uValid, px, 0).r;
  int   e     = int(texelFetch(uEdit, px, 0).r * 255.0 + 0.5);

  vec3 col = base(mode, b, nir);
  bool isLabel = (mode == 5);

  // ── 히트맵 (초안 / 내 라벨) ──
  if ((mode == 4 || mode == 5) && uAlpha > 0.001){
    // ★ 임계값 위(uThresh)만 지수를 갖는다. 아래는 값이 없다(NaN 취급).
    float v; bool ok;
    if (mode == 4){ v = draft; ok = !isnan(draft) && draft > uThresh; }
    else if (e == 1){ ok = false; v = 0.0; }                 // 지움 → 없어진다
    else if (e == 2){ ok = true;  v = vv;   }                // 진하기 조정 (임계 무시하고 남긴다)
    else            { v = draft;  ok = !isnan(draft) && draft > uThresh; }
    if (ok) col = mix(col, jet((v - uVmin)/max(uVmax - uVmin, 1e-6)), uAlpha);
  }

  // ── 내가 편집한 곳 — 빗금으로 긋는다 ──
  if (uTint > 0.5 && isLabel && e > 0){
    float d = (img.x + img.y) * uScale;               // 화면 기준 대각선
    float hatch = step(mod(d, 9.0), 3.5);             // 빗금
    if (e == 1)      col = mix(col, vec3(1.0,0.27,0.23), 0.30 + 0.34*hatch);  // 지움
    else if (e == 2) col = mix(col, vec3(1.0,0.62,0.04), 0.30);               // 진하기
    else             col = mix(col, vec3(0.58,0.58,0.61), 0.28 + 0.30*hatch); // 판단불가
  }

  if (valid < 0.5) col *= 0.25;                       // 신뢰불가 — 붓이 안 닿는다

  if (uGrid > 1 && uScale*float(uGrid) >= 12.0){
    vec2 f = fract(img / float(uGrid));
    float lw = 1.0 / (uScale * float(uGrid));
    if (f.x < lw || f.y < lw) col = mix(col, vec3(0.62), 0.20);
  }

  // ── 분할 경계선 ──
  if (uSplit > 0.5){
    float w = 1.5 * uDpr;
    float d = abs(fc.x - uSplit);
    if (d < w)          col = vec3(1.0);
    else if (d < w+1.0) col = mix(col, vec3(1.0), 0.4);
  }

  outColor = vec4(col, 1.0);
}`;

class Renderer {
  constructor(canvas) {
    const gl = canvas.getContext('webgl2', { antialias: false, alpha: false });
    if (!gl) throw new Error('WebGL2 를 지원하지 않는 브라우저다');
    this.gl = gl; this.canvas = canvas;
    const sh = (t, src) => {
      const s = gl.createShader(t); gl.shaderSource(s, src); gl.compileShader(s);
      if (!gl.getShaderParameter(s, gl.COMPILE_STATUS)) throw new Error(gl.getShaderInfoLog(s));
      return s;
    };
    const p = gl.createProgram();
    gl.attachShader(p, sh(gl.VERTEX_SHADER, VS));
    gl.attachShader(p, sh(gl.FRAGMENT_SHADER, FS));
    gl.linkProgram(p);
    if (!gl.getProgramParameter(p, gl.LINK_STATUS)) throw new Error(gl.getProgramInfoLog(p));
    gl.useProgram(p);
    this.p = p;
    this._u = {};
    this.u = n => (this._u[n] ??= gl.getUniformLocation(p, n));
    this.vao = gl.createVertexArray();
    this.tex = {};
    this.view = { x0: 0, y0: 0, scale: 1 };
    this.par = { modeL: 4, modeR: 5, split: 0, vmin: 0, vmax: .2, alpha: .55, tint: 1, grid: 1, thresh: 0.05 };
  }

  _mk(unit, name, internal, format, type, filter) {
    const gl = this.gl, t = gl.createTexture();
    gl.activeTexture(gl.TEXTURE0 + unit);
    gl.bindTexture(gl.TEXTURE_2D, t);
    gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MIN_FILTER, filter);
    gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MAG_FILTER, filter);
    gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_S, gl.CLAMP_TO_EDGE);
    gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_T, gl.CLAMP_TO_EDGE);
    gl.uniform1i(this.u(name), unit);
    this.tex[name] = { t, unit, internal, format, type };
  }

  setCapture(c) {
    const gl = this.gl, W = c.w, H = c.h, N = W * H;
    this.W = W; this.H = H;
    gl.useProgram(this.p);
    const rgba = new Float32Array(N * 4), nir = new Float32Array(N), s = c.bandScale;
    for (let i = 0; i < N; i++) {
      rgba[i * 4] = c.bands[i] * s;
      rgba[i * 4 + 1] = c.bands[N + i] * s;
      rgba[i * 4 + 2] = c.bands[2 * N + i] * s;
      rgba[i * 4 + 3] = c.bands[3 * N + i] * s;
      nir[i] = c.bands[4 * N + i] * s;
    }
    if (!this.tex.uBands) {
      this._mk(0, 'uBands', gl.RGBA16F, gl.RGBA, gl.FLOAT, gl.LINEAR);
      this._mk(1, 'uNir', gl.R16F, gl.RED, gl.FLOAT, gl.LINEAR);
      this._mk(2, 'uDraft', gl.R32F, gl.RED, gl.FLOAT, gl.NEAREST);
      this._mk(3, 'uValid', gl.R8, gl.RED, gl.UNSIGNED_BYTE, gl.NEAREST);
      this._mk(4, 'uEdit', gl.R8, gl.RED, gl.UNSIGNED_BYTE, gl.NEAREST);
      this._mk(5, 'uVal', gl.R32F, gl.RED, gl.FLOAT, gl.NEAREST);
    }
    const up = (n, d) => {
      const t = this.tex[n];
      gl.activeTexture(gl.TEXTURE0 + t.unit);
      gl.bindTexture(gl.TEXTURE_2D, t.t);
      gl.pixelStorei(gl.UNPACK_ALIGNMENT, 1);
      gl.texImage2D(gl.TEXTURE_2D, 0, t.internal, W, H, 0, t.format, t.type, d);
    };
    up('uBands', rgba); up('uNir', nir); up('uDraft', c.draft);
    up('uValid', c.valid); up('uEdit', c.edit); up('uVal', c.val);
    gl.uniform2f(this.u('uTex'), W, H);
    gl.uniform1fv(this.u('uLo'), c.stretchLo);
    gl.uniform1fv(this.u('uHi'), c.stretchHi);
  }

  updateRect(x, y, w, h, editSub, valSub) {
    const gl = this.gl;
    gl.useProgram(this.p);
    const sub = (n, d, f, t) => {
      const T = this.tex[n];
      gl.activeTexture(gl.TEXTURE0 + T.unit);
      gl.bindTexture(gl.TEXTURE_2D, T.t);
      gl.pixelStorei(gl.UNPACK_ALIGNMENT, 1);
      gl.texSubImage2D(gl.TEXTURE_2D, 0, x, y, w, h, f, t, d);
    };
    sub('uEdit', editSub, gl.RED, gl.UNSIGNED_BYTE);
    sub('uVal', valSub, gl.RED, gl.FLOAT);
  }

  setView(v) { Object.assign(this.view, v); }
  setParams(p) { Object.assign(this.par, p); }

  draw() {
    const gl = this.gl, cv = this.canvas;
    const dpr = Math.min(window.devicePixelRatio || 1, 2);
    const w = Math.round(cv.clientWidth * dpr), h = Math.round(cv.clientHeight * dpr);
    if (cv.width !== w || cv.height !== h) { cv.width = w; cv.height = h; }
    gl.viewport(0, 0, w, h);
    gl.useProgram(this.p);
    gl.bindVertexArray(this.vao);
    const { x0, y0, scale } = this.view, p = this.par;
    gl.uniform2f(this.u('uCanvas'), w, h);
    gl.uniform2f(this.u('uOrigin'), x0, y0);
    gl.uniform1f(this.u('uScale'), scale * dpr);
    gl.uniform1f(this.u('uDpr'), dpr);
    gl.uniform1i(this.u('uModeL'), p.modeL);
    gl.uniform1i(this.u('uModeR'), p.modeR);
    gl.uniform1f(this.u('uSplit'), p.split * dpr);
    gl.uniform1f(this.u('uVmin'), p.vmin);
    gl.uniform1f(this.u('uVmax'), p.vmax);
    gl.uniform1f(this.u('uAlpha'), p.alpha);
    gl.uniform1f(this.u('uTint'), p.tint);
    gl.uniform1f(this.u('uThresh'), p.thresh);
    gl.uniform1i(this.u('uGrid'), p.grid);
    gl.drawArrays(gl.TRIANGLES, 0, 3);
  }
}
window.Renderer = Renderer;
