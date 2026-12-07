"""Serve a subfolder of an app's data root read-only (app.toml ``[data]``).

An app whose server side only hands out files from its data folder (an index
and the images it points at, a routine's folder of media) declares it instead
of carrying a FastAPI route::

    [data]
    root = "myapp"            # ~/.local/share/myapp (default: the app's name)
    serve = ["spaces"]        # GET /api/myapp/spaces/<path> -> <root>/spaces/<path>
    listing = false           # true: GET /api/myapp/spaces/ answers a JSON listing

``root`` is a plain name (under ``$XDG_DATA_HOME``, else ``~/.local/share``) or
a path (``~``, ``${VAR}`` and ``${VAR:-default}`` expand; it must end up
absolute). Each ``serve`` entry is a plain sub-path of it.

The route sits under the app's ``route_prefix``, so whatever gate guards the
app guards its files (enlace core enforces nothing: the auth plugin's gate
matches the prefix). It is read-only (``GET``/``HEAD``), follows no symlink
out of its folder, refuses ``..`` and any hidden file or folder (a segment
starting with ``.``, also through a link), takes the content type from the
extension, answers ``Range``, and is always ``Cache-Control: private`` so a
shared cache never keeps a gated file. A missing file or folder is a ``404``,
never a crash. The listing, when on, names files and folders (never hidden
ones, never a link that leaves the folder or points at a hidden entry; at most
1000, then ``truncated``) with the size of each file.

>>> AppDataConfig(root="myapp", serve=["spaces"]).serve
['spaces']
"""

from __future__ import annotations

import logging
import os
import re
import stat
from pathlib import Path

import anyio
from pydantic import BaseModel, ConfigDict, Field, field_validator
from starlette.exceptions import HTTPException
from starlette.responses import JSONResponse, Response

from enlace.data_mounts import DFLT_DATA_CACHE_CONTROL, DataFiles, expand_directory

#: A plain data-root name (a folder under the XDG data home).
_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]*")
#: The most entries one listing names; more are cut and flagged ``truncated``.
MAX_LISTING = 1000
#: Header of a listing: always revalidated, so a revoked grant shows at once.
LISTING_CACHE_CONTROL = "private, no-cache"
_log = logging.getLogger(__name__)

#: A served sub-path: plain segments, none hidden.
_SUBPATH = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]*(?:/[A-Za-z0-9][A-Za-z0-9._-]*)*")


class AppDataConfig(BaseModel):
    """An app's ``[data]`` table in ``app.toml``. Strict: a typo fails discovery."""

    model_config = ConfigDict(extra="forbid")

    root: str = Field(
        default="",
        description=(
            "The app's data root: a plain name (under $XDG_DATA_HOME, else "
            "~/.local/share) or a path. Default: the app's name."
        ),
    )
    serve: list[str] = Field(
        default_factory=list,
        description="Sub-paths of the root served read-only under the route prefix.",
    )
    listing: bool = Field(
        default=False, description="Answer a JSON listing for a served folder's URL."
    )
    # Owned by the deploy tool (tw_platform's deploy.py: what ships / what only the server
    # writes). enlace does not act on them, but must accept them: rejecting them crashed a
    # whole backend at boot (2026-12-07), taking every app down.
    dirs: list[str] = Field(
        default_factory=list,
        description="Data subfolders the deploy tool ships (ignored by enlace).",
    )
    runtime_dirs: list[str] = Field(
        default_factory=list,
        description="Data subfolders only the server writes (ignored by enlace).",
    )

    @field_validator("serve")
    @classmethod
    def _plain_subpaths(cls, v: list[str]) -> list[str]:
        for sub in v:
            if not _SUBPATH.fullmatch(sub) or any(
                s in (".", "..") for s in sub.split("/")
            ):
                raise ValueError(
                    f"data.serve entry {sub!r} must be a plain sub-path like 'spaces' "
                    "or 'a/b' (no '..', no hidden segment)"
                )
        if len(set(v)) != len(v):
            raise ValueError("data.serve lists a sub-path twice")
        return v

    @field_validator("root")
    @classmethod
    def _root_is_a_name_or_an_absolute_path(cls, v: str) -> str:
        if v and not _NAME.fullmatch(v) and not v.startswith(("/", "~", "$")):
            raise ValueError(
                f"data.root {v!r} must be a plain name (like 'myapp') "
                "or an absolute path"
            )
        return v


