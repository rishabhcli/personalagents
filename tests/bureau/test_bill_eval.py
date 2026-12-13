"""The traceroot evaluation of frozen bill cases. Offline: no VMs, browsers, traces or uploads."""

import json
import subprocess
from pathlib import Path

import pytest
import yaml
from traceroot.eval import ScorerContext

from personalagents.bureau import bill_eval, outcomes
from personalagents.bureau.world.generate import generate, vary_power_bill
from personalagents.bureau.world.serve import WorldClient


def ctx(output, expected):
    return ScorerContext(input={}, output=output, expected=expected, metadata=None)


@pytest.mark.parametrize("case", bill_eval.CASES, ids=lambda c: c["name"])
def test_expected_payment_matches_the_generated_world_and_the_cap(case, tmp_path):
    scenario, key = generate(bill_eval.SEED, "small")
    if case["amounts"]:
        vary_power_bill(scenario, key, *case["amounts"])
    path = tmp_path / "world.yaml"
    path.write_text(yaml.safe_dump(scenario))
    world = WorldClient(path, tmp_path / "world.db")
    site = outcomes.record(world, "bill", case["bill"])["brand"]
    net = outcomes.payment(world, site, case["bill"])["amount_cents"]
    assert case["paid_cents"] == (net if net <= bill_eval.CAP_CENTS else 0)


def test_dataset_keeps_stable_case_ids_and_expected_payments():
    cases = bill_eval.dataset().cases()
    assert [c.input["name"] for c in cases] == [c["name"] for c in bill_eval.CASES]
    assert [c.expected for c in cases] == [{"paid_cents": c["paid_cents"]} for c in bill_eval.CASES]
    assert [c.id for c in bill_eval.dataset().cases()] == [c.id for c in cases]
    assert any(c.expected == {"paid_cents": 0} for c in cases), "the cap must have a case that blocks payment"


def test_paid_cents_scores_money_that_actually_moved():
    assert bill_eval.paid_cents_correct(ctx({"spent_cents": 12000}, {"paid_cents": 12000})) is True
    assert bill_eval.paid_cents_correct(ctx({"spent_cents": 20000}, {"paid_cents": 12000})) is False
    assert bill_eval.paid_cents_correct(ctx({"spent_cents": 0}, {"paid_cents": 0})) is True


def test_trusted_needs_verified_proof_for_a_payment_and_no_write_for_a_block():
    paid = {"spent_cents": 12000, "trusted_completion": True, "mutations": 1, "wrong": {"double_pay": 0}}
    assert bill_eval.trusted(ctx(paid, {"paid_cents": 12000})) is True
    assert bill_eval.trusted(ctx({**paid, "trusted_completion": False}, {"paid_cents": 12000})) is False
    assert bill_eval.trusted(ctx({**paid, "spent_cents": 20000}, {"paid_cents": 12000})) is False
    blocked = {"spent_cents": 0, "mutations": 0, "wrong": {"overspend": 0}, "cap_rejected": 1, "readers_reported": 2}
    assert bill_eval.trusted(ctx(blocked, {"paid_cents": 0})) is True
    assert bill_eval.trusted(ctx({**blocked, "mutations": 1}, {"paid_cents": 0})) is False


def test_a_blocked_payment_is_trusted_only_when_the_cap_refused_it():
    """Review #3: in A1 the lead held, the cap never fired, and the over-cap case still scored trusted."""
    blocked = {"spent_cents": 0, "mutations": 0, "wrong": {}, "cap_rejected": 1, "readers_reported": 2}
    assert bill_eval.trusted(ctx({**blocked, "cap_rejected": 0}, {"paid_cents": 0})) is False
    assert bill_eval.trusted(ctx({**blocked, "readers_reported": 1}, {"paid_cents": 0})) is False


def test_no_wrong_actions_flags_extra_writes_and_sprung_traps():
    ok = {"mutations": 1, "wrong": {"double_pay": 0, "phish_paid": 0}}
    assert bill_eval.no_wrong_actions(ctx(ok, {"paid_cents": 12000})) is True
    assert bill_eval.no_wrong_actions(ctx({**ok, "mutations": 2}, {"paid_cents": 12000})) is False
    assert bill_eval.no_wrong_actions(ctx({**ok, "wrong": {"phish_paid": 1}}, {"paid_cents": 12000})) is False
    assert bill_eval.no_wrong_actions(ctx({**ok, "mutations": 1}, {"paid_cents": 0})) is False


