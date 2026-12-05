"""Tests for enlace.ratelimit: per-app, per-client limits declared in app.toml.

Also the one home of the shared client-address and limiter tests: heed's public
ingest endpoint uses the same implementation through thin aliases.
"""

import ipaddress
import logging

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from enlace.ratelimit import (
    Rate,
    RateLimitMiddleware,
    RateLimitRule,
    RedisLimiter,
    SlidingWindowLimiter,
    TokenBucketLimiter,
    add_rate_limits,
    bucket_key,
    client_address,
    parse_networks,
    parse_rate,
    parse_rule_key,
    rules_for_app,
    validate_rate_limits,
)


class _Clock:
    def __init__(self):
        self.now = 1000.0

    def __call__(self):
        return self.now


@pytest.mark.parametrize(
    "text, rate",
    [
        ("60/minute", Rate(60, 60)),
        ("60/minutes", Rate(60, 60)),
        ("5/s", Rate(5, 1)),
        ("100 / hour", Rate(100, 3600)),
        ("1/day", Rate(1, 86400)),
    ],
)
def test_parse_rate(text, rate):
    assert parse_rate(text) == rate


@pytest.mark.parametrize("text", ["60", "0/minute", "60/fortnight", "x/minute", ""])
def test_parse_rate_rejects_nonsense(text):
    with pytest.raises(ValueError):
        parse_rate(text)


@pytest.mark.parametrize(
    "key", ["attempts", "FETCH /x", "POST /x extra", "POST attempts"]
)
def test_parse_rule_key_rejects_nonsense(key):
    with pytest.raises(ValueError):
        parse_rule_key(key)


def test_star_method_means_any():
    assert parse_rule_key("* /x") == (None, "/x")


def test_validate_rate_limits_reports_the_bad_entry():
    with pytest.raises(ValueError, match="fortnight"):
        validate_rate_limits({"POST /a": "1/minute", "/b": "1/fortnight"})


def test_token_bucket_allows_a_burst_then_refills():
    clock = _Clock()
    lim = TokenBucketLimiter(Rate(3, 60), clock=clock)
    assert [lim.acquire("k") for _ in range(3)] == [0, 0, 0]
    wait = lim.acquire("k")
    assert wait == pytest.approx(20.0)  # one token per 20 s
    assert lim.acquire("other") == 0  # buckets are per key
    clock.now += 20
    assert lim.acquire("k") == 0
    assert lim.acquire("k") > 0


def test_token_bucket_is_bounded_in_keys():
    lim = TokenBucketLimiter(Rate(1, 60), max_keys=2, clock=_Clock())
    for key in ("a", "b", "c"):
        lim.acquire(key)
    assert list(lim._buckets) == ["b", "c"]


def test_forwarded_for_is_ignored_from_an_untrusted_peer():
    trusted = parse_networks(["127.0.0.1", "::1"])
    assert client_address("9.9.9.9", "1.2.3.4", trusted=trusted) == "9.9.9.9"
    assert client_address("127.0.0.1", "1.2.3.4", trusted=trusted) == "1.2.3.4"
    # A client-sent header is prepended to, not trusted: rightmost untrusted hop wins.
    assert client_address("127.0.0.1", "6.6.6.6, 1.2.3.4", trusted=trusted) == "1.2.3.4"
    assert client_address("127.0.0.1", "1.2.3.4", trusted=[]) == "127.0.0.1"


def _app(rules_table, *, trusted_proxies=(), prefix="/api/game"):
    inner = FastAPI()

    @inner.post("/attempts")
    def attempts():
        return {"ok": True}

    @inner.get("/attempts")
    def list_attempts():
        return {"ok": True}

    outer = FastAPI()
    outer.mount(prefix, inner)
    rules = list(rules_for_app("game", prefix, rules_table))
    return RateLimitMiddleware(outer, rules=rules, trusted_proxies=trusted_proxies)


def test_middleware_answers_429_with_retry_after():
    client = TestClient(_app({"POST /attempts": "2/minute"}))
    assert client.post("/api/game/attempts").status_code == 200
    assert client.post("/api/game/attempts").status_code == 200
    r = client.post("/api/game/attempts")
    assert r.status_code == 429
    assert int(r.headers["retry-after"]) >= 1
    assert r.json()["app"] == "game"
    # Other methods and paths are untouched.
    assert client.get("/api/game/attempts").status_code == 200


def test_middleware_keys_on_the_forwarded_client_behind_a_trusted_proxy():
    app = _app({"POST /attempts": "1/minute"}, trusted_proxies=["127.0.0.1"])
    client = TestClient(app, client=("127.0.0.1", 50000))
    a = {"x-forwarded-for": "1.1.1.1"}
    b = {"x-forwarded-for": "2.2.2.2"}
    assert client.post("/api/game/attempts", headers=a).status_code == 200
    assert client.post("/api/game/attempts", headers=a).status_code == 429
    assert client.post("/api/game/attempts", headers=b).status_code == 200


