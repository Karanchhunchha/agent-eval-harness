"""JSON, Markdown and self-contained HTML report generation."""

from __future__ import annotations

import html
import json
from pathlib import Path
from typing import Any

from .metrics import ComparisonResult
from .models import RunResult


def _fmt_pct(rate: float) -> str:
    return f"{rate * 100:.1f}%"


def _summary_lines(run: RunResult) -> list[tuple[str, str]]:
    m = run.metrics
    latency, cost = m.get("latency_ms", {}), m.get("cost_usd", {})
    return [
        ("Cases", f"{m.get('passed', 0)}/{m.get('total', 0)} passed"),
        ("Pass rate", _fmt_pct(m.get("pass_rate", 0.0))),
        ("Mean score", f"{m.get('mean_score', 0.0):.3f}"),
        ("Errors", str(m.get("errors", 0))),
        ("Latency p50 / p95", f"{latency.get('p50', 0):.1f}ms / {latency.get('p95', 0):.1f}ms"),
        ("Total cost", f"${cost.get('total', 0.0):.6f}"),
    ]


def to_markdown(run: RunResult, comparison: ComparisonResult | None = None) -> str:
    """Render a Markdown report (suitable for PR comments / CI summaries)."""
    lines = ["# AgentEval Report", ""]
    if run.dataset or run.agent:
        lines += [f"- Dataset: `{run.dataset or '-'}`", f"- Agent: `{run.agent or '-'}`", ""]
    lines += ["| Metric | Value |", "| --- | --- |"]
    lines += [f"| {k} | {v} |" for k, v in _summary_lines(run)]

    per_tag = run.metrics.get("per_tag", {})
    if per_tag:
        lines += ["", "## Per-tag pass rate", "", "| Tag | Passed | Pass rate |", "| --- | --- | --- |"]
        for tag, bucket in per_tag.items():
            lines.append(
                f"| {tag} | {bucket['passed']}/{bucket['total']} | {_fmt_pct(bucket['pass_rate'])} |"
            )

    per_scorer = run.metrics.get("per_scorer", {})
    if per_scorer:
        lines += ["", "## Per-scorer pass rate", "", "| Scorer | Passed | Pass rate | Mean score |",
                  "| --- | --- | --- | --- |"]
        for name, bucket in per_scorer.items():
            lines.append(
                f"| {name} | {bucket['passed']}/{bucket['total']} | "
                f"{_fmt_pct(bucket['pass_rate'])} | {bucket['mean_score']:.3f} |"
            )

    if comparison is not None:
        verdict = "✅ GATE PASSED" if comparison.gate_passed else "❌ GATE FAILED"
        lines += [
            "", "## Regression vs baseline", "",
            f"**{verdict}** — pass rate {_fmt_pct(comparison.baseline_pass_rate)} → "
            f"{_fmt_pct(comparison.current_pass_rate)} "
            f"({comparison.pass_rate_delta * 100:+.1f} pts)",
            "",
            f"- Newly failing: {comparison.newly_failing or 'none'}",
            f"- Newly passing: {comparison.newly_passing or 'none'}",
            f"- Still failing: {comparison.still_failing or 'none'}",
        ]
        lines += [f"- ⚠️ {v}" for v in comparison.violations]

    lines += ["", "## Cases", "", "| Case | Result | Score | Latency | Detail |",
              "| --- | --- | --- | --- | --- |"]
    for case in run.cases:
        detail = case.error or "; ".join(
            f"{s.scorer}: {s.detail}" for s in case.scores if not s.passed
        ) or "all scorers passed"
        detail = detail.replace("|", "\\|").replace("\n", " ")[:200]
        lines.append(
            f"| {case.case_id} | {'✅ pass' if case.passed else '❌ fail'} | "
            f"{case.score:.2f} | {case.latency_ms:.1f}ms | {detail} |"
        )
    return "\n".join(lines) + "\n"


