Comparison over the **11 records both models completed** (records lost to rate limits on either side are excluded from both, so the two columns describe the same work).

| Metric | `gemini/gemini-3.6-flash` | `gemini/gemini-3.5-flash-lite` |
|---|---|---|
| Records scored | 11 | 11 |
| Schema validity | 90.9% | 100.0% |
| Exact-record accuracy | 90.9% | 81.8% |
| Mean field accuracy | 90.9% | 95.5% |
| Latency p50 | 8398 ms | 3299 ms |
| Latency p95 | 21433 ms | 7580 ms |
| Total tokens | 13,705 | 4,979 |
| Est. cost / 1,000 records | $7.099 | $0.308 |

`gemini/gemini-3.5-flash-lite` is **23.0x cheaper** per record and is **also 4.5 points more accurate** than `gemini/gemini-3.6-flash` on mean field accuracy — there is no accuracy/cost tradeoff to make here.

| Attribute | `gemini/gemini-3.6-flash` | `gemini/gemini-3.5-flash-lite` | Δ |
|---|---|---|---|
| `brand` | 90.9% | 90.9% | +0.0 |
| `product_name` | 90.9% | 100.0% | +9.1 |
| `category` | 90.9% | 100.0% | +9.1 |
| `size_value` | 90.9% | 90.9% | +0.0 |
| `size_unit` | 90.9% | 90.9% | +0.0 |
| `pack_count` | 90.9% | 90.9% | +0.0 |
| `variant` | 90.9% | 100.0% | +9.1 |
| `is_organic` | 90.9% | 100.0% | +9.1 |