"""Deterministic scorers for agent outputs.

Every scorer is a pure function ``(case, output, latency_ms, spec) ->
ScoreResult`` registered in :data:`SCORERS`. No network, no LLM judge:
the same input always produces the same verdict, which is what makes
the harness usable as a CI regression gate.

Scorer options come from the dataset, e.g.
``{"type": "numeric", "tolerance": 0.01}``. An explicit ``expected``
option overrides the case-level ``expected`` for that scorer, so one
case can check several things at once.
"""

from __future__ import annotations

import json
import re
from typing import Any, Callable

from .models import AgentOutput, EvalCase, ScoreResult, ScorerSpec

ScorerFn = Callable[[EvalCase, AgentOutput, float, ScorerSpec], ScoreResult]


def _expected(case: EvalCase, spec: ScorerSpec) -> Any:
    return spec.options.get("expected", case.expected)


def _result(name: str, passed: bool, detail: str, score: float | None = None) -> ScoreResult:
    return ScoreResult(
        scorer=name,
        passed=passed,
        score=(1.0 if passed else 0.0) if score is None else max(0.0, min(1.0, score)),
        detail=detail,
    )


def _normalise_text(value: Any, *, case_sensitive: bool, strip: bool) -> str:
    text = value if isinstance(value, str) else json.dumps(value, sort_keys=True)
    if strip:
        text = text.strip()
    return text if case_sensitive else text.casefold()


def score_exact(case: EvalCase, output: AgentOutput, latency_ms: float, spec: ScorerSpec) -> ScoreResult:
    """Output text equals expected (case-insensitive + stripped by default)."""
    case_sensitive = bool(spec.options.get("case_sensitive", False))
    strip = bool(spec.options.get("strip", True))
    got = _normalise_text(output.text, case_sensitive=case_sensitive, strip=strip)
    want = _normalise_text(_expected(case, spec), case_sensitive=case_sensitive, strip=strip)
    return _result("exact", got == want, f"expected {want!r}, got {got!r}")


def score_contains(case: EvalCase, output: AgentOutput, latency_ms: float, spec: ScorerSpec) -> ScoreResult:
    """Output contains expected substring(s). ``expected`` may be a list (all must appear)."""
    case_sensitive = bool(spec.options.get("case_sensitive", False))
    expected = _expected(case, spec)
    needles = expected if isinstance(expected, list) else [expected]
    haystack = output.text if case_sensitive else output.text.casefold()
    found = []
    for needle in needles:
        text = str(needle) if case_sensitive else str(needle).casefold()
        found.append(text in haystack)
    score = sum(found) / len(found) if found else 0.0
    missing = [str(n) for n, ok in zip(needles, found) if not ok]
    detail = "all substrings present" if not missing else f"missing: {missing}"
    return _result("contains", all(found) and bool(found), detail, score=score)


def score_regex(case: EvalCase, output: AgentOutput, latency_ms: float, spec: ScorerSpec) -> ScoreResult:
    """Output matches a regular expression (``re.search`` semantics)."""
    pattern = str(spec.options.get("pattern", _expected(case, spec) or ""))
    flags = re.IGNORECASE if spec.options.get("ignore_case") else 0
    if spec.options.get("multiline"):
        flags |= re.MULTILINE
    try:
        match = re.search(pattern, output.text, flags)
    except re.error as exc:
        return _result("regex", False, f"invalid regex {pattern!r}: {exc}")
    return _result("regex", match is not None, f"pattern {pattern!r} {'matched' if match else 'did not match'}")


_NUMBER_RE = re.compile(r"-?\d+(?:\.\d+)?(?:[eE][+-]?\d+)?")


def _extract_number(value: Any) -> float | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return float(value)
    if isinstance(value, str):
        match = _NUMBER_RE.search(value.replace(",", ""))
        return float(match.group()) if match else None
    return None


def score_numeric(case: EvalCase, output: AgentOutput, latency_ms: float, spec: ScorerSpec) -> ScoreResult:
    """First number in the output is within tolerance of expected.

    Options: ``tolerance`` (absolute, default 1e-6) and
    ``relative_tolerance`` (fraction of |expected|, default 0).
    """
    want = _extract_number(_expected(case, spec))
    got = _extract_number(output.text)
    if want is None:
        return _result("numeric", False, f"expected value {_expected(case, spec)!r} is not numeric")
    if got is None:
        return _result("numeric", False, f"no number found in output {output.text!r}")
    tolerance = float(spec.options.get("tolerance", 1e-6))
    relative = float(spec.options.get("relative_tolerance", 0.0))
    allowed = tolerance + relative * abs(want)
    diff = abs(got - want)
    return _result(
        "numeric",
        diff <= allowed,
        f"expected {want} ± {allowed:g}, got {got} (diff {diff:g})",
    )


