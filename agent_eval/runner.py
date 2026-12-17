"""Run evaluation cases against a Python callable or a subprocess command.

Callable mode::

    def agent(prompt: str) -> str: ...
    result = run_cases(cases, agent=agent)

The callable receives ``case.input`` (string or dict, as in the dataset)
and may return a string, a dict (``text``/``tool_calls``/``citations``/
``cost_usd``) or an :class:`~agent_eval.models.AgentOutput`.

Command mode::

    result = run_cases(cases, command="python my_agent.py --input {input}")

``{input}`` and ``{id}`` placeholders are substituted (shell-quoted via
argv, never through a shell). Without ``{input}`` the input is written
to the process stdin (JSON if not a string). Stdout is parsed as JSON
when it looks like an object with a ``text``/``output`` key, otherwise
treated as plain text. Non-zero exit codes and timeouts become failed
cases with an ``error`` message instead of crashing the run.
"""

from __future__ import annotations

import importlib
import json
import shlex
import subprocess
import time
from datetime import datetime, timezone
from typing import Any, Callable

from .metrics import aggregate
from .models import AgentOutput, CaseResult, EvalCase, RunResult
from .scorers import run_scorers

AgentFn = Callable[[Any], Any]


def load_callable(spec: str) -> AgentFn:
    """Load ``module:function`` (dotted attribute path allowed)."""
    if ":" not in spec:
        raise ValueError(f"agent spec must be 'module:function', got {spec!r}")
    module_name, attr_path = spec.split(":", 1)
    module = importlib.import_module(module_name)
    obj: Any = module
    for part in attr_path.split("."):
        obj = getattr(obj, part)
    if not callable(obj):
        raise ValueError(f"{spec!r} is not callable")
    return obj


def _run_command(template: str, case: EvalCase, timeout_s: float) -> AgentOutput:
    input_text = case.input if isinstance(case.input, str) else json.dumps(case.input)
    argv_template = shlex.split(template)
    uses_placeholder = any("{input}" in arg or "{id}" in arg for arg in argv_template)
    argv = [
        arg.replace("{input}", input_text).replace("{id}", case.id) for arg in argv_template
    ]
    if not argv:
        raise ValueError("command template is empty")
    completed = subprocess.run(
        argv,
        input=None if uses_placeholder else input_text,
        capture_output=True,
        text=True,
        timeout=timeout_s,
        check=False,
    )
    stdout = completed.stdout.strip()
    if completed.returncode != 0:
        stderr = completed.stderr.strip()[-500:]
        raise RuntimeError(f"command exited {completed.returncode}: {stderr or stdout[-500:]}")
    if stdout.startswith("{"):
        try:
            parsed = json.loads(stdout)
        except json.JSONDecodeError:
            parsed = None
        if isinstance(parsed, dict) and any(
            key in parsed for key in ("text", "output", "answer", "tool_calls", "citations")
        ):
            return AgentOutput.normalise(parsed)
    return AgentOutput(text=stdout, raw=stdout)


def run_one(
    case: EvalCase,
    *,
    agent: AgentFn | None = None,
    command: str | None = None,
    timeout_s: float = 30.0,
) -> CaseResult:
    """Execute and score a single case; agent errors become failed cases."""
    if (agent is None) == (command is None):
        raise ValueError("provide exactly one of agent= or command=")
    start = time.perf_counter()
    error: str | None = None
    try:
        if agent is not None:
            output = AgentOutput.normalise(agent(case.input))
        else:
            assert command is not None
            output = _run_command(command, case, timeout_s)
    except subprocess.TimeoutExpired:
        output = AgentOutput()
        error = f"timed out after {timeout_s:g}s"
    except Exception as exc:  # agent bugs must fail the case, not the run
        output = AgentOutput()
        error = f"{type(exc).__name__}: {exc}"
    latency_ms = (time.perf_counter() - start) * 1000.0

    if error is not None:
        scores = []
        passed, score = False, 0.0
    else:
        scores = run_scorers(case, output, latency_ms)
        passed = all(s.passed for s in scores) if scores else False
        score = sum(s.score for s in scores) / len(scores) if scores else 0.0
    return CaseResult(
        case_id=case.id,
        passed=passed,
        score=score,
        output=output,
        scores=scores,
        latency_ms=latency_ms,
        tags=list(case.tags),
        error=error,
        input=case.input,
        expected=case.expected,
    )


def run_cases(
    cases: list[EvalCase],
    *,
    agent: AgentFn | None = None,
    command: str | None = None,
    timeout_s: float = 30.0,
    dataset_name: str = "",
    agent_name: str = "",
) -> RunResult:
    """Run all cases sequentially (deterministic order) and aggregate metrics."""
    if (agent is None) == (command is None):
        raise ValueError("provide exactly one of agent= or command=")
    results = [
        run_one(case, agent=agent, command=command, timeout_s=timeout_s) for case in cases
    ]
    return RunResult(
        cases=results,
        metrics=aggregate(results),
        dataset=dataset_name,
        agent=agent_name or (command or getattr(agent, "__name__", "callable")),
        created_at=datetime.now(timezone.utc).isoformat(timespec="seconds"),
    )
