"""Operator-only entry point. No service queue, evaluation mode, tracing or remote model."""

import argparse
import asyncio
import getpass
import sys

from .cli import register_group
from .personal import PersonalError, directory, grant_path


@register_group
def _personal_group(sub: argparse._SubParsersAction) -> None:
    p = sub.add_parser("personal", help="private on-device briefs, account grants and GitHub triage")
    s = p.add_subparsers(dest="action", required=True)
    s.add_parser("status", help="check Markdown inventory, local model and enrolled aliases")
    s.add_parser("run", help="enter a goal to prepare a private brief from relevant Aside notes")
    s.add_parser("github", help="review open GitHub work and save a private checklist")
    s.add_parser("sites", help="list currently connectable Notte Managed Auth sites")
    c = s.add_parser("connect", help="pin a GitHub login or enroll a dedicated Notte connection")
    c.add_argument("provider", choices=["github", "notte"])
    c.add_argument("name", help="expected GitHub login or a local Notte alias")
    s.add_parser("login", help="verify one Notte sign-in and close the browser").add_argument("alias")
    s.add_parser("disconnect", help="remove a local grant (github or a Notte alias)").add_argument("alias")
    p.set_defaults(func=_personal)


def _personal(args: argparse.Namespace) -> int:
    from .personal import github, memory, notte, reports

    try:
        match args.action:
            case "status":
                print(f"Aside Markdown files available: {len(memory.inventory())}")
                print("On-device model:", "ready" if reports.check_model() else "unavailable")
                aliases = [p.stem for p in sorted(directory().glob("*.json")) if p == grant_path(p.stem)]
                print("Local grants:", ", ".join(aliases) or "none")
            case "run" | "github":
                from .personal.live import Job

                goal = (
                    "Review GitHub"
                    if args.action == "github"
                    else input("What should I prepare? " if sys.stdin.isatty() else "")
                )
                job = Job(goal.strip())
                outcome = asyncio.run(job.execute(lambda: None))
                print(outcome["summary"])
                if job.result:
                    print("Saved at", job.result)
                return int(outcome["status"] != "done")
            case "connect":
                if args.provider == "github":
                    github.connect(args.name)
                    print("GitHub account pinned for read-only triage.")
                else:
                    if not sys.stdin.isatty():
                        raise PersonalError("Enroll a Notte connection from an interactive terminal.")
                    connection = getpass.getpass("Notte Managed Auth connection ID (never a password): ")
                    notte.connect(args.name, connection)
                    print("Notte reference saved. Use personal login to verify it.")
            case "disconnect":
                grant_path(args.alias).unlink()
                print("Removed this local grant. Provider sign-in is unchanged.")
            case "sites":
                print("Available Notte connectors:", ", ".join(notte.sites()) or "none")
            case "login":
                notte.login(args.alias)
                print("Notte confirmed sign-in and closed the browser.")
        return 0
    except PersonalError as exc:
        print(exc, file=sys.stderr)
    except (EOFError, KeyboardInterrupt):
        print("Cancelled.", file=sys.stderr)
    except Exception:
        # SDK and parsing failures can contain sensitive bodies, query strings or account IDs.
        print("Personal task failed. Check local permissions, provider status and account grants.", file=sys.stderr)
    return 1