def _parse_json_output(output: AgentOutput) -> Any:
    if isinstance(output.raw, dict) and output.raw.get("text") is None and "output" not in output.raw:
        return output.raw
    text = output.text.strip()
    # Tolerate ```json fences, a common LLM habit.
    if text.startswith("```"):
        text = re.sub(r"^```(?:json)?\s*|\s*```$", "", text, flags=re.DOTALL).strip()
    return json.loads(text)


def _type_name(value: Any) -> str:
    if isinstance(value, bool):
        return "boolean"
    if isinstance(value, (int, float)):
        return "number"
    if isinstance(value, str):
        return "string"
    if isinstance(value, list):
        return "array"
    if isinstance(value, dict):
        return "object"
    return "null"


def score_json_keys(case: EvalCase, output: AgentOutput, latency_ms: float, spec: ScorerSpec) -> ScoreResult:
    """Output parses as JSON and has the required keys (and types/values).

    ``expected`` is an object. Each key must be present; if the expected
    value is a type name (``"string"``, ``"number"``, ``"boolean"``,
    ``"array"``, ``"object"``, ``"null"``) the value's type must match,
    otherwise the value must equal it exactly. Option ``allow_extra``
    (default true) controls whether extra keys are permitted.
    """
    expected = _expected(case, spec)
    if not isinstance(expected, dict):
        return _result("json_keys", False, "expected must be a JSON object for json_keys")
    try:
        parsed = _parse_json_output(output)
    except (json.JSONDecodeError, ValueError):
        return _result("json_keys", False, f"output is not valid JSON: {output.text[:120]!r}")
    if not isinstance(parsed, dict):
        return _result("json_keys", False, f"output JSON is {_type_name(parsed)}, not an object")
    problems: list[str] = []
    satisfied = 0
    for key, want in expected.items():
        if key not in parsed:
            problems.append(f"missing key {key!r}")
            continue
        if isinstance(want, str) and want in {"string", "number", "boolean", "array", "object", "null"}:
            if _type_name(parsed[key]) != want:
                problems.append(f"key {key!r} is {_type_name(parsed[key])}, expected {want}")
                continue
        elif parsed[key] != want:
            problems.append(f"key {key!r} is {parsed[key]!r}, expected {want!r}")
            continue
        satisfied += 1
    if not spec.options.get("allow_extra", True):
        extra = sorted(set(parsed) - set(expected))
        if extra:
            problems.append(f"unexpected keys: {extra}")
    score = satisfied / len(expected) if expected else 1.0
    detail = "; ".join(problems) if problems else f"all {len(expected)} keys OK"
    return _result("json_keys", not problems, detail, score=score if problems else 1.0)


def _tool_names(tool_calls: list[Any]) -> list[str]:
    names = []
    for call in tool_calls:
        if isinstance(call, str):
            names.append(call)
        elif isinstance(call, dict):
            names.append(str(call.get("name", call.get("tool", call.get("function", "")))))
        else:
            names.append(str(call))
    return names


def score_tool_sequence(case: EvalCase, output: AgentOutput, latency_ms: float, spec: ScorerSpec) -> ScoreResult:
    """Tool calls match the expected sequence.

    ``expected`` is a list of tool names (or ``{"name": ...}`` objects).
    Option ``mode``: ``exact`` (default, same order and length),
    ``subsequence`` (expected appears in order, extras allowed), or
    ``set`` (same tools, any order).
    """
    expected_raw = _expected(case, spec)
    if not isinstance(expected_raw, list):
        return _result("tool_sequence", False, "expected must be a list of tool names")
    want = _tool_names(expected_raw)
    got = _tool_names(output.tool_calls)
    mode = str(spec.options.get("mode", "exact"))
    if mode == "exact":
        passed = got == want
        common = sum(1 for a, b in zip(got, want) if a == b)
        score = common / len(want) if want else (1.0 if not got else 0.0)
    elif mode == "subsequence":
        iterator = iter(got)
        matched = sum(1 for name in want if name in iterator)
        passed = matched == len(want)
        score = matched / len(want) if want else 1.0
    elif mode == "set":
        passed = sorted(got) == sorted(want)
        score = len(set(got) & set(want)) / len(set(want)) if want else 1.0
    else:
        return _result("tool_sequence", False, f"unknown mode {mode!r} (exact|subsequence|set)")
    return _result(
        "tool_sequence", passed, f"mode={mode} expected {want}, got {got}", score=1.0 if passed else score
    )


