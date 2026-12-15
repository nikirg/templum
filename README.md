# Templum

[![PyPI version](https://img.shields.io/pypi/v/templum)](https://pypi.org/project/templum/)
[![PyPI downloads](https://img.shields.io/pypi/dm/templum)](https://pypi.org/project/templum/)

Generator of product cores and the runtime they run on. A product core is entities (stored and served over HTTP) and handlers that react to writes of entities; business logic lives only in handlers. The runtime (`import templum`) owns storage, transactions, the run queue, the HTTP api and access checks, so a project holds only what is specific to the product.

The layout is made for an AI agent writing the code and an engineer supervising it: every feature is one of a few kinds of change confined to known paths, and CI flags any change outside them.

Every generated project ships with a `CLAUDE.md` that encodes all architectural rules so Claude Code works within the project's patterns from the first message.

## Usage

```bash
uvx templum empty my-tool
```

Or install globally and use as a persistent command:

```bash
uv tool install templum
templum empty my-tool
```

| Command | Generates |
|---------|-----------|
| `templum empty <name>` | CLI-only app |
| `templum web <name>` | CLI + runtime + api: a product core |

With options:

```bash
templum empty my-tool --output-dir ~/projects --python 3.12
```

| Flag | Default | Description |
|------|---------|-------------|
| `--output-dir`, `-o` | `.` | Parent directory for the new project |
| `--python`, `-p` | `3.13` | Minimum Python version |

The command runs:
1. `uv init --bare` — initializes the project
2. Copies the scaffold (`app/`, `.gitignore`)
3. Assembles `CLAUDE.md` from Jinja2 templates — command-specific architecture + shared conventions
4. `uv add` — installs base dependencies

## What you get

### `web` project

```
my-service/
├── app/
│   ├── api.py               # framework: the api, its FastAPI options and middleware
│   ├── cli/                 # framework: main.py lists commands, `serve` among them
│   ├── config.py            # framework: settings, setup selection
│   ├── setups/
│   │   └── local.py         # feature: entity services, clients, handlers registered with services
│   ├── routers.py           # feature: every router, listed
│   ├── domains/<entity>/    # feature: entity, schemas, router, access, handlers/
│   └── clients/<client>/    # feature: adapters to the outside
├── tests/                   # feature
├── scripts/check_feature_paths.py   # fails CI on changes outside the feature zone
├── .github/workflows/checks.yml
├── Dockerfile
├── CLAUDE.md                # the kinds of change and their rules
└── pyproject.toml
```

No domains are included — the scaffold defines the shape; you fill it in.

### `empty` project

```
my-tool/
├── app/
│   ├── config.py        # Configuration via pydantic-settings
│   └── cli/
│       ├── main.py      # Entry point — root Typer app, every command listed
│       └── hello.py     # One command per module
├── CLAUDE.md             # Architectural rules for Claude Code
└── pyproject.toml        # Created by uv init, includes [project.scripts]
```

## Running the generated project

### `web`

```bash
cd my-service
uv run my-service serve uvicorn --reload
```

Server at `http://localhost:8000`, docs at `/docs`. `serve` has a command per server, each with its options, defaults from the settings (`UVICORN__PORT`, `UVICORN__WORKERS`, … through `Config.UVICORN`), a flag winning: `serve uvicorn`, `serve gunicorn`, `serve hypercorn` (gunicorn and hypercorn need their extra, `templum[gunicorn]`, `templum[hypercorn]`). Set `APP_AUTH_TOKEN` to require a bearer token.

#### Docker

```bash
docker build -t my-service .
docker run -p 8000:8000 my-service
```

### `empty`

```bash
cd my-tool
uv run my-tool --help
uv run my-tool hello --name Claude
```

## Architecture

### `web`

```
write of an entity → runs of the handlers subscribed to it → their writes → …
```

Products write no services: every entity is read and written through the runtime's `EntityService[Entity]`, and what happens on a write is decided only by its handlers (at most one transactional and one background), registered with the service in the setup:

```python
claims = EntityService(Repository(Claim, database, run_service))
payers = EntityService(Repository(Payer, database, run_service))
claims.register_handlers(
    transactional_handler=CheckClaim(claims),
    background_handler=ProcessClaim(claims, payers, payer_portal),
)
```

Routers are written explicitly in the product and call entity services; the runtime gives them tools (dependency injection, authentication, request/response models, `RunTracker`, error handlers) and a ready-made `/runs` router. A write (from a router, a handler or a schedule) creates a `Run` for every subscribed handler in the same transaction; the runtime executes runs in the background, or inside the write's transaction for transactional handlers. Clients read runs, their progress steps and streamed chunks through the api, and may wait for the runs their write started.

Batteries (`templum.batteries`) are ready-made parts built on the public runtime API: schedules, file storage (local, S3), users with roles and bearer tokens.

### `empty`

```
app/cli/<command>.py → app/cli/main.py → config.py
```

Each command lives in its own module under `app/cli/`. Add one by creating `app/cli/<command>.py` and listing it in `app/cli/main.py`.

The full spec lives in the generated project's `CLAUDE.md`.

## CLAUDE.md structure

The generated `CLAUDE.md` is assembled at scaffold time from composable Markdown fragments:

```
_docs/
├── web.md / empty.md    # Command-specific: architecture, principles, structure, checklists
└── shared/
    ├── code_style.md    # Naming conventions, type hints, async/sync rules, logging rules
    ├── done.md          # Definition of Done
    ├── tooling.md       # Data model guidance, third-party clients, dependency management
    └── testing.md       # Service tests, infrastructure tests
```

Jinja2 templates (`claude_web.md.j2`, `claude_empty.md.j2`) stitch the fragments together in the right order. No content is duplicated — each rule lives in exactly one file.

## License

MIT — see [LICENSE](LICENSE).
