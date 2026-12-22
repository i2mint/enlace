"""Core data structures for enlace platform configuration.

enlace does not enforce access — that's ``enlace_auth``'s job. But enlace
*does* read ``AppConfig.access`` and ``AppConfig.allowed_users`` for one
narrow purpose: filtering the ``/_apps`` listing so authenticated users
don't see entries they couldn't open anyway. That makes the access string
vocabulary part of enlace's contract — the values
``"public" | "local" | "protected:shared" | "protected:user"`` are the
ones ``enlace.access.can_see_app`` understands; anything else is treated as
deny-by-default.

The fields are otherwise opaque to enlace: enforcement, session lookup,
allowlist matching at request time, and CSRF all live in the
``enlace_auth`` plugin (passed in via ``build_backend(..., plugins=[...])``).

Likewise, ``[auth.*]`` and ``[stores.*]`` tables in ``platform.toml`` are
preserved as untyped dicts on ``PlatformConfig`` so plugins can deserialize
them with their own models.

Any other top-level table is not read by enlace. ``from_toml`` logs a warning
for each one (a misnested ``[oauth_server]`` or a typo such as ``[stores_]``
would otherwise vanish), unless ``[platform] foreign_tables`` declares it as
owned by another tool, and ``enlace doctor`` reports the same list.
"""

import difflib
import logging
import os
import shlex
import sys
from pathlib import Path
from typing import Any, Iterable, Literal, Optional, Union

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    PrivateAttr,
    field_validator,
    model_validator,
)

from enlace.analytics import AppAnalyticsConfig, PlatformAnalyticsConfig
from enlace.appmeta import AppMetaConfig
from enlace.body_limit import DEFAULT_MAX_BODY_BYTES
from enlace.data_serve import AppDataConfig
from enlace.package_page import PackagePageConfig

if sys.version_info >= (3, 11):
    import tomllib
else:
    try:
        import tomllib
    except ImportError:
        import tomli as tomllib  # type: ignore[no-redef]

_logger = logging.getLogger("enlace.config")

# The top-level platform.toml tables enlace itself reads (see
# PlatformConfig.from_toml). Anything else is a typo, a misnested table, or a
# table owned by another tool (declared via [platform] foreign_tables).
ENLACE_TABLES = frozenset(
    {"platform", "conventions", "auth", "stores", "app_meta", "analytics"}
)


def unknown_toml_tables(data: dict, *, foreign_tables: Iterable[str] = ()) -> list[str]:
    """Top-level keys of a parsed platform.toml that nobody claims, as messages.

    A key is claimed when enlace reads it (:data:`ENLACE_TABLES`) or when the
    config declares it in ``foreign_tables``. Each message names the key and,
    when one is close, the enlace table it was probably meant to be.

    >>> unknown_toml_tables({"platform": {}, "deploy": {}, "stores_": {}},
    ...                     foreign_tables=["deploy"])
    ['[stores_] is not an enlace table and is ignored (did you mean [stores]?)']
    """
    claimed = ENLACE_TABLES | set(foreign_tables)
    messages = []
    for key in data:
        if key in claimed:
            continue
        msg = f"[{key}] is not an enlace table and is ignored"
        close = difflib.get_close_matches(key.lower(), sorted(ENLACE_TABLES), n=1)
        if close:
            msg += f" (did you mean [{close[0]}]?)"
        messages.append(msg)
    return messages


class ConventionsConfig(BaseModel):
    """Meta-conventions controlling how apps are discovered."""

    entry_points: list[str] = Field(
        default=["server.py", "app.py", "main.py"],
        description="Ordered list of filenames to search for as backend entry points",
    )
    app_attr: str = Field(
        default="app",
        description="Attribute name to look up on the entry module for an ASGI app",
    )
    frontend_dir: str = Field(
        default="frontend",
        description="Subdirectory name containing frontend assets",
    )


