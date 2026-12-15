# Campaign budget agent

Use Python 3.11 or later with the standard library. Tested on Python 3.13.
Extract this archive into code/ alongside the original dataset/ in the challenge checkout.
Run from the checkout root.

    python code/main.py

This generates output.csv directly and replaces per-case JSON in code/traces.
For validation and reports run

    python code/samples.py
    python -m unittest discover -s code
    python code/evaluation/main.py

The sample check compares placement amounts and available primary and secondary
values against all 37 examples. It does not grade prose.

## Evidence-first decisions

The command above is the offline baseline. With a configured free Gemini project,
a live sample uses the following command from the repository root.

    python code/live_samples.py --gemini --case case_02

The sample runner writes a timestamped directory under tmp/live-samples.
Inspect the case trace for rounds, context, reply, actions and calculations.
The summary includes architecture, decision_errors, fallback, prose_fallback,
skipped rounds and provider usage. Media calls are tracked separately.

Cached VLM preprocessing runs before case retrieval. Python loads the matching
brief, all case scopes and visible deliveries, then peer context. It reconstructs
confirmed outcomes and secondary rates, preserves excluded audiences and
pending values, and supplies placement summaries, delivery definitions, test
arms, ad copy, limits and media excerpts. Optional full media descriptions,
video metrics and peer details may be omitted for space. Inspect
omitted_observations before relying on the coverage of an answer.

The model receives a reference allocation computed under standard rules.
It can choose different placements, reduce amounts or withhold funds.
It returns allocations_json, rationale, evidence_refs_json, comparisons_json
and creative_recommendations_json in one decision. Python derives the balance
and decision_metrics_json. The active path does not generate execution plans.
The older plan language and executor remain available for historical tests.

### Validation and corrections

Python checks the proposed amounts against the case, eligibility, settlement,
caps, budget and effective clearance rules. For a gated booking, the model
must include clearances with delivery IDs and exact evidence from each asset.
Original-time video intervals must match the served window. Recognized quoted
constraints are checked against existing rules. Unrecognized financial terms
and client-specific restrictions still need semantic review. Test feasibility
is recomputed using the actual remaining balance when a test is proposed.

A failed response gets at most one correction with the previous answer and
error, subject to PLANNING_TOKEN_BUDGET (default 16000). Input admission uses
an estimate. Each decision requests at most 2048 output tokens. Once a booking
is verified, a prose correction cannot change it. Unusable prose falls back
to a cited template. Without a valid booking the fallback holds all funds.
Provider interruptions can pause a run. The independent evaluator runs
separately and cannot change spending.

### Network-free benchmark

    python code/benchmark.py

This uses scripted replies accepting the reference allocation. It checks
placement amounts, balances, metric values and source replay on worked cases.
It cannot establish live model accuracy, semantic coverage or actual usage.

## Decision routing and diagnostics

The decision model writes both the recommendation and its explanation.
Separate explanation model settings do not route this combined call.
Inspect the calls array for finish reasons, token counts and cache reuse.

## Amazon Bedrock pilot

Use the Bedrock Runtime Converse API with a Bedrock bearer token. The US
inference profile can route across US regions. The identity needs model
invocation permissions. Configure these names in the repository root .env
or process environment. Process values take precedence. Replace the placeholder
locally and keep the file out of Git and submission archives.

```dotenv
MODEL_PROVIDER=bedrock
AWS_BEARER_TOKEN_BEDROCK=REPLACE_LOCALLY
AWS_REGION=us-east-1
BEDROCK_MODEL=us.amazon.nova-2-lite-v1:0
```

For Sydney replace both region and model in the example above.

```dotenv
AWS_REGION=ap-southeast-2
BEDROCK_MODEL=global.amazon.nova-2-lite-v1:0
```

