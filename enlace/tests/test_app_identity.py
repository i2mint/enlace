"""Tests for enlace.app_identity: the per-app head/icon checklist."""

from enlace.app_identity import identity_gaps
from enlace.base import PlatformConfig
from enlace.doctor import WARN, run_doctor
from enlace.tests.test_app_icons import _app, _png

_FULL_HEAD = (
    '<meta name="description" content="d">'
    '<meta name="theme-color" content="#fff">'
    '<meta property="og:image" content="og.png">'
    '<link rel="apple-touch-icon" href="icon.png">'
)


def _full_app(tmp_path, *, px=512):
    app = _app(tmp_path, head=_FULL_HEAD)
    (app.frontend_dir / "icon.png").write_bytes(_png((px, px)))
    return _app_rediscover(tmp_path)


def _app_rediscover(tmp_path):
    from enlace.discover import ConventionDiscoverer

    return ConventionDiscoverer().discover_app_dir(tmp_path / "apps" / "demo")


def test_complete_app_has_no_gaps(tmp_path):
    app = _full_app(tmp_path)
    assert identity_gaps(PlatformConfig(apps=[app])) == {}


def test_bare_app_lists_every_gap(tmp_path):
    app = _app(tmp_path)
    gaps = identity_gaps(PlatformConfig(apps=[app]))["demo"]
    assert {"description", "theme-color", "og-image", "icon-png"} <= set(gaps)


def test_unlisted_app_is_checked_too(tmp_path):
    """Off the launcher, but still in tabs, on home screens and in shared links."""
    app = _app(tmp_path).model_copy(update={"listed": False})
    assert "icon-png" in identity_gaps(PlatformConfig(apps=[app]))["demo"]


def test_small_png_source_misses_512(tmp_path):
    app = _full_app(tmp_path, px=180)
    assert identity_gaps(PlatformConfig(apps=[app])) == {"demo": ["icon-512"]}


def test_doctor_warns_but_stays_green(tmp_path):
    report = run_doctor(PlatformConfig(apps=[_app(tmp_path)]))
    check = next(c for c in report.checks if c.name == "identity:demo")
    assert check.status == WARN and "og-image" in check.extra["missing"]
    assert report.ok


def test_doctor_aggregate_check_passes_when_complete(tmp_path):
    report = run_doctor(PlatformConfig(apps=[_full_app(tmp_path)]))
    assert next(c for c in report.checks if c.name == "identity").status == "pass"


def test_package_page_app_is_judged_on_its_shell_not_crashed(tmp_path, monkeypatch):
    """An app whose page ships in a package has no frontend_dir: the checklist reads the
    shell the package builds instead of raising on ``Path(None)``."""
    from enlace.package_page import PackagePageConfig

    pkg = tmp_path / "libs" / "identity_shell_pkg"
    (pkg / "ui").mkdir(parents=True)
    (pkg / "__init__.py").write_text(
        "def page_shell(*, api, base, title):\n"
        "    return ('<!doctype html><html><head><title>' + title + '</title>'\n"
        '            \'<meta name="theme-color" content="#fff">\'\n'
        "            '</head><body></body></html>')\n"
    )
    monkeypatch.syspath_prepend(str(tmp_path / "libs"))
    app = _app(tmp_path)
    app.frontend_dir = None
    app.page_from_package = PackagePageConfig(
        package="identity_shell_pkg", assets="ui", shell="identity_shell_pkg:page_shell"
    )
    gaps = identity_gaps(PlatformConfig(apps=[app]))["demo"]
    assert "title" not in gaps and "theme-color" not in gaps
    assert "og-image" in gaps


def test_an_svg_favicon_beside_a_512_png_leaves_no_gap(tmp_path):
    """#119: the vector favicon must not displace the page's 512px PNG."""
    head = '<link rel="icon" href="icon.svg" type="image/svg+xml" />' + _FULL_HEAD
    app = _app(tmp_path, head=head)
    (app.frontend_dir / "icon.svg").write_text("<svg/>")
    (app.frontend_dir / "icon.png").write_bytes(_png((512, 512)))
    app = _app_rediscover(tmp_path)
    assert app.icon == "frontend/icon.png"
    assert identity_gaps(PlatformConfig(apps=[app])) == {}


def test_an_svg_still_beats_a_small_png(tmp_path):
    """No raster can make every rendition: the SVG scales for the launcher."""
    head = '<link rel="icon" href="icon.svg">' + _FULL_HEAD
    app = _app(tmp_path, head=head)
    (app.frontend_dir / "icon.svg").write_text("<svg/>")
    (app.frontend_dir / "icon.png").write_bytes(_png((180, 180)))
    assert _app_rediscover(tmp_path).icon == "frontend/icon.svg"
