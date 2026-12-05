"""Convention-based app discovery for enlace.

Walks an apps directory, discovers backend entry points and frontend assets,
detects app types, loads per-app TOML overrides, and returns validated AppConfig
objects with provenance tracking.

Discovering an ``asgi``-mode app *imports* its entry module, so a single broken
app can take discovery down — and every CLI verb discovers first. The
``on_import_error`` policy (``"raise"``, the default and historical behaviour,
or ``"record"``) decides which happens: booting must still refuse a broken app,
but the diagnostic verbs need to survive one in order to report it. See
:func:`discover_apps`.
"""

import contextlib
import importlib
import inspect
import shlex
import sys
from pathlib import Path
from typing import Literal, Optional, Protocol

from enlace.base import (
    CONTAINED_LOAD_ERRORS,
    AppConfig,
    AppImportError,
    ConventionsConfig,
    PlatformConfig,
)
from enlace.util import derive_route_prefix, is_skippable

if sys.version_info >= (3, 11):
    import tomllib
else:
    try:
        import tomllib
    except ImportError:
        import tomli as tomllib  # type: ignore[no-redef]

# What discovery does when importing an app's entry module raises.
# "raise": propagate (the default — booting must not paper over a broken app).
# "record": store the failure on the AppConfig and keep discovering.
ImportErrorPolicy = Literal["raise", "record"]
#: What :func:`discover_apps` does when apps claim one name, route or port.
ConflictPolicy = Literal["raise", "record"]


class AppDiscoverer(Protocol):
    """Protocol for app discovery strategies."""

    def discover(self, apps_dir: Path) -> list[AppConfig]: ...


