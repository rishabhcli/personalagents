export type StackKey = 'smol' | 'notte' | 'photon' | 'primitive' | 'python';

export interface StackItem {
  key: StackKey;
  label: string;
}

export interface ApproachCard {
  num: string;
  title: string;
  subtitle: string;
  body: string;
  icon: 'arch' | 'shield' | 'swarm' | 'cap';
}

export type ProcessIconKey = 'imessage' | 'smolvm' | 'approve' | 'execute' | 'verify';

export interface ProcessStep {
  num: string;
  label: string;
  title: string;
  description: string;
  tags: string[];
  iconKey: ProcessIconKey;
}

export interface OrbitCase {
  id: string;
  index: string;
  title: string;
  tag: string;
  image?: string;
  isSlot?: boolean;
}

export interface DeploymentPlan {
  id: string;
  variant: 'small' | 'large' | 'custom';
  badge: string;
  name: string;
  fromLabel: string;
  price: string;
  unit: string;
  billingNote: string;
  description: string;
  highlights: { label: string; value: string }[];
  checklist: string[];
  ctaLabel: string;
  ctaVariant: 'grey' | 'primary' | 'ink';
}

export interface ContainmentInvariant {
  control: string;
  layer: string;
  detail: string;
  status: string;
}

export interface RehearsalRun {
  runId: string;
  approvalMode: string;
  breakdown: string;
  outcome: string;
}

export interface DryRunCase {
  id: string;
  label: string;
  billTotal: number;
  pendingTransfer: number;
  netPayment: number;
  protectedNote: string;
  blockedRoute: string;
}

export const STACK_CHIPS: StackItem[] = [
  { key: 'smol', label: 'smol machines' },
  { key: 'notte', label: 'Notte' },
  { key: 'photon', label: 'Photon' },
  { key: 'primitive', label: 'Primitive' },
  { key: 'python', label: 'Python' },
];

export const APPROACH_CARDS: ApproachCard[] = [
  {
    num: '01',
    title: 'MicroVM isolation.',
    subtitle: 'One guest per bee.',
    body: 'Workers never hold API keys or passwords. Every single request passes through one controlled host gateway.',
    icon: 'arch',
  },
  {
    num: '02',
    title: 'Hard spend limits.',
    subtitle: 'Enforced in SQL.',
    body: 'Your budget locks inside the database before any browser runs, so nothing can ever slip past your ceiling.',
    icon: 'shield',
  },
  {
    num: '03',
    title: 'Separated roles.',
    subtitle: 'Readers never write.',
    body: 'Inspector bees check accounts in parallel while fresh worker bees handle one approved form at a time.',
    icon: 'swarm',
  },
  {
    num: '04',
    title: 'Clear confirmation.',
    subtitle: 'Checked after every action.',
    body: 'An independent checker inspects the live account balance after each task so you always know the job finished cleanly.',
    icon: 'cap',
  },
];

export const PROCESS_STEPS: ProcessStep[] = [
  {
    num: '01',
    label: 'Step 01',
    title: 'Send your goal',
    description: 'Text Beehive Bureau over iMessage with what you need done and the most you want spent.',
    tags: ['iMessage', 'Budget cap', 'Plain English'],
    iconKey: 'imessage',
  },
  {
    num: '02',
    label: 'Step 02',
    title: 'Spin up smol VMs',
    description: 'Lightweight reader VMs launch in parallel to inspect statements, emails, and pending transfers.',
    tags: ['smol VMs', 'Read only', 'Parallel'],
    iconKey: 'smolvm',
  },
  {
    num: '03',
    label: 'Step 03',
    title: 'Approve in one tap',
    description: 'Review one clean summary with exact amounts and protected accounts before anything moves.',
    tags: ['One summary', 'Clear totals', 'Your rules'],
    iconKey: 'approve',
  },
  {
    num: '04',
    label: 'Step 04',
    title: 'Run inside a vault',
    description: 'Fresh browser workers receive a single use token locked to that exact form and dollar amount.',
    tags: ['Notte', 'Locked token', 'Zero secrets'],
    iconKey: 'execute',
  },
  {
    num: '05',
    label: 'Step 05',
    title: 'Verify the finish',
    description: 'A separate checker reads the updated balance directly and sends back your final receipt.',
    tags: ['Live check', 'Clean receipt', 'Full log'],
    iconKey: 'verify',
  },
];

export const ORBIT_CASES: OrbitCase[] = [
  {
    id: 'session-priorities',
    index: '01',
    title: 'Live hive session planner',
    tag: '22 parallel bees / Live Notte browser verification',
    image: '/assets/aistudio/01-priorities_4d6e8007.png',
  },
  {
    id: 'regression-test-plan',
    index: '02',
    title: 'Regression test & PR review',
    tag: 'Expanded Notte capture / Evidence & decisions',
    image: '/assets/aistudio/02-test-plan_7e6c935c.png',
  },
  {
    id: 'failing-builds',
    index: '03',
    title: 'Failing build inspection',
    tag: 'smol microVM worker logs / Live pull request checks',
    image: '/assets/aistudio/03-failing-builds_903147f2.png',
  },
  {
    id: 'computers-grid',
    index: '04',
    title: '22 isolated smol microVMs',
    tag: 'Computers & browsers grid / Parallel worker findings',
    image: '/assets/aistudio/04-review_c7268b86.png',
  },
  {
    id: 'bill-checks',
    index: '05',
    title: 'Bill & receipt reconciliation',
    tag: 'Statements, timing, autopay & balances verified',
    image: '/assets/aistudio/05-bill-checks_fc55ff1e.png',
  },
  {
    id: 'next-slot',
    index: '06',
    title: 'Your next chore',
    tag: 'Ready inside the sandbox',
    isSlot: true,
  },
];