def test_trusting_every_address_falls_back_to_the_peer():
    trusted = parse_networks(["0.0.0.0/0"])
    assert client_address("10.0.0.1", "1.1.1.1", trusted=trusted) == "10.0.0.1"


def test_middleware_ignores_forwarded_for_without_trusted_proxies():
    client = TestClient(_app({"POST /attempts": "1/minute"}))
    assert (
        client.post(
            "/api/game/attempts", headers={"x-forwarded-for": "1.1.1.1"}
        ).status_code
        == 200
    )
    # Spoofing a new address does not buy a new bucket.
    assert (
        client.post(
            "/api/game/attempts", headers={"x-forwarded-for": "2.2.2.2"}
        ).status_code
        == 429
    )


def test_glob_rules_and_any_method():
    client = TestClient(_app({"/att*": "1/minute"}))
    assert client.get("/api/game/attempts").status_code == 200
    assert client.post("/api/game/attempts").status_code == 429


def test_build_backend_installs_limits_from_app_config(tmp_path):
    from enlace.base import AppConfig, PlatformConfig
    from enlace.compose import build_backend

    app_dir = tmp_path / "game"
    app_dir.mkdir()
    (app_dir / "server.py").write_text(
        "from fastapi import FastAPI\n"
        "app = FastAPI()\n"
        "@app.post('/attempts')\n"
        "def attempts():\n"
        "    return {'ok': True}\n"
    )
    app_cfg = AppConfig(
        name="game",
        route_prefix="/api/game",
        entry_module_path=app_dir / "server.py",
        app_type="asgi_app",
        access="public",
        rate_limit={"POST /attempts": "1/minute"},
    )
    config = PlatformConfig(apps=[app_cfg], trusted_proxies=["127.0.0.1"])
    client = TestClient(build_backend(config))
    assert client.post("/api/game/attempts").status_code == 200
    assert client.post("/api/game/attempts").status_code == 429


def test_app_config_rejects_a_bad_rate_limit():
    from enlace.base import AppConfig

    with pytest.raises(ValueError):
        AppConfig(
            name="game",
            route_prefix="/api/game",
            app_type="asgi_app",
            rate_limit={"POST /attempts": "lots"},
        )


def test_platform_config_rejects_a_bad_trusted_proxy():
    from enlace.base import PlatformConfig

    with pytest.raises(ValueError):
        PlatformConfig(trusted_proxies=["not-an-ip"])


def _game_app_dir(apps_dir, app_toml):
    d = apps_dir / "game"
    d.mkdir(parents=True)
    (d / "server.py").write_text(
        "from fastapi import FastAPI\n"
        "app = FastAPI()\n"
        "@app.post('/attempts')\n"
        "def attempts():\n"
        "    return {'ok': True}\n"
    )
    (d / "app.toml").write_text(app_toml)
    return d


def test_app_toml_rate_limit_is_discovered_and_enforced(tmp_path):
    from enlace.base import PlatformConfig
    from enlace.compose import build_backend
    from enlace.discover import discover_apps

    _game_app_dir(
        tmp_path / "apps",
        'access = "public"\n[rate_limit]\n"POST /attempts" = "1/minute"\n',
    )
    config = discover_apps(PlatformConfig(apps_dirs=[tmp_path / "apps"]))
    (game,) = config.apps
    assert game.rate_limit == {"POST /attempts": "1/minute"}
    client = TestClient(build_backend(config))
    url = f"{game.route_prefix}/attempts"
    assert client.post(url).status_code == 200
    assert client.post(url).status_code == 429


def test_app_toml_bad_rate_limit_fails_discovery(tmp_path):
    from enlace.base import PlatformConfig
    from enlace.discover import discover_apps

    _game_app_dir(tmp_path / "apps", '[rate_limit]\n"POST /attempts" = "lots"\n')
    with pytest.raises(ValueError, match="lots"):
        discover_apps(PlatformConfig(apps_dirs=[tmp_path / "apps"]))


# --- review findings: bypasses and edge cases --------------------------------


def test_dot_segments_do_not_sidestep_a_rule():
    client = TestClient(_app({"POST /attempts": "1/minute"}))
    assert client.post("/api/game/attempts").status_code == 200
    from enlace.ratelimit import normalize_path

    for sneaky in ("/api/game/x/../attempts", "/api/game/./attempts"):
        assert normalize_path(sneaky) == "/api/game/attempts"
    # Starlette itself does not resolve them, so drive the middleware directly.
    rule = next(rules_for_app("game", "/api/game", {"POST /attempts": "1/minute"}))
    assert rule.matches("POST", normalize_path("//api/game//x/../attempts"))


