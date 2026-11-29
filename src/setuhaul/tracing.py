"""LangSmith tracing, optional by construction.

The agent must behave identically whether or not tracing is configured, so every function
here is a no-op that returns None when LANGSMITH_API_KEY is absent, and `handle()` never
branches on the result. That matters because the deployed Lambda has no key and must not
acquire a new failure mode in exchange for observability. Every call is also wrapped in a
bare except: a tracing backend that cannot be reached must not take the agent down with it.

Why a hand-rolled client rather than @traceable: the eleven boxes are not eleven Python
functions. `handle()` records them through one local `box()` helper, so the whole turn tree
comes from a single seam. Decorating would have meant restructuring working code to suit
the tracing library, which is the wrong way round.

Two things the SDK does not do for you when you call create_run directly:
  - `dotted_order` is mandatory and is what builds the tree. It is
    `<start time as %Y%m%dT%H%M%S%f>Z<run uuid>`, and a child's value is its parent's
    value, a dot, then its own segment. Omitting it returns 400.
  - a workspace-scoped Service Key needs the workspace id as well as the key, or every
    call returns 403. LANGSMITH_WORKSPACE_ID carries it.
"""
from __future__ import annotations

import contextvars
import os
import pathlib
import uuid
from datetime import datetime, timedelta, timezone

_ROOT = pathlib.Path(__file__).resolve().parents[2]


def _load_dotenv() -> None:
    """The project reads plain os.environ and has no dotenv dependency; keep it that way."""
    f = _ROOT / ".env"
    if not f.exists():
        return
    try:
        for line in f.read_text().splitlines():
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            k, _, v = line.partition("=")
            os.environ.setdefault(k.strip(), v.strip().strip('"').strip("'"))
    except Exception:
        return


_load_dotenv()

PROJECT = os.environ.get("LANGSMITH_PROJECT", "setuhaul-dock-agent")
_WORKSPACE = os.environ.get("LANGSMITH_WORKSPACE_ID")
_ENABLED = bool(os.environ.get("LANGSMITH_API_KEY"))

_client = None
if _ENABLED:
    try:
        from langsmith import Client
        _client = Client()
    except Exception:
        _ENABLED = False


def enabled() -> bool:
    return bool(_ENABLED and _client is not None)


# The trace id has to reach audit(), which is called from a dozen places deep inside the
# turn. A context variable carries it without threading an argument through every one of
# them, and it is correct under concurrency in a way a module global would not be.
_current_trace: contextvars.ContextVar[str | None] = contextvars.ContextVar(
    "setuhaul_trace_id", default=None)


def set_current_trace(trace_id):
    return _current_trace.set(trace_id)


def reset_current_trace(token):
    try:
        _current_trace.reset(token)
    except Exception:
        return


def current_trace_id():
    return _current_trace.get()


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _dotted(t: datetime, rid: str) -> str:
    return t.strftime("%Y%m%dT%H%M%S%f") + "Z" + str(rid)


class Turn:
    """One driver turn. `trace_id` is written into decision_audit so an audit row taken
    six weeks later still points at the trace that produced it."""

    def __init__(self, trace_id: str, dotted: str):
        self.trace_id = trace_id
        self.dotted = dotted
        self._n = 0

    def next_child_time(self) -> datetime:
        # Child ordering is by dotted_order string, so each child needs a distinct,
        # increasing timestamp even when two boxes complete inside the same microsecond.
        self._n += 1
        return _now() + timedelta(microseconds=self._n)


def start_turn(*, request_id, message, driver_id, thread_id, shipment_id=None) -> Turn | None:
    if not enabled():
        return None
    rid = str(uuid.uuid4())
    started = _now()
    dotted = _dotted(started, rid)
    try:
        _client.create_run(
            id=rid, trace_id=rid, dotted_order=dotted, name="driver_turn",
            run_type="chain", project_name=PROJECT, start_time=started,
            inputs={"message": message, "driver_id": driver_id,
                    "thread_id": thread_id, "shipment_id": shipment_id},
            extra={"metadata": {"request_id": request_id}},
        )
    except Exception:
        return None
    return Turn(rid, dotted)


def box_span(turn: Turn | None, *, n, name, note, ms=None, inputs=None, outputs=None,
             usage=None, model=None):
    """One of the eleven boxes, as a child run. Boxes 4 and 11 are the model calls, so they
    are typed `llm` and the rest `tool`; that is what makes the tree readable in the UI."""
    if turn is None or not enabled():
        return
    cid = str(uuid.uuid4())
    t = turn.next_child_time()
    try:
        _client.create_run(
            id=cid, trace_id=turn.trace_id, parent_run_id=turn.trace_id,
            dotted_order=turn.dotted + "." + _dotted(t, cid),
            name=f"{n}_{name}", run_type="llm" if str(n) in ("4", "11") else "tool",
            project_name=PROJECT, start_time=t, end_time=t,
            inputs=inputs or {},
            # Token counts must sit in `outputs` under `usage_metadata`. Passing
            # usage_metadata as a top-level create_run kwarg is accepted silently by the
            # SDK and then dropped, which is why the Cost & Tokens panels read zero.
            outputs={"note": note, **({} if outputs is None else outputs),
                     **({"usage_metadata": {
                            "input_tokens": usage.get("inputTokens", 0),
                            "output_tokens": usage.get("outputTokens", 0),
                            "total_tokens": usage.get(
                                "totalTokens",
                                usage.get("inputTokens", 0) + usage.get("outputTokens", 0))}}
                        if usage else {})},
            # ls_model_name is what LangSmith prices a run against; without it the Cost
            # panels stay empty even when token counts are present. Bedrock returns
            # inputTokens/outputTokens, which are renamed here to the keys LangSmith reads.
            extra={"metadata": {k: v for k, v in
                                {"latency_ms": ms, "box": str(n), "ls_model_name": model,
                                 "ls_provider": "amazon_bedrock" if model else None}.items()
                                if v is not None}},
        )
    except Exception:
        return


def end_turn(turn: Turn | None, *, route=None, reply=None, boxes=None, error=None,
             request_id=None):
    if turn is None or not enabled():
        return
    try:
        _client.update_run(
            run_id=turn.trace_id, end_time=_now(), error=error,
            outputs={"route": route, "reply": reply, "boxes": boxes or []},
            extra={"metadata": {"request_id": request_id}} if request_id else None,
        )
        _client.flush()
    except Exception:
        return


def project_url() -> str | None:
    """Where a reviewer looks. Org id comes from the key's own workspace scope."""
    if not _WORKSPACE:
        return "https://smith.langchain.com/"
    return f"https://smith.langchain.com/o/{_WORKSPACE}/projects/p/{PROJECT}"
