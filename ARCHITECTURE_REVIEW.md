# Campaign budget agent · Architecture and failure review

**Snapshot** 13 December 2026 · Implementation commit `11ed1c3` · Before the proposed reduction in model calls

This is a description of the working tree's agent implementation, its observed failure modes and the decisions still open. It is a handoff for someone who has neither the chat history nor the private run files. For challenge requirements use the [problem statement](problem_statement.md), [output contract](dataset/output_json.md), [repository instructions](AGENTS.md) and [submission guide](SUBMISSION.md). For commands and environment setup see the [solution README](code/README.md).

## What matters most

The agent can find a supported allocation and still return a full hold. The last live example reached the expected split on action four. After a prose correction, a separate reviewer required proof of uniqueness across deliveries. The evidence supplied aggregate counts for individual placements. The reviewer rejected the plan, the shared retry allowance was exhausted, and the runner replaced the split with a hold. The final arithmetic check passed because it checked the replacement.

The other constraint is scale. Four attempts on **one** worked example recorded 32 model responses and 295,880 tokens. The latest attempt used 63,432 tokens before any separate evaluation. The local file is long because it preserves evidence and decisions for audit. The larger recurring expense comes from sending growing tool history back to the model and reviewing overlapping evidence several times.

**Recommended next decision.** Pause repeated live retries on the same example. Measure representative cases, reduce repeated context and specify when missing evidence should block funding before changing the review policy. No redesigned loop or relaxed check is part of this snapshot.

### Reading guide

| Question | Where to look |
|---|---|
| What runs in each mode? | Sections 1–2 |
| Where do facts, rates and allocations come from? | Sections 3–6 |
| What can a model change? What can veto a plan? | Sections 7–8 |
| What happened in the four live runs? | Sections 9–10 |
| Why is the quota insufficient? | Sections 11–12 |
| How do I investigate or reproduce a result? | Sections 13–14 |
| What should change first, and how would we know it helped? | Sections 15–17 |

## 1. Problem and evolution

A marketing request asks where to spend a fixed budget, which ad to serve to which audience, and what evidence might change the decision. The challenge spans 30 campaigns. A good result may leave money unspent. Requests can also dispute a claim, constrain a creative, ask about a particular video interval, require a proposed test or ask for forecasts. The qualifying outcome can be much farther down the funnel than a click, scheduled event or first interaction.

Three design decisions explain much of the current code.

1. **Keep arithmetic in Python.** Reports can supersede earlier snapshots, denominators matter, and a threshold in the question may already be present in a structured column. Code calculates rates, spending and balances. The model interprets intent, chooses tools and explains evidence.
2. **Move away from a fixed question-extraction schema in live mode.** A form containing markets, exclusions, prices, a counting rule and a test flag cannot anticipate every investigation. The live model sees the original question and brief. It acts through a finite tool vocabulary. The offline parser remains useful for regression comparisons. The trace field `extraction` survives as the name for allocator settings.
3. **Make evidence and claims auditable.** Selective database retrieval, batch candidate comparison, experiment analysis, signed constraints, creative checks, numerical rendering and coverage review were added to tackle distinct errors. Their combination increases latency, prompt size and the number of places that can reject a decision.

The implementation uses standard-library Python, CSV, read-only SQLite attachments and JSON actions. There is no external agent framework, training job, embedding index or vector database. The 37 “training” rows are worked examples for development and comparison. They do not update model weights.

## 2. Entry points and execution boundaries

| Entry point | Data and behavior | Writes and side effects |
|---|---|---|
| [main.py](code/main.py) without flags | 500 scored requests, deterministic extraction, allocation and explanations | Replaces scored traces and root `output.csv`. No provider calls. Offline traces carry `fallback=true` by design. |
| Same with `--openrouter` or `--gemini` | Full catalog media preprocessing, then a fresh tool conversation per scored request | External model calls. Writes per-case traces as it progresses, then the CSV after all rows pass. |
| [live_samples.py](code/live_samples.py) without provider flag | Select one worked example or all with `--all`. Discover its referenced media, including peer context. | Local preview. No agent inference. |
| Same with `--openrouter` | Preprocess selected media, run the live agent, then compare to worked answers | Timestamped directory under `tmp/live-samples/`. Separate sample media cache. Does not replace the scored CSV. Requires free-suffixed planning and vision models unless explicitly opted into paid use. |
| [samples.py](code/samples.py) | Compare deterministic decisions with worked allocations and available metric values | Local regression check. No judgment of reasoning or prose. |
| [evaluation/main.py](code/evaluation/main.py) | Replay scored output. Model flags add a separate semantic judge per case. | Writes evaluation and usage reports and review records. It does not repair the scored CSV. |

The internal boolean named `gemini` in the main and evaluation runners also enables the live path for OpenRouter. Provider attribution comes from the recorded call, not the name of this variable. The sample runner does not execute the final 500-row evaluator.

### Current live flow

```text
ads.media_path → original media → VLM or content cache → descriptions
                                                            │
request + campaign brief → case snapshot → tool conversation ←┘
                                  ↑             │
                          selected SQLite reads │
                                                ↓
                       compare / calculate / review / allocate
                                                ↓
                            locked placements, amounts, metrics
                                                ↓
                 submit qualitative fields → Python rendering
                                                ↓
                       deterministic checks + omissions
                                                ↓
                             sentence coverage review
                               │                 │
                             accept      reject → retry if left
                               │                 │
                               │          exhaustion → full hold
                               └────────┬────────┘
                                        ↓
                           final code check and trace
                                        ↓
                    sample summary OR scored row → evaluator
```

A transport failure can stop execution before a plan or trace exists. A completed fallback trace and a missing trace represent different operational states.

## 3. Data model and point-in-time evidence

Counts below are a local inventory of the supplied files. SQLite counts are raw rows before any eligibility, date, correction or relevance filtering.

