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

## Planning agent

Both model flags run agent.py. The offline command retains the deterministic
baseline for regression checks. Each model conversation begins with one
request and brief. The runner starts with the request and brief. get_scopes returns metadata,
including excluded audiences. get_evidence filters by eligibility, campaign,
case and cutoff before querying reports. Pass include_ineligible=true and
specific scope_ids to investigate excluded audiences. Peer evidence requires
its own tool. Traces record queries for replay. Only requested tool results
enter the conversation. A JSON action selects one
operation per turn. The budget of 12 actions includes submission. Provider
retries and secondary media calls can increase the actual HTTP count.

Tools bind the cutoff, scope and ad catalog. compare_candidates(scope_ids, constraints) retrieves selected eligible scopes
and previews metrics, source IDs, spending and rejection reasons in one call.
Allocation independently loads all eligible placements. Audit rows never
enter the funding pool. Use the calculator for unusual
arithmetic. The allocator accepts optional ranked placements and quoted
minimums, exclusions, unit values, indivisible bookings and one shared cap.
The quote check verifies presence, not interpretation. Explain other rules
in the rationale and reflect their effect in the ranking. Semantic review
remains necessary for omitted rules and incorrect interpretations.

The model writes qualitative reasoning without placeholders. Python adds
allocation figures and citations automatically. Cite a delivery as source_id
to include its measured results and audience status. On the final submission
attempt Python replaces missing or numeric rationale and citation text with
deterministic prose. The original action stays in the trace. The evaluator
replays this repair when the action carries prose_fallback. A recovered plan
still needs valid citations, decision checks and independent coverage approval.
In live sample summaries prose_fallback marks accepted repairs and fallback
marks a conservative hold. This does not validate qualitative
claims, spelled-out numbers or every structured test field.

check_plan compares proposed splits to deterministic replay. submit_plan
only accepts narrative fields and citations. Python supplies the monetary
and metric fields. One rejected submission can be corrected within the
remaining budget. Exhaustion produces a flagged full hold. Traces retain
actions, observations, errors and provider usage. The extraction trace key
contains internal allocator settings for evaluator compatibility.
Run python -m unittest discover -s code to exercise scripted actions across
the worked set. No model quality claim follows from scripted tests.

## Decision safeguards

The allocator reconstructs recognized dated unit prices, shared caps, minimums
and indivisible bookings from the request. Quoted model arguments must agree
with the source. Unrecognized formulations may need review.

Call review_creative(delivery_ids) before allocating gated placements. The
reviewer uses the current approval, copy, CTA, file hashes, cached descriptions
and served video window. A missing clearance keeps the placement unfunded.
Reallocate after reviewing. Cache quality and interpretation still matter.

After allocate, calculate_test_feasibility() returns the cost, remaining funds
and available timing checks for recognized offers. Supply distinct arms,
changed and controlled elements and a switch rule naming both metric IDs.
Python adds the computed feasibility fields. Proposed costs never reduce
the rollout balance. Unrecognized price and calendar language requires
semantic review.

On model runs, submission checks for missing comparisons and explicit
test or creative requests. A separate model call checks coverage of each
request sentence and its subtasks. Rejections return to the planner within
the action limit. Two rejected submissions or exhaustion yield a full hold.
Coverage and clearance calls add to provider usage. The evaluator replays
the saved checks. Offline baseline runs cannot establish semantic coverage
or grant creative clearance.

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

## Optional Gemini run

Only run with permission to send campaign data and media to Google and pay for
usage. Export the variables listed in code/.env.example in the process environment.
No dotenv file is loaded. Choose a Gemini model supporting JSON output, and a
native video and audio model for GEMINI_VIDEO_MODEL (defaults to GEMINI_MODEL).
Supply blended USD rates per million tokens. The estimate uses those rates
for all models and modalities. Tiered pricing may differ.

    python code/main.py --gemini
    python code/evaluation/main.py --gemini

The client sends original media as inline bytes, caches by SHA-256 in
media_descriptions.json and reuses existing entries even across model changes.
Use a fresh checkout for a cold run. Planning actions, comparison review,
prose and an independent judge use JSON responses. Schema failures get one
retry, followed by deterministic fallback for unsuccessful text stages.
Transport errors or repeated media failures stop the run. Model outputs may
vary despite zero temperature. The bundled offline run uses no models.
Live Gemini behavior and cost have not been verified.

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
