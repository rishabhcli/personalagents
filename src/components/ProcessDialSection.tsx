import { useEffect, useRef } from 'react';
import { PROCESS_STEPS, type ProcessIconKey } from '../data/beehiveSiteData';

declare global {
  interface Window {
    miscLenis?: {
      scrollTo: (
        target: number | string | HTMLElement,
        options?: {
          duration?: number;
          easing?: (t: number) => number;
          immediate?: boolean;
          force?: boolean;
          offset?: number;
          onComplete?: () => void;
        }
      ) => void;
    };
  }
}

/**
 * 1:1 miscstudio.nl pixel-dot artwork sampler for all 5 Beehive Bureau steps:
 * 01 iMessage bubble, 02 stacked smol VMs, 03 approval shield, 04 locked browser vault, 05 verification seal
 */
function drawStepArtwork(ctx: CanvasRenderingContext2D, key: ProcessIconKey, size: number) {
  ctx.save();
  ctx.scale(size / 24, size / 24);
  ctx.strokeStyle = '#ffffff';
  ctx.fillStyle = '#ffffff';
  ctx.lineCap = 'round';
  ctx.lineJoin = 'round';

  if (key === 'imessage') {
    ctx.lineWidth = 1.05;
    ctx.beginPath();
    ctx.roundRect(3.2, 4.5, 17.6, 12.2, 5.2);
    ctx.stroke();
    ctx.beginPath();
    ctx.moveTo(7.4, 16.6);
    ctx.lineTo(4.6, 20.2);
    ctx.lineTo(10.6, 16.6);
    ctx.stroke();
    ctx.lineWidth = 0.85;
    ctx.beginPath();
    ctx.moveTo(7.2, 9.2);
    ctx.lineTo(16.6, 9.2);
    ctx.moveTo(7.2, 12.2);
    ctx.lineTo(13.4, 12.2);
    ctx.stroke();
  } else if (key === 'smolvm') {
    ctx.lineWidth = 0.9;
    ctx.beginPath();
    ctx.roundRect(4.0, 3.2, 16.0, 4.4, 1.1);
    ctx.stroke();
    ctx.beginPath();
    ctx.arc(6.4, 5.4, 0.55, 0, Math.PI * 2);
    ctx.arc(8.4, 5.4, 0.55, 0, Math.PI * 2);
    ctx.fill();
    ctx.beginPath();
    ctx.moveTo(11.5, 5.4);
    ctx.lineTo(17.8, 5.4);
    ctx.stroke();

    ctx.lineWidth = 1.05;
    ctx.beginPath();
    ctx.roundRect(3.2, 9.2, 17.6, 6.2, 1.3);
    ctx.stroke();
    ctx.font = '700 4.3px "Overused Grotesk", sans-serif';
    ctx.textAlign = 'center';
    ctx.textBaseline = 'middle';
    ctx.fillText('VM', 12, 12.5);

    ctx.lineWidth = 0.9;
    ctx.beginPath();
    ctx.roundRect(4.0, 17.0, 16.0, 4.4, 1.1);
    ctx.stroke();
    ctx.beginPath();
    ctx.arc(6.4, 19.2, 0.55, 0, Math.PI * 2);
    ctx.arc(8.4, 19.2, 0.55, 0, Math.PI * 2);
    ctx.fill();
    ctx.beginPath();
    ctx.moveTo(11.5, 19.2);
    ctx.lineTo(17.8, 19.2);
    ctx.stroke();
  } else if (key === 'approve') {
    ctx.lineWidth = 1.05;
    ctx.beginPath();
    ctx.moveTo(12, 2.8);
    ctx.lineTo(19.5, 6.2);
    ctx.lineTo(19.5, 11.8);
    ctx.bezierCurveTo(19.5, 16.7, 16.3, 19.9, 12, 21.3);
    ctx.bezierCurveTo(7.7, 19.9, 4.5, 16.7, 4.5, 11.8);
    ctx.lineTo(4.5, 6.2);
    ctx.closePath();
    ctx.stroke();

    ctx.lineWidth = 1.2;
    ctx.beginPath();
    ctx.moveTo(8.4, 12.2);
    ctx.lineTo(10.9, 14.7);
    ctx.lineTo(15.8, 9.6);
    ctx.stroke();
  } else if (key === 'execute') {
    ctx.lineWidth = 1.0;
    ctx.beginPath();
    ctx.roundRect(3.2, 4.2, 17.6, 15.6, 2.2);
    ctx.stroke();
    ctx.beginPath();
    ctx.moveTo(3.2, 8.2);
    ctx.lineTo(20.8, 8.2);
    ctx.stroke();
    ctx.beginPath();
    ctx.arc(5.8, 6.2, 0.55, 0, Math.PI * 2);
    ctx.arc(7.8, 6.2, 0.55, 0, Math.PI * 2);
    ctx.arc(9.8, 6.2, 0.55, 0, Math.PI * 2);
    ctx.fill();
    ctx.lineWidth = 1.0;
    ctx.beginPath();
    ctx.roundRect(8.8, 13.0, 6.4, 4.6, 1.0);
    ctx.stroke();
    ctx.beginPath();
    ctx.arc(12, 13.0, 2.0, Math.PI, 0);
    ctx.stroke();
  } else {
    ctx.lineWidth = 1.0;
    ctx.beginPath();
    ctx.arc(12, 12, 8.6, 0, Math.PI * 2);
    ctx.stroke();

    ctx.lineWidth = 0.7;
    ctx.beginPath();
    ctx.arc(12, 12, 6.2, 0, Math.PI * 2);
    ctx.stroke();

    ctx.lineWidth = 1.3;
    ctx.beginPath();
    ctx.moveTo(8.6, 12.3);
    ctx.lineTo(11.0, 14.7);
    ctx.lineTo(15.8, 9.5);
    ctx.stroke();

    ctx.lineWidth = 0.9;
    ctx.beginPath();
    ctx.moveTo(12, 1.6);
    ctx.lineTo(12, 3.0);
    ctx.moveTo(12, 21.0);
    ctx.lineTo(12, 22.4);
    ctx.moveTo(1.6, 12);
    ctx.lineTo(3.0, 12);
    ctx.moveTo(21.0, 12);
    ctx.lineTo(22.4, 12);
    ctx.stroke();
  }

  ctx.restore();
}

