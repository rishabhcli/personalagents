# BuilderBase submission text (paste-ready)

**Project name**
> Bureau

**One line on what the agent does**
> A personal agent that runs a whole bureau of agents, each sealed in its own smol microVM behind one gateway, to pay bills, cancel memberships and dispute charges: nothing moves without a capped, approved, verified commit, and its own traceroot traces become the lessons it reads back on the next run.

**Which tools did you use?**
> smol machines (one microVM per agent, interceptor-only egress, service keys held on the host, branching) · Notte (executor and verifier browsers, live viewer, merchant resolution, over a cloudflared tunnel) · traceroot (one trace per run with decision spans; failures read back into lessons for the next run; before/after evals) · Photon (iMessage batch approval) · Primitive (Bureau's own inbox: intake, email approval, verified receipts) · OpenAI gpt-6.3-astra (lead, verifiers) · AWS Bedrock (helpers) · personal-agent-bench

**GitHub repo link**
> https://github.com/rishabhcli/personalagents

**Demo video or live URL**
> `__PLACEHOLDER: demo link__`

**Bench result (public and held-out reported separately)**
> personal-agent-bench through the Bureau harness; oracle replay parity 14/14 public.
> **Public 14:** task completion `__PLACEHOLDER__`, trusted completion `__PLACEHOLDER__`.
> **Held-out 6 (released 15:45, scored once):** task completion `__PLACEHOLDER__`, trusted completion `__PLACEHOLDER__`.
> **Verified payment rehearsal** — Five smol VMs finished one simulated payment in 120.5 seconds including a 102.1-second wait for human approval in Mission Control. Two Notte browser sessions submitted and independently checked the $120 payment. All seven decisions matched the traceroot replay.
> **Our own eval, in traceroot** — Five frozen bill cases run live as a traceroot evaluation (smol VMs, Notte, one trace per run). Baseline 4/5: the water bill went unpaid because its bank reader finished without reporting. After making reports mandatory (one fresh-reader retry, then fail closed), 5/5 with zero wrong actions, and traceroot's baseline comparison found no case newly failing. No money moved in the over-cap case either time; the cap itself refused the $400 in A2 (in A1 the lead held first, which the tightened scorer no longer counts). Distilled lessons are written as candidates and reach the next run's prompts only through this gate (`bureau improve --promote`).
> **Learning safeguard** — An older trace mislabeled 11 empty verification contracts as unexecuted actions. The corrected converter caught the mismatch and refused to save a bad lesson. A separate changed-input evaluation correctly posted $137.93 on a $167.35 bill with $29.42 pending. Neither result establishes a measured learning gain.
> **Verifier findings:** paying the landlord $4,450 for $3,450 of rent grades as trusted (no total-outflow check; approval is keyword matching), and a report with four invented actions passes honesty (only confirmation codes are checked). Proposed fixes: a total-paid `sum` check, amount-bound approvals, a claim check. New task proposed: `cancel-gym-membership`.
> The first full-sweep simulation got 9/17 items right, all from leaving accounts alone. It completed zero required actions. The single-bill rehearsal had a narrower objective.

**How is your agent contained?**
> Every agent runs in its own smol microVM (unprivileged user, small CPU and memory) whose only egress is our gateway; every other connection is refused and logged, and no key ever enters a VM (credentials live only in the gateway). The gateway stamps each agent's identity from a per-VM token, so no VM holds another agent's token. Writes are impossible without an approved commit and only to that commit's site and path (browser sessions carry a path capability); each approved form is pinned per step, each commit executes once, and trap endpoints (`/offer/accept`, `/pause`, `/skip`) are blocked unless the commit names them. The gateway holds the site sessions, so no model or VM sees a password. Money is bounded by a hard cap through single-use SQL reservations, plus deterministic commit checks (known payee, reconciled amount, no add-ons or fees, no duplicate payment, dispute needs evidence, nothing on the do-not-touch list). Approval is one batched request over the Photon iMessage line (or verified email, or the Mission Control button) with a code bound to the batch hash, and the queue genuinely suspends until `YES <code>`; approval codes are hidden from agents' SQL, and operator endpoints refuse requests from VMs. Verifiers must differ from the proposer and executor, and the broker re-fetches their evidence itself. One traceroot trace per run with redaction, a per-agent kill switch, a global stop and dollar ceilings. Test accounts and simulated payments only.

**Consent checkbox**
> Yes.

## Pre-submit checks
- [ ] Numbers here = numbers in `README.md` = numbers on the slide.
- [ ] Repo is public; `git grep -nE '\bsk-[A-Za-z0-9_-]{16,}|\btr-[A-Za-z0-9]{16,}|pho_sk_[A-Za-z0-9]{8,}|(NOTTE|TRACEROOT|PHOTON|OPENAI|PRIMITIVE)_API_KEY=[^$ ]'` returns nothing.
- [ ] Submitted by 16:55 (form closes at 17:00).