class BuildConfig(BaseModel):
    """Declarative build instructions for an app's compiled frontend.

    Mirrors the ``[build]`` table in ``app.toml``. It describes the app, not
    its deployment — a Vite/Next/esbuild app has a ``build`` command whether
    or not enlace serves it — so it keeps the "apps don't know about enlace"
    principle intact. enlace (or any deployer) runs these as an explicit step
    via ``enlace build``; enlace never builds at request time.

    ``install`` / ``build`` accept either a single string (split with
    ``shlex``) or a list of argv tokens. ``cwd`` is resolved relative to the
    app directory at discovery time; ``None`` means "the app directory".
    ``env_vars`` is a *hint* of which env vars the build honours (e.g.
    ``VITE_API_BASE``) so deployers know what they may inject — enlace does
    not choose values. ``outputs`` is an optional hint of produced paths.
    """

    cwd: Optional[Path] = None
    install: Optional[list[str]] = None
    build: Optional[list[str]] = None
    env_vars: list[str] = Field(default_factory=list)
    outputs: list[str] = Field(default_factory=list)

    @field_validator("install", "build", mode="before")
    @classmethod
    def _split_commands(cls, v):
        """Accept a shell string or an argv list for command fields."""
        if isinstance(v, str):
            return shlex.split(v)
        return v


#: What a contained app-load failure may be. Importing a module runs arbitrary
#: module-level code, so the net is ``Exception``, not ``ImportError`` — plus
#: ``SystemExit``, because a module that calls ``sys.exit()`` at import is a
#: broken app, and under a pre-forking server an uncaught one ends the worker
#: and with it every other app. ``KeyboardInterrupt`` is not caught: Ctrl-C
#: must still stop a dev server mid-boot.
CONTAINED_LOAD_ERRORS: tuple[type[BaseException], ...] = (Exception, SystemExit)

#: Where an app-load failure happened: while discovery imported the entry
#: module to detect its type, while ``build_backend`` loaded the sub-app, or
#: while the gateway ran the sub-app's lifespan startup.
AppLoadStage = Literal["discover", "compose", "lifespan"]


class AppImportError(BaseModel):
    """Why an app could not be loaded, recorded instead of raised.

    Recorded at discovery (``on_import_error="record"`` — see
    :func:`enlace.discover.discover_apps`) or at compose time, when
    :func:`enlace.compose.build_backend` contains a per-app load failure and
    mounts a 500 stub in the app's place (see :mod:`enlace.degraded` and
    ``misc/docs/decisions/0001-loud-and-local-app-load-failures.md``).

    Importing a module runs arbitrary module-level code, so ``exception_type``
    is not necessarily an ``ImportError``: the failure seen in production was a
    ``PermissionError`` from a dependency reading a root-only dotenv at import.

    The exception object itself is kept privately (:attr:`exception`) so a
    caller that must refuse to boot can re-raise it with its real traceback.
    It is never serialized.
    """

    exception_type: str
    message: str
    entry_module_path: Optional[Path] = None
    stage: AppLoadStage = "discover"
    _exception: Optional[BaseException] = PrivateAttr(default=None)

    @classmethod
    def from_exception(
        cls,
        exc: BaseException,
        entry_module_path: Optional[Path] = None,
        *,
        stage: AppLoadStage = "discover",
    ) -> "AppImportError":
        """Build a record from the exception the import (or load) raised."""
        record = cls(
            exception_type=type(exc).__name__,
            message=str(exc),
            entry_module_path=entry_module_path,
            stage=stage,
        )
        record._exception = exc
        return record

    @property
    def exception(self) -> Optional[BaseException]:
        """The original exception, when this record was built from one."""
        return self._exception

    def public_summary(self) -> dict[str, str]:
        """What may be shown to anyone: the exception class and the stage.

        Never the message — it can carry server paths or configuration values
        (the production ``PermissionError`` named the dotenv's path).
        """
        return {"exception_type": self.exception_type, "stage": self.stage}

    def __str__(self) -> str:
        return f"{self.exception_type}: {self.message}"


class AppHttpConfig(BaseModel):
    """An app's ``[http]`` table in ``app.toml``: how enlace treats its requests.

    Strict: a misspelt key or a non-integer value fails discovery rather than
    being ignored or coerced.

    >>> AppHttpConfig(max_body_bytes=50_000_000).max_body_bytes
    50000000
    """

    model_config = ConfigDict(extra="forbid")

    max_body_bytes: Optional[int] = Field(
        default=None,
        ge=0,
        strict=True,
        description=(
            "Largest request body the app accepts, in bytes; a larger one gets "
            "413 before the app reads it. Unset: the platform's "
            "``max_body_bytes``. ``0``: no cap. See enlace.body_limit."
        ),
    )
    proxy_max_connections: Optional[int] = Field(
        default=None,
        ge=1,
        strict=True,
        description=(
            "For a ``process`` or ``external`` app: upstream connections its proxy "
            "may hold at once, per gateway worker (a streaming response holds one "
            "while its client stays). Unset: enlace.proxy's "
            "``DEFAULT_MAX_UPSTREAM_CONNECTIONS``."
        ),
    )
    proxy_pool_timeout: Optional[float] = Field(
        default=None,
        gt=0,
        strict=True,
        description=(
            "Seconds a request waits for a free upstream connection before the "
            "proxy answers 503 with Retry-After. Unset: enlace.proxy's "
            "``DEFAULT_POOL_TIMEOUT_S``."
        ),
    )

    def proxy_pool(self) -> dict:
        """The keyword arguments for ``make_proxy_app`` this table sets.

        >>> AppHttpConfig(proxy_max_connections=8).proxy_pool()
        {'max_connections': 8}
        """
        given = {
            "max_connections": self.proxy_max_connections,
            "pool_timeout": self.proxy_pool_timeout,
        }
        return {k: v for k, v in given.items() if v is not None}


