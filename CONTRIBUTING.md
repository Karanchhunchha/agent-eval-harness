# Contributing

Thanks for your interest in AgentEval Harness.

## Setup

No dependencies — Python 3.10+ is all you need:

```bash
git clone https://github.com/Karanchhunchha/agent-eval-harness.git
cd agent-eval-harness
python -m unittest discover -s tests -v
python examples/demo.py
```

## Guidelines

- **Stdlib only.** The zero-dependency, no-API-key property is a feature;
  please don't add runtime dependencies.
- **Deterministic scorers.** New scorers must be pure functions of
  (case, output, latency) so runs are reproducible in CI.
- **Tests required.** Every new scorer or behaviour needs `unittest`
  coverage; keep the suite fast (< a few seconds).
- **Typed + docstrings.** Match the existing style: type hints,
  docstrings on public functions, small focused modules.
- Run the full test suite and the demo before opening a PR, and update
  `CHANGELOG.md` under `[Unreleased]`.

## Adding a scorer

1. Implement `score_<name>(case, output, latency_ms, spec) -> ScoreResult`
   in `agent_eval/scorers.py`.
2. Register it in the `SCORERS` dict (add an alias if useful).
3. Add tests in `tests/test_scorers.py` and a row to the README table.
