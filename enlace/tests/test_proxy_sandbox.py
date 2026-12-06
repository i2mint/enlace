"""``sandbox_html``: proxied documents get an opaque origin (enlace#61 item 2); opt-in."""

from __future__ import annotations

import httpx
import pytest
from starlette.testclient import TestClient

from enlace.base import AppConfig
from enlace.proxy import SANDBOX_CSP, make_proxy_app
from enlace.strategies import ExternalStrategy, ProcessStrategy


def _client(content_type, *, headers=None, **kw):
    def handler(request: httpx.Request) -> httpx.Response:
        h = dict(headers or {})
        if content_type is not None:
            h["content-type"] = content_type
        return httpx.Response(200, content=b"<script>1</script>", headers=h)

    proxy = make_proxy_app(upstream="http://127.0.0.1:9100", **kw)

    async def _get_client():
        return httpx.AsyncClient(transport=httpx.MockTransport(handler))

    proxy._get_client = _get_client
    return TestClient(proxy)


@pytest.mark.parametrize(
    "content_type",
    [
        "text/html",
        "text/HTML; charset=utf-8",
        "application/xhtml+xml",
        "image/svg+xml",
        None,
    ],
)
def test_a_document_is_sandboxed(content_type):
    r = _client(content_type, sandbox_html=True).get("/")
    assert r.headers["content-security-policy"] == SANDBOX_CSP


@pytest.mark.parametrize(
    "content_type", ["application/json", "text/css", "image/png", "text/plain"]
)
def test_other_responses_are_left_alone(content_type):
    r = _client(content_type, sandbox_html=True).get("/")
    assert "content-security-policy" not in r.headers


def test_off_by_default():
    assert "content-security-policy" not in _client("text/html").get("/").headers


def test_the_upstreams_own_policy_still_applies_beside_the_sandbox():
    r = _client(
        "text/html",
        headers={"content-security-policy": "default-src 'self'"},
        sandbox_html=True,
    ).get("/")
    assert r.headers.get_list("content-security-policy") == [
        "default-src 'self'",
        SANDBOX_CSP,
    ]


def test_the_sandbox_has_no_same_origin_token():
    # an `allow-same-origin` would give the page back its real origin and its cookies
    assert "allow-same-origin" not in SANDBOX_CSP and SANDBOX_CSP.startswith("sandbox")


def test_process_and_external_apps_carry_the_setting_from_app_toml():
    process = AppConfig(
        name="p",
        route_prefix="/api/p",
        app_type="asgi_app",
        mode="process",
        command=["x"],
        port=9100,
        sandbox_html=True,
    )
    external = AppConfig(
        name="e",
        route_prefix="/api/e",
        app_type="asgi_app",
        mode="external",
        upstream_url="http://127.0.0.1:9",
        sandbox_html=True,
    )
    plain = AppConfig(
        name="q",
        route_prefix="/api/q",
        app_type="asgi_app",
        mode="external",
        upstream_url="http://127.0.0.1:9",
    )
    assert ProcessStrategy().make_asgi(process, None)._sandbox_html is True
    assert ExternalStrategy().make_asgi(external, None)._sandbox_html is True
    assert ExternalStrategy().make_asgi(plain, None)._sandbox_html is False
    assert "sandbox_html" in ProcessStrategy.toml_field_map
    assert "sandbox_html" in ExternalStrategy.toml_field_map
