"""The request-body cap: 413 over the cap, never read; per-app overrides."""

import asyncio
import textwrap

import pydantic
import pytest
from starlette.testclient import TestClient

from enlace import build_backend, discover_apps
from enlace.base import AppConfig, AppHttpConfig, PlatformConfig
from enlace.body_limit import (
    DEFAULT_MAX_BODY_BYTES,
    BodyLimitMiddleware,
    body_limits_for_apps,
)

SERVER = textwrap.dedent("""\
    from fastapi import FastAPI, Request

    app = FastAPI()

    @app.post("/echo")
    async def echo(request: Request):
        return {"received": len(await request.body())}
""")

MiB = 1024 * 1024


def _app(apps_dir, name, toml=""):
    d = apps_dir / name
    d.mkdir(parents=True)
    (d / "server.py").write_text(SERVER)
    (d / "app.toml").write_text(textwrap.dedent(toml))
    return d


def _client(tmp_path, **platform):
    platform.setdefault("max_body_bytes", MiB)  # a small cap, quick to cross
    apps = tmp_path / "apps"
    _app(apps, "plain")
    _app(apps, "uploads", "[http]\nmax_body_bytes = 5_000_000\n")
    _app(apps, "nocap", "[http]\nmax_body_bytes = 0\n")
    config = discover_apps(PlatformConfig(apps_dir=apps, **platform))
    return TestClient(build_backend(config))


@pytest.fixture
def client(tmp_path):
    return _client(tmp_path)


def test_the_default_cap_lets_a_typical_upload_through():
    # A 1 MiB default refused every upload on a platform whose apps declared no
    # cap (0.1.94): an app must not have to change to keep taking files.
    assert PlatformConfig().max_body_bytes == DEFAULT_MAX_BODY_BYTES == 100 * MiB
    twenty_mb_audio = 20 * MiB
    mw = BodyLimitMiddleware(None, default=DEFAULT_MAX_BODY_BYTES)
    assert twenty_mb_audio <= mw.limit_for("/api/any_app/upload")


def test_a_20_mb_upload_reaches_an_app_that_declares_nothing(tmp_path):
    apps = tmp_path / "apps"
    _app(apps, "plain")
    client = TestClient(build_backend(discover_apps(PlatformConfig(apps_dir=apps))))
    r = client.post("/api/plain/echo", content=b"x" * (20 * MiB))
    assert r.status_code == 200 and r.json() == {"received": 20 * MiB}


def test_a_body_under_the_cap_reaches_the_app(client):
    r = client.post("/api/plain/echo", content=b"x" * 1000)
    assert r.status_code == 200 and r.json() == {"received": 1000}


def test_a_declared_length_over_the_cap_is_refused(client):
    r = client.post("/api/plain/echo", content=b"x" * (MiB + 1))
    assert r.status_code == 413
    body = r.json()
    assert body["size_bytes"] == MiB + 1 and body["limit_bytes"] == MiB
    assert "File too large: 1.0 MB sent, the limit here is 1.0 MB" in body["detail"]
    assert r.headers["connection"] == "close"


def test_every_refusal_is_logged_with_path_mount_size_and_cap(client, caplog):
    with caplog.at_level("WARNING", logger="enlace.body_limit"):
        client.post("/api/plain/echo", content=b"x" * (MiB + 1))
    line = caplog.text
    assert "413" in line and "POST /api/plain/echo" in line
    assert "/api/plain" in line and str(MiB + 1) in line and str(MiB) in line


def test_a_streamed_refusal_is_logged_and_has_no_size(client, caplog):
    def chunks():
        for _ in range(3):
            yield b"x" * MiB

    with caplog.at_level("WARNING", logger="enlace.body_limit"):
        r = client.post("/api/plain/echo", content=chunks())
    assert r.status_code == 413 and r.json()["size_bytes"] is None
    assert "chunked body" in caplog.text


def test_a_streamed_body_over_the_cap_is_refused(client):
    def chunks():  # no Content-Length: sent chunked
        for _ in range(20):
            yield b"x" * 100_000

    r = client.post("/api/plain/echo", content=chunks())
    assert r.status_code == 413


