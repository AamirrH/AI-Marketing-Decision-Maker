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

## Request-first planning

The plain main command above uses the offline baseline. To exercise the live
planner on one worked example with a configured free Gemini project, run

    python code/live_samples.py --gemini --case case_02

Cached media preprocessing runs separately. The first decision receives the
request, its campaign brief and the operation contract in planner.py. Gemini
also gets a response schema. No case records enter this first prompt.
The planner returns one plan. For example, this plan audits a quoted count
without restricting funding to deliveries matching that claim.

```json
{
  "intent": "Check the reported count and book eligible inventory",
  "parameters": [{"id":"claim","source":"question","quote":"30 Chicago kit requests","value":30,"unit":"count"}],
  "steps": [
    {"id":"history","op":"retrieve","source":"deliveries","include_ineligible":true},
    {"id":"audit","op":"compute_metrics","from":"history","level":"delivery"},
    {"id":"matches","op":"filter","from":"audit","where":[["region","eq","Chicago"],["qualifying_outcomes","eq","$parameters.claim"]]},
    {"id":"options","op":"compute_metrics","from":"history","level":"placement","eligible_only":true},
    {"id":"booking","op":"allocate","from":"options"}
  ],
  "answer_requirements":["Explain the eligibility of the matching audience"],
  "unresolved_requirements":[]
}
```

Use exact quotes from the current question or brief. Gemini sends where and
expression arrays as JSON strings. Python accepts decoded arrays too. Numeric
literals in expressions are limited to 0, 1, 100 and 1000 for common arithmetic.
Use parameter references for other numbers. Parameter checks validate quoted
numbers and unit labels. Meaning and unit compatibility still need review.

The executor supports retrieve, compute_metrics, filter, select, calculate,
aggregate, compare, rank, analyze_experiment, inspect_creative, allocate and
simulate. Steps reference earlier ids. For a regional comparison, calculate
yield per placement, aggregate the median by region, compare on region to
attach that median, then filter on the result. A filter restricts the pool.
An explicit rank also changes order. Only campaign placement rows may fund
a booking. The allocator rechecks full placement history, caps and settlement.
Peer data and forecasts cannot be booked. A material unresolved requirement
holds the entire budget. Unsupported operations get one correction.

The writer receives scope dimensions, pending and excluded evidence, ad and
experiment summaries, selected results, answer requirements and locked totals.
Terminal filtered delivery metrics also supply cited facts to the template.
Check execution_plan, rounds and actions in the sample trace. A missing
execution_plan indicates no validated lock. Review any omitted_observations.

### Limits and traces

- Up to two planning attempts, 24 steps per plan, four distinct clearance
  deliveries, one explanation and one correction.
  The ordinary path needs one decision and one explanation. Auxiliary
  inference, provider retries and separate evaluation add traffic.
- The process environment variable `PLANNING_TOKEN_BUDGET` defaults to 16000
  per case. It is an estimated admission limit. Prompts use UTF-8 bytes
  divided by three plus overhead. Completed calls use reported consumption.
  Each planner round targets at most 6500 tokens including a requested output
  ceiling of 1536 for decisions or 2048 for explanations. Large observations
  are omitted whole with their keys recorded. If the core evidence cannot fit
  with 256 output tokens the round is skipped. Auxiliary calls count toward
  subsequent admission but can overshoot. No daily quota enforcement.
- Execution context excludes the raw action log. Local traces retain full
  evidence, tool events, round contexts and responses, estimates and usage.
  `extraction` contains allocator settings. Sample summaries include reported
  case tokens and skipped rounds. Preprocessing calls are logged separately.
- Malformed or ungrounded explanations get one correction within budget.
  If both drafts fail, or budget or a terminal explanation transport error
  prevents further generation, Python keeps the verified lock and supplies
  a cited template. `prose_fallback` flags it. The template drops untrusted
  creative and comparison fields and can require follow-up review. Without
  a verifiable lock, `fallback` flags a conservative hold. Terminal provider
  failures before allocation can stop a run.

