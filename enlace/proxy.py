"""Lightweight ASGI reverse proxy for process and external backends.

Forwards HTTP requests to an upstream server, stripping the mount prefix
from the path.  Uses ``httpx`` when available, falling back to a stdlib
implementation for simple cases.

This module is lazy-loaded: it only imports ``httpx`` when a proxy ASGI
app is actually instantiated, so the dependency remains optional.

What the credential filters do and do not contain: they keep the platform's
cookies and CSRF header away from an upstream *server*, and keep an upstream
from setting platform cookies or sending origin-wide headers
(``PLATFORM_UNSAFE_RESPONSE_HEADERS``). They do not try to stop an upstream
from *navigating* a visitor elsewhere on the origin: a ``Location`` or
``Refresh`` pointing at ``/auth/...`` is passed through. A redirect is only a
top-level GET navigation, which any page on any site can already cause (with
the visitor's SameSite=Lax cookies attached), and a proxied app's own pages are
served on the platform origin, one ``location.href = ...`` away from the same
thing. So the platform's GET routes must be safe to navigate to on their own
(the POST ones need CSRF); filtering these headers would only look like a
boundary.
"""

import asyncio
import logging
import re
from pathlib import Path
from typing import Callable, Iterable, Mapping, Optional, Union
from urllib.parse import quote, unquote, urlsplit

from enlace.util import path_under

logger = logging.getLogger(__name__)

#: Cookies the platform itself sets on its own origin -- enlace_auth's defaults
#: (``AuthConfig.session_cookie_name``, ``CSRFMiddleware`` cookie name, the
#: social-login ``enlace_oauth_state`` cookie, the self-service sign-up's
#: ``enlace_signup`` nonce, and the per-app ``shared_auth_<app>`` cookies).
#: Keep in sync with enlace_auth. They are credentials for *this* platform and
#: must never reach an upstream that is not part of it, nor be set by one.
PLATFORM_COOKIE_NAMES = (
    "enlace_session",
    "enlace_csrf",
    "enlace_oauth_state",
    "enlace_signup",
)
PLATFORM_COOKIE_PREFIXES = ("shared_auth_",)

#: Request headers carrying platform credentials, withheld from proxied
#: upstreams (the CSRF double-submit token pairs with ``enlace_csrf``).
PLATFORM_CREDENTIAL_REQUEST_HEADERS = ("x-csrf-token",)

#: Response headers a proxied upstream may not send on the platform origin:
#: ``Clear-Site-Data`` could wipe the platform's cookies/storage, and
#: ``Service-Worker-Allowed`` could let a script under the app's prefix
#: register a service worker controlling the whole origin.
PLATFORM_UNSAFE_RESPONSE_HEADERS = ("clear-site-data", "service-worker-allowed")

# Original names, kept for importers: external mode was the first user.
EXTERNAL_DROP_REQUEST_HEADERS = PLATFORM_CREDENTIAL_REQUEST_HEADERS
EXTERNAL_DROP_RESPONSE_HEADERS = PLATFORM_UNSAFE_RESPONSE_HEADERS

CookieFilter = Callable[[str], bool]  # cookie name -> forward it?


def platform_cookie_filter(
    *,
    names: Iterable[str] = PLATFORM_COOKIE_NAMES,
    prefixes: Iterable[str] = PLATFORM_COOKIE_PREFIXES,
) -> CookieFilter:
    """Return a filter that keeps every cookie except the platform's own.

    Used for every proxied app (``mode="external"`` and ``mode="process"``): an
    upstream has no business seeing a visitor's platform session, and must not
    be able to set (overwrite) one on the platform's origin either.

    Names match case-insensitively. Browsers and Starlette keep cookie names
    case-sensitive, so ``Enlace_Session`` is a different cookie today, but a
    case-variant of a platform name has no legitimate use and would become a
    shadow the day any reader matched names loosely.

    >>> keep = platform_cookie_filter()
    >>> [keep(n) for n in ("theme", "Enlace_Session", "SHARED_AUTH_x")]
    [True, False, False]
    """
    names = frozenset(n.casefold() for n in names)
    prefixes = tuple(p.casefold() for p in prefixes)

    def keep(name: str) -> bool:
        folded = name.casefold()
        return not (folded in names or folded.startswith(prefixes))

    return keep


def platform_cookie_names(platform=None) -> tuple[str, ...]:
    """The platform's own cookie names, honouring a custom session cookie name.

    ``[auth]`` is opaque to enlace core (enlace_auth owns its schema), so this
    reads only the one key that renames a platform cookie.

    >>> from types import SimpleNamespace
    >>> platform_cookie_names(SimpleNamespace(auth={"session_cookie_name": "s"}))[-1]
    's'
    """
    auth = getattr(platform, "auth", None) or {}
    custom = auth.get("session_cookie_name") if isinstance(auth, dict) else None
    return PLATFORM_COOKIE_NAMES + ((custom,) if custom else ())


