"""Core data models and dataset loading for AgentEval Harness.

A dataset is a JSONL file: one JSON object per line, e.g.::

    {"id": "math-1", "input": "What is 2+2?", "expected": "4",
     "tags": ["math"], "scorers": [{"type": "contains"}]}

Only ``id`` and ``input`` are required. ``expected`` may be a string,
number, object or list depending on the scorer. ``scorers`` is a list of
scorer specifications (see :mod:`agent_eval.scorers`); when omitted a
sensible default is inferred from the type of ``expected``.
"""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Iterable


class DatasetError(ValueError):
    """Raised when a dataset file is malformed."""


@dataclass(frozen=True)
class ScorerSpec:
    """One scorer to apply to a case, with its options."""

    type: str
    options: dict[str, Any] = field(default_factory=dict)

    @classmethod
    def from_dict(cls, raw: Any) -> "ScorerSpec":
        if isinstance(raw, str):
            return cls(type=raw)
        if not isinstance(raw, dict) or "type" not in raw:
            raise DatasetError(f"scorer spec must be a string or object with 'type': {raw!r}")
        options = {k: v for k, v in raw.items() if k != "type"}
        return cls(type=str(raw["type"]), options=options)

    def to_dict(self) -> dict[str, Any]:
        return {"type": self.type, **self.options}


@dataclass(frozen=True)
class EvalCase:
    """A single evaluation case."""

    id: str
    input: Any
    expected: Any = None
    tags: tuple[str, ...] = ()
    metadata: dict[str, Any] = field(default_factory=dict)
    scorers: tuple[ScorerSpec, ...] = ()

    @classmethod
    def from_dict(cls, raw: Any, *, line_no: int | None = None) -> "EvalCase":
        where = f"line {line_no}: " if line_no else ""
        if not isinstance(raw, dict):
            raise DatasetError(f"{where}case must be a JSON object, got {type(raw).__name__}")
        if "id" not in raw or not str(raw["id"]).strip():
            raise DatasetError(f"{where}case is missing a non-empty 'id'")
        if "input" not in raw:
            raise DatasetError(f"{where}case {raw['id']!r} is missing 'input'")
        tags = raw.get("tags", [])
        if not isinstance(tags, list) or not all(isinstance(t, str) for t in tags):
            raise DatasetError(f"{where}case {raw['id']!r}: 'tags' must be a list of strings")
        metadata = raw.get("metadata", {})
        if not isinstance(metadata, dict):
            raise DatasetError(f"{where}case {raw['id']!r}: 'metadata' must be an object")
        try:
            scorers = tuple(ScorerSpec.from_dict(s) for s in raw.get("scorers", []))
        except DatasetError as exc:
            raise DatasetError(f"{where}case {raw['id']!r}: {exc}") from exc
        return cls(
            id=str(raw["id"]),
            input=raw["input"],
            expected=raw.get("expected"),
            tags=tuple(tags),
            metadata=dict(metadata),
            scorers=scorers,
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "input": self.input,
            "expected": self.expected,
            "tags": list(self.tags),
            "metadata": self.metadata,
            "scorers": [s.to_dict() for s in self.scorers],
        }

    def effective_scorers(self) -> tuple[ScorerSpec, ...]:
        """Scorers to run, inferring a default from ``expected`` if unset."""
        if self.scorers:
            return self.scorers
        if isinstance(self.expected, bool) or self.expected is None:
            return (ScorerSpec("exact"),)
        if isinstance(self.expected, (int, float)):
            return (ScorerSpec("numeric"),)
        if isinstance(self.expected, dict):
            return (ScorerSpec("json_keys"),)
        if isinstance(self.expected, list):
            return (ScorerSpec("tool_sequence"),)
        return (ScorerSpec("exact"),)


@dataclass
class AgentOutput:
    """Normalised output returned by an agent under evaluation.

    Agents may return a plain string, a dict, or an ``AgentOutput``;
    :meth:`normalise` converts all three. Dict keys recognised:
    ``text``/``output``/``answer``, ``tool_calls``, ``citations``,
    ``cost_usd``/``cost``, and ``metadata``.
    """

    text: str = ""
    tool_calls: list[Any] = field(default_factory=list)
    citations: list[Any] = field(default_factory=list)
    cost_usd: float = 0.0
    metadata: dict[str, Any] = field(default_factory=dict)
    raw: Any = None

    @classmethod
    def normalise(cls, value: Any) -> "AgentOutput":
        if isinstance(value, cls):
            return value
        if value is None:
            return cls(text="", raw=None)
        if isinstance(value, str):
            return cls(text=value, raw=value)
        if isinstance(value, (int, float, bool)):
            return cls(text=str(value), raw=value)
        if isinstance(value, dict):
            text = value.get("text", value.get("output", value.get("answer", "")))
            if not isinstance(text, str):
                text = json.dumps(text, sort_keys=True)
            tool_calls = value.get("tool_calls", [])
            citations = value.get("citations", [])
            cost = value.get("cost_usd", value.get("cost", 0.0))
            return cls(
                text=text,
                tool_calls=list(tool_calls) if isinstance(tool_calls, list) else [tool_calls],
                citations=list(citations) if isinstance(citations, list) else [citations],
                cost_usd=float(cost) if isinstance(cost, (int, float)) else 0.0,
                metadata=dict(value.get("metadata", {})) if isinstance(value.get("metadata"), dict) else {},
                raw=value,
            )
        if isinstance(value, list):
            return cls(text=json.dumps(value), tool_calls=list(value), raw=value)
        return cls(text=str(value), raw=value)

    def to_dict(self) -> dict[str, Any]:
        return {
            "text": self.text,
            "tool_calls": self.tool_calls,
            "citations": self.citations,
            "cost_usd": self.cost_usd,
            "metadata": self.metadata,
        }