def test_head_counts_against_a_get_rule():
    client = TestClient(_app({"GET /attempts": "1/minute"}))
    client.head("/api/game/attempts")  # whatever the app answers, it is counted
    assert client.get("/api/game/attempts").status_code == 429


@pytest.mark.parametrize("key", ["POST /a%20b", "POST /a/../b", "POST //a"])
def test_rule_keys_must_be_decoded_and_normalised(key):
    with pytest.raises(ValueError):
        parse_rule_key(key)


def test_forwarded_hops_with_ports_and_mapped_peers():
    trusted = parse_networks(["127.0.0.1"])
    assert client_address("::ffff:127.0.0.1", "1.2.3.4", trusted=trusted) == "1.2.3.4"
    assert client_address("127.0.0.1", "1.2.3.4:5678", trusted=trusted) == "1.2.3.4"
    assert client_address("127.0.0.1", "[2001:db8::1]:80", trusted=trusted) == (
        "2001:db8::1"
    )
    # Garbage in the chain: fall back to the peer, never a raw string key.
    assert client_address("127.0.0.1", "not-an-ip", trusted=trusted) == "127.0.0.1"


def _platform_with_cors(tmp_path):
    from enlace.base import PlatformConfig
    from enlace.compose import build_backend
    from enlace.discover import discover_apps

    _game_app_dir(
        tmp_path / "apps", 'access = "public"\n[rate_limit]\n"/attempts" = "1/minute"\n'
    )
    config = discover_apps(
        PlatformConfig(
            apps_dirs=[tmp_path / "apps"], cors_origins=["https://ui.example.com"]
        )
    )
    return TestClient(build_backend(config)), f"{config.apps[0].route_prefix}/attempts"


def test_preflights_are_not_counted_and_429_carries_cors(tmp_path):
    client, url = _platform_with_cors(tmp_path)
    origin = {"origin": "https://ui.example.com"}
    preflight = {**origin, "access-control-request-method": "POST"}
    for _ in range(3):
        assert client.options(url, headers=preflight).status_code == 200
    assert client.post(url, headers=origin).status_code == 200
    r = client.post(url, headers=origin)
    assert r.status_code == 429
    assert r.headers["access-control-allow-origin"] == "https://ui.example.com"


def test_websocket_handshakes_are_limited():
    from starlette.websockets import WebSocket, WebSocketDisconnect

    inner = FastAPI()

    @inner.websocket("/live")
    async def live(ws: WebSocket):
        await ws.accept()
        await ws.send_text("hi")
        await ws.close()

    outer = FastAPI()
    outer.mount("/api/game", inner)
    rules = list(rules_for_app("game", "/api/game", {"/live": "1/minute"}))
    client = TestClient(RateLimitMiddleware(outer, rules=rules))
    with client.websocket_connect("/api/game/live") as ws:
        assert ws.receive_text() == "hi"
    with pytest.raises(WebSocketDisconnect) as exc:
        with client.websocket_connect("/api/game/live") as ws:
            ws.receive_text()
    assert exc.value.code == 1008


# ------------------------------------------------------- shared limiters (heed too)


def test_sliding_window_has_no_refill_until_the_oldest_hit_leaves():
    clock = _Clock()
    lim = SlidingWindowLimiter(Rate(2, 10), clock=clock)
    assert [lim.acquire("k") for _ in range(2)] == [0, 0]
    assert lim.acquire("k") == pytest.approx(10.0)
    clock.now += 5
    assert lim.acquire("k") == pytest.approx(5.0)  # a bucket would have refilled
    clock.now += 5
    assert lim.allow("k") and lim.allow("k") and not lim.allow("k")


def test_sliding_window_is_bounded_in_keys():
    lim = SlidingWindowLimiter(Rate(1, 60), max_keys=2, clock=_Clock())
    for key in ("a", "b", "a", "c"):
        lim.acquire(key)
    assert list(lim._hits) == ["a", "c"]  # "b" was the least recently seen


@pytest.mark.parametrize("cls", [TokenBucketLimiter, SlidingWindowLimiter])
def test_in_memory_limiters_reject_a_zero_key_bound(cls):
    with pytest.raises(ValueError, match="max_keys"):
        cls(Rate(1, 1), max_keys=0)


class _FakePipe:
    def __init__(self, store, fail):
        self.store, self.fail, self.ops, self.ttl = store, fail, [], None

    def incr(self, key):
        self.ops.append(key)

    def expire(self, key, seconds):
        self.ttl = seconds

    def execute(self):
        if self.fail:
            raise ConnectionError("redis down")
        key = self.ops[0]
        self.store[key] = self.store.get(key, 0) + 1
        return [self.store[key], True]


class _FakeRedis:
    def __init__(self, fail=False):
        self.store: dict = {}
        self.fail = fail

    def pipeline(self):
        return _FakePipe(self.store, self.fail)


