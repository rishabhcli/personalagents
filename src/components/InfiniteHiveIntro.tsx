import { useEffect, useRef } from 'react';
import * as THREE from 'three';
import { BEEHIVE_WORDMARK_VECTOR } from '../data/beehiveWordmarkPath';

interface InfiniteHiveIntroProps {
  onSurfaceChange: (surface: 'dark' | 'white' | 'past-intro') => void;
  onScrollStartChange: (started: boolean) => void;
  onScrollDownClick: () => void;
}

/**
 * 1:1 Extracted Vertex Shader from https://www.infinitefield.xyz/
 * Exact simplex wave displacement, exact finite-difference displaced surface normals.
 */
const WAVE_VERTEX_SHADER = `
precision highp float;

uniform mat4 modelViewMatrix;
uniform mat4 projectionMatrix;
attribute vec3 position;
attribute vec3 normal;
attribute vec2 uv;

varying vec2 vUv;
varying float vWaveNoise;
varying vec3 vPos;
varying vec3 vNormal;

uniform float u_time;
uniform float u_wave_slowed;
uniform float u_waves_deform;
uniform float u_wave_colored;

vec3 mod289(vec3 x) { return x - floor(x * (1.0 / 289.0)) * 289.0; }
vec2 mod289(vec2 x) { return x - floor(x * (1.0 / 289.0)) * 289.0; }
vec3 permute(vec3 x) { return mod289(((x * 34.0) + 1.0) * x); }

float snoise(vec2 v) {
  const vec4 C = vec4(0.211324865405187, 0.366025403784439, -0.577350269189626, 0.024390243902439);
  vec2 i = floor(v + dot(v, C.yy));
  vec2 x0 = v - i + dot(i, C.xx);
  vec2 i1 = (x0.x > x0.y) ? vec2(1.0, 0.0) : vec2(0.0, 1.0);
  vec4 x12 = x0.xyxy + C.xxzz;
  x12.xy -= i1;
  i = mod289(i);
  vec3 p = permute(permute(i.y + vec3(0.0, i1.y, 1.0)) + i.x + vec3(0.0, i1.x, 1.0));
  vec3 m = max(0.5 - vec3(dot(x0, x0), dot(x12.xy, x12.xy), dot(x12.zw, x12.zw)), 0.0);
  m = m * m;
  m = m * m;
  vec3 x = 2.0 * fract(p * C.www) - 1.0;
  vec3 h = abs(x) - 0.5;
  vec3 ox = floor(x + 0.5);
  vec3 a0 = x - ox;
  m *= 1.79284291400159 - 0.85373472095314 * (a0 * a0 + h * h);
  vec3 g;
  g.x = a0.x * x0.x + h.x * x0.y;
  g.yz = a0.yz * x12.xz + h.yz * x12.yw;
  return 130.0 * dot(m, g);
}

float displacement(vec3 p) {
  float dz = snoise((0.09 - 0.03 * u_wave_slowed) * p.xy + vec2(-0.4, 0.04) * u_time);
  dz += 0.75 * snoise(-0.03 * p.xy + vec2(0.03, -0.04) * u_time);
  return 0.5 + 0.5 * dz;
}

vec3 get_displacement_pos(vec3 p, float dz) {
  float b_w = 1.0 - u_wave_colored;
  float h = 4.0 * u_waves_deform * (dz - 0.5) * (1.0 + 2.0 * uv.y * b_w);
  h *= (uv.y + b_w);
  h *= (0.8 - 0.005 * p.x * p.x * u_wave_slowed);
  return vec3(p.xy, h);
}

vec3 get_displacement_normal(vec3 p, float dz) {
  if (u_waves_deform <= 0.005) return vec3(0.0, 0.0, 1.0);
  float epsilon = 0.02;
  vec3 base = get_displacement_pos(p, dz);
  vec3 dpdx = get_displacement_pos(p + vec3(epsilon, 0.0, 0.0), displacement(p + vec3(epsilon, 0.0, 0.0))) - base;
  vec3 dpdy = get_displacement_pos(p + vec3(0.0, epsilon, 0.0), displacement(p + vec3(0.0, epsilon, 0.0))) - base;
  return normalize(cross(dpdx, dpdy));
}

void main() {
  vUv = uv;
  vPos = position;
  float dz = displacement(position);
  vec3 displacedPosition = get_displacement_pos(position, dz);
  vWaveNoise = dz;
  vNormal = get_displacement_normal(position, dz);
  gl_Position = projectionMatrix * modelViewMatrix * vec4(displacedPosition, 1.0);
}
`;