/**
 * 1:1 Port of miscstudio.nl's process-dial.js:
 * Interactive 2px-on-4px pixel-matrix icon morphing synced to the circular step dial.
 */
export function ProcessDialSection() {
  const sectionRef = useRef<HTMLElement | null>(null);
  const stageRef = useRef<HTMLDivElement | null>(null);
  const dialRef = useRef<HTMLDivElement | null>(null);
  const wheelRef = useRef<HTMLDivElement | null>(null);
  const indexRef = useRef<HTMLElement | null>(null);
  const canvasRef = useRef<HTMLCanvasElement | null>(null);

  useEffect(() => {
    const section = sectionRef.current;
    const stage = stageRef.current;
    const dialEl = dialRef.current;
    const wheel = wheelRef.current;
    const indexEl = indexRef.current;
    const canvas = canvasRef.current;
    if (!section || !stage || !canvas) return;

    const steps = Array.from(section.querySelectorAll<HTMLLIElement>('.pdial__step'));
    const nums = Array.from(section.querySelectorAll<HTMLSpanElement>('.pdial__num'));
    const LAST = steps.length - 1;
    if (LAST < 1) return;

    const reduced = window.matchMedia('(prefers-reduced-motion: reduce)').matches;
    const clamp = (v: number, a: number, b: number) => Math.min(b, Math.max(a, v));
    const pad = (n: number) => String(n).padStart(2, '0');

    let stepAngle = 28;
    let dialDir = 1;
    const readDial = () => {
      if (!dialEl) return;
      const cs = getComputedStyle(dialEl);
      stepAngle = parseFloat(cs.getPropertyValue('--step-angle')) || 28;
      dialDir = parseFloat(cs.getPropertyValue('--dial-dir')) || 1;
    };

    const SPREAD = 62;
    const MAX_BLUR = 12;
    const GAP = 4;
    const DOT = 2;
    const REACH = 175;
    const PUSH = 6500;
    const SPRING = 0.05;
    const FRICTION = 0.9;

    const ctx = canvas.getContext('2d');
    let W = 0;
    let H = 0;
    let fieldSize = 0;
    let COUNT = 0;
    let sets: Float32Array[] = [];
    let px = new Float32Array(0);
    let py = new Float32Array(0);
    let vx = new Float32Array(0);
    let vy = new Float32Array(0);
    let burst = new Float32Array(0);
    let dotColor = '#F5C518';
    const pointer = { x: -9999, y: -9999 };

    const sample = (key: ProcessIconKey, size: number): [number, number][] => {
      if (size < 40) return [];
      const off = document.createElement('canvas');
      off.width = off.height = size;
      const o = off.getContext('2d', { willReadFrequently: true });
      if (!o) return [];
      drawStepArtwork(o, key, size);
      const data = o.getImageData(0, 0, size, size).data;
      const pts: [number, number][] = [];
      for (let y = 0; y < size; y += GAP) {
        for (let x = 0; x < size; x += GAP) {
          if (data[(y * size + x) * 4 + 3] > 110) pts.push([x, y]);
        }
      }
      for (let i = pts.length - 1; i > 0; i--) {
        const j = Math.floor(Math.random() * (i + 1));
        [pts[i], pts[j]] = [pts[j], pts[i]];
      }
      return pts;
    };

    const build = () => {
      if (!ctx) return;
      const rect = canvas.getBoundingClientRect();
      if (!rect.width || !rect.height) return;
      const dpr = Math.min(window.devicePixelRatio || 1, 2);
      W = rect.width;
      H = rect.height;
      canvas.width = Math.round(W * dpr);
      canvas.height = Math.round(H * dpr);
      ctx.setTransform(dpr, 0, 0, dpr, 0, 0);

      const wide = window.innerWidth >= 1024;
      fieldSize = Math.round(wide ? Math.min(W * 0.84, H * 0.76) : Math.min(W * 0.88, H * 0.88));
      const ox = wide ? W - fieldSize - W * 0.05 : (W - fieldSize) / 2;
      const oy = wide ? (H - fieldSize) * 0.56 : (H - fieldSize) / 2;

      const raw = PROCESS_STEPS.map((s) => sample(s.iconKey, fieldSize));
      COUNT = Math.max(1, ...raw.map((p) => p.length));
      sets = raw.map((pts) => {
        const out = new Float32Array(COUNT * 2);
        const n = pts.length || 1;
        for (let i = 0; i < COUNT; i++) {
          const pt = pts[i % n] || [fieldSize / 2, fieldSize / 2];
          out[i * 2] = pt[0] + ox;
          out[i * 2 + 1] = pt[1] + oy;
        }
        return out;
      });
      px = new Float32Array(COUNT);
      py = new Float32Array(COUNT);
      vx = new Float32Array(COUNT);
      vy = new Float32Array(COUNT);
      burst = new Float32Array(COUNT * 2);
      for (let i = 0; i < COUNT; i++) {
        const a = Math.random() * Math.PI * 2;
        const r = 0.35 + Math.random() * 0.65;
        burst[i * 2] = Math.cos(a) * r;
        burst[i * 2 + 1] = Math.sin(a) * r;
      }
      const c = getComputedStyle(canvas).getPropertyValue('--dot-color').trim();
      if (c) dotColor = c;
    };

    const stepParticles = (fVal: number) => {
      if (!ctx || !sets.length) return;
      const i0 = clamp(Math.floor(fVal), 0, LAST);
      const i1 = Math.min(i0 + 1, LAST);
      const raw = clamp(fVal - i0, 0, 1);
      const t = raw * raw * (3 - 2 * raw);
      const a = sets[i0];
      const b = sets[i1];
      const spread = Math.sin(Math.PI * t) * fieldSize * 0.32;

      ctx.clearRect(0, 0, W, H);
      ctx.fillStyle = dotColor;
      ctx.beginPath();
      for (let i = 0; i < COUNT; i++) {
        const hx = a[i * 2] + (b[i * 2] - a[i * 2]) * t + burst[i * 2] * spread;
        const hy = a[i * 2 + 1] + (b[i * 2 + 1] - a[i * 2 + 1]) * t + burst[i * 2 + 1] * spread;
        if (!reduced) {
          const dx = hx + px[i] - pointer.x;
          const dy = hy + py[i] - pointer.y;
          const d2 = dx * dx + dy * dy;
          if (d2 < REACH * REACH) {
            const force = PUSH / Math.max(d2, 400);
            const d = Math.sqrt(d2) || 1;
            vx[i] += (dx / d) * force;
            vy[i] += (dy / d) * force;
          }
          vx[i] = (vx[i] - px[i] * SPRING) * FRICTION;
          vy[i] = (vy[i] - py[i] * SPRING) * FRICTION;
          px[i] += vx[i];
          py[i] += vy[i];
        }
        ctx.rect(hx + px[i], hy + py[i], DOT, DOT);
      }
      ctx.fill();
    };

    const progress = () => {
      const r = section.getBoundingClientRect();
      const total = r.height - window.innerHeight;
      return total > 0 ? clamp(-r.top / total, 0, 1) : 0;
    };

    let f = 0;
    let active = -1;
    const layout = () => {
      steps.forEach((s, i) => {
        const d = i - f;
        const dist = Math.min(Math.abs(d), 1);
        s.style.transform = `translateY(calc(-50% + ${(d * SPREAD).toFixed(3)}svh))`;
        const soft = Math.max(0, dist - 0.18) / 0.82;
        s.style.filter = soft > 0.005 ? `blur(${(soft * MAX_BLUR).toFixed(2)}px)` : 'none';
        s.style.opacity = (1 - dist * 0.97).toFixed(3);
        s.style.visibility = Math.abs(d) > 1.4 ? 'hidden' : '';
      });
      if (wheel) wheel.style.transform = `rotate(${(-dialDir * f * stepAngle).toFixed(3)}deg)`;
      const now = clamp(Math.round(f), 0, LAST);
      if (now !== active) {
        active = now;
        nums.forEach((n, i) => n.classList.toggle('is-active', i === now));
        steps.forEach((s, i) => s.classList.toggle('is-active', i === now));
        if (indexEl) indexEl.textContent = pad(now + 1);
      }
    };

    let visible = false;
    let running = false;
    let built = false;
    let rafId = 0;

    const firstBuild = () => {
      if (built) return;
      built = true;
      readDial();
      build();
      f = progress() * LAST;
      layout();
      stepParticles(f);
    };

    const frame = () => {
      if (!running) return;
      f = progress() * LAST;
      layout();
      stepParticles(f);
      if (!visible) {
        running = false;
        return;
      }
      rafId = window.requestAnimationFrame(frame);
    };

    const wake = () => {
      if (running || !visible) return;
      firstBuild();
      running = true;
      rafId = window.requestAnimationFrame(frame);
    };

    const onPointerMove = (e: PointerEvent) => {
      const r = canvas.getBoundingClientRect();
      pointer.x = e.clientX - r.left;
      pointer.y = e.clientY - r.top;
    };
    const onPointerLeave = () => {
      pointer.x = -9999;
      pointer.y = -9999;
    };
    stage.addEventListener('pointermove', onPointerMove, { passive: true });
    stage.addEventListener('pointerleave', onPointerLeave);

    readDial();
    f = progress() * LAST;
    layout();

    const io = new IntersectionObserver((entries) => {
      visible = entries[0]?.isIntersecting ?? false;
      if (visible) wake();
    });
    io.observe(section);

    const nearIo = new IntersectionObserver(
      (entries) => {
        if (!entries[0]?.isIntersecting) return;
        nearIo.disconnect();
        firstBuild();
      },
      { rootMargin: '100% 0px' }
    );
    nearIo.observe(section);

    const SNAP_IDLE = 420;
    const SNAP_RANGE = 0.28;
    const SNAP_TIME = 1.15;
    let snapTimer = 0;
    let snapping = false;
    const easeOut = (t: number) => 1 - Math.pow(1 - t, 4);

    const snap = () => {
      const r = section.getBoundingClientRect();
      const total = r.height - window.innerHeight;
      if (r.top > 0 || -r.top > total) return;
      const p = -r.top / total;
      const stepPos = p * LAST;
      const off = Math.round(stepPos) - stepPos;
      if (Math.abs(off) < 0.01 || Math.abs(off) > SNAP_RANGE) return;
      const top = window.scrollY + (off / LAST) * total;
      snapping = true;
      const done = () => {
        snapping = false;
      };
      if (window.miscLenis) {
        window.miscLenis.scrollTo(top, { duration: SNAP_TIME, easing: easeOut, onComplete: done });
      } else {
        window.scrollTo({ top, behavior: reduced ? 'auto' : 'smooth' });
        window.setTimeout(done, SNAP_TIME * 1000);
      }
    };

    const onScroll = () => {
      if (snapping) return;
      window.clearTimeout(snapTimer);
      snapTimer = window.setTimeout(snap, SNAP_IDLE);
    };
    const cancelSnap = () => {
      snapping = false;
    };

    window.addEventListener('scroll', onScroll, { passive: true });
    window.addEventListener('wheel', cancelSnap, { passive: true });
    window.addEventListener('touchstart', cancelSnap, { passive: true });

    let resizeTimer = 0;
    const onResize = () => {
      window.clearTimeout(resizeTimer);
      resizeTimer = window.setTimeout(() => {
        if (!built) return;
        readDial();
        build();
        wake();
      }, 150);
    };
    window.addEventListener('resize', onResize);

    return () => {
      running = false;
      window.cancelAnimationFrame(rafId);
      window.clearTimeout(snapTimer);
      window.clearTimeout(resizeTimer);
      io.disconnect();
      nearIo.disconnect();
      stage.removeEventListener('pointermove', onPointerMove);
      stage.removeEventListener('pointerleave', onPointerLeave);
      window.removeEventListener('scroll', onScroll);
      window.removeEventListener('wheel', cancelSnap);
      window.removeEventListener('touchstart', cancelSnap);
      window.removeEventListener('resize', onResize);
    };
  }, []);

  return (
    <section
      id="process"
      ref={sectionRef}
      data-surface="void"
      aria-labelledby="process-title"
      className="pdial is-dial"
    >
      <div ref={stageRef} className="pdial__stage">
        <div className="shell pdial__top">
          <span className="eyebrow">How it works</span>
          <h2 id="process-title" className="pdial__heading">
            From a text to a finished receipt.
          </h2>
          <span className="counter pdial__counter">
            <b ref={indexRef}>01</b> / 05
          </span>
        </div>

        <div ref={dialRef} className="pdial__dial" aria-hidden="true">
          <div className="pdial__ring" />
          <div ref={wheelRef} className="pdial__wheel">
            {PROCESS_STEPS.map((step, i) => (
              <span
                key={step.num}
                className={`pdial__num ${i === 0 ? 'is-active' : ''}`}
                style={{ ['--i' as string]: i }}
              >
                <span>
                  <i />
                  {step.num}
                </span>
              </span>
            ))}
          </div>
        </div>

        <canvas ref={canvasRef} className="pdial__particles" aria-hidden="true" />

        <ol className="pdial__steps">
          {PROCESS_STEPS.map((step, i) => (
            <li key={step.num} className={`pdial__step ${i === 0 ? 'is-active' : ''}`}>
              <span className="pdial__label">{step.label}</span>
              <h3 className="t-display">{step.title}</h3>
              <p>{step.description}</p>
              <div className="pdial__tags">
                {step.tags.map((tag, idx) => (
                  <span key={tag}>
                    {idx > 0 ? '/ ' : ''}
                    {tag}
                  </span>
                ))}
              </div>
            </li>
          ))}
        </ol>
      </div>
    </section>
  );
}