def platform_proxy_filters(platform=None, *, forward_credentials: bool = False) -> dict:
    """:func:`make_proxy_app` keyword arguments that keep platform credentials home.

    The one policy for every proxied app, whatever runs it (an external server,
    a local process, a container from ``enlace_docker``): the upstream does not
    see the visitor's platform cookies or ``X-CSRF-Token`` unless the caller
    passes *forward_credentials* (process and docker modes pass an app's
    ``forward_platform_credentials``; external mode never does), and it may
    never set a platform cookie or send :data:`PLATFORM_UNSAFE_RESPONSE_HEADERS`,
    whatever it is granted.

    >>> filters = platform_proxy_filters()
    >>> filters["cookie_filter"]("enlace_session"), filters["cookie_filter"]("theme")
    (False, True)
    >>> platform_proxy_filters(forward_credentials=True)["cookie_filter"] is None
    True
    """
    platform_cookies = platform_cookie_filter(names=platform_cookie_names(platform))
    return dict(
        cookie_filter=None if forward_credentials else platform_cookies,
        set_cookie_filter=platform_cookies,
        drop_request_headers=(
            () if forward_credentials else PLATFORM_CREDENTIAL_REQUEST_HEADERS
        ),
        drop_response_headers=PLATFORM_UNSAFE_RESPONSE_HEADERS,
    )


def _filter_cookie_header(value: str, keep: CookieFilter) -> str:
    """Drop the cookies *keep* rejects from a request ``Cookie`` header value."""
    parts = []
    for part in value.split(";"):
        name = part.split("=", 1)[0].strip()
        if name and keep(name):
            parts.append(part.strip())
    return "; ".join(parts)


def _set_cookie_allowed(value: str, keep: CookieFilter) -> bool:
    """Whether a ``Set-Cookie`` header value may pass *keep*.

    A nameless cookie (``=enlace_session=x`` or a bare value) is refused
    outright: browsers send such a cookie as its bare value, so
    ``=enlace_session=x`` reaches the server as ``enlace_session=x`` and would
    shadow the real one.
    """
    pair = value.split(";", 1)[0]
    if "=" not in pair:
        return False
    name = pair.split("=", 1)[0].strip()
    return bool(name) and keep(name)


#: A path as it may travel on the wire: RFC 3986 ``pchar`` and ``/``, with every
#: ``%`` starting a two-digit escape. Anything else is not forwarded verbatim.
_WIRE_PATH = re.compile(r"(?:[A-Za-z0-9\-._~!$&'()*+,;=:@/]|%[0-9A-Fa-f]{2})*")

#: Characters :func:`quote` leaves alone when re-encoding a decoded path:
#: ``pchar`` minus ``%``, so ``%``, ``?``, ``#`` and spaces are escaped.
_PATH_SAFE = "/!$&'()*+,;=:@-._~"


def _upstream_path(scope, strip_prefix: str = "") -> str:
    """The path to forward, percent-encoded as the client sent it (enlace#74).

    ASGI servers hand ``scope["path"]`` over *decoded*, so building the upstream
    URL from it changes the request: ``a%2Fb`` arrives as ``a/b``, ``a%3Fb``
    moves ``b`` into the query, and ``100%25`` becomes a bare ``%``. The bytes
    the client sent are in ``scope["raw_path"]``, so the remainder after the
    mount prefix is taken from there. That happens only when the raw path
    provably *is* the decoded one: its leading segments decode to exactly
    ``strip_prefix``, the rest decodes to exactly the decoded remainder, and it
    is well-formed on the wire. Otherwise the decoded remainder is re-quoted,
    which keeps ``%``, ``?`` and ``#`` inside the path.

    A remainder with a ``.`` or ``..`` segment (decoded, so ``%2E%2E`` counts)
    is also re-quoted. httpx then resolves the dot segments, as it always
    did, rather than handing an escaped ``..`` to the upstream to decode.

    The result always starts with ``/``. Concatenated onto the upstream's base
    URL it can only name a path on that host, never a different authority
    (``/api/x@evil`` must not become ``http://127.0.0.1:9100@evil``).

    >>> scope = {"path": "/api/x/a/b", "raw_path": b"/api/x/a%2Fb"}
    >>> _upstream_path(scope, "/api/x")
    '/a%2Fb'
    >>> _upstream_path({"path": "/api/x/100%"}, "/api/x")
    '/100%25'
    >>> dots = {"path": "/api/x/../y", "raw_path": b"/api/x/%2E%2E/y"}
    >>> _upstream_path(dots, "/api/x")
    '/../y'
    """
    path = scope.get("path") or "/"
    prefix = strip_prefix.rstrip("/")
    if prefix and path_under(prefix, path):
        remainder = path[len(prefix) :]
    else:  # not under the prefix segment-wise (no Mount routes this): forward as is
        remainder, prefix = path, ""
    if not remainder.startswith("/"):
        remainder = "/" + remainder

    if any(seg in (".", "..") for seg in remainder.split("/")):
        return quote(remainder, safe=_PATH_SAFE, errors="replace")

    raw = scope.get("raw_path")
    if isinstance(raw, (bytes, bytearray)):
        raw_s = bytes(raw).decode("latin-1")
        n = len(prefix.split("/")) if prefix else 1
        parts = raw_s.split("/")
        if [unquote(p) for p in parts[:n]] == (prefix.split("/") if prefix else [""]):
            raw_rest = "/" + "/".join(parts[n:])
            # Strict: an escape that is not UTF-8 (%FF, overlong %C0%AE) is
            # not forwarded as is. The server decoded it to U+FFFD, so the dot
            # check above never saw it, and a lenient upstream might read an
            # overlong form as "." (review of #82).
            try:
                decoded = unquote(raw_rest, errors="strict")
            except UnicodeDecodeError:
                decoded = None
            if _WIRE_PATH.fullmatch(raw_rest) and decoded == remainder:
                return raw_rest
    return quote(remainder, safe=_PATH_SAFE, errors="replace")


