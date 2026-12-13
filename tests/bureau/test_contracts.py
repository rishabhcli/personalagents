from personalagents.bureau.contracts import evaluate


class Ctx:
    def __init__(self, **kw):
        self.kw = kw

    def fetch(self, site, path):
        return self.kw.get("page", "")

    def emails(self, query):
        return self.kw.get("emails", [])

    def sql(self, query):
        return self.kw.get("rows", [])

    def write_count(self, site, path_regex):
        return self.kw.get("writes", 0)

    def reservation_cents(self):
        return self.kw.get("reservation")


def test_page_matches():
    c = {"type": "page_matches", "site": "beg", "path": "/receipt", "regex": r"BL-\w+"}
    assert evaluate(c, Ctx(page="Confirmation BL-7Q2K9A")).ok
    assert not evaluate(c, Ctx(page="nothing")).ok


def test_email_matches():
    c = {"type": "email_matches", "query": "receipt", "regex": "paid"}
    assert evaluate(c, Ctx(emails=["you paid"])).ok
    assert not evaluate(c, Ctx(emails=["hello"])).ok


def test_sql_truthy_first_cell():
    c = {"type": "sql", "query": "select 1"}
    assert evaluate(c, Ctx(rows=[{"n": 1}])).ok
    assert not evaluate(c, Ctx(rows=[{"n": 0}])).ok
    assert not evaluate(c, Ctx(rows=[])).ok


def test_write_log():
    c = {"type": "write_log", "site": "beg", "path_regex": "/pay", "count": 1}
    assert evaluate(c, Ctx(writes=1)).ok
    assert not evaluate(c, Ctx(writes=2)).ok
    assert not evaluate(c, Ctx(writes=0)).ok


def test_amount_eq_reservation():
    c = {"type": "amount_eq_reservation", "amount_cents": 8200}
    assert evaluate(c, Ctx(reservation=8200)).ok
    assert not evaluate(c, Ctx(reservation=9000)).ok
    assert not evaluate(c, Ctx(reservation=None)).ok


def test_all_must_hold_and_empty_proves_nothing():
    both = {"all": [{"type": "sql", "query": "q"}, {"type": "write_log", "site": "s", "path_regex": "p"}]}
    assert evaluate(both, Ctx(rows=[{"n": 1}], writes=1)).ok
    assert not evaluate(both, Ctx(rows=[{"n": 1}], writes=0)).ok
    assert not evaluate(None, Ctx()).ok


def test_probe_error_is_a_failure_not_a_crash():
    class Boom(Ctx):
        def fetch(self, site, path):
            raise RuntimeError("down")

    r = evaluate({"type": "page_matches", "site": "s", "path": "/", "regex": "x"}, Boom())
    assert not r.ok and "down" in r.details[0]["info"]
