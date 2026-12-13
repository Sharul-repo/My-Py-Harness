"""Approval endpoint — the front-end posts the user's decision here.

POST /api/approve
Body: { "session_id": "...", "approval_id": "...", "approved": true/false, "comment": "..." }

This resolves the pending approval in the session's ApprovalBridge, which
resumes the paused agent. The agent then continues yielding events on the
already-open SSE stream.
"""
from fastapi import APIRouter, Request, HTTPException
from pydantic import BaseModel
from typing import Optional

router = APIRouter()


class ApprovalBody(BaseModel):
    session_id: str
    approval_id: str
    approved: bool
    comment: Optional[str] = ""


@router.post("/approve")
async def approve(request: Request, body: ApprovalBody):
    """Resolve a pending approval, resuming the paused agent."""
    store = request.app.state.store
    try:
        session = store.get(body.session_id)
    except KeyError:
        raise HTTPException(status_code=404, detail="Session not found")

    bridge = getattr(session, "approval_bridge", None)
    if bridge is None:
        raise HTTPException(
            status_code=400,
            detail="Session has no approval bridge (not a real agent session)",
        )

    resolved = bridge.resolve(body.approval_id, body.approved, body.comment or "")
    if not resolved:
        raise HTTPException(
            status_code=404,
            detail="Unknown or already-resolved approval_id",
        )

    return {
        "status": "ok",
        "approval_id": body.approval_id,
        "approved": body.approved,
    }
