# AgentEval Harness

[![Python 3.10+](https://img.shields.io/badge/python-3.10%2B-blue.svg)](https://www.python.org/downloads/)
[![License: MIT](https://img.shields.io/badge/license-MIT-green.svg)](LICENSE)
[![Dependencies: none](https://img.shields.io/badge/dependencies-none-brightgreen.svg)](pyproject.toml)
[![CI](https://github.com/Karanchhunchha/agent-eval-harness/actions/workflows/ci.yml/badge.svg)](https://github.com/Karanchhunchha/agent-eval-harness/actions/workflows/ci.yml)

**Evaluation & regression gating for AI agents and LLM apps — deterministic,
stdlib-only Python, no API key required.**

You changed a prompt, swapped a model, or tweaked a tool. Did your agent get
better or worse? AgentEval Harness answers that with a versioned dataset,
deterministic scorers, and a CI gate that fails the build when quality
regresses against a committed baseline — the same discipline as unit tests,
applied to agent behaviour.

## Why

- LLM/agent changes are easy to ship and hard to verify by eyeballing a few chats.
- LLM-as-judge evals are useful but non-deterministic, slow, and cost money per run.
- Many agent properties *can* be checked exactly: Did it call the right tools in
  the right order? Is the JSON well-formed? Is the number within tolerance?
  Did it cite a source? Did it stay inside latency/cost budgets?

AgentEval checks those properties on every commit, in milliseconds, for free.

## Features

- **JSONL datasets** — `id`, `input`, `expected`, `tags`, `metadata`, per-case
  `scorers`; validated loading with line-numbered errors and duplicate-ID checks.
- **9 deterministic scorers** — exact, contains, regex, numeric tolerance,
  JSON key/type check, tool-call sequence, citation presence, latency budget,
  cost budget (see table below).
- **Two runner modes** — a Python callable (`module:function`) or any
  subprocess command template (`{input}`/`{id}` placeholders or stdin;
  plain-text or JSON stdout). Agent crashes/timeouts fail the case, not the run.
- **Aggregate metrics** — pass rate, mean score, per-tag and per-scorer
  breakdowns, latency p50/p95/max, total/mean/max cost.
- **Regression gate** — diff vs a baseline JSON: newly failing/passing cases,
  pass-rate delta, latency/cost deltas, configurable thresholds, CI-friendly
  exit codes (`0` pass, `1` gate failed, `2` usage error).
- **Reports** — JSON (machine-readable, doubles as the next baseline),
  Markdown (PR comments), and a self-contained HTML file (inline CSS, no assets).
- **Zero dependencies** — Python ≥ 3.10 standard library only; 49 unit tests.

## Architecture

```mermaid
flowchart LR
    D[dataset.jsonl] --> L[models.load_dataset]
    L --> R[runner.run_cases]
    A[agent callable<br/>or subprocess command] --> R
    R --> S[scorers.run_scorers]
    S --> M[metrics.aggregate]
    M --> P[report: JSON / MD / HTML]
    M --> C[metrics.compare_runs]
    B[baseline.json] --> C
    C --> G{gate passed?}
    G -->|yes| OK[exit 0]
    G -->|no| FAIL[exit 1]
```

| Module | Responsibility |
| --- | --- |
| `agent_eval/models.py` | `EvalCase`, `AgentOutput`, `CaseResult`, `RunResult`, JSONL loading |
| `agent_eval/scorers.py` | Scorer registry and the 9 deterministic scorers |
| `agent_eval/runner.py` | Callable + subprocess execution, latency timing, error capture |
| `agent_eval/metrics.py` | Aggregation, percentiles, baseline comparison, gate thresholds |
| `agent_eval/report.py` | JSON / Markdown / HTML report rendering |
| `agent_eval/cli.py` | `agent-eval run\|compare\|report` (argparse) |

## Quickstart

No install needed to try the bundled example (Python 3.10+):

```bash
git clone https://github.com/Karanchhunchha/agent-eval-harness.git
cd agent-eval-harness
python examples/demo.py
```

Real output:

```text
Ran 13 cases: 13 passed, 0 failed (100.0% pass rate)
Mean score 1.000 | latency p50 0.01ms p95 0.11ms | total cost $0.002000
  tag budget: 1/1
  tag chat: 2/2
  tag citations: 1/1
  tag format: 2/2
  tag geography: 3/3
  tag json: 1/1
  tag math: 4/4
  tag tools: 1/1
Baseline 100.0% -> current 100.0% (+0.0 pts)
Newly failing: none | newly passing: none
GATE PASSED
wrote .../examples/output/results.json
wrote .../examples/output/report.html
wrote .../examples/output/report.md
```

Or use the CLI directly (install with `pip install -e .` for the
`agent-eval` console script, or run as a module):

```bash
# Python callable agent, gated against the committed baseline
PYTHONPATH=. python -m agent_eval run \
  --dataset examples/dataset.jsonl \
  --agent examples.sample_agent:answer \
  --baseline examples/baseline.json \
  --min-pass-rate 0.9 \
  --out results.json --html report.html --md report.md
# 13/13 passed (100.0%) · mean score 1.000 · p50 0.0ms · p95 0.1ms · cost $0.002000
# baseline 100.0% -> current 100.0% (+0.0 pts); newly failing: none; newly passing: none

# Any program as the agent (input substituted, or piped to stdin)
python -m agent_eval run \
  --dataset examples/dataset.jsonl \
  --command "python examples/sample_agent.py --input {input}" \
  --fail-on-case-failure

# Compare two saved runs / re-render reports
python -m agent_eval compare --current results.json --baseline examples/baseline.json
python -m agent_eval report --input results.json --html report.html --md report.md
```

## Dataset format

One JSON object per line (blank lines and `#` comments are skipped):

```jsonl
{"id": "math-add", "input": "What is 12 + 30?", "expected": 42, "tags": ["math"], "scorers": [{"type": "numeric", "tolerance": 0.001}]}
{"id": "capital-france", "input": "What is the capital of France?", "expected": "Paris", "tags": ["geography"], "scorers": [{"type": "contains"}]}
{"id": "tool-flow", "input": "Search the web for X then summarise it", "expected": ["web_search", "summarise"], "tags": ["tools"], "scorers": [{"type": "tool_sequence"}, {"type": "cost_budget", "max_usd": 0.01}]}
```

- `id` (required, unique) and `input` (required; string or object).
- `expected` — string / number / object / list, interpreted by the scorer.
- `tags` — used for per-tag pass rates. `metadata` — free-form, carried through.
- `scorers` — list of `{"type": ..., ...options}`. If omitted, a default is
  inferred from `expected` (number → `numeric`, object → `json_keys`,
  list → `tool_sequence`, otherwise `exact`). A scorer may override
  `expected` in its options, so one case can check several things.

Your agent returns a string, or a dict to expose structure:

```python
{"text": "Summary ...", "tool_calls": [{"name": "web_search"}],
 "citations": ["https://example.com"], "cost_usd": 0.0012}
```

## Scorers

| Scorer | Checks | Key options |
| --- | --- | --- |
| `exact` | Output equals expected | `case_sensitive`, `strip` |
| `contains` | Substring(s) present (list = all, partial credit) | `case_sensitive` |
| `regex` | `re.search` pattern matches | `pattern`, `ignore_case`, `multiline` |
| `numeric` | First number in output within tolerance | `tolerance`, `relative_tolerance` |
| `json_keys` | Output is JSON with required keys; value = type name (`"string"`, `"number"`, …) or exact value | `allow_extra` |
| `tool_sequence` | Tool calls match expected names | `mode`: `exact` \| `subsequence` \| `set` |
| `citation` | ≥ N citations (structured + inline `[1]`/URLs), required sources present | `min_citations`, `required` |
| `latency_budget` | Case latency within budget | `max_ms` |
| `cost_budget` | Case cost within budget | `max_usd` |

A case passes only if **all** its scorers pass; its score is their mean.

## Regression gate in CI

Commit a baseline (`results.json` from a known-good run), then gate every PR:

```yaml
- name: Agent regression gate
  run: |
    pip install -e .
    agent-eval run \
      --dataset evals/dataset.jsonl \
      --agent my_agent:answer \
      --baseline evals/baseline.json \
      --min-pass-rate 0.9 \
      --max-pass-rate-drop 0.0 \
      --max-new-failures 0 \
      --max-p95-latency-ms 3000 \
      --max-total-cost-usd 0.50 \
      --out results.json --md report.md
```

Exit code `1` (with the newly failing case IDs printed) fails the job.
Defaults are strict — no pass-rate drop, no newly failing cases — loosen
with `--max-pass-rate-drop` / `--max-new-failures` if your agent is
inherently stochastic. When a change intentionally improves behaviour,
promote the new `results.json` to `baseline.json` in the same PR.

## Python API

```python
from agent_eval import GateThresholds, RunResult, compare_runs, load_dataset, run_cases, write_report

def my_agent(prompt: str) -> str:
    ...  # call your LLM / agent framework here

cases = load_dataset("examples/dataset.jsonl")
run = run_cases(cases, agent=my_agent)
print(run.metrics["pass_rate"], run.metrics["per_tag"])

comparison = compare_runs(
    run,
    RunResult.load("examples/baseline.json"),
    GateThresholds(min_pass_rate=0.9, max_new_failures=0),
)
assert comparison.gate_passed, comparison.violations
write_report(run, "report.html", comparison)
```

## Development

```bash
python -m unittest discover -s tests -v   # 49 tests, stdlib only
python examples/demo.py                   # end-to-end demo + gate
```

## Roadmap

- [ ] Async / parallel runner for large datasets and slow agents
- [ ] Repeated runs with flakiness detection (pass@k, variance per case)
- [ ] Optional LLM-as-judge scorer behind the same interface (opt-in, key required)
- [ ] Dataset versioning helpers and baseline promotion command
- [ ] OpenTelemetry / LangSmith-style trace export

## Author

**Karan Chhunchha** — AI systems builder (agents, LLMs, RAG, MCP). If it isn't gated, it isn't shipped ·
[GitHub](https://github.com/Karanchhunchha)

## License

[MIT](LICENSE) © 2026 Karan Chhunchha
