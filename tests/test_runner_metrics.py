"""Tests for dataset loading, the runner, metrics and regression gating."""

import json
import sys
import tempfile
import unittest
from pathlib import Path

from agent_eval import (
    GateThresholds,
    RunResult,
    aggregate,
    compare_runs,
    load_dataset,
    percentile,
    run_cases,
)
from agent_eval.models import AgentOutput, CaseResult, DatasetError, EvalCase, ScorerSpec


def make_case(case_id="c1", expected="Paris", tags=("geo",), scorers=None):
    return EvalCase(
        id=case_id, input="capital?", expected=expected, tags=tags,
        scorers=tuple(ScorerSpec(s) if isinstance(s, str) else s for s in (scorers or ["contains"])),
    )


def make_result(case_id, passed, latency=10.0, cost=0.0, tags=("geo",)):
    return CaseResult(
        case_id=case_id, passed=passed, score=1.0 if passed else 0.0,
        output=AgentOutput(text="x", cost_usd=cost), latency_ms=latency, tags=list(tags),
    )


class TestDatasetLoading(unittest.TestCase):
    def write_dataset(self, lines):
        tmp = tempfile.NamedTemporaryFile("w", suffix=".jsonl", delete=False)
        tmp.write("\n".join(lines))
        tmp.close()
        self.addCleanup(Path(tmp.name).unlink, missing_ok=True)
        return tmp.name

    def test_loads_cases_skipping_comments_and_blanks(self):
        path = self.write_dataset([
            "# comment", "",
            '{"id": "a", "input": "hi", "expected": "hello", "tags": ["chat"]}',
            '{"id": "b", "input": {"q": 1}, "metadata": {"src": "test"}}',
        ])
        cases = load_dataset(path)
        self.assertEqual([c.id for c in cases], ["a", "b"])
        self.assertEqual(cases[0].tags, ("chat",))
        self.assertEqual(cases[1].metadata, {"src": "test"})

    def test_duplicate_ids_rejected(self):
        path = self.write_dataset(['{"id": "a", "input": 1}', '{"id": "a", "input": 2}'])
        with self.assertRaisesRegex(DatasetError, "duplicate"):
            load_dataset(path)

    def test_invalid_json_and_missing_fields_rejected_with_line_numbers(self):
        path = self.write_dataset(['{"id": "a", "input": 1}', "not json"])
        with self.assertRaisesRegex(DatasetError, "line 2"):
            load_dataset(path)
        path = self.write_dataset(['{"input": "no id"}'])
        with self.assertRaisesRegex(DatasetError, "missing a non-empty 'id'"):
            load_dataset(path)

    def test_missing_file_and_empty_dataset(self):
        with self.assertRaises(DatasetError):
            load_dataset("/nonexistent/dataset.jsonl")
        with self.assertRaises(DatasetError):
            load_dataset(self.write_dataset(["# only comments"]))


class TestRunner(unittest.TestCase):
    def test_callable_agent_pass_and_fail(self):
        run = run_cases([make_case("a"), make_case("b", expected="Tokyo")],
                        agent=lambda prompt: "Paris")
        self.assertEqual(run.metrics["passed"], 1)
        self.assertEqual(run.metrics["pass_rate"], 0.5)
        self.assertFalse(run.cases[1].passed)

    def test_agent_exception_fails_case_not_run(self):
        def boom(prompt):
            raise RuntimeError("agent exploded")

        run = run_cases([make_case()], agent=boom)
        self.assertFalse(run.cases[0].passed)
        self.assertIn("agent exploded", run.cases[0].error)
        self.assertEqual(run.metrics["errors"], 1)

    def test_dict_output_carries_tools_citations_cost(self):
        case = make_case(scorers=[
            ScorerSpec("tool_sequence", {"expected": ["search"]}),
            ScorerSpec("cost_budget", {"max_usd": 0.01}),
        ])
        run = run_cases([case], agent=lambda p: {
            "text": "ok", "tool_calls": ["search"], "cost_usd": 0.002})
        self.assertTrue(run.cases[0].passed)
        self.assertEqual(run.metrics["cost_usd"]["total"], 0.002)

    def test_command_template_with_placeholder(self):
        cmd = f'{sys.executable} -c "import sys; print(sys.argv[1].upper())" {{input}}'
        case = EvalCase(id="cmd", input="paris", expected="PARIS",
                        scorers=(ScorerSpec("exact"),))
        run = run_cases([case], command=cmd)
        self.assertTrue(run.cases[0].passed, run.cases[0].error)

    def test_command_stdin_and_json_stdout(self):
        script = ("import sys, json; q = sys.stdin.read(); "
                  "print(json.dumps({'text': 'Paris', 'cost_usd': 0.001}))")
        cmd = f'{sys.executable} -c "{script}"'
        run = run_cases([make_case()], command=cmd)
        self.assertTrue(run.cases[0].passed, run.cases[0].error)
        self.assertEqual(run.cases[0].cost_usd, 0.001)

    def test_command_nonzero_exit_is_case_error(self):
        cmd = f'{sys.executable} -c "import sys; sys.stderr.write(\'bad\'); sys.exit(3)"'
        run = run_cases([make_case()], command=cmd)
        self.assertFalse(run.cases[0].passed)
        self.assertIn("exited 3", run.cases[0].error)

    def test_exactly_one_of_agent_or_command(self):
        with self.assertRaises(ValueError):
            run_cases([make_case()])
        with self.assertRaises(ValueError):
            run_cases([make_case()], agent=lambda p: "x", command="echo x")