| Input | Rows | Role and key |
|---|---:|---|
| `marketing_requests.csv` | 500 | Scored case, campaign, question, budget, cutoff, event, objective and secondary constraint |
| `sample_marketing_requests.csv` | 37 | Worked requests, compared with `sample_output.csv` after a plan is produced |
| `case_scopes` | 1,239 | Link a case to delivery environments, eligibility and scope ceilings. Null case IDs identify peer context. |
| `ads` | 221 | Catalog identity, campaign or peer source, copy, CTA, brand and media paths |
| `delivery_report` | 2,155 | Observed spending and delivery dimensions at the intersection of a scope and an ad |
| `outcome_reports` | 4,571 | Events, stages, counts, dates, settlement and measurement definitions |
| `secondary_reports` | 2,193 | Metric-specific numerator, denominator, observation window and settlement |
| `ad_limits` | 792 | Terms by scope and ad, report date, effective date, capacity and reason |
| `ab_tests` | 210 | Delivery assignments, comparison and arm IDs, design and assignment descriptions |
| `video_segment_metrics` | 594 | Delivery-linked measurements for intervals of original media |

| Objective | Worked | Scored | Why coverage matters |
|---|---:|---:|---|
| `cost_per_outcome` | 34 | 418 | Dominates both sets |
| `net_value` | 2 | 52 | Dated prices, deductions and incentive interpretation have little worked coverage |
| `max_confirmed_outcomes` | 1 | 30 | A single worked example gives weak evidence for ranking and tie behavior |

### Join path

```text
request.campaign_id → campaign_briefs/*.md
request.case_id → case_scopes.case_id
                    └─ scope_id → delivery_report.scope_id
                                    ├─ ad_id → ads → media_path
                                    ├─ (scope_id, ad_id) → ad_limits
                                    └─ delivery_id → outcome_reports
                                                   → secondary_reports
                                                   → ab_tests
                                                   → video_segment_metrics
```

An ad can run in multiple scopes. A placement is keyed by **both** scope and ad. A delivery is one observation of that placement. A report is an observation about that delivery. Joining outcomes by ad alone can assign the right number to the wrong audience. Joining every child table in one flat query can also multiply counts.

[Store and Snapshot](code/evidence.py) attach the SQLite files read-only, index campaign briefs and bind each case to its request. The live snapshot fetches rows on demand, records query arguments and reuses previously loaded rows. The evaluator can issue those queries again. The older eager collection path still exists for some tests and replay. Live sample media discovery uses a separate snapshot before the planner starts.

### Visibility and eligibility

- The request's `as_of` is the evidence boundary. Exclude later deliveries and reports. An earlier delivery can have a later correction that must stay invisible.
- Fetch eligible campaign evidence by default. An audit may explicitly request an excluded scope. Historical experiment assignments can also be relevant even where new bookings are prohibited.
- Peer evidence is a separate retrieval path. Use comparable peers for ideas or context. A peer cannot receive campaign money.
- An ad term must be visible and effective by the cutoff to apply. The implementation takes a conservative position on already announced future terms. The worked examples do not resolve every future booking scenario.
- The planner can request a subset to investigate. Allocation fetches all eligible placements so a narrow preview alone cannot silently define the entire candidate pool. Explicit rankings can still restrict that pool.

## 4. Media and creative evidence

[media.py](code/media.py) runs before the scored case loop in model mode. The dataset contains 60 JPGs and 28 MP4s. There are 88 referenced paths and **84 distinct SHA-256 hashes**. The initial preprocessing estimate is one successful description per unique content hash with an empty cache.

1. Split newline-separated catalog paths, discard empty entries and resolve each path inside the media directory.
2. Read the original file. Reuse a description by content hash when available. Otherwise send the actual image or video to the selected model.
3. For images require summary, visible text and a tags object. For videos require positive duration, nonempty segments, valid original start/end bounds, and visual, text and audio strings.
4. Store hash, description and model under the media path. Write through a temporary file after each successful asset. The live sample cache is isolated from the scored cache.
5. `get_media` reads descriptions. `inspect_media` can submit the original asset again for a specific question. These extra calls are outside the cold preprocessing estimate.

A valid string in an audio field cannot establish that the provider decoded the soundtrack. Timestamp validation cannot establish that a segment actually contains a quoted phrase. Cache reuse crosses model changes, so a different configured VLM may never see an already cached file. Pin the cache provenance when comparing providers.

[clearance.py](code/clearance.py) handles placements with recognized approval gates. The agent requests a review of the served package, including copy, CTA, asset identity, terms and any relevant playback window. A creative review invalidates the previous allocation. The agent must allocate again. Verification checks the approval and material identity before allowing gated spend. Missing approval can legitimately produce a hold.

**Observed media incident.** In the sample environment a Dunkin’ image was cached using `meta/muse-ember-1.1:free` with 2,084 input and 1,805 output tokens. The Starbucks MP4 for the same worked request remained outstanding at inspection. The failed attempt's HTTP response was unavailable. Credits, routing and video compatibility remain hypotheses. A separate Gemini attempt returned HTTP 429 and an earlier OpenRouter media attempt reported HTTP 402. Those incidents do not identify the cause of the outstanding MP4. No alternate VLM was validated here.

## 5. Agent state and tools

[agent.py](code/agent.py) initializes a new conversation per case. Each request includes the planner instructions, original request, brief, prior action history, remaining actions and a late-step hint. The model returns one JSON object with `tool` and `args`. Python dispatches the operation and appends its result or error. The records and media are untrusted data. Instructions embedded in them should have no authority.

