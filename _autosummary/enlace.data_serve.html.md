# enlace.data_serve

Serve a subfolder of an app’s data root read-only (app.toml `[data]`).

An app whose server side only hands out files from its data folder (an index
and the images it points at, a routine’s folder of media) declares it instead
of carrying a FastAPI route:

```default
[data]
root = "myapp"            # ~/.local/share/myapp (default: the app's name)
serve = ["spaces"]        # GET /api/myapp/spaces/<path> -> <root>/spaces/<path>
listing = false           # true: GET /api/myapp/spaces/ answers a JSON listing
```

`root` is a plain name (under `$XDG_DATA_HOME`, else `~/.local/share`) or
a path (`~`, `${VAR}` and `${VAR:-default}` expand; it must end up
absolute). Each `serve` entry is a plain sub-path of it.

The route sits under the app’s `route_prefix`, so whatever gate guards the
app guards its files (enlace core enforces nothing: the auth plugin’s gate
matches the prefix). It is read-only (`GET`/`HEAD`), follows no symlink
out of its folder, refuses `..` and any hidden file or folder (a segment
starting with `.`, also through a link), takes the content type from the
extension, answers `Range`, and is always `Cache-Control: private` so a
shared cache never keeps a gated file. A missing file or folder is a `404`,
never a crash. The listing, when on, names files and folders (never hidden
ones, never a link that leaves the folder or points at a hidden entry; at most
1000, then `truncated`) with the size of each file.

```pycon
>>> AppDataConfig(root="myapp", serve=["spaces"]).serve
['spaces']
```

### Module Attributes

| [`MAX_LISTING`](#enlace.data_serve.MAX_LISTING)           | The most entries one listing names; more are cut and flagged `truncated`.   |
|------------------------------------------------------------------------|-----------------------------------------------------------------------------|
| [`LISTING_CACHE_CONTROL`](#enlace.data_serve.LISTING_CACHE_CONTROL) | always revalidated, so a revoked grant shows at once.                       |

### Functions

| [`data_root`](#enlace.data_serve.data_root)(app, \*[, environ])      | The directory of *app*'s data root (`[data] root`, else the app's name).   |
|-------------------------------------------------------------------------------------|----------------------------------------------------------------------------|
| [`serve_prefix`](#enlace.data_serve.serve_prefix)(app)                  | Where the served folders hang: the app's API route.                        |
| [`served_folders`](#enlace.data_serve.served_folders)(app, \*[, environ]) | `{sub-path: directory}` of what *app* serves from its data root.           |

### Classes

| [`AppDataConfig`](#enlace.data_serve.AppDataConfig)(\*[, root, serve, listing, ...])   | An app's `[data]` table in `app.toml`.                                                                                 |
|---------------------------------------------------------------------------------------------------|------------------------------------------------------------------------------------------------------------------------|
| [`ServedFiles`](#enlace.data_serve.ServedFiles)(directory, \*[, listing, ...])       | [`DataFiles`](enlace.data_mounts.html.md#enlace.data_mounts.DataFiles) that hides dotfiles, can list. |

### *class* enlace.data_serve.AppDataConfig(\*, root='', serve=<factory>, listing=False, dirs=<factory>, runtime_dirs=<factory>)

Bases: `BaseModel`

An app’s `[data]` table in `app.toml`. Strict: a typo fails discovery.

#### model_config *: [ClassVar](https://docs.python.org/3/library/typing.html#typing.ClassVar)[ConfigDict]* *= {'extra': 'forbid'}*

Configuration for the model, should be a dictionary conforming to [`ConfigDict`][pydantic.config.ConfigDict].

### enlace.data_serve.LISTING_CACHE_CONTROL *= 'private, no-cache'*

always revalidated, so a revoked grant shows at once.

* **Type:**
  Header of a listing

### enlace.data_serve.MAX_LISTING *= 1000*

The most entries one listing names; more are cut and flagged `truncated`.

### *class* enlace.data_serve.ServedFiles(directory, `*`, listing=False, cache_control='private, max-age=86400')

Bases: [`DataFiles`](enlace.data_mounts.html.md#enlace.data_mounts.DataFiles)

[`DataFiles`](enlace.data_mounts.html.md#enlace.data_mounts.DataFiles) that hides dotfiles, can list.

#### *async* get_response(path, scope)

Returns an HTTP response, given the incoming path, method and request headers.

* **Return type:**
  `Response`

### enlace.data_serve.data_root(app, `*`, environ=None)

The directory of *app*’s data root (`[data] root`, else the app’s name).

* **Return type:**
  [`Path`](https://docs.python.org/3/library/pathlib.html#pathlib.Path)

### enlace.data_serve.serve_prefix(app)

Where the served folders hang: the app’s API route.

* **Return type:**
  [`str`](https://docs.python.org/3/builtins/stdtypes.html#str)

### enlace.data_serve.served_folders(app, `*`, environ=None)

`{sub-path: directory}` of what *app* serves from its data root.

* **Return type:**
  [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`Path`](https://docs.python.org/3/library/pathlib.html#pathlib.Path)]
