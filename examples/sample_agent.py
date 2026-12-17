"""A tiny deterministic rule-based agent used by the examples and demo.

It stands in for a real LLM/agent so the harness can be tried end-to-end
with no API key. Swap ``answer`` for your own agent callable, or point
``--command`` at any program that prints its answer to stdout.

Run standalone::

    python examples/sample_agent.py --input "What is 12 + 30?"
    echo "What is the capital of France?" | python examples/sample_agent.py
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from typing import Any

CAPITALS = {
    "france": "Paris",
    "india": "New Delhi",
    "japan": "Tokyo",
    "germany": "Berlin",
    "australia": "Canberra",
}

_MATH_RE = re.compile(r"(-?\d+(?:\.\d+)?)\s*([+\-*/x])\s*(-?\d+(?:\.\d+)?)")


def _solve_math(prompt: str) -> str | None:
    match = _MATH_RE.search(prompt)
    if not match:
        return None
    left, op, right = float(match.group(1)), match.group(2), float(match.group(3))
    if op == "+":
        value = left + right
    elif op == "-":
        value = left - right
    elif op in {"*", "x"}:
        value = left * right
    elif right == 0:
        return "undefined (division by zero)"
    else:
        value = left / right
    return str(int(value)) if value == int(value) else f"{value:g}"


def answer(prompt: Any) -> Any:
    """Answer one prompt. Returns str, or dict for tool/citation cases."""
    text = prompt if isinstance(prompt, str) else json.dumps(prompt)
    lowered = text.lower()

    if "search" in lowered and "summar" in lowered:
        topic = text.split("for", 1)[-1].split("then")[0].strip(" .") or "the topic"
        return {
            "text": f"Summary of {topic}: key findings collected from search results.",
            "tool_calls": [{"name": "web_search"}, {"name": "summarise"}],
            "cost_usd": 0.0012,
        }
    if "cite" in lowered or "source" in lowered:
        return {
            "text": "Python was created by Guido van Rossum [1].",
            "citations": ["https://docs.python.org/3/faq/general.html"],
            "cost_usd": 0.0008,
        }
    if "json" in lowered and "profile" in lowered:
        return json.dumps({"name": "Karan", "role": "AI Engineer", "experience_years": 2})
    if re.search(r"\bpi\b", lowered):
        return "Pi is approximately 3.14159."
    if "date" in lowered:
        return "Example ISO date: 2026-12-17"
    for country, capital in CAPITALS.items():
        if "capital" in lowered and country in lowered:
            return f"The capital of {country.title()} is {capital}."
    math = _solve_math(text)
    if math is not None:
        return math
    if re.search(r"\b(hello|hi)\b", lowered):
        return "Hello! How can I help?"
    if "python" in lowered and "language" in lowered:
        return "Python is a high-level, interpreted programming language."
    return "I don't know."


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Sample deterministic agent")
    parser.add_argument("--input", dest="prompt", default=None)
    args = parser.parse_args(argv)
    prompt = args.prompt if args.prompt is not None else sys.stdin.read().strip()
    result = answer(prompt)
    print(json.dumps(result) if isinstance(result, dict) else result)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
