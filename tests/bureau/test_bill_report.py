"""The bill audit's VM rule. Offline."""

from personalagents.bureau.bill_report import stack_roles_ok

BASE = {
    "bureau-a1": "lead",
    "bureau-a2": "helper",
    "bureau-a3": "helper",
    "bureau-a4": "executor",
    "bureau-a5": "verifier",
}


def test_the_usual_five_vm_run_passes():
    assert stack_roles_ok(BASE)


def test_a_retry_reader_in_a_sixth_vm_still_passes():
    """Review #5b: a silent reader is replaced by a fresh one, so a correct run can use six VMs."""
    assert stack_roles_ok({**BASE, "bureau-a6": "helper"})


def test_missing_roles_fail():
    assert not stack_roles_ok({k: v for k, v in BASE.items() if v != "verifier"})
    assert not stack_roles_ok({k: v for k, v in BASE.items() if k != "bureau-a3"})
