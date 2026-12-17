"""End-to-end demo: run the sample dataset, write reports, gate vs baseline.

    python examples/demo.py

Writes examples/output/results.json, report.html and report.md, then
compares against examples/baseline.json (if present) and prints the
regression-gate verdict. Exit code 0 means the gate passed.
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from agent_eval import GateThresholds, RunResult, compare_runs, load_dataset, run_cases, write_report  # noqa: E402
from sample_agent import answer  # noqa: E402

HERE = Path(__file__).resolve().parent


def main() -> int:
    cases = load_dataset(HERE / "dataset.jsonl")
    run = run_cases(cases, agent=answer, dataset_name="examples/dataset.jsonl",
                    agent_name="examples.sample_agent:answer")
    m = run.metrics
    print(f"Ran {m['total']} cases: {m['passed']} passed, {m['failed']} failed "
          f"({m['pass_rate'] * 100:.1f}% pass rate)")
    print(f"Mean score {m['mean_score']:.3f} | latency p50 {m['latency_ms']['p50']:.2f}ms "
          f"p95 {m['latency_ms']['p95']:.2f}ms | total cost ${m['cost_usd']['total']:.6f}")
    for tag, bucket in m["per_tag"].items():
        print(f"  tag {tag}: {bucket['passed']}/{bucket['total']}")
    for case in run.cases:
        if not case.passed:
            print(f"  FAIL {case.case_id}: "
                  + "; ".join(s.detail for s in case.scores if not s.passed))

    comparison = None
    baseline_path = HERE / "baseline.json"
    if baseline_path.exists():
        comparison = compare_runs(
            run, RunResult.load(baseline_path),
            GateThresholds(min_pass_rate=0.9, max_pass_rate_drop=0.0, max_new_failures=0),
        )
        print(f"Baseline {comparison.baseline_pass_rate * 100:.1f}% -> "
              f"current {comparison.current_pass_rate * 100:.1f}% "
              f"({comparison.pass_rate_delta * 100:+.1f} pts)")
        print(f"Newly failing: {comparison.newly_failing or 'none'} | "
              f"newly passing: {comparison.newly_passing or 'none'}")
        print("GATE PASSED" if comparison.gate_passed else "GATE FAILED")
        for violation in comparison.violations:
            print(f"  GATE: {violation}")

    out_dir = HERE / "output"
    for name in ("results.json", "report.html", "report.md"):
        print(f"wrote {write_report(run, out_dir / name, comparison)}")
    return 0 if (comparison is None or comparison.gate_passed) else 1


if __name__ == "__main__":
    raise SystemExit(main())
