# multi-agent-insurance-orchestrator

An evidence-based, multi-agent underwriting pipeline for personal auto insurance.

- **The pipeline:** four agents (intake, enrichment, risk scoring and recommendation) combine deterministic Python with Claude, orchestrated by LangGraph.
- **The evidence rule:** every fact, finding, risk factor and recommendation traces back to a verified source field.

All rules, thresholds and data are illustrative and synthetic.

## Setup

You need [uv](https://docs.astral.sh/uv/). It installs Python 3.12 (pinned in `.python-version`) if needed.

```bash
uv sync
```

Settings and their defaults live in `src/config.py`. To change any of them, copy `.env.example` to `.env` and uncomment the lines you need. `.env` is gitignored.

## Running the checks

```bash
uv run python scripts/check.py
```

This runs, in order, and stops at the first failure:

1. the ruff format check
2. ruff lint
3. mypy
4. `pytest -m "not live"`

These are the same steps CI runs (`.github/workflows/ci.yml`).

## Checking the data

```bash
uv run python scripts/validate_data.py
```

This checks the synthetic dataset in `data/synthetic/` (applications, the four sources, the scenario catalogue and the deliberately broken files) and the policy file `data/policy/underwriting_policy.toml`. It prints every problem it finds and exits with 1 if there are any. Use `--data-dir` and `--policy` to check other files.

## Design docs

- [PRD and implementation plan](docs/PRD.md)
- [ADR-0001: State and memory design](docs/adr/0001-state-and-memory.md)
- [ADR-0002: Orchestration and integration](docs/adr/0002-orchestration-and-integration.md)
- [ADR-0003: Deterministic code vs the LLM](docs/adr/0003-deterministic-vs-llm.md)
- [ADR-0004: Observability and cost measurement](docs/adr/0004-observability.md)
- [ADR-0005: Model selection and fallback](docs/adr/0005-model-selection-and-fallback.md)