class ConventionDiscoverer:
    """Discovers apps by filesystem conventions.

    Walks the apps directory, finds entry points, detects app types,
    loads TOML overrides, and returns validated AppConfig objects.

    Args:
        conventions: Meta-conventions controlling discovery behavior.
        on_import_error: What to do when an app's entry module fails to
            import. ``"raise"`` (default) propagates, as it always has;
            ``"record"`` stores an ``AppImportError`` on the app's config
            and carries on with the remaining apps.
    """

    def __init__(
        self,
        conventions: Optional[ConventionsConfig] = None,
        *,
        on_import_error: ImportErrorPolicy = "raise",
    ):
        self.conventions = conventions or ConventionsConfig()
        self.on_import_error = on_import_error

    def discover(self, apps_dir: Path) -> list[AppConfig]:
        """Discover all apps in the given directory.

        Args:
            apps_dir: Path to the directory containing app subdirectories.

        Returns:
            List of AppConfig objects, sorted by name.
        """
        if not apps_dir.exists():
            return []

        apps: list[AppConfig] = []
        for app_dir in sorted(apps_dir.iterdir()):
            if not app_dir.is_dir() or is_skippable(app_dir.name):
                continue
            config = self._discover_app(app_dir, apps_dir)
            if config is not None:
                apps.append(config)
        return apps

    def _discover_app(self, app_dir: Path, apps_dir: Path) -> Optional[AppConfig]:
        """Discover a single app from its directory."""
        from enlace.strategies import get_strategy

        name = app_dir.name
        route_prefix = derive_route_prefix(name)

        # Check app.toml first. The declared mode's strategy decides whether
        # to skip Python introspection (built-in: asgi inspects, all others
        # don't; plugins like enlace_docker also opt out).
        override_file = app_dir / "app.toml"
        toml_data = _load_toml(override_file) if override_file.exists() else {}

        declared_mode = toml_data.get("mode", "asgi")
        strategy = get_strategy(declared_mode)

        if strategy.skip_python_introspection:
            config = self._build_non_asgi_config(
                name,
                route_prefix,
                apps_dir,
                app_dir,
                toml_data,
                declared_mode,
            )
            return self._finalize_metadata(config, app_dir)

        # -- Standard asgi-mode discovery (current behavior) --
        # app.toml's `entry_point` / `app_attr` (if set) are what will be
        # mounted, so they are what detection must import and inspect —
        # detecting on the convention file instead can stub (or pass) an app
        # for the wrong file's sake.
        entry_path = self._find_entry_point(
            app_dir, override=toml_data.get("entry_point") if toml_data else None
        )
        app_attr = (toml_data or {}).get("app_attr") or self.conventions.app_attr
        # app.toml's `frontend_dir` (if set) overrides the convention.
        # Without this, an app whose build outputs to e.g. ./dist would be
        # silently skipped — discovery would conclude "no frontend" and the
        # later _apply_overrides step never runs.
        frontend_override = toml_data.get("frontend_dir") if toml_data else None
        frontend_dir = self._find_frontend_dir(app_dir, override=frontend_override)

        has_page = "page_from_package" in toml_data
        if entry_path is None and frontend_dir is None and not has_page:
            return None  # Not an app directory

        provenance: dict[str, str] = {}
        provenance["route_prefix"] = "convention: directory_name"

        import_error: Optional[AppImportError] = None
        if entry_path is not None:
            app_type, type_source, import_error = self._detect_app_type_or_record(
                entry_path, apps_dir, app_attr
            )
            provenance["app_type"] = type_source
            provenance["entry_module_path"] = (
                f"convention: first match ({entry_path.name})"
            )
        else:
            app_type = "frontend_only"
            entry_path = None
            provenance["app_type"] = (
                "convention: no backend entry, has frontend"
                if frontend_dir is not None
                else "convention: no backend entry, page_from_package"
            )

        provenance["source_dir"] = str(apps_dir)

        config = AppConfig(
            name=name,
            route_prefix=route_prefix,
            entry_module_path=entry_path,
            app_type=app_type,
            app_attr=self.conventions.app_attr,
            frontend_dir=frontend_dir,
            source_dir=apps_dir,
            provenance=provenance,
            import_error=import_error,
        )

        # Apply per-app overrides (asgi-mode — remaining TOML fields)
        if toml_data:
            config = self._apply_overrides(config, app_dir, toml_data)

        return self._finalize_metadata(config, app_dir)

    def _finalize_metadata(self, config: AppConfig, app_dir: Path) -> AppConfig:
        """Bake app-declared launcher metadata onto a freshly discovered config.

        Runs for *every* app on *both* discovery paths (asgi and non-asgi), so
        external/process apps without a frontend on disk are covered too. The
        harvest reads the manifest / ``index.html`` head / ``package.json`` /
        ``pyproject`` / fs icon conventions; each source is a no-op when absent,
        so this never raises on an app that only has an ``app.toml`` (or nothing).
        """
        from enlace.appmeta import harvest_app_metadata

        updates = harvest_app_metadata(config, app_dir, config.frontend_dir)
        if updates:
            config = config.model_copy(update=updates)
        return config

    def _build_non_asgi_config(
        self,
        name: str,
        route_prefix: str,
        apps_dir: Path,
        app_dir: Path,
        toml_data: dict,
        declared_mode: str,
    ) -> AppConfig:
        """Build an AppConfig for process/external/static modes from app.toml.

        Skips Python introspection — the app may not be Python at all.
        """
        provenance: dict[str, str] = {
            "mode": "override: app.toml",
            "route_prefix": "convention: directory_name",
            "source_dir": str(apps_dir),
            "app_type": f"inferred from mode={declared_mode}",
        }

        # Infer app_type from mode
        if declared_mode == "static":
            app_type = "frontend_only"
        else:
            app_type = "asgi_app"  # process/external — opaque to enlace

        # Start with convention defaults, then overlay TOML fields
        fields: dict = dict(
            name=name,
            route_prefix=route_prefix,
            app_type=app_type,
            mode=declared_mode,
            source_dir=apps_dir,
            provenance=provenance,
        )

        # Apply all TOML fields (same mapping as _apply_overrides)
        with _naming_app_toml(app_dir):
            fields, provenance = _overlay_toml_fields(
                fields,
                provenance,
                toml_data,
                app_dir,
            )
            fields["provenance"] = provenance
            return AppConfig(**fields)

    def _find_entry_point(
        self, app_dir: Path, *, override: Optional[str] = None
    ) -> Optional[Path]:
        """Find the app's entry point: app.toml's ``entry_point``, else convention.

        A declared ``entry_point`` that is not a file falls back to the
        convention, as before; the override then still points the mount at the
        missing file, which fails to load and is stubbed and reported.
        """
        if override:
            candidate = app_dir / override
            if candidate.is_file():
                return candidate
        for name in self.conventions.entry_points:
            candidate = app_dir / name
            if candidate.is_file():
                return candidate
        return None

    def _find_frontend_dir(
        self, app_dir: Path, *, override: Optional[str] = None
    ) -> Optional[Path]:
        """Check if the app has a frontend assets directory.

        ``override`` is the ``frontend_dir`` value from app.toml (if any) and
        takes precedence over the convention. The directory must exist and
        contain an ``index.html``.
        """
        candidate_name = override if override else self.conventions.frontend_dir
        frontend = app_dir / candidate_name
        if frontend.is_dir() and (frontend / "index.html").exists():
            return frontend
        return None

    def _detect_app_type(
        self, entry_path: Path, apps_dir: Path, app_attr: str
    ) -> tuple[str, str]:
        """Detect whether the entry module provides an ASGI app or functions.

        Returns:
            Tuple of (app_type, provenance_source).

        Raises:
            AttributeError: If the module has neither a callable ``app_attr``
                nor a public function — there is nothing to mount.
            ImportError: If the module exists but fails to import (e.g. syntax
                error, missing dependency). This is intentionally NOT caught
                *here* — silently swallowing import errors is an anti-pattern.
                Whether the caller catches it is the ``on_import_error``
                policy's decision; see ``_detect_app_type_or_record``.
        """
        module = _import_module_from_path(entry_path, apps_dir)

        # Check for ASGI app attribute
        if hasattr(module, app_attr):
            obj = getattr(module, app_attr)
            if callable(obj):
                return "asgi_app", f"detected: has '{app_attr}' attribute"

        # Check for typed public functions
        public_functions = [
            name
            for name, obj in inspect.getmembers(module, inspect.isfunction)
            if not name.startswith("_") and obj.__module__ == module.__name__
        ]
        if public_functions:
            return "functions", "detected: no app attr, has public functions"

        # Neither an ASGI app nor a public function: nothing can be mounted.
        # This used to be called an asgi_app "by fallback" and then failed at
        # compose time — after `enlace check` and the static doctor had passed
        # it. Detection is where it is known, so it fails here, as a load error.
        raise AttributeError(
            f"{entry_path.name} has no callable {app_attr!r} attribute and no "
            "public functions, so there is nothing to mount"
        )

    def _detect_app_type_or_record(
        self, entry_path: Path, apps_dir: Path, app_attr: Optional[str] = None
    ) -> tuple[str, str, Optional[AppImportError]]:
        """``_detect_app_type`` under the configured ``on_import_error`` policy.

        Returns ``(app_type, provenance_source, import_error)``, the last being
        ``None`` unless the import failed and the policy is ``"record"``.

        The net is :data:`enlace.base.CONTAINED_LOAD_ERRORS`, not
        ``ImportError``: importing a module runs arbitrary module-level code, so
        it can raise anything at all — the one failure observed in production
        was a ``PermissionError`` raised by a transitive dependency reading a
        dotenv file at import time, which a narrower net would have let through
        unchanged. ``KeyboardInterrupt`` still escapes.
        """
        try:
            app_type, type_source = self._detect_app_type(
                entry_path, apps_dir, app_attr or self.conventions.app_attr
            )
        except CONTAINED_LOAD_ERRORS as exc:  # see the policy note above
            if self.on_import_error == "raise":
                raise
            # Nothing was detected, so fall back to the same assumption
            # _detect_app_type makes when it finds no evidence either way.
            return (
                "asgi_app",
                f"unknown: entry module failed to import ({type(exc).__name__})",
                AppImportError.from_exception(exc, entry_path),
            )
        return app_type, type_source, None

    def _apply_overrides(
        self,
        config: AppConfig,
        app_dir: Path,
        toml_data: dict,
    ) -> AppConfig:
        """Apply per-app TOML overrides to a discovered asgi-mode config."""
        updates: dict = {}
        provenance = dict(config.provenance)
        with _naming_app_toml(app_dir):
            updates, provenance = _overlay_toml_fields(
                updates,
                provenance,
                toml_data,
                app_dir,
            )
        updates["provenance"] = provenance
        # Revalidate, don't ``model_copy(update=...)``: pydantic skips
        # validation on a copy, so a TOML ``listed = "false"`` would stay the
        # (truthy) string and fail open. The non-asgi path builds with
        # ``AppConfig(**fields)``; this makes both paths coerce and reject alike.
        with _naming_app_toml(app_dir):
            return AppConfig.model_validate({**dict(config), **updates})

    def discover_app_dir(self, app_dir: Path) -> Optional[AppConfig]:
        """Discover a single directory that IS the app itself.

        Unlike discover(), which walks children of a container directory,
        this treats app_dir itself as the app directory.

        Args:
            app_dir: Path to the app directory (the directory IS the app).

        Returns:
            AppConfig if the directory is a valid app, None otherwise.
        """
        if not app_dir.exists() or not app_dir.is_dir():
            return None
        if is_skippable(app_dir.name):
            return None
        return self._discover_app(app_dir, app_dir.parent)