_CSS = """
body{font-family:system-ui,-apple-system,Segoe UI,sans-serif;margin:2rem auto;max-width:960px;
padding:0 1rem;color:#1a1a2e;background:#fafafa}
h1{font-size:1.6rem}table{border-collapse:collapse;width:100%;margin:1rem 0;background:#fff}
th,td{border:1px solid #ddd;padding:.45rem .6rem;text-align:left;font-size:.92rem}
th{background:#16213e;color:#fff}.cards{display:flex;gap:1rem;flex-wrap:wrap}
.card{background:#fff;border:1px solid #ddd;border-radius:10px;padding:1rem 1.2rem;min-width:140px}
.card b{display:block;font-size:1.35rem}.card span{color:#555;font-size:.85rem}
.pass{color:#137333;font-weight:600}.fail{color:#b3261e;font-weight:600}
code{background:#eee;padding:.1rem .35rem;border-radius:4px}
.gate{padding:1rem;border-radius:10px;font-weight:600}
.gate.ok{background:#e6f4ea}.gate.bad{background:#fce8e6}
""".strip()


def to_html(run: RunResult, comparison: ComparisonResult | None = None) -> str:
    """Render a single self-contained HTML file (inline CSS, no assets)."""
    esc = html.escape
    cards = "".join(
        f'<div class="card"><b>{esc(value)}</b><span>{esc(label)}</span></div>'
        for label, value in _summary_lines(run)
    )
    gate_html = ""
    if comparison is not None:
        cls = "ok" if comparison.gate_passed else "bad"
        verdict = "GATE PASSED" if comparison.gate_passed else "GATE FAILED"
        items = "".join(f"<li>{esc(v)}</li>" for v in comparison.violations)
        gate_html = (
            f'<div class="gate {cls}">{verdict} — pass rate '
            f"{_fmt_pct(comparison.baseline_pass_rate)} → {_fmt_pct(comparison.current_pass_rate)}"
            f" ({comparison.pass_rate_delta * 100:+.1f} pts)"
            f"<br>Newly failing: {esc(', '.join(comparison.newly_failing) or 'none')}"
            f"<br>Newly passing: {esc(', '.join(comparison.newly_passing) or 'none')}"
            f"{'<ul>' + items + '</ul>' if items else ''}</div>"
        )
    tag_rows = "".join(
        f"<tr><td>{esc(tag)}</td><td>{b['passed']}/{b['total']}</td>"
        f"<td>{_fmt_pct(b['pass_rate'])}</td></tr>"
        for tag, b in run.metrics.get("per_tag", {}).items()
    )
    case_rows = []
    for case in run.cases:
        detail = case.error or "; ".join(
            f"{s.scorer}: {s.detail}" for s in case.scores
        )
        status = '<span class="pass">pass</span>' if case.passed else '<span class="fail">fail</span>'
        case_rows.append(
            f"<tr><td><code>{esc(case.case_id)}</code></td><td>{status}</td>"
            f"<td>{case.score:.2f}</td><td>{case.latency_ms:.1f}ms</td>"
            f"<td>${case.cost_usd:.6f}</td><td>{esc(detail[:300])}</td></tr>"
        )
    return f"""<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>AgentEval Report</title><style>{_CSS}</style></head>
<body><h1>AgentEval Report</h1>
<p>Dataset: <code>{esc(run.dataset or '-')}</code> · Agent: <code>{esc(run.agent or '-')}</code>
· {esc(run.created_at)}</p>
<div class="cards">{cards}</div>
{gate_html}
<h2>Per-tag pass rate</h2>
<table><tr><th>Tag</th><th>Passed</th><th>Pass rate</th></tr>{tag_rows}</table>
<h2>Cases</h2>
<table><tr><th>Case</th><th>Result</th><th>Score</th><th>Latency</th><th>Cost</th><th>Detail</th></tr>
{''.join(case_rows)}</table>
</body></html>
"""


def write_report(
    run: RunResult,
    path: str | Path,
    comparison: ComparisonResult | None = None,
) -> Path:
    """Write a report; format is inferred from the suffix (.json/.md/.html)."""
    target = Path(path)
    suffix = target.suffix.lower()
    if suffix == ".json":
        payload: dict[str, Any] = run.to_dict()
        if comparison is not None:
            payload["comparison"] = comparison.to_dict()
        content = json.dumps(payload, indent=2, ensure_ascii=False) + "\n"
    elif suffix in {".md", ".markdown"}:
        content = to_markdown(run, comparison)
    elif suffix in {".html", ".htm"}:
        content = to_html(run, comparison)
    else:
        raise ValueError(f"unsupported report format {suffix!r} (use .json, .md or .html)")
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(content, encoding="utf-8")
    return target
