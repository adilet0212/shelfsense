"""Accuracy-vs-cost comparison across two models on the same records.

Continuum's headline feature is Smart Inference: classify a request by complexity
and send it to the cheapest model that can actually handle it. That premise only
pays off if you know where the cheap model's accuracy actually drops -- otherwise
"cheapest capable" is a guess. This produces the evidence for one task.

Both runs must cover the SAME record ids, or the comparison is meaningless; this
script enforces that rather than assuming it.

Usage:
    python -m src.compare --tags flash36 flash35lite
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

# Windows consoles default to cp1252, which cannot encode the characters used in
# these tables. Without this, piping output to a file raises UnicodeEncodeError on
# a machine where the report itself is perfectly fine.
if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

from src.evaluate import evaluate
from src.schema import FIELDS

ROOT = Path(__file__).resolve().parent.parent
RESULTS_DIR = ROOT / "results"


def scored_ids(tag: str) -> set[int]:
    payload = json.loads((RESULTS_DIR / f"extractions_{tag}.json").read_text(encoding="utf-8"))
    report = evaluate(tag)
    excluded = set(report["infrastructure_failure_ids"])
    return {r["id"] for r in payload["results"]} - excluded


def main() -> None:
    parser = argparse.ArgumentParser(description="Compare two model runs.")
    parser.add_argument("--tags", nargs=2, required=True, metavar=("TAG_A", "TAG_B"))
    args = parser.parse_args()
    tag_a, tag_b = args.tags

    ids_a, ids_b = scored_ids(tag_a), scored_ids(tag_b)
    common = ids_a & ids_b
    if not common:
        raise SystemExit("No overlapping scored records -- nothing comparable.")

    reports = {}
    for tag in (tag_a, tag_b):
        report = evaluate(tag)
        only = ids_a ^ ids_b
        report["_dropped_for_comparison"] = sorted(only & scored_ids(tag))
        reports[tag] = report

    a, b = reports[tag_a], reports[tag_b]
    pct = lambda x: f"{x * 100:.1f}%"  # noqa: E731

    lines: list[Any] = [
        f"Comparison over the **{len(common)} records both models completed** "
        f"(records lost to rate limits on either side are excluded from both, so "
        f"the two columns describe the same work).",
        "",
        f"| Metric | `{a['model']}` | `{b['model']}` |",
        "|---|---|---|",
        f"| Records scored | {a['records_scored']} | {b['records_scored']} |",
        f"| Schema validity | {pct(a['schema_validity_rate'])} | {pct(b['schema_validity_rate'])} |",
        f"| Exact-record accuracy | {pct(a['exact_record_accuracy'])} | {pct(b['exact_record_accuracy'])} |",
        f"| Mean field accuracy | {pct(a['mean_field_accuracy'])} | {pct(b['mean_field_accuracy'])} |",
        f"| Latency p50 | {a['latency_p50_ms']:.0f} ms | {b['latency_p50_ms']:.0f} ms |",
        f"| Latency p95 | {a['latency_p95_ms']:.0f} ms | {b['latency_p95_ms']:.0f} ms |",
        f"| Total tokens | {a['total_tokens']:,} | {b['total_tokens']:,} |",
    ]

    if a["estimated_cost_per_1k_records_usd"] and b["estimated_cost_per_1k_records_usd"]:
        ca = a["estimated_cost_per_1k_records_usd"]
        cb = b["estimated_cost_per_1k_records_usd"]
        lines.append(f"| Est. cost / 1,000 records | ${ca:.3f} | ${cb:.3f} |")
        cheaper, dearer = (b, a) if cb < ca else (a, b)
        ratio = max(ca, cb) / min(ca, cb)
        # Signed: the cheaper model is not guaranteed to be the less accurate one,
        # and phrasing that assumes it would misreport the actual result.
        delta = dearer["mean_field_accuracy"] - cheaper["mean_field_accuracy"]
        if delta > 0:
            verdict = (
                f"gives up **{delta * 100:.1f} points** of mean field accuracy against "
                f"`{dearer['model']}`."
            )
        elif delta < 0:
            verdict = (
                f"is **also {abs(delta) * 100:.1f} points more accurate** than "
                f"`{dearer['model']}` on mean field accuracy — there is no accuracy/cost "
                f"tradeoff to make here."
            )
        else:
            verdict = f"matches `{dearer['model']}` on mean field accuracy."
        lines += ["", f"`{cheaper['model']}` is **{ratio:.1f}x cheaper** per record and {verdict}"]

    lines += ["", "| Attribute | " + f"`{a['model']}` | `{b['model']}` | Δ |", "|---|---|---|---|"]
    for field in FIELDS:
        fa, fb = a["field_accuracy"][field], b["field_accuracy"][field]
        lines.append(f"| `{field}` | {pct(fa)} | {pct(fb)} | {(fb - fa) * 100:+.1f} |")

    markdown = "\n".join(lines)
    (RESULTS_DIR / "comparison.md").write_text(markdown, encoding="utf-8")
    print(markdown)


if __name__ == "__main__":
    main()
