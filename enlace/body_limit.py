"""A cap on request bodies, so no POST can make the gateway hold an arbitrary amount.

``await request.json()``, pydantic bodies and form parsing read the whole body into
the process before any handler code runs, so without a cap every public write
endpoint of every composed app is a memory lever for an anonymous caller. enlace
puts one cap in front of all of them::

    # platform.toml: the platform-wide default (100 MiB; 0 turns the cap off)
    [platform]
    max_body_bytes = 104_857_600

    # app.toml of an app that takes uploads: a larger cap, for its paths only
    [http]
    max_body_bytes = 2_000_000_000   # 0: no cap for this app
    # or a tighter one for an app that only takes small JSON:
    # max_body_bytes = 1_048_576

**How it refuses.** A request whose ``Content-Length`` is over the cap gets ``413``
before the app is called, so not a byte of the body is read (with ``Expect:
100-continue`` the client does not even send it). A body with no length (chunked)
is counted as the app reads it; at the chunk that crosses the cap the read fails,
the app is abandoned, and the client gets ``413`` unless the app had already
started its response, in which case the connection is cut. The cap is the most
the app can be made to read, never a buffer: nothing is held here. Every refusal
is logged at WARNING with the method, the path, the mount that set the cap, the
size and the cap, and the ``413`` body says the same in words (``detail``) and in
numbers (``size_bytes``, ``limit_bytes``).

**What a browser sees.** The ``413`` goes out before the body is read, with
``Connection: close``, so a browser still sending the body usually reports a
network error (``TypeError: Load failed`` in Safari, ``Failed to fetch`` in
Chrome) and the page never sees the status or the detail. A front end that
uploads should compare the file's size with its app's cap before sending, and
say "file too large (N MB, limit M MB)" itself.

**Why the default is generous.** An app must not have to change to keep working
under enlace, and apps take audio, video, images and PDFs. A 1 MiB default
(0.1.94) refused every upload on a platform whose apps declared no cap, so the
default is 100 MiB: a bound on what an anonymous caller can make an app read,
not a size policy. An app that only takes small JSON can declare less.

**Which cap.** A request belongs to the app with the longest mount covering it (its
API at ``route_prefix`` and its page at ``/{name}``), matched by whole segments as
:mod:`enlace.response_headers` does; that app's ``[http] max_body_bytes`` applies,
else the platform's. Paths no app owns (``/auth/*``, ``/_apps``...) get the
platform's. An app routed at the site root gets its own cap under ``/{name}`` only,
never over the whole site. Websockets and lifespan pass through.

The middleware is pure ASGI (never ``BaseHTTPMiddleware``) and is installed by
:func:`enlace.compose.build_backend` inside CORS, so a cross-origin caller can read
the ``413``.
"""

import json
import logging
from collections.abc import Mapping
from typing import Optional

from starlette.types import ASGIApp, Message, Receive, Scope, Send

from enlace.response_headers import app_mounts
from enlace.util import path_under

logger = logging.getLogger(__name__)

#: The platform default when ``[platform] max_body_bytes`` is not set: 100 MiB,
#: enough for the audio, images, PDFs and short videos apps take without declaring
#: anything. An app taking more raises it in its ``app.toml``; one taking only
#: small JSON may lower it.
DEFAULT_MAX_BODY_BYTES = 100 * 1024 * 1024


def _mb(n: int) -> str:
    """*n* bytes in megabytes, for people.

    >>> _mb(2_621_440), _mb(1_048_576), _mb(104_857_600)
    ('2.6 MB', '1.0 MB', '105 MB')
    """
    mb = n / 1_000_000
    return f"{mb:.1f} MB" if mb < 100 else f"{mb:.0f} MB"


class _BodyTooLarge(Exception):
    """Raised from ``receive`` when the body read so far exceeds the cap."""

    def __init__(self, limit: int):
        super().__init__(f"request body exceeds {limit} bytes")
        self.limit = limit


def _declared_length(scope: Scope) -> Optional[int]:
    """The request's ``Content-Length`` as an int, or ``None`` if absent or invalid.

    >>> _declared_length({"headers": [(b"content-length", b"12")]})
    12
    >>> _declared_length({"headers": [(b"content-length", b"x")]}) is None
    True
    """
    for name, value in scope.get("headers", ()):
        if name.lower() == b"content-length":
            try:
                return int(value)
            except ValueError:
                return None
    return None


def too_large_detail(*, size: Optional[int], limit: int) -> dict:
    """The ``413`` body: a sentence for people and the numbers for a client.

    *size* is the declared length, or ``None`` for a streamed body (whose size is
    unknown: it was cut at the cap).

    >>> too_large_detail(size=2_621_440, limit=1_048_576)["detail"]
    'File too large: 2.6 MB sent, the limit here is 1.0 MB (1048576 bytes).'
    >>> too_large_detail(size=None, limit=1_048_576)["size_bytes"] is None
    True
    """
    sent = "more than the limit" if size is None else f"{_mb(size)} sent"
    return {
        "detail": (
            f"File too large: {sent}, the limit here is {_mb(limit)} ({limit} bytes)."
        ),
        "size_bytes": size,
        "limit_bytes": limit,
    }


