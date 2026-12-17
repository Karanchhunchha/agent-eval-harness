"""Tests for report generation and the CLI (run / compare / report)."""

import contextlib
import io
import json
import sys
import tempfile
import unittest
from pathlib import Path

from agent_eval import compare_runs, run_cases, to_html, to_markdown, write_report
from agent_eval.cli import main
from agent_eval.models import EvalCase, ScorerSpec

ROOT = Path(__file__).resolve().parent.parent
EXAMPLES = ROOT / "examples"
sys.path.insert(0, str(EXAMPLES))


def sample_run(agent_text="Paris"):
    case = EvalCase(id="geo-1", input="capital of France?", expected="Paris",
                    tags=("geo",), scorers=(ScorerSpec("contains"),))
    return run_cases([case], agent=lambda p: agent_text,
                     dataset_name="test.jsonl", agent_name="test-agent")


class TestReports(unittest.TestCase):
    def test_markdown_contains_summary_tags_and_cases(self):
        md = to_markdown(sample_run())
        self.assertIn("# AgentEval Report", md)
        self.assertIn("100.0%", md)
        self.assertIn("| geo | 1/1 |", md)
        self.assertIn("geo-1", md)

    def test_markdown_shows_gate_failure_and_violations(self):
        baseline, current = sample_run("Paris"), sample_run("London")
        md = to_markdown(current, compare_runs(current, baseline))
        self.assertIn("GATE FAILED", md)
        self.assertIn("geo-1", md)

    def test_html_is_self_contained_and_escapes_output(self):
        run = sample_run("<script>alert(1)</script> Paris")
        html = to_html(run)
        self.assertTrue(html.startswith("<!DOCTYPE html>"))
        self.assertIn("<style>", html)
        self.assertNotIn("<script>alert(1)</script>", html)

    def test_write_report_formats_and_unknown_suffix(self):
        run = sample_run()
        with tempfile.TemporaryDirectory() as tmp:
            for name in ("r.json", "r.md", "r.html"):
                path = write_report(run, Path(tmp) / name)
                self.assertTrue(path.exists() and path.stat().st_size > 0)
            payload = json.loads((Path(tmp) / "r.json").read_text())
            self.assertEqual(payload["metrics"]["pass_rate"], 1.0)
            with self.assertRaises(ValueError):
                write_report(run, Path(tmp) / "r.txt")


class TestCli(unittest.TestCase):
    def run_cli(self, argv):
        stdout = io.StringIO()
        with contextlib.redirect_stdout(stdout):
            code = main(argv)
        return code, stdout.getvalue()

    def test_run_with_sample_agent_and_baseline_gate_passes(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = str(Path(tmp) / "results.json")
            html = str(Path(tmp) / "report.html")
            code, output = self.run_cli([
                "run", "--dataset", str(EXAMPLES / "dataset.jsonl"),
                "--agent", "sample_agent:answer",
                "--baseline", str(EXAMPLES / "baseline.json"),
                "--min-pass-rate", "0.9",
                "--out", out, "--html", html,
            ])
            self.assertEqual(code, 0, output)
            self.assertIn("13/13 passed", output)
            self.assertTrue(Path(out).exists() and Path(html).exists())

    def test_run_gate_fails_against_impossible_baseline(self):
        # Baseline claims every case passed; a sabotaged agent must trip the gate.
        with tempfile.TemporaryDirectory() as tmp:
            dataset = Path(tmp) / "d.jsonl"
            dataset.write_text(
                '{"id": "x", "input": "capital of France?", "expected": "Paris",'
                ' "scorers": [{"type": "contains"}]}\n'
            )
            baseline = Path(tmp) / "baseline.json"
            write_report(sample_run("Paris"), baseline)
            code, output = self.run_cli([
                "run", "--dataset", str(dataset),
                "--command", f"{sys.executable} -c \"print('London')\"",
                "--baseline", str(baseline),
            ])
            # Different case ids (x vs geo-1) => pass-rate drop still trips gate.
            self.assertEqual(code, 1, output)
            self.assertIn("GATE FAILED", output)

    def test_compare_subcommand_exit_codes(self):
        with tempfile.TemporaryDirectory() as tmp:
            good, bad = Path(tmp) / "good.json", Path(tmp) / "bad.json"
            write_report(sample_run("Paris"), good)
            write_report(sample_run("London"), bad)
            code, output = self.run_cli(
                ["compare", "--current", str(good), "--baseline", str(good)])
            self.assertEqual(code, 0)
            self.assertIn("GATE PASSED", output)
            code, output = self.run_cli(
                ["compare", "--current", str(bad), "--baseline", str(good)])
            self.assertEqual(code, 1)
            self.assertIn("newly_failing", output)

    def test_report_subcommand_writes_files(self):
        with tempfile.TemporaryDirectory() as tmp:
            results, html, md = (Path(tmp) / n for n in ("r.json", "r.html", "r.md"))
            write_report(sample_run(), results)
            code, output = self.run_cli([
                "report", "--input", str(results),
                "--html", str(html), "--md", str(md),
            ])
            self.assertEqual(code, 0, output)
            self.assertIn("AgentEval Report", html.read_text())
            self.assertIn("AgentEval Report", md.read_text())

    def test_missing_dataset_is_usage_error_exit_2(self):
        code, _ = self.run_cli([
            "run", "--dataset", "/nonexistent.jsonl", "--agent", "sample_agent:answer"])
        self.assertEqual(code, 2)

    def test_fail_on_case_failure_flag(self):
        with tempfile.TemporaryDirectory() as tmp:
            dataset = Path(tmp) / "d.jsonl"
            dataset.write_text('{"id": "x", "input": "q", "expected": "Paris",'
                               ' "scorers": [{"type": "contains"}]}\n')
            code, _ = self.run_cli([
                "run", "--dataset", str(dataset),
                "--command", f"{sys.executable} -c \"print('London')\"",
                "--fail-on-case-failure",
            ])
            self.assertEqual(code, 1)


if __name__ == "__main__":
    unittest.main()
