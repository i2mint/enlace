"""``sandbox_html``: proxied documents get an opaque origin (enlace#61), opt-in."""

from __future__ import annotations

import httpx
import pytest
from starlette.testclient import TestClient

from enlace.base import AppConfig
from enlace.proxy import SANDBOX_CSP, make_proxy_app
from enlace.strategies import ExternalStrategy, ProcessStrategy


def _client(content_type, *, headers=None, status=200, **kw):
    """A proxy over a fake upstream; ``content_type`` may be one value, a list of values
    (one header each) or ``None`` (no header)."""

    def handler(request: httpx.Request) -> httpx.Response:
        raw = list((headers or {}).items())
        values = (
            []
            if content_type is None
            else ([content_type] if isinstance(content_type, str) else content_type)
        )
        raw += [("content-type", v) for v in values]
        return httpx.Response(status, content=b"<script>1</script>", headers=raw)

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
        "text/xml",
        "application/xml",
        "application/rss+xml",
        "multipart/x-mixed-replace; boundary=x",
        "text/html x",  # malformed: a browser may sniff it as html
        "unknown/unknown",
        "text/plain",
        "",
        None,
        ["application/json", "text/html"],  # a browser may use the last one
        ["text/html", "application/json"],
    ],
)
def test_anything_that_may_render_as_a_page_is_sandboxed(content_type):
    r = _client(content_type, sandbox_html=True).get("/")
    assert r.headers["content-security-policy"] == SANDBOX_CSP
    assert r.headers["x-content-type-options"] == "nosniff"


@pytest.mark.parametrize(
    "content_type",
    [
        "application/json",
        "application/json; charset=utf-8",
        "text/css",
        "text/javascript",
        "application/javascript",
        "image/png",
        "image/JPEG",
        "font/woff2",
        "audio/mpeg",
        "video/mp4",
        "application/octet-stream",
        "text/event-stream",
        ["application/json", "application/json"],
    ],
)
def test_known_non_documents_are_left_alone(content_type):
    r = _client(content_type, sandbox_html=True).get("/")
    assert "content-security-policy" not in r.headers
    assert "x-content-type-options" not in r.headers


@pytest.mark.parametrize("status", [204, 304, 404, 500])
def test_every_status_of_a_document_is_sandboxed(status):
    r = _client("text/html", status=status, sandbox_html=True).get("/")
    assert r.headers["content-security-policy"] == SANDBOX_CSP


def test_the_upstreams_own_nosniff_is_not_duplicated():
    r = _client(
        "text/html", headers={"x-content-type-options": "nosniff"}, sandbox_html=True
    ).get("/")
    assert r.headers.get_list("x-content-type-options") == ["nosniff"]


def test_the_sandbox_cannot_be_dropped_by_the_drop_list():
    r = _client(
        "text/html",
        sandbox_html=True,
        drop_response_headers=["Content-Security-Policy"],
    ).get("/")
    assert r.headers["content-security-policy"] == SANDBOX_CSP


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
    # an `allow-same-origin` would give the page back its real origin and its cookies;
    # `allow-popups-to-escape-sandbox` would give a pop-up a free origin
    tokens = SANDBOX_CSP.split()
    assert tokens[0] == "sandbox"
    assert not {"allow-same-origin", "allow-popups-to-escape-sandbox"} & set(tokens)


@pytest.mark.parametrize("mode", ["asgi", "static"])
def test_sandbox_html_is_refused_where_nothing_is_proxied(mode):
    with pytest.raises(ValueError, match="silently do nothing"):
        AppConfig(
            name="a",
            route_prefix="/api/a",
            app_type="asgi_app",
            mode=mode,
            sandbox_html=True,
        )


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