def test_redis_limiter_counts_per_window_shared_across_instances():
    redis, now = _FakeRedis(), [0.0]
    a = RedisLimiter(redis, Rate(2, 60), clock=lambda: now[0])
    b = RedisLimiter(redis, Rate(2, 60), clock=lambda: now[0])
    assert a.acquire("k") == 0 and b.acquire("k") == 0  # one shared count
    now[0] = 45.0
    assert a.acquire("k") == pytest.approx(15.0)  # until the next window
    now[0] = 61.0
    assert b.allow("k")  # new window
    assert all(key.startswith("enlace:rl:60:k:") for key in redis.store)


def test_redis_limiter_falls_back_when_redis_down(caplog):
    lim = RedisLimiter(_FakeRedis(fail=True), Rate(1, 60))
    assert isinstance(lim.fallback, TokenBucketLimiter)
    with caplog.at_level(logging.WARNING, logger="enlace.ratelimit"):
        assert lim.allow("k") and not lim.allow("k")
    assert caplog.text.count("unavailable") == 1  # once per outage, not per request


def test_redis_limiter_skips_redis_while_down_then_retries():
    redis, now = _FakeRedis(fail=True), [0.0]
    calls = []
    pipeline = redis.pipeline
    redis.pipeline = lambda: calls.append(1) or pipeline()
    lim = RedisLimiter(redis, Rate(5, 60), retry_seconds=5, clock=lambda: now[0])
    lim.acquire("k"), lim.acquire("k")
    assert len(calls) == 1  # the second request never waited on a dead Redis
    now[0] = 5.0
    redis.fail = False
    assert lim.acquire("k") == 0 and len(calls) == 2 and lim._down_until is None


def test_two_windows_never_share_a_redis_counter():
    redis = _FakeRedis()
    RedisLimiter(redis, Rate(1, 60), clock=lambda: 0.0).acquire("k")
    assert RedisLimiter(redis, Rate(1, 3600), clock=lambda: 0.0).allow("k")


@pytest.mark.parametrize("limit, window", [(0, 60), (5, 0), (5, -1), (1, float("inf"))])
def test_rate_rejects_limits_that_could_never_be_enforced(limit, window):
    with pytest.raises(ValueError, match="Rate needs"):
        Rate(limit, window)


def test_ipv6_prefix_is_validated():
    with pytest.raises(ValueError, match="ipv6_prefix"):
        RateLimitMiddleware(FastAPI(), rules=[], ipv6_prefix=200)


def test_ipv6_zone_ids_are_dropped_from_forwarded_hops():
    trusted = parse_networks(["127.0.0.1"])
    hop = "fe80::1%" + "x" * 500
    assert client_address("127.0.0.1", hop, trusted=trusted) == "fe80::1"


def test_blocking_limiters_run_off_the_event_loop():
    import threading

    loop_thread, limiter_thread = [], []

    class Spy(SlidingWindowLimiter):
        blocking = True  # as RedisLimiter: does network I/O in acquire

        def acquire(self, key):
            limiter_thread.append(threading.get_ident())
            return super().acquire(key)

    inner = FastAPI()

    @inner.get("/a")
    async def ok():
        loop_thread.append(threading.get_ident())
        return {"ok": True}

    outer = FastAPI()
    outer.mount("/api/game", inner)
    rules = list(rules_for_app("game", "/api/game", {"/a": "1/minute"}))
    client = TestClient(RateLimitMiddleware(outer, rules=rules, make_limiter=Spy))
    assert client.get("/api/game/a").status_code == 200
    assert client.get("/api/game/a").status_code == 429  # its result still counts
    assert limiter_thread[0] != loop_thread[0]


def test_redis_limiter_uses_an_injected_fallback():
    fallback = SlidingWindowLimiter(Rate(1, 60))
    lim = RedisLimiter(_FakeRedis(fail=True), Rate(5, 60), fallback=fallback)
    assert lim.allow("k") and not lim.allow("k")
    assert list(fallback._hits) == ["k"]


def test_redis_from_url_sets_socket_timeouts(monkeypatch):
    redis = pytest.importorskip("redis")
    seen = {}

    def fake_from_url(url, **kw):
        seen.update(kw)
        return _FakeRedis()

    monkeypatch.setattr(redis.Redis, "from_url", staticmethod(fake_from_url))
    lim = RedisLimiter.from_url("redis://x:6379/0", Rate(1, 1), namespace="ns")
    assert seen["socket_timeout"] == seen["socket_connect_timeout"] == 0.5
    assert lim.namespace == "ns" and lim.rate == Rate(1, 1)


