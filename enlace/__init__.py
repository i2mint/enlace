"""enlace -- Compose, serve, and deploy multiple web apps from a single codebase.

Drop a Python module or a React app into a directory, and enlace discovers it,
mounts it, serves it, and optionally gates it behind auth -- with zero boilerplate.
"""

from importlib.metadata import PackageNotFoundError
from importlib.metadata import version as _version
from pathlib import Path

from enlace.analytics import (
    AppAnalyticsConfig,
    JsonFileStore,
    PlatformAnalyticsConfig,
    analytics_report,
    daily_counts,
)
from enlace.base import (
    AppConfig,
    AppImportError,
    BuildConfig,
    ConventionsConfig,
    PlatformConfig,
)
from enlace.build import BuildResult, run_build, validate_build
from enlace.compose import EnlaceConfigError, Plugin, build_backend, create_app
from enlace.diagnose import DiagnosticReport, Issue, diagnose_app
from enlace.discover import ConventionDiscoverer, discover_apps
from enlace.identity import user_slug, user_slug_from_state
from enlace.manifest import (
    MANIFEST_SCHEMA_VERSION,
    DeployHeadersMiddleware,
    DeployManifest,
    DeployMetaTagMiddleware,
    ExternalRef,
    SourceRef,
    load_manifest,
    load_platform_manifest,
)
from enlace.package_page import PackagePageConfig, page_shell
from enlace.serve import serve

try:
    __version__ = _version("enlace")
except PackageNotFoundError:  # editable install with no metadata, etc.
    __version__ = "0.0.0+local"

__all__ = [
    "user_slug",
    "user_slug_from_state",
    "AppAnalyticsConfig",
    "AppConfig",
    "AppImportError",
    "BuildConfig",
    "BuildResult",
    "ConventionsConfig",
    "DeployHeadersMiddleware",
    "DeployManifest",
    "DeployMetaTagMiddleware",
    "DiagnosticReport",
    "ExternalRef",
    "Issue",
    "JsonFileStore",
    "MANIFEST_SCHEMA_VERSION",
    "PackagePageConfig",
    "PlatformAnalyticsConfig",
    "PlatformConfig",
    "Plugin",
    "ConventionDiscoverer",
    "EnlaceConfigError",
    "SourceRef",
    "analytics_report",
    "build_backend",
    "create_app",
    "daily_counts",
    "diagnose_app",
    "discover_apps",
    "load_manifest",
    "load_platform_manifest",
    "page_shell",
    "run_build",
    "serve",
    "skills_dir",
    "validate_build",
]


def skills_dir() -> Path:
    """Return the path to this package's bundled skills directory."""
    return Path(__file__).parent / "data" / "skills"
