"""Serialize agent events into Server-Sent Events (SSE) frames.

The agent core (agent/events.py) defines AgentEvent / AgentEventType. We reuse
those directly so the fake-agent phase and the real-agent phase speak the exact
same wire format.
"""
from __future__ import annotations

import json

from agent.events import AgentEvent


def event_to_sse(event: AgentEvent) -> str:
    """Serialize one AgentEvent into a well-formed SSE frame.

    Frame format::

        event: <TYPE>
        data: <json>
        <blank line>

    `default=str` guards against non-JSON-serializable values (Path, datetime)
    leaking out of tool metadata.
    """
    payload = {"type": event.type.name, **event.data}
    return (
        f"event: {event.type.name}\n"
        f"data: {json.dumps(payload, default=str)}\n"
        f"\n"
    )


def sse_frame(event_name: str, data: dict) -> str:
    """Build a raw SSE frame from a name + dict (used for synthetic events)."""
    return (
        f"event: {event_name}\n"
        f"data: {json.dumps(data, default=str)}\n"
        f"\n"
    )