@contextlib.contextmanager
def _naming_app_toml(app_dir: Path):
    """Re-raise a pydantic ``ValidationError`` from an app's ``app.toml`` naming the
    app and the file (#116), as a ``ValidationError`` still (callers catch that).

    >>> import tempfile
    >>> from pydantic import BaseModel, ValidationError
    >>> class M(BaseModel):
    ...     x: int
    >>> try:
    ...     with _naming_app_toml(Path("apps/foo")):
    ...         M(x="no")
    ... except ValidationError as e:
    ...     print(str(e).splitlines()[0])
    1 validation error for M (app 'foo', apps/foo/app.toml)
    """
    from pydantic import ValidationError

    try:
        yield
    except ValidationError as exc:
        where = f"app {app_dir.name!r}, {app_dir / 'app.toml'}"
        try:
            named = ValidationError.from_exception_data(
                f"{exc.title} ({where})", exc.errors(include_url=False)
            )
        except Exception:  # an error shape pydantic will not rebuild: keep it readable
            raise ValueError(f"{where}: {exc}") from exc
        raise named from exc


def _load_toml(path: Path) -> dict:
    """Load a TOML file, returning an empty dict on missing file."""
    try:
        with open(path, "rb") as f:
            return tomllib.load(f)
    except Exception as e:
        raise ValueError(f"Failed to parse {path}: {e}") from e


