"""Read-only data directories served under an app's route (app.toml ``[data_mounts]``).

A static app often needs big files that are *data*, not build output (model weights,
a sample bank). The "app directory = code + build output" rule keeps them out of
``frontend_dir``, so they live elsewhere on the machine and are declared here::

    [data_mounts]
    models = "~/.local/share/myapp/models"                       # /{name}/models/...
    samples = "${MYAPP_SAMPLES_DIR:-~/.local/share/samples/www}"

Each key is a sub-path under the app's route; each value a directory, with ``~`` and
``${VAR}`` / ``${VAR:-default}`` expanded, a relative one taken from the app's own
directory. The mount sits under the app's route, so whatever gate guards the app
guards its data. It is read-only (``GET``/``HEAD``), lists no directory, follows no
symlink out of its root, answers ``Range``, and is ``Cache-Control: private`` so a
shared cache never keeps a gated file. It is mounted before the app's SPA fallback,
so a missing file is a ``404``, never ``index.html``; a missing directory is a
``404`` too (reported by ``enlace doctor``), never a crash.
"""

import os
import re
from pathlib import Path
from typing import Mapping

from starlette.responses import Response
from starlette.staticfiles import StaticFiles

#: ``Cache-Control`` of a data answer: long, but ``private`` (the app may be gated).
DFLT_DATA_CACHE_CONTROL = "private, max-age=86400"

_KEY = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]*(?:/[A-Za-z0-9][A-Za-z0-9._-]*)*")
_VAR = re.compile(r"\$\{([A-Za-z_][A-Za-z0-9_]*)(?::-([^}]*))?\}")


def validate_data_mounts(value) -> dict[str, str]:
    """Check a ``[data_mounts]`` table: ``{sub-path: directory}``.

    >>> validate_data_mounts({"models": "~/m"})
    {'models': '~/m'}
    >>> validate_data_mounts({"../x": "/d"})
    Traceback (most recent call last):
    ...
    ValueError: data_mounts key '../x' must be a plain sub-path like 'models' or 'a/b'
    """
    if value is None:
        return {}
    if not isinstance(value, Mapping):
        raise ValueError("data_mounts must be a table of sub-path = directory")
    out = {}
    for key, directory in value.items():
        if (
            not isinstance(key, str)
            or not _KEY.fullmatch(key)
            or any(seg in (".", "..") for seg in key.split("/"))
        ):
            raise ValueError(
                f"data_mounts key {key!r} must be a plain sub-path "
                "like 'models' or 'a/b'"
            )
        if not isinstance(directory, str) or not directory.strip():
            raise ValueError(f"data_mounts[{key!r}] must be a non-empty directory")
        out[key] = directory
    return out


def expand_directory(raw: str, *, base: Path | None = None, environ=None) -> Path:
    """Expand ``${VAR}``, ``${VAR:-default}`` and ``~``; make relative paths absolute.

    An unset ``${VAR}`` with no default expands to nothing, so the path is wrong
    rather than silently somewhere else.

    >>> expand_directory("${NOPE:-/srv/d}", environ={}).as_posix()
    '/srv/d'
    >>> expand_directory("${A}/x", environ={"A": "/a"}).as_posix()
    '/a/x'
    """
    environ = os.environ if environ is None else environ

    def sub(m):
        return environ.get(m.group(1)) or (m.group(2) or "")

    path = Path(_VAR.sub(sub, raw)).expanduser()
    if not path.is_absolute() and base is not None:
        path = base / path
    return path


def resolve_data_mounts(app, *, environ=None) -> dict[str, Path]:
    """``{sub-path: directory}`` of *app*'s data mounts, expanded."""
    return {
        key: expand_directory(raw, base=app.source_dir, environ=environ)
        for key, raw in (app.data_mounts or {}).items()
    }


def data_mount_prefix(app) -> str:
    """Where *app*'s data mounts hang: its page route (``route_prefix`` if static)."""
    return app.route_prefix.rstrip("/") if app.mode == "static" else f"/{app.name}"


class DataFiles(StaticFiles):
    """``StaticFiles`` for a data directory: no HTML, no listing, private caching."""

    def __init__(self, directory, *, cache_control: str = DFLT_DATA_CACHE_CONTROL):
        # check_dir=False: a directory that is not there yet answers 404.
        super().__init__(directory=str(directory), html=False, check_dir=False)
        self.cache_control = cache_control

    async def check_config(self) -> None:
        """Skip Starlette's one-off check: a missing directory is a 404, not a crash."""

    def file_response(self, full_path, stat_result, scope, status_code=200) -> Response:
        response = super().file_response(full_path, stat_result, scope, status_code)
        response.headers["cache-control"] = self.cache_control
        return response