def _log_refusal(scope: Scope, *, mount: str, size: Optional[int], limit: int):
    """One WARNING line per refusal: the app never sees it, so this is the trace."""
    logger.warning(
        "413 body too large: %s %s (cap of %s) %s > %d bytes",
        scope.get("method", "?"),
        scope.get("path", ""),
        mount or "the platform",
        "chunked body" if size is None else f"Content-Length {size}",
        limit,
    )


async def _send_too_large(send: Send, limit: int, *, size: Optional[int]) -> None:
    """Answer ``413`` naming the size and the cap, closing the connection."""
    body = json.dumps(too_large_detail(size=size, limit=limit)).encode()
    await send(
        {
            "type": "http.response.start",
            "status": 413,
            "headers": [
                (b"content-type", b"application/json"),
                (b"content-length", str(len(body)).encode()),
                (b"connection", b"close"),
            ],
        }
    )
    await send({"type": "http.response.body", "body": body})


class BodyLimitMiddleware:
    """Pure-ASGI middleware refusing request bodies over a per-path cap with ``413``.

    *default* is the cap for paths no mount in *limits* covers; *limits* maps a
    mount (``/api/upload``) to its cap. The longest covering mount wins. A cap of
    ``0`` means no cap.

    >>> import asyncio
    >>> async def app(scope, receive, send):
    ...     await receive()
    ...     await send({"type": "http.response.start", "status": 200, "headers": []})
    ...     await send({"type": "http.response.body", "body": b""})
    >>> mw = BodyLimitMiddleware(app, default=4, limits={"/up": 0})
    >>> mw.limit_for("/up/file"), mw.limit_for("/other")
    (0, 4)
    >>> sent = []
    >>> async def send(m): sent.append(m)
    >>> async def receive(): return {"type": "http.request", "body": b"12345"}
    >>> asyncio.run(mw({"type": "http", "path": "/x", "headers": []}, receive, send))
    >>> sent[0]["status"]
    413
    """

    def __init__(
        self,
        app: ASGIApp,
        *,
        default: int,
        limits: Optional[Mapping[str, int]] = None,
    ):
        self.app = app
        self.default = default
        self.limits = {
            m.rstrip("/"): v for m, v in (limits or {}).items() if m.rstrip("/")
        }
        self._mounts = sorted(self.limits, key=len, reverse=True)

    def mount_for(self, path: str) -> str:
        """The mount whose cap applies to *path*, ``""`` for the platform's."""
        return next((m for m in self._mounts if path_under(m, path)), "")

    def limit_for(self, path: str) -> int:
        """The cap on a request to *path* (``0``: none)."""
        owner = self.mount_for(path)
        return self.limits[owner] if owner else self.default

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        mount = self.mount_for(scope.get("path", ""))
        limit = self.limits[mount] if mount else self.default
        if not limit:
            await self.app(scope, receive, send)
            return
        declared = _declared_length(scope)
        if declared is not None and declared > limit:
            _log_refusal(scope, mount=mount, size=declared, limit=limit)
            await _send_too_large(send, limit, size=declared)
            return

        received = 0
        exceeded = False
        started = False

        async def limited_receive() -> Message:
            nonlocal received, exceeded
            if exceeded:
                raise _BodyTooLarge(limit)
            message = await receive()
            if message["type"] == "http.request":
                received += len(message.get("body", b""))
                if received > limit:
                    exceeded = True
                    raise _BodyTooLarge(limit)
            return message

        async def guarded_send(message: Message) -> None:
            nonlocal started
            if exceeded:
                return  # the app's answer to the failed read (often a 500) is dropped
            if message["type"] == "http.response.start":
                started = True
            await send(message)

        try:
            await self.app(scope, limited_receive, guarded_send)
        except Exception:
            if not exceeded or started:
                raise
        if exceeded:
            _log_refusal(scope, mount=mount, size=None, limit=limit)
        if exceeded and not started:
            await _send_too_large(send, limit, size=None)
        elif exceeded:
            raise _BodyTooLarge(
                limit
            )  # mid-response: let the server cut the connection


def body_limits_for_apps(apps, *, default: int) -> dict[str, int]:
    """Mount -> cap for every app: its ``[http] max_body_bytes``, else *default*.

    Every app's mounts are listed, declared or not, so the longest mount decides
    the cap of a path: an app at ``/api`` never lifts the cap of another app's
    ``/api/plain``. An app routed at the site root is warned about: its cap
    applies under ``/{name}`` only.
    """
    limits: dict[str, int] = {}
    for app in apps:
        cap = app.http.max_body_bytes
        if cap is not None and (app.route_prefix or "").rstrip("/") == "":
            logger.warning(
                "app %r declares [http] max_body_bytes but its route is the site "
                "root; the cap applies under /%s only, never to the whole site",
                app.name,
                app.name,
            )
        for mount in app_mounts(app):
            limits[mount] = default if cap is None else cap
    return limits


def add_body_limit(parent, config) -> bool:
    """Install :class:`BodyLimitMiddleware` on *parent* unless no cap applies at all."""
    default = config.max_body_bytes
    limits = body_limits_for_apps(config.apps, default=default)
    if not default and not any(limits.values()):
        return False
    parent.add_middleware(BodyLimitMiddleware, default=default, limits=limits)
    return True
