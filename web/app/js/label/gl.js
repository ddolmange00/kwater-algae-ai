/* 녹조누리 한 판 안의 라벨링 — gl.js (greenalgae/learn/web/gl.js 를 옮긴 것)
   전역에 아무것도 남기지 않는다. 세 파일(gl → days → app)은 window.LABEL._ 로만 만난다. */
(function () {
'use strict';
var L = (window.LABEL = window.LABEL || {})._ || (window.LABEL._ = {});

/* ══════════════════════════════════════════════════════════════
   WebGL2 렌더러 — 두 캔버스 (docs/DESIGN.md §2)

     왼쪽 (mode 0, 참조)  : 배경만 (RGB / Red / RedEdge / 위색)
     오른쪽 (mode 1, 라벨) : 같은 배경 + 녹조 라벨 오버레이

   라벨은 3-상태. NDCI 는 셰이더가 밴드에서 직접 계산한다 (NDWI 안 씀).
   오른쪽 오버레이는 저장될 label 값(0/1/255)을 그대로 3색으로 칠한다 — 붓 팔레트와 같은 색.
       label 1  = 녹조 있음 → 초록 (#32d74b)   ← edit 2(칠함) · 또는 NDCI>임계(자동)
       label 0  = 녹조 없음 → 파랑 (#0a84ff)   ← edit 1(칠함) · 또는 NDCI≤임계(자동)
       label 255= 학습 제외 → 하양(무늬 없음)   ← edit 3(칠함)
       label 2  = 육지      → 황토 (#c9a227)      ← edit 4(칠함) · 2026-08-27 신설
       label 3  = 그림자    → 회색 (#8b9099)      ← edit 5(칠함) · 2026-08-28 신설
   셋 다 uAlpha(진하기)에 연동 → \ 키로 꾹 누르면(alpha 0) 원본 RGB 가 그대로 드러난다.

   5밴드를 텍스처로 한 번만 올리고 그 뒤는 셰이더에서 처리 → 60fps.
   두 캔버스가 각자 Renderer 를 갖고, 뷰(확대·이동)를 공유한다.
   ══════════════════════════════════════════════════════════════ */

const VS = `#version 300 es
void main(){ vec2 p=vec2((gl_VertexID<<1)&2, gl_VertexID&2); gl_Position=vec4(p*2.0-1.0,0,1); }`;

const FS = `#version 300 es
precision highp float;
out vec4 outColor;

uniform sampler2D uBands;   // RGBA16F : B, G, R, RedEdge  (반사율)
uniform sampler2D uNir;     // R16F
uniform sampler2D uValid;   // R8
uniform sampler2D uEdit;    // R8   (0..3)/255

uniform vec2  uTex, uCanvas, uOrigin;
uniform float uScale;
uniform int   uMode;        // 0 참조(배경만), 1 라벨(배경+오버레이)
uniform int   uBg;          // 0 RGB, 1 Red, 2 RedEdge, 3 위색(NIR)
uniform float uAlpha, uThresh;
uniform float uLo[5], uHi[5];

float st(float v, int i){ return clamp((v-uLo[i])/max(uHi[i]-uLo[i],1e-6), 0.0, 1.0); }

vec3 base(int bg, vec4 b, float nir){
  // 전부 밴드별 p2/p98 스트레치만. 감마·밝기 보정 없음.
  if (bg == 1) return vec3(st(b.z,2));                            // Red
  if (bg == 2) return vec3(st(b.w,3));                            // RedEdge
  if (bg == 3) return vec3(st(nir,4), st(b.z,2), st(b.y,1));      // 위색(NIR)
  return vec3(st(b.z,2), st(b.y,1), st(b.x,0));                   // 자연색 RGB
}

void main(){
  vec2 fc = gl_FragCoord.xy;
  vec2 img = uOrigin + vec2(fc.x, uCanvas.y - fc.y) / uScale;
  if (img.x < 0.0 || img.y < 0.0 || img.x >= uTex.x || img.y >= uTex.y){
    outColor = vec4(0.851,0.851,0.839,1.0); return;   /* 이미지 바깥 = --uos-gray-soft · 밝은 면 (2026-08-26) */
  }
  vec2 uv = img / uTex;
  ivec2 px = ivec2(img);
  vec4  b   = texture(uBands, uv);
  float nir = texture(uNir, uv).r;
  float valid = texelFetch(uValid, px, 0).r;

  vec3 col = base(uBg, b, nir);

  // ── 오른쪽: 녹조 라벨 오버레이 (편집·임계값이 곧바로 반영된다) ──
  //    저장되는 label(0/1/255)을 그대로 3색으로 표시한다. 색 = 붓 팔레트와 동일.
  if (uMode == 1){
    int   e    = int(texelFetch(uEdit, px, 0).r * 255.0 + 0.5);
    float ndci = (b.w - b.z) / max(b.w + b.z, 1e-6);      // (RedEdge−Red)/(RedEdge+Red)
    int lab;                                              // 0 없음 · 1 녹조 · 2 제외(255) · 3 육지 · 4 그림자
    if      (e == 3)      lab = 2;                        // 학습 제외
    else if (e == 1)      lab = 0;                        // 칠한 '물'
    else if (e == 2)      lab = 1;                        // 칠한 '녹조'
    else if (e == 4)      lab = 3;                        // 칠한 '육지' (2026-08-27)
    else if (e == 5)      lab = 4;                        // 칠한 '그림자' (2026-08-28)
    else                  lab = (ndci > uThresh) ? 1 : 0; // 자동(임계값)

    if (lab == 1){                                        // 녹조(1) → 밝은 초록
      col = mix(col, vec3(0.235, 0.945, 0.360), uAlpha);
    } else if (lab == 0){                                 // 물(0) → 밝은 파랑
      col = mix(col, vec3(0.235, 0.640, 1.000), uAlpha);
    } else if (lab == 3){                                 // 육지(2) → 황토 #c9a227
      col = mix(col, vec3(0.788, 0.635, 0.153), uAlpha);
    } else if (lab == 4){                                 // 그림자(3) → 회색 #8b9099
      col = mix(col, vec3(0.545, 0.565, 0.600), uAlpha);
    } else {                                              // 제외(255) → 하양 단색 (무늬 없음)
      col = mix(col, vec3(1.0), min(1.0, uAlpha + 0.15));  // 제외는 살짝 더 불투명 → 기본값에서 또렷한 흰색
    }
  }

  if (valid < 0.5) col *= 0.30;                           // 무효 — 붓이 안 닿는다 (저장 시 제외)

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
    this.par = { bg: 0, alpha: .85, thresh: 0.10 };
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
      this._mk(2, 'uValid', gl.R8, gl.RED, gl.UNSIGNED_BYTE, gl.NEAREST);
      this._mk(3, 'uEdit', gl.R8, gl.RED, gl.UNSIGNED_BYTE, gl.NEAREST);
    }
    const up = (n, d) => {
      const t = this.tex[n];
      gl.activeTexture(gl.TEXTURE0 + t.unit);
      gl.bindTexture(gl.TEXTURE_2D, t.t);
      gl.pixelStorei(gl.UNPACK_ALIGNMENT, 1);
      gl.texImage2D(gl.TEXTURE_2D, 0, t.internal, W, H, 0, t.format, t.type, d);
    };
    up('uBands', rgba); up('uNir', nir); up('uValid', c.valid); up('uEdit', c.edit);
    gl.uniform2f(this.u('uTex'), W, H);
    gl.uniform1i(this.u('uMode'), this.mode);
    gl.uniform1fv(this.u('uLo'), c.stretchLo);
    gl.uniform1fv(this.u('uHi'), c.stretchHi);
  }

  updateRect(x, y, w, h, editSub) {
    if (this.mode !== 1) return;
    const gl = this.gl; gl.useProgram(this.p);
    const T = this.tex.uEdit;
    gl.activeTexture(gl.TEXTURE0 + T.unit);
    gl.bindTexture(gl.TEXTURE_2D, T.t);
    gl.pixelStorei(gl.UNPACK_ALIGNMENT, 1);
    gl.texSubImage2D(gl.TEXTURE_2D, 0, x, y, w, h, gl.RED, gl.UNSIGNED_BYTE, editSub);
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
    gl.uniform1f(this.u('uAlpha'), p.alpha);
    gl.uniform1f(this.u('uThresh'), p.thresh);
    gl.drawArrays(gl.TRIANGLES, 0, 3);
  }
}
L.Renderer = Renderer;
})();
