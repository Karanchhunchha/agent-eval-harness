# Changelog

All notable changes to this project are documented here.
Format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/);
versions follow [Semantic Versioning](https://semver.org/).

## [Unreleased]

## [0.1.0] - 2026-12-17

### Added
- JSONL dataset loading with validation (duplicate IDs, line-numbered errors).
- Nine deterministic scorers: `exact`, `contains`, `regex`, `numeric`
  (absolute/relative tolerance), `json_keys`, `tool_sequence`
  (exact/subsequence/set), `citation`, `latency_budget`, `cost_budget`.
- Runner for Python callables and subprocess command templates
  (`{input}`/`{id}` placeholders or stdin; JSON or plain-text stdout).
- Aggregate metrics: pass rate, per-tag and per-scorer breakdowns,
  latency p50/p95, total/mean cost.
- Baseline regression comparison with a CI gate (pass-rate drop,
  newly failing cases, latency/cost ceilings) and exit-code contract.
- JSON, Markdown and self-contained HTML reports.
- CLI: `agent-eval run|compare|report` (also `python -m agent_eval`).
- Sample dataset, deterministic sample agent, baseline and demo script.
- 49 unit tests (stdlib `unittest`, no dependencies).
