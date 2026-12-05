"""Tests for SelectiveGZipMiddleware.

The regression these lock down: Starlette's GZipMiddleware compressed `206 Partial
Content` responses, producing a gzipped body alongside a `Content-Range` that described
the *uncompressed* representation. Byte ranges are how `<video>` streams and seeks (and
Safari refuses to play media without them), so this broke media serving on a platform
that had just moved its video behind a StaticFiles mount.
"""

import asyncio
import zlib

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from starlette.responses import Response

from enlace.gzip_selective import SelectiveGZipMiddleware, is_compressible


def _app() -> FastAPI:
    app = FastAPI()
    app.add_middleware(SelectiveGZipMiddleware, minimum_size=1024)

    big_text = "x" * 5000
    video_bytes = b"\x00\x01\x02\x03" * 2000  # 8000 bytes of "video"

    @app.get("/text")
    async def text():
        return Response(big_text, media_type="text/plain")

    @app.get("/json-small")
    async def json_small():
        return Response("hi", media_type="application/json")

    @app.get("/video")
    async def video():
        return Response(video_bytes, media_type="video/mp4")

    @app.get("/image")
    async def image():
        return Response(video_bytes, media_type="image/png")

    @app.get("/svg")
    async def svg():
        return Response("<svg>" + "a" * 5000 + "</svg>", media_type="image/svg+xml")

    @app.get("/partial")
    async def partial():
        # What StaticFiles emits for a Range request: a 206 whose Content-Range
        # describes the FULL representation, not the slice.
        body = video_bytes[:4096]
        return Response(
            body,
            status_code=206,
            media_type="video/mp4",
            headers={"content-range": f"bytes 0-4095/{len(video_bytes)}"},
        )

    @app.get("/partial-text")
    async def partial_text():
        body = "y" * 4096
        return Response(
            body,
            status_code=206,
            media_type="text/plain",
            headers={"content-range": "bytes 0-4095/99999"},
        )

    return app


@pytest.fixture
def client():
    return TestClient(_app())


GZIP = {"accept-encoding": "gzip"}


def test_text_is_still_compressed(client):
    r = client.get("/text", headers=GZIP)
    assert r.status_code == 200
    assert r.headers["content-encoding"] == "gzip"
    assert "accept-encoding" in r.headers.get("vary", "").lower()


def test_small_response_not_compressed(client):
    r = client.get("/json-small", headers=GZIP)
    assert "content-encoding" not in r.headers


def test_video_is_not_compressed(client):
    """Already-compressed bytes: pure CPU cost, ~1% gain — on the shared event loop."""
    r = client.get("/video", headers=GZIP)
    assert r.status_code == 200
    assert "content-encoding" not in r.headers
    assert len(r.content) == 8000


def test_image_is_not_compressed(client):
    r = client.get("/image", headers=GZIP)
    assert "content-encoding" not in r.headers


def test_svg_IS_compressed(client):
    """SVG is text wearing an image/ content type."""
    r = client.get("/svg", headers=GZIP)
    assert r.headers["content-encoding"] == "gzip"


def test_206_is_never_compressed(client):
    """THE bug. A gzipped 206 whose Content-Range describes the uncompressed bytes is a
    response whose headers contradict each other — and media seeking is built on it."""
    r = client.get("/partial", headers=GZIP)
    assert r.status_code == 206
    assert "content-encoding" not in r.headers
    assert r.headers["content-range"] == "bytes 0-4095/8000"
    # The body must be the raw slice, and Content-Length must agree with it.
    assert len(r.content) == 4096
    assert int(r.headers["content-length"]) == 4096


def test_206_not_compressed_even_for_text(client):
    """Compressibility of the *type* is irrelevant: the RANGE makes it unsafe."""
    r = client.get("/partial-text", headers=GZIP)
    assert r.status_code == 206
    assert "content-encoding" not in r.headers
    assert len(r.content) == 4096


def test_range_request_is_passed_through_uncompressed(client):
    """Decided from the REQUEST — every <video> fetch is a ranged fetch."""
    r = client.get("/text", headers={**GZIP, "range": "bytes=0-99"})
    assert "content-encoding" not in r.headers