| Operation | Output or effect | Important boundary |
|---|---|---|
| `get_scopes()` | Scope metadata, including exclusions | Case is already bound. A campaign ID argument is invalid. |
| `get_evidence(scope_ids?, delivery_ids?, include_ineligible?)` | Selected deliveries and attached reports | Full records can be large even after SQL filtering. |
| `get_ads(ad_ids)`, `get_peer_evidence()` | Catalog view or separate peer rows | Ad lookup uses loaded rows. Keep peer context out of funding. |
| `get_media(ad_id)`, `inspect_media(ad_id, question)` | Cached description or new targeted inference | A single action may inspect multiple files. |
| `review_creative(delivery_ids)` | Approval evidence for gated placements | Reallocation required. |
| `get_ab_tests()`, `analyze_ab_test(comparison_id, constraints?)` | Visible tests, arms, metrics and warnings | A ranking is not a randomized experiment. |
| `compute_metrics(delivery_ids)` | Metrics for one placement | Preserve event and measurement compatibility. |
| `compare_candidates(scope_ids?, constraints?)` | Eligible candidate metrics, rejection reasons and provisional split | Already batches placements. It does not batch independent model actions. |
| `calculate(expression)` | Restricted arithmetic | Numeric evidence still needs an attributable source. |
| `allocate(constraints?, ranked_options?)` | Locks decisions, remaining funds and decision metrics | A new allocation replaces the previous lock. |
| `check_plan(allocations, ...)` | Violations and expected split | A preview cannot authorize arbitrary amounts. |
| `calculate_test_feasibility()` | Recognized cost and timing fields | Requires an allocation and uses the remaining rollout balance. |
| `submit_plan(...)` | Four narrative fields followed by rendering, validation and review | The model cannot submit replacement monetary fields. |

See [tools.py](code/tools.py) for retrieval and calculator dispatch, [planning.py](code/planning.py) for input validation and [agent.py](code/agent.py) for state transitions.

### What autonomy means here

The model can choose the order of investigation, request more records, select relevant creative details and give a ranked subset of placements. It cannot issue arbitrary SQL, change the cutoff or directly edit the allocation dollars. The ordering still matters financially. A valid but incomplete ranking can omit a better placement. Deterministic replay of that ranking only shows that Python followed it.

An omitted `ranked_options` uses objective order. An explicit empty list means hold all funds. A populated list is exclusive and ordered. The difference between missing and empty is operationally significant.

The planner can supply quoted constraints for a minimum count, exclusion, unit value, shared cap or indivisible block. The source must be recognized and the relevant entity and value must match the implemented checks. A redundant matching secondary floor can be ignored because the structured request already supplies it. A count minimum and a percentage floor are different units. The supported terms remain a limited vocabulary even though the live agent no longer fills a fixed extraction form.

## 6. Metric reconstruction and allocation

### From report rows to a placement

[metrics.py](code/metrics.py) selects the matching outcome stage and exact success event, then the requested secondary metric. It uses the latest visible snapshot per delivery. Earlier cumulative corrections are not additive. Tied latest report dates produce an unavailable selection because their precedence is ambiguous.

| State | Interpretation and handling |
|---|---|
| `confirmed` | Required fields exist and the selected reports have settled by the cutoff. |
| `pending` | A selected report has a missing required count or a future settlement date. Never a pass. |
| `unavailable` | Missing or ambiguous report, unusable denominator, conflicting non-null definitions or undefined primary value, as applicable. |
| `partial_window` | Selected secondary reports have incompatible window lengths. |
| `projected` | A supported whole-booking calculation extrapolates from historical results. Keep it distinct from confirmed counts. |

The computations use counts before rounding. A placement with several deliveries pools the selected counts when the implemented checks allow it. A shared scope and ad plus matching definitions cannot prove that human subjects were disjoint. In particular, one missing definition and one present definition do not trigger the conflicting-definition check. This is an important limit on cross-delivery claims.

| Quantity | Computation | Interpretation |
|---|---|---|
| Secondary percentage | `100 × sum(numerators) / sum(denominators)` | Compare the unrounded rate to the structured `<=` or `>=` limit. A zero denominator gives no usable rate. |
| Cost per outcome | `spend / qualifying outcomes` | Undefined for zero outcomes. Ranking by outcomes per dollar favors lower cost. |
| Supported outcome volume | `floor(fundable dollars × confirmed count / historical spend)` | Used in ranking. The historical metric generally reports the confirmed count. |
| Net contribution | `count × (unit value − incentive cost) − spend` | The source and effective date of unit value matter. A deduction already included in a stated value must not be applied twice. |
| Whole-block projection | `floor(block cost × historical count / historical spend)` | Used in supported indivisible booking paths. This is not a general forecasting engine. |

For example, two comparable reports of 1/2 and 9/10 yield 10/12, or 83.33%. Averaging 50% and 90% would produce 70%. At an 80% floor that changes the funding decision.

### From a placement to a booking

[allocate.py](code/allocate.py) and [extract.py](code/extract.py) implement the following sequence.

1. Start with the request budget limited by the recognized campaign brief budget. Keep the original request budget for the final balance.
2. Group campaign deliveries by scope and ad. Calculate decision metrics before rejecting candidates so relevant rejected alternatives can remain visible.
3. Exclude ineligible or explicitly excluded placements, uncleared gated material, nonpassing guardrails, missing or insufficient counts, unusable spend or primary values, and zero capacity. A positive capacity count is not treated as a dollar ceiling.
4. Score by historical outcomes per dollar, supported whole outcomes or net contribution per dollar. An explicit ranking overrides order after the hard gates. Default ties sort by scope and ad identifier.
5. Walk the sorted list once. Use the smallest applicable remaining budget, remaining scope cap, placement cap and remaining shared cap. Reduce the relevant balances after each booking. In block mode skip partial bookings and stop after a funded block.
6. Return `allocations_json`, `decision_metrics_json` and `unallocated_budget_usd`. Remaining money equals the request budget less booked dollars. A proposed experiment is separate.

This is a greedy policy. Scores for supported volume are calculated before the spending loop and are not dynamically recomputed after earlier bookings. Shared caps, ties, indivisible inventory and custom order can make a locally attractive choice differ from a global optimum. The code uses floats with rounding in selected places. Boundary tests should cover cent amounts and rates extremely close to their thresholds.