#: A header value for :func:`make_proxy_app`'s *add_request_headers*: a literal
#: string, or a ``Path`` whose (stripped) text is read on every request.
HeaderValue = Union[str, Path]

#: Methods that do not change state; never refused by *refuse_cross_site_writes*.
_SAFE_METHODS = frozenset({"GET", "HEAD", "OPTIONS"})


def _read_header_value(value: HeaderValue) -> Optional[str]:
    """The header value to add, or ``None`` if it is not usable right now.

    A ``Path`` is read at call time (so a rotated token needs no restart). A
    missing, unreadable or empty file, or a value that would split the header
    (CR, LF, NUL), is unusable.
    """
    if isinstance(value, Path):
        try:
            value = value.expanduser().read_text(encoding="utf-8").strip()
        except (OSError, UnicodeDecodeError):
            return None
    if not value or not value.isascii() or not value.isprintable():
        return None  # empty, or would split/corrupt the header (CR, LF, NUL...)
    return value


def _path_allowed(path: str, routes: tuple[tuple[str, ...], ...]) -> bool:
    """Whether the forwarded *path* lies under one of *routes* (segment prefixes).

    Matched on the path as the upstream will receive it. Every segment is
    percent-decoded once; a segment that decodes to ``.``, ``..`` or to
    something holding ``/``, ``\\`` or NUL is refused, since the upstream (or
    httpx) could read it as a different path than the one matched here.

    >>> routes = (("health",), ("api", "turn"))
    >>> [_path_allowed(p, routes) for p in
    ...  ("/health", "/health/x", "/healthz", "/api/turn", "/api/x", "/%68ealth",
    ...   "/health/../admin", "/a%2Fb", "/")]
    [True, True, False, True, False, True, False, False, False]
    """
    segments = []
    for raw in path.split("/")[1:]:
        seg = unquote(raw, errors="replace")
        # ";" (path parameters a Java upstream drops) and a "%" left after one
        # decode (double encoding) could name another path upstream.
        if seg in (".", "..") or any(c in seg for c in "/\\\0;%"):
            return False
        segments.append(seg)
    return any(tuple(segments[: len(r)]) == r for r in routes)


def _cross_site_write(scope, headers: Mapping[str, str]) -> bool:
    """Whether a state-changing request is one a browser says came from elsewhere.

    ``Sec-Fetch-Site`` decides when present: only ``same-origin`` and ``none``
    (user-initiated) pass; ``same-site`` is another origin and is refused, as is
    any value not known. Without it, an ``Origin`` header must name the
    request's own ``Host`` (scheme is not compared, and ``Host`` is the
    client's word, so this does not stop DNS rebinding; pair it with a
    trusted-hosts check where the gateway is reachable on localhost); ``Origin:
    null`` is refused. With neither, the
    caller is not a browser and passes.

    >>> h = lambda **kw: {k.replace("_", "-"): v for k, v in kw.items()}
    >>> post = {"method": "POST"}
    >>> _cross_site_write(post, h(sec_fetch_site="cross-site"))
    True
    >>> _cross_site_write(post, h(origin="https://a.example", host="a.example"))
    False
    >>> _cross_site_write(post, h(origin="https://evil.example", host="a.example"))
    True
    >>> _cross_site_write({"method": "GET"}, h(sec_fetch_site="cross-site"))
    False
    """
    if scope["method"].upper() in _SAFE_METHODS:
        return False
    site = headers.get("sec-fetch-site")
    if site is not None:
        return site.strip().lower() not in ("same-origin", "none")
    origin = headers.get("origin")
    if origin is None:
        return False
    try:
        netloc = urlsplit(origin.strip()).netloc.lower()
    except ValueError:
        return True
    return not netloc or netloc != headers.get("host", "").strip().lower()


# Default per-request timeout (seconds) for proxied requests. Bounds a hung
# upstream so a stuck app can't tie up the gateway indefinitely.
_DEFAULT_TIMEOUT_S = 60.0

#: Upstream connections one proxy (one app, in one gateway worker) may hold at
#: once. A streaming response (SSE, streamable-HTTP MCP) holds one for as long as
#: its client stays; a request beyond the limit waits ``pool_timeout`` for a free
#: one, then gets ``503`` (enlace#159). Per app: ``[http] proxy_max_connections``.
DEFAULT_MAX_UPSTREAM_CONNECTIONS = 100
#: Idle upstream connections kept open for reuse, and for how long (seconds).
DEFAULT_MAX_KEEPALIVE_CONNECTIONS = 20
DEFAULT_KEEPALIVE_EXPIRY_S = 5.0
#: Seconds a request waits for a free upstream connection before ``503``. Short,
#: so a full pool answers at once rather than hanging every caller for the
#: request timeout. Per app: ``[http] proxy_pool_timeout``.
DEFAULT_POOL_TIMEOUT_S = 5.0
#: ``Retry-After`` (seconds) on the ``503`` a full pool answers.
_POOL_FULL_RETRY_AFTER_S = 1
#: A full pool is logged at most once per this many seconds per proxy, with the
#: count of requests it refused since, so retrying clients cannot flood the log.
_POOL_FULL_LOG_INTERVAL_S = 10.0