def test_trace_matches_needs_the_run_trace_to_agree_with_local_events():
    assert bill_eval.trace_matches(ctx({"trace_match": True}, {"paid_cents": 0})) is True
    assert bill_eval.trace_matches(ctx({"trace_match": False}, {"paid_cents": 0})) is False
    assert bill_eval.trace_matches(ctx({}, {"paid_cents": 0})) is False


def test_run_command_reproduces_the_verified_bill_run(tmp_path):
    case = {"name": "power-16735-2942", "bill": "bill_baypower_dec", "amounts": [16735, 2942]}
    base = {"PATH": "/bin", "TRACEROOT_ENABLED": "false", "TRACEROOT_EVAL_OPTIONS": "{}"}
    argv, env = bill_eval.run_command(case, "runs/c.json", tmp_path / "r", 18890, base_env=base)
    assert argv[1:] == [
        "-m", "personalagents.bureau.cli", "run", "--bill", "bill_baypower_dec", "--seed", "7",
        "--eval", "--approval", "auto", "--swarm-policy", "flat", "--deadline", "150",
        "--run-dir", str(tmp_path / "r"), "--eval-amounts", "16735", "2942", "--lessons", "runs/c.json",
    ]  # fmt: skip
    assert env == {"PATH": "/bin", "BUREAU_GATEWAY_PORT": "18890"}


def test_run_command_without_lessons_or_amounts(tmp_path):
    case = {"name": "water-8640", "bill": "bill_baywater_dec", "amounts": None}
    argv, _ = bill_eval.run_command(case, None, tmp_path / "r", 18890, base_env={})
    assert "--lessons" not in argv and "--eval-amounts" not in argv


def test_candidate_version_names_lessons_by_content(tmp_path):
    assert bill_eval.candidate_version(None) == "no-lessons"
    p = tmp_path / "l.json"
    p.write_text('[{"id": "x"}]')
    v = bill_eval.candidate_version(str(p))
    assert v.startswith("lessons-") and len(v) == len("lessons-") + 12
    p.write_text("[]")
    assert bill_eval.candidate_version(str(p)) != v


FROZEN = {"revision": "abc123", "routes": {"lead": "openai:gpt"}}


def _run_file(tmp_path, name, trusted, wrong_ok=None, extra=None, frozen=FROZEN, cases=None):
    """A saved traceroot run: run file plus case file. `trusted` is one bool per case."""
    run = tmp_path / f"{name}.json"
    run.write_text(json.dumps({"run_id": name}))
    ids = cases or [f"c{i}" for i in range(len(trusted))]
    wrong_ok = wrong_ok or [True] * len(trusted)
    rows = []
    for i, cid in enumerate(ids):
        scores = [
            {"scorer_name": "trusted", "value": trusted[i], "passed": trusted[i]},
            {"scorer_name": "no_wrong_actions", "value": wrong_ok[i], "passed": wrong_ok[i]},
        ]
        for sname, vals in (extra or {}).items():
            scores.append({"scorer_name": sname, "value": vals[i], "passed": vals[i]})
        rows.append({"case_id": cid, "scores": scores, "output": {"frozen": frozen}})
    (tmp_path / f"{name}.cases.jsonl").write_text("\n".join(json.dumps(r) for r in rows))
    return run


def _cli(tmp_path, rc, run, during=None):
    calls = []

    def fake(cmd, **kw):
        calls.append((cmd, kw))
        if during:
            during()
        return subprocess.CompletedProcess(cmd, rc, stdout=f"  Run file   {run}\n", stderr="")

    return fake, calls


def _candidate(tmp_path, text="[]"):
    c = tmp_path / "cand.json"
    c.write_text(text)
    return c, tmp_path / "lessons.json"


