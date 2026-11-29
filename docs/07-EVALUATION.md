# Evaluation

Three things are measured, each against an oracle that does not share the implementation's opinion.
Everything here is produced by a script in `scripts/`, and every number can be reproduced.

## 1. Feasibility — the number that must be perfect

`scripts/eval_feasibility.py` compares the Python capacity core against an **independent SQL
oracle** over 18 shipments × 4 clocks = **72 cases**, roughly 1,600 slot decisions.

| metric | result | gate |
|---|---|---|
| Precision | **1.0000** | 1.0 — never offer an infeasible slot |
| Recall | **1.0000** | ≥ 0.90 |
| True positives | 1,584 | |
| False positives / negatives | 0 / 0 | |

**Why precision is a gate and recall is not.** Missing a feasible slot disappoints a driver.
Offering an infeasible one breaks a promise. Only the first is recoverable.

**What this evidence is worth.** Two implementations I wrote agreeing rules out transcription
errors and off-by-one mistakes. It does **not** rule out a shared misreading of the brief, because
the same person read the brief twice. It is strong evidence of internal consistency, not of
correctness against SetuHaul's actual intent.

Getting to agreement surfaced three real bugs, which is the point of writing the oracle separately:

1. **SQLite's `datetime()` converts an offset-bearing timestamp to UTC and drops the offset**, so
   `'2026-08-04 04:10:00'` was string-compared against `'2026-08-04T09:00:00+05:30'`. Space sorts
   before `T`, so the comparison was always true and the duration check silently did nothing.
2. **A missing `LAST_NEW_START_TIME` rule defaulted to Jaipur's 21:00**, applying one facility's
   policy to another. It now falls back to that facility's own closing time.
3. **A missing `HEAVY_DOCK_REQUIRED_KG` rule made `weight <= NULL` evaluate to NULL**, and
   `NULL OR false` excluded the row — silently rejecting *every* Gurugram slot. Gurugram has one
   of the five rules Jaipur has, so this is a live governance gap, not a test artifact.

## 2. Extraction — four models on 44 labelled cases

`scripts/eval_extraction.py`. Labels are deterministic from the message text. Scoring is on what
the system consumes — the ETA **after** the deterministic confidence rule — not on raw model
fields, so two models that phrase the same fact differently both score correct.

| model | intent | eta | earliest | latest | all four | p50 | p95 |
|---|---|---|---|---|---|---|---|
| **nova-micro** | 0.841 | 0.955 | 0.977 | 0.977 | **0.773** | **843 ms** | 4032 ms |
| nova-lite | 0.818 | 0.932 | 1.000 | 1.000 | 0.750 | 910 ms | 3832 ms |
| nova-2-lite | **0.955** | 0.568 | 0.864 | 0.886 | 0.500 | 1119 ms | 3587 ms |
| nova-pro | 0.864 | 0.909 | 0.977 | 1.000 | 0.750 | 907 ms | 1859 ms |

**44 cases means one case is 2.3 points.** Differences under about five points are not meaningful
here, so micro / lite / pro are tied on "all four" and nova-2-lite is genuinely worse.

### Five-way intent accuracy fails the gate on every model — and that is a design signal

No model reaches 0.95 on intent. Scaling up does not fix it: nova-pro is no better than nova-micro.
Looking at the failures explains why. "Reaching around 11:20, any slot after 12?" is scored
REPORT_DELAY by the model and ASK_OPTIONS by my label, and **both readings are defensible** — the
driver did both. The metric was measuring an ambiguity in my labels as if it were a model error.

So the architecture changed rather than the model. The system no longer branches on five-way
intent. It asks **one** question, because only one thing is irreversible: *did the driver
explicitly ask to book?* A hold is taken only on an explicit booking request; everything else shows
options and reserves nothing.

### The number that actually decides the model

| model | BOOK precision | BOOK recall |
|---|---|---|
| **nova-micro** | **1.000** | 0.600 |
| nova-lite | **0.625** | 1.000 |
| nova-2-lite | 0.833 | 1.000 |
| nova-pro | 1.000 | 0.800 |

