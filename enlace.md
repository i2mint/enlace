> built 2026-12-22 18:56 UTC from 1c9e48e (main) · enlace 0.1.96. Details: build_info.json

# index.html.md

# enlace

enlace serves all your web apps from one gateway: it discovers them by convention in a directory, mounts Python ASGI apps in-process, runs Node/Go/anything else as supervised child processes behind a reverse proxy, and serves static sites and external services under the same domain. Your apps don’t import it, don’t know it’s there, and keep working standalone.

🦖 Writing code by hand? Skip to [For developers with opposable thumbs]().

## For AI agents

### Skills

enlace ships three agent skills. The real files live in [`enlace/data/skills/`](enlace/data/skills), so they come with `pip install enlace`, and `gh skill` (which looks for any `skills/*/SKILL.md` in a repo) can install them from GitHub.

| Skill               | Audience   | What it does                                                                               | Trigger phrases                                                      |
|---------------------|------------|--------------------------------------------------------------------------------------------|----------------------------------------------------------------------|
| **enlace**          | users      | Create apps, configure `platform.toml`/`app.toml`, understand conventions and modes, serve | “add an app”, “serve my apps”, “configure enlace”                    |
| **enlace-diagnose** | users      | Analyze an app for compatibility and suggest fixes that preserve standalone operation      | “can this be enlaced?”, “diagnose this app”, “what needs to change?” |
| **enlace-dev**      | developers | Modify the enlace package itself: features, bugs, middleware, process supervision          | “add X to enlace”, “implement Y in enlace”                           |

Enable them in one of these ways:

```bash
# Cross-agent and versioned, with a GitHub CLI that has `gh skill`:
gh skill install i2mint/enlace enlace

# From the installed package (offline). Links into ~/.claude/skills by default;
# pass --target .claude/skills to link into the current project instead.
pip install enlace skill
skill link-skills "$(python -c 'from enlace import skills_dir; print(skills_dir())')"

# Or symlink by hand into a project:
mkdir -p .claude/skills
ln -s "$(python -c 'from enlace import skills_dir; print(skills_dir())')"/* .claude/skills/
```

Working on enlace itself? Read [`.claude/CLAUDE.md`](.claude/CLAUDE.md) first: it holds the two core principles, the architecture, and the critical rules (pure ASGI middleware only, loud-and-local load failures, CORS on the parent only). In a checkout, `.claude/skills/` already links to the three skills.

### What an agent can do with enlace

Ask in plain language:

```default
"Add my_app to the platform"
"Can my_app be enlaced?"
"Diagnose /path/to/my_app and fix what you can"
"List my apps"
"Serve all my apps"
```

- **Onboarding an existing app.** The agent runs `enlace diagnose`, reads the report, and presents findings in three tiers: enlace-side fixes (no app changes), app changes that preserve standalone operation, and warnings. It proposes specific code changes and applies them with your approval.
- **Creating a new app.** The agent scaffolds the directory, writes `server.py` with a FastAPI app, optionally creates `frontend/index.html`, registers it in `platform.toml`, runs `enlace check`, and starts serving.
- **Day-to-day operations.** The agent runs `enlace serve`, `enlace check`, `enlace show-config` and `enlace doctor`, interprets the output, and explains what’s happening.

### A minimal runnable example

Discover an app, check it, and call it through the gateway, all in-process (`pip install "enlace[dev]"` provides the test client’s `httpx`):

```python
import tempfile
from pathlib import Path

from starlette.testclient import TestClient

from enlace import PlatformConfig, build_backend, diagnose_app, discover_apps

root = Path(tempfile.mkdtemp())
app_dir = root / "apps" / "hello"
app_dir.mkdir(parents=True)
(app_dir / "server.py").write_text(
    "from fastapi import FastAPI\n"
    "app = FastAPI()\n"
    "@app.get('/greet')\n"
    "def greet(name: str = 'world'):\n"
    "    return {'message': f'Hello, {name}!'}\n"
)
(root / "platform.toml").write_text('[platform]\napps_dirs = ["apps"]\n')

assert diagnose_app(app_dir).is_enlaceable
config = discover_apps(PlatformConfig.from_toml(root / "platform.toml"))
client = TestClient(build_backend(config))
print(client.get("/api/hello/greet", params={"name": "agent"}).json())
# {'message': 'Hello, agent!'}
```

## Quick start

```bash
pip install enlace
```

```bash
# Create an app
mkdir -p apps/hello
cat > apps/hello/server.py << 'EOF'
from fastapi import FastAPI
app = FastAPI()

@app.get("/greet")
def greet(name: str = "world"):
    return {"message": f"Hello, {name}!"}
EOF

# Serve it
enlace serve
# → http://localhost:8000/api/hello/greet?name=Thor
```

With no `platform.toml`, enlace serves the apps in `./apps`.

## Philosophy