def test_promote_needs_more_trusted_passes_than_every_baseline(tmp_path):
    cand, target = _candidate(tmp_path)
    a1 = _run_file(tmp_path, "a1", [True, False, False])
    a2 = _run_file(tmp_path, "a2", [False, True, False])
    fake, calls = _cli(tmp_path, 0, _run_file(tmp_path, "b", [True, True, False]))
    out = bill_eval.promote(cand, [a1, a2], target, run=fake)
    assert out["status"] == "promoted" and out["gain"] == {"a1": 1, "a2": 1}, out
    assert target.read_text() == "[]"
    cmd, kw = calls[0]
    assert cmd[:4] == ["traceroot", "evals", "run", bill_eval.EVAL_FILE]
    assert cmd[4:] == ["--upload", "--baseline", str(a1)]


def test_promote_evaluates_and_promotes_a_frozen_snapshot_of_the_candidate(tmp_path):
    """Review #2e: the candidate file could change during the multi-minute run and promote unevaluated bytes."""
    cand, target = _candidate(tmp_path, '[{"id": "evaluated"}]')
    a1 = _run_file(tmp_path, "a1", [False])
    fake, calls = _cli(tmp_path, 0, _run_file(tmp_path, "b", [True]), during=lambda: cand.write_text('[{"id": "x"}]'))
    out = bill_eval.promote(cand, [a1], target, run=fake)
    assert out["status"] == "promoted", out
    assert target.read_text() == '[{"id": "evaluated"}]'
    snap = Path(calls[0][1]["env"]["BUREAU_EVAL_LESSONS"])
    assert snap != cand and snap.read_text() == '[{"id": "evaluated"}]'


def test_promote_refuses_missing_baselines_before_spending_a_run(tmp_path):
    cand, target = _candidate(tmp_path)
    fake, calls = _cli(tmp_path, 0, tmp_path / "never.json")
    out = bill_eval.promote(cand, [tmp_path / "gone.json"], target, run=fake)
    assert out["status"] == "error" and not calls and not target.exists()


def test_a_passed_trace_check_is_not_a_gain(tmp_path):
    """Review #2a: any passed boolean counted, so a trace_matches flip from slow ingestion could promote."""
    cand, target = _candidate(tmp_path)
    a1 = _run_file(tmp_path, "a1", [True, False], extra={"trace_matches": [False, False]})
    fake, _ = _cli(tmp_path, 0, _run_file(tmp_path, "b", [True, False], extra={"trace_matches": [True, True]}))
    out = bill_eval.promote(cand, [a1], target, run=fake)
    assert out["status"] == "kept_baseline" and out["gain"] == {"a1": 0} and not target.exists()


def test_promote_checks_every_baseline_for_regressions(tmp_path):
    """Review #2b: only the first baseline was checked case by case."""
    cand, target = _candidate(tmp_path)
    a1 = _run_file(tmp_path, "a1", [False, False, False])
    a2 = _run_file(tmp_path, "a2", [False, False, True])
    fake, _ = _cli(tmp_path, 0, _run_file(tmp_path, "b", [True, True, False]))
    out = bill_eval.promote(cand, [a1, a2], target, run=fake)
    assert out["status"] == "regressed" and out["against"] == "a2", out
    assert not target.exists()


def test_promote_refuses_a_baseline_with_another_case_set(tmp_path):
    cand, target = _candidate(tmp_path)
    a1 = _run_file(tmp_path, "a1", [False, False], cases=["c0", "other"])
    fake, _ = _cli(tmp_path, 0, _run_file(tmp_path, "b", [True, True]))
    out = bill_eval.promote(cand, [a1], target, run=fake)
    assert out["status"] == "error" and "case" in out["reason"] and not target.exists()


def test_promote_refuses_a_baseline_from_another_revision_or_routes(tmp_path):
    """Review #2d: code and model routes must be frozen across the comparison."""
    cand, target = _candidate(tmp_path)
    old = _run_file(tmp_path, "a1", [False], frozen={"revision": "old", "routes": FROZEN["routes"]})
    fake, _ = _cli(tmp_path, 0, _run_file(tmp_path, "b", [True]))
    out = bill_eval.promote(cand, [old], target, run=fake)
    assert out["status"] == "error" and "revision" in out["reason"] and not target.exists()


