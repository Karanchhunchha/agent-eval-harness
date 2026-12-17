# AgentEval Report

- Dataset: `examples/dataset.jsonl`
- Agent: `examples.sample_agent:answer`

| Metric | Value |
| --- | --- |
| Cases | 13/13 passed |
| Pass rate | 100.0% |
| Mean score | 1.000 |
| Errors | 0 |
| Latency p50 / p95 | 0.0ms / 0.1ms |
| Total cost | $0.002000 |

## Per-tag pass rate

| Tag | Passed | Pass rate |
| --- | --- | --- |
| budget | 1/1 | 100.0% |
| chat | 2/2 | 100.0% |
| citations | 1/1 | 100.0% |
| format | 2/2 | 100.0% |
| geography | 3/3 | 100.0% |
| json | 1/1 | 100.0% |
| math | 4/4 | 100.0% |
| tools | 1/1 | 100.0% |

## Per-scorer pass rate

| Scorer | Passed | Pass rate | Mean score |
| --- | --- | --- | --- |
| citation | 1/1 | 100.0% | 1.000 |
| contains | 5/5 | 100.0% | 1.000 |
| cost_budget | 2/2 | 100.0% | 1.000 |
| exact | 1/1 | 100.0% | 1.000 |
| json_keys | 1/1 | 100.0% | 1.000 |
| latency_budget | 1/1 | 100.0% | 1.000 |
| numeric | 4/4 | 100.0% | 1.000 |
| regex | 2/2 | 100.0% | 1.000 |
| tool_sequence | 1/1 | 100.0% | 1.000 |

## Regression vs baseline

**✅ GATE PASSED** — pass rate 100.0% → 100.0% (+0.0 pts)

- Newly failing: none
- Newly passing: none
- Still failing: none

## Cases

| Case | Result | Score | Latency | Detail |
| --- | --- | --- | --- | --- |
| math-add | ✅ pass | 1.00 | 0.1ms | all scorers passed |
| math-multiply | ✅ pass | 1.00 | 0.0ms | all scorers passed |
| math-divide | ✅ pass | 1.00 | 0.0ms | all scorers passed |
| pi-approx | ✅ pass | 1.00 | 0.0ms | all scorers passed |
| capital-france | ✅ pass | 1.00 | 0.0ms | all scorers passed |
| capital-india | ✅ pass | 1.00 | 0.0ms | all scorers passed |
| capital-japan | ✅ pass | 1.00 | 0.0ms | all scorers passed |
| greeting | ✅ pass | 1.00 | 0.1ms | all scorers passed |
| python-language | ✅ pass | 1.00 | 0.0ms | all scorers passed |
| iso-date | ✅ pass | 1.00 | 0.0ms | all scorers passed |
| profile-json | ✅ pass | 1.00 | 0.0ms | all scorers passed |
| tool-search-summarise | ✅ pass | 1.00 | 0.0ms | all scorers passed |
| cited-answer | ✅ pass | 1.00 | 0.0ms | all scorers passed |
