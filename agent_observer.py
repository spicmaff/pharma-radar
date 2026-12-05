"""Process-local, thread-safe observation of real dossier adapter boundaries.

No simulated event is emitted for a cache hit, skipped call, source text or LLM
message. Nested boundaries have parent IDs and must not be interpreted as
independent experiments. Nothing is persisted here or sent outside the process.
"""
from contextvars import ContextVar
from copy import deepcopy
from functools import wraps
import hashlib
import json
import time
import uuid

_EVENTS = ContextVar("radar_agent_observer_events", default=None)
_PARENT = ContextVar("radar_agent_observer_parent", default=None)


def _digest(value):
    def safe(obj):
        if callable(obj):
            return {"callable": getattr(obj, "__module__", "")+"."+getattr(obj, "__name__", type(obj).__name__)}
        return {"type": type(obj).__name__}
    return hashlib.sha256(json.dumps(value, ensure_ascii=False, sort_keys=True,
                                    default=safe, allow_nan=False).encode()).hexdigest()


def current_events():
    return deepcopy(_EVENTS.get() or [])


def dossier_scope(fn):
    @wraps(fn)
    def wrapped(*args, **kwargs):
        # A nested make may assemble a different candidate. Its native calls
        # belong only to its returned ledger, never to the caller's context.
        # An adaptive rebuild of the same card preserves its own ledger, which
        # the outer finalizer already retains as history.
        token = _EVENTS.set([])
        parent_token = _PARENT.set(None)
        try:
            return fn(*args, **kwargs)
        finally:
            _PARENT.reset(parent_token)
            _EVENTS.reset(token)
    return wrapped


def observed_tool(agent_id, callable_name):
    def decorate(fn):
        @wraps(fn)
        def wrapped(*args, **kwargs):
            events = _EVENTS.get()
            if events is None:
                return fn(*args, **kwargs)
            event = dict(id=uuid.uuid4().hex, agent_id=agent_id, callable=callable_name,
                         parent_event_id=_PARENT.get(), status="invoked", invoked=True,
                         input_sha256=_digest([args, kwargs]), result_sha256=None,
                         outcome="running", reason=None)
            events.append(event)
            token = _PARENT.set(event["id"])
            started = time.monotonic()
            try:
                result = fn(*args, **kwargs)
                event.update(outcome="returned", result_sha256=_digest(result))
                return result
            except BaseException as exc:
                event.update(outcome="error", reason=type(exc).__name__+": "+str(exc)[:500])
                raise
            finally:
                event["elapsed_ms"] = round((time.monotonic()-started)*1000, 3)
                _PARENT.reset(token)
        return wrapped
    return decorate
