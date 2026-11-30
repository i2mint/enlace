"""app.toml [data_mounts]: read-only data directories under an app's route (#123)."""

from __future__ import annotations

import pytest
from starlette.testclient import TestClient

from enlace.base import PlatformConfig
from enlace.compose import build_backend
from enlace.data_mounts import expand_directory, validate_data_mounts
from enlace.discover import discover_apps


@pytest.fixture
def site(tmp_path, monkeypatch):
    data = tmp_path / "models"
    data.mkdir()
    (data / "m.onnx").write_bytes(bytes(range(256)) * 4)
    (data / "sub").mkdir()
    (data / "secret_outside").write_text("x")
    (tmp_path / "outside.txt").write_text("OUTSIDE")
    monkeypatch.setenv("DEMO_SAMPLES", str(tmp_path / "samples"))
    app = tmp_path / "apps" / "demo"
    (app / "frontend").mkdir(parents=True)
    (app / "frontend" / "index.html").write_text("<html>SPA</html>")
    (app / "app.toml").write_text(
        f'[data_mounts]\nmodels = "{data}"\n'
        'samples = "${DEMO_SAMPLES}"\n'
        'gone = "${NOPE_UNSET:-/nonexistent-dir-123}"\n'
    )
    cfg = discover_apps(PlatformConfig(apps_dir=tmp_path / "apps"))
    return TestClient(build_backend(cfg)), tmp_path


def test_served_under_route_with_headers(site):
    c, _ = site
    r = c.get("/demo/models/m.onnx")
    assert r.status_code == 200 and len(r.content) == 1024
    assert r.headers["cache-control"].startswith("private")
    assert r.headers["accept-ranges"] == "bytes"


def test_range(site):
    c, _ = site
    r = c.get("/demo/models/m.onnx", headers={"Range": "bytes=2-5"})
    assert r.status_code == 206 and r.content == bytes([2, 3, 4, 5])


@pytest.mark.parametrize(
    "path",
    [
        "/demo/models/../outside.txt",
        "/demo/models/%2e%2e/outside.txt",
        "/demo/models/..%2foutside.txt",
    ],
)
def test_traversal_refused(site, path):
    c, _ = site
    r = c.get(path)
    assert "OUTSIDE" not in r.text


def test_symlink_out_is_refused(site):
    c, tmp = site
    (tmp / "models" / "link").symlink_to(tmp / "outside.txt")
    assert c.get("/demo/models/link").status_code == 404


def test_missing_file_dir_listing_and_missing_root_are_404_not_spa(site):
    c, _ = site
    for p in (
        "/demo/models/nope.onnx",
        "/demo/models/sub",
        "/demo/models/",
        "/demo/gone/x",
        "/demo/samples/x",
    ):
        r = c.get(p)
        assert r.status_code == 404 and "SPA" not in r.text, p
    assert "SPA" in c.get("/demo/other").text  # the SPA fallback still works


def test_read_only(site):
    c, _ = site
    assert c.post("/demo/models/m.onnx").status_code in (404, 405)
    assert c.put("/demo/models/m.onnx", content=b"x").status_code in (404, 405)


def test_expand_and_validate(tmp_path):
    assert expand_directory("rel", base=tmp_path) == tmp_path / "rel"
    assert expand_directory("${A:-/d}", environ={"A": ""}).as_posix() == "/d"
    for bad in ({"../x": "/d"}, {"a//b": "/d"}, {"": "/d"}, {"x": ""}, {"/x": "/d"}):
        with pytest.raises(ValueError):
            validate_data_mounts(bad)
