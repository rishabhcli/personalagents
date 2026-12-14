import { useEffect, useRef } from 'react';

interface MiscFooterProps {
  onOpenDossier: () => void;
}

function ArrowSvg() {
  return (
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
  );
}

/**
 * 1:1 Port of miscstudio.nl's interactive 2px-on-4px pixel-matrix footer wordmark ("BEEHIVE BUREAU")
 * Assembles smoothly when scrolled into view and ripples away from the pointer with spring physics.
 */
export function MiscFooter({ onOpenDossier }: MiscFooterProps) {
  const markRef = useRef<HTMLDivElement | null>(null);
  const canvasRef = useRef<HTMLCanvasElement | null>(null);

  useEffect(() => {
    const host = markRef.current;
    const canvas = canvasRef.current;
    if (!host || !canvas) return;
    const ctx = canvas.getContext('2d');
    if (!ctx) return;

    const reduced = window.matchMedia('(prefers-reduced-motion: reduce)').matches;
    const GAP = 4;
    const DOT = 2;
    const REACH = 175;
    const PUSH = 6500;
    const SPRING = 0.024;
    const FRICTION = 0.92;
    const FORM_MS = 1400;
    const STAGGER_MS = 550;

    let n = 0;
    let hx = new Float32Array(0);
    let hy = new Float32Array(0);
    let sx = new Float32Array(0);
    let sy = new Float32Array(0);
    let ox = new Float32Array(0);
    let oy = new Float32Array(0);
    let vx = new Float32Array(0);
    let vy = new Float32Array(0);
    let dl = new Float32Array(0);
    let isAccent = new Uint8Array(0);

    let width = 0;
    let height = 0;
    let visible = false;
    let running = false;
    let formAt = -1;
    let rafId = 0;
    const pointer = { x: -9999, y: -9999 };

    const build = () => {
      const rect = host.getBoundingClientRect();
      width = Math.max(320, Math.round(rect.width));
      height = Math.max(104, Math.round(rect.height));
      const dpr = Math.min(window.devicePixelRatio || 1, 2);
      canvas.width = Math.round(width * dpr);
      canvas.height = Math.round(height * dpr);
      ctx.setTransform(dpr, 0, 0, dpr, 0, 0);

      const off = document.createElement('canvas');
      off.width = width;
      off.height = height;
      const octx = off.getContext('2d', { willReadFrequently: true });
      if (!octx) return;

      // Crisp full-width "BEEHIVE" pixel-matrix wordmark matching miscstudio.nl proportion
      const fontSize = Math.min(height * 0.92, width * 0.215);
      octx.clearRect(0, 0, width, height);
      octx.fillStyle = '#111111';
      octx.textAlign = 'center';
      octx.textBaseline = 'middle';
      octx.font = `600 ${fontSize}px "Overused Grotesk", -apple-system, sans-serif`;
      octx.fillText('BEEHIVE', width / 2, height * 0.54);

      const data = octx.getImageData(0, 0, width, height).data;
      const step = width < 640 ? 5 : GAP;
      const pts: [number, number][] = [];
      for (let y = 2; y < height - 2; y += step) {
        for (let x = 2; x < width - 2; x += step) {
          if (data[(y * width + x) * 4 + 3] > 110) pts.push([x, y]);
        }
      }

      n = pts.length;
      hx = new Float32Array(n);
      hy = new Float32Array(n);
      sx = new Float32Array(n);
      sy = new Float32Array(n);
      ox = new Float32Array(n);
      oy = new Float32Array(n);
      vx = new Float32Array(n);
      vy = new Float32Array(n);
      dl = new Float32Array(n);
      isAccent = new Uint8Array(n);

      for (let i = 0; i < n; i++) {
        const [x, y] = pts[i];
        hx[i] = x;
        hy[i] = y;
        const a = Math.random() * Math.PI * 2;
        const dist = 40 + Math.random() * Math.min(width * 0.18, 160);
        sx[i] = x + Math.cos(a) * dist;
        sy[i] = y + Math.sin(a) * dist;
        dl[i] = (x / width) * STAGGER_MS * 0.7 + Math.random() * STAGGER_MS * 0.3;
        isAccent[i] = (Math.floor(x / step) + Math.floor(y / step)) % 4 === 0 ? 1 : 0;
      }
    };

    const draw = (now: number) => {
      if (!running) return;
      ctx.clearRect(0, 0, width, height);

      if (formAt < 0) formAt = now;
      const elapsed = reduced ? FORM_MS + STAGGER_MS : now - formAt;
      let moving = false;

      ctx.fillStyle = '#141414';
      ctx.beginPath();
      for (let i = 0; i < n; i++) {
        const tRaw = Math.min(1, Math.max(0, (elapsed - dl[i]) / FORM_MS));
        const ease = 1 - Math.pow(1 - tRaw, 4);
        if (tRaw < 1) moving = true;

        const baseX = sx[i] + (hx[i] - sx[i]) * ease;
        const baseY = sy[i] + (hy[i] - sy[i]) * ease;

        if (!reduced) {
          const dx = baseX + ox[i] - pointer.x;
          const dy = baseY + oy[i] - pointer.y;
          const d2 = dx * dx + dy * dy;
          if (d2 < REACH * REACH) {
            const force = PUSH / Math.max(d2, 420);
            const d = Math.sqrt(d2) || 1;
            vx[i] += (dx / d) * force;
            vy[i] += (dy / d) * force;
            moving = true;
          }
          vx[i] = (vx[i] - ox[i] * SPRING) * FRICTION;
          vy[i] = (vy[i] - oy[i] * SPRING) * FRICTION;
          ox[i] += vx[i];
          oy[i] += vy[i];
          if (
            Math.abs(ox[i]) > 0.05 ||
            Math.abs(oy[i]) > 0.05 ||
            Math.abs(vx[i]) > 0.05 ||
            Math.abs(vy[i]) > 0.05
          ) {
            moving = true;
          }
        }

        if (!isAccent[i]) {
          ctx.rect(baseX + ox[i], baseY + oy[i], DOT, DOT);
        }
      }
      ctx.fill();

      ctx.fillStyle = '#D9A700';
      ctx.beginPath();
      for (let i = 0; i < n; i++) {
        if (!isAccent[i]) continue;
        const tRaw = Math.min(1, Math.max(0, (elapsed - dl[i]) / FORM_MS));
        const ease = 1 - Math.pow(1 - tRaw, 4);
        const baseX = sx[i] + (hx[i] - sx[i]) * ease;
        const baseY = sy[i] + (hy[i] - sy[i]) * ease;
        ctx.rect(baseX + ox[i], baseY + oy[i], DOT + 0.4, DOT + 0.4);
      }
      ctx.fill();

      if (!visible || !moving) {
        running = false;
        return;
      }
      rafId = window.requestAnimationFrame(draw);
    };

    const wake = () => {
      if (running || !visible) return;
      running = true;
      rafId = window.requestAnimationFrame(draw);
    };

    build();
    if (document.fonts && document.fonts.ready) {
      document.fonts.ready.then(() => {
        build();
        if (visible) wake();
      });
    }

    const io = new IntersectionObserver(
      (entries) => {
        visible = entries[0]?.isIntersecting ?? false;
        if (visible) wake();
      },
      { threshold: 0.05 }
    );
    io.observe(host);

    const onMove = (e: PointerEvent) => {
      const r = canvas.getBoundingClientRect();
      pointer.x = e.clientX - r.left;
      pointer.y = e.clientY - r.top;
      wake();
    };
    const onLeave = () => {
      pointer.x = -9999;
      pointer.y = -9999;
    };
    let resizeTimer = 0;
    const onResize = () => {
      window.clearTimeout(resizeTimer);
      resizeTimer = window.setTimeout(() => {
        build();
        wake();
      }, 150);
    };

    host.addEventListener('pointermove', onMove, { passive: true });
    host.addEventListener('pointerleave', onLeave);
    window.addEventListener('resize', onResize);

    return () => {
      running = false;
      window.cancelAnimationFrame(rafId);
      window.clearTimeout(resizeTimer);
      io.disconnect();
      host.removeEventListener('pointermove', onMove);
      host.removeEventListener('pointerleave', onLeave);
      window.removeEventListener('resize', onResize);
    };
  }, []);

  return (
    <footer className="site-footer" data-surface="paper">
      <div className="shell">
        <div className="footer__close">
          <p className="t-display lines" data-reveal>
            <span>
              <span>This is where the page ends.</span>
            </span>
            <span>
              <span className="soft">Your hive starts here.</span>
            </span>
          </p>
          <div className="btn-pair">
            <button type="button" className="btn" data-variant="primary" onClick={onOpenDossier}>
              <span className="btn__copy">
                <span className="btn__label">Open Dashboard</span>
                <span className="btn__caption">Inspect guardrails and live simulator</span>
              </span>
              <span className="btn__reveal" aria-hidden="true">
                <span className="btn__copy">
                  <span className="btn__label">Open Dashboard</span>
                  <span className="btn__caption">Inspect guardrails and live simulator</span>
                </span>
              </span>
              <span className="btn__arrow" aria-hidden="true">
                <ArrowSvg />
              </span>
            </button>

            <a className="btn" data-variant="secondary" href="#process">
              <span className="btn__copy">
                <span className="btn__label">See how it works</span>
              </span>
              <span className="btn__reveal" aria-hidden="true">
                <span className="btn__copy">
                  <span className="btn__label">See how it works</span>
                </span>
              </span>
              <span className="btn__arrow" aria-hidden="true">
                <ArrowSvg />
              </span>
            </a>
          </div>
        </div>

        <div className="footer__grid">
          <div className="footer__brand">
            <a
              href="#top"
              className="inline-flex w-fit items-center gap-2.5 text-2xl font-semibold tracking-[-0.04em] text-[#111111]"
            >
              <img
                src="/logos/beehive-logo.png"
                alt=""
                width={30}
                height={30}
                aria-hidden="true"
                className="h-[30px] w-[30px] shrink-0 object-contain"
              />
              <span>Beehive Bureau</span>
            </a>
            <p>Every worker runs in its own isolated microVM behind one controlled gateway.</p>
          </div>

          <nav className="footer__col" aria-label="Explore">
            <h2 className="footer__heading">Explore</h2>
            <a href="#approach">
              <span className="mr-2 font-mono text-xs opacity-60">01</span>Approach
            </a>
            <a href="#process">
              <span className="mr-2 font-mono text-xs opacity-60">02</span>How it works
            </a>
            <a href="#work">
              <span className="mr-2 font-mono text-xs opacity-60">03</span>Showcase
            </a>
            <a href="#pricing">
              <span className="mr-2 font-mono text-xs opacity-60">04</span>Plans
            </a>
          </nav>

          <nav className="footer__col" aria-label="Stack">
            <h2 className="footer__heading">Stack</h2>
            <a href="#approach">smol machines</a>
            <a href="#process">SQLite Broker</a>
            <a href="#work">Notte Browsers</a>
            <a href="#approach">Host Gateway</a>
          </nav>

          <nav className="footer__col" aria-label="Controls">
            <h2 className="footer__heading">Controls</h2>
            <button type="button" onClick={onOpenDossier}>
              Dashboard
            </button>
            <a href="#process">Photon iMessage</a>
            <a href="#process">Primitive Inbox</a>
            <a href="#top">Back to top</a>
          </nav>
        </div>

        <div className="footer__bottom">
          <span>© 2026 Beehive Bureau. All rights reserved.</span>
          <span>Built on isolated microVMs with strict spend limits.</span>
        </div>
      </div>

      {/* 1:1 miscstudio.nl interactive 2px-on-4px pixel-matrix BEEHIVE wordmark */}
      <div ref={markRef} className="footer__mark" aria-hidden="true">
        <canvas ref={canvasRef} className="footer__particles" />
      </div>
    </footer>
  );
}
