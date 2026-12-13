from personalagents.config import REPO_ROOT, settings


def test_repo_root_points_at_repo():
    assert (REPO_ROOT / "pyproject.toml").exists()


def test_defaults_are_sane():
    assert settings.smol_base_url.startswith("https://")
    assert settings.photon_api_version == "2026-07-01"
