"""`bureau serve` keeps the Mac awake so iMessages are answered while the listener is up."""

import os

from personalagents.bureau import cli_serve


def test_keep_awake_holds_idle_sleep_assertion_tied_to_listener(monkeypatch):
    calls = []
    monkeypatch.setattr(cli_serve.sys, "platform", "darwin")
    monkeypatch.setattr(cli_serve.shutil, "which", lambda name: "/usr/bin/caffeinate" if name == "caffeinate" else None)
    monkeypatch.setattr(cli_serve.subprocess, "Popen", lambda argv, **kw: calls.append((argv, kw)) or "proc")
    assert cli_serve.keep_awake() == "proc"
    argv, kw = calls[0]
    assert argv == ["/usr/bin/caffeinate", "-i", "-s", "-w", str(os.getpid())]
    assert kw["stdin"] == kw["stdout"] == kw["stderr"] == cli_serve.subprocess.DEVNULL


def test_keep_awake_is_a_no_op_off_macos_or_without_caffeinate(monkeypatch):
    monkeypatch.setattr(cli_serve.subprocess, "Popen", lambda *a, **k: (_ for _ in ()).throw(AssertionError))
    monkeypatch.setattr(cli_serve.sys, "platform", "linux")
    assert cli_serve.keep_awake() is None
    monkeypatch.setattr(cli_serve.sys, "platform", "darwin")
    monkeypatch.setattr(cli_serve.shutil, "which", lambda name: None)
    assert cli_serve.keep_awake() is None


def test_serve_parser_allows_opting_out_of_keep_awake():
    import argparse

    p = argparse.ArgumentParser()
    cli_serve._serve_group(p.add_subparsers())
    assert p.parse_args(["serve"]).allow_sleep is False
    assert p.parse_args(["serve", "--allow-sleep"]).allow_sleep is True