@dataclass
class ScoreResult:
    """Outcome of one scorer on one case. ``score`` is in [0, 1]."""

    scorer: str
    passed: bool
    score: float
    detail: str = ""

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, raw: dict[str, Any]) -> "ScoreResult":
        return cls(
            scorer=str(raw["scorer"]),
            passed=bool(raw["passed"]),
            score=float(raw["score"]),
            detail=str(raw.get("detail", "")),
        )


@dataclass
class CaseResult:
    """Outcome of running one case (all of its scorers)."""

    case_id: str
    passed: bool
    score: float
    output: AgentOutput
    scores: list[ScoreResult] = field(default_factory=list)
    latency_ms: float = 0.0
    tags: list[str] = field(default_factory=list)
    error: str | None = None
    input: Any = None
    expected: Any = None

    @property
    def cost_usd(self) -> float:
        return self.output.cost_usd

    def to_dict(self) -> dict[str, Any]:
        return {
            "case_id": self.case_id,
            "passed": self.passed,
            "score": round(self.score, 6),
            "output": self.output.to_dict(),
            "scores": [s.to_dict() for s in self.scores],
            "latency_ms": round(self.latency_ms, 3),
            "cost_usd": self.cost_usd,
            "tags": list(self.tags),
            "error": self.error,
            "input": self.input,
            "expected": self.expected,
        }

    @classmethod
    def from_dict(cls, raw: dict[str, Any]) -> "CaseResult":
        output_raw = raw.get("output", {})
        output = AgentOutput.normalise(output_raw) if not isinstance(output_raw, dict) else AgentOutput(
            text=str(output_raw.get("text", "")),
            tool_calls=list(output_raw.get("tool_calls", [])),
            citations=list(output_raw.get("citations", [])),
            cost_usd=float(output_raw.get("cost_usd", raw.get("cost_usd", 0.0))),
            metadata=dict(output_raw.get("metadata", {})),
            raw=output_raw,
        )
        return cls(
            case_id=str(raw["case_id"]),
            passed=bool(raw["passed"]),
            score=float(raw.get("score", 1.0 if raw["passed"] else 0.0)),
            output=output,
            scores=[ScoreResult.from_dict(s) for s in raw.get("scores", [])],
            latency_ms=float(raw.get("latency_ms", 0.0)),
            tags=list(raw.get("tags", [])),
            error=raw.get("error"),
            input=raw.get("input"),
            expected=raw.get("expected"),
        )


@dataclass
class RunResult:
    """A full evaluation run: per-case results plus aggregate metrics."""

    cases: list[CaseResult] = field(default_factory=list)
    metrics: dict[str, Any] = field(default_factory=dict)
    dataset: str = ""
    agent: str = ""
    created_at: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "dataset": self.dataset,
            "agent": self.agent,
            "created_at": self.created_at,
            "metrics": self.metrics,
            "cases": [c.to_dict() for c in self.cases],
        }

    @classmethod
    def from_dict(cls, raw: dict[str, Any]) -> "RunResult":
        if not isinstance(raw, dict) or "cases" not in raw:
            raise DatasetError("run result JSON must be an object with a 'cases' list")
        return cls(
            cases=[CaseResult.from_dict(c) for c in raw["cases"]],
            metrics=dict(raw.get("metrics", {})),
            dataset=str(raw.get("dataset", "")),
            agent=str(raw.get("agent", "")),
            created_at=str(raw.get("created_at", "")),
        )

    @classmethod
    def load(cls, path: str | Path) -> "RunResult":
        return cls.from_dict(json.loads(Path(path).read_text(encoding="utf-8")))

    def save(self, path: str | Path) -> Path:
        target = Path(path)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(json.dumps(self.to_dict(), indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        return target


def load_dataset(path: str | Path) -> list[EvalCase]:
    """Load and validate a JSONL dataset. Blank lines and ``#`` comments skip."""
    target = Path(path)
    if not target.exists():
        raise DatasetError(f"dataset not found: {target}")
    cases: list[EvalCase] = []
    seen: set[str] = set()
    for line_no, line in enumerate(target.read_text(encoding="utf-8").splitlines(), start=1):
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        try:
            raw = json.loads(stripped)
        except json.JSONDecodeError as exc:
            raise DatasetError(f"line {line_no}: invalid JSON: {exc.msg}") from exc
        case = EvalCase.from_dict(raw, line_no=line_no)
        if case.id in seen:
            raise DatasetError(f"line {line_no}: duplicate case id {case.id!r}")
        seen.add(case.id)
        cases.append(case)
    if not cases:
        raise DatasetError(f"dataset {target} contains no cases")
    return cases


def parse_dataset(lines: Iterable[str]) -> list[EvalCase]:
    """Parse cases from an iterable of JSONL strings (useful in tests)."""
    cases = []
    for line_no, line in enumerate(lines, start=1):
        if line.strip():
            cases.append(EvalCase.from_dict(json.loads(line), line_no=line_no))
    return cases
