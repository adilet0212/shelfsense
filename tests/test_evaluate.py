"""Tests for the evaluation harness.

The eval is the part of this project whose output gets quoted, so it is the part
that most needs to be wrong-proof. A scoring bug does not crash -- it silently
produces a plausible number, which is the worst possible failure mode for a
measurement tool.

These require no API key and no network.

    pip install -r requirements-dev.txt
    pytest -q
"""

from __future__ import annotations

import pytest

from src.evaluate import evaluate, is_infrastructure_failure, normalize
from src.schema import FIELDS


# --------------------------------------------------------------------------
# normalize(): what counts as "the same answer"
# --------------------------------------------------------------------------


@pytest.mark.parametrize(
    "left,right",
    [
        ("Colgate", "colgate"),  # case-insensitive
        ("Greek  Yogurt", "greek yogurt"),  # whitespace collapsed
        ("  Mint  ", "mint"),  # trimmed
        (2, 2.0),  # int/float equivalent
        (355, 355.0),
    ],
)
def test_normalize_treats_these_as_equal(left, right):
    assert normalize(left) == normalize(right)


@pytest.mark.parametrize(
    "left,right",
    [
        ("personal_care", "household"),  # different categories
        ("ml", "l"),  # unit confusion must NOT be forgiven
        (355, 355.5),
        (None, "Mint"),  # abstention vs a guess
        ("Mint", None),
        (True, False),
    ],
)
def test_normalize_keeps_these_distinct(left, right):
    assert normalize(left) != normalize(right)


def test_normalize_does_not_do_fuzzy_matching():
    """Near-misses must stay wrong.

    A metric that forgives 'Coca Cola' vs 'Coca-Cola' cannot tell you whether the
    output is safe to write into a catalog.
    """
    assert normalize("Coca Cola") != normalize("Coca-Cola")
    assert normalize("Lays") != normalize("Lay's")


def test_normalize_preserves_false_versus_none():
    """is_organic=False and is_organic=None are different claims."""
    assert normalize(False) != normalize(None)


# --------------------------------------------------------------------------
# is_infrastructure_failure(): availability vs model quality
# --------------------------------------------------------------------------


def _result(error=None, tokens=0, latency=5.0):
    return {
        "error": error,
        "latency_ms": latency,
        "usage": {"prompt_tokens": 0, "completion_tokens": 0, "total_tokens": tokens},
    }


def test_success_is_never_an_infrastructure_failure():
    assert not is_infrastructure_failure(_result(error=None, tokens=444, latency=3000))


def test_explicit_rate_limit_is_infrastructure():
    assert is_infrastructure_failure(_result(error="Error code: 429 - RESOURCE_EXHAUSTED"))


def test_open_circuit_breaker_is_infrastructure():
    assert is_infrastructure_failure(_result(error="Circuit breaker is open. Retry after 59.9s"))


def test_generic_error_with_zero_tokens_and_instant_return_is_infrastructure():
    """The case that actually bit us.

    When Continuum's breaker is open it reports a generic message with no error
    code. Matching on error text alone scored six availability failures as model
    mistakes.
    """
    assert is_infrastructure_failure(
        _result(error="no structured_output returned", tokens=0, latency=2.3)
    )


def test_real_model_failure_is_not_excused_as_infrastructure():
    """The other direction, and the one that protects honesty.

    Record 4 burned 3,046 tokens over 21 seconds and still returned nothing. It
    reached the model, so it must be scored as a genuine failure.
    """
    assert not is_infrastructure_failure(
        _result(error="no structured_output returned", tokens=3046, latency=21432.8)
    )


# --------------------------------------------------------------------------
# evaluate(): end-to-end against a fixture with hand-computed answers
# --------------------------------------------------------------------------


@pytest.fixture(scope="module")
def selftest_report():
    return evaluate("selftest")


def test_selftest_reproduces_hand_computed_values(selftest_report):
    """The fixture is 1 perfect record, 1 single-field error, 1 total failure.

    By hand: 15 of 24 field comparisons correct = 62.5%; 2 of 3 schema-valid;
    1 of 3 records perfect.
    """
    r = selftest_report
    assert r["records_scored"] == 3
    assert r["schema_validity_rate"] == pytest.approx(2 / 3)
    assert r["exact_record_accuracy"] == pytest.approx(1 / 3)
    assert r["mean_field_accuracy"] == pytest.approx(15 / 24)


def test_selftest_category_is_the_only_degraded_field(selftest_report):
    """Record 2 misses category only; record 3 fails everything."""
    acc = selftest_report["field_accuracy"]
    assert acc["category"] == pytest.approx(1 / 3)
    for field in FIELDS:
        if field != "category":
            assert acc[field] == pytest.approx(2 / 3), field


def test_failed_record_scores_zero_on_every_field_rather_than_being_dropped(selftest_report):
    """Excluding failures would inflate accuracy where the pipeline is weakest."""
    assert selftest_report["records_scored"] == 3
    assert selftest_report["infrastructure_failures"] == 0


def test_latency_quantiles(selftest_report):
    assert selftest_report["latency_p50_ms"] == pytest.approx(200.0)
    assert selftest_report["latency_p95_ms"] == pytest.approx(300.0)


def test_cost_is_omitted_for_an_unknown_model(selftest_report):
    """Never invent a price for a model that isn't in the pricing table."""
    assert selftest_report["estimated_cost_usd"] is None
