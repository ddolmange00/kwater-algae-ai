/* ══════════════════════════════════════════════════════════════
   WebGL2 렌더러 — 두 캔버스

     왼쪽 (mode 0, 참조)  : 배경만 (RGB / Red / RedEdge / 위색)
     오른쪽 (mode 1, 라벨) : 같은 배경 + 클로로필 지수 오버레이

   ★ 편집 빗금(tint)은 없앴다. 칠하면 그 화소의 지수 색이 곧바로 변한다.
       지움      → 색이 사라진다 (NaN · 녹조 아님)
       진하기/스컴 → 색이 그 값으로 바뀐다
       임계 아래  → 원래 색 없음 (지운 곳과 똑같이 깨끗하게 보인다)

   5밴드를 텍스처로 한 번만 올리고 그 뒤는 셰이더에서 처리 → 60fps.
   두 캔버스가 각자 Renderer 를 갖고, 뷰(확대·이동)를 공유한다.
   ══════════════════════════════════════════════════════════════ */

const VS = `#version 300 es
void main(){ vec2 p=vec2((gl_VertexID<<1)&2, gl_VertexID&2); gl_Position=vec4(p*2.0-1.0,0,1); }`;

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
uniform int   uMode;        // 0 참조(배경만), 1 라벨(배경+오버레이)
uniform int   uBg;          // 0 RGB, 1 Red, 2 RedEdge, 3 위색(NIR)
uniform float uVmin, uVmax, uAlpha, uThresh;
uniform float uLo[5], uHi[5];
uniform float uRgbScale, uRgbGamma;     // 자연색: 물 밝기 정규화 배율 + 감마

vec3 jet(float t){
  t = clamp(t, 0.0, 1.0);
  return clamp(vec3(1.5-abs(4.0*t-3.0), 1.5-abs(4.0*t-2.0), 1.5-abs(4.0*t-1.0)), 0.0, 1.0);
}
float st(float v, int i){ return clamp((v-uLo[i])/max(uHi[i]-uLo[i],1e-6), 0.0, 1.0); }

vec3 base(int bg, vec4 b, float nir){
  float g = 0.8;
  if (bg == 1) return vec3(st(b.z,2));                                        // Red
  if (bg == 2) return vec3(st(b.w,3));                                        // RedEdge
  if (bg == 3) return pow(vec3(st(nir,4), st(b.z,2), st(b.y,1)), vec3(g));    // 위색(NIR)
  // 자연색 RGB — raw 밴드에 같은 배율(색비율 보존) · 물 밝기 정규화 · 감마
  vec3 c = clamp(vec3(b.z, b.y, b.x) * uRgbScale, 0.0, 1.0);
  return pow(c, vec3(uRgbGamma));
}