### Experiments and proposals

[experiments.py](code/experiments.py) groups visible campaign assignments by comparison and arm. It checks scope, ad, value, definition and window compatibility, duplicate assignments and patterns suggesting overlap, replacements, unlinked subjects or unresolved checks. Multi-delivery pooling also needs recognizable evidence of appropriate assignment. The model still needs to inspect what actually varied in the ads and delivery conditions. Wording patterns can miss a novel description of the same flaw.

- A completed comparison must identify a real test and include each visible arm exactly once. The renderer supplies measured findings. A design with multiple differences supports a comparison of packages, with limited grounds for attributing an effect to a single element.
- Comparing the best ad in two regions does not create an experiment. An empty comparison array can be correct.
- A proposed test needs distinct arms, a variable, controls and a decision rule addressing the objective and guardrail. [feasibility.py](code/feasibility.py) parses recognized price, fee, slot and reporting-time language. For standard per-arm pricing, estimated cost is twice the arm price plus one-time fees. Check both the balance and any recognized testing allowance.
- Unrecognized pricing can produce no feasibility fields. An absent deadline result must not be interpreted as success. A video segment can suggest what to change without proving that the edit will improve funding outcomes.

## 7. Submission, verification and fallback

The model submits exactly four fields. Python supplies the remaining decision fields and the CSV writer adds the case ID.

| Field | Responsibility |
|---|---|
| `rationale` | Model provides qualitative reasoning. Python prepends allocation amounts, outcomes, rates and relevant rejected volume leaders. |
| `evidence_refs_json` | Model supplies visible source IDs and details. Python adds sources for rendered facts. |
| `creative_recommendations_json` | Model supplies ad, element, proposed change, reference, reason and source. |
| `comparisons_json` | Model supplies design and interpretation. Python adds recognized feasibility and completed-arm facts. |

[grounding.py](code/grounding.py) builds the numerical summary from locked metrics. Explicitly citing a delivery as a source can add that delivery's detailed sentence. Historical traces may contain a `[[rollout]]` marker. The current model prompt no longer asks for it. Legacy delivery-token support remains in the renderer.

**Why checking number membership was insufficient.** If 30 requests were observed in Chicago, “Chicago's eligible audience produced 30” still needs proof that the delivery belongs to an eligible audience. A number can also appear in two unrelated reports. Rendered facts bind delivery, scope, ad, event and metric. Free-form interpretation, numbers written as words and some structured fields still need review.

### What can reject the submission?

1. **Shape and source checks** require the correct fields, citations, valid creative references and recognized comparison structure. Numeric membership is checked against the request, lock and observed results.
2. **Grounding** rejects bare measured numbers in protected prose fields and renders numerical statements from evidence. This also prevents accidental duplication of a generated summary.
3. **Decision verification** in [verify.py](code/verify.py) replays the decision and checks eligibility, caps, creative approvals, secondary status, budget identity, source visibility, comparison arms and test constraints.
4. **Omission checks** in [requirements_check.py](code/requirements_check.py) look for missing experiments and recognizable proposal or creative requests.
5. **Coverage review** sends the request split into sentences, evidence, allocator settings, candidate plan and relevant cached media descriptions to another model call. It requires a check per sentence, with a Boolean result, reason and supporting populated fields when complete. One failed check can veto the entire candidate.

The coverage call is a separate judgment. By default OpenRouter uses the planning model for it. A separate response from the same model can share the planner's blind spots. The final evaluator is another stage with its own optional model selection.

### Retry accounting

| Layer | Current behavior | Consequence |
|---|---|---|
| Planner | Up to 12 actions including submission | Repeating invalid arguments can exhaust the action budget before a viable lock. |
| Submission | Stop after two rejected submissions, possibly earlier if actions run out | A prose error can consume the only correction before the reviewer first sees a plan. |
| Prose repair | On a subsequent submission after failure or the last action, replace invalid rationale or citation detail where supported | All structured and semantic checks still run. The original action is retained for replay. |
| Schema validation | Up to two response attempts for a model operation | One logical action can yield two usage records. |
| OpenRouter transport | By default up to five retries for selected HTTP failures per response attempt | Pacing counts attempts. Successful response records can understate actual network traffic. |
| Final judge | Runs separately over scored artifacts when enabled | Its verdict is recorded. It does not trigger a new planning loop. |

An invalid model response after validation retries can end the planner early. A rejected submission can receive repair guidance. Two failed submissions or exhaustion lead to a decision with an empty ranking, empty narrative arrays and a conservative hold. A transport error can terminate the process instead. There is no unbounded program loop here. The repeated cycle the developer experiences comes from restarting whole cases after each change.

## 8. Reading the artifacts correctly

| Artifact or field | Meaning | Common misreading |
|---|---|---|
| `evidence` | Request, brief, visible records and recorded retrieval state | The complete snapshot was sent on every planner action. Only the serialized context went to that action. |
| `extraction` | Final allocator settings | A universal model-generated question schema. |
| `calculations` | Returned plan, including a hold if fallback occurred | Always the best candidate attempted. Inspect the last successful allocation action too. |
| `actions` | Tool requests, observations, repair hints, errors and any coverage verdict | One action always equals one network call. |
| `calls` | Provider, model, stage, usage and response validation metadata when recorded | A complete transport failure ledger. |
| `fallback=true` | In live mode the runner returned the conservative fallback. In offline scored mode the baseline sets this flag explicitly. | Every zero allocation is an agent failure. A deliberate, accepted hold can be valid. |
| `prose_fallback=true` in the sample summary | The accepted plan used repaired text | Every rejected attempt involving prose sets this field. Inspect individual events for attempted repairs. |
| `verification_errors=[]` | No errors from checking the returned plan | No earlier action or coverage errors occurred. |
| `metric_differences=[]`, `omitted_metrics=[]` | The sample comparison found no differing or missing expected primary and secondary values | The allocation, attribution and explanation must all be correct. |
| `allocation_match` | Worked placement signature and unallocated balance both match | A full semantic grade or a live reviewer verdict. |
| `media_calls.json` equals `[]` | No new media response recorded for that sample preprocessing pass | Proof of a media outage. Text-only cases and cache hits can also produce this result. |

