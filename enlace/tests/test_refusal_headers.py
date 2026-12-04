"""A request the auth gate refuses still says which deploy refused it (#120)."""

import json

from fastapi import FastAPI
from starlette.testclient import TestClient

from enlace.base import PlatformConfig
from enlace.compose import build_backend
from enlace.discover import discover_apps


def _gate(parent: FastAPI, config) -> None:
    class Gate:
        def __init__(self, app):
            self.app = app

        async def __call__(self, scope, receive, send):
            if scope["type"] == "http" and scope["path"].startswith("/api/foo"):
                await send(
                    {"type": "http.response.start", "status": 401, "headers": []}
                )
                await send({"type": "http.response.body", "body": b"no"})
                return
            await self.app(scope, receive, send)

    parent.add_middleware(Gate)


def test_a_refused_request_carries_the_deploy_headers(single_app_dir, tmp_path):
    manifests = tmp_path / "manifests"
    manifests.mkdir()
    (manifests / "foo.json").write_text(
        json.dumps(
            {
                "app": "foo",
                "app_source": {"sha": "abc123"},
                "deployed_at": "2026-12-04T00:00:00Z",
            }
        )
    )
    config = discover_apps(
        PlatformConfig(apps_dir=single_app_dir, manifest_dir=manifests)
    )
    client = TestClient(build_backend(config, plugins=[_gate]))
    r = client.get("/api/foo/anything")
    assert r.status_code == 401
    assert r.headers["x-deploy-app"] == "foo"
    assert r.headers["x-deploy-sha"] == "abc123"


def test_a_broken_app_behind_the_gate_is_named_by_meta(tmp_apps_dir, tmp_path):
    """/_meta lists an app that failed to load, by name and stage, no message or traceback."""
    from enlace.tests.conftest import BROKEN_MODULE

    for name, code in [
        ("ok", "from fastapi import FastAPI\napp = FastAPI()\n"),
        ("bad", BROKEN_MODULE),
    ]:
        d = tmp_apps_dir / name
        d.mkdir()
        (d / "server.py").write_text(code)
        (d / "app.toml").write_text('access = "protected:user"\n')
    config = discover_apps(
        PlatformConfig(apps_dir=tmp_apps_dir), on_import_error="record"
    )
    client = TestClient(build_backend(config, plugins=[_gate_all]))
    assert (
        client.get("/api/bad/x").status_code == 401
    )  # gated: reads as a plain refusal
    degraded = client.get("/_meta").json()["degraded_apps"]
    assert set(degraded) == {"bad"}
    assert set(degraded["bad"]) == {"exception_type", "stage"}


def _gate_all(parent: FastAPI, config) -> None:
    class Gate:
        def __init__(self, app):
            self.app = app

        async def __call__(self, scope, receive, send):
            if scope["type"] == "http" and scope["path"].startswith(
                ("/api/ok", "/api/bad")
            ):
                await send(
                    {"type": "http.response.start", "status": 401, "headers": []}
                )
                await send({"type": "http.response.body", "body": b"no"})
                return
            await self.app(scope, receive, send)

    parent.add_middleware(Gate)