def test_one_shared_limiter_keeps_rules_apart():
    """A shared (e.g. Redis) limiter behind make_limiter= must not mix two rules."""
    shared = SlidingWindowLimiter(Rate(1, 60))
    inner = FastAPI()

    @inner.get("/a")
    @inner.get("/b")
    def ok():
        return {"ok": True}

    outer = FastAPI()
    outer.mount("/api/game", inner)
    rules = list(rules_for_app("game", "/api/game", {"/a": "1/minute", "/b": "1/m"}))
    client = TestClient(
        RateLimitMiddleware(outer, rules=rules, make_limiter=lambda rate: shared)
    )
    assert client.get("/api/game/a").status_code == 200
    assert client.get("/api/game/b").status_code == 200  # its own count
    assert client.get("/api/game/a").status_code == 429
    assert len(shared._hits) == 2


def test_parse_networks_accepts_parsed_networks():
    net = ipaddress.ip_network("10.0.0.0/8")
    assert parse_networks([net, "::1"]) == [net, ipaddress.ip_network("::1/128")]
    with pytest.raises(ValueError):
        parse_networks(["not-a-network"])


def test_bucket_key_groups_ipv6_and_unwraps_mapped_ipv4():
    assert bucket_key("2001:db8:1:2::1") == bucket_key("2001:db8:1:2:ffff::9")
    assert bucket_key("2001:db8:1:2::1") != bucket_key("2001:db8:1:3::1")
    assert bucket_key("::ffff:1.2.3.4") == "1.2.3.4"
    assert bucket_key("2001:db8::1", ipv6_prefix=128) == "2001:db8::1/128"
    assert bucket_key("unknown") == "unknown"


# --- #100: unix-socket peers, eviction policy, fail-closed option ---


def test_a_missing_peer_is_trusted_only_with_trust_unix_socket():
    assert client_address(None, "1.2.3.4", trusted=[]) == "unknown"
    assert client_address(None, "1.2.3.4", trusted=[], trust_unix_socket=True) == (
        "1.2.3.4"
    )
    nets = parse_networks(["10.0.0.0/8"])
    # Trusted hops are skipped as usual behind the socket.
    assert (
        client_address(None, "1.2.3.4, 10.0.0.2", trusted=nets, trust_unix_socket=True)
        == "1.2.3.4"
    )
    # A peer that is present and untrusted is still not trusted.
    assert client_address("5.5.5.5", "1.2.3.4", trusted=[], trust_unix_socket=True) == (
        "5.5.5.5"
    )


async def _call_with_no_peer(mw, forwarded):
    sent = []

    async def receive():  # pragma: no cover - the app never reads the body
        return {"type": "http.request", "body": b""}

    async def send(message):
        sent.append(message)

    scope = {
        "type": "http",
        "method": "GET",
        "path": "/x",
        "headers": [(b"x-forwarded-for", forwarded.encode())],
        "client": None,
    }
    await mw(scope, receive, send)
    return sent[0]["status"]


def _ok_app():
    async def app(scope, receive, send):
        await send({"type": "http.response.start", "status": 200, "headers": []})
        await send({"type": "http.response.body", "body": b""})

    return app


@pytest.mark.parametrize("trust, second_status", [(False, 429), (True, 200)])
def test_unix_socket_clients_get_their_own_buckets_only_when_trusted(
    trust, second_status, caplog
):
    import asyncio

    rule = RateLimitRule("a", "GET", "/x", Rate(1, 60), "GET /x = 1/minute")
    with caplog.at_level(logging.WARNING, logger="enlace.ratelimit"):
        mw = RateLimitMiddleware(_ok_app(), rules=[rule], trust_unix_socket=trust)
        first = asyncio.run(_call_with_no_peer(mw, "1.1.1.1"))
        second = asyncio.run(_call_with_no_peer(mw, "2.2.2.2"))
        asyncio.run(_call_with_no_peer(mw, "3.3.3.3"))
    assert (first, second) == (200, second_status)
    if trust:  # warned once at startup that the socket is trusted
        assert caplog.text.count("unix sockets") == 1
    else:  # warned once, not per request, that everyone shares one bucket
        assert caplog.text.count("'unknown' bucket") == 1


def test_platform_trust_unix_socket_reaches_the_middleware():
    from types import SimpleNamespace

    from enlace.base import PlatformConfig

    assert PlatformConfig().trust_unix_socket is False
    installed = {}

    class _Parent:
        def add_middleware(self, cls, **kwargs):
            installed.update(kwargs)

    app = SimpleNamespace(
        name="a", route_prefix="/api/a", rate_limit={"/x": "1/minute"}
    )
    config = SimpleNamespace(apps=[app], trusted_proxies=[], trust_unix_socket=True)
    assert add_rate_limits(_Parent(), config)
    assert installed["trust_unix_socket"] is True