class TestMetrics(unittest.TestCase):
    def test_percentile_nearest_rank(self):
        values = list(range(1, 101))
        self.assertEqual(percentile(values, 50), 50)
        self.assertEqual(percentile(values, 95), 95)
        self.assertEqual(percentile([], 95), 0.0)
        self.assertEqual(percentile([7], 95), 7)

    def test_aggregate_per_tag_scorer_latency_cost(self):
        cases = [
            make_result("a", True, latency=10, cost=0.01, tags=("geo", "easy")),
            make_result("b", False, latency=30, cost=0.02, tags=("geo",)),
            make_result("c", True, latency=20, cost=0.0, tags=()),
        ]
        metrics = aggregate(cases)
        self.assertEqual(metrics["pass_rate"], round(2 / 3, 6))
        self.assertEqual(metrics["per_tag"]["geo"]["pass_rate"], 0.5)
        self.assertIn("(untagged)", metrics["per_tag"])
        self.assertEqual(metrics["latency_ms"]["p50"], 20)
        self.assertEqual(metrics["latency_ms"]["max"], 30)
        self.assertAlmostEqual(metrics["cost_usd"]["total"], 0.03)


class TestRegressionGate(unittest.TestCase):
    def run_of(self, outcomes):
        cases = [make_result(cid, passed) for cid, passed in outcomes.items()]
        return RunResult(cases=cases, metrics=aggregate(cases))

    def test_identical_runs_pass_gate(self):
        baseline = self.run_of({"a": True, "b": False})
        comparison = compare_runs(self.run_of({"a": True, "b": False}), baseline)
        self.assertTrue(comparison.gate_passed)
        self.assertEqual(comparison.still_failing, ["b"])
        self.assertEqual(comparison.pass_rate_delta, 0.0)

    def test_new_failure_fails_default_gate(self):
        baseline = self.run_of({"a": True, "b": True})
        comparison = compare_runs(self.run_of({"a": True, "b": False}), baseline)
        self.assertFalse(comparison.gate_passed)
        self.assertEqual(comparison.newly_failing, ["b"])
        self.assertTrue(any("newly failing" in v for v in comparison.violations))

    def test_relaxed_thresholds_allow_small_drop(self):
        baseline = self.run_of({f"c{i}": True for i in range(10)})
        current = self.run_of({**{f"c{i}": True for i in range(9)}, "c9": False})
        comparison = compare_runs(
            current, baseline,
            GateThresholds(max_pass_rate_drop=0.15, max_new_failures=1, min_pass_rate=0.85),
        )
        self.assertTrue(comparison.gate_passed, comparison.violations)

    def test_newly_passing_added_and_removed_cases(self):
        baseline = self.run_of({"a": False, "gone": True})
        comparison = compare_runs(self.run_of({"a": True, "new": True}), baseline,
                                  GateThresholds(max_pass_rate_drop=1.0, max_new_failures=5))
        self.assertEqual(comparison.newly_passing, ["a"])
        self.assertEqual(comparison.added_cases, ["new"])
        self.assertEqual(comparison.removed_cases, ["gone"])

    def test_latency_and_cost_ceilings(self):
        baseline = self.run_of({"a": True})
        slow = RunResult(cases=[make_result("a", True, latency=900, cost=5.0)])
        slow.metrics = aggregate(slow.cases)
        comparison = compare_runs(
            slow, baseline,
            GateThresholds(max_p95_latency_ms=500, max_total_cost_usd=1.0),
        )
        self.assertFalse(comparison.gate_passed)
        self.assertEqual(len(comparison.violations), 2)

    def test_run_result_json_round_trip(self):
        run = run_cases([make_case()], agent=lambda p: "Paris")
        restored = RunResult.from_dict(json.loads(json.dumps(run.to_dict())))
        self.assertEqual(restored.cases[0].case_id, "c1")
        self.assertTrue(restored.cases[0].passed)
        self.assertEqual(restored.cases[0].scores[0].scorer, "contains")


if __name__ == "__main__":
    unittest.main()
