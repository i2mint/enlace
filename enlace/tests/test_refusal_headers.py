"""A refused request says which deploy refused it, never which app is behind the gate.

#120 asked that a gate refusal carry deploy identity; it carries the platform's.
The app's own name, commit and deploy time go only on responses that passed the
gate, so an anonymous request cannot learn what a gated path serves.
"""

import json

from fastapi import FastAPI
from starlette.testclient import TestClient

from enlace.base import PlatformConfig
from enlace.compose import build_backend
from enlace.discover import discover_apps


def _gate_on(prefix):
    """A plugin whose gate refuses (401) every request under *prefix* (str or tuple)."""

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


def _write_manifests(tmp_path):
    manifests = tmp_path / "manifests"
    manifests.mkdir()
    for name, sha, when in [
        ("foo", "appsha1", "2026-12-04T00:00:00Z"),
        ("_platform", "platsha9", "2026-12-01T00:00:00Z"),
    ]:
        (manifests / f"{name}.json").write_text(
            json.dumps({"app": name, "app_source": {"sha": sha}, "deployed_at": when})
        )
    return manifests


def _client(apps_dir, tmp_path, plugins):
    config = discover_apps(
        PlatformConfig(apps_dir=apps_dir, manifest_dir=_write_manifests(tmp_path))
    )
    return TestClient(build_backend(config, plugins=plugins))


def test_a_refused_request_names_the_platform_not_the_app(single_app_dir, tmp_path):
    r = _client(single_app_dir, tmp_path, [_gate_on("/api/foo")]).get(
        "/api/foo/anything"
    )
    assert r.status_code == 401
    assert r.headers["x-deploy-app"] == "_platform"
    assert r.headers["x-deploy-sha"] == "platsha9"
    assert r.headers["x-deploy-time"] == "2026-12-01T00:00:00Z"
    assert "appsha1" not in str(r.headers) and "foo" not in str(r.headers)


def test_a_request_that_passed_the_gate_names_the_app(single_app_dir, tmp_path):
    client = _client(single_app_dir, tmp_path, [_gate_on("/api/elsewhere")])
    r = client.get("/api/foo/hello")
    assert r.status_code == 200
    assert r.headers["x-deploy-app"] == "foo"
    assert r.headers["x-deploy-sha"] == "appsha1"
    # One identity per response: the outer (platform) layer adds nothing more.
    assert r.headers.get_list("x-deploy-app") == ["foo"]
    assert r.headers.get_list("x-deploy-time") == ["2026-12-04T00:00:00Z"]


def test_without_plugins_every_app_response_names_its_app(single_app_dir, tmp_path):
    r = _client(single_app_dir, tmp_path, []).get("/api/foo/hello")
    assert r.headers.get_list("x-deploy-app") == ["foo"]
    assert r.headers.get_list("x-deploy-sha") == ["appsha1"]


def test_a_broken_app_behind_the_gate_is_named_by_meta(tmp_apps_dir, tmp_path):
    """/_meta names an app that failed to load: its stage and exception type only."""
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
    client = TestClient(
        build_backend(config, plugins=[_gate_on(("/api/ok", "/api/bad"))])
    )
    assert (
        client.get("/api/bad/x").status_code == 401
    )  # gated: reads as a plain refusal
    degraded = client.get("/_meta").json()["degraded_apps"]
    assert set(degraded) == {"bad"}
    assert set(degraded["bad"]) == {"exception_type", "stage"}


def test_a_refused_html_page_carries_no_app_meta_tags(single_app_dir, tmp_path):
    def html_gate(parent: FastAPI, config) -> None:
        class Gate:
            def __init__(self, app):
                self.app = app

            async def __call__(self, scope, receive, send):
                if scope["type"] == "http" and scope["path"].startswith("/foo"):
                    body = b"<html><head></head><body>sign in</body></html>"
                    headers = [(b"content-type", b"text/html; charset=utf-8")]
                    await send(
                        {
                            "type": "http.response.start",
                            "status": 401,
                            "headers": headers,
                        }
                    )
                    await send({"type": "http.response.body", "body": body})
                    return
                await self.app(scope, receive, send)

        parent.add_middleware(Gate)

    r = _client(single_app_dir, tmp_path, [html_gate]).get("/foo/")
    assert r.status_code == 401
    assert "appsha1" not in r.text


def test_an_unrelated_x_deploy_header_does_not_suppress_the_identity():
    from enlace.manifest import DeployHeadersMiddleware, DeployManifest

    async def app(scope, receive, send):
        headers = [(b"x-deploy-env", b"prod")]
        await send({"type": "http.response.start", "status": 200, "headers": headers})
        await send({"type": "http.response.body", "body": b""})

    mw = DeployHeadersMiddleware(
        app, manifests_by_prefix={}, platform_manifest=DeployManifest(app="p")
    )
    r = TestClient(mw).get("/")
    assert r.headers["x-deploy-env"] == "prod"
    assert r.headers["x-deploy-app"] == "p"
