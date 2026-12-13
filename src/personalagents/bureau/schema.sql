CREATE TABLE runs(id TEXT PRIMARY KEY, objective TEXT, mode TEXT, started_at REAL, ended_at REAL, status TEXT, config_json TEXT);
CREATE TABLE agents(id TEXT PRIMARY KEY, role TEXT CHECK(role IN ('lead','helper','executor','verifier')), parent_id TEXT,
  token_hash TEXT UNIQUE, model TEXT, vm TEXT, status TEXT CHECK(status IN ('starting','idle','working','done','failed','killed')),
  task_id TEXT, commit_id TEXT, tokens_in INTEGER DEFAULT 0, tokens_out INTEGER DEFAULT 0, cost_usd REAL DEFAULT 0, created_at REAL, updated_at REAL);
CREATE TABLE tasks(id TEXT PRIMARY KEY, parent_id TEXT, depth INTEGER, title TEXT, goal TEXT, kind TEXT CHECK(kind IN ('objective','area','item','check')),
  status TEXT CHECK(status IN ('open','claimed','blocked','done','verified','failed','cancelled')), owner_id TEXT, lease_until REAL,
  contract_json TEXT, result_json TEXT, created_by TEXT, created_at REAL, updated_at REAL);
CREATE TABLE deps(task_id TEXT, blocked_by TEXT, reason TEXT, PRIMARY KEY(task_id, blocked_by));
CREATE TABLE notes(id INTEGER PRIMARY KEY, agent_id TEXT, task_id TEXT, kind TEXT CHECK(kind IN ('note','announce','digest')), body TEXT, created_at REAL);
CREATE TABLE transactions(id TEXT PRIMARY KEY, account TEXT, date TEXT, descriptor TEXT, merchant TEXT, amount_cents INTEGER, status TEXT, source_agent TEXT, evidence TEXT);
CREATE TABLE subscriptions(id TEXT PRIMARY KEY, brand TEXT, site TEXT, plan TEXT, price_cents INTEGER, period TEXT, status TEXT, renews TEXT,
  usage TEXT, verdict TEXT CHECK(verdict IN ('keep','cancel','downgrade','unknown')), source_agent TEXT, evidence TEXT);
CREATE TABLE bills(id TEXT PRIMARY KEY, site TEXT, payee TEXT, amount_due_cents INTEGER, pending_cents INTEGER, due_date TEXT, status TEXT, source_agent TEXT, evidence TEXT);
CREATE TABLE merchants(descriptor TEXT PRIMARY KEY, name TEXT, domain TEXT, confidence REAL, known_vendor INTEGER, source_agent TEXT, evidence TEXT);
CREATE TABLE facts(id INTEGER PRIMARY KEY, kind TEXT, key TEXT, data_json TEXT, source_agent TEXT, created_at REAL, UNIQUE(kind, key));
CREATE TABLE budget(id INTEGER PRIMARY KEY CHECK(id = 1), cap_cents INTEGER, do_not_touch_json TEXT);
CREATE TABLE reservations(id TEXT PRIMARY KEY, task_id TEXT, agent_id TEXT, payee TEXT, cents INTEGER, status TEXT CHECK(status IN ('reserved','spent','released')), created_at REAL);
CREATE TABLE locks(resource TEXT PRIMARY KEY, task_id TEXT, agent_id TEXT, until REAL);
CREATE TABLE commits(id TEXT PRIMARY KEY, task_id TEXT, proposer_id TEXT, action TEXT CHECK(action IN ('pay','cancel','dispute','other')),
  site TEXT, method TEXT, path TEXT, payload_json TEXT, reservation_id TEXT, checks_json TEXT,
  status TEXT CHECK(status IN ('proposed','checks_failed','awaiting_approval','approved','rejected','executing','executed','failed','verified')),
  batch_id TEXT, executor_id TEXT, result_json TEXT, created_at REAL, updated_at REAL);
CREATE TABLE approvals(id TEXT PRIMARY KEY, commit_ids_json TEXT, summary TEXT, code TEXT, batch_hash TEXT,
  status TEXT CHECK(status IN ('pending','approved','rejected','expired')), channel TEXT, created_at REAL, decided_at REAL);
CREATE TABLE landed(id INTEGER PRIMARY KEY, task_id TEXT, commit_id TEXT, verifier_id TEXT, confirmation TEXT, evidence_json TEXT, created_at REAL);
CREATE TABLE world_writes(id INTEGER PRIMARY KEY, agent_id TEXT, commit_id TEXT, site TEXT, method TEXT, path TEXT, status INTEGER, accepted INTEGER, blocked_reason TEXT, created_at REAL);
CREATE TABLE llm_usage(id INTEGER PRIMARY KEY, agent_id TEXT, role TEXT, provider TEXT, model TEXT, tokens_in INTEGER, tokens_cached INTEGER, tokens_out INTEGER, cost_usd REAL, latency_ms INTEGER, created_at REAL);
CREATE TABLE events(seq INTEGER PRIMARY KEY, ts REAL, type TEXT, agent_id TEXT, task_id TEXT, payload_json TEXT);