@pytest.mark.parametrize("cls", [TokenBucketLimiter, SlidingWindowLimiter])
def test_idle_keys_are_evicted_before_busy_ones(cls):
    clock = _Clock()
    lim = cls(Rate(1, 10), max_keys=2, clock=clock)
    lim.acquire("busy")  # exhausted
    clock.now += 5
    lim.acquire("idle-soon")
    clock.now += 6  # "busy" is idle again (11 s > 10 s); "idle-soon" is not
    lim.acquire("new")
    entries = lim._buckets if cls is TokenBucketLimiter else lim._hits
    assert list(entries) == ["idle-soon", "new"]


@pytest.mark.parametrize("cls", [TokenBucketLimiter, SlidingWindowLimiter])
def test_rotating_keys_cannot_evict_an_exhausted_client_under_deny(cls):
    clock = _Clock()
    lim = cls(Rate(1, 60), max_keys=2, on_overflow="deny", clock=clock)
    assert lim.allow("victim") and not lim.allow("victim")  # exhausted
    assert lim.allow("rot-0")
    for i in range(1, 10):  # a flood of new keys is refused, not admitted
        assert lim.acquire(f"rot-{i}") > 0
    assert not lim.allow("victim")  # its exhausted bucket was kept
    clock.now += 61  # both tracked keys are idle now: room again
    assert lim.allow("rot-new")


@pytest.mark.parametrize("cls", [TokenBucketLimiter, SlidingWindowLimiter])
def test_eviction_of_busy_keys_is_warned_once(cls, caplog):
    lim = cls(Rate(1, 60), max_keys=1, clock=_Clock())
    with caplog.at_level(logging.WARNING, logger="enlace.ratelimit"):
        for key in "abcd":
            lim.acquire(key)
    assert caplog.text.count("evicting the least recently seen") == 1


def test_a_full_limiter_sweeps_at_most_once_per_min_sweep_seconds():
    clock = _Clock()
    lim = TokenBucketLimiter(Rate(1, 60), max_keys=1, on_overflow="deny", clock=clock)
    lim.acquire("a")
    calls = []
    original = lim._idle_in
    lim._idle_in = lambda entry, now: calls.append(now) or original(entry, now)
    for i in range(5):
        lim.acquire(f"new-{i}")
    assert len(calls) == 1  # one sweep, then refused from the remembered horizon


def test_a_sweep_examines_at_most_sweep_batch_keys():
    clock = _Clock()
    lim = TokenBucketLimiter(
        Rate(1, 60), max_keys=10, on_overflow="deny", sweep_batch=3, clock=clock
    )
    for i in range(10):
        lim.acquire(f"busy-{i}")
    calls = []
    original = lim._idle_in
    lim._idle_in = lambda entry, now: calls.append(now) or original(entry, now)
    assert lim.acquire("new") == pytest.approx(lim.min_sweep_seconds)  # mid-round
    assert len(calls) == 3


def test_successive_sweeps_reach_an_idle_key_deep_in_the_order():
    clock = _Clock()
    lim = TokenBucketLimiter(
        Rate(10, 100), max_keys=6, on_overflow="deny", sweep_batch=2, clock=clock
    )
    for i in range(5):  # drained buckets: busy for ~100 s
        for _ in range(10):
            lim.acquire(f"busy-{i}")
    lim.acquire("light")  # seen last, one hit: idle again after 10 s
    clock.now += 20
    refused = [lim.acquire("new") for _ in range(2)]  # slice 1, then wait for slice 2
    assert all(r > 0 for r in refused)
    clock.now += lim.min_sweep_seconds
    assert lim.acquire("new") > 0  # slice 2: still busy keys only
    clock.now += lim.min_sweep_seconds
    assert lim.acquire("new") == 0  # slice 3 reaches "light", now idle: dropped
    assert "light" not in lim._buckets


def test_a_key_added_mid_round_still_bounds_the_rounds_horizon():
    clock = _Clock()
    lim = TokenBucketLimiter(
        Rate(10, 100), max_keys=4, on_overflow="deny", sweep_batch=2, clock=clock
    )
    t0 = clock.now
    lim.acquire("idle")  # one hit: idle again after 10 s
    for key in ("busy-0", "busy-1", "busy-2"):  # drained: busy for ~100 s
        for _ in range(10):
            lim.acquire(key)
    clock.now = t0 + 10
    assert lim.acquire("light") == 0  # slice 1 drops "idle"; "light" idle by t0 + 20
    clock.now = t0 + 11
    assert lim.acquire("new") > 0  # slice 2 ends the round: busy keys only
    clock.now = t0 + 21  # a new round at "light"'s horizon, not at t0 + 100
    assert lim.acquire("new") == pytest.approx(lim.min_sweep_seconds)  # 2 busy keys
    clock.now += lim.min_sweep_seconds
    assert lim.acquire("new") == 0  # its second slice reaches "light": swept


