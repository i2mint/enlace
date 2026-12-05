# enlace.html_rewrite

Rewrite HTML response bodies from pure-ASGI middleware.

Several platform features edit the `<head>` of the HTML an app serves (deploy
`<meta>` tags, the app’s icon links). Each needs the same careful dance —
hold `http.response.start` until the whole body is buffered, rewrite it, fix
`Content-Length` — and only for `text/html`. That dance lives here once.

A middleware that rewrites bodies must sit **inside** any compression
middleware, so it sees and edits uncompressed bytes.

### Functions

| [`header_value`](#enlace.html_rewrite.header_value)(headers, name)                     | Return the first matching header value (case-insensitive), or None.   |
|--------------------------------------------------------------------------------------------------|-----------------------------------------------------------------------|
| [`inject_into_head`](#enlace.html_rewrite.inject_into_head)(body, snippet)                 | Insert `snippet` into the head of the HTML document `body`.           |
| [`is_html_document`](#enlace.html_rewrite.is_html_document)(body)                          | Whether *body* is a whole HTML document, not a fragment of one.       |
| [`rewrite_html_response`](#enlace.html_rewrite.rewrite_html_response)(app, scope, receive, ...) | Run `app`, passing any `text/html` response body through `rewrite`.   |

### enlace.html_rewrite.header_value(headers, name)

Return the first matching header value (case-insensitive), or None.

* **Return type:**
  [`Optional`](https://docs.python.org/3/library/typing.html#typing.Optional)[[`bytes`](https://docs.python.org/3/builtins/stdtypes.html#bytes)]

### enlace.html_rewrite.inject_into_head(body, snippet)

Insert `snippet` into the head of the HTML document `body`.

Just before `</head>`; else just after `<head ...>`; else, for a
document whose head is implied, just after `<html ...>`, before
`<body ...>`, or after the doctype (never before it, which would put the
page in quirks mode). A fragment (no such tag, see [`is_html_document()`](#enlace.html_rewrite.is_html_document))
comes back unchanged: it has no head, and its tags would land in the body of
whatever page inserts it.

```pycon
>>> inject_into_head(b"<!doctype html><p>x", b"<meta>")
b'<!doctype html><meta><p>x'
>>> inject_into_head(b"<section>x</section>", b"<meta>")
b'<section>x</section>'
```

* **Return type:**
  [`bytes`](https://docs.python.org/3/builtins/stdtypes.html#bytes)

### enlace.html_rewrite.is_html_document(body)

Whether *body* is a whole HTML document, not a fragment of one.

A document has a doctype, or an `<html>`, `<head>` or `<body>` tag. A
fragment (`<section>...</section>`, fetched and inserted by a page’s own
script) has none, and head tags added to it would land in the page’s body.

```pycon
>>> is_html_document(b"<!doctype html><title>t</title>")
True
>>> is_html_document(b"<section><h2>Guide</h2></section>")
False
```

* **Return type:**
  [`bool`](https://docs.python.org/3/builtins/functions.html#bool)

### *async* enlace.html_rewrite.rewrite_html_response(app, scope, receive, send, rewrite)

Run `app`, passing any `text/html` response body through `rewrite`.

Non-HTML responses stream through untouched. For HTML, the start message is
held until the full body is buffered (the rewrite changes its length), then
sent with a corrected `Content-Length`.

* **Return type:**
  [`None`](https://docs.python.org/3/builtins/constants.html#None)