/**
 * 1:1 Extracted Fragment Shader from https://www.infinitefield.xyz/
 * - Opening stage: Translucent additive silk ribbons floating mid-screen in luminous Beehive Gold-Yellow
 * - Scroll stage: Unbroken, tear-free glowing yellow-on-black 6-sided hexagon beehive field
 */
const WAVE_FRAGMENT_SHADER = `
precision highp float;

uniform float u_time;
uniform float u_grid_scale;
uniform float u_wave_to_plane;
uniform float u_hex_radius_grow;
uniform float u_hex_to_white;
uniform float u_wave_colored;
uniform float u_wave_opacity;
uniform vec2 u_pointer;

varying float vWaveNoise;
varying vec3 vPos;
varying vec2 vUv;
varying vec3 vNormal;

float hexDist(vec2 p) {
  p = abs(p);
  float c = dot(p, normalize(vec2(1.0, 1.7320508)));
  return max(c, p.x);
}

vec4 hexCoords(vec2 uv) {
  vec2 r = vec2(1.0, 1.7320508);
  vec2 h = r * 0.5;
  vec2 a = mod(uv, r) - h;
  vec2 b = mod(uv - h, r) - h;
  vec2 gv = dot(a, a) < dot(b, b) ? a : b;
  vec2 id = uv - gv;
  return vec4(gv.x, gv.y, id.x, id.y);
}

float fastFieldEnergy(vec2 id) {
  float t = u_time * 0.55;
  float n1 = sin(id.x * 0.22 - t) * cos(id.y * 0.24 + t * 0.6);
  float n2 = sin((id.x * 0.14 + id.y * 0.18) + t * 0.85);
  float n3 = cos((id.x * 0.09 - id.y * 0.15) - t * 0.45);
  return clamp(0.5 + 0.26 * n1 + 0.16 * n2 + 0.12 * n3, 0.0, 1.0);
}

vec3 get_wave_color(vec3 norm) {
  vec3 c = 0.5 + 0.5 * norm;
  c = vec3(c.r, min(0.84 * c.r, 0.68 * c.g + 0.12 * c.r), 0.04);
  c = normalize(c);
  return c;
}

void main() {
  float scale = u_grid_scale;
  vec2 worldPos = vPos.xy;
  vec4 hc = hexCoords(worldPos * scale);
  vec2 gv = hc.xy;
  vec2 cellCenter = hc.zw / scale;
  float hd = hexDist(gv);

  float cNoise = fastFieldEnergy(cellCenter);
  float pointerDist = length((vUv - u_pointer) * vec2(1.65, 1.0));
  float pointerBoost = exp(-pointerDist * pointerDist * 14.0) * 0.28;
  float energy = clamp(cNoise + pointerBoost, 0.0, 1.0);

  vec3 hiveYellow = vec3(0.961, 0.773, 0.094);
  vec3 hiveWarm = vec3(1.0, 0.89, 0.40);

  vec3 wave_color = get_wave_color(vNormal);

  float baseRadius = mix(0.14, 0.34, pow(energy, 1.15));
  float grownRadius = mix(baseRadius, 0.48, pow(u_hex_radius_grow, 1.1 + 0.5 * (1.0 - energy)));
  float edgeAA = max(0.016, 0.004 * scale);
  float hexFill = 1.0 - smoothstep(grownRadius - edgeAA, grownRadius + edgeAA, hd);

  float hexWall = smoothstep(0.435, 0.46, hd) * (1.0 - smoothstep(0.478, 0.50, hd));
  float wallGlow = mix(0.08, 0.24, u_hex_radius_grow) * (0.3 + 0.7 * energy);

  vec3 cellHue = mix(hiveYellow * 0.18, mix(hiveYellow, hiveWarm, smoothstep(0.45, 0.90, energy)), smoothstep(0.08, 0.82, energy));
  vec3 hexField = cellHue * hexFill + hiveYellow * hexWall * wallGlow;

  float whiteReveal = smoothstep(
    clamp(1.0 - u_hex_to_white * 1.35, 0.0, 1.0),
    clamp(1.24 - u_hex_to_white * 1.35, 0.06, 1.0),
    energy * 0.75 + 0.25
  );
  vec3 brightStage = mix(hexField, vec3(1.0), clamp(hexFill * whiteReveal + smoothstep(0.68, 1.0, u_hex_to_white), 0.0, 1.0));
  vec3 planeHexColor = mix(hexField, brightStage, smoothstep(0.02, 0.98, u_hex_to_white));

  vec3 color = mix(wave_color, planeHexColor, u_wave_to_plane);

  float opacity_stripe = fract(0.2 * u_time + 0.12 * vPos.y - 0.04 * sin(0.8 * vPos.x));
  opacity_stripe = smoothstep(0.0, 0.5, opacity_stripe) * (1.0 - smoothstep(0.5, 1.0, opacity_stripe));
  opacity_stripe += (1.0 + vWaveNoise) * (1.0 - u_wave_colored);
  float opacity_stripe_addon = (1.0 + vWaveNoise) * pow(opacity_stripe, 50.0);
  opacity_stripe_addon += 0.3 * opacity_stripe;
  float wave_alpha = 0.1 + u_wave_colored * opacity_stripe_addon;
  wave_alpha = 12.0 * pow(wave_alpha, 1.0 + u_wave_colored);
  wave_alpha *= smoothstep(0.3 + 0.2 * u_wave_colored, 0.32 + 0.2 * u_wave_colored, vUv.y);
  wave_alpha = clamp(wave_alpha, 0.0, 1.0);

  float final_alpha = mix(wave_alpha, 1.0, smoothstep(0.06, 0.38, u_wave_to_plane));
  final_alpha *= u_wave_opacity;

  gl_FragColor = vec4(color, clamp(final_alpha, 0.0, 1.0));
}
`;