def _request_timeout(
    accept: str, base: float, *, pool: Optional[float] = None
) -> Optional[dict]:
    """Per-request httpx timeout override (for ``request.extensions['timeout']``).

    Long-lived streams must **not** be killed by the read timeout: a
    live-but-idle Server-Sent-Events stream sends nothing for stretches, so a
    finite read timeout would drop the connection after ``base`` seconds and
    push the client into an endless reconnect loop. ``EventSource`` always
    sends ``Accept: text/event-stream``; for those we disable only the read
    timeout (connect / write / pool stay bounded). Non-streaming requests get
    ``None`` here — they use the client's default bounded timeout.

    Returns a timeout dict in httpx's ``request.extensions['timeout']`` shape,
    or ``None`` to leave the client default in place. *pool* is the wait for a
    free upstream connection (default: *base*).
    """
    if _accepts_event_stream(accept):
        pool = base if pool is None else pool
        return {"connect": base, "read": None, "write": base, "pool": pool}
    return None


def _accepts_event_stream(accept: str) -> bool:
    """Whether an ``Accept`` header lists ``text/event-stream`` anywhere.

    Streamable-HTTP MCP clients POST with ``application/json, text/event-stream``
    and may get an event stream back.

    >>> _accepts_event_stream("application/json, Text/Event-Stream; q=0.9")
    True
    >>> _accepts_event_stream("application/json")
    False
    """
    return any(
        part.split(";", 1)[0].strip().lower() == "text/event-stream"
        for part in accept.split(",")
    )


class _PlatformDefault:
    """The type of :data:`PLATFORM_DEFAULT`: "apply the platform's policy"."""

    def __repr__(self) -> str:
        return "PLATFORM_DEFAULT"


#: Default of :func:`make_proxy_app`'s four filters: the platform's policy
#: (:func:`platform_proxy_filters`). Pass ``None`` to opt out explicitly.
PLATFORM_DEFAULT = _PlatformDefault()


#: The ``Content-Security-Policy`` the proxy adds to a document it serves for an app
#: with ``sandbox_html``: an opaque origin (the page cannot read ``enlace_csrf`` or
#: make a credentialed same-origin request to ``/auth/*`` or another app), but
#: scripts, forms and pop-ups still work. An app whose pages need same-origin
#: cookies or ``localStorage`` stops working under it, which is why it is opt-in
#: (``app.toml``: ``sandbox_html = true``).
SANDBOX_CSP = "sandbox allow-scripts allow-forms allow-popups"

#: Content types a browser never renders as a script-capable document, and so need no
#: sandbox. Everything else is sandboxed: a type this list does not know (``text/xml``,
#: any ``+xml``, an invalid or missing one a browser may sniff as html, ``multipart/
#: x-mixed-replace``) is treated as a document, so a new document type fails safe.
_NON_DOCUMENT_PREFIXES = ("audio/", "video/", "font/")
_NON_DOCUMENT_TYPES = frozenset(
    {
        "application/json",
        "application/javascript",
        "text/javascript",
        "text/css",
        "text/csv",
        "application/octet-stream",
        "application/pdf",
        "application/wasm",
        "application/zip",
        "application/x-ndjson",
        "text/event-stream",
        "image/png",
        "image/jpeg",
        "image/gif",
        "image/webp",
        "image/avif",
        "image/x-icon",
        "image/vnd.microsoft.icon",
    }
)


def _is_document(content_types) -> bool:
    """Whether a response may render as a script-capable page (so it is sandboxed).

    *content_types* is every ``Content-Type`` header value of the response (a browser
    may use any of several), and the answer is ``True`` unless each one is a type
    that cannot be a document. None at all, or a malformed one, is a document.

    >>> _is_document(["text/HTML; charset=utf-8"]), _is_document([])
    (True, True)
    >>> _is_document(["text/xml"])
    True
    >>> _is_document(["application/json"]), _is_document(["image/PNG", "text/css"])
    (False, False)
    >>> _is_document(["application/json", "text/html"]), _is_document(["image/svg+xml"])
    (True, True)
    """
    values = [v for v in content_types if v and v.strip()]
    if not values:
        return True
    return not all(_never_a_document(v) for v in values)


def _never_a_document(value: str) -> bool:
    mime = value.split(";", 1)[0].strip().lower()
    return mime in _NON_DOCUMENT_TYPES or mime.startswith(_NON_DOCUMENT_PREFIXES)


def _both(first: CookieFilter, second: CookieFilter) -> CookieFilter:
    """A cookie filter passing a name only when both *first* and *second* do."""
    return lambda name: first(name) and second(name)


