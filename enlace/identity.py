"""Turn the request's identity into a per-user directory name that never collides.

A per-user app keeps each visitor's files under ``<data root>/<slug>/``. The slug
must be **injective**: two accounts must never share a directory. Readable
transforms are not (``a+b@x`` and ``a-b@x`` both become ``a-b_at_x`` once unsafe
characters are replaced, so one account reads the other's files). :func:`user_slug`
is the sha256 hexdigest of the trimmed, lower-cased identity: injective in practice,
filesystem-safe on every OS (64 lower-case hex digits), and nothing readable leaks
into paths or logs.

**It is an on-disk format.** Directories already named by it hold users' data, so
the normalisation and the hash never change: a "better" normalisation (``casefold``,
NFC) would orphan every existing directory. The input is expected to be canonical
already (enlace_auth normalises emails before they reach the request state).

**Apps need not import it.** The whole rule is one line an app can carry for its
standalone mode::

    hashlib.sha256(identity.strip().lower().encode()).hexdigest()

The auth plugin is the place to put it in the request state, beside ``user_email``
(planned for enlace_auth, as ``request.state.user_slug``). Import this module in a
migration, a CLI, or the plugin itself; the functions use only ``hashlib``, though
``import enlace.identity`` loads the ``enlace`` package first.

>>> user_slug("Ann@Example.com") == user_slug(" ann@example.com ")
True
>>> user_slug("a+b@x.com") != user_slug("a-b@x.com")
True
"""

import hashlib
from collections.abc import Mapping
from typing import Any, Optional

#: Request-state keys an auth plugin sets, in the order an identity is taken from:
#: the email when there is one, else the user id.
IDENTITY_STATE_KEYS = ("user_email", "user_id")

#: The user id enlace_auth gives every visitor of a shared-password app. It names
#: a password, not a person, so it gets no per-user directory: everyone who knows
#: the password would share it (enlace_auth's per-user store refuses it too).
SHARED_USER_ID = "shared"


def normalize_identity(identity: str) -> str:
    """The form two spellings of one identity share: trimmed and lower-cased.

    Frozen: see the module docstring. ``str.lower`` (not ``casefold``) is what
    existing directories were hashed with.

    >>> normalize_identity("  Ann@Example.COM ")
    'ann@example.com'
    """
    return identity.strip().lower()


def user_slug(identity: str) -> str:
    """An injective, filesystem-safe directory name for *identity*: sha256 hex.

    >>> user_slug("a@x.com")
    '478abec7430569163161dfea8513b8ce89d05f559456a26e945c66e1fe55a29d'
    """
    if not isinstance(identity, str) or not identity.strip():
        raise ValueError(f"an identity must be a non-empty string, not {identity!r}")
    return hashlib.sha256(normalize_identity(identity).encode("utf-8")).hexdigest()


def identity_from_state(state: Any) -> Optional[str]:
    """The person in a request's state (``user_email``, else ``user_id``), if any.

    *state* is ``request.state``, an ASGI ``scope["state"]`` dict, or any object
    or mapping carrying those keys. ``None`` when the request is anonymous, or
    signed in only with a shared password (:data:`SHARED_USER_ID`). A value that
    is set but not a string is an auth plugin's bug, and raises.

    >>> identity_from_state({"user_email": None, "user_id": "u1"})
    'u1'
    >>> identity_from_state({"user_email": None, "user_id": "shared"}) is None
    True
    """
    for key in IDENTITY_STATE_KEYS:
        if isinstance(state, Mapping):
            value = state.get(key)
        else:
            value = getattr(state, key, None)
        if value is None:
            continue
        if not isinstance(value, str):
            raise TypeError(f"request state {key!r} must be a str, not {value!r}")
        if value.strip():
            return None if value.strip() == SHARED_USER_ID else value
    return None


def user_slug_from_state(state: Any) -> Optional[str]:
    """:func:`user_slug` of the person in *state*, or ``None`` (anonymous, shared).

    >>> user_slug_from_state({"user_email": "a@x.com"}) == user_slug("a@x.com")
    True
    >>> user_slug_from_state({"user_email": None}) is None
    True
    """
    identity = identity_from_state(state)
    return None if identity is None else user_slug(identity)