### Network-free benchmark

Run `python code/benchmark.py` for the 37 worked examples. It scripts default
allocation and a short explanation, checks expected placements, balances,
metric values and source replay, and captures the independent judge input
without calling a provider. It does not modify scored files. It uses an empty
media cache and cannot establish real model behavior, reasoning-token usage,
semantic accuracy or the cost of optional tools.

At this revision all 37 scripted cases passed in two rounds. Estimated
planning tokens per case averaged 4802 (median 5004, maximum 5772).
Estimated judge input averaged 5284 tokens, excluding the judge response.
Do not treat these as provider usage. Actual usage belongs in the run report.

## Decision safeguards

The allocator reconstructs recognized dated unit prices, shared caps, minimums
and indivisible bookings from the request. Quoted model arguments must agree
with the source. Unrecognized formulations may need review.

Use inspect_creative with review set to true before allocating gated placements. The
reviewer uses the current approval, copy, CTA, file hashes, cached descriptions
and served video window. A missing clearance keeps the placement unfunded.
Cache quality and interpretation still matter.

After allocate, simulate in test mode returns the cost, remaining funds
and available timing checks for recognized offers. Supply distinct arms,
changed and controlled elements and a switch rule naming both metric IDs.
Python adds the computed feasibility fields. Proposed costs never reduce
the rollout balance. Unrecognized price and calendar language requires
semantic review.

The planner does not call a separate coverage judge. The scored model
evaluator assesses requirement coverage, creative relevance, interpretation
and decision quality together after CSV generation. It receives evidence,
cited details and the plan without the conversation history. It cannot alter
funding. Code still checks source visibility, arithmetic, allocation replay,
approval evidence, test structure and recognized cost and timing terms.
Wording patterns no longer demand a proposed test, creative or specific
decision-rule vocabulary. Effective approval terms remain binding. Conditions
expressed only in the question depend on the planner requesting a creative
review. A negative review blocks that placement. Missing intent can therefore
survive to the evaluator. Inspect REVIEW and FAIL verdicts before submission.

## Explanation routing and diagnostics

The planner selects operations and restrictions. To use a separate
OpenRouter writer, set EXPLANATION_MODEL to the desired JSON-capable model ID
in the root configuration or process environment. An empty or absent setting
uses LLM_MODEL. The sample runner checks the writer's :free suffix too.
Changing this setting does not change the evaluator or media route.

EXPLANATION_REASONING defaults to low on OpenRouter. Other choices are
minimal, none (request disabled reasoning), or default (omit the override).
Check [OpenRouter reasoning controls](https://openrouter.ai/docs/guides/best-practices/reasoning-tokens)
for compatibility. Providers may ignore or reject a setting. Use default
for routes without configurable reasoning. The planner output ceilings and
retry limits are unchanged.

Direct Gemini accepts GEMINI_EXPLANATION_MODEL in the process environment.
It defaults to GEMINI_MODEL. GEMINI_EXPLANATION_THINKING_BUDGET is optional
and sends a nonnegative thinkingBudget only for explanations. Leave unset
unless the model supports this option. Check [Gemini thinking](https://ai.google.dev/gemini-api/docs/thinking)
before requesting zero. Gemini cost estimates still use blended rates.

Inspect explanations in the sample summary or individual calls in a trace.
Each recorded response lists finish_reason, reasoning_tokens, output_limit
and empty_content. OpenRouter also provides native_finish_reason when available.
requested_reasoning describes the requested policy, not proof it was honored.
Missing provider counts are null. Reasoning tokens are part of output usage,
so do not add them again. A length finish with empty content and reasoning
equal to the entire completion count indicates a reasoning-only response.
EmptyContent alone does not establish why the text was missing. No reasoning
text is saved. HTTP failures without a model response have no token breakdown.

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
