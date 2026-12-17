"""Aggregate metrics and baseline regression comparison."""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Any, Iterable

from .models import CaseResult, RunResult


def percentile(values: Iterable[float], pct: float) -> float:
    """Nearest-rank percentile (deterministic; empty input -> 0.0)."""
    ordered = sorted(values)
    if not ordered:
        return 0.0
    if len(ordered) == 1:
        return float(ordered[0])
    rank = math.ceil(pct / 100.0 * len(ordered))
    index = max(0, min(len(ordered) - 1, rank - 1))
    return float(ordered[index])


def _bucket(results: list[CaseResult]) -> dict[str, Any]:
    total = len(results)
    passed = sum(1 for r in results if r.passed)
    return {
        "total": total,
        "passed": passed,
        "failed": total - passed,
        "pass_rate": round(passed / total, 6) if total else 0.0,
    }


def aggregate(cases: list[CaseResult]) -> dict[str, Any]:
    """Compute run-level metrics: pass rate, per-tag/per-scorer, latency, cost."""
    latencies = [c.latency_ms for c in cases]
    costs = [c.cost_usd for c in cases]
    overall = _bucket(cases)

    per_tag: dict[str, list[CaseResult]] = {}
    for case in cases:
        for tag in case.tags or ["(untagged)"]:
            per_tag.setdefault(tag, []).append(case)

    scorer_totals: dict[str, dict[str, Any]] = {}
    for case in cases:
        for score in case.scores:
            bucket = scorer_totals.setdefault(
                score.scorer, {"total": 0, "passed": 0, "score_sum": 0.0}
            )
            bucket["total"] += 1
            bucket["passed"] += 1 if score.passed else 0
            bucket["score_sum"] += score.score
    per_scorer = {
        name: {
            "total": b["total"],
            "passed": b["passed"],
            "pass_rate": round(b["passed"] / b["total"], 6) if b["total"] else 0.0,
            "mean_score": round(b["score_sum"] / b["total"], 6) if b["total"] else 0.0,
        }
        for name, b in sorted(scorer_totals.items())
    }

    return {
        **overall,
        "mean_score": round(sum(c.score for c in cases) / len(cases), 6) if cases else 0.0,
        "errors": sum(1 for c in cases if c.error),
        "per_tag": {tag: _bucket(rs) for tag, rs in sorted(per_tag.items())},
        "per_scorer": per_scorer,
        "latency_ms": {
            "mean": round(sum(latencies) / len(latencies), 3) if latencies else 0.0,
            "p50": round(percentile(latencies, 50), 3),
            "p95": round(percentile(latencies, 95), 3),
            "max": round(max(latencies), 3) if latencies else 0.0,
        },
        "cost_usd": {
            "total": round(sum(costs), 6),
            "mean": round(sum(costs) / len(costs), 6) if costs else 0.0,
            "max": round(max(costs), 6) if costs else 0.0,
        },
    }


@dataclass
class GateThresholds:
    """Regression-gate limits. ``None`` disables that check."""

    min_pass_rate: float | None = None
    max_pass_rate_drop: float | None = 0.0
    max_new_failures: int | None = 0
    max_p95_latency_ms: float | None = None
    max_total_cost_usd: float | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "min_pass_rate": self.min_pass_rate,
            "max_pass_rate_drop": self.max_pass_rate_drop,
            "max_new_failures": self.max_new_failures,
            "max_p95_latency_ms": self.max_p95_latency_ms,
            "max_total_cost_usd": self.max_total_cost_usd,
        }


@dataclass
class ComparisonResult:
    """Diff of a current run against a baseline run, plus the gate verdict."""

    baseline_pass_rate: float
    current_pass_rate: float
    pass_rate_delta: float
    newly_failing: list[str] = field(default_factory=list)
    newly_passing: list[str] = field(default_factory=list)
    still_failing: list[str] = field(default_factory=list)
    added_cases: list[str] = field(default_factory=list)
    removed_cases: list[str] = field(default_factory=list)
    latency_p95_delta_ms: float = 0.0
    cost_delta_usd: float = 0.0
    gate_passed: bool = True
    violations: list[str] = field(default_factory=list)
    thresholds: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "baseline_pass_rate": self.baseline_pass_rate,
            "current_pass_rate": self.current_pass_rate,
            "pass_rate_delta": self.pass_rate_delta,
            "newly_failing": self.newly_failing,
            "newly_passing": self.newly_passing,
            "still_failing": self.still_failing,
            "added_cases": self.added_cases,
            "removed_cases": self.removed_cases,
            "latency_p95_delta_ms": self.latency_p95_delta_ms,
            "cost_delta_usd": self.cost_delta_usd,
            "gate_passed": self.gate_passed,
            "violations": self.violations,
            "thresholds": self.thresholds,
        }