function clamp01(v: number): number {
  return Math.max(0, Math.min(1, v));
}

function segment(p: number, start: number, end: number): number {
  if (end <= start) return p >= end ? 1 : 0;
  return clamp01((p - start) / (end - start));
}

function easeInOutCubic(t: number): number {
  return t < 0.5 ? 4 * t * t * t : 1 - Math.pow(-2 * t + 2, 3) / 2;
}

function easeOutCubic(t: number): number {
  return 1 - Math.pow(1 - t, 3);
}

function easeInOutSine(t: number): number {
  return -(Math.cos(Math.PI * t) - 1) / 2;
}

export function InfiniteHiveIntro({
  onSurfaceChange,
  onScrollStartChange,
  onScrollDownClick,
}: InfiniteHiveIntroProps) {
  const wrapperRef = useRef<HTMLDivElement | null>(null);
  const canvasMountRef = useRef<HTMLDivElement | null>(null);
  const vectorCanvasRef = useRef<HTMLCanvasElement | null>(null);
  const bottomBarRef = useRef<HTMLDivElement | null>(null);
  const scrollPromptRef = useRef<HTMLButtonElement | null>(null);

  const surfaceCbRef = useRef(onSurfaceChange);
  const scrollStartCbRef = useRef(onScrollStartChange);
  surfaceCbRef.current = onSurfaceChange;
  scrollStartCbRef.current = onScrollStartChange;

  useEffect(() => {
    const wrapper = wrapperRef.current;
    const mount = canvasMountRef.current;
    const vectorCanvas = vectorCanvasRef.current;
    if (!wrapper || !mount || !vectorCanvas) return;

    const vctx = vectorCanvas.getContext('2d', { alpha: true });
    if (!vctx) return;

    // Pre-compile exact Overused Grotesk SemiBold Bezier vector paths once
    const fullWordmarkPath = new Path2D(BEEHIVE_WORDMARK_VECTOR.path);
    const isolatedEPath = new Path2D(BEEHIVE_WORDMARK_VECTOR.ePath);

    const isSoftwareGl = (() => {
      try {
        const probe = document.createElement('canvas');
        const gl = probe.getContext('webgl2') || probe.getContext('webgl');
        if (!gl) return true;
        const ext = gl.getExtension('WEBGL_debug_renderer_info');
        const param = ext ? ext.UNMASKED_RENDERER_WEBGL : gl.RENDERER;
        const gpu = String(gl.getParameter(param));
        gl.getExtension('WEBGL_lose_context')?.loseContext();
        return /SwiftShader|llvmpipe|softpipe|Software|Basic Render/i.test(gpu);
      } catch {
        return true;
      }
    })();

    const renderer = new THREE.WebGLRenderer({
      antialias: !isSoftwareGl,
      alpha: false,
      powerPreference: 'high-performance',
    });
    renderer.outputColorSpace = THREE.SRGBColorSpace;
    renderer.setPixelRatio(isSoftwareGl ? 1 : Math.min(window.devicePixelRatio, 2));
    renderer.setSize(window.innerWidth, window.innerHeight);
    renderer.domElement.style.display = 'block';
    renderer.domElement.style.width = '100%';
    renderer.domElement.style.height = '100%';
    mount.innerHTML = '';
    mount.appendChild(renderer.domElement);

    const scene = new THREE.Scene();
    scene.background = new THREE.Color(0x141414);

    const camera = new THREE.PerspectiveCamera(
      45,
      window.innerWidth / window.innerHeight,
      0.01,
      100
    );
    camera.position.set(0, 0, 5);

    const segX = isSoftwareGl ? 110 : 180;
    const segY = isSoftwareGl ? 64 : 104;
    const waveGeo = new THREE.PlaneGeometry(70, 40, segX, segY);

    const uniforms = {
      u_time: { value: 0 },
      u_wave_colored: { value: 1 },
      u_waves_deform: { value: 1 },
      u_wave_slowed: { value: 1 },
      u_grid_scale: { value: 2.5 },
      u_wave_to_plane: { value: 0 },
      u_hex_radius_grow: { value: 0 },
      u_hex_to_white: { value: 0 },
      u_wave_opacity: { value: 1 },
      u_pointer: { value: new THREE.Vector2(0.5, 0.5) },
    };

    const waveMat = new THREE.RawShaderMaterial({
      transparent: true,
      blending: THREE.AdditiveBlending,
      depthWrite: false,
      depthTest: true,
      side: THREE.DoubleSide,
      uniforms,
      vertexShader: WAVE_VERTEX_SHADER,
      fragmentShader: WAVE_FRAGMENT_SHADER,
    });

    const wavesMesh = new THREE.Mesh(waveGeo, waveMat);
    wavesMesh.rotation.x = -0.5 * Math.PI;
    scene.add(wavesMesh);

    const pointerTarget = new THREE.Vector2(0.5, 0.5);

    let vw = window.innerWidth;
    let vh = window.innerHeight;
    let vDpr = Math.min(window.devicePixelRatio || 1, 2);

    const syncVectorCanvasSize = () => {
      vw = window.innerWidth;
      vh = window.innerHeight;
      vDpr = Math.min(window.devicePixelRatio || 1, 2);
      vectorCanvas.width = Math.max(1, Math.round(vw * vDpr));
      vectorCanvas.height = Math.max(1, Math.round(vh * vDpr));
      vectorCanvas.style.width = `${vw}px`;
      vectorCanvas.style.height = `${vh}px`;
    };

    const updateSize = () => {
      const w = window.innerWidth;
      const h = window.innerHeight;
      camera.aspect = w / h;
      camera.updateProjectionMatrix();
      renderer.setSize(w, h);
      syncVectorCanvasSize();
    };
    updateSize();

    const onPointerMove = (e: PointerEvent) => {
      pointerTarget.set(
        e.clientX / Math.max(1, window.innerWidth),
        1 - e.clientY / Math.max(1, window.innerHeight)
      );
    };

    window.addEventListener('resize', updateSize);
    window.addEventListener('pointermove', onPointerMove, { passive: true });

    let disposed = false;
    let frameId = 0;
    let lastNow = performance.now();
    let smoothedP = 0;
    let lastSurface: 'dark' | 'white' | 'past-intro' = 'dark';
    let lastStarted = false;
    let lastVectorDrawnP = -1;

    /**
     * Native infinite-resolution Bezier vector wordmark renderer.
     * Re-tessellates exact Overused Grotesk SemiBold paths directly at native Retina DPI
     * on every frame — zero blur, zero CSS transform layer clipping, mathematically locked
     * onto the solid interior ink of the "e" in "Beehive".
     */
    const drawVectorWordmark = (p: number) => {
      const stageFadeIn = easeInOutCubic(segment(p, 0.64, 0.72));
      if (stageFadeIn <= 0.002) {
        if (vectorCanvas.style.visibility !== 'hidden') {
          vectorCanvas.style.visibility = 'hidden';
          vectorCanvas.style.opacity = '0';
        }
        return;
      }

      if (vectorCanvas.style.visibility !== 'visible') {
        vectorCanvas.style.visibility = 'visible';
      }
      vectorCanvas.style.opacity = stageFadeIn.toFixed(4);

      // Avoid redundant redraws when scroll progress has completely settled
      if (Math.abs(p - lastVectorDrawnP) < 0.00001) return;
      lastVectorDrawnP = p;

      const {
        width: wmW,
        centerX,
        centerY,
        eTargetX,
        eTargetY,
        eSolidRadius,
        neighborClearDist,
      } = BEEHIVE_WORDMARK_VECTOR;

      // Responsive wordmark sizing: generous desktop editorial width, clean mobile margins
      const targetWidth = Math.min(vw * (vw < 640 ? 0.88 : 0.78), 1180);
      const baseScale = targetWidth / wmW;

      // Smooth readable reveal (0.68 -> 0.76), brief clean hold (0.76 -> 0.795),
      // then silky exponential dolly straight into the solid black stroke of "e" (0.795 -> 0.985)
      const wordAlpha = easeInOutCubic(segment(p, 0.68, 0.755));
      const introSettle = THREE.MathUtils.lerp(0.94, 1.0, easeOutCubic(segment(p, 0.68, 0.765)));

      const zoomT = segment(p, 0.795, 0.985);
      const halfDiag = Math.hypot(vw * 0.5, vh * 0.5);
      // Exact zoom factor so the solid interior disk of "e" fully covers every corner of the viewport
      const zoomToCover = (halfDiag * 1.24) / Math.max(0.001, eSolidRadius * baseScale);
      const zoomMax = Math.max(95, zoomToCover);

      // Exponential camera dolly gives constant, silky-smooth perceived forward velocity
      const zoomFactor = zoomT > 0 ? Math.pow(zoomMax, easeInOutSine(zoomT)) : 1;
      const totalScale = baseScale * introSettle * zoomFactor;

      // Smoothly glide camera center from geometric center of "Beehive Bureau" to exact "e" ink center
      const focusBlend = easeOutCubic(clamp01(zoomT / 0.4));
      const focusX = THREE.MathUtils.lerp(centerX, eTargetX, focusBlend);
      const focusY = THREE.MathUtils.lerp(centerY, eTargetY, focusBlend);

      vctx.save();
      vctx.setTransform(vDpr, 0, 0, vDpr, 0, 0);

      // Once the solid interior circle of "e" covers the entire viewport diagonal,
      // fill pure #141414 directly for zero-overdraw, zero-precision-artifact black handoff.
      const solidInkScreenRadius = eSolidRadius * totalScale;
      if (focusBlend > 0.98 && solidInkScreenRadius > halfDiag + 8) {
        vctx.fillStyle = '#141414';
        vctx.fillRect(0, 0, vw, vh);
        vctx.restore();
        return;
      }

      // Crisp pure white background
      vctx.fillStyle = '#ffffff';
      vctx.fillRect(0, 0, vw, vh);

      if (wordAlpha > 0.002) {
        vctx.globalAlpha = wordAlpha;
        vctx.fillStyle = '#141414';

        // Transform world vector space directly into native screen pixels
        vctx.translate(vw * 0.5, vh * 0.5);
        vctx.scale(totalScale, totalScale);
        vctx.translate(-focusX, -focusY);

        // Once neighboring letters ("v", "B") are completely outside the viewport,
        // switch seamlessly to the isolated "e" glyph path so Skia coordinates stay small & razor-sharp.
        const useIsolatedE =
          focusBlend > 0.99 && neighborClearDist * totalScale > vw * 0.58;
        vctx.fill(useIsolatedE ? isolatedEPath : fullWordmarkPath, 'evenodd');
      }

      vctx.restore();
    };

    const applyProgress = (p: number) => {
      const tiltT = easeInOutCubic(segment(p, 0.0, 0.25));
      const posZT = easeInOutCubic(segment(p, 0.0, 0.21));
      const yLiftT = easeInOutCubic(segment(p, 0.15, 0.27));

      wavesMesh.rotation.x = -0.5 * Math.PI * (1 - tiltT);
      wavesMesh.position.y = -2.0 * posZT + 2.0 * yLiftT;
      wavesMesh.position.z = -9.0 * posZT;

      uniforms.u_wave_slowed.value = 1 - segment(p, 0.0, 0.2);
      uniforms.u_wave_to_plane.value = easeInOutCubic(segment(p, 0.1, 0.27));
      uniforms.u_waves_deform.value = 1 - easeInOutCubic(segment(p, 0.14, 0.28));
      uniforms.u_wave_colored.value = 1 - segment(p, 0.12, 0.34);

      const zoomGridT = easeInOutCubic(segment(p, 0.43, 0.7));
      uniforms.u_grid_scale.value = THREE.MathUtils.lerp(2.5, 1.05, zoomGridT);
      uniforms.u_hex_radius_grow.value = easeInOutCubic(segment(p, 0.44, 0.66));
      uniforms.u_hex_to_white.value = easeInOutCubic(segment(p, 0.52, 0.69));
      uniforms.u_wave_opacity.value = 1 - segment(p, 0.71, 0.76);

      drawVectorWordmark(p);

      if (bottomBarRef.current) {
        const barFade = 1 - segment(p, 0.5, 0.64);
        bottomBarRef.current.style.opacity = barFade.toFixed(4);
        bottomBarRef.current.style.visibility = barFade > 0.004 ? 'visible' : 'hidden';
      }

      if (scrollPromptRef.current) {
        const promptFade = 1 - segment(p, 0.01, 0.08);
        scrollPromptRef.current.style.opacity = promptFade.toFixed(4);
        scrollPromptRef.current.style.visibility = promptFade > 0.004 ? 'visible' : 'hidden';
      }
    };

    const afterDraw = (cb: () => void) => {
      const gl = renderer.getContext() as WebGL2RenderingContext;
      if (gl && typeof gl.fenceSync === 'function') {
        const sync = gl.fenceSync(gl.SYNC_GPU_COMMANDS_COMPLETE, 0);
        gl.flush();
        const poll = () => {
          if (disposed) return;
          const state = sync && gl.getSyncParameter(sync, gl.SYNC_STATUS);
          if (state === gl.UNSIGNALED) {
            frameId = window.setTimeout(poll, 5);
          } else {
            if (sync) gl.deleteSync(sync);
            frameId = window.setTimeout(cb, 40);
          }
        };
        frameId = window.setTimeout(poll, 5);
      } else {
        frameId = window.setTimeout(cb, 40);
      }
    };

    const tick = () => {
      if (disposed) return;

      const now = performance.now();
      const dt = Math.min(0.05, Math.max(0.001, (now - lastNow) / 1000));
      lastNow = now;

      const rect = wrapper.getBoundingClientRect();
      const scrollable = Math.max(1, wrapper.offsetHeight - window.innerHeight);
      const rawP = clamp01(-rect.top / scrollable);
      const isVisible = rect.bottom > -80;

      const nextStarted = rawP > 0.015;
      if (nextStarted !== lastStarted) {
        lastStarted = nextStarted;
        scrollStartCbRef.current(nextStarted);
      }

      // Switch header ink cleanly to dark during the white wordmark hold,
      // and back to light as the black "e" fills the viewport top edge.
      const nextSurface: 'dark' | 'white' | 'past-intro' =
        rawP >= 0.96 ? 'past-intro' : smoothedP > 0.64 && smoothedP < 0.925 ? 'white' : 'dark';
      if (nextSurface !== lastSurface) {
        lastSurface = nextSurface;
        surfaceCbRef.current(nextSurface);
      }

      let renderedWebGl = false;
      if (isVisible) {
        smoothedP = THREE.MathUtils.damp(smoothedP, rawP, 7.5, dt);
        if (Math.abs(smoothedP - rawP) < 0.00015) {
          smoothedP = rawP;
        }
        uniforms.u_time.value += dt * 0.55;
        uniforms.u_pointer.value.x = THREE.MathUtils.damp(
          uniforms.u_pointer.value.x,
          pointerTarget.x,
          5,
          dt
        );
        uniforms.u_pointer.value.y = THREE.MathUtils.damp(
          uniforms.u_pointer.value.y,
          pointerTarget.y,
          5,
          dt
        );

        applyProgress(smoothedP);

        if (smoothedP < 0.76) {
          renderer.render(scene, camera);
          renderedWebGl = true;
        }
      }

      if (isSoftwareGl && renderedWebGl) {
        afterDraw(tick);
      } else {
        frameId = window.requestAnimationFrame(tick);
      }
    };

    if (!isSoftwareGl) {
      renderer.compile(scene, camera);
    }
    tick();

    return () => {
      disposed = true;
      window.cancelAnimationFrame(frameId);
      window.clearTimeout(frameId);
      window.removeEventListener('resize', updateSize);
      window.removeEventListener('pointermove', onPointerMove);
      waveGeo.dispose();
      waveMat.dispose();
      renderer.dispose();
    };
  }, []);

  return (
    <section
      id="top"
      ref={wrapperRef}
      aria-label="Beehive Bureau opening silk wave and hexagon transition"
      className="relative w-full bg-[#141414]"
      style={{ height: '5800px' }}
    >
      <div className="sticky top-0 h-screen w-full overflow-hidden">
        {/* Layer 1: Three.js translucent yellow silk wave -> glowing hexagon hive field */}
        <div
          ref={canvasMountRef}
          aria-hidden="true"
          className="absolute inset-0 h-full w-full pointer-events-none"
        />

        {/* Layer 2: Infinite-resolution HiDPI vector canvas for "Beehive Bureau" -> black "e" dolly */}
        <canvas
          ref={vectorCanvasRef}
          aria-hidden="true"
          className="pointer-events-none absolute inset-0 z-20 block h-full w-full"
          style={{ opacity: 0, visibility: 'hidden' }}
        />

        {/* Accessible screen-reader title for the opening wordmark */}
        <h1 className="sr-only">Beehive Bureau</h1>

        {/* Opening bottom bar with animated downward arrow */}
        <div
          ref={bottomBarRef}
          className="pointer-events-none absolute bottom-0 left-0 z-30 w-full"
          style={{ padding: 'var(--gutter)' }}
        >
          <div className="mx-auto flex w-full max-w-[1720px] items-end justify-between gap-4 text-[15px] sm:text-[18px] font-medium tracking-[-0.02em] text-white">
            <span className="whitespace-nowrap shrink-0">One microVM per bee</span>

            <button
              ref={scrollPromptRef}
              type="button"
              onClick={onScrollDownClick}
              className="pointer-events-auto inline-flex flex-col items-center gap-1.5 font-mono text-xs uppercase tracking-[0.14em] text-white hover:text-[#F5C518] transition-colors cursor-pointer"
            >
              <span>Scroll to start</span>
              <svg
                width="18"
                height="18"
                viewBox="0 0 18 18"
                fill="none"
                stroke="currentColor"
                strokeWidth="2"
                strokeLinecap="round"
                strokeLinejoin="round"
                aria-hidden="true"
                className="scroll-arrow-bob text-[#F5C518]"
              >
                <path d="M9 3v11M4.5 9.5L9 14l4.5-4.5" />
              </svg>
            </button>

            <span className="whitespace-nowrap shrink-0">One gateway out</span>
          </div>
        </div>
      </div>
    </section>
  );
}
