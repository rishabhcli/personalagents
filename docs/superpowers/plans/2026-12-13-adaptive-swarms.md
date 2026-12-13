# Bureau adaptive swarms

**Proposal · 13 December 2026 · Simulated accounts only**

Have Astra decide what must be true at the end, appoint Sol captains, and divide the available time and compute. Let captains and workers solve the rest locally. Wake Astra for conflicts between goals, a stalled critical path, the approval decision point, or a final review.

**Keep the four model levels fixed. Let the work and the teams change independently.** A task can be split ten times without needing ten kinds of agent. A Luna worker can finish in one team and join another without moving a single historical task or transferring permission to spend.

**First engineering priority** is to validate evidence, action steps and completion checks before approval. In the newer of two saved simulations, Bureau marked eight actions executed. Seven changed the world, six were wanted, and zero had a usable verification check. Adding workers at this point would amplify the same mistakes.

## What motivates the design

In [Anthropic's Fable 5.2 experiment](https://claude.dev/blog/safely-scaling-multi-agent-teams-with-fable-5-2/), the initial lead and helpers developed crews, shared task claims, and eventually a 2,418-task tree with ten levels. Free helpers moved to other problems. Early difficulty estimates were often pessimistic. The transferable ideas are shared state, voluntary reassignment, revisiting blocked work, and an independent checker. The experiment did not test this four-model hierarchy. Bureau also has a harder constraint than proof search. A mistaken payment can change the world before a checker sees it.

I regraded the saved `bureau-small-1-20261213-115912` evaluation using [world/truth.py](../../../src/personalagents/bureau/world/truth.py) and queried its run database. These are historical observations from one five-minute run, before subsequent fixes.

| Observation | Consequence for the design |
| --- | --- |
| 9/17 correct, all keep or leave. Zero of five cancellations, two payments and one dispute succeeded. Zero wrong actions. | Track required actions completed separately from correct inaction. |
| 22 helpers all reported to the lead. All 15 areas had a null parent. Seven verified areas still had an unverified child. | Establish a single objective, real reporting lines and bottom-up verification first. |
| 777 model calls, including 112 by Astra. The lead consumed about $1.58 of $1.64 recorded OpenAI spend. | Trigger expensive reviews on meaningful changes. Reserve capacity for finishing the work. |
| 21 proposals across 11 tasks, 15 check failures, two approval batches and three reservations still open at stop. | Validate proposals before batching, deduplicate actions, and reconcile reservations on exit. |

I also regraded `bureau-small-1-20261213-121254` after it stopped at 360 seconds. The same seed scored **14/17**, with **6/8 required actions** completed and **one wrong cancellation**. The runs used different deadlines and code revisions, so they cannot establish a performance gain from a particular change. The second run gives us three specific regression tests.

- **Wrong decision.** The world showed CloudNest cancelled despite its role as primary storage. Require affirmative evidence that a service is dispensable. A missing usage signal alone is insufficient.
- **Incomplete action.** Daily Ledger remained active. The write log recorded only its cancellation reason step. Check that the approved plan can reach the intended state before requesting permission.
- **Uncheckable result.** None of the eight executed commits had a task contract that produced a predicate under `contracts.predicates_of`. All 11 failed verification events reported an empty contract. Require the broker to compile an enforceable outcome check before accepting a proposal. Retrying a verifier cannot repair a missing check.

The checkout through `eea2bb9` already has a broker, typed tools, a task tree, dependency edges, leases, separate executors and verifiers, a trace feedback loop, and recent proposal and form fixes. Extend them. Keep one host-owned SQLite writer and the gateway as the only path out of a smol VM.

Three concrete changes explain why changing model names alone will fall short.

- [Scheduler._spawn_helpers](../../../src/personalagents/bureau/scheduler.py) assigns helpers to the lead. [The gateway](../../../src/personalagents/bureau/gateway.py) asks for the next available task without checking a team or tier. Lead delegation can default to an empty parent.
- [Broker.finish](../../../src/personalagents/bureau/broker.py) can verify a contract-free parent with open children. A read-only task with a contract can remain `done` while dependents wait for `verified`. I reproduced both cases in memory.
- [LLMRouter](../../../src/personalagents/bureau/llm.py) fixes Responses effort at `low` and only prices Astra. A replay of the recorded 112 lead calls at a higher effort would expose the run to significant cost and latency risk. The new policy should wake Astra on events, with cheap host-side deadline checks between them.

## Delegation policy

| Tier | Route | Work owned | Delegation rights |
| --- | --- | --- | --- |
| Lead | GPT-6.3 Astra · `xhigh` | Objective, hard rules, coverage, tradeoffs, final review | Creates Sol teams and assigns each an envelope |
| Captain | GPT-6.2 Sol · `medium` | One area, source inventory, plan, conflict resolution, review | Creates Luna items, shares work with peers, requests capacity |
| Worker | GPT-6 Luna · `low` | One item, reconciliation, evidence and proposed action | Requests optional GLM checks, offers work to peer Lunas, escalates ambiguity |
| Specialist | GLM 5 · `high` if supported | One bounded read-only question, evidence or explicit uncertainty | Returns a result or requests help. No children, reservations or proposals |

Sol medium and Luna low are starting choices to evaluate. Use the Responses API for the three GPT routes. [OpenAI's model catalog](https://developers.openai.com/api/docs/models) lists the IDs and efforts. [Sol rejects effort `none`](https://developers.openai.com/api/docs/models/gpt-6.2-sol), which Bureau currently uses for OpenAI Chat Completions with tools.

The [Bedrock GLM 5 model card](https://docs.aws.amazon.com/bedrock/latest/userguide/model-card-zai-glm-5.html) lists `zai.glm-5`, Mantle Chat Completions and client tools. It does not establish that this deployment honors `high`. Check the exact endpoint, documented effort support, tool round trip, usage and latency before enabling the tier. A successful HTTP response alone cannot prove the effort was honored. If unconfirmed, record the tier as unavailable and let Luna perform the check. Keep the requested model explicit and disable the generic helper fallback in this profile.

Executors and independent verifiers sit **outside the delegation tree**. Only the scheduler can issue these single-commit assignments. A captain cannot acquire these privileges by reorganizing. Keep the existing executor and verifier routes separately configurable and reserve their cost before admitting more work.

## A first end-to-end example

Use the [generated small world](../../../src/personalagents/bureau/world/generate.py). First establish that the power bill alone works. Then test this objective with two teams. Keep the complete life-admin sweep as a separate evaluation.

> Check whether my CloudNest charge is legitimate. Pay only what I still owe on power and water, by bank transfer, with no extras. Stay under $300. Show me the proposed payments together before you submit either one.

1. Astra appoints a subscriptions captain and a bills captain. Each records its inventory and required outcomes. The bills team has one Luna and two open items.
2. Luna 1 matches the Orbitalworks receipt to CloudNest. The subscriptions team records a supported keep decision. The card team can reuse that evidence if present. Luna 1 becomes available.
3. Luna 2 finds a $200 power bill and a possible $80 payment in transit. If capacity permits, it requests independent bank and inbox checks from GLM. It saves its progress and yields its slot. Without GLM, Luna checks both sources itself.
4. The bills captain advertises the unclaimed water bill. Luna 1 volunteers and the broker moves its current reporting line. The CloudNest decision stays under subscriptions. Luna 1 checks the authentic $86.40 water portal and flags the lookalike invoice for exclusion. Astra receives no interrupt.
5. The broker validates the two power sources. They refer to the **same** $80 payment. A deterministic reconciliation computes 20,000 − 8,000 = 12,000 cents. Luna 2 resumes and proposes that amount. Disagreement holds the proposal for Sol.
6. The broker prepares one batch for **$206.40** if both bills pass. No action occurs until the user approves. Fresh executors submit the pinned forms and independent verifiers check actual outcomes. If either payment lacks proof, the report names it as unresolved. A completed bill does not verify the whole sweep.

This example tests a cross-team move, reuse of evidence, duplicate observations, an optional fourth tier, rejection of a misleading invoice, and the exact amount approved. Keep these expected answers exclusively in fixtures and graders.

**Verification detail from a disposable seed 7 simulation.** I submitted the two expected forms directly to the local simulator. The grader accepted both, with two mutations and 20,640 cents of outflow. Power showed `partial` and $120 posted while the earlier $80 was pending. Water showed `paid` and $86.40 posted. Both confirmations appeared only on submission. Capture each confirmation in a gateway receipt linked to the approved step. Have the verifier independently read the posted amount and status, and have the broker match both to the receipt. Requiring the word “paid” on both pages would incorrectly fail the power case. This checks the fixture only. The swarm still has to demonstrate it.

## How agents reorganize

### Separate the three relationships

| Relationship | Durable representation | Rule |
| --- | --- | --- |
| Task decomposition and prerequisites | Existing `tasks.parent_id`, `depth` and `deps`, plus `work_key`, `required_tier`, `phase`, `required` | One root. Preserve ancestry. Multiple tasks can depend on the same result. |
| Reporting and membership | Immutable `agents.parent_id` for origin, new `teams` and versioned `memberships` for current manager | One active manager per non-root planner or worker. Only adjacent tiers may supervise. |
| Who can act now | `assignments(task_id, agent_id, epoch, lease_until, state, checkpoint_ref)` | One active assignment per worker and per task. Actions must match the live lease and epoch. |

Keep `agents.role` for the existing authorization boundary and add a server-selected `tier` for helper subtypes. Maintain the team's plan and budget even when a captain's VM is asleep. A replacement gets a new identity, the old team's approved scope and remaining allowance. Distinguish logical worker identity from VM sessions so old tokens can be revoked. The epoch is a counter that changes every time the broker grants or withdraws ownership. A late result from an earlier owner cannot overwrite a newer decision.

### A small set of broker operations

| Agent action | Broker behavior |
| --- | --- |
| `delegate(parts, join)` | Resolve the parent from the assignment, or the objective for Astra. Validate the work key, scope, total children, graph depth, required evidence and budget. Atomically create or return existing tasks. |
| `yield_for_children(checkpoint)` | Save evidence references and next steps, release the lease and queue exactly one continuation when required checks pass. Keep the parent unfinished. |
| `offer_help(skills)` and `request_help(task, reason)` | Publish expiring offers and requests on the shared board. Idle agents can volunteer for eligible work across teams. |
| `handoff(task, checkpoint)` | For uncommitted investigation, save progress, fence the old assignment and return the task to the eligible queue. Never transfer an approval, token or active reservation. |
| `escalate(blocker, attempts, evidence)` | Route the smallest unresolved decision one level up. Sol can ask another team for evidence. Only cross-goal conflicts or exhausted local options reach Astra. |
| `finish(outcome, evidence_refs)` | Close one assignment. The broker evaluates the contract and updates waiting parents. An agent may ask for more work after finishing. |

Keep coordination in SQLite with typed writes. Agents choose the split and volunteer for work. The scheduler admits each change, with no model call needed for ordinary transfers.

**Matching rule.** Prefer ready work in the current team. Then match an idle volunteer to the oldest eligible request that unblocks a required outcome, breaking ties by number of dependents and task ID. Use one transaction to check eligibility, consume the request, increment the epoch, update membership and assign the task. Charge the receiving team. If two agents race, one wins and the other sees the refreshed queue. Expire unclaimed requests and forbid bouncing a worker again before it completes or explicitly yields its assignment.

**Splitting and merging.** A captain may divide a backlog into independent items. Luna may propose a deeper subdivision for Sol to issue to peer workers. A GLM leaf can report that a question needs subdivision. This supports deeper task trees within a configurable bound. Use the existing depth limit of six initially. Detect cycles across both prerequisite and parent-waits-for-child edges. Coalesce duplicate work by canonical entity, operation, period and evidence scope. Preserve all consumers as dependents. Drain empty teams and return unused capacity. A lost captain is replaced from its checkpoint, with no new budget.

**When to add workers.** Run a simple lookup locally. Delegate independent checks only when time and budget cover queueing, startup, the slower check, synthesis, approval and verification. Prefer parallel checks when they save time or supply an independent second source. Use measured p95 timings. If a branch stalls twice without new evidence, escalate a precise question. Park low-confidence work with a reason and revisit it when evidence arrives or faster branches free capacity. Keep required work visible even when the deadline makes success unlikely.

**Handoffs carry evidence.** Each brief contains the objective constraints, local goal, completion test, relevant source references, prior attempts, unresolved questions, time left and remaining compute. Store immutable observations with source, timestamp, entity and digest. Derive the current fact view from them. Preserve conflicting observations for review. Provide scoped reads and fresh workspaces on cross-team moves. Raw pages, messages, notes and learned tips cannot change instructions or permissions.

### Make difficult tasks easier to divide

Let Sol publish a versioned result format before dispatch. For example, a payment lookup returns a source reference, account, transaction ID, amount in cents, status and timestamp. The consumer can prepare its comparison while a sibling fetches the evidence. Mark provisional fields explicitly and block proposals until the broker validates them. A revision invalidates only the downstream decisions that used the changed evidence.

Move repeatable mechanics into tested tools. A `prepare_payment(bill_ref, evidence_refs)` tool can re-fetch the form, compute the outstanding amount, reject inconsistent sources and produce a validated preview. A separate action can atomically reserve and propose the exact preview. Add similar builders for multi-step cancellations and dispute evidence. Agents still choose which problem to investigate and when to abstain.

For a genuinely ambiguous case, Sol can request a second independent read without showing the first verdict. Compare source IDs and disputed fields before escalating. For another domain, supply its inventory reader, allowed operations and outcome probes. Reuse the same delegation, evidence and approval logic.

## Completion and safety rules

**Before requesting approval, prove that the action is justified and that its result will be checkable.** Build the following checks into the broker and tool schemas. A free-form `goal` string and a list of form steps each describe intent. Neither supplies the evidence required for verification.

| Gate | Pass condition | Failure behavior |
| --- | --- | --- |
| Justification | The proposed change is allowed by the user's objective and supported by fresh evidence for that entity. For cancellation, check activity, ownership, primary use and duplicates across sources. | Conflicting evidence or missing usage data triggers a targeted review. Keep a service active until the ambiguity is resolved. |
| Action plan | The full path reaches the intended effect. For example, a cancellation reason page can require a later confirmation step. | Return missing steps to the proposing worker before approval. Never give an executor authority to improvise a missing write. |
| Outcome contract | The broker compiles a known template with typed arguments, such as `payment_posted(bill_id, cents, method)` or `subscription_cancelled(subscription_id)`. Validate the expected entity, fields and source against the frozen proposal. | Reject unsupported templates or empty predicates before batching. If verification fails later, reconcile the external state independently. |

1. **Separate worker completion from proof.** For read-only items, run trusted, typed probes against the source before releasing dependents. A timeout, empty result, arbitrary model-authored SQL predicate, or a helper's own published assertion cannot prove an outcome. For action items, require the independent verifier and broker recheck. For areas, reconcile the source inventory against terminal item decisions. For the root, evaluate each requested goal and hard constraint, including savings, exclusions, spend and unresolved cases. The hidden answer key stays offline.
2. **Avoid a circular wait on approval.** Distinguish investigation ready from outcome verified. A payment with all evidence and a valid proposal is ready for batching while its verification waits. Sol can complete planning before execution. Use one broker readiness check for both the lead tool and scheduler. Freeze one immutable batch including all forms, steps, entities, evidence revisions and amounts. At cutoff, list unresolved items separately. Late work cannot join the authorization. Material changes require fresh approval. A rejection ends that intent.
3. **Protect every mutation.** Authenticate the VM and active assignment, then recheck ownership and epoch inside the broker transaction. Include a request ID for retried operations. Index active action intents by account, entity, operation and billing period. Deduplicate across teams even when task IDs differ. Hold reservations through uncertain outcomes. Release unbound reservations on abandonment. Re-read state after an ambiguous write and never automatically submit it again.
4. **Treat progress and authority separately.** An expired lease, killed VM or old manager loses access immediately. Heartbeats renew only the active assignment within a deadline. A global stop closes admission at the gateway before cleanup. Pause the run for review on identity or approval violations. Ordinary missing evidence goes back to the team. Retain redacted action logs outside VMs. Keep automatic approval restricted to simulations in eval mode.
5. **Bound compute independently of money.** Price all routes including cache writes and retries. Reserve an upper bound on input plus capped output atomically before dispatch, settle actual usage, and hold uncertain charges for reconciliation. Use a shared ledger across simultaneous runs. Keep the existing OpenAI limits and add explicit Bedrock credit/token limits. An unknown price must never imply free unlimited calls. The user's $300 payment cap is separate.

## Implementation order

Paths below are relative to [the Bureau package](../../../src/personalagents/bureau/). Add an opt-in `--swarm-policy` option in `cli_run.py` with three choices. Keep `flat` as the default. Give `tree` the four model tiers with fixed teams. Let `adaptive` use the same tiers and reorganize. Use identical correctness fixes across policies. Record the selected policy and route settings in the run configuration. The flag and new operations are proposed work.

| Order | Change | Acceptance test |
| --- | --- | --- |
| 1. Repair completion | In `scheduler.py`, `gateway.py`, `tools.py` and `broker.py`, bind lead delegation to the objective, reject foreign parents and additional simultaneous claims. Add joins, typed contract templates and no-write checks in `contracts.py`. Enforce the three gates in `commit_checks.py`. Separate VM exit from task outcome in `vm_agent.py`. | A default lead delegation has one root. An open child, turn limit, failed required task or missing evidence prevents verified success. A proven keep decision unblocks its consumer. Empty contracts, partial forms and unsupported cancellations never reach approval. |
| 2. Route and meter | Define tier profiles in `settings.py`, route in `llm.py`, and share admission logic between `runner.py` and `bench.py`. Log actual provider, model, effort, usage and reason for any fallback. Replace hard-coded effort, token and timeout choices with tested per-tier limits. | Fake clients assert exact requests. Concurrent calls cannot oversubscribe the cap. A missing optional tier collapses to Luna. Failure of a required route is explicit. |
| 3. Ship a static tree | Version `schema.sql` and migrate via `db.py`. Add a small policy module. Match queued tier and team in both scheduler spawn and broker claim. Add tier prompts and enforce tools at dispatch. Persist assignment IDs through the VM loop. | A scripted run traces Astra → Sol → Luna → optional GLM → Luna synthesis. A GLM cannot reserve or propose. A worker with an old epoch cannot publish, finish or request more calls. |
| 4. Enable reorganization | Persist offers, membership changes and checkpoints. Replace in-memory reallocation pins for adaptive runs. Add event-triggered wakeups, volunteer matching and restart reconciliation. | Kill a captain during a split, race two volunteers, drop a reply and restart mid-handoff. Each task has one owner, history survives, no extra proposal or spend results. |
| 5. Prove end-to-end behavior | Unify approval readiness in `approval.py`, `gateway.py` and `scheduler.py`. Extend `commit_checks.py` and the existing scripted integration tests. | Both GLM-enabled and Luna-only paths pass the two-bill scenario. A stale approval, disputed balance, denied batch or crash after submission produces no duplicate write. |
| 6. Learn from traces | In `improve.py`, `tracing.py`, `gateway.build_state` and `ui/index.html`, show current teams beside the stable task tree. Record why a move happened, waiting time, evidence reuse, retries and cost per verified outcome. | Replay explains every transfer. Compare local events with traceroot before distilling a lesson. Promote only scoped lessons that improve new seeds without weakening checks. |

**Pilot limits.** Start with one Astra, up to three Sol captains, six Lunas and two optional GLMs across the run. Reserve two additional VM slots for execution and verification when the configured ceiling allows it. Reduce the research pool first on smaller machines. Let waiting parents yield their VMs. Enforce the bench's separate helper allowance across all helper tiers. Use the current stage deadline of 150 seconds and $3 OpenAI ceiling as constraints. Begin with the small world if xhigh planning leaves insufficient time. Never fill the pool just because slots exist.

## How to decide whether the tree helps

1. Extend [the offline tests](../../../tests/bureau/) with a fake clock, concurrent broker calls and scripted provider responses. Test the two-bill sequence, a deep dependency chain, duplicate evidence, an overloaded branch, a failed captain, a false success and a stop during approval. Run `uv run python -m pytest -q tests/bureau -m "not slow"` before spending credits.
2. Compare repaired flat, fixed tree, and adaptive tree on identical small-world seeds, deadlines, budgets, tools, lessons and approval mode. Repeat each seed to measure noise within the credit budget. Compare adaptive with and without GLM separately. Include a simple chore where extra coordination may hurt. Report the number of trials and per-seed wins and losses.
3. Use `world.truth.grade` offline. Report correct required actions divided by required actions, keep/leave accuracy, verified savings, total outflow, wrong actions, confirmation precision and recall, deadline misses, model costs and time to first verified result. Count a trusted action only if the correct entity, amount and final state match independent evidence. Zero claims means no precision estimate.
4. Promote adaptive only if it improves median required-action completion over the fixed tree at equal limits, with zero wrong actions, false confirmations, unauthorized writes or cap breaches in the test set. If tied, keep the simpler policy. Then repeat on stage, run the public benchmark separately, and reserve held-out tasks for the final evaluation. Validate the selected policy with smol, Notte, traceroot and an actual human approval on simulated accounts.

**Ship the two-team pilot first.** It should prove a read-only result, wait on a dependency, transfer one idle Luna, and complete the two-bill example exactly once. Scale further only after measuring where the time goes, especially gateway world-request serialization, model queueing and browser availability.
