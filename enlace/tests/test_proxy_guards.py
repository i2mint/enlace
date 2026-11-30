"""make_proxy_app: file-read header, route allowlist, cross-site refusal (#126)."""

from __future__ import annotations

import httpx
import pytest
from starlette.testclient import TestClient

from enlace.proxy import make_proxy_app


def _client(tmp_path=None, **kw):
    seen: list = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, text="ok")

    proxy = make_proxy_app(upstream="http://127.0.0.1:9100", **kw)

    async def _get_client():
        return httpx.AsyncClient(transport=httpx.MockTransport(handler))

    proxy._get_client = _get_client
    return TestClient(proxy), seen


def test_token_read_per_request_and_client_cannot_set_it(tmp_path):
    f = tmp_path / "tok"
    f.write_text("one\n")
    c, seen = _client(add_request_headers={"X-Service-Token": f})
    assert c.get("/x", headers={"x-service-token": "forged"}).status_code == 200
    assert seen[-1].headers["x-service-token"] == "one"
    f.write_text("two")  # rotated, no restart
    c.get("/x")
    assert seen[-1].headers["x-service-token"] == "two"


def test_literal_header(tmp_path):
    c, seen = _client(add_request_headers={"x-k": "v"})
    c.get("/")
    assert seen[-1].headers["x-k"] == "v"


@pytest.mark.parametrize("content", [None, "", "  \n", "a\r\nX: y"])
def test_unusable_token_is_503_and_not_forwarded(tmp_path, content):
    f = tmp_path / "tok"
    if content is not None:
        f.write_text(content)
    c, seen = _client(add_request_headers={"x-t": f})
    r = c.get("/x")
    assert r.status_code == 503 and not seen


def test_routes_allowlist():
    c, seen = _client(routes=("health", "api/turn"))
    ok = ["/health", "/health/x", "/api/turn", "/%68ealth"]
    bad = [
        "/",
        "/healthz",
        "/api",
        "/api/x",
        "/health/../admin",
        "/a%2Fb",
        "/health%2F..%2Fadmin",
        "//health",
        "/%2e%2e/health",
        "/admin",
    ]
    for p in ok:
        assert c.get(p).status_code == 200, p
    for p in bad:
        assert c.get(p).status_code == 404, p
    assert len(seen) == len(ok)


def test_routes_relative_to_strip_prefix():
    c, _ = _client(strip_prefix="/svc", routes=("health",))
    assert c.get("/svc/health").status_code == 200
    assert c.get("/svc/other").status_code == 404


def test_routes_must_not_be_a_string():
    with pytest.raises(TypeError):
        make_proxy_app(upstream="http://x", routes="health")


@pytest.mark.parametrize(
    "headers, status",
    [
        ({"sec-fetch-site": "cross-site"}, 403),
        ({"sec-fetch-site": "same-site"}, 403),
        ({"sec-fetch-site": "bogus"}, 403),
        ({"sec-fetch-site": "same-origin"}, 200),
        ({"sec-fetch-site": "same-origin", "origin": "https://evil.example"}, 200),
        ({"origin": "https://evil.example", "host": "a.example"}, 403),
        ({"origin": "null", "host": "a.example"}, 403),
        ({"origin": "https://a.example", "host": "a.example"}, 200),
        ({"host": "a.example"}, 200),
    ],
)
def test_cross_site_writes(headers, status):
    c, seen = _client(refuse_cross_site_writes=True)
    assert c.post("/x", headers=headers).status_code == status
    assert (len(seen) == 1) == (status == 200)


def test_cross_site_reads_pass_and_default_is_off():
    c, _ = _client(refuse_cross_site_writes=True)
    assert c.get("/x", headers={"sec-fetch-site": "cross-site"}).status_code == 200
    c, _ = _client()
    assert c.post("/x", headers={"sec-fetch-site": "cross-site"}).status_code == 200


@pytest.mark.parametrize(
    "p", ["/health/..;/admin", "/health/%2e%2e;/admin", "/health/%252e%252e/x"]
)
def test_routes_refuse_semicolon_and_double_encoding(p):
    c, _ = _client(routes=("health",))
    assert c.get(p).status_code == 404


def test_underscore_twin_of_added_header_is_dropped():
    c, seen = _client(add_request_headers={"x-api-key": "REAL"})
    c.get("/", headers={"x_api_key": "forged"})
    assert (
        "x_api_key" not in seen[-1].headers and seen[-1].headers["x-api-key"] == "REAL"
    )


def test_non_ascii_token_is_503(tmp_path):
    f = tmp_path / "t"
    f.write_text("RéAL", encoding="utf-8")
    c, seen = _client(add_request_headers={"x-t": f})
    assert c.get("/").status_code == 503 and not seen
