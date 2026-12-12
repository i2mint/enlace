"""Abandoned upstream streams must not exhaust the proxy's pool (enlace#159).

A client that opens an event stream and goes away used to leave the proxy reading
the idle upstream forever: ASGI servers drop a ``send`` to a gone client without an
error, and an SSE request has no read timeout. Each such stream held one pooled
connection, and once the pool was full every request to the app hung. These tests
run a real upstream socket and the real httpx pool, with a client that behaves as
uvicorn's does: ``send`` is silently dropped once it has left, and ``receive``
then answers ``http.disconnect``.
"""

from __future__ import annotations

import asyncio

import pytest

from enlace.proxy import make_proxy_app

pytest.importorskip("httpx")

_SSE_HEAD = (
    b"HTTP/1.1 200 OK\r\ncontent-type: text/event-stream\r\n"
    b"cache-control: no-cache\r\ntransfer-encoding: chunked\r\n\r\n"
)
_EVENT = b"data: hi\n\n"


class _Upstream:
    """An HTTP/1.1 server: ``/sse`` sends one event and stays open, ``/hang``
    never answers, anything else answers ``pong``. Counts open connections."""

    def __init__(self):
        self.open = 0
        self.server = None

    async def __aenter__(self):
        self.server = await asyncio.start_server(self._handle, "127.0.0.1", 0)
        self.port = self.server.sockets[0].getsockname()[1]
        return self

    async def __aexit__(self, *exc):
        self.server.close()

    async def _handle(self, reader, writer):
        self.open += 1
        try:
            head = await reader.readuntil(b"\r\n\r\n")
            path = head.split(b" ", 2)[1]
            if path.startswith(b"/sse"):
                chunk = b"%x\r\n%s\r\n" % (len(_EVENT), _EVENT)
                writer.write(_SSE_HEAD + chunk)
                await writer.drain()
            if path.startswith((b"/sse", b"/hang")):
                await reader.read()  # until the proxy closes the connection
                return
            writer.write(
                b"HTTP/1.1 200 OK\r\ncontent-length: 4\r\nconnection: close\r\n\r\npong"
            )
            await writer.drain()
        except (asyncio.IncompleteReadError, ConnectionError):
            pass
        finally:
            self.open -= 1
            writer.close()


class _Client:
    """One ASGI request, with a client that can walk away as uvicorn's does."""

    def __init__(self, proxy, path, *, accept="text/event-stream"):
        self.gone = asyncio.Event()
        self.sent: list = []
        self.first_chunk = asyncio.Event()
        self._receives = 0
        scope = {
            "type": "http",
            "method": "GET",
            "path": path,
            "raw_path": path.encode(),
            "query_string": b"",
            "headers": [(b"accept", accept.encode())],
        }
        self.task = asyncio.ensure_future(proxy(scope, self._receive, self._send))

    async def _receive(self):
        self._receives += 1
        if self._receives == 1:
            return {"type": "http.request", "body": b"", "more_body": False}
        await self.gone.wait()
        return {"type": "http.disconnect"}

    async def _send(self, message):
        if self.gone.is_set():
            return  # uvicorn: a send to a disconnected client is dropped, no error
        self.sent.append(message)
        if message["type"] == "http.response.body" and message.get("body"):
            self.first_chunk.set()

    @property
    def status(self):
        return next(m["status"] for m in self.sent if m["type"].endswith(".start"))


async def _wait_until(predicate, timeout=3.0):
    deadline = asyncio.get_running_loop().time() + timeout
    while not predicate():
        if asyncio.get_running_loop().time() > deadline:
            raise AssertionError("condition not reached in time")
        await asyncio.sleep(0.02)


def _run(coro):
    return asyncio.run(asyncio.wait_for(coro, timeout=15))


def test_abandoned_streams_free_their_connections_and_the_app_keeps_answering():
    """The production wedge: streams abandoned until the pool is full."""

    async def scenario():
        async with _Upstream() as upstream:
            proxy = make_proxy_app(
                upstream=f"http://127.0.0.1:{upstream.port}",
                max_connections=2,
                pool_timeout=1.0,
            )
            streams = [_Client(proxy, "/sse") for _ in range(2)]
            for stream in streams:
                await asyncio.wait_for(stream.first_chunk.wait(), 3)
            assert upstream.open == 2  # the pool is full

            for stream in streams:
                stream.gone.set()
            # the proxy stops relaying and closes each upstream connection
            await asyncio.wait_for(asyncio.gather(*(s.task for s in streams)), 3)
            await _wait_until(lambda: upstream.open == 0)

            ping = _Client(proxy, "/ping", accept="*/*")
            await asyncio.wait_for(ping.task, 3)
            assert ping.status == 200
            assert b"".join(m.get("body", b"") for m in ping.sent) == b"pong"

    _run(scenario())