# Cross-cutting TOML keys that all strategies share. Mode-specific keys
# (``command``, ``port``, ``upstream_url``, ``public_dir``, ...) are
# contributed by each ``BackendStrategy`` and merged in by
# ``_resolved_field_map`` below.
_CORE_TOML_FIELD_MAP = {
    "route": "route_prefix",
    "access": "access",
    "shared_password_env": "shared_password_env",
    "allowed_users": "allowed_users",
    "user_store": "user_store",
    # CSRF on the app's own write paths; consumed by enlace_auth, like access.
    "csrf": "csrf",
    "display_name": "display_name",
    # `title` is an alias for `display_name`. If an app.toml sets BOTH, the
    # later key in this map wins (dict-insertion order in _overlay_toml_fields)
    # — declaring both is an authoring mistake; no app does.
    "title": "display_name",
    "frontend_dir": "frontend_dir",
    "mode": "mode",
    # App-launcher metadata (see enlace.appmeta). These are the app-declared
    # (Tier C.1) values; harvested sources fill the gaps at the tail of
    # _discover_app.
    "description": "description",
    "keywords": "keywords",
    "icon": "icon",
    "launchable": "launchable",
    "listed": "listed",
    # Refuse to boot rather than mount a 500 stub (see AppConfig.fail_hard).
    "fail_hard": "fail_hard",
    # Per-app response headers (see enlace.response_headers); validated by AppConfig.
    "response_headers": "response_headers",
    "data_mounts": "data_mounts",
    "cross_origin_isolated": "cross_origin_isolated",
}

# Core path keys (resolved relative to the app directory). Strategy-specific
# path keys are contributed via ``BackendStrategy.path_keys``.
_CORE_PATH_KEYS = {"frontend_dir"}


def _resolved_field_map() -> tuple[dict[str, str], set[str]]:
    """Build the effective TOML field map by merging core + strategy maps.

    Recomputed per call so newly-registered plugin strategies are picked up
    without restarting the process. Cheap — the registry is small.
    """
    from enlace.strategies import collect_strategy_field_maps

    strategy_map, strategy_paths = collect_strategy_field_maps()
    field_map = {**_CORE_TOML_FIELD_MAP, **strategy_map}
    path_keys = _CORE_PATH_KEYS | strategy_paths
    return field_map, path_keys


# app.toml tables whose keys are the app's own data (env var names, paths,
# header names), never enlace keys: a near-miss check must not look inside.
_FREE_FORM_TABLES = frozenset({"env", "rate_limit", "response_headers", "data_mounts"})


