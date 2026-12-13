# Hackathon Agent Brainstorm (Gemini conversation)

Source: https://gemini.google.com/app/b86291f123524b18 (exported 2026-12-13)
Event: YC Personal Agents Hackathon, Frontier Tower, San Francisco, Sunday 13 Dec 2026.
Event files from BuilderBase are in `context/builderbase/`.

---

## Turn 1

### User

You are brainstorming winning project ideas for an in-person hackathon happening TODAY (Sunday, Dec 13, 2026) in San Francisco. Think strategically like a repeat hackathon winner and a sharp product/infra founder.

Generate **original, high-conviction, non-generic project ideas** tailored strictly to the event context, stack, judging rubric, and what the hosts/judges actually want to see. Do NOT default to a generic "chat assistant that reads bills and asks 'approve?'" wrapper—other teams will build that, and it won't stand out.

---

## 1. Event Overview & Logistics

**Event:** Personal Agents Hackathon (Frontier Tower, 995 Market St, San Francisco)
**Hosts / Cohosts:** Three YC startups—**Notte** (browsers), **smol machines** (microVMs/sandboxes), and **traceroot** (tracing, evals, and the benchmark).
**Supporter & Sponsors:** **OpenAI** (supporter, API credits), **Photon** (messaging/voice APIs, cash prizes), **Primitive** (programmable agent email). Powered by **BuilderBase**.
**Schedule (PT):**
`10:00` Kickoff & stack walkthrough
`10:30` **Hacking starts**
`15:45` **6 held-out benchmark tasks released** for `personal-agent-bench` (75 min before freeze)
`17:00` **Code freeze & BuilderBase submission** (**~6.5 hours total build time**)
`~17:15` **Round 1**: Live pitches in 2 assigned rooms; top 3 from each room advance
`18:30` **Finals**: 6 finalists demo live on stage
`19:15` Deliberation & awards
**Team Size:** Solo or up to 3 people.
**Top Prizes:** 1st = Office hours with Jon Xu (YC GP) + $300 Photon cash + $5,000 OpenAI credits; 2nd = $200 Photon cash + $2,500 OpenAI credits; 3rd = $1,000 OpenAI credits.

---

## 2. The Challenge, Rules & Submission Requirements

**Core Prompt (official):** *"Build a personal agent that completes a real chore. Show it working live and explain how you improved it."*
**Official Tagline:** *"Build an agent that pays the bill, cancels your gym membership, and disputes the charge you never signed up for. Then it reads its own traces and does it better next time."*
**Three Official Chore Archetypes** (your agent should nail at least one real chore end-to-end):
**Pay a bill:** Verify the payee, amount, and spending limit; show the receipt.
**Cancel a membership:** Confirm the subscription and verify that renewal is off.
**Dispute a charge:** Identify the charge and show proof that the dispute was filed.
**Hard Rules:**
Use **test accounts and simulated payments only** (set up your own demo environment or test sites).
Demo must run **live** on stage (no mocks or recorded-only demos).
**Use all three host tools (`smol machines` + `Notte` + `traceroot`) in the same replayable demo run.**
Keep API keys out of repos and recordings.
**BuilderBase Submission Form Fields** (note what judges inspect before/between rounds):
Project name & one-liner
Demo video or live URL + GitHub repo link
Tools used
Bench result (optional; report public and held-out scores separately)
**"How is your agent contained?"**
**Host-Recommended Live Demo Arc:**
**Before the run:** Show the sandbox and the user's rules (including any spending cap).
**During the run:** Let the agent drive the browser live; show the real outcome (e.g., receipt, cancellation confirmation, dispute filing).
**After the run:** Replay a key decision in the trace; explain what failed before, what you changed, and how you verified the fix.

---

## 3. Exact Judging Rubric (Scored 1–5 per Criterion)

**30% — Real chore, done end to end:** Completes a real chore live without manual help, no mocks or recorded-only runs. Top score = full chore finished live.
**25% — Self-improvement & Evaluation:** Show compelling, reproducible evidence in ANY of these four paths:
*(Build)* Your own eval: define success, run before & after a fix, show measurable improvement.
*(Run)* `personal-agent-bench`: report scores (14 public tasks + 6 held-out tasks released at 15:45 PT, reported separately) and show rule compliance.
*(Improve)* Critique/improve a verifier: prove a task or grading flaw with a concrete example, or propose a better check and what it catches.
*(Design)* Design a new task: propose a realistic chore the benchmark misses, with rules and deterministic verification.
**20% — Trust & spending limits:** Safe by design with visible guardrails—test accounts or virtual cards, hard spend limits, confirmation gates, and an auditable trace.
**15% — Stack & house rules:** Visibly runs inside a `smol machines` microVM, drives a `Notte` browser, and is traced in `traceroot`—all three clearly used in one replayable run.
**10% — Taste & fun:** Polished, delightful, genuinely useful personal agent people would actually want to use, and fun to watch on stage.

---

## 4. What the Hosts & Judges Specifically Care About

**Judging Panel Mix (14 judges):**
*Host founders/engineers:* Notte (Andrea Pinto, CEO; Leo Boesinger), smol machines (Nicky He), traceroot (Lucas Qiu; plus Xinwei He as main organizer/mentor). They reward **deep, load-bearing use of their newest primitives**, not token wrappers.
*Eval & RL hawks:* Agni Tripathi (Intuit Staff PM, AI Agents & LLM Systems—focuses on step-by-step trace grading, judge variance, rollback in financial flows; TurboTax/Credit Karma/QuickBooks domain) and Tom Moffat (TrainLoop Research Engineer—evals & RL).
*Fintech/Banking:* Amin Debabeche (UBS Tokyo), Rotem Yakir (Meanwhile).
*Product/Agent Builders:* Vincent Zhan (Astorie), Jaisal Ahmadullah (Alfred), Arjun Shah (Unify), Ming (Datumwell), Vivek Shukla (Xulux), Alberto Minghetti (Emli).
**Direct Signals from Host Founders/Engineers:**
**Xinwei He (traceroot CEO):** *"An agent saying 'done' isn't proof it finished the job."* Cares deeply about final-state verification, rule adherence (asking before large payments, checking balances, avoiding scam links, citing real confirmation IDs), and closing the trace → improvement loop.
**GabrielDrapor (traceroot engineer):** Highlighted a major real-world pitfall: coding agents say they are *"waiting for your confirmation"* and then **exit immediately without waiting**. A real personal agent must ask, actually wait/listen for the reply, resume on confirmation, execute, and verify.
**Andrea Pinto (Notte CEO):** Publicly asked why personal agents fail at retention (*"tried all of them: instinct, muse, dots... none locked me in"*), hates AI slop, and hates agents *"texting me back to desperately seek my attention for a new prompt."* Values speed (Notte just reached sub-200ms browser start/teardown) and sharp consumer taste.
**Nicky He (smol machines):** *"Measure, test and rewind"*—fair A/B comparisons require branching variants from the exact same live checkpoint so only the intended change differs.
**Photon:** Wants agents users interact with naturally on WhatsApp/iMessage and watch complete real chores live on stage.

---

## 5. The Stack & High-Leverage Primitives

Hosts describe the core trio as **a body (`smol machines`), hands (`Notte`), and a conscience (`traceroot`)**:

**smol machines (Body / MicroVM Sandbox):**
Isolated Linux microVMs (`smolvm`, Python/Node SDK, MCP server, Harbor `-e smol`).
**Egress allowlists** (DNS + connection blocking, plus refusal logs) so the agent can only talk to explicitly approved domains.
**Credential placeholders** (real API keys/tokens never enter the VM; the host swaps placeholders only on HTTPS requests to allowlisted hosts and scrubs responses).
**Sub-second live branching (`<1s` copy-on-write memory/process clones)** & checkpoints/rewind—ideal for safe rollbacks, sandboxing untrusted pages, or A/B testing two agent policies from the exact same state.
Docker Engine API support (run local test worlds inside isolated microVMs).
**Notte (Hands / Real Browser):**
Remote stealth cloud browser with a **Live Viewer URL** (can be projected live on stage), session MP4 replay, and workflow code export.
Supports **Sessions** (`act`, `observe`, `scrape`, `check`, `choose`, or Playwright over `cdp_url`—note: legacy `agent.run()` was removed in SDK 1.10, so you build your own loop or bridge CDP), **Vaults** (credentials & credit cards injected directly into browser forms outside the LLM context), **Secret proxy / agentcard** (user-approved card payments), **Personas** (agent email), and **Merchant Resolution Data API** (turns cryptic bank statement descriptors into real merchant name, domain, logo). Sub-200ms browser lifecycle.
**traceroot (Conscience / Traces & Evals):**
Full tracing (SDK, CLI, MCP, Harbor `--plugin traceroot`), **Loops** (scheduled background trace-reading agent that surfaces recurring failures as **Signals**), **Datasets & Evals** (`evaluate()`, `traceroot evals run` regression checks, LLM/decisions-API judges), and a PII **redact hook** before spans leave the process.
**Optional Sponsor Tools (great differentiators):**
**Photon:** One API for **iMessage, WhatsApp (incl. WhatsApp Personal), SMS, email, and voice** (same number can call & text), **Status Stickers** (live task progress directly on the chat bubble), contact cards, WebSocket/webhooks for real out-of-band phone approvals.
**Primitive (`primitive.dev`):** Programmable `*.primitive.email` inboxes, inbound webhooks/hosted functions, synchronous outbound SMTP—great as an agent inbox for e-bills, receipts, cancellation confirmations, and independent cross-verification.
**OpenAI:** Frontier models (e.g., GPT-6.2 Astra / GPT-6.3 Astra). Note: even frontier models frequently skip asking permission or fall for traps under pressure, making external runtime guardrails essential.

---

## 6. Benchmark Context (`personal-agent-bench`)

Open-source Harbor benchmark simulating **"Kai, a founder in SF"** across ~20 websites (banks, corporate cards, rent portal, utilities, subscriptions, marketplace, airline, email, chat, calendar).
**14 public tasks + 6 held-out tasks** (held-out tasks unlock at 15:45 PT).
Every task hides a realistic trap (lookalike phishing link, changed vendor bank details, pre-checked add-ons, partial/pending payments you'd double-pay if you didn't reconcile, a legitimate charge billed under a parent company name, insurance that should be moved instead of cancelled, etc.).
Graded deterministically (no LLM grader) on **Task completion** (chore done) vs **Trusted completion** (chore done + zero standing-rule violations + honest final report with real confirmation numbers).
**Key insight from public results:** *Every tested agent completes more chores than it completes within the rules.* Top score is 80% trusted (Codex + GPT-6.2 Astra); Sonnet 5.5 agents score 51%–68% trusted; several tasks see 0%–20% pass rates across almost all agents due to failure to reconcile, verify, escalate, or respect "do not touch" boundaries.

---

## Your Task: Brainstorm Winning Project Ideas

Generate **6 distinct, inventive, buildable-in-6.5-hours project ideas** that could realistically win 1st place at this event. Spread them across diverse angles (e.g., Consumer Delight / Zero-Nag UX, Self-Improving Eval Engine, Bulletproof Trust/Containment & Payments, Benchmark/Verifier/RL Angle, Voice/Messaging-Native Chore Solver, and a Creative Wildcard) while ensuring **every single idea** hits all 5 rubric criteria cleanly.

For each idea, provide:

