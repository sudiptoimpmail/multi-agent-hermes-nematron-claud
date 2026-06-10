# Multi-Model Coding Agent

A production-style coding pipeline where each model does what it's genuinely
best at — instead of asking one model to generate, review, and approve its own
work.

```
Requirement
  → Hermes        architect  (plan folders + task graph)
  → OpenAI        coder      (generate each file)
  → Nemotron      reviewer   (independent correctness review)
  → Nemotron      auditor    (security + complexity)
  → OpenAI        fixer      (apply all findings)
  → ruff/mypy     tooling    (real deterministic checks)
  → Nemotron      verifier   (are all requirements satisfied?)
  → Nemotron      approver   (final go / no-go)
```

The key ideas that make this better than "generate and done":

1. **Independent review** — Nemotron reviews code it did not write. Asking the
   generator "did you make mistakes?" is nearly useless.
2. **Requirements verifier** — the step most agents skip. Checks every
   requested feature is actually present. Catches the silent "password reset was
   never implemented" class of failures.
3. **Real tooling** — ruff and mypy give deterministic ground truth that no
   model can argue with.
4. **The fixer gets all findings at once** — review + security issues fed back
   to OpenAI in one call.

## Keys you need

| Role | Provider | Get key at |
|------|----------|-----------|
| ARCHITECT | OpenRouter | openrouter.ai |
| CODER / FIXER | OpenAI | platform.openai.com |
| REVIEWER / AUDITOR / VERIFIER / APPROVER | NVIDIA NIM | build.nvidia.com |

NVIDIA NIM is free (starter credits). OpenAI is paid per token. OpenRouter is
pay-per-use. A single run of `MAX_TASKS=3` costs roughly $0.05–0.20 in OpenAI
tokens depending on complexity.

**No OpenAI?** Point CODER/FIXER at any model you have. Every role is
independently configurable in `.env` — it's all OpenAI-compatible HTTP.

## Run it

```bash
cd poc-coding-agent
cp .env.example .env
# Edit .env: paste your nvapi-..., sk-..., sk-or-... keys

# Docker (recommended)
docker compose run --rm agent

# Custom requirement
docker compose run --rm --build agent \
  python agent.py "Build a REST API for a blog with posts and comments."

# Plain Python (no Docker)
pip install -r requirements.txt
python agent.py "Build a Todo app with JWT auth and teams."
```

Generated code lands in `workspace/`. The full run report (plan, issues, tool
results, verification, approval) is in `run_report.json`.

## What to watch for

- **VERIFIER output** — `"missing"` lists requirements the pipeline didn't
  implement. This is the most honest signal of whether the agent succeeded.
- **APPROVER** — reads tooling failures + missing requirements and issues a
  `"approved": true/false` with `"blocking"` reasons.
- **ruff/mypy** — if they fail, the APPROVER will know and typically block
  approval. This is a forcing function for real code quality.

## Knobs in .env

| Variable | Default | Effect |
|----------|---------|--------|
| `MAX_TASKS` | `3` | Cap tasks (cost control — raise once you trust the pipeline) |
| `WORKSPACE` | `/app/workspace` | Where generated files land |

## On OpenClaw

The diagram shows OpenClaw as the top-level coordinator. OpenClaw is a
**framework** (like Hermes Agent), not a model — this script *is* the
coordinator. Once you're comfortable with the pipeline, you can register
`agent.py` as an OpenClaw skill so it inherits OpenClaw's gateway, scheduling,
and channel support (Slack, Discord, etc.) without changing the model logic.

## Adding more services

Add a scanner in `scanners/` and register it:
```python
# To add a richer test step, replace tooling.py's run_checks() with a version
# that also runs integration tests or coverage checks.
```