def make_proxy_app(
    *,
    upstream: str,
    strip_prefix: str = "",
    cookie_filter: Union[CookieFilter, None, _PlatformDefault] = PLATFORM_DEFAULT,
    set_cookie_filter: Union[CookieFilter, None, _PlatformDefault] = PLATFORM_DEFAULT,
    drop_request_headers: Union[
        Iterable[str], None, _PlatformDefault
    ] = PLATFORM_DEFAULT,
    drop_response_headers: Union[
        Iterable[str], None, _PlatformDefault
    ] = PLATFORM_DEFAULT,
    add_request_headers: Optional[Mapping[str, HeaderValue]] = None,
    routes: Optional[Iterable[str]] = None,
    refuse_cross_site_writes: bool = False,
    sandbox_html: bool = False,
    platform=None,
    max_connections: Optional[int] = None,
    max_keepalive_connections: Optional[int] = None,
    keepalive_expiry: Optional[float] = None,
    pool_timeout: Optional[float] = None,
):
    """Create an ASGI app that proxies requests to *upstream*.

    Args:
        upstream: Base URL of the upstream server (e.g. ``http://127.0.0.1:9100``).
        strip_prefix: Route prefix to strip before forwarding
            (e.g. ``/api/blog`` → upstream receives ``/``).
        cookie_filter: ``name -> bool``; request cookies it rejects are not
            forwarded and upstream ``Set-Cookie`` headers naming them are
            dropped. Unset (:data:`PLATFORM_DEFAULT`): the platform's cookies
            stay home (:func:`platform_proxy_filters`). ``None``: forward all
            cookies, an explicit opt-out. See :func:`platform_cookie_filter`.
        set_cookie_filter: the filter for upstream ``Set-Cookie`` alone, when
            it must differ from *cookie_filter* (an app trusted to read the
            platform session is still not allowed to set it). Unset: the
            platform's rule, and a given *cookie_filter* as well, so upstream
            never sets a platform cookie. ``None``: use *cookie_filter*
            alone (unfiltered when that is ``None`` too).
        drop_request_headers / drop_response_headers: header names
            (case-insensitive) never forwarded upstream / never passed back
            to the client. Unset: the platform's lists
            (:data:`PLATFORM_CREDENTIAL_REQUEST_HEADERS`,
            :data:`PLATFORM_UNSAFE_RESPONSE_HEADERS`); ``None``: none. A list
            you give *replaces* the request list (so ``()`` forwards the
            credential headers) and *adds to* the response list (the
            origin-wide headers are never let through by a custom list).
            :func:`platform_proxy_filters` gives all four filters as every
            enlace strategy applies them, with its *forward_credentials*
            switch and the platform's renamed session cookie.
        add_request_headers: ``{name: value}`` headers the proxy adds, for an
            upstream that wants a token the browser must never hold. A ``str``
            is sent as is; a ``Path`` is read on every request (so a rotated
            token needs no restart). Added *after* the incoming headers are
            filtered, replacing any header of that name the client sent. If a
            file is missing, unreadable or empty the request is answered
            ``503`` and is **not** forwarded without the header.
        routes: path prefixes (``"health"``, ``"api/turn"``; whole segments,
            relative to *strip_prefix*) that are forwarded; any other path
            gets ``404`` at the proxy. ``None`` (default) forwards all. Dot
            segments and encoded slashes are refused, not normalised.
        sandbox_html: add ``Content-Security-Policy: sandbox`` (:data:`SANDBOX_CSP`) and
            ``X-Content-Type-Options: nosniff`` to every response that may render as a
            page (all but a list of known non-document types, judged on every
            ``Content-Type`` it carries), so a page the upstream serves runs in an
            opaque origin: it cannot read the platform's ``enlace_csrf`` cookie or call
            ``/auth/*`` and other apps with the visitor's credentials. Off by default
            (it breaks pages that rely on same-origin cookies or ``localStorage``); an
            upstream's own CSP still applies as well, and a page a browser cached
            before the switch stays unsandboxed until it expires.
        platform: the :class:`~enlace.base.PlatformConfig`, so that a renamed
            session cookie (``[auth] session_cookie_name``) is a platform cookie
            to the default filters too. Pass it when the platform has one.
        refuse_cross_site_writes: answer ``403`` to a ``POST``/``PUT``/``PATCH``
            /``DELETE`` that the browser marks as coming from another site
            (``Sec-Fetch-Site``, else ``Origin`` against ``Host``).
            Requests with neither header (non-browser callers) pass.
        max_connections / max_keepalive_connections / keepalive_expiry: the
            upstream connection pool (per proxy, so per app and gateway worker).
            ``None``: :data:`DEFAULT_MAX_UPSTREAM_CONNECTIONS`,
            :data:`DEFAULT_MAX_KEEPALIVE_CONNECTIONS` (at most *max_connections*),
            :data:`DEFAULT_KEEPALIVE_EXPIRY_S`.
        pool_timeout: seconds a request waits for a free upstream connection
            before it is answered ``503`` with ``Retry-After`` (and a WARNING is
            logged). ``None``: :data:`DEFAULT_POOL_TIMEOUT_S`.

    A streamed response is relayed only while its client is connected: when the
    client goes away, the upstream request is cancelled and its connection freed,
    so abandoned event streams cannot fill the pool (enlace#159).

    Returns:
        An ASGI callable.
    """
    for name, value in (
        ("drop_request_headers", drop_request_headers),
        ("drop_response_headers", drop_response_headers),
    ):
        if isinstance(value, str):
            raise TypeError(f"{name} must be an iterable of names, not one string")
    platform = platform_proxy_filters(platform)
    given = cookie_filter is not PLATFORM_DEFAULT
    if cookie_filter is PLATFORM_DEFAULT:
        cookie_filter = platform["cookie_filter"]
    if set_cookie_filter is PLATFORM_DEFAULT:
        # The platform's floor always applies: upstream never sets a platform
        # cookie, whatever visitor cookies are forwarded or a given filter allows.
        floor, mine = platform["set_cookie_filter"], cookie_filter
        set_cookie_filter = floor if not given or mine is None else _both(floor, mine)
    if drop_request_headers is PLATFORM_DEFAULT:
        drop_request_headers = platform["drop_request_headers"]
    if drop_response_headers is PLATFORM_DEFAULT:
        drop_response_headers = platform["drop_response_headers"]
    elif drop_response_headers is not None:
        # A custom list adds to the headers that may never reach the origin.
        drop_response_headers = (
            *PLATFORM_UNSAFE_RESPONSE_HEADERS,
            *drop_response_headers,
        )
    return _HttpxProxy(
        upstream=upstream,
        strip_prefix=strip_prefix,
        cookie_filter=cookie_filter,
        set_cookie_filter=set_cookie_filter,
        drop_request_headers=drop_request_headers or (),
        drop_response_headers=drop_response_headers or (),
        add_request_headers=add_request_headers,
        routes=routes,
        refuse_cross_site_writes=refuse_cross_site_writes,
        sandbox_html=sandbox_html,
        max_connections=max_connections,
        max_keepalive_connections=max_keepalive_connections,
        keepalive_expiry=keepalive_expiry,
        pool_timeout=pool_timeout,
    )