def _refuse_misplaced_security_keys(toml_data: dict, *, name: str = "csrf") -> None:
    """Fail on a near miss of a security switch, which would otherwise read as off.

    app.toml drops keys it does not know, so ``CSRF = true``, ``csrf_paths``, or
    a ``csrf`` that TOML put inside a table (written after a ``[build]`` header)
    would silently leave the check off. Refused: a top-level key starting with
    *name* in any case, other than *name* itself, and a key equal to *name* in
    any case inside a table. Free-form tables (``[env]``...) are not looked at.

    >>> _refuse_misplaced_security_keys(
    ...     {"csrf": True, "env": {"DJANGO_CSRF_TRUSTED_ORIGINS": "x"}}
    ... )
    >>> _refuse_misplaced_security_keys({"build": {"csrf": True}})
    Traceback (most recent call last):
    ...
    ValueError: app.toml key 'build.csrf' looks like 'csrf' but is not it: ...
    """

    def refuse(dotted: str):
        raise ValueError(
            f"app.toml key {dotted!r} looks like {name!r} but is not it: write "
            f"`{name} = ...` at the top of app.toml, before any [table]"
        )

    def walk(table: dict, where: str):
        for key, value in table.items():
            if str(key).lower() == name:
                refuse(f"{where}.{key}")
            if isinstance(value, dict):
                walk(value, f"{where}.{key}")

    for key, value in toml_data.items():
        low = str(key).lower()
        if low.startswith(name) and key != name:
            refuse(str(key))
        if isinstance(value, dict) and low not in _FREE_FORM_TABLES:
            walk(value, str(key))


def _overlay_toml_fields(
    fields: dict,
    provenance: dict,
    toml_data: dict,
    app_dir: Path,
) -> tuple[dict, dict]:
    """Apply TOML overrides to a fields dict and provenance dict.

    Returns the updated (fields, provenance) pair.
    """
    _refuse_misplaced_security_keys(toml_data)
    field_map, path_keys = _resolved_field_map()
    for toml_key, field_name in field_map.items():
        if toml_key not in toml_data:
            continue
        value = toml_data[toml_key]
        # Resolve relative paths
        if toml_key in path_keys:
            value = app_dir / value
        # command: accept string (split via shlex) or array
        if toml_key == "command" and isinstance(value, str):
            value = shlex.split(value)
        fields[field_name] = value
        provenance[field_name] = "override: app.toml"

    # The [build] table is structured (not a flat scalar), so it's parsed
    # separately into a BuildConfig rather than going through field_map.
    build_table = toml_data.get("build")
    if isinstance(build_table, dict):
        fields["build"] = _parse_build_config(build_table, app_dir)
        provenance["build"] = "override: app.toml [build]"

    # [analytics] — strict: a typo'd key or mode fails discovery loudly.
    analytics_table = toml_data.get("analytics")
    if analytics_table is not None:
        from enlace.analytics import AppAnalyticsConfig

        fields["analytics"] = AppAnalyticsConfig.model_validate(analytics_table)
        provenance["analytics"] = "override: app.toml [analytics]"

    # page_from_package — a package name, or a table; strict, like [analytics].
    page = toml_data.get("page_from_package")
    if page is not None:
        from enlace.package_page import PackagePageConfig

        fields["page_from_package"] = PackagePageConfig.model_validate(page)
        provenance["page_from_package"] = "override: app.toml"

    # [http] — strict, like [analytics]: a typo'd key fails discovery loudly.
    http_table = toml_data.get("http")
    if http_table is not None:
        from enlace.base import AppHttpConfig

        fields["http"] = AppHttpConfig.model_validate(http_table)
        provenance["http"] = "override: app.toml [http]"

    # [rate_limit] — "[METHOD] /path" = "N/unit"; validated by AppConfig.
    rate_limit_table = toml_data.get("rate_limit")
    if rate_limit_table is not None:
        fields["rate_limit"] = rate_limit_table
        provenance["rate_limit"] = "override: app.toml [rate_limit]"

    return fields, provenance


def _parse_build_config(raw: dict, app_dir: Path):
    """Build a ``BuildConfig`` from an app.toml ``[build]`` table.

    ``cwd`` is resolved relative to the app directory here (it needs the app
    dir as context); command-string splitting is handled by the model.
    """
    from enlace.base import BuildConfig

    data = dict(raw)
    cwd = data.get("cwd")
    if cwd is not None:
        data["cwd"] = app_dir / cwd
    return BuildConfig(**data)


