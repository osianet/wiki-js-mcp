# Contributing

Contributions are welcome. Please open an issue before starting work on anything significant so we can align on approach.

## Setup

```bash
git clone https://github.com/osianet/wiki-js-mcp.git
cd wiki-js-mcp
uv sync --extra dev
cp .env.example .env   # fill in your Wiki.js URL and API key
```

## Before opening a PR

Run the full check suite locally — CI will enforce the same checks:

```bash
uv run ruff check wiki_mcp.py
uv run ruff format wiki_mcp.py
uv run pyright wiki_mcp.py
uv run pytest
```

All four must pass (pyright failures are informational in CI but should still be fixed where practical).

## Conventions

- **Dependency versions:** always pin with `==` in `pyproject.toml`. Dependabot handles upgrades.
- **Error contract:** all tools must return `{"success": bool, "error": str | null, ...}` — never raise from a tool handler.
- **No new dependencies** without a good reason — `httpx` and `mcp[cli]` cover the core needs.
- **Commit style:** conventional commits (`feat:`, `fix:`, `chore:`, `docs:`).
- **One logical change per PR** — keep diffs reviewable.

## Reporting bugs

Please open a GitHub issue with:
1. Your Wiki.js version
2. The tool call that failed
3. The full error message returned in the `error` field