The costs are asymmetric. A false BOOK takes a hold and consumes capacity another driver could have
used — the exact failure this project exists to prevent. A missed BOOK costs one extra turn.

**nova-micro never books a driver who did not ask.** nova-lite does so in 37.5% of its BOOK calls,
which disqualifies it regardless of its better recall. nova-pro is equally safe with better recall,
but costs roughly 20× per token and is no faster at p50, so it earns its place only off the hot
path.

### Decision

| step | model | reason |
|---|---|---|
| Box 4 — extract | `apac.amazon.nova-micro-v1:0` | BOOK precision 1.000, fastest p50, closed tool schema |
| Box 11 — reply | `apac.amazon.nova-micro-v1:0` | content is already fixed; checks C1–C8 need the final token, so a slow drafter is pure latency |
| Escalation summary | `apac.amazon.nova-pro-v1:0` | off the hot path, where latency and cost stop mattering |

**Revisit if:** BOOK precision drops below 1.000 on a larger set; or extraction ETA accuracy falls
below 0.95; or real traffic contains languages the 44 cases do not. The move would be to **lite**
for the extra recall, not to pro.

## 3. No vector database, and no retrieval metrics

The policy corpus measures **379 bytes across 6 rows**. There is nothing to retrieve, so
**faithfulness is enforced rather than scored**: output checks C1–C8 reject any reply naming a dock
or a time that is not present in the tool output. A reply cannot be unfaithful and still be sent.

**MRR, context recall and context precision are deliberately not reported.** There is no ranked
document retrieval in this system, so those numbers would be decorative. Reporting a retrieval
metric for a system with no retrieval is worse than reporting nothing.

Retrieval gets revisited when any of these becomes true, and the `policy_lookup(facility_id, topic)`
tool seam already exists so it can be added without touching the agent, the prompts or this harness:

1. the policy corpus exceeds roughly 50 KB, or
2. facility rules stop fitting the `facility_rules` key/value shape, or
3. two facilities' policies conflict and need precedence, or
4. coordinators start asking free-text policy questions, or
5. a measured answer needs a document the database does not hold.

## 4. Hinglish — the measured gap, and it is large

The 44 cases above are English. SetuHaul's drivers write romanised Hindi mixed with English,
so `eval/extraction_cases_hinglish.json` **mirrors 20 of the 44**: same clock, same gold label,
only the language of the message changes. A difference between the two columns is therefore
attributable to language and not to different content.

Both columns below are the **same 20 situations**, scored the same way, on the same model
(`nova-micro`). The English column is the 20 source cases taken out of the 44-case run, not the
full-set average, so the two columns differ only in language.

| metric | English (the 20 source cases) | **Hinglish (the 20 mirrors)** |
|---|---|---|
| intent | 0.850 | **0.700** |
| eta | 1.000 | **0.800** |
| earliest | 1.000 | **0.900** |
| latest | 0.950 | **0.950** |
| **all four** | **0.800** | **0.450** |

**Accuracy roughly halves.** This is the weakest number in the project and it is reported
rather than omitted, because a 3PL in Jaipur will receive these messages on day one.

### It fails safe, which is the one piece of good news

**The model answered BOOK zero times across all 20 Hinglish cases**, including the three that
were explicit booking requests. Intents produced: 13 REPORT_DELAY, 4 ASK_OPTIONS, 3 CHECK_STATUS.

So BOOK precision stays at 1.000 — trivially, because BOOK never fires — while BOOK recall goes
to **0.000**. Given the asymmetry established in section 2, that is the right direction to fail:
a missed booking costs one extra turn, a phantom booking consumes capacity another driver needed.
The system degrades into "shows options, books nothing" rather than into double-booking.

### Two specific, fixable failure modes

1. **Hindi relative-time words are misparsed.** *"aadha ghanta late"* (half an hour) resolved to
   +60 min, not +30. *"Do ghante peeche"* (two hours behind) at a 07:00 plan resolved to 08:00
   instead of 09:00 — the direction was right and the magnitude was not. *derh* (one and a half)
   is in the set for the same reason.
2. **Hindi booking verbs are not recognised as intent to book.** *"book kar do"* scored
   ASK_OPTIONS; *"dock mil sakta hai kya?"* scored CHECK_STATUS. Both are unambiguous booking
   requests to any Hindi speaker.

