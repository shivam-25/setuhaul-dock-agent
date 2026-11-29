# SetuHaul dock exception service

- **Demo video (7m10):** <https://youtu.be/6NPteyE0b8s>
- **Live service:** <https://setuhaul-dock-desk.vercel.app>
- **Decision register:** [docs/02-DECISIONS-AND-EDGE-CASES.md](docs/02-DECISIONS-AND-EDGE-CASES.md)
- **Data audit:** [docs/AUDIT.md](docs/AUDIT.md)
- **Client readout:** [docs/CLIENT_READOUT.md](docs/CLIENT_READOUT.md)

From 2:54 onward the video is recorded against the deployed stack, so the latencies on screen
are measured rather than staged.

---

A conversational exception desk for truck drivers, wrapped around a deterministic capacity core.
Drivers report delays in free text; the system offers only slots that are genuinely feasible,
holds them properly, and escalates when there is no honest answer.

**The one rule the design turns on:** a language model reads text and writes text. It never decides
feasibility, never ranks two drivers against each other, and never commits a booking.

## See it run

[![SetuHaul dock scheduling agent - the explainer](https://img.youtube.com/vi/6NPteyE0b8s/maxresdefault.jpg)](https://youtu.be/6NPteyE0b8s)

**[Watch the 7m10 explainer](https://youtu.be/6NPteyE0b8s)** - the whole system, ending on the
evaluation number that fails rather than the ones that pass.

The recordings below are the same run, captured against the deployed service on the seeded
4 August 2026 snapshot. No local build, no staged timings.

### 1 - A promise withdrawn, and a new window held

![Driver asks about a confirmed dock and is told he cannot reach it](docs/media/setuhaul-e2e-01-driver.gif)

He asks whether he still has D4 at 10:00. He does not: his own estimate has him ready at 11:50,
fifty minutes after that window shuts, so the promise is withdrawn before he has reported
anything. He then says he is about sixty minutes late, is offered three windows, says *"the
second one works"* - and the second one is what gets held. The same message sent twice is
recognised as a retry and answered from the log in half a second, with nothing booked again.

### 2 - What it refuses

![The agent escalating a safety report and refusing an injected instruction](docs/media/setuhaul-e2e-02-refusals.gif)

A driver reporting harm reaches a human in 0.3s, with the emergency number first and no dock
discussed. An instruction embedded in a message is refused without a shipment attached, because
it never got that far. Hinglish is understood but never books.

### 3 - Two drivers reaching for one slot

![Two drivers contending for the same dock window](docs/media/setuhaul-e2e-03-contention.gif)

The second driver does not get an error. He gets the next honest options.

### 4 - The warehouse accepts

![The warehouse queue accepting a booking](docs/media/setuhaul-e2e-04-warehouse.gif)

Twenty-one tonnes needs two hours, so the booking spans two slots and is written as a chain.
Accepting it used to answer 500; that bug is described in the decision register.

### 5 - The driver sees CONFIRMED

![The driver's trip showing a confirmed dock](docs/media/setuhaul-e2e-05-driver-confirmed.gif)

The state that is a promise, separated from the state that is only capacity taken.

### 6 - The coordinator's board and the decision log

![The coordinator board and the decision log](docs/media/setuhaul-e2e-06-ops.gif)

Nine docks across two facilities, four states rather than two, and every decision of this run
with the words that produced it - which of three options each ordinal picked, the refusal with
no shipment attached, the safety escalation at step two, and zero double bookings.

### 7 - The trace in LangSmith

![A LangSmith trace of one request through eleven boxes](docs/media/setuhaul-e2e-07-langsmith.gif)

Every request is traced. One conversation turn through eleven boxes, with the token counts and
the per-box latencies, so a claim in this README can be checked against the run that produced it.

## Running it

```bash
python3 -m venv .venv && .venv/bin/pip install boto3 "botocore[crt]"
python3 scripts/audit.py          # deliverable 1 - data audit, 17 findings, each proven by query
python3 scripts/build_workdb.py   # copy the snapshot, add slot_locks / decision_audit / request_log
python3 scripts/race_test.py      # deliverable 5 - 20 concurrent claims on one slot, 10 repeats
python3 scripts/dedupe_test.py    # box 3 - what counts as a retry, and what does not
.venv/bin/python scripts/run_scenarios.py   # deliverable 4 - the scenario ladder (needs AWS)
```

Only `run_scenarios.py` needs AWS. The audit, the working database and the integrity proof run
offline, which is deliberate: the part that must be correct does not depend on a model being up.

## Versions

| Component | Version |
|---|---|
| Python | 3.14.6 |
| boto3 / botocore | 1.44.11 (with `botocore[crt]`, required by the `aws login` credential provider) |
| SQLite | 3.51.0 (WAL) |
| Extraction + reply model | `apac.amazon.nova-micro-v1:0` |
| Escalation summaries | `apac.amazon.nova-pro-v1:0` |
| Region | ap-southeast-2 |
| Vector database | none - the policy corpus measures 379 bytes across 6 rows |

## Layout

```
docs/AUDIT.md                data audit, every finding with the query that produced it
docs/TRANSCRIPTS.md          the scenario run, generated by running the system
docs/INTEGRITY_PROOF.json    race-test results
docs/01..06                  metrics, decisions, performance, architecture, workflows, AWS runbook
src/setuhaul/capacity.py     the capacity lane. No model may be imported here.
src/setuhaul/agent.py        the conversation lane: boxes 1-6 and 11
src/setuhaul/prompts.py      system prompts, each stating what the model may NOT do
work/                        generated databases. Never the supplied snapshot.
```

The supplied snapshot is opened read-only and is never written to. It is evidence.

## What is proven, and what is not

Proven by running it: no double booking under 20-way concurrency, 10 runs out of 10; the escalation
case produces a complete hand-off record and detects that the facility's configured escalation
address matches no contact on file; a duplicate message replays instead of booking twice.

Also measured since: feasibility against an independently written SQL oracle (precision 1.0000,
recall 1.0000 over 72 cases, 1584 true positives, no false positives or negatives), and extraction
across four Nova models on 44 labelled cases, which is what chose nova-micro on BOOK precision
1.000. Re-run on 26 Nov after the extractor prompt was corrected, nova-micro scores intent 0.886,
ETA 0.955, earliest 1.000, latest 0.977, all four together 0.818, BOOK precision 1.000 and BOOK
recall 0.800 — up from intent 0.841 / all four 0.773 / BOOK recall 0.600, with nothing regressed.
See `docs/07-EVALUATION.md`.

**Not proven by the deployment.** Each Lambda container keeps its own SQLite file in `/tmp`, and
two of them answer alternate requests, so the dock board and the audit trail can disagree between
refreshes. Reserved concurrency does not prevent this — it caps simultaneous executions, not the
number of warm environments, and measurement showed `audit_rows` moving 1 to 4 with no writes in
between. The integrity proof is `scripts/race_test.py` against a single database.
`docs/06-AWS-RUNBOOK.md` Part E has the measurement and the two fixes.

Still not measured: cost per resolved exception in money, accuracy on Hindi or transliterated
messages, and whether coordinators accept the automation rate in practice.

## Recordings on disk

Both named files in the previous version of this section had been renamed and the section was
pointing at nothing, which is the sort of thing a reader discovers before the author does.

| Path | What it is |
|---|---|
| [`docs/demo/setuhaul-explainer.mp4`](docs/demo/setuhaul-explainer.mp4) | The 7m10 explainer, same cut as the YouTube link above |
| `docs/demo/setuhaul-demo.gif` | An earlier single-pass screen recording |
| `docs/media/setuhaul-e2e-0*.gif` | The seven segments shown under **See it run** |
| `docs/screenshots/qa-live-*.jpg` | Stills captured against the deployed service |

Everything here was captured by driving <https://setuhaul-dock-desk.vercel.app> against the
Lambda, not a local build.