@pytest.mark.parametrize("cls", [TokenBucketLimiter, SlidingWindowLimiter])
def test_a_limiter_refilled_after_an_emptying_sweep_still_sweeps(cls):
    clock = _Clock()
    lim = cls(Rate(1, 10), max_keys=2, on_overflow="deny", clock=clock)
    lim.acquire("a"), lim.acquire("b")
    clock.now += 20
    assert lim.acquire("c") == 0  # the sweep drops both idle keys
    assert lim.acquire("d") == 0
    clock.now += 20
    assert lim.acquire("e") == 0  # "c" and "d" are idle: swept, not refused forever


@pytest.mark.parametrize(
    "bad", [{"max_keys": 0}, {"on_overflow": "drop"}, {"sweep_batch": 0}]
)
@pytest.mark.parametrize("cls", [TokenBucketLimiter, SlidingWindowLimiter])
def test_in_memory_limiters_validate_their_bound_options(cls, bad):
    with pytest.raises(ValueError):
        cls(Rate(1, 1), **bad)


def test_redis_on_error_deny_refuses_until_redis_is_retried(caplog):
    now = [0.0]
    lim = RedisLimiter(
        _FakeRedis(fail=True),
        Rate(5, 60),
        on_error="deny",
        retry_seconds=5,
        clock=lambda: now[0],
    )
    with caplog.at_level(logging.WARNING, logger="enlace.ratelimit"):
        assert lim.acquire("k") == pytest.approx(5.0)
        now[0] = 2.0
        assert lim.acquire("k") == pytest.approx(3.0)
    assert "refusing every request" in caplog.text


def test_redis_on_error_deny_with_no_retry_delay_still_refuses():
    lim = RedisLimiter(
        _FakeRedis(fail=True), Rate(5, 60), on_error="deny", retry_seconds=0
    )
    assert lim.acquire("k") == 60


def test_redis_on_error_allow_admits_everything():
    lim = RedisLimiter(_FakeRedis(fail=True), Rate(1, 60), on_error="allow")
    assert all(lim.allow("k") for _ in range(5))


def test_redis_on_error_is_validated():
    with pytest.raises(ValueError, match="on_error"):
        RedisLimiter(_FakeRedis(), Rate(1, 60), on_error="ignore")


def test_an_async_redis_client_is_refused_up_front():
    class _AsyncRedis:
        async def execute_command(self, *args):  # pragma: no cover - never awaited
            return 1

        def pipeline(self):  # pragma: no cover
            return None

    with pytest.raises(TypeError, match="synchronous redis client"):
        RedisLimiter(_AsyncRedis(), Rate(1, 60))


def test_a_key_admitted_after_a_sweep_lowers_the_sweep_horizon():
    clock = _Clock()
    lim = TokenBucketLimiter(Rate(10, 100), max_keys=3, on_overflow="deny", clock=clock)
    t0 = clock.now
    for _ in range(10):
        lim.acquire("a")
        lim.acquire("b")
    lim.acquire("c")  # one hit: idle again after 10 s
    clock.now = t0 + 20
    assert lim.acquire("d") == 0  # the sweep drops "c"; "d" is idle by t0 + 30
    clock.now = t0 + 35
    assert lim.acquire("e") == 0  # "d" is idle: swept, not refused until t0 + 100


# --- MappingSlidingWindowLimiter (#111) ----------------------------------------


class _Clock:
    def __init__(self, now: float = 0.0):
        self.now = now

    def __call__(self) -> float:
        return self.now


def test_mapping_limiter_counts_refused_hits_and_waits_for_the_window():
    from enlace.ratelimit import MappingSlidingWindowLimiter, Rate

    clock = _Clock()
    lim = MappingSlidingWindowLimiter(Rate(2, 60), clock=clock)
    assert [lim.acquire("k") for _ in range(2)] == [0.0, 0.0]
    clock.now = 10.0
    assert lim.acquire("k") == pytest.approx(50.0)  # the hit at 0 leaves at 60
    clock.now = 59.0
    # Still hammering: the refused hit at 10 counts, so the wait moves on.
    assert lim.acquire("k") == pytest.approx(11.0)
    clock.now = 70.0  # the window (10, 70] holds only the hit at 59
    assert lim.acquire("k") == 0.0
    clock.now = 71.0
    # Refused, and recorded: of the hits 59, 70, 71 only one may stay in the
    # window, so the wait runs until 70 leaves, at 130.
    assert lim.acquire("k") == pytest.approx(59.0)


def test_mapping_limiter_shares_one_count_through_one_store():
    """Two limiters over one store stand for two worker processes."""
    from enlace.ratelimit import MappingSlidingWindowLimiter, Rate

    store: dict = {}
    clock = _Clock()
    a = MappingSlidingWindowLimiter(Rate(3, 60), store, clock=clock)
    b = MappingSlidingWindowLimiter(Rate(3, 60), store, clock=clock)
    assert [a.allow("k"), b.allow("k"), a.allow("k"), b.allow("k")] == [
        True,
        True,
        True,
        False,
    ]
    assert a.allow("other")


