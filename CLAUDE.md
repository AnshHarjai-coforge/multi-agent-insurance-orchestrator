# CLAUDE.md

Guidance for every Claude Code session in this repo. The design lives in `docs/PRD.md` and `docs/adr/`. Read the relevant section before building a phase, and don't redesign. If something in the plan is unclear or wrong, ask.

## Working agreements

- **Git:** the commit author is only the owner's git identity. **No AI attribution anywhere**: no `Co-Authored-By` trailer and no "Generated with Claude Code" text in commits, PRs, code or docs.
- **Never push and never open a PR** without the owner's explicit approval each time.
- **Ask before changing anything not requested.** A question about how something works gets an explanation, not a rewrite.
- **Every phase ends with a walkthrough** of each new file, function and class: what it does and why.
- **No live LLM calls without approval:** they cost money. Tests and CI use the fake LLM (`LLM_MODE=fake`).
- Build only the current phase.

## Coding conventions (KISS: the owner must be able to explain every line)

- **Plain Python over idiomatic Python:**
  - explicit `for` loops with `.append()`, not comprehensions or generator expressions
  - `if key not in d: raise ...` and then `d[key]`, not `d.get()` followed by a `None` check
  - plain lists, not tuples used to signal immutability
  - no clever one-liners
- Every function has a short plain-language docstring (Google style). Comments explain **why** a line exists, never what it does.
- Functions take only what they use, and dependencies are passed in as arguments. Small functions (about 40 lines at most) with one job each.
- Absolute imports only (`from src.x import y`).
- **One way to do each thing:**
  - one orchestrator (LangGraph)
  - one retry mechanism (LangGraph `RetryPolicy`)
  - one config source (`Settings` in `src/config.py`)
  - one wiring place (`src/service/build.py`)
  - one storage file
- **Standard library before frameworks:** `argparse`, `tomllib`, `sqlite3`, `logging`.
- **No interface without two real implementations today.** Only `LLMClient` qualifies.
- **No cleverness:**
  - no metaprogramming, custom decorators or dynamic imports
  - no inheritance except exceptions and Pydantic models
  - no global mutable state
- Framework patterns we can't avoid (Pydantic models, pydantic-settings, LangGraph reducers, `RetryPolicy` and `error_handler`, `Command`, `@traceable`) get a comment saying why they're there.
- **Every tunable parameter is a `Settings` field with a default.**
  - Where a value comes from, from lowest to highest priority (a higher one replaces a lower one):
    1. the default written in the `Settings` class
    2. the project's `.env` file (local only, gitignored)
    3. a real environment variable (how CI sets values, and how you override one run: `LLM_MODE=fake uv run ...`)
  - Secrets have no default.
  - A new field also goes into `.env.example`.
- **Ruff:** `E, F, W, I, B, N, UP, D`, Google docstrings, `D` exempt in `tests/`. Do not enable `C4`, `PERF`, `SIM` or `FURB`. **mypy:** `disallow_untyped_defs` on `src/`.

## Import direction (one way only; enforced by `tests/test_import_rules.py`)

```
scripts/, src/ui/  →  src/service/  →  src/orchestration/  →  src/agents/
  →  src/rules/, src/evidence/, src/llm/  →  src/schemas/, src/config.py
src/observability/ and src/storage/ are used only by src/service/ and src/orchestration/.
```

- Agents never import `langgraph`, `streamlit`, `sqlite3`, `anthropic` or `langsmith`. They see only the `LLMClient` interface.
- `scripts/` are thin: read flags, call `src`, print. No business logic.

## Testing conventions

- Arrange, Act and Assert, separated by blank lines. One behaviour per test. Short tests with descriptive names (`test_scoring_ignores_unverified_violation_facts`).
- Each module is tested on its own. Fixtures come from small explicit helpers in `tests/helpers.py`.
- Markers (`--strict-markers`): `unit`, `integration`, `failure`, `evidence`, `e2e`, `live`. `live` tests call Foundry and are opt-in only.
- Tests never read the real `.env`: pass `_env_file=None` or a temporary file to `Settings`, and use `monkeypatch` for environment variables.

## Commands

- `uv sync`: install everything (Python 3.12, pinned in `.python-version`).
- `uv run python scripts/check.py`: format check, lint, mypy, then `pytest -m "not live"`. This is exactly what CI runs, so it must pass before a phase is done.
- `uv run pytest -m live`: live Foundry tests (ask first).