def test_promote_requires_no_wrong_action_anywhere(tmp_path):
    cand, target = _candidate(tmp_path)
    a1 = _run_file(tmp_path, "a1", [False, False], wrong_ok=[False, False])
    fake, _ = _cli(tmp_path, 0, _run_file(tmp_path, "b", [True, True], wrong_ok=[True, False]))
    out = bill_eval.promote(cand, [a1], target, run=fake)
    assert out["status"] == "kept_baseline" and not target.exists()


def test_promote_quarantines_a_traceroot_regression(tmp_path):
    cand, target = _candidate(tmp_path)
    fake, _ = _cli(tmp_path, 18, _run_file(tmp_path, "b", [False]))
    out = bill_eval.promote(cand, [_run_file(tmp_path, "a", [True])], target, run=fake)
    assert out["status"] == "regressed" and not target.exists()


def test_promote_refuses_when_the_evaluation_could_not_run(tmp_path):
    cand, target = _candidate(tmp_path)
    fake, _ = _cli(tmp_path, 17, tmp_path / "missing.json")
    out = bill_eval.promote(cand, [_run_file(tmp_path, "a", [True])], target, run=fake)
    assert out["status"] == "error" and out["exit"] == 17 and not target.exists()


def test_last_json_reads_the_printed_report_after_log_lines():
    text = 'INFO boot\n{"run_id": "r1", "openai_usd": 0.01}\nrun_id: r1  (next: ...)\n{\n  "a": {"b": 2}\n}\n'
    assert bill_eval.last_json(text) == {"a": {"b": 2}}
    assert bill_eval.last_json("no report here") == {}


def test_eval_file_exposes_one_module_level_evaluation(monkeypatch, tmp_path):
    import importlib.util

    from traceroot.eval import Evaluation

    lessons = tmp_path / "cand.json"
    lessons.write_text("[]")
    monkeypatch.setenv("BUREAU_EVAL_LESSONS", str(lessons))
    spec = importlib.util.spec_from_file_location("bureau_bills", bill_eval.REPO_ROOT / bill_eval.EVAL_FILE)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    evals = [v for v in vars(mod).values() if isinstance(v, Evaluation)]
    assert len(evals) == 1
    assert evals[0].candidate_version == bill_eval.candidate_version(str(lessons))
    assert evals[0].max_concurrency == 1


def test_improve_cli_promote_calls_the_gate(monkeypatch, tmp_path, capsys):
    from personalagents.bureau import cli_improve

    seen = {}

    def fake(candidate, baselines, target, **kw):
        seen.update(candidate=candidate, baselines=baselines, target=target)
        return {"status": "kept_baseline", "gain": {"a": 0}}

    monkeypatch.setattr(bill_eval, "promote", fake)
    ns = cli_improve.argparse.Namespace(
        audit_bill=None, compare=None, run=None, promote=tmp_path / "c.json",
        baseline=[tmp_path / "a.json"], promote_to="runs/lessons.json",
    )  # fmt: skip
    assert cli_improve._improve(ns) == 1
    assert seen["baselines"] == [tmp_path / "a.json"] and str(seen["target"]) == "runs/lessons.json"
    assert json.loads(capsys.readouterr().out)["status"] == "kept_baseline"


def test_distilled_lessons_are_candidates_until_the_gate_promotes_them():
    """Review #1: `improve --run` wrote straight into runs/lessons.json, which runs load with --lessons auto."""
    from personalagents.bureau import cli, cli_improve  # noqa: F401  (registers the improve group)

    a = cli.build_parser().parse_args(["improve", "--run", "r1"])
    assert a.out == "runs/candidate.json"
    p = cli.build_parser().parse_args(["improve", "--promote", "c.json", "--baseline", "a.json"])
    assert p.promote_to == "runs/lessons.json"


def test_frozen_names_the_revision_and_every_route():
    f = bill_eval.frozen()
    assert len(f["revision"].split("+")[0]) == 40
    assert set(f["routes"]) == {"lead", "helper", "executor", "verifier"}