def test_an_app_with_a_larger_cap_accepts_its_uploads(client):
    body = b"x" * (2 * MiB)
    assert client.post("/api/uploads/echo", content=body).json() == {
        "received": 2 * MiB
    }
    assert client.post("/api/plain/echo", content=body).status_code == 413
    assert client.post("/api/uploads/echo", content=b"x" * 5_000_001).status_code == (
        413
    )


def test_zero_lifts_the_cap_for_one_app(client):
    r = client.post("/api/nocap/echo", content=b"x" * (2 * MiB))
    assert r.status_code == 200


def test_paths_no_app_owns_get_the_platform_cap(client):
    r = client.post("/auth/login", content=b"x" * (MiB + 1))
    assert r.status_code == 413


def test_the_platform_cap_is_configurable(tmp_path):
    client = _client(tmp_path, max_body_bytes=10)
    assert client.post("/api/plain/echo", content=b"x" * 11).status_code == 413
    assert client.post("/api/uploads/echo", content=b"x" * 11).status_code == 200


def test_platform_zero_and_no_app_cap_installs_nothing(tmp_path):
    apps = tmp_path / "apps"
    _app(apps, "plain")
    config = discover_apps(PlatformConfig(apps_dir=apps, max_body_bytes=0))
    parent = build_backend(config)
    assert not any(m.cls is BodyLimitMiddleware for m in parent.user_middleware)
    r = TestClient(parent).post("/api/plain/echo", content=b"x" * (2 * MiB))
    assert r.status_code == 200


def test_a_cross_origin_caller_can_read_the_413(client):
    r = client.post(
        "/api/plain/echo",
        content=b"x" * (MiB + 1),
        headers={"Origin": "https://elsewhere.example"},
    )
    assert r.status_code == 413
    assert r.headers["access-control-allow-origin"] == "*"


# --- the middleware itself ---------------------------------------------------


def _run(mw, scope, messages):
    """Drive *mw* with *messages* as the request; return (sent, receive count)."""
    sent, reads = [], []
    queue = list(messages)

    async def receive():
        reads.append(1)
        return queue.pop(0) if queue else {"type": "http.disconnect"}

    async def send(message):
        sent.append(message)

    asyncio.run(mw(scope, receive, send))
    return sent, len(reads)


def _http(path="/x", headers=()):
    return {"type": "http", "path": path, "headers": list(headers)}


async def _reading_app(scope, receive, send):
    body = b""
    while True:
        message = await receive()
        body += message.get("body", b"")
        if not message.get("more_body"):
            break
    await send({"type": "http.response.start", "status": 200, "headers": []})
    await send({"type": "http.response.body", "body": str(len(body)).encode()})


def test_a_declared_length_over_the_cap_is_never_read():
    called = []

    async def app(scope, receive, send):
        called.append(1)

    mw = BodyLimitMiddleware(app, default=10)
    sent, reads = _run(mw, _http(headers=[(b"content-length", b"11")]), [])
    assert sent[0]["status"] == 413 and reads == 0 and not called


def test_reading_stops_at_the_chunk_that_crosses_the_cap():
    mw = BodyLimitMiddleware(_reading_app, default=10)
    chunk = {"type": "http.request", "body": b"x" * 6, "more_body": True}
    sent, reads = _run(mw, _http(), [chunk] * 5)
    assert sent[0]["status"] == 413 and reads == 2
    assert len(sent) == 2  # the 413 alone; the app's own answer never went out


def test_a_body_at_the_cap_passes():
    mw = BodyLimitMiddleware(_reading_app, default=10)
    chunks = [
        {"type": "http.request", "body": b"x" * 6, "more_body": True},
        {"type": "http.request", "body": b"x" * 4, "more_body": False},
    ]
    sent, _ = _run(mw, _http(headers=[(b"content-length", b"10")]), chunks)
    assert sent[0]["status"] == 200 and sent[1]["body"] == b"10"


def test_a_lying_or_bad_content_length_is_still_counted():
    mw = BodyLimitMiddleware(_reading_app, default=10)
    chunk = {"type": "http.request", "body": b"x" * 11, "more_body": False}
    for value in (b"3", b"nope"):
        sent, _ = _run(mw, _http(headers=[(b"content-length", value)]), [chunk])
        assert sent[0]["status"] == 413


