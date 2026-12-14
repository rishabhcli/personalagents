import { useEffect, useRef, useState } from 'react';
import * as THREE from 'three';
import { ORBIT_CASES, type OrbitCase } from '../data/beehiveSiteData';

interface WorkOrbitSectionProps {
  onOpenDossier: () => void;
}

const RADIUS = 6;
const CAMERA_Z = 19;
const CARD_W = 5.6;
const CARD_H = CARD_W / 1.6;
const STEP = 1.2;
const TILT = 0.2;
const LEAN_BACK = 0.1;
const TIP_BACK = 2;
const LEAN_SPEED = 0.02;
const FADE_FROM = 1.15;
const FADE_TO = 1.62;
const SEG_X = 64;

const ORBIT_VERT = `
uniform float uAlong;
uniform float uSpan;
varying vec2 vUv;
varying float vEdge;
void main() {
  vUv = uv;
  vEdge = abs(uAlong + (uv.x - 0.5) * uSpan);
  gl_Position = projectionMatrix * modelViewMatrix * vec4(position, 1.0);
}
`;

// Exact 1:1 miscstudio.nl 2px-on-4px pixel-dissolve fragment shader in Beehive Yellow
const ORBIT_FRAG = `
precision highp float;
uniform sampler2D uTex;
uniform float uAspect;
uniform float uRadius;
uniform float uReady;
uniform vec2 uFade;
uniform float uCell;
uniform vec3 uDot;
varying vec2 vUv;
varying float vEdge;

float roundedBox(vec2 p, vec2 b, float r) {
  vec2 q = abs(p) - b + r;
  return length(max(q, 0.0)) + min(max(q.x, q.y), 0.0) - r;
}

float hash(vec2 c) {
  return fract(sin(dot(c, vec2(12.9898, 78.233))) * 43758.5453);
}

void main() {
  vec2 p = (vUv - 0.5) * vec2(uAspect, 1.0);
  float d = roundedBox(p, vec2(uAspect, 1.0) * 0.5, uRadius);
  float aa = fwidth(d);
  float mask = 1.0 - smoothstep(-aa, aa, d);
  vec4 tex = texture2D(uTex, vUv);

  float cover = (1.0 - smoothstep(uFade.x, uFade.y, vEdge)) * uReady;
  vec2 cell = floor(gl_FragCoord.xy / uCell);
  vec2 f = fract(gl_FragCoord.xy / uCell) - 0.5;
  float v = cover * 1.5 - hash(cell) * 0.45;
  float side = v >= 1.0 ? 1.0 : (v > 0.0 ? mix(0.5, 1.0, v) : 0.0);
  float inDot = side > 0.0 ? step(max(abs(f.x), abs(f.y)), side * 0.5) : 0.0;
  vec3 col = v >= 1.0 ? tex.rgb : uDot;

  gl_FragColor = vec4(col, mask * inDot);
  #include <colorspace_fragment>

  float rim = 1.0 - smoothstep(0.0, 0.012, -d);
  gl_FragColor.rgb = mix(gl_FragColor.rgb, gl_FragColor.rgb * 0.9, rim * 0.45);
  if (gl_FragColor.a < 0.002) discard;
}
`;

function createCurvedScreenGeometry(): THREE.BufferGeometry {
  const span = CARD_W / RADIUS;
  const g = new THREE.BufferGeometry();
  const pos: number[] = [];
  const uv: number[] = [];
  const idx: number[] = [];
  for (let i = 0; i <= SEG_X; i++) {
    const u = i / SEG_X;
    const a = (u - 0.5) * span;
    const x = RADIUS * Math.sin(a);
    const z = RADIUS * Math.cos(a) - RADIUS;
    pos.push(x, -CARD_H / 2, z, x, CARD_H / 2, z);
    uv.push(u, 0, u, 1);
  }
  for (let i = 0; i < SEG_X; i++) {
    const a = i * 2;
    idx.push(a, a + 1, a + 2, a + 1, a + 3, a + 2);
  }
  g.setAttribute('position', new THREE.Float32BufferAttribute(pos, 3));
  g.setAttribute('uv', new THREE.Float32BufferAttribute(uv, 2));
  g.setIndex(idx);
  return g;
}

