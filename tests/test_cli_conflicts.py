"""The CLI's diagnostic verbs report route/name conflicts instead of dying (#106).

Real subprocess runs: the claim is about exit codes and stdout, as in
``test_cli_broken_app``.
"""

import json

import pytest

from enlace import discover_apps
from enlace.base import PlatformConfig
from enlace.tests.conftest import _make_app_code
from tests.test_cli_broken_app import _run_cli


@pytest.fixture
def apps_sharing_a_route(tmp_path):
    """Two apps whose app.toml claim one API route, plus a bystander."""
    apps_dir = tmp_path / "apps"
    for name in ("alpha", "beta", "gamma"):
        d = apps_dir / name
        d.mkdir(parents=True)
        (d / "server.py").write_text(_make_app_code(name))
    for name in ("alpha", "beta"):
        (apps_dir / name / "app.toml").write_text('route = "/api/shared"\n')
    return apps_dir


def test_discovery_still_raises_by_default(apps_sharing_a_route):
    with pytest.raises(RuntimeError, match="Route conflict"):
        discover_apps(PlatformConfig(apps_dir=apps_sharing_a_route))


def test_record_keeps_every_app_and_the_conflicts(apps_sharing_a_route):
    config = discover_apps(
        PlatformConfig(apps_dir=apps_sharing_a_route), on_conflict="record"
    )
    assert [a.name for a in config.apps] == ["alpha", "beta", "gamma"]
    (conflict,) = config.check_conflicts()
    assert "'alpha'" in conflict and "'beta'" in conflict


def test_an_unknown_policy_is_refused(apps_sharing_a_route):
    with pytest.raises(ValueError, match="on_conflict"):
        discover_apps(PlatformConfig(apps_dir=apps_sharing_a_route), on_conflict="x")


def test_doctor_json_fails_a_conflicts_check_naming_both_apps(apps_sharing_a_route):
    result = _run_cli(apps_sharing_a_route, "doctor", "--json", "--skip-env-checks")

    assert result.returncode == 1, result.stderr
    report = json.loads(result.stdout)
    assert report["ok"] is False
    failures = [c for c in report["checks"] if c["status"] == "fail"]
    assert [c["name"] for c in failures] == ["config:conflicts"]
    detail = failures[0]["detail"]
    assert "/api/shared" in detail and "'alpha'" in detail and "'beta'" in detail
    assert len(failures[0]["extra"]["conflicts"]) == 1


def test_check_lists_the_conflict_and_exits_1(apps_sharing_a_route):
    result = _run_cli(apps_sharing_a_route, "check")

    assert result.returncode == 1
    assert "Traceback" not in result.stderr
    assert "Route conflict: '/api/shared'" in result.stdout


def test_check_json_lists_it_too(apps_sharing_a_route):
    result = _run_cli(apps_sharing_a_route, "check", "--json")

    assert result.returncode == 1
    errors = json.loads(result.stdout)["errors"]
    assert any(e.startswith("Route conflict") for e in errors)


def test_show_config_prints_the_conflict(apps_sharing_a_route):
    result = _run_cli(apps_sharing_a_route, "show-config")

    assert result.returncode == 0, result.stderr
    assert "Route conflict" in result.stdout


def test_listing_verbs_name_the_conflict_on_stderr(apps_sharing_a_route):
    for verb in ("list-apps", "app-meta"):
        result = _run_cli(apps_sharing_a_route, verb)
        assert result.returncode == 0, (verb, result.stderr)
        assert "warning: Route conflict" in result.stderr, verb


def test_a_name_conflict_across_two_dirs_is_reported(tmp_path):
    for group in ("one", "two"):
        d = tmp_path / group / "same"
        d.mkdir(parents=True)
        (d / "server.py").write_text(_make_app_code("same"))
        (d / "app.toml").write_text(f'route = "/api/{group}"\n')
    config = discover_apps(
        PlatformConfig(apps_dirs=[tmp_path / "one", tmp_path / "two"]),
        on_conflict="record",
    )
    (conflict,) = config.check_conflicts()
    assert conflict.startswith("Name conflict: 'same'")
    with pytest.raises(RuntimeError, match="Name conflict"):
        discover_apps(PlatformConfig(apps_dirs=[tmp_path / "one", tmp_path / "two"]))
