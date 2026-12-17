"""Command-line interface: ``agent-eval run|compare|report``.

Exit codes: ``0`` success / gate passed, ``1`` gate failed (or cases
failed when ``--fail-on-case-failure`` is set), ``2`` usage/IO error.
That contract is what makes the tool drop-in for CI.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from .metrics import GateThresholds, compare_runs
from .models import DatasetError, RunResult, load_dataset
from .report import to_markdown, write_report
from .runner import load_callable, run_cases


def _add_gate_args(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--min-pass-rate", type=float, default=None,
                        help="minimum absolute pass rate, e.g. 0.9")
    parser.add_argument("--max-pass-rate-drop", type=float, default=0.0,
                        help="allowed pass-rate drop vs baseline (default 0)")
    parser.add_argument("--max-new-failures", type=int, default=0,
                        help="allowed newly failing cases vs baseline (default 0)")
    parser.add_argument("--max-p95-latency-ms", type=float, default=None)
    parser.add_argument("--max-total-cost-usd", type=float, default=None)


def _thresholds(args: argparse.Namespace) -> GateThresholds:
    return GateThresholds(
        min_pass_rate=args.min_pass_rate,
        max_pass_rate_drop=args.max_pass_rate_drop,
        max_new_failures=args.max_new_failures,
        max_p95_latency_ms=args.max_p95_latency_ms,
        max_total_cost_usd=args.max_total_cost_usd,
    )


def _print_summary(run: RunResult) -> None:
    m = run.metrics
    print(
        f"{m['passed']}/{m['total']} passed "
        f"({m['pass_rate'] * 100:.1f}%) · mean score {m['mean_score']:.3f} · "
        f"p50 {m['latency_ms']['p50']:.1f}ms · p95 {m['latency_ms']['p95']:.1f}ms · "
        f"cost ${m['cost_usd']['total']:.6f}"
    )
    for case in run.cases:
        if not case.passed:
            detail = case.error or "; ".join(
                f"{s.scorer}: {s.detail}" for s in case.scores if not s.passed
            )
            print(f"  FAIL {case.case_id}: {detail}")


def _cmd_run(args: argparse.Namespace) -> int:
    cases = load_dataset(args.dataset)
    if args.agent:
        run = run_cases(
            cases, agent=load_callable(args.agent), timeout_s=args.timeout,
            dataset_name=args.dataset, agent_name=args.agent,
        )
    else:
        run = run_cases(
            cases, command=args.command, timeout_s=args.timeout,
            dataset_name=args.dataset, agent_name=args.command,
        )
    _print_summary(run)

    comparison = None
    if args.baseline:
        comparison = compare_runs(run, RunResult.load(args.baseline), _thresholds(args))
        print(
            f"baseline {comparison.baseline_pass_rate * 100:.1f}% -> "
            f"current {comparison.current_pass_rate * 100:.1f}% "
            f"({comparison.pass_rate_delta * 100:+.1f} pts); "
            f"newly failing: {comparison.newly_failing or 'none'}; "
            f"newly passing: {comparison.newly_passing or 'none'}"
        )
        for violation in comparison.violations:
            print(f"  GATE: {violation}")

    if args.out:
        write_report(run, args.out, comparison)
        print(f"wrote {args.out}")
    if args.html:
        write_report(run, args.html, comparison)
        print(f"wrote {args.html}")
    if args.md:
        write_report(run, args.md, comparison)
        print(f"wrote {args.md}")

    if comparison is not None and not comparison.gate_passed:
        print("GATE FAILED")
        return 1
    if args.fail_on_case_failure and run.metrics["failed"]:
        return 1
    if args.min_pass_rate is not None and comparison is None:
        if run.metrics["pass_rate"] < args.min_pass_rate:
            print(f"GATE FAILED: pass rate below {args.min_pass_rate:.0%}")
            return 1
    return 0


def _cmd_compare(args: argparse.Namespace) -> int:
    current = RunResult.load(args.current)
    baseline = RunResult.load(args.baseline)
    comparison = compare_runs(current, baseline, _thresholds(args))
    print(json.dumps(comparison.to_dict(), indent=2))
    print("GATE PASSED" if comparison.gate_passed else "GATE FAILED")
    return 0 if comparison.gate_passed else 1


def _cmd_report(args: argparse.Namespace) -> int:
    run = RunResult.load(args.input)
    if not run.metrics:
        from .metrics import aggregate

        run.metrics = aggregate(run.cases)
    comparison = None
    if args.baseline:
        comparison = compare_runs(run, RunResult.load(args.baseline), _thresholds(args))
    wrote = False
    for path in (args.html, args.md, args.json_out):
        if path:
            write_report(run, path, comparison)
            print(f"wrote {path}")
            wrote = True
    if not wrote:
        print(to_markdown(run, comparison))
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="agent-eval",
        description="Evaluation & regression gating for AI agents / LLM apps.",
    )
    sub = parser.add_subparsers(dest="subcommand", required=True)

    run = sub.add_parser("run", help="run a dataset against an agent")
    run.add_argument("--dataset", required=True, help="path to JSONL dataset")
    group = run.add_mutually_exclusive_group(required=True)
    group.add_argument("--agent", help="Python callable as module:function")
    group.add_argument("--command", help="command template, e.g. 'python agent.py --input {input}'")
    run.add_argument("--out", help="write JSON results to this path")
    run.add_argument("--html", help="write HTML report to this path")
    run.add_argument("--md", help="write Markdown report to this path")
    run.add_argument("--baseline", help="baseline results JSON to gate against")
    run.add_argument("--timeout", type=float, default=30.0, help="per-case timeout seconds")
    run.add_argument("--fail-on-case-failure", action="store_true",
                     help="exit 1 if any case fails (even without a baseline)")
    _add_gate_args(run)
    run.set_defaults(func=_cmd_run)

    compare = sub.add_parser("compare", help="compare two result files and evaluate the gate")
    compare.add_argument("--current", required=True)
    compare.add_argument("--baseline", required=True)
    _add_gate_args(compare)
    compare.set_defaults(func=_cmd_compare)

    report = sub.add_parser("report", help="render reports from a results JSON")
    report.add_argument("--input", required=True)
    report.add_argument("--html")
    report.add_argument("--md")
    report.add_argument("--json", dest="json_out")
    report.add_argument("--baseline")
    _add_gate_args(report)
    report.set_defaults(func=_cmd_report)
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        return int(args.func(args))
    except (DatasetError, FileNotFoundError, ValueError, ImportError, AttributeError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
