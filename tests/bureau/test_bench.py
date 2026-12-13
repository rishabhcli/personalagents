import pytest

from personalagents.bureau import bench


@pytest.fixture
def anyio_backend():
    return "asyncio"


@pytest.mark.anyio
async def test_oracle_parity(tmp_path):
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
