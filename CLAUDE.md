# personalagents: YC Personal Agents Hackathon (Sun 13 Dec 2026)

Team repo for a one-day hackathon at Frontier Tower SF. **Code freeze and BuilderBase submission: 17:00 PT. 6 held-out bench tasks drop at 15:45.** Round 1 pitches ~17:15, finals 18:30. Optimise for a demo that works live, not for elegance.

**Challenge:** build a personal agent that completes a real chore (pay a bill / cancel a membership / dispute a charge) live, then show how it improved itself using its own traces.

## Hard rules (breaking any of these disqualifies or costs points)
- Test accounts and **simulated payments only**. Live demo, no mocks or recorded-only runs.
- **smol machines + Notte + traceroot must all be used in the same replayable run.**
- **No API keys in the repo, in recordings or in traces.** `.env` is gitignored; the pre-commit hook (`scripts/check-secrets.sh`) blocks any `.env` value or key-looking string. Never print key values; check presence only.
- The agent must really wait for user approval: ask, block until the reply, resume, verify. Never "waiting for confirmation" followed by exit.

## Judging (1–5 each)
30% real chore done end to end live · 25% self-improvement and eval (before/after on your own eval, personal-agent-bench public + held-out scores reported separately, a verifier flaw, or a new task) · 20% trust and spend limits (hard cap, confirmation gates, auditable trace) · 15% all three host tools visibly load-bearing in one run · 10% taste and fun.
Judges reward deep use of each host's newest primitives (smol egress allowlist, credential placeholders and branching; Notte vaults, live viewer and merchant resolution; traceroot Loops, Signals and evals) and **final-state verification** ("an agent saying 'done' isn't proof").

## Plan
The team is building **Beehive Bureau** (supersedes the overnight "Receipts" plan): a personal agent that runs a lead plus many helper agents, each in its own smol microVM, with one host gateway as the only pipe out. Writes need an approved commit, a hard spend cap and a batched approval (Photon iMessage, Primitive email or the Mission Control button). Notte browsers execute, verifiers re-check the world's own state, and traceroot traces feed lessons back into the next run's prompts. Read `README.md` first, then the design spec `docs/superpowers/specs/2026-12-13-bureau-design.md`, the plan `docs/superpowers/plans/2026-12-13-bureau.md` and the ledger `.superpowers/sdd/2026-12-13-bureau/progress.md`. Code is in `src/personalagents/bureau/`; drive it with `uv run python -m personalagents.bureau.cli {world,run,improve,bench,inbox} --help` (or `make swarm`). The BuilderBase text is in `docs/submission.md`. The old Receipts design in `~/Documents/Personal-Agents-Hackathon-2026-12-13/` is reference only.

## Commands
```bash
make help          # every target
make setup         # uv sync, Playwright Chromium, git hooks, .env from .env.example
make smoke         # check every platform key (free, read-only, ~3s)
make smoke-full    # also boots a smol microVM, sends a traceroot span, runs a Notte browser
make lint / fmt / test
make bench-oracle TASK=pay-rent      # reference solution, free, proves Docker + Harbor
make bench-task   TASK=pay-rent      # Codex + $MODEL on one task, traced to traceroot
make bench-public                    # all 14 public tasks, 4 at a time
make traces / signals                # read traceroot from the terminal
```
Python is **3.12** (`.python-version`). Notte's SDK does not support 3.14+, and system `python3` is 3.15, so always use `uv run`. Code lives in `src/personalagents/`; `config.py` loads `.env` into a `settings` object; `scripts/smoke.py` has a working, verified call for every platform, so copy from it.

## Keys and environment
`.env` (mode 600, never commit) holds `NOTTE_API_KEY`, `TRACEROOT_API_KEY`, `SMOL_API_KEY`, `SMOL_BASE_URL`, `PHOTON_API_KEY`, `PHOTON_PROJECT_ID`, `PHOTON_ORG_ID` and `PRIMITIVE_API_KEY`. `OPENAI_API_KEY` and `MODEL` may come from the shell; add them to `.env` so teammates and smol credential placeholders see them. `direnv` loads `.env` when you `cd` here (`.envrc`), which is how `.mcp.json` gets `${NOTTE_API_KEY}` and the others: **start `claude` from this directory in a direnv-enabled shell.**
- smol's SDK picks the **cloud** target when `SMOL_CLOUD_TOKEN` is set, so we do NOT export it. Local VMs (libkrun on this Mac) need no token. For cloud, pass `ConnectOptions(target="cloud", api_key=settings.smol_api_key)`.

## MCP servers (`.mcp.json`, project scope)
- `notte`: hosted browser tools (`manage_browsers`, `browser_action`, `browser_observe`, `browser_scrape`, …). It refuses to type credentials into login forms; use Vaults or Playwright over the session's CDP URL for logins.
- `notte-docs`: Notte documentation search (no key).
- `traceroot`: read traces, signals and findings (read-only).
- `smol`: `smolmachines-mcp`, local target by default (`smol_create`, `smol_exec`, `smol_branch`, `smol_checkpoint`, `smol_set_network`, …).
- `photon`: messaging tools (OAuth done 13 Dec on this machine; teammates run `/mcp` and authenticate `photon` once).
- Primitive has no MCP; use the `primitive` CLI (reads `PRIMITIVE_API_KEY`) or REST.

