"""Batch-extract structured product attributes with a Continuum agent.

Runs every record in the dataset through one `BaseAgent` configured with
`output_schema=ProductAttributes`, so Continuum validates each response against
the Pydantic model before handing it back. Results (including per-record latency
and token usage) are cached to results/extractions.json so the evaluation and the
demo both run fully offline afterwards.

Usage:
    python -m src.extract                      # default model, all records
    python -m src.extract --limit 3            # smoke test
    python -m src.extract --model gemini/gemini-2.5-flash-lite --tag flash-lite
"""

from __future__ import annotations

import argparse
import asyncio
import json
import re
import time
from pathlib import Path
from typing import Any

from continuum.agent import AgentRunner, BaseAgent

from src.schema import ProductAttributes

ROOT = Path(__file__).resolve().parent.parent
DATASET = ROOT / "data" / "labeled_dataset.json"
RESULTS_DIR = ROOT / "results"

# The labeling rules are given to the model verbatim so the task is well-posed.
# Every rule here has a matching rule in data/LABELING_RULES.md -- ground truth and
# prompt are held to the same spec, which is what makes the field-level scores
# measure extraction skill rather than spec ambiguity.
INSTRUCTIONS = """\
You normalize messy retail product titles into structured catalog attributes.

You will receive ONE raw product title, exactly as it appears in a retailer's feed:
inconsistent casing, abbreviations, units buried in the text, and missing fields.
Return the structured attributes. Follow these rules exactly.

brand
  The brand as commonly written (e.g. "Lay's", "Coca-Cola", "Campbell's").
  Restore normal casing and punctuation from shouty or squashed input
  ("LAYS" -> "Lay's", "Ben&Jerrys" -> "Ben & Jerry's").
  null if the title names no brand.

product_name
  The core product noun AS STATED, Title Cased, with the brand, size, pack count,
  variant and organic markers removed. Expand common retail abbreviations:
  TP -> Toothpaste, PB -> Peanut Butter, OJ -> Orange Juice, Deo -> Deodorant.
  Do not invent a noun that is not present, and do not substitute a more natural
  synonym for the noun that is present.

category
  Exactly one of: produce, dairy, bakery, beverages, snacks, pantry, frozen,
  household, personal_care, meat_seafood. Eggs are dairy.

size_value / size_unit
  The net content of a SINGLE unit, not the multipack total. In "6X330ML" the
  size is 330 ml and the pack count is 6.
  Allowed units only: g, kg, ml, l, oz, fl_oz, lb, ct.
  If the stated unit is outside that set (for example "PINT"), set BOTH
  size_value and size_unit to null. Do NOT convert it.
  If no size is stated at all, both are null.

pack_count
  Discrete units in a multipack: "3pk" -> 3, "12 CANS" -> 12, "6X330ML" -> 6,
  "42ct" -> 42, "6 rolls" -> 6, "DOZEN" -> 12.
  null for a single item.

variant
  The flavour, scent or variant descriptor as stated, Title Cased
  ("Cool Mint", "Old Fashioned", "No Pulp", "Free Run"). null if none.

is_organic
  true ONLY if the title explicitly says so (ORG, ORGANIC, Organics).
  Never infer it from the product type. "Free Run" and "Free From" are NOT organic.

Prefer null over a guess. A confidently wrong value is worse than an admitted gap.

Respond with the raw JSON object only. No markdown fences, no commentary before or
after it.
"""


