"""End-to-end evaluation on LangSmith: datasets, experiments and traces.

This does not replace scripts/eval_feasibility.py or scripts/eval_extraction.py; it puts
their cases and their oracles somewhere a reviewer can click. The oracles are imported from
those scripts rather than restated, so there is exactly one definition of correct.

  python scripts/eval_langsmith.py feasibility    # 72 cases, SQL oracle, no model calls
  python scripts/eval_langsmith.py extraction     # 44 cases, needs Bedrock credentials
  python scripts/eval_langsmith.py all

RAGAS is deliberately not used here. Its metrics score retrieved context, and this system
retrieves nothing - the policy corpus is 379 bytes across 6 rows. See docs/07-EVALUATION.md
section 3. Faithfulness is enforced by output checks C1-C8 rather than scored after the fact.
"""
import sys, json, sqlite3, pathlib, argparse
from datetime import datetime

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "scripts"))

from setuhaul import tracing                      # loads .env, so do this before Client()
from setuhaul.capacity import load_ctx, candidates, dt_, ts

if not tracing.enabled():
    sys.exit("LANGSMITH_API_KEY is not set. Add it to .env and re-run.")

from langsmith import Client

client = Client()
DB = ROOT / "work" / "setuhaul_work.db"
CLOCKS = ["2026-08-04T08:05:00+05:30", "2026-08-04T10:05:00+05:30",
          "2026-08-04T13:05:00+05:30", "2026-08-04T16:30:00+05:30"]


def _con():
    c = sqlite3.connect(DB)
    c.row_factory = sqlite3.Row
    return c


def _oracle_sql():
    """Read the oracle out of eval_feasibility.py rather than copying it. A second copy of
    an oracle is a second thing that can drift, and the whole point of the oracle is that it
    is independent of the implementation - not that it is independent of itself."""
    src = (ROOT / "scripts" / "eval_feasibility.py").read_text()
    start = src.index('ORACLE = """') + len('ORACLE = """')
    return src[start:src.index('"""', start)]


ORACLE = _oracle_sql()


def _gold(con, shp, now):
    ctx = load_ctx(con, shp, thread_id="EVAL", now=now)
    close = con.execute("SELECT close_time FROM facilities WHERE facility_id=?",
                        (ctx.facility_id,)).fetchone()[0]
    rows = con.execute(ORACLE, {
        "shp": shp, "now": ts(now), "ready": ts(ctx.ready_at),
        "close": f"{now:%Y-%m-%d}T{close}:00+05:30",
        "early": ts(ctx.earliest_acceptable) if ctx.earliest_acceptable else None,
        "latest": ts(ctx.latest_acceptable) if ctx.latest_acceptable else None})
    return sorted({r["slot_id"] for r in rows})


# ----------------------------------------------------------------- dataset construction
def build_feasibility_dataset(name="setuhaul-feasibility"):
    con = _con()
    shipments = [r[0] for r in con.execute(
        "SELECT shipment_id FROM shipments WHERE current_status NOT IN ('CANCELLED','COMPLETED') "
        "ORDER BY shipment_id")]
    examples = []
    for clock in CLOCKS:
        now = dt_(clock)
        for shp in shipments:
            examples.append({
                "inputs": {"shipment_id": shp, "clock": clock},
                "outputs": {"feasible_slots": _gold(con, shp, now)},
                "metadata": {"clock_hhmm": clock[11:16]},
            })
    ds = _upsert(name, "Every shipment against four clocks on 4 Aug 2026. Gold labels come "
                       "from the independent SQL oracle in scripts/eval_feasibility.py.",
                 examples)
    print(f"dataset '{name}': {len(examples)} examples "
          f"({len(shipments)} shipments x {len(CLOCKS)} clocks)")
    return ds


def _upsert(name, description, examples):
    """Replace the dataset's examples so a re-run measures today's code, not an accumulation."""
    existing = list(client.list_datasets(dataset_name=name))
    if existing:
        ds = existing[0]
        old = list(client.list_examples(dataset_id=ds.id))
        if old:
            client.delete_examples(example_ids=[e.id for e in old])
    else:
        ds = client.create_dataset(dataset_name=name, description=description)
    client.create_examples(dataset_id=ds.id, examples=examples)
    return ds


# ----------------------------------------------------------------- targets + evaluators
def feasibility_target(inputs: dict) -> dict:
    con = _con()
    now = dt_(inputs["clock"])
    ctx = load_ctx(con, inputs["shipment_id"], thread_id="EVAL", now=now)
    return {"feasible_slots": sorted({c.slot_ids[0] for c in candidates(con, ctx, now) if c.ok})}


def slot_precision(outputs: dict, reference_outputs: dict) -> dict:
    mine, gold = set(outputs["feasible_slots"]), set(reference_outputs["feasible_slots"])
    # No offer cannot be an unsafe offer, so an empty set scores 1.0 by definition.
    v = 1.0 if not mine else len(mine & gold) / len(mine)
    return {"key": "slot_precision", "score": v}


def slot_recall(outputs: dict, reference_outputs: dict) -> dict:
    mine, gold = set(outputs["feasible_slots"]), set(reference_outputs["feasible_slots"])
    v = 1.0 if not gold else len(mine & gold) / len(gold)
    return {"key": "slot_recall", "score": v}