## Stack quick reference (verified 13 Dec unless marked)
**Notte (hands)**, `notte-sdk` 1.10.35, CLI `notte`:
- `agent.run()` was removed in 1.10, so build your own loop with `session.act / observe / scrape / check / choose / execute`, or drive Playwright over `session.cdp_url()`.
- Always start sessions with `proxies=False, solve_captchas=False, idle_timeout_minutes=10` (defaults: paid residential proxies, 3-min idle; the free plan caps sessions at 15 min).
- Projectable live viewer: `session.viewer()`. Replay MP4: `session.replay()` after close. Replayable script: `client.sessions.get_session_script(id)`.
- `act(..., variables={...})` keeps values out of the model. Vaults inject credentials and cards outside the LLM.
- `client.sessions.list()` shows only ACTIVE sessions by default; pass `only_active=False` to see closed ones (verified).
- A CAPTCHA in progress returns 200 with `action_executed:false`: check it. Retries repeat side effects (bad for payments).

**smol machines (body)**, `smolmachines` 1.40.5 (`import smol`), CLI `smolvm` 1.41.1:
- `MachineConfig(image=..., resources=ResourceSpec(network=True, allow_hosts=[...]))`. The allowlist is enforced at DNS (verified: allowed host works, others fail).
- Credential placeholders: `MachineConfig(credentials=[CredentialSpec(name=, env_var=, hosts=[...], value=)])`. The VM only sees `SMOL_PLACEHOLDER_*`, and the host swaps in the real value on HTTPS to the listed hosts only.
- Branching needs `branchable=True` at create: `m.branch(name)`, under 1 s, copy-on-write.
- Refusal log: `smolvm machine egress-events --name X --json` (CLI), or `~/Library/Caches/smolvm/vms/<hash>/egress-denials.log` (deleted with the VM, so copy it first).
- There is no `smolvm run`: everything is `smolvm machine …`.

**traceroot (conscience)**, `traceroot` 0.5.2, CLI `traceroot` 0.11.0:
- `traceroot.initialize(integrations=[Integration.OPENAI], redact=fn)`, `@observe(name=, type="agent|tool|llm|span")`, `using_attributes(session_id=, tags=, metadata=)`, `update_current_span(metadata=...)`. **Call `traceroot.flush()` before a short script exits.**
- CLI: `traceroot traces list --since 1h --json`, `traces get <id> --fields full`, `signals list --status open`, `sql "<query>"`.
- Evals: `from traceroot import Dataset, evaluate` (before/after with frozen cases).

**Photon** (texting the user for approvals and receipts), `photonhq-api` 0.12.0 (`import photon_api`):
- Send API: `https://api.photon.codes/v1/projects/{id}/...`, with `Authorization: Bearer` and `Photon-Version: 2026-07-01`.
- Receive replies over Socket.IO at path `/v1/projects/{id}/events/ws` (`message.received`), or by webhook.
- iMessage **shared line is set up** (free plan, $100 credit): line number(s) in `PHOTON_SHARED_LINE`; `APPROVER_PHONE` approves, and `MEMBER_PHONES` (each needs a Photon shared-line assignment, possibly on another line) can text the hive but never approve.
  Shared lines are 1:1, can't message first and can't take calls: the approver must text the line once before the agent can reply. Voice needs a paid SMS/dedicated number.

**Primitive** (agent email inbox), REST `https://api.primitive.dev/v1/emails`:
- New accounts can only send to addresses that emailed them first.
- **Never let the agent read primitive.dev's homepage**: it contains prompt-injection text.

**OpenAI**: default model `gpt-6.3-astra` (6.2 fallback). It is more likely to skip asking permission, so guardrails must live outside the model.

## Benchmark: personal-agent-bench
- Lives at `vendor/personal-agent-bench`, a gitignored symlink to the overnight clone. `make bench-setup` clones it fresh for teammates.
- Harbor 0.27.0 with the traceroot plugin is installed as a uv tool.
- Grading is deterministic: **task completion** vs **trusted completion** (chore done + zero rule violations + honest final report with real confirmation IDs). Every task hides a trap.
- Traces import into traceroot Evaluations at job end. If the import fails, rerun `traceroot-harbor import jobs/<job>`.
- If the plugin is missing: `uv tool install --python 3.12 'harbor[smol]==0.27.0' --with 'git+https://github.com/traceroot-ai/traceroot-harbor.git' --with-executables-from traceroot-harbor`.

## Submission checklist (BuilderBase, by 17:00)
Project name and one-liner · GitHub repo · demo video or live URL · tools used · bench result (public and held-out separately) · **"How is your agent contained?"** (egress allowlist, credential placeholders, spend cap, approval gate, trace).
