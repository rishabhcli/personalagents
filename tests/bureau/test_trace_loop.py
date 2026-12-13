"""The traceroot Loop that audits Bureau's own traces. Offline: the traceroot CLI is faked."""

import json
import subprocess

import pytest

from personalagents.bureau import trace_loop


def fake_cli(responses):
    """Answer each traceroot subcommand ("list", "create", ...) with a JSON body or (rc, stderr)."""
    calls = []

    def run(cmd, **kw):
        calls.append(cmd)
        if "loops" in cmd:  # Loops need a user login: the project API key must be out of reach
            assert "TRACEROOT_API_KEY" not in kw["env"] and kw["cwd"] != trace_loop.REPO_ROOT, kw.get("cwd")
            assert cmd[cmd.index("--project") + 1] == "proj_1"
        if "traces" in cmd:
            body = responses.get("traces", {"data": [{"project_id": "proj_1"}]})
        else:
            body = responses.get(cmd[cmd.index("loops") + 1], {})
        if isinstance(body, tuple):
            return subprocess.CompletedProcess(cmd, body[0], stdout="", stderr=body[1])
        return subprocess.CompletedProcess(cmd, 0, stdout=json.dumps(body), stderr="")

    return run, calls


def test_creates_the_loop_once_from_the_versioned_prompt_and_queues_a_run():
    run, calls = fake_cli({"list": {"data": []}, "create": {"loop": {"id": "loop_1", "name": "x"}}})
    out = trace_loop.ensure_loop(run=run, queue=True)
    assert out == {"loop_id": "loop_1", "created": True, "queued": True}
    create = next(c for c in calls if "create" in c)
    assert create[create.index("--name") + 1] == trace_loop.LOOP_NAME
    assert create[create.index("--instructions") + 1] == trace_loop.PROMPT.read_text()
    assert json.loads(create[create.index("--schedule") + 1]) == trace_loop.SCHEDULE
    assert create[create.index("--lookback-hours") + 1] == str(trace_loop.LOOKBACK_HOURS)
    assert create[create.index("--project-id") + 1] == "proj_1"
    assert calls[-1][-4:] == ["run", "loop_1", "--project-id", "proj_1"]


def test_updates_an_existing_loop_instead_of_creating_another():
    run, calls = fake_cli({"list": {"data": [{"id": "loop_9", "name": trace_loop.LOOP_NAME}]}})
    out = trace_loop.ensure_loop(run=run, queue=False)
    assert out == {"loop_id": "loop_9", "created": False, "queued": False}
    subs = [c[c.index("loops") + 1] for c in calls if "loops" in c]
    assert "create" not in subs and "run" not in subs, subs
    update = next(c for c in calls if "update" in c)
    assert "loop_9" in update and update[update.index("--instructions") + 1] == trace_loop.PROMPT.read_text()
    assert update[update.index("--project-id") + 1] == "proj_1"


def test_no_recent_trace_means_no_project_to_attach_the_loop_to():
    run, calls = fake_cli({"list": {"data": []}, "traces": {"data": []}})
    with pytest.raises(RuntimeError, match="no recent trace"):
        trace_loop.ensure_loop(run=run, queue=True)
    assert not any("create" in c for c in calls)


def test_a_cli_failure_stops_without_echoing_credentials():
    run, _ = fake_cli({"list": (3, "auth: key rejected")})
    with pytest.raises(RuntimeError, match="exit 3"):
        trace_loop.ensure_loop(run=run, queue=True)


def test_the_prompt_keeps_policy_out_of_lessons():
    text = trace_loop.PROMPT.read_text()
    assert "Never recommend raising caps" in text and "eval_auto" in text


def test_improve_cli_loop_syncs_and_queues(monkeypatch, capsys):
    from personalagents.bureau import cli_improve

    seen = {}

    def fake(**kw):
        seen.update(kw)
        return {"loop_id": "l1", "created": True, "queued": kw["queue"]}

    monkeypatch.setattr(trace_loop, "ensure_loop", fake)
    ns = cli_improve.argparse.Namespace(audit_bill=None, compare=None, promote=None, run=None, loop="run")
    assert cli_improve._improve(ns) == 0
    assert seen == {"queue": True}
    assert json.loads(capsys.readouterr().out)["loop_id"] == "l1"
