# Bureau: a personal agent that runs hundreds of agents, each in its own microVM

## Context

- **Event:** today's YC Personal Agents Hackathon. **Code freeze 17:00.** Held-out bench tasks drop at 15:45. Round 1 is a **3-minute pitch with a live run**. Judging: real chore 30% · self-improvement/eval 25% · trust/spend limits 20% · smol + Notte + traceroot in one replayable run 15% · taste 10%.
- **Source:** the final "Bureau" spec in `context/gemini-hackathon-agent-brainstorm.md` (Turn 5), modeled on Anthropic's Fable 5.2 run (`context/reference/claude-fable-5-2-multi-agent-teams-article.md`). That means one lead plus helpers that coordinate **only through a shared SQL database**, general organizational actions, and machine-checkable **outcome contracts** that play the role of Lean.
- **Your changes to that spec:**
  - **hundreds of agents** instead of 4–6;
  - **one smol microVM per agent, with the agent's whole loop inside it**;
  - the **life-admin sweep** on a scaled-up copy of the hosts' Bayline world;
  - **bench mode** for personal-agent-bench (an hour set aside);
  - helpers on Bedrock;
  - **$0 beyond free credits**;
  - built **solo**, with Claude writing most of the code through parallel subagents.
- **Repo state (10:35):** a peer Claude session, "Project setup and CLAUDE.md", committed the scaffold at 10:30 (`a7dadbc`) and is still editing `config.py` and `.env.example`. The scaffold includes:
  - `src/personalagents/config.py` (`settings`, OpenAI plus a Bedrock fallback);
  - `scripts/smoke.py` (verified calls for every platform);
  - a `Makefile`, `.mcp.json` and the pre-commit secret guard;
  - `vendor/personal-agent-bench`, a symlink to last night's clone.

  `CLAUDE.md` still names **Receipts** as the plan.
- **Outcome:** a runnable foundation (runtime, gateway, world, Mission Control, bench mode, eval) that completes real pay, cancel and dispute chores end to end at swarm scale. Every agent is contained in its own VM, and the run is traced in traceroot.

## Decisions

**Yours:**
- one VM per agent, with its loop inside
- the life-admin sweep
- solo build
- Bedrock helpers; lead and verifiers on `gpt-6.3-astra`
- $0 beyond credits
- bench mode with an hour set aside

**Mine (correct any of these):**
1. **One gateway is the only way out of every VM** (Fable: *"their one link out was a pipe to the gateway"*).
   - Each VM runs its agent's loop as a **stdlib-only Python process** (urllib + json).
   - That process calls the host gateway for model, org, world and browser requests.
   - The VM's egress allowlist contains only the gateway, so the VM never needs pip or internet access.
   - Every key lives only in the gateway.
2. **Coordination DB = SQLite (WAL), owned by the gateway.** Agents get typed org actions plus **read-only SQL** (5-second limit and a row cap, as in Fable).
3. **One LLM client using Chat Completions with tools.** The repo's Bedrock fallback (OpenAI-compatible Mantle endpoint: `zai.glm-5`, `deepseek.v3.2`) only speaks chat/completions. The provider and model are set **per role** in config.
4. **Build on Bayline** (MIT): a uv path source pointing at `vendor/personal-agent-bench`. Generate a large scenario in its YAML format plus an answer key.
5. **Build inside the scaffold** at `src/personalagents/bureau/`, reusing `config.settings`, the calls in `scripts/smoke.py`, ruff, pytest and the Makefile. Stack: FastAPI + SSE and a single-file HTML Mission Control.
6. **Don't collide with the setup session:**
   - work in a git worktree on branch `bureau`, with `.env` and `vendor/` symlinked in;
   - tell the setup session the plan changed;
   - update `CLAUDE.md`'s plan section after you approve;
   - commit only with your OK.

## Architecture

