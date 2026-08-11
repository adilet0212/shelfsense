"""Field-level evaluation of extracted product attributes.

Continuum's built-in evaluation (deepeval / ragas, the `[eval]` extra) covers the
standard LLM-output metrics. It does not know that in this domain a wrong
`size_unit` is a mispriced shelf label while a wrong `variant` is cosmetic. This
module adds the domain-specific layer: per-attribute accuracy against hand-labeled
ground truth, plus schema validity, latency and cost.

Reads only the cached results file, so it runs offline with no API calls.

Usage:
    python -m src.evaluate                    # evaluates results/extractions_default.json
    python -m src.evaluate --tag flash-lite
"""

from __future__ import annotations

import argparse
import json
import re
import statistics
import sys
from pathlib import Path
from typing import Any

# Windows consoles default to cp1252, which cannot encode the characters used in
# these tables. Without this, piping output to a file raises UnicodeEncodeError on
# a machine where the report itself is perfectly fine.
if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

from src.schema import FIELDS

ROOT = Path(__file__).resolve().parent.parent
DATASET = ROOT / "data" / "labeled_dataset.json"
RESULTS_DIR = ROOT / "results"

# Gemini API pricing, USD per 1M tokens. These are NOT measured by this project --
# they are published list prices and must be re-checked before being quoted.
# Source and date recorded in the README so the number is auditable.
# Longest key wins when matching, so "gemini-3.5-flash-lite" is not matched by
# the "gemini-3.5-flash" entry.
PRICING: dict[str, dict[str, float]] = {
    "gemini-2.5-flash": {"input": 0.30, "output": 2.50},
    "gemini-2.5-flash-lite": {"input": 0.10, "output": 0.40},
    "gemini-3.6-flash": {"input": 1.50, "output": 7.50},
    "gemini-3.5-flash": {"input": 1.50, "output": 9.00},
    "gemini-3.5-flash-lite": {"input": 0.30, "output": 2.50},
    "gemini-3.1-flash-lite": {"input": 0.25, "output": 1.50},
}

_WS = re.compile(r"\s+")


def normalize(value: Any) -> Any:
    """Canonical form for comparison.

    Strings are compared case-insensitively with collapsed whitespace. Everything
    else is compared exactly. Deliberately does NOT do fuzzy or synonym matching:
    a metric that quietly forgives near-misses cannot tell you whether the
    pipeline is safe to put in front of a catalog.
    """
    if value is None:
        return None
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return round(float(value), 4)
    if isinstance(value, str):
        return _WS.sub(" ", value.strip().lower())
    return value


def is_infrastructure_failure(result: dict[str, Any]) -> bool:
    """True when a record never actually reached the model.

    Rate limits and open circuit breakers are availability events, not model
    mistakes. Scoring them as wrong answers would understate model quality, and
    silently dropping them would hide that the run was incomplete. They are
    excluded from the accuracy denominators and reported separately instead.

    Two signals, because they catch different things:

    1. An explicit rate-limit / circuit-breaker error string.
    2. A response that consumed **zero tokens** and returned in **under 100 ms**.
       When Continuum's circuit breaker is open it rejects the call locally and
       reports a generic "no structured_output returned" with no error code at
       all -- observed at 2-5 ms against a normal 6-21 s. Matching on the error
       text alone would silently score those as model mistakes.

    The token check is what keeps this honest in the other direction too: a
    record that burned 3,046 tokens over 21 s and still returned nothing DID
    reach the model, and is counted as a real failure.
    """
    error = result.get("error")
    if not error:
        return False
    markers = ("429", "LLM_RATE_LIMIT", "RESOURCE_EXHAUSTED", "Circuit breaker", "quota")
    if any(m in error for m in markers):
        return True
    return result["usage"]["total_tokens"] == 0 and result["latency_ms"] < 100


