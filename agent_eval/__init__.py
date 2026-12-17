"""AgentEval Harness — evaluation & regression gating for AI agents.

Stdlib-only, deterministic, no API key required. Quick start::

    from agent_eval import load_dataset, run_cases, compare_runs

    cases = load_dataset("examples/dataset.jsonl")
    run = run_cases(cases, agent=my_agent)
    print(run.metrics["pass_rate"])
"""

from .metrics import ComparisonResult, GateThresholds, aggregate, compare_runs, percentile
from .models import (
    AgentOutput,
    CaseResult,
    DatasetError,
    EvalCase,
    RunResult,
    ScoreResult,
    ScorerSpec,
    load_dataset,
)
from .report import to_html, to_markdown, write_report
from .runner import load_callable, run_cases, run_one
from .scorers import SCORERS, get_scorer, run_scorers

__version__ = "0.1.0"
__author__ = "Karan Chhunchha"

__all__ = [
    "AgentOutput", "CaseResult", "ComparisonResult", "DatasetError",
    "EvalCase", "GateThresholds", "RunResult", "SCORERS", "ScoreResult",
    "ScorerSpec", "aggregate", "compare_runs", "get_scorer", "load_callable",
    "load_dataset", "percentile", "run_cases", "run_one", "run_scorers",
    "to_html", "to_markdown", "write_report", "__version__",
]