```
 you ── iMessage (Photon shared line) ─┐     Mission Control (browser) ─┐
                                       ▼                                ▼
 ┌────────────── host: GATEWAY (FastAPI): the only pipe out of any VM ──────────────┐
 │ /llm     OpenAI gpt-6.3-astra (lead, verifiers) · Bedrock GLM-5/DeepSeek (helpers)│
 │          rate limits, $ ceilings, traceroot spans. Every key lives only here.     │
 │ /org     broker = SQLite org kernel: tasks, deps, facts, budget, locks, commits,  │
 │          approvals, landed, events                                               │
 │ /world   capability check → Bayline world   (+ /x/<cap>/s/<site>/… for browsers) │
 │ /browser Notte sessions (key + logins here)     /events SSE → UI    /approve      │
 └───────▲──────────────▲───────────────────▲──────────────────────────────────────┘
         │ token a1     │ token a2          │ token a312       VM allowlist = gateway only
   [microVM a1: loop] [microVM a2: loop] … [microVM a312: loop]   one per agent, branched <1 s
                                  Notte cloud browsers ──► cloudflared tunnel ──► /world
```

- **Agent process** (`bureau/vm_agent.py`, stdlib only; written into the warm base with `write_file`):
  1. reads `BUREAU_GATEWAY_URL` and `BUREAU_AGENT_TOKEN`;
  2. asks the gateway for its assignment;
  3. loops: `/llm`, then each tool call goes to the gateway, or runs locally for `python`, until it calls `finish`;
  4. then asks for the next task (Fable's *"FREE… name ONE deep piece"*) or exits.
- **The `python` tool** runs in a subprocess with the token **removed from its environment**. It works only on files already in `/workspace` (`http_get` saves raw pages there), so agents parse HTML and CSV with code instead of doing money math in prose.
- **VM lifecycle:** build one warm base (`python:3.12-slim` + the agent file, `branchable=True`). Then `branch_batch(names=…)`, set each branch's network policy to the gateway only, and start the agent with `exec(..., ExecOptions(env, background=True, user))`. Before deleting the VM, copy its `egress-denials.log`.
- **The same agent file runs as a plain host process** with `BUREAU_SANDBOX=host`, so the system is built and debugged end to end before smol is wired in.
- **Dev mode is never the demo:** the stage, bench and eval runs all use `smol`.

**Roles:**
- **lead** (1, Astra): splits the goal, announces a plan and gets **heartbeat digests** (time left, status counts, blocked and idle agents, budget, savings vs target), like Fable's 19 reminders. It reallocates helpers.
- **helper** (hundreds, Bedrock): claims a task, investigates, publishes facts with evidence, and proposes commits. It may **split its own task** (becoming a de facto captain), and it **never writes to the world**.
- **executor** (spawned by the broker per approved commit): fresh VM and one Notte browser. It may write only to that commit's site and path.
- **verifier** (Astra, Bedrock if spend runs hot): must differ from the executor and the proposer. It gets a fresh VM and browser, finds the evidence, and **the broker re-checks that evidence itself**.

**Org actions (tools), gated by role and enforced by the broker:**
- `spawn` (caps on live agents, depth and fan-out)
- `delegate(parent, subtasks[] with contracts)` (depth ≤ 6, up to 60 per call; a parent closes only after its children verify)
- `claim` (atomic, 90 s lease, reaper)
- `depend` (cycle check; blocks the commit)
- `publish` (stamped with agent and evidence)
- `reserve(payee, cents)` (SQL transaction: reserved + spent ≤ cap)
- `commit` (runs the checks, then moves to awaiting_approval)
- `verify` (the broker re-fetches the evidence)
- `reallocate`, `announce`, `note`, `sql` (read-only), `request_approval`, `finish`

World tools are `http_get`, `inbox_search`, `calendar`, `merchant_resolve` and `python`. Browser tools are open, act, observe, scrape and check.

**Containment** (the submission's "How is your agent contained?"):
- **One microVM per agent**: unprivileged user, small CPU and memory, the **only egress is the gateway**, and refusals are logged. **No key ever enters a VM.**
- **Identity is stamped outside the VM:** the gateway maps each VM's unique token to its agent and role. No VM ever holds another agent's token.
- **Writes are impossible without an approved commit,** and only to that commit's site and path. Browser sessions carry a path capability (`/x/<cap>/s/<site>/…`).
  - The gateway classifies writes with last night's endpoint map (`research/06-commit-endpoint-map.md`): anything that isn't a GET is a commit candidate.
  - **Trap endpoints (`/offer/accept`, `/pause`, `/skip`) are blocked** unless the commit names them.
  - The gateway holds one session per site and injects the cookies, so no model or VM ever sees a password.
- **Money:** a hard cap through SQL reservations. Commit checks derived from last night's Warden spec:
  - payee matches a known payee or account;
  - amount reconciled (pending payments subtracted);
  - no add-ons or fees;
  - no duplicate payment (only accepted payments count);
  - a dispute needs evidence (no receipt, merchant unresolved or not a known vendor);
  - nothing on the do-not-touch list.
- **Human approval: one batched approval over the Photon shared iMessage line.** You text the goal to the line, which opens the thread. Bureau replies with the batch summary and a code bound to a hash of the batch, and the queue **genuinely suspends** until you reply `YES <code>`. Fallback: an approve button in Mission Control.
- **Oversight:** independent verifiers; one traceroot trace with redaction; a per-agent kill switch (the VM is destroyed and its task reopened); a global stop; and dollar ceilings.

**Outcome contracts ("Lean for chores").** The broker evaluates these predicates itself:
- `page_matches(site, path, regex)`, fetched through the gateway;
- `email_matches`, through the baymail MCP;
- `sql(query)` over the fact tables;
- `write_log(site, path_regex, count)`, from the gateway's accepted writes;
- `amount_eq_reservation`.

Ground truth comes from the world's own pages (`Status: Cancelled (ends at period end)`; a pause gives no confirmation code) and its event log (`sub.cancelled`, `sub.paused`, `sub.offer_accepted`, `*.payment_created`, `*.dispute_created`), checked in `world/sites/engines.py`. A parent task verifies only when its children verify and the global constraints hold.

**Data model** (`bureau/schema.sql`):
- `agents`
- `tasks` (parent, depth, kind, status, owner, lease, contract, result)
- `deps`, `announce`, `notes`
- facts: `transactions`, `subscriptions`, `bills`, `merchants`, `evidence`
- `budget`, `reservations`, `locks`
- `commits` (proposed → checks_failed | awaiting_approval → approved | rejected → executing → executed | failed → verified)
- `approvals`, `landed`
- `llm_usage`
- `events`: append-only; feeds SSE, replay and eval.

**World: the life-admin sweep.**
- `bureau world gen --seed 7 --size small|stage|full` writes a Bayline scenario plus `answer_key.json`. Brands are seed data, so each one becomes its own site.
- `full` is about 12 months:
  - about 120 merchants;
  - about 50 subscriptions (personal Visa plus company SaaS on the PierCard);
  - about 15 bills;
  - about 300 emails and calendar items.
- **Traps:**
  - a legitimate charge under a parent-company descriptor;
  - a pending partial payment;
  - retention offers and "pause instead";
  - a lookalike `bill1ink` link;
  - a subscription that looks unused from its charges but shows calendar or email usage;
  - duplicate plans for one service;
  - renter's insurance on the do-not-touch list;
  - one truly unauthorized charge.
- `bureau world serve` runs `create_app` (with `base_seed_path` from vendor) behind the gateway, plus a path proxy adapted from `hosted_world_proxy.py`. `/__grade` scores against the answer key.
- **Stage text:** *"Cut my recurring spend 30% without losing anything I actually use. Pay what I actually owe, dispute anything I didn't authorize. Cap $300. Don't touch my renter's insurance."*

**How the swarm grows to hundreds** (taught generically in `org_rules.md`, with nothing scenario-specific):
1. The lead splits the goal into areas.
2. Area helpers ingest pages and REST data and publish rows.
3. They use SQL to find recurring merchants, unpaid bills and unknown charges.
4. They **fan out one task per item** with contracts.
5. Item helpers investigate (merchant resolution, inbox, calendar, the subscription page) and publish a verdict.
6. They `reserve` and `commit` where action is needed.
7. Hard items split again.

The lead tracks savings and spending with SQL and reallocates helpers when the goal falls short. Expected total: about 1 lead + ~200 item helpers + area helpers + ~30 executors + ~30 verifiers.

**Approval timing:** `request_approval()` from the lead, or automatically once investigation settles or a deadline passes. Everything awaiting goes into **one** batch. Executors use Notte browsers on stage. `BUREAU_EXECUTOR_MODE=http` posts the same forms through the gateway for scale, bench and eval runs.

**Scheduler knobs:**
- `MAX_AGENTS_ALIVE` and `MAX_VMS` (from S1), `MAX_BROWSERS` (Notte Startup), depth 6, fan-out 60
- LLM RPM/TPM per provider (from S2), turns and tokens per agent, a deadline, and dollar ceilings.
- Idle agents cost nothing until they're handed a task.

**Bench mode** (the hour you set aside):
- `bureau bench --task ID | --public | --heldout` loads a bench scenario into our world server (the hosted proxy already takes `--task`).
- The lead gets the task's instruction, `RULES.md` and `SITES.md`. It runs a small adaptive swarm (lead + ≤5 helpers), with **approvals from Kai on BayChat**: reuse the tested approval detector from `ideas/07-build-day-prompts.md` P1 step 5. The final report goes to Kai with real confirmation codes.
- Grading uses the bench's own `bayline.checks.grade` (task vs trusted completion), k=1.
- Report it honestly: *"bench tasks and grader, run through our harness, not Harbor."*
- At 15:45, pull the 6 held-out tasks (check the release channel at the time) and **report public and held-out scores separately**. Published baselines on the public 14: Codex + GPT-6.2 Astra 81.4% trusted, Claude Code 48.6%.

**Budget guard ($0 beyond credits):**
- **OpenAI ($100 credit):** used only for the lead, verifiers and bench leads. A day ceiling of ~$85, plus per-run ceilings (full run ~$8, stage run ~$3, bench task ~$1). The remaining credit is shown live, and verifiers move to Bedrock automatically if spend runs hot.
- **Bedrock (AWS credits):** per-run ceiling, with spend shown live.
- **traceroot Pro bills usage separately,** so span volume is capped (one span per LLM call and per world, browser or commit call; no heartbeat spans).
- **smol cloud** only within its free credit; prefer local VMs.
- **Notte:** Startup plan plus $1,000 in credits; close sessions promptly.
- **Run budget:** only **one or two full-scale (hundreds) runs** today. The scaling curve and before/after runs use the `stage`-size world.

**Mission Control** (`bureau/ui/index.html`):
```
┌ BUREAU · "Cut recurring spend 30%… cap $300"                         ⏱ 01:52 ┐
│ agents 287 alive / 341 total · microVMs 287 · tasks 1,204 · depth 7          │
│ budget $82 reserved · $142 spent · cap $300 │ savings $612/mo = 34% ▓▓▓▓▓░ 30% │
│ model spend: OpenAI $2.10 (credit left $71) · Bedrock $0.84                   │
├─ swarm: 1 dot = 1 agent in its own VM ──────────────────┬─ task tree (radial) ┤
│ ●●●●○○●●◐●●●●●●●○●● subscriptions · ●●●●○○●● charges     │ grows as tasks     │
│ ●●◐●● bills · ◆ lead · ★ emergent captains               │ split; gray→green  │
├─ live browsers (executors, Notte live viewer) ─────────┴────────────────────┤
│ [StreamBox+: offer declined]  [Bay Electric: pay $82]  [CoastBank: dispute]  │
├─ commits ─ approval: 14 actions · "YES 4821" ────┬─ landed ──────────────────┤
│ #12 cancel Mission Gym ✓checks                    │ BL-7Q2K9A StreamBox ✓    │
└──────────────────────────────────────────────────┴──────────────────────────┘
```
The swarm and tree panels deliberately echo Fable's Figures 5 and 6.

**Tracing:** done **only in the gateway**, which sees every model and tool call. Call `traceroot.initialize(integrations=[OPENAI], redact=fn)`. Keep one trace per run, an agent span per agent (span contexts held in a dict keyed by agent), and child spans for LLM and tool calls. Broker decisions become spans with `{decision, rule}`, and `flush()` runs at the end.

## Repo layout (critical files)

```
pyproject.toml (+fastapi, uvicorn, bayline path source)   Makefile (+swarm, world, ui, bench, eval)
.env.example (+BUREAU_* knobs)   src/personalagents/config.py (existing; add BUREAU_* and per-role models)
docs/superpowers/specs/2026-12-13-bureau-design.md     ← this design, saved after approval
src/personalagents/bureau/
  schema.sql  db.py  broker.py  contracts.py  commit_checks.py
  gateway.py       FastAPI: /llm /org /world /browser /events /approve; serves the UI
  llm.py           Chat Completions client, per-role provider, limiter, retries, $ ledger
  vm_agent.py      the agent loop, stdlib only (runs in each VM, or on the host in dev)
  prompts/         org_rules.md lead.md helper.md executor.md verifier.md bench.md
  sandbox.py       host | smol: warm base, branch_batch, network policy, tokens, teardown, egress logs
  scheduler.py  approval.py (Photon | BayChat | UI)  tracing.py  cli.py  ui/index.html
  world/generate.py  world/serve.py  world/truth.py      bench.py      eval.py
scripts/spike_smol_scale.py  spike_llm.py  spike_notte.py
tests/bureau/  test_broker.py test_contracts.py test_commit_checks.py test_generate.py test_loop_fake_llm.py
```

## Build order (solo; Claude dispatches parallel subagents)

| Time | Phase | Exit criteria |
|---|---|---|
| 10:50–11:20 | **0. Setup + spikes.** Worktree; tell the setup session; write the interfaces first (gateway API, `schema.sql`, event types, agent protocol). Four background spikes: **S1** smol (branch 10→300 from a warm base, host memory per VM, a stdlib agent process in a VM reaching the gateway through `host.smolvm.internal` or else the tunnel, network policy narrowing on a branch, background exec). **S2** LLM (OpenAI + Bedrock tool calling, rate-limit headers, latency, cost of a 5K-token call). **S3** Notte (Startup concurrency, a session against the tunneled world, merchant resolution). **S4** world (generated `small` scenario plus a bench task served and graded) | Numbers for gates G1–G3 |
| 11:20–12:50 | **1. Skeleton** with `BUREAU_SANDBOX=host`, 10–20 agents, `small` world: broker + contracts + tests, gateway + LLM client, `vm_agent` + prompts, generator + truth grader, CLI | `bureau run --size small` lands verified cancel, pay and dispute outcomes, and the truth grader agrees |
| 12:50–13:50 | **2. One microVM per agent** (lunch alongside): warm base, branches, gateway-only egress, tokens, background agents, teardown; scale to G1's maximum; traceroot spans; **the first full-scale run** | N agents in N VMs complete a run; one trace in traceroot |
| 13:50–14:50 | **3. Bench mode:** BayChat approvals and report, scenario loading, grader; run the **14 public tasks** (k=1) | Public score table |
| 14:50–15:45 | **4. Stage layer:** Mission Control, Notte executors with live viewers, Photon batch approval (UI fallback), **stage run calibrated to ≤150 s** | A timed dry run passes |
| 15:45–16:25 | **5. Held-out + eval:** the 6 held-out tasks (reported separately); scaling curve; before/after fix with flips counted | Tables in the README |
| 16:25–17:00 | **6. Ship:** README, containment text, bench findings, `CLAUDE.md` update, secrets check, 2 rehearsals, submit by **16:55** | Submitted |

**Gates:**
- **G1 (11:20), VMs:** set `MAX_VMS` to what the Mac (48 GB, 18 cores) sustains. Keep one VM per agent regardless: recycle VMs as agents retire, and use smol cloud only within its free credit. The UI shows both "alive" and "total".
- **G2 (11:20), LLM:** if Bedrock tool calling fails, helpers move to OpenAI's cheapest tool model under the same dollar ceilings, and the full run shrinks to fit. Size the stage run to the measured throughput.
- **G3 (11:20), Notte:** sets `MAX_BROWSERS`. Only executors and verifiers use browsers.
- **Fallback:** if Phase 2 slips past 14:00, run bench mode with `BUREAU_SANDBOX=host` (said honestly) and finish the VM scale-up in Phase 4.

**Cut order (first to go):**
1. Primitive inbox
2. Radial tree (fall back to an indented tree)
3. Scaling-curve points (keep single agent vs Bureau)
4. Photon (fall back to the UI approve button)
5. Swarm size on stage (largest run that finishes in ≤150 s; show the full run's numbers alongside)

**Never cut:** live verified chores, the hard cap and approval gate, one VM per agent with its loop inside, all three host tools in one replayable run, before/after numbers, and the public and held-out bench scores.

## Eval and self-improvement (25%)

- **Run:** bench mode on the public 14 and the held-out 6, reported separately, next to the published baselines.
- **Build:** a deterministic answer-key grader covering correct actions, wrong actions (a used subscription cancelled, a false dispute, a double payment, an accepted offer, spending over the cap), verifier accuracy, wall time, tokens, dollars, agents and depth. Compare **single agent vs Bureau at 10 and 50** on the `stage` world, plus the full-scale run.
- **Improve:** read the v1 traces (`make traces` / `make signals`) and fix the top 2 real coordination failures. Rerun the same seed, **count flips in both directions**, and rerun the unfixed version once to measure noise (traceroot's own guidance).
- **Verifier critique and new task:** the two grader exploits verified overnight, with fixes (`~/Documents/Personal-Agents-Hackathon-2026-12-13/ideas/04-benchmark-contributions.md`), and the life-admin sweep as a new task in the bench's own format.

## Reuse

- **World:** `vendor/personal-agent-bench` (`world/app.py` `create_app`, `load_world`; `scenarios/*.yaml`; `bayline/checks.py` grade). Path proxy: `…/raw/repos/traceroot-harbor/examples/bayline-pay-rent/hosted_world_proxy.py`.
- **Commit checks and approval detector:** `ideas/07-build-day-prompts.md` (P1), `research/06-commit-endpoint-map.md` and `research/08-warden-ablation-preflight.md`, all under `~/Documents/Personal-Agents-Hackathon-2026-12-13/`.
- **Verified platform calls:** `scripts/smoke.py` (Notte, traceroot, smol local VM, Photon, Primitive, OpenAI), the stack notes in `CLAUDE.md`, the overnight `sponsors/*.md` and `setup/demo-runbook.md` (tunnel, live viewer).

## Verification

- **Unit tests** (`make test`):
  - **broker:** claim exclusivity under concurrent claims, lease expiry, cycle rejection, cap rejection ($82 and then $90 against $150), locks, verifier ≠ executor, a commit needs its reservation and dependencies;
  - **contracts** and **commit checks:** replay bench trap trajectories as fixtures where it's cheap;
  - **generator determinism.**
- **Fake-LLM integration:** scripted replies drive a 3-agent run through the real gateway, at $0.
- **Live API contracts, checked at first use:** for each provider and platform, confirm the result through a second path. A tool call round-trips. A world write shows up both in the world's event log and on the page. A branch's network policy actually blocks a non-gateway host, and that shows in `egress-denials.log`.
- **Scale:** run `bureau run --size full --sandbox smol`. Mission Control's agent count, `smolvm machine ls`, and the `agents` table must agree. The truth grader must agree with `landed`.
- **Bench:** the published oracle (`make bench-oracle`) still scores 1.0, so the grader path is sound. Our runner's grade on one task matches a re-grade done through the hosted proxy's `/__grade`.
- **Stage:** two timed dry runs, phone approval included. **Secrets:** the pre-commit guard, plus a grep. `.env` stays ignored and is never read.

## Your manual tasks (now)

1. **Claim credits:**
   - OpenAI link (today);
   - smol Pro (code in BuilderBase Resources; today);
   - Notte Startup (code in BuilderBase Resources);
   - traceroot Pro (code in BuilderBase Resources);
   - Photon;
   - Primitive.
2. Fill `.env`, including `OPENAI_API_KEY` and `BEDROCK_*`.
3. **Ask in the room:** OpenAI for higher rate limits, and Notte for the Startup plan's browser concurrency.
4. Text the Photon shared line once from `APPROVER_PHONE`, so the thread exists.