def test_a_full_pool_answers_503_quickly_instead_of_hanging():
    async def scenario():
        async with _Upstream() as upstream:
            proxy = make_proxy_app(
                upstream=f"http://127.0.0.1:{upstream.port}",
                max_connections=1,
                pool_timeout=0.3,
            )
            live = _Client(proxy, "/sse")  # a client that stays: holds the one slot
            await asyncio.wait_for(live.first_chunk.wait(), 3)

            loop = asyncio.get_running_loop()
            started = loop.time()
            busy = _Client(proxy, "/ping", accept="*/*")
            await asyncio.wait_for(busy.task, 3)
            assert busy.status == 503
            assert loop.time() - started < 2
            start = next(m for m in busy.sent if m["type"].endswith(".start"))
            assert (b"retry-after", b"1") in start["headers"]

            live.gone.set()
            await asyncio.wait_for(live.task, 3)
            ping = _Client(proxy, "/ping", accept="*/*")
            await asyncio.wait_for(ping.task, 3)
            assert ping.status == 200

    _run(scenario())


def test_disconnect_before_the_upstream_answers_also_frees_the_connection():
    """An SSE request has no read timeout, so a silent upstream needs the watch too."""

    async def scenario():
        async with _Upstream() as upstream:
            proxy = make_proxy_app(upstream=f"http://127.0.0.1:{upstream.port}")
            waiting = _Client(proxy, "/hang")
            await _wait_until(lambda: upstream.open == 1)
            waiting.gone.set()
            await asyncio.wait_for(waiting.task, 3)
            await _wait_until(lambda: upstream.open == 0)
            assert waiting.sent == []

    _run(scenario())


def test_a_stream_that_ends_normally_is_relayed_whole():
    """The watch does not cut a response its client is still reading."""

    async def scenario():
        async with _Upstream() as upstream:
            proxy = make_proxy_app(upstream=f"http://127.0.0.1:{upstream.port}")
            ping = _Client(proxy, "/ping", accept="*/*")
            await asyncio.wait_for(ping.task, 3)
            assert ping.status == 200
            assert ping.sent[-1] == {
                "type": "http.response.body",
                "body": b"",
                "more_body": False,
            }

    _run(scenario())


@pytest.mark.parametrize(
    "kwargs", [{"max_connections": 0}, {"pool_timeout": 0}, {"pool_timeout": -1}]
)
def test_nonsense_pool_settings_are_refused(kwargs):
    with pytest.raises(ValueError):
        make_proxy_app(upstream="http://127.0.0.1:1", **kwargs)


def test_app_toml_http_table_reaches_the_proxy(tmp_path):
    from enlace.base import AppConfig, AppHttpConfig, PlatformConfig
    from enlace.strategies import get_strategy

    app = AppConfig(
        name="mcp",
        route_prefix="/api/mcp",
        app_type="asgi_app",
        mode="process",
        command=["true"],
        port=9100,
        http=AppHttpConfig(proxy_max_connections=7, proxy_pool_timeout=2.5),
    )
    proxy = get_strategy("process").make_asgi(app, PlatformConfig())
    assert (proxy.max_connections, proxy.pool_timeout) == (7, 2.5)
    with pytest.raises(ValueError):  # pydantic's ValidationError is one
        AppHttpConfig(proxy_max_connections="7")  # strict: a string is no count


def test_a_receive_that_replays_the_body_does_not_freeze_the_worker():
    """A middleware replaying a cached body never says http.disconnect: the watch
    must give up, not spin (a spin blocks the event loop, so check from a thread)."""
    import threading

    outcome: list = []

    async def scenario():
        async with _Upstream() as upstream:
            proxy = make_proxy_app(upstream=f"http://127.0.0.1:{upstream.port}")
            sent: list = []

            async def replaying_receive():
                return {"type": "http.request", "body": b"", "more_body": False}

            async def send(message):
                sent.append(message)

            scope = {
                "type": "http",
                "method": "GET",
                "path": "/ping",
                "raw_path": b"/ping",
                "query_string": b"",
                "headers": [],
            }
            await asyncio.wait_for(proxy(scope, replaying_receive, send), 3)
            outcome.append(sent[0]["status"])

    thread = threading.Thread(target=lambda: _run(scenario()), daemon=True)
    thread.start()
    thread.join(5)
    assert not thread.is_alive(), "the disconnect watch spun on a replaying receive"
    assert outcome == [200]


def test_a_full_pool_is_logged_once_per_interval_not_per_request(caplog):
    async def scenario():
        async with _Upstream() as upstream:
            proxy = make_proxy_app(
                upstream=f"http://127.0.0.1:{upstream.port}",
                max_connections=1,
                pool_timeout=0.1,
            )
            live = _Client(proxy, "/sse")
            await asyncio.wait_for(live.first_chunk.wait(), 3)
            for _ in range(3):
                busy = _Client(proxy, "/ping", accept="*/*")
                await asyncio.wait_for(busy.task, 3)
                assert busy.status == 503
            live.gone.set()
            await asyncio.wait_for(live.task, 3)

    with caplog.at_level("WARNING", logger="enlace.proxy"):
        _run(scenario())
    assert len([r for r in caplog.records if "busy" in r.getMessage()]) == 1