def test_an_app_that_swallows_the_error_still_yields_413():
    async def app(scope, receive, send):
        try:
            await receive()
        except Exception:
            await send({"type": "http.response.start", "status": 500, "headers": []})
            await send({"type": "http.response.body", "body": b"oops"})

    mw = BodyLimitMiddleware(app, default=1)
    sent, _ = _run(mw, _http(), [{"type": "http.request", "body": b"xx"}])
    assert [m.get("status") for m in sent if "status" in m] == [413]


def test_crossing_the_cap_mid_response_cuts_the_connection():
    async def app(scope, receive, send):
        await send({"type": "http.response.start", "status": 200, "headers": []})
        await receive()

    mw = BodyLimitMiddleware(app, default=1)
    with pytest.raises(Exception, match="exceeds 1 bytes"):
        _run(mw, _http(), [{"type": "http.request", "body": b"xx"}])


def test_websocket_and_lifespan_pass_through():
    seen = []

    async def app(scope, receive, send):
        seen.append(scope["type"])

    mw = BodyLimitMiddleware(app, default=1)
    for kind in ("websocket", "lifespan"):
        asyncio.run(mw({"type": kind, "path": "/x"}, None, None))
    assert seen == ["websocket", "lifespan"]


def test_the_longest_mount_wins_by_whole_segments():
    mw = BodyLimitMiddleware(
        _reading_app, default=5, limits={"/api/a": 50, "/api/a/big": 0}
    )
    assert mw.limit_for("/api/a/x") == 50
    assert mw.limit_for("/api/a/big/file") == 0
    assert mw.limit_for("/api/ab") == 5


# --- config --------------------------------------------------------------------


def test_a_shorter_mount_never_sets_a_longer_ones_cap(tmp_path):
    """An app at /api (its page mount) lifting its cap leaves /api/plain capped."""
    apps = tmp_path / "apps"
    _app(apps, "plain")
    _app(apps, "api", "[http]\nmax_body_bytes = 0\n")
    config = PlatformConfig(apps_dir=apps, max_body_bytes=MiB)
    client = TestClient(build_backend(discover_apps(config)))
    body = b"x" * (MiB + 1)
    assert client.post("/api/plain/echo", content=body).status_code == 413
    assert client.post("/api/api/echo", content=body).status_code == 200


def test_limits_cover_both_mounts_and_skip_a_root_route():
    up = AppConfig(
        name="up",
        route_prefix="/api/up",
        app_type="asgi_app",
        http={"max_body_bytes": 9},
    )
    root = AppConfig(
        name="home", route_prefix="/", app_type="asgi_app", http={"max_body_bytes": 0}
    )
    plain = AppConfig(name="p", route_prefix="/api/p", app_type="asgi_app")
    assert body_limits_for_apps([up, root, plain], default=7) == {
        "/up": 9,
        "/api/up": 9,
        "/home": 0,
        "/p": 7,
        "/api/p": 7,
    }


def test_a_root_route_cap_is_warned_about(caplog):
    root = AppConfig(
        name="home", route_prefix="/", app_type="asgi_app", http={"max_body_bytes": 9}
    )
    body_limits_for_apps([root], default=1)
    assert "site root" in caplog.text


@pytest.mark.parametrize(
    "table",
    [
        {"max_body_byte": 5},
        {"max_body_bytes": -1},
        {"max_body_bytes": "big"},
        {"max_body_bytes": "100"},
        {"max_body_bytes": True},
    ],
)
def test_a_bad_http_table_fails_loudly(table):
    with pytest.raises(pydantic.ValidationError):
        AppHttpConfig.model_validate(table)


def test_a_typo_in_app_toml_http_fails_discovery(tmp_path):
    apps = tmp_path / "apps"
    _app(apps, "bad", "[http]\nmax_body = 5\n")
    with pytest.raises(Exception, match="max_body"):
        discover_apps(PlatformConfig(apps_dir=apps))


def test_platform_toml_sets_the_cap(tmp_path):
    toml = tmp_path / "platform.toml"
    toml.write_text("[platform]\nmax_body_bytes = 2048\n")
    assert PlatformConfig.from_toml(toml).max_body_bytes == 2048
