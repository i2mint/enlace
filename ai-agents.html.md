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
