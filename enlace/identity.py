"""Turn the request's identity into a per-user directory name that never collides.

A per-user app keeps each visitor's files under ``<data root>/<slug>/``. The slug
must be **injective**: two accounts must never share a directory. Readable
transforms are not (``a+b@x`` and ``a-b@x`` both become ``a-b_at_x`` once unsafe
characters are replaced, so one account reads the other's files). :func:`user_slug`
is the sha256 of the normalised identity: injective in practice, filesystem-safe on
every OS (lower-case hex, fixed length), and it leaks nothing readable into paths
or logs.

Apps do not need to import this. Under an auth plugin that sets the identity
(enlace_auth), ``request.state.user_slug`` already holds the slug beside
``user_email`` / ``user_id``; an app that must also run standalone reads it with
its own fallback::

    slug = getattr(request.state, "user_slug", None) or my_own_slug(request)

Import it when you compute slugs elsewhere (a migration, a CLI): this module needs
only the standard library.

>>> user_slug("Ann@Example.com") == user_slug(" ann@example.com ")
True
>>> user_slug("a+b@x.com") != user_slug("a-b@x.com")
True
>>> len(user_slug("a@x.com")), len(user_slug("a@x.com", hex_digits=32))
(64, 32)
"""

import hashlib
from collections.abc import Mapping
from typing import Any, Optional

#: Request-state keys an auth plugin sets, in the order an identity is taken from:
#: the email when there is one, else the user id (a shared-password session's
#: ``"shared"``, an API token's subject...).
IDENTITY_STATE_KEYS = ("user_email", "user_id")

#: A full sha256 hexdigest. Shorter is allowed (``hex_digits``) down to
#: :data:`MIN_SLUG_HEX_DIGITS`: a prefix of a hash is only as collision-free as
#: its length, and 32 hex digits is 128 bits.
SLUG_HEX_DIGITS = 64
MIN_SLUG_HEX_DIGITS = 32


def normalize_identity(identity: str) -> str:
    """The form two spellings of one identity share: trimmed and lower-cased.

    Emails are compared case-insensitively by every provider enlace signs in with,
    so ``Ann@x`` and ``ann@x`` are one account and must get one directory.
    ``str.lower`` (not ``casefold``) keeps the slugs of apps that already hashed
    ``identity.strip().lower()`` unchanged.

    >>> normalize_identity("  Ann@Example.COM ")
    'ann@example.com'
    """
    return identity.strip().lower()


def user_slug(identity: str, *, hex_digits: int = SLUG_HEX_DIGITS) -> str:
    """An injective, filesystem-safe directory name for *identity* (sha256 hex).

    >>> user_slug("a@x.com")[:12]
    '478abec74305'
    """
    if not isinstance(identity, str) or not identity.strip():
        raise ValueError(f"an identity must be a non-empty string, not {identity!r}")
    if not MIN_SLUG_HEX_DIGITS <= hex_digits <= SLUG_HEX_DIGITS:
        raise ValueError(
            f"hex_digits must be {MIN_SLUG_HEX_DIGITS}..{SLUG_HEX_DIGITS} "
            f"(shorter prefixes of the hash can collide), not {hex_digits}"
        )
    digest = hashlib.sha256(normalize_identity(identity).encode("utf-8"))
    return digest.hexdigest()[:hex_digits]


def identity_from_state(state: Any) -> Optional[str]:
    """The identity in a request's state (``user_email``, else ``user_id``), if any.

    *state* is ``request.state``, an ASGI ``scope["state"]`` dict, or any object
    or mapping carrying those keys.

    >>> identity_from_state({"user_email": None, "user_id": "shared"})
    'shared'
    >>> identity_from_state({}) is None
    True
    """
    for key in IDENTITY_STATE_KEYS:
        if isinstance(state, Mapping):
            value = state.get(key)
        else:
            value = getattr(state, key, None)
        if isinstance(value, str) and value.strip():
            return value
    return None


def user_slug_from_state(state: Any, **kwargs) -> Optional[str]:
    """:func:`user_slug` of the identity in *state*, or ``None`` when anonymous.

    >>> user_slug_from_state({"user_email": "a@x.com"}) == user_slug("a@x.com")
    True
    >>> user_slug_from_state({"user_email": None}) is None
    True
    """
    identity = identity_from_state(state)
    return None if identity is None else user_slug(identity, **kwargs)
