"""user_slug: one directory per account, never shared (enlace.identity, #109)."""

import hashlib
from types import SimpleNamespace

import pytest

import enlace
from enlace.identity import identity_from_state, user_slug, user_slug_from_state


@pytest.mark.parametrize(
    "a, b",
    [
        ("a+b@x.com", "a-b@x.com"),  # the collision of the readable slug
        ("a.b@x.com", "a_b@x.com"),
        ("a@x.com", "a_at_x.com"),
        ("ann@x.com", "ann@x.co"),
    ],
)
def test_distinct_identities_get_distinct_slugs(a, b):
    assert user_slug(a) != user_slug(b)


def test_case_and_surrounding_space_are_one_account():
    assert user_slug("Ann@Example.COM") == user_slug("  ann@example.com\n")


def test_the_slug_is_the_sha256_apps_already_use():
    """Same as ``hashlib.sha256(identity.strip().lower())``: no data migration."""
    ident = " Zoë@X.com "
    expected = hashlib.sha256(ident.strip().lower().encode()).hexdigest()
    assert user_slug(ident) == expected


def test_the_format_is_pinned():
    """Directories on disk are named by it: a change here orphans user data."""
    assert user_slug("Ann@Example.com") == (
        "71d4f55f72fa128dfb468a1a3901507c804b74316488744d769d7f4b16696476"
    )


def test_the_slug_is_filesystem_safe_and_fixed_length():
    slug = user_slug("weird/../name\\with:chars*?@x.com")
    assert len(slug) == 64 and set(slug) <= set("0123456789abcdef")


@pytest.mark.parametrize("bad", ["", "   ", None, 42])
def test_an_empty_identity_is_refused(bad):
    with pytest.raises(ValueError):
        user_slug(bad)


def test_identity_comes_from_email_then_user_id():
    assert identity_from_state({"user_email": "a@x.com", "user_id": "u1"}) == "a@x.com"
    assert identity_from_state({"user_email": None, "user_id": "u1"}) == "u1"
    assert identity_from_state(SimpleNamespace(user_email="", user_id="u1")) == "u1"
    assert identity_from_state(SimpleNamespace()) is None


def test_a_shared_password_session_gets_no_directory():
    """Everyone who knows the password would share it."""
    state = {"user_email": None, "user_id": "shared"}
    assert identity_from_state(state) is None
    assert user_slug_from_state(state) is None


def test_a_non_string_identity_is_a_plugin_bug():
    with pytest.raises(TypeError, match="user_id"):
        identity_from_state({"user_email": None, "user_id": 42})


def test_slug_from_state_is_none_when_anonymous():
    assert user_slug_from_state({"user_email": None, "user_id": None}) is None
    assert user_slug_from_state({"user_id": "u1"}) == user_slug("u1")


def test_exported_at_the_top_level():
    assert enlace.user_slug is user_slug
    assert enlace.user_slug_from_state is user_slug_from_state
