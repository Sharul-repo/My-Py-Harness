"""Non-blocking approval bridge.

Makes the agent's (normally blocking) approval flow work over a web stream.

Flow:
  1. Agent yields APPROVAL_REQUEST and calls bridge.wait(approval_id)  (pauses)
  2. SSE forwards the event to the front-end, which shows Approve/Reject
  3. Front-end POSTs /api/approve -> bridge.resolve(approval_id, approved)
  4. The asyncio.Event is set -> the agent resumes

One ApprovalBridge per web session. All calls happen on the same uvicorn event
loop, so no locks/threads are needed.
"""
from __future__ import annotations

import asyncio
from dataclasses import dataclass


@dataclass
class PendingApproval:
    approval_id: str
    event: asyncio.Event
    result: bool = False  # True = approved, False = rejected
    comment: str = ""


class ApprovalBridge:
    def __init__(self) -> None:
        self._pending: dict[str, PendingApproval] = {}

    def register(self, approval_id: str) -> asyncio.Event:
        """Create a pending approval and return the event the agent awaits."""
        pa = PendingApproval(approval_id=approval_id, event=asyncio.Event())
        self._pending[approval_id] = pa
        return pa.event

    async def wait(self, approval_id: str) -> tuple[bool, str]:
        """Pause the agent until the user decides. Returns (approved, comment)."""
        pa = self._pending[approval_id]
        await pa.event.wait()
        return pa.result, pa.comment

    def resolve(self, approval_id: str, approved: bool, comment: str = "") -> bool:
        """Called by POST /api/approve. Returns False if id unknown/expired."""
        pa = self._pending.pop(approval_id, None)
        if pa is None:
            return False
        pa.result = approved
        pa.comment = comment
        pa.event.set()
        return True

    def pending_count(self) -> int:
        return len(self._pending)
