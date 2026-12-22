# enlace.access

Who may reach an app: the one predicate the gate and the launcher both call.

Two code paths answer “may this user reach this app”: the request-time gate
(`enlace_auth`’s `PlatformAuthMiddleware`) and the `/_apps` launcher (which
hides what the caller could not open). When each carried its own copy of the
answer they drifted — the gate honoured runtime grants and the launcher did not,
so a granted user could open an app they could never find
([https://github.com/i2mint/enlace/issues/35](https://github.com/i2mint/enlace/issues/35)). This module is the single copy;
both sides call it, so they cannot disagree.

enlace core still enforces nothing — enforcement is `enlace_auth`’s job. The
launcher uses this module to *filter*, the gate to *deny*.

Runtime grants reach enlace core through one dependency-injection slot on the
root app’s state, [`GRANTS_STATE_ATTR`](#enlace.access.GRANTS_STATE_ATTR): a callable `app_id -> iterable of
emails` of currently active grants, installed by the auth plugin (the same
callable its gate consults). Absent it, only the static `allowed_users` count.

Seeing an app is not opening it: a `protected:shared` app is listed to everyone
but opened only with its password. What the launcher tells about an app beyond
its existence (its deploy time) goes only to a caller who can open it
([`can_open_app()`](#enlace.access.can_open_app)). Whether a request holds an app’s shared pass is again the
auth plugin’s to say, through [`SHARED_PASS_STATE_ATTR`](#enlace.access.SHARED_PASS_STATE_ATTR); absent it, nobody
does (deny by default).

### Module Attributes

| [`GRANTS_STATE_ATTR`](#enlace.access.GRANTS_STATE_ATTR)      | The root app's `state` attribute an auth plugin sets to its grants resolver.                                                                                                                                  |
|-------------------------------------------------------------------------|---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| [`SHARED_PASS_STATE_ATTR`](#enlace.access.SHARED_PASS_STATE_ATTR) | The root app's `state` attribute an auth plugin sets to its shared-pass checker: `(app_id, cookies) -> bool`, whether these request cookies open that `protected:shared` app (the same check its gate makes). |

### Functions

| [`can_open_app`](#enlace.access.can_open_app)(access, user_id, user_email, \*)   | Whether the caller can open an app of this access level, not only see it.   |
|--------------------------------------------------------------------------------------------------|-----------------------------------------------------------------------------|
| [`can_see_app`](#enlace.access.can_see_app)(access, user_id, user_email, \*)    | Whether the `/_apps` launcher shows an app of this access level.            |
| [`granted_users`](#enlace.access.granted_users)(resolver, app_id)                 | The lowercased emails holding an active runtime grant for `app_id`.         |
| [`holds_shared_pass`](#enlace.access.holds_shared_pass)(checker, app_id, cookies)     | Whether *cookies* open the `protected:shared` app *app_id*.                 |
| [`is_user_allowed`](#enlace.access.is_user_allowed)(user_id, user_email, \*[, ...]) | Whether an authenticated user passes a `protected:user` app's allowlist.    |

### enlace.access.GRANTS_STATE_ATTR *= 'dynamic_allowed_users'*

The root app’s `state` attribute an auth plugin sets to its grants resolver.

### enlace.access.SHARED_PASS_STATE_ATTR *= 'shared_pass_checker'*

The root app’s `state` attribute an auth plugin sets to its shared-pass
checker: `(app_id, cookies) -> bool`, whether these request cookies open
that `protected:shared` app (the same check its gate makes).

### enlace.access.can_open_app(access, user_id, user_email, `*`, allowed_users=(), granted=(), shared_pass=False)

Whether the caller can open an app of this access level, not only see it.

Same as [`can_see_app()`](#enlace.access.can_see_app) except for `protected:shared`, which is listed to
everyone but opened only with its password (*shared_pass*, from
[`holds_shared_pass()`](#enlace.access.holds_shared_pass)). The launcher gives an app’s deploy time only to a
caller who can open it.

```pycon
>>> can_open_app("public", None, None)
True
>>> can_open_app("protected:shared", None, None)
False
>>> can_open_app("protected:shared", None, None, shared_pass=True)
True
>>> can_open_app("protected:user", "ann", "ann@x.org", allowed_users=["bob@x.org"])
False
```

* **Return type:**
  [`bool`](https://docs.python.org/3/builtins/functions.html#bool)

### enlace.access.can_see_app(access, user_id, user_email, `*`, allowed_users=(), granted=())

Whether the `/_apps` launcher shows an app of this access level.

- `public` / `local` → always.
- `protected:shared` → always: it is gated when opened, not when listed,
  so users know the app exists and can ask for the password.
- `protected:user` → exactly when [`is_user_allowed()`](#enlace.access.is_user_allowed) — the gate’s own
  predicate, so a user sees precisely the apps they can open.
- anything else → never (deny by default).

* **Return type:**
  [`bool`](https://docs.python.org/3/builtins/functions.html#bool)

### enlace.access.granted_users(resolver, app_id)

The lowercased emails holding an active runtime grant for `app_id`.

Called per request, never cached: expiry is evaluated by the resolver at call
time, so the gate and the launcher expire a grant at the same instant.

A failing resolver yields no grants (fail closed for grant-based access,
static `allowed_users` still work): a grants-store hiccup must never break
auth or the listing. It is logged, not raised.

* **Return type:**
  [`frozenset`](https://docs.python.org/3/builtins/stdtypes.html#frozenset)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str)]

### enlace.access.holds_shared_pass(checker, app_id, cookies)

Whether *cookies* open the `protected:shared` app *app_id*.

No checker (no auth plugin) means no: deny by default. A checker that raises
is logged and counts as no, like a grants lookup that fails.

```pycon
>>> holds_shared_pass(None, "notes", {"shared_auth_notes": "x"})
False
>>> holds_shared_pass(lambda app, c: "shared_auth_" + app in c, "notes",
...                   {"shared_auth_notes": "x"})
True
```

* **Return type:**
  [`bool`](https://docs.python.org/3/builtins/functions.html#bool)

### enlace.access.is_user_allowed(user_id, user_email, `*`, allowed_users=(), granted=())

Whether an authenticated user passes a `protected:user` app’s allowlist.

The allowlist is the static `allowed_users` ∪ the active runtime
`granted` emails, compared case-insensitively. An empty union means the
app is open to any authenticated user. An unauthenticated caller
(`user_id is None`) never passes.

* **Return type:**
  [`bool`](https://docs.python.org/3/builtins/functions.html#bool)