def _pass_rate(run: RunResult) -> float:
    if run.metrics.get("pass_rate") is not None and run.cases:
        # Recompute from cases so hand-edited metrics cannot fake a pass.
        pass
    return sum(1 for c in run.cases if c.passed) / len(run.cases) if run.cases else 0.0


def compare_runs(
    current: RunResult,
    baseline: RunResult,
    thresholds: GateThresholds | None = None,
) -> ComparisonResult:
    """Compare ``current`` against ``baseline`` and evaluate the gate.

    Default gate: pass rate must not drop at all and no previously
    passing case may newly fail. Loosen via ``thresholds``.
    """
    thresholds = thresholds or GateThresholds()
    base_by_id = {c.case_id: c for c in baseline.cases}
    cur_by_id = {c.case_id: c for c in current.cases}
    shared = sorted(set(base_by_id) & set(cur_by_id))

    newly_failing = [i for i in shared if base_by_id[i].passed and not cur_by_id[i].passed]
    newly_passing = [i for i in shared if not base_by_id[i].passed and cur_by_id[i].passed]
    still_failing = [i for i in shared if not base_by_id[i].passed and not cur_by_id[i].passed]

    base_rate, cur_rate = _pass_rate(baseline), _pass_rate(current)
    delta = cur_rate - base_rate
    cur_metrics = current.metrics or aggregate(current.cases)
    base_metrics = baseline.metrics or aggregate(baseline.cases)
    p95_delta = cur_metrics["latency_ms"]["p95"] - base_metrics["latency_ms"]["p95"]
    cost_delta = cur_metrics["cost_usd"]["total"] - base_metrics["cost_usd"]["total"]

    violations: list[str] = []
    if thresholds.min_pass_rate is not None and cur_rate < thresholds.min_pass_rate:
        violations.append(
            f"pass rate {cur_rate:.2%} is below minimum {thresholds.min_pass_rate:.2%}"
        )
    if thresholds.max_pass_rate_drop is not None and delta < -thresholds.max_pass_rate_drop:
        violations.append(
            f"pass rate dropped {abs(delta):.2%} (allowed {thresholds.max_pass_rate_drop:.2%})"
        )
    if thresholds.max_new_failures is not None and len(newly_failing) > thresholds.max_new_failures:
        violations.append(
            f"{len(newly_failing)} newly failing case(s) {newly_failing} "
            f"(allowed {thresholds.max_new_failures})"
        )
    if (
        thresholds.max_p95_latency_ms is not None
        and cur_metrics["latency_ms"]["p95"] > thresholds.max_p95_latency_ms
    ):
        violations.append(
            f"p95 latency {cur_metrics['latency_ms']['p95']:.1f}ms exceeds "
            f"{thresholds.max_p95_latency_ms:g}ms"
        )
    if (
        thresholds.max_total_cost_usd is not None
        and cur_metrics["cost_usd"]["total"] > thresholds.max_total_cost_usd
    ):
        violations.append(
            f"total cost ${cur_metrics['cost_usd']['total']:.6f} exceeds "
            f"${thresholds.max_total_cost_usd:g}"
        )

    return ComparisonResult(
        baseline_pass_rate=round(base_rate, 6),
        current_pass_rate=round(cur_rate, 6),
        pass_rate_delta=round(delta, 6),
        newly_failing=newly_failing,
        newly_passing=newly_passing,
        still_failing=still_failing,
        added_cases=sorted(set(cur_by_id) - set(base_by_id)),
        removed_cases=sorted(set(base_by_id) - set(cur_by_id)),
        latency_p95_delta_ms=round(p95_delta, 3),
        cost_delta_usd=round(cost_delta, 6),
        gate_passed=not violations,
        violations=violations,
        thresholds=thresholds.to_dict(),
    )
