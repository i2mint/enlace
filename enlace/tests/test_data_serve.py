"""app.toml [data]: a data-root subfolder served read-only (#148)."""

from __future__ import annotations

import json

import pytest
from fastapi import FastAPI
from pydantic import ValidationError
from starlette.testclient import TestClient

from enlace.base import PlatformConfig
from enlace.compose import build_backend
from enlace.data_serve import AppDataConfig, data_root, served_folders
from enlace.discover import discover_apps


def _gate_on(prefix):
    """A plugin whose gate refuses (401) every request under *prefix*."""

    def plugin(parent: FastAPI, config) -> None:
        class Gate:
            def __init__(self, app):
                self.app = app

            async def __call__(self, scope, receive, send):
                if scope["type"] == "http" and scope["path"].startswith(prefix):
                    await send(
                        {"type": "http.response.start", "status": 401, "headers": []}
                    )
                    await send({"type": "http.response.body", "body": b"no"})
                    return
                await self.app(scope, receive, send)

        parent.add_middleware(Gate)

    return plugin


@pytest.fixture
def world(tmp_path, monkeypatch):
    """App 'demo', data root $XDG_DATA_HOME/demo, folders spaces/ and private/."""
    share = tmp_path / "share"
    root = share / "demo"
    (root / "spaces" / "sub").mkdir(parents=True)
    (root / "spaces" / "index.json").write_text('{"a": 1}')
    (root / "spaces" / "pic.png").write_bytes(b"\x89PNG" + bytes(range(60)))
    (root / "spaces" / "sub" / "deep.txt").write_text("deep")
    (root / "spaces" / ".hidden").write_text("HIDDEN")
    (root / "spaces" / ".git").mkdir()
    (root / "spaces" / ".git" / "config").write_text("HIDDEN")
    (root / "private").mkdir()
    (root / "private" / "secret.txt").write_text("PRIVATE-NOT-SERVED")
    (tmp_path / "outside.txt").write_text("OUTSIDE")
    (root / "spaces" / "escape").symlink_to(tmp_path / "outside.txt")
    (root / "spaces" / "inside").symlink_to(root / "spaces" / "index.json")
    monkeypatch.setenv("XDG_DATA_HOME", str(share))
    apps = tmp_path / "apps"
    (apps / "demo" / "frontend").mkdir(parents=True)
    (apps / "demo" / "frontend" / "index.html").write_text("<html>SPA</html>")
    return tmp_path, apps


def _client(apps, toml, *, plugins=None):
    (apps / "demo" / "app.toml").write_text(toml)
    config = discover_apps(PlatformConfig(apps_dir=apps))
    return TestClient(build_backend(config, plugins=plugins or [])), config


def test_a_served_file_has_its_type_private_caching_and_range(world):
    _, apps = world
    c, _ = _client(apps, '[data]\nserve = ["spaces"]\n')
    r = c.get("/api/demo/spaces/index.json")
    assert r.status_code == 200 and r.json() == {"a": 1}
    assert r.headers["content-type"].startswith("application/json")
    assert r.headers["cache-control"].startswith("private")
    png = c.get("/api/demo/spaces/pic.png")
    assert png.headers["content-type"] == "image/png"
    part = c.get("/api/demo/spaces/pic.png", headers={"Range": "bytes=0-3"})
    assert part.status_code == 206 and part.content == b"\x89PNG"
    assert c.get("/api/demo/spaces/sub/deep.txt").text == "deep"
    assert c.head("/api/demo/spaces/index.json").status_code == 200


@pytest.mark.parametrize(
    "path",
    [
        "/api/demo/spaces/../private/secret.txt",
        "/api/demo/spaces/%2e%2e/private/secret.txt",
        "/api/demo/spaces/..%2fprivate/secret.txt",
        "/api/demo/spaces/sub/../../private/secret.txt",
        "/api/demo/spaces/%2e%2e%2f%2e%2e%2foutside.txt",
    ],
)
def test_traversal_is_refused(world, path):
    _, apps = world
    c, _ = _client(apps, '[data]\nserve = ["spaces"]\n')
    r = c.get(path)
    assert "PRIVATE-NOT-SERVED" not in r.text and "OUTSIDE" not in r.text
    assert r.status_code in (301, 307, 400, 404)


@pytest.mark.parametrize(
    "path",
    [
        "/api/demo/spaces/.hidden",
        "/api/demo/spaces/.git/config",
        "/api/demo/spaces/%2ehidden",
    ],
)
def test_hidden_files_and_folders_are_refused(world, path):
    _, apps = world
    c, _ = _client(apps, '[data]\nserve = ["spaces"]\n')
    r = c.get(path)
    assert r.status_code == 404 and "HIDDEN" not in r.text


def test_a_symlink_out_of_the_folder_is_refused_but_one_inside_is_served(world):
    _, apps = world
    c, _ = _client(apps, '[data]\nserve = ["spaces"]\n')
    assert c.get("/api/demo/spaces/escape").status_code == 404
    assert c.get("/api/demo/spaces/inside").json() == {"a": 1}


def test_only_the_declared_folders_are_served(world):
    _, apps = world
    c, _ = _client(apps, '[data]\nserve = ["spaces"]\n')
    assert c.get("/api/demo/private/secret.txt").status_code == 404


def test_it_is_read_only(world):
    _, apps = world
    c, _ = _client(apps, '[data]\nserve = ["spaces"]\n')
    for method in ("post", "put", "delete", "patch"):
        assert getattr(c, method)("/api/demo/spaces/index.json").status_code == 405