void main(){
  vec2 fc = gl_FragCoord.xy;
  vec2 img = uOrigin + vec2(fc.x, uCanvas.y - fc.y) / uScale;
  if (img.x < 0.0 || img.y < 0.0 || img.x >= uTex.x || img.y >= uTex.y){
    outColor = vec4(0.055,0.06,0.065,1.0); return;
  }
  vec2 uv = img / uTex;
  ivec2 px = ivec2(img);
  vec4  b   = texture(uBands, uv);
  float nir = texture(uNir, uv).r;

  vec3 col = base(uBg, b, nir);

  // ── 오른쪽: 클로로필 지수 오버레이 (편집이 곧바로 색에 반영된다) ──
  if (uMode == 1 && uAlpha > 0.001){
    float draft = texelFetch(uDraft, px, 0).r;
    float vv    = texelFetch(uVal,   px, 0).r;
    int   e     = int(texelFetch(uEdit, px, 0).r * 255.0 + 0.5);
    float v; bool ok;
    if      (e == 1){ ok = false; }                             // 지움 → 색 없음
    else if (e == 2){ ok = true;  v = vv; }                     // 진하기/스컴 → 그 값
    else if (e == 3){ ok = false; }                             // 판단 불가 → 색 없음
    else            { v = draft; ok = (!isnan(draft) && draft > uThresh); }  // 임계 위만
    if (ok) col = mix(col, jet((v - uVmin)/max(uVmax - uVmin, 1e-6)), uAlpha);
  }

  float valid = texelFetch(uValid, px, 0).r;
  if (valid < 0.5) col *= 0.28;                       // 신뢰불가 — 붓이 안 닿는다

  outColor = vec4(col, 1.0);
}`;

class Renderer {
  constructor(canvas, mode) {
    const gl = canvas.getContext('webgl2', { antialias: false, alpha: false });
    if (!gl) throw new Error('WebGL2 를 지원하지 않는 브라우저다');
    this.gl = gl; this.canvas = canvas; this.mode = mode;   // 0 참조, 1 라벨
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
    this.p = p; this._u = {};
    this.u = n => (this._u[n] ??= gl.getUniformLocation(p, n));
    this.vao = gl.createVertexArray();
    this.tex = {};
    this.view = { x0: 0, y0: 0, scale: 1 };
    this.par = { bg: 0, vmin: 0, vmax: .2, alpha: .55, thresh: 0.05 };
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
      rgba[i * 4]     = c.bands[i] * s;
      rgba[i * 4 + 1] = c.bands[N + i] * s;
      rgba[i * 4 + 2] = c.bands[2 * N + i] * s;
      rgba[i * 4 + 3] = c.bands[3 * N + i] * s;
      nir[i] = c.bands[4 * N + i] * s;
    }
    if (!this.tex.uBands) {
      this._mk(0, 'uBands', gl.RGBA16F, gl.RGBA, gl.FLOAT, gl.LINEAR);
      this._mk(1, 'uNir', gl.R16F, gl.RED, gl.FLOAT, gl.LINEAR);
      this._mk(3, 'uValid', gl.R8, gl.RED, gl.UNSIGNED_BYTE, gl.NEAREST);
      this._mk(2, 'uDraft', gl.R32F, gl.RED, gl.FLOAT, gl.NEAREST);
      this._mk(4, 'uEdit', gl.R8, gl.RED, gl.UNSIGNED_BYTE, gl.NEAREST);
      this._mk(5, 'uVal', gl.R32F, gl.RED, gl.FLOAT, gl.NEAREST);
      if (this.mode === 0) {
        // 참조 렌더러: 오버레이 샘플러 타입을 맞추기 위한 1×1 자리표시
        const one = (n, ii, ff, tt, arr) => {
          const t = this.tex[n];
          gl.activeTexture(gl.TEXTURE0 + t.unit); gl.bindTexture(gl.TEXTURE_2D, t.t);
          gl.pixelStorei(gl.UNPACK_ALIGNMENT, 1);
          gl.texImage2D(gl.TEXTURE_2D, 0, ii, 1, 1, 0, ff, tt, arr);
        };
        one('uDraft', gl.R32F, gl.RED, gl.FLOAT, new Float32Array(1));
        one('uEdit', gl.R8, gl.RED, gl.UNSIGNED_BYTE, new Uint8Array(1));
        one('uVal', gl.R32F, gl.RED, gl.FLOAT, new Float32Array(1));
      }
    }
    const up = (n, d) => {
      const t = this.tex[n];
      gl.activeTexture(gl.TEXTURE0 + t.unit);
      gl.bindTexture(gl.TEXTURE_2D, t.t);
      gl.pixelStorei(gl.UNPACK_ALIGNMENT, 1);
      gl.texImage2D(gl.TEXTURE_2D, 0, t.internal, W, H, 0, t.format, t.type, d);
    };
    up('uBands', rgba); up('uNir', nir); up('uValid', c.valid);
    if (this.mode === 1) { up('uDraft', c.draft); up('uEdit', c.edit); up('uVal', c.val); }
    gl.uniform2f(this.u('uTex'), W, H);
    gl.uniform1i(this.u('uMode'), this.mode);
    gl.uniform1fv(this.u('uLo'), c.stretchLo);
    gl.uniform1fv(this.u('uHi'), c.stretchHi);
    gl.uniform1f(this.u('uRgbScale'), c.rgbScale ?? 1);
    gl.uniform1f(this.u('uRgbGamma'), c.rgbGamma ?? (1 / 1.4));
  }

  updateRect(x, y, w, h, editSub, valSub) {
    if (this.mode !== 1) return;
    const gl = this.gl; gl.useProgram(this.p);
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
    if (!w || !h) return;
    if (cv.width !== w || cv.height !== h) { cv.width = w; cv.height = h; }
    gl.viewport(0, 0, w, h);
    gl.useProgram(this.p);
    gl.bindVertexArray(this.vao);
    const { x0, y0, scale } = this.view, p = this.par;
    gl.uniform2f(this.u('uCanvas'), w, h);
    gl.uniform2f(this.u('uOrigin'), x0, y0);
    gl.uniform1f(this.u('uScale'), scale * dpr);
    gl.uniform1i(this.u('uBg'), p.bg);
    gl.uniform1f(this.u('uVmin'), p.vmin);
    gl.uniform1f(this.u('uVmax'), p.vmax);
    gl.uniform1f(this.u('uAlpha'), p.alpha);
    gl.uniform1f(this.u('uThresh'), p.thresh);
    gl.drawArrays(gl.TRIANGLES, 0, 3);
  }
}
window.Renderer = Renderer;