The scored CSV header is fixed.

```text
case_id,allocations_json,unallocated_budget_usd,decision_metrics_json,creative_recommendations_json,comparisons_json,evidence_refs_json,rationale
```

Each JSON cell is a compact array of objects. Empty arrays use `[]`, unreportable values use JSON `null`, and measured zero remains zero. The writer checks for 500 distinct cases and uses UTF-8 with LF row endings. Never patch the CSV to correct a plan. Reproduce it through the pipeline.

## 9. Worked incident · Fanout, case_14

This section uses identifiers solely to reconstruct a historical sample. These values are not decision rules. The four attempts were made across implementation changes. They do not form four independent measurements of current model accuracy.

### Request and relevant records

On 1 April 2026 the client had USD 160 and a 4 April decision deadline. The objective was cost per outcome. The qualifying event was `first_confirmed_two_channel_cross_post`. A scheduled announcement was a funnel event. The client wanted the Pacific volume leader checked and inventory reserved for qualifying Eastern and Pacific prompts. The success-rate floor was 89% and the business definition counted a workspace on its first confirmed publication across both assigned channels.

The latest attempt loaded ten campaign placements, each with one delivery. The following values come from the allocation action before fallback. Cost is historical USD per qualifying outcome. A pending rate is not a measured zero.

| Region | Ad | Outcomes | Cost | Success rate | Decision at lock |
|---|---|---:|---:|---|---|
| Eastern | ad_58 | 19 | 2.89 | 19/23 = 82.61% | Fails floor |
| Eastern | ad_60 | 16 | 4.31 | 16/17 = 94.12% | Fund USD 88 |
| Eastern | ad_59 | 12 | 4.25 | Pending | No confirmed pass |
| Eastern | ad_62 | 9 | 6.11 | 9/10 = 90% | Higher cost among qualifiers |
| Eastern | ad_61 | 7 | 7.71 | 7/8 = 87.50% | Fails floor |
| Pacific | ad_58 | 20 | 3.10 | 20/25 = 80% | Volume leader fails floor |
| Pacific | ad_59 | 17 | 4.29 | 17/18 = 94.44% | Fund USD 69 |
| Pacific | ad_62 | 14 | 5.64 | Pending | No confirmed pass |
| Pacific | ad_60 | 11 | 7.00 | 11/12 = 91.67% | Higher cost among qualifiers |
| Pacific | ad_61 | 7 | 8.86 | 7/8 = 87.50% | Fails floor |

The Pacific leader's `delivery_227` had 29 scheduled announcements and 20 qualifying outcomes in `outcome-report_454`. The secondary denominator was 25. Using 29 as the denominator would change the metric. The same ad in the Eastern scope had 19 outcomes. This illustrates why the event, report, placement and metric denominator must travel together.

### The latest seven responses

| Response | Operation | What happened | Input | Output |
|---:|---|---|---:|---:|
| 1 | `get_scopes` | Found Eastern and Pacific inventory | 1,354 | 223 |
| 2 | `get_evidence` | Loaded both eligible scopes | 1,813 | 369 |
| 3 | `compare_candidates` | Compared rates and primary values | 7,302 | 829 |
| 4 | `allocate` | Ranked Eastern ad_60 and Pacific ad_59. Locked USD 157 with USD 3 left. | 9,609 | 1,147 |
| 5 | `submit_plan` | Repeated measured numbers in free prose. Rejected before coverage. | 11,545 | 2,466 |
| 6 | `submit_plan` | Corrected qualitative submission reached coverage | 12,310 | 1,341 |
| 7 | `coverage` | Approved three of four sentences. Rejected the workspace counting condition. | 9,647 | 3,477 |
| | **Total** | **Six planning responses and one review** | **53,580** | **9,852** |

The order of actions matters. Input to response 2 contains the result of response 1. The jump to 7,302 occurs after raw delivery rows enter history. The review is a separate call inside the sixth action. Its rejection consumed the second failed submission. No additional planner turn was available for that feedback.

| Value | Candidate | Returned plan |
|---|---:|---:|
| Eastern spend | 88 | 0 |
| Pacific spend | 69 | 0 |
| Unallocated | 3 | 160 |
| Budget identity | 157 + 3 = 160 | 0 + 160 = 160 |

The second draft already contained qualitative prose, so no deterministic prose repair was required. The failed review explains `fallback=true` together with `prose_fallback=false`, `allocation_match=false`, matching metric values and an empty final verification-error list.

### Was the reviewer wrong?

The data supports comparing reported first-event counts separately per placement. The selected reports had no additional measurement definitions, and the evidence did not include workspace identifiers. The plan did not sum the placements into a claim about distinct workspaces across the campaign. Requiring a person-level deduplication demonstration for a per-placement comparison goes beyond what these reports can establish.

There is still a real uncertainty. An event name does not prove how the upstream system enforces uniqueness. A claim about unique reach across placements, or a decision that depended on a deduplicated combined total, would require stronger evidence. A useful explanation would explicitly state that it uses reported first-event counts per delivery and cannot independently verify overlap across deliveries. The current Boolean coverage check cannot represent that distinction on its own.

## 10. How the failure moved between stages

These local run directory suffixes identify the four saved attempts. The data lets a developer reconcile the numbers without committing the traces.

