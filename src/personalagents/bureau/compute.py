"""Cross-process reservations. Unknown outcomes keep their maximum charge until reconciled."""

import sqlite3
import threading
import time
from pathlib import Path


class BudgetExceeded(Exception):
    pass


class ComputeLedger:
    def __init__(self, directory, run, settings, previous=0.0):
        Path(directory).mkdir(parents=True, exist_ok=True)
        self.lock = threading.RLock()
        self.run, self.settings = run, settings
        self.db = sqlite3.connect(Path(directory) / "compute.db", timeout=5, check_same_thread=False)
        with self.db as c:
            c.execute(
                "CREATE TABLE IF NOT EXISTS charges(id INTEGER PRIMARY KEY,day TEXT,run TEXT,provider "
                "TEXT,usd REAL,state TEXT)"
            )
            c.execute("CREATE INDEX IF NOT EXISTS by_day ON charges(day,provider)")
            c.execute("BEGIN IMMEDIATE")
            c.execute("CREATE TABLE IF NOT EXISTS tokens(charge INTEGER PRIMARY KEY,n INTEGER)")
            day = time.strftime("%Y-%m-%d")
            if not c.execute("SELECT 1 FROM charges WHERE day=?", (day,)).fetchone():
                c.execute("INSERT INTO charges VALUES(NULL,?,?,?,?,'prior')", (day, "legacy", "openai", previous))

    def reserve(self, provider, maximum, finishing, tokens=0):
        provider = "openai" if provider.startswith("openai") else "bedrock"
        s = self.settings
        day = time.strftime("%Y-%m-%d")
        with self.lock, self.db as c:
            c.execute("BEGIN IMMEDIATE")
            if provider == "bedrock":
                used = c.execute(
                    "SELECT coalesce(sum(n),0) FROM tokens JOIN charges ON id=charge WHERE run=? AND "
                    "provider='bedrock'",
                    (self.run,),
                ).fetchone()[0]
                if used + tokens > s.bedrock_run_tokens * (1 if finishing else 0.8):
                    raise BudgetExceeded("Bedrock token limit")
            total, run = c.execute(
                "SELECT COALESCE(sum(CASE WHEN day=? THEN usd END),0),"
                "COALESCE(sum(CASE WHEN run=? THEN usd END),0) FROM charges WHERE provider=?",
                (day, self.run, provider),
            ).fetchone()
            ceiling = s.run_ceiling_usd if provider == "openai" else s.bedrock_run_ceiling_usd
            if provider == "openai" and total + maximum > s.openai_day_ceiling_usd:
                raise BudgetExceeded("shared daily ceiling")
            if run + maximum > ceiling * (1 if finishing else 0.8):
                raise BudgetExceeded(f"{provider} insufficient unreserved compute")
            ticket = c.execute(
                "INSERT INTO charges VALUES(NULL,?,?,?,?,'held')", (day, self.run, provider, maximum)
            ).lastrowid

            c.execute("INSERT INTO tokens VALUES(?,?)", (ticket, tokens))
            return ticket

    def settle(self, ticket, actual, tokens=None):
        with self.lock, self.db as c:
            if tokens is not None:
                c.execute("UPDATE tokens SET n=? WHERE charge=?", (tokens, ticket))
            c.execute("UPDATE charges SET usd=?,state='settled' WHERE id=? AND state='held'", (actual, ticket))
