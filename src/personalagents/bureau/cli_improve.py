"""`bureau improve`: read a run's traces back from traceroot and turn the failures into lessons."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from personalagents.bureau.cli import register_group


@register_group
def _improve_group(sub: argparse._SubParsersAction) -> None:
    p = sub.add_parser("improve", help="distill lessons from a run's traceroot traces, or compare two grades")
    p.add_argument("--run", help="run id (the traceroot session id; default run dir runs/<id>)")
    p.add_argument("--db", help="local bureau.db for the consistency check (default runs/<run>/bureau.db)")
    p.add_argument("--scenario", help="scenario.yaml for the generalization filter (default runs/<run>/scenario.yaml)")
    p.add_argument("--llm", action="store_true", help="also ask the lead model for lessons the templates miss")
    p.add_argument("--out", default="runs/candidate.json", help="distilled lessons (a candidate until promoted)")
    p.add_argument("--promote-to", default="runs/lessons.json", help="where --promote writes a promoted candidate")
    p.add_argument("--timeout", type=float, default=90)
    p.add_argument("--audit-bill", type=Path, help="check one bill run directory against the world and traceroot")
    p.add_argument("--compare", nargs=2, metavar=("GRADE_A", "GRADE_B"), help="print per-item flips between two grades")
    p.add_argument(
        "--promote",
        type=Path,
        metavar="CANDIDATE",
        help="lessons.json to copy to --out only if the traceroot bill eval shows no regression and a gain",
    )
    p.add_argument(
        "--baseline",
        type=Path,
        nargs="+",
        metavar="RUN_FILE",
        help="saved traceroot eval runs (.traceroot/eval/runs/*.json) to beat; the first gates regressions",
    )
    p.add_argument(
        "--loop",
        choices=["sync", "run"],
        help="create or update the traceroot Loop that audits Beehive Bureau traces; run also queues a run now",
    )
    p.set_defaults(func=_improve)


def _improve(a: argparse.Namespace) -> int:
    from personalagents.bureau import improve
    from personalagents.bureau.settings import BureauSettings

    if a.audit_bill:
        from .bill_report import bill_report

        report = bill_report(a.audit_bill, remote=BureauSettings.from_env())
        print(json.dumps(report, indent=2))
        return 0 if report["stack_verified"] else 1
    if a.compare:
        ga, gb = (json.loads(Path(x).read_text()) for x in a.compare)
        f = improve.flips(ga, gb)
        print(json.dumps(f, indent=2))
        return 0
    if a.promote:
        from . import bill_eval

        if not a.baseline:
            print("need --baseline RUN_FILE [RUN_FILE ...]")
            return 2
        out = bill_eval.promote(a.promote, a.baseline, Path(a.promote_to))
        print(json.dumps(out, indent=2))
        return 0 if out["status"] == "promoted" else 1
    if a.loop:
        from . import trace_loop

        print(json.dumps(trace_loop.ensure_loop(queue=a.loop == "run"), indent=2))
        return 0
    if not a.run:
        print("need --run RUN_ID or --compare A B")
        return 2
    s = BureauSettings.from_env()
    run_dir = Path("runs") / a.run
    db_path = Path(a.db) if a.db else run_dir / "bureau.db"
    expected = None
    if db_path.exists():
        from personalagents.bureau import db

        expected = improve.local_counts(db.connect(db_path))
    report = improve.fetch_failures(a.run, s, a.timeout, expected=expected)
    print(f"traceroot traces for session {a.run}: {report.trace_urls or 'NONE FOUND'}")
    print(f"decision spans read back: {sum(report.all_counts.values())}  complete={report.complete}")
    for (kind, rule, verdict), g in sorted(report.groups.items(), key=lambda kv: -kv[1].count):
        print(f"  FAIL {kind}/{rule}/{verdict} x{g.count}  spans={g.span_ids[:3]}")
    if report.local is None:
        print("consistency check: skipped (no local bureau.db)")
    elif report.mismatches:
        print("consistency check vs local events: MISMATCH")
        for m in report.mismatches:
            print("  " + m)
    else:
        print(f"consistency check vs local events: OK ({sum(report.local.values())} decisions match)")
    if report.signals:
        print(f"open traceroot signals: {len(report.signals)}")
        for sg in report.signals[:5]:
            print("  " + json.dumps(sg)[:200])

    if not report.complete or not report.consistent or not report.trace_urls:
        print("No lessons written. Require complete traceroot data matching the local run.")
        return 1

    terms: set[str] = set()
    sc = Path(a.scenario) if a.scenario else run_dir / "scenario.yaml"
    if sc.exists():
        import yaml

        terms = improve.scenario_terms_from(yaml.safe_load(sc.read_text()))
    llm = None
    if a.llm:
        llm = _router(s)
    lessons = improve.distill(report, terms, llm)
    merged = improve.save_lessons(a.out, lessons, a.run)
    print(f"\n{len(lessons)} lessons from this run; {len(merged)} total in {a.out}")
    for le in lessons:
        print(f"- [{le.id}] x{le.count} {le.text}\n    trace: {le.trace_url}  spans: {le.evidence[:3]}")
    return 0


def _router(settings):
    from personalagents.bureau.llm import LLMRouter

    return LLMRouter(settings, ledger=lambda e: None, spent_usd=lambda p: 0.0)