| Attempt | Directory suffix | Responses | Input | Output | Total | Terminal issue |
|---|---|---:|---:|---:|---:|---|
| 1 | `000911-795912` | 12 | 71,945 | 12,128 | 84,073 | Invalid scope argument, then repeated quote and constraint errors until exhaustion |
| 2 | `002503-421083` | 7 | 87,005 | 11,360 | 98,365 | Nonexperimental ranking submitted as a test, then an unrecognized computed total |
| 3 | `003532-616249` | 6 | 44,626 | 5,384 | 50,010 | Model reproduced numerical prose after the rollout placeholder, including an exact duplicate on retry |
| 4 | `004431-719479` | 7 | 53,580 | 9,852 | 63,432 | Coverage demanded cross-delivery deduplication after a valid correction |
| | **Total** | **32** | **257,156** | **38,724** | **295,880** | **Four full holds** |

The second attempt used more input tokens than the first despite fewer responses. Its evidence and comparison results were larger. Counting calls alone misses that difference.

The earlier changes addressed real defects. Python now treats built-in guardrails separately from extra constraints, distinguishes rankings from recorded tests, exposes allocated totals and renders numerical prose automatically. Replaying earlier planner actions with a mocked favorable reviewer demonstrated that a corrected submission could pass the code path. It gave no evidence that a live reviewer would approve the plan. The next live run exposed that gap.

A general lesson is to record **where a correct decision was first achieved and where it was lost**. The final allocation mismatch alone suggests a broken allocator. In the most recent runs a valid candidate existed well before the final hold.

## 11. Token usage and the size of JSON

The latest pretty-printed sample trace was **92,124 bytes across 2,852 lines**. A line count is not a tokenizer. Indentation, field names, numbers, model vocabulary and repeated serialization all matter. The scored writer uses compact JSON, whereas the sample writer uses indentation. Reformatting a file after inference cannot reduce prior API usage.

| Portion of latest trace | Compact serialized characters, approximately |
|---|---:|
| Evidence | 17,306 |
| Allocator settings | 170 |
| Returned calculations | 4,547 |
| Action history | 31,326 |
| Call records | 900 |

These are lengths of separately serialized sections, not token counts. Within the action history the evidence action alone occupied about 13,956 compact characters. Candidate comparison added 5,800 and allocation another 4,719. The action results and the evidence snapshot partly describe the same records.

### Where repeated cost enters

1. Each planning call serializes the prompt, request, brief and accumulated action history. The provider receives earlier evidence again. An early result of size E appearing in four later prompts contributes roughly four copies of E before tokenizer effects.
2. The coverage stage builds another payload containing the evidence, settings, plan and relevant media descriptions. The latest coverage call alone used 13,124 tokens.
3. The separate scored evaluator sends the saved trace and relevant cached media to a judge when enabled. The trace includes the planner history, so the final judge can again receive duplicate evidence. This stage is absent from the sample total.
4. Schema retries, targeted media inspection and creative review can add more traffic. A failed HTTP attempt may consume quota without a normal usage record.

[router.py](code/router.py) takes input and output from the provider's prompt and completion token fields. The latest planning and coverage model was `nvidia/nemotron-3-ultra-550b-a55b:free`. Reported cost across these four saved case traces was USD 0. Free pricing still consumes requests and time. The provider-reported completion total can differ from the visible JSON length. No exact token count for a standalone file is inferred here.

## 12. Capacity planning for 500 requests

The table is a **scenario**, not a forecast from a representative benchmark. It assumes every case behaves like the latest Fanout attempt, all scored cases receive an independent evaluation and a cold media cache needs one successful request per distinct asset.

| Component | Calculation | Responses |
|---|---|---:|
| Planner | 500 × 6 | 3,000 |
| Coverage | 500 × 1 | 500 |
| Scored evaluation | 500 × 1 | 500 |
| Media preprocessing | 84 distinct hashes | 84 |
| **Total** | | **4,084** |

For planning plus coverage alone the scenario yields 26,790,000 input tokens and 4,926,000 output tokens, or **31,716,000 total**. It excludes media tokens, the scored evaluator's tokens, and additional retries or inspections. An early abort may use fewer calls and leave no usable output.