class AppConfig(BaseModel):
    """Resolved configuration for a single discovered app.

    ``extra="allow"`` lets plugin strategies (e.g. ``enlace_docker``) carry
    their own typed fields — ``dockerfile``, ``image``, ``compose_file``,
    ``service``, etc. — without enlace having to enumerate them. The
    plugin's ``BackendStrategy`` reads them via attribute access
    (``app.dockerfile``); enlace itself ignores them.
    """

    model_config = ConfigDict(extra="allow")

    name: str
    route_prefix: str
    entry_module_path: Optional[Path] = None
    app_type: Literal["asgi_app", "functions", "frontend_only"]
    app_attr: str = "app"
    frontend_dir: Optional[Path] = None
    source_dir: Optional[Path] = None
    # Declarative frontend build (from app.toml's [build] table). Mode-agnostic
    # — any app with a compiled frontend can declare it. Run via `enlace build`
    # as an explicit pre-deploy step; never at request time. See BuildConfig.
    build: Optional[BuildConfig] = None
    # Auth policy field. Consumed by enlace_auth (if installed) — enlace
    # itself does not interpret this. Free-form string to avoid coupling
    # enlace's data model to auth's vocabulary; enlace_auth normalizes it.
    access: str = "local"
    shared_password_env: Optional[str] = None
    allowed_users: list[str] = Field(
        default_factory=list,
        description=(
            "Restrict access to these specific user emails. When non-empty, "
            "requests authenticated as anyone else are rejected (for "
            "access=protected:user apps) or the app is hidden (from /_apps). "
            "Empty list means any authenticated user allowed."
        ),
    )
    # Opaque to enlace (Any, never validated here), like allowed_users' entries: the
    # auth plugin owns the vocabulary and reports a bad value without stopping
    # the platform (enlace_auth.features).
    features: Optional[Any] = Field(
        default=None,
        description=(
            "app.toml [features]: the app's per-user feature switches, carried "
            "as written for the auth plugin (see enlace_auth.features)."
        ),
    )
    # Opaque to enlace too, for the same reason.
    link_previews: Optional[Any] = Field(
        default=None,
        description=(
            "app.toml link_previews: the file, inside the app's frontend folder, "
            "that names the gated pages whose title, line and picture the sign-in "
            "page may show (see enlace_auth.auth.link_previews)."
        ),
    )
    user_store: bool = Field(
        default=False,
        description=(
            "Offer this app a per-user store to signed-in visitors even when its "
            "access is not protected:user (e.g. a public app with optional sign-in). "
            "Consumed by enlace_auth, like ``access``; enlace itself does not "
            "interpret it."
        ),
    )
    display_name: str = ""
    provenance: dict[str, str] = Field(default_factory=dict)

    # Privacy-first page-view analytics (app.toml's [analytics] table). Off
    # unless the app opts in with mode = "privacy". See enlace.analytics.
    analytics: AppAnalyticsConfig = Field(default_factory=AppAnalyticsConfig)
    # Per-client request limits (app.toml's [rate_limit] table), keyed
    # "[METHOD] /path" relative to route_prefix, valued "N/unit". Off unless
    # declared. Enforced by enlace in front of the app; see enlace.ratelimit.
    rate_limit: dict[str, str] = Field(default_factory=dict)
    # Headers enlace adds to every response under a sub-path of the app
    # (app.toml's [response_headers] table, "sub-path" = {header = value}, "/"
    # for the whole app). Off unless declared. See enlace.response_headers.
    response_headers: dict[str, dict[str, str]] = Field(default_factory=dict)
    # How enlace treats the app's requests (app.toml's [http] table), e.g. a
    # larger body cap for an upload app. See enlace.body_limit.
    http: AppHttpConfig = Field(default_factory=AppHttpConfig)
    # Read-only data directories served under the app's route (app.toml's
    # [data_mounts] table, "sub-path" = "directory"). See enlace.data_mounts.
    data_mounts: dict[str, str] = Field(default_factory=dict)
    # A subfolder of the app's data root served read-only under its API route
    # (app.toml's [data] table: root, serve, listing). See enlace.data_serve.
    data: AppDataConfig = Field(default_factory=AppDataConfig)
    # Serve the app (true) or some of its sub-paths (a list, e.g. ["lab"])
    # cross-origin isolated: COOP + COEP + CORP, so its pages get
    # SharedArrayBuffer. Off by default: it stops third-party embeds loading.
    cross_origin_isolated: Union[bool, list[str]] = False
    # CSRF enforcement on the app's own write paths (app.toml ``csrf``): true
    # for the whole app, or a list of sub-paths (e.g. ["edit"]). Consumed by
    # enlace_auth, like ``access``; enlace itself only validates the shape.
    # Off by default: requests to the app's API are then CSRF-exempt.
    csrf: Union[bool, list[str]] = False

    # The app's page ships inside a Python package (app.toml's
    # ``page_from_package``): enlace serves the shell at /{name}/ and the
    # package's files at {route_prefix}/ui/. See enlace.package_page.
    page_from_package: Optional[PackagePageConfig] = None

    # Set when discovery ran with ``on_import_error="record"`` and this app's
    # entry module raised on import, or when ``build_backend`` could not load
    # the app and mounted a 500 stub in its place (``stage="compose"``).
    # ``None`` on every healthy app. A set value is never silent: /_meta,
    # /_apps, ``enlace doctor`` and the logs all report it.
    import_error: Optional[AppImportError] = None

    # Refuse to boot the platform when this app cannot be loaded, instead of
    # mounting a 500 stub in its place (app.toml ``fail_hard = true``). For an
    # app that would rather be absent than serve errors; see
    # ``PlatformConfig.app_load_failure`` for the platform-wide switch.
    fail_hard: bool = False

    # App-launcher metadata. Resolved at discovery from app.toml + harvested
    # sources (manifest, index.html <head>, package.json, pyproject) — see
    # enlace.appmeta. `keywords` is the union of every app-declared source;
    # `icon` is an app-dir-relative path, an emoji/glyph, a data: URI, an
    # absolute https URL, or "" (⇒ a generated monogram at serve time).
    # `launchable=None` means "derive from mode" (see compose._app_launch).
    description: str = ""
    keywords: list[str] = Field(default_factory=list)
    icon: str = ""
    launchable: Optional[bool] = None
    launch_url: Optional[str] = Field(
        default=None,
        description=(
            "An absolute https URL the launcher opens for this app instead of its "
            "own mount (``/{name}/``): a link app, whose real home is elsewhere "
            "(another host, GitHub Pages). The app keeps its tile, icon and "
            "metadata here; whatever it serves at ``/{name}/`` (a redirect page, "
            "say) is for visitors who type that address."
        ),
    )
    listed: bool = Field(
        default=True,
        description=(
            "Whether the app appears in the launcher listing (``GET /_apps`` and "
            "the built-in ``/`` index). ``listed = false`` in app.toml makes the "
            "app link-only: it is still served at its URL exactly as before "
            "(access is governed by ``access`` alone), it is just not advertised. "
            "Launcher-metadata editors (``can_edit_meta``) still see it in "
            '``/_apps``, flagged ``"listed": false``.'
        ),
    )

    # When this app's source last changed (ISO-8601), for the launcher's "last
    # updated" sort. NOT declared in app.toml — it is stamped onto the config at
    # startup from the app's deploy manifest (``SourceRef.committed_at``), because
    # only the deploy tool can see the git history. ``None`` when there is no
    # manifest yet, which the launcher renders as "unknown" and sorts last.
    updated_at: Optional[str] = None

    # Mode: how this app is served (orthogonal to app_type which is what was
    # detected). Free-form string validated against the strategy registry —
    # see ``enlace.strategies`` for the open/closed extension point.
    mode: str = "asgi"

    # Process-mode fields
    command: Optional[list[str]] = None
    port: Optional[int] = None
    socket: Optional[str] = None
    env: dict[str, str] = Field(default_factory=dict)
    health_check_path: str = "/health"
    ready_timeout: float = 30.0
    restart_policy: Literal["always", "on-failure", "never"] = "on-failure"
    max_retries: int = 5
    restart_delay_ms: int = 100
    #: Forward the visitor's platform session and CSRF credentials (cookies and
    #: the ``X-CSRF-Token`` header) to the process. Off by default: a process app
    #: is a separate program with its own dependencies, and bearer-token apps
    #: such as MCP connectors never need them. Response filtering (no platform
    #: ``Set-Cookie``, ``Clear-Site-Data`` or ``Service-Worker-Allowed``) applies
    #: either way.
    forward_platform_credentials: bool = False
    #: Serve the app's page-like responses (everything but known non-document types such
    #: as json, css, scripts, images) under ``Content-Security-Policy: sandbox
    #: allow-scripts allow-forms allow-popups`` (process and external apps).
    #: The page then has an opaque origin: it cannot read ``enlace_csrf`` or make a
    #: credentialed same-origin request to ``/auth/*`` or another app (enlace#61
    #: item 2). Off by default because a page that relies on same-origin cookies or
    #: ``localStorage`` stops working under it; turn it on for an app whose pages
    #: are not trusted with the visitor's session.
    sandbox_html: bool = False

    # External-mode fields
    upstream_url: Optional[str] = None

    # Static-mode fields
    public_dir: Optional[Path] = None

    @property
    def has_frontend(self) -> bool:
        """Whether enlace serves a page for this app at ``/{name}/``.

        A frontend directory on disk, or a page shipped by a package
        (``page_from_package``).
        """
        if self.page_from_package is not None:
            return True
        return bool(self.frontend_dir and self.frontend_dir.is_dir())

    @field_validator("launch_url")
    @classmethod
    def _validate_launch_url(cls, v: Optional[str]) -> Optional[str]:
        if v is None:
            return v
        v = v.strip()
        if not v.startswith("https://") or len(v) <= len("https://"):
            raise ValueError(f"launch_url must be an absolute https:// URL, got {v!r}")
        return v

    @field_validator("rate_limit")
    @classmethod
    def _validate_rate_limit(cls, v: dict[str, str]) -> dict[str, str]:
        from enlace.ratelimit import validate_rate_limits

        return validate_rate_limits(v)

    @field_validator("data_mounts", mode="before")
    @classmethod
    def _validate_data_mounts(cls, v):
        from enlace.data_mounts import validate_data_mounts

        return validate_data_mounts(v)

    @field_validator("response_headers", mode="before")
    @classmethod
    def _validate_response_headers(cls, v):
        from enlace.response_headers import validate_response_headers

        return validate_response_headers(v)

    @field_validator("cross_origin_isolated", mode="before")
    @classmethod
    def _validate_cross_origin_isolated(cls, v):
        from enlace.response_headers import validate_cross_origin_isolated

        return validate_cross_origin_isolated(v)

    @field_validator("csrf", mode="before")
    @classmethod
    def _validate_csrf(cls, v):
        from enlace.response_headers import validate_subpath_switch

        return validate_subpath_switch(v, key="csrf")

    @model_validator(mode="after")
    def _default_display_name(self):
        if not self.display_name:
            self.display_name = self.name.replace("_", " ").title()
        return self

    @model_validator(mode="after")
    def _page_needs_a_route(self):
        if self.page_from_package is not None and self.mode == "static":
            raise ValueError(
                f"app {self.name!r}: page_from_package needs an API route to serve "
                "the page's files under; a mode='static' app has none"
            )
        return self

    @model_validator(mode="after")
    def _sandbox_needs_a_proxy(self):
        if self.sandbox_html and self.mode in ("asgi", "static"):
            raise ValueError(
                f"app {self.name!r}: sandbox_html applies to a proxied app "
                f"(mode='process' or 'external'), and a mode={self.mode!r} app is not "
                "proxied: the setting would silently do nothing"
            )
        return self

    @model_validator(mode="after")
    def _validate_mode_fields(self):
        """Delegate per-mode validation to the registered strategy.

        The strategy decides what fields are required for its mode. Unknown
        modes surface as a ``ValueError`` from the registry with an
        actionable message (e.g. \"install enlace_docker for docker\").
        """
        # Lazy import: enlace.strategies must not be a hard dependency of
        # enlace.base — strategies imports base via TYPE_CHECKING only.
        from enlace.strategies import get_strategy

        strategy = get_strategy(self.mode)
        strategy.validate(self)
        return self