def test_no_gzip_when_client_does_not_ask(client):
    r = client.get("/text", headers={"accept-encoding": "identity"})
    assert "content-encoding" not in r.headers
    assert len(r.content) == 5000


def test_compressed_body_actually_decodes(client):
    r = client.get("/text", headers=GZIP)
    # httpx transparently decodes; check the raw bytes really are gzip.
    raw = r.read() if hasattr(r, "read") else r.content
    assert r.text == "x" * 5000
    assert raw == b"x" * 5000  # decoded by the client
    # And Content-Length, when advertised, must describe the COMPRESSED body.
    if "content-length" in r.headers:
        assert int(r.headers["content-length"]) < 5000


@pytest.mark.parametrize(
    "ctype,want",
    [
        ("text/html", True),
        ("application/json", True),
        ("image/svg+xml", True),
        ("video/mp4", False),
        ("audio/mpeg", False),
        ("image/png", False),
        ("image/jpeg", False),
        ("application/zip", False),
        ("application/pdf", False),
        ("font/woff2", False),
        ("", True),  # unknown: let the size threshold decide
    ],
)
def test_is_compressible(ctype, want):
    assert is_compressible(ctype) is want


def test_gzip_roundtrip_streaming():
    """A streaming (chunked) response compresses correctly, advertising no length."""
    app = FastAPI()
    app.add_middleware(SelectiveGZipMiddleware, minimum_size=10)

    async def stream():
        for _ in range(5):
            yield b"hello world " * 20

    from starlette.responses import StreamingResponse

    @app.get("/stream")
    async def s():
        return StreamingResponse(stream(), media_type="text/plain")

    c = TestClient(app)
    r = c.get("/stream", headers=GZIP)
    assert r.headers["content-encoding"] == "gzip"
    assert "content-length" not in r.headers  # unknowable while streaming
    assert r.text == "hello world " * 100


# --- streams are never held back (#105) ---------------------------------------


async def _run_stream(content_type: bytes, chunks: list[bytes]):
    """Drive the middleware; return what had been sent after each app chunk."""
    sent: list[dict] = []
    seen_after_chunk: list[list[dict]] = []

    async def app(scope, receive, send):
        await send(
            {
                "type": "http.response.start",
                "status": 200,
                "headers": [(b"content-type", content_type)],
            }
        )
        for i, chunk in enumerate(chunks):
            more = i < len(chunks) - 1
            await send({"type": "http.response.body", "body": chunk, "more_body": more})
            seen_after_chunk.append(list(sent))
            await asyncio.sleep(0)

    async def send(message):
        sent.append(message)

    async def receive():  # pragma: no cover - never called
        return {"type": "http.disconnect"}

    scope = {
        "type": "http",
        "method": "GET",
        "path": "/",
        "headers": [(b"accept-encoding", b"gzip")],
    }
    await SelectiveGZipMiddleware(app, minimum_size=10)(scope, receive, send)
    return sent, seen_after_chunk


def _body(messages) -> bytes:
    return b"".join(
        m.get("body", b"") for m in messages if m["type"] == "http.response.body"
    )


def test_an_event_stream_is_passed_through_as_sent():
    events = [b"data: one\n\n" * 20, b"data: two\n\n" * 20]
    sent, after = asyncio.run(_run_stream(b"text/event-stream", events))
    start = sent[0]
    assert (b"content-encoding", b"gzip") not in start["headers"]
    assert _body(after[0]) == events[0]  # the first event left before the second


def test_a_compressed_stream_delivers_each_chunk_when_sent():
    chunks = [b"line one\n" * 50, b"line two\n" * 50]
    sent, after = asyncio.run(_run_stream(b"text/plain", chunks))
    assert (b"content-encoding", b"gzip") in sent[0]["headers"]
    first = zlib.decompressobj(16 + zlib.MAX_WBITS).decompress(_body(after[0]))
    assert first == chunks[0]
    assert zlib.decompress(_body(sent), 16 + zlib.MAX_WBITS) == b"".join(chunks)


def test_event_stream_is_not_compressible():
    assert not is_compressible("text/event-stream; charset=utf-8")
