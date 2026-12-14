import { useEffect, useRef, useState } from 'react';
import Lenis from 'lenis';
import { InfiniteHiveIntro } from './components/InfiniteHiveIntro';
import { MiscSections } from './components/MiscSections';
import { MiscFooter } from './components/MiscFooter';
import { DossierDrawer } from './components/DossierDrawer';

type IntroSurface = 'dark' | 'white' | 'past-intro';

// Bureau Live (`make personal` or `make live`). Override with VITE_DASHBOARD_URL.
const DASHBOARD_URL = import.meta.env.VITE_DASHBOARD_URL || 'http://127.0.0.1:8800/';

const NAV_LINKS = [
  { href: '#approach', label: 'Approach' },
  { href: '#process', label: 'Process' },
  { href: '#work', label: 'Showcase' },
  { href: '#pricing', label: 'Plans' },
] as const;

export function App() {
  const lenisRef = useRef<Lenis | null>(null);
  const [introSurface, setIntroSurface] = useState<IntroSurface>('dark');
  const [sectionTone, setSectionTone] = useState<'dark' | 'light'>('dark');
  const [scrollStarted, setScrollStarted] = useState(false);
  const [inFooter, setInFooter] = useState(false);
  const [dashboardOpen, setDashboardOpen] = useState(false);

  // Silky, controlled Lenis smooth scroll (slower wheel speed + weighted glide)
  useEffect(() => {
    const prefersReduced =
      typeof window !== 'undefined' &&
      window.matchMedia('(prefers-reduced-motion: reduce)').matches;
    if (prefersReduced) return;

    const lenis = new Lenis({
      lerp: 0.06,
      wheelMultiplier: 0.55,
      touchMultiplier: 0.9,
      smoothWheel: true,
      infinite: false,
    });
    lenisRef.current = lenis;
    window.miscLenis = lenis;

    let rafId = 0;
    const raf = (time: number) => {
      lenis.raf(time);
      rafId = window.requestAnimationFrame(raf);
    };
    rafId = window.requestAnimationFrame(raf);

    return () => {
      window.cancelAnimationFrame(rafId);
      lenis.destroy();
      lenisRef.current = null;
      delete window.miscLenis;
    };
  }, []);

  // Track surface under header and hide top nav cleanly once scrolled into the footer
  useEffect(() => {
    const updateTone = () => {
      const footer = document.querySelector<HTMLElement>('.site-footer');
      if (footer) {
        const fr = footer.getBoundingClientRect();
        const nearBottom =
          window.innerHeight + window.scrollY >= document.documentElement.scrollHeight - 160;
        setInFooter(fr.top <= window.innerHeight * 0.32 || nearBottom);
      } else {
        setInFooter(false);
      }

      const probeY = 44;
      const surfaces = Array.from(document.querySelectorAll<HTMLElement>('[data-surface]'));
      for (const el of surfaces) {
        const r = el.getBoundingClientRect();
        if (r.top <= probeY && r.bottom > probeY) {
          const surface = el.getAttribute('data-surface');
          setSectionTone(surface === 'light' || surface === 'paper' ? 'light' : 'dark');
          return;
        }
      }
      setSectionTone('dark');
    };

    updateTone();
    window.addEventListener('scroll', updateTone, { passive: true });
    window.addEventListener('resize', updateTone);
    return () => {
      window.removeEventListener('scroll', updateTone);
      window.removeEventListener('resize', updateTone);
    };
  }, []);

  // Pause Lenis while Dashboard modal is open
  useEffect(() => {
    if (dashboardOpen) lenisRef.current?.stop();
    else lenisRef.current?.start();

    if (!dashboardOpen) return;
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === 'Escape') setDashboardOpen(false);
    };
    window.addEventListener('keydown', onKeyDown);
    return () => window.removeEventListener('keydown', onKeyDown);
  }, [dashboardOpen]);

  // Smooth Lenis anchor navigation for internal #links
  useEffect(() => {
    const onDocClick = (e: MouseEvent) => {
      const target = e.target as HTMLElement | null;
      const anchor = target?.closest<HTMLAnchorElement>('a[href^="#"]');
      if (!anchor) return;
      const hash = anchor.getAttribute('href');
      if (!hash || hash === '#') return;
      const el = document.querySelector<HTMLElement>(hash);
      if (!el) return;

      e.preventDefault();
      if (lenisRef.current) {
        lenisRef.current.scrollTo(el, { offset: 0, duration: 1.5 });
      } else {
        el.scrollIntoView({ behavior: 'smooth' });
      }
    };

    document.addEventListener('click', onDocClick);
    return () => document.removeEventListener('click', onDocClick);
  }, []);

  const scrollToStart = () => {
    const startY = Math.round(window.innerHeight * 1.15);
    if (lenisRef.current) lenisRef.current.scrollTo(startY, { duration: 1.5 });
    else window.scrollTo({ top: startY, behavior: 'smooth' });
  };

  const isLightBehindHeader =
    introSurface === 'white' || (introSurface === 'past-intro' && sectionTone === 'light');
  const isScrolled = scrollStarted || introSurface !== 'dark';

  return (
    <div className="relative min-h-screen w-full bg-[#141414]">
      {/* Seamless Full-Width Top Bar: transparent at 0% hero, crisp frosted surface-matched bar on scroll (no pill boxes!) */}
      <header
        aria-hidden={inFooter || undefined}
        className={`site-header ${
          isLightBehindHeader ? 'site-header--light' : 'site-header--dark'
        } ${isScrolled ? 'site-header--scrolled' : ''} ${
          inFooter ? 'site-header--hidden' : ''
        }`}
      >
        <a href="#top" aria-label="Beehive Bureau home" className="brand-lockup">
          <img
            src={isLightBehindHeader ? '/logos/beehive-logo.png' : '/logos/beehive-logo-darkbg.png'}
            alt=""
            width={32}
            height={32}
            aria-hidden="true"
            className="h-8 w-8 shrink-0 object-contain"
          />
          <span className="brand-lockup__title whitespace-nowrap">Beehive Bureau</span>
        </a>

        <nav aria-label="Primary navigation" className="header-nav">
          {NAV_LINKS.map((item) => (
            <a
              key={item.href}
              href={item.href}
              className="header-link hidden md:inline-flex"
            >
              {item.label}
            </a>
          ))}
          <a href={DASHBOARD_URL} className="header-dashboard cursor-pointer">
            <span>Dashboard</span>
            <svg
              width="15"
              height="15"
              viewBox="0 0 16 16"
              fill="none"
              stroke="currentColor"
              strokeWidth="1.8"
              strokeLinecap="round"
              strokeLinejoin="round"
              aria-hidden="true"
            >
              <path d="M3 8h10M9 4l4 4-4 4" />
            </svg>
          </a>
        </nav>
      </header>

      {/* Part 1: 1:1 Infinite Field Translucent Yellow Silk Wave -> Hexagon Field -> Zoom into "e" */}
      <InfiniteHiveIntro
        onSurfaceChange={setIntroSurface}
        onScrollStartChange={setScrollStarted}
        onScrollDownClick={scrollToStart}
      />

      {/* Part 2: Bento + Stack Logos + 1:1 miscstudio Pixel ProcessDial + 3D Pixel-Dissolve Orbit + Plans */}
      <MiscSections onOpenDossier={() => setDashboardOpen(true)} />

      {/* Part 3: Editorial Footer + 1:1 miscstudio Interactive Pixel-Matrix BEEHIVE Wordmark */}
      <MiscFooter onOpenDossier={() => setDashboardOpen(true)} />

      {/* Interactive Beehive Bureau Dashboard & Spend Cap Simulator */}
      <DossierDrawer open={dashboardOpen} onClose={() => setDashboardOpen(false)} />
    </div>
  );
}

export default App;
