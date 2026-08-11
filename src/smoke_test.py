"""Connectivity gate. Run this before the batch job.

Verifies three things independently, so a failure tells you which one broke:
  1. Continuum imports and the settings load (no Docker services required).
  2. A plain agent call reaches Gemini and comes back.
  3. `output_schema` produces a validated ProductAttributes instance.

Usage:  python -m src.smoke_test
"""

from __future__ import annotations

import asyncio
import os
import sys

from src.schema import ProductAttributes


async def main() -> int:
    print("1. importing continuum ...", flush=True)
    try:
        from continuum.agent import AgentRunner, BaseAgent
    except Exception as exc:  # noqa: BLE001
        print(f"   FAILED: {type(exc).__name__}: {exc}")
        return 1
    print("   ok")

    if not os.getenv("GEMINI_API_KEY"):
        print("\n   GEMINI_API_KEY is not set.")
        print("   Copy .env.example to .env and put your key in it, then re-run.")
        return 1
    print(f"2. GEMINI_API_KEY present (…{os.environ['GEMINI_API_KEY'][-4:]})")

    print("3. plain agent call ...", flush=True)
    runner = AgentRunner()
    try:
        hello = BaseAgent(name="smoke", instructions="Reply with exactly: pong", temperature=0)
        response = await runner.run(hello, "ping")
        print(f"   ok -> {str(response.content)[:60]!r}")
    except Exception as exc:  # noqa: BLE001
        print(f"   FAILED: {type(exc).__name__}: {exc}")
        return 1

    print("4. structured output ...", flush=True)
    try:
        typed = BaseAgent(
            name="smoke-structured",
            instructions="Extract product attributes from the title.",
            output_schema=ProductAttributes,
            temperature=0,
        )
        response = await runner.run(typed, "ORG BANANA 2LB")
        out = response.structured_output
        print(f"   raw structured_output type: {type(out).__name__}")
        validated = out if isinstance(out, ProductAttributes) else ProductAttributes.model_validate(out)
        print(f"   ok -> {validated.model_dump()}")
    except Exception as exc:  # noqa: BLE001
        print(f"   FAILED: {type(exc).__name__}: {exc}")
        return 1

    print("\nAll checks passed. Safe to run: python -m src.extract")
    return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
