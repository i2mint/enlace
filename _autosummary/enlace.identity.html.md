# enlace.identity

Turn the request’s identity into a per-user directory name that never collides.

A per-user app keeps each visitor’s files under `<data root>/<slug>/`. The slug
must be **injective**: two accounts must never share a directory. Readable
transforms are not (`a+b@x` and `a-b@x` both become `a-b_at_x` once unsafe
characters are replaced, so one account reads the other’s files). [`user_slug()`](#enlace.identity.user_slug)
is the sha256 hexdigest of the trimmed, lower-cased identity: injective in practice,
filesystem-safe on every OS (64 lower-case hex digits), and nothing readable leaks
into paths or logs.

**It is an on-disk format.** Directories already named by it hold users’ data, so
the normalisation and the hash never change: a “better” normalisation (`casefold`,
NFC) would orphan every existing directory. The input is expected to be canonical
already (enlace_auth normalises emails before they reach the request state).

**Apps need not import it.** The whole rule is one line an app can carry for its
standalone mode:

```default
hashlib.sha256(identity.strip().lower().encode()).hexdigest()
```

The auth plugin is the place to put it in the request state, beside `user_email`
(planned for enlace_auth, as `request.state.user_slug`). Import this module in a
migration, a CLI, or the plugin itself; the functions use only `hashlib`, though
`import enlace.identity` loads the `enlace` package first.

```pycon
>>> user_slug("Ann@Example.com") == user_slug(" ann@example.com ")
True
>>> user_slug("a+b@x.com") != user_slug("a-b@x.com")
True
```

### Module Attributes

| [`IDENTITY_STATE_KEYS`](#enlace.identity.IDENTITY_STATE_KEYS)   | Request-state keys an auth plugin sets, in the order an identity is taken from: the email when there is one, else the user id.   |
|------------------------------------------------------------------------|----------------------------------------------------------------------------------------------------------------------------------|
| [`SHARED_USER_ID`](#enlace.identity.SHARED_USER_ID)        | The user id enlace_auth gives every visitor of a shared-password app.                                                            |

### Functions

| [`identity_from_state`](#enlace.identity.identity_from_state)(state)   | The person in a request's state (`user_email`, else `user_id`), if any.                                               |
|-------------------------------------------------------------------------------|-----------------------------------------------------------------------------------------------------------------------|
| [`normalize_identity`](#enlace.identity.normalize_identity)(identity) | The form two spellings of one identity share: trimmed and lower-cased.                                                |
| [`user_slug`](#enlace.identity.user_slug)(identity)          | An injective, filesystem-safe directory name for *identity*: sha256 hex.                                              |
| [`user_slug_from_state`](#enlace.identity.user_slug_from_state)(state)  | [`user_slug()`](#enlace.identity.user_slug) of the person in *state*, or `None` (anonymous, shared). |

### enlace.identity.IDENTITY_STATE_KEYS *= ('user_email', 'user_id')*

Request-state keys an auth plugin sets, in the order an identity is taken from:
the email when there is one, else the user id.

### enlace.identity.SHARED_USER_ID *= 'shared'*

The user id enlace_auth gives every visitor of a shared-password app. It names
a password, not a person, so it gets no per-user directory: everyone who knows
the password would share it (enlace_auth’s per-user store refuses it too).

### enlace.identity.identity_from_state(state)

The person in a request’s state (`user_email`, else `user_id`), if any.

*state* is `request.state`, an ASGI `scope["state"]` dict, or any object
or mapping carrying those keys. `None` when the request is anonymous, or
signed in only with a shared password ([`SHARED_USER_ID`](#enlace.identity.SHARED_USER_ID)). A value that
is set but not a string is an auth plugin’s bug, and raises.

```pycon
>>> identity_from_state({"user_email": None, "user_id": "u1"})
'u1'
>>> identity_from_state({"user_email": None, "user_id": "shared"}) is None
True
```

* **Return type:**
  [`Optional`](https://docs.python.org/3/library/typing.html#typing.Optional)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str)]

### enlace.identity.normalize_identity(identity)

The form two spellings of one identity share: trimmed and lower-cased.

Frozen: see the module docstring. `str.lower` (not `casefold`) is what
existing directories were hashed with.

```pycon
>>> normalize_identity("  Ann@Example.COM ")
'ann@example.com'
```

* **Return type:**
  [`str`](https://docs.python.org/3/builtins/stdtypes.html#str)

### enlace.identity.user_slug(identity)

An injective, filesystem-safe directory name for *identity*: sha256 hex.

```pycon
>>> user_slug("a@x.com")
'478abec7430569163161dfea8513b8ce89d05f559456a26e945c66e1fe55a29d'
```

* **Return type:**
  [`str`](https://docs.python.org/3/builtins/stdtypes.html#str)

### enlace.identity.user_slug_from_state(state)

[`user_slug()`](#enlace.identity.user_slug) of the person in *state*, or `None` (anonymous, shared).

```pycon
>>> user_slug_from_state({"user_email": "a@x.com"}) == user_slug("a@x.com")
True
>>> user_slug_from_state({"user_email": None}) is None
True
```

* **Return type:**
  [`Optional`](https://docs.python.org/3/library/typing.html#typing.Optional)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str)]