function buildSlotCardTexture(): THREE.CanvasTexture {
  const c = document.createElement('canvas');
  c.width = 1600;
  c.height = 1000;
  const ctx = c.getContext('2d')!;

  ctx.fillStyle = '#ffffff';
  ctx.fillRect(0, 0, c.width, c.height);

  ctx.setLineDash([18, 14]);
  ctx.lineWidth = 4;
  ctx.strokeStyle = '#141414';
  ctx.strokeRect(48, 48, c.width - 96, c.height - 96);
  ctx.setLineDash([]);

  ctx.fillStyle = '#F5C518';
  ctx.beginPath();
  ctx.arc(c.width / 2, 350, 72, 0, Math.PI * 2);
  ctx.fill();

  ctx.strokeStyle = '#111111';
  ctx.lineWidth = 10;
  ctx.lineCap = 'round';
  ctx.beginPath();
  ctx.moveTo(c.width / 2 - 28, 350);
  ctx.lineTo(c.width / 2 + 28, 350);
  ctx.moveTo(c.width / 2, 322);
  ctx.lineTo(c.width / 2, 378);
  ctx.stroke();

  ctx.textAlign = 'center';
  ctx.font = '500 92px "Overused Grotesk", -apple-system, sans-serif';
  ctx.fillStyle = '#111111';
  ctx.fillText('Your next chore.', c.width / 2, 595);
  ctx.fillStyle = '#686868';
  ctx.fillText('Runs inside the sandbox.', c.width / 2, 704);

  const tex = new THREE.CanvasTexture(c);
  tex.colorSpace = THREE.SRGBColorSpace;
  return tex;
}

function buildFallbackTexture(item: OrbitCase): THREE.CanvasTexture {
  const c = document.createElement('canvas');
  c.width = 640;
  c.height = 400;
  const ctx = c.getContext('2d')!;
  ctx.fillStyle = '#141414';
  ctx.fillRect(0, 0, c.width, c.height);
  ctx.fillStyle = '#F5C518';
  ctx.font = '600 26px "Overused Grotesk", sans-serif';
  ctx.fillText(item.index, 40, 64);
  const tex = new THREE.CanvasTexture(c);
  tex.colorSpace = THREE.SRGBColorSpace;
  return tex;
}

