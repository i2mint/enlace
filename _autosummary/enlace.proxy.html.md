# enlace.proxy

Lightweight ASGI reverse proxy for process and external backends.

Forwards HTTP requests to an upstream server, stripping the mount prefix
from the path.  Uses `httpx` when available, falling back to a stdlib
implementation for simple cases.

This module is lazy-loaded: it only imports `httpx` when a proxy ASGI
app is actually instantiated, so the dependency remains optional.

What the credential filters do and do not contain: they keep the platform’s
cookies and CSRF header away from an upstream *server*, and keep an upstream
from setting platform cookies or sending origin-wide headers
(`PLATFORM_UNSAFE_RESPONSE_HEADERS`). They do not try to stop an upstream
from *navigating* a visitor elsewhere on the origin: a `Location` or
`Refresh` pointing at `/auth/...` is passed through. A redirect is only a
top-level GET navigation, which any page on any site can already cause (with
the visitor’s SameSite=Lax cookies attached), and a proxied app’s own pages are
served on the platform origin, one `location.href = ...` away from the same
thing. So the platform’s GET routes must be safe to navigate to on their own
(the POST ones need CSRF); filtering these headers would only look like a
boundary.

### Module Attributes

| [`PLATFORM_COOKIE_NAMES`](#enlace.proxy.PLATFORM_COOKIE_NAMES)               | Cookies the platform itself sets on its own origin -- enlace_auth's defaults (`AuthConfig.session_cookie_name`, `CSRFMiddleware` cookie name, the social-login `enlace_oauth_state` cookie, the self-service sign-up's `enlace_signup` nonce, and the per-app `shared_auth_<app>` cookies).   |
|--------------------------------------------------------------------------------------|-----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| [`PLATFORM_CREDENTIAL_REQUEST_HEADERS`](#enlace.proxy.PLATFORM_CREDENTIAL_REQUEST_HEADERS) | Request headers carrying platform credentials, withheld from proxied upstreams (the CSRF double-submit token pairs with `enlace_csrf`).                                                                                                                                                       |
| [`PLATFORM_UNSAFE_RESPONSE_HEADERS`](#enlace.proxy.PLATFORM_UNSAFE_RESPONSE_HEADERS)    | Response headers a proxied upstream may not send on the platform origin: `Clear-Site-Data` could wipe the platform's cookies/storage, and `Service-Worker-Allowed` could let a script under the app's prefix register a service worker controlling the whole origin.                          |
| [`HeaderValue`](#enlace.proxy.HeaderValue)                         | a literal string, or a `Path` whose (stripped) text is read on every request.                                                                                                                                                                                                                 |
| [`DEFAULT_MAX_UPSTREAM_CONNECTIONS`](#enlace.proxy.DEFAULT_MAX_UPSTREAM_CONNECTIONS)    | Upstream connections one proxy (one app, in one gateway worker) may hold at once.                                                                                                                                                                                                             |
| [`DEFAULT_MAX_KEEPALIVE_CONNECTIONS`](#enlace.proxy.DEFAULT_MAX_KEEPALIVE_CONNECTIONS)   | Idle upstream connections kept open for reuse, and for how long (seconds).                                                                                                                                                                                                                    |
| [`DEFAULT_POOL_TIMEOUT_S`](#enlace.proxy.DEFAULT_POOL_TIMEOUT_S)              | Seconds a request waits for a free upstream connection before `503`.                                                                                                                                                                                                                          |
| [`PLATFORM_DEFAULT`](#enlace.proxy.PLATFORM_DEFAULT)                    | the platform's policy ([`platform_proxy_filters()`](#enlace.proxy.platform_proxy_filters)).                                                                                                                                                                                            |
| [`SANDBOX_CSP`](#enlace.proxy.SANDBOX_CSP)                         | The `Content-Security-Policy` the proxy adds to a document it serves for an app with `sandbox_html`: an opaque origin (the page cannot read `enlace_csrf` or make a credentialed same-origin request to `/auth/*` or another app), but scripts, forms and pop-ups still work.                 |

### Functions

| [`make_proxy_app`](#enlace.proxy.make_proxy_app)(\*, upstream[, strip_prefix, ...])   | Create an ASGI app that proxies requests to *upstream*.                                                                  |
|------------------------------------------------------------------------------------------------------|--------------------------------------------------------------------------------------------------------------------------|
| [`platform_cookie_filter`](#enlace.proxy.platform_cookie_filter)(\*[, names, prefixes])       | Return a filter that keeps every cookie except the platform's own.                                                       |
| [`platform_cookie_names`](#enlace.proxy.platform_cookie_names)([platform])                   | The platform's own cookie names, honouring a custom session cookie name.                                                 |
| [`platform_proxy_filters`](#enlace.proxy.platform_proxy_filters)([platform, ...])             | [`make_proxy_app()`](#enlace.proxy.make_proxy_app) keyword arguments that keep platform credentials home. |

### Exceptions

| [`ClientDisconnected`](#enlace.proxy.ClientDisconnected)   | The client went away before it finished sending its request body.   |
|-----------------------------------------------------------------------|---------------------------------------------------------------------|

### *exception* enlace.proxy.ClientDisconnected

Bases: [`Exception`](https://docs.python.org/3/builtins/exceptions.html#Exception)

The client went away before it finished sending its request body.

### enlace.proxy.DEFAULT_MAX_KEEPALIVE_CONNECTIONS *= 20*

Idle upstream connections kept open for reuse, and for how long (seconds).

### enlace.proxy.DEFAULT_MAX_UPSTREAM_CONNECTIONS *= 100*

Upstream connections one proxy (one app, in one gateway worker) may hold at
once. A streaming response (SSE, streamable-HTTP MCP) holds one for as long as
its client stays; a request beyond the limit waits `pool_timeout` for a free
one, then gets `503` (enlace#159). Per app: `[http] proxy_max_connections`.

### enlace.proxy.DEFAULT_POOL_TIMEOUT_S *= 5.0*

Seconds a request waits for a free upstream connection before `503`. Short,
so a full pool answers at once rather than hanging every caller for the
request timeout. Per app: `[http] proxy_pool_timeout`.

### enlace.proxy.HeaderValue

a literal
string, or a `Path` whose (stripped) text is read on every request.

* **Type:**
  A header value for [`make_proxy_app()`](#enlace.proxy.make_proxy_app)’s *add_request_headers*

alias of [`str`](https://docs.python.org/3/builtins/stdtypes.html#str) | [`Path`](https://docs.python.org/3/library/pathlib.html#pathlib.Path)

### enlace.proxy.PLATFORM_COOKIE_NAMES *= ('enlace_session', 'enlace_csrf', 'enlace_oauth_state', 'enlace_signup')*

Cookies the platform itself sets on its own origin – enlace_auth’s defaults
(`AuthConfig.session_cookie_name`, `CSRFMiddleware` cookie name, the
social-login `enlace_oauth_state` cookie, the self-service sign-up’s
`enlace_signup` nonce, and the per-app `shared_auth_<app>` cookies).
Keep in sync with enlace_auth. They are credentials for *this* platform and
must never reach an upstream that is not part of it, nor be set by one.

### enlace.proxy.PLATFORM_CREDENTIAL_REQUEST_HEADERS *= ('x-csrf-token',)*

Request headers carrying platform credentials, withheld from proxied
upstreams (the CSRF double-submit token pairs with `enlace_csrf`).

### enlace.proxy.PLATFORM_DEFAULT *= PLATFORM_DEFAULT*

the platform’s policy
([`platform_proxy_filters()`](#enlace.proxy.platform_proxy_filters)). Pass `None` to opt out explicitly.

* **Type:**
  Default of [`make_proxy_app()`](#enlace.proxy.make_proxy_app)’s four filters

### enlace.proxy.PLATFORM_UNSAFE_RESPONSE_HEADERS *= ('clear-site-data', 'service-worker-allowed')*

Response headers a proxied upstream may not send on the platform origin:
`Clear-Site-Data` could wipe the platform’s cookies/storage, and
`Service-Worker-Allowed` could let a script under the app’s prefix
register a service worker controlling the whole origin.

### enlace.proxy.SANDBOX_CSP *= 'sandbox allow-scripts allow-forms allow-popups'*

The `Content-Security-Policy` the proxy adds to a document it serves for an app
with `sandbox_html`: an opaque origin (the page cannot read `enlace_csrf` or
make a credentialed same-origin request to `/auth/*` or another app), but
scripts, forms and pop-ups still work. An app whose pages need same-origin
cookies or `localStorage` stops working under it, which is why it is opt-in
(`app.toml`: `sandbox_html = true`).

### enlace.proxy.make_proxy_app(`*`, upstream, strip_prefix='', cookie_filter=PLATFORM_DEFAULT, set_cookie_filter=PLATFORM_DEFAULT, drop_request_headers=PLATFORM_DEFAULT, drop_response_headers=PLATFORM_DEFAULT, add_request_headers=None, routes=None, refuse_cross_site_writes=False, sandbox_html=False, platform=None, max_connections=None, max_keepalive_connections=None, keepalive_expiry=None, pool_timeout=None)

Create an ASGI app that proxies requests to *upstream*.

* **Parameters:**
  * **upstream** ([`str`](https://docs.python.org/3/builtins/stdtypes.html#str)) – Base URL of the upstream server (e.g. `http://127.0.0.1:9100`).
  * **strip_prefix** ([`str`](https://docs.python.org/3/builtins/stdtypes.html#str)) – Route prefix to strip before forwarding
    (e.g. `/api/blog` → upstream receives `/`).
  * **cookie_filter** ([`Union`](https://docs.python.org/3/library/typing.html#typing.Union)[[`Callable`](https://docs.python.org/3/library/typing.html#typing.Callable)[[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str)], [`bool`](https://docs.python.org/3/builtins/functions.html#bool)], [`None`](https://docs.python.org/3/builtins/constants.html#None), `_PlatformDefault`]) – `name -> bool`; request cookies it rejects are not
    forwarded and upstream `Set-Cookie` headers naming them are
    dropped. Unset ([`PLATFORM_DEFAULT`](#enlace.proxy.PLATFORM_DEFAULT)): the platform’s cookies
    stay home ([`platform_proxy_filters()`](#enlace.proxy.platform_proxy_filters)). `None`: forward all
    cookies, an explicit opt-out. See [`platform_cookie_filter()`](#enlace.proxy.platform_cookie_filter).
  * **set_cookie_filter** ([`Union`](https://docs.python.org/3/library/typing.html#typing.Union)[[`Callable`](https://docs.python.org/3/library/typing.html#typing.Callable)[[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str)], [`bool`](https://docs.python.org/3/builtins/functions.html#bool)], [`None`](https://docs.python.org/3/builtins/constants.html#None), `_PlatformDefault`]) – the filter for upstream `Set-Cookie` alone, when
    it must differ from *cookie_filter* (an app trusted to read the
    platform session is still not allowed to set it). Unset: the
    platform’s rule, and a given *cookie_filter* as well, so upstream
    never sets a platform cookie. `None`: use *cookie_filter*
    alone (unfiltered when that is `None` too).
  * **drop_response_headers** ([`Union`](https://docs.python.org/3/library/typing.html#typing.Union)[[`Iterable`](https://docs.python.org/3/library/typing.html#typing.Iterable)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str)], [`None`](https://docs.python.org/3/builtins/constants.html#None), `_PlatformDefault`]) – header names
    (case-insensitive) never forwarded upstream / never passed back
    to the client. Unset: the platform’s lists
    ([`PLATFORM_CREDENTIAL_REQUEST_HEADERS`](#enlace.proxy.PLATFORM_CREDENTIAL_REQUEST_HEADERS),
    [`PLATFORM_UNSAFE_RESPONSE_HEADERS`](#enlace.proxy.PLATFORM_UNSAFE_RESPONSE_HEADERS)); `None`: none. A list
    you give *replaces* the request list (so `()` forwards the
    credential headers) and *adds to* the response list (the
    origin-wide headers are never let through by a custom list).
    [`platform_proxy_filters()`](#enlace.proxy.platform_proxy_filters) gives all four filters as every
    enlace strategy applies them, with its *forward_credentials*
    switch and the platform’s renamed session cookie.
  * **add_request_headers** ([`Optional`](https://docs.python.org/3/library/typing.html#typing.Optional)[[`Mapping`](https://docs.python.org/3/library/typing.html#typing.Mapping)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`Union`](https://docs.python.org/3/library/typing.html#typing.Union)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`Path`](https://docs.python.org/3/library/pathlib.html#pathlib.Path)]]]) – `{name: value}` headers the proxy adds, for an
    upstream that wants a token the browser must never hold. A `str`
    is sent as is; a `Path` is read on every request (so a rotated
    token needs no restart). Added *after* the incoming headers are
    filtered, replacing any header of that name the client sent. If a
    file is missing, unreadable or empty the request is answered
    `503` and is **not** forwarded without the header.
  * **routes** ([`Optional`](https://docs.python.org/3/library/typing.html#typing.Optional)[[`Iterable`](https://docs.python.org/3/library/typing.html#typing.Iterable)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str)]]) – path prefixes (`"health"`, `"api/turn"`; whole segments,
    relative to *strip_prefix*) that are forwarded; any other path
    gets `404` at the proxy. `None` (default) forwards all. Dot
    segments and encoded slashes are refused, not normalised.
  * **sandbox_html** ([`bool`](https://docs.python.org/3/builtins/functions.html#bool)) – add `Content-Security-Policy: sandbox` ([`SANDBOX_CSP`](#enlace.proxy.SANDBOX_CSP)) and
    `X-Content-Type-Options: nosniff` to every response that may render as a
    page (all but a list of known non-document types, judged on every
    `Content-Type` it carries), so a page the upstream serves runs in an
    opaque origin: it cannot read the platform’s `enlace_csrf` cookie or call
    `/auth/*` and other apps with the visitor’s credentials. Off by default
    (it breaks pages that rely on same-origin cookies or `localStorage`); an
    upstream’s own CSP still applies as well, and a page a browser cached
    before the switch stays unsandboxed until it expires.
  * **platform** – the [`PlatformConfig`](enlace.base.html.md#enlace.base.PlatformConfig), so that a renamed
    session cookie (`[auth] session_cookie_name`) is a platform cookie
    to the default filters too. Pass it when the platform has one.
  * **refuse_cross_site_writes** ([`bool`](https://docs.python.org/3/builtins/functions.html#bool)) – answer `403` to a `POST`/`PUT`/`PATCH`
    /`DELETE` that the browser marks as coming from another site
    (`Sec-Fetch-Site`, else `Origin` against `Host`).
    Requests with neither header (non-browser callers) pass.
  * **keepalive_expiry** ([`Optional`](https://docs.python.org/3/library/typing.html#typing.Optional)[[`float`](https://docs.python.org/3/builtins/functions.html#float)]) – the
    upstream connection pool (per proxy, so per app and gateway worker).
    `None`: [`DEFAULT_MAX_UPSTREAM_CONNECTIONS`](#enlace.proxy.DEFAULT_MAX_UPSTREAM_CONNECTIONS),
    [`DEFAULT_MAX_KEEPALIVE_CONNECTIONS`](#enlace.proxy.DEFAULT_MAX_KEEPALIVE_CONNECTIONS) (at most *max_connections*),
    `DEFAULT_KEEPALIVE_EXPIRY_S`.
  * **pool_timeout** ([`Optional`](https://docs.python.org/3/library/typing.html#typing.Optional)[[`float`](https://docs.python.org/3/builtins/functions.html#float)]) – seconds a request waits for a free upstream connection
    before it is answered `503` with `Retry-After` (and a WARNING is
    logged). `None`: [`DEFAULT_POOL_TIMEOUT_S`](#enlace.proxy.DEFAULT_POOL_TIMEOUT_S).

A streamed response is relayed only while its client is connected: when the
client goes away, the upstream request is cancelled and its connection freed,
so abandoned event streams cannot fill the pool (enlace#159).

* **Returns:**
  An ASGI callable.

### enlace.proxy.platform_cookie_filter(`*`, names=('enlace_session', 'enlace_csrf', 'enlace_oauth_state', 'enlace_signup'), prefixes=('shared_auth_',))

Return a filter that keeps every cookie except the platform’s own.

Used for every proxied app (`mode="external"` and `mode="process"`): an
upstream has no business seeing a visitor’s platform session, and must not
be able to set (overwrite) one on the platform’s origin either.

Names match case-insensitively. Browsers and Starlette keep cookie names
case-sensitive, so `Enlace_Session` is a different cookie today, but a
case-variant of a platform name has no legitimate use and would become a
shadow the day any reader matched names loosely.

```pycon
>>> keep = platform_cookie_filter()
>>> [keep(n) for n in ("theme", "Enlace_Session", "SHARED_AUTH_x")]
[True, False, False]
```

* **Return type:**
  [`Callable`](https://docs.python.org/3/library/typing.html#typing.Callable)[[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str)], [`bool`](https://docs.python.org/3/builtins/functions.html#bool)]

### enlace.proxy.platform_cookie_names(platform=None)

The platform’s own cookie names, honouring a custom session cookie name.

`[auth]` is opaque to enlace core (enlace_auth owns its schema), so this
reads only the one key that renames a platform cookie.

```pycon
>>> from types import SimpleNamespace
>>> platform_cookie_names(SimpleNamespace(auth={"session_cookie_name": "s"}))[-1]
's'
```

* **Return type:**
  [`tuple`](https://docs.python.org/3/builtins/stdtypes.html#tuple)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`...`](https://docs.python.org/3/builtins/constants.html#Ellipsis)]

### enlace.proxy.platform_proxy_filters(platform=None, `*`, forward_credentials=False)

[`make_proxy_app()`](#enlace.proxy.make_proxy_app) keyword arguments that keep platform credentials home.

The one policy for every proxied app, whatever runs it (an external server,
a local process, a container from `enlace_docker`): the upstream does not
see the visitor’s platform cookies or `X-CSRF-Token` unless the caller
passes *forward_credentials* (process and docker modes pass an app’s
`forward_platform_credentials`; external mode never does), and it may
never set a platform cookie or send [`PLATFORM_UNSAFE_RESPONSE_HEADERS`](#enlace.proxy.PLATFORM_UNSAFE_RESPONSE_HEADERS),
whatever it is granted.

```pycon
>>> filters = platform_proxy_filters()
>>> filters["cookie_filter"]("enlace_session"), filters["cookie_filter"]("theme")
(False, True)
>>> platform_proxy_filters(forward_credentials=True)["cookie_filter"] is None
True
```

* **Return type:**
  [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)