_CITATION_RE = re.compile(r"\[\d+\]|\[[^\]]+\]\([^)]+\)|https?://\S+")


def score_citation(case: EvalCase, output: AgentOutput, latency_ms: float, spec: ScorerSpec) -> ScoreResult:
    """Output carries at least ``min_citations`` citations.

    Counts structured ``citations`` on the output plus inline markers
    (``[1]``, ``[label](url)``, bare URLs). Option ``required`` is a list
    of substrings that must appear in some citation or the text.
    """
    minimum = int(spec.options.get("min_citations", _expected(case, spec) or 1))
    inline = _CITATION_RE.findall(output.text)
    count = len(output.citations) + len(inline)
    required = spec.options.get("required", [])
    haystack = (output.text + " " + json.dumps(output.citations)).casefold()
    missing = [str(r) for r in required if str(r).casefold() not in haystack]
    passed = count >= minimum and not missing
    detail = f"{count} citation(s), need >= {minimum}"
    if missing:
        detail += f"; missing required sources: {missing}"
    score = min(1.0, count / minimum) if minimum else 1.0
    return _result("citation", passed, detail, score=1.0 if passed else score * 0.5)


def score_latency_budget(case: EvalCase, output: AgentOutput, latency_ms: float, spec: ScorerSpec) -> ScoreResult:
    """Case latency is within ``max_ms`` (or numeric ``expected``)."""
    budget = spec.options.get("max_ms", _expected(case, spec))
    if not isinstance(budget, (int, float)):
        return _result("latency_budget", False, "latency_budget needs max_ms option")
    passed = latency_ms <= float(budget)
    return _result("latency_budget", passed, f"latency {latency_ms:.1f}ms vs budget {float(budget):g}ms")


def score_cost_budget(case: EvalCase, output: AgentOutput, latency_ms: float, spec: ScorerSpec) -> ScoreResult:
    """Case cost is within ``max_usd`` (or numeric ``expected``)."""
    budget = spec.options.get("max_usd", _expected(case, spec))
    if not isinstance(budget, (int, float)):
        return _result("cost_budget", False, "cost_budget needs max_usd option")
    passed = output.cost_usd <= float(budget)
    return _result(
        "cost_budget", passed, f"cost ${output.cost_usd:.6f} vs budget ${float(budget):g}"
    )


SCORERS: dict[str, ScorerFn] = {
    "exact": score_exact,
    "contains": score_contains,
    "regex": score_regex,
    "numeric": score_numeric,
    "json_keys": score_json_keys,
    "tool_sequence": score_tool_sequence,
    "citation": score_citation,
    "latency_budget": score_latency_budget,
    "cost_budget": score_cost_budget,
}

ALIASES = {
    "numeric_tolerance": "numeric",
    "json": "json_keys",
    "tools": "tool_sequence",
    "citations": "citation",
    "latency": "latency_budget",
    "cost": "cost_budget",
}


def get_scorer(name: str) -> ScorerFn:
    """Look up a scorer by name or alias; raises ``KeyError`` if unknown."""
    key = ALIASES.get(name, name)
    if key not in SCORERS:
        raise KeyError(f"unknown scorer {name!r}; available: {', '.join(sorted(SCORERS))}")
    return SCORERS[key]


def run_scorers(case: EvalCase, output: AgentOutput, latency_ms: float) -> list[ScoreResult]:
    """Run every scorer configured on ``case`` (defaults inferred)."""
    results = []
    for spec in case.effective_scorers():
        try:
            fn = get_scorer(spec.type)
        except KeyError as exc:
            results.append(ScoreResult(scorer=spec.type, passed=False, score=0.0, detail=str(exc)))
            continue
        results.append(fn(case, output, latency_ms, spec))
    return results
