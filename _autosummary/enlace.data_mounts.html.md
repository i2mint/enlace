# enlace.data_mounts

Read-only data directories served under an app’s route (app.toml `[data_mounts]`).

A static app often needs big files that are *data*, not build output (model weights,
a sample bank). The “app directory = code + build output” rule keeps them out of
`frontend_dir`, so they live elsewhere on the machine and are declared here:

```default
[data_mounts]
models = "~/.local/share/myapp/models"                       # /{name}/models/...
samples = "${MYAPP_SAMPLES_DIR:-~/.local/share/samples/www}"
```

Each key is a sub-path under the app’s route; each value a directory, with `~` and
`${VAR}` / `${VAR:-default}` expanded, a relative one taken from the app’s own
directory. The mount sits under the app’s route, so whatever gate guards the app
guards its data. It is read-only (`GET`/`HEAD`), lists no directory, follows no
symlink out of its root, answers `Range`, and is `Cache-Control: private` so a
shared cache never keeps a gated file. It is mounted before the app’s SPA fallback,
so a missing file is a `404`, never `index.html`; a missing directory is a
`404` too (reported by `enlace doctor`), never a crash.

### Module Attributes

| [`DFLT_DATA_CACHE_CONTROL`](#enlace.data_mounts.DFLT_DATA_CACHE_CONTROL)   | long, but `private` (the app may be gated).   |
|----------------------------------------------------------------------------|-----------------------------------------------|

### Functions

| [`data_mount_prefix`](#enlace.data_mounts.data_mount_prefix)(app)                     | Where *app*'s data mounts hang: its page route (`route_prefix` if static).   |
|---------------------------------------------------------------------------------------------|------------------------------------------------------------------------------|
| [`expand_directory`](#enlace.data_mounts.expand_directory)(raw, \*[, base, environ]) | Expand `${VAR}`, `${VAR:-default}` and `~`; make relative paths absolute.    |
| [`resolve_data_mounts`](#enlace.data_mounts.resolve_data_mounts)(app, \*[, environ])    | `{sub-path: directory}` of *app*'s data mounts, expanded.                    |
| [`validate_data_mounts`](#enlace.data_mounts.validate_data_mounts)(value)                | Check a `[data_mounts]` table: `{sub-path: directory}`.                      |

### Classes

| [`DataFiles`](#enlace.data_mounts.DataFiles)(directory, \*[, cache_control])   | `StaticFiles` for a data directory: no HTML, no listing, private caching.   |
|----------------------------------------------------------------------------------------------|-----------------------------------------------------------------------------|

### enlace.data_mounts.DFLT_DATA_CACHE_CONTROL *= 'private, max-age=86400'*

long, but `private` (the app may be gated).

* **Type:**
  `Cache-Control` of a data answer

### *class* enlace.data_mounts.DataFiles(directory, `*`, cache_control='private, max-age=86400')

Bases: `StaticFiles`

`StaticFiles` for a data directory: no HTML, no listing, private caching.

#### *async* check_config()

Skip Starlette’s one-off check: a missing directory is a 404, not a crash.

* **Return type:**
  [`None`](https://docs.python.org/3/builtins/constants.html#None)

### enlace.data_mounts.data_mount_prefix(app)

Where *app*’s data mounts hang: its page route (`route_prefix` if static).

* **Return type:**
  [`str`](https://docs.python.org/3/builtins/stdtypes.html#str)

### enlace.data_mounts.expand_directory(raw, `*`, base=None, environ=None)

Expand `${VAR}`, `${VAR:-default}` and `~`; make relative paths absolute.

An unset `${VAR}` with no default expands to nothing, so the path is wrong
rather than silently somewhere else.

```pycon
>>> expand_directory("${NOPE:-/srv/d}", environ={}).as_posix()
'/srv/d'
>>> expand_directory("${A}/x", environ={"A": "/a"}).as_posix()
'/a/x'
```

* **Return type:**
  [`Path`](https://docs.python.org/3/library/pathlib.html#pathlib.Path)

### enlace.data_mounts.resolve_data_mounts(app, `*`, environ=None)

`{sub-path: directory}` of *app*’s data mounts, expanded.

* **Return type:**
  [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`Path`](https://docs.python.org/3/library/pathlib.html#pathlib.Path)]

### enlace.data_mounts.validate_data_mounts(value)

Check a `[data_mounts]` table: `{sub-path: directory}`.

```pycon
>>> validate_data_mounts({"models": "~/m"})
{'models': '~/m'}
>>> validate_data_mounts({"../x": "/d"})
Traceback (most recent call last):
...
ValueError: data_mounts key '../x' must be a plain sub-path like 'models' or 'a/b'
```

* **Return type:**
  [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`str`](https://docs.python.org/3/builtins/stdtypes.html#str)]
