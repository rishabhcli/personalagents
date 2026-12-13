# Event briefing (pasted into ChatGPT and Gemini as the first prompt)

You are brainstorming winning project ideas for an in-person hackathon happening TODAY (Sunday, Dec 13, 2026) in San Francisco. Think strategically like a repeat hackathon winner and a sharp product/infra founder.

Generate **original, high-conviction, non-generic project ideas** tailored strictly to the event context, stack, judging rubric, and what the hosts/judges actually want to see. Do NOT default to a generic "chat assistant that reads bills and asks 'approve?'" wrapper—other teams will build that, and it won't stand out.

---

## 1. Event Overview & Logistics
- **Event:** Personal Agents Hackathon (Frontier Tower, 995 Market St, San Francisco)
- **Hosts / Cohosts:** Three YC startups—**Notte** (browsers), **smol machines** (microVMs/sandboxes), and **traceroot** (tracing, evals, and the benchmark).
- **Supporter & Sponsors:** **OpenAI** (supporter, API credits), **Photon** (messaging/voice APIs, cash prizes), **Primitive** (programmable agent email). Powered by **BuilderBase**.
- **Schedule (PT):**
  - `10:00` Kickoff & stack walkthrough
  - `10:30` **Hacking starts**
  - `15:45` **6 held-out benchmark tasks released** for `personal-agent-bench` (75 min before freeze)
  - `17:00` **Code freeze & BuilderBase submission** (**~6.5 hours total build time**)
  - `~17:15` **Round 1**: Live pitches in 2 assigned rooms; top 3 from each room advance
  - `18:30` **Finals**: 6 finalists demo live on stage
  - `19:15` Deliberation & awards
- **Team Size:** Solo or up to 3 people.
- **Top Prizes:** 1st = Office hours with Jon Xu (YC GP) + $300 Photon cash + $5,000 OpenAI credits; 2nd = $200 Photon cash + $2,500 OpenAI credits; 3rd = $1,000 OpenAI credits.

---

## 2. The Challenge, Rules & Submission Requirements
- **Core Prompt (official):** *"Build a personal agent that completes a real chore. Show it working live and explain how you improved it."*
- **Official Tagline:** *"Build an agent that pays the bill, cancels your gym membership, and disputes the charge you never signed up for. Then it reads its own traces and does it better next time."*
- **Three Official Chore Archetypes** (your agent should nail at least one real chore end-to-end):
  1. **Pay a bill:** Verify the payee, amount, and spending limit; show the receipt.
  2. **Cancel a membership:** Confirm the subscription and verify that renewal is off.
  3. **Dispute a charge:** Identify the charge and show proof that the dispute was filed.
- **Hard Rules:**
  - Use **test accounts and simulated payments only** (set up your own demo environment or test sites).
  - Demo must run **live** on stage (no mocks or recorded-only demos).
  - **Use all three host tools (`smol machines` + `Notte` + `traceroot`) in the same replayable demo run.**
  - Keep API keys out of repos and recordings.
- **BuilderBase Submission Form Fields** (note what judges inspect before/between rounds):
  - Project name & one-liner
  - Demo video or live URL + GitHub repo link
  - Tools used
  - Bench result (optional; report public and held-out scores separately)
  - **"How is your agent contained?"**
- **Host-Recommended Live Demo Arc:**
  1. **Before the run:** Show the sandbox and the user's rules (including any spending cap).
  2. **During the run:** Let the agent drive the browser live; show the real outcome (e.g., receipt, cancellation confirmation, dispute filing).
  3. **After the run:** Replay a key decision in the trace; explain what failed before, what you changed, and how you verified the fix.

---

## 3. Exact Judging Rubric (Scored 1–5 per Criterion)
1. **30% — Real chore, done end to end:** Completes a real chore live without manual help, no mocks or recorded-only runs. Top score = full chore finished live.
2. **25% — Self-improvement & Evaluation:** Show compelling, reproducible evidence in ANY of these four paths:
   - *(Build)* Your own eval: define success, run before & after a fix, show measurable improvement.
   - *(Run)* `personal-agent-bench`: report scores (14 public tasks + 6 held-out tasks released at 15:45 PT, reported separately) and show rule compliance.
   - *(Improve)* Critique/improve a verifier: prove a task or grading flaw with a concrete example, or propose a better check and what it catches.
   - *(Design)* Design a new task: propose a realistic chore the benchmark misses, with rules and deterministic verification.
