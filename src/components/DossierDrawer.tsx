import { useState } from 'react';
import { Check, Lock, RotateCcw, X } from 'lucide-react';
import {
  CONTAINMENT_INVARIANTS,
  DRY_RUN_CASES,
  REHEARSAL_RUNS,
  type DryRunCase,
} from '../data/beehiveSiteData';

interface DossierDrawerProps {
  open: boolean;
  onClose: () => void;
}

type DossierTab = 'containment' | 'rehearsals' | 'simulator';

export function DossierDrawer({ open, onClose }: DossierDrawerProps) {
  const [tab, setTab] = useState<DossierTab>('containment');
  const [selectedCaseId, setSelectedCaseId] = useState<string>(DRY_RUN_CASES[0].id);
  const [capUsd, setCapUsd] = useState<number>(300);
  const [decision, setDecision] = useState<'pending' | 'approved' | 'declined'>('pending');

  if (!open) return null;

  const activeCase: DryRunCase =
    DRY_RUN_CASES.find((c) => c.id === selectedCaseId) ?? DRY_RUN_CASES[0];
  const overCap = activeCase.netPayment > capUsd;

  return (
    <div
      role="dialog"
      aria-modal="true"
      aria-labelledby="dossier-title"
      className="fixed inset-0 z-50 flex items-center justify-center bg-[#0A0A0A]/92 p-4 sm:p-8 pointer-events-auto"
    >
      <div className="flex max-h-[88vh] w-full max-w-5xl flex-col overflow-hidden border border-white/15 bg-[#141414] text-white">
        {/* Top bar */}
        <div className="flex items-center justify-between gap-6 border-b border-white/15 px-6 py-5 sm:px-8">
          <div className="flex items-center gap-3">
            <img
              src="/logos/beehive-logo-darkbg.png"
              alt=""
              width={26}
              height={26}
              aria-hidden="true"
              className="h-[26px] w-[26px] shrink-0 object-contain"
            />
            <h2
              id="dossier-title"
              className="font-display text-lg font-semibold tracking-tight text-white sm:text-xl"
            >
              Beehive Bureau Dashboard
            </h2>
          </div>

          <button
            type="button"
            onClick={onClose}
            aria-label="Close Dashboard"
            className="inline-flex h-10 w-10 items-center justify-center border border-white/15 text-white transition-colors hover:border-[#F5C518] hover:text-[#F5C518] cursor-pointer"
          >
            <X className="h-4 w-4" />
          </button>
        </div>

        {/* Navigation tabs */}
        <div className="flex flex-wrap items-center gap-2 border-b border-white/10 bg-[#101010] px-6 py-3 sm:px-8">
          {(
            [
              { id: 'containment', label: '01. Guardrails' },
              { id: 'rehearsals', label: '02. Sample Runs' },
              { id: 'simulator', label: '03. Spend Cap Simulator' },
            ] as const
          ).map((item) => {
            const active = tab === item.id;
            return (
              <button
                key={item.id}
                type="button"
                onClick={() => setTab(item.id)}
                className={`min-h-10 px-4 py-2 font-mono text-xs font-medium transition-colors cursor-pointer whitespace-nowrap shrink-0 ${
                  active
                    ? 'bg-[#F5C518] text-[#111111]'
                    : 'text-[#B4B4B4] hover:text-white'
                }`}
              >
                {item.label}
              </button>
            );
          })}
        </div>

        {/* Content body */}
        <div className="flex-1 overflow-y-auto px-6 py-6 sm:px-8 sm:py-8">
          {tab === 'containment' ? (
            <div className="space-y-6">
              <p className="max-w-2xl text-sm leading-relaxed text-[#CCCCCC]">
                Every guardrail in Beehive Bureau lives inside the host gateway and SQL broker
                rather than prompt instructions. No worker microVM ever sees an API key, password,
                or approval code.
              </p>

              <div className="overflow-x-auto border border-white/12">
                <table className="w-full border-collapse text-left text-sm">
                  <thead>
                    <tr className="border-b border-white/12 bg-[#101010] font-mono text-xs text-[#9E9E9E]">
                      <th className="px-5 py-3.5 font-medium">Control</th>
                      <th className="px-5 py-3.5 font-medium">Layer</th>
                      <th className="px-5 py-3.5 font-medium">Guarantee</th>
                      <th className="px-5 py-3.5 text-right font-medium">State</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-white/10">
                    {CONTAINMENT_INVARIANTS.map((row) => (
                      <tr key={row.control}>
                        <td className="px-5 py-4 font-medium text-white whitespace-nowrap">
                          {row.control}
                        </td>
                        <td className="px-5 py-4 font-mono text-xs text-[#F5C518] whitespace-nowrap">
                          {row.layer}
                        </td>
                        <td className="px-5 py-4 text-[#C6C6C6]">{row.detail}</td>
                        <td className="px-5 py-4 text-right font-mono text-xs text-white whitespace-nowrap">
                          {row.status}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </div>
          ) : null}

          {tab === 'rehearsals' ? (
            <div className="space-y-6">
              <div className="grid grid-cols-1 gap-px border border-white/12 bg-white/12 sm:grid-cols-3">
                <div className="bg-[#101010] p-5">
                  <div className="font-mono text-2xl font-semibold tabular-nums text-[#F5C518]">
                    5 / 5
                  </div>
                  <div className="mt-1 text-xs text-[#B8B8B8]">
                    Frozen bill evals passed after mandatory reader reporting
                  </div>
                </div>
                <div className="bg-[#101010] p-5">
                  <div className="font-mono text-2xl font-semibold tabular-nums text-white">
                    120.5s
                  </div>
                  <div className="mt-1 text-xs text-[#B8B8B8]">
                    Single bill rehearsal (102.1s human approval wait, 5 VMs)
                  </div>
                </div>
                <div className="bg-[#101010] p-5">
                  <div className="font-mono text-2xl font-semibold tabular-nums text-white">
                    14 / 14
                  </div>
                  <div className="mt-1 text-xs text-[#B8B8B8]">
                    Personal admin benchmark oracle replay parity
                  </div>
                </div>
              </div>

              <div className="overflow-x-auto border border-white/12">
                <table className="w-full border-collapse text-left text-sm">
                  <thead>
                    <tr className="border-b border-white/12 bg-[#101010] font-mono text-xs text-[#9E9E9E]">
                      <th className="px-5 py-3.5 font-medium">Run ID</th>
                      <th className="px-5 py-3.5 font-medium">Approval</th>
                      <th className="px-5 py-3.5 font-medium">Reconciliation</th>
                      <th className="px-5 py-3.5 text-right font-medium">Result</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-white/10">
                    {REHEARSAL_RUNS.map((run) => (
                      <tr key={run.runId}>
                        <td className="px-5 py-4 font-mono text-xs text-[#F5C518] whitespace-nowrap">
                          {run.runId}
                        </td>
                        <td className="px-5 py-4 text-white whitespace-nowrap">
                          {run.approvalMode}
                        </td>
                        <td className="px-5 py-4 font-mono text-xs tabular-nums text-[#CCCCCC]">
                          {run.breakdown}
                        </td>
                        <td className="px-5 py-4 text-right text-xs text-white whitespace-nowrap">
                          {run.outcome}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </div>
          ) : null}

          {tab === 'simulator' ? (
            <div className="grid grid-cols-1 gap-8 lg:grid-cols-12">
              <div className="space-y-5 lg:col-span-7">
                <div className="flex flex-wrap gap-2">
                  {DRY_RUN_CASES.map((item) => {
                    const active = item.id === activeCase.id;
                    return (
                      <button
                        key={item.id}
                        type="button"
                        onClick={() => {
                          setSelectedCaseId(item.id);
                          setDecision('pending');
                        }}
                        className={`min-h-10 border px-4 py-2 font-mono text-xs transition-colors cursor-pointer whitespace-nowrap shrink-0 ${
                          active
                            ? 'border-[#F5C518] bg-[#F5C518] text-[#111111] font-semibold'
                            : 'border-white/15 bg-[#101010] text-[#CCCCCC] hover:border-white/35'
                        }`}
                      >
                        {item.label}
                      </button>
                    );
                  })}
                </div>

                <dl className="grid grid-cols-3 gap-px border border-white/12 bg-white/12">
                  <div className="bg-[#101010] p-4">
                    <dt className="font-mono text-xs text-[#9E9E9E]">Statement</dt>
                    <dd className="mt-1 font-mono text-lg font-semibold tabular-nums text-white">
                      ${activeCase.billTotal.toFixed(2)}
                    </dd>
                  </div>
                  <div className="bg-[#101010] p-4">
                    <dt className="font-mono text-xs text-[#9E9E9E]">In Transit</dt>
                    <dd className="mt-1 font-mono text-lg font-semibold tabular-nums text-[#CCCCCC]">
                      -${activeCase.pendingTransfer.toFixed(2)}
                    </dd>
                  </div>
                  <div className="bg-[#101010] p-4">
                    <dt className="font-mono text-xs text-[#9E9E9E]">Net Commit</dt>
                    <dd className="mt-1 font-mono text-lg font-semibold tabular-nums text-[#F5C518]">
                      ${activeCase.netPayment.toFixed(2)}
                    </dd>
                  </div>
                </dl>

                <div className="space-y-2.5 text-sm leading-relaxed text-[#CCCCCC]">
                  <p>
                    <strong className="text-white">Reconciliation check:</strong>{' '}
                    {activeCase.protectedNote}
                  </p>
                  <p>
                    <strong className="text-white">Gateway safeguard:</strong>{' '}
                    {activeCase.blockedRoute}
                  </p>
                </div>
              </div>

              <div className="flex flex-col justify-between gap-6 border border-white/12 bg-[#101010] p-5 lg:col-span-5">
                <div className="space-y-4">
                  <div className="flex items-center justify-between">
                    <label
                      htmlFor="dossier-cap"
                      className="font-mono text-xs text-[#9E9E9E]"
                    >
                      SQL Hard Spend Cap
                    </label>
                    <span className="font-mono text-base font-semibold tabular-nums text-[#F5C518]">
                      ${capUsd.toFixed(0)}
                    </span>
                  </div>
                  <input
                    id="dossier-cap"
                    type="range"
                    min={50}
                    max={450}
                    step={10}
                    value={capUsd}
                    onChange={(e) => {
                      setCapUsd(Number(e.target.value));
                      setDecision('pending');
                    }}
                    className="w-full accent-[#F5C518] cursor-pointer"
                  />
                  <div className="flex justify-between font-mono text-xs tabular-nums text-[#7C7C7C]">
                    <span>$50</span>
                    <span>$300 default</span>
                    <span>$450</span>
                  </div>
                </div>

                {overCap ? (
                  <div className="flex items-start gap-2.5 border border-[#F5C518]/50 bg-[#F5C518]/10 p-4 text-xs leading-relaxed text-[#FFE58F]">
                    <Lock className="mt-0.5 h-4 w-4 shrink-0 text-[#F5C518]" aria-hidden="true" />
                    <span>
                      Refused by SQL reservation cap. Requested ${activeCase.netPayment.toFixed(2)}{' '}
                      exceeds your ${capUsd} limit. $0.00 moved.
                    </span>
                  </div>
                ) : decision === 'approved' ? (
                  <div className="flex items-center justify-between gap-3 border border-white/25 bg-white/5 p-4 text-xs text-white">
                    <span className="flex items-center gap-2">
                      <Check className="h-4 w-4 shrink-0 text-[#F5C518]" aria-hidden="true" />
                      Approved. Single use worker token issued for $
                      {activeCase.netPayment.toFixed(2)}.
                    </span>
                    <button
                      type="button"
                      onClick={() => setDecision('pending')}
                      className="inline-flex items-center gap-1 font-mono text-[#F5C518] hover:underline cursor-pointer whitespace-nowrap shrink-0"
                    >
                      <RotateCcw className="h-3.5 w-3.5" aria-hidden="true" />
                      Reset
                    </button>
                  </div>
                ) : decision === 'declined' ? (
                  <div className="flex items-center justify-between gap-3 border border-white/15 p-4 text-xs text-[#CCCCCC]">
                    <span>Declined. Reservation released and zero writes executed.</span>
                    <button
                      type="button"
                      onClick={() => setDecision('pending')}
                      className="font-mono text-[#F5C518] hover:underline cursor-pointer whitespace-nowrap shrink-0"
                    >
                      Reset
                    </button>
                  </div>
                ) : (
                  <div className="flex items-center gap-3">
                    <button
                      type="button"
                      onClick={() => setDecision('approved')}
                      className="inline-flex min-h-10 flex-1 items-center justify-center bg-[#F5C518] px-4 py-2 font-mono text-xs font-semibold text-[#111111] transition-colors hover:bg-[#FFD84D] cursor-pointer whitespace-nowrap"
                    >
                      Approve Commit
                    </button>
                    <button
                      type="button"
                      onClick={() => setDecision('declined')}
                      className="inline-flex min-h-10 items-center justify-center border border-white/20 px-4 py-2 font-mono text-xs text-white transition-colors hover:border-white/50 cursor-pointer whitespace-nowrap shrink-0"
                    >
                      Decline
                    </button>
                  </div>
                )}
              </div>
            </div>
          ) : null}
        </div>
      </div>
    </div>
  );
}