**Apps don’t depend on enlace.** enlace is an operator’s tool, not a library your app imports. Your app is a standard Python module with `app = FastAPI()`. It runs standalone with `uvicorn server:app`. enlace just happens to know how to find it, mount it at a route prefix, and serve it alongside other apps. (See [Zero Coupling](https://github.com/i2mint/enlace/blob/main/misc/docs/design_principles__Zero_coupling_and_standalone_preservation_in_multi_app_composition.md#1-zero-coupling-apps-dont-import-enlace) for how enlace provides services like auth and storage without creating a dependency.)

```default
enlace (the platform)          your app (Python, Node, Go, ...)
├── fastapi                    ├── fastapi (or express, gin, ...)
├── uvicorn                    ├── pandas (or whatever you need)
├── pydantic                   └── ... your domain libs
├── cw
└── httpx (optional, for proxy)
                               ← no arrow here: your app does NOT import enlace
```

**Two principles in tension:**

1. **Apps should not need to change.** All aggregation logic lives in enlace. When an app is hard to mount, prefer enlace-side config (app.toml, env vars) over app code changes.
2. **Enlaced apps must still work alone.** When changes are suggested, they preserve standalone operation. The pattern: env-var with current value as default — standalone uses the original, enlace overrides at build time. (See [Standalone Preservation](https://github.com/i2mint/enlace/blob/main/misc/docs/design_principles__Zero_coupling_and_standalone_preservation_in_multi_app_composition.md#2-standalone-preservation-enlaced-apps-must-still-work-alone) for the env-var-with-default pattern and fix classification.)

For the full rationale — including how these principles interact, where the balance sits today, and what enlace aspires to handle better — see the [Design Principles](https://github.com/i2mint/enlace/blob/main/misc/docs/design_principles__Zero_coupling_and_standalone_preservation_in_multi_app_composition.md) document.

## Under the hood

The CLI, Python API, and configuration system that the skills use internally.

### CLI

```bash
enlace serve              # Start backend (dev mode, hot reload); --mode prod for 2 workers
enlace show-config        # Resolved config with provenance (--verbose, --json)
enlace check              # Validate config, check route conflicts
enlace list-apps          # Table: name, route, type, access (+ mode when mixed)
enlace app-meta           # Launcher metadata (title, description, icon) per app
enlace build [--app-name NAME]
                          # Run declarative frontend builds (apps with a
                          # [build] section); explicit pre-deploy step,
                          # never builds at request time. --dry-run to preview.
enlace diagnose <dir>     # Analyze an app for enlace compatibility
enlace doctor --base-url http://127.0.0.1:8000
                          # Post-deploy smoke: probe /auth/csrf and every
                          # mounted app; exit nonzero on any failure.
enlace analytics [--app-name kids] [--days 30] [--json]
                          # Page views per day and per path, for apps that
                          # opted in to privacy-first analytics.
```

### Python API

```python
from enlace import build_backend, diagnose_app, discover_apps

# Diagnose an app
report = diagnose_app("/path/to/my_app")
print(report)  # Human-readable report
print(report.is_enlaceable)  # True if no critical blockers

# Discover and compose
config = discover_apps()  # reads ./platform.toml, or defaults to ./apps
app = build_backend(config)  # FastAPI app with all sub-apps mounted
```

### App discovery

enlace discovers apps by filesystem conventions:

```default
apps/
├── my_tool/
│   └── server.py          # has `app = FastAPI()` → mounted at /api/my_tool
├── dashboard/
│   ├── server.py           # backend
│   └── frontend/
│       └── index.html      # served at /dashboard/
├── calculator/
│   └── server.py           # typed functions, no `app` → auto-wrapped as routes
├── blog_node/
│   ├── app.toml            # mode = "process", command = ["node", "server.js"]
│   └── server.js           # spawned + proxied at /api/blog_node
└── docs/
    ├── app.toml            # mode = "static", public_dir = "dist"
    └── dist/index.html     # served directly
```

| Convention      | Default                                   | Override in `app.toml`                           |
|-----------------|-------------------------------------------|--------------------------------------------------|
| Serving mode    | `asgi`                                    | `mode` (`asgi`, `process`, `external`, `static`) |
| Route prefix    | `/api/{dir_name}`                         | `route`                                          |
| Entry point     | First of `server.py`, `app.py`, `main.py` | `entry_point`                                    |
| ASGI app object | Attribute named `app`                     | `app_attr`                                       |
| Frontend assets | `frontend/index.html`                     | `frontend_dir`                                   |

Everything enlace infers is inspectable (`enlace show-config --verbose`) and overridable via `app.toml`, `platform.toml`, environment variables, or CLI flags.

#### When an app won’t import

Discovering an `asgi`-mode app *imports* its entry module, so a missing dependency — or any exception raised at module scope — is a discovery failure. What happens next is a policy you choose:

```python
discover_apps(config)  # raise (default)
discover_apps(config, on_import_error="record")  # record and carry on
```

The diagnostic verbs (`doctor`, `check`, `list-apps`, `show-config`, `app-meta`) record, so one broken app no longer hides the health of every other one — `enlace doctor --json` still exits nonzero, but now with a parseable `FAIL` naming the app and its exception class, on `AppConfig.import_error`.

The gateway (`create_app`, which gunicorn loads, and `enlace serve`) records too, and is **loud and local**: the broken app’s route prefix gets a 500 stub naming the app and the exception class, and every other app serves. A stub is never silent: one ERROR log line with the traceback, `degraded_apps` in `/_meta`, `degraded: true` (and not launchable) in `/_apps`, and a `FAIL` in `enlace doctor` read from the live gateway’s `/_meta`. Platform configuration errors still refuse to boot. To refuse to boot on an app’s failure too:

```toml
# app.toml — this app would rather be absent than serve a 500
fail_hard = true
```

```toml
# platform.toml — every app, the pre-0.1.50 behaviour
[platform]
app_load_failure = "raise"
```

The decision and its limits are in [ADR-0001](misc/docs/decisions/0001-loud-and-local-app-load-failures.md).

### Configuration

**`platform.toml`** (project root):

```toml
[platform]
apps_dirs = ["apps"]                # Directories containing app subdirs
app_dirs = ["/path/to/standalone"]  # Individual app directories
backend_port = 8000
cors_origins = ["*"]                # default: any origin, never with credentials;
                                    # or list origins ("https://host[:port]") that may
                                    # send credentials (then only those get CORS);
                                    # [] = no CORS. "*" can't be mixed; "null" refused.
api_docs = false                    # the platform's /docs, /redoc, /openapi.json (off by default; true serves them)

[conventions]
entry_points = ["server.py", "app.py", "main.py"]
app_attr = "app"
frontend_dir = "frontend"
```

**`app.toml`** (per-app, in app directory):

```toml
# Python ASGI (default mode — just overrides)
route = "/api/custom-route"
entry_point = "backend/main.py"
access = "public"
display_name = "My App"
```

```toml
# Launcher metadata (all optional; harvested from manifest / index.html if absent)
description = "What it does, in one line"
keywords = ["music", "tools"]
icon = "icon.svg"                   # app-relative path, emoji:🎸, data: URI, or https URL
listed = false                      # link-only: served at its URL as usual, but omitted
                                    # from the launcher (/_apps and /). Launcher-metadata
                                    # editors still see it there, flagged "listed": false.
```

```toml
# Non-Python or separate process
mode = "process"
command = ["node", "server.js"]
port = 3001
route = "/api/blog"
```

```toml
# External upstream
mode = "external"
upstream_url = "http://192.168.1.50:3000"
```

```toml
# A page shipped inside the app's Python package (see "Pages from a package" below)
page_from_package = "mypkg"
```

```toml
# Declarative frontend build (any app with a compiled frontend)
[build]
install = "npm ci"                  # string or argv list
build = "npm run build"
env_vars = ["VITE_API_BASE"]        # vars the build honours; deployers inject values
outputs = ["dist"]                  # optional hint of produced paths
```

`enlace build` runs these as an explicit pre-deploy step (`enlace build --app-name my_app`, or all apps with a `[build]` section). enlace never builds at request time and does not assume a toolchain — it just runs the argv the app declares, in the app directory, with the caller’s environment plus any injected overrides (e.g. `VITE_API_BASE`). The app keeps a normal build whether or not enlace serves it, so the “apps don’t know about enlace” principle holds.

For process/external modes: `pip install enlace[process]`

**Override precedence** (lowest → highest):

```default
defaults → filesystem conventions → app.toml → platform.toml → env vars → CLI flags
```

### App modes

| Mode             | Description                | How it works                             |
|------------------|----------------------------|------------------------------------------|
| `asgi` (default) | Python ASGI apps           | Imported + mounted on gateway FastAPI    |
| `process`        | Any app as a child process | Spawned, health-checked, reverse-proxied |
| `external`       | Pre-existing upstream      | Proxied, no lifecycle management         |
| `static`         | Static file directory      | Served directly                          |

The reverse proxy carries HTTP, including server-sent events. It does not carry websockets yet: a websocket to a `process` or `external` app is refused with a close (clients see an HTTP 403).

Each proxied app gets its own pool of upstream connections in each gateway worker: 100 by default. A streamed response (server-sent events, a streamable-HTTP MCP session) holds one for as long as its client stays connected, and gives it back as soon as the client leaves. When all are busy, a request waits up to 5 seconds for one, then gets `503` with `Retry-After: 1`, and a WARNING names the app’s upstream. An app that serves many long streams can raise either limit in `app.toml`:

```toml
[http]
proxy_max_connections = 300   # per gateway worker
proxy_pool_timeout = 10       # seconds before 503
```

Within `asgi` mode, apps are further classified:

| Type            | How detected                                | How mounted                     |
|-----------------|---------------------------------------------|---------------------------------|
| `asgi_app`      | Module has callable `app` attribute         | `parent.mount(prefix, sub_app)` |
| `functions`     | No `app` attr, has typed public functions   | Auto-wrapped as API routes      |
| `frontend_only` | No backend entry, has `frontend/index.html` | Static file serving only        |

### Auth, sessions & plugins

enlace itself is auth-agnostic. Cross-cutting concerns like authentication, sessions, and per-user storage are added by **plugins** — callables `(parent: FastAPI, config: PlatformConfig) -> None` invoked once after sub-apps are mounted:

```python
from enlace import build_backend, discover_apps

app = build_backend(discover_apps(), plugins=[my_plugin])
```

Plugins can also be loaded by name from the `ENLACE_PLUGINS` env var (comma-separated). The canonical example is `enlace_auth.plugin`, which adds auth, sessions, the admin dashboard, and per-user stores. Plugins reach apps without coupling: services are injected into the ASGI scope, so apps read `request.state.store` rather than importing anything from enlace. Apps can also condition on the `ENLACE_MANAGED=1` env var (set by `build_backend()`), but never have to.

Some `app.toml` keys are auth policy that enlace validates and carries but does not interpret: `access`, `allowed_users`, `user_store`, `link_previews` (the gated pages whose title, line and picture the sign-in page may show), and `csrf` (`true`, or a list of sub-paths such as `["edit"]`), which asks the auth plugin to require a CSRF token on the app’s own state-changing requests. `enlace_auth` documents what each one does.

**Per-user directories.** An app that keeps each visitor’s files under its data root must name the directory injectively: readable transforms collide (`a+b@x` and `a-b@x` both become `a-b_at_x` once unsafe characters are replaced), and one account then reads another’s files. The platform’s rule is the sha256 hexdigest of the trimmed, lower-cased email (or user id), `hashlib.sha256(identity.strip().lower().encode()).hexdigest()`, which an app can carry as one line for its standalone mode. `enlace.identity` holds it for migrations, CLIs and auth plugins: `user_slug(identity)`, and `user_slug_from_state(request.state)`, which takes the identity the auth plugin set (`user_email`, else `user_id`) and returns `None` when anonymous or signed in only with a shared password. The format is frozen: existing directories are named by it.

### Pages from a package

Some apps ship their whole page inside their Python package: a script, a stylesheet and maybe vendored files in a data directory, plus a small HTML shell that tells the script where the API is. One `app.toml` key makes enlace serve both, so the host commits no generated `frontend/index.html` and a UI change ships by upgrading the package:

```toml
page_from_package = "mypkg"          # files in mypkg/data/ui; generic shell
```

```toml
[page_from_package]
package = "songleaf"
assets = "data/web"                  # directory inside the package (default data/ui)
shell = "songleaf.web:page_shell"    # the app's own shell function, if it has one
files = ["app.js", "style.css"]      # optional allowlist (default: every file)
```

enlace then serves the shell at `/{name}/` and every path under it (client-side routing), and the package’s files at `{route}/ui/`, mounted ahead of the app: what the package does not serve (a missing or non-allowlisted file, a `POST`, a websocket) falls through to the app, so its own `/ui` routes keep working. Hidden files and `__pycache__` are never served from the package. Both are sent with `Cache-Control: no-cache`, so an upgrade reaches the browser on its next load. The shell is the app’s own (`shell = "module:function"`, called with `api=`, `base=` and `title=` keywords) or enlace’s generic one, which sets `window.<GLOBAL> = {api, base, title}` (`global_name`, default the package name upper-cased) and loads `scripts` (default `["app.js"]`) and `stylesheets` (default `["style.css"]`) from `{route}/ui/`. The page replaces a `frontend_dir` if the app has both. The package is imported into the gateway, so a package, assets directory or shell that cannot load is an app-load failure: that app is stubbed with a 500 and reported, like any other (`fail_hard` refuses to boot). Not available for `mode = "static"` apps, nor as the `landing_app` (refused at boot).

### HTML caching

Every static mount (app frontends, the landing app, `mode="static"` apps, shared assets) sends `Cache-Control: no-cache` on HTML documents — including SPA fallbacks, `304` revalidations and an `html=True` `404.html` page — so browsers revalidate a page (a cheap `304` via its `ETag`) instead of heuristically reusing an old build whose HTML still names the previous asset URLs. Non-HTML assets are untouched, and a `Cache-Control` already set on a response is never overridden. The class is `enlace.frontend.RevalidatingStaticFiles` (`html_cache_control=None` opts out).

### App icons (tab, home screen, launcher)

Every app gets one icon, served in every form a browser or phone asks for: `/_apps/{name}/icon` (as-is), `/_apps/{name}/icon-{32,180,192,512}.png` (square PNGs, needs `pip install enlace[icons]`), and a generated `/_apps/{name}/manifest.webmanifest`. enlace adds the matching `<link rel="icon">`, `<link rel="apple-touch-icon">` and `<link rel="manifest">` to each app’s HTML wherever the app’s own `<head>` lacks them, so the launcher tile, the browser tab and “Add to Home Screen” (iOS and Android) all show the same image.

The icon is picked once per app: live launcher edit > `[app_meta.apps.<name>].icon` > `<name>.png` in `[app_meta].icons_dir` > the app’s own icon (from its `<head>`, manifest or `icon.png`) > a letter monogram. An icon from the platform tiers replaces the page’s own icon links; an app’s own icon only fills gaps.

```toml
[app_meta]
icons_dir = "static/app_icons"   # one folder of <app>.png, owned by the platform
manifest_display = "browser"     # or "standalone"
```

Home-screen icons must be raster: an app whose icon is only an SVG, emoji or monogram gets a favicon but no PNG. `enlace.app_icons.home_screen_gaps(config)` lists those apps.

### Privacy-first analytics

An app can have page views counted with no cookie, no JavaScript and no third party. It opts in from its own `app.toml`:

```toml
[analytics]
mode = "privacy"
```

The enlace server counts the app’s HTML page views as it serves them, and the pages are not changed at all. It stores only daily aggregates per app: views per path (query strings dropped), referrer domain, primary language and device class (mobile/tablet/desktop). Each is kept as a separate count, never crossed with the others. No IP address is read and no visitor identifier is kept. Bots are counted separately. `DNT: 1` and `Sec-GPC: 1` are honoured, and `/_analytics/opt-out` is a page a privacy notice can link to. An app without the table records nothing.

Read the counts on the serving host with `enlace analytics`, or from Python with `enlace.analytics_report()`. Storage defaults to JSON files under `~/.local/share/enlace/analytics`. It is configured in `platform.toml`, and `build_backend(config, analytics_store=...)` takes any `MutableMapping` (e.g. a `dol` store):

```toml
[analytics]
store_path = "~/.local/share/enlace/analytics"
retention_days = 395        # at most 750 (under 25 months)
timezone = "Europe/Paris"   # whose midnight starts a new day
```

The design and how it maps onto the CNIL’s consent exemption for audience measurement are in [`misc/docs/privacy_analytics.md`](misc/docs/privacy_analytics.md). That doc also lists what a site operator still has to do: a privacy-notice entry, and handling their own access logs.

### Per-client rate limits

An app with an anonymous write endpoint can have enlace rate-limit it per client, with no code in the app. It declares the limits in its own `app.toml`, with paths relative to its API prefix:

```toml
[rate_limit]
"POST /attempts" = "60/minute"   # method + path
"/search" = "10/second"          # any method
"POST /items/*" = "100/hour"     # fnmatch glob
```

A request over a limit gets `429 Too Many Requests` with `Retry-After`. Behind a reverse proxy, list the proxy in `platform.toml` so the client address is read from its `X-Forwarded-For` (only from those peers, right to left, so a client cannot spoof it):

```toml
[platform]
trusted_proxies = ["127.0.0.1", "::1"]
```

Without `trusted_proxies`, the ASGI peer address is used as is: behind a proxy that is the proxy’s own address (unless the server already resolves forwarded headers), so every client would share one bucket. Paths are normalised before matching, a `GET` rule also covers `HEAD`, CORS preflights are never counted, and a websocket handshake over the limit is closed with code 1008. Buckets live in memory per process, so N workers allow up to N times the declared rate: it bounds abuse rather than enforcing an exact quota. `enlace.ratelimit.RateLimitMiddleware(make_limiter=...)` is the seam for a shared limiter: `make_limiter=lambda rate: RedisLimiter(client, rate)` (with the `enlace[redis]` extra) gives one count across every worker and host, each rule keeping its own count.

The client-address and limiter pieces (`client_address`, `bucket_key`, `TokenBucketLimiter`, `SlidingWindowLimiter`, `MappingSlidingWindowLimiter`, `RedisLimiter`) import only the standard library and are usable outside enlace’s middleware; heed’s public feedback endpoint uses them. `MappingSlidingWindowLimiter(rate, store)` keeps its sliding window in any `MutableMapping`, so worker processes sharing a file store on one host share one count with no server to run (a refused request still counts, which suits security budgets such as code guessing); `RedisLimiter` is its replacement across hosts.

### Request-body cap

Every request body is capped at 100 MiB by default, so no public write endpoint of any app can be made to read an arbitrary amount into the gateway, while the audio, images, PDFs and short videos apps take still go through with nothing declared. A body over the cap gets `413` before the app reads it: at once when its `Content-Length` says so, else at the chunk that crosses the cap. Each refusal is logged at WARNING (method, path, the mount that set the cap, size, cap), and the `413` body carries `detail` (“File too large: 2.6 MB sent, the limit here is 1.0 MB …”), `size_bytes` and `limit_bytes`. A browser still sending the body usually sees only a network error (“Load failed”), so a front end that uploads should check the file size against its cap before sending. An app that takes larger files raises its own cap in `app.toml`, one that takes only small JSON may lower it, and the platform’s default is set in `platform.toml` (`0` means no cap, in either):

```toml
[http]                      # app.toml
max_body_bytes = 2_000_000_000

[platform]                  # platform.toml
max_body_bytes = 104_857_600
```

An app’s cap covers its API and its page; paths no app owns (such as `/auth/*`) get the platform’s. The middleware is `enlace.body_limit.BodyLimitMiddleware`, pure ASGI, and it buffers nothing.

### Response headers and cross-origin isolation

An app can have enlace add headers to every response under a sub-path of itself, with no code in the app. A page that needs `SharedArrayBuffer` (threaded WebAssembly, memory shared with an `AudioWorklet`) must be cross-origin isolated, and one line in its `app.toml` does it:

```toml
cross_origin_isolated = ["lab"]   # or true, for the whole app
```

Responses under `/{name}/lab/` and `{route}/lab/` then carry `Cross-Origin-Opener-Policy: same-origin`, `Cross-Origin-Embedder-Policy: require-corp` and `Cross-Origin-Resource-Policy: same-origin`, and the page reports `crossOriginIsolated === true`. Every other path of the app, and every other app, is unchanged. Any other header, or an override, goes in a table keyed by sub-path (`"/"` for the whole app; the longest matching key wins, header by header):

```toml
[response_headers]
"lab" = { "Cross-Origin-Embedder-Policy" = "credentialless" }
"/" = { "X-Robots-Tag" = "noindex" }
```

Both are off by default, because isolation has a price on every isolated page: a cross-origin resource loads only if it opts in (CORS, or `Cross-Origin-Resource-Policy: cross-origin`), so third-party iframes (YouTube, maps, payment widgets), analytics and ad scripts, and images or fonts from a CDN that sends no CORP stop loading; pop-ups that report back through `window.opener` (OAuth or payment sign-in on another origin) lose their link to the page; and other sites can no longer embed the isolated files. Keep it on the one route that needs it, and mind three consequences. A dedicated worker started by an isolated page does not start at all unless its own script response carries COEP, so put worker scripts (and the scripts that spawn threads, such as onnxruntime-web’s `.mjs`) under the isolated sub-path; same-origin page scripts, wasm and data elsewhere need nothing. Isolation is fixed when a document loads, so link to the isolated page with a full navigation, not a client-side route change. And an unknown path under the isolated sub-path falls back to the app’s root `index.html`, served isolated, so give the isolated page its own `index.html`.

A request belongs to the app with the longest mount covering it and only that app’s keys apply, so one app’s declaration never reaches another’s paths. Matching is by whole path segments (`"lab"` never covers `/labels/`), and a declared header replaces one of the same name set by the app. Headers that would corrupt the response or reach beyond the app (`Set-Cookie`, `Content-Type`, `Content-Length` and the other framing headers, `Location`, `Clear-Site-Data`, `Strict-Transport-Security`, `Service-Worker-Allowed`) are refused at discovery, as are non-ASCII values. Static files ending in `.onnx` are served as `application/octet-stream`, which enlace never gzips. The middleware is `enlace.response_headers.ResponseHeadersMiddleware`.

### Data mounts

Large read-only files that are data, not build output (model weights, a sample bank) stay outside the app directory and are declared in `app.toml`:

```toml
[data_mounts]
models = "~/.local/share/myapp/models"                       # served at /{name}/models/
samples = "${MYAPP_SAMPLES_DIR:-~/.local/share/samples/www}"
```

Values expand `~` and `${VAR:-default}`. The mount sits under the app’s route, so the app’s access rules guard it. It is read-only, lists no directory, follows no symlink out of its root, supports `Range`, sends `Cache-Control: private, max-age=86400`, and answers `404` (never the SPA `index.html`) for a missing file or directory; `enlace doctor` warns about a missing directory and `enlace show-config` lists the mounts.

### Serving a folder of the app’s data (`[data]`)

An app whose server side only hands out files from its data folder needs no `server.py`. Declare the folder in `app.toml`:

```toml
[data]
root = "myapp"            # ~/.local/share/myapp ($XDG_DATA_HOME/myapp); default: the app's name
serve = ["spaces"]        # GET /api/myapp/spaces/<path>  ->  <root>/spaces/<path>
listing = false           # true: GET /api/myapp/spaces/ answers a JSON listing
```

`root` is a plain name or an absolute path (`~`, `${VAR}` and `${VAR:-default}` expand); each `serve` entry is a plain sub-path of it. The route sits under the app’s `route_prefix`, so the app’s access gate guards it (a protected app answers `401` without a session). It is read-only (`GET`/`HEAD`), refuses `..` and any hidden file or folder, follows no symlink out of the folder, takes the content type from the extension, answers `Range`, and is always `Cache-Control: private, max-age=86400`. A missing file or folder is a `404`; `enlace doctor` warns about a missing folder and `enlace show-config` lists what is served. With `listing = true`, a folder’s URL answers `{"entries": [{"name", "type": "dir"|"file", "size"}]}` (no hidden entries, no link that leaves the folder or points at a hidden entry; at most 1000, then `"truncated": true`; always `Cache-Control: private, no-cache`). A root that is unset (`${VAR}` with no default) or sits at the filesystem top is refused: the app serves nothing and the rest of the platform starts. For large files that live outside the data root, use `[data_mounts]` above.

### Deploy manifest (`/_meta`)

enlace answers “what is actually deployed?” via an always-on, cheap manifest layer. Every mounted app gets a `/_meta` endpoint (plus a platform-level `/_meta`), and every response carries `X-Deploy-*` headers: the app’s on a response the app (or its mount) served, the platform’s on one a compose-time plugin answered itself, so an auth gate’s refusal says which deploy refused it without naming the app behind the gate. A deploy tool snapshots build identity (git SHA, deploy time, externals) at deploy time into `{manifest_dir}/{app}.json`; enlace owns the read paths and schema. This lets you tell whether the server is serving the SHA you think it is and whether the browser rendered the current build or a stale cache.

`enlace_version` is what the deploy recorded (or, when the manifest records none, the running version); `enlace_runtime_version` is always the enlace actually running, added at serve time. They differ after an engine-only upgrade (a new wheel and a restart, no redeploy), and `enlace doctor` warns when they do.

## For developers with opposable thumbs

Everything above works for you too. This section holds what only matters when you change enlace itself.

**Dev setup.**

```bash
git clone https://github.com/i2mint/enlace && cd enlace
pip install -e ".[dev]"                 # dev carries pytest, httpx, Pillow
python -m pytest --doctest-modules      # what CI runs: enlace/ (tests + doctests) and tests/
ruff check . && ruff format --check .
```

**Where the reasoning lives.** [`misc/docs/enlace_spec.md`](misc/docs/enlace_spec.md) is the architecture. The research documents in [`misc/docs/`](misc/docs) explain each subsystem (ASGI composition, auth, discovery, frontend serving, process orchestration), and [`misc/docs/decisions/`](misc/docs/decisions) holds the ADRs. Read the relevant one before changing a subsystem; the table in [`.claude/CLAUDE.md`](.claude/CLAUDE.md) maps modules to documents.

**House rules that bite.** Middleware is pure ASGI, never `BaseHTTPMiddleware`. Sub-apps mount on `FastAPI()` directly, never on an `APIRouter`. Any suggestion to an app author must keep the app runnable on its own (the env-var-with-default pattern). The CLI surface is the `COMMANDS` list at the bottom of `enlace/__main__.py`, and the `cw` dispatcher keeps its default convention on purpose.

**Skills.** Edit the real files under `enlace/data/skills/`. The entries in `.claude/skills/` are symlinks to them, and a test fails if one turns back into a copy.

**Releases.** CI (the reusable wads workflow) runs on every push and publishes to PyPI when a change lands on `main`; it also bumps the version, so don’t edit it by hand. Questions and proposals go to [the issue tracker](https://github.com/i2mint/enlace/issues).


# api.html.md

# API reference

| [`enlace`](_autosummary/enlace.html.md#module-enlace)   | enlace -- Compose, serve, and deploy multiple web apps from a single codebase.   |
|-------------------------------------------------------------------------|----------------------------------------------------------------------------------|


# _autosummary/enlace.html.md

# enlace

enlace – Compose, serve, and deploy multiple web apps from a single codebase.

Drop a Python module or a React app into a directory, and enlace discovers it,
mounts it, serves it, and optionally gates it behind auth – with zero boilerplate.

### Functions

| [`analytics_report`](_autosummary/enlace.html.md#enlace.analytics_report)([app, days, config, store])     | Per-app report for the last `days` days: daily series + totals.                                                       |
|---------------------------------------------------------------------------------------------------|-----------------------------------------------------------------------------------------------------------------------|
| [`build_backend`](_autosummary/enlace.html.md#enlace.build_backend)(config, \*[, plugins, ...])        | Compose all app backends into a single ASGI application.                                                              |
| [`create_app`](_autosummary/enlace.html.md#enlace.create_app)()                                     | App factory for Uvicorn's --factory flag.                                                                             |
| [`daily_counts`](_autosummary/enlace.html.md#enlace.daily_counts)(store, app, \*[, days, today, ...]) | One merged record per day for the last `days` days, oldest first.                                                     |
| [`diagnose_app`](_autosummary/enlace.html.md#enlace.diagnose_app)(app_dir, \*[, app_name])            | Diagnose an app directory for enlace compatibility.                                                                   |
| [`discover_apps`](_autosummary/enlace.html.md#enlace.discover_apps)([config, on_import_error])         | High-level discovery: load config, discover apps, check conflicts.                                                    |
| [`load_manifest`](_autosummary/enlace.html.md#enlace.load_manifest)(app_name, manifest_dir, \*[, ...]) | Load the deploy manifest for one app, or return a minimal stub.                                                       |
| [`load_platform_manifest`](_autosummary/enlace.html.md#enlace.load_platform_manifest)(manifest_dir, \*[, ...])  | Load the platform-level deploy manifest (or a minimal stub).                                                          |
| [`page_shell`](_autosummary/enlace.html.md#enlace.page_shell)(\*, api[, base, title, ...])          | The generic shell: `window.<global_name> = {api, base, title}`, then assets.                                          |
| [`run_build`](_autosummary/enlace.html.md#enlace.run_build)(app, \*[, extra_env, dry_run, check])  | Run an app's `install` (if any) then `build` commands.                                                                |
| [`serve`](_autosummary/enlace.html.md#enlace.serve)(\*[, mode, apps_dir, apps_dirs, ...])      | Start the enlace backend server.                                                                                      |
| [`skills_dir`](_autosummary/enlace.html.md#enlace.skills_dir)()                                     | Return the path to this package's bundled skills directory.                                                           |
| [`user_slug`](_autosummary/enlace.html.md#enlace.user_slug)(identity)                              | An injective, filesystem-safe directory name for *identity*: sha256 hex.                                              |
| [`user_slug_from_state`](_autosummary/enlace.html.md#enlace.user_slug_from_state)(state)                      | [`user_slug()`](_autosummary/enlace.html.md#enlace.user_slug) of the person in *state*, or `None` (anonymous, shared). |
| [`validate_build`](_autosummary/enlace.html.md#enlace.validate_build)(app)                              | Return human-readable problems with an app's `[build]` config.                                                        |

### Classes

| [`AppAnalyticsConfig`](_autosummary/enlace.html.md#enlace.AppAnalyticsConfig)(\*[, mode])                     | An app's `[analytics]` table in `app.toml`.                                 |
|-----------------------------------------------------------------------------------------------------|-----------------------------------------------------------------------------|
| [`AppConfig`](_autosummary/enlace.html.md#enlace.AppConfig)(\*, name, route_prefix[, ...])           | Resolved configuration for a single discovered app.                         |
| [`AppImportError`](_autosummary/enlace.html.md#enlace.AppImportError)(\*, exception_type, message[, ...]) | Why an app could not be loaded, recorded instead of raised.                 |
| [`BuildConfig`](_autosummary/enlace.html.md#enlace.BuildConfig)(\*[, cwd, install, build, ...])        | Declarative build instructions for an app's compiled frontend.              |
| [`BuildResult`](_autosummary/enlace.html.md#enlace.BuildResult)(app, cwd[, commands, ran, ...])        | Outcome of building one app.                                                |
| [`ConventionsConfig`](_autosummary/enlace.html.md#enlace.ConventionsConfig)(\*[, entry_points, ...])         | Meta-conventions controlling how apps are discovered.                       |
| [`DeployHeadersMiddleware`](_autosummary/enlace.html.md#enlace.DeployHeadersMiddleware)(app, \*, ...[, ...])       | Pure-ASGI middleware that adds X-Deploy-\* headers on every response.       |
| [`DeployManifest`](_autosummary/enlace.html.md#enlace.DeployManifest)(\*[, schema_version, ...])          | What was deployed for one app (or the platform itself).                     |
| [`DeployMetaTagMiddleware`](_autosummary/enlace.html.md#enlace.DeployMetaTagMiddleware)(app, \*, ...[, ...])       | Pure-ASGI middleware that injects deploy `<meta>` tags into HTML.           |
| [`DiagnosticReport`](_autosummary/enlace.html.md#enlace.DiagnosticReport)(app_dir, app_name[, ...])         | Full diagnostic report for an app directory.                                |
| [`ExternalRef`](_autosummary/enlace.html.md#enlace.ExternalRef)(\*[, sha, version])                    | Identity for an externally-installed dependency (e.g. an editable sibling). |
| [`Issue`](_autosummary/enlace.html.md#enlace.Issue)(severity, category, summary[, ...])          | A single compatibility issue found during diagnosis.                        |
| [`JsonFileStore`](_autosummary/enlace.html.md#enlace.JsonFileStore)(root)                                | `key -> dict`, one JSON file per key at `{root}/{key}.json`.                |
| [`PackagePageConfig`](_autosummary/enlace.html.md#enlace.PackagePageConfig)(\*, package[, assets, ...])      | app.toml's `page_from_package`: the package that ships the app's page.      |
| [`PlatformAnalyticsConfig`](_autosummary/enlace.html.md#enlace.PlatformAnalyticsConfig)(\*[, store_path, ...])     | The platform's `[analytics]` table in `platform.toml`.                      |
| [`PlatformConfig`](_autosummary/enlace.html.md#enlace.PlatformConfig)(\*[, apps_dir, apps_dirs, ...])     | Resolved configuration for the entire platform.                             |
| [`ConventionDiscoverer`](_autosummary/enlace.html.md#enlace.ConventionDiscoverer)([conventions, ...])           | Discovers apps by filesystem conventions.                                   |
| [`SourceRef`](_autosummary/enlace.html.md#enlace.SourceRef)(\*[, sha, ref, dirty, local_path, ...])  | Git identity for a single source tree (app or platform).                    |

### Exceptions

| [`EnlaceConfigError`](_autosummary/enlace.html.md#enlace.EnlaceConfigError)   | Raised when platform configuration is unusable at startup.   |
|----------------------------------------------------------------------|--------------------------------------------------------------|

### *class* enlace.AppAnalyticsConfig(`*`, mode='none')

Bases: `BaseModel`

An app’s `[analytics]` table in `app.toml`. Absent means `none`.

Strict (unknown keys and modes are errors), so a typo fails at discovery
instead of silently collecting nothing — or something else.

#### *property* enabled *: [bool](https://docs.python.org/3/builtins/functions.html#bool)*

Whether this app’s page views are counted.

#### model_config *: [ClassVar](https://docs.python.org/3/library/typing.html#typing.ClassVar)[ConfigDict]* *= {'extra': 'forbid'}*

Configuration for the model, should be a dictionary conforming to [`ConfigDict`][pydantic.config.ConfigDict].

### *class* enlace.AppConfig(\*, name, route_prefix, entry_module_path=None, app_type, app_attr='app', frontend_dir=None, source_dir=None, build=None, access='local', shared_password_env=None, allowed_users=<factory>, features=None, link_previews=None, user_store=False, display_name='', provenance=<factory>, analytics=<factory>, rate_limit=<factory>, response_headers=<factory>, http=<factory>, data_mounts=<factory>, data=<factory>, cross_origin_isolated=False, csrf=False, page_from_package=None, import_error=None, fail_hard=False, description='', keywords=<factory>, icon='', launchable=None, launch_url=None, listed=True, updated_at=None, mode='asgi', command=None, port=None, socket=None, env=<factory>, health_check_path='/health', ready_timeout=30.0, restart_policy='on-failure', max_retries=5, restart_delay_ms=100, forward_platform_credentials=False, sandbox_html=False, upstream_url=None, public_dir=None, \*\*extra_data)

Bases: `BaseModel`

Resolved configuration for a single discovered app.

`extra="allow"` lets plugin strategies (e.g. `enlace_docker`) carry
their own typed fields — `dockerfile`, `image`, `compose_file`,
`service`, etc. — without enlace having to enumerate them. The
plugin’s `BackendStrategy` reads them via attribute access
(`app.dockerfile`); enlace itself ignores them.

#### forward_platform_credentials *: [bool](https://docs.python.org/3/builtins/functions.html#bool)*

Forward the visitor’s platform session and CSRF credentials (cookies and
the `X-CSRF-Token` header) to the process. Off by default: a process app
is a separate program with its own dependencies, and bearer-token apps
such as MCP connectors never need them. Response filtering (no platform
`Set-Cookie`, `Clear-Site-Data` or `Service-Worker-Allowed`) applies
either way.

#### *property* has_frontend *: [bool](https://docs.python.org/3/builtins/functions.html#bool)*

Whether enlace serves a page for this app at `/{name}/`.

A frontend directory on disk, or a page shipped by a package
(`page_from_package`).

#### model_config *: [ClassVar](https://docs.python.org/3/library/typing.html#typing.ClassVar)[ConfigDict]* *= {'extra': 'allow'}*

Configuration for the model, should be a dictionary conforming to [`ConfigDict`][pydantic.config.ConfigDict].

#### sandbox_html *: [bool](https://docs.python.org/3/builtins/functions.html#bool)*

Serve the app’s page-like responses (everything but known non-document types such
as json, css, scripts, images) under `Content-Security-Policy: sandbox
allow-scripts allow-forms allow-popups` (process and external apps).
The page then has an opaque origin: it cannot read `enlace_csrf` or make a
credentialed same-origin request to `/auth/*` or another app (enlace#61
item 2). Off by default because a page that relies on same-origin cookies or
`localStorage` stops working under it; turn it on for an app whose pages
are not trusted with the visitor’s session.

### *class* enlace.AppImportError(`*`, exception_type, message, entry_module_path=None, stage='discover')

Bases: `BaseModel`

Why an app could not be loaded, recorded instead of raised.

Recorded at discovery (`on_import_error="record"` — see
[`enlace.discover.discover_apps()`](_autosummary/enlace.discover.html.md#enlace.discover.discover_apps)) or at compose time, when
[`enlace.compose.build_backend()`](_autosummary/enlace.compose.html.md#enlace.compose.build_backend) contains a per-app load failure and
mounts a 500 stub in the app’s place (see [`enlace.degraded`](_autosummary/enlace.degraded.html.md#module-enlace.degraded) and
`misc/docs/decisions/0001-loud-and-local-app-load-failures.md`).

Importing a module runs arbitrary module-level code, so `exception_type`
is not necessarily an `ImportError`: the failure seen in production was a
`PermissionError` from a dependency reading a root-only dotenv at import.

The exception object itself is kept privately ([`exception`](_autosummary/enlace.html.md#enlace.AppImportError.exception)) so a
caller that must refuse to boot can re-raise it with its real traceback.
It is never serialized.

#### *property* exception *: [Optional](https://docs.python.org/3/library/typing.html#typing.Optional)[[BaseException](https://docs.python.org/3/builtins/exceptions.html#BaseException)]*

The original exception, when this record was built from one.

#### *classmethod* from_exception(exc, entry_module_path=None, `*`, stage='discover')

Build a record from the exception the import (or load) raised.

* **Return type:**
  [`AppImportError`](_autosummary/enlace.base.html.md#enlace.base.AppImportError)

#### model_config *: [ClassVar](https://docs.python.org/3/library/typing.html#typing.ClassVar)[ConfigDict]* *= {}*

Configuration for the model, should be a dictionary conforming to [`ConfigDict`][pydantic.config.ConfigDict].

#### model_post_init(context, `/`)

This function is meant to behave like a BaseModel method to initialize private attributes.

It takes context as an argument since that’s what pydantic-core passes when calling it.

* **Parameters:**
  * **self** (`BaseModel`) – The BaseModel instance.
  * **context** ([`Any`](https://docs.python.org/3/library/typing.html#typing.Any)) – The context.
* **Return type:**
  [`None`](https://docs.python.org/3/builtins/constants.html#None)

#### public_summary()

What may be shown to anyone: the exception class and the stage.

Never the message — it can carry server paths or configuration values
(the production `PermissionError` named the dotenv’s path).

* **Return type:**
  [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`str`](https://docs.python.org/3/builtins/stdtypes.html#str)]

### *class* enlace.BuildConfig(\*, cwd=None, install=None, build=None, env_vars=<factory>, outputs=<factory>)

Bases: `BaseModel`

Declarative build instructions for an app’s compiled frontend.

Mirrors the `[build]` table in `app.toml`. It describes the app, not
its deployment — a Vite/Next/esbuild app has a `build` command whether
or not enlace serves it — so it keeps the “apps don’t know about enlace”
principle intact. enlace (or any deployer) runs these as an explicit step
via `enlace build`; enlace never builds at request time.

`install` / `build` accept either a single string (split with
`shlex`) or a list of argv tokens. `cwd` is resolved relative to the
app directory at discovery time; `None` means “the app directory”.
`env_vars` is a *hint* of which env vars the build honours (e.g.
`VITE_API_BASE`) so deployers know what they may inject — enlace does
not choose values. `outputs` is an optional hint of produced paths.

#### model_config *: [ClassVar](https://docs.python.org/3/library/typing.html#typing.ClassVar)[ConfigDict]* *= {}*

Configuration for the model, should be a dictionary conforming to [`ConfigDict`][pydantic.config.ConfigDict].

### *class* enlace.BuildResult(app, cwd, commands=list(), ran=False, returncode=0)

Bases: [`object`](https://docs.python.org/3/builtins/functions.html#object)

Outcome of building one app.

### *class* enlace.ConventionDiscoverer(conventions=None, `*`, on_import_error='raise')

Bases: [`object`](https://docs.python.org/3/builtins/functions.html#object)

Discovers apps by filesystem conventions.

Walks the apps directory, finds entry points, detects app types,
loads TOML overrides, and returns validated AppConfig objects.

* **Parameters:**
  * **conventions** ([`Optional`](https://docs.python.org/3/library/typing.html#typing.Optional)[[`ConventionsConfig`](_autosummary/enlace.base.html.md#enlace.base.ConventionsConfig)]) – Meta-conventions controlling discovery behavior.
  * **on_import_error** ([`Literal`](https://docs.python.org/3/library/typing.html#typing.Literal)[`'raise'`, `'record'`]) – What to do when an app’s entry module fails to
    import. `"raise"` (default) propagates, as it always has;
    `"record"` stores an `AppImportError` on the app’s config
    and carries on with the remaining apps.

#### discover(apps_dir)

Discover all apps in the given directory.

* **Parameters:**
  **apps_dir** ([`Path`](https://docs.python.org/3/library/pathlib.html#pathlib.Path)) – Path to the directory containing app subdirectories.
* **Return type:**
  [`list`](https://docs.python.org/3/builtins/stdtypes.html#list)[[`AppConfig`](_autosummary/enlace.base.html.md#enlace.base.AppConfig)]
* **Returns:**
  List of AppConfig objects, sorted by name.

#### discover_app_dir(app_dir)

Discover a single directory that IS the app itself.

Unlike discover(), which walks children of a container directory,
this treats app_dir itself as the app directory.

* **Parameters:**
  **app_dir** ([`Path`](https://docs.python.org/3/library/pathlib.html#pathlib.Path)) – Path to the app directory (the directory IS the app).
* **Return type:**
  [`Optional`](https://docs.python.org/3/library/typing.html#typing.Optional)[[`AppConfig`](_autosummary/enlace.base.html.md#enlace.base.AppConfig)]
* **Returns:**
  AppConfig if the directory is a valid app, None otherwise.

### *class* enlace.ConventionsConfig(`*`, entry_points=['server.py', 'app.py', 'main.py'], app_attr='app', frontend_dir='frontend')

Bases: `BaseModel`

Meta-conventions controlling how apps are discovered.

#### model_config *: [ClassVar](https://docs.python.org/3/library/typing.html#typing.ClassVar)[ConfigDict]* *= {}*

Configuration for the model, should be a dictionary conforming to [`ConfigDict`][pydantic.config.ConfigDict].

### *class* enlace.DeployHeadersMiddleware(app, `*`, manifests_by_prefix, platform_manifest=None)

Bases: `_PrefixManifestMiddleware`

Pure-ASGI middleware that adds X-Deploy-\* headers on every response.

The header values come from the manifest matching the longest registered
prefix (route_prefix or frontend mount path) for the request path. If no
per-app prefix matches, the platform manifest fills in. Headers are only
added when the underlying value is present — a stub manifest produces a
short header set (just `X-Deploy-App`), not bogus SHAs. Values are
percent-encoded where they are not plain ASCII (see `header_value()`).

A response that already carries one of these three headers is left as it
is: the identity set is never mixed from two manifests. That lets a second
instance with only a platform manifest sit outside compose-time plugins
and name the platform on the responses a plugin answers itself (an auth
gate’s refusal), while the inner instance names the app only on responses
that reached it.

### *class* enlace.DeployManifest(\*, schema_version=1, app, deployed_at=None, deployer=None, platform=None, app_source=<factory>, platform_source=<factory>, externals=<factory>, enlace_version=None, extra=<factory>)

Bases: `BaseModel`

What was deployed for one app (or the platform itself).

`app_source` and `platform_source` use the same shape so consumers can
treat them uniformly. `externals` is a free-form map keyed by package
name — the manifest format is intentionally permissive about which keys
appear, since which externals matter varies by app.

#### model_config *: [ClassVar](https://docs.python.org/3/library/typing.html#typing.ClassVar)[ConfigDict]* *= {}*

Configuration for the model, should be a dictionary conforming to [`ConfigDict`][pydantic.config.ConfigDict].

### *class* enlace.DeployMetaTagMiddleware(app, `*`, manifests_by_prefix, platform_manifest=None)

Bases: `_PrefixManifestMiddleware`

Pure-ASGI middleware that injects deploy `<meta>` tags into HTML.

For `text/html` responses on app-mounted paths, inserts
`<meta name="x-deploy-sha" ...>` and `<meta name="x-deploy-time" ...>`
into `<head>`. This is what unlocks the browser-cache diagnostic: a
page can compare its embedded SHA against `/_meta` to tell “deploy
didn’t take” from “browser is serving a stale cache”.

Only HTML is touched — JSON, JS, and other assets stream through
untouched (and carry the `X-Deploy-*` headers instead). Because it
rewrites the body it must run **inside** any compression middleware
(e.g. GZip), so it sees and edits uncompressed bytes.

### *class* enlace.DiagnosticReport(app_dir, app_name, issues=list(), has_backend=False, has_frontend=False, backend_framework='', frontend_framework='', entry_point=None)

Bases: [`object`](https://docs.python.org/3/builtins/functions.html#object)

Full diagnostic report for an app directory.

#### format_text()

Human-readable formatted report.

* **Return type:**
  [`str`](https://docs.python.org/3/builtins/stdtypes.html#str)

#### *property* is_enlaceable *: [bool](https://docs.python.org/3/builtins/functions.html#bool)*

True if no CRITICAL issues were found.

### *exception* enlace.EnlaceConfigError

Bases: [`RuntimeError`](https://docs.python.org/3/builtins/exceptions.html#RuntimeError)

Raised when platform configuration is unusable at startup.

Distinct from `ValueError` / `RuntimeError` so callers and tests can
target this specific class.

### *class* enlace.ExternalRef(`*`, sha=None, version=None)

Bases: `BaseModel`

Identity for an externally-installed dependency (e.g. an editable sibling).

#### model_config *: [ClassVar](https://docs.python.org/3/library/typing.html#typing.ClassVar)[ConfigDict]* *= {}*

Configuration for the model, should be a dictionary conforming to [`ConfigDict`][pydantic.config.ConfigDict].

### *class* enlace.Issue(severity, category, summary, file_path=None, line_number=None, detail='', suggestion='', breaks_standalone=False)

Bases: [`object`](https://docs.python.org/3/builtins/functions.html#object)

A single compatibility issue found during diagnosis.

`category` is a `Category` for built-in checks, but plugin diagnosers
(registered via the `enlace.diagnosers` entry-point group) may pass a
plain string category — the report renders both.

### *class* enlace.JsonFileStore(root)

Bases: [`MutableMapping`](https://docs.python.org/3/library/collections.abc.html#collections.abc.MutableMapping)

`key -> dict`, one JSON file per key at `{root}/{key}.json`.

Keys are `/`-separated relative paths of URL-safe segments. Writes are
atomic (temp file + `os.replace`), so a reader never sees half a record.
Stdlib only; swap in any `MutableMapping` (e.g. a `dol` store over S3)
through the `store` argument of `make_analytics()` or
`build_backend`. Two optional extras the maintenance uses when present:
[`exclusive()`](_autosummary/enlace.html.md#enlace.JsonFileStore.exclusive) (a cross-process lock) and [`sweep_temp_files()`](_autosummary/enlace.html.md#enlace.JsonFileStore.sweep_temp_files).

#### exclusive()

Try to take the store-wide maintenance lock; yield whether we got it.

Non-blocking: a worker that loses the race skips this round of
maintenance, it does not wait. `False` where `fcntl` is unavailable.

* **Return type:**
  [`Iterator`](https://docs.python.org/3/library/collections.abc.html#collections.abc.Iterator)[[`bool`](https://docs.python.org/3/builtins/functions.html#bool)]

#### sweep_temp_files(`*`, older_than=3600)

Delete temp files a killed write left behind; return how many.

* **Return type:**
  [`int`](https://docs.python.org/3/builtins/functions.html#int)

### *class* enlace.PackagePageConfig(\*, package, assets='data/ui', assets_route='ui', files=<factory>, shell=None, global_name='', title='', scripts=<factory>, stylesheets=<factory>)

Bases: `BaseModel`

app.toml’s `page_from_package`: the package that ships the app’s page.

A bare string is the package name, every other field at its default.

```pycon
>>> PackagePageConfig.model_validate("songleaf").assets
'data/ui'
>>> PackagePageConfig(package="my_pkg.sub").global_name
'MY_PKG'
```

#### model_config *: [ClassVar](https://docs.python.org/3/library/typing.html#typing.ClassVar)[ConfigDict]* *= {'extra': 'forbid'}*

Configuration for the model, should be a dictionary conforming to [`ConfigDict`][pydantic.config.ConfigDict].

### *class* enlace.PlatformAnalyticsConfig(`*`, store_path=None, retention_days=395, timezone='UTC', flush_interval_seconds=10.0, max_values_per_dimension=500, honor_opt_out_signals=True, exclude_prefixes=('/_', '/auth/'), opt_out_cookie='enlace_analytics_opt_out')

Bases: `BaseModel`

The platform’s `[analytics]` table in `platform.toml`.

Every field has a working default; the table is only needed to change one.
Validated at config load, so `enlace check` catches a bad value before a
boot does.

#### model_config *: [ClassVar](https://docs.python.org/3/library/typing.html#typing.ClassVar)[ConfigDict]* *= {'extra': 'forbid'}*

Configuration for the model, should be a dictionary conforming to [`ConfigDict`][pydantic.config.ConfigDict].

### *class* enlace.PlatformConfig(\*, apps_dir=None, apps_dirs=<factory>, app_dirs=<factory>, shared_assets_dir=None, manifest_dir=None, index_page=True, api_docs=False, landing_app=None, domain='localhost', cors_origins=<factory>, backend_port=8000, app_load_failure='stub', frontend_port=3000, process_port_start=9100, socket_dir=PosixPath('/tmp/enlace'), conventions=<factory>, apps=<factory>, auth=<factory>, stores=<factory>, app_meta=<factory>, analytics=<factory>, trusted_proxies=<factory>, trust_unix_socket=False, max_body_bytes=104857600, foreign_tables=<factory>)

Bases: `BaseModel`

Resolved configuration for the entire platform.

#### *property* all_source_dirs *: [list](https://docs.python.org/3/builtins/stdtypes.html#list)[[Path](https://docs.python.org/3/library/pathlib.html#pathlib.Path)]*

All directories to watch (for reload, etc.).

#### check_conflicts()

Check for name and route conflicts across all apps.

Returns all conflicts found (not just the first), so the user can fix
them all at once.

* **Return type:**
  [`list`](https://docs.python.org/3/builtins/stdtypes.html#list)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str)]

#### *classmethod* from_toml(path=PosixPath('platform.toml'))

Load configuration from a TOML file, falling back to defaults.

Relative `apps_dirs` / `app_dirs` / `shared_assets_dir` entries
in the TOML are resolved against the **TOML file’s own directory**,
not the process working directory. This makes a platform config
host-portable: the same file works wherever the repo is checked out,
as long as sibling app repos keep their relative layout. Absolute
(and `~`-prefixed) paths are left untouched.

Reads environment variables as overrides (applied *after* relative
resolution, so env values are taken verbatim — host-specific by
design):

- ENLACE_APPS_DIRS (pathsep-delimited): container directories
- ENLACE_APP_DIRS (pathsep-delimited): individual app directories
- ENLACE_APPS_DIR (legacy): single container directory

Top-level tables enlace does not read are logged as warnings (and
kept on [`unknown_tables`](_autosummary/enlace.html.md#enlace.PlatformConfig.unknown_tables)) unless `[platform] foreign_tables`
lists them; they are never an error, since a platform.toml may carry
tables for other tools.

* **Parameters:**
  **path** ([`Union`](https://docs.python.org/3/library/typing.html#typing.Union)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`Path`](https://docs.python.org/3/library/pathlib.html#pathlib.Path)]) – Path to platform.toml (a `str` or `Path`). If the file
  doesn’t exist, returns a PlatformConfig with all default values.
* **Return type:**
  [`PlatformConfig`](_autosummary/enlace.base.html.md#enlace.base.PlatformConfig)

#### model_config *: [ClassVar](https://docs.python.org/3/library/typing.html#typing.ClassVar)[ConfigDict]* *= {}*

Configuration for the model, should be a dictionary conforming to [`ConfigDict`][pydantic.config.ConfigDict].

#### model_post_init(context, `/`)

This function is meant to behave like a BaseModel method to initialize private attributes.

It takes context as an argument since that’s what pydantic-core passes when calling it.

* **Parameters:**
  * **self** (`BaseModel`) – The BaseModel instance.
  * **context** ([`Any`](https://docs.python.org/3/library/typing.html#typing.Any)) – The context.
* **Return type:**
  [`None`](https://docs.python.org/3/builtins/constants.html#None)

#### *property* unknown_tables *: [list](https://docs.python.org/3/builtins/stdtypes.html#list)[[str](https://docs.python.org/3/builtins/stdtypes.html#str)]*

Unclaimed top-level tables in the loaded platform.toml, as messages.

### *class* enlace.SourceRef(`*`, sha=None, ref=None, dirty=None, local_path=None, committed_at=None)

Bases: `BaseModel`

Git identity for a single source tree (app or platform).

#### model_config *: [ClassVar](https://docs.python.org/3/library/typing.html#typing.ClassVar)[ConfigDict]* *= {}*

Configuration for the model, should be a dictionary conforming to [`ConfigDict`][pydantic.config.ConfigDict].

### enlace.analytics_report(app='', `*`, days=30, config=None, store=None)

Per-app report for the last `days` days: daily series + totals.

With no `app`, reports every app that has data. `config` defaults to
`platform.toml` in the current directory (only its `[analytics]` table
is used; no app is imported).

* **Return type:**
  [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)

### enlace.build_backend(config, `*`, plugins=(), analytics_store=None)

Compose all app backends into a single ASGI application.

For each discovered app:

- mode=asgi, asgi_app: mount the ASGI object at the route prefix
- mode=asgi, functions: build an APIRouter with POST routes and include it
- mode=process/external: mount a reverse proxy at the route prefix
- mode=static: mount StaticFiles at the route prefix
- frontend_only (mode=asgi): skip (no backend to mount)

An asgi app that cannot be imported or loaded does not take the platform
down: a 500 stub is mounted in its place and the failure is reported in
the logs, `/_meta`, `/_apps` and `enlace doctor` (loud and local —
see [`enlace.degraded`](_autosummary/enlace.degraded.html.md#module-enlace.degraded)). `config.app_load_failure = "raise"`, or
`fail_hard = true` in an app’s app.toml, refuses to boot instead.
Platform configuration errors always refuse to boot.

* **Parameters:**
  * **config** ([`PlatformConfig`](_autosummary/enlace.base.html.md#enlace.base.PlatformConfig)) – Platform configuration with apps already discovered.
  * **plugins** ([`Sequence`](https://docs.python.org/3/library/typing.html#typing.Sequence)[[`Callable`](https://docs.python.org/3/library/typing.html#typing.Callable)[[`FastAPI`, [`PlatformConfig`](_autosummary/enlace.base.html.md#enlace.base.PlatformConfig)], [`None`](https://docs.python.org/3/builtins/constants.html#None)]]) – Compose-time plugins, e.g. `enlace_auth.plugin`.
  * **analytics_store** ([`Optional`](https://docs.python.org/3/library/typing.html#typing.Optional)[[`MutableMapping`](https://docs.python.org/3/library/typing.html#typing.MutableMapping)]) – Where page-view analytics go, for apps that opted in
    (any `MutableMapping[str, dict]`, e.g. a `dol` store). Default:
    JSON files under `[analytics].store_path`. See enlace.analytics.
* **Return type:**
  `FastAPI`
* **Returns:**
  A FastAPI application with all sub-apps mounted.

### enlace.create_app()

App factory for Uvicorn’s –factory flag.

Loads platform config, discovers apps, checks conflicts,
and builds the composed backend.

Discovery *records* an app whose entry module fails to import rather than
raising, so `build_backend` can mount a 500 stub for that app alone
(see [`enlace.degraded`](_autosummary/enlace.degraded.html.md#module-enlace.degraded)). Platform configuration errors, including a
broken `ENLACE_PLUGINS` entry, still raise here.

Plugins are loaded from the `ENLACE_PLUGINS` env var: a comma-separated
list of `module:attribute` pairs, e.g.:

```default
ENLACE_PLUGINS=enlace_auth:plugin
```

Each resolved object must be a callable
`(parent: FastAPI, config: PlatformConfig) -> None`.

* **Return type:**
  `FastAPI`

### enlace.daily_counts(store, app, `*`, days=30, today=None, timezone='UTC', index=None)

One merged record per day for the last `days` days, oldest first.

Days with no data are included, with zero counts, so the series has no
gaps. Each item is `{"date": ..., "pageviews": ..., "bot_hits": ...,
"paths": {...}, "referrers": {...}, "languages": {...}, "devices": {...}}`.
Pass `index` (from one scan) when reading several apps.

* **Return type:**
  [`list`](https://docs.python.org/3/builtins/stdtypes.html#list)[[`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)]

### enlace.diagnose_app(app_dir, `*`, app_name='')

Diagnose an app directory for enlace compatibility.

Scans for hardcoded URLs, CORS middleware, SSR requirements, missing
entry points, and other patterns that prevent or complicate mounting
under the enlace platform. Plugin diagnosers registered via the
`enlace.diagnosers` entry-point group run after the built-in checks.

* **Parameters:**
  * **app_dir** – Path to the app directory to diagnose.
  * **app_name** ([`str`](https://docs.python.org/3/builtins/stdtypes.html#str)) – Override app name (defaults to directory name).
* **Return type:**
  [`DiagnosticReport`](_autosummary/enlace.diagnose.html.md#enlace.diagnose.DiagnosticReport)
* **Returns:**
  DiagnosticReport with all findings.

### enlace.discover_apps(config=None, `*`, on_import_error='raise')

High-level discovery: load config, discover apps, check conflicts.

Iterates over all configured source directories:

- `config.apps_dirs`: container directories (walk children)
- `config.app_dirs`: individual app directories (discover directly)

* **Parameters:**
  * **config** ([`Optional`](https://docs.python.org/3/library/typing.html#typing.Optional)[[`PlatformConfig`](_autosummary/enlace.base.html.md#enlace.base.PlatformConfig)]) – Platform configuration. If None, loads from platform.toml.
  * **on_import_error** ([`Literal`](https://docs.python.org/3/library/typing.html#typing.Literal)[`'raise'`, `'record'`]) – What to do when an `asgi`-mode app’s entry module
    fails to import. `"raise"` (default) propagates, exactly as
    before this argument existed — what `serve` and `build_backend`
    want, because a gateway must not boot pretending an app is fine.
    `"record"` records the failure on that app’s `AppConfig`
    (`import_error`) and keeps discovering, so a diagnostic caller
    can *report* the broken app alongside the healthy ones instead of
    dying on it.
* **Return type:**
  [`PlatformConfig`](_autosummary/enlace.base.html.md#enlace.base.PlatformConfig)
* **Returns:**
  PlatformConfig with apps populated.
* **Raises:**
  [**RuntimeError**](https://docs.python.org/3/builtins/exceptions.html#RuntimeError) – If name or route conflicts are detected.

### enlace.load_manifest(app_name, manifest_dir, `*`, enlace_version=None)

Load the deploy manifest for one app, or return a minimal stub.

The stub has just `app` (the name we were asked about) and
`enlace_version` filled in. That keeps the diagnostic plumbing working
even before any deploy tool starts writing manifests.

A manifest file that exists but can’t be used – unreadable, corrupt JSON,
not a JSON object, or valid JSON the schema rejects (e.g. an unknown
`deployer`) – also yields the stub, so it can neither stop the backend
from starting nor turn `/_meta` into a 500. It is logged, and the stub
carries `extra[MANIFEST_ERROR_KEY]` saying why.

* **Return type:**
  [`DeployManifest`](_autosummary/enlace.manifest.html.md#enlace.manifest.DeployManifest)

### enlace.load_platform_manifest(manifest_dir, `*`, enlace_version=None)

Load the platform-level deploy manifest (or a minimal stub).

* **Return type:**
  [`DeployManifest`](_autosummary/enlace.manifest.html.md#enlace.manifest.DeployManifest)

### enlace.page_shell(`*`, api, base='', title='', global_name='APP', scripts=('app.js',), stylesheets=('style.css',), assets_route='ui')

The generic shell: `window.<global_name> = {api, base, title}`, then assets.

`api` is where the app’s API is mounted (its files are under
`{api}/{assets_route}/`), `base` where the page lives.

```pycon
>>> shell = page_shell(api="/api/demo", base="/demo", title="Demo")
>>> '<script src="/api/demo/ui/app.js"></script>' in shell
True
>>> 'window.APP = {"api": "/api/demo", "base": "/demo", "title": "Demo"}' in shell
True
```

* **Return type:**
  [`str`](https://docs.python.org/3/builtins/stdtypes.html#str)

### enlace.run_build(app, `*`, extra_env=None, dry_run=False, check=True)

Run an app’s `install` (if any) then `build` commands.

* **Parameters:**
  * **app** ([`AppConfig`](_autosummary/enlace.base.html.md#enlace.base.AppConfig)) – The app whose `[build]` section to run.
  * **extra_env** ([`Optional`](https://docs.python.org/3/library/typing.html#typing.Optional)[[`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`str`](https://docs.python.org/3/builtins/stdtypes.html#str)]]) – Values to overlay on the inherited environment (e.g. the
    deployer’s `VITE_API_BASE=/api/{name}`). enlace itself does not
    choose values; callers do.
  * **dry_run** ([`bool`](https://docs.python.org/3/builtins/functions.html#bool)) – Resolve and record the commands without executing them.
  * **check** ([`bool`](https://docs.python.org/3/builtins/functions.html#bool)) – Raise `subprocess.CalledProcessError` on nonzero exit.
* **Return type:**
  [`BuildResult`](_autosummary/enlace.build.html.md#enlace.build.BuildResult)
* **Returns:**
  A [`BuildResult`](_autosummary/enlace.html.md#enlace.BuildResult) describing what was (or would be) run.

### enlace.serve(`*`, mode='dev', apps_dir='', apps_dirs='', app_dirs='', port=0, host='', config='platform.toml')

Start the enlace backend server.

Reads platform.toml as the source of truth for directories and ports.
CLI arguments override TOML values when provided.

* **Parameters:**
  * **mode** ([`str`](https://docs.python.org/3/builtins/stdtypes.html#str)) – ‘dev’ for development (hot reload) or ‘prod’ for production.
  * **apps_dir** ([`str`](https://docs.python.org/3/builtins/stdtypes.html#str)) – Path to the apps directory (backward compat, overrides TOML).
  * **apps_dirs** ([`str`](https://docs.python.org/3/builtins/stdtypes.html#str)) – Comma-separated container directories (overrides TOML).
  * **app_dirs** ([`str`](https://docs.python.org/3/builtins/stdtypes.html#str)) – Comma-separated individual app directories (overrides TOML).
  * **port** ([`int`](https://docs.python.org/3/builtins/functions.html#int)) – Port to listen on (0 = use TOML value or default 8000).
  * **host** ([`str`](https://docs.python.org/3/builtins/stdtypes.html#str)) – Host to bind to (empty = use default 127.0.0.1).
  * **config** ([`str`](https://docs.python.org/3/builtins/stdtypes.html#str)) – Path to platform.toml.

### enlace.skills_dir()

Return the path to this package’s bundled skills directory.

* **Return type:**
  [`Path`](https://docs.python.org/3/library/pathlib.html#pathlib.Path)

### enlace.user_slug(identity)

An injective, filesystem-safe directory name for *identity*: sha256 hex.

```pycon
>>> user_slug("a@x.com")
'478abec7430569163161dfea8513b8ce89d05f559456a26e945c66e1fe55a29d'
```

* **Return type:**
  [`str`](https://docs.python.org/3/builtins/stdtypes.html#str)

### enlace.user_slug_from_state(state)

[`user_slug()`](_autosummary/enlace.html.md#enlace.user_slug) of the person in *state*, or `None` (anonymous, shared).

```pycon
>>> user_slug_from_state({"user_email": "a@x.com"}) == user_slug("a@x.com")
True
>>> user_slug_from_state({"user_email": None}) is None
True
```

* **Return type:**
  [`Optional`](https://docs.python.org/3/library/typing.html#typing.Optional)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str)]

### enlace.validate_build(app)

Return human-readable problems with an app’s `[build]` config.

Pure validation — never runs commands. Checks that the section, if
present, has a `build` command and that its working directory exists.

* **Return type:**
  [`list`](https://docs.python.org/3/builtins/stdtypes.html#list)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str)]

### Modules

| [`access`](_autosummary/enlace.access.html.md#module-enlace.access)                     | Who may reach an app: the one predicate the gate and the launcher both call.         |
|--------------------------------------------------------------------------------------------------|--------------------------------------------------------------------------------------|
| [`analytics`](_autosummary/enlace.analytics.html.md#module-enlace.analytics)               | Privacy-first page-view analytics, turned on per app.                                |
| [`app_icons`](_autosummary/enlace.app_icons.html.md#module-enlace.app_icons)               | One icon per app, served in every form a browser or phone asks for.                  |
| [`app_identity`](_autosummary/enlace.app_identity.html.md#module-enlace.app_identity)         | The app identity checklist: what every public-facing app's page must carry.          |
| [`appmeta`](_autosummary/enlace.appmeta.html.md#module-enlace.appmeta)                   | App metadata: harvest, resolve, and render titles / descriptions / keywords / icons. |
| [`base`](_autosummary/enlace.base.html.md#module-enlace.base)                         | Core data structures for enlace platform configuration.                              |
| [`body_limit`](_autosummary/enlace.body_limit.html.md#module-enlace.body_limit)             | A cap on request bodies, so no POST can make the gateway hold an arbitrary amount.   |
| [`build`](_autosummary/enlace.build.html.md#module-enlace.build)                       | Run and validate declarative app builds from `app.toml` `[build]`.                   |
| [`compose`](_autosummary/enlace.compose.html.md#module-enlace.compose)                   | ASGI app composition for enlace.                                                     |
| [`data_mounts`](_autosummary/enlace.data_mounts.html.md#module-enlace.data_mounts)           | Read-only data directories served under an app's route (app.toml `[data_mounts]`).   |
| [`data_serve`](_autosummary/enlace.data_serve.html.md#module-enlace.data_serve)             | Serve a subfolder of an app's data root read-only (app.toml `[data]`).               |
| [`degraded`](_autosummary/enlace.degraded.html.md#module-enlace.degraded)                 | Loud-and-local app-load failures: a 500 stub for the one app that broke.             |
| [`diagnose`](_autosummary/enlace.diagnose.html.md#module-enlace.diagnose)                 | Diagnose app compatibility with enlace.                                              |
| [`discover`](_autosummary/enlace.discover.html.md#module-enlace.discover)                 | Convention-based app discovery for enlace.                                           |
| [`doctor`](_autosummary/enlace.doctor.html.md#module-enlace.doctor)                     | Post-deploy smoke checks for a running enlace gateway.                               |
| [`frontend`](_autosummary/enlace.frontend.html.md#module-enlace.frontend)                 | SPA-aware static file serving for enlace.                                            |
| [`gzip_selective`](_autosummary/enlace.gzip_selective.html.md#module-enlace.gzip_selective)     | Compression that knows what it must not compress.                                    |
| [`html_rewrite`](_autosummary/enlace.html_rewrite.html.md#module-enlace.html_rewrite)         | Rewrite HTML response bodies from pure-ASGI middleware.                              |
| [`identity`](_autosummary/enlace.identity.html.md#module-enlace.identity)                 | Turn the request's identity into a per-user directory name that never collides.      |
| [`manifest`](_autosummary/enlace.manifest.html.md#module-enlace.manifest)                 | Deploy manifest: build-identity for diagnosing "what is actually deployed".          |
| [`package_page`](_autosummary/enlace.package_page.html.md#module-enlace.package_page)         | Serve an app's page from its Python package: the shell and its `/ui/` assets.        |
| [`proxy`](_autosummary/enlace.proxy.html.md#module-enlace.proxy)                       | Lightweight ASGI reverse proxy for process and external backends.                    |
| [`ratelimit`](_autosummary/enlace.ratelimit.html.md#module-enlace.ratelimit)               | Opt-in, per-app, per-client rate limits for mounted apps.                            |
| [`response_headers`](_autosummary/enlace.response_headers.html.md#module-enlace.response_headers) | Per-app response headers declared in `app.toml`; cross-origin isolation in a line.   |
| [`strategies`](_autosummary/enlace.strategies.html.md#module-enlace.strategies)             | Backend-strategy registry and built-in strategies for enlace.                        |
| [`supervise`](_autosummary/enlace.supervise.html.md#module-enlace.supervise)               | Dev-mode process supervisor for enlace.                                              |
| [`util`](_autosummary/enlace.util.html.md#module-enlace.util)                         | Internal helpers for enlace.                                                         |


# _autosummary/enlace.access.html.md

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
root app’s state, [`GRANTS_STATE_ATTR`](_autosummary/enlace.access.html.md#enlace.access.GRANTS_STATE_ATTR): a callable `app_id -> iterable of
emails` of currently active grants, installed by the auth plugin (the same
callable its gate consults). Absent it, only the static `allowed_users` count.

Seeing an app is not opening it: a `protected:shared` app is listed to everyone
but opened only with its password. What the launcher tells about an app beyond
its existence (its deploy time) goes only to a caller who can open it
([`can_open_app()`](_autosummary/enlace.access.html.md#enlace.access.can_open_app)). Whether a request holds an app’s shared pass is again the
auth plugin’s to say, through [`SHARED_PASS_STATE_ATTR`](_autosummary/enlace.access.html.md#enlace.access.SHARED_PASS_STATE_ATTR); absent it, nobody
does (deny by default).

### Module Attributes

| [`GRANTS_STATE_ATTR`](_autosummary/enlace.access.html.md#enlace.access.GRANTS_STATE_ATTR)      | The root app's `state` attribute an auth plugin sets to its grants resolver.                                                                                                                                  |
|-------------------------------------------------------------------------|---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| [`SHARED_PASS_STATE_ATTR`](_autosummary/enlace.access.html.md#enlace.access.SHARED_PASS_STATE_ATTR) | The root app's `state` attribute an auth plugin sets to its shared-pass checker: `(app_id, cookies) -> bool`, whether these request cookies open that `protected:shared` app (the same check its gate makes). |

### Functions

| [`can_open_app`](_autosummary/enlace.access.html.md#enlace.access.can_open_app)(access, user_id, user_email, \*)   | Whether the caller can open an app of this access level, not only see it.   |
|--------------------------------------------------------------------------------------------------|-----------------------------------------------------------------------------|
| [`can_see_app`](_autosummary/enlace.access.html.md#enlace.access.can_see_app)(access, user_id, user_email, \*)    | Whether the `/_apps` launcher shows an app of this access level.            |
| [`granted_users`](_autosummary/enlace.access.html.md#enlace.access.granted_users)(resolver, app_id)                 | The lowercased emails holding an active runtime grant for `app_id`.         |
| [`holds_shared_pass`](_autosummary/enlace.access.html.md#enlace.access.holds_shared_pass)(checker, app_id, cookies)     | Whether *cookies* open the `protected:shared` app *app_id*.                 |
| [`is_user_allowed`](_autosummary/enlace.access.html.md#enlace.access.is_user_allowed)(user_id, user_email, \*[, ...]) | Whether an authenticated user passes a `protected:user` app's allowlist.    |

### enlace.access.GRANTS_STATE_ATTR *= 'dynamic_allowed_users'*

The root app’s `state` attribute an auth plugin sets to its grants resolver.

### enlace.access.SHARED_PASS_STATE_ATTR *= 'shared_pass_checker'*

The root app’s `state` attribute an auth plugin sets to its shared-pass
checker: `(app_id, cookies) -> bool`, whether these request cookies open
that `protected:shared` app (the same check its gate makes).

### enlace.access.can_open_app(access, user_id, user_email, `*`, allowed_users=(), granted=(), shared_pass=False)

Whether the caller can open an app of this access level, not only see it.

Same as [`can_see_app()`](_autosummary/enlace.access.html.md#enlace.access.can_see_app) except for `protected:shared`, which is listed to
everyone but opened only with its password (*shared_pass*, from
[`holds_shared_pass()`](_autosummary/enlace.access.html.md#enlace.access.holds_shared_pass)). The launcher gives an app’s deploy time only to a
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
- `protected:user` → exactly when [`is_user_allowed()`](_autosummary/enlace.access.html.md#enlace.access.is_user_allowed) — the gate’s own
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


# _autosummary/enlace.analytics.html.md

# enlace.analytics

Privacy-first page-view analytics, turned on per app.

An app opts in from its own `app.toml`:

```default
[analytics]
mode = "privacy"
```

Without that table the app records nothing. With it, the enlace server that
already serves the app counts its page views \*\*on the server, from its own
request handling\*\*: no JavaScript, no beacon, no third-party request, and
nothing written to the visitor’s device. The page a visitor receives is
byte-for-byte what it would be without analytics.

What is kept: daily aggregates per app, one counter set per dimension:

- `pageviews`: total HTML page views;
- `paths`: views per page path, relative to the app, with query string and
  fragment dropped, and segments that look like an email, a UUID or a token
  replaced by `:id` (best effort — see [`normalize_path()`](_autosummary/enlace.analytics.html.md#enlace.analytics.normalize_path));
- `referrers`: the referring *host name* only, or `(direct)` /
  `(internal)` / `(ip)`;
- `languages`: the primary subtag of `Accept-Language` (`fr`, `en`);
- `devices`: `mobile` / `tablet` / `desktop`;
- `bot_hits`: page requests from crawlers and vulnerability scanners,
  counted apart and nowhere else.

Dimensions are stored as separate marginal counts and are **never crossed**
(no “path × language × device” table), so a rare combination cannot single
out one visitor on a low-traffic page. No IP address is read, and no
identifier of any kind is stored. Unique visitors are deliberately not
counted: see `misc/docs/privacy_analytics.md` for why, and for how this
design maps onto the CNIL’s audience-measurement exemption.

Visitors can object: `DNT: 1` and `Sec-GPC: 1` are honoured, and
`/_analytics/opt-out` is a page a privacy notice can link to. It sets a
single first-party opt-out cookie when (and only when) the visitor asks.

Storage is any `MutableMapping[str, dict]` (the `store` seam — a `dol`
store drops in unchanged); the default is [`JsonFileStore`](_autosummary/enlace.analytics.html.md#enlace.analytics.JsonFileStore) under
`~/.local/share/enlace/analytics`. Each worker process writes only its own
records (`{app}/{day}/{writer}`), so workers never race on a record, and
readers sum the writers. Writes happen off the event loop, in a background
task started with the server; so does the daily maintenance, which purges
records past `retention_days` (whether or not anything was viewed that day)
and compacts each finished day’s writer records into one.

### Module Attributes

| [`MAX_RETENTION_DAYS`](_autosummary/enlace.analytics.html.md#enlace.analytics.MAX_RETENTION_DAYS)     | The CNIL's ceiling for keeping audience-measurement data is 25 months; 750 days stays under it for any 25 consecutive months.   |
|-------------------------------------------------------------------------|---------------------------------------------------------------------------------------------------------------------------------|
| [`ANALYTICS_ROUTE_PREFIX`](_autosummary/enlace.analytics.html.md#enlace.analytics.ANALYTICS_ROUTE_PREFIX) | Where the platform's analytics routes live (the opt-out page).                                                                  |
| [`MERGED`](_autosummary/enlace.analytics.html.md#enlace.analytics.MERGED)                 | The writer id of a finished day's compacted record.                                                                             |

### Functions

| [`analytics_report`](_autosummary/enlace.analytics.html.md#enlace.analytics.analytics_report)([app, days, config, store])       | Per-app report for the last `days` days: daily series + totals.                                                     |
|-----------------------------------------------------------------------------------------------------|---------------------------------------------------------------------------------------------------------------------|
| [`apps_with_data`](_autosummary/enlace.analytics.html.md#enlace.analytics.apps_with_data)(store)                              | Names of the apps that have any analytics records.                                                                  |
| [`daily_counts`](_autosummary/enlace.analytics.html.md#enlace.analytics.daily_counts)(store, app, \*[, days, today, ...])   | One merged record per day for the last `days` days, oldest first.                                                   |
| [`default_analytics_store`](_autosummary/enlace.analytics.html.md#enlace.analytics.default_analytics_store)([config])                  | The default store a platform config points at.                                                                      |
| [`default_store_path`](_autosummary/enlace.analytics.html.md#enlace.analytics.default_store_path)()                               | `$XDG_DATA_HOME/enlace/analytics`, else `~/.local/share/enlace/analytics`.                                          |
| [`device_class`](_autosummary/enlace.analytics.html.md#enlace.analytics.device_class)(user_agent, \*[, client_hint_mobile]) | `bot`, `tablet`, `mobile` or `desktop`, from the User-Agent alone.                                                  |
| [`has_opted_out`](_autosummary/enlace.analytics.html.md#enlace.analytics.has_opted_out)(headers, \*, cookie_name)            | `DNT: 1`, `Sec-GPC: 1`, or the platform's opt-out cookie.                                                           |
| [`is_page_request`](_autosummary/enlace.analytics.html.md#enlace.analytics.is_page_request)(method, headers)                   | Whether a request is a browser loading a page (not an asset, API or prefetch).                                      |
| [`is_page_response`](_autosummary/enlace.analytics.html.md#enlace.analytics.is_page_response)(status, headers)                  | Whether a response delivered a page: a 200 HTML body, or a 304 revalidation.                                        |
| [`looks_like_probe`](_autosummary/enlace.analytics.html.md#enlace.analytics.looks_like_probe)(path)                             | A scanner's request, not a page: a dot-segment or a non-HTML file name.                                             |
| [`make_analytics`](_autosummary/enlace.analytics.html.md#enlace.analytics.make_analytics)(config, \*[, store])                | The platform's analytics, or `None` when there is nothing to do.                                                    |
| [`normalize_path`](_autosummary/enlace.analytics.html.md#enlace.analytics.normalize_path)(path)                               | A page path fit to store and to print.                                                                              |
| [`primary_language`](_autosummary/enlace.analytics.html.md#enlace.analytics.primary_language)(accept_language)                  | Primary subtag of the first `Accept-Language` entry (`fr-FR` → `fr`).                                               |
| [`referrer_domain`](_autosummary/enlace.analytics.html.md#enlace.analytics.referrer_domain)(referer, \*, host)                 | The referring host name only.                                                                                       |
| [`summarize`](_autosummary/enlace.analytics.html.md#enlace.analytics.summarize)(daily)                                   | Totals over a [`daily_counts()`](_autosummary/enlace.analytics.html.md#enlace.analytics.daily_counts) series: pageviews and each dimension. |

### Classes

| [`Analytics`](_autosummary/enlace.analytics.html.md#enlace.analytics.Analytics)(config, counter, \*[, collecting])      | The analytics feature for one platform: counter, attribution, routes.   |
|----------------------------------------------------------------------------------------------------|-------------------------------------------------------------------------|
| [`AppAnalyticsConfig`](_autosummary/enlace.analytics.html.md#enlace.analytics.AppAnalyticsConfig)(\*[, mode])                    | An app's `[analytics]` table in `app.toml`.                             |
| [`JsonFileStore`](_autosummary/enlace.analytics.html.md#enlace.analytics.JsonFileStore)(root)                               | `key -> dict`, one JSON file per key at `{root}/{key}.json`.            |
| [`PageAttribution`](_autosummary/enlace.analytics.html.md#enlace.analytics.PageAttribution)(apps, \*[, landing_app, ...])     | Maps a request path to `(app, app-relative path)`, or `None`.           |
| [`PageViewCounter`](_autosummary/enlace.analytics.html.md#enlace.analytics.PageViewCounter)(store, \*[, retention_days, ...]) | Buffers one worker's daily aggregates and maintains the `store`.        |
| [`PageViewMiddleware`](_autosummary/enlace.analytics.html.md#enlace.analytics.PageViewMiddleware)(app, \*, counter, attribute)   | Pure-ASGI middleware counting page views of the apps that opted in.     |
| [`PlatformAnalyticsConfig`](_autosummary/enlace.analytics.html.md#enlace.analytics.PlatformAnalyticsConfig)(\*[, store_path, ...])    | The platform's `[analytics]` table in `platform.toml`.                  |

### enlace.analytics.ANALYTICS_ROUTE_PREFIX *= '/_analytics'*

Where the platform’s analytics routes live (the opt-out page).

### *class* enlace.analytics.Analytics(config, counter, `*`, collecting=True)

Bases: [`object`](https://docs.python.org/3/builtins/functions.html#object)

The analytics feature for one platform: counter, attribution, routes.

`collecting` is False when no app opted in but old data exists: then only
the daily maintenance runs, so retention keeps being enforced after every
app has turned analytics off.

#### add_middleware(parent)

Install the counting (and lifespan-owning) middleware.

* **Return type:**
  [`None`](https://docs.python.org/3/builtins/constants.html#None)

#### add_routes(parent)

Register the opt-out page. Call before any catch-all `/` mount.

* **Return type:**
  [`None`](https://docs.python.org/3/builtins/constants.html#None)

### *class* enlace.analytics.AppAnalyticsConfig(`*`, mode='none')

Bases: `BaseModel`

An app’s `[analytics]` table in `app.toml`. Absent means `none`.

Strict (unknown keys and modes are errors), so a typo fails at discovery
instead of silently collecting nothing — or something else.

#### *property* enabled *: [bool](https://docs.python.org/3/builtins/functions.html#bool)*

Whether this app’s page views are counted.

#### model_config *: [ClassVar](https://docs.python.org/3/library/typing.html#typing.ClassVar)[ConfigDict]* *= {'extra': 'forbid'}*

Configuration for the model, should be a dictionary conforming to [`ConfigDict`][pydantic.config.ConfigDict].

### *class* enlace.analytics.JsonFileStore(root)

Bases: [`MutableMapping`](https://docs.python.org/3/library/collections.abc.html#collections.abc.MutableMapping)

`key -> dict`, one JSON file per key at `{root}/{key}.json`.

Keys are `/`-separated relative paths of URL-safe segments. Writes are
atomic (temp file + `os.replace`), so a reader never sees half a record.
Stdlib only; swap in any `MutableMapping` (e.g. a `dol` store over S3)
through the `store` argument of [`make_analytics()`](_autosummary/enlace.analytics.html.md#enlace.analytics.make_analytics) or
`build_backend`. Two optional extras the maintenance uses when present:
[`exclusive()`](_autosummary/enlace.analytics.html.md#enlace.analytics.JsonFileStore.exclusive) (a cross-process lock) and [`sweep_temp_files()`](_autosummary/enlace.analytics.html.md#enlace.analytics.JsonFileStore.sweep_temp_files).

#### exclusive()

Try to take the store-wide maintenance lock; yield whether we got it.

Non-blocking: a worker that loses the race skips this round of
maintenance, it does not wait. `False` where `fcntl` is unavailable.

* **Return type:**
  [`Iterator`](https://docs.python.org/3/library/collections.abc.html#collections.abc.Iterator)[[`bool`](https://docs.python.org/3/builtins/functions.html#bool)]

#### sweep_temp_files(`*`, older_than=3600)

Delete temp files a killed write left behind; return how many.

* **Return type:**
  [`int`](https://docs.python.org/3/builtins/functions.html#int)

### enlace.analytics.MAX_RETENTION_DAYS *= 750*

The CNIL’s ceiling for keeping audience-measurement data is 25 months;
750 days stays under it for any 25 consecutive months.

### enlace.analytics.MERGED *= 'merged'*

The writer id of a finished day’s compacted record.

### *class* enlace.analytics.PageAttribution(apps, `*`, landing_app=None, exclude_prefixes=())

Bases: [`object`](https://docs.python.org/3/builtins/functions.html#object)

Maps a request path to `(app, app-relative path)`, or `None`.

Platform paths (`exclude_prefixes`) never count. Otherwise the longest
matching app mount (`/{name}/` or its route prefix) wins, whether or not
that app opted in — a page of an app that did not must never fall through
to one that did. Anything else goes to the landing app, if it opted in.

### *class* enlace.analytics.PageViewCounter(store, \*, retention_days=395, timezone='UTC', flush_interval_seconds=10.0, max_values_per_dimension=500, writer=None, clock=<built-in function time>)

Bases: [`object`](https://docs.python.org/3/builtins/functions.html#object)

Buffers one worker’s daily aggregates and maintains the `store`.

Each worker writes only under its own `writer` id (derived from its
process id at first use, so workers forked from one preloaded app still
differ), overwriting its own cumulative record for the day: no worker ever
read-modify-writes a record another is writing.

Two schedules. [`tick()`](_autosummary/enlace.analytics.html.md#enlace.analytics.PageViewCounter.tick) — run by the server’s background task, in a
thread — flushes every `flush_interval_seconds` and runs [`maintain()`](_autosummary/enlace.analytics.html.md#enlace.analytics.PageViewCounter.maintain)
once per day. Without that task (`background=False`: a bare ASGI host, a
test client outside `with`), [`record_view()`](_autosummary/enlace.analytics.html.md#enlace.analytics.PageViewCounter.record_view) flushes inline instead.

#### compact(`*`, before)

Fold each day’s writer records (days before `before`) into one.

Every worker restart starts a new writer record, so a finished day can
hold dozens of small files; this leaves one per app per day. Crash-safe:
the merged record lists its `sources`, so a source that survived an
interrupted run is deleted without being counted twice. Call only under
the store’s exclusive lock. Returns how many records were folded.

* **Return type:**
  [`int`](https://docs.python.org/3/builtins/functions.html#int)

#### flush()

Write every changed record, and forget days that are over.

* **Return type:**
  [`None`](https://docs.python.org/3/builtins/constants.html#None)

#### maintain(`*`, today=None)

Purge expired records; compact finished days; sweep stale temp files.

Purging is idempotent, so every worker may do it. Compaction is not, so
it runs only under the store’s `exclusive()` lock, and only on days at
least two days old, which no writer touches any more.

* **Return type:**
  [`None`](https://docs.python.org/3/builtins/constants.html#None)

#### maybe_flush()

Flush if the flush interval has elapsed since the last one.

* **Return type:**
  [`None`](https://docs.python.org/3/builtins/constants.html#None)

#### purge_expired(`*`, today=None)

Delete records older than the retention window; return how many.

The window is `retention_days` days, today included.

* **Return type:**
  [`int`](https://docs.python.org/3/builtins/functions.html#int)

#### record_bot_hit(app)

Count a request from a crawler or scanner, and nothing else about it.

* **Return type:**
  [`None`](https://docs.python.org/3/builtins/constants.html#None)

#### record_view(app, `*`, path, referrer, language, device)

Count one page view of `app` (a `bot` device counts as a bot hit).

* **Return type:**
  [`None`](https://docs.python.org/3/builtins/constants.html#None)

#### *async* run_background()

The server-lifetime loop: [`tick()`](_autosummary/enlace.analytics.html.md#enlace.analytics.PageViewCounter.tick) in a thread, forever.

* **Return type:**
  [`None`](https://docs.python.org/3/builtins/constants.html#None)

#### tick()

One background round: flush when due, maintain once per day.

* **Return type:**
  [`None`](https://docs.python.org/3/builtins/constants.html#None)

#### today()

The current day, ISO format, in the configured timezone.

* **Return type:**
  [`str`](https://docs.python.org/3/builtins/stdtypes.html#str)

#### *property* writer *: [str](https://docs.python.org/3/builtins/stdtypes.html#str)*

fixed if given, else `{pid}-{random}`.

* **Type:**
  This process’s writer id

### *class* enlace.analytics.PageViewMiddleware(app, `*`, counter, attribute, settings=None)

Bases: [`object`](https://docs.python.org/3/builtins/functions.html#object)

Pure-ASGI middleware counting page views of the apps that opted in.

It only observes: the request and response pass through unchanged, and
nothing is added to the page. It also owns the counter’s lifetime: the
background flush/maintenance task starts with the server’s lifespan and
the last flush happens at shutdown.

### *class* enlace.analytics.PlatformAnalyticsConfig(`*`, store_path=None, retention_days=395, timezone='UTC', flush_interval_seconds=10.0, max_values_per_dimension=500, honor_opt_out_signals=True, exclude_prefixes=('/_', '/auth/'), opt_out_cookie='enlace_analytics_opt_out')

Bases: `BaseModel`

The platform’s `[analytics]` table in `platform.toml`.

Every field has a working default; the table is only needed to change one.
Validated at config load, so `enlace check` catches a bad value before a
boot does.

#### model_config *: [ClassVar](https://docs.python.org/3/library/typing.html#typing.ClassVar)[ConfigDict]* *= {'extra': 'forbid'}*

Configuration for the model, should be a dictionary conforming to [`ConfigDict`][pydantic.config.ConfigDict].

### enlace.analytics.analytics_report(app='', `*`, days=30, config=None, store=None)

Per-app report for the last `days` days: daily series + totals.

With no `app`, reports every app that has data. `config` defaults to
`platform.toml` in the current directory (only its `[analytics]` table
is used; no app is imported).

* **Return type:**
  [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)

### enlace.analytics.apps_with_data(store)

Names of the apps that have any analytics records.

* **Return type:**
  [`list`](https://docs.python.org/3/builtins/stdtypes.html#list)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str)]

### enlace.analytics.daily_counts(store, app, `*`, days=30, today=None, timezone='UTC', index=None)

One merged record per day for the last `days` days, oldest first.

Days with no data are included, with zero counts, so the series has no
gaps. Each item is `{"date": ..., "pageviews": ..., "bot_hits": ...,
"paths": {...}, "referrers": {...}, "languages": {...}, "devices": {...}}`.
Pass `index` (from one scan) when reading several apps.

* **Return type:**
  [`list`](https://docs.python.org/3/builtins/stdtypes.html#list)[[`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)]

### enlace.analytics.default_analytics_store(config=None)

The default store a platform config points at.

* **Return type:**
  [`JsonFileStore`](_autosummary/enlace.analytics.html.md#enlace.analytics.JsonFileStore)

### enlace.analytics.default_store_path()

`$XDG_DATA_HOME/enlace/analytics`, else `~/.local/share/enlace/analytics`.

* **Return type:**
  [`Path`](https://docs.python.org/3/library/pathlib.html#pathlib.Path)

### enlace.analytics.device_class(user_agent, `*`, client_hint_mobile='')

`bot`, `tablet`, `mobile` or `desktop`, from the User-Agent alone.

* **Return type:**
  [`str`](https://docs.python.org/3/builtins/stdtypes.html#str)

### enlace.analytics.has_opted_out(headers, `*`, cookie_name)

`DNT: 1`, `Sec-GPC: 1`, or the platform’s opt-out cookie.

* **Return type:**
  [`bool`](https://docs.python.org/3/builtins/functions.html#bool)

### enlace.analytics.is_page_request(method, headers)

Whether a request is a browser loading a page (not an asset, API or prefetch).

Modern browsers say so directly (`Sec-Fetch-Dest: document`); older ones
are recognised by `Accept: text/html`. Prefetches and prerenders are not
views.

* **Return type:**
  [`bool`](https://docs.python.org/3/builtins/functions.html#bool)

### enlace.analytics.is_page_response(status, headers)

Whether a response delivered a page: a 200 HTML body, or a 304 revalidation.

* **Return type:**
  [`bool`](https://docs.python.org/3/builtins/functions.html#bool)

### enlace.analytics.looks_like_probe(path)

A scanner’s request, not a page: a dot-segment or a non-HTML file name.

An SPA answers `/app/wp-admin/setup.php` or `/app/.env` with its
`index.html`, so a browser-like scanner would otherwise pass as a reader.

* **Return type:**
  [`bool`](https://docs.python.org/3/builtins/functions.html#bool)

### enlace.analytics.make_analytics(config, `*`, store=None)

The platform’s analytics, or `None` when there is nothing to do.

Nothing to do means no app opted in *and* the store holds no data. If data
remains after every app opted out, maintenance alone still runs, so it is
purged on schedule. `store` is the storage seam: any
`MutableMapping[str, dict]`. Default: a [`JsonFileStore`](_autosummary/enlace.analytics.html.md#enlace.analytics.JsonFileStore) at
`[analytics].store_path` (or [`default_store_path()`](_autosummary/enlace.analytics.html.md#enlace.analytics.default_store_path)).

* **Return type:**
  [`Optional`](https://docs.python.org/3/library/typing.html#typing.Optional)[[`Analytics`](_autosummary/enlace.analytics.html.md#enlace.analytics.Analytics)]

### enlace.analytics.normalize_path(path)

A page path fit to store and to print.

`index.html` folds into its directory; non-printable characters (terminal
escapes) are dropped; segments that look like an email, a UUID or a long
token become `:id`; the result is capped at 200 characters. Redaction is
best effort: an app that puts personal data in its URL paths should not
turn analytics on.

* **Return type:**
  [`str`](https://docs.python.org/3/builtins/stdtypes.html#str)

### enlace.analytics.primary_language(accept_language)

Primary subtag of the first `Accept-Language` entry (`fr-FR` → `fr`).

* **Return type:**
  [`str`](https://docs.python.org/3/builtins/stdtypes.html#str)

### enlace.analytics.referrer_domain(referer, `*`, host)

The referring host name only.

`(direct)` if none, `(internal)` if this site, `(ip)` for an address
(it may be a person’s own machine), `(unknown)` for anything that is not
a plain host name.

* **Return type:**
  [`str`](https://docs.python.org/3/builtins/stdtypes.html#str)

### enlace.analytics.summarize(daily)

Totals over a [`daily_counts()`](_autosummary/enlace.analytics.html.md#enlace.analytics.daily_counts) series: pageviews and each dimension.

* **Return type:**
  [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)


# _autosummary/enlace.app_icons.html.md

# enlace.app_icons

One icon per app, served in every form a browser or phone asks for.

An app’s icon appears in four places: the launcher grid, the browser tab
(favicon), the iOS home screen (`apple-touch-icon`, PNG only) and the Android
/ Chrome home screen (the web-app manifest’s `icons`). Left to each app, those
four drift apart — most apps declare none of them, and the few that do declare
different subsets. So the platform owns them, once:

- **Source** — [`icon_source()`](_autosummary/enlace.app_icons.html.md#enlace.app_icons.icon_source) picks one icon spec per app, in tier order:
  runtime overlay (Tier A) > `[app_meta.apps.<name>].icon` (Tier B) > a file
  named `<name>.<ext>` in `[app_meta].icons_dir` (Tier B, by convention) >
  the app’s own declared/harvested icon (Tier C) > `default_icon` > monogram.
- **Renditions** — `/_apps/{name}/icon` serves the source as-is;
  `/_apps/{name}/icon-{size}.png` serves square PNGs (`PNG_SIZES`) cut
  from a *raster* source; `/_apps/{name}/manifest.webmanifest` is generated.
- **Wiring** — [`AppIconLinksMiddleware`](_autosummary/enlace.app_icons.html.md#enlace.app_icons.AppIconLinksMiddleware) adds the `<link>` tags an app’s
  HTML is missing. When the icon comes from the platform tiers (A/B), the page’s
  own icon links are replaced, so the owner’s choice wins everywhere; otherwise
  the app’s own links stand and only the gaps are filled.

PNG renditions need Pillow and a raster source (PNG/JPEG/WebP/GIF/ICO). A
vector-only icon (SVG, emoji glyph, monogram) still serves as the favicon, but
has no PNG form — so no home-screen icon. Give such an app a PNG in
`icons_dir`; [`home_screen_gaps()`](_autosummary/enlace.app_icons.html.md#enlace.app_icons.home_screen_gaps) lists them.

### Functions

| [`display_name_of`](_autosummary/enlace.app_icons.html.md#enlace.app_icons.display_name_of)(app, config, overlay)             | The app's display name across Tier A / B / C (same order as `/_apps`).                                             |
|----------------------------------------------------------------------------------------------------|--------------------------------------------------------------------------------------------------------------------|
| [`has_own_pages`](_autosummary/enlace.app_icons.html.md#enlace.app_icons.has_own_pages)(app)                                | Whether the platform serves this app's HTML itself (so it can wire its head).                                      |
| [`head_links`](_autosummary/enlace.app_icons.html.md#enlace.app_icons.head_links)(app, \*, icon, display_name, ...)      | Return `(snippet, head)`: tags to add, and the head minus replaced ones.                                           |
| [`home_screen_gaps`](_autosummary/enlace.app_icons.html.md#enlace.app_icons.home_screen_gaps)(config)                          | Names of launchable apps whose icon has no PNG form (no home-screen icon).                                         |
| [`icon_source`](_autosummary/enlace.app_icons.html.md#enlace.app_icons.icon_source)(app, config, overlay)                 | Return `(spec, root, platform_owned)` for one app's icon.                                                          |
| [`icons_dir_file`](_autosummary/enlace.app_icons.html.md#enlace.app_icons.icons_dir_file)(icons_dir, name)                   | The filename of `<name>.<ext>` in the platform icons dir, if present.                                              |
| [`is_raster`](_autosummary/enlace.app_icons.html.md#enlace.app_icons.is_raster)(icon)                                   | Whether an icon can be cut into PNG renditions (a raster, served inline).                                          |
| [`manifest_json`](_autosummary/enlace.app_icons.html.md#enlace.app_icons.manifest_json)(manifest)                           | Serialize a manifest (kept apart so routes and tests share one encoding).                                          |
| [`overlay_entry`](_autosummary/enlace.app_icons.html.md#enlace.app_icons.overlay_entry)(scope, name)                        | Read one app's runtime overlay record (Tier A), or `{}` if none.                                                   |
| [`png_rendition`](_autosummary/enlace.app_icons.html.md#enlace.app_icons.png_rendition)(body, size)                         | A `size``×``size` PNG cut from raster `body`, or None if impossible.                                               |
| [`resolve_app_icon`](_autosummary/enlace.app_icons.html.md#enlace.app_icons.resolve_app_icon)(app, config, overlay, \*[, ...]) | Resolve an app's icon to an [`IconResult`](_autosummary/enlace.appmeta.html.md#enlace.appmeta.IconResult). |
| [`web_manifest`](_autosummary/enlace.app_icons.html.md#enlace.app_icons.web_manifest)(app, \*, display_name, ...)          | The web-app manifest for one app (what Android's "Add to Home screen" reads).                                      |

### Classes

| [`AppIconLinksMiddleware`](_autosummary/enlace.app_icons.html.md#enlace.app_icons.AppIconLinksMiddleware)(app, \*, config, ...)   | Pure-ASGI middleware giving every app's HTML the same icon wiring.   |
|-------------------------------------------------------------------------------------------------|----------------------------------------------------------------------|

### *class* enlace.app_icons.AppIconLinksMiddleware(app, `*`, config, is_protected)

Bases: [`object`](https://docs.python.org/3/builtins/functions.html#object)

Pure-ASGI middleware giving every app’s HTML the same icon wiring.

For `text/html` responses under `/{app}/`, see [`head_links()`](_autosummary/enlace.app_icons.html.md#enlace.app_icons.head_links). The
overlay (Tier A) is read per request from `app.state.app_meta_overlay`, so
a live icon edit in the launcher reaches tabs and home screens with no
redeploy. Must sit inside compression (it edits the body).

### enlace.app_icons.display_name_of(app, config, overlay)

The app’s display name across Tier A / B / C (same order as `/_apps`).

* **Return type:**
  [`str`](https://docs.python.org/3/builtins/stdtypes.html#str)

### enlace.app_icons.has_own_pages(app)

Whether the platform serves this app’s HTML itself (so it can wire its head).

A frontend directory, or a page shipped by a package (`page_from_package`).

* **Return type:**
  [`bool`](https://docs.python.org/3/builtins/functions.html#bool)

### enlace.app_icons.head_links(app, `*`, icon, display_name, protected, page_head, replace)

Return `(snippet, head)`: tags to add, and the head minus replaced ones.

Adds each of favicon / apple-touch-icon / manifest / home-screen title only
where the page lacks it — unless `replace`, in which case the page’s own
icon links are dropped and the platform’s take their place.

* **Return type:**
  [`tuple`](https://docs.python.org/3/builtins/stdtypes.html#tuple)[[`bytes`](https://docs.python.org/3/builtins/stdtypes.html#bytes), [`bytes`](https://docs.python.org/3/builtins/stdtypes.html#bytes)]

### enlace.app_icons.home_screen_gaps(config)

Names of launchable apps whose icon has no PNG form (no home-screen icon).

* **Return type:**
  [`list`](https://docs.python.org/3/builtins/stdtypes.html#list)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str)]

### enlace.app_icons.icon_source(app, config, overlay)

Return `(spec, root, platform_owned)` for one app’s icon.

`root` is the directory a file spec is resolved (and contained) under.
`platform_owned` is True when the icon comes from the platform tiers
(overlay, `[app_meta.apps]`, `icons_dir`) rather than the app itself —
the signal that the page’s own icon links should be replaced.

* **Return type:**
  [`tuple`](https://docs.python.org/3/builtins/stdtypes.html#tuple)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`Optional`](https://docs.python.org/3/library/typing.html#typing.Optional)[[`Path`](https://docs.python.org/3/library/pathlib.html#pathlib.Path)], [`bool`](https://docs.python.org/3/builtins/functions.html#bool)]

### enlace.app_icons.icons_dir_file(icons_dir, name)

The filename of `<name>.<ext>` in the platform icons dir, if present.

Raster formats are probed before SVG, so an app with both gets PNG
renditions (the SVG can sit beside it as the editable source).

* **Return type:**
  [`Optional`](https://docs.python.org/3/library/typing.html#typing.Optional)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str)]

### enlace.app_icons.is_raster(icon)

Whether an icon can be cut into PNG renditions (a raster, served inline).

* **Return type:**
  [`bool`](https://docs.python.org/3/builtins/functions.html#bool)

### enlace.app_icons.manifest_json(manifest)

Serialize a manifest (kept apart so routes and tests share one encoding).

* **Return type:**
  [`bytes`](https://docs.python.org/3/builtins/stdtypes.html#bytes)

### enlace.app_icons.overlay_entry(scope, name)

Read one app’s runtime overlay record (Tier A), or `{}` if none.

`app_meta_overlay` is injected on the root app’s state by the
`enlace_auth` plugin; absent it, core degrades to Tiers B/C/D.

* **Return type:**
  [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)

### enlace.app_icons.png_rendition(body, size)

A `size``×``size` PNG cut from raster `body`, or None if impossible.

Non-square sources are center-cropped (a home-screen tile is square, and
padding would add a frame the artwork never had). Transparency is kept for
the favicon but flattened onto white for the larger sizes, because iOS
renders a transparent apple-touch-icon’s clear pixels as black.

* **Return type:**
  [`Optional`](https://docs.python.org/3/library/typing.html#typing.Optional)[[`bytes`](https://docs.python.org/3/builtins/stdtypes.html#bytes)]

### enlace.app_icons.resolve_app_icon(app, config, overlay, `*`, token_only=False)

Resolve an app’s icon to an [`IconResult`](_autosummary/enlace.appmeta.html.md#enlace.appmeta.IconResult).

### enlace.app_icons.web_manifest(app, `*`, display_name, description, token, has_png, display)

The web-app manifest for one app (what Android’s “Add to Home screen” reads).

Scoped to the app’s own mount so each app installs as its own shortcut.

* **Return type:**
  [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)


# _autosummary/enlace.app_identity.html.md

# enlace.app_identity

The app identity checklist: what every public-facing app’s page must carry.

One list, stated once ([`CHECKLIST`](_autosummary/enlace.app_identity.html.md#enlace.app_identity.CHECKLIST)), checked in one place
([`identity_gaps()`](_autosummary/enlace.app_identity.html.md#enlace.app_identity.identity_gaps)) and reported by every surface that audits an app
(`enlace check`, `enlace doctor`, a deploy gate reading the doctor’s JSON).

The platform already wires the favicon, apple-touch-icon and web manifest
`<link>` tags from the app’s icon (see [`enlace.app_icons`](_autosummary/enlace.app_icons.html.md#module-enlace.app_icons)), so those need
only a raster source icon here. What the app’s own page must supply is its
`<head>` text and social-preview tags.

```pycon
>>> sorted(CHECKLIST)[:3]
['description', 'icon-512', 'icon-png']
```

### Module Attributes

| [`MIN_ICON_PX`](_autosummary/enlace.app_identity.html.md#enlace.app_identity.MIN_ICON_PX)   | Smallest PNG source that renders crisply at the largest manifest size.   |
|----------------------------------------------------------------|--------------------------------------------------------------------------|
| [`CHECKLIST`](_autosummary/enlace.app_identity.html.md#enlace.app_identity.CHECKLIST)     | code -> what the app owes (the SSOT; docs and skills point here).        |

### Functions

| [`app_gaps`](_autosummary/enlace.app_identity.html.md#enlace.app_identity.app_gaps)(app, config)   | Checklist codes this one app misses (empty: complete).               |
|--------------------------------------------------------------------------|----------------------------------------------------------------------|
| [`identity_gaps`](_autosummary/enlace.app_identity.html.md#enlace.app_identity.identity_gaps)(config)   | `{app name: missing codes}` for apps whose HTML the platform serves. |

### enlace.app_identity.CHECKLIST *: [dict](https://docs.python.org/3/builtins/stdtypes.html#dict)[[str](https://docs.python.org/3/builtins/stdtypes.html#str), [str](https://docs.python.org/3/builtins/stdtypes.html#str)]* *= {'description': '<meta name="description"> (or description in app.toml)', 'icon-512': 'a PNG source icon >= 512px wide (manifest 512)', 'icon-png': 'a raster icon (platform cuts favicon, apple-touch 180); an SVG cannot be cut, so declare a PNG >= 512px beside it', 'og-image': '<meta property="og:image"> (social preview PNG)', 'theme-color': '<meta name="theme-color">', 'title': 'a <title> in the page <head>'}*

code -> what the app owes (the SSOT; docs and skills point here).

### enlace.app_identity.MIN_ICON_PX *= 512*

Smallest PNG source that renders crisply at the largest manifest size.

### enlace.app_identity.app_gaps(app, config)

Checklist codes this one app misses (empty: complete).

* **Return type:**
  [`list`](https://docs.python.org/3/builtins/stdtypes.html#list)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str)]

### enlace.app_identity.identity_gaps(config)

`{app name: missing codes}` for apps whose HTML the platform serves.

Unlisted apps are checked too: `listed = false` only keeps an app off the
launcher, and its pages still open in a browser tab (favicon), get added to a
home screen (icon) and get shared as links (og:image). Exempting them let a new
app ship unlisted with no icon at all, then fail the gate only when listed.

* **Return type:**
  [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`list`](https://docs.python.org/3/builtins/stdtypes.html#list)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str)]]


# _autosummary/enlace.appmeta.html.md

# enlace.appmeta

App metadata: harvest, resolve, and render titles / descriptions / keywords / icons.

This module gives every discovered app a *title*, a *description*, a set of
*keywords*, and an *icon* — assembled from the standard places an app already
declares that information, so that a launcher UI can present a searchable grid
of apps without each app having to be hand-registered.

Two things live here:

1. **Harvest + resolve** (`harvest_app_metadata`) — at *discovery* time, read the
   app-declared metadata from, in precedence order, `app.toml` → a Web App
   Manifest → the `index.html` `<head>` → `package.json` → `pyproject.toml`
   → filesystem icon conventions, and bake the resolved values onto the
   `AppConfig`. Scalars are first-non-empty-wins; keywords are *unioned* across
   every source (so app-declared keywords accumulate rather than overwrite).
2. **Icon rendering** (`resolve_icon`) — at *request* time, turn an app’s icon
   spec (an emoji, a relative image path, a `data:` URI, an absolute URL, or
   nothing) into bytes to serve (or a redirect). An unset icon falls back to a
   deterministic, font-guaranteed letter *monogram* on a name-hashed gradient, so
   a grid of many apps reads as one coherent system rather than a wall of
   placeholders.

Layering note: this module is pure read-model. The *editable* overlay (a
runtime store of owner-added keywords / icon overrides) and its HTTP write
surface live in the `enlace_auth` plugin, not here — enlace core never mutates
metadata. Core only *reads* an injected overlay mapping via `request.app.state`
(see `enlace.compose`).

### Module Attributes

| [`MIN_RASTER_ICON_PX`](_autosummary/enlace.appmeta.html.md#enlace.appmeta.MIN_RASTER_ICON_PX)   | Smallest raster icon the platform can cut every rendition from (the manifest's 512 px PNG).   |
|-----------------------------------------------------------------------|-----------------------------------------------------------------------------------------------|

### Functions

| [`app_dir_of`](_autosummary/enlace.appmeta.html.md#enlace.appmeta.app_dir_of)(config)                           | Reconstruct an app's own directory from its `AppConfig`.                      |
|-----------------------------------------------------------------------------------------------|-------------------------------------------------------------------------------|
| [`effective_icon_spec`](_autosummary/enlace.appmeta.html.md#enlace.appmeta.effective_icon_spec)(config, \*[, ...])       | The icon spec to render, applying Tier A (overlay) over C/D, then default.    |
| [`harvest_app_metadata`](_autosummary/enlace.appmeta.html.md#enlace.appmeta.harvest_app_metadata)(config, app_dir, ...)   | Resolve app-declared metadata for one app; return an `AppConfig` update dict. |
| [`resolve_icon`](_autosummary/enlace.appmeta.html.md#enlace.appmeta.resolve_icon)(spec, \*, app_name, ...[, ...]) | Turn an icon spec into servable bytes (or a redirect) plus a cache token.     |
| [`resolve_keywords`](_autosummary/enlace.appmeta.html.md#enlace.appmeta.resolve_keywords)(\*, app_keywords, ...)      | Union app / platform / overlay keywords; return (merged, sources).            |

### Classes

| [`AppMetaConfig`](_autosummary/enlace.appmeta.html.md#enlace.appmeta.AppMetaConfig)(\*[, default_icon, apps, ...])       | The `[app_meta]` table of `platform.toml`.                               |
|-----------------------------------------------------------------------------------------------------|--------------------------------------------------------------------------|
| [`AppMetaEntry`](_autosummary/enlace.appmeta.html.md#enlace.appmeta.AppMetaEntry)(\*[, display_name, description, ...]) | Per-app static override from `platform.toml` (`[app_meta.apps.<name>]`). |
| [`IconResult`](_autosummary/enlace.appmeta.html.md#enlace.appmeta.IconResult)(content_type, token[, body, ...])       | The outcome of resolving an icon spec.                                   |

### *class* enlace.appmeta.AppMetaConfig(\*, default_icon='', apps=<factory>, editors=<factory>, store_path=None, icons_dir=None, manifest_display='browser')

Bases: `BaseModel`

The `[app_meta]` table of `platform.toml`.

`default_icon` and `apps` are consumed by enlace core (read model).
`editors` and `store_path` are *held but not acted on* by core — the
`enlace_auth` plugin reads them to gate and persist the runtime overlay,
mirroring how `PlatformConfig.auth` / `.stores` are carried for the
plugin without core interpreting them.

#### model_config *: [ClassVar](https://docs.python.org/3/library/typing.html#typing.ClassVar)[ConfigDict]* *= {}*

Configuration for the model, should be a dictionary conforming to [`ConfigDict`][pydantic.config.ConfigDict].

### *class* enlace.appmeta.AppMetaEntry(\*, display_name=None, description=None, keywords=<factory>, icon=None)

Bases: `BaseModel`

Per-app static override from `platform.toml` (`[app_meta.apps.<name>]`).

The platform owner’s static layer, applied on top of app-declared metadata.
`keywords` here are *added* to the app’s own (union), not replaced; the
scalar fields override first-non-empty-wins if set.

#### model_config *: [ClassVar](https://docs.python.org/3/library/typing.html#typing.ClassVar)[ConfigDict]* *= {}*

Configuration for the model, should be a dictionary conforming to [`ConfigDict`][pydantic.config.ConfigDict].

### *class* enlace.appmeta.IconResult(content_type, token, body=None, redirect_url=None, immutable=True)

Bases: [`object`](https://docs.python.org/3/builtins/functions.html#object)

The outcome of resolving an icon spec.

Exactly one of (`body`, `redirect_url`) is set. `token` is a short
content hash used as the `?v=` cache-buster and the `ETag`. `immutable`
is False only for the redirect form (whose target we don’t control).

### enlace.appmeta.MIN_RASTER_ICON_PX *= 512*

Smallest raster icon the platform can cut every rendition from (the manifest’s
512 px PNG). `enlace.app_identity.MIN_ICON_PX` is this value.

### enlace.appmeta.app_dir_of(config)

Reconstruct an app’s own directory from its `AppConfig`.

`source_dir` is the *container* dir and `name` the subdir, for both the
walked-container and individual-app-dir discovery paths — so `source_dir /
name` is the app dir in both cases.

* **Return type:**
  [`Optional`](https://docs.python.org/3/library/typing.html#typing.Optional)[[`Path`](https://docs.python.org/3/library/pathlib.html#pathlib.Path)]

### enlace.appmeta.effective_icon_spec(config, `*`, overlay_icon=None, default_icon='')

The icon spec to render, applying Tier A (overlay) over C/D, then default.

Empty string means “no explicit icon” — the renderer produces a monogram.

* **Return type:**
  [`str`](https://docs.python.org/3/builtins/stdtypes.html#str)

### enlace.appmeta.harvest_app_metadata(config, app_dir, frontend_dir)

Resolve app-declared metadata for one app; return an `AppConfig` update dict.

Called at the tail of discovery for *both* the asgi and non-asgi paths, so
external/process apps (which have no frontend on disk) are covered too. Every
harvester is a no-op when its source file is missing, so an app with only an
`app.toml` — or nothing — resolves cleanly without raising.

Precedence (first non-empty wins for scalars; keywords union across all):
: Tier C.1 app.toml (already on `config`, gated by provenance for the title)
  Tier C.2 manifest → C.3 <head> → C.4 package.json → C.5 pyproject → C.6 fs
  Tier D   derived (title = auto-derived name; icon = “” ⇒ monogram at render)

Returns only the fields that changed, suitable for `model_copy(update=...)`.

* **Return type:**
  [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)

### enlace.appmeta.resolve_icon(spec, `*`, app_name, display_name, app_dir, token_only=False)

Turn an icon spec into servable bytes (or a redirect) plus a cache token.

Dispatch order: explicit `emoji:` → `data:` URI → absolute https URL
(redirect) → contained image file → bare glyph → monogram fallback. Any spec
that fails its form’s validation falls through to the monogram, so the
endpoint never errors and never serves an unexpected file type.

`token_only=True` skips reading file bytes (the `?v=` token for a file is
stat-derived, so it matches the full resolve either way). `/_apps` uses it
to avoid reading every app’s icon file on every listing; the icon endpoint
uses the full form to get the bytes to serve.

* **Return type:**
  [`IconResult`](_autosummary/enlace.appmeta.html.md#enlace.appmeta.IconResult)

### enlace.appmeta.resolve_keywords(`*`, app_keywords, platform_keywords, overlay_keywords)

Union app / platform / overlay keywords; return (merged, sources).

`merged` is what search matches on. `sources` *partitions* `merged`:
each keyword appears in exactly one bucket — the first (highest-precedence)
tier that declared it, in order app → platform → overlay. This keeps the
UI’s read-only-vs-editable split unambiguous: a keyword the app already
declares stays in the read-only `app` bucket even if the owner also typed
it into the overlay, so it isn’t offered as a removable overlay chip
(removing it wouldn’t change `merged` anyway).

* **Return type:**
  [`tuple`](https://docs.python.org/3/builtins/stdtypes.html#tuple)[[`list`](https://docs.python.org/3/builtins/stdtypes.html#list)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str)], [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)]


# _autosummary/enlace.base.html.md

# enlace.base

Core data structures for enlace platform configuration.

enlace does not enforce access — that’s `enlace_auth`’s job. But enlace
*does* read `AppConfig.access` and `AppConfig.allowed_users` for one
narrow purpose: filtering the `/_apps` listing so authenticated users
don’t see entries they couldn’t open anyway. That makes the access string
vocabulary part of enlace’s contract — the values
`"public" | "local" | "protected:shared" | "protected:user"` are the
ones `enlace.access.can_see_app` understands; anything else is treated as
deny-by-default.

The fields are otherwise opaque to enlace: enforcement, session lookup,
allowlist matching at request time, and CSRF all live in the
`enlace_auth` plugin (passed in via `build_backend(..., plugins=[...])`).

Likewise, `[auth.*]` and `[stores.*]` tables in `platform.toml` are
preserved as untyped dicts on `PlatformConfig` so plugins can deserialize
them with their own models.

Any other top-level table is not read by enlace. `from_toml` logs a warning
for each one (a misnested `[oauth_server]` or a typo such as `[stores_]`
would otherwise vanish), unless `[platform] foreign_tables` declares it as
owned by another tool, and `enlace doctor` reports the same list.

### Module Attributes

| [`CONTAINED_LOAD_ERRORS`](_autosummary/enlace.base.html.md#enlace.base.CONTAINED_LOAD_ERRORS)   | What a contained app-load failure may be.                                                                                                                        |
|--------------------------------------------------------------------------|------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| [`AppLoadStage`](_autosummary/enlace.base.html.md#enlace.base.AppLoadStage)            | while discovery imported the entry module to detect its type, while `build_backend` loaded the sub-app, or while the gateway ran the sub-app's lifespan startup. |

### Functions

| [`unknown_toml_tables`](_autosummary/enlace.base.html.md#enlace.base.unknown_toml_tables)(data, \*[, foreign_tables])   | Top-level keys of a parsed platform.toml that nobody claims, as messages.   |
|----------------------------------------------------------------------------------------------------|-----------------------------------------------------------------------------|

### Classes

| [`AppConfig`](_autosummary/enlace.base.html.md#enlace.base.AppConfig)(\*, name, route_prefix[, ...])           | Resolved configuration for a single discovered app.                    |
|-----------------------------------------------------------------------------------------------------|------------------------------------------------------------------------|
| [`AppHttpConfig`](_autosummary/enlace.base.html.md#enlace.base.AppHttpConfig)(\*[, max_body_bytes, ...])           | An app's `[http]` table in `app.toml`: how enlace treats its requests. |
| [`AppImportError`](_autosummary/enlace.base.html.md#enlace.base.AppImportError)(\*, exception_type, message[, ...]) | Why an app could not be loaded, recorded instead of raised.            |
| [`BuildConfig`](_autosummary/enlace.base.html.md#enlace.base.BuildConfig)(\*[, cwd, install, build, ...])        | Declarative build instructions for an app's compiled frontend.         |
| [`ConventionsConfig`](_autosummary/enlace.base.html.md#enlace.base.ConventionsConfig)(\*[, entry_points, ...])         | Meta-conventions controlling how apps are discovered.                  |
| [`PlatformConfig`](_autosummary/enlace.base.html.md#enlace.base.PlatformConfig)(\*[, apps_dir, apps_dirs, ...])     | Resolved configuration for the entire platform.                        |

### *class* enlace.base.AppConfig(\*, name, route_prefix, entry_module_path=None, app_type, app_attr='app', frontend_dir=None, source_dir=None, build=None, access='local', shared_password_env=None, allowed_users=<factory>, features=None, link_previews=None, user_store=False, display_name='', provenance=<factory>, analytics=<factory>, rate_limit=<factory>, response_headers=<factory>, http=<factory>, data_mounts=<factory>, data=<factory>, cross_origin_isolated=False, csrf=False, page_from_package=None, import_error=None, fail_hard=False, description='', keywords=<factory>, icon='', launchable=None, launch_url=None, listed=True, updated_at=None, mode='asgi', command=None, port=None, socket=None, env=<factory>, health_check_path='/health', ready_timeout=30.0, restart_policy='on-failure', max_retries=5, restart_delay_ms=100, forward_platform_credentials=False, sandbox_html=False, upstream_url=None, public_dir=None, \*\*extra_data)

Bases: `BaseModel`

Resolved configuration for a single discovered app.

`extra="allow"` lets plugin strategies (e.g. `enlace_docker`) carry
their own typed fields — `dockerfile`, `image`, `compose_file`,
`service`, etc. — without enlace having to enumerate them. The
plugin’s `BackendStrategy` reads them via attribute access
(`app.dockerfile`); enlace itself ignores them.

#### forward_platform_credentials *: [bool](https://docs.python.org/3/builtins/functions.html#bool)*

Forward the visitor’s platform session and CSRF credentials (cookies and
the `X-CSRF-Token` header) to the process. Off by default: a process app
is a separate program with its own dependencies, and bearer-token apps
such as MCP connectors never need them. Response filtering (no platform
`Set-Cookie`, `Clear-Site-Data` or `Service-Worker-Allowed`) applies
either way.

#### *property* has_frontend *: [bool](https://docs.python.org/3/builtins/functions.html#bool)*

Whether enlace serves a page for this app at `/{name}/`.

A frontend directory on disk, or a page shipped by a package
(`page_from_package`).

#### model_config *: [ClassVar](https://docs.python.org/3/library/typing.html#typing.ClassVar)[ConfigDict]* *= {'extra': 'allow'}*

Configuration for the model, should be a dictionary conforming to [`ConfigDict`][pydantic.config.ConfigDict].

#### sandbox_html *: [bool](https://docs.python.org/3/builtins/functions.html#bool)*

Serve the app’s page-like responses (everything but known non-document types such
as json, css, scripts, images) under `Content-Security-Policy: sandbox
allow-scripts allow-forms allow-popups` (process and external apps).
The page then has an opaque origin: it cannot read `enlace_csrf` or make a
credentialed same-origin request to `/auth/*` or another app (enlace#61
item 2). Off by default because a page that relies on same-origin cookies or
`localStorage` stops working under it; turn it on for an app whose pages
are not trusted with the visitor’s session.

### *class* enlace.base.AppHttpConfig(`*`, max_body_bytes=None, proxy_max_connections=None, proxy_pool_timeout=None)

Bases: `BaseModel`

An app’s `[http]` table in `app.toml`: how enlace treats its requests.

Strict: a misspelt key or a non-integer value fails discovery rather than
being ignored or coerced.

```pycon
>>> AppHttpConfig(max_body_bytes=50_000_000).max_body_bytes
50000000
```

#### model_config *: [ClassVar](https://docs.python.org/3/library/typing.html#typing.ClassVar)[ConfigDict]* *= {'extra': 'forbid'}*

Configuration for the model, should be a dictionary conforming to [`ConfigDict`][pydantic.config.ConfigDict].

#### proxy_pool()

The keyword arguments for `make_proxy_app` this table sets.

```pycon
>>> AppHttpConfig(proxy_max_connections=8).proxy_pool()
{'max_connections': 8}
```

* **Return type:**
  [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)

### *class* enlace.base.AppImportError(`*`, exception_type, message, entry_module_path=None, stage='discover')

Bases: `BaseModel`

Why an app could not be loaded, recorded instead of raised.

Recorded at discovery (`on_import_error="record"` — see
[`enlace.discover.discover_apps()`](_autosummary/enlace.discover.html.md#enlace.discover.discover_apps)) or at compose time, when
[`enlace.compose.build_backend()`](_autosummary/enlace.compose.html.md#enlace.compose.build_backend) contains a per-app load failure and
mounts a 500 stub in the app’s place (see [`enlace.degraded`](_autosummary/enlace.degraded.html.md#module-enlace.degraded) and
`misc/docs/decisions/0001-loud-and-local-app-load-failures.md`).

Importing a module runs arbitrary module-level code, so `exception_type`
is not necessarily an `ImportError`: the failure seen in production was a
`PermissionError` from a dependency reading a root-only dotenv at import.

The exception object itself is kept privately ([`exception`](_autosummary/enlace.base.html.md#enlace.base.AppImportError.exception)) so a
caller that must refuse to boot can re-raise it with its real traceback.
It is never serialized.

#### *property* exception *: [Optional](https://docs.python.org/3/library/typing.html#typing.Optional)[[BaseException](https://docs.python.org/3/builtins/exceptions.html#BaseException)]*

The original exception, when this record was built from one.

#### *classmethod* from_exception(exc, entry_module_path=None, `*`, stage='discover')

Build a record from the exception the import (or load) raised.

* **Return type:**
  [`AppImportError`](_autosummary/enlace.base.html.md#enlace.base.AppImportError)

#### model_config *: [ClassVar](https://docs.python.org/3/library/typing.html#typing.ClassVar)[ConfigDict]* *= {}*

Configuration for the model, should be a dictionary conforming to [`ConfigDict`][pydantic.config.ConfigDict].

#### model_post_init(context, `/`)

This function is meant to behave like a BaseModel method to initialize private attributes.

It takes context as an argument since that’s what pydantic-core passes when calling it.

* **Parameters:**
  * **self** (`BaseModel`) – The BaseModel instance.
  * **context** ([`Any`](https://docs.python.org/3/library/typing.html#typing.Any)) – The context.
* **Return type:**
  [`None`](https://docs.python.org/3/builtins/constants.html#None)

#### public_summary()

What may be shown to anyone: the exception class and the stage.

Never the message — it can carry server paths or configuration values
(the production `PermissionError` named the dotenv’s path).

* **Return type:**
  [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`str`](https://docs.python.org/3/builtins/stdtypes.html#str)]

### enlace.base.AppLoadStage

while discovery imported the entry
module to detect its type, while `build_backend` loaded the sub-app, or
while the gateway ran the sub-app’s lifespan startup.

* **Type:**
  Where an app-load failure happened

alias of [`Literal`](https://docs.python.org/3/library/typing.html#typing.Literal)[‘discover’, ‘compose’, ‘lifespan’]

### *class* enlace.base.BuildConfig(\*, cwd=None, install=None, build=None, env_vars=<factory>, outputs=<factory>)

Bases: `BaseModel`

Declarative build instructions for an app’s compiled frontend.

Mirrors the `[build]` table in `app.toml`. It describes the app, not
its deployment — a Vite/Next/esbuild app has a `build` command whether
or not enlace serves it — so it keeps the “apps don’t know about enlace”
principle intact. enlace (or any deployer) runs these as an explicit step
via `enlace build`; enlace never builds at request time.

`install` / `build` accept either a single string (split with
`shlex`) or a list of argv tokens. `cwd` is resolved relative to the
app directory at discovery time; `None` means “the app directory”.
`env_vars` is a *hint* of which env vars the build honours (e.g.
`VITE_API_BASE`) so deployers know what they may inject — enlace does
not choose values. `outputs` is an optional hint of produced paths.

#### model_config *: [ClassVar](https://docs.python.org/3/library/typing.html#typing.ClassVar)[ConfigDict]* *= {}*

Configuration for the model, should be a dictionary conforming to [`ConfigDict`][pydantic.config.ConfigDict].

### enlace.base.CONTAINED_LOAD_ERRORS *: [tuple](https://docs.python.org/3/builtins/stdtypes.html#tuple)[[type](https://docs.python.org/3/builtins/functions.html#type)[[BaseException](https://docs.python.org/3/builtins/exceptions.html#BaseException)], ...]* *= (<class 'Exception'>, <class 'SystemExit'>)*

What a contained app-load failure may be. Importing a module runs arbitrary
module-level code, so the net is `Exception`, not `ImportError` — plus
`SystemExit`, because a module that calls `sys.exit()` at import is a
broken app, and under a pre-forking server an uncaught one ends the worker
and with it every other app. `KeyboardInterrupt` is not caught: Ctrl-C
must still stop a dev server mid-boot.

### *class* enlace.base.ConventionsConfig(`*`, entry_points=['server.py', 'app.py', 'main.py'], app_attr='app', frontend_dir='frontend')

Bases: `BaseModel`

Meta-conventions controlling how apps are discovered.

#### model_config *: [ClassVar](https://docs.python.org/3/library/typing.html#typing.ClassVar)[ConfigDict]* *= {}*

Configuration for the model, should be a dictionary conforming to [`ConfigDict`][pydantic.config.ConfigDict].

### *class* enlace.base.PlatformConfig(\*, apps_dir=None, apps_dirs=<factory>, app_dirs=<factory>, shared_assets_dir=None, manifest_dir=None, index_page=True, api_docs=False, landing_app=None, domain='localhost', cors_origins=<factory>, backend_port=8000, app_load_failure='stub', frontend_port=3000, process_port_start=9100, socket_dir=PosixPath('/tmp/enlace'), conventions=<factory>, apps=<factory>, auth=<factory>, stores=<factory>, app_meta=<factory>, analytics=<factory>, trusted_proxies=<factory>, trust_unix_socket=False, max_body_bytes=104857600, foreign_tables=<factory>)

Bases: `BaseModel`

Resolved configuration for the entire platform.

#### *property* all_source_dirs *: [list](https://docs.python.org/3/builtins/stdtypes.html#list)[[Path](https://docs.python.org/3/library/pathlib.html#pathlib.Path)]*

All directories to watch (for reload, etc.).

#### check_conflicts()

Check for name and route conflicts across all apps.

Returns all conflicts found (not just the first), so the user can fix
them all at once.

* **Return type:**
  [`list`](https://docs.python.org/3/builtins/stdtypes.html#list)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str)]

#### *classmethod* from_toml(path=PosixPath('platform.toml'))

Load configuration from a TOML file, falling back to defaults.

Relative `apps_dirs` / `app_dirs` / `shared_assets_dir` entries
in the TOML are resolved against the **TOML file’s own directory**,
not the process working directory. This makes a platform config
host-portable: the same file works wherever the repo is checked out,
as long as sibling app repos keep their relative layout. Absolute
(and `~`-prefixed) paths are left untouched.

Reads environment variables as overrides (applied *after* relative
resolution, so env values are taken verbatim — host-specific by
design):

- ENLACE_APPS_DIRS (pathsep-delimited): container directories
- ENLACE_APP_DIRS (pathsep-delimited): individual app directories
- ENLACE_APPS_DIR (legacy): single container directory

Top-level tables enlace does not read are logged as warnings (and
kept on [`unknown_tables`](_autosummary/enlace.base.html.md#enlace.base.PlatformConfig.unknown_tables)) unless `[platform] foreign_tables`
lists them; they are never an error, since a platform.toml may carry
tables for other tools.

* **Parameters:**
  **path** ([`Union`](https://docs.python.org/3/library/typing.html#typing.Union)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`Path`](https://docs.python.org/3/library/pathlib.html#pathlib.Path)]) – Path to platform.toml (a `str` or `Path`). If the file
  doesn’t exist, returns a PlatformConfig with all default values.
* **Return type:**
  [`PlatformConfig`](_autosummary/enlace.base.html.md#enlace.base.PlatformConfig)

#### model_config *: [ClassVar](https://docs.python.org/3/library/typing.html#typing.ClassVar)[ConfigDict]* *= {}*

Configuration for the model, should be a dictionary conforming to [`ConfigDict`][pydantic.config.ConfigDict].

#### model_post_init(context, `/`)

This function is meant to behave like a BaseModel method to initialize private attributes.

It takes context as an argument since that’s what pydantic-core passes when calling it.

* **Parameters:**
  * **self** (`BaseModel`) – The BaseModel instance.
  * **context** ([`Any`](https://docs.python.org/3/library/typing.html#typing.Any)) – The context.
* **Return type:**
  [`None`](https://docs.python.org/3/builtins/constants.html#None)

#### *property* unknown_tables *: [list](https://docs.python.org/3/builtins/stdtypes.html#list)[[str](https://docs.python.org/3/builtins/stdtypes.html#str)]*

Unclaimed top-level tables in the loaded platform.toml, as messages.

### enlace.base.unknown_toml_tables(data, `*`, foreign_tables=())

Top-level keys of a parsed platform.toml that nobody claims, as messages.

A key is claimed when enlace reads it (`ENLACE_TABLES`) or when the
config declares it in `foreign_tables`. Each message names the key and,
when one is close, the enlace table it was probably meant to be.

```pycon
>>> unknown_toml_tables({"platform": {}, "deploy": {}, "stores_": {}},
...                     foreign_tables=["deploy"])
['[stores_] is not an enlace table and is ignored (did you mean [stores]?)']
```

* **Return type:**
  [`list`](https://docs.python.org/3/builtins/stdtypes.html#list)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str)]


# _autosummary/enlace.body_limit.html.md

# enlace.body_limit

A cap on request bodies, so no POST can make the gateway hold an arbitrary amount.

`await request.json()`, pydantic bodies and form parsing read the whole body into
the process before any handler code runs, so without a cap every public write
endpoint of every composed app is a memory lever for an anonymous caller. enlace
puts one cap in front of all of them:

```default
# platform.toml: the platform-wide default (100 MiB; 0 turns the cap off)
[platform]
max_body_bytes = 104_857_600

# app.toml of an app that takes uploads: a larger cap, for its paths only
[http]
max_body_bytes = 2_000_000_000   # 0: no cap for this app
# or a tighter one for an app that only takes small JSON:
# max_body_bytes = 1_048_576
```

**How it refuses.** A request whose `Content-Length` is over the cap gets `413`
before the app is called, so not a byte of the body is read (with `Expect:
100-continue` the client does not even send it). A body with no length (chunked)
is counted as the app reads it; at the chunk that crosses the cap the read fails,
the app is abandoned, and the client gets `413` unless the app had already
started its response, in which case the connection is cut. The cap is the most
the app can be made to read, never a buffer: nothing is held here. Every refusal
is logged at WARNING with the method, the path, the mount that set the cap, the
size and the cap, and the `413` body says the same in words (`detail`) and in
numbers (`size_bytes`, `limit_bytes`).

**What a browser sees.** The `413` goes out before the body is read, with
`Connection: close`, so a browser still sending the body usually reports a
network error (`TypeError: Load failed` in Safari, `Failed to fetch` in
Chrome) and the page never sees the status or the detail. A front end that
uploads should compare the file’s size with its app’s cap before sending, and
say “file too large (N MB, limit M MB)” itself.

**Why the default is generous.** An app must not have to change to keep working
under enlace, and apps take audio, video, images and PDFs. A 1 MiB default
(0.1.94) refused every upload on a platform whose apps declared no cap, so the
default is 100 MiB: a bound on what an anonymous caller can make an app read,
not a size policy. An app that only takes small JSON can declare less.

**Which cap.** A request belongs to the app with the longest mount covering it (its
API at `route_prefix` and its page at `/{name}`), matched by whole segments as
[`enlace.response_headers`](_autosummary/enlace.response_headers.html.md#module-enlace.response_headers) does; that app’s `[http] max_body_bytes` applies,
else the platform’s. Paths no app owns (`/auth/*`, `/_apps`…) get the
platform’s. An app routed at the site root gets its own cap under `/{name}` only,
never over the whole site. Websockets and lifespan pass through.

The middleware is pure ASGI (never `BaseHTTPMiddleware`) and is installed by
[`enlace.compose.build_backend()`](_autosummary/enlace.compose.html.md#enlace.compose.build_backend) inside CORS, so a cross-origin caller can read
the `413`.

### Module Attributes

| [`DEFAULT_MAX_BODY_BYTES`](_autosummary/enlace.body_limit.html.md#enlace.body_limit.DEFAULT_MAX_BODY_BYTES)   | 100 MiB, enough for the audio, images, PDFs and short videos apps take without declaring anything.   |
|---------------------------------------------------------------------------|------------------------------------------------------------------------------------------------------|

### Functions

| [`add_body_limit`](_autosummary/enlace.body_limit.html.md#enlace.body_limit.add_body_limit)(parent, config)          | Install [`BodyLimitMiddleware`](_autosummary/enlace.body_limit.html.md#enlace.body_limit.BodyLimitMiddleware) on *parent* unless no cap applies at all.   |
|------------------------------------------------------------------------------------------|--------------------------------------------------------------------------------------------------------------------------|
| [`body_limits_for_apps`](_autosummary/enlace.body_limit.html.md#enlace.body_limit.body_limits_for_apps)(apps, \*, default) | Mount -> cap for every app: its `[http] max_body_bytes`, else *default*.                                                 |
| [`too_large_detail`](_autosummary/enlace.body_limit.html.md#enlace.body_limit.too_large_detail)(\*, size, limit)       | The `413` body: a sentence for people and the numbers for a client.                                                      |

### Classes

| [`BodyLimitMiddleware`](_autosummary/enlace.body_limit.html.md#enlace.body_limit.BodyLimitMiddleware)(app, \*, default[, limits])   | Pure-ASGI middleware refusing request bodies over a per-path cap with `413`.   |
|----------------------------------------------------------------------------------------------------|--------------------------------------------------------------------------------|

### *class* enlace.body_limit.BodyLimitMiddleware(app, `*`, default, limits=None)

Bases: [`object`](https://docs.python.org/3/builtins/functions.html#object)

Pure-ASGI middleware refusing request bodies over a per-path cap with `413`.

*default* is the cap for paths no mount in *limits* covers; *limits* maps a
mount (`/api/upload`) to its cap. The longest covering mount wins. A cap of
`0` means no cap.

```pycon
>>> import asyncio
>>> async def app(scope, receive, send):
...     await receive()
...     await send({"type": "http.response.start", "status": 200, "headers": []})
...     await send({"type": "http.response.body", "body": b""})
>>> mw = BodyLimitMiddleware(app, default=4, limits={"/up": 0})
>>> mw.limit_for("/up/file"), mw.limit_for("/other")
(0, 4)
>>> sent = []
>>> async def send(m): sent.append(m)
>>> async def receive(): return {"type": "http.request", "body": b"12345"}
>>> asyncio.run(mw({"type": "http", "path": "/x", "headers": []}, receive, send))
>>> sent[0]["status"]
413
```

#### limit_for(path)

The cap on a request to *path* (`0`: none).

* **Return type:**
  [`int`](https://docs.python.org/3/builtins/functions.html#int)

#### mount_for(path)

The mount whose cap applies to *path*, `""` for the platform’s.

* **Return type:**
  [`str`](https://docs.python.org/3/builtins/stdtypes.html#str)

### enlace.body_limit.DEFAULT_MAX_BODY_BYTES *= 104857600*

100 MiB,
enough for the audio, images, PDFs and short videos apps take without declaring
anything. An app taking more raises it in its `app.toml`; one taking only
small JSON may lower it.

* **Type:**
  The platform default when `[platform] max_body_bytes` is not set

### enlace.body_limit.add_body_limit(parent, config)

Install [`BodyLimitMiddleware`](_autosummary/enlace.body_limit.html.md#enlace.body_limit.BodyLimitMiddleware) on *parent* unless no cap applies at all.

* **Return type:**
  [`bool`](https://docs.python.org/3/builtins/functions.html#bool)

### enlace.body_limit.body_limits_for_apps(apps, `*`, default)

Mount -> cap for every app: its `[http] max_body_bytes`, else *default*.

Every app’s mounts are listed, declared or not, so the longest mount decides
the cap of a path: an app at `/api` never lifts the cap of another app’s
`/api/plain`. An app routed at the site root is warned about: its cap
applies under `/{name}` only.

* **Return type:**
  [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`int`](https://docs.python.org/3/builtins/functions.html#int)]

### enlace.body_limit.too_large_detail(`*`, size, limit)

The `413` body: a sentence for people and the numbers for a client.

*size* is the declared length, or `None` for a streamed body (whose size is
unknown: it was cut at the cap).

```pycon
>>> too_large_detail(size=2_621_440, limit=1_048_576)["detail"]
'File too large: 2.6 MB sent, the limit here is 1.0 MB (1048576 bytes).'
>>> too_large_detail(size=None, limit=1_048_576)["size_bytes"] is None
True
```

* **Return type:**
  [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)


# _autosummary/enlace.build.html.md

# enlace.build

Run and validate declarative app builds from `app.toml` `[build]`.

enlace owns the `[build]` *contract* (the schema in
[`enlace.base.BuildConfig`](_autosummary/enlace.base.html.md#enlace.base.BuildConfig)) so any deployer can rely on it, and
provides an explicit `enlace build` step that runs it. Builds never run at
request time — production should pre-build before the gateway starts. This
module is the small, dependency-free runner behind that step.

The runner shells out to whatever `install` / `build` commands the app
declares (npm, pnpm, vite, …). enlace does not assume a toolchain; it just
runs the argv the app provides, in the resolved working directory, with the
caller’s environment plus any injected overrides.

### Functions

| [`app_dir_of`](_autosummary/enlace.build.html.md#enlace.build.app_dir_of)(app)                                 | Best-effort resolution of an app's own directory.                    |
|--------------------------------------------------------------------------------------------------|----------------------------------------------------------------------|
| [`build_cwd`](_autosummary/enlace.build.html.md#enlace.build.build_cwd)(app)                                  | The directory build commands run from: `[build].cwd` or the app dir. |
| [`has_build`](_autosummary/enlace.build.html.md#enlace.build.has_build)(app)                                  | Whether the app declares a runnable build (a `build` command).       |
| [`run_build`](_autosummary/enlace.build.html.md#enlace.build.run_build)(app, \*[, extra_env, dry_run, check]) | Run an app's `install` (if any) then `build` commands.               |
| [`validate_build`](_autosummary/enlace.build.html.md#enlace.build.validate_build)(app)                             | Return human-readable problems with an app's `[build]` config.       |

### Classes

| [`BuildResult`](_autosummary/enlace.build.html.md#enlace.build.BuildResult)(app, cwd[, commands, ran, ...])   | Outcome of building one app.   |
|------------------------------------------------------------------------------------------------|--------------------------------|

### *class* enlace.build.BuildResult(app, cwd, commands=list(), ran=False, returncode=0)

Bases: [`object`](https://docs.python.org/3/builtins/functions.html#object)

Outcome of building one app.

### enlace.build.app_dir_of(app)

Best-effort resolution of an app’s own directory.

Used as the default build working directory when `[build].cwd` is not
set. Works for both container-discovered apps (`source_dir/name`) and
directly-discovered ones, and falls back to the entry module’s parent.

* **Return type:**
  [`Path`](https://docs.python.org/3/library/pathlib.html#pathlib.Path)

### enlace.build.build_cwd(app)

The directory build commands run from: `[build].cwd` or the app dir.

* **Return type:**
  [`Path`](https://docs.python.org/3/library/pathlib.html#pathlib.Path)

### enlace.build.has_build(app)

Whether the app declares a runnable build (a `build` command).

* **Return type:**
  [`bool`](https://docs.python.org/3/builtins/functions.html#bool)

### enlace.build.run_build(app, `*`, extra_env=None, dry_run=False, check=True)

Run an app’s `install` (if any) then `build` commands.

* **Parameters:**
  * **app** ([`AppConfig`](_autosummary/enlace.base.html.md#enlace.base.AppConfig)) – The app whose `[build]` section to run.
  * **extra_env** ([`Optional`](https://docs.python.org/3/library/typing.html#typing.Optional)[[`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`str`](https://docs.python.org/3/builtins/stdtypes.html#str)]]) – Values to overlay on the inherited environment (e.g. the
    deployer’s `VITE_API_BASE=/api/{name}`). enlace itself does not
    choose values; callers do.
  * **dry_run** ([`bool`](https://docs.python.org/3/builtins/functions.html#bool)) – Resolve and record the commands without executing them.
  * **check** ([`bool`](https://docs.python.org/3/builtins/functions.html#bool)) – Raise `subprocess.CalledProcessError` on nonzero exit.
* **Return type:**
  [`BuildResult`](_autosummary/enlace.build.html.md#enlace.build.BuildResult)
* **Returns:**
  A [`BuildResult`](_autosummary/enlace.build.html.md#enlace.build.BuildResult) describing what was (or would be) run.

### enlace.build.validate_build(app)

Return human-readable problems with an app’s `[build]` config.

Pure validation — never runs commands. Checks that the section, if
present, has a `build` command and that its working directory exists.

* **Return type:**
  [`list`](https://docs.python.org/3/builtins/stdtypes.html#list)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str)]


# _autosummary/enlace.compose.html.md

# enlace.compose

ASGI app composition for enlace.

Builds a single FastAPI application by mounting discovered sub-apps and applying
cross-cutting middleware. Handles lifespan cascading to mounted sub-apps
(Starlette does not do this natively).

Plugins:
: `build_backend` accepts a `plugins` argument — a sequence of callables
  `(parent: FastAPI, config: PlatformConfig) -> None` invoked once after
  sub-apps are mounted. `enlace_auth.plugin` is the canonical example:
  when installed, it adds auth, sessions, the admin dashboard, and per-user
  stores. enlace itself is auth-agnostic.
  <br/>
  `build_backend` publishes `parent.state.app_manifest_readers` (one live
  manifest reader per app) for plugins that build launcher items themselves;
  pass it to `refresh_updated_at` first.

### Functions

| [`build_backend`](_autosummary/enlace.compose.html.md#enlace.compose.build_backend)(config, \*[, plugins, ...])   | Compose all app backends into a single ASGI application.                |
|----------------------------------------------------------------------------------------------|-------------------------------------------------------------------------|
| [`build_launcher_item`](_autosummary/enlace.compose.html.md#enlace.compose.build_launcher_item)(app, config, overlay)   | Build one `/_apps` item: resolved metadata + launchability, for an app. |
| [`create_app`](_autosummary/enlace.compose.html.md#enlace.compose.create_app)()                                | App factory for Uvicorn's --factory flag.                               |
| [`refresh_updated_at`](_autosummary/enlace.compose.html.md#enlace.compose.refresh_updated_at)(app, readers)            | Re-stamp `app.updated_at` from its live manifest reader, if it has one. |

### Exceptions

| [`EnlaceConfigError`](_autosummary/enlace.compose.html.md#enlace.compose.EnlaceConfigError)   | Raised when platform configuration is unusable at startup.   |
|----------------------------------------------------------------------|--------------------------------------------------------------|

### *exception* enlace.compose.EnlaceConfigError

Bases: [`RuntimeError`](https://docs.python.org/3/builtins/exceptions.html#RuntimeError)

Raised when platform configuration is unusable at startup.

Distinct from `ValueError` / `RuntimeError` so callers and tests can
target this specific class.

### enlace.compose.build_backend(config, `*`, plugins=(), analytics_store=None)

Compose all app backends into a single ASGI application.

For each discovered app:

- mode=asgi, asgi_app: mount the ASGI object at the route prefix
- mode=asgi, functions: build an APIRouter with POST routes and include it
- mode=process/external: mount a reverse proxy at the route prefix
- mode=static: mount StaticFiles at the route prefix
- frontend_only (mode=asgi): skip (no backend to mount)

An asgi app that cannot be imported or loaded does not take the platform
down: a 500 stub is mounted in its place and the failure is reported in
the logs, `/_meta`, `/_apps` and `enlace doctor` (loud and local —
see [`enlace.degraded`](_autosummary/enlace.degraded.html.md#module-enlace.degraded)). `config.app_load_failure = "raise"`, or
`fail_hard = true` in an app’s app.toml, refuses to boot instead.
Platform configuration errors always refuse to boot.

* **Parameters:**
  * **config** ([`PlatformConfig`](_autosummary/enlace.base.html.md#enlace.base.PlatformConfig)) – Platform configuration with apps already discovered.
  * **plugins** ([`Sequence`](https://docs.python.org/3/library/typing.html#typing.Sequence)[[`Callable`](https://docs.python.org/3/library/typing.html#typing.Callable)[[`FastAPI`, [`PlatformConfig`](_autosummary/enlace.base.html.md#enlace.base.PlatformConfig)], [`None`](https://docs.python.org/3/builtins/constants.html#None)]]) – Compose-time plugins, e.g. `enlace_auth.plugin`.
  * **analytics_store** ([`Optional`](https://docs.python.org/3/library/typing.html#typing.Optional)[[`MutableMapping`](https://docs.python.org/3/library/typing.html#typing.MutableMapping)]) – Where page-view analytics go, for apps that opted in
    (any `MutableMapping[str, dict]`, e.g. a `dol` store). Default:
    JSON files under `[analytics].store_path`. See enlace.analytics.
* **Return type:**
  `FastAPI`
* **Returns:**
  A FastAPI application with all sub-apps mounted.

### enlace.compose.build_launcher_item(app, config, overlay)

Build one `/_apps` item: resolved metadata + launchability, for an app.

Public (unlike the `_`-helpers) so the `enlace_auth` plugin’s
metadata-edit endpoints can return the *identical* item shape after a
mutation — single source of truth for the item contract. `overlay` is the
app’s Tier-A record (`{}` if none).

The link fields (`route`, `launch_url`, `icon_url`) are percent-encoded
URLs (#75); `api_route` is the configured route as an identifier, decoded,
and must be passed through [`enlace.util.url_path()`](_autosummary/enlace.util.html.md#enlace.util.url_path) before use as a link.

* **Return type:**
  [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)

### enlace.compose.create_app()

App factory for Uvicorn’s –factory flag.

Loads platform config, discovers apps, checks conflicts,
and builds the composed backend.

Discovery *records* an app whose entry module fails to import rather than
raising, so `build_backend` can mount a 500 stub for that app alone
(see [`enlace.degraded`](_autosummary/enlace.degraded.html.md#module-enlace.degraded)). Platform configuration errors, including a
broken `ENLACE_PLUGINS` entry, still raise here.

Plugins are loaded from the `ENLACE_PLUGINS` env var: a comma-separated
list of `module:attribute` pairs, e.g.:

```default
ENLACE_PLUGINS=enlace_auth:plugin
```

Each resolved object must be a callable
`(parent: FastAPI, config: PlatformConfig) -> None`.

* **Return type:**
  `FastAPI`

### enlace.compose.refresh_updated_at(app, readers)

Re-stamp `app.updated_at` from its live manifest reader, if it has one.

*readers* maps app names to objects with a `current() -> DeployManifest`
method: `parent.state.app_manifest_readers`, which `build_backend` sets
(one mtime-cached reader per app manifest). `GET /_apps` calls this for
each listed app; a plugin that builds a launcher item itself (the
`enlace_auth` metadata edit) calls it first, so its item carries the date
in the file, not the date the last listing stamped (#87). An app without a
reader, or no readers at all, keeps its current stamp, and so does one whose
manifest cannot be read right now (corrupt or half-written): a known date is
not replaced by “unknown” over a read error.

* **Return type:**
  [`None`](https://docs.python.org/3/builtins/constants.html#None)


# _autosummary/enlace.data_mounts.html.md

# enlace.data_mounts

Read-only data directories served under an app’s route (app.toml `[data_mounts]`).

A static app often needs big files that are *data*, not build output (model weights,
a sample bank). The “app directory = code + build output” rule keeps them out of
`frontend_dir`, so they live elsewhere on the machine and are declared here:

```default
[data_mounts]
models = "~/.local/share/myapp/models"                       # /{name}/models/...
samples = "${MYAPP_SAMPLES_DIR:-~/.local/share/samples/www}"
```

Each key is a sub-path under the app’s route; each value a directory, with `~` and
`${VAR}` / `${VAR:-default}` expanded, a relative one taken from the app’s own
directory. The mount sits under the app’s route, so whatever gate guards the app
guards its data. It is read-only (`GET`/`HEAD`), lists no directory, follows no
symlink out of its root, answers `Range`, and is `Cache-Control: private` so a
shared cache never keeps a gated file. It is mounted before the app’s SPA fallback,
so a missing file is a `404`, never `index.html`; a missing directory is a
`404` too (reported by `enlace doctor`), never a crash.

### Module Attributes

| [`DFLT_DATA_CACHE_CONTROL`](_autosummary/enlace.data_mounts.html.md#enlace.data_mounts.DFLT_DATA_CACHE_CONTROL)   | long, but `private` (the app may be gated).   |
|----------------------------------------------------------------------------|-----------------------------------------------|

### Functions

| [`data_mount_prefix`](_autosummary/enlace.data_mounts.html.md#enlace.data_mounts.data_mount_prefix)(app)                     | Where *app*'s data mounts hang: its page route (`route_prefix` if static).   |
|---------------------------------------------------------------------------------------------|------------------------------------------------------------------------------|
| [`expand_directory`](_autosummary/enlace.data_mounts.html.md#enlace.data_mounts.expand_directory)(raw, \*[, base, environ]) | Expand `${VAR}`, `${VAR:-default}` and `~`; make relative paths absolute.    |
| [`resolve_data_mounts`](_autosummary/enlace.data_mounts.html.md#enlace.data_mounts.resolve_data_mounts)(app, \*[, environ])    | `{sub-path: directory}` of *app*'s data mounts, expanded.                    |
| [`validate_data_mounts`](_autosummary/enlace.data_mounts.html.md#enlace.data_mounts.validate_data_mounts)(value)                | Check a `[data_mounts]` table: `{sub-path: directory}`.                      |

### Classes

| [`DataFiles`](_autosummary/enlace.data_mounts.html.md#enlace.data_mounts.DataFiles)(directory, \*[, cache_control])   | `StaticFiles` for a data directory: no HTML, no listing, private caching.   |
|----------------------------------------------------------------------------------------------|-----------------------------------------------------------------------------|

### enlace.data_mounts.DFLT_DATA_CACHE_CONTROL *= 'private, max-age=86400'*

long, but `private` (the app may be gated).

* **Type:**
  `Cache-Control` of a data answer

### *class* enlace.data_mounts.DataFiles(directory, `*`, cache_control='private, max-age=86400')

Bases: `StaticFiles`

`StaticFiles` for a data directory: no HTML, no listing, private caching.

#### *async* check_config()

Skip Starlette’s one-off check: a missing directory is a 404, not a crash.

* **Return type:**
  [`None`](https://docs.python.org/3/builtins/constants.html#None)

### enlace.data_mounts.data_mount_prefix(app)

Where *app*’s data mounts hang: its page route (`route_prefix` if static).

* **Return type:**
  [`str`](https://docs.python.org/3/builtins/stdtypes.html#str)

### enlace.data_mounts.expand_directory(raw, `*`, base=None, environ=None)

Expand `${VAR}`, `${VAR:-default}` and `~`; make relative paths absolute.

An unset `${VAR}` with no default expands to nothing, so the path is wrong
rather than silently somewhere else.

```pycon
>>> expand_directory("${NOPE:-/srv/d}", environ={}).as_posix()
'/srv/d'
>>> expand_directory("${A}/x", environ={"A": "/a"}).as_posix()
'/a/x'
```

* **Return type:**
  [`Path`](https://docs.python.org/3/library/pathlib.html#pathlib.Path)

### enlace.data_mounts.resolve_data_mounts(app, `*`, environ=None)

`{sub-path: directory}` of *app*’s data mounts, expanded.

* **Return type:**
  [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`Path`](https://docs.python.org/3/library/pathlib.html#pathlib.Path)]

### enlace.data_mounts.validate_data_mounts(value)

Check a `[data_mounts]` table: `{sub-path: directory}`.

```pycon
>>> validate_data_mounts({"models": "~/m"})
{'models': '~/m'}
>>> validate_data_mounts({"../x": "/d"})
Traceback (most recent call last):
...
ValueError: data_mounts key '../x' must be a plain sub-path like 'models' or 'a/b'
```

* **Return type:**
  [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`str`](https://docs.python.org/3/builtins/stdtypes.html#str)]


# _autosummary/enlace.data_serve.html.md

# enlace.data_serve

Serve a subfolder of an app’s data root read-only (app.toml `[data]`).

An app whose server side only hands out files from its data folder (an index
and the images it points at, a routine’s folder of media) declares it instead
of carrying a FastAPI route:

```default
[data]
root = "myapp"            # ~/.local/share/myapp (default: the app's name)
serve = ["spaces"]        # GET /api/myapp/spaces/<path> -> <root>/spaces/<path>
listing = false           # true: GET /api/myapp/spaces/ answers a JSON listing
```

`root` is a plain name (under `$XDG_DATA_HOME`, else `~/.local/share`) or
a path (`~`, `${VAR}` and `${VAR:-default}` expand; it must end up
absolute). Each `serve` entry is a plain sub-path of it.

The route sits under the app’s `route_prefix`, so whatever gate guards the
app guards its files (enlace core enforces nothing: the auth plugin’s gate
matches the prefix). It is read-only (`GET`/`HEAD`), follows no symlink
out of its folder, refuses `..` and any hidden file or folder (a segment
starting with `.`, also through a link), takes the content type from the
extension, answers `Range`, and is always `Cache-Control: private` so a
shared cache never keeps a gated file. A missing file or folder is a `404`,
never a crash. The listing, when on, names files and folders (never hidden
ones, never a link that leaves the folder or points at a hidden entry; at most
1000, then `truncated`) with the size of each file.

```pycon
>>> AppDataConfig(root="myapp", serve=["spaces"]).serve
['spaces']
```

### Module Attributes

| [`MAX_LISTING`](_autosummary/enlace.data_serve.html.md#enlace.data_serve.MAX_LISTING)           | The most entries one listing names; more are cut and flagged `truncated`.   |
|------------------------------------------------------------------------|-----------------------------------------------------------------------------|
| [`LISTING_CACHE_CONTROL`](_autosummary/enlace.data_serve.html.md#enlace.data_serve.LISTING_CACHE_CONTROL) | always revalidated, so a revoked grant shows at once.                       |

### Functions

| [`data_root`](_autosummary/enlace.data_serve.html.md#enlace.data_serve.data_root)(app, \*[, environ])      | The directory of *app*'s data root (`[data] root`, else the app's name).   |
|-------------------------------------------------------------------------------------|----------------------------------------------------------------------------|
| [`serve_prefix`](_autosummary/enlace.data_serve.html.md#enlace.data_serve.serve_prefix)(app)                  | Where the served folders hang: the app's API route.                        |
| [`served_folders`](_autosummary/enlace.data_serve.html.md#enlace.data_serve.served_folders)(app, \*[, environ]) | `{sub-path: directory}` of what *app* serves from its data root.           |

### Classes

| [`AppDataConfig`](_autosummary/enlace.data_serve.html.md#enlace.data_serve.AppDataConfig)(\*[, root, serve, listing, ...])   | An app's `[data]` table in `app.toml`.                                                                                 |
|---------------------------------------------------------------------------------------------------|------------------------------------------------------------------------------------------------------------------------|
| [`ServedFiles`](_autosummary/enlace.data_serve.html.md#enlace.data_serve.ServedFiles)(directory, \*[, listing, ...])       | [`DataFiles`](_autosummary/enlace.data_mounts.html.md#enlace.data_mounts.DataFiles) that hides dotfiles, can list. |

### *class* enlace.data_serve.AppDataConfig(\*, root='', serve=<factory>, listing=False, dirs=<factory>, runtime_dirs=<factory>)

Bases: `BaseModel`

An app’s `[data]` table in `app.toml`. Strict: a typo fails discovery.

#### model_config *: [ClassVar](https://docs.python.org/3/library/typing.html#typing.ClassVar)[ConfigDict]* *= {'extra': 'forbid'}*

Configuration for the model, should be a dictionary conforming to [`ConfigDict`][pydantic.config.ConfigDict].

### enlace.data_serve.LISTING_CACHE_CONTROL *= 'private, no-cache'*

always revalidated, so a revoked grant shows at once.

* **Type:**
  Header of a listing

### enlace.data_serve.MAX_LISTING *= 1000*

The most entries one listing names; more are cut and flagged `truncated`.

### *class* enlace.data_serve.ServedFiles(directory, `*`, listing=False, cache_control='private, max-age=86400')

Bases: [`DataFiles`](_autosummary/enlace.data_mounts.html.md#enlace.data_mounts.DataFiles)

[`DataFiles`](_autosummary/enlace.data_mounts.html.md#enlace.data_mounts.DataFiles) that hides dotfiles, can list.

#### *async* get_response(path, scope)

Returns an HTTP response, given the incoming path, method and request headers.

* **Return type:**
  `Response`

### enlace.data_serve.data_root(app, `*`, environ=None)

The directory of *app*’s data root (`[data] root`, else the app’s name).

* **Return type:**
  [`Path`](https://docs.python.org/3/library/pathlib.html#pathlib.Path)

### enlace.data_serve.serve_prefix(app)

Where the served folders hang: the app’s API route.

* **Return type:**
  [`str`](https://docs.python.org/3/builtins/stdtypes.html#str)

### enlace.data_serve.served_folders(app, `*`, environ=None)

`{sub-path: directory}` of what *app* serves from its data root.

* **Return type:**
  [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`Path`](https://docs.python.org/3/library/pathlib.html#pathlib.Path)]


# _autosummary/enlace.degraded.html.md

# enlace.degraded

Loud-and-local app-load failures: a 500 stub for the one app that broke.

An `asgi`-mode app is mounted by *importing* it, in the gateway’s own process.
Before this module, one app whose import raised took every worker down with it,
and every app on the platform answered 502. Now [`load_or_stub()`](_autosummary/enlace.degraded.html.md#enlace.degraded.load_or_stub) contains
that failure to the app: the app’s route prefix answers 500 naming the app and
the exception class, and the other apps serve.

A stub is **not** a degraded success. It is as loud as the crash-loop it
replaces, only not as wide. Every stub is reported in four places, all fed by
the same `AppConfig.import_error` record:

- the logs: one ERROR line with the traceback per stubbed app, at boot;
- `/_meta`: the platform payload gains `degraded_apps`, and the app’s own
  `/_meta` gains `degraded` (see [`degraded_apps()`](_autosummary/enlace.degraded.html.md#enlace.degraded.degraded_apps));
- `/_apps`: the app is listed with `degraded: true` and is not launchable;
- `enlace doctor`: a FAIL check per stubbed app, read from the live
  gateway’s `/_meta`, so a failure only the server’s own identity hits (a
  file only it cannot read) is still reported.

What is contained is narrow on purpose: an `asgi`-mode app’s import, the
detection and loading of its sub-app, and its lifespan startup
([`enter_lifespan_or_stub()`](_autosummary/enlace.degraded.html.md#enlace.degraded.enter_lifespan_or_stub)). Platform configuration errors (a bad
`platform.toml`, an unknown `landing_app`, route conflicts, a plugin that
refuses its configuration) still refuse to boot, as do an app with
`fail_hard = true` in its app.toml, and every app when the platform sets
`app_load_failure = "raise"`. The decision and its reasons are recorded
in `misc/docs/decisions/0001-loud-and-local-app-load-failures.md`.

### Module Attributes

| [`STUB_STATUS`](_autosummary/enlace.degraded.html.md#enlace.degraded.STUB_STATUS)       | Status the stub answers every HTTP request with.                                                        |
|--------------------------------------------------------------------|---------------------------------------------------------------------------------------------------------|
| [`STUB_HEADER`](_autosummary/enlace.degraded.html.md#enlace.degraded.STUB_HEADER)       | Response header naming the condition, so a log line or a probe can tell a stub's 500 from an app's own. |
| [`DEGRADED_APPS_KEY`](_autosummary/enlace.degraded.html.md#enlace.degraded.DEGRADED_APPS_KEY) | Platform `/_meta` key listing stubbed apps.                                                             |
| [`DEGRADED_KEY`](_autosummary/enlace.degraded.html.md#enlace.degraded.DEGRADED_KEY)      | Per-app `/_meta` and `/_apps` key flagging a stubbed app.                                               |
| [`CONTAINED_MODES`](_autosummary/enlace.degraded.html.md#enlace.degraded.CONTAINED_MODES)   | Modes whose load failures are contained.                                                                |

### Functions

| [`degraded_apps`](_autosummary/enlace.degraded.html.md#enlace.degraded.degraded_apps)(config)                          | The apps that failed to load, by name, with their public summary.          |
|-------------------------------------------------------------------------------------------------|----------------------------------------------------------------------------|
| [`enter_lifespan_or_stub`](_autosummary/enlace.degraded.html.md#enlace.degraded.enter_lifespan_or_stub)(stack, mount, app, ...) | Start `app`'s lifespan, register its shutdown on `stack`; stub on failure. |
| [`load_or_stub`](_autosummary/enlace.degraded.html.md#enlace.degraded.load_or_stub)(strategy, app, platform)          | Return `app`'s ASGI sub-app, or a stub when an asgi app cannot load.       |
| [`record_or_raise`](_autosummary/enlace.degraded.html.md#enlace.degraded.record_or_raise)(exc, app, platform)            | Record a compose-time load failure on `app`, or re-raise it.               |
| [`refuse_to_boot_if_required`](_autosummary/enlace.degraded.html.md#enlace.degraded.refuse_to_boot_if_required)(platform)           | Raise the first recorded load failure the configuration says not to stub.  |

### Classes

| [`UnavailableApp`](_autosummary/enlace.degraded.html.md#enlace.degraded.UnavailableApp)(app_name, exception_type)   | Pure-ASGI stub standing in for an app that failed to load.   |
|---------------------------------------------------------------------------------------------|--------------------------------------------------------------|

### Exceptions

| [`EnlaceAppLoadError`](_autosummary/enlace.degraded.html.md#enlace.degraded.EnlaceAppLoadError)   | An app could not be loaded and its configuration says not to stub it.   |
|-----------------------------------------------------------------------|-------------------------------------------------------------------------|

### enlace.degraded.CONTAINED_MODES *= frozenset({'asgi'})*

Modes whose load failures are contained. Only `asgi` imports app code
into the gateway; every other mode’s `make_asgi` failure is configuration.

### enlace.degraded.DEGRADED_APPS_KEY *= 'degraded_apps'*

Platform `/_meta` key listing stubbed apps. Present only when one is, so a
healthy `/_meta` stays quiet (the same convention as `manifest_error`).

### enlace.degraded.DEGRADED_KEY *= 'degraded'*

Per-app `/_meta` and `/_apps` key flagging a stubbed app.

### *exception* enlace.degraded.EnlaceAppLoadError

Bases: [`RuntimeError`](https://docs.python.org/3/builtins/exceptions.html#RuntimeError)

An app could not be loaded and its configuration says not to stub it.

Raised only when the original exception is not available to re-raise
(an `AppImportError` built by hand rather than from an exception).

### enlace.degraded.STUB_HEADER *= 'x-enlace-app-status'*

Response header naming the condition, so a log line or a probe can tell a
stub’s 500 from an app’s own.

### enlace.degraded.STUB_STATUS *= 500*

Status the stub answers every HTTP request with.

### *class* enlace.degraded.UnavailableApp(app_name, exception_type)

Bases: [`object`](https://docs.python.org/3/builtins/functions.html#object)

Pure-ASGI stub standing in for an app that failed to load.

Every HTTP request answers 500 with a short plain-text body naming the app
and the exception *class* — never the message or a traceback, which can
carry server paths and is logged instead. A websocket handshake is refused
(a close before accept: uvicorn answers it as an HTTP 403; the ASGI close
code is 1011). It has no `router`, so the gateway’s lifespan cascade
passes it by.

### enlace.degraded.degraded_apps(config)

The apps that failed to load, by name, with their public summary.

```pycon
>>> degraded_apps(PlatformConfig())
{}
```

* **Return type:**
  [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`str`](https://docs.python.org/3/builtins/stdtypes.html#str)]]

### *async* enlace.degraded.enter_lifespan_or_stub(stack, mount, app, platform)

Start `app`’s lifespan, register its shutdown on `stack`; stub on failure.

`mount` is the wrapper the app is mounted through (anything with an
`app` attribute holding the sub-app). On a startup failure of an asgi
app, its `app` is swapped for an [`UnavailableApp`](_autosummary/enlace.degraded.html.md#enlace.degraded.UnavailableApp) — the route
stays, now answering 500 — and the failure is recorded (`stage =
"lifespan"`) and logged, so `/_meta`, `/_apps` and the doctor report
it like any other stub. The failed lifespan’s shutdown is not run (it never
started).

The shutdown is registered as a plain callback, not with
`enter_async_context`: an exit stack hands an in-flight exception to every
context it unwinds, and an `asynccontextmanager` lifespan would have it
thrown in at its `yield`, skipping its own cleanup. So when the gateway’s
startup aborts (`fail_hard`) or another app’s shutdown raises, the apps
that did start still shut down normally.

Returns the state the lifespan yielded (a dict), or `None`, so the caller
can expose it as request state as Starlette would for a top-level app.

`fail_hard`, `app_load_failure = "raise"` and non-asgi modes re-raise,
which aborts the gateway’s startup.

* **Return type:**
  [`Optional`](https://docs.python.org/3/library/typing.html#typing.Optional)[[`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)]

### enlace.degraded.load_or_stub(strategy, app, platform)

Return `app`’s ASGI sub-app, or a stub when an asgi app cannot load.

An app that discovery already recorded as un-importable is not imported a
second time. A contained compose-time failure is recorded on `app`
(mutated in place, like `updated_at`) so every reporting surface reads
the same record. A failure that must not be contained is re-raised with its
original traceback.

* **Return type:**
  [`Optional`](https://docs.python.org/3/library/typing.html#typing.Optional)[[`Any`](https://docs.python.org/3/library/typing.html#typing.Any)]

### enlace.degraded.record_or_raise(exc, app, platform)

Record a compose-time load failure on `app`, or re-raise it.

For loads that happen beside the app’s own (its package page, see
[`enlace.package_page`](_autosummary/enlace.package_page.html.md#module-enlace.package_page)): those import code into the gateway whatever
the app’s mode, so they are contained in every mode. `fail_hard` and
`app_load_failure = "raise"` still re-raise. A recorded failure makes
[`load_or_stub()`](_autosummary/enlace.degraded.html.md#enlace.degraded.load_or_stub) serve the stub in the app’s place.

* **Return type:**
  [`None`](https://docs.python.org/3/builtins/constants.html#None)

### enlace.degraded.refuse_to_boot_if_required(platform)

Raise the first recorded load failure the configuration says not to stub.

For callers that act on a discovered config *before* `build_backend` runs
— `enlace serve` spawns process-mode children and a supervised gateway —
so `fail_hard` and `app_load_failure = "raise"` still stop everything
up front, as they did when discovery raised.

* **Return type:**
  [`None`](https://docs.python.org/3/builtins/constants.html#None)


# _autosummary/enlace.diagnose.html.md

# enlace.diagnose

Diagnose app compatibility with enlace.

Scans an app directory for patterns that would prevent or complicate mounting
under the enlace multi-app platform. Reports issues at three severity levels
(CRITICAL, MEDIUM, LOW) with specific file locations, explanations, and
suggested fixes.

Usage:

```default
from enlace.diagnose import diagnose_app
report = diagnose_app("/path/to/my_app")
print(report)
```

Or from the CLI:

```default
enlace diagnose /path/to/my_app
enlace diagnose /path/to/my_app --json
```

### Functions

| [`diagnose_app`](_autosummary/enlace.diagnose.html.md#enlace.diagnose.diagnose_app)(app_dir, \*[, app_name])            | Diagnose an app directory for enlace compatibility.                       |
|---------------------------------------------------------------------------------------------------|---------------------------------------------------------------------------|
| [`iter_diagnosers`](_autosummary/enlace.diagnose.html.md#enlace.diagnose.iter_diagnosers)()                                | All registered plugin diagnosers (after a lazy entry-point scan).         |
| [`register_diagnoser`](_autosummary/enlace.diagnose.html.md#enlace.diagnose.register_diagnoser)(fn)                           | Register a plugin diagnoser `(app_dir, report) -> None`.                  |
| [`shadowed_module`](_autosummary/enlace.diagnose.html.md#enlace.diagnose.shadowed_module)(directory, \*[, search_path])    | Where a module importable under *directory*'s name lives, if not in it.   |
| [`shadowing_warning`](_autosummary/enlace.diagnose.html.md#enlace.diagnose.shadowing_warning)(directory, app_names, \*, ...) | The one-line warning for a source dir whose name is an importable module. |

### Classes

| [`Category`](_autosummary/enlace.diagnose.html.md#enlace.diagnose.Category)(\*values)                         | Issue categories.                                    |
|---------------------------------------------------------------------------------------------|------------------------------------------------------|
| [`DiagnosticReport`](_autosummary/enlace.diagnose.html.md#enlace.diagnose.DiagnosticReport)(app_dir, app_name[, ...]) | Full diagnostic report for an app directory.         |
| [`Issue`](_autosummary/enlace.diagnose.html.md#enlace.diagnose.Issue)(severity, category, summary[, ...])  | A single compatibility issue found during diagnosis. |
| [`Severity`](_autosummary/enlace.diagnose.html.md#enlace.diagnose.Severity)(\*values)                         | Issue severity levels.                               |

### *class* enlace.diagnose.Category(\*values)

Bases: [`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`Enum`](https://docs.python.org/3/library/enum.html#enum.Enum)

Issue categories.

### *class* enlace.diagnose.DiagnosticReport(app_dir, app_name, issues=list(), has_backend=False, has_frontend=False, backend_framework='', frontend_framework='', entry_point=None)

Bases: [`object`](https://docs.python.org/3/builtins/functions.html#object)

Full diagnostic report for an app directory.

#### format_text()

Human-readable formatted report.

* **Return type:**
  [`str`](https://docs.python.org/3/builtins/stdtypes.html#str)

#### *property* is_enlaceable *: [bool](https://docs.python.org/3/builtins/functions.html#bool)*

True if no CRITICAL issues were found.

### *class* enlace.diagnose.Issue(severity, category, summary, file_path=None, line_number=None, detail='', suggestion='', breaks_standalone=False)

Bases: [`object`](https://docs.python.org/3/builtins/functions.html#object)

A single compatibility issue found during diagnosis.

`category` is a `Category` for built-in checks, but plugin diagnosers
(registered via the `enlace.diagnosers` entry-point group) may pass a
plain string category — the report renders both.

### *class* enlace.diagnose.Severity(\*values)

Bases: [`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`Enum`](https://docs.python.org/3/library/enum.html#enum.Enum)

Issue severity levels.

### enlace.diagnose.diagnose_app(app_dir, `*`, app_name='')

Diagnose an app directory for enlace compatibility.

Scans for hardcoded URLs, CORS middleware, SSR requirements, missing
entry points, and other patterns that prevent or complicate mounting
under the enlace platform. Plugin diagnosers registered via the
`enlace.diagnosers` entry-point group run after the built-in checks.

* **Parameters:**
  * **app_dir** – Path to the app directory to diagnose.
  * **app_name** ([`str`](https://docs.python.org/3/builtins/stdtypes.html#str)) – Override app name (defaults to directory name).
* **Return type:**
  [`DiagnosticReport`](_autosummary/enlace.diagnose.html.md#enlace.diagnose.DiagnosticReport)
* **Returns:**
  DiagnosticReport with all findings.

### enlace.diagnose.iter_diagnosers()

All registered plugin diagnosers (after a lazy entry-point scan).

* **Return type:**
  [`list`](https://docs.python.org/3/builtins/stdtypes.html#list)[[`Callable`](https://docs.python.org/3/library/typing.html#typing.Callable)[[[`Path`](https://docs.python.org/3/library/pathlib.html#pathlib.Path), [`DiagnosticReport`](_autosummary/enlace.diagnose.html.md#enlace.diagnose.DiagnosticReport)], [`None`](https://docs.python.org/3/builtins/constants.html#None)]]

### enlace.diagnose.register_diagnoser(fn)

Register a plugin diagnoser `(app_dir, report) -> None`.

Idempotent: registering the same callable twice is a no-op.

* **Return type:**
  [`None`](https://docs.python.org/3/builtins/constants.html#None)

### enlace.diagnose.shadowed_module(directory, `*`, search_path=None)

Where a module importable under *directory*’s name lives, if not in it.

enlace imports an app as `<source dir>.<app dir>.server`, with the source
dir’s parent on `sys.path`: the *source dir* (the apps container, or the
parent of an app listed in `app_dirs`) is the top-level package. When that
directory is named like an installed or standard-library module (an app kept
in a checkout named after the package it fronts, `foo/studio/`), the regular
package wins and `foo.studio` is not found; with an `__init__.py` the
directory shadows the package for the whole process instead, breaking every
app that imports it. Returns the other module’s origin (a path, or
`"built-in"`), or `None` when the name is free. *search_path* defaults to
`sys.path` minus *directory*’s parent; namespace packages (directories with
no `__init__.py`) merge with it and are ignored.

```pycon
>>> import tempfile, pathlib
>>> with tempfile.TemporaryDirectory() as d:
...     shadowed_module(pathlib.Path(d) / "json") is not None
...     shadowed_module(pathlib.Path(d) / "my_unique_dir_xyz") is None
True
True
```

* **Return type:**
  [`Optional`](https://docs.python.org/3/library/typing.html#typing.Optional)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str)]

### enlace.diagnose.shadowing_warning(directory, app_names, `*`, origin)

The one-line warning for a source dir whose name is an importable module.

* **Return type:**
  [`str`](https://docs.python.org/3/builtins/stdtypes.html#str)


# _autosummary/enlace.discover.html.md

# enlace.discover

Convention-based app discovery for enlace.

Walks an apps directory, discovers backend entry points and frontend assets,
detects app types, loads per-app TOML overrides, and returns validated AppConfig
objects with provenance tracking.

Discovering an `asgi`-mode app *imports* its entry module, so a single broken
app can take discovery down — and every CLI verb discovers first. The
`on_import_error` policy (`"raise"`, the default and historical behaviour,
or `"record"`) decides which happens: booting must still refuse a broken app,
but the diagnostic verbs need to survive one in order to report it. See
[`discover_apps()`](_autosummary/enlace.discover.html.md#enlace.discover.discover_apps).

### Functions

| [`discover_apps`](_autosummary/enlace.discover.html.md#enlace.discover.discover_apps)([config, on_import_error])   | High-level discovery: load config, discover apps, check conflicts.   |
|---------------------------------------------------------------------------------------------|----------------------------------------------------------------------|
| [`forget_partial_imports`](_autosummary/enlace.discover.html.md#enlace.discover.forget_partial_imports)(module_name)        | On a failed import of `module_name`, unload what it left behind.     |

### Classes

| [`AppDiscoverer`](_autosummary/enlace.discover.html.md#enlace.discover.AppDiscoverer)(\*args, \*\*kwargs)        | Protocol for app discovery strategies.    |
|-------------------------------------------------------------------------------------------|-------------------------------------------|
| [`ConventionDiscoverer`](_autosummary/enlace.discover.html.md#enlace.discover.ConventionDiscoverer)([conventions, ...]) | Discovers apps by filesystem conventions. |

### *class* enlace.discover.AppDiscoverer(\*args, \*\*kwargs)

Bases: [`Protocol`](https://docs.python.org/3/library/typing.html#typing.Protocol)

Protocol for app discovery strategies.

### *class* enlace.discover.ConventionDiscoverer(conventions=None, `*`, on_import_error='raise')

Bases: [`object`](https://docs.python.org/3/builtins/functions.html#object)

Discovers apps by filesystem conventions.

Walks the apps directory, finds entry points, detects app types,
loads TOML overrides, and returns validated AppConfig objects.

* **Parameters:**
  * **conventions** ([`Optional`](https://docs.python.org/3/library/typing.html#typing.Optional)[[`ConventionsConfig`](_autosummary/enlace.base.html.md#enlace.base.ConventionsConfig)]) – Meta-conventions controlling discovery behavior.
  * **on_import_error** ([`Literal`](https://docs.python.org/3/library/typing.html#typing.Literal)[`'raise'`, `'record'`]) – What to do when an app’s entry module fails to
    import. `"raise"` (default) propagates, as it always has;
    `"record"` stores an `AppImportError` on the app’s config
    and carries on with the remaining apps.

#### discover(apps_dir)

Discover all apps in the given directory.

* **Parameters:**
  **apps_dir** ([`Path`](https://docs.python.org/3/library/pathlib.html#pathlib.Path)) – Path to the directory containing app subdirectories.
* **Return type:**
  [`list`](https://docs.python.org/3/builtins/stdtypes.html#list)[[`AppConfig`](_autosummary/enlace.base.html.md#enlace.base.AppConfig)]
* **Returns:**
  List of AppConfig objects, sorted by name.

#### discover_app_dir(app_dir)

Discover a single directory that IS the app itself.

Unlike discover(), which walks children of a container directory,
this treats app_dir itself as the app directory.

* **Parameters:**
  **app_dir** ([`Path`](https://docs.python.org/3/library/pathlib.html#pathlib.Path)) – Path to the app directory (the directory IS the app).
* **Return type:**
  [`Optional`](https://docs.python.org/3/library/typing.html#typing.Optional)[[`AppConfig`](_autosummary/enlace.base.html.md#enlace.base.AppConfig)]
* **Returns:**
  AppConfig if the directory is a valid app, None otherwise.

### enlace.discover.discover_apps(config=None, `*`, on_import_error='raise')

High-level discovery: load config, discover apps, check conflicts.

Iterates over all configured source directories:

- `config.apps_dirs`: container directories (walk children)
- `config.app_dirs`: individual app directories (discover directly)

* **Parameters:**
  * **config** ([`Optional`](https://docs.python.org/3/library/typing.html#typing.Optional)[[`PlatformConfig`](_autosummary/enlace.base.html.md#enlace.base.PlatformConfig)]) – Platform configuration. If None, loads from platform.toml.
  * **on_import_error** ([`Literal`](https://docs.python.org/3/library/typing.html#typing.Literal)[`'raise'`, `'record'`]) – What to do when an `asgi`-mode app’s entry module
    fails to import. `"raise"` (default) propagates, exactly as
    before this argument existed — what `serve` and `build_backend`
    want, because a gateway must not boot pretending an app is fine.
    `"record"` records the failure on that app’s `AppConfig`
    (`import_error`) and keeps discovering, so a diagnostic caller
    can *report* the broken app alongside the healthy ones instead of
    dying on it.
* **Return type:**
  [`PlatformConfig`](_autosummary/enlace.base.html.md#enlace.base.PlatformConfig)
* **Returns:**
  PlatformConfig with apps populated.
* **Raises:**
  [**RuntimeError**](https://docs.python.org/3/builtins/exceptions.html#RuntimeError) – If name or route conflicts are detected.

### enlace.discover.forget_partial_imports(module_name)

On a failed import of `module_name`, unload what it left behind.

Python drops the failing module itself from `sys.modules` but keeps every
module that imported successfully before the failure — an app’s
`helpers.py` loaded by a `server.py` that then raised stays cached,
half-initialised by intent if not in fact. Only modules that are *new* since
the attempt began *and* live inside the entry module’s own package are
dropped: a third-party library the app pulled in may already be referenced
elsewhere (and a C extension cannot be loaded twice), so it is left alone.

Side effects outside `sys.modules` (environment variables, monkeypatches,
registries) cannot be undone from here. The ADR on loud-and-local failures
says so, and points at `mode = "process"` for real isolation.


# _autosummary/enlace.doctor.html.md

# enlace.doctor

Post-deploy smoke checks for a running enlace gateway.

Complements `enlace check` (static config validation) by probing a live
gateway over HTTP. Catches silent-degradation failures that static analysis
can’t — the incident that motivated this (i2mint/enlace#11) was a gateway
booting cleanly with auth un-mounted because the signing key was missing at
startup; auth-specific checks for that scenario live in
`enlace_auth.diagnostics`.

Design:

- Pure stdlib `urllib` for HTTP. No new deps; this must work in minimal
  deploy venvs.
- Every check is a `Check(name, status, detail)`. The runner collects all
  of them and returns a `Report` so callers can emit pretty text OR JSON.
- `detail` is a short human-readable string. Structured payloads go in
  `extra` (dict) so `--json` consumers don’t re-parse prose.
- An app enlace could not even import is reported as a `FAIL` check, not as
  a traceback — see `_check_app_imports` and `discover_apps`’
  `on_import_error`. A health tool that dies on the failure it exists to
  detect reports nothing about the thirty apps that are fine.
- An app the *running* gateway could not load is serving a 500 stub
  ([`enlace.degraded`](_autosummary/enlace.degraded.html.md#module-enlace.degraded)); `_check_live_meta` reads the live
  `/_meta` and FAILs once per stubbed app. That is the gateway’s own
  answer, so it also catches a failure only the server’s identity hits
  (a file the service user cannot read) that the doctor’s local discovery
  would not reproduce.
- Plugins can supply extra static or HTTP probes via `extra_static_checks`
  and `extra_http_checks` on `run_doctor`. Those are also discovered
  automatically from the plugins the platform is configured to load — see
  `discover_plugin_checks()`. A check nobody runs is not a check, and the
  > hand-wiring alternative meant a plugin could ship a correct diagnosis of its
  > own failure mode that never once executed.

### Functions

| [`run_doctor`](_autosummary/enlace.doctor.html.md#enlace.doctor.run_doctor)(config, \*[, base_url, timeout, ...])   | Run all checks and return a `Report`.   |
|-----------------------------------------------------------------------------------------------------|-----------------------------------------|

### Classes

| [`Check`](_autosummary/enlace.doctor.html.md#enlace.doctor.Check)(name, status[, detail, extra])     | Result of a single probe.                   |
|-------------------------------------------------------------------------------------------|---------------------------------------------|
| [`Report`](_autosummary/enlace.doctor.html.md#enlace.doctor.Report)(base_url[, checks, envfile, ...]) | Aggregate report for one run of the doctor. |

### *class* enlace.doctor.Check(name, status, detail='', extra=dict())

Bases: [`object`](https://docs.python.org/3/builtins/functions.html#object)

Result of a single probe.

### *class* enlace.doctor.Report(base_url, checks=list(), envfile=None, envfile_status='')

Bases: [`object`](https://docs.python.org/3/builtins/functions.html#object)

Aggregate report for one run of the doctor.

#### format_text()

Pretty-print as a human-readable report.

* **Return type:**
  [`str`](https://docs.python.org/3/builtins/stdtypes.html#str)

#### *property* ok *: [bool](https://docs.python.org/3/builtins/functions.html#bool)*

True iff no check failed. Warnings don’t flip the result.

### enlace.doctor.run_doctor(config, `*`, base_url=None, timeout=5.0, app_filter=None, include_env_checks=True, extra_static_checks=(), extra_http_checks=())

Run all checks and return a `Report`.

* **Parameters:**
  * **config** ([`PlatformConfig`](_autosummary/enlace.base.html.md#enlace.base.PlatformConfig)) – Platform config to check against.
  * **base_url** ([`Optional`](https://docs.python.org/3/library/typing.html#typing.Optional)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str)]) – When set, HTTP probes are run against this URL. When
    unset, only static checks run.
  * **timeout** ([`float`](https://docs.python.org/3/builtins/functions.html#float)) – Per-request timeout for HTTP probes.
  * **app_filter** ([`Optional`](https://docs.python.org/3/library/typing.html#typing.Optional)[[`Iterable`](https://docs.python.org/3/library/typing.html#typing.Iterable)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str)]]) – If given, only probe these app names (static checks
    still run across all apps).
  * **include_env_checks** ([`bool`](https://docs.python.org/3/builtins/functions.html#bool)) – Forwarded to `extra_static_checks` callbacks
    via `config` (those that read env vars should respect their
    caller’s intent — see `enlace_auth.diagnostics` for the
    convention). enlace itself has no env-var checks of its own.
  * **extra_static_checks** ([`Iterable`](https://docs.python.org/3/library/typing.html#typing.Iterable)[[`Callable`](https://docs.python.org/3/library/typing.html#typing.Callable)[[[`PlatformConfig`](_autosummary/enlace.base.html.md#enlace.base.PlatformConfig)], [`Iterable`](https://docs.python.org/3/library/typing.html#typing.Iterable)[[`Check`](_autosummary/enlace.doctor.html.md#enlace.doctor.Check)]]]) – Plugin-provided static checks. Each is a
    callable that receives `config` and returns `Iterable[Check]`.
  * **extra_http_checks** ([`Iterable`](https://docs.python.org/3/library/typing.html#typing.Iterable)[[`Callable`](https://docs.python.org/3/library/typing.html#typing.Callable)[[[`PlatformConfig`](_autosummary/enlace.base.html.md#enlace.base.PlatformConfig), [`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`float`](https://docs.python.org/3/builtins/functions.html#float)], [`Iterable`](https://docs.python.org/3/library/typing.html#typing.Iterable)[[`Check`](_autosummary/enlace.doctor.html.md#enlace.doctor.Check)]]]) – Plugin-provided HTTP checks. Each is a callable
    that receives `(config, base_url, timeout)` and returns
    `Iterable[Check]`. Only invoked when `base_url` is set.
* **Return type:**
  [`Report`](_autosummary/enlace.doctor.html.md#enlace.doctor.Report)


# _autosummary/enlace.frontend.html.md

# enlace.frontend

SPA-aware static file serving for enlace.

Starlette’s StaticFiles returns 404 for paths that don’t map to a file on disk.
SPAs with client-side routing (React Router, Next.js, etc.) need unmatched paths
to fall back appropriately so the JS router can handle them.

For Next.js static exports with dynamic routes (e.g. `[id]`), the build
produces files like `projects/_.html` where `_` is the placeholder
from `generateStaticParams`.  This module resolves
`/projects/<any-uuid>` → `projects/_.html` so the correct page shell
is served and the client JS can read the real param from the URL.

Every static mount enlace makes also tells browsers to \*\*revalidate HTML
documents\*\* (`Cache-Control: no-cache`) — see [`RevalidatingStaticFiles`](_autosummary/enlace.frontend.html.md#enlace.frontend.RevalidatingStaticFiles).

### Module Attributes

| [`DFLT_MEDIA_TYPES`](_autosummary/enlace.frontend.html.md#enlace.frontend.DFLT_MEDIA_TYPES)   | Extensions the standard `mimetypes` table lacks, which would otherwise be served as `text/plain` (and gzipped).   |
|---------------------------------------------------------------------|-------------------------------------------------------------------------------------------------------------------|

### Functions

| [`apply_media_type`](_autosummary/enlace.frontend.html.md#enlace.frontend.apply_media_type)(response, path[, media_types])   | Set *response*'s content type from *media_types*, keyed by *path*'s suffix.   |
|----------------------------------------------------------------------------------------------------|-------------------------------------------------------------------------------|
| [`is_html_path`](_autosummary/enlace.frontend.html.md#enlace.frontend.is_html_path)(path)                                | Whether *path* names an HTML document, judged by its file extension.          |

### Classes

| [`LandingWithUnknownApp404`](_autosummary/enlace.frontend.html.md#enlace.frontend.LandingWithUnknownApp404)(\*, landing_dir)         | ASGI app that serves the landing frontend at `/` and 404s elsewhere.   |
|----------------------------------------------------------------------------------------------------|------------------------------------------------------------------------|
| [`RevalidatingStaticFiles`](_autosummary/enlace.frontend.html.md#enlace.frontend.RevalidatingStaticFiles)(\*args[, ...])            | `StaticFiles` that makes browsers revalidate HTML documents.           |
| [`SPAStaticFiles`](_autosummary/enlace.frontend.html.md#enlace.frontend.SPAStaticFiles)(\*args[, html_cache_control, ...]) | StaticFiles subclass with SPA / Next.js dynamic-route fallback.        |

### enlace.frontend.DFLT_MEDIA_TYPES *: [dict](https://docs.python.org/3/builtins/stdtypes.html#dict)[[str](https://docs.python.org/3/builtins/stdtypes.html#str), [str](https://docs.python.org/3/builtins/stdtypes.html#str)]* *= {'.onnx': 'application/octet-stream'}*

Extensions the standard `mimetypes` table lacks, which would otherwise be served as
`text/plain` (and gzipped). ONNX models are binary weights (#113).

### *class* enlace.frontend.LandingWithUnknownApp404(`*`, landing_dir)

Bases: [`object`](https://docs.python.org/3/builtins/functions.html#object)

ASGI app that serves the landing frontend at `/` and 404s elsewhere.

Wraps `StaticFiles` for the landing app so that:

- `/`, `/index.html`, and any real file in the landing dir (e.g.
  `/assets/index-abc.js`) are served as usual.
- Any other path returns a friendly 404 HTML page with a link back to
  `/`, instead of silently falling back to the landing’s `index.html`.

Per-app SPA mounts (`/{name}/...`) live on more-specific Starlette
mounts that are registered earlier and take precedence over this one,
so SPA client-side routing for known apps still works. This wrapper
only handles paths that fall through to `/`.

### *class* enlace.frontend.RevalidatingStaticFiles(\*args, html_cache_control='no-cache', media_types=None, \*\*kwargs)

Bases: `StaticFiles`

`StaticFiles` that makes browsers revalidate HTML documents.

Starlette sends `ETag` and `Last-Modified` but no `Cache-Control`.
Without one, browsers apply *heuristic* freshness (RFC 9111 §4.2.2,
typically 10% of the time since `Last-Modified`) and reuse a page
without asking. For a built frontend that is the worst file to be stale:
the HTML names the (cache-busted) asset URLs, so a stale document keeps
loading the *previous* build in full, and a correct deploy looks failed.

HTML files (including SPA fallbacks to `index.html`, `304`
revalidations and an `html=True` `404.html` page) get
`Cache-Control: html_cache_control` — `no-cache` by default: the
browser may keep its copy but must revalidate, which the existing `ETag`
makes a cheap `304`. Non-HTML assets are untouched, and a
`Cache-Control` already on the response is never overridden. Pass
`html_cache_control=None` to opt out.

#### file_response(full_path, stat_result, scope, status_code=200)

The file response, with HTML revalidated and `media_types` applied.

#### *async* get_response(path, scope)

Resolve *path*, also revalidating an `html=True` `404.html` page.

Starlette serves `404.html` with a bare `FileResponse` rather than
through [`file_response()`](_autosummary/enlace.frontend.html.md#enlace.frontend.RevalidatingStaticFiles.file_response), and a 404 is heuristically cacheable
(RFC 9110 §15.1), so without this a page that a later deploy adds can
keep showing the old “not found” document.

* **Return type:**
  `Response`

### *class* enlace.frontend.SPAStaticFiles(\*args, html_cache_control='no-cache', media_types=None, \*\*kwargs)

Bases: [`RevalidatingStaticFiles`](_autosummary/enlace.frontend.html.md#enlace.frontend.RevalidatingStaticFiles)

StaticFiles subclass with SPA / Next.js dynamic-route fallback.

Resolution order for a request path:

1. Exact file match (normal StaticFiles behaviour).
2. Replace each unresolvable path segment with `_` (Next.js dynamic
   param placeholder) and try again — e.g.
   `projects/abc123` → `projects/_.html`.
3. Fall back to `/index.html` (classic SPA catch-all).

#### *async* get_response(path, scope)

Resolve *path*, also revalidating an `html=True` `404.html` page.

Starlette serves `404.html` with a bare `FileResponse` rather than
through `file_response()`, and a 404 is heuristically cacheable
(RFC 9110 §15.1), so without this a page that a later deploy adds can
keep showing the old “not found” document.

* **Return type:**
  `Response`

### enlace.frontend.apply_media_type(response, path, media_types={'.onnx': 'application/octet-stream'})

Set *response*’s content type from *media_types*, keyed by *path*’s suffix.

* **Return type:**
  [`None`](https://docs.python.org/3/builtins/constants.html#None)

### enlace.frontend.is_html_path(path)

Whether *path* names an HTML document, judged by its file extension.

* **Return type:**
  [`bool`](https://docs.python.org/3/builtins/functions.html#bool)


# _autosummary/enlace.gzip_selective.html.md

# enlace.gzip_selective

Compression that knows what it must not compress.

Starlette’s `GZipMiddleware` compresses *every* response above `minimum_size`
when the client offers gzip. On a platform that also serves media, that is wrong in
two ways, and enlace hit both.

**1. It corrupts byte-range responses.** `GZipMiddleware` has no exclusion for
`206 Partial Content` or `Content-Range`. Wrapped around a `StaticFiles` mount
serving video, it gzips the partial body while `Content-Range` still describes the
*uncompressed* representation. Observed against a real mp4 through enlace:

```default
HTTP/2 206
content-encoding: gzip
content-range:   bytes 0-65535/112651   <- offsets into the UNCOMPRESSED file
content-length:  64076                  <- length of the COMPRESSED body
```

Per RFC 9110 §14.4 the range describes the selected representation, so those headers
now disagree. Byte ranges are the entire basis of `<video>` playback — seeking,
streaming, and Safari’s refusal to play media at all without them — so this quietly
undermines the very thing a static media mount exists to provide.

**2. It burns the shared event loop for nothing.** Video, audio, most images and
archives are already compressed: gzipping them buys ~1% for the full CPU cost, and
Starlette compresses *synchronously inside the asyncio loop* — a loop that, in
enlace, is shared by every app on the platform.

**3. It holds a stream back.** A streamed body went into a `GzipFile` that was
never flushed, so a client got nothing until the stream ended, and a stream that
never ends (server-sent events) delivered nothing at all (#105). Event streams are
not compressed (their events are small and must arrive at once, as Starlette also
decides), and every other streamed chunk is flushed (`Z_SYNC_FLUSH`) as it is
sent, so a compressed stream still arrives as it is produced.

So: compress text, never compress a ranged exchange, never compress bytes that are
already compressed, never hold a stream back. Pure ASGI (enlace forbids
`BaseHTTPMiddleware`).

### Module Attributes

| [`INCOMPRESSIBLE_PREFIXES`](_autosummary/enlace.gzip_selective.html.md#enlace.gzip_selective.INCOMPRESSIBLE_PREFIXES)   | Content types whose bytes are already compressed.   |
|----------------------------------------------------------------------------|-----------------------------------------------------|

### Functions

| [`is_compressible`](_autosummary/enlace.gzip_selective.html.md#enlace.gzip_selective.is_compressible)(content_type)   | Whether a response of this content type is worth compressing.   |
|----------------------------------------------------------------------------------|-----------------------------------------------------------------|

### Classes

| [`SelectiveGZipMiddleware`](_autosummary/enlace.gzip_selective.html.md#enlace.gzip_selective.SelectiveGZipMiddleware)(app[, minimum_size, ...])   | Gzip, minus the responses that must not be compressed.   |
|------------------------------------------------------------------------------------------------------|----------------------------------------------------------|

### enlace.gzip_selective.INCOMPRESSIBLE_PREFIXES *: [tuple](https://docs.python.org/3/builtins/stdtypes.html#tuple)[[str](https://docs.python.org/3/builtins/stdtypes.html#str), ...]* *= ('video/', 'audio/', 'image/', 'font/woff')*

Content types whose bytes are already compressed. `image/svg+xml` is deliberately
NOT here — SVG is text and compresses extremely well.

### *class* enlace.gzip_selective.SelectiveGZipMiddleware(app, minimum_size=1024, compresslevel=9)

Bases: [`object`](https://docs.python.org/3/builtins/functions.html#object)

Gzip, minus the responses that must not be compressed.

Drop-in replacement for `starlette.middleware.gzip.GZipMiddleware`.

### enlace.gzip_selective.is_compressible(content_type)

Whether a response of this content type is worth compressing.

* **Return type:**
  [`bool`](https://docs.python.org/3/builtins/functions.html#bool)


# _autosummary/enlace.html_rewrite.html.md

# enlace.html_rewrite

Rewrite HTML response bodies from pure-ASGI middleware.

Several platform features edit the `<head>` of the HTML an app serves (deploy
`<meta>` tags, the app’s icon links). Each needs the same careful dance —
hold `http.response.start` until the whole body is buffered, rewrite it, fix
`Content-Length` — and only for `text/html`. That dance lives here once.

A middleware that rewrites bodies must sit **inside** any compression
middleware, so it sees and edits uncompressed bytes.

### Functions

| [`header_value`](_autosummary/enlace.html_rewrite.html.md#enlace.html_rewrite.header_value)(headers, name)                     | Return the first matching header value (case-insensitive), or None.   |
|--------------------------------------------------------------------------------------------------|-----------------------------------------------------------------------|
| [`inject_into_head`](_autosummary/enlace.html_rewrite.html.md#enlace.html_rewrite.inject_into_head)(body, snippet)                 | Insert `snippet` into the head of the HTML document `body`.           |
| [`is_html_document`](_autosummary/enlace.html_rewrite.html.md#enlace.html_rewrite.is_html_document)(body)                          | Whether *body* is a whole HTML document, not a fragment of one.       |
| [`rewrite_html_response`](_autosummary/enlace.html_rewrite.html.md#enlace.html_rewrite.rewrite_html_response)(app, scope, receive, ...) | Run `app`, passing any `text/html` response body through `rewrite`.   |

### enlace.html_rewrite.header_value(headers, name)

Return the first matching header value (case-insensitive), or None.

* **Return type:**
  [`Optional`](https://docs.python.org/3/library/typing.html#typing.Optional)[[`bytes`](https://docs.python.org/3/builtins/stdtypes.html#bytes)]

### enlace.html_rewrite.inject_into_head(body, snippet)

Insert `snippet` into the head of the HTML document `body`.

Just before `</head>`; else just after `<head ...>`; else, for a
document whose head is implied, just after `<html ...>`, before
`<body ...>`, or after the doctype (never before it, which would put the
page in quirks mode). A fragment (no such tag, see [`is_html_document()`](_autosummary/enlace.html_rewrite.html.md#enlace.html_rewrite.is_html_document))
comes back unchanged: it has no head, and its tags would land in the body of
whatever page inserts it.

```pycon
>>> inject_into_head(b"<!doctype html><p>x", b"<meta>")
b'<!doctype html><meta><p>x'
>>> inject_into_head(b"<section>x</section>", b"<meta>")
b'<section>x</section>'
```

* **Return type:**
  [`bytes`](https://docs.python.org/3/builtins/stdtypes.html#bytes)

### enlace.html_rewrite.is_html_document(body)

Whether *body* is a whole HTML document, not a fragment of one.

A document has a doctype, or an `<html>`, `<head>` or `<body>` tag. A
fragment (`<section>...</section>`, fetched and inserted by a page’s own
script) has none, and head tags added to it would land in the page’s body.

```pycon
>>> is_html_document(b"<!doctype html><title>t</title>")
True
>>> is_html_document(b"<section><h2>Guide</h2></section>")
False
```

* **Return type:**
  [`bool`](https://docs.python.org/3/builtins/functions.html#bool)

### *async* enlace.html_rewrite.rewrite_html_response(app, scope, receive, send, rewrite)

Run `app`, passing any `text/html` response body through `rewrite`.

Non-HTML responses stream through untouched. For HTML, the start message is
held until the full body is buffered (the rewrite changes its length), then
sent with a corrected `Content-Length`.

* **Return type:**
  [`None`](https://docs.python.org/3/builtins/constants.html#None)


# _autosummary/enlace.identity.html.md

# enlace.identity

Turn the request’s identity into a per-user directory name that never collides.

A per-user app keeps each visitor’s files under `<data root>/<slug>/`. The slug
must be **injective**: two accounts must never share a directory. Readable
transforms are not (`a+b@x` and `a-b@x` both become `a-b_at_x` once unsafe
characters are replaced, so one account reads the other’s files). [`user_slug()`](_autosummary/enlace.identity.html.md#enlace.identity.user_slug)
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

| [`IDENTITY_STATE_KEYS`](_autosummary/enlace.identity.html.md#enlace.identity.IDENTITY_STATE_KEYS)   | Request-state keys an auth plugin sets, in the order an identity is taken from: the email when there is one, else the user id.   |
|------------------------------------------------------------------------|----------------------------------------------------------------------------------------------------------------------------------|
| [`SHARED_USER_ID`](_autosummary/enlace.identity.html.md#enlace.identity.SHARED_USER_ID)        | The user id enlace_auth gives every visitor of a shared-password app.                                                            |

### Functions

| [`identity_from_state`](_autosummary/enlace.identity.html.md#enlace.identity.identity_from_state)(state)   | The person in a request's state (`user_email`, else `user_id`), if any.                                               |
|-------------------------------------------------------------------------------|-----------------------------------------------------------------------------------------------------------------------|
| [`normalize_identity`](_autosummary/enlace.identity.html.md#enlace.identity.normalize_identity)(identity) | The form two spellings of one identity share: trimmed and lower-cased.                                                |
| [`user_slug`](_autosummary/enlace.identity.html.md#enlace.identity.user_slug)(identity)          | An injective, filesystem-safe directory name for *identity*: sha256 hex.                                              |
| [`user_slug_from_state`](_autosummary/enlace.identity.html.md#enlace.identity.user_slug_from_state)(state)  | [`user_slug()`](_autosummary/enlace.identity.html.md#enlace.identity.user_slug) of the person in *state*, or `None` (anonymous, shared). |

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
signed in only with a shared password ([`SHARED_USER_ID`](_autosummary/enlace.identity.html.md#enlace.identity.SHARED_USER_ID)). A value that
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

[`user_slug()`](_autosummary/enlace.identity.html.md#enlace.identity.user_slug) of the person in *state*, or `None` (anonymous, shared).

```pycon
>>> user_slug_from_state({"user_email": "a@x.com"}) == user_slug("a@x.com")
True
>>> user_slug_from_state({"user_email": None}) is None
True
```

* **Return type:**
  [`Optional`](https://docs.python.org/3/library/typing.html#typing.Optional)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str)]


# _autosummary/enlace.manifest.html.md

# enlace.manifest

Deploy manifest: build-identity for diagnosing “what is actually deployed”.

A deploy manifest answers two diagnostic questions that are otherwise hard to
answer about a running deployment:

1. Is the server really serving the SHA I think it is, or has the checkout
   drifted? (Including externals — editable installs of sibling packages.)
2. Is the page my browser rendered the **current** build, or is the browser
   serving a stale cache?

enlace owns the **schema** and the **read paths** (an HTTP endpoint per app,
a platform-level endpoint, response headers). The **write path** is the
deploy tool’s responsibility: snapshot identity at deploy time and drop a
`{manifest_dir}/{app}.json` file enlace can read. Snapshotting at deploy
time is load-bearing — it captures *what was actually deployed*, not whatever
the working tree on the server happens to say at startup.

The schema is versioned (`schema_version`) so future tooling that consumes
manifests across many apps can evolve without ambiguity.

The endpoint and header layer are always-on and cheap (a few hundred bytes
per app, one route per app, one short header tuple per response). They’re
hidden from end users by default — apps can opt to surface the data visibly
(footer chip, About modal, devtools log) on top of the primitive.

See [https://github.com/i2mint/enlace/issues/18](https://github.com/i2mint/enlace/issues/18) for design rationale.

### Module Attributes

| [`MANIFEST_ERROR_KEY`](_autosummary/enlace.manifest.html.md#enlace.manifest.MANIFEST_ERROR_KEY)   | `extra` key naming why an on-disk manifest was not used.                                              |
|-----------------------------------------------------------------------|-------------------------------------------------------------------------------------------------------|
| [`RUNTIME_VERSION_KEY`](_autosummary/enlace.manifest.html.md#enlace.manifest.RUNTIME_VERSION_KEY)  | `/_meta` key carrying the enlace version the gateway is *running*, added at serve time.               |
| [`DEPLOY_HEADER_NAMES`](_autosummary/enlace.manifest.html.md#enlace.manifest.DEPLOY_HEADER_NAMES)  | The identity headers [`DeployHeadersMiddleware`](_autosummary/enlace.manifest.html.md#enlace.manifest.DeployHeadersMiddleware) writes. |

### Functions

| [`header_value`](_autosummary/enlace.manifest.html.md#enlace.manifest.header_value)(value)                              | Encode *value* for an HTTP header: ASCII as-is, the rest percent-encoded.   |
|---------------------------------------------------------------------------------------------------|-----------------------------------------------------------------------------|
| [`load_manifest`](_autosummary/enlace.manifest.html.md#enlace.manifest.load_manifest)(app_name, manifest_dir, \*[, ...]) | Load the deploy manifest for one app, or return a minimal stub.             |
| [`load_platform_manifest`](_autosummary/enlace.manifest.html.md#enlace.manifest.load_platform_manifest)(manifest_dir, \*[, ...])  | Load the platform-level deploy manifest (or a minimal stub).                |
| [`resolve_manifest_dir`](_autosummary/enlace.manifest.html.md#enlace.manifest.resolve_manifest_dir)([config_manifest_dir])      | Resolve the manifest directory from env var or config.                      |

### Classes

| [`DeployHeadersMiddleware`](_autosummary/enlace.manifest.html.md#enlace.manifest.DeployHeadersMiddleware)(app, \*, ...[, ...])      | Pure-ASGI middleware that adds X-Deploy-\* headers on every response.       |
|----------------------------------------------------------------------------------------------------|-----------------------------------------------------------------------------|
| [`DeployManifest`](_autosummary/enlace.manifest.html.md#enlace.manifest.DeployManifest)(\*[, schema_version, ...])         | What was deployed for one app (or the platform itself).                     |
| [`DeployMetaTagMiddleware`](_autosummary/enlace.manifest.html.md#enlace.manifest.DeployMetaTagMiddleware)(app, \*, ...[, ...])      | Pure-ASGI middleware that injects deploy `<meta>` tags into HTML.           |
| [`ExternalRef`](_autosummary/enlace.manifest.html.md#enlace.manifest.ExternalRef)(\*[, sha, version])                   | Identity for an externally-installed dependency (e.g. an editable sibling). |
| [`SourceRef`](_autosummary/enlace.manifest.html.md#enlace.manifest.SourceRef)(\*[, sha, ref, dirty, local_path, ...]) | Git identity for a single source tree (app or platform).                    |

### enlace.manifest.DEPLOY_HEADER_NAMES *= frozenset({b'x-deploy-app', b'x-deploy-sha', b'x-deploy-time'})*

The identity headers [`DeployHeadersMiddleware`](_autosummary/enlace.manifest.html.md#enlace.manifest.DeployHeadersMiddleware) writes.

### *class* enlace.manifest.DeployHeadersMiddleware(app, `*`, manifests_by_prefix, platform_manifest=None)

Bases: `_PrefixManifestMiddleware`

Pure-ASGI middleware that adds X-Deploy-\* headers on every response.

The header values come from the manifest matching the longest registered
prefix (route_prefix or frontend mount path) for the request path. If no
per-app prefix matches, the platform manifest fills in. Headers are only
added when the underlying value is present — a stub manifest produces a
short header set (just `X-Deploy-App`), not bogus SHAs. Values are
percent-encoded where they are not plain ASCII (see [`header_value()`](_autosummary/enlace.manifest.html.md#enlace.manifest.header_value)).

A response that already carries one of these three headers is left as it
is: the identity set is never mixed from two manifests. That lets a second
instance with only a platform manifest sit outside compose-time plugins
and name the platform on the responses a plugin answers itself (an auth
gate’s refusal), while the inner instance names the app only on responses
that reached it.

### *class* enlace.manifest.DeployManifest(\*, schema_version=1, app, deployed_at=None, deployer=None, platform=None, app_source=<factory>, platform_source=<factory>, externals=<factory>, enlace_version=None, extra=<factory>)

Bases: `BaseModel`

What was deployed for one app (or the platform itself).

`app_source` and `platform_source` use the same shape so consumers can
treat them uniformly. `externals` is a free-form map keyed by package
name — the manifest format is intentionally permissive about which keys
appear, since which externals matter varies by app.

#### model_config *: [ClassVar](https://docs.python.org/3/library/typing.html#typing.ClassVar)[ConfigDict]* *= {}*

Configuration for the model, should be a dictionary conforming to [`ConfigDict`][pydantic.config.ConfigDict].

### *class* enlace.manifest.DeployMetaTagMiddleware(app, `*`, manifests_by_prefix, platform_manifest=None)

Bases: `_PrefixManifestMiddleware`

Pure-ASGI middleware that injects deploy `<meta>` tags into HTML.

For `text/html` responses on app-mounted paths, inserts
`<meta name="x-deploy-sha" ...>` and `<meta name="x-deploy-time" ...>`
into `<head>`. This is what unlocks the browser-cache diagnostic: a
page can compare its embedded SHA against `/_meta` to tell “deploy
didn’t take” from “browser is serving a stale cache”.

Only HTML is touched — JSON, JS, and other assets stream through
untouched (and carry the `X-Deploy-*` headers instead). Because it
rewrites the body it must run **inside** any compression middleware
(e.g. GZip), so it sees and edits uncompressed bytes.

### *class* enlace.manifest.ExternalRef(`*`, sha=None, version=None)

Bases: `BaseModel`

Identity for an externally-installed dependency (e.g. an editable sibling).

#### model_config *: [ClassVar](https://docs.python.org/3/library/typing.html#typing.ClassVar)[ConfigDict]* *= {}*

Configuration for the model, should be a dictionary conforming to [`ConfigDict`][pydantic.config.ConfigDict].

### enlace.manifest.MANIFEST_ERROR_KEY *= 'manifest_error'*

`extra` key naming why an on-disk manifest was not used. It exists only
when something is wrong, so a healthy `/_meta` is quiet and a degraded
one cannot be mistaken for “no manifest was ever written”.

### enlace.manifest.RUNTIME_VERSION_KEY *= 'enlace_runtime_version'*

`/_meta` key carrying the enlace version the gateway is *running*, added at
serve time. `enlace_version` is what the deploy recorded in the manifest and
wins over the runtime when present, so after an engine-only upgrade (a new
wheel and a restart, no redeploy) it names the old version. This key never
does. `None` when enlace’s distribution metadata is unavailable.
See [https://github.com/i2mint/enlace/issues/78](https://github.com/i2mint/enlace/issues/78).

### *class* enlace.manifest.SourceRef(`*`, sha=None, ref=None, dirty=None, local_path=None, committed_at=None)

Bases: `BaseModel`

Git identity for a single source tree (app or platform).

#### model_config *: [ClassVar](https://docs.python.org/3/library/typing.html#typing.ClassVar)[ConfigDict]* *= {}*

Configuration for the model, should be a dictionary conforming to [`ConfigDict`][pydantic.config.ConfigDict].

### enlace.manifest.header_value(value)

Encode *value* for an HTTP header: ASCII as-is, the rest percent-encoded.

Header values must be ASCII (latin-1 at most); an app directory named
`café` would otherwise reach clients as raw UTF-8, which httpx refuses.
Decode with `urllib.parse.unquote`.

```pycon
>>> header_value("reelee-web"), header_value("café"), header_value("a b%")
(b'reelee-web', b'caf%C3%A9', b'a%20b%25')
```

* **Return type:**
  [`bytes`](https://docs.python.org/3/builtins/stdtypes.html#bytes)

### enlace.manifest.load_manifest(app_name, manifest_dir, `*`, enlace_version=None)

Load the deploy manifest for one app, or return a minimal stub.

The stub has just `app` (the name we were asked about) and
`enlace_version` filled in. That keeps the diagnostic plumbing working
even before any deploy tool starts writing manifests.

A manifest file that exists but can’t be used – unreadable, corrupt JSON,
not a JSON object, or valid JSON the schema rejects (e.g. an unknown
`deployer`) – also yields the stub, so it can neither stop the backend
from starting nor turn `/_meta` into a 500. It is logged, and the stub
carries `extra[MANIFEST_ERROR_KEY]` saying why.

* **Return type:**
  [`DeployManifest`](_autosummary/enlace.manifest.html.md#enlace.manifest.DeployManifest)

### enlace.manifest.load_platform_manifest(manifest_dir, `*`, enlace_version=None)

Load the platform-level deploy manifest (or a minimal stub).

* **Return type:**
  [`DeployManifest`](_autosummary/enlace.manifest.html.md#enlace.manifest.DeployManifest)

### enlace.manifest.resolve_manifest_dir(config_manifest_dir=None)

Resolve the manifest directory from env var or config.

`ENLACE_MANIFEST_DIR` takes precedence over the config value. Returns
`None` when neither is set — callers treat that as “no on-disk manifests
available; serve minimal stubs”.

* **Return type:**
  [`Optional`](https://docs.python.org/3/library/typing.html#typing.Optional)[[`Path`](https://docs.python.org/3/library/pathlib.html#pathlib.Path)]


# _autosummary/enlace.package_page.html.md

# enlace.package_page

Serve an app’s page from its Python package: the shell and its `/ui/` assets.

Some apps ship their whole page inside their Python package: a script and a
stylesheet (and maybe vendored files) under a data directory, plus a tiny HTML
shell that tells the script where its API lives. Before this module, the host
committed that generated shell as the app’s `frontend/index.html` and the app
served its own assets from a hand-written `/ui/{name}` route. Now one app.toml
key does both, and a UI change ships by upgrading the package:

```default
page_from_package = "mypkg"     # assets in mypkg/data/ui, generic shell

[page_from_package]             # or the full table
package = "songleaf"
assets = "data/web"             # directory inside the package
shell = "songleaf.web:page_shell"   # the app's own shell, if it has one
```

What enlace serves for such an app (`name`, API at `route_prefix`):

- `/{name}/` and every path under it: the shell (client-side routing), with
  `Cache-Control: no-cache` and an `ETag`, so a package upgrade reaches
  the browser on its next load.
- `{route_prefix}/ui/<file>`: the files of the package’s assets directory,
  always revalidated. Mounted ahead of the app; what it does not serve falls
  through to the app, so the app’s own `/ui` routes keep working.

The shell is the app’s own (`shell = "module:function"`, called as
`function(api=..., base=..., title=...)` and returning HTML) or enlace’s
generic one ([`page_shell()`](_autosummary/enlace.package_page.html.md#enlace.package_page.page_shell)): `window.<GLOBAL> = {api, base, title}` and
the `scripts` and `stylesheets`, loaded from the assets route.

The app does not change and does not import enlace. Run alone, it keeps
serving its own page however it already did.

The package is imported into the gateway, as an `asgi` app is. A failure to
import it, find its assets directory or build the shell is a load failure of
the app (see [`enlace.degraded`](_autosummary/enlace.degraded.html.md#module-enlace.degraded)): loud, and local to that app.

### Module Attributes

| [`DFLT_ASSETS_DIR`](_autosummary/enlace.package_page.html.md#enlace.package_page.DFLT_ASSETS_DIR)    | Where the assets live inside the package, by default.                    |
|---------------------------------------------------------------------|--------------------------------------------------------------------------|
| [`DFLT_ASSETS_ROUTE`](_autosummary/enlace.package_page.html.md#enlace.package_page.DFLT_ASSETS_ROUTE)  | The route segment, under the app's API prefix, the assets are served at. |
| [`DFLT_CACHE_CONTROL`](_autosummary/enlace.package_page.html.md#enlace.package_page.DFLT_CACHE_CONTROL) | keep, but revalidate (a cheap 304).                                      |
| [`ShellFunc`](_autosummary/enlace.package_page.html.md#enlace.package_page.ShellFunc)          | what a shell function is called with.                                    |

### Functions

| [`page_shell`](_autosummary/enlace.package_page.html.md#enlace.package_page.page_shell)(\*, api[, base, title, ...])            | The generic shell: `window.<global_name> = {api, base, title}`, then assets.   |
|-----------------------------------------------------------------------------------------------------|--------------------------------------------------------------------------------|
| [`resolve_package_page`](_autosummary/enlace.package_page.html.md#enlace.package_page.resolve_package_page)(config, \*, api, base, title) | Import the package, find its assets directory and build the shell.             |

### Classes

| [`PackageAssets`](_autosummary/enlace.package_page.html.md#enlace.package_page.PackageAssets)(\*args[, allowed, ...])         | A package's page files, always revalidated, optionally allowlisted.          |
|------------------------------------------------------------------------------------------------|------------------------------------------------------------------------------|
| [`PackagePage`](_autosummary/enlace.package_page.html.md#enlace.package_page.PackagePage)(shell, assets_dir[, ...])         | A resolved package page: the shell's HTML and the directory of its assets.   |
| [`PackagePageConfig`](_autosummary/enlace.package_page.html.md#enlace.package_page.PackagePageConfig)(\*, package[, assets, ...]) | app.toml's `page_from_package`: the package that ships the app's page.       |
| [`ShellApp`](_autosummary/enlace.package_page.html.md#enlace.package_page.ShellApp)(shell, \*[, cache_control])          | Pure-ASGI app answering every GET/HEAD with the shell (client-side routing). |

### enlace.package_page.DFLT_ASSETS_DIR *= 'data/ui'*

Where the assets live inside the package, by default.

### enlace.package_page.DFLT_ASSETS_ROUTE *= 'ui'*

The route segment, under the app’s API prefix, the assets are served at.

### enlace.package_page.DFLT_CACHE_CONTROL *= 'no-cache'*

keep, but revalidate (a cheap 304).

* **Type:**
  Cache policy of the shell and the assets

### *class* enlace.package_page.PackageAssets(\*args, allowed=(), cache_control='no-cache', fallback=None, route='ui', \*\*kwargs)

Bases: `StaticFiles`

A package’s page files, always revalidated, optionally allowlisted.

Hidden files (a path segment starting with `.`) and `__pycache__` are
never served. A request it does not serve (no such file, not on the
allowlist, a method other than GET/HEAD, a websocket) goes to
`fallback` when one is given (the app’s own mount, so a route the app
has under the same segment keeps working), else gets a 404 / 405.
`fallback` sees the scope the app’s mount would have given it: the
assets route segment moves from `root_path` back into the path.

#### file_response(\*args, \*\*kwargs)

The file, with `Cache-Control` so a package upgrade reaches the browser.

* **Return type:**
  `Response`

#### *async* get_response(path, scope)

Refuse hidden files and, with an allowlist, any file not on it.

* **Return type:**
  `Response`

### *class* enlace.package_page.PackagePage(shell, assets_dir, assets_route='ui', files=tuple())

Bases: [`object`](https://docs.python.org/3/builtins/functions.html#object)

A resolved package page: the shell’s HTML and the directory of its assets.

#### assets_app(`*`, fallback=None)

The ASGI app serving the assets directory; misses go to `fallback`.

* **Return type:**
  [`PackageAssets`](_autosummary/enlace.package_page.html.md#enlace.package_page.PackageAssets)

#### shell_app()

The ASGI app serving the shell at every path under the page’s mount.

* **Return type:**
  [`ShellApp`](_autosummary/enlace.package_page.html.md#enlace.package_page.ShellApp)

### *class* enlace.package_page.PackagePageConfig(\*, package, assets='data/ui', assets_route='ui', files=<factory>, shell=None, global_name='', title='', scripts=<factory>, stylesheets=<factory>)

Bases: `BaseModel`

app.toml’s `page_from_package`: the package that ships the app’s page.

A bare string is the package name, every other field at its default.

```pycon
>>> PackagePageConfig.model_validate("songleaf").assets
'data/ui'
>>> PackagePageConfig(package="my_pkg.sub").global_name
'MY_PKG'
```

#### model_config *: [ClassVar](https://docs.python.org/3/library/typing.html#typing.ClassVar)[ConfigDict]* *= {'extra': 'forbid'}*

Configuration for the model, should be a dictionary conforming to [`ConfigDict`][pydantic.config.ConfigDict].

### *class* enlace.package_page.ShellApp(shell, `*`, cache_control='no-cache')

Bases: [`object`](https://docs.python.org/3/builtins/functions.html#object)

Pure-ASGI app answering every GET/HEAD with the shell (client-side routing).

`Cache-Control: no-cache` plus a strong `ETag`, so a browser revalidates
with a cheap 304 and picks up a new shell after a package upgrade.

### enlace.package_page.ShellFunc

what a shell function is called with.

* **Type:**
  `(*, api, base, title) -> html`

alias of `Callable`[[…], [`str`](https://docs.python.org/3/builtins/stdtypes.html#str)]

### enlace.package_page.page_shell(`*`, api, base='', title='', global_name='APP', scripts=('app.js',), stylesheets=('style.css',), assets_route='ui')

The generic shell: `window.<global_name> = {api, base, title}`, then assets.

`api` is where the app’s API is mounted (its files are under
`{api}/{assets_route}/`), `base` where the page lives.

```pycon
>>> shell = page_shell(api="/api/demo", base="/demo", title="Demo")
>>> '<script src="/api/demo/ui/app.js"></script>' in shell
True
>>> 'window.APP = {"api": "/api/demo", "base": "/demo", "title": "Demo"}' in shell
True
```

* **Return type:**
  [`str`](https://docs.python.org/3/builtins/stdtypes.html#str)

### enlace.package_page.resolve_package_page(config, `*`, api, base, title)

Import the package, find its assets directory and build the shell.

Raises (`ImportError`, `FileNotFoundError`, `TypeError`…) when the
package, its assets directory or the shell function is not usable; the
caller decides whether that stubs the app or stops the boot.

* **Return type:**
  [`PackagePage`](_autosummary/enlace.package_page.html.md#enlace.package_page.PackagePage)


# _autosummary/enlace.proxy.html.md

# enlace.proxy

Lightweight ASGI reverse proxy for process and external backends.

Forwards HTTP requests to an upstream server, stripping the mount prefix
from the path.  Uses `httpx` when available, falling back to a stdlib
implementation for simple cases.

This module is lazy-loaded: it only imports `httpx` when a proxy ASGI
app is actually instantiated, so the dependency remains optional.

What the credential filters do and do not contain: they keep the platform’s
cookies and CSRF header away from an upstream *server*, and keep an upstream
from setting platform cookies or sending origin-wide headers
(`PLATFORM_UNSAFE_RESPONSE_HEADERS`). They do not try to stop an upstream
from *navigating* a visitor elsewhere on the origin: a `Location` or
`Refresh` pointing at `/auth/...` is passed through. A redirect is only a
top-level GET navigation, which any page on any site can already cause (with
the visitor’s SameSite=Lax cookies attached), and a proxied app’s own pages are
served on the platform origin, one `location.href = ...` away from the same
thing. So the platform’s GET routes must be safe to navigate to on their own
(the POST ones need CSRF); filtering these headers would only look like a
boundary.

### Module Attributes

| [`PLATFORM_COOKIE_NAMES`](_autosummary/enlace.proxy.html.md#enlace.proxy.PLATFORM_COOKIE_NAMES)               | Cookies the platform itself sets on its own origin -- enlace_auth's defaults (`AuthConfig.session_cookie_name`, `CSRFMiddleware` cookie name, the social-login `enlace_oauth_state` cookie, the self-service sign-up's `enlace_signup` nonce, and the per-app `shared_auth_<app>` cookies).   |
|--------------------------------------------------------------------------------------|-----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| [`PLATFORM_CREDENTIAL_REQUEST_HEADERS`](_autosummary/enlace.proxy.html.md#enlace.proxy.PLATFORM_CREDENTIAL_REQUEST_HEADERS) | Request headers carrying platform credentials, withheld from proxied upstreams (the CSRF double-submit token pairs with `enlace_csrf`).                                                                                                                                                       |
| [`PLATFORM_UNSAFE_RESPONSE_HEADERS`](_autosummary/enlace.proxy.html.md#enlace.proxy.PLATFORM_UNSAFE_RESPONSE_HEADERS)    | Response headers a proxied upstream may not send on the platform origin: `Clear-Site-Data` could wipe the platform's cookies/storage, and `Service-Worker-Allowed` could let a script under the app's prefix register a service worker controlling the whole origin.                          |
| [`HeaderValue`](_autosummary/enlace.proxy.html.md#enlace.proxy.HeaderValue)                         | a literal string, or a `Path` whose (stripped) text is read on every request.                                                                                                                                                                                                                 |
| [`DEFAULT_MAX_UPSTREAM_CONNECTIONS`](_autosummary/enlace.proxy.html.md#enlace.proxy.DEFAULT_MAX_UPSTREAM_CONNECTIONS)    | Upstream connections one proxy (one app, in one gateway worker) may hold at once.                                                                                                                                                                                                             |
| [`DEFAULT_MAX_KEEPALIVE_CONNECTIONS`](_autosummary/enlace.proxy.html.md#enlace.proxy.DEFAULT_MAX_KEEPALIVE_CONNECTIONS)   | Idle upstream connections kept open for reuse, and for how long (seconds).                                                                                                                                                                                                                    |
| [`DEFAULT_POOL_TIMEOUT_S`](_autosummary/enlace.proxy.html.md#enlace.proxy.DEFAULT_POOL_TIMEOUT_S)              | Seconds a request waits for a free upstream connection before `503`.                                                                                                                                                                                                                          |
| [`PLATFORM_DEFAULT`](_autosummary/enlace.proxy.html.md#enlace.proxy.PLATFORM_DEFAULT)                    | the platform's policy ([`platform_proxy_filters()`](_autosummary/enlace.proxy.html.md#enlace.proxy.platform_proxy_filters)).                                                                                                                                                                                            |
| [`SANDBOX_CSP`](_autosummary/enlace.proxy.html.md#enlace.proxy.SANDBOX_CSP)                         | The `Content-Security-Policy` the proxy adds to a document it serves for an app with `sandbox_html`: an opaque origin (the page cannot read `enlace_csrf` or make a credentialed same-origin request to `/auth/*` or another app), but scripts, forms and pop-ups still work.                 |

### Functions

| [`make_proxy_app`](_autosummary/enlace.proxy.html.md#enlace.proxy.make_proxy_app)(\*, upstream[, strip_prefix, ...])   | Create an ASGI app that proxies requests to *upstream*.                                                                  |
|------------------------------------------------------------------------------------------------------|--------------------------------------------------------------------------------------------------------------------------|
| [`platform_cookie_filter`](_autosummary/enlace.proxy.html.md#enlace.proxy.platform_cookie_filter)(\*[, names, prefixes])       | Return a filter that keeps every cookie except the platform's own.                                                       |
| [`platform_cookie_names`](_autosummary/enlace.proxy.html.md#enlace.proxy.platform_cookie_names)([platform])                   | The platform's own cookie names, honouring a custom session cookie name.                                                 |
| [`platform_proxy_filters`](_autosummary/enlace.proxy.html.md#enlace.proxy.platform_proxy_filters)([platform, ...])             | [`make_proxy_app()`](_autosummary/enlace.proxy.html.md#enlace.proxy.make_proxy_app) keyword arguments that keep platform credentials home. |

### Exceptions

| [`ClientDisconnected`](_autosummary/enlace.proxy.html.md#enlace.proxy.ClientDisconnected)   | The client went away before it finished sending its request body.   |
|-----------------------------------------------------------------------|---------------------------------------------------------------------|

### *exception* enlace.proxy.ClientDisconnected

Bases: [`Exception`](https://docs.python.org/3/builtins/exceptions.html#Exception)

The client went away before it finished sending its request body.

### enlace.proxy.DEFAULT_MAX_KEEPALIVE_CONNECTIONS *= 20*

Idle upstream connections kept open for reuse, and for how long (seconds).

### enlace.proxy.DEFAULT_MAX_UPSTREAM_CONNECTIONS *= 100*

Upstream connections one proxy (one app, in one gateway worker) may hold at
once. A streaming response (SSE, streamable-HTTP MCP) holds one for as long as
its client stays; a request beyond the limit waits `pool_timeout` for a free
one, then gets `503` (enlace#159). Per app: `[http] proxy_max_connections`.

### enlace.proxy.DEFAULT_POOL_TIMEOUT_S *= 5.0*

Seconds a request waits for a free upstream connection before `503`. Short,
so a full pool answers at once rather than hanging every caller for the
request timeout. Per app: `[http] proxy_pool_timeout`.

### enlace.proxy.HeaderValue

a literal
string, or a `Path` whose (stripped) text is read on every request.

* **Type:**
  A header value for [`make_proxy_app()`](_autosummary/enlace.proxy.html.md#enlace.proxy.make_proxy_app)’s *add_request_headers*

alias of [`str`](https://docs.python.org/3/builtins/stdtypes.html#str) | [`Path`](https://docs.python.org/3/library/pathlib.html#pathlib.Path)

### enlace.proxy.PLATFORM_COOKIE_NAMES *= ('enlace_session', 'enlace_csrf', 'enlace_oauth_state', 'enlace_signup')*

Cookies the platform itself sets on its own origin – enlace_auth’s defaults
(`AuthConfig.session_cookie_name`, `CSRFMiddleware` cookie name, the
social-login `enlace_oauth_state` cookie, the self-service sign-up’s
`enlace_signup` nonce, and the per-app `shared_auth_<app>` cookies).
Keep in sync with enlace_auth. They are credentials for *this* platform and
must never reach an upstream that is not part of it, nor be set by one.

### enlace.proxy.PLATFORM_CREDENTIAL_REQUEST_HEADERS *= ('x-csrf-token',)*

Request headers carrying platform credentials, withheld from proxied
upstreams (the CSRF double-submit token pairs with `enlace_csrf`).

### enlace.proxy.PLATFORM_DEFAULT *= PLATFORM_DEFAULT*

the platform’s policy
([`platform_proxy_filters()`](_autosummary/enlace.proxy.html.md#enlace.proxy.platform_proxy_filters)). Pass `None` to opt out explicitly.

* **Type:**
  Default of [`make_proxy_app()`](_autosummary/enlace.proxy.html.md#enlace.proxy.make_proxy_app)’s four filters

### enlace.proxy.PLATFORM_UNSAFE_RESPONSE_HEADERS *= ('clear-site-data', 'service-worker-allowed')*

Response headers a proxied upstream may not send on the platform origin:
`Clear-Site-Data` could wipe the platform’s cookies/storage, and
`Service-Worker-Allowed` could let a script under the app’s prefix
register a service worker controlling the whole origin.

### enlace.proxy.SANDBOX_CSP *= 'sandbox allow-scripts allow-forms allow-popups'*

The `Content-Security-Policy` the proxy adds to a document it serves for an app
with `sandbox_html`: an opaque origin (the page cannot read `enlace_csrf` or
make a credentialed same-origin request to `/auth/*` or another app), but
scripts, forms and pop-ups still work. An app whose pages need same-origin
cookies or `localStorage` stops working under it, which is why it is opt-in
(`app.toml`: `sandbox_html = true`).

### enlace.proxy.make_proxy_app(`*`, upstream, strip_prefix='', cookie_filter=PLATFORM_DEFAULT, set_cookie_filter=PLATFORM_DEFAULT, drop_request_headers=PLATFORM_DEFAULT, drop_response_headers=PLATFORM_DEFAULT, add_request_headers=None, routes=None, refuse_cross_site_writes=False, sandbox_html=False, platform=None, max_connections=None, max_keepalive_connections=None, keepalive_expiry=None, pool_timeout=None)

Create an ASGI app that proxies requests to *upstream*.

* **Parameters:**
  * **upstream** ([`str`](https://docs.python.org/3/builtins/stdtypes.html#str)) – Base URL of the upstream server (e.g. `http://127.0.0.1:9100`).
  * **strip_prefix** ([`str`](https://docs.python.org/3/builtins/stdtypes.html#str)) – Route prefix to strip before forwarding
    (e.g. `/api/blog` → upstream receives `/`).
  * **cookie_filter** ([`Union`](https://docs.python.org/3/library/typing.html#typing.Union)[[`Callable`](https://docs.python.org/3/library/typing.html#typing.Callable)[[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str)], [`bool`](https://docs.python.org/3/builtins/functions.html#bool)], [`None`](https://docs.python.org/3/builtins/constants.html#None), `_PlatformDefault`]) – `name -> bool`; request cookies it rejects are not
    forwarded and upstream `Set-Cookie` headers naming them are
    dropped. Unset ([`PLATFORM_DEFAULT`](_autosummary/enlace.proxy.html.md#enlace.proxy.PLATFORM_DEFAULT)): the platform’s cookies
    stay home ([`platform_proxy_filters()`](_autosummary/enlace.proxy.html.md#enlace.proxy.platform_proxy_filters)). `None`: forward all
    cookies, an explicit opt-out. See [`platform_cookie_filter()`](_autosummary/enlace.proxy.html.md#enlace.proxy.platform_cookie_filter).
  * **set_cookie_filter** ([`Union`](https://docs.python.org/3/library/typing.html#typing.Union)[[`Callable`](https://docs.python.org/3/library/typing.html#typing.Callable)[[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str)], [`bool`](https://docs.python.org/3/builtins/functions.html#bool)], [`None`](https://docs.python.org/3/builtins/constants.html#None), `_PlatformDefault`]) – the filter for upstream `Set-Cookie` alone, when
    it must differ from *cookie_filter* (an app trusted to read the
    platform session is still not allowed to set it). Unset: the
    platform’s rule, and a given *cookie_filter* as well, so upstream
    never sets a platform cookie. `None`: use *cookie_filter*
    alone (unfiltered when that is `None` too).
  * **drop_response_headers** ([`Union`](https://docs.python.org/3/library/typing.html#typing.Union)[[`Iterable`](https://docs.python.org/3/library/typing.html#typing.Iterable)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str)], [`None`](https://docs.python.org/3/builtins/constants.html#None), `_PlatformDefault`]) – header names
    (case-insensitive) never forwarded upstream / never passed back
    to the client. Unset: the platform’s lists
    ([`PLATFORM_CREDENTIAL_REQUEST_HEADERS`](_autosummary/enlace.proxy.html.md#enlace.proxy.PLATFORM_CREDENTIAL_REQUEST_HEADERS),
    [`PLATFORM_UNSAFE_RESPONSE_HEADERS`](_autosummary/enlace.proxy.html.md#enlace.proxy.PLATFORM_UNSAFE_RESPONSE_HEADERS)); `None`: none. A list
    you give *replaces* the request list (so `()` forwards the
    credential headers) and *adds to* the response list (the
    origin-wide headers are never let through by a custom list).
    [`platform_proxy_filters()`](_autosummary/enlace.proxy.html.md#enlace.proxy.platform_proxy_filters) gives all four filters as every
    enlace strategy applies them, with its *forward_credentials*
    switch and the platform’s renamed session cookie.
  * **add_request_headers** ([`Optional`](https://docs.python.org/3/library/typing.html#typing.Optional)[[`Mapping`](https://docs.python.org/3/library/typing.html#typing.Mapping)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`Union`](https://docs.python.org/3/library/typing.html#typing.Union)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`Path`](https://docs.python.org/3/library/pathlib.html#pathlib.Path)]]]) – `{name: value}` headers the proxy adds, for an
    upstream that wants a token the browser must never hold. A `str`
    is sent as is; a `Path` is read on every request (so a rotated
    token needs no restart). Added *after* the incoming headers are
    filtered, replacing any header of that name the client sent. If a
    file is missing, unreadable or empty the request is answered
    `503` and is **not** forwarded without the header.
  * **routes** ([`Optional`](https://docs.python.org/3/library/typing.html#typing.Optional)[[`Iterable`](https://docs.python.org/3/library/typing.html#typing.Iterable)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str)]]) – path prefixes (`"health"`, `"api/turn"`; whole segments,
    relative to *strip_prefix*) that are forwarded; any other path
    gets `404` at the proxy. `None` (default) forwards all. Dot
    segments and encoded slashes are refused, not normalised.
  * **sandbox_html** ([`bool`](https://docs.python.org/3/builtins/functions.html#bool)) – add `Content-Security-Policy: sandbox` ([`SANDBOX_CSP`](_autosummary/enlace.proxy.html.md#enlace.proxy.SANDBOX_CSP)) and
    `X-Content-Type-Options: nosniff` to every response that may render as a
    page (all but a list of known non-document types, judged on every
    `Content-Type` it carries), so a page the upstream serves runs in an
    opaque origin: it cannot read the platform’s `enlace_csrf` cookie or call
    `/auth/*` and other apps with the visitor’s credentials. Off by default
    (it breaks pages that rely on same-origin cookies or `localStorage`); an
    upstream’s own CSP still applies as well, and a page a browser cached
    before the switch stays unsandboxed until it expires.
  * **platform** – the [`PlatformConfig`](_autosummary/enlace.base.html.md#enlace.base.PlatformConfig), so that a renamed
    session cookie (`[auth] session_cookie_name`) is a platform cookie
    to the default filters too. Pass it when the platform has one.
  * **refuse_cross_site_writes** ([`bool`](https://docs.python.org/3/builtins/functions.html#bool)) – answer `403` to a `POST`/`PUT`/`PATCH`
    /`DELETE` that the browser marks as coming from another site
    (`Sec-Fetch-Site`, else `Origin` against `Host`).
    Requests with neither header (non-browser callers) pass.
  * **keepalive_expiry** ([`Optional`](https://docs.python.org/3/library/typing.html#typing.Optional)[[`float`](https://docs.python.org/3/builtins/functions.html#float)]) – the
    upstream connection pool (per proxy, so per app and gateway worker).
    `None`: [`DEFAULT_MAX_UPSTREAM_CONNECTIONS`](_autosummary/enlace.proxy.html.md#enlace.proxy.DEFAULT_MAX_UPSTREAM_CONNECTIONS),
    [`DEFAULT_MAX_KEEPALIVE_CONNECTIONS`](_autosummary/enlace.proxy.html.md#enlace.proxy.DEFAULT_MAX_KEEPALIVE_CONNECTIONS) (at most *max_connections*),
    `DEFAULT_KEEPALIVE_EXPIRY_S`.
  * **pool_timeout** ([`Optional`](https://docs.python.org/3/library/typing.html#typing.Optional)[[`float`](https://docs.python.org/3/builtins/functions.html#float)]) – seconds a request waits for a free upstream connection
    before it is answered `503` with `Retry-After` (and a WARNING is
    logged). `None`: [`DEFAULT_POOL_TIMEOUT_S`](_autosummary/enlace.proxy.html.md#enlace.proxy.DEFAULT_POOL_TIMEOUT_S).

A streamed response is relayed only while its client is connected: when the
client goes away, the upstream request is cancelled and its connection freed,
so abandoned event streams cannot fill the pool (enlace#159).

* **Returns:**
  An ASGI callable.

### enlace.proxy.platform_cookie_filter(`*`, names=('enlace_session', 'enlace_csrf', 'enlace_oauth_state', 'enlace_signup'), prefixes=('shared_auth_',))

Return a filter that keeps every cookie except the platform’s own.

Used for every proxied app (`mode="external"` and `mode="process"`): an
upstream has no business seeing a visitor’s platform session, and must not
be able to set (overwrite) one on the platform’s origin either.

Names match case-insensitively. Browsers and Starlette keep cookie names
case-sensitive, so `Enlace_Session` is a different cookie today, but a
case-variant of a platform name has no legitimate use and would become a
shadow the day any reader matched names loosely.

```pycon
>>> keep = platform_cookie_filter()
>>> [keep(n) for n in ("theme", "Enlace_Session", "SHARED_AUTH_x")]
[True, False, False]
```

* **Return type:**
  [`Callable`](https://docs.python.org/3/library/typing.html#typing.Callable)[[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str)], [`bool`](https://docs.python.org/3/builtins/functions.html#bool)]

### enlace.proxy.platform_cookie_names(platform=None)

The platform’s own cookie names, honouring a custom session cookie name.

`[auth]` is opaque to enlace core (enlace_auth owns its schema), so this
reads only the one key that renames a platform cookie.

```pycon
>>> from types import SimpleNamespace
>>> platform_cookie_names(SimpleNamespace(auth={"session_cookie_name": "s"}))[-1]
's'
```

* **Return type:**
  [`tuple`](https://docs.python.org/3/builtins/stdtypes.html#tuple)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`...`](https://docs.python.org/3/builtins/constants.html#Ellipsis)]

### enlace.proxy.platform_proxy_filters(platform=None, `*`, forward_credentials=False)

[`make_proxy_app()`](_autosummary/enlace.proxy.html.md#enlace.proxy.make_proxy_app) keyword arguments that keep platform credentials home.

The one policy for every proxied app, whatever runs it (an external server,
a local process, a container from `enlace_docker`): the upstream does not
see the visitor’s platform cookies or `X-CSRF-Token` unless the caller
passes *forward_credentials* (process and docker modes pass an app’s
`forward_platform_credentials`; external mode never does), and it may
never set a platform cookie or send [`PLATFORM_UNSAFE_RESPONSE_HEADERS`](_autosummary/enlace.proxy.html.md#enlace.proxy.PLATFORM_UNSAFE_RESPONSE_HEADERS),
whatever it is granted.

```pycon
>>> filters = platform_proxy_filters()
>>> filters["cookie_filter"]("enlace_session"), filters["cookie_filter"]("theme")
(False, True)
>>> platform_proxy_filters(forward_credentials=True)["cookie_filter"] is None
True
```

* **Return type:**
  [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)


# _autosummary/enlace.ratelimit.html.md

# enlace.ratelimit

Opt-in, per-app, per-client rate limits for mounted apps.

An app declares limits in its `app.toml`; enlace enforces them in front of the
app, so the app needs no code (and still runs alone without them):

```default
[rate_limit]
"POST /attempts" = "60/minute"      # method + path under the app's API prefix
"/search" = "10/second"             # no method: any method
"POST /items/*" = "100/hour"        # fnmatch-style glob
```

A request over its limit gets `429 Too Many Requests` with `Retry-After`.

**Who the client is.** Behind a reverse proxy the TCP peer is the proxy, so the
client address comes from `X-Forwarded-For` – but only when the peer is one of
platform.toml’s `[platform] trusted_proxies`, and read right to left skipping
trusted hops, so a client cannot spoof it by sending the header itself. With no
`trusted_proxies` the peer address in the ASGI scope is used as is (which is
already the client when the server itself resolves proxy headers, as uvicorn does
for a loopback proxy by default). IPv6 clients share a bucket per /64. Behind a
proxy on a unix socket (`uvicorn --uds`) there is no peer address at all: pass
`trust_unix_socket=True` (platform.toml `[platform] trust_unix_socket = true`)
so the proxy’s header is read; otherwise every client shares one “unknown” bucket.

**What is matched.** The request path is normalised first (`//`, `.` and
`..` collapsed, as an upstream would resolve them), so a rule cannot be
sidestepped with `/a/../attempts`. A `GET` rule also covers `HEAD`. CORS
preflights (`OPTIONS` with `Access-Control-Request-Method`) are never counted.
A websocket handshake is matched as `GET` and refused with close code 1008.

**Scope of the guarantee.** Buckets are in memory, per process: a host running N
worker processes allows up to N times the declared rate. Each rule tracks at most
`max_keys` clients. When full, idle buckets (full again, or with no hit left in
the window) are dropped first, since they carry no information; only then is the
least recently seen evicted (`on_overflow="evict"`, the default, warned once),
and an evicted bucket comes back full, so a client rotating through more addresses
than that (e.g. many IPv6 /64s) is not held to the rate. `on_overflow="deny"`
refuses new clients instead (fail closed). It bounds abuse; it is not an exact
quota. The limiter is a seam (`make_limiter`) for a shared one.

\*\*In production behind a proxy, set 

```
``
```

trusted_proxies\`\`\*\* unless the server
already resolves the client from the proxy’s header: otherwise every client
shares the proxy’s address, and one abusive client exhausts everyone’s bucket.

**Reusable on its own.** The client-address and limiter halves import nothing
beyond the standard library, so other services use them directly (`heed`’s
public ingest endpoint does): [`client_address()`](_autosummary/enlace.ratelimit.html.md#enlace.ratelimit.client_address) + [`bucket_key()`](_autosummary/enlace.ratelimit.html.md#enlace.ratelimit.bucket_key) say
who the client is, and any [`Limiter`](_autosummary/enlace.ratelimit.html.md#enlace.ratelimit.Limiter) – [`TokenBucketLimiter`](_autosummary/enlace.ratelimit.html.md#enlace.ratelimit.TokenBucketLimiter),
[`SlidingWindowLimiter`](_autosummary/enlace.ratelimit.html.md#enlace.ratelimit.SlidingWindowLimiter), [`MappingSlidingWindowLimiter`](_autosummary/enlace.ratelimit.html.md#enlace.ratelimit.MappingSlidingWindowLimiter) (one count
shared by every worker that shares its `MutableMapping`, e.g. a file store on one
host, no server needed), or [`RedisLimiter`](_autosummary/enlace.ratelimit.html.md#enlace.ratelimit.RedisLimiter) (one count shared by every worker
and host; needs the `[redis]` extra) – says whether it may proceed. To
share enlace’s own limits across workers, pass the Redis one to the seam:

```default
RateLimitMiddleware(app, rules=rules, make_limiter=lambda rate: RedisLimiter(
    client, rate))
```

Each rule charges its own key (the rule’s [`RateLimitRule.id`](_autosummary/enlace.ratelimit.html.md#enlace.ratelimit.RateLimitRule.id) plus the
client), so one shared client never mixes two rules’ counts.

### Module Attributes

| [`RATE_UNITS`](_autosummary/enlace.ratelimit.html.md#enlace.ratelimit.RATE_UNITS)                   | Window lengths, in seconds, a rate may be expressed in ("60/minute").                                                                                      |
|-------------------------------------------------------------------------------|------------------------------------------------------------------------------------------------------------------------------------------------------------|
| [`DEFAULT_MAX_KEYS`](_autosummary/enlace.ratelimit.html.md#enlace.ratelimit.DEFAULT_MAX_KEYS)             | Client buckets one rule tracks before evicting the least recently seen, so a flood of distinct (spoofed or rotating) clients cannot exhaust memory.        |
| [`OVERFLOW_POLICIES`](_autosummary/enlace.ratelimit.html.md#enlace.ratelimit.OVERFLOW_POLICIES)            | What an in-memory limiter does with a new key when every tracked one is busy: `"evict"` the least recently seen (fail open), or `"deny"` the new key.      |
| [`DEFAULT_MIN_SWEEP_SECONDS`](_autosummary/enlace.ratelimit.html.md#enlace.ratelimit.DEFAULT_MIN_SWEEP_SECONDS)    | A full in-memory limiter looks for idle keys at most this often, so a flood of new keys cannot make every request pay for a sweep.                         |
| [`DEFAULT_SWEEP_BATCH`](_autosummary/enlace.ratelimit.html.md#enlace.ratelimit.DEFAULT_SWEEP_BATCH)          | a sweep of a full limiter is a slice of its keys (oldest first) rather than all `max_keys`, so it cannot stall the event loop.                             |
| [`REDIS_ERROR_POLICIES`](_autosummary/enlace.ratelimit.html.md#enlace.ratelimit.REDIS_ERROR_POLICIES)         | ask its `fallback`, or refuse (`"deny"`, fail closed) or admit (`"allow"`, fail open) every request.                                                       |
| [`DEFAULT_MAPPING_SWEEP_EVERY`](_autosummary/enlace.ratelimit.html.md#enlace.ratelimit.DEFAULT_MAPPING_SWEEP_EVERY)  | The mapping limiter sweeps its stale keys once every this many requests...                                                                                 |
| [`DEFAULT_MAPPING_SWEEP_LIMIT`](_autosummary/enlace.ratelimit.html.md#enlace.ratelimit.DEFAULT_MAPPING_SWEEP_LIMIT)  | ...examining at most this many keys, so a sweep of a large store stays cheap.                                                                              |
| [`DEFAULT_IPV6_PREFIX`](_autosummary/enlace.ratelimit.html.md#enlace.ratelimit.DEFAULT_IPV6_PREFIX)          | one host usually owns a whole /64.                                                                                                                         |
| [`DEFAULT_REDIS_SOCKET_TIMEOUT`](_autosummary/enlace.ratelimit.html.md#enlace.ratelimit.DEFAULT_REDIS_SOCKET_TIMEOUT) | a hung Redis costs at most this long.                                                                                                                      |
| [`DEFAULT_REDIS_RETRY_SECONDS`](_autosummary/enlace.ratelimit.html.md#enlace.ratelimit.DEFAULT_REDIS_RETRY_SECONDS)  | After a Redis error, the Redis limiter uses its fallback this long before retrying, so an outage costs one timeout per this interval, not one per request. |

### Functions

| [`add_rate_limits`](_autosummary/enlace.ratelimit.html.md#enlace.ratelimit.add_rate_limits)(parent, config)                  | Install [`RateLimitMiddleware`](_autosummary/enlace.ratelimit.html.md#enlace.ratelimit.RateLimitMiddleware) on *parent* if any app declares limits.   |
|---------------------------------------------------------------------------------------------------|------------------------------------------------------------------------------------------------------------------------|
| [`bucket_key`](_autosummary/enlace.ratelimit.html.md#enlace.ratelimit.bucket_key)(address, \*[, ipv6_prefix])           | IPv4 as is; IPv6 grouped by its /`ipv6_prefix`.                                                                        |
| [`client_address`](_autosummary/enlace.ratelimit.html.md#enlace.ratelimit.client_address)(peer, forwarded_for, \*, trusted) | The client address: `X-Forwarded-For` only via a trusted peer, right to left.                                          |
| [`normalize_path`](_autosummary/enlace.ratelimit.html.md#enlace.ratelimit.normalize_path)(path)                             | Collapse `//`, `.` and `..` the way an upstream would resolve them.                                                    |
| [`parse_address`](_autosummary/enlace.ratelimit.html.md#enlace.ratelimit.parse_address)(text)                              | An IP address from a peer or forwarded hop, or None if it is not one.                                                  |
| [`parse_networks`](_autosummary/enlace.ratelimit.html.md#enlace.ratelimit.parse_networks)(proxies)                          | Parse IPs/CIDRs (strings or network objects) into networks; raises ValueError.                                         |
| [`parse_rate`](_autosummary/enlace.ratelimit.html.md#enlace.ratelimit.parse_rate)(text)                                 | Parse `"60/minute"` (also `60/min`, `60/m`, `5/seconds`...).                                                           |
| [`parse_rule_key`](_autosummary/enlace.ratelimit.html.md#enlace.ratelimit.parse_rule_key)(key)                              | Split an app.toml key into `(method or None, path)`.                                                                   |
| [`rules_for_app`](_autosummary/enlace.ratelimit.html.md#enlace.ratelimit.rules_for_app)(app, route_prefix, table)          | The app's declared limits as rules on full request paths.                                                              |
| [`validate_rate_limits`](_autosummary/enlace.ratelimit.html.md#enlace.ratelimit.validate_rate_limits)(table)                      | Check an app.toml `[rate_limit]` table, raising ValueError on any bad entry.                                           |

### Classes

| [`Limiter`](_autosummary/enlace.ratelimit.html.md#enlace.ratelimit.Limiter)(\*args, \*\*kwargs)                      | Take one request for `key`: 0 if allowed, else seconds until it would be.                                   |
|---------------------------------------------------------------------------------------------------|-------------------------------------------------------------------------------------------------------------|
| [`MappingSlidingWindowLimiter`](_autosummary/enlace.ratelimit.html.md#enlace.ratelimit.MappingSlidingWindowLimiter)(rate[, store, ...])  | Sliding window in any `MutableMapping`: one count per store, not per process.                               |
| [`Rate`](_autosummary/enlace.ratelimit.html.md#enlace.ratelimit.Rate)(limit, window)                              | `limit` requests per `window` seconds (`limit >= 1`, `window > 0`).                                         |
| [`RateLimitMiddleware`](_autosummary/enlace.ratelimit.html.md#enlace.ratelimit.RateLimitMiddleware)(app, \*, rules[, ...])       | Pure ASGI middleware enforcing [`RateLimitRule`](_autosummary/enlace.ratelimit.html.md#enlace.ratelimit.RateLimitRule) s per client. |
| [`RateLimitRule`](_autosummary/enlace.ratelimit.html.md#enlace.ratelimit.RateLimitRule)(app, method, path, rate, spec)     | One declared limit: requests matching `method` + `path` share `rate`.                                       |
| [`RedisLimiter`](_autosummary/enlace.ratelimit.html.md#enlace.ratelimit.RedisLimiter)(client, rate, \*[, namespace, ...]) | Fixed window in Redis: one count per key per window, shared by every worker.                                |
| [`SlidingWindowLimiter`](_autosummary/enlace.ratelimit.html.md#enlace.ratelimit.SlidingWindowLimiter)(rate, \*[, max_keys, ...])  | In-memory sliding window: at most `rate.limit` requests in any `window`.                                    |
| [`TokenBucketLimiter`](_autosummary/enlace.ratelimit.html.md#enlace.ratelimit.TokenBucketLimiter)(rate, \*[, max_keys, ...])    | In-memory token buckets, one per key, bounded in number (LRU eviction).                                     |

### enlace.ratelimit.DEFAULT_IPV6_PREFIX *= 64*

one host usually owns a whole /64.

* **Type:**
  IPv6 clients are grouped by this prefix

### enlace.ratelimit.DEFAULT_MAPPING_SWEEP_EVERY *= 200*

The mapping limiter sweeps its stale keys once every this many requests…

### enlace.ratelimit.DEFAULT_MAPPING_SWEEP_LIMIT *= 500*

…examining at most this many keys, so a sweep of a large store stays cheap.

### enlace.ratelimit.DEFAULT_MAX_KEYS *= 100000*

Client buckets one rule tracks before evicting the least recently seen, so a
flood of distinct (spoofed or rotating) clients cannot exhaust memory.

### enlace.ratelimit.DEFAULT_MIN_SWEEP_SECONDS *= 1.0*

A full in-memory limiter looks for idle keys at most this often, so a flood of
new keys cannot make every request pay for a sweep.

### enlace.ratelimit.DEFAULT_REDIS_RETRY_SECONDS *= 5.0*

After a Redis error, the Redis limiter uses its fallback this long before retrying,
so an outage costs one timeout per this interval, not one per request.

### enlace.ratelimit.DEFAULT_REDIS_SOCKET_TIMEOUT *= 0.5*

a hung Redis costs at most this long.

* **Type:**
  Connect/read timeout of the Redis limiter

### enlace.ratelimit.DEFAULT_SWEEP_BATCH *= 1024*

a sweep of a full limiter is a slice of its keys
(oldest first) rather than all `max_keys`, so it cannot stall the event loop.

* **Type:**
  Keys one sweep examines

### *class* enlace.ratelimit.Limiter(\*args, \*\*kwargs)

Bases: [`Protocol`](https://docs.python.org/3/library/typing.html#typing.Protocol)

Take one request for `key`: 0 if allowed, else seconds until it would be.

### *class* enlace.ratelimit.MappingSlidingWindowLimiter(rate, store=None, \*, namespace='', clock=<built-in function time>, sweep_every=200, sweep_limit=500, blocking=None)

Bases: `_AllowMixin`

Sliding window in any `MutableMapping`: one count per store, not per process.

Give it a store several worker processes share (a file-backed mapping on one
disk, a `dol` store) and the limit holds across all of them, with no server to
run; a plain `dict` (the default) serves one process. Across hosts,
[`RedisLimiter`](_autosummary/enlace.ratelimit.html.md#enlace.ratelimit.RedisLimiter) replaces it (a fixed window, so bursts up to twice the
rate at a window boundary).

Built for security budgets (guessing a code, sending mail), so it differs from
[`SlidingWindowLimiter`](_autosummary/enlace.ratelimit.html.md#enlace.ratelimit.SlidingWindowLimiter) in two ways. A refused request is still recorded:
a client that keeps hammering stays refused instead of getting one more through
each time an old hit ages out, and the wait returned is until the window holds
fewer than `rate.limit` of its hits. And with a store shared between
processes the read-modify-write is not atomic, so concurrent requests can see
the same count: the limit is approximate by a few hits, which suits a rate
limit, never a hard cap (count attempts with a real counter for that).

The store maps a hashed key, prefixed with `namespace` (letters, digits, `_`
and `-`) and the rate, so several limiters can share one store, to the key’s
last `rate.limit` hit times (wall clock, comparable across processes). Every
`sweep_every` requests it deletes stale keys of its own (no hit left in the
window), examining `sweep_limit` of them per sweep and resuming where the last
sweep stopped. It never raises: a damaged entry counts as empty, and a store
that cannot be listed or written admits (warned once), rather than turning a
rate limit into a 500. `blocking` (default: true when a store is given) makes
[`RateLimitMiddleware`](_autosummary/enlace.ratelimit.html.md#enlace.ratelimit.RateLimitMiddleware) run it off the event loop.

```pycon
>>> now = [0.0]
>>> lim = MappingSlidingWindowLimiter(Rate(2, 60), clock=lambda: now[0])
>>> [lim.allow("ip:1") for _ in range(2)]
[True, True]
>>> now[0] = 30.0
>>> lim.acquire("ip:1")  # refused, and recorded: wait until the hit at 0 leaves
30.0
>>> now[0] = 61.0
>>> lim.acquire("ip:1")  # one hit (at 30) left in the window: admitted
0.0
```

#### store_key(key)

Where *key*’s hits live: hashed, so no address ends up in a file name.

* **Return type:**
  [`str`](https://docs.python.org/3/builtins/stdtypes.html#str)

### enlace.ratelimit.OVERFLOW_POLICIES *= ('evict', 'deny')*

What an in-memory limiter does with a new key when every tracked one is busy:
`"evict"` the least recently seen (fail open), or `"deny"` the new key.

### enlace.ratelimit.RATE_UNITS *= {'d': 86400, 'day': 86400, 'h': 3600, 'hour': 3600, 'm': 60, 'min': 60, 'minute': 60, 's': 1, 'sec': 1, 'second': 1}*

Window lengths, in seconds, a rate may be expressed in (“60/minute”).

### enlace.ratelimit.REDIS_ERROR_POLICIES *= ('fallback', 'deny', 'allow')*

ask its `fallback`, or
refuse (`"deny"`, fail closed) or admit (`"allow"`, fail open) every request.

* **Type:**
  What the Redis limiter does while Redis is failing

### *class* enlace.ratelimit.Rate(limit, window)

Bases: [`object`](https://docs.python.org/3/builtins/functions.html#object)

`limit` requests per `window` seconds (`limit >= 1`, `window > 0`).

```pycon
>>> Rate(0, 60)
Traceback (most recent call last):
...
ValueError: Rate needs limit >= 1 and a finite window > 0, got Rate(0, 60)
```

### *class* enlace.ratelimit.RateLimitMiddleware(app, \*, rules, trusted_proxies=(), make_limiter=<class 'enlace.ratelimit.TokenBucketLimiter'>, ipv6_prefix=64, trust_unix_socket=False)

Bases: [`object`](https://docs.python.org/3/builtins/functions.html#object)

Pure ASGI middleware enforcing [`RateLimitRule`](_autosummary/enlace.ratelimit.html.md#enlace.ratelimit.RateLimitRule) s per client.

Every rule a request matches is charged (a request may count against a
narrow and a broad rule); the first one exhausted answers 429.

`trust_unix_socket` trusts a connection with no peer address (a proxy on a
unix socket) to name the client in `X-Forwarded-For`; anything that can
reach the socket can then pick its own address, so only the proxy should.

### *class* enlace.ratelimit.RateLimitRule(app, method, path, rate, spec)

Bases: [`object`](https://docs.python.org/3/builtins/functions.html#object)

One declared limit: requests matching `method` + `path` share `rate`.

`method` is `None` for any method; `path` is a full request path (or an
fnmatch glob) and `spec` is the app.toml text it came from, for messages.

#### *property* id *: [str](https://docs.python.org/3/builtins/stdtypes.html#str)*

the prefix of every key it charges.

```pycon
>>> RateLimitRule("a", "GET", "/api/a/x", Rate(1, 1), "GET /x = 1/s").id
'a:GET /x = 1/s'
```

* **Type:**
  Names the rule across processes

#### matches(method, path)

Whether a request matches; *path* should be [`normalize_path()`](_autosummary/enlace.ratelimit.html.md#enlace.ratelimit.normalize_path) ed.

```pycon
>>> r = RateLimitRule("a", "GET", "/x", Rate(1, 1), "")
>>> r.matches("HEAD", "/x"), r.matches("POST", "/x")
(True, False)
```

* **Return type:**
  [`bool`](https://docs.python.org/3/builtins/functions.html#bool)

### *class* enlace.ratelimit.RedisLimiter(client, rate, \*, namespace='enlace:rl', fallback=None, max_keys=100000, retry_seconds=5.0, on_error='fallback', clock=<built-in function time>)

Bases: `_AllowMixin`

Fixed window in Redis: one count per key per window, shared by every worker.

`client` is any redis-py compatible client (injected; tests use a fake), or
build one with [`from_url()`](_autosummary/enlace.ratelimit.html.md#enlace.ratelimit.RedisLimiter.from_url); an asyncio client is refused up front (the
limiter’s calls are synchronous). When Redis errors, `on_error` decides:
`"fallback"` (the default) asks `fallback` (a per-process in-memory limiter
by default), so an outage degrades protection instead of either refusing
everything or lifting the limit; `"deny"` refuses every request (fail closed,
for a public endpoint that would rather refuse than allow N workers times the
rate) and `"allow"` admits every one (fail open).

A fixed window admits up to twice `rate.limit` across a window boundary; the
price of one round trip and one counter per key. Keys go into Redis as given,
so they must come from a bounded set (client bucket keys, rule ids), never raw
client input. After an error `on_error` alone decides for
`retry_seconds` (one warning per outage), so a hung Redis costs one
`socket_timeout` per interval rather than one per request. `max_keys` sizes
the default fallback only.

`acquire` does blocking I/O: [`RateLimitMiddleware`](_autosummary/enlace.ratelimit.html.md#enlace.ratelimit.RateLimitMiddleware) runs a limiter whose
`blocking` attribute is true in a worker thread, off the event loop.

#### *classmethod* from_url(url, \*args, socket_timeout=0.5, \*\*kwargs)

Build from a `redis://` URL (needs the `redis` client installed).

`socket_timeout` bounds both connect and reads, so a hung Redis costs at
most that long before the fallback limiter decides. Other arguments go to
the constructor.

#### install_hint *= "pip install 'enlace[redis]'"*

Shown when the optional `redis` client is not installed.

#### redis_key(key, index)

The Redis counter for `key` in window number `index`.

The window length is part of it, so two limiters sharing a namespace but
not a rate never share a counter.

* **Return type:**
  [`str`](https://docs.python.org/3/builtins/stdtypes.html#str)

### *class* enlace.ratelimit.SlidingWindowLimiter(rate, \*, max_keys=100000, on_overflow='evict', min_sweep_seconds=1.0, sweep_batch=1024, clock=<built-in function monotonic>)

Bases: `_BoundedKeys`, `_AllowMixin`

In-memory sliding window: at most `rate.limit` requests in any `window`.

Unlike [`TokenBucketLimiter`](_autosummary/enlace.ratelimit.html.md#enlace.ratelimit.TokenBucketLimiter) there is no refill between hits: a client
that spent its budget waits until its oldest hit leaves the window. Per process
(N workers allow N times the rate); the number of tracked keys is bounded
(`max_keys`: keys with no hit left in the window go first, then
`on_overflow` decides) so a flood of distinct keys cannot exhaust memory.
Each key keeps up to `rate.limit` timestamps, so memory is bounded by
`max_keys * rate.limit`: prefer [`TokenBucketLimiter`](_autosummary/enlace.ratelimit.html.md#enlace.ratelimit.TokenBucketLimiter) (one pair of
floats per key) for large limits.

```pycon
>>> now = [0.0]
>>> lim = SlidingWindowLimiter(Rate(1, 10), clock=lambda: now[0])
>>> lim.acquire("a"), lim.acquire("a")
(0.0, 10.0)
>>> now[0] = 10.0
>>> lim.allow("a")
True
```

### *class* enlace.ratelimit.TokenBucketLimiter(rate, \*, max_keys=100000, on_overflow='evict', min_sweep_seconds=1.0, sweep_batch=1024, clock=<built-in function monotonic>)

Bases: `_BoundedKeys`, `_AllowMixin`

In-memory token buckets, one per key, bounded in number (LRU eviction).

A bucket holds up to `rate.limit` tokens and refills continuously at
`limit / window` per second, so bursts up to the limit pass and the
sustained rate is the declared one. At `max_keys` keys, full buckets are
dropped first, then `on_overflow` decides (see `_BoundedKeys`).

```pycon
>>> now = [0.0]
>>> lim = TokenBucketLimiter(Rate(1, 10), max_keys=1, on_overflow="deny",
...     clock=lambda: now[0])
>>> lim.acquire("a"), lim.acquire("b")  # "a" is busy: the new "b" is refused
(0.0, 10.0)
>>> now[0] = 10.0  # "a" is full again: idle, so it makes room
>>> lim.allow("b")
True
```

### enlace.ratelimit.add_rate_limits(parent, config)

Install [`RateLimitMiddleware`](_autosummary/enlace.ratelimit.html.md#enlace.ratelimit.RateLimitMiddleware) on *parent* if any app declares limits.

* **Return type:**
  [`bool`](https://docs.python.org/3/builtins/functions.html#bool)

### enlace.ratelimit.bucket_key(address, `*`, ipv6_prefix=64)

IPv4 as is; IPv6 grouped by its /`ipv6_prefix`.

```pycon
>>> bucket_key("2001:db8::1") == bucket_key("2001:db8::ffff")
True
```

* **Return type:**
  [`str`](https://docs.python.org/3/builtins/stdtypes.html#str)

### enlace.ratelimit.client_address(peer, forwarded_for, `*`, trusted, trust_unix_socket=False)

The client address: `X-Forwarded-For` only via a trusted peer, right to left.

A missing peer (`None`: a unix-socket connection) is trusted only with
`trust_unix_socket`, for a proxy that reaches the server over a socket.

```pycon
>>> nets = parse_networks(["127.0.0.1"])
>>> client_address("127.0.0.1", "6.6.6.6, 1.2.3.4", trusted=nets)
'1.2.3.4'
>>> client_address("5.5.5.5", "1.2.3.4", trusted=nets)  # untrusted peer
'5.5.5.5'
>>> client_address(None, "1.2.3.4", trusted=[]), client_address(
...     None, "1.2.3.4", trusted=[], trust_unix_socket=True)
('unknown', '1.2.3.4')
```

* **Return type:**
  [`str`](https://docs.python.org/3/builtins/stdtypes.html#str)

### enlace.ratelimit.normalize_path(path)

Collapse `//`, `.` and `..` the way an upstream would resolve them.

```pycon
>>> normalize_path("/api/x/foo/../attempts"), normalize_path("//api/./x//a/")
('/api/x/attempts', '/api/x/a/')
```

* **Return type:**
  [`str`](https://docs.python.org/3/builtins/stdtypes.html#str)

### enlace.ratelimit.parse_address(text)

An IP address from a peer or forwarded hop, or None if it is not one.

Strips a port and IPv6 brackets, and unwraps IPv4-mapped IPv6 addresses.

```pycon
>>> [str(parse_address(t)) for t in ("1.2.3.4:80", "[::1]:443", "::ffff:10.0.0.1")]
['1.2.3.4', '::1', '10.0.0.1']
>>> parse_address("unknown") is None
True
>>> str(parse_address("fe80::1%eth0"))
'fe80::1'
```

### enlace.ratelimit.parse_networks(proxies)

Parse IPs/CIDRs (strings or network objects) into networks; raises ValueError.

Call it once, at startup, so a typo fails loudly there, not on every request.

```pycon
>>> parse_networks(["127.0.0.1", "10.0.0.0/8"])
[IPv4Network('127.0.0.1/32'), IPv4Network('10.0.0.0/8')]
```

* **Return type:**
  [`list`](https://docs.python.org/3/builtins/stdtypes.html#list)[[`IPv4Network`](https://docs.python.org/3/library/ipaddress.html#ipaddress.IPv4Network) | [`IPv6Network`](https://docs.python.org/3/library/ipaddress.html#ipaddress.IPv6Network)]

### enlace.ratelimit.parse_rate(text)

Parse `"60/minute"` (also `60/min`, `60/m`, `5/seconds`…).

```pycon
>>> parse_rate("60/minute")
Rate(limit=60, window=60)
>>> parse_rate("10 / s")
Rate(limit=10, window=1)
```

* **Return type:**
  [`Rate`](_autosummary/enlace.ratelimit.html.md#enlace.ratelimit.Rate)

### enlace.ratelimit.parse_rule_key(key)

Split an app.toml key into `(method or None, path)`.

```pycon
>>> parse_rule_key("POST /attempts")
('POST', '/attempts')
>>> parse_rule_key("/search")
(None, '/search')
```

* **Return type:**
  [`tuple`](https://docs.python.org/3/builtins/stdtypes.html#tuple)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str) | [`None`](https://docs.python.org/3/builtins/constants.html#None), [`str`](https://docs.python.org/3/builtins/stdtypes.html#str)]

### enlace.ratelimit.rules_for_app(app, route_prefix, table)

The app’s declared limits as rules on full request paths.

### enlace.ratelimit.validate_rate_limits(table)

Check an app.toml `[rate_limit]` table, raising ValueError on any bad entry.

* **Return type:**
  [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`str`](https://docs.python.org/3/builtins/stdtypes.html#str)]


# _autosummary/enlace.response_headers.html.md

# enlace.response_headers

Per-app response headers declared in `app.toml`; cross-origin isolation in a line.

An app names headers for sub-paths of itself, and enlace adds them to every response
on those paths, whoever produced it (the app’s frontend, its API, the sign-in gate):

```default
cross_origin_isolated = ["lab"]   # COOP + COEP + CORP on /{name}/lab/...

[response_headers]
"lab" = { "Cross-Origin-Embedder-Policy" = "credentialless" }  # overrides one
"/" = { "X-Robots-Tag" = "noindex" }                           # the whole app
```

Both are off by default: an app that declares neither gets no header from here, and
the middleware is not even installed when no app declares one.

**Paths.** A key is a sub-path of the app, `"/"` (or `""`) for all of it. It
applies under each of the app’s mounts: the page at `/{name}/` and the API at its
`route_prefix` (so `CORP: same-origin` also lands on `{route_prefix}/lab/`,
harmless for same-origin fetches). Matching is by whole segments: `"lab"` covers
`/{name}/lab` and `/{name}/lab/...`, never `/{name}/labels`. A request belongs
to the app with the longest mount covering it, and only that app’s keys apply, so
one app’s declaration never reaches another app’s paths. When several of its keys
match, the longest wins header by header. A declared header replaces one of the same
name already on the response. Headers that would corrupt the response or act on the
whole origin (`Set-Cookie`, framing headers, `Clear-Site-Data`,
`Strict-Transport-Security`…) are refused: see [`FORBIDDEN_HEADERS`](_autosummary/enlace.response_headers.html.md#enlace.response_headers.FORBIDDEN_HEADERS). So is
`Access-Control-*`, the platform’s CORS answer: see [`FORBIDDEN_HEADER_PREFIXES`](_autosummary/enlace.response_headers.html.md#enlace.response_headers.FORBIDDEN_HEADER_PREFIXES).

**Cross-origin isolation.** `cross_origin_isolated = true` (the whole app) or a
list of sub-paths sends [`CROSS_ORIGIN_ISOLATION_HEADERS`](_autosummary/enlace.response_headers.html.md#enlace.response_headers.CROSS_ORIGIN_ISOLATION_HEADERS). A page served with
them gets `crossOriginIsolated === true`, hence `SharedArrayBuffer` (threaded
WebAssembly, memory shared with an `AudioWorklet`) and precise timers. The price,
on every isolated page: a cross-origin resource loads only if it opts in (CORS, or
`Cross-Origin-Resource-Policy: cross-origin`), so third-party embeds (YouTube and
other iframes, analytics and ad scripts, images and fonts from a CDN that sends no
CORP) stop loading; a window it opens, or that opened it, loses its handle to it
unless same-origin (OAuth and payment pop-ups that report back through
`window.opener`); and `CORP: same-origin` stops other sites embedding its files.
Keep it on the one route that needs it, and mind three consequences:

- **Workers.** A dedicated worker started by an isolated page must have its *script*
  served with a compatible COEP, or it does not start at all. Put worker scripts
  (and the scripts that spawn threads, such as onnxruntime-web’s `.mjs`) under the
  isolated sub-path. Same-origin page scripts, wasm and data elsewhere need nothing.
- **Navigation.** Isolation is fixed when a document loads: a client-side route
  change into the isolated path does not isolate the page; link to it with a full
  navigation.
- **SPA fallback.** An unknown path under the isolated sub-path falls back to the
  app’s root `index.html`, served isolated; give the isolated page its own
  `index.html` and link to that.

The three-callable middleware is pure ASGI, as every enlace middleware is.

### Module Attributes

| [`CROSS_ORIGIN_ISOLATION_HEADERS`](_autosummary/enlace.response_headers.html.md#enlace.response_headers.CROSS_ORIGIN_ISOLATION_HEADERS)   | What `cross_origin_isolated` sends.                                                                                                                                        |
|-----------------------------------------------------------------------------------|----------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| [`FORBIDDEN_HEADERS`](_autosummary/enlace.response_headers.html.md#enlace.response_headers.FORBIDDEN_HEADERS)                | replacing them would corrupt the response (framing, encoding, type), clobber the platform's session and CSRF cookies, or act on the whole origin, i.e. on every other app. |
| [`FORBIDDEN_HEADER_PREFIXES`](_autosummary/enlace.response_headers.html.md#enlace.response_headers.FORBIDDEN_HEADER_PREFIXES)        | Header-name prefixes an app may not declare (lower-case).                                                                                                                  |

### Functions

| [`add_response_headers`](_autosummary/enlace.response_headers.html.md#enlace.response_headers.add_response_headers)(parent, config)    | Install [`ResponseHeadersMiddleware`](_autosummary/enlace.response_headers.html.md#enlace.response_headers.ResponseHeadersMiddleware) on *parent* if an app declares any.   |
|------------------------------------------------------------------------------------------|--------------------------------------------------------------------------------------------------------------------------|
| [`app_header_table`](_autosummary/enlace.response_headers.html.md#enlace.response_headers.app_header_table)(app)                   | Sub-path -> headers for an app: isolation, then `[response_headers]` on top.                                             |
| [`app_mounts`](_autosummary/enlace.response_headers.html.md#enlace.response_headers.app_mounts)(app)                         | The path prefixes an app answers under: its page and its API, root excluded.                                             |
| [`header_rules_for_app`](_autosummary/enlace.response_headers.html.md#enlace.response_headers.header_rules_for_app)(app)               | The app's headers as `(mount, absolute path prefix, headers)` rules.                                                     |
| [`merge_headers`](_autosummary/enlace.response_headers.html.md#enlace.response_headers.merge_headers)(\*layers)                 | Merge header dicts, later layers winning, names compared case-insensitively.                                             |
| [`normalize_subpath`](_autosummary/enlace.response_headers.html.md#enlace.response_headers.normalize_subpath)(key)                  | A sub-path key made canonical: no slash at either end, `""` for the whole app.                                           |
| [`validate_cross_origin_isolated`](_autosummary/enlace.response_headers.html.md#enlace.response_headers.validate_cross_origin_isolated)(value)   | Check `cross_origin_isolated`: a bool, or a list of sub-paths (normalised).                                              |
| [`validate_response_headers`](_autosummary/enlace.response_headers.html.md#enlace.response_headers.validate_response_headers)(table)        | Check an app.toml `[response_headers]` table; keys come back normalised.                                                 |
| [`validate_subpath_switch`](_autosummary/enlace.response_headers.html.md#enlace.response_headers.validate_subpath_switch)(value, \*, key) | Check an app.toml switch that is a bool or a list of sub-paths (normalised).                                             |

### Classes

| [`ResponseHeadersMiddleware`](_autosummary/enlace.response_headers.html.md#enlace.response_headers.ResponseHeadersMiddleware)(app, \*, rules[, ...])   | Pure-ASGI middleware adding declared headers to responses under path prefixes.   |
|-----------------------------------------------------------------------------------------------------|----------------------------------------------------------------------------------|

### enlace.response_headers.CROSS_ORIGIN_ISOLATION_HEADERS *: [dict](https://docs.python.org/3/builtins/stdtypes.html#dict)[[str](https://docs.python.org/3/builtins/stdtypes.html#str), [str](https://docs.python.org/3/builtins/stdtypes.html#str)]* *= {'Cross-Origin-Embedder-Policy': 'require-corp', 'Cross-Origin-Opener-Policy': 'same-origin', 'Cross-Origin-Resource-Policy': 'same-origin'}*

What `cross_origin_isolated` sends. `require-corp` rather than `credentialless`
because Safari supports only the former; an app can override it per sub-path.

### enlace.response_headers.FORBIDDEN_HEADERS *: [frozenset](https://docs.python.org/3/builtins/stdtypes.html#frozenset)[[str](https://docs.python.org/3/builtins/stdtypes.html#str)]* *= frozenset({'accept-ch', 'alt-svc', 'clear-site-data', 'connection', 'content-encoding', 'content-length', 'content-range', 'content-type', 'critical-ch', 'keep-alive', 'location', 'nel', 'origin-agent-cluster', 'report-to', 'service-worker-allowed', 'set-cookie', 'strict-transport-security', 'te', 'trailer', 'transfer-encoding', 'upgrade', 'www-authenticate'})*

replacing them would corrupt the
response (framing, encoding, type), clobber the platform’s session and CSRF
cookies, or act on the whole origin, i.e. on every other app.

* **Type:**
  Header names an app may not declare (lower-case)

### enlace.response_headers.FORBIDDEN_HEADER_PREFIXES *: [tuple](https://docs.python.org/3/builtins/stdtypes.html#tuple)[[str](https://docs.python.org/3/builtins/stdtypes.html#str), ...]* *= ('access-control-',)*

Header-name prefixes an app may not declare (lower-case). `access-control-*` is
the platform’s CORS answer: this middleware wraps CORS, so a declared value would
replace it, e.g. pairing a chosen origin with `Allow-Credentials` on the app’s API.

### *class* enlace.response_headers.ResponseHeadersMiddleware(app, `*`, rules, mounts=())

Bases: [`object`](https://docs.python.org/3/builtins/functions.html#object)

Pure-ASGI middleware adding declared headers to responses under path prefixes.

*rules* are `(mount, prefix, headers)` triples on full request paths. A request
is owned by the longest of *mounts* covering it (every app’s mounts, so an app
with a shorter mount never reaches a longer one’s paths); only the rules of that
mount apply, longer prefixes last, so the most specific wins a header both
declare. Websockets and lifespan pass through untouched.

```pycon
>>> import asyncio
>>> async def app(scope, receive, send):
...     await send({"type": "http.response.start", "status": 200, "headers": []})
...     await send({"type": "http.response.body", "body": b""})
>>> mw = ResponseHeadersMiddleware(app, rules=[("/a", "/a", {"X-A": "1"})])
>>> sent = []
>>> async def send(m): sent.append(m)
>>> asyncio.run(mw({"type": "http", "path": "/a/b"}, None, send))
>>> sent[0]["headers"]
[(b'x-a', b'1')]
```

#### headers_for(path)

The headers a response to *path* gets (empty when no rule covers it).

* **Return type:**
  [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`str`](https://docs.python.org/3/builtins/stdtypes.html#str)]

### enlace.response_headers.add_response_headers(parent, config)

Install [`ResponseHeadersMiddleware`](_autosummary/enlace.response_headers.html.md#enlace.response_headers.ResponseHeadersMiddleware) on *parent* if an app declares any.

* **Return type:**
  [`bool`](https://docs.python.org/3/builtins/functions.html#bool)

### enlace.response_headers.app_header_table(app)

Sub-path -> headers for an app: isolation, then `[response_headers]` on top.

* **Return type:**
  [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`str`](https://docs.python.org/3/builtins/stdtypes.html#str)]]

### enlace.response_headers.app_mounts(app)

The path prefixes an app answers under: its page and its API, root excluded.

* **Return type:**
  [`list`](https://docs.python.org/3/builtins/stdtypes.html#list)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str)]

### enlace.response_headers.header_rules_for_app(app)

The app’s headers as `(mount, absolute path prefix, headers)` rules.

* **Return type:**
  [`list`](https://docs.python.org/3/builtins/stdtypes.html#list)[[`tuple`](https://docs.python.org/3/builtins/stdtypes.html#tuple)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`str`](https://docs.python.org/3/builtins/stdtypes.html#str)]]]

### enlace.response_headers.merge_headers(\*layers)

Merge header dicts, later layers winning, names compared case-insensitively.

```pycon
>>> merge_headers({"X-A": "1", "X-B": "2"}, {"x-a": "3"})
{'X-B': '2', 'x-a': '3'}
```

* **Return type:**
  [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`str`](https://docs.python.org/3/builtins/stdtypes.html#str)]

### enlace.response_headers.normalize_subpath(key)

A sub-path key made canonical: no slash at either end, `""` for the whole app.

```pycon
>>> normalize_subpath("/lab/"), normalize_subpath("lab"), normalize_subpath("/")
('lab', 'lab', '')
```

* **Return type:**
  [`str`](https://docs.python.org/3/builtins/stdtypes.html#str)

### enlace.response_headers.validate_cross_origin_isolated(value)

Check `cross_origin_isolated`: a bool, or a list of sub-paths (normalised).

```pycon
>>> validate_cross_origin_isolated(["/lab/"])
['lab']
```

* **Return type:**
  [`bool`](https://docs.python.org/3/builtins/functions.html#bool) | [`list`](https://docs.python.org/3/builtins/stdtypes.html#list)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str)]

### enlace.response_headers.validate_response_headers(table)

Check an app.toml `[response_headers]` table; keys come back normalised.

```pycon
>>> validate_response_headers({"/lab/": {"X-A": "1"}})
{'lab': {'X-A': '1'}}
```

* **Return type:**
  [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`str`](https://docs.python.org/3/builtins/stdtypes.html#str)]]

### enlace.response_headers.validate_subpath_switch(value, `*`, key)

Check an app.toml switch that is a bool or a list of sub-paths (normalised).

The shape of `cross_origin_isolated` and `csrf`: `true` for the whole
app, or the sub-paths it applies to. *key* names the switch in errors.

```pycon
>>> validate_subpath_switch(["/edit/", "notes"], key="csrf")
['edit', 'notes']
>>> validate_subpath_switch(True, key="csrf")
True
```

* **Return type:**
  [`bool`](https://docs.python.org/3/builtins/functions.html#bool) | [`list`](https://docs.python.org/3/builtins/stdtypes.html#list)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str)]


# _autosummary/enlace.strategies.html.md

# enlace.strategies

Backend-strategy registry and built-in strategies for enlace.

A `BackendStrategy` owns everything mode-specific about an app:

- which `app.toml` keys it understands (`toml_field_map` / `path_keys`);
- whether discovery should skip Python introspection
  (`skip_python_introspection`);
- mode-specific config validation (`validate`);
- how to expose the app over HTTP (`make_asgi` — returns an ASGI sub-app
  to mount, `None` for no HTTP);
- how to run the app as a managed process (`make_lifecycle` — returns a
  `Lifecycle` to supervise, `None` for no process).

This module is the **open/closed extension point** for new backend modes.
The four built-in strategies (`asgi`, `process`, `external`,
`static`) capture today’s behavior verbatim. External plugins like
`enlace_docker` register additional strategies via the
`enlace.backend_strategies` entry-point group; installing the plugin
package is enough — no user code change required.

Registry semantics:

- `register_strategy` is idempotent on `name` collisions: the latest
  registration wins (so plugins can override built-ins if they really must).
- `get_strategy` performs a *lazy* entry-point scan on cache miss, so
  tests and direct callers don’t need to import plugin packages manually.
- The four built-ins are registered eagerly at module import.

### Functions

| [`collect_strategy_field_maps`](_autosummary/enlace.strategies.html.md#enlace.strategies.collect_strategy_field_maps)()   | Aggregate `toml_field_map` and `path_keys` across all strategies.          |
|----------------------------------------------------------------------------------|----------------------------------------------------------------------------|
| [`get_strategy`](_autosummary/enlace.strategies.html.md#enlace.strategies.get_strategy)(name)              | Return the strategy registered for `name`.                                 |
| [`iter_strategies`](_autosummary/enlace.strategies.html.md#enlace.strategies.iter_strategies)()               | Return all registered strategies (after entry-point scan), sorted by name. |
| [`known_modes`](_autosummary/enlace.strategies.html.md#enlace.strategies.known_modes)()                   | Return a sorted list of registered mode names (after entry-point scan).    |
| [`register_strategy`](_autosummary/enlace.strategies.html.md#enlace.strategies.register_strategy)(strategy)     | Register a backend strategy under its `name`.                              |

### Classes

| [`AsgiStrategy`](_autosummary/enlace.strategies.html.md#enlace.strategies.AsgiStrategy)()                | Default mode: import the app's Python module and mount its ASGI callable.   |
|--------------------------------------------------------------------------------|-----------------------------------------------------------------------------|
| [`BackendStrategy`](_autosummary/enlace.strategies.html.md#enlace.strategies.BackendStrategy)()             | Base class for backend strategies.                                          |
| [`ExternalStrategy`](_autosummary/enlace.strategies.html.md#enlace.strategies.ExternalStrategy)()            | Route to a pre-existing service at a known URL; no lifecycle.               |
| [`Lifecycle`](_autosummary/enlace.strategies.html.md#enlace.strategies.Lifecycle)(\*args, \*\*kwargs) | Protocol for an enlace-supervised backend.                                  |
| [`ProcessStrategy`](_autosummary/enlace.strategies.html.md#enlace.strategies.ProcessStrategy)()             | Spawn the app as a child process, health-check, restart, proxy.             |
| [`StaticStrategy`](_autosummary/enlace.strategies.html.md#enlace.strategies.StaticStrategy)()              | Serve a directory of static files (no Python, no proxy).                    |

### *class* enlace.strategies.AsgiStrategy

Bases: [`BackendStrategy`](_autosummary/enlace.strategies.html.md#enlace.strategies.BackendStrategy)

Default mode: import the app’s Python module and mount its ASGI callable.

Also covers the `functions` app_type (auto-generated FastAPI routes
wrapping the module’s typed public functions) and `frontend_only`
(no backend to mount — returns `None` from `make_asgi`).

#### make_asgi(app, platform)

Build the ASGI sub-app to mount at `app.route_prefix`.

Return `None` if this strategy contributes no HTTP routing (e.g.
an asgi-mode `frontend_only` app).

### *class* enlace.strategies.BackendStrategy

Bases: [`object`](https://docs.python.org/3/builtins/functions.html#object)

Base class for backend strategies.

Subclasses set `name` and override the methods relevant to their mode.
Concrete subclasses for the built-in modes live below; external plugins
subclass this and register their instance via `register_strategy` or
the `enlace.backend_strategies` entry-point group.

#### make_asgi(app, platform)

Build the ASGI sub-app to mount at `app.route_prefix`.

Return `None` if this strategy contributes no HTTP routing (e.g.
an asgi-mode `frontend_only` app).

* **Return type:**
  [`Optional`](https://docs.python.org/3/library/typing.html#typing.Optional)[[`Callable`](https://docs.python.org/3/library/typing.html#typing.Callable)[[`...`](https://docs.python.org/3/builtins/constants.html#Ellipsis), [`Any`](https://docs.python.org/3/library/typing.html#typing.Any)]]

#### make_lifecycle(app, platform)

Build the supervised lifecycle for this app, or `None`.

Returning `None` means enlace does not manage a process for this
app (e.g. `asgi`, `external`, `static`).

* **Return type:**
  [`Optional`](https://docs.python.org/3/library/typing.html#typing.Optional)[[`Lifecycle`](_autosummary/enlace.strategies.html.md#enlace.strategies.Lifecycle)]

#### validate(app)

Validate mode-specific fields. Raise `ValueError` if invalid.

Called from `AppConfig` Pydantic validators, so raising
`ValueError` will be wrapped in a `ValidationError` automatically.

* **Return type:**
  [`None`](https://docs.python.org/3/builtins/constants.html#None)

### *class* enlace.strategies.ExternalStrategy

Bases: [`BackendStrategy`](_autosummary/enlace.strategies.html.md#enlace.strategies.BackendStrategy)

Route to a pre-existing service at a known URL; no lifecycle.

#### make_asgi(app, platform)

Build the ASGI sub-app to mount at `app.route_prefix`.

Return `None` if this strategy contributes no HTTP routing (e.g.
an asgi-mode `frontend_only` app).

#### validate(app)

Validate mode-specific fields. Raise `ValueError` if invalid.

Called from `AppConfig` Pydantic validators, so raising
`ValueError` will be wrapped in a `ValidationError` automatically.

### *class* enlace.strategies.Lifecycle(\*args, \*\*kwargs)

Bases: [`Protocol`](https://docs.python.org/3/library/typing.html#typing.Protocol)

Protocol for an enlace-supervised backend.

The dev-mode supervisor (`enlace.supervise.supervise_all`) drives any
object satisfying this protocol. `ManagedProcess` in `supervise.py`
is the canonical implementation for subprocess-backed apps; plugins
(e.g. `enlace_docker`) may provide other implementations (e.g. a
container-backed lifecycle that shells out to `docker`).

The supervisor calls (in order, per attempt):
`start()` → `stream_logs()` (concurrently with) `wait_healthy()`
→ `wait_exit()` → `should_restart()` → `backoff_delay()`.

Restart accounting (`record_failure`, `maybe_reset_backoff`) is
handled by the lifecycle so each implementation can choose its own
policy semantics.

### *class* enlace.strategies.ProcessStrategy

Bases: [`BackendStrategy`](_autosummary/enlace.strategies.html.md#enlace.strategies.BackendStrategy)

Spawn the app as a child process, health-check, restart, proxy.

#### make_asgi(app, platform)

Build the ASGI sub-app to mount at `app.route_prefix`.

Return `None` if this strategy contributes no HTTP routing (e.g.
an asgi-mode `frontend_only` app).

#### make_lifecycle(app, platform)

Build the supervised lifecycle for this app, or `None`.

Returning `None` means enlace does not manage a process for this
app (e.g. `asgi`, `external`, `static`).

#### validate(app)

Validate mode-specific fields. Raise `ValueError` if invalid.

Called from `AppConfig` Pydantic validators, so raising
`ValueError` will be wrapped in a `ValidationError` automatically.

### *class* enlace.strategies.StaticStrategy

Bases: [`BackendStrategy`](_autosummary/enlace.strategies.html.md#enlace.strategies.BackendStrategy)

Serve a directory of static files (no Python, no proxy).

#### make_asgi(app, platform)

Build the ASGI sub-app to mount at `app.route_prefix`.

Return `None` if this strategy contributes no HTTP routing (e.g.
an asgi-mode `frontend_only` app).

#### validate(app)

Validate mode-specific fields. Raise `ValueError` if invalid.

Called from `AppConfig` Pydantic validators, so raising
`ValueError` will be wrapped in a `ValidationError` automatically.

### enlace.strategies.collect_strategy_field_maps()

Aggregate `toml_field_map` and `path_keys` across all strategies.

Used by `discover._overlay_toml_fields` to know which TOML keys can
map to which AppConfig fields. The core TOML keys (`route`,
`access`, `display_name`, `frontend_dir`, `mode`, etc.) live in
discover.py’s own map; this only contributes mode-specific keys.

Collisions between strategies on the same TOML key are resolved
last-write-wins (in registration order). In practice the built-ins
don’t collide, and plugins are expected to use distinct keys.

* **Return type:**
  [`tuple`](https://docs.python.org/3/builtins/stdtypes.html#tuple)[[`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`str`](https://docs.python.org/3/builtins/stdtypes.html#str)], [`set`](https://docs.python.org/3/builtins/stdtypes.html#set)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str)]]

### enlace.strategies.get_strategy(name)

Return the strategy registered for `name`.

On cache miss, performs a lazy scan of the `enlace.backend_strategies`
entry-point group so plugins are discovered without an explicit import.
Raises `ValueError` with an actionable message if the mode is unknown
after the scan.

* **Return type:**
  [`BackendStrategy`](_autosummary/enlace.strategies.html.md#enlace.strategies.BackendStrategy)

### enlace.strategies.iter_strategies()

Return all registered strategies (after entry-point scan), sorted by name.

* **Return type:**
  [`list`](https://docs.python.org/3/builtins/stdtypes.html#list)[[`BackendStrategy`](_autosummary/enlace.strategies.html.md#enlace.strategies.BackendStrategy)]

### enlace.strategies.known_modes()

Return a sorted list of registered mode names (after entry-point scan).

* **Return type:**
  [`list`](https://docs.python.org/3/builtins/stdtypes.html#list)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str)]

### enlace.strategies.register_strategy(strategy)

Register a backend strategy under its `name`.

Idempotent on collisions: a later registration replaces an earlier one.

* **Return type:**
  [`None`](https://docs.python.org/3/builtins/constants.html#None)


# _autosummary/enlace.supervise.html.md

# enlace.supervise

Dev-mode process supervisor for enlace.

Spawns, health-checks, restarts (with exponential backoff), and streams logs
for process-mode apps.  Built on `asyncio.create_subprocess_exec` with no
external dependencies.

This is for interactive development (`enlace serve` / `enlace dev`).
Production process management is delegated to systemd.

### Functions

| [`supervise_all`](_autosummary/enlace.supervise.html.md#enlace.supervise.supervise_all)(processes)   | Spawn and supervise all managed processes until shutdown.   |
|-----------------------------------------------------------------------------|-------------------------------------------------------------|

### Classes

| [`ManagedProcess`](_autosummary/enlace.supervise.html.md#enlace.supervise.ManagedProcess)(name, command, cwd[, port, ...])   | A supervised child process with health checking and restart logic.   |
|----------------------------------------------------------------------------------------------------|----------------------------------------------------------------------|

### *class* enlace.supervise.ManagedProcess(name, command, cwd, port=None, socket_path=None, env=dict(), health_check_path='/health', ready_timeout=30.0, restart_policy='on-failure', max_retries=5, restart_delay_ms=100, color='', state='stopped', process=None, \_consecutive_failures=0, \_started_at=None)

Bases: [`object`](https://docs.python.org/3/builtins/functions.html#object)

A supervised child process with health checking and restart logic.

#### backoff_delay()

Compute exponential backoff delay in seconds.

* **Return type:**
  [`float`](https://docs.python.org/3/builtins/functions.html#float)

#### is_alive()

Whether the underlying process is still running.

* **Return type:**
  [`bool`](https://docs.python.org/3/builtins/functions.html#bool)

#### log(msg)

Print a labeled status line. Public — part of the Lifecycle protocol.

* **Return type:**
  [`None`](https://docs.python.org/3/builtins/constants.html#None)

#### maybe_reset_backoff()

Reset backoff if process has been stable for 30 seconds.

* **Return type:**
  [`None`](https://docs.python.org/3/builtins/constants.html#None)

#### should_restart()

Decide whether to restart after exit.

* **Return type:**
  [`bool`](https://docs.python.org/3/builtins/functions.html#bool)

#### *async* start()

Spawn the child process.

* **Return type:**
  [`None`](https://docs.python.org/3/builtins/constants.html#None)

#### *async* stop(timeout=10.0)

Gracefully stop: SIGTERM, wait, SIGKILL if needed.

* **Return type:**
  [`None`](https://docs.python.org/3/builtins/constants.html#None)

#### *async* stream_logs()

Read stdout line-by-line and print with colored name prefix.

* **Return type:**
  [`None`](https://docs.python.org/3/builtins/constants.html#None)

#### *async* wait_exit()

Block until the process exits; return its exit code.

* **Return type:**
  [`Optional`](https://docs.python.org/3/library/typing.html#typing.Optional)[[`int`](https://docs.python.org/3/builtins/functions.html#int)]

#### *async* wait_healthy()

Poll until the process is accepting TCP connections or timeout.

* **Return type:**
  [`bool`](https://docs.python.org/3/builtins/functions.html#bool)

### *async* enlace.supervise.supervise_all(processes)

Spawn and supervise all managed processes until shutdown.

Registers SIGTERM/SIGINT handlers for graceful shutdown.

* **Return type:**
  [`None`](https://docs.python.org/3/builtins/constants.html#None)


# _autosummary/enlace.util.html.md

# enlace.util

Internal helpers for enlace.

### Functions

| [`derive_display_name`](_autosummary/enlace.util.html.md#enlace.util.derive_display_name)(dir_name)   | Convert a directory name to a human-readable display name.          |
|----------------------------------------------------------------------------------|---------------------------------------------------------------------|
| [`derive_route_prefix`](_autosummary/enlace.util.html.md#enlace.util.derive_route_prefix)(dir_name)   | Derive an API route prefix from a directory name.                   |
| [`is_skippable`](_autosummary/enlace.util.html.md#enlace.util.is_skippable)(name)              | Return True if a directory name should be skipped during discovery. |
| [`path_under`](_autosummary/enlace.util.html.md#enlace.util.path_under)(prefix, path)        | Whether *path* is *prefix* or below it, by whole segments.          |
| [`url_path`](_autosummary/enlace.util.html.md#enlace.util.url_path)(path)                  | Percent-encode an app route or name for use in a URL enlace emits.  |

### enlace.util.derive_display_name(dir_name)

Convert a directory name to a human-readable display name.

```pycon
>>> derive_display_name("chord_analyzer")
'Chord Analyzer'
>>> derive_display_name("todo")
'Todo'
```

* **Return type:**
  [`str`](https://docs.python.org/3/builtins/stdtypes.html#str)

### enlace.util.derive_route_prefix(dir_name)

Derive an API route prefix from a directory name.

```pycon
>>> derive_route_prefix("chord_analyzer")
'/api/chord_analyzer'
>>> derive_route_prefix("todo")
'/api/todo'
```

* **Return type:**
  [`str`](https://docs.python.org/3/builtins/stdtypes.html#str)

### enlace.util.is_skippable(name)

Return True if a directory name should be skipped during discovery.

Directories starting with ‘_’ or ‘.’ are skipped.

```pycon
>>> is_skippable("_internal")
True
>>> is_skippable(".git")
True
>>> is_skippable("my_app")
False
```

* **Return type:**
  [`bool`](https://docs.python.org/3/builtins/functions.html#bool)

### enlace.util.path_under(prefix, path)

Whether *path* is *prefix* or below it, by whole segments.

The one rule for “does this mount / rule / manifest cover this request path”,
so a change to it (trailing slashes, encoding) lands everywhere at once.
*prefix* is taken as given: strip a trailing slash first if it may have one.

```pycon
>>> path_under("/a/lab", "/a/lab/x"), path_under("/a/lab", "/a/labels")
(True, False)
>>> path_under("/a/lab", "/a/lab")
True
```

* **Return type:**
  [`bool`](https://docs.python.org/3/builtins/functions.html#bool)

### enlace.util.url_path(path)

Percent-encode an app route or name for use in a URL enlace emits.

App names come from directory names, which may hold a space, `%`, `#`,
`?` or non-ASCII letters. Mounting works on the decoded path either way, but
a `Location`, an `href` or a launcher link must be a valid URL (#75). The
names apps actually use (letters, digits, `_ - . ~`) are returned unchanged.

```pycon
>>> url_path("/chord_analyzer/")
'/chord_analyzer/'
>>> url_path("/my app/")
'/my%20app/'
>>> url_path("/100%/")
'/100%25/'
>>> url_path("/café/")
'/caf%C3%A9/'
```

* **Return type:**
  [`str`](https://docs.python.org/3/builtins/stdtypes.html#str)


# ai-agents.html.md

# For AI agents

`enlace` ships artifacts for coding agents alongside its code. This page lists
them, says where each lives in the repository, and points at the
machine-readable copies of this documentation.

## Skills

Skills are folders holding a `SKILL.md` (the [Agent Skills](https://agentskills.io) format): a description that tells an agent when to use it and a body with the procedure. Install one into your agent with `gh skill` (any host: `--agent claude-code`, `copilot`, `cursor`, `codex`, `gemini`), or use the copy bundled in the wheel.

### `enlace`

Use when working with the enlace multi-app platform — creating apps, configuring platform.toml or app.toml, diagnosing discovery issues, understanding conventions, or serving/deploying apps. Triggers on: enlace CLI commands, apps/ directory structures, platform.toml/app.toml files, multi-app ASGI composition, process supervision, or when the user mentions enlace, app discovery, app mounting, or personal app platform.

```bash
gh skill install i2mint/enlace enlace --agent claude-code
```

Source: [`enlace/data/skills/enlace`](https://github.com/i2mint/enlace/tree/HEAD/enlace/data/skills/enlace) (bundled with the pip package).

### `enlace-dev`

Use when developing or modifying the enlace package itself — adding features, fixing bugs, extending the ASGI composition, adding middleware, process supervision, or working on any module in the enlace/ source directory. Triggers on: editing enlace source files (base.py, discover.py, compose.py, serve.py, supervise.py, proxy.py, strategies.py, degraded.py), implementing spec phases 2-4, or when the user says “add X to enlace” or “implement Y in enlace”.

```bash
gh skill install i2mint/enlace enlace-dev --agent claude-code
```

Source: [`enlace/data/skills/enlace-dev`](https://github.com/i2mint/enlace/tree/HEAD/enlace/data/skills/enlace-dev) (bundled with the pip package).

### `enlace-diagnose`

Diagnose whether an app can be “enlaced” (mounted under the enlace multi-app platform). Identifies hardcoded URLs, CORS issues, SSR requirements, missing entry points, and other compatibility blockers. Produces a report with severity levels and actionable fix suggestions that preserve the app’s ability to run standalone. Use when the user wants to bring an existing app into enlace, asks “can this app be enlaced?”, “why won’t my app work with enlace?”, “diagnose this app”, or when onboarding any new app. Also triggers on: “compatibility check”, “what needs to change”, “analyze this app for enlace”, or when the user points at an app directory and asks about integration.

```bash
gh skill install i2mint/enlace enlace-diagnose --agent claude-code
```

Source: [`enlace/data/skills/enlace-diagnose`](https://github.com/i2mint/enlace/tree/HEAD/enlace/data/skills/enlace-diagnose) (bundled with the pip package).

The bundled skills are also on disk after `pip install enlace`, under the package’s `data/skills/` directory; link them into an agent without network access with `skill link-skills <that directory>`.

## Instruction files

Files agents read before working in this repository.

- [`.claude/CLAUDE.md`](https://github.com/i2mint/enlace/tree/HEAD/.claude/CLAUDE.md): read by Claude Code

## Machine-readable documentation

This site publishes the same documentation in forms that fit an agent’s context window:

- [`llms.txt`](https://i2mint.github.io/enlace/llms.txt): an index of every page with a one-line description ([llms.txt](https://llmstxt.org) format)
- [`enlace.md`](https://i2mint.github.io/enlace/enlace.md): the whole documentation as one Markdown file
- `<page>.html.md`: a rendered Markdown twin of every page, advertised from each page’s `<head>` with `<link rel="alternate" type="text/markdown">`
- [`objects.inv`](https://i2mint.github.io/enlace/objects.inv): the Sphinx inventory: a symbol-to-URL index (`sphobjinv convert plain objects.inv -`)


# about-this-build.html.md

# About this build

This documentation was built on **2026-12-22 18:56 UTC** from commit 1c9e48e on branch main, for **enlace 0.1.96** (from pyproject.toml).

#### NOTE
Nothing suggests a mismatch: the tree was clean at the commit above, and the documented version is the one on PyPI.

## Source

|                     |                                          |
|---------------------|------------------------------------------|
| Commit              | 1c9e48e2d116fe6bc33d5382820948e7ebb00a43 |
| Branch              | main                                     |
| Tags at this commit | none                                     |
| Working tree        | clean                                    |
| Remote              | https://github.com/i2mint/enlace         |

## Continuous integration

|              |                                                                               |
|--------------|-------------------------------------------------------------------------------|
| Repository   | i2mint/enlace                                                                 |
| Run          | 51141797994                                                                   |
| Ref          | refs/heads/main                                                               |
| Event commit | 1c9e48e2d116fe6bc33d5382820948e7ebb00a43 (in the history of the built commit) |

## Tools

|          |         |
|----------|---------|
| epythet  | 0.2.26  |
| Sphinx   | 9.1.1   |
| docutils | 0.22.4  |
| Python   | 3.12.16 |

## Configuration as resolved

|               |                           |
|---------------|---------------------------|
| theme         | auto (Sphinx theme furo)  |
| accent        | #006786                   |
| api_generator | autosummary               |
| ignore        | tests/, scrap/, examples/ |
| agent_outputs | true                      |
| aggregates    | md                        |
| ai_artifacts  | true                      |

## Package on PyPI

Latest release: 0.1.96, the same as the documented version.

## Reproduce

```bash
git clone https://github.com/i2mint/enlace && cd enlace
git checkout 1c9e48e2d116fe6bc33d5382820948e7ebb00a43
pip install "epythet==0.2.26"
epythet quickstart . --ignore tests/ scrap/ examples/
```

The same data, for machines: build_info.json (schema version 1).


