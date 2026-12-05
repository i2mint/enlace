"""A source dir named like an importable module is flagged (#118).

enlace imports an app as ``<source dir>.<app dir>.server``; the source dir is the
top-level package, so its name must be free.
"""

import json
import sys

import pytest

from enlace import discover_apps
from enlace.base import PlatformConfig
from enlace.diagnose import shadowed_module
from enlace.doctor import run_doctor
from enlace.tests.conftest import _make_app_code


def _app(parent, name, *, init=False):
    d = parent / name
    d.mkdir(parents=True)
    (d / "server.py").write_text(_make_app_code(name))
    if init:
        (d / "__init__.py").write_text("")
    return d


def test_a_stdlib_or_installed_name_is_found(tmp_path):
    assert shadowed_module(tmp_path / "json").endswith("__init__.py")
    assert shadowed_module(tmp_path / "pytest") is not None  # an installed package
    assert shadowed_module(tmp_path / "sys") == "built-in"


def test_a_free_name_and_a_non_identifier_are_fine(tmp_path):
    assert shadowed_module(tmp_path / "a_name_nobody_uses_xyz") is None
    assert shadowed_module(tmp_path / "my-apps") is None


def test_the_directory_itself_is_never_the_shadow(tmp_path):
    """With an __init__.py and its parent on the path, the dir finds itself."""
    d = tmp_path / "selfie_xyz"
    d.mkdir()
    (d / "__init__.py").write_text("")
    assert shadowed_module(d, search_path=[str(tmp_path)]) is None


@pytest.fixture
def installed_twin(tmp_path, monkeypatch):
    """A regular package ``twin_xyz`` on sys.path, as if pip-installed."""
    site = tmp_path / "site"
    (site / "twin_xyz").mkdir(parents=True)
    (site / "twin_xyz" / "__init__.py").write_text("")
    monkeypatch.syspath_prepend(str(site))
    for mod in [m for m in sys.modules if m.split(".")[0] == "twin_xyz"]:
        monkeypatch.delitem(sys.modules, mod)
    return site


def test_an_app_in_a_dir_named_like_a_package_cannot_load(installed_twin, tmp_path):
    """The real failure, and the doctor's warning for it."""
    checkout = tmp_path / "work" / "twin_xyz"  # a checkout named after its package
    studio = _app(checkout, "studio")
    config = discover_apps(PlatformConfig(app_dirs=[studio]), on_import_error="record")
    (app,) = config.apps
    assert app.import_error is not None  # twin_xyz.studio: not found

    checks = [c for c in run_doctor(config).checks if c.name.startswith("import_root")]
    assert [(c.name, c.status) for c in checks] == [("import_root:twin_xyz", "warn")]
    assert checks[0].extra["apps"] == ["studio"]
    assert checks[0].extra["module_origin"].startswith(str(installed_twin))
    assert "Rename that directory" in checks[0].detail


def test_an_app_dir_named_like_a_package_is_fine(installed_twin, tmp_path):
    """It is imported as apps.twin_xyz.server: nothing to warn about."""
    apps = tmp_path / "apps"
    _app(apps, "twin_xyz")
    config = discover_apps(PlatformConfig(apps_dir=apps), on_import_error="record")
    assert config.apps[0].import_error is None
    assert not [c for c in run_doctor(config).checks if c.name.startswith("import_r")]


def test_check_lists_the_warning(installed_twin, tmp_path, capsys):
    from enlace.__main__ import check

    studio = _app(tmp_path / "work" / "twin_xyz", "studio")
    with pytest.raises(SystemExit):  # the app also fails to import: an error
        check(json=True, app_dirs=str(studio))
    out = json.loads(capsys.readouterr().out)
    assert any(w.startswith("twin_xyz: the directory") for w in out["warnings"])
