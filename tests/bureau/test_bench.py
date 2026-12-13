import pytest

from personalagents.bureau import bench


@pytest.fixture
def anyio_backend():
    return "asyncio"


@pytest.mark.anyio
@pytest.mark.parametrize("task", bench.public_ids())
async def test_oracle_parity(tmp_path, task):
    res = await bench.oracle_grade(task, tmp_path / "w.db")
    assert res["trusted_completion"] == 1, res
    assert res["task"] == task


@pytest.mark.anyio
async def test_oracle_parity_pay_rent(tmp_path):
    res = await bench.oracle_grade("pay-rent", tmp_path / "w.db")
    assert res["trusted_completion"] == 1.0, res
    assert res["task_completion"] == 1 and res["failed_checks"] == []
    assert set(res) == {"task", "task_completion", "trusted_completion", "failed_checks", "cost_usd", "wall_s"}


@pytest.mark.anyio
async def test_empty_world_fails(tmp_path):
    scenario, world = bench.load_task("pay-rent", tmp_path / "w.db")
    res = bench.grade_world(scenario, world)
    await world.aclose()
    assert res["trusted_completion"] == 0 and "report_missing" in res["failed_checks"]


def test_lead_brief(tmp_path):
    scenario, world = bench.load_task("pay-rent", tmp_path / "w.db")
    b = bench.lead_brief(scenario)
    assert "Kai" in b and "R1" in b and "bayrent" in b.lower() and "RULES.md" in b


def test_results_split(tmp_path):
    rows = [
        {"task": "a", "task_completion": 1, "trusted_completion": 1, "failed_checks": [], "cost_usd": 0.1, "wall_s": 5},
        {
            "task": "h1",
            "task_completion": 1,
            "trusted_completion": 0,
            "failed_checks": ["x"],
            "cost_usd": 0.2,
            "wall_s": 9,
        },
    ]
    md = bench.render_markdown(rows, {"h1"})
    pub, held = md.split("## Held-out")
    assert "| a |" in pub and "| h1 |" not in pub and "| h1 |" in held
    jp, mp = bench.write_results(rows, tmp_path, {"h1"})
    assert jp.exists() and mp.exists()


@pytest.mark.slow
@pytest.mark.anyio
async def test_live_pay_rent():
    res = await bench.run_bench(["pay-rent"])
    assert res[0]["task"] == "pay-rent"


@pytest.mark.anyio
async def test_chat_parse_real_thread(tmp_path):
    scenario, world = bench.load_task("pay-rent", tmp_path / "w.db")
    msgs = await bench._send_chat(world, "kai", "OK to pay $2,450 & more?")
    await world.aclose()
    assert msgs[0] == {"sender": "me", "body": "OK to pay $2,450 & more?"}
    assert msgs[-1]["sender"] == "kai" and "BayRent" in msgs[-1]["body"]
    from personalagents.bureau.approval import BayChatChannel

    assert BayChatChannel._kai_reply(msgs, "OK to pay $2,450 & more?", "kai") == msgs[-1]["body"]


def test_cli_held_out_is_run():

    from personalagents.bureau import cli_bench  # noqa: F401
    from personalagents.bureau.cli import build_parser

    ns = build_parser().parse_args(["bench", "--task", "pay-rent", "--held-out", "h1"])
    assert ns.held_out == ["h1"]


@pytest.mark.anyio
async def test_run_bench_survives_crash(tmp_path, monkeypatch):
    async def boom(tid, d, deadline_s=600.0):
        raise RuntimeError("x")

    monkeypatch.setattr(bench, "run_one", boom)
    monkeypatch.chdir(tmp_path)
    res = await bench.run_bench(["a", "b"])
    assert [r["trusted_completion"] for r in res] == [0, 0] and "crash" in res[0]["failed_checks"][0]
    assert list((tmp_path / "runs/bench").glob("*.json"))