def evaluate(tag: str) -> dict[str, Any]:
    dataset = {r["id"]: r for r in json.loads(DATASET.read_text(encoding="utf-8"))}
    payload = json.loads((RESULTS_DIR / f"extractions_{tag}.json").read_text(encoding="utf-8"))
    results = payload["results"]

    field_correct = {f: 0 for f in FIELDS}
    field_total = {f: 0 for f in FIELDS}
    exact_records = 0
    schema_valid = 0
    latencies: list[float] = []
    prompt_tokens = completion_tokens = total_tokens_reported = 0
    mistakes: list[dict[str, Any]] = []

    infra_failures: list[dict[str, Any]] = []

    for result in results:
        # A record that never reached the model is an availability event. It is
        # excluded from every accuracy denominator and reported on its own.
        if is_infrastructure_failure(result):
            infra_failures.append({"id": result["id"], "raw_text": result["raw_text"]})
            continue

        truth = dataset[result["id"]]["ground_truth"]
        prediction = result["prediction"]
        latencies.append(result["latency_ms"])
        prompt_tokens += result["usage"]["prompt_tokens"]
        completion_tokens += result["usage"]["completion_tokens"]
        total_tokens_reported += result["usage"]["total_tokens"]

        if result["schema_valid"]:
            schema_valid += 1

        record_wrong: list[dict[str, Any]] = []
        for field in FIELDS:
            field_total[field] += 1
            # A record that failed schema validation scores 0 on every field
            # rather than being dropped -- excluding failures would inflate
            # accuracy exactly where the pipeline is least trustworthy.
            got = normalize(prediction.get(field)) if prediction else None
            want = normalize(truth[field])
            if prediction is not None and got == want:
                field_correct[field] += 1
            else:
                record_wrong.append(
                    {
                        "field": field,
                        "expected": truth[field],
                        "got": prediction.get(field) if prediction else None,
                    }
                )

        if not record_wrong:
            exact_records += 1
        else:
            mistakes.append(
                {
                    "id": result["id"],
                    "raw_text": result["raw_text"],
                    "errors": record_wrong,
                    "schema_valid": result["schema_valid"],
                    "error": result["error"],
                }
            )

    n = len(results) - len(infra_failures)  # records actually scored
    model = payload.get("model", "")
    # Longest match first so "gemini-3.5-flash-lite" doesn't resolve to the
    # "gemini-3.5-flash" rates, which are 5x higher.
    rates = next(
        (PRICING[k] for k in sorted(PRICING, key=len, reverse=True) if k in model), None
    )
    # Gemini reports total_tokens > prompt + completion because reasoning
    # ("thinking") tokens are counted in the total and billed at the output rate.
    # Charging only `completion_tokens` would understate the real cost.
    billable_output = max(total_tokens_reported - prompt_tokens, completion_tokens)
    cost = None
    if rates:
        cost = (prompt_tokens / 1e6) * rates["input"] + (billable_output / 1e6) * rates["output"]

    quantiles = sorted(latencies)
    return {
        "tag": tag,
        "model": model,
        "record_count": n,
        "records_attempted": len(results),
        "records_scored": n,
        "infrastructure_failures": len(infra_failures),
        "infrastructure_failure_ids": [f["id"] for f in infra_failures],
        "schema_validity_rate": schema_valid / n if n else 0.0,
        "exact_record_accuracy": exact_records / n if n else 0.0,
        "field_accuracy": {
            f: (field_correct[f] / field_total[f] if field_total[f] else 0.0) for f in FIELDS
        },
        "mean_field_accuracy": (
            sum(field_correct.values()) / sum(field_total.values())
            if sum(field_total.values())
            else 0.0
        ),
        "latency_p50_ms": statistics.median(quantiles) if quantiles else 0.0,
        "latency_p95_ms": (
            quantiles[min(int(round(0.95 * (len(quantiles) - 1))), len(quantiles) - 1)]
            if quantiles
            else 0.0
        ),
        "prompt_tokens": prompt_tokens,
        "completion_tokens": completion_tokens,
        "reasoning_tokens": max(total_tokens_reported - prompt_tokens - completion_tokens, 0),
        "total_tokens": total_tokens_reported,
        "estimated_cost_usd": cost,
        "estimated_cost_per_1k_records_usd": (cost / n * 1000) if cost and n else None,
        "mistakes": mistakes,
    }


def to_markdown(report: dict[str, Any]) -> str:
    pct = lambda x: f"{x * 100:.1f}%"  # noqa: E731
    lines = [
        f"**Model:** `{report['model']}` · **Records scored:** {report['records_scored']}"
        f" of {report['records_attempted']} attempted",
        "",
        "| Metric | Result |",
        "|---|---|",]
    if report["infrastructure_failures"]:
        lines.append(
            f"| Excluded: rate-limit / availability failures | "
            f"{report['infrastructure_failures']} (never reached the model) |"
        )
    lines += [
        f"| Schema validity rate | {pct(report['schema_validity_rate'])} |",
        f"| Exact-record accuracy (all 8 fields correct) | {pct(report['exact_record_accuracy'])} |",
        f"| Mean field-level accuracy | {pct(report['mean_field_accuracy'])} |",
        f"| Latency p50 | {report['latency_p50_ms']:.0f} ms |",
        f"| Latency p95 | {report['latency_p95_ms']:.0f} ms |",
        f"| Total tokens | {report['total_tokens']:,} |",
    ]
    if report["estimated_cost_usd"] is not None:
        lines.append(f"| Estimated cost ({report['record_count']} records) | ${report['estimated_cost_usd']:.5f} |")
        lines.append(f"| Estimated cost per 1,000 records | ${report['estimated_cost_per_1k_records_usd']:.3f} |")
    lines += ["", "| Attribute | Accuracy |", "|---|---|"]
    for field, acc in sorted(report["field_accuracy"].items(), key=lambda kv: -kv[1]):
        lines.append(f"| `{field}` | {pct(acc)} |")
    return "\n".join(lines)


def main() -> None:
    parser = argparse.ArgumentParser(description="Evaluate cached extractions.")
    parser.add_argument("--tag", default="default")
    args = parser.parse_args()

    report = evaluate(args.tag)
    (RESULTS_DIR / f"eval_{args.tag}.json").write_text(
        json.dumps(report, indent=2), encoding="utf-8"
    )
    markdown = to_markdown(report)
    (RESULTS_DIR / f"eval_{args.tag}.md").write_text(markdown, encoding="utf-8")

    print(markdown)
    print(f"\n--- {len(report['mistakes'])} imperfect records ---")
    for m in report["mistakes"][:15]:
        errs = ", ".join(
            f"{e['field']}: expected {e['expected']!r}, got {e['got']!r}" for e in m["errors"]
        )
        print(f"  #{m['id']} {m['raw_text']}\n      {errs}")


if __name__ == "__main__":
    main()
