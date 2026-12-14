import { useEffect } from 'react';
import {
  APPROACH_CARDS,
  DEPLOYMENT_PLANS,
  STACK_CHIPS,
  type ApproachCard,
} from '../data/beehiveSiteData';
import { StackLogo } from './StackLogos';
import { ProcessDialSection } from './ProcessDialSection';
import { WorkOrbitSection } from './WorkOrbitSection';

interface MiscSectionsProps {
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

function MiscButton({
  label,
  variant = 'primary',
  href,
  onClick,
  compact = false,
  block = false,
}: {
  label: string;
  variant?: 'primary' | 'secondary' | 'ink' | 'grey';
  href?: string;
  onClick?: () => void;
  compact?: boolean;
  block?: boolean;
}) {
  const classes = `btn ${compact ? 'btn--compact' : ''} ${block ? 'btn--block' : ''}`;
  const inner = (
    <>
      <span className="btn__copy">
        <span className="btn__label">{label}</span>
      </span>
      <span className="btn__reveal" aria-hidden="true">
        <span className="btn__copy">
          <span className="btn__label">{label}</span>
        </span>
      </span>
      <span className="btn__arrow" aria-hidden="true">
        <ArrowSvg />
      </span>
    </>
  );

  if (href) {
    return (
      <a href={href} className={classes} data-variant={variant}>
        {inner}
      </a>
    );
  }
  return (
    <button type="button" onClick={onClick} className={classes} data-variant={variant}>
      {inner}
    </button>
  );
}

function CardIcon({ kind }: { kind: ApproachCard['icon'] }) {
  if (kind === 'arch') {
    return (
      <svg
        className="card__art"
        viewBox="0 0 48 48"
        fill="none"
        stroke="currentColor"
        strokeWidth="1.5"
        aria-hidden="true"
      >
        <rect x="18" y="4" width="12" height="10" rx="2" />
        <rect x="4" y="34" width="12" height="10" rx="2" />
        <rect x="32" y="34" width="12" height="10" rx="2" />
        <path d="M24 14v8M10 34v-6h28v6M24 22v6" />
      </svg>
    );
  }
  if (kind === 'shield') {
    return (
      <svg
        className="card__art"
        viewBox="0 0 48 48"
        fill="none"
        stroke="currentColor"
        strokeWidth="1.5"
        aria-hidden="true"
      >
        <path d="M24 4l16 6v12c0 10-7 18-16 22C15 40 8 32 8 22V10z" />
        <path d="M17 24l5 5 9-10" />
      </svg>
    );
  }
  if (kind === 'swarm') {
    return (
      <svg
        className="card__art"
        viewBox="0 0 48 48"
        fill="none"
        stroke="currentColor"
        strokeWidth="1.5"
        aria-hidden="true"
      >
        <polygon points="24,6 38,14 38,30 24,38 10,30 10,14" />
        <polygon points="24,14 31,18 31,26 24,30 17,26 17,18" />
      </svg>
    );
  }
  return (
    <svg
      className="card__art"
      viewBox="0 0 48 48"
      fill="none"
      stroke="currentColor"
      strokeWidth="1.5"
      aria-hidden="true"
    >
      <rect x="8" y="4" width="32" height="40" rx="3" />
      <path d="M15 14h18M15 21h18M15 28h10" />
      <circle cx="32" cy="35" r="4" />
    </svg>
  );
}

export function MiscSections({ onOpenDossier }: MiscSectionsProps) {
  useEffect(() => {
    const els = Array.from(document.querySelectorAll<HTMLElement>('[data-reveal]'));
    if (!els.length) return;

    const io = new IntersectionObserver(
      (entries) => {
        for (const entry of entries) {
          if (entry.isIntersecting) {
            entry.target.classList.add('is-in');
            io.unobserve(entry.target);
          }
        }
      },
      { threshold: 0.12, rootMargin: '0px 0px -40px 0px' }
    );

    els.forEach((el) => io.observe(el));
    return () => io.disconnect();
  }, []);

  return (
    <main id="main" className="relative z-10">
      {/* 1. #approach: Statement + 4-Col Bento + Stack Logos Marquee */}
      <section id="approach" data-surface="void" className="section">
        <div className="shell">
          <p className="t-narrative balance max-w-[46ch]" data-reveal>
            Beehive Bureau seals every worker bee in its own microVM behind one host gateway.{' '}
            <span className="soft">
              Hard budget limits, locked permissions, and clean receipts every time.
            </span>
          </p>

          <div className="bento mt-[var(--space-lg)]">
            <article className="card bento__lead" data-reveal>
              <div className="flex items-center">
                <img
                  src="/logos/beehive-logo-darkbg.png"
                  alt="Beehive Bureau logo"
                  width={52}
                  height={52}
                  className="h-[52px] w-[52px] shrink-0 object-contain"
                />
              </div>

              <div className="grid gap-[var(--space-sm)]">
                <h3 className="t-narrative balance">
                  One swarm.
                  <br />
                  <span className="soft">From first check to final receipt.</span>
                </h3>
                <p>
                  Parallel reader VMs check your bills and bank feeds. Fresh browser workers handle
                  one approved form at a time, and an independent checker confirms the final
                  balance.
                </p>
              </div>

              <div className="bento__foot">
                <MiscButton
                  label="Open Dashboard"
                  variant="secondary"
                  compact
                  onClick={onOpenDossier}
                />
              </div>
            </article>

            {APPROACH_CARDS.map((card, i) => (
              <article
                key={card.num}
                className="card"
                data-reveal
                style={{ ['--d' as string]: i + 1 }}
              >
                <span className="card__num">{card.num}</span>
                <h3 className="t-heading">
                  {card.title}
                  <br />
                  <span className="soft">{card.subtitle}</span>
                </h3>
                <p>{card.body}</p>
                <CardIcon kind={card.icon} />
              </article>
            ))}

            <article className="card bento__full" data-reveal>
              <div className="section__head" style={{ margin: 0 }}>
                <h3 className="t-heading">
                  The stack.
                  <br />
                  <span className="soft">Chosen for strong isolation and reliability.</span>
                </h3>
              </div>
              <div className="marquee" aria-label="Beehive Bureau stack">
                <ul className="marquee__track">
                  {[0, 1].map((dup) =>
                    STACK_CHIPS.map((chip) => (
                      <li key={`a-${dup}-${chip.key}`} className="chip">
                        <StackLogo kind={chip.key} />
                        <span>{chip.label}</span>
                      </li>
                    ))
                  )}
                </ul>
                <ul className="marquee__track" aria-hidden="true">
                  {[0, 1].map((dup) =>
                    STACK_CHIPS.map((chip) => (
                      <li key={`b-${dup}-${chip.key}`} className="chip">
                        <StackLogo kind={chip.key} />
                        <span>{chip.label}</span>
                      </li>
                    ))
                  )}
                </ul>
              </div>
            </article>
          </div>
        </div>
      </section>

      {/* 2. #process: Pinned Process Dial + Crisp Architectural Vector Icons */}
      <ProcessDialSection />

      {/* 3. #work: Pinned 3D Curved Showcase Orbit with Real Generated Visuals */}
      <WorkOrbitSection onOpenDossier={onOpenDossier} />

      {/* 4. #pricing: Generous Editorial Plans Grid ($0 Local / $29 Cloud Hive / Custom Bureau) */}
      <section id="pricing" data-surface="paper" className="section section--plans">
        <div className="shell">
          <div className="section__head section__head--split">
            <div className="grid gap-[var(--space-xs)]">
              <span className="eyebrow">Plans</span>
              <h2 className="t-display lines" data-reveal>
                <span>
                  <span>Clear pricing.</span>
                </span>
                <span>
                  <span className="soft">Built for every scale.</span>
                </span>
              </h2>
            </div>
            <p className="section__aside">
              Start free on your own machine or run managed microVMs with strict database spend
              limits from day one.
            </p>
          </div>

          <div className="plans">
            {DEPLOYMENT_PLANS.map((plan, idx) => (
              <article
                key={plan.id}
                className={`plan plan--${plan.variant}`}
                data-reveal
                style={{ ['--d' as string]: idx }}
              >
                <div className="plan__tile">
                  <div className="plan__top-row">
                    <h3 className="t-title">{plan.name}</h3>
                    <span className="plan__badge">{plan.badge}</span>
                  </div>

                  <div className="plan__price">
                    <span className="plan__from">{plan.fromLabel}</span>
                    <div
                      className={`plan__amount ${
                        plan.price === 'Custom' ? 'plan__amount--text' : 'num'
                      }`}
                    >
                      <span>{plan.price}</span>
                      <span className="plan__unit">{plan.unit}</span>
                    </div>
                    <p className="plan__billing">{plan.billingNote}</p>
                  </div>
                </div>

                <div className="plan__body">
                  <p className="plan__desc">{plan.description}</p>

                  <dl className="plan__specs">
                    {plan.highlights.map((spec) => (
                      <div key={spec.label} className="plan__spec">
                        <dt>{spec.label}</dt>
                        <dd>{spec.value}</dd>
                      </div>
                    ))}
                  </dl>

                  <ul className="checklist">
                    {plan.checklist.map((item) => (
                      <li key={item}>{item}</li>
                    ))}
                  </ul>

                  <MiscButton
                    label={plan.ctaLabel}
                    variant={plan.ctaVariant}
                    onClick={onOpenDossier}
                    block
                  />
                </div>
              </article>
            ))}
          </div>
        </div>
      </section>
    </main>
  );
}
