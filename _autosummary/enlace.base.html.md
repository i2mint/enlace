# enlace.base

Core data structures for enlace platform configuration.

enlace does not enforce access — that’s `enlace_auth`’s job. But enlace
*does* read `AppConfig.access` and `AppConfig.allowed_users` for one
narrow purpose: filtering the `/_apps` listing so authenticated users
don’t see entries they couldn’t open anyway. That makes the access string
vocabulary part of enlace’s contract — the values
`"public" | "local" | "protected:shared" | "protected:user"` are the
ones `enlace.access.can_see_app` understands; anything else is treated as
deny-by-default.

The fields are otherwise opaque to enlace: enforcement, session lookup,
allowlist matching at request time, and CSRF all live in the
`enlace_auth` plugin (passed in via `build_backend(..., plugins=[...])`).

Likewise, `[auth.*]` and `[stores.*]` tables in `platform.toml` are
preserved as untyped dicts on `PlatformConfig` so plugins can deserialize
them with their own models.

Any other top-level table is not read by enlace. `from_toml` logs a warning
for each one (a misnested `[oauth_server]` or a typo such as `[stores_]`
would otherwise vanish), unless `[platform] foreign_tables` declares it as
owned by another tool, and `enlace doctor` reports the same list.

### Module Attributes

| [`CONTAINED_LOAD_ERRORS`](#enlace.base.CONTAINED_LOAD_ERRORS)   | What a contained app-load failure may be.                                                                                                                        |
|--------------------------------------------------------------------------|------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| [`AppLoadStage`](#enlace.base.AppLoadStage)            | while discovery imported the entry module to detect its type, while `build_backend` loaded the sub-app, or while the gateway ran the sub-app's lifespan startup. |

### Functions

| [`unknown_toml_tables`](#enlace.base.unknown_toml_tables)(data, \*[, foreign_tables])   | Top-level keys of a parsed platform.toml that nobody claims, as messages.   |
|----------------------------------------------------------------------------------------------------|-----------------------------------------------------------------------------|

### Classes

| [`AppConfig`](#enlace.base.AppConfig)(\*, name, route_prefix[, ...])           | Resolved configuration for a single discovered app.                    |
|-----------------------------------------------------------------------------------------------------|------------------------------------------------------------------------|
| [`AppHttpConfig`](#enlace.base.AppHttpConfig)(\*[, max_body_bytes, ...])           | An app's `[http]` table in `app.toml`: how enlace treats its requests. |
| [`AppImportError`](#enlace.base.AppImportError)(\*, exception_type, message[, ...]) | Why an app could not be loaded, recorded instead of raised.            |
| [`BuildConfig`](#enlace.base.BuildConfig)(\*[, cwd, install, build, ...])        | Declarative build instructions for an app's compiled frontend.         |
| [`ConventionsConfig`](#enlace.base.ConventionsConfig)(\*[, entry_points, ...])         | Meta-conventions controlling how apps are discovered.                  |
| [`PlatformConfig`](#enlace.base.PlatformConfig)(\*[, apps_dir, apps_dirs, ...])     | Resolved configuration for the entire platform.                        |

### *class* enlace.base.AppConfig(\*, name, route_prefix, entry_module_path=None, app_type, app_attr='app', frontend_dir=None, source_dir=None, build=None, access='local', shared_password_env=None, allowed_users=<factory>, features=None, link_previews=None, user_store=False, display_name='', provenance=<factory>, analytics=<factory>, rate_limit=<factory>, response_headers=<factory>, http=<factory>, data_mounts=<factory>, data=<factory>, cross_origin_isolated=False, csrf=False, page_from_package=None, import_error=None, fail_hard=False, description='', keywords=<factory>, icon='', launchable=None, launch_url=None, listed=True, updated_at=None, mode='asgi', command=None, port=None, socket=None, env=<factory>, health_check_path='/health', ready_timeout=30.0, restart_policy='on-failure', max_retries=5, restart_delay_ms=100, forward_platform_credentials=False, sandbox_html=False, upstream_url=None, public_dir=None, \*\*extra_data)

Bases: `BaseModel`

Resolved configuration for a single discovered app.

`extra="allow"` lets plugin strategies (e.g. `enlace_docker`) carry
their own typed fields — `dockerfile`, `image`, `compose_file`,
`service`, etc. — without enlace having to enumerate them. The
plugin’s `BackendStrategy` reads them via attribute access
(`app.dockerfile`); enlace itself ignores them.

#### forward_platform_credentials *: [bool](https://docs.python.org/3/builtins/functions.html#bool)*

Forward the visitor’s platform session and CSRF credentials (cookies and
the `X-CSRF-Token` header) to the process. Off by default: a process app
is a separate program with its own dependencies, and bearer-token apps
such as MCP connectors never need them. Response filtering (no platform
`Set-Cookie`, `Clear-Site-Data` or `Service-Worker-Allowed`) applies
either way.

#### *property* has_frontend *: [bool](https://docs.python.org/3/builtins/functions.html#bool)*

Whether enlace serves a page for this app at `/{name}/`.

A frontend directory on disk, or a page shipped by a package
(`page_from_package`).

#### model_config *: [ClassVar](https://docs.python.org/3/library/typing.html#typing.ClassVar)[ConfigDict]* *= {'extra': 'allow'}*

Configuration for the model, should be a dictionary conforming to [`ConfigDict`][pydantic.config.ConfigDict].

#### sandbox_html *: [bool](https://docs.python.org/3/builtins/functions.html#bool)*

Serve the app’s page-like responses (everything but known non-document types such
as json, css, scripts, images) under `Content-Security-Policy: sandbox
allow-scripts allow-forms allow-popups` (process and external apps).
The page then has an opaque origin: it cannot read `enlace_csrf` or make a
credentialed same-origin request to `/auth/*` or another app (enlace#61
item 2). Off by default because a page that relies on same-origin cookies or
`localStorage` stops working under it; turn it on for an app whose pages
are not trusted with the visitor’s session.

### *class* enlace.base.AppHttpConfig(`*`, max_body_bytes=None, proxy_max_connections=None, proxy_pool_timeout=None)

Bases: `BaseModel`

An app’s `[http]` table in `app.toml`: how enlace treats its requests.

Strict: a misspelt key or a non-integer value fails discovery rather than
being ignored or coerced.

```pycon
>>> AppHttpConfig(max_body_bytes=50_000_000).max_body_bytes
50000000
```

#### model_config *: [ClassVar](https://docs.python.org/3/library/typing.html#typing.ClassVar)[ConfigDict]* *= {'extra': 'forbid'}*

Configuration for the model, should be a dictionary conforming to [`ConfigDict`][pydantic.config.ConfigDict].

#### proxy_pool()

The keyword arguments for `make_proxy_app` this table sets.

```pycon
>>> AppHttpConfig(proxy_max_connections=8).proxy_pool()
{'max_connections': 8}
```

* **Return type:**
  [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)

### *class* enlace.base.AppImportError(`*`, exception_type, message, entry_module_path=None, stage='discover')

Bases: `BaseModel`

Why an app could not be loaded, recorded instead of raised.

Recorded at discovery (`on_import_error="record"` — see
[`enlace.discover.discover_apps()`](enlace.discover.html.md#enlace.discover.discover_apps)) or at compose time, when
[`enlace.compose.build_backend()`](enlace.compose.html.md#enlace.compose.build_backend) contains a per-app load failure and
mounts a 500 stub in the app’s place (see [`enlace.degraded`](enlace.degraded.html.md#module-enlace.degraded) and
`misc/docs/decisions/0001-loud-and-local-app-load-failures.md`).

Importing a module runs arbitrary module-level code, so `exception_type`
is not necessarily an `ImportError`: the failure seen in production was a
`PermissionError` from a dependency reading a root-only dotenv at import.

The exception object itself is kept privately ([`exception`](#enlace.base.AppImportError.exception)) so a
caller that must refuse to boot can re-raise it with its real traceback.
It is never serialized.

#### *property* exception *: [Optional](https://docs.python.org/3/library/typing.html#typing.Optional)[[BaseException](https://docs.python.org/3/builtins/exceptions.html#BaseException)]*

The original exception, when this record was built from one.

#### *classmethod* from_exception(exc, entry_module_path=None, `*`, stage='discover')

Build a record from the exception the import (or load) raised.

* **Return type:**
  [`AppImportError`](#enlace.base.AppImportError)

#### model_config *: [ClassVar](https://docs.python.org/3/library/typing.html#typing.ClassVar)[ConfigDict]* *= {}*

Configuration for the model, should be a dictionary conforming to [`ConfigDict`][pydantic.config.ConfigDict].

#### model_post_init(context, `/`)

This function is meant to behave like a BaseModel method to initialize private attributes.

It takes context as an argument since that’s what pydantic-core passes when calling it.

* **Parameters:**
  * **self** (`BaseModel`) – The BaseModel instance.
  * **context** ([`Any`](https://docs.python.org/3/library/typing.html#typing.Any)) – The context.
* **Return type:**
  [`None`](https://docs.python.org/3/builtins/constants.html#None)

#### public_summary()

What may be shown to anyone: the exception class and the stage.

Never the message — it can carry server paths or configuration values
(the production `PermissionError` named the dotenv’s path).

* **Return type:**
  [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`str`](https://docs.python.org/3/builtins/stdtypes.html#str)]

### enlace.base.AppLoadStage

while discovery imported the entry
module to detect its type, while `build_backend` loaded the sub-app, or
while the gateway ran the sub-app’s lifespan startup.

* **Type:**
  Where an app-load failure happened

alias of [`Literal`](https://docs.python.org/3/library/typing.html#typing.Literal)[‘discover’, ‘compose’, ‘lifespan’]

### *class* enlace.base.BuildConfig(\*, cwd=None, install=None, build=None, env_vars=<factory>, outputs=<factory>)

Bases: `BaseModel`

Declarative build instructions for an app’s compiled frontend.

Mirrors the `[build]` table in `app.toml`. It describes the app, not
its deployment — a Vite/Next/esbuild app has a `build` command whether
or not enlace serves it — so it keeps the “apps don’t know about enlace”
principle intact. enlace (or any deployer) runs these as an explicit step
via `enlace build`; enlace never builds at request time.

`install` / `build` accept either a single string (split with
`shlex`) or a list of argv tokens. `cwd` is resolved relative to the
app directory at discovery time; `None` means “the app directory”.
`env_vars` is a *hint* of which env vars the build honours (e.g.
`VITE_API_BASE`) so deployers know what they may inject — enlace does
not choose values. `outputs` is an optional hint of produced paths.

#### model_config *: [ClassVar](https://docs.python.org/3/library/typing.html#typing.ClassVar)[ConfigDict]* *= {}*

Configuration for the model, should be a dictionary conforming to [`ConfigDict`][pydantic.config.ConfigDict].

### enlace.base.CONTAINED_LOAD_ERRORS *: [tuple](https://docs.python.org/3/builtins/stdtypes.html#tuple)[[type](https://docs.python.org/3/builtins/functions.html#type)[[BaseException](https://docs.python.org/3/builtins/exceptions.html#BaseException)], ...]* *= (<class 'Exception'>, <class 'SystemExit'>)*

What a contained app-load failure may be. Importing a module runs arbitrary
module-level code, so the net is `Exception`, not `ImportError` — plus
`SystemExit`, because a module that calls `sys.exit()` at import is a
broken app, and under a pre-forking server an uncaught one ends the worker
and with it every other app. `KeyboardInterrupt` is not caught: Ctrl-C
must still stop a dev server mid-boot.

### *class* enlace.base.ConventionsConfig(`*`, entry_points=['server.py', 'app.py', 'main.py'], app_attr='app', frontend_dir='frontend')

Bases: `BaseModel`

Meta-conventions controlling how apps are discovered.

#### model_config *: [ClassVar](https://docs.python.org/3/library/typing.html#typing.ClassVar)[ConfigDict]* *= {}*

Configuration for the model, should be a dictionary conforming to [`ConfigDict`][pydantic.config.ConfigDict].

### *class* enlace.base.PlatformConfig(\*, apps_dir=None, apps_dirs=<factory>, app_dirs=<factory>, shared_assets_dir=None, manifest_dir=None, index_page=True, api_docs=False, landing_app=None, domain='localhost', cors_origins=<factory>, backend_port=8000, app_load_failure='stub', frontend_port=3000, process_port_start=9100, socket_dir=PosixPath('/tmp/enlace'), conventions=<factory>, apps=<factory>, auth=<factory>, stores=<factory>, app_meta=<factory>, analytics=<factory>, trusted_proxies=<factory>, trust_unix_socket=False, max_body_bytes=104857600, foreign_tables=<factory>)

Bases: `BaseModel`

Resolved configuration for the entire platform.

#### *property* all_source_dirs *: [list](https://docs.python.org/3/builtins/stdtypes.html#list)[[Path](https://docs.python.org/3/library/pathlib.html#pathlib.Path)]*

All directories to watch (for reload, etc.).

#### check_conflicts()

Check for name and route conflicts across all apps.

Returns all conflicts found (not just the first), so the user can fix
them all at once.

* **Return type:**
  [`list`](https://docs.python.org/3/builtins/stdtypes.html#list)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str)]

#### *classmethod* from_toml(path=PosixPath('platform.toml'))

Load configuration from a TOML file, falling back to defaults.

Relative `apps_dirs` / `app_dirs` / `shared_assets_dir` entries
in the TOML are resolved against the **TOML file’s own directory**,
not the process working directory. This makes a platform config
host-portable: the same file works wherever the repo is checked out,
as long as sibling app repos keep their relative layout. Absolute
(and `~`-prefixed) paths are left untouched.

Reads environment variables as overrides (applied *after* relative
resolution, so env values are taken verbatim — host-specific by
design):

- ENLACE_APPS_DIRS (pathsep-delimited): container directories
- ENLACE_APP_DIRS (pathsep-delimited): individual app directories
- ENLACE_APPS_DIR (legacy): single container directory

Top-level tables enlace does not read are logged as warnings (and
kept on [`unknown_tables`](#enlace.base.PlatformConfig.unknown_tables)) unless `[platform] foreign_tables`
lists them; they are never an error, since a platform.toml may carry
tables for other tools.

* **Parameters:**
  **path** ([`Union`](https://docs.python.org/3/library/typing.html#typing.Union)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`Path`](https://docs.python.org/3/library/pathlib.html#pathlib.Path)]) – Path to platform.toml (a `str` or `Path`). If the file
  doesn’t exist, returns a PlatformConfig with all default values.
* **Return type:**
  [`PlatformConfig`](#enlace.base.PlatformConfig)

#### model_config *: [ClassVar](https://docs.python.org/3/library/typing.html#typing.ClassVar)[ConfigDict]* *= {}*

Configuration for the model, should be a dictionary conforming to [`ConfigDict`][pydantic.config.ConfigDict].

#### model_post_init(context, `/`)

This function is meant to behave like a BaseModel method to initialize private attributes.

It takes context as an argument since that’s what pydantic-core passes when calling it.

* **Parameters:**
  * **self** (`BaseModel`) – The BaseModel instance.
  * **context** ([`Any`](https://docs.python.org/3/library/typing.html#typing.Any)) – The context.
* **Return type:**
  [`None`](https://docs.python.org/3/builtins/constants.html#None)

#### *property* unknown_tables *: [list](https://docs.python.org/3/builtins/stdtypes.html#list)[[str](https://docs.python.org/3/builtins/stdtypes.html#str)]*

Unclaimed top-level tables in the loaded platform.toml, as messages.

### enlace.base.unknown_toml_tables(data, `*`, foreign_tables=())

Top-level keys of a parsed platform.toml that nobody claims, as messages.

A key is claimed when enlace reads it (`ENLACE_TABLES`) or when the
config declares it in `foreign_tables`. Each message names the key and,
when one is close, the enlace table it was probably meant to be.

```pycon
>>> unknown_toml_tables({"platform": {}, "deploy": {}, "stores_": {}},
...                     foreign_tables=["deploy"])
['[stores_] is not an enlace table and is ignored (did you mean [stores]?)']
```

* **Return type:**
  [`list`](https://docs.python.org/3/builtins/stdtypes.html#list)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str)]