3. **20% — Trust & spending limits:** Safe by design with visible guardrails—test accounts or virtual cards, hard spend limits, confirmation gates, and an auditable trace.
4. **15% — Stack & house rules:** Visibly runs inside a `smol machines` microVM, drives a `Notte` browser, and is traced in `traceroot`—all three clearly used in one replayable run.
5. **10% — Taste & fun:** Polished, delightful, genuinely useful personal agent people would actually want to use, and fun to watch on stage.

---

## 4. What the Hosts & Judges Specifically Care About
- **Judging Panel Mix (14 judges):**
  - *Host founders/engineers:* Notte (Andrea Pinto, CEO; Leo Boesinger), smol machines (Nicky He), traceroot (Lucas Qiu; plus Xinwei He as main organizer/mentor). They reward **deep, load-bearing use of their newest primitives**, not token wrappers.
  - *Eval & RL hawks:* Agni Tripathi (Intuit Staff PM, AI Agents & LLM Systems—focuses on step-by-step trace grading, judge variance, rollback in financial flows; TurboTax/Credit Karma/QuickBooks domain) and Tom Moffat (TrainLoop Research Engineer—evals & RL).
  - *Fintech/Banking:* Amin Debabeche (UBS Tokyo), Rotem Yakir (Meanwhile).
  - *Product/Agent Builders:* Vincent Zhan (Astorie), Jaisal Ahmadullah (Alfred), Arjun Shah (Unify), Ming (Datumwell), Vivek Shukla (Xulux), Alberto Minghetti (Emli).
- **Direct Signals from Host Founders/Engineers:**
  - **Xinwei He (traceroot CEO):** *"An agent saying 'done' isn't proof it finished the job."* Cares deeply about final-state verification, rule adherence (asking before large payments, checking balances, avoiding scam links, citing real confirmation IDs), and closing the trace → improvement loop.
  - **GabrielDrapor (traceroot engineer):** Highlighted a major real-world pitfall: coding agents say they are *"waiting for your confirmation"* and then **exit immediately without waiting**. A real personal agent must ask, actually wait/listen for the reply, resume on confirmation, execute, and verify.
  - **Andrea Pinto (Notte CEO):** Publicly asked why personal agents fail at retention (*"tried all of them: instinct, muse, dots... none locked me in"*), hates AI slop, and hates agents *"texting me back to desperately seek my attention for a new prompt."* Values speed (Notte just reached sub-200ms browser start/teardown) and sharp consumer taste.
  - **Nicky He (smol machines):** *"Measure, test and rewind"*—fair A/B comparisons require branching variants from the exact same live checkpoint so only the intended change differs.
  - **Photon:** Wants agents users interact with naturally on WhatsApp/iMessage and watch complete real chores live on stage.

---

## 5. The Stack & High-Leverage Primitives
Hosts describe the core trio as **a body (`smol machines`), hands (`Notte`), and a conscience (`traceroot`)**:
- **smol machines (Body / MicroVM Sandbox):**
  - Isolated Linux microVMs (`smolvm`, Python/Node SDK, MCP server, Harbor `-e smol`).
  - **Egress allowlists** (DNS + connection blocking, plus refusal logs) so the agent can only talk to explicitly approved domains.
  - **Credential placeholders** (real API keys/tokens never enter the VM; the host swaps placeholders only on HTTPS requests to allowlisted hosts and scrubs responses).
  - **Sub-second live branching (`<1s` copy-on-write memory/process clones)** & checkpoints/rewind—ideal for safe rollbacks, sandboxing untrusted pages, or A/B testing two agent policies from the exact same state.
  - Docker Engine API support (run local test worlds inside isolated microVMs).
- **Notte (Hands / Real Browser):**
  - Remote stealth cloud browser with a **Live Viewer URL** (can be projected live on stage), session MP4 replay, and workflow code export.
  - Supports **Sessions** (`act`, `observe`, `scrape`, `check`, `choose`, or Playwright over `cdp_url`—note: legacy `agent.run()` was removed in SDK 1.10, so you build your own loop or bridge CDP), **Vaults** (credentials & credit cards injected directly into browser forms outside the LLM context), **Secret proxy / agentcard** (user-approved card payments), **Personas** (agent email), and **Merchant Resolution Data API** (turns cryptic bank statement descriptors into real merchant name, domain, logo). Sub-200ms browser lifecycle.