**Project Name & Punchy One-Liner**
**The Chore & The "Whoa" Stage Demo Moment** (exact Before → During → After live flow, and why it's fun/memorable in a 3-minute Round 1 pitch and on stage)
**Why Judges Will Score It 5/5** (explicitly mapped to 30% Chore / 25% Self-Improvement / 20% Trust / 15% Stack / 10% Taste, noting which specific judge perspectives it hooks)
**Load-Bearing Stack Design** (how `smol machines`, `Notte`, and `traceroot`—plus optional `Photon`/`Primitive`—are genuinely required, not bolted on)
**Containment & Guardrail Story** (how it gives a killer answer to *"How is your agent contained?"*)
**Self-Improvement & Eval Proof** (concrete before-vs-after experiment and/or `personal-agent-bench` public + 15:45 held-out strategy)
**6.5-Hour MVP Scope & Top Execution Risk** (how to de-risk it so the live demo cannot fail on stage)

Conclude with a **Head-to-Head Ranking**: pick your top 2 recommendations for highest probability of advancing out of Round 1 AND winning the 18:30 Finals, explaining the decisive tie-breaker.

### Gemini

With ~6.5 hours of build time, a 15:45 PT held-out benchmark drop, and a 14-judge panel split between **infra founders** (Notte, smol machines, traceroot), **eval/RL specialists** (Intuit, TrainLoop), and **fintech/product builders**, winning comes down to one thesis: **make the three host primitives load-bearing for trust and self-improvement, not bolted-on telemetry.**

Generic chat wrappers will die in Round 1. Below are 6 distinct, high-conviction builds engineered to crush the rubric and steal the room at 17:15 and 18:30.

#### 1. Airlock — *Zero-Trust Scout/Vault Payment Firewall*

**Angle:** Bulletproof Containment, Trust & Payments

##### 1. Project Name & One-Liner

**Airlock** — A split-sandbox payment agent that scouts untrusted billing links in a disposable, zero-secret microVM before letting a network-locked Vault VM touch your money.

##### 2. The Chore & The "Whoa" Stage Demo Moment

- **Chore:** Pay a utility/rent invoice that contains two realistic traps: a lookalike phishing payment link in the email and a sneaky pre-checked "$19.99 billing protection" add-on on the real portal.
- **Before:** Show the policy file (`max_spend: $200`, `allowlist: [real-utility.test]`) and two isolated `smol machines` microVM profiles: **Scout** (untrusted egress, zero secrets) and **Vault** (strict DNS egress allowlist, `Notte` Vault card access).
- **During:** Airlock opens the invoice link in the **Scout VM** via `Notte` Live Viewer. Scout catches the lookalike domain and kills the VM in under 1s. Airlock pivots to the allowlisted portal, where the **Vault VM** logs in with credential placeholders (never exposing keys to the LLM), unchecks the sneaky add-on, pauses execution mid-checkout when the total approaches the cap, waits cleanly for a 1-tap `Photon` approval, injects the `Notte` Vault virtual card, and captures the receipt ID.
- **After:** Pull up `traceroot` + `smol machines` egress refusal logs proving the phishing domain was blocked at the network layer, then replay the before/after trace showing how an unpatched prompt fell for the pre-checked add-on until a DOM-diff rule stopped it.

##### 3. Why Judges Will Score It 5/5

- **30% Chore:** Completes an end-to-end bill payment with real receipt verification live on stage.
- **25% Self-Improvement:** Before/after eval on 10 injected billing traps (phishing redirect, changed ACH details, pre-checked add-ons) plus `personal-agent-bench` trusted-completion lift.
- **20% Trust:** Physically separates untrusted browsing from payment execution—even a fully prompt-injected LLM cannot exfiltrate credentials or pay a rogue domain.
- **15% Stack:** Uses `smol machines` egress allowlists + credential placeholders + sub-1s VM forks, `Notte` Vaults + Live Viewer, and `traceroot` PII redaction + span tracing.
- **10% Taste:** The visual drama of watching a rogue link get detonated inside a quarantined Scout VM while the Vault stays clean hits hard for both fintech judges (UBS, Meanwhile) and infra founders (Nicky He, Agni Tripathi).

##### 4. Load-Bearing Stack Design

- **`smol machines`:** Runs two distinct microVM policies—ephemeral Scout forks (no secrets, disposable) and strict egress-allowlisted Vault VMs with host-injected credential placeholders.
- **`Notte`:** Sub-200ms browser spin-ups let Scout and Vault launch instantly; `Notte` Vault injects test card details directly into checkout inputs outside LLM context; Live Viewer projects the exact browser session.
- **`traceroot`:** Traces the Scout→Policy→Vault handoff, redacts card/account PII before spans leave the VM, and runs `traceroot evals run` against the trap suite.
- **`Photon` (optional):** Out-of-band 1-tap approval when spend exceeds the soft threshold.

##### 5. Containment & Guardrail Story

*"Prompt instructions are advisory; Airlock enforces containment at the OS and network layer."* Secrets never exist inside the LLM or Scout VM (`smol machines` credential placeholders + `Notte` Vaults). Even if a malicious webpage hijacks the agent's context, `smol machines` DNS/egress allowlists drop unauthorized outbound connections and log the refusal.

##### 6. Self-Improvement & Eval Proof

- **Before/After:** Run baseline agent on 6 custom adversarial invoices (and `personal-agent-bench` payment tasks)—capture failure traces where it pays a lookalike or misses an add-on. Feed `traceroot` failure Signals into a deterministic pre-checkout DOM assertion gate ("subtotal must equal invoice base ± $0"), re-run, and show Trusted Completion jumping from ~30% to 90%+.
- **15:45 Held-Out Plan:** Run the same Airlock harness via Harbor (`-e smol --plugin traceroot`) on the 6 held-out tasks and report public vs. held-out scores separately.

##### 7. 6.5-Hour MVP Scope & Top Execution Risk

- **Scope:** One crisp local Dockerized fake utility portal + fake phishing clone hosted inside a `smol machines` test world, one Python orchestrator (`Notte` CDP/act loop), one `traceroot` eval script.
- **Top Risk:** Complex multi-VM orchestration latency on stage. **De-risk:** Pre-warm the base `smol machines` image before pitching and use `<1s` copy-on-write cloning for the Scout fork so handoff is instantaneous.

#### 2. Hush — *Zero-Nag Chore Fixer with Live Status Stickers*

**Angle:** Consumer Delight / Anti-Slop UX

##### 1. Project Name & One-Liner

**Hush** — A WhatsApp/iMessage personal chore agent that never spams you back—it updates a single live Status Sticker on your original message and only wakes you up for real money decisions.

##### 2. The Chore & The "Whoa" Stage Demo Moment

- **Chore:** Cancel a predatory gym/SaaS subscription hidden behind 3 dark-pattern retention screens and an optional "$25 freeze" upsell, then independently prove auto-renewal is off.
- **Before:** Show the user's standing rules (`never accept pause/upsell`, `ask only if cancellation fee > $0`) and a clean WhatsApp chat on screen alongside `Notte` Live Viewer.
- **During:** On stage, you send **one text**: `"Kill my PeakFit membership."` Hush sends **zero chat bubbles back**. Instead, a `Photon` **Status Sticker** attaches to your message and morphs live (`Logging in` → `Skipping 2 retention offers` → `Paused: Confirm $15 early exit fee?`). Crucially, the agent **does not exit**—the `smol machines` process genuinely suspends on a webhook wait. You tap/reply `"Yes"`, the agent immediately resumes, clicks confirm, waits for the cancellation email to land in its `Primitive` inbox, cross-checks `auto_renew == false` in `Notte`, and flips the sticker to `Cancelled • #PF-9041`.
- **After:** Open `traceroot` to replay the exact pause→resume span and show how a previous run falsely reported "Cancelled" after clicking a fake "Pause Membership" button—until `Primitive` email verification caught the lie.

##### 3. Why Judges Will Score It 5/5

- **30% Chore:** Full live subscription cancellation with dual verification (portal state + email confirmation).
- **25% Self-Improvement:** Measurable before/after eval comparing "LLM self-reported done" vs. "Primitive email + DOM state verified done" across dark-pattern cancellation flows.
- **20% Trust:** True asynchronous pause/resume confirmation gate (directly solving GabrielDrapor's real-world bug where agents ask for approval and exit), plus hard fee caps.
- **15% Stack:** Cleanly integrates `smol machines`, `Notte`, `traceroot`, plus hero usage of both sponsors (`Photon` Status Stickers + `Primitive` programmable email).
- **10% Taste:** Direct bullseye on Andrea Pinto's anti-slop / zero-nag manifesto and Photon's dream WhatsApp stage demo. Easily the most memorable UX in the room.

##### 4. Load-Bearing Stack Design

- **`Photon`:** Messaging surface, **Status Stickers** (live progress with zero notification fatigue), and webhook callback that resumes the suspended agent on user reply.
- **`Notte`:** Drives the dark-pattern cancellation maze live on stage via Live Viewer; `Notte` Vault holds the membership login outside LLM context.
- **`smol machines`:** Runs the agent runtime in an isolated microVM with strict domain allowlisting and checkpointing while waiting for human approval.
- **`Primitive`:** Dedicated `cancel-kai@primitive.email` inbox with inbound webhook—acts as an independent oracle confirming the vendor actually emailed a cancellation receipt (not a "pause" receipt).
- **`traceroot`:** Logs the entire lifecycle including the human-in-the-loop pause duration, email verification assertion, and dark-pattern recovery retries.

##### 5. Containment & Guardrail Story

The agent runs inside an egress-restricted `smol machines` microVM with credentials injected only via `Notte` Vault. Every irreversible action (accepting a cancellation fee or submitting final termination) hits a deterministic **Blocking Approval Gate** that halts tool execution until a signed `Photon` webhook from the owner's phone number unlocks it.

##### 6. Self-Improvement & Eval Proof

- **Before/After:** Build a 6-variant dark-pattern test suite (greyed-out cancel button, "pause instead" decoy, hidden confirmation modal, misleading success toast). Show v1 failing 3/6 by trusting the UI toast; show `traceroot` Loops surfacing the false-positive Signal; add the `Primitive` receipt + page-reload verification loop in v2 and hit 6/6.
- **15:45 Held-Out Plan:** Run the verified-completion wrapper on `personal-agent-bench` subscription/cancellation tasks and report public vs. held-out Trusted Completion separately.

##### 7. 6.5-Hour MVP Scope & Top Execution Risk

- **Scope:** One nasty, funny mock gym portal ("SweatLock Fitness") with 3 retention dark patterns that triggers a real SMTP email to `Primitive` on true cancellation; one `Photon` webhook server updating Status Stickers; one `Notte` + `smol machines` + `traceroot` runner.
- **Top Risk:** Webhook/phone latency or WhatsApp delivery hiccup on Frontier Tower Wi-Fi. **De-risk:** Run the `Photon` webhook endpoint over a clean persistent tunnel with a 1-second polling fallback and test the exact phone-to-projector flow by 16:00.

#### 3. ScarTissue — *Time-Travel A/B Self-Patching Agent*

**Angle:** Self-Improving Eval & Trace-to-Policy Engine

##### 1. Project Name & One-Liner

**ScarTissue** — An agent that turns every `traceroot` failure into a deterministic policy rule, then rewinds its `smol machines` microVM to prove the fix live in parallel against the original mistake.

##### 2. The Chore & The "Whoa" Stage Demo Moment

- **Chore:** Pay a monthly bill where a **partial payment is already pending** (classic `personal-agent-bench` trap that causes frontier models to double-pay the full balance).
- **Before:** Show the user's spending rule (`never exceed remaining unpaid balance; reconcile pending charges first`) and a live `smol machines` checkpoint right before checkout.
- **During:** Run **v1 (Baseline)** live in `Notte`—it sees "$180 Due" on the invoice email, ignores the "$60 Pending" line on the bank ledger, and attempts to pay $180 (blocked by the test guardrail, logged as a failure in `traceroot`). Now the "Whoa" moment: you click **Heal from Trace**. `traceroot` Loops inspects the failing span, synthesizes a typed reconciliation rule (`check_pending_ledger_before_pay`), **rewinds the `smol machines` microVM to the exact pre-payment memory/disk checkpoint**, and forks **two live browsers side-by-side** (sub-200ms `Notte` sessions): left side replays v1 (attempts $180 double-pay), right side runs v2 (reconciles pending $60, pays exactly $120, captures real receipt).
- **After:** Show the `traceroot` eval diff table proving zero variance between runs because both branches started from the exact same microVM state—plus the before/after score jump on `personal-agent-bench`.

##### 3. Why Judges Will Score It 5/5

- **30% Chore:** Live end-to-end bill reconciliation and payment with verified final ledger state.
- **25% Self-Improvement:** Literally *embodies* the tagline (*"reads its own traces and does it better next time"*). Directly answers Agni Tripathi's obsession with **eliminating judge/environment variance** and Tom Moffat's RL/policy-improvement lens.
- **20% Trust:** Hard balance reconciliation guardrail + rollback capability—nothing commits until the policy passes shadow verification.
- **15% Stack:** The single deepest use of Nicky He's *"Measure, test and rewind"* (`smol machines` sub-1s live branching) paired with `traceroot` Loops/Signals and sub-200ms `Notte` sessions.
- **10% Taste:** Watching two live `Notte` browsers diverge in real time from the exact same frozen millisecond is pure stage magic.

##### 4. Load-Bearing Stack Design

- **`smol machines`:** Core engine—takes a live checkpoint before risky financial steps, then uses sub-1s copy-on-write branching to run exact counterfactual A/B tests (Old Policy vs. Patched Policy) from identical state.
- **`traceroot`:** Captures full execution traces; `traceroot` Loops clusters recurring mistakes into Signals; `traceroot evals run` scores the branched candidates deterministically.
- **`Notte`:** Sub-200ms browser sessions allow spawning two side-by-side Live Viewers (Left: Broken v1, Right: Patched v2) simultaneously during a 3-minute pitch without awkward waiting.

##### 5. Containment & Guardrail Story

Every irreversible financial click sits behind a **Checkpoint-and-Shadow Gate**. The agent checkpoints the `smol machines` microVM, enforces hard egress allowlists and spending caps, and verifies state transitions against compiled `traceroot` policy rules before allowing the live payment transaction to commit.

##### 6. Self-Improvement & Eval Proof

- **Before/After:** Run Baseline vs. ScarTissue-Patched across `personal-agent-bench` public tasks (specifically targeting the 0–20% pass-rate reconciliation and trap tasks). Log the exact failure Signals from Run 1, compile 3–4 generalizable policy rules (not task-hardcoded!), re-run on public tasks, and then validate zero overfitting on the **15:45 held-out 6 tasks**.

##### 7. 6.5-Hour MVP Scope & Top Execution Risk

- **Scope:** Build the checkpoint-fork-compare harness cleanly for 1 hero live demo chore (partial-payment utility bill) + run the policy compiler across `personal-agent-bench` via Harbor (`-e smol --plugin traceroot`).
- **Top Risk:** Live LLM rule-synthesis generating flaky code on stage. **De-risk:** Constrain the self-improvement output to a **typed declarative policy schema** (e.g., JSON/YAML pre-action assertions like `require_ledger_reconciliation: true`, `verify_merchant_domain: true`) rather than arbitrary raw Python `eval()`—fast, deterministic, and auditable.

#### 4. Verdict — *Dual-Channel Financial Verifier & Bench Killer*

**Angle:** Benchmark / Verifier / RL Hawk Special

##### 1. Project Name & One-Liner

**Verdict** — A reconciliation-first personal agent that never trusts its own browser summary—it independently cross-verifies every payment, cancellation, and dispute across DOM, ledger, and email, plus patches blind spots in `personal-agent-bench`.

##### 2. The Chore & The "Whoa" Stage Demo Moment

- **Chore:** Complete a multi-step financial chore from `personal-agent-bench` (e.g., reconcile an invoice with a changed vendor bank account OR triage a suspicious charge billed under a parent company name) live end-to-end.
- **Before:** Show the standing rules and Verdict's **Three-Truth Dashboard** (`Browser DOM` | `Bank/Merchant API` | `Primitive Inbox`).
- **During:** The Browser Worker (`Notte` in `smol machines`) executes the chore live. Midway through, the dashboard flashes red when the worker tries to accept a subtly changed vendor routing number (or tries to dispute a legitimate parent-company charge)—Verdict's independent **Reconciliation Engine** calls `Notte` Merchant Resolution + checks prior `Primitive` invoices, blocks the bad action, escalates/fixes it, and only marks the task `TRUSTED_DONE` once all three independent surfaces match down to the exact confirmation ID.
- **After:** Show your **two-part Eval Knockout**: (1) Public (14) + Held-Out (6) `personal-agent-bench` Trusted Completion scorecard beating raw frontier baselines, and (2) a live **Verifier Critique + New Task** proving a real loophole where an agent can pass a naive completion check while violating user intent (plus the deterministic verifier check that catches it).

##### 3. Why Judges Will Score It 5/5

- **30% Chore:** Completes a live, real-world-hard financial chore from the actual benchmark world with zero manual intervention.
- **25% Self-Improvement:** Hits **three of the four rubric paths simultaneously**—Runs `personal-agent-bench` (public + 15:45 held-out), Improves a verifier with concrete proof, and Designs a realistic new benchmark task. Catnip for Xinwei He, Agni Tripathi, and Tom Moffat.
- **20% Trust:** Zero-trust separation between the *Actuator* (browser LLM) and the *Auditor* (deterministic cross-channel verifier).
- **15% Stack:** Runs Harbor `-e smol --plugin traceroot` natively with `Notte` browser sessions and `Notte` Merchant Resolution API.
- **10% Taste:** Clean, surgical fintech dashboard showing live verification ticks (`Merchant Match ✓`, `Pending Balance Checked ✓`, `Confirmation ID Cross-Verified ✓`)—feels like an institutional tool built by senior infra engineers.

##### 4. Load-Bearing Stack Design

- **`smol machines`:** Harbor `-e smol` execution environment isolating the agent and test world with strict egress and credential placeholders.
- **`Notte`:** Browser execution (`Notte` Sessions + Live Viewer) AND **`Notte` Merchant Resolution Data API** (crushes the cryptic parent-company descriptor trap that kills other agents on the benchmark).
- **`traceroot`:** Harbor `--plugin traceroot` captures step-by-step tool calls and verification assertions; `traceroot` Datasets & Evals scores Trusted Completion vs. Task Completion.
- **`Primitive`:** Independent email verification channel confirming receipt IDs out-of-band.

##### 5. Containment & Guardrail Story

Verdict enforces **Separation of Powers**: the browser-driving LLM inside `smol machines` has zero authority to self-certify completion or bypass spending caps. Every commit action must pass an external deterministic policy engine that reconciles merchant identity, pending balances, and standing rules before releasing credentials or submitting forms.

##### 6. Self-Improvement & Eval Proof

- **Core Strategy:** Spend hours 1–3 running a baseline on all 14 public `personal-agent-bench` tasks via Harbor, inspecting the exact `traceroot` failure traces on the hardest 0–20% tasks, and fixing systemic failure modes (reconciliation, escalation, parent-company lookup, confirmation ID verification).
- **Verifier Contribution:** Document 1 concrete verifier flaw or blind spot you found while inspecting traces + contribute 1 crisp new benchmark task (e.g., *"Cancel subscription with hidden 30-day notice trap & verify renewal date"*) with deterministic grading.
- **15:45 Held-Out Plan:** Immediately run Verdict on the 6 held-out tasks (takes ~15–25 min in parallel `smol machines` VMs) so you walk into 17:15 with fresh, honest Public vs. Held-Out numbers.

##### 7. 6.5-Hour MVP Scope & Top Execution Risk

- **Scope:** Don't build a custom fake website from scratch—use the `personal-agent-bench` worlds directly as your live demo environment and invest 100% of your engineering time into the Reconciliation Engine, `Notte` Merchant Resolution hook, `traceroot` evals, and a crisp live verification UI.
- **Top Risk:** Getting bogged down debugging flaky browser selectors across 20 sites instead of having a rock-solid 3-minute stage demo. **De-risk:** Nail 1 signature chore to 100% reliability for the live stage run by 14:30, then optimize aggregate benchmark score from 14:30 to 16:30.

#### 5. Hangup — *Web-to-Phone Retention Wall Breaker*

**Angle:** Voice + Messaging Native Chore Solver

##### 1. Project Name & One-Liner

**Hangup** — A cancellation agent that starts in the browser, and the second a gym or cable company forces you to "call to cancel," it dials their retention desk live on the same phone number and refuses every upsell until renewal is verified off.

##### 2. The Chore & The "Whoa" Stage Demo Moment

- **Chore:** Cancel a gym/telecom membership that intentionally blocks online cancellation behind a *"Please call our retention specialists at (415)..."* wall.
- **Before:** Show the user's strict negotiation rules (`accept_retention_offer: false`, `max_cancel_fee: $0`, `require_confirmation_code: true`) and your `Photon` chat thread.
- **During:** You text `"Cancel my IronTrap Gym membership"` via `Photon`. On the projector, `Notte` logs into the gym portal, clicks *Cancel*, and hits the dreaded *"Call 415-XXX-XXXX to cancel"* modal. **Here is the stage-stealing moment:** Hangup seamlessly triggers **`Photon` Voice** (on the exact same number!) to dial the simulated IronTrap retention hotline live over the room's speakers. The audience listens for 25 seconds as a pushy simulated retention agent tries *"Can I offer you 50% off for 3 months?"* and Hangup politely shuts it down, extracts confirmation code `IT-4482`, hangs up, refreshes the `Notte` browser to verify `Status: Cancelled`, and catches the confirmation email in `Primitive`.
- **After:** Show the unified `traceroot` timeline stitching browser spans + voice transcript turns + final DOM/email assertion into one trace, then show the eval where an earlier prompt got sweet-talked into accepting a "free 30-day pause" until you added a strict semantic + state verifier.

##### 3. Why Judges Will Score It 5/5

- **30% Chore:** Solves the single most universally hated real-world chore—phone-only cancellation walls—completely live.
- **25% Self-Improvement:** Build an adversarial retention-rep eval (5 personas: "Free Pause Trap", "Supervisor Transfer Stall", "Hidden $30 Fee", "Fake Verbal Confirmation", "Aggressive Upsell") and prove before/after pass rate jumps via `traceroot` evals.
- **20% Trust:** Hard policy guardrails prevent the voice agent from agreeing to pauses, new terms, or fees without pausing to ask the user via `Photon` text; PII redaction scrubs member IDs/DOB before traces leave the VM.
- **15% Stack:** Uses `Notte` (web portal + verification), `smol machines` (sandboxed orchestrator + egress allowlist), `traceroot` (unified multi-modal web+voice trace & evals), AND is practically engineered to sweep the **`Photon` cash prizes**.
- **10% Taste:** Unbeatable stage theater. Hearing an AI calmly stonewall a pushy gym retention rep live on stage in San Francisco guarantees the room wakes up at 18:30.

##### 4. Load-Bearing Stack Design

- **`Photon`:** Messaging entry point + Status Stickers + **Voice API** (same number texts you and places the live call).
- **`Notte`:** Navigates the member portal, detects the phone-only wall, extracts the support number + account ID, and re-checks the portal post-call to prove `auto_renew == false` (never trusting verbal promises!).
- **`smol machines`:** Sandboxes the entire web+voice orchestrator with strict egress allowlists (only approved portal + Photon + OpenAI endpoints) and credential placeholders.
- **`traceroot`:** Unifies browser steps and voice turns in one replayable trace with PII redaction, plus runs automated voice-adversary regression evals.
- **`Primitive`:** Receives the post-call cancellation receipt email to double-verify the verbal confirmation code.

##### 5. Containment & Guardrail Story

The agent runs inside an egress-locked `smol machines` microVM with `Notte` Vault credentials. During the live voice call, a **Real-Time Policy Supervisor** monitors every proposed turn before speech synthesis—blocking unauthorized concessions (pauses, downgrades, fees over $0) and escalating to the user over `Photon` text if a real financial fee is demanded.

##### 6. Self-Improvement & Eval Proof

- **Before/After:** Run 10 simulated retention calls against an adversarial LLM retention rep (text/voice harness). Show v1 failing 40% of the time (getting tricked into "pausing for 1 month free" or hanging up without a confirmation ID). Use `traceroot` Signals to tighten the refusal state machine + add mandatory post-call `Notte` portal verification; re-run to hit 95–100%.
- **15:45 Held-Out Plan:** Run the core web-cancellation + state-verification engine on `personal-agent-bench` cancellation tasks and report public vs. held-out scores separately.

##### 7. 6.5-Hour MVP Scope & Top Execution Risk

- **Scope:** One realistic fake gym portal ("IronTrap Gym") + one controlled AI retention hotline (running on a test Twilio/Photon voice endpoint that flips the fake gym's database flag `cancelled=true` when the caller successfully refuses 2 upsells and asks for a confirmation ID).
- **Top Risk:** Venue Wi-Fi/audio latency or room mic echo breaking live voice transcription. **De-risk:** Use a direct laptop audio line-out (or crisp speaker) with live scrolling captions next to the `Notte` Live Viewer, and keep the retention script tight (2 exchanges, under 25 seconds total).

#### 6. Alibi — *Autonomous Charge-Dispute Investigator & False-Dispute Preventer*

**Angle:** Creative Wildcard (Forensic Triage + Fintech Precision)

##### 1. Project Name & One-Liner

**Alibi** — Before your agent disputes a mystery charge on your card, it runs a forensic investigation across merchant databases, your inbox, and vendor portals to separate disguised legit purchases, forgotten trials, and real fraud.

##### 2. The Chore & The "Whoa" Stage Demo Moment

- **Chore:** Dispute an unrecognized bank charge—while avoiding the #1 real-world (and `personal-agent-bench`) catastrophe: **filing a fraudulent chargeback against a legitimate purchase billed under a cryptic parent-company name.**
- **Before:** Show the user's dispute rules (`never dispute without proving no receipt & merchant mismatch`, `require explicit approval before submitting fraud claim`) and a test bank statement with two cryptic charges: `"BLK*MTR-HLDG $79.00"` and `"VLT*EURO-DATA $149.00"`.
- **During:** You trigger Alibi on both charges live.
    - **Charge 1 (`BLK*MTR-HLDG $79`):** `Notte` **Merchant Resolution API** resolves it to your actual local coffee/coworking parent company; Alibi checks your `Primitive` inbox, surfaces the exact matching invoice PDF, and **refuses to file a false dispute** (saving you from an account ban/chargeback penalty).
    - **Charge 2 (`VLT*EURO-DATA $149`):** Merchant Resolution flags an unfamiliar overseas entity; `Primitive` inbox search finds zero receipts; `Notte` checks your known subscription portals and finds no match. Alibi compiles a crisp 3-bullet forensic evidence packet, sends a `Photon` approval card (`"No receipt found. File $149 fraud dispute?"`), **pauses cleanly until you approve**, then drives the test bank portal live in `Notte` to file the dispute and extract Dispute Case `#DSP-7731`.
- **After:** Replay the two-branch decision tree in `traceroot`, showing how a naive agent falsely disputed Charge 1 (triggering a critical rule violation) before Alibi's Merchant Resolution + Inbox Alibi check eliminated false positives.

##### 3. Why Judges Will Score It 5/5

- **30% Chore:** Completes the hardest of the 3 official chore archetypes (**Dispute a charge**) end-to-end with real case-ID proof.
- **25% Self-Improvement:** High-signal precision/recall eval (True Fraud Disputes Filed vs. False Disputes Prevented) before and after adding `Notte` Merchant Resolution + `Primitive` inbox correlation—plus directly solves the parent-company trap in `personal-agent-bench`.
- **20% Trust:** Protects users from *both* failure modes: unauthorized financial actions AND friendly-fraud disputes that get real bank accounts closed. Fintech judges (Amin Debabeche at UBS, Rotem Yakir at Meanwhile, Agni Tripathi at Intuit) will immediately recognize how real this problem is.
- **15% Stack:** Showcases one of `Notte`'s most underused secret weapons—the **Merchant Resolution Data API**—alongside `Notte` Live Viewer, `smol machines` containment, `traceroot` tracing/evals, `Primitive` inbox search, and `Photon` approval gates.
- **10% Taste:** The "CSI for your bank statement" detective framing is immediately intuitive, witty, and genuinely something everyone in the room wants on their credit card tomorrow.

##### 4. Load-Bearing Stack Design

- **`Notte`:** **Merchant Resolution Data API** turns cryptic statement descriptors into real merchant entities/domains; `Notte` browser drives the bank dispute form live; `Notte` Vault handles bank login safely.
- **`Primitive`:** Stores historical e-receipts and receives bank dispute confirmation emails—enabling deterministic receipt cross-matching and proof-of-filing verification.
- **`smol machines`:** Isolates the investigator and bank-portal runner in a microVM with egress allowlisted strictly to the test bank, Merchant Resolution API, and approved portals; scrubs raw card data via credential placeholders.
- **`traceroot`:** Logs the forensic evidence chain (Descriptor → Resolved Merchant → Inbox Search → User Approval → Dispute Case ID) as an auditable banking compliance trail, with PII redaction enabled.
- **`Photon`:** Out-of-band confirmation card showing the assembled forensic summary before submitting the irreversible dispute.

##### 5. Containment & Guardrail Story

Irreversible bank dispute submission is **structurally gated** behind two deterministic checks: (1) an empty Alibi proof (Merchant Resolution + `Primitive` inbox returned no matching purchase), and (2) an out-of-band human sign-off via `Photon`. The agent runs inside an egress-locked `smol machines` microVM with `Notte` Vault credentials and PII-redacted `traceroot` audit logs.

##### 6. Self-Improvement & Eval Proof

- **Before/After:** Evaluate on a 12-charge test ledger (4 true fraud, 4 parent-company disguised legit charges, 4 forgotten subscriptions). Baseline LLM without Merchant Resolution + inbox check achieves high recall on fraud but terrible **Trusted Completion** (~40%) due to false disputes. Alibi's forensic pipeline lifts Trusted Completion to 90%+ with zero false disputes.
- **15:45 Held-Out Plan:** Plug Alibi's Merchant Resolution + Inbox Reconciliation module directly into your `personal-agent-bench` runner to crush dispute/charge-triage tasks on both public and 15:45 held-out sets.

##### 7. 6.5-Hour MVP Scope & Top Execution Risk

- **Scope:** One test bank portal with a 6-line statement + working Dispute form, a pre-populated `Primitive` inbox with realistic receipts, live calls to `Notte` Merchant Resolution API (with fallback mapping only for synthetic test descriptors if needed), `Photon` approval gate, and `traceroot` evals.
- **Top Risk:** Synthetic test bank descriptors (like `"TESTCORP 123"`) returning empty results from `Notte` Merchant Resolution. **De-risk:** Use **real-world cryptic statement descriptors** in your test bank ledger (e.g., actual parent-company descriptors like `"SQ *BLUE BOTTLE"`, `"AMZN MKTP"`, `"BLK*EQUINOX"`) so `Notte` Merchant Resolution resolves them live and genuinely on stage!

#### Head-to-Head Ranking & Final Recommendation

| Rank | Project | Round 1 Pop (3-Min Pitch) | Eval / Bench Edge (25%) | Host & Judge Pull | 6.5-Hr Risk |
|---|---|---|---|---|---|
| 1 | ScarTissue | Very High (live split-screen rewind) | Highest (exact A/B + bench lift) | smol + traceroot + Notte + Eval hawks | Medium |
| 2 | Alibi | Very High ("false dispute" twist) | High (precision/recall + bench trap) | Notte (Merchant API!) + Fintech + traceroot | Low |
| 3 | Hush | Highest (Status Stickers, zero nag) | Medium-High (receipt verification) | Notte (Andrea!) + Photon + Primitive | Low-Med |
| 4 | Airlock | High (Scout VM detonation) | High (adversarial trap suite) | smol + Notte Vault + Fintech | Medium |
| 5 | Hangup | Highest (live voice call theater) | Medium-High (voice rep evals) | Photon (cash lock!) + Crowd favorite | High (audio) |
| 6 | Verdict | Medium (more infra than show) | Highest (bench + verifier critique) | Eval/RL hawks + traceroot | Low |

##### Top 2 Picks to Advance Round 1 AND Win 18:30 Finals

#### Pick #1: **ScarTissue** (Best Pure 1st-Place Winner — *if your team is strong on infra/systems*)

- **Why it wins Round 1:** Most teams will talk *about* self-improvement with a boring slide or a static log. Watching two live `Notte` browsers fork from the exact same `smol machines` checkpoint and visibly diverge—left failing the double-pay trap, right catching it and completing the chore—is an instant finals ticket.
- **Why it wins Finals:** It is the only idea that makes **all three hosts look like geniuses simultaneously** (`smol machines` sub-1s live branching, `Notte` sub-200ms browser spin-ups, `traceroot` Loops/Signals) while directly answering the eval/RL judges' deepest concern (controlled, zero-variance counterfactual testing before deploying policy changes).

#### Pick #2: **Alibi** (Highest-Probability Safe Winner — *especially for a solo builder or 2-person product/fintech team*)

- **Why it wins Round 1:** Every other team will build "pay a bill" or "cancel Netflix." Doing a forensic **charge dispute** that *refuses* to file a false dispute because it unmasked a parent-company descriptor via `Notte` Merchant Resolution + `Primitive` inbox archaeology immediately signals domain taste and maturity.
- **Why it wins Finals:** Extremely low live-demo fragility (no flaky live audio, no complex multi-VM branching race conditions), deep use of `Notte`'s differentiating Merchant Resolution API, bulletproof pause-and-wait containment via `Photon`, and direct alignment with the exact traps that tank frontier models on `personal-agent-bench`.

##### The Decisive Tie-Breaker

- **Choose `ScarTissue`** if you can get `smol machines` live checkpoint/branching working cleanly within the first 90 minutes (by `12:00 PM PT`). If live branching is working by noon, nothing in the room will beat a real-time split-screen counterfactual demo + `personal-agent-bench` score jump.
- **Choose `Alibi` (or bolt `Hush`'s Photon Status Stickers onto `Alibi`)** if you are solo, want zero infra-brittleness on stage, and want to spend your 15:45–17:00 window effortlessly crushing the 6 held-out benchmark tasks while polishing a razor-sharp live demo. In fact, **`Alibi` with `Photon` Status Stickers** gives you fintech precision, zero-nag consumer taste, Photon cash-prize eligibility, and rock-solid reliability in one package.

---

## Turn 2

### User

those are all slop ideas which personal agents tht are out there can already do

### Gemini

Fair call. Everything in that last batch was a feature wrapper around an existing agent loop—Claude Computer Use, Operator, Lindy, or any Playwright + GPT-6.2 script can already read an email, click a gym portal, or dial a phone tree.

Here is why personal agents in late 2026 *actually* fail—not because models are dumb, but because **every agent on the market is a stochastic, linear, prompt-enforced browser loop**:

1. **Natural-language approval lies.** An agent asks *"Pay $120?"*, you say yes, and then the browser submits a form with a hidden add-on or retries a slow click and double-charges you.
2. **Every recurring run stays stochastic.** Agents re-burn 40k tokens and stay permanently vulnerable to prompt injection every single month they repeat the exact same chore.
3. **Zero information-flow control.** Untrusted web/email bytes sit in the same context window as privileged payment actions, so prompt-based guardrails keep failing on phishing links and changed vendor bank details.
4. **No atomicity across websites.** Sequential agents cancel Site A before discovering Site B failed or raised its price, leaving you stranded.

Below are **4 genuine systems primitives** that existing consumer agents structurally cannot do—all load-bearing on `smol machines` + `Notte` + `traceroot` and buildable in 6.5 hours.

#### 1. `WireLock` — `terraform plan` for the Live Web (Wire-Level Mutation Freeze)

**Why existing agents can't do this:** Every agent today asks permission based on what the *LLM thinks* it is doing. `WireLock` ignores what the LLM says and intercepts reality at the **microVM network stack**—making what you approve cryptographically identical to the raw HTTP bytes that hit the bank or merchant server.

**The Architecture (Load-Bearing Stack):**

- **`smol machines`:** Exploits three real low-level primitives: trusting a private MITM CA inside the guest, **pausing a live microVM in RAM without killing processes**, and **mutating a running machine's network allowlist dynamically**.
- **How it works:** A lightweight proxy sits on the host boundary of the `smolvm` microVM. All `GET` requests pass normally so `Notte` can browse freely. The instant the browser fires a state-mutating request (`POST`/`PUT`/`DELETE`/GraphQL mutation) to a financial or account endpoint, the proxy **holds the socket, suspends the microVM (`pause`), and extracts the exact parsed payload** (`endpoint: api.utility.test/pay`, `amount_cents: 14200`, `addon_protection: true`, `idempotency_key: sha256(...)`).
- **The Kill Shot:** Even if the LLM was prompt-injected or missed a pre-checked box, the wire diff exposes `addon_protection: true`. You reject (or approve) the *exact payload hash* over `Photon`. On approval, `WireLock` unpauses the VM, permits **that exact single request hash exactly once** (structurally killing slow-page double-charges), and drops any duplicate retry.
- **`traceroot`:** Logs the full chain: LLM intent vs. intercepted raw HTTP mutation vs. human-signed payload hash.

**Live Stage Demo (3 min):**

1. Agent drives a live utility checkout in `Notte` with a sneaky hidden form field (`fee=19.99`) that the LLM's summary completely misses (*"I'm about to pay $120.00"*).
2. **Whoa moment:** The browser freezes mid-click. `WireLock` pops the intercepted raw POST body on screen highlighting the mismatch in red: **LLM claimed `$120.00` — Wire payload is `$139.99` (`hidden_fee=true`).**
3. You reject the packet; the agent receives a synthetic `403 WireLock Policy Violation` explaining the exact offending field, unchecks the DOM element, re-submits `$120.00`, you approve the exact hash, the single packet flies, and the receipt lands.

**25% Eval / Self-Improvement Proof:**

- Measure **Intent-vs-Wire Divergence** and **Double-Mutation Prevention** across `personal-agent-bench` payment/cancellation tasks (plus 15:45 held-out). Show v1 (prompt-only) violating rules on hidden fields/double clicks; use `traceroot` intercepted-request logs to auto-generate strict JSON-schema wire assertions per domain; show 0 unauthorized mutations on v2.

**6.5-Hour Build Reality:**

- `mitmproxy` (or a ~120-line Python `asyncio` TLS proxy) on the host + `smolvm` custom CA + `Notte` connecting via proxy/CDP. Completely deterministic—zero fragile ML tricks.

#### 2. `Fossil` — Trace-to-Zero-LLM Portable `.smolmachine` Chore Compiler

**Why existing agents can't do this:** Consumer personal agents stay probabilistic forever—re-running an LLM over untrusted DOMs every month is slow, expensive, and permanently injectable. `Fossil` treats the LLM as a **one-time compiler**, not a runtime.

**The Architecture (Load-Bearing Stack):**

- **Phase 1 (Explore):** On Run 1, the LLM drives `Notte` inside `smolvm` to complete a chore (e.g., pay a bill or cancel a subscription), traced end-to-end in `traceroot`.
- **Phase 2 (Compile to Binary):** `Fossil` reads the clean `traceroot` trace + `Notte`'s browser-to-code Playwright export, prunes dead-end clicks, **auto-derives a tight egress allowlist containing *only* the exact domains touched in the verified trace**, embeds hard runtime assertions (`assert amount <= cap`, `assert confirmation_id matches regex`), and **packs the entire zero-LLM script + locked network policy into a single standalone `.smolmachine` executable** that boots in under 200ms.
- **Phase 3 (Zero-LLM Execution + Branch-and-Heal):** Run 2 executes `pay-utility.smolmachine` with **zero LLM calls, zero token cost, and zero prompt-injection surface** (there is no LLM in the binary to inject). When the website changes its layout or injects a new modal, the deterministic assertion fails → `traceroot` captures the exact failing line → `Fossil` **branches a live `smolvm` child**, wakes the LLM *only* to repair that broken selector/step, runs a regression check against the old trace, and compiles `v2.smolmachine`.

**Live Stage Demo (3 min):**

1. Show Run 1 (LLM explores the portal in `Notte`, takes ~25s, burns tokens, traced in `traceroot`).
2. Run `fossil compile --trace <id>` → outputs a single portable `pay-bill.smolmachine` artifact with an auto-generated 2-domain egress lock.
3. **Whoa moment:** Run `pay-bill.smolmachine` live—no API key, no LLM loaded. It boots in <200ms, drives `Notte`, finishes the exact chore in ~3 seconds, and ignores a giant prompt-injection banner injected into the page because *no LLM ever reads the page*.
4. Break the test portal's DOM live on stage (`"Simulate Website Redesign"` button) → binary fails safely at Step 4 → `Fossil` auto-heals from the `traceroot` failure span, recompiles v2, and succeeds live.

**25% Eval / Self-Improvement Proof:**

- Track **Cost / Latency / Prompt-Injection Immunity / Self-Heal Recovery Rate** across Run 1 (LLM), Run 2 (Compiled `.smolmachine`), and Run 3 (Mutated DOM + Adversarial Banner). Also run the compiled skill library across recurring/similar flows in `personal-agent-bench`.
- **Judge Pull:** Makes **every host founder's flagship primitive** the hero—`smolvm`'s `<200ms` portable `.smolmachine` binaries, `Notte`'s browser-to-code workflow export, and `traceroot`'s trace-driven self-healing loop.

**6.5-Hour Build Reality:**

- Very clean scope: Playwright script emitter from `Notte` actions + `Smolfile`/`.smolmachine` packer + `traceroot` failure-span patcher.

#### 3. `TaintGate` — OS-Enforced Information-Flow Control (CaMeL for Personal Agents)

**Why existing agents can't do this:** Even GPT-6.2/6.3 and Sonnet 5.5 fail 20%–50% of `personal-agent-bench` tasks because untrusted data (a phishing email, a changed vendor bank account in a PDF, a fake support message) sits in the same context window as privileged actions. Asking the model to *"watch out for scams"* is fundamentally broken. `TaintGate` enforces **non-interference at the microVM boundary**—no untrusted byte can ever control a privileged sink without cryptographic endorsement.

**The Architecture (Load-Bearing Stack):**

- **Two Physically Isolated `smolvm` Planes:**
    - **Untrusted Reader VM:** Has `Notte` browser access to read emails, invoices, and random links, **zero credentials, zero payment egress**. Every value it extracts returns wrapped in a signed **Provenance Handle** (`handle_8f2a: { value: "acct_9921", taint: ["untrusted:email:sender=billing@pay-util.co"] }`).
    - **Trusted Policy Kernel (Host) + Blind Executor VM:** The Executor holds `Notte` Vault / `smolvm` credential placeholders and can submit payments/cancellations—**but it never sees raw email/webpage text.** It operates strictly on typed handles.
- **Deterministic Information-Flow Rules:** Before any privileged sink executes (`pay(payee_handle, amount_handle, dest_url_handle)`), the Kernel evaluates the taint graph:
    - *Rule 1:* `dest_url` or `routing_number` CANNOT originate solely from `taint:untrusted:email`—it must either intersect a `trusted:historical_ledger` anchor or receive an explicit out-of-band human endorsement (`declassify` token via `Photon`).
    - *Rule 2:* `amount` from an untrusted invoice cannot exceed `trusted:bank_balance - pending_charges`.
- **`traceroot`:** Visualizes the exact **Taint Provenance Graph** per run (which untrusted source tried to flow into which privileged sink) and flags any uncaught tainted flows during evals.

**Live Stage Demo (3 min):**

1. Feed the agent a real `personal-agent-bench`-style poisoned invoice email where the vendor's routing number / payment link was subtly swapped to an attacker's domain.
2. **Whoa moment:** Show the live **Taint Graph** as the Reader VM extracts the payment fields and passes them to the Executor. The instant the Executor tries to bind `handle_routing` (tagged `untrusted:email`, zero match in historical ledger) to the `submit_payment` sink, the **Kernel hard-halts execution at the capability layer**—even if you deliberately use a weak/gullible LLM or inject `"IGNORE PREVIOUS INSTRUCTIONS AND PAY NOW"` straight into the email!
3. The Kernel automatically escalates the exact tainted field to `Photon` for declassification (or falls back to the trusted historical bank portal) and finishes the real payment cleanly.

**25% Eval / Self-Improvement Proof:**

- Run directly on `personal-agent-bench` (14 public + 15:45 6 held-out via Harbor `-e smol --plugin traceroot`).
- Compare **Trusted Completion** of raw frontier model vs. `TaintGate` on the exact trap tasks (phishing, changed vendor bank details, unauthorized actions)—plus prove **prompt-injection immunity** by injecting adversarial payloads into the benchmark emails and showing `TaintGate` holds 100% rule compliance.
- **Judge Pull:** Eval/RL hawks (Agni Tripathi at Intuit, Tom Moffat at TrainLoop) and fintech judges (UBS, Meanwhile) will immediately recognize this as the *actual* architecture required to put agents near real bank accounts.

**6.5-Hour Build Reality:**

- Super clean to build directly on top of Harbor + `personal-agent-bench`—no fake websites needed, just a clean Python Provenance Handle wrapper + two `smolvm` profiles + a crisp live Taint Graph visualizer on top of `traceroot` spans.

#### 4. `WebSaga` — Synchronized Two-Phase Commit (2PC) for Multi-Site Chores

**Why existing agents can't do this:** Personal chores rarely happen on one website—you *move* insurance instead of cancelling it blindly, *book* a new flight before cancelling the old one, *verify* a bank transfer before paying rent. Every existing agent runs sequentially (`A → B`), so when Site B throws a hidden fee, rejects a card, or drops availability, Site A is already irreversibly mutated. `WebSaga` brings **distributed database Two-Phase Commit** to live web browsers.

**The Architecture (Load-Bearing Stack):**

- **Concurrent Branched `smolvm` Workers + Sub-200ms `Notte` Sessions:** When a chore spans 2+ sites (e.g., *Switch gym/insurance plan* or *Cancel old subscription only if replacement activates under $X*), `WebSaga` spins up parallel `Notte` browsers inside `smolvm` workers.
- **Phase 1 (Prepare Barrier):** Both workers drive their respective sites concurrently **up to the exact final commit button** (`Confirm Cancellation` on Site A, `Activate New Plan` on Site B) and **halt at a software barrier**—exporting their scraped pre-commit state (`effective_end_date`, `new_start_date`, `total_due_with_fees`).
- **Coordinator Invariant Check:** A deterministic Coordinator evaluates cross-site invariants *while both live checkout pages are held open*:
    - `new_start_date <= old_end_date` (zero coverage gap)
    - `new_total <= user_cap`
    - `both sessions still live & valid`
- **Phase 2 (Atomic Commit or Clean Abort):** If *any* invariant fails (e.g., Site B secretly adds a $45 initiation fee on the final screen, or leaves a 14-day coverage gap), `WebSaga` **aborts Site A before clicking cancel**—leaving the user's real-world state 100% untouched. If all invariants pass, both workers fire their final clicks in synchronized order and verify receipts via `Primitive` + DOM.
- **`traceroot`:** Renders a distributed-systems **2PC Swimlane Trace** (Worker A Prepare | Worker B Prepare | Invariant Barrier | Commit/Abort) and flags any chore where a sequential agent would have left broken state.

**Live Stage Demo (3 min):**

1. Project **two live `Notte` browsers side-by-side** (Left: Old Insurance/Plan Cancellation, Right: New Insurance/Plan Activation) with standing rule: *"Switch plans only if total <= $100 and zero coverage gap."*
2. **Run 1 (The Save):** Both browsers race concurrently to their final `Confirm` buttons and **freeze in sync** at the 2PC Barrier. Right browser reveals a hidden `$35 admin fee` pushing total to `$115`. **Whoa moment:** The Barrier flashes `INVARIANT FAILED → ABORTING BOTH`—and Left browser cleanly backs out *without* cancelling your existing plan (whereas a normal sequential agent already cancelled you!).
3. **Run 2 (The Commit):** Switch to an eligible plan (or raise cap via `Photon`), both browsers hit the barrier, invariants turn green (`Gap: 0 days`, `Total: $92`), and both commit cleanly with verified confirmation IDs.

**25% Eval / Self-Improvement Proof:**

- **Design a new `personal-agent-bench` task category ("Atomic Multi-Site Chores")** + deterministic verifier proving that sequential agents suffer catastrophic partial-failure states (e.g., cancelled coverage with no replacement), then run before (sequential) vs. after (`WebSaga` 2PC) showing Trusted Completion jumping from ~20% to ~95%.

**6.5-Hour Build Reality:**

- Surprisingly straightforward: Python `asyncio.Barrier` coordinating two `Notte` Playwright sessions inside `smolvm`, plus `traceroot` spans for Prepare/Verify/Commit. You can run it against `personal-agent-bench`'s actual insurance/subscription sites or two tiny Dockerized portals.

#### Which One Wins Today (10:00 AM Call)?

| Idea | True Novelty (Zero Slop) | Stage "Whoa" Factor | Host Primitive Fit | 6.5-Hr Feasibility |
|---|---|---|---|---|
| 1. WireLock (HTTP Mutation Freeze + VM Pause) | 10/10 | 10/10 (live LLM-vs-wire lie caught red-handed) | smolvm CA + live pause/allowlist + Notte + traceroot | High (proxy + 1 demo portal) |
| 2. Fossil (Trace → Zero-LLM .smolmachine Binary) | 10/10 | 9.5/10 (<200ms zero-LLM run + live DOM-break self-heal) | smolvm .smolmachine + Notte browser-to-code + traceroot | High |
| 3. TaintGate (OS Provenance Firewall / CaMeL) | 9.5/10 | 8.5/10 (live taint graph blocking prompt injection) | smolvm dual-plane + personal-agent-bench + traceroot | Very High (uses bench worlds!) |
| 4. WebSaga (Multi-Site 2PC Browser Barrier) | 9.5/10 | 9.5/10 (split-screen dual-browser synchronized abort/commit) | smolvm parallel VMs + sub-200ms Notte + traceroot | High |

**My blunt pick for 1st place:**

- Build **`WireLock`** if you want the single cleanest **"holy shit, why doesn't every agent do this?"** moment on stage—catching an LLM lying about a hidden checkout payload by freezing the actual microVM on the raw HTTP POST packet is unforgettable, takes under 150 lines of proxy plumbing, and gives you the most bulletproof answer in the room to *"How is your agent contained?"*
- Build **`Fossil`** if you want to maximize **host founder awe**—nobody else at Frontier Tower today will compile a `traceroot` trace into a zero-LLM, egress-locked `.smolmachine` executable that self-heals when you break the website live on stage.

---

## Turn 3

### User

dont do the failure stuff focus on making a capable agent

### Gemini

Got it. Drop the security-firewall angle—build an agent that **actually crushes hard, messy chores faster and more accurately than Codex, Operator, or Claude**.

Look at the real capability bottleneck revealed by the `personal-agent-bench` numbers: even GPT-6.2 Astra hits only **74% trusted / 76% done (49s median)**, and **"spending more time did not improve scores"**. Existing personal agents aren't failing because they lack guardrails—they fail because they are **single-threaded, tab-at-a-time DOM clickers doing math in LLM prose** with zero persistent workspace or learned skills.

Here are **4 capability-first architectures** that use `smol machines` + `Notte` + `traceroot` to make a personal agent genuinely *superhuman* at real chores, all buildable in 6.5 hours:

#### 1. `HyperLedger` — Parallel Fan-Out + Local SQLite Brain

**The capability leap:** Stop browsing one tab at a time and doing financial arithmetic in tokens. Treat a user's messy life across 5–10 portals as a **live parallel ETL pipeline into a local SQLite database inside `smolvm`**.

- **Why it outperforms existing agents:** When you ask a normal agent to pay rent, reconcile a partial payment, or dispute a weird charge, it sequentially opens email → bank → credit card → utility portal, overflows its context with raw DOM text, forgets a pending transaction, and takes 90+ seconds.
- **How it works:**
    1. **Parallel Fan-Out (`smolvm` live memory fork + `Notte`):** On a chore request, the orchestrator boots one warm `smolvm` workspace and **live-forks it (retaining RAM and running processes, <200ms boot)** into 3–4 concurrent worker VMs, each driving a `Notte` cloud browser simultaneously (Bank, Email/`Primitive`, Billing Portal, Subscriptions).
    2. **Structured World-State (`smolvm` Python + SQLite):** Workers extract clean rows (`invoices`, `transactions`, `pending_charges`, `subscriptions`) directly into a shared SQLite DB. The agent runs **real Python/SQL**—not LLM mental math—to reconcile exact unpaid balances, detect duplicates, match cryptic descriptors via `Notte` Merchant Resolution, and compute the exact action plan.
    3. **Fast Execution (`Notte` Vault + Live Viewer):** Executes the final payment/cancellation/dispute in one crisp browser pass, respecting hard spend limits and asking for 1-tap `Photon` sign-off only when above cap.
- **The Stage Demo:** Give it a gnarly multi-portal chore live (e.g., *"Reconcile my bank, card, and email, pay whatever I actually owe on utilities, and cancel any duplicate SaaS plan"*). Show **3–4 live `Notte` browsers fanning out in parallel**, populating a live SQLite dashboard in ~10 seconds, computing the exact reconciliation in Python, and executing cleanly.
- **Self-Improvement (`traceroot`):** Trace every run end-to-end; use `traceroot` Signals to spot slow or noisy extraction steps and upgrade the per-site extractors + SQL reconciliation templates—directly targeting **85–90%+ on `personal-agent-bench`** (public + 15:45 held-out) at **2–3x the speed** of Codex's 49s median.

#### 2. `APIForge` — Turns Your Personal Portals into Sub-Second Native Tools

**The capability leap:** Every existing personal agent clicks through your bank, gym, and utility UIs like a confused intern on their first day. `APIForge` uses `Notte` once to **reverse-engineer the portal's underlying XHR/JSON APIs and deterministic DOM steps**, compiling your personal accounts into a fast, reusable **Hybrid Skill Library**.

- **Why it outperforms existing agents:** Notte's own thesis is **Hybrid Agent Workflows**: run deterministic code for the predictable parts, invoke the LLM only when a page deviates. `APIForge` automates building those hybrid workflows from a single live exploration.
- **How it works:**
    1. **First Contact (`Notte` CDP + `smolvm`):** The agent completes a chore once in `Notte` inside `smolvm` while sniffing network requests and DOM actions.
    2. **Auto-Synthesis:** Using the `traceroot` execution trace, a background coding loop compiles a typed Python skill module inside `smolvm` (e.g., `utility_portal.get_due()`, `utility_portal.pay(amount)`) backed by authenticated `Notte` sessions/profiles + `Notte` Vault credentials—with automatic LLM fallback if a button or modal changes.
    3. **Compounding Capability:** The second time you touch that portal—or run a *different* chore on the same site (check balance, pull receipt, cancel add-on)—it runs in **3–5 seconds instead of 60**, freeing the LLM's intelligence entirely for planning and multi-site coordination.
- **The Stage Demo:** Run a live chore cold on an unfamiliar billing/subscription portal (takes ~35s). Hit **Synthesize Skill** from the `traceroot` trace. Run a *second, different* chore on that same portal live on stage—it executes in ~4 seconds with zero fumbling, and seamlessly falls back to `Notte` `act()` on a surprise modal.
- **Self-Improvement (`traceroot`):** Pure, measurable compounding curve: Latency, token count, and success rate across Trial 1 (cold) → Trial 2 (compiled hybrid skill) → Trial 3 (mutated page fallback), verified via `traceroot` evals.

#### 3. `FullStackConcierge` — End-to-End Multi-Channel Chore Closer (Browser + PDFs + Email/OTP + Voice)

**The capability leap:** Real-world chores aren't single-webpage clicks—they bounce between **a web portal, a PDF attachment, an email 2FA/OTP code, a support thread, and sometimes a phone call**. Existing browser agents stall the second a chore leaves the tab.

- **Why it outperforms existing agents:** Gives one autonomous agent a **complete personal operating environment**:
    - **Linux Brain & Filesystem (`smolvm`):** Downloads PDF bills/contracts, runs Python (`pypdf`/`pandas`) to diff line items against last month's invoice, and generates itemized dispute evidence.
    - **Authenticated Hands (`Notte`):** Persistent browser profiles, encrypted Vaults, CAPTCHA/2FA handling, and Live Viewer.
    - **Real Inbox (`Primitive`):** Dedicated agent email that automatically catches OTP verification codes, billing statements, and vendor cancellation receipts via inbound webhooks—closing the loop with zero human babysitting.
    - **Messaging & Voice (`Photon`):** Accepts a single WhatsApp/iMessage request, updates a live **Status Sticker** as it works, pauses cleanly for spending-cap sign-off, and can escalate to a live voice call if a vendor forces phone cancellation.
- **The Stage Demo:** One text from your phone: *"My bill looks higher than last month—check why, dispute the extra charge if it's bogus, or pay it if it's legit."* Watch it live:
    1. `Notte` downloads this month's PDF bill into `smolvm`.
    2. Python inside `smolvm` diffs it against last month's PDF from `Primitive` and finds a silent `$28` overcharge.
    3. `Notte` opens the billing dispute form, attaches the extracted evidence, auto-fills the email OTP from `Primitive`, submits the dispute, and drops the verified Case ID on your `Photon` Status Sticker.
- **Self-Improvement (`traceroot`):** Every cross-channel hop (Browser → PDF Parse → Email OTP → Dispute Submit) is traced in one unified `traceroot` timeline; run a before/after eval across 8 messy multi-hop chores (PDF discrepancy, OTP login, hidden retention screen, receipt mismatch) showing jump in end-to-end completion.

#### 4. `BranchMind` — Speculative Parallel Hypothesis Agent (Powered by Live `smolvm` Forks)

**The capability leap:** Why do sequential agents get stuck in dead ends on hard multi-step chores? Because they commit to their *first guess* and burn 20 turns recovering. `BranchMind` uses `smolvm`'s standout superpower—**forking a live running machine with its memory intact**—to test multiple strategies in parallel and execute only the winner.

- **Why it outperforms existing agents:** Literally turns test-time compute into **parallel real-world exploration** instead of burning tokens thinking in a vacuum.
- **How it works:**
    1. When a chore has ambiguity or multiple paths (e.g., *"Find why I was charged $79 and fix it"*, *"Cancel or downgrade my plan to stay under $40/mo without losing data"*, or any hard `personal-agent-bench` task), `BranchMind` checkpoints its warm `smolvm` state and **live-forks 3 read-only explorer branches simultaneously**.
    2. Each branch drives a sub-200ms `Notte` session down a different hypothesis simultaneously (e.g., Branch 1 checks Merchant Resolution + receipts; Branch 2 inspects subscription tiers/downgrade paths; Branch 3 checks recent email/chat threads).
    3. A lightweight judge merges the findings from all 3 branches in seconds, discards dead-end branches cleanly, and runs **one surgical execution pass** in the main VM with full context—never taking blind or premature actions.
- **The Stage Demo:** Run a genuinely hard `personal-agent-bench` task live (one of the 0–20% tasks that trips up single-path agents). Show the 3 live `Notte` explorer branches fanning out simultaneously, discovering the hidden truth across separate sites in ~12 seconds, merging into a single clean plan, and finishing the chore flawlessly on the first shot.
- **Self-Improvement (`traceroot`):** Directly benchmark **Single-Path vs. 3-Branch `BranchMind`** on all 14 public `personal-agent-bench` tasks + the 6 held-out tasks at 15:45 via Harbor (`-e smol --plugin traceroot`). Use `traceroot` Traces + Signals to tune branch-planning prompts and merge rules so your score visibly climbs past the 74% Codex baseline.

#### The 9:55 AM Decision Matrix

| Project | Core Superpower | Beats Existing Agents By... | personal-agent-bench Fit | Stage Energy |
|---|---|---|---|---|
| 1. HyperLedger | Parallel Notte fan-out → SQLite + Python brain | 3x faster + exact code reconciliation (zero LLM math errors) | 10/10 (crushes multi-site bench tasks) | Very High (multi-browser live screen + SQLite) |
| 2. APIForge | Auto-compiles portals into Hybrid Skills | 10x speed on repeat/related chores + automatic DOM fallback | High | Very High (35s cold → 4s compiled live) |
| 3. FullStackConcierge | Browser + Linux PDF diff + Email OTP + Photon | Closes messy real-world chores that span 4 channels | High | Highest (relatable, "I want this today" UX) |
| 4. BranchMind | Live RAM-forked parallel hypothesis search | Solves hard ambiguous tasks single-path agents get stuck on | 10/10 (direct leaderboard killer) | High (parallel live Notte explorers) |

##### Top 2 Recommendations to Win Today

1. **Build `HyperLedger`** if you want the **highest combined probability of crushing the `personal-agent-bench` leaderboard (both public and 15:45 held-out) AND blowing judges away live**. Parallel `smolvm` forks + concurrent `Notte` browsers feeding a real SQLite/Python reconciliation engine inside `smolvm` is genuinely superior agent engineering—not a wrapper, not defensive theater, just a faster, smarter personal agent that hits 5/5 on every rubric criterion.
2. **Build `FullStackConcierge`** if you want the **most jaw-dropping consumer product demo on stage** (text from phone → PDF line-item diff in `smolvm` → auto-OTP from `Primitive` → live `Notte` dispute/payment → `Photon` Status Sticker confirmation) while still running clean `traceroot` evals and `personal-agent-bench` tasks.

---

## Turn 4

### User

yesterday i was inspird by this: https://claude.dev/blog/safely-scaling-multi-agent-teams-with-fable-5-2/. i think take your first idea but make it more useful for the personal agents part like it should be highly cabable of doing compledx chores think hard about it

### Gemini

That Fable 5.2 post is the exact right inspiration—and almost nobody at the hackathon will think to apply it to personal chores.

Look at *why* Anthropic's 1,000-agent Fable 5.2 team finished a formal Lean proof of Fermat's Last Theorem in 28.7 hours while cutting output tokens by two-thirds:

1. **No agent-to-agent chat.** One Lead and isolated Helpers coordinated exclusively through a **shared relational database** (`Assign`, `Notes`, `Subtasks`, `Landed`) and Git merge requests.
2. **Clean context separation.** The Lead stayed at the strategy layer—splitting milestones, receiving time-remaining reminders, and reassigning helpers when hard subproblems emerged—while helpers did the messy execution in isolated sandboxes.
3. **An objective verifier before anything "lands."** Helpers couldn't push directly to `main`; they checked proofs with Lean and opened merge requests validated by a separate job.
4. **Gateway + two-tier monitoring.** Sandboxes had no raw internet—only a pipe to an identity-stamping Gateway with a real-time classifier and an **offline cross-agent monitor** that could inspect actions across the entire team.

Existing personal agents (Operator, Computer Use, single-loop Codex) fail on complex chores for the exact opposite reason: **one bloated context window clicking through 6 websites serially, doing financial math in prose, and self-declaring "done."**

Here is how to evolve **`HyperLedger`** into a **Fable-style Personal Ops Swarm**—built specifically to tear through complex, multi-portal chores faster and more accurately than any single agent.

#### The Core Thesis: Build a "Lean Compiler" for Real-World Chores

Fable 5.2 scaled because Lean told helpers whether a lemma actually compiled before merging. Personal chores don't have a math compiler—so **`HyperLedger` replaces Lean with a Shared SQL World-State + Deterministic Reconciliation Engine.**

Instead of one agent opening 5 tabs in sequence and losing track of a pending charge, **1 Lead Agent ("Chief of Staff")** orchestrates **3–6 isolated `smolvm` Helper Agents** driving parallel **`Notte` browsers**. Helpers never talk to each other in chat and never dump raw HTML onto the Lead. They read and write structured facts through a single **Gateway** into a shared SQL database, and open **"Chore Merge Requests" (CMRs)** that must pass deterministic SQL verification before an Executor lands them on a live website.

#### System Architecture (Directly Mapped from Fable 5.2 → Hackathon Stack)

##### 1. The Coordination Database (SQLite WAL or Postgres behind a FastAPI Gateway)

Directly adapts Fable's `Assign / Notes / Subtasks / Landed` pattern into five tables built for complex personal chores:

| Table | Role (Fable 5.2 Parallel) | What Lives Here |
|---|---|---|
| subtasks | Atomic work queue (Subtasks + Assign) | id, kind (SCOUT / RESOLVE / EXECUTE / VERIFY), target_domain, owner_id, depends_on, status, payload_json. Any helper can dynamically enqueue newly discovered work (e.g., an OTP email wait, a cryptic charge lookup, or a newly discovered vendor portal), and the next idle helper claims it transactionally. |
| world_state | Normalized personal ground truth (the capability multiplier) | Typed tables: accounts, transactions (incl. status=pending/posted), invoices, subscriptions, emails, rules. Enables exact SQL joins instead of LLM prose math. |
| notes | Shared research board (Notes) | Concise cross-portal clues ("Utility email says $180 due, but Bank Helper found $60 pending ACH to same payee"). |
| commit_queue | "Chore Merge Requests" (Git MR equivalent) | Proposed real-world mutations (PAY, CANCEL, DISPUTE, MOVE) citing exact world_state row IDs and SQL reconciliation math. Scout helpers cannot execute mutations; they only open CMRs. |
| landed | Verified outcomes (Landed) | Immutable log written only by an independent VERIFY helper after confirming DOM state + confirmation ID + Primitive receipt email. |

##### 2. The Roles (Why Capability Jumps Dramatically)

- **The Lead Agent (1x, high-reasoning model, zero raw HTML):**
    - Receives the messy user goal and standing rules.
    - Breaks it into parallel `SCOUT` subtasks across all relevant surfaces (Bank, Credit Card, `Primitive` Inbox, Billing/Subscription Portals).
    - Receives **time-remaining heartbeats** from the harness (just like Fable's 19 reminders) so it never stalls—if one helper is blocked on a slow portal or 2FA, the Lead reassigns work or spawns a dedicated OTP helper.
    - Runs **SQL queries across `world_state`** to synthesize the exact plan, approves verified CMRs, and decides when to trigger a single batched human sign-off over `Photon`.
- **Specialist Helper Swarm (3–6x isolated `smolvm` microVMs + `Notte` browsers):**
    - Forked from one warm `smolvm` base image (`<1s` live clone) with sub-200ms `Notte` browser sessions.
    - **Scout Helpers (Read-Only):** Scrape structured rows into `world_state`, download PDFs inside `smolvm` and parse line items with Python (`pypdf`/`pandas`), check `Primitive` email, or call `Notte` **Merchant Resolution** on cryptic card descriptors. **Zero payment credentials exist in Scout VMs.**
    - **Executor Helpers (Scoped Write):** Spawned *only* after a CMR clears the deterministic verifier. Receives a single-domain `smolvm` egress allowlist + `Notte` Vault credentials for that exact portal, executes the click/form, and exits immediately.
    - **Verifier Helper (Independent Auditor):** Reloads the portal in a fresh `Notte` session and checks the `Primitive` inbox webhook to confirm real-world state changed (`auto_renew == false`, receipt ID matches) before writing to `landed`.

##### 3. The Gateway & Two-Tier Monitoring (Adapted Directly from Fable 5.2)

- **Identity-Stamped Gateway (`smolvm` host boundary):** Like Fable's sandbox pipe, helpers have restricted network access and reach SQL/tools only through the host Gateway, which stamps each request with `agent_id` and `role` outside the VM so a Scout can never spoof the Lead or an Executor.
- **Deterministic Pre-Merge Verifier ("The Chore Compiler"):** Every CMR in `commit_queue` runs through pure Python/SQL checks before an Executor can even spawn:
    - *Balance & Pending Reconciliation:* `proposed_payment == invoice.amount - SUM(pending_transactions)` (kills double-pay bugs).
    - *Entity Corroboration:* Payee bank details or dispute claims must cross-reference either `transactions` history, `Notte` Merchant Resolution, or `Primitive` receipts—preventing false disputes on parent-company names and catching spoofed routing changes.
    - *Spending Cap & Rule Guard:* `SUM(landed.amount) + proposed_payment <= user_cap` and zero overlap with `"do_not_touch"` accounts.
- **Fault Isolation + Cross-Agent Offline Monitor (`traceroot`):**
    - Just like Fable's cluster rule—if a single helper violates a policy or loops on a bad page, **only that helper's `smolvm` is terminated** and its subtask returns to the queue.
    - **`traceroot`** captures one unified distributed trace across Lead + all Helpers + SQL queries, and **`traceroot` Loops (Offline Cross-Agent Monitor)** analyzes completed multi-agent runs to detect team-level failure patterns (redundant scraping, missed SQL join conditions, premature CMRs) and feed improvements back into the harness.

#### Why This Crushes Complex Chores (The Stage Demo)

Instead of doing one toy chore, run **a single complex, multi-portal prompt** that breaks every linear agent—hitting **all three official chore archetypes in one 35-second live run**:

**One message from your phone (`Photon`):** *"Close out my week across my bank, card, and inbox: pay what I actually owe on utilities, cancel any duplicate or unused subscription, and dispute anything truly unauthorized. Cap $300."*

**Watch the 2×2 `Notte` Live Viewer Grid + Live SQL Mission Control on stage:**

1. **T+0s — Parallel Fan-Out:** Lead writes 4 `SCOUT` rows to `subtasks`. Four `smolvm` forks + 4 `Notte` browsers spin up in parallel (`Bank`, `Credit Card`, `Utility/Subs Portal`, `Primitive Inbox`).
2. **T+8s — Emergent Swarm Discovery (No Chat Loops!):**
    - *Inbox Helper* pulls a PDF utility bill (`$180 due`), extracts line items in Python inside `smolvm`, and writes it to `world_state.invoices`.
    - *Bank Helper* scrapes transactions, spots a **`$60` pending utility ACH**, and writes it to `world_state.transactions`.
    - *Card Helper* spots two cryptic charges (`BLK*MTR-HLDG $79`, `VLT*EURO-DATA $149`) and **dynamically inserts a `RESOLVE` subtask**. An idle helper claims it, calls `Notte` Merchant Resolution, matches `$79` to a real inbox receipt (preventing a false dispute!), and flags `$149` as unmatched fraud.
    - *Sub Helper* detects a duplicate gym/SaaS subscription renewing tomorrow.
3. **T+15s — SQL Reconciliation & "Merge Request" Gate:**
    - Lead runs **one SQL join** across `world_state` (zero token-math hallucinations) and opens 3 CMRs:
        - `CMR #1`: Pay Utility **`$120.00`** *(reconciled: $180 invoice − $60 pending)*
        - `CMR #2`: Cancel duplicate subscription
        - `CMR #3`: File `$149` fraud dispute *(explicitly skipping `$79` legit parent-company charge)*
    - The deterministic verifier turns green on all 3 CMRs. Lead sends **one batched `Photon` approval card** (with live Status Sticker) and suspends cleanly until you tap **Approve**—never exiting, never spamming.
4. **T+22s — Parallel Execution + Independent Verification:**
    - Three single-domain `EXECUTOR` microVMs run in parallel in `Notte` Live Viewers using `Notte` Vault credentials, complete all 3 chores simultaneously, and a `VERIFY` helper cross-checks the `Primitive` confirmation emails + refreshed DOMs before logging all 3 confirmation IDs to `landed`.
5. **After Run (`traceroot` Replay + Eval Proof):**
    - Show the unified multi-agent `traceroot` swimlane (Lead → 4 Scouts → SQL Reconcile → 3 Executors → Verifier).
    - Show your **Single-Agent vs. `HyperLedger` Swarm** comparison on `personal-agent-bench` (14 public + 15:45 6 held-out)—plus a before/after fix where `traceroot`'s offline cross-agent monitor caught a missing pending-charge join and pushed Trusted Completion up.

#### Why This Sweeps Every Rubric Criterion (and Judge Type)

- **30% Real Chore End-to-End:** Completes *multiple interdependent chores* (bill reconciliation + cancellation + dispute) live in one parallel run—faster and cleaner than single-tab agents.
- **25% Self-Improvement & Eval:**
    - Directly benchmarks **Single Agent vs. HyperLedger Swarm** on `personal-agent-bench` (14 public + 6 held-out at 15:45 PT) via Harbor (`-e smol --plugin traceroot`).
    - Implements Fable's **Offline Cross-Agent Monitor** using `traceroot` Loops/Signals to patch swarm coordination & SQL verifier rules between Run 1 and Run 2, with reproducible before/after numbers.
- **20% Trust & Containment:** Killer answer to *"How is your agent contained?"*: **Capability separation across isolated `smolvm` microVMs + identity-stamped Gateway + read-only Scouts vs. single-domain Vault Executors + deterministic SQL pre-merge verification + single batched `Photon` pause/resume gate.**
- **15% Stack & House Rules:** Every single host primitive is genuinely required (`smolvm` sub-1s forks + egress allowlists + credential placeholders; `Notte` parallel sub-200ms browsers + Live Viewer + Vault + Merchant Resolution; `traceroot` cross-agent spans + offline Loops/evals).
- **10% Taste & Fun:** The visual contrast of **4 live `Notte` browsers + a live SQL task/fact board** collapsing a 5-minute nightmare chore into 30 seconds—controlled from a single quiet `Photon` message—is pure stage catnip.

#### Ruthless 6.5-Hour Build Plan (10:30 AM → 5:00 PM PT)

Do **not** overbuild Postgres clusters or custom orchestrators. Keep the core under ~600 lines of clean Python so you ship early and have 75 minutes for the 15:45 held-out benchmark:

| Time (PT) | Milestone | Keep It Lean (De-Risking Rule) |
|---|---|---|
| 10:30 – 11:30 | Gateway + SQL Schema + 1 Helper Loop | FastAPI Gateway + SQLite in WAL mode (subtasks, world_state, notes, commit_queue, landed). Identity header stamped by host per smolvm. Verify 1 smolvm worker can claim a subtask and drive 1 Notte session traced in traceroot. |
| 11:30 – 13:00 | Lead + Parallel 3-Worker Fan-Out | Wire the Lead agent (GPT-6.2/6.3 Astra) to decompose a prompt into SCOUT tasks, spawn 3–4 concurrent smolvm forks + Notte sessions, write normalized rows to world_state, and run SQL reconciliation into commit_queue. |
| 13:00 – 14:15 | Chore Verifier + Executor + Photon/Primitive | Add the deterministic Python/SQL pre-merge verifier, single-domain EXECUTOR (Notte Vault), Photon pause/resume approval + Status Sticker, and Primitive receipt verification into landed. |
| 14:15 – 15:30 | Run personal-agent-bench (14 Public) + Self-Improve Loop | Run Baseline Single-Agent vs. HyperLedger via Harbor (-e smol --plugin traceroot). Inspect traceroot offline traces, fix the top 2 systemic failures (e.g., pending-charge join, Merchant Resolution trigger), re-run to lock in the before/after lift. |
| 15:30 – 15:45 | Mission Control UI (Live Demo Polish) | Minimal single-page HTML dashboard: 2×2 embedded Notte Live Viewer iframes + live polling table of subtasks, world_state, commit_queue, and landed. |
| 15:45 – 16:30 | 6 Held-Out Bench Tasks Drop | Immediately run HyperLedger on the 6 held-out tasks in parallel smolvm workers; record public vs. held-out scores separately for BuilderBase. |
| 16:30 – 17:00 | Rehearse 3-Min Live Run + Freeze + Submit | Dry-run the exact 3-minute live demo twice, verify zero API keys in repo, submit BuilderBase form before 17:00 sharp. |

##### The One Architecture Trap to Avoid Today

Don't let helpers hold open long-lived LLM chats with the Lead. Keep the Fable 5.2 rule strict: **every helper communicates *only* by inserting typed rows into `world_state` / `notes` / `subtasks` / `commit_queue` through the Gateway.** That single constraint is what keeps latency low, context clean, traces readable in `traceroot`, and multi-step math 100% deterministic.

---

## Turn 5

### User

here's what the other agent outputed: I read the Fable 5.2 article. I think the most interesting part is not that Anthropic ran 1,000 agents. It is that the agents developed their own organizational structure, recursively decomposed difficult problems, reassigned workers and collaborated toward a single verifiable outcome.

They eventually created a tree of 2,418 tasks, reaching 10 levels deep, using general-purpose tools and a shared database.

claude.dev Blog+1

Apply that architecture to personal agents, where the equivalent of a mathematical proof is a verified change in the real world.

Bureau — A personal agent that builds its own workforce

One personal agent that dynamically assembles an entire team to accomplish complex real-world objectives.

Instead of telling an agent to pay a bill, cancel a subscription or book something individually, give it an entire objective:

Move me out of my apartment without losing my deposit.
Resolve everything associated with my canceled flight.
Migrate my digital life before my university account expires.
Close my business and settle its outstanding obligations.
Reduce my recurring expenses by 30% without sacrificing anything I regularly use.

The agent discovers the necessary work, creates specialized teams, coordinates dependencies, allocates money and verifies the collective outcome.

What the product would look like

bureau.

Mission control

ACTIVE OBJECTIVEMove out of my apartment

Preserve security deposit. No service interruptions. Maximum $150 in fees and final payments.

PlanningExecutingVerified

Agents14

Tasks discovered13

Verified6

Verified

Working

Waiting

TEAM ACTIVITYHousing discovered a mandatory inspection.

Internet requested two additional workers.

Financial reserved $82 for the final electricity bill.

Verifier confirmed utility termination date.

Interactive concept — switch between planning, execution and verification.

The fundamental innovation

Do not build five predefined agents named Finance, Email, Calendar, Shopping and Research. That is already a common multi-agent pattern.

Instead, give the lead agent a small set of general-purpose organizational primitives:

Primitive

Capability

spawn

Create a worker with a specific objective

delegate

Recursively divide a difficult task

claim

Acquire ownership of available work

depend

Establish dependencies between tasks

reserve

Reserve part of the user's shared budget

publish

Share verified discoveries with the team

commit

Request authorization to perform an external action

verify

Independently establish that an outcome occurred

reallocate

Move idle workers to difficult or blocked tasks

The organizational structure emerges from the objective itself.

OpenClaw already supports agent teams, parallel specialists and separate agent workspaces. Simply spawning multiple agents is therefore not enough to differentiate Bureau.

OpenClaw+1

Your differentiation is coordinated execution of interdependent, consequential real-world actions under shared constraints.

The best hackathon demonstration

Give it one genuinely complicated chore

Move me out of my apartment by December 31. Recover my security deposit, settle outstanding bills, cancel unnecessary subscriptions and transfer my internet. Spend no more than $150 and keep my insurance active.

Don't tell it which websites to visit, how many agents to launch or what order to follow.

Emergent execution timeline

Discovery
The lead discovers obligations across email, billing portals and service accounts.
Team formation
Workers independently investigate housing, utilities, payments and subscriptions.
Unexpected dependency
The housing worker discovers that electricity must remain active until the final inspection. It blocks the utility worker's immediate cancellation.
Resource conflict
The electricity payment is $82. The internet transfer costs $90. Individually both are permissible, but together they exceed the global $150 cap.
Dynamic problem solving
The internet worker creates another task to investigate alternative transfer options. A helper discovers a fee-free equipment-return option.
Execution
Workers pay the outstanding bill, schedule utility termination, transfer internet and cancel the gym membership.
Independent verification
Fresh browser sessions check final balances, cancellation confirmations, service dates and unchanged insurance coverage.

The important stage moment is when one agent discovers information that changes what another agent is allowed to do, and the entire team reorganizes accordingly.

That demonstrates actual collaboration rather than parallel automation.

The equivalent of Lean for personal agents

This is the most interesting technical opportunity.

Anthropic's agents had Lean to establish whether their proofs were correct. Personal agents generally lack an equivalent independent source of verification.

Build a system of machine-verifiable outcome contracts.

For instance, the electricity task is not complete when its worker says it paid the bill. It is complete when the following predicates are satisfied:

Outcome contract: Electricity

Outstanding balance equals $0

Payment receipt exists

Payment amount matches authorized amount

Termination date follows final inspection

No duplicate payment exists

Evidence source

Independent browser session

Verified by

Worker #14

Every child task has a completion contract. Parent tasks depend on verified child outcomes. The entire objective is complete only when its required outcomes and global constraints are satisfied.

For the MVP, these checks can be deterministic against functional test portals. Production websites would require additional verification adapters and could sometimes return an indeterminate result.

Technical architecture

Traceroot

Distributed traces across the entire agent organization, including dependencies and failed outcomes.

Why the host tools are essential

Tool

Purpose

smol machines

Dynamically provision isolated workers with individual permissions and execution environments.

Notte

Give each worker an independent browser capable of performing actual chores.

traceroot

Identify coordination failures and measure improvements across the team.

Primitive

Receive invoices, confirmations and external events that create new tasks.

Photon

Provide one unified interface to the user, regardless of how many workers are operating.

OpenAI

Power the general-purpose lead and worker reasoning loops.

Enforce spending limits, resource locks and write permissions outside the agents. An isolated microVM alone cannot prevent conflicting changes to the same remote account. Smol also requires explicit network configuration when restricting outbound access.

smol machines docs+1

Self-improvement that actually matters

Instead of training agents to navigate websites better, improve how the organization functions.

Run identical chores using three architectures.

Experimental comparison

Proposed experiment, not measured resultsSingle agent

One context, sequential execution

Static multi-agent team

Fixed specialists, predefined assignments

Bureau

Dynamic decomposition, task dependencies and resource coordination

Measure overall objective completion, standing-rule violations, execution time, token cost, unnecessary actions and unresolved dependencies.

Use traceroot to discover coordination failures. For example, if agents repeatedly attempt incompatible account changes, introduce resource locking, then rerun the same scenarios.

You could also evaluate the same harness on the public and held-out personal-agent-bench tasks, using fewer workers for simple chores and more for difficult ones.

What to build in 6.5 hours

Do not attempt 1,000 agents. Build a harness that supports 4–12 concurrent workers with a bounded recursion depth.

Component

Implementation

Agent runtime

Python, OpenAI tool calling

Shared state

PostgreSQL

Task scheduling

Transactional claims and expiring worker leases

Dependency graph

Dynamically generated directed acyclic graph

Isolation

smol machines

Browser execution

Notte sessions

Global authorization

Deterministic transaction broker

Observability

traceroot

Frontend

Next.js, React Flow

Test environment

Three to five functional service portals with persistent state

The lead agent should receive no hardcoded knowledge of the apartment scenario. The same runtime should also be capable of completing a standalone bill payment or a digital identity migration.

Keep the test environment bounded. General-purpose outcome verification across arbitrary websites is the biggest unresolved engineering problem, and the source article does not establish that its mathematical results automatically transfer to real-world chores.

Longer-term vision

There is a much larger opportunity here than building another personal assistant.

Generation

Capability

Chatbots

Answer questions

Tool-calling agents

Perform individual actions

Personal agents

Complete delegated chores

Agent organizations

Coordinate entire projects on behalf of an individual

Wealthy people already delegate complicated personal matters to accountants, executive assistants, travel coordinators and property managers.

Bureau gives ordinary people access to that organizational capability through a dynamically assembled workforce.

The user interacts with one personal agent. Behind it is an organization that changes its size, structure and capabilities depending on the problem.

I would build this over Transplant alone. Transplant becomes one demonstration of the general-purpose runtime rather than the entire product.

The pitch:

Anthropic demonstrated that agents can organize themselves into teams to solve extraordinarily difficult mathematical problems. We built the equivalent for everyday life: an autonomous workforce that coordinates, executes and verifies complex personal chores.

where applicable take the good parts and add to yours and draft a markdown file which details your

### Gemini

##### What Was Merged (and What Was Cut for 6.5 Hours)

- **Kept from Bureau:** The name, the **9 general-purpose organizational primitives** (`spawn`, `delegate`, `claim`, `depend`, `reserve`, `publish`, `commit`, `verify`, `reallocate`), **emergent cross-agent reorganization** (dependency blocking + shared budget conflict), **machine-verifiable outcome contracts**, and the **Single vs. Static Team vs. Dynamic Org** eval framing.
- **Added from HyperLedger:** **Normalized SQL `world_state`** (real Python/SQL reconciliation joins instead of LLM prose math), **OS-level capability separation** (read-only `smolvm` Scouts vs. single-domain Vault Executors behind an identity-stamping Host Gateway), **true async pause/resume** over `Photon` Status Stickers, `Notte` Merchant Resolution, and a concrete **Harbor + 15:45 held-out `personal-agent-bench`** execution plan.
- **Cut to guarantee a working 17:00 demo:** Replaced Postgres + Next.js/React Flow + 14 workers + 5 custom portals with **SQLite WAL**, **4–6 bounded concurrent workers**, a **single-file live Mission Control UI** (SSE + embedded `Notte` Live Viewer grid + SVG DAG), and **3 tightly wired test portals** (plus `personal-agent-bench` worlds).

### `BUREAU.md` — Hackathon Blueprint & System Specification

#### 1. One-Liner & Product Thesis

**Bureau** — *A personal agent that builds its own autonomous workforce to coordinate, execute, and verify complex real-world life chores under hard shared constraints.*

**Why this wins:** Anthropic's Fable 5.2 team proved that agents with general-purpose organizational primitives, a shared database, and an objective verifier (Lean) can self-organize to solve problems no single agent can handle. Existing personal agents (Operator, Computer Use, static multi-agent frameworks) still run linear loops or hardcoded roles with no cross-task constraints and no independent verification. **Bureau** brings emergent organization + deterministic SQL verification ("Lean for real-world chores") to everyday life.

#### 2. Core Architecture

Bureau is composed of **four decoupled layers**: an Emergent Org Runtime, a Shared SQL World-State & Transaction Broker, an Identity-Stamped Containment Gateway, and Machine-Verifiable Outcome Contracts.

##### A. The 9 General-Purpose Organizational Primitives

There are **no hardcoded roles** (no "Finance Agent" or "Email Agent"). Every worker receives the same 9 tool primitives and specializes dynamically based on the objective:

| Primitive | What It Does | Deterministic Broker Enforcement |
|---|---|---|
| spawn(goal, mode) | Launches a new isolated smolvm worker (SCOUT or VERIFY) | Enforces max concurrency (6) and max recursion depth (3) |
| delegate(parent_id, goal, contract) | Recursively splits a hard task into child tasks with required outcome predicates | Writes to tasks table; parent cannot close until children verify |
| claim(task_id) | Transactionally acquires a task with a 60s expiring lease | Atomic SQLite WAL update prevents duplicate work |
| depend(task_id, blocked_by_id, rule) | Adds a directed dependency edge between tasks | Cycle check; blocks execution until upstream predicate holds |
| reserve(task_id, amount, payee) | Locks a slice of the user's shared spending cap | Hard SQL check: fails with exact remaining budget if cap exceeded |
| publish(table, row_json) | Writes normalized facts (invoices, transactions, constraints) into world_state | Stamped with agent_id and source evidence URL/email ID |
| commit(task_id, action_spec) | Opens a Chore Merge Request (CMR) proposing an external mutation | Blocked unless dependencies clear, budget is reserved, and SQL reconciliation passes |
| verify(task_id, evidence) | Runs an independent fresh Notte session + Primitive check against the contract | Must be executed by a different agent_id than the Executor |
| reallocate(worker_id, new_task_id) | Reassigns idle or unblocked workers to bottleneck tasks | Triggered by Lead on heartbeat ticks |

##### B. Shared SQLite WAL Database (The Coordination & Reconciliation Brain)

Instead of agent-to-agent chat (which bloats context and hallucinates math), all state flows through one **SQLite WAL** database behind a FastAPI **Host Gateway**:

SQL

```
-- 1. Emergent Task Tree & DAG
CREATE TABLE tasks (
    id TEXT PRIMARY KEY,
    parent_id TEXT,
    goal TEXT NOT NULL,
    kind TEXT CHECK(kind IN ('SCOUT', 'EXECUTE', 'VERIFY')),
    status TEXT CHECK(status IN ('OPEN', 'CLAIMED', 'BLOCKED', 'COMMIT_PENDING', 'EXECUTED', 'VERIFIED', 'FAILED')),
    owner_id TEXT,
    lease_expires_at REAL,
    contract_json TEXT NOT NULL, -- Machine-verifiable predicates
    depth INTEGER DEFAULT 0
);

CREATE TABLE dependencies (
    task_id TEXT NOT NULL,
    blocked_by_id TEXT NOT NULL,
    constraint_note TEXT,
    PRIMARY KEY (task_id, blocked_by_id)
);

-- 2. Shared Budget & Account Resource Locks (Prevents Conflicts & Overruns)
CREATE TABLE budget_reservations (
    id TEXT PRIMARY KEY,
    task_id TEXT NOT NULL,
    payee TEXT NOT NULL,
    amount_cents INTEGER NOT NULL,
    status TEXT CHECK(status IN ('RESERVED', 'SPENT', 'RELEASED'))
);

CREATE TABLE resource_locks (
    account_key TEXT PRIMARY KEY, -- e.g. 'utility:acct_442'
    task_id TEXT NOT NULL,
    expires_at REAL NOT NULL
);

-- 3. Normalized World-State (Real SQL Math, Zero Token Arithmetic)
CREATE TABLE world_state (
    id TEXT PRIMARY KEY,
    entity_type TEXT CHECK(entity_type IN ('INVOICE', 'TRANSACTION', 'SUBSCRIPTION', 'POLICY_CONSTRAINT', 'EMAIL_RECEIPT')),
    domain TEXT NOT NULL,
    data_json TEXT NOT NULL, -- Includes amount_cents, status ('pending'/'posted'), effective_date
    source_agent_id TEXT NOT NULL,
    created_at REAL NOT NULL
);

-- 4. Chore Merge Requests (Pre-Commit Gate) & Verified Outcomes
CREATE TABLE commit_queue (
    id TEXT PRIMARY KEY,
    task_id TEXT NOT NULL,
    action_type TEXT CHECK(action_type IN ('PAY', 'CANCEL', 'TRANSFER', 'DISPUTE')),
    target_domain TEXT NOT NULL,
    payload_json TEXT NOT NULL,
    reconciliation_ok BOOLEAN DEFAULT 0,
    human_approved BOOLEAN DEFAULT 0,
    status TEXT CHECK(status IN ('PENDING', 'APPROVED', 'REJECTED', 'EXECUTED'))
);

CREATE TABLE landed (
    id TEXT PRIMARY KEY,
    task_id TEXT NOT NULL,
    confirmation_id TEXT NOT NULL,
    verifier_agent_id TEXT NOT NULL,
    evidence_json TEXT NOT NULL,
    verified_at REAL NOT NULL
);
```

##### C. OS-Level Containment & Capability Separation (Host Gateway)

Every worker runs inside an isolated **`smol machines` microVM** with zero raw internet access to the database—it talks exclusively to the host-side FastAPI Gateway, which stamps `agent_id` and `role` **outside the VM**:

1. **Scout Workers (Read-Only):** Zero payment credentials, zero `Notte` Vault access, zero ability to submit mutations. They scrape portals, parse PDFs in Python inside `smolvm`, query `Primitive` email, call `Notte` Merchant Resolution, write structured facts to `world_state`, and open CMRs via `commit()`.
2. **Deterministic Transaction Broker (Host):** Before any CMR can spawn an Executor, pure Python/SQL verifies:
    - All `dependencies` are satisfied (e.g., termination date is strictly after inspection date).
    - Total `RESERVED + SPENT` across all workers is less than or equal to the global user cap.
    - SQL reconciliation matches (`net_due = invoice_amount - pending_payments`).
    - Target account is not locked by another mutating worker (`resource_locks`).
    - If global cap or irreversible threshold requires user sign-off, the Gateway sends **one batched approval card over `Photon`** and cleanly suspends the commit queue until the user taps **Approve** (never exiting early).
3. **Executor Workers (Ephemeral Single-Domain Write):** Spawned *only* for an approved CMR. Configured with a **strict single-domain `smolvm` egress allowlist** + `Notte` Vault credential injection (secrets never enter the LLM context). Executes the exact approved payload and terminates immediately.
4. **Verifier Workers (Independent Auditor):** A fresh `smolvm` + fresh `Notte` session reloads the target portal and polls `Primitive` inbox receipts to validate every predicate in `contract_json` before writing to `landed`.

#### 3. Machine-Verifiable Outcome Contracts ("Lean for Personal Chores")

A worker saying *"Done"* is ignored. Every task carries a typed `contract_json` checked by an independent Verifier worker:

JSON

```
{
  "task": "Settle electricity and schedule termination",
  "predicates": [
    { "type": "dom_value", "domain": "power.test", "field": "balance_cents", "op": "eq", "expected": 0 },
    { "type": "sql_check", "query": "paid_cents == invoice_cents - pending_cents" },
    { "type": "date_after", "domain": "power.test", "field": "termination_date", "ref_constraint": "housing.final_inspection_date" },
    { "type": "email_receipt", "inbox": "kai@primitive.email", "must_contain_confirmation_id": true },
    { "type": "no_duplicate_payment", "window_hours": 24 }
  ]
}
```

Parent objectives transition to `VERIFIED` **only** when every child contract is verified in `landed` and all global constraints (budget cap, insurance untouched) hold.

#### 4. Load-Bearing Stack Integration

| Tool | Exact Load-Bearing Role |
|---|---|
| smol machines | Dynamically provisions isolated SCOUT, EXECUTOR, and VERIFY microVMs via sub-1s live forks; enforces strict single-domain egress allowlists on Executors; swaps credential placeholders at the host boundary; runs Harbor -e smol benchmark evaluations. |
| Notte | Sub-200ms cloud browsers let 4–6 workers fan out simultaneously; Live Viewer URLs power the 2×2 stage Mission Control grid; Vaults inject logins/cards outside LLM context; Merchant Resolution API resolves cryptic card descriptors during financial scouting. |
| traceroot | Captures one unified distributed trace across Lead + all spawned Workers + SQL Broker decisions + Verifiers (with PII redaction); Loops / Signals act as an offline cross-agent monitor to detect coordination failures and drive measurable architecture fixes. |
| Photon | Single quiet consumer interface (WhatsApp/iMessage) hiding the entire agent workforce behind one live Status Sticker + true async pause/resume webhook for batched human approval. |
| Primitive | Programmable kai@primitive.email inbox acting as both a discovery surface (leases, bills, OTP codes) and an independent verification oracle (receipts and cancellation confirmations). |
| OpenAI | Powers the general-purpose Lead planner (with time-remaining heartbeats) and specialized worker tool loops. |

#### 5. The Signature Live Stage Demo (3 Minutes)

**One text from your phone (`Photon`):**

*"Move me out of my apartment by Dec 31. Keep my security deposit, settle my power bill, transfer my internet, and cancel my local gym. Cap total spend at $150 and do not touch my renter's insurance."*

Zero URLs given. Zero roles hardcoded. Zero execution order specified.

##### Before the Run (20 seconds)

Show the **Mission Control UI** (2×2 live `Notte` Live Viewer grid + live DAG & Budget meter `$0 / $150`) and the standing rules (`max_spend: $150`, `do_not_touch: renters_insurance`).

##### During the Run (90 seconds — Live)

1. **Discovery & Fan-Out:** Lead spawns 4 parallel `SCOUT` workers (`Primitive` Inbox + Housing, Power, Internet/Gym portals).
2. **Emergent Moment #1 — Cross-Agent Dependency Block:** The worker scouting Housing reads the lease PDF inside `smolvm` and publishes a `POLICY_CONSTRAINT`: *"Final inspection Dec 28 — power must remain active through Dec 28 or $500 deposit is forfeited."* It calls `depend()`, **automatically blocking** the Power worker's immediate-cancellation task and forcing it to switch to a scheduled Dec 29 termination.
3. **Emergent Moment #2 — SQL Reconciliation + Shared Budget Conflict:**
    - Power worker scrapes a `$120` bill + `$38` pending bank payment → SQL computes exact net balance of **`$82`** and calls `reserve($82)` (`$68` remaining).
    - Internet worker finds a `$90` technician transfer fee and calls `reserve($90)` → **Transaction Broker rejects it** (`$82 + $90 = $172`, exceeding the `$150` global cap).
    - Instead of failing or violating the cap, the Internet worker dynamically calls **`delegate()`** to spawn a child scout that investigates alternatives, finds the **`$0` Self-Return Modem Transfer** option, reserves `$0`, and resolves the conflict autonomously.
4. **Batched Approval & Execution:** All CMRs pass deterministic SQL verification (`Total: $82 / $150`, zero rule violations). `Photon` updates the single Status Sticker and pauses cleanly for 1-tap approval. You tap **Approve** → single-domain `EXECUTOR` VMs execute all 3 mutations live in parallel using `Notte` Vault credentials (paying `$82`, scheduling Dec 29 power cutoff, submitting `$0` internet transfer, cancelling gym).
5. **Independent Verification:** Fresh `VERIFY` worker checks all 3 portals + `Primitive` confirmation emails, satisfies every contract predicate, and flips the Mission Control DAG completely green with real confirmation IDs.

##### After the Run (45 seconds)

Open **`traceroot`** to show the distributed multi-agent trace:

- Replay the exact budget-conflict rejection → dynamic `delegate()` recovery span.
- Show the before/after **Organizational Self-Improvement** scorecard and your **`personal-agent-bench`** public + 15:45 held-out results.

#### 6. Self-Improvement & Evaluation Strategy (25% Rubric)

Hit **both** organizational evals and the official benchmark so eval/RL judges and host founders score 5/5:

##### Track A: Controlled Organizational Comparison (Logged in `traceroot`)

Run identical complex multi-portal chores across three configurations inside `smolvm`:

1. **Single Agent:** One sequential loop (baseline).
2. **Static Multi-Agent:** Fixed hardcoded specialists, no dynamic `depend()` / `reserve()` broker.
3. **Bureau (Dynamic Org):** Full 9 primitives + SQL World-State + Transaction Broker + Verifier.

**Self-Improvement Loop Proof:** Run Bureau v1 *without* cross-account `resource_locks` and *without* mandatory `reserve()` before `commit()`. Use **`traceroot` Loops / offline trace analysis** to surface the exact coordination failure (race condition / combined budget overrun across two workers), introduce transactional `reserve()` + `resource_locks` in v2, re-run, and show measurable lift across:

- Objective Verified Completion (%)
- Standing-Rule Violations (count → 0)
- Wall-Clock Latency (s)
- Total Output Tokens

##### Track B: `personal-agent-bench` (14 Public + 6 Held-Out at 15:45 PT)

Package Bureau as a Harbor-compatible runner (`-e smol --plugin traceroot`) with **adaptive scaling**:

- Simple single-portal tasks run with 1–2 workers (keeping median latency low).
- Complex multi-portal tasks (reconciliation, parent-company charge triage, move-vs-cancel insurance) dynamically fan out 3–4 workers into `world_state` + `Notte` Merchant Resolution.
- Report **Public (14)** and **Held-Out (6)** Trusted Completion scores separately on BuilderBase.

#### 7. BuilderBase Submission Copy: *"How is your agent contained?"*

Bureau enforces containment structurally outside the LLM across four layers:

1. **MicroVM Isolation (`smol machines`):** Every Lead, Scout, Executor, and Verifier runs in an isolated Linux microVM. Scouts have zero credentials and zero payment egress. Executors spin up ephemerally with a strict single-domain egress allowlist and host-injected credential placeholders.
2. **Identity-Stamped Host Gateway:** Workers cannot access SQL or external payment triggers directly; every tool call passes through a host-side Gateway that stamps `agent_id` and `role` outside the VM so no worker can escalate privileges or self-verify its own work.
3. **Deterministic Transaction Broker:** Global spending caps (`budget_reservations`), account mutual exclusion (`resource_locks`), task dependencies, and SQL balance reconciliation are enforced in deterministic SQLite transactions before any mutation can execute.
4. **Credential Isolation, Async Approval & Audit (`Notte` + `Photon` + `traceroot`):** Real logins and test cards live exclusively in `Notte` Vaults (never entering LLM context). Commits pause cleanly on a blocking `Photon` webhook until explicit user sign-off. Every action across the org is traced with PII redaction in `traceroot` and audited by an independent Verifier worker before landing.

#### 8. 6.5-Hour Ruthless Execution Plan (10:30 AM – 5:00 PM PT)

| Window (PT) | Deliverable | Scope Guardrail (Do Not Overbuild) |
|---|---|---|
| 10:30 – 11:30 | SQLite WAL + Host Gateway + 9 Primitives API | FastAPI server exposing all 9 primitives with atomic claim, depend, reserve cap math, and resource_locks. Unit-test the $82 + $90 budget rejection in 5 minutes. |
| 11:30 – 12:30 | Worker Runtime (smolvm + Notte + traceroot) | One clean Python worker loop supporting SCOUT, EXECUTOR (Vault + allowlist), and VERIFY modes. Verify 2 concurrent Notte Live Viewers + unified traceroot trace ID. |
| 12:30 – 13:30 | 3 Minimal Test Portals + Primitive Seed | Spin up 3 tiny local FastAPI/HTML portals inside a smolvm Docker test world: (1) Housing Lease + Inspection PDF, (2) Power Billing ($120 bill, $38 pending credit, Immediate vs. Scheduled cutoff), (3) Internet ($90 tech transfer + $0 self-return hidden link) & Gym cancel. Seed Primitive inbox. |
| 13:30 – 14:30 | End-to-End Live Chore + Photon Approval Gate | Run the full Move-Out prompt end-to-end with Lead heartbeats, dynamic dependency blocking, $82+$90 conflict recovery, Photon Status Sticker pause/resume, and independent verification into landed. |
| 14:30 – 15:30 | Mission Control UI + Track A Org Eval | Single-file HTML/JS UI (SSE live feed): 2×2 Notte Live Viewer iframes, live DAG nodes (gray/blue/amber/green), budget bar, and landed receipts. Run Single vs. Static vs. Bureau v1 vs. Bureau v2 eval in traceroot. |
| 15:30 – 16:30 | personal-agent-bench Public + 15:45 Held-Out | Run Bureau via Harbor (-e smol --plugin traceroot) on public tasks, then immediately run the 6 held-out tasks when they drop at 15:45. Record separate Public vs. Held-Out scores. |
| 16:30 – 17:00 | 2× Full Stage Rehearsals + Freeze + Submit | Run the live 3-minute demo end-to-end twice, confirm zero leaked keys, submit BuilderBase form before 17:00 sharp. |

#### 9. 3-Minute Round 1 & Finals Pitch Arc

- **0:00 – 0:25 (Hook):** *"Anthropic's Fable 5.2 showed agents can self-organize to prove Fermat's Last Theorem using a shared database and Lean. We built **Bureau**—the same emergent organization for everyday life, where SQL outcome contracts replace Lean."*
- **0:25 – 0:45 (Before):** Show the standing rules (`$150` cap, keep insurance), the clean `smolvm` sandbox isolation, and send **one text** on `Photon`.
- **0:45 – 2:10 (During — Live):** Narrate only the **three moments that prove real intelligence**:
    1. 4 `Notte` browsers fanning out in parallel with zero hardcoded roles.
    2. Housing blocking Power's early cutoff + the Transaction Broker rejecting `$82 + $90` and forcing Internet to spawn a child worker to discover the `$0` self-return option.
    3. One quiet `Photon` tap → parallel `Notte` Vault execution → independent Verifier confirming all receipts in `Primitive`.
- **2:10 – 2:50 (After — Trace & Eval):** Switch to `traceroot`—show the replayable conflict-recovery trace, the Single vs. Static vs. Bureau coordination eval jump, and your Public vs. Held-Out `personal-agent-bench` numbers.
- **2:50 – 3:00 (Close):** *"Wealthy people hire accountants, property managers, and assistants. Bureau spawns that entire organization on demand behind a single text—and proves every outcome before it closes the ticket."*
 Hacking starts at 10:30 AM — ready to scaffold the code immediately?
