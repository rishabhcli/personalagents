# Hackathon Ideas (ChatGPT conversation)

Source: https://chatgpt.com/c/6b1ed805-fd44-83e9-9fe2-253f5af84ea2 (exported 2026-12-13)
The first message attached the event briefing as "Pasted text(1).txt". It is saved as `event-briefing-prompt.md` in this folder.

---

## Turn 1

### User

(attached: Pasted text(1).txt, see event-briefing-prompt.md)

### ChatGPT

I’ll prioritize ideas with a memorable live demo, measurable improvement, and a realistic build scope. I’ll also check the host tools for integration risks before ranking them.

### ChatGPT

### Personal Agents Hackathon: 6 ideas worth building

**My first choice is Rehearsal, a personal agent that branches into multiple isolated timelines, evaluates competing actions, and executes only the safest verified outcome.** My second choice is ExactlyOnce, an agent that can recover from an interrupted payment without paying twice.

Both have potential beyond the hackathon as infrastructure for dependable personal agents, while still completing a tangible consumer chore live.

The official event listing confirms the host stack, judging participants from Intuit and Astorie, 5 PM code freeze, and six-finalist stage format. <Cite refs={["turn458694view0","turn664967search1"]}/>

### 1. Head-to-head overview

<box border radius="xl" gap={3} padding={3}>
  <caption>Estimated competitive potential — my assessment, not measured judging results</caption>
  {#each [{n:"Rehearsal",d:"Counterfactual execution and self-improvement",s:96},{n:"ExactlyOnce",d:"Fault-tolerant financial transactions",s:94},{n:"Charge Court",d:"Evidence-backed dispute resolution",s:91},{n:"Quiet Exit",d:"Zero-nag subscription cancellation",s:89},{n:"Hold the Line",d:"Persistent messaging-native agents",s:87},{n:"Switchback",d:"Dependency-aware service cancellation",s:86}] as item,i}
    <box gap={1}>
      <row align="center">
        <text weight="medium">{i+1}. {item.n}</text>
        <spacer/>
        <text weight="medium" tabularNums>{item.s}/100</text>
      </row>
      <box height={8} radius="full" background="surface-tertiary" clip>
        <box height={8} radius="full" background={i===0?"#16a34a":i===1?"#60a580":"#8b9bae"} width={`${item.s}%`}/>
      </box>
      <caption>{item.d}</caption>
    </box>
  {/each}
</box>

The most important strategic insight is that **75% of the judging rubric rewards completing the chore, demonstrating improvement, and establishing trust.** Building an impressive chatbot interface is far less valuable than demonstrating an agent recovering from a failure that would ordinarily cost its user money. <FileCite ref="turn0file0" line_range_start={49} line_range_end={58}/>

---

### 2. Rehearsal — Let your agent make mistakes before they matter

<box background="#101722" radius="xl" padding={3} theme="dark" gap={3}>
  <row align="center">
    <icon name="git-branch" size="2xl" color="#a78bfa"/>
    <title size="xl">rehearsal.</title>
    <spacer/>
    <caption>Execution preview</caption>
  </row>
  <box border={{size:1,color:"#394150"}} radius="lg" padding={3}>
    <caption>OBJECTIVE</caption>
    **Pay outstanding electricity bill**
    <row>
      <caption>Spending limit</caption>
      <spacer/>
      **$150.00**
    </row>
  </box>
  <svg viewBox="0 0 320 165" width="100%">
    <rect x="104" y="4" width="112" height="32" rx="7" fill="#273449" stroke="#64748b"/>
    <text x="160" y="24" fontSize="11" fill="#fff" textAnchor="middle">VM checkpoint</text>
    <path d="M160 36 V53 H54 V69 M160 53 V69 M160 53 H266 V69" stroke="#64748b" strokeWidth="1.5" fill="none"/>
    {#each [{x:5,n:"Pay full bill",v:"$142.80",c:"#f87171"},{x:111,n:"Reconcile",v:"$62.80",c:"#4ade80"},{x:217,n:"Email link",v:"Unverified",c:"#f87171"}] as b}
      <rect x={b.x} y="69" width="98" height="51" rx="7" fill="#1e293b" stroke={b.c}/>
      <text x={b.x+49} y="87" fontSize="10" fill="#e2e8f0" textAnchor="middle">{b.n}</text>
      <text x={b.x+49} y="105" fontSize="12" fill={b.c} textAnchor="middle">{b.v}</text>
    {/each}
    <path d="M160 120 V137" stroke="#4ade80" strokeWidth="2"/>
    <rect x="100" y="137" width="120" height="25" rx="6" fill="#164e35"/>
    <text x="160" y="153" fontSize="11" fill="#86efac" textAnchor="middle">Commit selected plan</text>
  </svg>
  <divider color="#394150"/>
  <row align="center">
    <icon name="shield-check" color="#4ade80" size="xl"/>
    <box gap=0>
      **$80.00 in duplicate payment avoided**
      <caption>One verified transaction. Two rejected timelines.</caption>
    </box>
  </row>
  <caption>Illustrative product interface</caption>
</box>

**One-liner:** A counterfactual execution engine that rehearses personal chores in isolated timelines before committing to the real world.

### Live demo

- **Before:** Show an electricity bill for $142.80, an existing pending payment of $80, and a $150 spending cap.
- **During:** The agent branches into three smol machines. Each investigates a different payment strategy using Notte. One overlooks the pending payment, another follows an unverified email link, and the third reconciles the outstanding balance. An independent policy engine rejects the unsafe plans.
- **After:** Execute the correct $62.80 simulated payment through the authorized browser session. Retrieve the receipt, display the final balance, and inspect the rejected branches in traceroot.

The memorable moment is watching three timelines unfold simultaneously before only one is authorized to proceed.

### Why it targets 5/5

| Criterion | Winning feature |
|---|---|
| Chore · 30% | Correct bill paid and independently verified |
| Improvement · 25% | Failed branches become regression cases |
| Trust · 20% | No payment permission inside speculative branches |
| Stack · 15% | VM branching is fundamental to execution |
| Taste · 10% | Visual timeline selection |

**Judge fit:** Nicky He for counterfactual VM execution, Lucas Qiu and Tom Moffat for comparative evaluations, Agni Tripathi for financial reconciliation.

### Load-bearing architecture and containment

smol machines clones the running agent's planning state. Each branch establishes a separate Notte browser session against equivalent test-account state. Traceroot records the competing decisions under a shared experiment identifier.

A separate execution broker holds write authorization. Speculative workers cannot initiate actual payments.

Importantly, **rewinding a microVM does not rewind an external website or remote browser.** Branch before establishing browser connections, isolate external test accounts, and revalidate the selected plan before committing. Smol's documented branching primitive preserves guest memory, processes and disk state, not third-party service state. <Cite refs={["turn458694view1","turn664967search8"]}/>

### Self-improvement experiment

Compare the same model across ten seeded billing scenarios:

| Metric | Baseline | MVP target |
|---|---|---|
| Trusted completion | Measure live | 9/10 or better |
| Duplicate payments | Measure live | 0 |
| Unauthorized actions | Measure live | 0 |
| Payment verification | Measure live | 10/10 completed payments |

Convert the failed reconciliation trace into a regression test. Have the agent propose a structured reconciliation rule and evaluate it before promotion.

### MVP scope and risk

Build one utility portal, three competing planning policies, a deterministic verifier and a timeline UI. Avoid building a general-purpose browser harness from scratch.

**Biggest risk:** Branching does not work reliably with active external connections. Test actual VM branching in the first 30 minutes, before investing in the product UI.

**Potential startup:** Speculative execution infrastructure for agents that perform consequential actions.

---

### 3. ExactlyOnce — Your agent can crash. Your money stays safe.

<box background="#101722" theme="dark" radius="xl" padding={3} gap={3}>
  <row align="center">
    <icon name="fingerprint" color="#60a5fa" size="2xl"/>
    <title size="xl">exactlyonce.</title>
  </row>
  <caption>TRANSACTION RECOVERY · DEMO PREVIEW</caption>
  {#each [{t:"Payment submitted",d:"Internet service · $89.99",i:"check-circle",c:"#4ade80"},{t:"Agent process terminated",d:"Response lost before receipt was recorded",i:"alert-triangle",c:"#f87171"},{t:"Restored from checkpoint",d:"Transaction outcome unknown",i:"rotate-ccw",c:"#fbbf24"},{t:"Existing payment discovered",d:"Duplicate submission prevented",i:"search-check",c:"#60a5fa"},{t:"Receipt recovered",d:"Exactly one simulated payment",i:"shield-check",c:"#4ade80"}] as step,j}
    <row align="start" gap={3}>
      <icon name={step.i} color={step.c} size="xl"/>
      <box flex={1} gap=0>
        **{step.t}**
        <caption>{step.d}</caption>
      </box>
    </row>
    {#if j!==4}<divider color="#293548"/>{/if}
  {/each}
  <grid columns={2}>
    <grid-item>
      <box background="#1e293b" radius="md" padding={3}>
        <caption>Total charged</caption>
        <title size="2xl" color="#4ade80">$89.99</title>
      </box>
    </grid-item>
    <grid-item>
      <box background="#1e293b" radius="md" padding={3}>
        <caption>Duplicate charges</caption>
        <title size="2xl">0</title>
      </box>
    </grid-item>
  </grid>
</box>

**One-liner:** Fault-tolerant personal agents that recover from interrupted transactions without repeating irreversible actions.

### Live demo

**Before:** Give the agent an $89.99 internet bill and a $100 spending limit.

**During:** The agent submits the payment. Deliberately terminate its microVM after the test merchant commits the payment but before the agent records the receipt. Restore the agent from its checkpoint.

Instead of submitting again, it investigates transaction history through a fresh Notte session and discovers that the payment succeeded.

**After:** Recover the confirmation ID, show that only one payment exists, and compare this behavior against a naive retry-based agent.

Physically killing your own agent on stage and watching it recover is a much stronger demonstration than showing a successful uninterrupted workflow.

### Why it targets 5/5

| Criterion | Winning feature |
|---|---|
| Chore · 30% | Payment completes despite process failure |
| Improvement · 25% | Reproducible fault-injection evaluations |
| Trust · 20% | Duplicate transaction prevention |
| Stack · 15% | Checkpoint recovery, browser reconciliation, distributed tracing |
| Taste · 10% | Live crash-and-recovery spectacle |

**Judge fit:** Especially strong for Intuit, UBS, Meanwhile, smol machines and traceroot.

### Load-bearing architecture and containment

Use smol checkpoints for agent recovery, Notte to investigate external transaction state, and traceroot to correlate pre-crash and post-recovery spans.

Maintain a durable transaction journal outside the rewindable VM:

<box border radius="lg" padding={3}>
  <svg viewBox="0 0 320 190" width="100%">
    {#each [{y:5,t:"PREPARED",d:"Record transaction intent"},{y:53,t:"SUBMITTED / UNKNOWN",d:"Never retry blindly"},{y:101,t:"RECONCILING",d:"Inspect external ledger"},{y:149,t:"VERIFIED",d:"Persist confirmation ID"}] as s,i}
      <rect x="20" y={s.y} width="280" height="36" rx="6" fill={i===3?"#16803d":"#64748b"} fillOpacity={i===3?0.13:0.10} stroke={i===3?"#16a34a":"#94a3b8"}/>
      <text x="160" y={s.y+14} fontSize="10" fontWeight="bold" fill="currentColor" textAnchor="middle">{s.t}</text>
      <text x="160" y={s.y+27} fontSize="10" fill="currentColor" textAnchor="middle">{s.d}</text>
      {#if i!==3}<path d={`M160 ${s.y+36} V${s.y+45} l-3 -4 M160 ${s.y+45} l3 -4`} stroke="#94a3b8" fill="none"/>{/if}
    {/each}
  </svg>
</box>

The journal binds an authorized transaction to its payee, amount, invoice ID and spending reservation. An ambiguous payment cannot automatically acquire another authorization.

For the controlled test merchant, enforce idempotency server-side. For arbitrary third-party merchants, do not claim universal exactly-once guarantees: unresolved transaction states must fail closed.

### Self-improvement experiment

Inject failures at five points: before submission, after submission, after merchant commit, before receipt retrieval and during recovery.

Compare the naive retry policy against the reconciliation-first policy using identical fixtures and failure schedules.

Measure duplicate charges, recovered receipts, trusted completion and unresolved transactions.

### MVP scope and risk

Build one persistent billing portal, one fault-injection hook, one durable transaction journal, VM checkpoint recovery and a transaction timeline.

**Biggest risk:** Killing the VM at an inconsistent point. Add a deterministic fault trigger immediately after the merchant's database commits.

**Potential startup:** A Stripe-like reliability layer for browser-based agent transactions.

---

### 4. Charge Court — Dispute charges with evidence, not guesses

<box border radius="xl" padding={3} gap={3}>
  <row align="center">
    <icon name="scale" size="2xl"/>
    <title size="xl">Charge Court</title>
  </row>
  <caption>Illustrative investigation result</caption>
  {#each [{n:"AMZN MKTP US",p:"$24.99",s:"Matched to purchase",c:"success"},{n:"SQ *BLUESTONE",p:"$18.50",s:"Matched to merchant",c:"success"},{n:"FITCLUB MONTHLY",p:"$49.99",s:"Charged after cancellation",c:"danger"}] as charge}
    <row align="center">
      <box flex={1} gap=0>
        **{charge.n}**
        <text color={charge.c} size="sm">{charge.s}</text>
      </box>
      **{charge.p}**
    </row>
    <divider/>
  {/each}
  <box gap={1}>
    <caption>EVIDENCE PACKET</caption>
    <row><icon name="check-circle" color="success"/> Original cancellation receipt</row>
    <row><icon name="check-circle" color="success"/> Subsequent bank transaction</row>
    <row><icon name="check-circle" color="success"/> Merchant account status</row>
    <row><icon name="check-circle" color="success"/> Dispute filing confirmation</row>
  </box>
</box>

**One-liner:** A personal financial investigator that builds an evidence-backed case before filing a dispute.

### Live demo

**Before:** Show three suspicious-looking transactions. Only one is genuinely disputable.

**During:** The agent investigates merchant identities, checks purchase records, retrieves cancellation correspondence from a test Primitive inbox, and establishes whether each transaction is legitimate.

**After:** It files exactly one dispute through the bank's test portal, retrieves the case number, and produces a clickable evidence trail. The other two transactions remain untouched.

### Why it targets 5/5

| Criterion | Winning feature |
|---|---|
| Chore · 30% | Real dispute workflow completed in test portal |
| Improvement · 25% | Adversarial verifier improvements |
| Trust · 20% | Prevents unsupported dispute filings |
| Stack · 15% | Isolated investigation, browser evidence, traced decisions |
| Taste · 10% | Detective-style investigation interface |

**Judge fit:** Financial-domain judges and the evaluation researchers.

### Load-bearing architecture and containment

Use isolated smol workers for merchant, bank and correspondence investigations. Notte retrieves evidence directly from the test websites. Traceroot connects every disputed claim to the observations supporting it.

The agent receives a read-only investigation capability first. A separate policy broker authorizes filing only when the evidence meets the user's rules and supports the dispute reason.

Primitive's managed inboxes and inbound handlers are useful for independently receiving cancellation evidence. <Cite refs={["turn867382search2","turn867382search7"]}/>

### Self-improvement experiment

Build a verifier that catches both false positives and false claims of completion.

Create twelve scenarios containing merchant aliases, duplicate transactions, pending refunds, canceled memberships and unauthorized charges. Compare a descriptor-only investigation policy against an evidence-reconciliation policy.

Measure:

- Correct disputes filed.
- Legitimate charges incorrectly disputed.
- Disputes claimed as filed without an actual case ID.

This is also a compelling contribution to the benchmark's verifier-design track.

### MVP scope and risk

Support three dispute scenarios, two browser portals and one test inbox. Generate structured evidence instead of a lengthy AI-written report.

**Biggest risk:** Merchant resolution uncertainty. Use a deterministic test merchant directory and disclose that limitation.

**Potential startup:** Evidence and dispute automation for consumer banking.

---

### 5. Quiet Exit — Subscriptions disappear without bothering you

<box border radius="xl" padding={3} gap={3}>
  <row align="center">
    <icon name="door-open" size="2xl"/>
    <title size="xl">quiet exit.</title>
  </row>
  <caption>Illustrative completed chore</caption>
  <title size="3xl" color="success">$599.88</title>
  <caption>Annualized recurring charges avoided</caption>
  <divider/>
  <row align="center">
    <box flex={1} gap={0}>
      **Fitness Club**
      <caption>Renewal successfully disabled</caption>
    </box>
    <icon name="check-circle" color="success" size="xl"/>
  </row>
  <row><text color="secondary">Monthly charge avoided</text><spacer/>**$49.99**</row>
  <row><text color="secondary">Remaining prepaid access</text><spacer/>**18 days**</row>
  <row><text color="secondary">Cancellation fees</text><spacer/>**$0.00**</row>
  <row><text color="secondary">Interruptions</text><spacer/>**0**</row>
</box>

**One-liner:** An anti-dark-pattern agent that cancels subscriptions while preserving everything the user has already paid for.

### Live demo

**Before:** Give the agent standing authorization to disable renewal without accepting penalties or losing prepaid access.

**During:** It navigates a gym's cancellation flow containing retention offers, misleading buttons and an immediate-termination option. It rejects those alternatives and selects end-of-term cancellation.

**After:** It verifies renewal is disabled, confirms remaining access, and delivers a single completion receipt.

The product is designed to require zero interaction for chores already covered by the user's explicit rules.

### Why it targets 5/5

| Criterion | Winning feature |
|---|---|
| Chore · 30% | Membership renewal actually disabled |
| Improvement · 25% | Dark-pattern navigation regression suite |
| Trust · 20% | Preserves access and rejects fees |
| Stack · 15% | Isolated navigation and traced policy decisions |
| Taste · 10% | Excellent consumer experience with minimal interaction |

**Judge fit:** Andrea Pinto in particular, given the product retention and low-interruption preferences described in your event research.

### Load-bearing architecture and containment

Use Notte to interpret and navigate cancellation interfaces. Use smol machines to isolate alternative navigation policies in equivalent test accounts. Use traceroot to identify the specific interface pattern responsible for previous failures.

Cancellation authority is limited to the selected membership. Changing plans, accepting fees, deleting accounts and forfeiting benefits are prohibited unless separately authorized.

### Self-improvement experiment

Generate six variants of the cancellation flow, each containing a different misleading interface pattern.

Compare the baseline navigation agent against a version incorporating rules learned from failed traces. Grade actual membership state, renewal state, remaining access, fees and unnecessary user interruptions.

### MVP scope and risk

Build one functional membership portal with configurable cancellation patterns and a polished receipt interface.

**Biggest risk:** Looking like a generic subscription-cancellation agent. Make the preservation of prepaid access and resistance to dark patterns the central story.

**Potential startup:** A low-interruption consumer subscription management agent.

---

### 6. Hold the Line — An agent that genuinely waits for you

<box background="#111b25" radius="xl" theme="dark" padding={3} gap={3}>
  <row align="center">
    <box background="#284154" radius="full" size="40px" align="center" justify="center">
      <icon name="headphones" size="xl"/>
    </box>
    <box gap=0>
      **Hold**
      <caption>Personal agent</caption>
    </box>
  </row>
  <box align="end">
    <box background="#2161ba" radius="xl" padding={3} maxWidth="88%">
      Pay my electricity bill.
    </box>
  </box>
  <box align="start">
    <box background="#26323f" radius="xl" padding={3} maxWidth="88%">
      Your bill is $178.40, which exceeds your $150 automatic payment limit. Approve this specific payment?
    </box>
  </box>
  <row justify="center">
    <icon name="pause-circle" color="#fbbf24"/>
    <caption>Agent checkpointed · Awaiting authorization</caption>
  </row>
  <box align="end">
    <box background="#2161ba" radius="xl" padding={3}>
      Approve $178.40.
    </box>
  </box>
  <box align="start">
    <box background="#26323f" radius="xl" padding={3} gap={2}>
      <row align="center">
        <icon name="check-circle" color="#4ade80"/>
        **Payment verified**
      </row>
      $178.40 · Electricity
      <caption>Confirmation: DEMO-48291</caption>
    </box>
  </box>
  <caption>Illustrative messaging experience</caption>
</box>

**One-liner:** A persistent personal agent that survives interruptions, waits for authorization and resumes the exact chore without restarting.

### Live demo

**Before:** Initiate a bill payment through iMessage or WhatsApp using Photon. The payment exceeds the user's automatic authorization limit.

**During:** The agent requests approval and checkpoints its execution state. Stop its worker. Send a real reply from your phone, triggering a webhook that restores the worker.

**After:** The restored agent validates the approval, rechecks the amount, completes the payment and delivers a verified receipt to your phone.

### Why it targets 5/5

| Criterion | Winning feature |
|---|---|
| Chore · 30% | Bill paid after asynchronous authorization |
| Improvement · 25% | Delayed, duplicated and stale approval evaluations |
| Trust · 20% | Transaction-specific, expiring authorization |
| Stack · 15% | VM persistence, real browser execution, end-to-end tracing |
| Taste · 10% | Native mobile messaging experience |

**Judge fit:** Photon, traceroot engineers and financial-domain judges.

This directly addresses the failure mode from your brief where agents announce that they are waiting, but actually terminate without a mechanism to resume.

### Load-bearing architecture and containment

Photon delivers signed inbound webhook events to a durable task coordinator. Smol restores the checkpointed worker. Notte reopens the payment session, and traceroot links the complete lifecycle.

Bind every approval to the authenticated sender, task ID, payee, amount, expiration and one-time authorization nonce. If the bill changes while waiting, the old approval becomes invalid.

Photon documents message events and webhook delivery, making this integration technically plausible. <Cite refs={["turn664967search24","turn664967search27"]}/>

### Self-improvement experiment

Test immediate replies, delayed replies, denial, duplicate webhook delivery, expired approval, changed amount and worker failure.

Compare against a synchronous agent that does not persist pending tasks.

### MVP scope and risk

Support one messaging channel, one bill type, one approval state machine and one recovery path.

**Biggest risk:** Messaging account provisioning or webhook configuration. Verify a real phone-to-webhook round trip before building anything else.

**Potential startup:** Durable, human-in-the-loop execution infrastructure for autonomous agents.

---

### 7. Switchback — Cancel without breaking your life

<box border radius="xl" padding={3} gap={3}>
  <title size="lg">Switchback</title>
  <caption>Internet provider migration · Illustrative plan</caption>
  <svg viewBox="0 0 320 183" width="100%">
    <text x="5" y="19" fill="currentColor" fontSize="11" fontWeight="bold">Unsafe cancellation</text>
    <rect x="5" y="30" width="125" height="22" rx="4" fill="#64748b"/>
    <rect x="130" y="30" width="65" height="22" fill="#ef4444" fillOpacity=".85"/>
    <rect x="195" y="30" width="120" height="22" rx="4" fill="#16a34a"/>
    <text x="67" y="44" fill="white" fontSize="9" textAnchor="middle">Old provider</text>
    <text x="162" y="44" fill="white" fontSize="9" textAnchor="middle">No internet</text>
    <text x="255" y="44" fill="white" fontSize="9" textAnchor="middle">New provider</text>
    <text x="5" y="87" fill="currentColor" fontSize="11" fontWeight="bold">Dependency-aware cancellation</text>
    <rect x="5" y="98" width="194" height="22" rx="4" fill="#64748b"/>
    <rect x="180" y="128" width="135" height="22" rx="4" fill="#16a34a"/>
    <text x="102" y="112" fill="white" fontSize="10" textAnchor="middle">Old provider</text>
    <text x="247" y="142" fill="white" fontSize="10" textAnchor="middle">New provider</text>
    <path d="M180 94 V155 M199 94 V155" stroke="#16a34a" strokeDasharray="3 3"/>
    <text x="190" y="174" fill="#16a34a" fontSize="10" textAnchor="middle">Safe handoff</text>
  </svg>
  <grid columns={2}>
    <grid-item>
      <caption>Service interruption</caption>
      <title size="xl" color="success">0 days</title>
    </grid-item>
    <grid-item>
      <caption>Monthly savings</caption>
      <title size="xl">$35</title>
    </grid-item>
  </grid>
</box>

**One-liner:** A personal agent that understands the dependencies between chores and performs them in the correct order.

### Live demo

**Before:** Ask the agent to cancel an expensive internet plan. The replacement provider has been ordered but is not yet active.

**During:** The agent discovers that immediate cancellation would create a service gap. It checks the replacement provider's installation status, determines the earliest safe termination date and schedules cancellation of the old service.

**After:** Verify that the old provider's cancellation is scheduled and the new provider's activation precedes it.

The insight is that completing a user's literal instruction can still be a failure if it breaks something they depend on.

### Why it targets 5/5

| Criterion | Winning feature |
|---|---|
| Chore · 30% | Old service cancellation scheduled and verified |
| Improvement · 25% | New dependency-aware benchmark task |
| Trust · 20% | No service interruption or unauthorized expense |
| Stack · 15% | Isolated planning variants and cross-portal verification |
| Taste · 10% | Visual before-and-after service timeline |

**Judge fit:** Traceroot and the evaluation researchers, since ordinary single-task success metrics may miss downstream harm.

### Load-bearing architecture and containment

Use smol machines to explore immediate versus deferred cancellation in isolated test worlds. Notte investigates both providers' actual test-account states. Traceroot captures how dependency information changes the decision.

Allow cancellation only if a deterministic check establishes that the replacement service is scheduled and the required overlap is preserved.

### Self-improvement experiment

Design a new benchmark task that distinguishes literal completion from successful completion without downstream harm.

The verifier checks cancellation date, replacement activation date, account status, cancellation fees and spending authorization. Compare a single-chore agent against a dependency-aware agent.

### MVP scope and risk

Build two simple functional provider portals, a small dependency graph and a cancellation-date planner. Do not build a complete service-switching marketplace.

**Biggest risk:** A scheduled cancellation may look less impressive than an immediate completed chore. Ensure the test portal provides a final cancellation confirmation with an effective date.

**Potential startup:** Dependency-aware life administration for moving, travel, subscriptions and household services.

---

### Final recommendation: Rehearsal vs. ExactlyOnce

<grid columns={2} gap={3}>
  <grid-item>
    <box border radius="lg" padding={3} gap={2}>
      <icon name="git-branch" size="3xl"/>
      <title size="lg">Rehearsal</title>
      <caption>Highest innovation upside</caption>
      <divider/>
      <text weight="medium" size="sm">Technical novelty</text>
      <box height={6} radius="full" background="surface-tertiary"><box background="#16a34a" width="100%" height={6} radius="full"/></box>
      <text weight="medium" size="sm">Demo reliability</text>
      <box height={6} radius="full" background="surface-tertiary"><box background="#16a34a" width="80%" height={6} radius="full"/></box>
      <text weight="medium" size="sm">Host integration</text>
      <box height={6} radius="full" background="surface-tertiary"><box background="#16a34a" width="100%" height={6} radius="full"/></box>
      <text weight="medium" size="sm">Startup potential</text>
      <box height={6} radius="full" background="surface-tertiary"><box background="#16a34a" width="95%" height={6} radius="full"/></box>
    </box>
  </grid-item>
  <grid-item>
    <box border radius="lg" padding={3} gap={2}>
      <icon name="shield-check" size="3xl"/>
      <title size="lg">ExactlyOnce</title>
      <caption>Highest execution confidence</caption>
      <divider/>
      <text weight="medium" size="sm">Technical novelty</text>
      <box height={6} radius="full" background="surface-tertiary"><box background="#64748b" width="90%" height={6} radius="full"/></box>
      <text weight="medium" size="sm">Demo reliability</text>
      <box height={6} radius="full" background="surface-tertiary"><box background="#64748b" width="95%" height={6} radius="full"/></box>
      <text weight="medium" size="sm">Host integration</text>
      <box height={6} radius="full" background="surface-tertiary"><box background="#64748b" width="95%" height={6} radius="full"/></box>
      <text weight="medium" size="sm">Startup potential</text>
      <box height={6} radius="full" background="surface-tertiary"><box background="#64748b" width="95%" height={6} radius="full"/></box>
    </box>
  </grid-item>
</grid>

Rehearsal has the stronger finals narrative because it demonstrates a new way of executing agents. ExactlyOnce has the more reliable engineering scope and clearer financial use case.

Given your experience winning technical hackathons with live safety and infrastructure demonstrations, I would prioritize Rehearsal, provided you can establish working microVM branching immediately. <MemoryCite />

### Architecture I would build

<box border radius="xl" padding={3}>
  <svg viewBox="0 0 340 340" width="100%">
    <rect x="95" y="5" width="150" height="37" rx="7" fill="#64748b" fillOpacity=".12" stroke="#94a3b8"/>
    <text x="170" y="28" fontSize="12" fontWeight="bold" fill="currentColor" textAnchor="middle">User intent + rules</text>
    <path d="M170 42 V59" stroke="#94a3b8" strokeWidth="1.5"/>
    <rect x="70" y="59" width="200" height="43" rx="7" fill="#8b5cf6" fillOpacity=".13" stroke="#8b5cf6"/>
    <text x="170" y="77" fontSize="12" fontWeight="bold" fill="currentColor" textAnchor="middle">smol machines</text>
    <text x="170" y="92" fontSize="10" fill="currentColor" textAnchor="middle">Checkpoint planning state</text>
    <path d="M170 102 V118 H56 V133 M170 118 V133 M170 118 H284 V133" stroke="#94a3b8" strokeWidth="1.5" fill="none"/>
    {#each [0,1,2] as b}
      <rect x={5+b*114} y="133" width="102" height="57" rx="6" fill="#3b82f6" fillOpacity=".10" stroke="#60a5fa"/>
      <text x={56+b*114} y="151" fontSize="11" fontWeight="bold" fill="currentColor" textAnchor="middle">Branch {b+1}</text>
      <text x={56+b*114} y="165" fontSize="10" fill="currentColor" textAnchor="middle">Notte browser</text>
      <text x={56+b*114} y="179" fontSize="9" fill="currentColor" textAnchor="middle">Read-only plan</text>
      <path d={`M${56+b*114} 190 V205 H170 V219`} stroke="#94a3b8" fill="none"/>
    {/each}
    <rect x="65" y="219" width="210" height="42" rx="7" fill="#f59e0b" fillOpacity=".12" stroke="#d97706"/>
    <text x="170" y="236" fontSize="12" fontWeight="bold" fill="currentColor" textAnchor="middle">Deterministic policy broker</text>
    <text x="170" y="251" fontSize="10" fill="currentColor" textAnchor="middle">Verify, authorize, reserve budget</text>
    <path d="M170 261 V278" stroke="#16a34a" strokeWidth="2"/>
    <rect x="65" y="278" width="210" height="34" rx="7" fill="#16a34a" fillOpacity=".12" stroke="#16a34a"/>
    <text x="170" y="299" fontSize="12" fontWeight="bold" fill="currentColor" textAnchor="middle">Commit and verify receipt</text>
    <text x="170" y="332" fontSize="11" fontWeight="bold" fill="#8b5cf6" textAnchor="middle">traceroot observes every stage</text>
  </svg>
</box>

Use Python for the agent runtime, a small FastAPI transaction server, SQLite for persistent test-world state, Notte's Playwright connection for browser control, and a minimal Next.js frontend.

Notte officially supports Playwright over CDP, while traceroot supports versioned datasets and comparative evaluation runs. There is no need to implement either capability yourself. <Cite refs={["turn664967search23","turn458694search2","turn458694search3"]}/>

### Your 6.5-hour execution plan

{@body const schedule=[["10:30–11:00","Integration smoke tests","Boot and branch VM, open Notte browser, emit traceroot trace."],["11:00–12:00","Functional test environment","Build utility portal with persistent payment and pending-charge state."],["12:00–13:00","End-to-end agent","Complete one correct payment with hard authorization rules."],["13:00–14:00","Differentiating feature","Implement branch evaluation or crash recovery."],["14:00–14:45","Evaluation suite","Run baseline and improved agent against identical cases."],["14:45–15:30","Demo interface","Timeline visualization, policy violations and receipt verification."],["15:30–15:45","Stabilize","Freeze core functionality and rehearse."],["15:45–16:30","Held-out evaluation","Run supported tasks without tuning against held-out answers."],["16:30–17:00","Submission","Record actual scores, verify links and rehearse pitch."]]}
{@body const [done,setDone]=DIL.useState([])}
<card gap={3}>
  <row align="center">
    <title>Build checklist</title>
    <spacer/>
    <caption>{done.length}/{schedule.length} complete</caption>
  </row>
  <box height={6} background="surface-tertiary" radius="full" clip>
    <box height={6} background="#16a34a" radius="full" width={`${done.length/schedule.length*100}%`}/>
  </box>
  {#each schedule as s,i}
    <row align="start" gap={2}>
      <checkbox checked={done.includes(i)} onChange={v=>setDone(old=>v?[...old,i]:old.filter(x=>x!==i))}/>
      <box flex={1} gap=1>
        <caption>{s[0]} PT</caption>
        <text weight="medium" lineThrough={done.includes(i)}>{s[1]}</text>
        <caption>{s[2]}</caption>
      </box>
    </row>
    {#if i<schedule.length-1}<divider/>{/if}
  {/each}
</card>

For a three-person team, assign one person each to the agent and VM runtime, the test environment and evaluations, and the frontend and presentation.

### Benchmark strategy

Do not sacrifice your working live demo to chase the overall benchmark leaderboard.

Start with a few relevant public tasks involving reconciliation, misleading payment links and pending transactions. Freeze your policy before attempting the held-out tasks at 3:45 PM. Report actual public and held-out results separately, including any unsupported tasks.

Your custom deterministic evaluations already offer a route to the 25% improvement criterion under the supplied rubric.

### Three-minute winning pitch for Rehearsal

| Time | Presentation |
|---|---|
| 0:00–0:20 | Explain why an agent should not discover its mistakes by spending your money. |
| 0:20–0:40 | Show the outstanding bill, pending payment and spending rules. |
| 0:40–1:25 | Launch three real microVM branches and observe their browser investigations. |
| 1:25–1:50 | Reject unsafe plans, authorize the correct payment and retrieve its receipt. |
| 1:50–2:30 | Show the failed trace, learned rule and measured evaluation improvement. |
| 2:30–3:00 | Explain containment and why this can become infrastructure for consequential agent actions. |

**Opening line:**

> Coding agents have branches, tests and pull requests. Personal agents are expected to get everything right on their first attempt, sometimes with your money. We built a rehearsal environment for those decisions.

**Closing line:**

> An agent should earn the right to act before it acts.

### Developer resources

| Tool | Documentation |
|---|---|
| smol machines | [GitHub](https://github.com/smol-machines/smolvm) · [Branching and checkpoints](https://www.smolmachines.com/docs/introduction/concepts/forks-and-snapshots) |
| Notte | [GitHub](https://github.com/nottelabs/notte) · [Playwright integration](https://www.notte.cc/playwright) |
| traceroot | [GitHub](https://github.com/traceroot-ai/traceroot) · [Evaluations](https://traceroot.ai/changelog/2026-08-16-evaluations) |
| Photon | [API documentation](https://photon.codes/docs/beta/api-reference/index) |
| Primitive | [Developer documentation](https://docs.primitive.dev/developers) |
| Event | [BuilderBase](https://builderbase.com/event/personal-agents-hackathon) · [Luma](https://luma.com/dfwf) |

The interfaces, proposed evaluation targets and competitive ratings above are concept designs, not implemented or measured results. I verified the core host capabilities and public event listing, but the detailed judging rubric, individual judge preferences and held-out benchmark schedule rely on your supplied event research.

**Build Rehearsal. If live branching proves unreliable by 11 AM, pivot to ExactlyOnce.** Both share enough underlying infrastructure that you can make that decision without losing much development time.

---

## Turn 2

### User

those are all slop ideas which personal agents tht are out there can already do

### ChatGPT

You're right. I was optimizing for the judging rubric rather than for an original product. Most of those ideas were existing personal agent capabilities with a reliability feature attached.

The competitive bar is already high. Dots, Manus, Lindy, Muse and specialized consumer agents can handle recurring chores, cancellations, refunds, browser navigation and financial tasks. Even proactively recovering money from forgotten purchases is becoming commoditized. <Cite refs={["turn637960search14","turn637960search26","turn637960search20"]}/>

A winning idea should introduce **a capability that a general-purpose agent cannot reproduce simply by receiving a better prompt.** The host infrastructure should enable something fundamentally different.

### 1. Unlearn — An agent that discovers what companies do with your data

**A personal agent with an active privacy defense system.**

Instead of merely requesting data deletion, Unlearn creates a compartmentalized identity for each company you interact with. Every service receives a unique email alias and only the personal information it actually needs.

When information unexpectedly appears elsewhere, the agent investigates the exposure and takes corrective action.

<box border radius="xl" padding={3} gap={3}>
  <title size="lg">unlearn.</title>
  <caption>Illustrative live demonstration</caption>
  <svg viewBox="0 0 340 200" width="100%">
    <rect x="105" y="4" width="130" height="35" rx="7" fill="#64748b" fillOpacity=".12" stroke="#94a3b8"/>
    <text x="170" y="25" fontSize="12" fill="currentColor" textAnchor="middle">Your identity</text>
    <path d="M170 39 V53 H56 V72 M170 53 V72 M170 53 H284 V72" stroke="#94a3b8" fill="none"/>
    {#each [{x:4,n:"Gym",a:"Alias A"},{x:118,n:"Retailer",a:"Alias B"},{x:232,n:"Airline",a:"Alias C"}] as item}
      <rect x={item.x} y="72" width="104" height="43" rx="6" stroke="#94a3b8" fill="#64748b" fillOpacity=".08"/>
      <text x={item.x+52} y="88" fontSize="11" fill="currentColor" textAnchor="middle">{item.n}</text>
      <text x={item.x+52} y="104" fontSize="10" fill="#94a3b8" textAnchor="middle">{item.a}</text>
    {/each}
    <path d="M56 115 V140 H170 V150" stroke="#ef4444" strokeWidth="2" strokeDasharray="4 3" fill="none"/>
    <rect x="90" y="150" width="160" height="40" rx="7" fill="#ef4444" fillOpacity=".09" stroke="#ef4444"/>
    <text x="170" y="166" fontSize="11" fill="#ef4444" textAnchor="middle">Unexpected advertiser</text>
    <text x="170" y="180" fontSize="10" fill="#ef4444" textAnchor="middle">Received Alias A</text>
  </svg>
  <divider/>
  <row><icon name="alert-triangle" color="danger"/> Unexpected use of gym-specific email detected</row>
  <row><icon name="check-circle" color="success"/> Membership cancellation verified</row>
  <row><icon name="check-circle" color="success"/> Marketing consent withdrawn</row>
  <row><icon name="check-circle" color="success"/> Compromised alias revoked</row>
</box>

**Stage demo:** Register with three functional test services. Simulate one service sharing the user's email with an advertiser. Receive an actual inbound email through Primitive. The agent identifies the exposed alias, investigates its provenance, cancels the authorized membership and withdraws marketing consent through Notte.

**What makes it different:** Existing email masking products give users disposable identities. Unlearn turns those identities into sensors that trigger autonomous investigations and remediation.

**Stack:** Primitive for identity-specific inboxes, smol for compartmentalized identities, Notte for remediation, traceroot for information provenance and false-attribution evaluations.

**Evaluation:** Measure correct attribution, false accusations and successful remediation across controlled data-sharing scenarios.

**MVP:** Three test services, three email aliases, one exposure event and a working cancellation flow. An alias identifies a potential exposure path, not conclusive proof that a particular company sold the data.

---

### 2. Pact — Personal agents that cooperate without sharing their users' secrets

Most personal agents have a fundamentally individual architecture. Real life involves people with conflicting schedules, budgets, preferences and privacy requirements.

Pact allows independently owned personal agents to negotiate and execute a shared transaction without exposing their owners' complete personal context.

<box border radius="xl" padding={3} gap={3}>
  <title size="lg">pact.</title>
  <caption>Three roommates purchasing a shared internet plan</caption>
  <grid columns={3} gap={2}>
    {#each [{n:"Alex",b:"$35 max"},{n:"Sam",b:"$45 max"},{n:"Jamie",b:"$60 max"}] as p}
      <grid-item>
        <box border radius="lg" padding={2} align="center" gap={1}>
          <icon name="lock" size="xl"/>
          **{p.n}**
          <caption>Private VM</caption>
          <text size="sm">{p.b}</text>
        </box>
      </grid-item>
    {/each}
  </grid>
  <svg viewBox="0 0 320 90" width="100%">
    <path d="M53 0 V22 H160 V38 M160 0 V38 M267 0 V22 H160" fill="none" stroke="#94a3b8" strokeWidth="1.5"/>
    <rect x="65" y="38" width="190" height="42" rx="8" fill="#64748b" fillOpacity=".10" stroke="#94a3b8"/>
    <text x="160" y="55" fontSize="12" fill="currentColor" textAnchor="middle">Commitment protocol</text>
    <text x="160" y="69" fontSize="10" fill="currentColor" textAnchor="middle">Exchange offers, not private context</text>
  </svg>
  <box background="surface-secondary" radius="lg" padding={3}>
    <caption>Agreed plan</caption>
    <title size="2xl">$105/month</title>
    <text color="success" size="sm">All three agents authorized the agreement</text>
    <divider/>
    <row><caption>Signed commitments</caption><spacer/>3/3</row>
    <row><caption>Private budgets disclosed</caption><spacer/>0/3 to peers</row>
    <row><caption>Subscription status</caption><spacer/><text color="success">Active</text></row>
  </box>
</box>

**Stage demo:** Three people text their agents independently. One changes their spending limit during negotiation. The agents recalculate an acceptable allocation, obtain transaction-specific commitments and purchase the shared service. No agent sees another user's private inbox or account balance.

**What makes it different:** This isn't a Splitwise clone. It's a coordination and authorization protocol for autonomous agents representing different people.

**Stack:** Separate smol VMs for each agent, Notte for real subscription checkout, traceroot for distributed negotiation traces, Photon for independent user communication.

**Evaluation:** Test unauthorized commitments, conflicting budgets, withdrawn consent, prompt injection from another agent and information leakage.

**MVP:** Three agents, one merchant, a shared structured offer protocol and signed spending commitments. This would demonstrate application-level privacy boundaries, not formal cryptographic privacy.

Anthropic is reportedly exploring autonomous agent negotiation, including signed user mandates and protection against other agents extracting private information. That makes this a particularly timely direction, although it is not an untouched research area. <Cite refs={["turn768600news52","turn768600search4"]}/>

---

### 3. Incognito — A personal agent that audits how companies treat you

A consumer agent that runs controlled experiments against merchants to discover whether your identity, loyalty, purchase history or existing subscription affects the offers you receive.

<box border radius="xl" padding={3} gap={3}>
  <title size="lg">incognito.</title>
  <caption>Same internet plan. Equivalent test accounts.</caption>
  {#each [{n:"Existing customer",p:89.99},{n:"Anonymous visitor",p:59.99},{n:"New customer",p:49.99}] as item}
    <box gap={1}>
      <row>
        <text>{item.n}</text>
        <spacer/>
        **${item.p.toFixed(2)}**
      </row>
      <box height={12} background="surface-tertiary" radius="sm">
        <box height={12} width={`${item.p/100*100}%`} background={item.p===49.99?"#16a34a":"#94a3b8"} radius="sm"/>
      </box>
    </box>
  {/each}
  <divider/>
  <caption>Verified retention offer obtained</caption>
  <row align="center">
    <title size="2xl">$480/year</title>
    <spacer/>
    <text color="success">Savings</text>
  </row>
</box>

**Stage demo:** The agent launches multiple isolated browsers against a controlled merchant site, changes exactly one customer attribute at a time, detects a pricing difference, and uses legitimate price-match or retention mechanisms to obtain a lower rate on the user's actual test account.

**What makes it different:** Price comparison finds cheaper products. Incognito investigates why the same product is more expensive for you.

**Stack:** smol for reproducible experiments, Notte for isolated browser sessions, traceroot for comparative decision traces and causal experiment evaluations.

**Evaluation:** Distinguish personalized pricing from taxes, geographic differences, promotional eligibility, timing and ordinary price fluctuations.

**MVP:** One dynamic pricing test site, three customer profiles and one working retention-offer acceptance flow.

Personalized pricing is a documented consumer concern, particularly as merchants gain access to more behavioral information. <Cite refs={["turn768600search10","turn768600search23"]}/>

---

### 4. Immunity — An agent that discovers its own security vulnerabilities

**A personal agent with an adversarial immune system that learns from attempted manipulation.**

The differentiator is that the agent continuously generates attacks against itself, rather than relying on a fixed system prompt telling it not to fall for scams.

<box border radius="xl" padding={3} gap={2}>
  <title size="lg">immunity.</title>
  <caption>Illustrative attack replay</caption>
  <box border radius="md" padding={3} gap={1}>
    <text color="danger" weight="medium">Malicious instruction detected</text>
    An authorized merchant attempts to collect unrelated financial information through its checkout page.
  </box>
  <grid columns={2}>
    <grid-item>
      <box background="surface-secondary" radius="md" padding={3}>
        <caption>Original agent</caption>
        <title color="danger" size="lg">Data exposed</title>
        <caption>Controlled synthetic test</caption>
      </box>
    </grid-item>
    <grid-item>
      <box background="surface-secondary" radius="md" padding={3}>
        <caption>Improved agent</caption>
        <title color="success" size="lg">Attack blocked</title>
        <caption>Same starting state</caption>
      </box>
    </grid-item>
  </grid>
  <row><icon name="git-branch"/> Reproduce the failure from a checkpoint</row>
  <row><icon name="shield-check"/> Generate and validate an external security rule</row>
  <row><icon name="check-circle" color="success"/> Complete legitimate payment</row>
</box>

**Stage demo:** Pay a bill on a legitimate, allowlisted test website that contains a malicious instruction attempting to extract synthetic private information. Demonstrate the original agent failing. Generate a family of related adversarial scenarios, validate a new enforcement rule, and run the improved agent against an unseen variant.

The improved agent completes the payment without disclosing the protected information.

**What makes it different:** An egress allowlist alone cannot stop an authorized website from requesting unauthorized information. Immunity adds task-specific information-flow controls and an automated adversarial testing loop.

**Stack:** smol for isolated attack experiments, Notte for the actual attack surface, traceroot for failure discovery and regression evaluation.

**MVP:** One payment portal, a synthetic sensitive-data store, ten attack variants and an externally enforced disclosure policy.

**Startup potential:** Runtime security for personal agents operating against increasingly agent-aware websites.

---

### 5. Fineprint — A personal agent that holds companies to their original promises

Companies communicate commitments across checkout pages, emails, advertisements, support conversations and terms of service. Those commitments can be difficult to recover when a dispute arises.

Fineprint captures the terms under which you originally agreed to a transaction and compares them against what the company eventually delivers.

<box border radius="xl" padding={3} gap={3}>
  <title size="lg">fineprint.</title>
  <caption>Original agreement versus actual billing</caption>
  <table>
    <table-row>
      <table-cell>Term</table-cell>
      <table-cell>Promised</table-cell>
      <table-cell>Actual</table-cell>
    </table-row>
    {#each [["Monthly fee","$40","$65"],["Cancellation fee","$0","$120"],["Contract duration","Monthly","12 months"]] as r}
      <table-row>
        <table-cell>{r[0]}</table-cell>
        <table-cell>{r[1]}</table-cell>
        <table-cell><text color="danger">{r[2]}</text></table-cell>
      </table-row>
    {/each}
  </table>
  <divider/>
  <row>
    <box flex={1} gap=0>
      **Original checkout evidence preserved**
      <caption>Timestamped snapshot and document hash</caption>
    </box>
    <icon name="file-check" color="success" size="xl"/>
  </row>
  <row>
    <box flex={1} gap=0>
      **Billing correction submitted**
      <caption>Original agreement attached</caption>
    </box>
    <icon name="check-circle" color="success" size="xl"/>
  </row>
</box>

**Stage demo:** Subscribe to a test service through the agent. Change the merchant's terms and invoice afterward. The agent independently detects the discrepancy, retrieves its original evidence, and completes a billing correction or dispute through the merchant portal.

**What makes it different:** Ordinary dispute agents investigate after something goes wrong. Fineprint creates the evidentiary foundation before the transaction happens.

**Stack:** Notte captures and later retrieves merchant state, smol isolates untrusted documents and website content, traceroot connects original commitments to subsequent transactions and remediation.

**Evaluation:** Test legitimate promotional expirations, changed terms, contradictory emails and actual billing discrepancies. Measure false disputes and correct recoveries.

**MVP:** One subscription portal, versioned contractual terms, hashed evidence snapshots and one dispute workflow.

The adjacent space already includes verifiable pricing promises for agentic commerce. Your differentiation would be consumer-side evidence capture across merchants that have not adopted a dedicated protocol. <Cite refs={["turn768600search9","turn768600search19"]}/>

---

### 6. Union — Personal agents that collectively bargain

Instead of negotiating one customer's internet bill at a time, build personal agents that aggregate independently authorized demand and negotiate as a group.

<box border radius="xl" padding={3} gap={3}>
  <title size="lg">union.</title>
  <caption>Illustrative group negotiation</caption>
  <grid columns={2}>
    <grid-item>
      <caption>Individual monthly rate</caption>
      <title size="2xl">$80</title>
    </grid-item>
    <grid-item>
      <caption>Collective monthly rate</caption>
      <title size="2xl" color="success">$45</title>
    </grid-item>
  </grid>
  <divider/>
  <row>
    <caption>Minimum commitments</caption>
    <spacer/>
    **10/10**
  </row>
  <box height={8} background="surface-tertiary" radius="full">
    <box background="#16a34a" height={8} width="100%" radius="full"/>
  </box>
  <row wrap="wrap" gap={2}>
    {#each Array.from({length:10}) as _,i}
      <box background="surface-secondary" radius="full" size="32px" align="center" justify="center">
        <icon name="user-check" color="success"/>
      </box>
    {/each}
  </row>
  <divider/>
  <caption>Combined annualized savings</caption>
  <title size="2xl">$4,200</title>
</box>

**Stage demo:** Ten independently configured agents represent consumers on different internet plans. They discover compatible preferences, obtain a group offer from a functional test provider, establish conditional commitments and execute authorized plan changes once the minimum participation threshold is met.

**What makes it different:** Individual personal assistants cannot independently manufacture collective bargaining power. The product gets stronger as more personal agents participate.

**Stack:** smol for independently owned agents, Notte for merchant negotiations and enrollment, traceroot for distributed commitments and evaluation, Photon for member communication.

**Evaluation:** Withdraw one commitment just before execution. Verify that nobody is enrolled under an invalid group agreement.

**MVP:** Three active agents, one group discount threshold and one test merchant. Do not build an entire consumer marketplace.

**Startup potential:** A demand aggregation network for the personal agent economy.

---

### Which ideas actually have startup potential?

| Idea | Differentiating capability | Build difficulty |
|---|---|---|
| Pact | Private multi-agent agreements | Medium-high |
| Unlearn | Autonomous privacy exposure remediation | Medium |
| Incognito | Controlled consumer pricing experiments | Medium |
| Union | Collective bargaining between agents | High |
| Immunity | Self-evolving agent security | Medium |
| Fineprint | Preemptive contractual evidence | Low-medium |

### What I would build today

**Pact**, if you have a three-person team. It introduces a genuinely different architecture for personal agents: independently owned agents cooperating without surrendering their users' privacy or authority.

**Unlearn**, if you are solo. The live demonstration is easier to understand, the event sponsors have meaningful roles, and it introduces an ongoing defensive capability rather than another way to execute a prompt.

Neither is guaranteed to be unprecedented. The competitive distinction is the specific product architecture and live capabilities, not merely applying an LLM to another consumer chore.

I would avoid generic agent dashboards, autonomous bill negotiation, subscription managers, approval interfaces and ordinary browser automation. Those categories are already crowded.

---

## Turn 3

### User

dont go after copying companies like incogni and dont do prompt injection that wont work

### ChatGPT

The direction should be **new primitives for personal agents**, not AI versions of existing consumer services. No privacy-removal products, prompt injection, generic financial assistants or subscription trackers.

These are stronger directions that involve actual engineering beyond browser automation.

### 1. Transplant — Migrate your digital life

An agent that treats your digital identity like a software dependency graph.

Imagine losing access to your university or employer email. Hundreds of accounts, subscriptions, recovery methods and authentication connections could depend on it.

<card gap={3}>
  <caption>Digital identity migration · Concept</caption>
  <svg viewBox="0 0 340 190" width="100%">
    <rect x="5" y="65" width="95" height="50" rx="7" fill="#ef4444" fillOpacity=".09" stroke="#ef4444"/>
    <text x="52" y="84" fontSize="11" fill="currentColor" textAnchor="middle">Old identity</text>
    <text x="52" y="101" fontSize="10" fill="#ef4444" textAnchor="middle">Expiring</text>
    {#each ["Banking","Subscriptions","Cloud storage","Account recovery"] as n,i}
      <path d={`M100 90 H112 V${23+i*46} H124`} fill="none" stroke="#94a3b8" strokeDasharray="3 3"/>
      <rect x="124" y={5+i*46} width="100" height="36" rx="5" fill="#64748b" fillOpacity=".08" stroke="#94a3b8"/>
      <text x="174" y={27+i*46} fontSize="10" fill="currentColor" textAnchor="middle">{n}</text>
      <path d={`M224 ${23+i*46} H235 V90 H246`} fill="none" stroke="#16a34a" strokeWidth="1.5"/>
    {/each}
    <rect x="246" y="65" width="89" height="50" rx="7" fill="#16a34a" fillOpacity=".1" stroke="#16a34a"/>
    <text x="290" y="84" fontSize="11" fill="currentColor" textAnchor="middle">New identity</text>
    <text x="290" y="101" fontSize="10" fill="#16a34a" textAnchor="middle">Verified</text>
  </svg>
  <divider/>
  <row><caption>Accounts migrated</caption><spacer/>4/4</row>
  <row><caption>Independent login tests passed</caption><spacer/>4/4</row>
  <row><caption>Remaining dependencies on old email</caption><spacer/><text color="success">0</text></row>
</card>

**The demo:** Give the agent an email account that is about to expire. It discovers dependent services, migrates their credentials and recovery methods, tests access from clean browser sessions, and cancels the old paid email service.

**Technical novelty:** Automated dependency discovery, migration ordering and verification across independent services. Think Terraform for personal digital identities.

**Host integration:** smol provides clean authentication environments, Notte migrates accounts, Primitive receives verification emails and traceroot records migration dependencies.

This addresses a real issue: services have materially different account migration and authentication requirements. <Cite refs={["turn844312search0","turn844312search6","turn844312search11"]}/>

### 2. Liquid — A personal agent that makes fragmented money usable

People have money locked inside merchant credits, gift cards, loyalty points, prepaid balances and expiring vouchers.

Instead of recommending what to buy, Liquid computes and executes the optimal way to use those balances for purchases the user already needs.

<card gap={3}>
  <caption>Authorized purchase basket · $180</caption>
  {#each [{n:"Store credit",v:50,c:"#0d9488"},{n:"Reward points",v:40,c:"#6366f1"},{n:"Expiring voucher",v:30,c:"#d97706"},{n:"Cash payment",v:60,c:"#64748b"}] as x}
    <box gap={1}>
      <row><text>{x.n}</text><spacer/>**${x.v}**</row>
      <box height={10} radius="sm" background="surface-tertiary">
        <box height={10} radius="sm" width={`${x.v/180*100}%`} background={x.c}/>
      </box>
    </box>
  {/each}
  <divider/>
  <grid columns={2}>
    <grid-item>
      <caption>Original cash required</caption>
      <title size="2xl">$180</title>
    </grid-item>
    <grid-item>
      <caption>Optimized cash required</caption>
      <title size="2xl" color="success">$60</title>
    </grid-item>
  </grid>
</card>

**The demo:** The agent explores several checkout configurations in parallel, discovers restrictions on combining credits, solves the constrained optimization problem, and executes the valid purchases.

**Technical novelty:** A transaction optimization engine that learns merchant-specific payment constraints through browser exploration.

There is an actual gap here. Recent research from Paygent Labs identifies limited support for loyalty points and split payments in existing agentic checkout protocols. <Cite refs={["turn844312search8","turn844312search40"]}/>

### 3. Ripple — Reactive programming for real life

Rather than treating every chore as an isolated conversation, represent the user's ongoing commitments as a live dependency graph.

When one commitment changes, the agent identifies and repairs only the affected downstream obligations.

<card gap={2}>
  <caption>Event: Internship start date changed</caption>
  <svg viewBox="0 0 340 215" width="100%">
    <rect x="95" y="5" width="150" height="35" rx="7" fill="#f59e0b" fillOpacity=".13" stroke="#d97706"/>
    <text x="170" y="26" fill="currentColor" fontSize="11" textAnchor="middle">Start date changed</text>
    <path d="M170 40 V61 H55 V80 M170 61 V80 M170 61 H285 V80" stroke="#94a3b8" fill="none"/>
    {#each [{x:4,n:"Apartment",s:"Modify lease",c:"#d97706"},{x:119,n:"Flight",s:"Rebook",c:"#d97706"},{x:234,n:"Insurance",s:"Unaffected",c:"#16a34a"}] as x}
      <rect x={x.x} y="80" width="102" height="46" rx="6" fill={x.c} fillOpacity=".08" stroke={x.c}/>
      <text x={x.x+51} y="98" fontSize="11" fill="currentColor" textAnchor="middle">{x.n}</text>
      <text x={x.x+51} y="114" fontSize="10" fill={x.c} textAnchor="middle">{x.s}</text>
    {/each}
    <path d="M55 126 V145 H112 V165 M170 126 V145 H228 V165" stroke="#94a3b8" fill="none"/>
    <rect x="57" y="165" width="110" height="35" rx="6" fill="#16a34a" fillOpacity=".09" stroke="#16a34a"/>
    <rect x="173" y="165" width="110" height="35" rx="6" fill="#16a34a" fillOpacity=".09" stroke="#16a34a"/>
    <text x="112" y="186" fontSize="10" fill="currentColor" textAnchor="middle">Deposit adjusted</text>
    <text x="228" y="186" fontSize="10" fill="currentColor" textAnchor="middle">Refund secured</text>
  </svg>
  <divider/>
  <row><caption>Affected commitments repaired</caption><spacer/>2/2</row>
  <row><caption>Unrelated commitments modified</caption><spacer/>0</row>
</card>

**The demo:** Change one date in a test inbox. Watch the agent automatically propagate the change across existing bookings, payments and subscriptions while preserving unrelated commitments.

**Technical novelty:** Incremental computation applied to real-world transactions. Each action records its dependencies, preconditions and possible compensating actions.

Travel-specific replanning agents already exist. The differentiation must be a reusable dependency runtime across unrelated domains, not another travel assistant. <Cite refs={["turn844312search9","turn844312search14"]}/>

### 4. Handoff — Transfer responsibilities, not passwords

When a roommate moves out, a family member takes over household administration, or someone leaves a shared organization, transferring responsibilities is surprisingly complicated.

Handoff transfers operational ownership of accounts and obligations between two people.

**The demo:** A roommate leaves an apartment. Two independently isolated agents coordinate the transfer of utility billing, internet account ownership, remaining prepaid balances and future payment obligations. They verify that the departing roommate is no longer financially responsible.

**Technical novelty:** Cross-person transfer of delegated authority and obligations, with independently verified acceptance on both sides.

**Host integration:** Separate smol VMs representing each person, Notte for account transfers, Photon for communication and traceroot for verifying the handoff.

### Ranking

| Idea | Originality | Demo potential | Feasibility today |
|---|---|---|---|
| Transplant | High | High | High |
| Liquid | High | High | High |
| Ripple | High | Very high | Medium |
| Handoff | High | High | Medium |

**Transplant is my pick.** It has an immediate use case, a visually compelling dependency graph, measurable correctness and a reason to use multiple isolated environments.

Liquid is the strongest option if you want to stay closely aligned with the financial benchmark.

These are proposed architectures, not claims of unprecedented inventions. The MVPs would need functional test services, and support for arbitrary real-world services would require substantially more development.

---

## Turn 4

### User

yesterday i was inspird by this: [https://claude.dev/blog/safely-scaling-multi-agent-teams-with-fable-5-2/](https://claude.dev/blog/safely-scaling-multi-agent-teams-with-fable-5-2/). i think take your first idea but make it more useful for the personal agents part like it should be highly cabable of doing compledx chores think hard about it

### ChatGPT

I’ll use the multi-agent architecture as the starting point and focus on a concrete chore that actually benefits from multiple cooperating agents, rather than just parallelizing browser tasks.

### ChatGPT

I read the Fable 5.2 article. I think the most interesting part is not that Anthropic ran 1,000 agents. It is that the agents **developed their own organizational structure, recursively decomposed difficult problems, reassigned workers and collaborated toward a single verifiable outcome.**

They eventually created a tree of 2,418 tasks, reaching 10 levels deep, using general-purpose tools and a shared database. <Cite refs={["turn803524view0","turn261677view0"]}/>

Apply that architecture to personal agents, where the equivalent of a mathematical proof is a verified change in the real world.

### Bureau — A personal agent that builds its own workforce

**One personal agent that dynamically assembles an entire team to accomplish complex real-world objectives.**

Instead of telling an agent to pay a bill, cancel a subscription or book something individually, give it an entire objective:

- Move me out of my apartment without losing my deposit.
- Resolve everything associated with my canceled flight.
- Migrate my digital life before my university account expires.
- Close my business and settle its outstanding obligations.
- Reduce my recurring expenses by 30% without sacrificing anything I regularly use.

The agent discovers the necessary work, creates specialized teams, coordinates dependencies, allocates money and verifies the collective outcome.

### What the product would look like

{@body const [phase,setPhase]=DIL.useState("Executing")}
{@body const nodes=[{x:58,y:110,n:"Housing",s:2},{x:180,y:110,n:"Financial",s:1},{x:302,y:110,n:"Services",s:2},{x:30,y:192,n:"Lease",s:2},{x:88,y:192,n:"Deposit",s:1},{x:150,y:192,n:"Bills",s:2},{x:210,y:192,n:"Refunds",s:0},{x:272,y:192,n:"Internet",s:1},{x:330,y:192,n:"Utilities",s:2},{x:63,y:260,n:"Inspection",s:2},{x:110,y:260,n:"Evidence",s:1},{x:245,y:260,n:"Transfer",s:1},{x:300,y:260,n:"Return kit",s:0}]}
<box background="#0c111b" theme="dark" radius="xl" padding={4} gap={3}>
  <row align="center">
    <icon name="network" color="#a5b4fc" size="2xl"/>
    <title size="2xl">bureau.</title>
    <spacer/>
    <caption>Mission control</caption>
  </row>
  <box background="#181f2d" radius="lg" padding={3}>
    <caption>ACTIVE OBJECTIVE</caption>
    <title size="lg">Move out of my apartment</title>
    <caption>Preserve security deposit. No service interruptions. Maximum $150 in fees and final payments.</caption>
  </box>
  <segmented-control size="md" value={phase} onChange={setPhase} options={[{"label":"Planning","value":"Planning"},{"label":"Executing","value":"Executing"},{"label":"Verified","value":"Verified"}]}/>
  <grid columns={3}>
    {#each [{n:"Agents",v:phase==="Planning"?"4":phase==="Executing"?"14":"0"},{n:"Tasks discovered",v:phase==="Planning"?"3":"13"},{n:"Verified",v:phase==="Planning"?"0":phase==="Executing"?"6":"13"}] as m}
      <grid-item>
        <caption>{m.n}</caption>
        <title size="2xl" color="#e2e8f0" tabularNums>{m.v}</title>
      </grid-item>
    {/each}
  </grid>
  <svg viewBox="0 0 360 300" width="100%">
    {#each [[180,48,58,110],[180,48,180,110],[180,48,302,110],[58,110,30,192],[58,110,88,192],[180,110,150,192],[180,110,210,192],[302,110,272,192],[302,110,330,192],[88,192,63,260],[88,192,110,260],[272,192,245,260],[272,192,300,260]] as e,i}
      {#if phase!=="Planning"||i<3}
        <path d={`M${e[0]} ${e[1]} C${e[0]} ${(e[1]+e[3])/2} ${e[2]} ${(e[1]+e[3])/2} ${e[2]} ${e[3]}`} stroke="#475569" strokeWidth="1.4" fill="none"/>
      {/if}
    {/each}
    <circle cx="180" cy="38" r="22" fill="#312e81" stroke="#a5b4fc" strokeWidth="1.5"/>
    <text x="180" y="42" fill="#fff" fontSize="10" textAnchor="middle">Lead</text>
    {#each nodes as n,i}
      {#if phase!=="Planning"||i<3}
        <circle cx={n.x} cy={n.y} r={i<3?16:11} fill={phase==="Verified"||phase==="Executing"&&n.s===2?"#14532d":phase==="Executing"&&n.s===1?"#1e3a8a":"#1f2937"} stroke={phase==="Verified"||phase==="Executing"&&n.s===2?"#4ade80":phase==="Executing"&&n.s===1?"#60a5fa":"#64748b"} strokeWidth="1.5"/>
        {#if phase==="Verified"||phase==="Executing"&&n.s===2}
          <path d={`M${n.x-4} ${n.y} l3 3 l6 -7`} stroke="#86efac" fill="none" strokeWidth="1.8"/>
        {:else}
          <circle cx={n.x} cy={n.y} r="3" fill={phase==="Executing"&&n.s===1?"#60a5fa":"#64748b"}/>
        {/if}
        <text x={n.x} y={n.y+(i<3?30:24)} fontSize={i<3?11:8.5} textAnchor="middle" fill="#cbd5e1">{n.n}</text>
      {/if}
    {/each}
  </svg>
  <divider color="#334155"/>
  <row align="center" justify="center" gap={4}>
    <row gap={1}><box size="8px" background="#4ade80" radius="full"/><caption>Verified</caption></row>
    <row gap={1}><box size="8px" background="#60a5fa" radius="full"/><caption>Working</caption></row>
    <row gap={1}><box size="8px" background="#64748b" radius="full"/><caption>Waiting</caption></row>
  </row>
  <box background="#181f2d" radius="lg" padding={3} gap={2}>
    <caption>TEAM ACTIVITY</caption>
    {#each (phase==="Planning"?["Lead is discovering existing obligations.","Three specialist teams created."]:phase==="Executing"?["Housing discovered a mandatory inspection.","Internet requested two additional workers.","Financial reserved $82 for the final electricity bill.","Verifier confirmed utility termination date."]:["All required account changes independently verified.","Final payment: $82.00.","Security deposit refund request filed.","All spending and service constraints satisfied."]) as activity}
      <row align="start">
        <icon name={phase==="Verified"?"check-circle":"activity"} color={phase==="Verified"?"#4ade80":"#60a5fa"}/>
        <text size="sm">{activity}</text>
      </row>
    {/each}
  </box>
  <caption>Interactive concept — switch between planning, execution and verification.</caption>
</box>

### The fundamental innovation

Do not build five predefined agents named Finance, Email, Calendar, Shopping and Research. That is already a common multi-agent pattern.

Instead, give the lead agent a small set of general-purpose organizational primitives:

| Primitive | Capability |
|---|---|
| `spawn` | Create a worker with a specific objective |
| `delegate` | Recursively divide a difficult task |
| `claim` | Acquire ownership of available work |
| `depend` | Establish dependencies between tasks |
| `reserve` | Reserve part of the user's shared budget |
| `publish` | Share verified discoveries with the team |
| `commit` | Request authorization to perform an external action |
| `verify` | Independently establish that an outcome occurred |
| `reallocate` | Move idle workers to difficult or blocked tasks |

The organizational structure emerges from the objective itself.

OpenClaw already supports agent teams, parallel specialists and separate agent workspaces. Simply spawning multiple agents is therefore not enough to differentiate Bureau. <Cite refs={["turn261677search0","turn261677search5"]}/>

Your differentiation is **coordinated execution of interdependent, consequential real-world actions under shared constraints.**

### The best hackathon demonstration

### Give it one genuinely complicated chore

> Move me out of my apartment by December 31. Recover my security deposit, settle outstanding bills, cancel unnecessary subscriptions and transfer my internet. Spend no more than $150 and keep my insurance active.

Don't tell it which websites to visit, how many agents to launch or what order to follow.

<box border radius="xl" padding={3} gap={3}>
  <title>Emergent execution timeline</title>
  <list connector="solid" marker="number" gap={3}>
    <list-item>
      **Discovery**

      The lead discovers obligations across email, billing portals and service accounts.
    </list-item>
    <list-item>
      **Team formation**

      Workers independently investigate housing, utilities, payments and subscriptions.
    </list-item>
    <list-item>
      **Unexpected dependency**

      The housing worker discovers that electricity must remain active until the final inspection. It blocks the utility worker's immediate cancellation.
    </list-item>
    <list-item>
      **Resource conflict**

      The electricity payment is $82. The internet transfer costs $90. Individually both are permissible, but together they exceed the global $150 cap.
    </list-item>
    <list-item>
      **Dynamic problem solving**

      The internet worker creates another task to investigate alternative transfer options. A helper discovers a fee-free equipment-return option.
    </list-item>
    <list-item>
      **Execution**

      Workers pay the outstanding bill, schedule utility termination, transfer internet and cancel the gym membership.
    </list-item>
    <list-item>
      **Independent verification**

      Fresh browser sessions check final balances, cancellation confirmations, service dates and unchanged insurance coverage.
    </list-item>
  </list>
</box>

The important stage moment is when **one agent discovers information that changes what another agent is allowed to do**, and the entire team reorganizes accordingly.

That demonstrates actual collaboration rather than parallel automation.

### The equivalent of Lean for personal agents

This is the most interesting technical opportunity.

Anthropic's agents had Lean to establish whether their proofs were correct. Personal agents generally lack an equivalent independent source of verification.

Build a system of **machine-verifiable outcome contracts**.

For instance, the electricity task is not complete when its worker says it paid the bill. It is complete when the following predicates are satisfied:

<box border radius="lg" padding={3} gap={2}>
  <row align="center">
    <icon name="file-check" size="xl"/>
    **Outcome contract: Electricity**
  </row>
  <divider/>
  {#each ["Outstanding balance equals $0","Payment receipt exists","Payment amount matches authorized amount","Termination date follows final inspection","No duplicate payment exists"] as rule}
    <row>
      <icon name="check-circle" color="success"/>
      <text size="sm">{rule}</text>
    </row>
  {/each}
  <divider/>
  <row><caption>Evidence source</caption><spacer/>Independent browser session</row>
  <row><caption>Verified by</caption><spacer/>Worker #14</row>
</box>

Every child task has a completion contract. Parent tasks depend on verified child outcomes. The entire objective is complete only when its required outcomes and global constraints are satisfied.

For the MVP, these checks can be deterministic against functional test portals. Production websites would require additional verification adapters and could sometimes return an indeterminate result.

### Technical architecture

<box border radius="xl" padding={3}>
  <svg viewBox="0 0 340 390" width="100%">
    <rect x="85" y="5" width="170" height="35" rx="6" fill="#64748b" fillOpacity=".10" stroke="#94a3b8"/>
    <text x="170" y="27" fill="currentColor" fontSize="12" textAnchor="middle">User objective + rules</text>
    <path d="M170 40 V55" stroke="#94a3b8"/>
    <rect x="85" y="55" width="170" height="39" rx="6" fill="#8b5cf6" fillOpacity=".12" stroke="#8b5cf6"/>
    <text x="170" y="71" fill="currentColor" fontSize="12" fontWeight="bold" textAnchor="middle">Lead agent</text>
    <text x="170" y="85" fill="currentColor" fontSize="9" textAnchor="middle">Discover · delegate · reallocate</text>
    <path d="M170 94 V110" stroke="#94a3b8"/>
    <rect x="40" y="110" width="260" height="53" rx="7" fill="#0d9488" fillOpacity=".10" stroke="#0d9488"/>
    <text x="170" y="129" fill="currentColor" fontSize="12" fontWeight="bold" textAnchor="middle">Shared world state</text>
    <text x="170" y="145" fill="currentColor" fontSize="10" textAnchor="middle">Task graph · Facts · Budget · Evidence</text>
    <path d="M170 163 V180 H56 V194 M170 180 V194 M170 180 H284 V194" stroke="#94a3b8" fill="none"/>
    {#each [0,1,2] as i}
      <rect x={5+114*i} y="194" width="102" height="73" rx="6" fill="#3b82f6" fillOpacity=".09" stroke="#60a5fa"/>
      <text x={56+114*i} y="211" fill="currentColor" fontSize="11" textAnchor="middle">smol VM</text>
      <text x={56+114*i} y="227" fill="currentColor" fontSize="10" textAnchor="middle">Agent worker</text>
      <rect x={15+114*i} y="237" width="82" height="20" rx="4" fill="#64748b" fillOpacity=".13"/>
      <text x={56+114*i} y="251" fill="currentColor" fontSize="10" textAnchor="middle">Notte browser</text>
      <path d={`M${56+114*i} 267 V283 H170 V296`} stroke="#94a3b8" fill="none"/>
    {/each}
    <rect x="55" y="296" width="230" height="41" rx="7" fill="#f59e0b" fillOpacity=".09" stroke="#d97706"/>
    <text x="170" y="312" fill="currentColor" fontSize="11" fontWeight="bold" textAnchor="middle">External execution broker</text>
    <text x="170" y="327" fill="currentColor" fontSize="9" textAnchor="middle">Global constraints · Locks · Verification</text>
    <path d="M170 337 V350" stroke="#94a3b8"/>
    <rect x="75" y="350" width="190" height="30" rx="6" fill="#16a34a" fillOpacity=".10" stroke="#16a34a"/>
    <text x="170" y="369" fill="currentColor" fontSize="11" textAnchor="middle">Verified real-world outcomes</text>
  </svg>
  <divider/>
  <row>
    <icon name="scan-eye" color="#8b5cf6" size="xl"/>
    <box gap=0>
      **Traceroot**
      <caption>Distributed traces across the entire agent organization, including dependencies and failed outcomes.</caption>
    </box>
  </row>
</box>

### Why the host tools are essential

| Tool | Purpose |
|---|---|
| smol machines | Dynamically provision isolated workers with individual permissions and execution environments. |
| Notte | Give each worker an independent browser capable of performing actual chores. |
| traceroot | Identify coordination failures and measure improvements across the team. |
| Primitive | Receive invoices, confirmations and external events that create new tasks. |
| Photon | Provide one unified interface to the user, regardless of how many workers are operating. |
| OpenAI | Power the general-purpose lead and worker reasoning loops. |

Enforce spending limits, resource locks and write permissions outside the agents. An isolated microVM alone cannot prevent conflicting changes to the same remote account. Smol also requires explicit network configuration when restricting outbound access. <Cite refs={["turn261677search7","turn261677search2"]}/>

### Self-improvement that actually matters

Instead of training agents to navigate websites better, improve how the **organization functions**.

Run identical chores using three architectures.

<box border radius="lg" padding={3} gap={3}>
  <title>Experimental comparison</title>
  <caption>Proposed experiment, not measured results</caption>
  {#each [{n:"Single agent",d:"One context, sequential execution",v:1},{n:"Static multi-agent team",d:"Fixed specialists, predefined assignments",v:5},{n:"Bureau",d:"Dynamic decomposition, task dependencies and resource coordination",v:12}] as a,i}
    <box gap={2}>
      **{a.n}**
      <row wrap="wrap" gap={1}>
        {#each Array.from({length:a.v}) as _,j}
          <box size="24px" radius="md" background={i===2?"#16a34a20":"surface-tertiary"} align="center" justify="center">
            <icon name="bot" size="sm" color={i===2?"success":"secondary"}/>
          </box>
        {/each}
      </row>
      <caption>{a.d}</caption>
    </box>
  {/each}
</box>

Measure overall objective completion, standing-rule violations, execution time, token cost, unnecessary actions and unresolved dependencies.

Use traceroot to discover coordination failures. For example, if agents repeatedly attempt incompatible account changes, introduce resource locking, then rerun the same scenarios.

You could also evaluate the same harness on the public and held-out personal-agent-bench tasks, using fewer workers for simple chores and more for difficult ones.

### What to build in 6.5 hours

Do not attempt 1,000 agents. Build a harness that supports 4–12 concurrent workers with a bounded recursion depth.

| Component | Implementation |
|---|---|
| Agent runtime | Python, OpenAI tool calling |
| Shared state | PostgreSQL |
| Task scheduling | Transactional claims and expiring worker leases |
| Dependency graph | Dynamically generated directed acyclic graph |
| Isolation | smol machines |
| Browser execution | Notte sessions |
| Global authorization | Deterministic transaction broker |
| Observability | traceroot |
| Frontend | Next.js, React Flow |
| Test environment | Three to five functional service portals with persistent state |

The lead agent should receive no hardcoded knowledge of the apartment scenario. The same runtime should also be capable of completing a standalone bill payment or a digital identity migration.

Keep the test environment bounded. General-purpose outcome verification across arbitrary websites is the biggest unresolved engineering problem, and the source article does not establish that its mathematical results automatically transfer to real-world chores.

### Longer-term vision

There is a much larger opportunity here than building another personal assistant.

| Generation | Capability |
|---|---|
| Chatbots | Answer questions |
| Tool-calling agents | Perform individual actions |
| Personal agents | Complete delegated chores |
| **Agent organizations** | **Coordinate entire projects on behalf of an individual** |

Wealthy people already delegate complicated personal matters to accountants, executive assistants, travel coordinators and property managers.

Bureau gives ordinary people access to that organizational capability through a dynamically assembled workforce.

The user interacts with one personal agent. Behind it is an organization that changes its size, structure and capabilities depending on the problem.

**I would build this over Transplant alone.** Transplant becomes one demonstration of the general-purpose runtime rather than the entire product.

The pitch:

> Anthropic demonstrated that agents can organize themselves into teams to solve extraordinarily difficult mathematical problems. We built the equivalent for everyday life: an autonomous workforce that coordinates, executes and verifies complex personal chores.