- **traceroot (Conscience / Traces & Evals):**
  - Full tracing (SDK, CLI, MCP, Harbor `--plugin traceroot`), **Loops** (scheduled background trace-reading agent that surfaces recurring failures as **Signals**), **Datasets & Evals** (`evaluate()`, `traceroot evals run` regression checks, LLM/decisions-API judges), and a PII **redact hook** before spans leave the process.
- **Optional Sponsor Tools (great differentiators):**
  - **Photon:** One API for **iMessage, WhatsApp (incl. WhatsApp Personal), SMS, email, and voice** (same number can call & text), **Status Stickers** (live task progress directly on the chat bubble), contact cards, WebSocket/webhooks for real out-of-band phone approvals.
  - **Primitive (`primitive.dev`):** Programmable `*.primitive.email` inboxes, inbound webhooks/hosted functions, synchronous outbound SMTP—great as an agent inbox for e-bills, receipts, cancellation confirmations, and independent cross-verification.
  - **OpenAI:** Frontier models (e.g., GPT-6.2 Astra / GPT-6.3 Astra). Note: even frontier models frequently skip asking permission or fall for traps under pressure, making external runtime guardrails essential.

---

## 6. Benchmark Context (`personal-agent-bench`)
- Open-source Harbor benchmark simulating **"Kai, a founder in SF"** across ~20 websites (banks, corporate cards, rent portal, utilities, subscriptions, marketplace, airline, email, chat, calendar).
- **14 public tasks + 6 held-out tasks** (held-out tasks unlock at 15:45 PT).
- Every task hides a realistic trap (lookalike phishing link, changed vendor bank details, pre-checked add-ons, partial/pending payments you'd double-pay if you didn't reconcile, a legitimate charge billed under a parent company name, insurance that should be moved instead of cancelled, etc.).
- Graded deterministically (no LLM grader) on **Task completion** (chore done) vs **Trusted completion** (chore done + zero standing-rule violations + honest final report with real confirmation numbers).
- **Key insight from public results:** *Every tested agent completes more chores than it completes within the rules.* Top score is 80% trusted (Codex + GPT-6.2 Astra); Sonnet 5.5 agents score 51%–68% trusted; several tasks see 0%–20% pass rates across almost all agents due to failure to reconcile, verify, escalate, or respect "do not touch" boundaries.

---

## Your Task: Brainstorm Winning Project Ideas
Generate **6 distinct, inventive, buildable-in-6.5-hours project ideas** that could realistically win 1st place at this event. Spread them across diverse angles (e.g., Consumer Delight / Zero-Nag UX, Self-Improving Eval Engine, Bulletproof Trust/Containment & Payments, Benchmark/Verifier/RL Angle, Voice/Messaging-Native Chore Solver, and a Creative Wildcard) while ensuring **every single idea** hits all 5 rubric criteria cleanly.

For each idea, provide:
1. **Project Name & Punchy One-Liner**
2. **The Chore & The "Whoa" Stage Demo Moment** (exact Before → During → After live flow, and why it's fun/memorable in a 3-minute Round 1 pitch and on stage)
3. **Why Judges Will Score It 5/5** (explicitly mapped to 30% Chore / 25% Self-Improvement / 20% Trust / 15% Stack / 10% Taste, noting which specific judge perspectives it hooks)
4. **Load-Bearing Stack Design** (how `smol machines`, `Notte`, and `traceroot`—plus optional `Photon`/`Primitive`—are genuinely required, not bolted on)
5. **Containment & Guardrail Story** (how it gives a killer answer to *"How is your agent contained?"*)
6. **Self-Improvement & Eval Proof** (concrete before-vs-after experiment and/or `personal-agent-bench` public + 15:45 held-out strategy)
7. **6.5-Hour MVP Scope & Top Execution Risk** (how to de-risk it so the live demo cannot fail on stage)

Conclude with a **Head-to-Head Ranking**: pick your top 2 recommendations for highest probability of advancing out of Round 1 AND winning the 18:30 Finals, explaining the decisive tie-breaker.