def test_a_gated_app_answers_401_without_a_session(world):
    _, apps = world
    c, _ = _client(
        apps, '[data]\nserve = ["spaces"]\n', plugins=[_gate_on("/api/demo")]
    )
    assert c.get("/api/demo/spaces/index.json").status_code == 401
    assert c.get("/api/demo/spaces/").status_code == 401


def test_a_directory_is_not_listed_unless_asked(world):
    _, apps = world
    c, _ = _client(apps, '[data]\nserve = ["spaces"]\n')
    assert c.get("/api/demo/spaces/sub/").status_code == 404
    assert c.get("/api/demo/spaces/").status_code == 404


def test_the_listing_names_files_and_folders_but_never_hidden_or_escaping_ones(world):
    _, apps = world
    c, _ = _client(apps, '[data]\nserve = ["spaces"]\nlisting = true\n')
    r = c.get("/api/demo/spaces/")
    assert r.status_code == 200 and r.headers["cache-control"].startswith("private")
    names = {e["name"]: e for e in r.json()["entries"]}
    assert set(names) == {"index.json", "inside", "pic.png", "sub"}
    assert names["sub"] == {"name": "sub", "type": "dir"}
    assert names["index.json"]["type"] == "file" and names["index.json"]["size"] == 8
    assert [e["name"] for e in c.get("/api/demo/spaces/sub/").json()["entries"]] == [
        "deep.txt"
    ]
    assert c.get("/api/demo/spaces/index.json").json() == {"a": 1}  # files still served


def test_a_missing_folder_or_file_is_a_404_not_a_crash(world):
    _, apps = world
    c, _ = _client(apps, '[data]\nserve = ["spaces", "gone"]\n')
    assert c.get("/api/demo/gone/x").status_code == 404
    assert c.get("/api/demo/spaces/nope").status_code == 404


def test_the_root_can_be_a_name_or_an_expanded_path(world, tmp_path, monkeypatch):
    _, apps = world
    other = tmp_path / "elsewhere"
    (other / "spaces").mkdir(parents=True)
    (other / "spaces" / "x.txt").write_text("from elsewhere")
    monkeypatch.setenv("DEMO_ROOT", str(other))
    c, config = _client(apps, '[data]\nroot = "${DEMO_ROOT}"\nserve = ["spaces"]\n')
    assert c.get("/api/demo/spaces/x.txt").text == "from elsewhere"
    app = config.apps[0]
    assert data_root(app) == other
    assert served_folders(app) == {"spaces": other / "spaces"}
    assert (
        data_root(
            app.model_copy(update={"data": AppDataConfig()}),
            environ={"XDG_DATA_HOME": "/xdg"},
        ).as_posix()
        == "/xdg/demo"
    )


@pytest.mark.parametrize(
    "table",
    [
        'serve = ["../x"]',
        'serve = [".hidden"]',
        'serve = ["a/../b"]',
        'serve = ["/abs"]',
        'serve = ["a", "a"]',
        'root = "relative/dir"',
        'root = "../x"',
        'serv = ["spaces"]',  # a typo fails discovery
    ],
)
def test_a_bad_data_table_fails_discovery(world, table):
    _, apps = world
    (apps / "demo" / "app.toml").write_text(f"[data]\n{table}\n")
    with pytest.raises((ValidationError, ValueError)):
        discover_apps(PlatformConfig(apps_dir=apps))


def test_an_app_without_a_data_table_serves_nothing(world):
    _, apps = world
    c, config = _client(apps, 'display_name = "Demo"\n')
    assert (
        config.apps[0].data == AppDataConfig() and served_folders(config.apps[0]) == {}
    )
    assert c.get("/api/demo/spaces/index.json").status_code != 200


def test_the_schema_lists_the_key():
    props = json.dumps(AppDataConfig.model_json_schema())
    assert "serve" in props and "listing" in props and "root" in props


def test_a_visible_link_to_a_hidden_entry_is_not_served_or_listed(world):
    tmp, apps = world
    root = tmp / "share" / "demo" / "spaces"
    (root / "envlink").symlink_to(root / ".hidden")
    (root / "gitdir").symlink_to(root / ".git")
    c, _ = _client(apps, '[data]\nserve = ["spaces"]\nlisting = true\n')
    assert c.get("/api/demo/spaces/envlink").status_code == 404
    assert c.get("/api/demo/spaces/gitdir/config").status_code == 404
    names = {e["name"] for e in c.get("/api/demo/spaces/").json()["entries"]}
    assert "envlink" not in names and "gitdir" not in names


def test_the_listing_is_capped_and_always_revalidated(world, monkeypatch):
    tmp, apps = world
    monkeypatch.setattr("enlace.data_serve.MAX_LISTING", 2)
    c, _ = _client(apps, '[data]\nserve = ["spaces"]\nlisting = true\n')
    r = c.get("/api/demo/spaces/")
    assert len(r.json()["entries"]) == 2 and r.json()["truncated"] is True
    assert r.headers["cache-control"] == "private, no-cache"


@pytest.mark.parametrize("root", ["/", "/etc", "${DEMO_UNSET_VAR}/x"])
def test_an_unsafe_root_serves_nothing_and_does_not_stop_the_platform(
    world, root, caplog
):
    _, apps = world
    c, config = _client(apps, f'[data]\nroot = "{root}"\nserve = ["spaces"]\n')
    assert c.get("/api/demo/spaces/index.json").status_code == 404
    with pytest.raises(ValueError):
        served_folders(config.apps[0])
