# enlace.body_limit

A cap on request bodies, so no POST can make the gateway hold an arbitrary amount.

`await request.json()`, pydantic bodies and form parsing read the whole body into
the process before any handler code runs, so without a cap every public write
endpoint of every composed app is a memory lever for an anonymous caller. enlace
puts one cap in front of all of them:

```default
# platform.toml: the platform-wide default (100 MiB; 0 turns the cap off)
[platform]
max_body_bytes = 104_857_600

# app.toml of an app that takes uploads: a larger cap, for its paths only
[http]
max_body_bytes = 2_000_000_000   # 0: no cap for this app
# or a tighter one for an app that only takes small JSON:
# max_body_bytes = 1_048_576
```

**How it refuses.** A request whose `Content-Length` is over the cap gets `413`
before the app is called, so not a byte of the body is read (with `Expect:
100-continue` the client does not even send it). A body with no length (chunked)
is counted as the app reads it; at the chunk that crosses the cap the read fails,
the app is abandoned, and the client gets `413` unless the app had already
started its response, in which case the connection is cut. The cap is the most
the app can be made to read, never a buffer: nothing is held here. Every refusal
is logged at WARNING with the method, the path, the mount that set the cap, the
size and the cap, and the `413` body says the same in words (`detail`) and in
numbers (`size_bytes`, `limit_bytes`).

**What a browser sees.** The `413` goes out before the body is read, with
`Connection: close`, so a browser still sending the body usually reports a
network error (`TypeError: Load failed` in Safari, `Failed to fetch` in
Chrome) and the page never sees the status or the detail. A front end that
uploads should compare the file’s size with its app’s cap before sending, and
say “file too large (N MB, limit M MB)” itself.

**Why the default is generous.** An app must not have to change to keep working
under enlace, and apps take audio, video, images and PDFs. A 1 MiB default
(0.1.94) refused every upload on a platform whose apps declared no cap, so the
default is 100 MiB: a bound on what an anonymous caller can make an app read,
not a size policy. An app that only takes small JSON can declare less.

**Which cap.** A request belongs to the app with the longest mount covering it (its
API at `route_prefix` and its page at `/{name}`), matched by whole segments as
[`enlace.response_headers`](enlace.response_headers.html.md#module-enlace.response_headers) does; that app’s `[http] max_body_bytes` applies,
else the platform’s. Paths no app owns (`/auth/*`, `/_apps`…) get the
platform’s. An app routed at the site root gets its own cap under `/{name}` only,
never over the whole site. Websockets and lifespan pass through.

The middleware is pure ASGI (never `BaseHTTPMiddleware`) and is installed by
[`enlace.compose.build_backend()`](enlace.compose.html.md#enlace.compose.build_backend) inside CORS, so a cross-origin caller can read
the `413`.

### Module Attributes

| [`DEFAULT_MAX_BODY_BYTES`](#enlace.body_limit.DEFAULT_MAX_BODY_BYTES)   | 100 MiB, enough for the audio, images, PDFs and short videos apps take without declaring anything.   |
|---------------------------------------------------------------------------|------------------------------------------------------------------------------------------------------|

### Functions

| [`add_body_limit`](#enlace.body_limit.add_body_limit)(parent, config)          | Install [`BodyLimitMiddleware`](#enlace.body_limit.BodyLimitMiddleware) on *parent* unless no cap applies at all.   |
|------------------------------------------------------------------------------------------|--------------------------------------------------------------------------------------------------------------------------|
| [`body_limits_for_apps`](#enlace.body_limit.body_limits_for_apps)(apps, \*, default) | Mount -> cap for every app: its `[http] max_body_bytes`, else *default*.                                                 |
| [`too_large_detail`](#enlace.body_limit.too_large_detail)(\*, size, limit)       | The `413` body: a sentence for people and the numbers for a client.                                                      |

### Classes

| [`BodyLimitMiddleware`](#enlace.body_limit.BodyLimitMiddleware)(app, \*, default[, limits])   | Pure-ASGI middleware refusing request bodies over a per-path cap with `413`.   |
|----------------------------------------------------------------------------------------------------|--------------------------------------------------------------------------------|

### *class* enlace.body_limit.BodyLimitMiddleware(app, `*`, default, limits=None)

Bases: [`object`](https://docs.python.org/3/builtins/functions.html#object)

Pure-ASGI middleware refusing request bodies over a per-path cap with `413`.

*default* is the cap for paths no mount in *limits* covers; *limits* maps a
mount (`/api/upload`) to its cap. The longest covering mount wins. A cap of
`0` means no cap.

```pycon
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
```

#### limit_for(path)

The cap on a request to *path* (`0`: none).

* **Return type:**
  [`int`](https://docs.python.org/3/builtins/functions.html#int)

#### mount_for(path)

The mount whose cap applies to *path*, `""` for the platform’s.

* **Return type:**
  [`str`](https://docs.python.org/3/builtins/stdtypes.html#str)

### enlace.body_limit.DEFAULT_MAX_BODY_BYTES *= 104857600*

100 MiB,
enough for the audio, images, PDFs and short videos apps take without declaring
anything. An app taking more raises it in its `app.toml`; one taking only
small JSON may lower it.

* **Type:**
  The platform default when `[platform] max_body_bytes` is not set

### enlace.body_limit.add_body_limit(parent, config)

Install [`BodyLimitMiddleware`](#enlace.body_limit.BodyLimitMiddleware) on *parent* unless no cap applies at all.

* **Return type:**
  [`bool`](https://docs.python.org/3/builtins/functions.html#bool)

### enlace.body_limit.body_limits_for_apps(apps, `*`, default)

Mount -> cap for every app: its `[http] max_body_bytes`, else *default*.

Every app’s mounts are listed, declared or not, so the longest mount decides
the cap of a path: an app at `/api` never lifts the cap of another app’s
`/api/plain`. An app routed at the site root is warned about: its cap
applies under `/{name}` only.

* **Return type:**
  [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`int`](https://docs.python.org/3/builtins/functions.html#int)]

### enlace.body_limit.too_large_detail(`*`, size, limit)

The `413` body: a sentence for people and the numbers for a client.

*size* is the declared length, or `None` for a streamed body (whose size is
unknown: it was cut at the cap).

```pycon
>>> too_large_detail(size=2_621_440, limit=1_048_576)["detail"]
'File too large: 2.6 MB sent, the limit here is 1.0 MB (1048576 bytes).'
>>> too_large_detail(size=None, limit=1_048_576)["size_bytes"] is None
True
```

* **Return type:**
  [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)
