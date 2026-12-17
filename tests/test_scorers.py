"""Tests for every scorer in agent_eval.scorers."""

import unittest

from agent_eval.models import AgentOutput, EvalCase, ScorerSpec
from agent_eval.scorers import get_scorer, run_scorers


def score(scorer_type, output, expected=None, latency_ms=1.0, **options):
    case = EvalCase(id="t", input="in", expected=expected)
    spec = ScorerSpec(scorer_type, options)
    return get_scorer(scorer_type)(case, AgentOutput.normalise(output), latency_ms, spec)


class TestExactContainsRegex(unittest.TestCase):
    def test_exact_case_insensitive_and_stripped(self):
        self.assertTrue(score("exact", "  Paris ", expected="paris").passed)

    def test_exact_case_sensitive_fails(self):
        self.assertFalse(score("exact", "Paris", expected="paris", case_sensitive=True).passed)

    def test_contains_single_and_list_partial_score(self):
        self.assertTrue(score("contains", "New Delhi is big", expected="delhi").passed)
        result = score("contains", "New York", expected=["New", "Delhi"])
        self.assertFalse(result.passed)
        self.assertAlmostEqual(result.score, 0.5)
        self.assertIn("Delhi", result.detail)

    def test_regex_match_and_invalid_pattern(self):
        self.assertTrue(score("regex", "date 2026-12-17", pattern=r"\d{4}-\d{2}-\d{2}").passed)
        bad = score("regex", "anything", pattern="[unclosed")
        self.assertFalse(bad.passed)
        self.assertIn("invalid regex", bad.detail)


class TestNumeric(unittest.TestCase):
    def test_extracts_number_from_sentence(self):
        self.assertTrue(score("numeric", "The answer is 42.", expected=42).passed)

    def test_absolute_tolerance(self):
        self.assertTrue(score("numeric", "3.14", expected=3.14159, tolerance=0.01).passed)
        self.assertFalse(score("numeric", "3.14", expected=3.14159, tolerance=0.0001).passed)

    def test_relative_tolerance_and_missing_number(self):
        self.assertTrue(score("numeric", "101", expected=100, relative_tolerance=0.02).passed)
        result = score("numeric", "no digits here", expected=100)
        self.assertFalse(result.passed)
        self.assertIn("no number", result.detail)


class TestJsonKeys(unittest.TestCase):
    def test_types_and_values(self):
        out = '{"name": "Karan", "age": 21}'
        self.assertTrue(score("json_keys", out, expected={"name": "string", "age": "number"}).passed)
        self.assertTrue(score("json_keys", out, expected={"name": "Karan"}).passed)

    def test_missing_and_wrong_type_reported(self):
        result = score("json_keys", '{"age": "21"}', expected={"name": "string", "age": "number"})
        self.assertFalse(result.passed)
        self.assertIn("missing key 'name'", result.detail)
        self.assertIn("expected number", result.detail)
        self.assertEqual(result.score, 0.0)

    def test_code_fence_tolerated_and_extra_keys_option(self):
        out = '```json\n{"a": 1, "b": 2}\n```'
        self.assertTrue(score("json_keys", out, expected={"a": 1}).passed)
        self.assertFalse(score("json_keys", out, expected={"a": 1}, allow_extra=False).passed)

    def test_non_json_fails(self):
        self.assertFalse(score("json_keys", "hello", expected={"a": 1}).passed)


class TestToolSequence(unittest.TestCase):
    OUTPUT = {"text": "done", "tool_calls": [{"name": "web_search"}, {"name": "summarise"}]}

    def test_exact_order(self):
        self.assertTrue(score("tool_sequence", self.OUTPUT, expected=["web_search", "summarise"]).passed)
        self.assertFalse(score("tool_sequence", self.OUTPUT, expected=["summarise", "web_search"]).passed)

    def test_subsequence_and_set_modes(self):
        self.assertTrue(score("tool_sequence", self.OUTPUT, expected=["summarise"], mode="subsequence").passed)
        self.assertTrue(
            score("tool_sequence", self.OUTPUT, expected=["summarise", "web_search"], mode="set").passed
        )

    def test_unknown_mode_fails_cleanly(self):
        result = score("tool_sequence", self.OUTPUT, expected=["web_search"], mode="fuzzy")
        self.assertFalse(result.passed)
        self.assertIn("unknown mode", result.detail)


class TestCitationAndBudgets(unittest.TestCase):
    def test_citation_inline_and_structured(self):
        self.assertTrue(score("citation", "Fact [1].", min_citations=1).passed)
        out = {"text": "Fact.", "citations": ["https://example.com/a"]}
        self.assertTrue(score("citation", out, min_citations=1, required=["example.com"]).passed)

    def test_citation_missing_required_source(self):
        result = score("citation", "Fact [1].", min_citations=1, required=["docs.python.org"])
        self.assertFalse(result.passed)
        self.assertIn("docs.python.org", result.detail)

    def test_latency_and_cost_budgets(self):
        self.assertTrue(score("latency_budget", "x", latency_ms=120, max_ms=200).passed)
        self.assertFalse(score("latency_budget", "x", latency_ms=300, max_ms=200).passed)
        out = {"text": "x", "cost_usd": 0.005}
        self.assertTrue(score("cost_budget", out, max_usd=0.01).passed)
        self.assertFalse(score("cost_budget", out, max_usd=0.001).passed)


class TestRegistry(unittest.TestCase):
    def test_aliases_and_unknown_scorer(self):
        self.assertIs(get_scorer("numeric_tolerance"), get_scorer("numeric"))
        with self.assertRaises(KeyError):
            get_scorer("llm_judge")

    def test_run_scorers_unknown_type_is_failed_result_not_crash(self):
        case = EvalCase(id="t", input="in", expected="x", scorers=(ScorerSpec("nope"),))
        results = run_scorers(case, AgentOutput(text="x"), 1.0)
        self.assertEqual(len(results), 1)
        self.assertFalse(results[0].passed)

    def test_default_scorer_inferred_from_expected_type(self):
        self.assertEqual(EvalCase(id="a", input="", expected=3).effective_scorers()[0].type, "numeric")
        self.assertEqual(EvalCase(id="b", input="", expected={}).effective_scorers()[0].type, "json_keys")
        self.assertEqual(EvalCase(id="c", input="", expected=[]).effective_scorers()[0].type, "tool_sequence")
        self.assertEqual(EvalCase(id="d", input="", expected="x").effective_scorers()[0].type, "exact")


if __name__ == "__main__":
    unittest.main()