class PlatformConfig(BaseModel):
    """Resolved configuration for the entire platform."""

    # Deprecated scalar — folded into apps_dirs by the validator below.
    apps_dir: Optional[Path] = Field(default=None, exclude=True)

    # Directories that CONTAIN app subdirectories (walk children).
    apps_dirs: list[Path] = Field(default_factory=list)

    # Individual directories that ARE apps (discover directly).
    app_dirs: list[Path] = Field(default_factory=list)

    # Directory containing shared static assets (e.g. shared.css) served at /.
    shared_assets_dir: Optional[Path] = None

    # Directory where the deploy tool drops {app}.json build-identity files.
    # When unset, enlace's /_meta endpoints serve minimal stubs (app name +
    # enlace_version) so the diagnostic plumbing exists from day one. See
    # enlace.manifest for the manifest schema.
    manifest_dir: Optional[Path] = None

    index_page: bool = Field(
        default=True,
        description="Serve an auto-generated index page at / listing all apps",
    )
    api_docs: bool = Field(
        default=False,
        description=(
            "Serve the platform app's own API docs (``/docs``, ``/redoc``, "
            "``/openapi.json``). Off by default: the schema lists every mounted "
            "route (admin ones included) to anonymous visitors. ``true`` serves "
            "all three, e.g. on a local dev platform. Apps' own docs are theirs."
        ),
    )
    landing_app: Optional[str] = Field(
        default=None,
        description=(
            "Name of a discovered app whose frontend should serve /. "
            "Overrides the built-in index_page. The app's frontend assets "
            "replace the default enlace index."
        ),
    )
    domain: str = "localhost"
    cors_origins: list[str] = Field(
        default_factory=lambda: ["*"],
        description=(
            "Origins allowed to call the platform cross-origin (CORS). "
            '``["*"]`` (default): any origin, WITHOUT credentials -- a page on '
            "another origin can read public responses but never a signed-in "
            "user's. An explicit list (e.g. "
            '``["https://app.example.com"]``): only those origins, WITH '
            "credentials. ``[]``: no CORS headers at all (same-origin only)."
        ),
    )
    backend_port: int = 8000
    app_load_failure: Literal["stub", "raise"] = Field(
        default="stub",
        description=(
            "What the gateway does when an asgi-mode app cannot be imported or "
            'loaded. ``"stub"`` (default): mount a 500 stub for that app only and '
            "report it in /_meta, /_apps, ``enlace doctor`` and the logs; every "
            'other app serves. ``"raise"``: refuse to boot, as before 0.1.50. A '
            "single app can ask for ``raise`` with ``fail_hard = true`` in its "
            "app.toml. Platform configuration errors always refuse to boot."
        ),
    )

    @field_validator("trusted_proxies")
    @classmethod
    def _check_trusted_proxies(cls, proxies: list[str]) -> list[str]:
        """Every entry must parse as an IP or CIDR, so a typo fails at load."""
        from enlace.ratelimit import parse_networks

        parse_networks(proxies)
        return proxies

    @field_validator("cors_origins")
    @classmethod
    def _check_cors_origins(cls, origins: list[str]) -> list[str]:
        """Refuse CORS lists that would silently misbehave or re-open exposure.

        - ``"*"`` must stand alone: mixed with named origins it would drop
          credentials for them too.
        - ``"null"`` is refused: any sandboxed iframe or ``data:`` page sends
          ``Origin: null``, so allowing it with credentials lets any site in.
        - Named origins must be ``scheme://host[:port]`` (no path, no trailing
          slash) -- anything else never matches a browser's ``Origin``.
        """
        from urllib.parse import urlsplit

        if "*" in origins:
            if len(origins) > 1:
                raise ValueError(
                    'cors_origins: "*" cannot be combined with named origins '
                    '(use ["*"] for anonymous access from anywhere, or list '
                    "the origins that may send credentials)"
                )
            return origins
        for origin in origins:
            if origin.strip().lower() == "null":
                raise ValueError('cors_origins: "null" is not allowed')
            parts = urlsplit(origin)
            if (
                parts.scheme not in ("http", "https")
                or not parts.netloc
                or parts.path
                or parts.query
                or parts.fragment
                or "@" in parts.netloc
            ):
                raise ValueError(
                    f"cors_origins: {origin!r} is not an origin "
                    "(expected scheme://host[:port], no path or trailing slash)"
                )
        return origins

    frontend_port: int = 3000
    process_port_start: int = 9100
    socket_dir: Path = Field(default=Path("/tmp/enlace"))
    conventions: ConventionsConfig = Field(default_factory=ConventionsConfig)
    apps: list[AppConfig] = Field(default_factory=list)
    # Auth + stores configuration is preserved as untyped dicts so plugins
    # (e.g. enlace_auth) can deserialize them with their own pydantic models
    # without enlace having to know the schema.
    auth: dict[str, Any] = Field(default_factory=dict)
    stores: dict[str, dict[str, Any]] = Field(default_factory=dict)
    # App-launcher metadata config (platform.toml [app_meta]). `default_icon`
    # and `apps` (Tier B static overrides) are read by enlace core; `editors`
    # and `store_path` are carried for the enlace_auth plugin (the editable
    # overlay's authz + persistence), which enlace core never interprets.
    app_meta: AppMetaConfig = Field(default_factory=AppMetaConfig)
    # Platform-wide analytics settings (platform.toml [analytics]): storage,
    # retention, timezone. Apps opt in individually; see enlace.analytics.
    analytics: PlatformAnalyticsConfig = Field(default_factory=PlatformAnalyticsConfig)
    # Reverse proxies (IPs or CIDRs) whose X-Forwarded-For names the client,
    # for per-client rate limits ([platform] trusted_proxies). Empty: the ASGI
    # peer address is used as is. See enlace.ratelimit.
    trusted_proxies: list[str] = Field(default_factory=list)
    # Trust X-Forwarded-For on connections with no peer address: a proxy that
    # reaches the gateway over a unix socket (uvicorn --uds). Off: such clients
    # share one "unknown" bucket. See enlace.ratelimit.
    trust_unix_socket: bool = False
    max_body_bytes: int = Field(
        default=DEFAULT_MAX_BODY_BYTES,
        ge=0,
        strict=True,
        description=(
            "Largest request body any app accepts, in bytes, unless its app.toml "
            "``[http] max_body_bytes`` says otherwise; a larger one gets 413 "
            "before it is read. ``0``: no platform-wide cap. See enlace.body_limit."
        ),
    )
    foreign_tables: list[str] = Field(
        default_factory=list,
        description=(
            "Top-level platform.toml tables owned by another tool (e.g. a "
            "deploy script's ``[deploy]``). enlace ignores them without the "
            "unknown-table warning."
        ),
    )
    # Messages for the unclaimed top-level tables from_toml found; read by
    # `enlace doctor`. Empty for a config built in code.
    _unknown_tables: list[str] = PrivateAttr(default_factory=list)

    @property
    def unknown_tables(self) -> list[str]:
        """Unclaimed top-level tables in the loaded platform.toml, as messages."""
        return list(self._unknown_tables)

    @model_validator(mode="after")
    def _normalize_dirs(self):
        """Merge deprecated apps_dir into apps_dirs for backward compat."""
        if self.apps_dir is not None and self.apps_dir not in self.apps_dirs:
            self.apps_dirs.insert(0, self.apps_dir)
        if not self.apps_dirs and not self.app_dirs:
            self.apps_dirs = [Path("apps")]
        return self

    @property
    def all_source_dirs(self) -> list[Path]:
        """All directories to watch (for reload, etc.)."""
        return list(self.apps_dirs) + list(self.app_dirs)

    @classmethod
    def from_toml(
        cls, path: Union[str, Path] = Path("platform.toml")
    ) -> "PlatformConfig":
        """Load configuration from a TOML file, falling back to defaults.

        Relative ``apps_dirs`` / ``app_dirs`` / ``shared_assets_dir`` entries
        in the TOML are resolved against the **TOML file's own directory**,
        not the process working directory. This makes a platform config
        host-portable: the same file works wherever the repo is checked out,
        as long as sibling app repos keep their relative layout. Absolute
        (and ``~``-prefixed) paths are left untouched.

        Reads environment variables as overrides (applied *after* relative
        resolution, so env values are taken verbatim — host-specific by
        design):
        - ENLACE_APPS_DIRS (pathsep-delimited): container directories
        - ENLACE_APP_DIRS (pathsep-delimited): individual app directories
        - ENLACE_APPS_DIR (legacy): single container directory

        Top-level tables enlace does not read are logged as warnings (and
        kept on :attr:`unknown_tables`) unless ``[platform] foreign_tables``
        lists them; they are never an error, since a platform.toml may carry
        tables for other tools.

        Args:
            path: Path to platform.toml (a ``str`` or ``Path``). If the file
                  doesn't exist, returns a PlatformConfig with all default values.
        """
        path = Path(path)
        if not path.exists():
            data = {}
        else:
            try:
                with open(path, "rb") as f:
                    data = tomllib.load(f)
            except Exception as e:
                raise ValueError(f"Failed to parse {path}: {e}") from e

        platform_data = data.get("platform", {})
        conventions_data = data.get("conventions", {})
        if conventions_data:
            platform_data["conventions"] = conventions_data

        # Auth and stores tables are forwarded verbatim as dicts; plugins
        # such as enlace_auth deserialize them with their own models.
        auth_data = data.get("auth")
        if auth_data is not None:
            platform_data["auth"] = auth_data
        stores_data = data.get("stores")
        if stores_data is not None:
            platform_data["stores"] = stores_data
        # [app_meta] table — the app-launcher metadata config.
        app_meta_data = data.get("app_meta")
        if app_meta_data is not None:
            platform_data["app_meta"] = app_meta_data
        # [analytics] table — storage/retention for per-app analytics.
        analytics_data = data.get("analytics")
        if analytics_data is not None:
            platform_data["analytics"] = analytics_data

        # Resolve relative path-like fields against the TOML file's own
        # directory (not the CWD), so the config is host-portable. Done
        # before env overrides — env values are intentionally verbatim.
        base_dir = path.resolve().parent

        def _resolve(value: Any) -> Path:
            p = Path(value).expanduser()
            return p if p.is_absolute() else (base_dir / p).resolve()

        for key in ("apps_dirs", "app_dirs"):
            if key in platform_data:
                platform_data[key] = [_resolve(d) for d in platform_data[key]]
        for key in ("shared_assets_dir", "apps_dir", "manifest_dir"):
            if key in platform_data:
                platform_data[key] = _resolve(platform_data[key])
        # [app_meta].store_path / icons_dir are path-like too; resolve them
        # against the TOML dir for the same host-portability reason (a
        # ~-prefixed/absolute value is left as-is by _resolve).
        app_meta = platform_data.get("app_meta")
        if isinstance(app_meta, dict):
            for key in ("store_path", "icons_dir"):
                if app_meta.get(key):
                    app_meta[key] = _resolve(app_meta[key])

        analytics = platform_data.get("analytics")
        if isinstance(analytics, dict) and analytics.get("store_path"):
            analytics["store_path"] = _resolve(analytics["store_path"])

        # Environment variable overrides
        env_apps_dirs = os.environ.get("ENLACE_APPS_DIRS", "")
        if env_apps_dirs:
            platform_data["apps_dirs"] = [
                d for d in env_apps_dirs.split(os.pathsep) if d
            ]
        env_app_dirs = os.environ.get("ENLACE_APP_DIRS", "")
        if env_app_dirs:
            platform_data["app_dirs"] = [d for d in env_app_dirs.split(os.pathsep) if d]
        env_apps_dir = os.environ.get("ENLACE_APPS_DIR", "")
        if env_apps_dir and "apps_dirs" not in platform_data:
            platform_data["apps_dir"] = env_apps_dir

        config = cls(**platform_data)
        config._unknown_tables = unknown_toml_tables(
            data, foreign_tables=config.foreign_tables
        )
        for msg in config._unknown_tables:
            _logger.warning(
                "%s: %s; if another tool owns it, list it in [platform] foreign_tables",
                path,
                msg,
            )
        return config

    def check_conflicts(self) -> list[str]:
        """Check for name and route conflicts across all apps.

        Returns all conflicts found (not just the first), so the user can fix
        them all at once.
        """
        errors: list[str] = []

        # Check duplicate app names (across sources)
        names: dict[str, str] = {}
        for app in self.apps:
            source = str(app.source_dir) if app.source_dir else "unknown"
            if app.name in names:
                errors.append(
                    f"Name conflict: '{app.name}' found in both "
                    f"'{names[app.name]}' and '{source}'"
                )
            else:
                names[app.name] = source

        # Check duplicate route prefixes
        routes: dict[str, str] = {}
        for app in self.apps:
            if app.route_prefix in routes:
                errors.append(
                    f"Route conflict: '{app.route_prefix}' claimed by both "
                    f"'{routes[app.route_prefix]}' and '{app.name}'"
                )
            else:
                routes[app.route_prefix] = app.name

        # Check duplicate ports among process-mode apps
        ports: dict[int, str] = {}
        for app in self.apps:
            if app.mode == "process" and app.port is not None:
                if app.port in ports:
                    errors.append(
                        f"Port conflict: port {app.port} claimed by both "
                        f"'{ports[app.port]}' and '{app.name}'"
                    )
                else:
                    ports[app.port] = app.name

        return errors