export function WorkOrbitSection({ onOpenDossier }: WorkOrbitSectionProps) {
  const sectionRef = useRef<HTMLElement | null>(null);
  const stageRef = useRef<HTMLDivElement | null>(null);
  const canvasRef = useRef<HTMLCanvasElement | null>(null);
  const cursorRef = useRef<HTMLSpanElement | null>(null);
  const stepFnRef = useRef<(dir: number) => void>(() => {});
  const onOpenDossierRef = useRef(onOpenDossier);
  onOpenDossierRef.current = onOpenDossier;

  const [activeIndex, setActiveIndex] = useState(0);
  const [isEmpty, setIsEmpty] = useState(false);

  useEffect(() => {
    const section = sectionRef.current;
    const stage = stageRef.current;
    const canvas = canvasRef.current;
    const cursor = cursorRef.current;
    if (!section || !stage || !canvas) return;

    const reduced = window.matchMedia('(prefers-reduced-motion: reduce)').matches;
    if (reduced) return;

    let renderer: THREE.WebGLRenderer;
    try {
      renderer = new THREE.WebGLRenderer({
        canvas,
        antialias: true,
        alpha: true,
        powerPreference: 'high-performance',
      });
    } catch {
      return;
    }

    const dpr = Math.min(window.devicePixelRatio || 1, 2);
    renderer.setPixelRatio(dpr);
    renderer.outputColorSpace = THREE.SRGBColorSpace;

    const scene = new THREE.Scene();
    const camera = new THREE.PerspectiveCamera(32, 1, 0.1, 100);
    camera.position.set(0, 0, CAMERA_Z);

    const bottle = new THREE.Group();
    bottle.rotation.order = 'ZXY';
    bottle.rotation.z = -TILT;
    bottle.rotation.x = LEAN_BACK;
    scene.add(bottle);
    bottle.updateMatrixWorld();

    let lean = 0;
    const yAxis = new THREE.Vector3(0, 1, 0);
    const qUpright = new THREE.Quaternion();
    const qTipped = new THREE.Quaternion();
    const qForward = new THREE.Quaternion().setFromEuler(
      new THREE.Euler(LEAN_BACK, 0, TILT, 'ZXY')
    );
    const qBack = new THREE.Quaternion().setFromEuler(
      new THREE.Euler(LEAN_BACK, 0, -TILT * TIP_BACK, 'ZXY')
    );

    const geometry = createCurvedScreenGeometry();
    const maxAniso = renderer.capabilities.getMaxAnisotropy();
    const loader = new THREE.TextureLoader();
    const textures: THREE.Texture[] = [];
    let alive = true;

    const meshes = ORBIT_CASES.map((item, i) => {
      const initialTex = item.isSlot ? buildSlotCardTexture() : buildFallbackTexture(item);
      initialTex.anisotropy = maxAniso;
      textures.push(initialTex);

      const mat = new THREE.ShaderMaterial({
        vertexShader: ORBIT_VERT,
        fragmentShader: ORBIT_FRAG,
        transparent: true,
        side: THREE.DoubleSide,
        depthWrite: false,
        uniforms: {
          uTex: { value: initialTex },
          uAspect: { value: CARD_W / CARD_H },
          uRadius: { value: 0.048 },
          uReady: { value: 1 },
          uFade: { value: new THREE.Vector2(FADE_FROM, FADE_TO) },
          uAlong: { value: 0 },
          uSpan: { value: CARD_W / RADIUS },
          uCell: { value: 4 * dpr },
          uDot: { value: new THREE.Color('#F5C518') },
        },
      });

      if (item.image && !item.isSlot) {
        loader.load(item.image, (loadedTex) => {
          if (!alive) {
            loadedTex.dispose();
            return;
          }
          loadedTex.colorSpace = THREE.SRGBColorSpace;
          loadedTex.anisotropy = maxAniso;
          loadedTex.minFilter = THREE.LinearMipmapLinearFilter;
          loadedTex.magFilter = THREE.LinearFilter;
          const prev = textures[i];
          textures[i] = loadedTex;
          mat.uniforms.uTex.value = loadedTex;
          prev?.dispose();
          wake();
        });
      }

      const mesh = new THREE.Mesh(geometry, mat);
      mesh.userData = { index: i, hover: 0, ready: 1 };
      scene.add(mesh);
      return mesh;
    });

    if (document.fonts && document.fonts.ready) {
      document.fonts.ready.then(() => {
        if (!alive) return;
        ORBIT_CASES.forEach((item, i) => {
          if (!item.isSlot) return;
          const fresh = buildSlotCardTexture();
          fresh.anisotropy = maxAniso;
          const old = textures[i];
          textures[i] = fresh;
          (meshes[i].material as THREE.ShaderMaterial).uniforms.uTex.value = fresh;
          old?.dispose();
        });
        wake();
      });
    }

    const span = (ORBIT_CASES.length - 1) * STEP;
    const lead = CARD_W / RADIUS / 2 + FADE_TO + 0.05;
    let scrollRot = -lead;
    let drag = 0;
    let dragTarget = 0;
    let rot = -lead;
    let current = -1;
    let lastEmpty = false;
    let running = false;
    let visible = false;
    let rafId = 0;
    const pointer = new THREE.Vector2(-9, -9);
    let hovered: THREE.Mesh | null = null;

    const readScroll = () => {
      const r = section.getBoundingClientRect();
      const total = r.height - window.innerHeight;
      const p = total > 0 ? Math.min(1, Math.max(0, -r.top / total)) : 0;
      scrollRot = -lead + p * (span + lead * 2);
    };

    const resize = () => {
      const w = stage.clientWidth;
      const h = stage.clientHeight;
      if (!w || !h) return;
      renderer.setSize(w, h, false);
      camera.aspect = w / h;
      camera.fov = camera.aspect < 1 ? 58 : 32;
      camera.updateProjectionMatrix();
      wake();
    };

    const nearest = (angle: number) =>
      Math.min(ORBIT_CASES.length - 1, Math.max(0, Math.round(angle / STEP)));

    const raycaster = new THREE.Raycaster();
    const pick = (): THREE.Mesh | null => {
      if (pointer.x < -2) return null;
      raycaster.setFromCamera(pointer, camera);
      const hits = raycaster.intersectObjects(meshes, false);
      for (const h of hits) {
        const mesh = h.object as THREE.Mesh;
        const mat = mesh.material as THREE.ShaderMaterial;
        const u = mat.uniforms;
        const uvX = h.uv ? h.uv.x : 0.5;
        const a = Math.abs(u.uAlong.value + (uvX - 0.5) * u.uSpan.value);
        if (a < FADE_FROM) return mesh;
      }
      return null;
    };

    let dragging = false;
    let startX = 0;
    let lastX = 0;
    let moved = 0;
    let vel = 0;
    let lastT = 0;

    const frame = () => {
      if (!running) return;
      readScroll();
      drag += (dragTarget - drag) * 0.1;
      const goal = scrollRot + drag;
      const before = rot;
      rot += (goal - rot) * 0.11;

      const want = Math.max(-1, Math.min(1, (rot - before) / LEAN_SPEED));
      lean += (want - lean) * (Math.abs(want) > Math.abs(lean) ? 0.12 : 0.045);
      if (Math.abs(lean) < 0.0005 && want === 0) lean = 0;

      meshes.forEach((m, i) => {
        const along = i * STEP - rot;
        m.position
          .set(RADIUS * Math.sin(along), 0, RADIUS * Math.cos(along))
          .applyQuaternion(bottle.quaternion);
        qUpright.setFromAxisAngle(yAxis, along);
        qTipped.copy(lean < 0 ? qBack : qForward).multiply(qUpright);
        m.quaternion.copy(qUpright).slerp(qTipped, Math.abs(lean));

        const mat = m.material as THREE.ShaderMaterial;
        mat.uniforms.uAlong.value = along;
        m.renderOrder = Math.round(Math.cos(along) * 100);

        const isHover = m === hovered;
        m.userData.hover += ((isHover ? 1 : 0) - m.userData.hover) * 0.15;
        const s = 1 + m.userData.hover * 0.035;
        m.scale.set(s, s, s);
      });

      const nextIdx = nearest(rot);
      if (nextIdx !== current) {
        current = nextIdx;
        setActiveIndex(nextIdx);
        section.classList.remove('is-switch');
        void section.offsetWidth;
        section.classList.add('is-switch');
      }

      const emptyNow = Math.abs(rot - nextIdx * STEP) > STEP * 0.78;
      if (emptyNow !== lastEmpty) {
        lastEmpty = emptyNow;
        setIsEmpty(emptyNow);
      }

      hovered = dragging ? null : pick();
      stage.classList.toggle('is-pointing', !!hovered);
      if (cursor) cursor.classList.toggle('is-on', !!hovered);

      renderer.render(scene, camera);

      const settled =
        Math.abs(goal - rot) < 0.0005 &&
        Math.abs(dragTarget - drag) < 0.0005 &&
        Math.abs(lean) < 0.001 &&
        meshes.every((m) => Math.abs(m.userData.hover - (m === hovered ? 1 : 0)) < 0.005);

      if (settled || !visible) {
        running = false;
        return;
      }
      rafId = window.requestAnimationFrame(frame);
    };

    function wake() {
      if (running || !visible) return;
      running = true;
      rafId = window.requestAnimationFrame(frame);
    }

    const settleTo = (to: number) => {
      const r = section.getBoundingClientRect();
      const total = r.height - window.innerHeight;
      const into = -r.top;
      if (total <= 0 || into < -1 || into > total + 1) {
        dragTarget += to - (scrollRot + dragTarget);
        wake();
        return;
      }
      const p = Math.min(1, Math.max(0, (to + lead) / (span + lead * 2)));
      const y = window.scrollY + (p * total - into);
      const goalNow = scrollRot + drag;
      if (window.miscLenis) {
        window.miscLenis.scrollTo(y, { immediate: true, force: true });
      } else {
        window.scrollTo(0, y);
      }
      readScroll();
      drag = goalNow - scrollRot;
      dragTarget = 0;
      wake();
    };

    const step = (dir: number) => {
      const to = Math.min(
        ORBIT_CASES.length - 1,
        Math.max(0, nearest(scrollRot + dragTarget) + dir)
      );
      settleTo(to * STEP);
    };
    stepFnRef.current = step;

    const toNdc = (e: PointerEvent) => {
      const r = canvas.getBoundingClientRect();
      pointer.set(
        ((e.clientX - r.left) / r.width) * 2 - 1,
        -((e.clientY - r.top) / r.height) * 2 + 1
      );
      if (cursor) {
        cursor.style.transform = `translate(${e.clientX - r.left}px, ${e.clientY - r.top}px)`;
      }
    };

    const onDown = (e: PointerEvent) => {
      dragging = true;
      startX = lastX = e.clientX;
      moved = 0;
      vel = 0;
      lastT = performance.now();
      canvas.setPointerCapture(e.pointerId);
      stage.classList.add('is-dragging');
      wake();
    };

    const onMove = (e: PointerEvent) => {
      toNdc(e);
      if (dragging) {
        const dx = e.clientX - lastX;
        lastX = e.clientX;
        moved = Math.max(moved, Math.abs(e.clientX - startX));
        const k = (STEP * 1.5) / stage.clientWidth;
        dragTarget -= dx * k;
        const now = performance.now();
        vel = ((-dx * k) / Math.max(1, now - lastT)) * 16;
        lastT = now;
      }
      wake();
    };

    const onUp = (e: PointerEvent) => {
      if (!dragging) return;
      dragging = false;
      stage.classList.remove('is-dragging');
      try {
        canvas.releasePointerCapture(e.pointerId);
      } catch {
        // already released
      }
      if (moved < 6) {
        const hit = pick();
        if (hit) {
          onOpenDossierRef.current();
          return;
        }
      }
      if (performance.now() - lastT < 90) dragTarget += vel * 10;
      settleTo(nearest(scrollRot + dragTarget) * STEP);
      wake();
    };

    const onLeave = () => {
      pointer.set(-9, -9);
      wake();
    };

    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'ArrowRight') {
        e.preventDefault();
        step(1);
      } else if (e.key === 'ArrowLeft') {
        e.preventDefault();
        step(-1);
      }
    };

    const io = new IntersectionObserver(
      (entries) => {
        visible = entries[0]?.isIntersecting ?? false;
        if (visible) wake();
      },
      { rootMargin: '15% 0px' }
    );
    io.observe(stage);

    canvas.addEventListener('pointerdown', onDown);
    canvas.addEventListener('pointermove', onMove);
    canvas.addEventListener('pointerup', onUp);
    canvas.addEventListener('pointercancel', onUp);
    canvas.addEventListener('pointerleave', onLeave);
    stage.addEventListener('keydown', onKey);
    window.addEventListener('scroll', wake, { passive: true });
    window.addEventListener('resize', resize);

    resize();

    return () => {
      alive = false;
      running = false;
      window.cancelAnimationFrame(rafId);
      io.disconnect();
      canvas.removeEventListener('pointerdown', onDown);
      canvas.removeEventListener('pointermove', onMove);
      canvas.removeEventListener('pointerup', onUp);
      canvas.removeEventListener('pointercancel', onUp);
      canvas.removeEventListener('pointerleave', onLeave);
      stage.removeEventListener('keydown', onKey);
      window.removeEventListener('scroll', wake);
      window.removeEventListener('resize', resize);
      geometry.dispose();
      meshes.forEach((m) => (m.material as THREE.ShaderMaterial).dispose());
      textures.forEach((t) => t.dispose());
      renderer.dispose();
    };
  }, []);

  const currentCase = ORBIT_CASES[activeIndex] ?? ORBIT_CASES[0];

  return (
    <section
      id="work"
      ref={sectionRef}
      data-surface="light"
      aria-labelledby="work-title"
      className={`work-orbit is-orbit ${isEmpty ? 'is-empty' : ''}`}
    >
      <div ref={stageRef} tabIndex={-1} className="work-orbit__stage">
        <div className="shell work-orbit__top">
          <span className="eyebrow">Inside the hive</span>
          <span className="counter work-orbit__counter">
            <b>{currentCase.index}</b> / 0{ORBIT_CASES.length}
          </span>
        </div>

        <h2 id="work-title" className="work-orbit__title t-mega lines" data-reveal>
          <span>
            <span>Built for real work.</span>
          </span>
          <span>
            <span className="soft">
              <span className="gradient-text">Safe by design.</span>
            </span>
          </span>
        </h2>

        <canvas ref={canvasRef} className="work-orbit__canvas" aria-hidden="true" />

        <span ref={cursorRef} className="work-orbit__cursor" aria-hidden="true">
          <span>Open</span>
        </span>

        <div className="shell work-orbit__caption">
          <p className="work-orbit__now" aria-live="polite">
            <span className="work__title">{currentCase.title}</span>
            <span className="work__tag">{currentCase.tag}</span>
          </p>

          <div className="work-orbit__nav">
            <button
              type="button"
              onClick={() => stepFnRef.current(-1)}
              aria-label="Previous showcase item"
              className="work-orbit__arrow"
            >
              <svg
                viewBox="0 0 16 16"
                fill="none"
                stroke="currentColor"
                strokeWidth="1.6"
                strokeLinecap="round"
                strokeLinejoin="round"
                aria-hidden="true"
              >
                <path d="M13 8H3M7 4L3 8l4 4" />
              </svg>
            </button>
            <button
              type="button"
              onClick={() => stepFnRef.current(1)}
              aria-label="Next showcase item"
              className="work-orbit__arrow"
            >
              <svg
                viewBox="0 0 16 16"
                fill="none"
                stroke="currentColor"
                strokeWidth="1.6"
                strokeLinecap="round"
                strokeLinejoin="round"
                aria-hidden="true"
              >
                <path d="M3 8h10M9 4l4 4-4 4" />
              </svg>
            </button>
            <button
              type="button"
              onClick={onOpenDossier}
              className="btn btn--compact"
              data-variant="primary"
            >
              <span className="btn__copy">
                <span className="btn__label">
                  {currentCase.isSlot ? 'Try in Dashboard' : 'Open Dashboard'}
                </span>
              </span>
              <span className="btn__reveal" aria-hidden="true">
                <span className="btn__copy">
                  <span className="btn__label">
                    {currentCase.isSlot ? 'Try in Dashboard' : 'Open Dashboard'}
                  </span>
                </span>
              </span>
              <span className="btn__arrow" aria-hidden="true">
                <svg
                  viewBox="0 0 16 16"
                  fill="none"
                  stroke="currentColor"
                  strokeWidth="1.6"
                  strokeLinecap="round"
                  strokeLinejoin="round"
                >
                  <path d="M3 8h10M9 4l4 4-4 4" />
                </svg>
              </span>
            </button>
          </div>
        </div>
      </div>
    </section>
  );
}
