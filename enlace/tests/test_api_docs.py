"""``[platform] api_docs``: the platform app's own docs can be turned off."""

from starlette.testclient import TestClient

from enlace.base import PlatformConfig
from enlace.compose import build_backend
from enlace.discover import discover_apps

DOC_PATHS = ("/docs", "/redoc", "/openapi.json")


def _client(apps_dir, **platform):
    config = discover_apps(PlatformConfig(apps_dir=apps_dir, **platform))
    return TestClient(build_backend(config))


def test_docs_are_off_by_default(single_app_dir):
    """#107: an anonymous visitor never gets the platform's route shapes."""
    client = _client(single_app_dir)
    for path in DOC_PATHS:
        r = client.get(path)
        assert r.status_code == 404, (path, r.status_code)
    # The apps themselves are untouched.
    assert client.get("/api/foo/hello").json() == {"message": "Hello from foo"}


def test_api_docs_true_serves_all_of_them(single_app_dir):
    client = _client(single_app_dir, api_docs=True)
    for path in DOC_PATHS:
        assert client.get(path).status_code == 200, path
    assert "paths" in client.get("/openapi.json").json()


def test_api_docs_false_serves_none_of_them(single_app_dir):
    client = _client(single_app_dir, api_docs=False)
    for path in DOC_PATHS:
        assert client.get(path).status_code == 404, path


def test_api_docs_is_read_from_platform_toml(tmp_path):
    toml = tmp_path / "platform.toml"
    toml.write_text("[platform]\napi_docs = true\n")
    assert PlatformConfig.from_toml(toml).api_docs is True
    assert PlatformConfig.from_toml(tmp_path / "missing.toml").api_docs is False