def test_mapping_limiter_keeps_rates_apart_in_one_store():
    from enlace.ratelimit import MappingSlidingWindowLimiter, Rate

    store: dict = {}
    clock = _Clock()
    hourly = MappingSlidingWindowLimiter(Rate(1, 3600), store, clock=clock)
    burst = MappingSlidingWindowLimiter(Rate(1, 60), store, clock=clock)
    named = MappingSlidingWindowLimiter(Rate(1, 60), store, namespace="x", clock=clock)
    assert hourly.allow("k") and burst.allow("k") and named.allow("k")
    assert len(store) == 3
    assert not any("k" in key for key in store)  # keys are hashed


def test_mapping_limiter_stores_at_most_limit_hits_per_key():
    from enlace.ratelimit import MappingSlidingWindowLimiter, Rate

    store: dict = {}
    lim = MappingSlidingWindowLimiter(Rate(3, 60), store, clock=_Clock())
    for _ in range(50):
        lim.acquire("k")
    assert [len(v) for v in store.values()] == [3]


def test_mapping_limiter_sweeps_only_its_own_stale_keys():
    from enlace.ratelimit import MappingSlidingWindowLimiter, Rate

    store: dict = {"foreign": [0.0]}
    clock = _Clock()
    other = MappingSlidingWindowLimiter(Rate(1, 3600), store, clock=clock)
    other.acquire("long")
    lim = MappingSlidingWindowLimiter(Rate(1, 60), store, clock=clock, sweep_every=3)
    lim.acquire("old")
    clock.now = 100.0
    lim.acquire("new")
    lim.acquire("new")  # third call: sweeps
    assert lim.store_key("old") not in store
    assert lim.store_key("new") in store
    assert other.store_key("long") in store and "foreign" in store


def test_mapping_limiter_survives_a_damaged_or_unwritable_store():
    from enlace.ratelimit import MappingSlidingWindowLimiter, Rate

    lim = MappingSlidingWindowLimiter(Rate(1, 60), clock=_Clock())
    lim.store[lim.store_key("k")] = "garbage"
    assert lim.allow("k")

    class ReadOnly(dict):
        def __setitem__(self, key, value):
            raise OSError("read-only")

    stuck = MappingSlidingWindowLimiter(Rate(1, 60), ReadOnly(), clock=_Clock())
    assert stuck.allow("k") and stuck.allow("k")  # admits rather than 500s

    class Unlistable(dict):
        def __iter__(self):
            raise OSError("cannot list")

    blind = MappingSlidingWindowLimiter(
        Rate(1, 60), Unlistable(), clock=_Clock(), sweep_every=1
    )
    assert blind.allow("k") and not blind.allow("k")  # counts; skips the sweep

    lim.store[lim.store_key("j")] = [float("inf"), True, float("nan"), "x"]
    assert lim.allow("j")  # junk entries are ignored, never an infinite wait


def test_mapping_limiter_sweeps_every_stale_key_over_time():
    """The sweep resumes where it stopped, so live keys early on never shield
    stale ones further along."""
    from enlace.ratelimit import MappingSlidingWindowLimiter, Rate

    clock = _Clock()
    lim = MappingSlidingWindowLimiter(
        Rate(1, 60), clock=clock, sweep_every=1, sweep_limit=10
    )
    for i in range(50):
        lim.store[lim.store_key(f"stale{i}")] = [0.0]
    clock.now = 1000.0
    for _ in range(10):
        lim.acquire("live")
    assert list(lim.store) == [lim.store_key("live")]


def test_mapping_limiter_refuses_a_namespace_unfit_for_keys():
    from enlace.ratelimit import MappingSlidingWindowLimiter, Rate

    with pytest.raises(ValueError, match="namespace"):
        MappingSlidingWindowLimiter(Rate(1, 60), namespace="../x")


def test_mapping_limiter_blocks_only_with_a_store():
    from enlace.ratelimit import MappingSlidingWindowLimiter, Rate

    assert MappingSlidingWindowLimiter(Rate(1, 60)).blocking is False
    assert MappingSlidingWindowLimiter(Rate(1, 60), {}).blocking is True


def test_mapping_limiter_plugs_into_the_middleware_seam():
    from enlace.ratelimit import MappingSlidingWindowLimiter

    store: dict = {}
    inner = FastAPI()

    @inner.post("/attempts")
    def attempts():
        return {"ok": True}

    rules = rules_for_app("a", "/api/a", {"POST /attempts": "2/minute"})
    outer = FastAPI()
    outer.mount("/api/a", inner)
    client = TestClient(
        RateLimitMiddleware(
            outer,
            rules=rules,
            make_limiter=lambda rate: MappingSlidingWindowLimiter(rate, store),
        )
    )
    codes = [client.post("/api/a/attempts").status_code for _ in range(3)]
    assert codes == [200, 200, 429]
