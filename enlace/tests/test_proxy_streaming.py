"""The proxy streams the request body to the upstream (enlace#138)."""

from __future__ import annotations

import httpx
import pytest
from starlette.testclient import TestClient

from enlace.body_limit import BodyLimitMiddleware
from enlace.proxy import make_proxy_app


class _Recorder(httpx.AsyncBaseTransport):
    """An upstream that records the chunks of each request body as they arrive."""

    def __init__(self):
        self.requests: list = []

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        chunks = [chunk async for chunk in request.stream]
        self.requests.append((request, chunks))
        return httpx.Response(200, text="ok")


def _proxy(recorder, wrap=None):
    proxy = make_proxy_app(upstream="http://127.0.0.1:9100")

    async def _get_client():
        return httpx.AsyncClient(transport=recorder)

    proxy._get_client = _get_client
    return TestClient(wrap(proxy) if wrap else proxy)


def test_multi_chunk_body_reaches_the_upstream_intact_and_in_pieces():
    """Driven at the ASGI level (TestClient hands the app one message)."""
    import asyncio

    recorder = _Recorder()
    proxy = make_proxy_app(upstream="http://127.0.0.1:9100")

    async def _get_client():
        return httpx.AsyncClient(transport=recorder)

    proxy._get_client = _get_client
    pieces = [bytes([65 + i]) * 1000 for i in range(8)]
    queue = [
        {"type": "http.request", "body": p, "more_body": i < len(pieces) - 1}
        for i, p in enumerate(pieces)
    ]
    sent: list = []

    async def receive():
        return queue.pop(0)

    async def send(message):
        sent.append(message)

    scope = {
        "type": "http",
        "method": "POST",
        "path": "/up",
        "raw_path": b"/up",
        "query_string": b"",
        "headers": [(b"transfer-encoding", b"chunked")],
    }
    asyncio.run(proxy(scope, receive, send))
    _, chunks = recorder.requests[0]
    assert b"".join(chunks) == b"".join(pieces)
    assert chunks == pieces  # one upstream chunk per ASGI message: never one big blob
    assert not queue and sent[0]["status"] == 200


def _drive(proxy, messages, headers):
    """Run the proxy at the ASGI level with a scripted ``receive``; return (sent, error)."""
    import asyncio

    queue = list(messages)
    sent: list = []

    async def receive():
        return queue.pop(0)

    async def send(message):
        sent.append(message)

    scope = {
        "type": "http",
        "method": "POST",
        "path": "/up",
        "raw_path": b"/up",
        "query_string": b"",
        "headers": headers,
    }
    try:
        asyncio.run(proxy(scope, receive, send))
    except Exception as error:  # noqa: BLE001
        return sent, error
    return sent, None


def _scripted_proxy(recorder):
    proxy = make_proxy_app(upstream="http://127.0.0.1:9100")

    async def _get_client():
        return httpx.AsyncClient(transport=recorder)

    proxy._get_client = _get_client
    return proxy


def test_body_without_length_headers_is_still_forwarded():
    """HTTP/2-style: a body with neither Content-Length nor Transfer-Encoding."""
    recorder = _Recorder()
    messages = [{"type": "http.request", "body": b"abc", "more_body": False}]
    sent, error = _drive(_scripted_proxy(recorder), messages, headers=[])
    assert error is None
    assert b"".join(recorder.requests[0][1]) == b"abc"


def test_client_disconnect_mid_body_never_completes_the_upstream_request():
    recorder = _Recorder()
    messages = [
        {"type": "http.request", "body": b"abc", "more_body": True},
        {"type": "http.disconnect"},
    ]
    from enlace.proxy import ClientDisconnected

    sent, error = _drive(
        _scripted_proxy(recorder),
        messages,
        headers=[(b"transfer-encoding", b"chunked")],
    )
    assert isinstance(error, ClientDisconnected)
    assert not recorder.requests  # the upstream transport never saw a complete body


def test_cap_firing_mid_stream_surfaces_after_the_upstream_got_bytes():
    from enlace.body_limit import _BodyTooLarge

    got: list = []

    class Slow(httpx.AsyncBaseTransport):
        async def handle_async_request(self, request):
            async for chunk in request.stream:
                got.append(chunk)
            return httpx.Response(200)

    proxy = make_proxy_app(upstream="http://127.0.0.1:9100")

    async def _get_client():
        return httpx.AsyncClient(transport=Slow())

    proxy._get_client = _get_client
    import asyncio

    queue = [{"type": "http.request", "body": b"x" * 10, "more_body": True}]

    async def receive():
        if queue:
            return queue.pop(0)
        raise _BodyTooLarge(10)

    async def send(message):
        pass

    scope = {
        "type": "http",
        "method": "POST",
        "path": "/",
        "raw_path": b"/",
        "query_string": b"",
        "headers": [(b"transfer-encoding", b"chunked")],
    }
    with pytest.raises(_BodyTooLarge):
        asyncio.run(proxy(scope, receive, send))
    assert got == [b"x" * 10]  # the upstream was already receiving


def test_content_length_body_is_forwarded_with_its_length():
    recorder = _Recorder()
    _proxy(recorder).post("/up", content=b"x" * 5000)
    request, chunks = recorder.requests[0]
    assert b"".join(chunks) == b"x" * 5000
    assert request.headers["content-length"] == "5000"


def test_bodyless_request_is_not_made_chunked():
    recorder = _Recorder()
    _proxy(recorder).get("/x")
    request, chunks = recorder.requests[0]
    assert "transfer-encoding" not in request.headers and b"".join(chunks) == b""


def test_body_cap_fires_while_streaming_and_is_a_413_not_a_502():
    recorder = _Recorder()

    def wrap(app):
        return BodyLimitMiddleware(app, default=3000)

    def body():
        for _ in range(10):
            yield b"y" * 1000

    response = _proxy(recorder, wrap).post("/up", content=body())
    assert response.status_code == 413