The [AWS Nova 2 Lite region table](https://docs.aws.amazon.com/bedrock/latest/userguide/model-card-amazon-nova-2-lite.html)
lists only global inference for Sydney. Requests enter through Sydney but may
be processed outside Australia. The client requires explicit global selection.
Use credentials valid in Sydney. The local spend estimate uses the same
reference rates as the US pilot. Verify pricing for your routing profile.

Preview without credentials or network access

    python code/live_samples.py --case case_14

Explicitly paid single-case pilot

    python code/live_samples.py --case case_14 --bedrock --allow-paid

Only the explicit flags enable live Bedrock use. The same pair is supported
by main.py and evaluation/main.py. Use a text-only pilot first. The integration
supports text and images. Uncached MP4 files stop processing because the
selected model cannot verify soundtrack content. Full media runs require
preexisting verified audiovisual descriptions, and direct MP4 inspection
also requires a separate provider. A run can incur costs before encountering
an unsupported asset. No automatic provider fallback occurs.

The optional BEDROCK_MAX_USD setting defaults to 0.10 per process. Before
each inference the client stops if previously reported estimates have reached
the threshold. This is not a billing cap. A request can overshoot, restarts
reset the counter, and missing usage can undercount charges. Estimates assume
USD 0.30 input and 2.50 output per million tokens for US Nova 2 Lite.
Confirm pricing and quotas in your AWS account. The case summary excludes
preprocessing and standalone evaluation. Check media_calls.json separately.
The client retries 429 and 503 twice with backoff. A 403 can indicate an
expired credential, region mismatch or missing invocation permissions.

## Optional OpenRouter run

Create .env beside the repository README, one KEY=value per line. Use
OPENROUTER_API_KEY, VLM_MODEL, LLM_MODEL and optionally EVALUATOR_MODEL
(defaults to LLM_MODEL) and MAX_RETRIES (default 5, maximum 10).
Process environment values override file entries. Requests are serial.
MAX_CONCURRENT_REQUESTS does not enable parallelism.

Optional pacing settings in the root .env have these defaults.

    BATCH_SIZE=5
    BATCH_PAUSE_SECONDS=10
    REQUESTS_PER_MINUTE=15

Each accepts an integer from 1 to 3600. A batch counts HTTP attempts,
including retries, across all stages in one process. Each request keeps its
own payload and trace. Starts are spaced evenly under a rolling minute cap.
After a batch finishes the client waits before starting another. A longer
Retry-After or backoff takes precedence. Run one process per key at a time.
This does not enforce provider token limits or daily quotas.

 Only --openrouter
loads these settings. Keep .env out of archives and Git.

    python code/main.py --openrouter
    python code/evaluation/main.py --openrouter

These commands send data externally and can incur charges. Use a key with a
spending limit. The first command runs all cases and overwrites output and
traces. Run the second only after the first succeeds. Usage costs come from
OpenRouter responses. Cached media is shared between providers. Interrupted
runs can leave incomplete usage records. Rate limits and selected server
errors retry with backoff, subject to the retry limit. No paid run was used
to test this integration.

## Gemini pilot and resume

Run from the repository root. The first command is an offline preview.
The second sends campaign data to Google and uses the project quota.

    python code/live_samples.py --case case_14
    python code/live_samples.py --gemini --case case_14

The sample summary and trace go under tmp/live-samples/<timestamp>/.
The scored commands are python code/main.py --gemini and then
python code/evaluation/main.py --gemini. These overwrite scored artifacts.
Only the scored evaluator runs the independent post-run judge.

With --gemini the client reads supported names from the root .env and
applies process environment overrides. Keep the API key local.

```dotenv
MODEL_PROVIDER=gemini
GEMINI_API_KEY=REPLACE_LOCALLY
GEMINI_MODEL=gemini-3.5-flash-lite
GEMINI_VIDEO_MODEL=gemini-3.5-flash-lite
GEMINI_EXPLANATION_MODEL=gemini-3.5-flash-lite
GEMINI_EVALUATOR_MODEL=gemini-3.5-flash-lite
GEMINI_RPM=12
GEMINI_TPM=200000
GEMINI_RPD=450
GEMINI_INPUT_USD_PER_MILLION=0
GEMINI_OUTPUT_USD_PER_MILLION=0
```

Confirm the project's actual billing tier and active limits in AI Studio.
Without --allow-paid only gemini-3.5-flash-lite and gemini-3.8-flash with
zero configured rates are accepted. This cannot detect a billing-enabled
project. Zero rates affect estimates only. Never use them to infer free usage.
The rates are shared across routes. Quotas are counted per model. The example
assumes Flash-Lite is primary. Lower the primary limits if switching models.

GEMINI_THINKING_LEVEL optionally selects minimal, low, medium or high on
compatible models. Leave it unset for provider defaults. It overrides
GEMINI_EXPLANATION_THINKING_BUDGET. For the optional last decision round
set GEMINI_ESCALATION_MODEL=gemini-3.8-flash. This does not increase the
three-round cap or bypass daily exhaustion. All nonprimary models use
GEMINI_ESCALATION_RPM, GEMINI_ESCALATION_TPM and GEMINI_ESCALATION_RPD
with defaults 4, 200000 and 18, respectively.

### Local state and interruption

Run one process at a time. tmp/gemini/usage.sqlite records attempts,
cooldowns, status and reported token totals. It is shared across sample
and scored commands. Calls outside this checkout are invisible. Starts are
paced evenly, with rolling minute request and input-token limits. Before
inference the ledger reserves the text byte length plus overhead and an
estimate for each image or video. Provider counts replace the estimate
after the response. These estimates cannot guarantee the remote quota.

Transient 429 and selected 5xx responses retry up to three times with
backoff, jitter and numeric retry hints. Daily exhaustion, a long cooldown
or a terminal provider failure pauses execution. Rerun the same command
after resolving the issue. Daily counters follow Pacific midnight.
No background job or automatic billing upgrade is started.

Local checkpoints under tmp/gemini preserve filtered model responses per
exact request, including evaluator responses. Completed plans are checked
against source replay and decision verification before reuse. Changed inputs,
model configuration or code can invalidate a plan. An interrupted case can
replay prior successful responses and continue. Media descriptions retain
their own content-hash cache. Keep all local state private.

model_calls and token totals include restored work for the logical run.
new_model_calls and resumed_calls distinguish fresh responses from reused
ones. HTTP retries are counted in the ledger. To deliberately request fresh
planning and evaluation, set GEMINI_RUN_ID to a new nonsecret label. Use
the same label for subsequent resumes. This preserves quota counters and
existing media descriptions.

## Decision rules

SQLite connections are read-only. The request sets the cutoff and eligibility.
Use the latest visible cumulative report for the requested event and metric.
Do not add corrected snapshots. Missing values and pending windows cannot pass.
Use only limits reported and effective by the cutoff. No sample distinguishes
future effectiveness, so a later clearance is never applied early.
Zero remaining capacity blocks funding. The positive-capacity worked example
uses the signed dollar ceiling directly, so positive unit counts are not dollars.

Ordinary placements rank by outcomes per dollar, supported whole outcomes,
or net contribution per dollar. Net contribution is qualifying count times
unit contribution after incentives less media spend. Whole reservation requests
use projected whole counts and require an indivisible booking. Scope caps
are shared. Dated cross-ad limits and explicit minimum counts further restrict
spend. Unused funds remain available. Suggested tests do not consume rollout funds.

Completed comparison rows group by test and arm. Offline findings describe
observed outcomes and flag assignment concerns. They do not establish causation.
Gemini can review designs, propose edits and assess creative clearance.
Peer data is context only. The evaluator checks source replay, CSV structure,
decision replay, caps, citations and secondary arithmetic. It reports REVIEW
when semantic review remains outstanding. Replay shares calculation code with
the planner, so correlated errors are possible.

## Limitations of the bundled run

This is an offline baseline. No visual descriptions or model verdicts are
included. The parser handles selected wording patterns. It cannot reliably
interpret arbitrary exclusions, audit definitions, bounds, forecasts, comparisons
or test calendars. It withholds recognized placements requiring media approval.
Generic test proposals and templated explanations require review. The numeric
prose filter in model mode checks number membership, not attribution. Review
case traces before relying on results. Inspect all archives separately before upload.