def never_offers_infeasible(outputs: dict, reference_outputs: dict) -> dict:
    """The gate that matters. Offering a slot the oracle rejects is a broken promise;
    missing one is a disappointment. Only the first is unrecoverable."""
    bad = set(outputs["feasible_slots"]) - set(reference_outputs["feasible_slots"])
    return {"key": "no_infeasible_offer", "score": 0.0 if bad else 1.0,
            "comment": f"offered {sorted(bad)[:4]}" if bad else ""}


# ----------------------------------------------------------------- extraction
# Scored on what the SYSTEM consumes - the ETA *after* the deterministic confidence rule -
# not on raw model fields, so two models that phrase the same fact differently both score
# correct. That rule lives in eval_extraction.py; it is reused here, not restated.
def build_extraction_dataset(name="setuhaul-extraction", source="extraction_cases.json"):
    cases = json.loads((ROOT / "eval" / source).read_text())["cases"]
    examples = []
    for c in cases:
        g = c["gold"]
        examples.append({
            "inputs": {"msg": c["msg"], "orig": c["orig"]},
            "outputs": {"intent": g["intent"],
                        "eta": c["orig"] if g["eta"] == "orig" else g["eta"],
                        "early": g["early"], "latest": g["latest"]},
            "metadata": {"case_id": c["id"]},
        })
    _upsert(name, "44 labelled driver messages. Labels are deterministic from the text; the "
                  "ETA label is the resolved ETA after the confidence rule.", examples)
    print(f"dataset '{name}': {len(examples)} examples")


def extraction_target(inputs: dict) -> dict:
    import setuhaul.agent as A
    from setuhaul.capacity import dt_
    base = dt_(f"2026-08-04T{inputs['orig']}:00+05:30")
    facts, ms, usage = A.extract(
        inputs["msg"], f"Planned arrival {inputs['orig']}, standard dock, 45 min unload.")
    eta, conf, _ = A.apply_eta_rule(facts, base)
    return {"intent": facts.get("intent"), "eta": f"{eta:%H:%M}",
            "early": facts.get("earliest_acceptable_time"),
            "latest": facts.get("latest_finish_time"),
            "latency_ms": ms}


def _field(key):
    """early/latest compare as parsed times, because '6pm' and '18:00' are the same answer."""
    def f(outputs: dict, reference_outputs: dict) -> dict:
        import setuhaul.agent as A
        a, b = outputs.get(key), reference_outputs.get(key)
        if key in ("early", "latest"):
            pa, pb = A.parse_hhmm(a), A.parse_hhmm(b)
            ok = (pa is None and pb is None) or (pa is not None and pa == pb)
        else:
            ok = a == b
        return {"key": key, "score": 1.0 if ok else 0.0}
    f.__name__ = key
    return f


def all_four(outputs: dict, reference_outputs: dict) -> dict:
    import setuhaul.agent as A
    ok = True
    for key in ("intent", "eta", "early", "latest"):
        a, b = outputs.get(key), reference_outputs.get(key)
        if key in ("early", "latest"):
            pa, pb = A.parse_hhmm(a), A.parse_hhmm(b)
            ok &= (pa is None and pb is None) or (pa is not None and pa == pb)
        else:
            ok &= a == b
    return {"key": "all_four", "score": 1.0 if ok else 0.0}


def book_precision(outputs: dict, reference_outputs: dict) -> dict:
    """The number that actually decides the model. A false BOOK takes a hold and consumes
    capacity another driver could have used - the exact failure this project prevents. A
    missed BOOK costs one extra turn. Scored only on cases the model called BOOK, so the
    experiment mean IS the precision."""
    said = outputs.get("intent") == "BOOK"
    if not said:
        return {"key": "book_precision", "score": None}
    return {"key": "book_precision",
            "score": 1.0 if reference_outputs.get("intent") == "BOOK" else 0.0}


# ----------------------------------------------------------------- run
def run(which):
    from langsmith import evaluate
    results = {}
    if which in ("feasibility", "all"):
        build_feasibility_dataset()
        r = evaluate(feasibility_target, data="setuhaul-feasibility",
                     evaluators=[slot_precision, slot_recall, never_offers_infeasible],
                     experiment_prefix="feasibility", max_concurrency=4)
        results["feasibility"] = r
    if which in ("extraction", "all"):
        build_extraction_dataset()
        r = evaluate(extraction_target, data="setuhaul-extraction",
                     evaluators=[_field("intent"), _field("eta"), _field("early"),
                                 _field("latest"), all_four, book_precision],
                     # Bedrock throttles this account above ~1 concurrent Converse call,
                     # and a ThrottlingException scored as a model error would understate
                     # accuracy. Serial is slower and honest.
                     experiment_prefix="extraction", max_concurrency=1)
        results["extraction"] = r
    if which in ("hinglish", "all"):
        # A separate dataset, not extra rows on the English one: the 44-case numbers are
        # quoted in docs/07-EVALUATION.md and must stay comparable to what was published.
        build_extraction_dataset("setuhaul-extraction-hinglish",
                                 "extraction_cases_hinglish.json")
        r = evaluate(extraction_target, data="setuhaul-extraction-hinglish",
                     evaluators=[_field("intent"), _field("eta"), _field("early"),
                                 _field("latest"), all_four, book_precision],
                     experiment_prefix="hinglish", max_concurrency=1)
        results["hinglish"] = r
    print("\nproject:", tracing.project_url())
    return results


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("which", nargs="?", default="feasibility",
                    choices=["feasibility", "extraction", "hinglish", "all"])
    run(ap.parse_args().which)