class _HttpxProxy:
    """Pure-ASGI reverse proxy backed by ``httpx.AsyncClient``.

    The request body is streamed to the upstream as it arrives, so a slow upload holds
    one upstream connection (of ``max_connections``) for as long as the client takes
    to send it, and the body cap (``enlace.body_limit``) fires mid-stream. Once the
    body is in, the proxy watches for the client's ``http.disconnect`` and cancels the
    upstream exchange when it comes: ASGI servers drop a ``send`` to a gone client
    without an error, so without the watch an idle event stream would hold its
    upstream connection forever.
    """

    def __init__(
        self,
        *,
        upstream: str,
        strip_prefix: str = "",
        timeout: float = _DEFAULT_TIMEOUT_S,
        cookie_filter: Optional[CookieFilter] = None,
        set_cookie_filter: Optional[CookieFilter] = None,
        drop_request_headers: Iterable[str] = (),
        drop_response_headers: Iterable[str] = (),
        add_request_headers: Optional[Mapping[str, HeaderValue]] = None,
        routes: Optional[Iterable[str]] = None,
        refuse_cross_site_writes: bool = False,
        sandbox_html: bool = False,
        max_connections: Optional[int] = None,
        max_keepalive_connections: Optional[int] = None,
        keepalive_expiry: Optional[float] = None,
        pool_timeout: Optional[float] = None,
    ):
        self._sandbox_html = sandbox_html
        self.max_connections = (
            DEFAULT_MAX_UPSTREAM_CONNECTIONS
            if max_connections is None
            else max_connections
        )
        if self.max_connections < 1:
            raise ValueError(f"max_connections must be >= 1, not {max_connections}")
        self.max_keepalive_connections = min(
            self.max_connections,
            DEFAULT_MAX_KEEPALIVE_CONNECTIONS
            if max_keepalive_connections is None
            else max_keepalive_connections,
        )
        self.keepalive_expiry = (
            DEFAULT_KEEPALIVE_EXPIRY_S if keepalive_expiry is None else keepalive_expiry
        )
        self.pool_timeout = (
            DEFAULT_POOL_TIMEOUT_S if pool_timeout is None else pool_timeout
        )
        if self.pool_timeout <= 0:
            raise ValueError(f"pool_timeout must be > 0, not {pool_timeout}")
        self._pool_full_refused = 0
        self._pool_full_logged_at = float("-inf")
        if isinstance(routes, str):
            raise TypeError("routes must be an iterable of prefixes, not one string")
        self._routes = (
            None
            if routes is None
            else tuple(tuple(r.strip("/").split("/")) for r in routes if r.strip("/"))
        )
        self._add_request = {
            k.lower(): v for k, v in (add_request_headers or {}).items()
        }
        self._refuse_cross_site = refuse_cross_site_writes
        self._drop_request_extra = set(self._add_request)
        self.cookie_filter = cookie_filter
        self.set_cookie_filter = (
            cookie_filter if set_cookie_filter is None else set_cookie_filter
        )
        self._drop_request = (
            {"host", "transfer-encoding", "connection"}
            | {h.lower() for h in drop_request_headers}
            | self._drop_request_extra  # the client never supplies an added header
        )
        self._drop_response = {"transfer-encoding", "connection", "keep-alive"} | {
            h.lower() for h in drop_response_headers
        }
        self.upstream = upstream.rstrip("/")
        self.strip_prefix = strip_prefix
        self.timeout = timeout
        self._client: Optional[object] = None  # lazy httpx.AsyncClient

    async def _get_client(self):
        if self._client is None:
            try:
                import httpx
            except ImportError:
                raise ImportError(
                    "httpx is required for process/external mode proxying. "
                    "Install it with:  pip install enlace[process]"
                ) from None
            self._client = httpx.AsyncClient(
                base_url=self.upstream,
                timeout=httpx.Timeout(self.timeout, pool=self.pool_timeout),
                limits=httpx.Limits(
                    max_connections=self.max_connections,
                    max_keepalive_connections=self.max_keepalive_connections,
                    keepalive_expiry=self.keepalive_expiry,
                ),
                follow_redirects=False,
            )
        return self._client

    async def __call__(self, scope, receive, send):
        if scope["type"] == "websocket":
            # WebSocket proxying deferred to a future release
            await _refuse_websocket(scope, receive, send)
            return
        if scope["type"] != "http":
            return  # e.g. lifespan: the proxy has no startup or shutdown work

        client = await self._get_client()

        # The upstream path, as the client encoded it (see _upstream_path).
        path = _upstream_path(scope, self.strip_prefix)

        if self._routes is not None and not _path_allowed(path, self._routes):
            await _send_error(send, 404, b"Not Found")
            return
        if self._refuse_cross_site and _cross_site_write(
            scope, _first_values(scope.get("headers", []))
        ):
            await _send_error(send, 403, b"Forbidden: cross-site write refused")
            return
        added = {}
        for name, source in self._add_request.items():
            value = _read_header_value(source)
            if value is None:
                await _send_error(
                    send, 503, b"Service Unavailable: upstream is not set up"
                )
                return
            added[name] = value

        query = scope.get("query_string", b"")
        # httpx.Request(url=...) does not apply AsyncClient.base_url (only the
        # convenience methods like client.get/post do). Construct the absolute
        # URL ourselves so requests reach the upstream regardless of scheme.
        url = f"{self.upstream}{path}"
        if query:
            url = f"{url}?{query.decode('latin-1')}"

        # The request body is streamed to the upstream as `receive()` yields it, so the
        # gateway never holds (or re-copies) the whole of it, and the body cap
        # (enlace.body_limit) fires while the upstream is already receiving.
        body_failure: list = []
        body_done = asyncio.Event()  # the disconnect watch may call receive() after it
        first = await _receive_first(receive, body_failure)
        has_body = bool(first.get("body")) or first.get("more_body", False)
        if has_body:
            content = _stream_request_body(first, receive, body_failure, done=body_done)
        else:
            content = b""
            body_done.set()

        # Forward headers (skip hop-by-hop)
        headers = {}
        for key, value in scope.get("headers", []):
            name = key.decode("latin-1").lower()
            if (
                name in self._drop_request
                or name.replace("_", "-") in self._add_request
            ):
                continue  # (an underscore twin maps to the same CGI/WSGI key)
            decoded = value.decode("latin-1")
            if name == "cookie" and self.cookie_filter is not None:
                decoded = _filter_cookie_header(decoded, self.cookie_filter)
                if not decoded:
                    continue
            if name in headers:
                # A repeated field is one field (RFC 9110 §5.3); cookies are
                # joined with "; " because HTTP/2 splits them (RFC 9113 §8.2.3).
                sep = "; " if name == "cookie" else ", "
                decoded = f"{headers[name]}{sep}{decoded}"
            headers[name] = decoded

        headers.update(added)  # after filtering: the client cannot pre-empt it

        import httpx

        request = httpx.Request(
            method=scope["method"],
            url=url,
            headers=headers,
            content=content,
        )

        # SSE / streaming upstreams must not be cut off by the read timeout —
        # see _request_timeout. Override per-request so an idle event stream
        # stays open instead of dropping every `self.timeout` seconds.
        timeout_override = _request_timeout(
            headers.get("accept", ""), self.timeout, pool=self.pool_timeout
        )
        if timeout_override is not None:
            request.extensions["timeout"] = timeout_override

        await _until_disconnect(
            self._exchange(client, request, content, body_failure, send),
            receive,
            body_done,
        )

    def _log_pool_full(self, request) -> None:
        """WARNING for a request refused on a full pool, throttled per proxy."""
        self._pool_full_refused += 1
        now = asyncio.get_running_loop().time()
        if now - self._pool_full_logged_at < _POOL_FULL_LOG_INTERVAL_S:
            return
        logger.warning(
            "proxy to %s: all %d upstream connections busy for %.1fs; answered 503 "
            "to %d request(s) since the last report, latest %s %s",
            self.upstream,
            self.max_connections,
            self.pool_timeout,
            self._pool_full_refused,
            request.method,
            request.url.path,
        )
        self._pool_full_logged_at, self._pool_full_refused = now, 0

    async def _exchange(self, client, request, content, body_failure, send):
        """Send *request* upstream and relay its response to *send*."""
        import httpx

        try:
            try:
                response = await client.send(request, stream=True)
            finally:
                if hasattr(content, "aclose"):
                    await content.aclose()
        except Exception as error:
            if body_failure:
                # `receive` failed (the body cap, a disconnect): that is the answer,
                # not "the upstream is unavailable".
                raise body_failure[0] from None
            if isinstance(error, httpx.PoolTimeout):
                self._log_pool_full(request)
                await _send_error(
                    send,
                    503,
                    b"Service Unavailable: upstream busy, retry shortly",
                    headers=[(b"retry-after", str(_POOL_FULL_RETRY_AFTER_S).encode())],
                )
                return
            await _send_error(send, 502, b"Bad Gateway: upstream unavailable")
            return

        # Stream response back
        try:
            response_headers = [
                (k.encode("latin-1"), v.encode("latin-1"))
                for k, v in response.headers.multi_items()
                if k.lower() not in self._drop_response
                and not (
                    k.lower() == "set-cookie"
                    and self.set_cookie_filter is not None
                    and not _set_cookie_allowed(v, self.set_cookie_filter)
                )
            ]

            if self._sandbox_html and _is_document(
                response.headers.get_list("content-type")
            ):
                response_headers.append(
                    (b"content-security-policy", SANDBOX_CSP.encode())
                )
                if not any(
                    k.lower() == b"x-content-type-options" for k, _ in response_headers
                ):
                    # the sandbox is for what renders as a document: a browser must not
                    # decide a type it was not told
                    response_headers.append((b"x-content-type-options", b"nosniff"))

            await send(
                {
                    "type": "http.response.start",
                    "status": response.status_code,
                    "headers": response_headers,
                }
            )

            async for chunk in response.aiter_bytes():
                await send(
                    {
                        "type": "http.response.body",
                        "body": chunk,
                        "more_body": True,
                    }
                )

            await send(
                {
                    "type": "http.response.body",
                    "body": b"",
                    "more_body": False,
                }
            )
        finally:
            await response.aclose()


