"""Rewrite HTML response bodies from pure-ASGI middleware.

Several platform features edit the ``<head>`` of the HTML an app serves (deploy
``<meta>`` tags, the app's icon links). Each needs the same careful dance —
hold ``http.response.start`` until the whole body is buffered, rewrite it, fix
``Content-Length`` — and only for ``text/html``. That dance lives here once.

A middleware that rewrites bodies must sit **inside** any compression
middleware, so it sees and edits uncompressed bytes.
"""

from __future__ import annotations

import re
from typing import Callable, Optional

HEAD_CLOSE_RE = re.compile(rb"</head\s*>", re.IGNORECASE)
HEAD_OPEN_RE = re.compile(rb"<head(?:\s[^>]*)?>", re.IGNORECASE)
HTML_OPEN_RE = re.compile(rb"<html(?:\s[^>]*)?>", re.IGNORECASE)
BODY_OPEN_RE = re.compile(rb"<body(?:\s[^>]*)?>", re.IGNORECASE)
DOCTYPE_RE = re.compile(rb"<!doctype[^>]*>", re.IGNORECASE)


def is_html_document(body: bytes) -> bool:
    """Whether *body* is a whole HTML document, not a fragment of one.

    A document has a doctype, or an ``<html>``, ``<head>`` or ``<body>`` tag. A
    fragment (``<section>...</section>``, fetched and inserted by a page's own
    script) has none, and head tags added to it would land in the page's body.

    >>> is_html_document(b"<!doctype html><title>t</title>")
    True
    >>> is_html_document(b"<section><h2>Guide</h2></section>")
    False
    """
    return any(
        rx.search(body)
        for rx in (HEAD_CLOSE_RE, HEAD_OPEN_RE, HTML_OPEN_RE, BODY_OPEN_RE, DOCTYPE_RE)
    )


def inject_into_head(body: bytes, snippet: bytes) -> bytes:
    """Insert ``snippet`` into the head of the HTML document ``body``.

    Just before ``</head>``; else just after ``<head ...>``; else, for a
    document whose head is implied, just after ``<html ...>``, before
    ``<body ...>``, or after the doctype (never before it, which would put the
    page in quirks mode). A fragment (no such tag, see :func:`is_html_document`)
    comes back unchanged: it has no head, and its tags would land in the body of
    whatever page inserts it.

    >>> inject_into_head(b"<!doctype html><p>x", b"<meta>")
    b'<!doctype html><meta><p>x'
    >>> inject_into_head(b"<section>x</section>", b"<meta>")
    b'<section>x</section>'
    """
    for rx, at_end in (
        (HEAD_CLOSE_RE, False),
        (HEAD_OPEN_RE, True),
        (HTML_OPEN_RE, True),
        (BODY_OPEN_RE, False),
        (DOCTYPE_RE, True),
    ):
        m = rx.search(body)
        if m:
            i = m.end() if at_end else m.start()
            return body[:i] + snippet + body[i:]
    return body


def header_value(headers, name: bytes) -> Optional[bytes]:
    """Return the first matching header value (case-insensitive), or None."""
    lname = name.lower()
    for k, v in headers:
        if k.lower() == lname:
            return v
    return None


async def rewrite_html_response(
    app,
    scope,
    receive,
    send,
    rewrite: Callable[[bytes], bytes],
) -> None:
    """Run ``app``, passing any ``text/html`` response body through ``rewrite``.

    Non-HTML responses stream through untouched. For HTML, the start message is
    held until the full body is buffered (the rewrite changes its length), then
    sent with a corrected ``Content-Length``.
    """
    start_message: Optional[dict] = None
    chunks: list[bytes] = []
    intercepting = False

    async def send_wrapper(message):
        nonlocal start_message, intercepting
        mtype = message["type"]

        if mtype == "http.response.start":
            content_type = header_value(message.get("headers", []), b"content-type")
            if content_type and content_type.lower().startswith(b"text/html"):
                intercepting = True
                start_message = message
                return  # held until body is complete
            await send(message)
            return

        if mtype == "http.response.body" and intercepting:
            chunks.append(message.get("body", b""))
            if message.get("more_body", False):
                return  # keep buffering until the last chunk
            new_body = rewrite(b"".join(chunks))
            assert start_message is not None
            headers = [
                (k, v)
                for (k, v) in start_message.get("headers", [])
                if k.lower() != b"content-length"
            ]
            headers.append((b"content-length", str(len(new_body)).encode()))
            await send({**start_message, "headers": headers})
            await send(
                {"type": "http.response.body", "body": new_body, "more_body": False}
            )
            return

        await send(message)

    await app(scope, receive, send_wrapper)
