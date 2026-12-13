# Contributing

Thanks for looking at the suite. The sections below give the exact commands for the full quality gate.

## Set up

Requires Python 3.11 or newer.

```bash
python3 -m venv .venv && source .venv/bin/activate
pip install -e ".[dev]"
```

## Run the full gate

Run these three commands before opening a pull request. Each must exit cleanly.

```bash
pytest -q          # unit, integration, CLI, and reporting tests
ruff check         # lint (configured in pyproject.toml)
mypy               # strict type checks on src/ai_eval_suite
```

CI runs the same three commands on Python 3.11 and 3.12 (see `.github/workflows/ci.yml`).

## Reproduce the example reports

```bash
ai-eval run --all --output-dir reports/examples --format both --timestamp 2026-12-06T00:00:00Z
```

Reports must be reproducible. Run the command twice and confirm the output is identical.

## Guidelines

- **Don't change evaluator behaviour in docs-only changes.** If you change a formula or a threshold, add a test that shows the change and update `CHANGELOG.md`.
- **Don't add claims you can't test.** Every statement in the README or docs should be backed by a command a reader can run.
- **Keep the fixtures synthetic.** Don't add real personal, customer, or confidential data to `data/samples/`.
- **Commit messages** use the imperative mood, for example `add kappa weighting test`.

## Reporting issues

Open an issue with the exact command you ran, its output, and your Python version.