Neither needs a different model. Both are prompt and few-shot problems in `prompts.EXTRACT_SYSTEM`,
which currently contains no Hinglish exemplar at all. The honest statement today is that this is
**measured and not yet fixed**; the experiment is in LangSmith so the fix can be verified against
the same 20 cases rather than argued about.

## 5. Where these numbers come from, and how to re-run them

Every experiment above is reproducible and visible, not just quoted:

```
python scripts/eval_langsmith.py feasibility   # 72 cases, SQL oracle, no model calls
python scripts/eval_langsmith.py extraction    # 44 cases, needs Bedrock credentials
python scripts/eval_langsmith.py hinglish      # the 20 mirrored cases
```

Datasets and experiments land in the LangSmith project `setuhaul-dock-agent`.

**Public, read-only, no account needed** — the cases and their gold labels:

| dataset | cases | link |
|---|---|---|
| Feasibility | 72 | <https://smith.langchain.com/public/32a7b061-cdfe-4c9d-aac6-d4e040c8c5d2/d> |
| Extraction (English) | 44 | <https://smith.langchain.com/public/6becb81f-d9af-4ba2-b964-0c6648b4f8c5/d> |
| Extraction (Hinglish) | 20 | <https://smith.langchain.com/public/ee4f2d3d-1a51-4884-b57f-f0879ef7be4f/d> |

Two traces, one of each shape, showing the eleven boxes as a tree with token counts on
boxes 4 and 11:

- A turn answered automatically — <https://smith.langchain.com/public/27d24201-012c-4b64-b08d-74e4e49aec40/r>
- A turn routed to a human — <https://smith.langchain.com/public/bca5fc8c-192e-4023-af65-d24259c71fd6/r>
 The oracle is read
out of `scripts/eval_feasibility.py` rather than restated, so there is exactly one definition of
correct. Feasibility reproduced at precision 1.0000 and recall 1.0000 over all 72 cases.

Every driver turn also emits a trace: a parent `driver_turn` run with one child per box, boxes 4
and 11 typed as `llm`. `decision_audit.trace_id` carries the trace id, so an audit row read six
weeks later still points at the turn that produced it. Tracing is optional by construction — with
no `LANGSMITH_API_KEY` every call is a no-op and the deployed Lambda behaves exactly as before.

**Bedrock throttles this account above roughly one concurrent Converse call**, so the model
experiments run serially. A ThrottlingException scored as a model error would understate accuracy.

### Cost, now measured rather than projected

This was previously listed as not measured. It now is, because the LangSmith spans carry
Bedrock's `inputTokens`/`outputTokens` and the workspace has a price entry for the model.

The price is **$0.037 / $0.148 per million tokens in/out**, which is `nova-micro` in
**ap-southeast-2** specifically, taken from the AWS Price List API
(`APS2-NovaMicro-input-tokens` at $0.000037 per 1K). It is **not** the widely quoted US
figure of $0.035 / $0.14 — Sydney is dearer, and using the US number would have understated
every total here.

| measure | value |
|---|---|
| Cost of one full nine-scenario run (19 turns) | **$0.001109** |
| Median cost of one `extract` call | ~$0.000046 |
| Median cost of one `reply` call | ~$0.000031 |
| **Cost per resolved exception** | **under $0.0001** |

At roughly a hundredth of a US cent per driver turn, the model is not the cost of this
system — RDS and a NAT gateway are, which is what doc 03 already argued from the Ramco
pilot's numbers. This figure is now a measurement of this project rather than a projection
from someone else's.

## 6. Behavioural evidence

`docs/TRANSCRIPTS.md` — nine cases generated by running the system, covering the ladder plus a
duplicate, an ambiguous driver and an adversarial message.
`docs/INTEGRITY_PROOF.json` — 20 concurrent claims on one slot, 10 repeats, one booking every time.

## 7. What is still not measured

- Accuracy on Hindi beyond the 20 mirrored cases, and on Devanagari script rather than
  romanised Hinglish.
- Whether coordinators accept the automation rate in practice.
