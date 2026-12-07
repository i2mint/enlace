"""[data] accepts the deploy tool's own keys (dirs, runtime_dirs) and still rejects typos."""

import pytest
from pydantic import ValidationError

from enlace.data_serve import AppDataConfig


def test_deploy_owned_keys_are_accepted():
    c = AppDataConfig.model_validate(
        {"root": "chinois", "dirs": ["content"], "runtime_dirs": ["edits", "people"]}
    )
    assert c.dirs == ["content"] and c.runtime_dirs == ["edits", "people"]


def test_typos_still_fail():
    with pytest.raises(ValidationError):
        AppDataConfig.model_validate({"root": "x", "dirz": ["a"]})