class ClientDisconnected(Exception):
    """The client went away before it finished sending its request body."""


async def _wait_for_disconnect(receive, ready: asyncio.Event) -> bool:
    """Wait, once *ready* is set, for the client's ``http.disconnect``.

    True when it came. False when ``receive`` failed or answered anything else:
    after the body a server has nothing else to send, so a ``receive`` that does
    (a middleware replaying a cached body, say) cannot tell, and looping on it
    would spin without yielding. The caller then lets the exchange run its course.
    """
    await ready.wait()
    try:
        message = await receive()
    except Exception:  # noqa: BLE001 -- a server or test harness that can't tell
        return False
    return message.get("type") == "http.disconnect"


async def _until_disconnect(work, receive, ready: asyncio.Event) -> None:
    """Run the coroutine *work*, cancelling it if the client disconnects first.

    The watch starts once *ready* is set (the request body has been read), since
    only one reader may call ``receive``. An exception from *work* propagates as is.
    """
    task = asyncio.ensure_future(work)
    watcher = asyncio.ensure_future(_wait_for_disconnect(receive, ready))
    try:
        await asyncio.wait({task, watcher}, return_when=asyncio.FIRST_COMPLETED)
        if not task.done() and not watcher.result():
            await asyncio.wait({task})  # no way to watch: let the exchange finish
    finally:
        for pending in (task, watcher):
            if not pending.done():
                pending.cancel()
        await asyncio.gather(task, watcher, return_exceptions=True)
    if not task.cancelled():
        task.result()  # re-raise the exchange's own exception, if any


