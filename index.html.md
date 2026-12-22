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
