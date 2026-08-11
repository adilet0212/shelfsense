# ShelfSense

Turns messy retail product titles into clean, schema-validated catalog attributes —
and measures how often it actually gets them right, attribute by attribute.

Built on [Continuum](https://github.com/shyftlabs/continuum), ShyftLabs' open-source
agent runtime.

---

## Why I built this

ShyftLabs' retail use cases start with *"structures raw data into detailed product
attributes."* That is the unglamorous problem underneath everything else — you cannot
optimize a product mix or match a competitor's price if the catalog says `ORG BANANA 2LB`
and nothing else.

So I built the smallest honest version of that: an extraction agent on Continuum, and an
evaluation harness that tells me where it fails. The extraction is the easy half. The
measurement is the half that decides whether you could put it in front of a real catalog,
and it's the half most LLM demos skip.

## Results

Every number below is measured. Token counts and latencies come from the runs cached in
`results/`; the only quoted figures are the published per-token list prices.

### Headline: `gemini-3.5-flash-lite`, 21 records

| Metric | Result |
|---|---|
| Records scored | 21 of 21 attempted |
| Schema validity | 100.0% |
| Exact-record accuracy (all 8 fields) | 81.0% |
| Mean field-level accuracy | 95.8% |
| Latency p50 / p95 | 3,295 ms / 7,570 ms |
| Est. cost / 1,000 records | $0.312 |

| Attribute | Accuracy |
|---|---|
| `category` | 100.0% |
| `is_organic` | 100.0% |
| `brand` | 95.2% |
| `size_value` | 95.2% |
| `size_unit` | 95.2% |
| `pack_count` | 95.2% |
| `variant` | 95.2% |
| `product_name` | 90.5% |

**The errors cluster where my spec is ambiguous, not where the task is hard.** Four
records were imperfect, and three of the four are boundary disputes I created:

| Record | Expected | Got | Verdict |
|---|---|---|---|
| `Tide Pods Original 42ct` | `pack_count: 42` | `size_value: 42, size_unit: ct` | My fault — `ct` is in the unit enum *and* there is a `pack_count` field |
| `campbells tomato soup condensed` | `Tomato Soup` / `Condensed` | `Soup` / `Tomato Condensed` | Where does the noun end and the variant begin? Spec doesn't say |
| `Activia Probiotic Yogurt Vanilla` | `Probiotic Yogurt` | `Yogurt` | Same boundary question |
| `PC Organics Apple Juice 1L x4` | `PC Organics` | `PC` | Genuinely debatable sub-brand |

Meanwhile the fields with crisp definitions are perfect: **`category` 100%, `is_organic`
100%** — including every negation trap (`Free Run` and `Free From` are health-coded but
not organic, and none were misread). `product_name` is the weakest field at 90.5%, which
is exactly what the grading rules predicted for strict exact match on free text.

That is the eval doing its job: on this sample it is now measuring the fuzziness of my
own schema more than the model's capability. The next iteration is a spec fix — forbid
`ct` as a size unit, and define the noun/variant boundary explicitly — not a better prompt.

### Accuracy vs cost: two models, same 11 records

The comparison below is held to the 11 records **both** models completed, so the two
columns describe identical work. (`gemini-3.6-flash` could not be extended to 21: it is a
different daily quota bucket, and it is the expensive model in this pairing anyway.)

| Metric | `gemini-3.6-flash` | `gemini-3.5-flash-lite` |
|---|---|---|
| Records scored | 11 | 11 |
| Schema validity | 90.9% | **100.0%** |
| Exact-record accuracy (all 8 fields) | **90.9%** | 81.8% |
| Mean field-level accuracy | 90.9% | **95.5%** |
| Latency p50 | 8,398 ms | **3,299 ms** |
| Latency p95 | 21,433 ms | **7,580 ms** |
| Total tokens | 13,705 | **4,979** |
| Est. cost / 1,000 records | $7.099 | **$0.308** |

**The cheap model is 23x cheaper, 2.5x faster, and more accurate on mean field
accuracy.** On this task there is no accuracy-for-cost tradeoff to make — which is
precisely the kind of thing you only find out by measuring, and precisely the input
Continuum's Smart Inference routing needs in order to be more than a guess.

| Attribute | `gemini-3.6-flash` | `gemini-3.5-flash-lite` | Δ |
|---|---|---|---|
| `product_name` | 90.9% | 100.0% | +9.1 |
| `category` | 90.9% | 100.0% | +9.1 |
| `variant` | 90.9% | 100.0% | +9.1 |
| `is_organic` | 90.9% | 100.0% | +9.1 |
| `brand` | 90.9% | 90.9% | +0.0 |
| `size_value` | 90.9% | 90.9% | +0.0 |
| `size_unit` | 90.9% | 90.9% | +0.0 |
| `pack_count` | 90.9% | 90.9% | +0.0 |

### How to read these numbers honestly

**The samples are small: 21 records for the headline, 11 for the head-to-head.** That
is a free-tier quota ceiling (~20 requests/day/model, and one record costs more than one
request), not a design choice. The 21-record sample was collected across two runs of the
same model, prompt and schema — `src/merge_runs.py` performs that merge and refuses to
combine runs from different models or to double-count a record id. Percentages still move
in ~5-point steps at n=21, so treat them as directional. The dataset and harness run on
all 40 records unchanged; the binding constraint is API budget, not code.

**The two accuracy metrics disagree, and that disagreement is the actual finding.**
`gemini-3.6-flash` wins exact-record accuracy while losing mean field accuracy,
because the two models fail in completely different shapes:

- **`gemini-3.6-flash`: 10 flawless records and 1 total failure.** Record 4
  (`COCA COLA 12 CANS 355ML EACH`) burned **3,046 tokens over 21.4 seconds and
  returned nothing at all** — not a rate limit, a genuine failure to produce output.
  That single record is why every one of its per-field scores is an identical 90.9%:
  it is the same one record missing from all eight columns, not eight independent
  measurements that happened to coincide.
- **`gemini-3.5-flash-lite`: 9 flawless records and 2 single-field slips**, with no
  catastrophic failures and 100% schema validity.

For a catalog pipeline that difference matters more than the headline average. A
record that returns nothing is visible and retryable; a record that returns a
confident wrong unit is neither.

**Both of the cheap model's errors are arguably my spec's fault, not the model's:**

- Record 9, `Tide Pods Original 42ct` — it returned `size_value: 42, size_unit: "ct"`
  where ground truth says `pack_count: 42`. That is a defensible reading, and the
  ambiguity is mine: I allowed `ct` in the unit enum *and* defined a separate
  `pack_count` field, so `42ct` has two legitimate homes. A v2 schema should forbid
  `ct` as a size unit outright.
- Record 19, `PC Organics Apple Juice 1L x4` — it returned brand `PC` where ground
  truth says `PC Organics`. Genuinely debatable.

Which makes 95.5% closer to a floor than a ceiling for that model. I am reporting it
as measured rather than relabeling the ground truth after seeing the output, because
adjusting the answer key to flatter a result is how evaluations start lying.

---

## What it does

Takes a raw title as it appears in a retailer's feed — inconsistent casing, buried units,
abbreviations, missing fields — and returns eight validated attributes:

```
"Colgate TP 3pk Mint"
    -> brand: "Colgate", product_name: "Toothpaste", category: "personal_care",
       size_value: null, size_unit: null, pack_count: 3, variant: "Mint",
       is_organic: false
```

The schema is a Pydantic model handed to Continuum via `BaseAgent(output_schema=...)`, so
the framework validates every response before returning it. Anything that fails validation
is recorded as a schema failure rather than silently coerced into something plausible.

---

## How the evaluation works

Three things get measured, and they answer different questions.

**1. Schema validity rate** — did it return well-formed, type-correct data at all?
This is table stakes and it is *not* a quality metric. A model can score 100% here while
being wrong about everything.

**2. Field-level attribute accuracy** — the metric that actually matters, and the reason
this project exists. Each of the eight attributes is scored independently against a
hand-labeled ground-truth set. This is deliberately domain-specific: a wrong `size_unit`
is a mispriced shelf label, while a wrong `variant` is cosmetic. A single aggregate score
would average those together and hide it.

**3. Operational cost** — p50/p95 latency and estimated token cost per record, because
"accurate" without "affordable at a million SKUs" is not a usable answer.

### Grading rules, stated up front

- Comparison is **normalized exact match** (lowercase, whitespace-collapsed). No fuzzy
  matching and no synonym credit. A metric that quietly forgives near-misses cannot tell
  you whether the pipeline is safe to ship.
- A record that fails schema validation scores **zero on all eight fields** rather than
  being excluded. Dropping failures would inflate accuracy precisely where the pipeline is
  least trustworthy.
- `product_name` is free text graded on strict exact match, so its score should be read as
  a **floor, not a ceiling**. It is reported separately rather than averaged away.
- Ground truth was labeled under a written policy ([`data/LABELING_RULES.md`](data/LABELING_RULES.md))
  and the model is given the same rules in its system prompt — so the scores measure
  extraction skill, not spec ambiguity.

### Deliberate difficulty in the dataset

The 40 records are hand-written and hand-labeled to probe specific failure modes rather
than to flatter the model:

- **Abstention.** Roughly a third of records are missing size, pack count, or variant. A
  model that hallucinates a plausible value instead of returning `null` is scored wrong.
- **Instruction-following over conversion.** `PINT` is outside the allowed unit set, and
  the spec says to return `null` rather than convert to millilitres.
- **Negation.** `Free Run` and `Free From` are health-coded but *not* organic. `is_organic`
  must come from the text, never inferred from product type.
- **Single-unit vs multipack.** In `6X330ML` the size is 330 ml and the pack count is 6.

### On Continuum's built-in evaluation — and why this task doesn't want it

Continuum ships an evaluation module: `EvaluatorAgent` (LLM-as-judge with configurable
criteria), `EvalCase`/`EvalResult` types, optional `DeepEvalEvaluator` and
`RagasEvaluator`, and a `LangfuseDatasetClient` for building golden datasets out of
production traces.

I read it and deliberately did not use it here, for a reason specific to this task:

**When you have discrete ground truth, an LLM judge is the worse instrument.** Asking a
model "is `size_unit: ml` correct?" costs a second inference call, adds latency, and
imports the judge's own error into the measurement — to answer a question that
`got == want` answers exactly, instantly, for free, and identically every time. LLM-as-judge
earns its cost on open-ended output where exact comparison is impossible: summaries,
tone, groundedness of free-form answers. Attribute extraction into a closed schema is
the opposite case.

The golden-dataset and regression-testing half of that module is genuinely the right
tool — but it is built around Langfuse traces and accumulated production history, and a
batch job written in one night has neither. That's where I'd pick it up: once this ran
against real traffic, `LangfuseDatasetClient` is how the 40 hand-labeled records become a
regression suite that survives prompt and model changes.

To be precise about what this project uses: Continuum's **agent core and schema-validated
structured output** do the extraction. The evaluation here is mine and deterministic. I did
not run their `EvaluatorAgent` or the deepeval/ragas integrations — not because I couldn't
reach them, but because an LLM judge would measure this task less accurately than exact
comparison does.

### Availability failures are not accuracy failures

Partway through, the Gemini free tier cut the run off — `429`, quota
`GenerateRequestsPerDayPerProjectPerModel-FreeTier`. Continuum's circuit breaker
opened and fast-failed the rest of the batch in ~2 ms each.

The tempting fix is to let those records score zero. That would be wrong, and
quietly so: a record that never reached the model tells you nothing about whether
the model would have got it right, and burying rate limits inside an accuracy
number turns an infrastructure problem into a fake quality problem. The evaluator
classifies them separately (`is_infrastructure_failure`), excludes them from every
accuracy denominator, and reports them as their own line. Schema-invalid responses
that *did* reach the model still score zero on all eight fields — those are real
failures.

That distinction is the difference between a metric you can act on and a number
that just looks like measurement.

### The eval harness is itself tested

`results/extractions_selftest.json` is a hand-built fixture with a known-correct answer
(one perfect record, one single-field error, one simulated failure). Running the evaluator
against it reproduces hand-computed values exactly — 62.5% mean field accuracy, 66.7%
schema validity, 33.3% exact-record. An evaluation you haven't verified is just a number
generator, so this runs without an API key:

```bash
python -m src.evaluate --tag selftest
```

---

## Running it

Requires **Python 3.13+** (Continuum's floor) and a Gemini API key.

**Windows (PowerShell):**

```powershell
py -3.13 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
copy .env.example .env         # then put your key on the GEMINI_API_KEY= line
.\.venv\Scripts\python.exe -m src.smoke_test
```

**macOS / Linux:**

```bash
python3.13 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env           # then put your key on the GEMINI_API_KEY= line
python -m src.smoke_test
```

Then run the pipeline (`python` below means the venv's interpreter — on Windows either
activate with `.\.venv\Scripts\Activate.ps1` or keep calling
`.\.venv\Scripts\python.exe` explicitly, which avoids PowerShell execution-policy
prompts):

```bash
python -m src.extract         # writes results/extractions_default.json
python -m src.evaluate --tag default
```

`src.smoke_test` checks four things separately — import, key present, a live agent call,
and schema-validated structured output — so a failure tells you which one broke. Calling
it with the system Python rather than the venv's is the most common trip-up; it surfaces
as `ModuleNotFoundError: No module named 'pydantic'`.

### Reproducing the reported numbers without an API key

Every result in this README replays from the cached runs in `results/`. No key, no
network, no Docker:

```bash
python -m src.compare --tags flash36 flash35lite
python -m src.evaluate --tag flash35lite
python -m src.evaluate --tag flash36
```

### Tests

The evaluator is the component whose output gets quoted, so it is the one most worth
testing — a scoring bug doesn't crash, it quietly emits a plausible number.

```bash
pip install -r requirements-dev.txt
pytest -q
```

23 tests, no API key required. They cover what counts as the same answer (case and
whitespace yes, fuzzy matching and unit confusion no), the availability-vs-model-failure
split in both directions, and an end-to-end check that the evaluator reproduces
hand-computed values on a fixture.

### If you are on a Gemini free-tier key

The free tier is metered per model, per project, per day — and the daily ceiling is
low enough to matter here (`GenerateRequestsPerDayPerProjectPerModel-FreeTier`), on
top of a 5 requests/minute cap. Continuum also retries internally, so one record can
cost more than one request against that budget.

Three settings exist because of this, and they are the difference between a run that
completes and a run that trips the circuit breaker:

```bash
python -m src.extract --delay 26 --ids "1,2,16,18,22,9,15,6,19,40,4,11,5,28,33,25,30,7"
```

- `--delay` paces record starts under the per-minute ceiling. The sleep sits outside
  the timed section, so it never contaminates the latency numbers.
- `--ids` runs a fixed stratified subset, **listed most-diagnostic-first** so a quota
  cutoff truncates the least informative records rather than arbitrary ones.
- `LLM_MAX_RETRIES=1` in `.env` makes the pacing logic in `extract.py` the single
  retry layer, with backoff read from the server's own suggested delay rather than a
  guessed curve.

**No Docker required.** Continuum's quickstart runs `continuum up` to start Redis, a
vector store and Langfuse — those back its memory, session and tracing subsystems. This
project is a stateless batch job that needs the agent core and structured output and none
of them, so `MEMORY_ENABLED`, `SESSION_ENABLED` and `LANGFUSE_ENABLED` are all `false` and
the containers never start. Reading the config carefully turned a multi-hour Docker setup
into a flag change.

Extraction results are cached to `results/`, so the evaluation and the demo replay offline
with no API calls.

---

## Notes and limitations

- **This was built in one night**, specifically for a ShyftLabs application. Continuum was
  new to me when I started; the design choices here come from reading the docs and source
  that evening, not from prior production experience with it.
- **40 records are labeled; 21 were scored on the headline model, 11 on both.** The Gemini
  free tier allows ~20 requests/day/model and Continuum spends more than one request per
  record, so the sample was capped by API budget rather than by the dataset or the code.
  Re-running the full 40 needs only a paid key and `--delay`; nothing in the harness changes.
- **The 21-record sample spans two runs** of the same model, prompt and schema, merged by
  `src/merge_runs.py`, which refuses to merge across models or to count a record twice.
  Splitting the sample was a quota workaround, not an experimental design.
- **The two-model comparison is held to the same 11 records**, with records lost to rate
  limits on either side excluded from both columns, so it describes identical work.
- **Single run, temperature 0.** No repeated-sampling variance measurement.
- **Latency is wall-clock**, measured around the full `AgentRunner.run()` call, so it
  includes framework overhead and not just provider time. Requests are sent sequentially;
  concurrent requests would contend and inflate the p95.
- **Cost is estimated**: measured token counts × published list prices. Token counts come
  from the runs; the prices are quoted, not measured — Gemini 3.6 Flash at $1.50/1M input
  and $7.50/1M output, Gemini 3.5 Flash-Lite at $0.30/1M input and $2.50/1M output, from
  [ai.google.dev/gemini-api/docs/pricing](https://ai.google.dev/gemini-api/docs/pricing),
  checked 2026-08-11.
- **Reasoning tokens are billed as output.** Gemini reports `total_tokens` greater than
  `prompt + completion` because thinking tokens sit in the total, so the evaluator charges
  `total - prompt` at the output rate. Billing only `completion_tokens` would have
  understated `gemini-3.6-flash` substantially — most of its 13,705 tokens were reasoning,
  which is the bulk of why it costs 23x more than the lite model for worse mean accuracy.

---

## Repository layout

```
data/
  labeled_dataset.json      40 raw titles + hand-labeled ground truth
  LABELING_RULES.md         the written labeling policy both sides are held to
src/
  schema.py                 Pydantic output schema (8 attributes, closed taxonomy)
  extract.py                Continuum agent + batch runner, caches results
  evaluate.py               field-level accuracy, schema validity, latency, cost
  compare.py                accuracy-vs-cost comparison across two models
  merge_runs.py             safely combines same-model runs split by daily quota
  smoke_test.py             connectivity gate
tests/
  test_evaluate.py          23 tests over the scoring logic, no API key needed
results/                    cached extractions + eval reports
```
