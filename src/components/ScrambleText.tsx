import { useEffect, useState } from 'react';

interface ScrambleTextProps {
  text: string;
  mode: 'intro' | 'loop';
  delayMs?: number;
  active?: boolean;
  className?: string;
}

const INTRO_GLYPHS = ['b', 'h', 'r', 'x', '0', '6', '8'];
const LOOP_GLYPHS = ['0', '1', '0', '1', '2', '5', '8'];

export function ScrambleText({
  text,
  mode,
  delayMs = 0,
  active = true,
  className = '',
}: ScrambleTextProps) {
  const [display, setDisplay] = useState<string>(mode === 'intro' ? '' : text);

  useEffect(() => {
    const prefersReduced =
      typeof window !== 'undefined' &&
      window.matchMedia('(prefers-reduced-motion: reduce)').matches;

    if (prefersReduced) {
      setDisplay(text);
      return;
    }

    if (mode === 'intro') {
      let frame = 0;
      let timerId: number | undefined;
      let intervalId: number | undefined;

      timerId = window.setTimeout(() => {
        intervalId = window.setInterval(() => {
          frame += 1;
          const revealedCount = Math.floor(frame / 2);
          if (revealedCount >= text.length) {
            setDisplay(text);
            if (intervalId) window.clearInterval(intervalId);
            return;
          }
          let next = '';
          for (let i = 0; i < Math.min(text.length, revealedCount + 3); i++) {
            if (i < revealedCount || text[i] === ' ') {
              next += text[i];
            } else {
              next += INTRO_GLYPHS[(i + frame) % INTRO_GLYPHS.length];
            }
          }
          setDisplay(next);
        }, 42);
      }, delayMs);

      return () => {
        if (timerId) window.clearTimeout(timerId);
        if (intervalId) window.clearInterval(intervalId);
      };
    }

    if (!active) {
      setDisplay(text);
      return;
    }

    let stepTimeout: number | undefined;
    const cycle = window.setInterval(() => {
      let glitch = '';
      for (let i = 0; i < text.length; i++) {
        if (text[i] === ' ') {
          glitch += ' ';
        } else if (Math.random() < 0.35) {
          glitch += LOOP_GLYPHS[Math.floor(Math.random() * LOOP_GLYPHS.length)];
        } else {
          glitch += text[i];
        }
      }
      setDisplay(glitch);
      stepTimeout = window.setTimeout(() => {
        setDisplay(text);
      }, 260);
    }, 1850);

    return () => {
      window.clearInterval(cycle);
      if (stepTimeout) window.clearTimeout(stepTimeout);
    };
  }, [text, mode, delayMs, active]);

  return <span className={className}>{display}</span>;
}