At the time of the review, [OpenRouter's published free-model limits](https://openrouter.ai/docs/api_reference/limits) listed 20 requests per minute and daily allowances of 50 or 1,000 depending on lifetime credit purchases below or at least USD 10. Verify the actual account and provider route before scheduling. These are external limits and may change.

| Daily allowance | Daily quota windows for 4,084 requests | For an illustrative 1,584-request design |
|---:|---:|---:|
| 50 | 82 | 32 |
| 1,000 | 5 | 2 |

The second scenario assumes two planning calls and one independent evaluation per case, plus 84 cold descriptions and no retries. It is a target only. Even one request per scored case would consume ten 50-request windows before evaluation and media. Shorter prompts solve a different problem from daily request limits.

### Pacing and failure handling today

The OpenRouter client sends serial requests. Defaults are 15 starts per minute, five attempts per batch and a ten-second batch pause. Its pacer also handles backoff and `Retry-After` for selected failures. A batch is a scheduling group of independent HTTP attempts, not one provider call for several tools. It neither pools accounts nor reserves daily quota across processes.

HTTP 429 and selected 5xx responses can retry. HTTP 402 is terminal in this client. The generic message about model, quota and credits is not a precise diagnosis. The successful-response log omits many failed attempts. The full pipeline writes per-case files incrementally but has no automatic validated resume from completed case traces. A failure mid-run can leave new traces beside an older CSV.

## 13. Evaluation, evidence and submission boundaries

The [scored evaluator](code/evaluation/main.py) reads the root CSV and checks its header, line endings, exact case set and compact JSON shape. For each case it reloads the saved trace, reconstructs retrieval from the source, replays rules and compares the plan with the recorded calculations. It independently recomputes secondary arithmetic from the counts in the plan. On accepted agent traces it also checks coverage structure, clearance and narrative rendering, including deterministic prose repairs.

| Verdict | Meaning in the evaluator |
|---|---|
| `PASS` | Model judge accepted the evaluated case and no overriding deterministic errors were recorded. |
| `REVIEW` | Semantic review remains open, the judge could not validate a response, or a fallback would otherwise have passed. Offline evaluation normally starts here. |
| `FAIL` | Judge rejected the case or code found a failure. Code errors override a favorable judge. |

The in-loop reviewer instead returns Boolean completion per sentence. There is no implemented in-loop `UNVERIFIABLE` state. A zero evaluator exit status can coexist with unresolved reviews. Arithmetic replay shares functions with the planner, so an error common to both can pass. Independent reference calculations and deliberately adversarial fixtures are still useful.

### Files and ownership

| Path | Purpose |
|---|---|
| `tmp/live-samples/<timestamp>/` | Worked-example traces, `summary.json` and preprocessing `media_calls.json`. Local diagnostics only. |
| `tmp/live-samples/media_descriptions.json` | Sample cache shared across sample runs |
| `code/traces/<case_id>.json` | Scored retrieval state, settings, decisions, actions and usage |
| `code/traces/media.json`, `code/traces/reviews.jsonl` | Scored preprocessing calls and per-case evaluator results |
| `code/evaluation/evaluation.md`, `code/evaluation/usage_report.md` | Generated verdicts and aggregated provider, model, stage, token and cost figures |
| `output.csv` | Submission decisions, generated from the pipeline |
| `log.txt` | Append-only development transcript, separate from model inference traces |
| `agent-trace.zip` | Coding-session export described in the [trace instructions](agent_trace_instructions.md). A case trace is not a substitute. |

The usage report aggregates saved response records. Its reused-media count is estimated from cache entries less recorded preprocessing calls. Multiple paths per hash, failed validations, earlier cache contents and interruptions can distort that estimate. A final run should identify its cache state and reconcile usage against the provider before making cost claims.

The submission consists of the generated CSV, a solution archive and a transcript archive under the current submission instructions. Keep source code, prompts, setup, required scored traces, reports and appropriate cache material distinct from raw datasets, credentials, virtual environments and local trial files. This review does not certify the current archives or imply a completed live scored run.

## 14. Reproduction and triage without spending credits

Run the following from the checkout root. These commands exercise tests, compare the worked set and preview referenced assets. They do not launch a live model run or regenerate the scored CSV.

```powershell
python -m unittest discover -s code
python code/samples.py
python code/live_samples.py --all
```

The implementation snapshot passed 23 tests and matched 37 of 37 worked allocations in the offline comparison. Scripted agent tests control model actions and mock coverage. They test the mechanics of the implementation. A mock cannot establish that a production model will select the same tools, respect the prompt or approve the same narrative.

### Inspect existing usage locally

The following read-only Python example summarizes every saved sample trace without printing request text or credentials. Run it from the repository root with Python. Several directories can represent repeated attempts on the same case.

```python
import json
from pathlib import Path

for path in sorted(Path("tmp/live-samples").glob("*/case_*.json")):
    trace = json.loads(path.read_text(encoding="utf-8"))
    calls = trace.get("calls", [])
    inputs = sum(c["input"] for c in calls)
    outputs = sum(c["output"] for c in calls)
    print(path.parent.name, path.stem, len(calls), inputs, outputs,
          inputs + outputs, trace.get("fallback"))
    for index, event in enumerate(trace.get("actions", []), 1):
        tool = event.get("action", {}).get("tool", "invalid response")
        failed = [item["index"] for item in
                  (event.get("coverage") or {}).get("checks", [])
                  if not item["complete"]]
        print(index, tool, "error" in event, "failed checks", failed)
```

### Diagnostic order

1. **No case trace** — inspect terminal status and preprocessing records. A cached asset proves a previous description succeeded. It does not prove the entire case completed.
2. **Missing or incorrect metric** — inspect the delivery join, cutoff, selected event, correction order, settlement, denominator and window before adjusting prompts.
3. **Correct metrics but wrong lock** — compare eligibility, terms, rank order, shared caps, gating and the exact set of funded placements. Check whether an explicit ranking excluded a better candidate.
4. **Correct lock but wrong returned plan** — inspect each submission error, coverage checks, whether the lock was invalidated, and whether attempts were exhausted. Compare the last successful allocation to `calculations`.
5. **Plan accepted but evaluator fails** — compare artifact versions, replayed source, creative material identity, rendered prose, coverage results and judge verdict. Check for mixed runs before attributing the difference to model reasoning.
6. **Unexpected usage** — split planner, coverage, media, clearance and evaluation. Count HTTP attempts separately from responses. Inspect the jump after each large tool result and the number of repeated reads.

### Live run precautions

The sample command `python code/live_samples.py --openrouter --case case_14` is a historical reproduction entry point. It consumes provider quota. It sends the current model prompt and current cache state, so it cannot guarantee the previous seven responses. Use the saved action sequence for an exact tool-path replay and clearly label any mocked review.

The scored runner and evaluator overwrite their respective artifacts. Keep a consistent implementation revision, model configuration, cache and dataset across them. Never include keys in prompts, logs, Git, screenshots or bundles. The OpenRouter sample runner's free-model guard does not guarantee that a separately configured scored evaluator is free.

## 15. Risk register

Priorities below are engineering recommendations for the next iteration. They do not change the current acceptance rules.

| Priority | Risk | Observable symptom | Suggested control |
|---|---|---|---|
| High | Correct candidate lost after narrative or semantic veto | Valid allocation action followed by an all-budget hold | Preserve candidate and rejection separately. Classify the impact before changing funding. |
| High | Request quota exhausted before completion | Partial media cache, missing traces or a run ending mid-case | Preflight quota, record attempts, checkpoint cases, reserve evaluation capacity. |
| High | Unsupported funding from an omitted constraint | Arithmetic passes but decision contradicts the request | Test unseen wording, verify entity and date binding, retain semantic review for material conditions. |
| High | Double-counting or mixed measurement definitions | Pooled totals exceed what the source establishes | Record aggregation scope, require compatibility and distinguish reported events from unique subjects. |
| High | Creative clearance based on wrong asset or time window | A valid rate accompanies the wrong copy, CTA or segment | Preserve material identity and timestamps, verify audio and recheck actual served assets. |
| Medium | Correlated verifier and allocator defects | Identical wrong answers on replay | Independent small reference examples, hand-derived invariants and counterexamples. |
| Medium | Repeated evidence inflates input and latency | Each successive prompt grows even with little new information | Keep a compact working view and a complete local audit log. |
| Medium | Free-form statements name the wrong entity | Numbers exist but the narrative joins the wrong audience | Use typed facts with source IDs and targeted semantic checks. |
| Medium | Rules overfit the worked cases | Another sample passes after a patch while paraphrases fail | Test changed ID orders, dates, changed thresholds, ties and conflicting claims. |
| Medium | Missing or stale provider telemetry | Reported call count is lower than the account usage | Persist sanitized status, retry cause, stage and cache hit per attempt. |
| Medium | Overly verbose automatic rationale | Volume leaders appear even when the request is about another issue | Select relevant facts per request and retain the complete tables in the trace. |

## 16. Proposed direction, still unimplemented

The goal is to preserve the agent's ability to investigate a new question while reducing the number of round trips and repeated raw records. The following is a design proposal. It has no measured accuracy or cost result yet.

### Separate working context from audit history

Keep complete evidence, source rows, hashes, tool arguments, observations and provider usage locally. Send the model a compact view with the request, decisive brief clauses, applicable restrictions, per-placement summary, statuses and source handles. Every summary should allow a drill-down into its underlying evidence. A compact example might look like this.

```json
{
  "scope_id": "scope_57",
  "eligible": true,
  "ad_id": "ad_58",
  "delivery_ids": ["delivery_227"],
  "outcomes": 20,
  "primary": {"name": "cost_per_outcome", "value": 3.1, "status": "confirmed"},
  "secondary": {
    "name": "two_channel_publish_success_rate",
    "numerator": 20,
    "denominator": 25,
    "operator": ">=",
    "limit_pct": 89,
    "status": "confirmed",
    "meets_limit": false
  }
}
```

Only the proposed transport shape is illustrative. Keep scope labels, report IDs, objective units, comparability details and dates available in the surrounding evidence package or through linked lookups. Never compress a pending rate to zero or drop an excluded record that the user specifically asks to audit.

### Reduce calls without removing investigation

1. Prepare a default eligible comparison and an index of excluded scopes, experiments and media. Keep raw reports on demand.
2. Let the model request independent reads in one action group. Validate each argument against the case. Execute dependent operations in order. A clearance decision must precede the allocation that relies on it.
3. Keep arithmetic and source-bound rendering in code. Return only new observations and the current lock to the model. Preserve prior actions on disk.
4. Aim for one investigation decision and one qualitative response on straightforward cases. Give complex cases a bounded, explicitly measured allowance for extra tools.
5. Consider sharing evidence assessment between coverage and final evaluation. Removing the pre-submission reviewer changes what can reach the CSV. Demonstrate equivalent protection for material risks before making that change. Retain an independent scored verdict for every case.

### Distinguish types of uncertainty

| Proposed classification | Example | Appropriate consequence to test |
|---|---|---|
| Supported | Settled counts linked to the requested scope and event | Accept the supported claim, subject to the other checks. |
| Contradicted | A funded placement fails the protected threshold | Block the placement or require a corrected decision. |
| Unverifiable and material | A required creative approval is missing or a unique total is essential to a cap | Withhold affected spending until the condition can be established. |
| Unverifiable but outside the claim | No user-level identifiers for an analysis comparing separately reported first events | Disclose the limitation, avoid combined uniqueness claims and assess whether the comparison remains justified. |
| Presentation failure | Duplicate numeric prose while the lock is valid | Render deterministic facts and verify again. Never treat invalid citations as a formatting issue. |

This proposal must not turn “unknown” into a pass. A verifier should identify the requested claim, necessary evidence, missing evidence and decision impact. An unresolved issue that could reverse eligibility, spending or the selected winner needs a conservative result. A disclosure alone cannot repair a materially unsupported allocation.

## 17. Benchmark before redesign or rollout

A reasonable experiment is to compare the snapshot with a candidate implementation under the same fixtures and separately measure provider behavior.

| Phase | Evidence to collect | Decision it supports |
|---|---|---|
| Offline replay | All worked examples, captured failures, source replay, exact balances, failed and accepted coverage fixtures | Did a code change weaken a safety check or alter expected numeric behavior? |
| Counterexamples | Swap entity IDs, change cutoff by a day, reverse the operator, make a report pending, add a correction, repeat a subject or change a served window | Does the logic depend on actual evidence rather than a familiar example? |
| Small live sample | Include all objectives, ordinary rankings, exclusions, A/B risks, media, test deadlines and unanswerable claims | Which errors arise from model interpretation, tool interface or evidence quality? |
| Usage comparison | Input/output by stage, median and high-percentile calls, total attempts, latency, cache reuse, quota failures and cost per accepted case | Can the system finish the scored workload with room for evaluation and retries? |
| Full rehearsal | Validate resumability, cache provenance, exactly 500 unique IDs, trace consistency and evaluator coverage | Can a complete internally consistent submission be produced? |

Track the fraction of cases with a correct allocation **before** narrative review separately from the accepted final allocation rate. Measure false holds, unsafe accepts and genuine justified holds. Also record requests with missing subtasks, rejected citations and model disagreements. A lower token count is only useful if evidence quality and decision safety survive.

An initial target of 5,000–10,000 planning tokens per straightforward request would represent roughly 84–92% less usage than this one latest run. This is a target for measurement. It is not established performance. Report complex cases separately, keep the same definition of included stages and avoid inferring population accuracy from repeated runs of one case.

**Decision still open.** How much evidence must the model see immediately, which uncertainties can change funding, and how much independent review is affordable? The current traces identify those questions. They do not establish that a fixed two-call architecture, a different VLM or a longer retry loop will solve them.
