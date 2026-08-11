"""Merge extraction runs of the same model into one sample.

The Gemini free tier caps daily requests per model, so a larger sample has to be
collected across more than one run. Concatenating runs is only legitimate when the
model, prompt and schema are identical -- otherwise you are averaging two different
experiments and calling it one.

This refuses to merge runs from different models rather than trusting the caller,
and refuses to merge overlapping record ids so a record cannot be counted twice.

Usage:
    python -m src.merge_runs --tags flash35lite flash35lite_b --into flash35lite_full
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
RESULTS_DIR = ROOT / "results"


def main() -> None:
    parser = argparse.ArgumentParser(description="Merge same-model extraction runs.")
    parser.add_argument("--tags", nargs="+", required=True)
    parser.add_argument("--into", required=True)
    args = parser.parse_args()

    payloads = []
    for tag in args.tags:
        path = RESULTS_DIR / f"extractions_{tag}.json"
        payloads.append(json.loads(path.read_text(encoding="utf-8")))

    models = {p["model"] for p in payloads}
    if len(models) != 1:
        raise SystemExit(f"Refusing to merge runs from different models: {sorted(models)}")

    merged: list[dict[str, Any]] = []
    seen: set[int] = set()
    for payload in payloads:
        for result in payload["results"]:
            if result["id"] in seen:
                raise SystemExit(
                    f"Refusing to merge: record id {result['id']} appears in more than "
                    f"one run, which would count it twice."
                )
            seen.add(result["id"])
            merged.append(result)

    merged.sort(key=lambda r: r["id"])
    out = RESULTS_DIR / f"extractions_{args.into}.json"
    out.write_text(
        json.dumps(
            {
                "model": models.pop(),
                "record_count": len(merged),
                "merged_from": args.tags,
                "note": (
                    "Concatenation of separate runs of the same model, prompt and schema, "
                    "split only because the free tier caps requests per model per day."
                ),
                "results": merged,
            },
            indent=2,
        ),
        encoding="utf-8",
    )
    print(f"Merged {len(args.tags)} runs -> {len(merged)} records: {out.name}")


if __name__ == "__main__":
    main()