def _coerce_usage(usage: Any) -> dict[str, int]:
    """Normalize Continuum's usage object into plain token counts.

    Defensive on purpose: usage may arrive as a pydantic model, a dataclass or a
    dict depending on provider, and a cost number built on a wrong assumption is
    worse than no cost number.
    """
    if usage is None:
        return {"prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0}
    if not isinstance(usage, dict):
        usage = (
            usage.model_dump()
            if hasattr(usage, "model_dump")
            else getattr(usage, "__dict__", {}) or {}
        )

    def pick(*names: str) -> int:
        for n in names:
            v = usage.get(n)
            if isinstance(v, (int, float)):
                return int(v)
        return 0

    prompt = pick("prompt_tokens", "input_tokens", "promptTokens", "inputTokens")
    completion = pick("completion_tokens", "output_tokens", "completionTokens", "outputTokens")
    total = pick("total_tokens", "totalTokens") or (prompt + completion)
    return {"prompt_tokens": prompt, "completion_tokens": completion, "total_tokens": total}


def _retry_after_seconds(message: str) -> float | None:
    """Pull the provider's own suggested wait out of a 429 or breaker message.

    Honouring the server's number beats guessing at a backoff curve.
    """
    if "429" in message or "RATE_LIMIT" in message or "RESOURCE_EXHAUSTED" in message:
        m = re.search(r"[Pp]lease retry in ([\d.]+)s", message)
        if m:
            return float(m.group(1)) + 1.0
        m = re.search(r"'retryDelay': '(\d+)s'", message)
        if m:
            return float(m.group(1)) + 1.0
        return 20.0
    if "Circuit breaker" in message:
        m = re.search(r"Retry after ([\d.]+)s", message)
        return (float(m.group(1)) + 2.0) if m else 62.0
    return None


async def extract_one(
    runner: AgentRunner,
    agent: BaseAgent,
    record: dict[str, Any],
    max_attempts: int = 4,
) -> dict[str, Any]:
    """Run one record, retrying only on rate-limit / circuit-breaker conditions.

    Extraction errors are NOT retried -- a model that returned bad output would
    return bad output again, and silently retrying until something parses would
    quietly inflate the accuracy numbers this project exists to measure.
    """
    result: dict[str, Any] = {}
    for attempt in range(1, max_attempts + 1):
        result = await _attempt_once(runner, agent, record)
        if result["schema_valid"] or not result["error"]:
            return result
        wait = _retry_after_seconds(result["error"])
        if wait is None or attempt == max_attempts:
            return result
        print(f"         rate-limited, waiting {wait:.0f}s (attempt {attempt}/{max_attempts})")
        await asyncio.sleep(wait)
    return result


async def _attempt_once(
    runner: AgentRunner, agent: BaseAgent, record: dict[str, Any]
) -> dict[str, Any]:
    """One attempt. Never raises -- a failure is data, not a crash."""
    started = time.perf_counter()
    try:
        response = await runner.run(agent, record["raw_text"])
        elapsed_ms = (time.perf_counter() - started) * 1000.0

        structured = response.structured_output
        if structured is None:
            return {
                "id": record["id"],
                "raw_text": record["raw_text"],
                "prediction": None,
                "schema_valid": False,
                "error": "no structured_output returned",
                "latency_ms": elapsed_ms,
                "usage": _coerce_usage(getattr(response, "usage", None)),
            }

        if isinstance(structured, ProductAttributes):
            prediction = structured.model_dump()
        else:
            # Validate explicitly if the runner handed back a plain dict, so
            # schema-validity is something we verified rather than assumed.
            prediction = ProductAttributes.model_validate(structured).model_dump()

        return {
            "id": record["id"],
            "raw_text": record["raw_text"],
            "prediction": prediction,
            "schema_valid": True,
            "error": None,
            "latency_ms": elapsed_ms,
            "usage": _coerce_usage(getattr(response, "usage", None)),
        }
    except Exception as exc:  # noqa: BLE001 -- failures are recorded, not swallowed
        return {
            "id": record["id"],
            "raw_text": record["raw_text"],
            "prediction": None,
            "schema_valid": False,
            "error": f"{type(exc).__name__}: {exc}",
            "latency_ms": (time.perf_counter() - started) * 1000.0,
            "usage": {"prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0},
        }


async def main() -> None:
    parser = argparse.ArgumentParser(description="Extract product attributes via Continuum.")
    parser.add_argument("--model", default=None, help="Override DEFAULT_LLM_MODEL.")
    parser.add_argument("--limit", type=int, default=None, help="Only process the first N records.")
    parser.add_argument(
        "--ids",
        default=None,
        help="Comma-separated record ids, for running a fixed stratified subset.",
    )
    parser.add_argument("--tag", default="default", help="Filename tag for the results file.")
    parser.add_argument(
        "--delay",
        type=float,
        default=26.0,
        help=(
            "Seconds between record starts. The Gemini free tier allows 5 requests/min "
            "per model, and one record can cost more than one call, so the default paces "
            "well under that ceiling. Lower it on a paid key."
        ),
    )
    args = parser.parse_args()

    records = json.loads(DATASET.read_text(encoding="utf-8"))
    if args.ids:
        # Preserve the order given on the command line, not dataset order: the
        # subset is listed most-diagnostic-first so that if a quota cutoff
        # truncates the run, the records we keep are the ones that probe the
        # hardest behaviours.
        wanted = [int(x) for x in args.ids.split(",") if x.strip()]
        by_id = {r["id"]: r for r in records}
        records = [by_id[i] for i in wanted if i in by_id]
    if args.limit:
        records = records[: args.limit]

    agent_kwargs: dict[str, Any] = {
        "name": "shelfsense-extractor",
        "instructions": INSTRUCTIONS,
        "output_schema": ProductAttributes,
        "temperature": 0,
    }
    if args.model:
        agent_kwargs["model"] = args.model

    agent = BaseAgent(**agent_kwargs)
    runner = AgentRunner()

    # Sequential on purpose: concurrent requests contend and would inflate the
    # p95 latency we report. 40 records is cheap enough that honest timing wins.
    results = []
    for i, record in enumerate(records, 1):
        # Pace requests to stay under the provider's per-minute ceiling. The sleep
        # sits outside the timed section, so it never contaminates the latency
        # numbers -- those measure the API call only.
        if i > 1 and args.delay > 0:
            await asyncio.sleep(args.delay)

        result = await extract_one(runner, agent, record)
        results.append(result)
        status = "ok " if result["schema_valid"] else "FAIL"
        print(
            f"[{i:>2}/{len(records)}] {status} {result['latency_ms']:>7.0f}ms  "
            f"{record['raw_text'][:44]}",
            flush=True,
        )
        if result["error"]:
            print(f"         -> {result['error'][:120]}")

    RESULTS_DIR.mkdir(exist_ok=True)
    out = RESULTS_DIR / f"extractions_{args.tag}.json"
    payload = {
        "model": args.model or "(settings default)",
        "record_count": len(results),
        "results": results,
    }
    out.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    print(f"\nWrote {out.relative_to(ROOT)}")


if __name__ == "__main__":
    asyncio.run(main())