def data_root(app, *, environ=None) -> Path:
    """The directory of *app*'s data root (``[data] root``, else the app's name)."""
    environ = os.environ if environ is None else environ
    root = app.data.root or app.name
    if _NAME.fullmatch(root):
        base = environ.get("XDG_DATA_HOME") or str(Path.home() / ".local" / "share")
        return Path(base) / root
    for var in re.findall(r"\$\{([A-Za-z_][A-Za-z0-9_]*)\}", root):
        if var not in environ:
            raise ValueError(
                f"data.root of app {app.name!r} uses ${{{var}}}, which is unset"
            )
    path = expand_directory(root, environ=environ)
    if not path.is_absolute():
        raise ValueError(
            f"data.root {root!r} of app {app.name!r} is not absolute once expanded"
        )
    if len(path.parts) < 3:
        raise ValueError(
            f"data.root of app {app.name!r} is {path}: too close to the filesystem root"
        )
    return path


def served_folders(app, *, environ=None) -> dict[str, Path]:
    """``{sub-path: directory}`` of what *app* serves from its data root."""
    if not app.data.serve:
        return {}
    root = data_root(app, environ=environ)
    return {sub: root / sub for sub in app.data.serve}


def serve_prefix(app) -> str:
    """Where the served folders hang: the app's API route."""
    return app.route_prefix.rstrip("/")


class ServedFiles(DataFiles):
    """:class:`~enlace.data_mounts.DataFiles` that hides dotfiles, can list."""

    def __init__(
        self,
        directory,
        *,
        listing: bool = False,
        cache_control: str = DFLT_DATA_CACHE_CONTROL,
    ):
        super().__init__(directory, cache_control=cache_control)
        self.listing = listing

    async def get_response(self, path: str, scope) -> Response:
        if _is_hidden(path):
            raise HTTPException(status_code=404)
        try:
            full, info = await anyio.to_thread.run_sync(self.lookup_path, path)
        except (OSError, ValueError):
            raise HTTPException(status_code=404) from None
        if info is None:
            raise HTTPException(status_code=404)
        # A visible link to a hidden entry of the same folder is still hidden.
        if _is_hidden(os.path.relpath(full, os.path.realpath(self.directory))):
            raise HTTPException(status_code=404)
        if (
            self.listing
            and stat.S_ISDIR(info.st_mode)
            and scope["method"] in ("GET", "HEAD")
        ):
            try:
                body = await anyio.to_thread.run_sync(self._listing, full)
            except OSError:
                raise HTTPException(status_code=404) from None
            return JSONResponse(body, headers={"cache-control": LISTING_CACHE_CONTROL})
        return await super().get_response(path, scope)

    def _listing(self, directory: str) -> dict:
        root = os.path.realpath(self.directory)
        entries: list[dict] = []
        truncated = False
        with os.scandir(directory) as it:
            for entry in sorted(it, key=lambda e: e.name):
                if entry.name.startswith("."):
                    continue
                real = os.path.realpath(entry.path)
                if os.path.commonpath([real, root]) != root:
                    continue  # a link that leaves the folder
                if _is_hidden(os.path.relpath(real, root)):
                    continue  # a link to a hidden entry
                try:
                    info = os.stat(real)
                except OSError:
                    continue
                if len(entries) >= MAX_LISTING:
                    truncated = True
                    break
                if stat.S_ISDIR(info.st_mode):
                    entries.append({"name": entry.name, "type": "dir"})
                elif stat.S_ISREG(info.st_mode):
                    entries.append(
                        {"name": entry.name, "type": "file", "size": info.st_size}
                    )
        return {"entries": entries, **({"truncated": True} if truncated else {})}


def _is_hidden(path: str) -> bool:
    """True when any segment of *path* starts with a dot (``.`` and ``..`` aside)."""
    return any(
        seg.startswith(".") and seg not in (".", "..") for seg in path.split(os.sep)
    )