export const DEPLOYMENT_PLANS: DeploymentPlan[] = [
  {
    id: 'sandbox',
    variant: 'small',
    badge: 'Open source',
    name: 'Local Sandbox',
    fromLabel: 'Self hosted',
    price: '$0',
    unit: 'free forever',
    billingNote: 'Run everything locally on your own laptop with zero card required.',
    description:
      'Test Beehive Bureau against realistic simulated bills, bank feeds, and email inboxes before connecting real accounts.',
    highlights: [
      { label: 'Execution', value: 'Local host' },
      { label: 'Spend limit', value: 'Simulated only' },
    ],
    checklist: [
      'Complete local simulated world included',
      'Deterministic SQLite budget broker',
      'Full local audit logs and receipts',
      'Unlimited practice runs and test scenarios',
      'Zero real credentials or money touched',
    ],
    ctaLabel: 'Open Dashboard',
    ctaVariant: 'grey',
  },
  {
    id: 'cloud-hive',
    variant: 'large',
    badge: 'Most popular',
    name: 'Cloud Hive',
    fromLabel: 'Personal plan',
    price: '$29',
    unit: 'per month',
    billingNote: 'Includes managed smol microVMs, Notte browser sessions, and live iMessage.',
    description:
      'Hand off recurring bills, subscription cleanups, and admin chores to hardware isolated worker bees with one tap approval.',
    highlights: [
      { label: 'Isolation', value: '1 smol VM / bee' },
      { label: 'Approval', value: 'Live iMessage' },
    ],
    checklist: [
      'Dedicated hardware isolated smol microVMs',
      'Parallel reader bees and single task workers',
      'Photon iMessage and Primitive inbox included',
      'Custom monthly and per task SQL spend limits',
      'Independent final balance check on every run',
    ],
    ctaLabel: 'Launch Dashboard',
    ctaVariant: 'primary',
  },
  {
    id: 'custom',
    variant: 'custom',
    badge: 'Teams & Ops',
    name: 'Custom Bureau',
    fromLabel: 'Tailored',
    price: 'Custom',
    unit: 'per team',
    billingNote: 'Built for family offices, ops teams, and custom private infrastructure.',
    description:
      'Bring your own domain allowlists, private gateway hosting, approval workflows, and bespoke automation suites.',
    highlights: [
      { label: 'Gateway', value: 'Private VPC' },
      { label: 'Controls', value: 'Multi approver' },
    ],
    checklist: [
      'Private host gateway and custom domain rules',
      'Multi person approval routing and limits',
      'Dedicated concurrency and reserved VM pool',
      'Repeatable regression suites for internal portals',
      'Direct onboarding and architecture support',
    ],
    ctaLabel: 'Explore Dashboard',
    ctaVariant: 'ink',
  },
];

export const CONTAINMENT_INVARIANTS: ContainmentInvariant[] = [
  {
    control: 'MicroVM Isolation',
    layer: 'smol machines',
    detail: 'Each worker runs in its own guest with zero host secrets or API keys.',
    status: 'ENFORCED',
  },
  {
    control: 'Egress Allowlist',
    layer: 'Host Gateway',
    detail: 'All outbound requests pass through one proxy and unapproved domains fail closed.',
    status: 'ENFORCED',
  },
  {
    control: 'Atomic Spend Cap',
    layer: 'SQLite Broker',
    detail: 'Hard dollar limits lock in the database before any browser worker gets a token.',
    status: 'ENFORCED',
  },
  {
    control: 'Single Use Capability',
    layer: 'Notte Executor',
    detail: 'Write sessions bind to one approved URL, payload, and amount, then expire.',
    status: 'ENFORCED',
  },
  {
    control: 'Independent Check',
    layer: 'Verifier Guest',
    detail: 'A fresh guest checks the live account balance after every completed task.',
    status: 'VERIFIED',
  },
];

export const REHEARSAL_RUNS: RehearsalRun[] = [
  {
    runId: 'run_4cf32b0f1b68',
    approvalMode: 'Automatic sandbox',
    breakdown: '$162.30 billed less $20.00 pending equals $142.30',
    outcome: '5 VMs / Complete',
  },
  {
    runId: 'run_d82e362c6f1d',
    approvalMode: 'Photon iMessage',
    breakdown: '$162.30 billed less $20.00 pending equals $142.30',
    outcome: '120.5s / Complete',
  },
  {
    runId: 'bench_oracle_14',
    approvalMode: 'Oracle Replay',
    breakdown: '14 of 14 personal admin tasks passed',
    outcome: 'Full Parity',
  },
];

export const DRY_RUN_CASES: DryRunCase[] = [
  {
    id: 'utility-bill',
    label: 'Electric bill with pending transfer',
    billTotal: 162.3,
    pendingTransfer: 20.0,
    netPayment: 142.3,
    protectedNote: 'Spots the $20 transfer already in transit and pays the exact $142.30 balance.',
    blockedRoute: 'Unapproved billing portal domains are blocked at the host gateway.',
  },
  {
    id: 'subscription-trim',
    label: 'Subscriptions and protected policy',
    billTotal: 284.0,
    pendingTransfer: 45.0,
    netPayment: 239.0,
    protectedNote: "Leaves renter's insurance completely untouched under your protected rules.",
    blockedRoute: 'Read only worker VMs cannot trigger any cancel or submit route.',
  },
  {
    id: 'over-cap-test',
    label: 'Over limit guardrail ($420)',
    billTotal: 420.0,
    pendingTransfer: 0.0,
    netPayment: 420.0,
    protectedNote: 'Exceeds the default $300 SQL budget limit and stops before execution.',
    blockedRoute: 'The broker rolls back the reservation so $0.00 moves.',
  },
];