@contextlib.contextmanager
def forget_partial_imports(module_name: str):
    """On a failed import of ``module_name``, unload what it left behind.

    Python drops the failing module itself from ``sys.modules`` but keeps every
    module that imported successfully before the failure — an app's
    ``helpers.py`` loaded by a ``server.py`` that then raised stays cached,
    half-initialised by intent if not in fact. Only modules that are *new* since
    the attempt began *and* live inside the entry module's own package are
    dropped: a third-party library the app pulled in may already be referenced
    elsewhere (and a C extension cannot be loaded twice), so it is left alone.

    Side effects outside ``sys.modules`` (environment variables, monkeypatches,
    registries) cannot be undone from here. The ADR on loud-and-local failures
    says so, and points at ``mode = "process"`` for real isolation.
    """
    package = module_name.rpartition(".")[0]
    before = set(sys.modules)
    try:
        yield
    except BaseException:
        if package:
            prefix = package + "."
            for name in set(sys.modules) - before:
                if name.startswith(prefix):
                    sys.modules.pop(name, None)
                    # The import system also bound it on its parent package;
                    # left there, `from pkg import mod` would get the stale one.
                    parent, _, child = name.rpartition(".")
                    if parent in sys.modules:
                        with contextlib.suppress(AttributeError):
                            delattr(sys.modules[parent], child)
        raise


def _import_module_from_path(entry_path: Path, apps_dir: Path) -> object:
    """Import a module from a filesystem path.

    Adds the apps_dir parent to sys.path temporarily so that imports
    resolve correctly.

    Raises:
        ImportError: If the module has a genuine import error (syntax error,
            missing dependency). This is intentionally propagated.
    """
    root = str(apps_dir.parent.resolve())
    added_to_path = False
    if root not in sys.path:
        sys.path.insert(0, root)
        added_to_path = True
    try:
        # Build module path: apps/foo/server.py -> apps.foo.server
        relative = entry_path.resolve().relative_to(Path(root).resolve())
        module_name = str(relative.with_suffix("")).replace("/", ".").replace("\\", ".")

        # Remove cached module to ensure fresh import
        if module_name in sys.modules:
            del sys.modules[module_name]

        with forget_partial_imports(module_name):
            return importlib.import_module(module_name)
    finally:
        if added_to_path:
            try:
                sys.path.remove(root)
            except ValueError:
                pass


def discover_apps(
    config: Optional[PlatformConfig] = None,
    *,
    on_import_error: ImportErrorPolicy = "raise",
    on_conflict: ConflictPolicy = "raise",
) -> PlatformConfig:
    """High-level discovery: load config, discover apps, check conflicts.

    Iterates over all configured source directories:
    - ``config.apps_dirs``: container directories (walk children)
    - ``config.app_dirs``: individual app directories (discover directly)

    Args:
        config: Platform configuration. If None, loads from platform.toml.
        on_import_error: What to do when an ``asgi``-mode app's entry module
            fails to import. ``"raise"`` (default) propagates, exactly as
            before this argument existed — what ``serve`` and ``build_backend``
            want, because a gateway must not boot pretending an app is fine.
            ``"record"`` records the failure on that app's ``AppConfig``
            (``import_error``) and keeps discovering, so a diagnostic caller
            can *report* the broken app alongside the healthy ones instead of
            dying on it.
        on_conflict: What to do when apps claim one name, route or port.
            ``"raise"`` (default) raises, so nothing serves a platform that
            cannot route. ``"record"`` returns the config with every app kept;
            ``config.check_conflicts()`` lists the conflicts, so ``check`` and
            ``doctor`` report them instead of dying with a traceback.

    Returns:
        PlatformConfig with apps populated.

    Raises:
        RuntimeError: If name, route or port conflicts are detected and
            ``on_conflict`` is ``"raise"``.
    """
    if on_conflict not in ("raise", "record"):
        raise ValueError(
            f"on_conflict must be 'raise' or 'record', not {on_conflict!r}"
        )
    if config is None:
        config = PlatformConfig.from_toml()
    discoverer = ConventionDiscoverer(
        config.conventions, on_import_error=on_import_error
    )

    all_apps: list[AppConfig] = []

    # Walk container directories
    for apps_dir in config.apps_dirs:
        all_apps.extend(discoverer.discover(apps_dir))

    # Discover individual app directories
    for app_dir in config.app_dirs:
        app_config = discoverer.discover_app_dir(app_dir)
        if app_config is not None:
            all_apps.append(app_config)

    # Sort globally by name for deterministic order
    all_apps.sort(key=lambda a: a.name)

    config = config.model_copy(update={"apps": all_apps})
    errors = config.check_conflicts()
    if errors and on_conflict == "raise":
        raise RuntimeError(
            "Configuration conflicts detected:\n"
            + "\n".join(f"  - {e}" for e in errors)
        )
    return config
