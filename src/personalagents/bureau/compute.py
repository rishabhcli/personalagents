"""Cross-process reservations. Unknown outcomes keep their maximum charge until reconciled."""
import sqlite3
import time
from pathlib import Path


class BudgetExceeded(Exception):
    pass


class ComputeLedger:
    def __init__(self, directory, run, settings, previous=0.0):
        Path(directory).mkdir(parents=True,exist_ok=True)
        self.run, self.settings=run,settings
        self.db=sqlite3.connect(Path(directory)/"compute.db",timeout=5,check_same_thread=False)
        with self.db as c:
            c.execute("CREATE TABLE IF NOT EXISTS charges(id INTEGER PRIMARY KEY,day TEXT,run TEXT,provider TEXT,usd REAL,state TEXT)")
            c.execute("CREATE INDEX IF NOT EXISTS by_day ON charges(day,provider)")
            c.execute("BEGIN IMMEDIATE")
            day=time.strftime("%Y-%m-%d")
            if not c.execute("SELECT 1 FROM charges WHERE day=?",(day,)).fetchone():
                c.execute("INSERT INTO charges VALUES(NULL,?,?,?,?,'prior')",(day,'legacy','openai',previous))

    def reserve(self,provider,maximum,finishing):
        provider="openai" if provider.startswith("openai") else "bedrock"
        s=self.settings
        day=time.strftime("%Y-%m-%d")
        with self.db as c:
            c.execute("BEGIN IMMEDIATE")
            total,run=c.execute("SELECT COALESCE(sum(CASE WHEN day=? THEN usd END),0),"
                "COALESCE(sum(CASE WHEN run=? THEN usd END),0) FROM charges WHERE provider=?",
                (day,self.run,provider)).fetchone()
            ceiling=s.run_ceiling_usd if provider=="openai" else s.bedrock_run_ceiling_usd
            if provider=="openai" and total+maximum>s.openai_day_ceiling_usd:
                raise BudgetExceeded("shared daily ceiling")
            if run+maximum > ceiling*(1 if finishing else .8):
                raise BudgetExceeded(f"{provider} insufficient unreserved compute")
            return c.execute("INSERT INTO charges VALUES(NULL,?,?,?,?,'held')",
                            (day,self.run,provider,maximum)).lastrowid

    def settle(self,ticket,actual):
        with self.db as c:
            c.execute("UPDATE charges SET usd=?,state='settled' WHERE id=? AND state='held'",(actual,ticket))