async def _receive_first(receive, failure: list) -> dict:
    """The first ``receive()`` message; a failure is recorded and re-raised."""
    try:
        return await receive()
    except BaseException as error:
        failure.append(error)
        raise


async def _stream_request_body(
    first: dict, receive, failure: list, *, done: Optional[asyncio.Event] = None
):
    """Yield the request body chunk by chunk, starting from the already-read ``first``.

    An exception from ``receive`` (``enlace.body_limit``'s cap, say) is recorded in
    ``failure`` and re-raised, so the caller can tell it from an upstream error. A
    client that disconnects mid-body raises :class:`ClientDisconnected`, so the
    upstream sees a broken request, never a short one that looks complete. *done* is
    set once the stream ends, however it ends: nothing reads ``receive`` here after
    that, so the disconnect watch may (enlace#159).
    """
    try:
        async for chunk in _body_chunks(first, receive, failure):
            yield chunk
    finally:
        if done is not None:
            done.set()


async def _body_chunks(first: dict, receive, failure: list):
    """The chunks of :func:`_stream_request_body`, without its *done* signal."""
    message = first
    while True:
        if message.get("type") == "http.disconnect":
            error = ClientDisconnected("client disconnected mid-body")
            failure.append(error)
            raise error
        chunk = message.get("body", b"")
        if chunk:
            yield chunk
        if not message.get("more_body", False):
            return
        message = await _receive_first(receive, failure)


#: Close code for a refused websocket: "unexpected condition" (RFC 6455
#: §7.4.1), as the degraded-app stub uses. Before accept, servers turn any
#: close into an HTTP 403 for the client.
_WS_REFUSED_CLOSE_CODE = 1011


async def _refuse_websocket(scope, receive, send) -> None:
    """Refuse a websocket handshake with a ``websocket.close`` before accept.

    An ``http.response.*`` message on a websocket scope breaks the ASGI
    protocol and is logged as a server error (enlace#61). A denial response
    (the ``websocket.http.response`` extension) would carry a 501, but
    uvicorn's default websocket implementation logs "returned without
    completing handshake" after one, so a plain close it is.
    """
    await receive()  # websocket.connect
    await send({"type": "websocket.close", "code": _WS_REFUSED_CLOSE_CODE})


def _first_values(raw_headers) -> dict[str, str]:
    """Lower-cased header name -> its first value (for single-valued checks)."""
    out: dict[str, str] = {}
    for k, v in raw_headers:
        out.setdefault(k.decode("latin-1").lower(), v.decode("latin-1"))
    return out


async def _send_error(send, status: int, body: bytes, *, headers=()) -> None:
    """Send a simple error response."""
    await send(
        {
            "type": "http.response.start",
            "status": status,
            "headers": [(b"content-type", b"text/plain"), *headers],
        }
    )
    await send(
        {
            "type": "http.response.body",
            "body": body,
            "more_body": False,
        }
    )
