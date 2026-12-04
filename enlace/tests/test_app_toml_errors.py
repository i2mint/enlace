"""A bad value in an app's app.toml names the app and the file (#116)."""

import pytest
from pydantic import ValidationError

from enlace.base import PlatformConfig
from enlace.discover import discover_apps

BAD = {
    "asgi": 'cross_origin_isolated = "lab"\n',
    "process": (
        'mode = "process"\ncommand = "x"\nport = 9000\ncross_origin_isolated = "lab"\n'
    ),
}


@pytest.mark.parametrize("kind", BAD)
def test_a_bad_app_toml_value_names_the_app_and_file(tmp_apps_dir, kind):
    app = tmp_apps_dir / "labby"
    app.mkdir()
    (app / "server.py").write_text("from fastapi import FastAPI\napp = FastAPI()\n")
    (app / "app.toml").write_text(BAD[kind])
    with pytest.raises(ValidationError) as err:
        discover_apps(PlatformConfig(apps_dir=tmp_apps_dir))
    text = str(err.value)
    assert "labby" in text and str(app / "app.toml") in text
    assert "cross_origin_isolated" in text  # pydantic's own detail is kept


def test_an_invalid_nested_table_is_named_too(tmp_apps_dir):
    app = tmp_apps_dir / "stats"
    app.mkdir()
    (app / "server.py").write_text("from fastapi import FastAPI\napp = FastAPI()\n")
    (app / "app.toml").write_text('[analytics]\nmode = "nonsense"\n')
    with pytest.raises(ValidationError, match="stats"):
        discover_apps(PlatformConfig(apps_dir=tmp_apps_dir))
