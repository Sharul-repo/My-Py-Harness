"""Session management routes.

POST /api/sessions?fake=true   -> session backed by a FakeAgent (no LLM needed)
POST /api/sessions             -> session backed by a real Agent (needs .env)

The real agent's async context is entered at creation and exited at deletion,
so MCP stays connected and conversation history is retained across messages.
"""
from fastapi import APIRouter, Request, HTTPException, Query
from pydantic import BaseModel
from typing import Optional

from app.session_store import SessionStore
from app.config import get_agent_config
from app.agent_factory import create_real_agent, close_real_agent
from app.approvals import ApprovalBridge
from app.fake_agent import FakeAgent
from app.saved_sessions import (
    DEFAULT_SAVED_SESSIONS_FILE,
    save_manual_session,
    list_manual_sessions,
    load_manual_session,
    delete_manual_session,
)

# Persistence (same classes the terminal main.py uses for checkpoints)
from agent.persistence import PersistenceManager, SessionSnapshot
from agent.session import Session
from pathlib import Path

router = APIRouter()


def get_saved_sessions_path(request: Request | None = None) -> Path:
    """Resolve the dedicated saved-sessions JSON file (with optional test override)."""
    if request is not None:
        override = getattr(request.app.state, "saved_sessions_path", None)
        if override:
            return Path(override)
    return DEFAULT_SAVED_SESSIONS_FILE


def _get_real_session(request: Request, session_id: str):
    """Fetch a live REAL session or raise 404. (FakeAgent has no .session.)"""
    store: SessionStore = request.app.state.store
    try:
        session = store.get(session_id)
    except KeyError:
        raise HTTPException(status_code=404, detail="Session not found")
    if not session.is_real:
        raise HTTPException(
            status_code=400, detail="Operation requires a real (non-fake) session"
        )
    return session


@router.post("/sessions")
async def create_session(request: Request, fake: bool = Query(False)):
    """Create a new session.

    fake=true  -> FakeAgent (for testing the SSE pipeline without an API key)
    fake=false -> real Agent (initializes MCP + ContextManager + ApprovalBridge)
    """
    store: SessionStore = request.app.state.store

    if fake:
        session = store.create(FakeAgent(), is_real=False)
    else:
        try:
            config = get_agent_config()
            bridge = ApprovalBridge()
            agent = await create_real_agent(config, approval_bridge=bridge)
        except Exception as e:
            raise HTTPException(
                status_code=500,
                detail=f"Failed to initialize agent: {e}",
            )
        # Single session ID: the web session_id IS the agent's session_id.
        # This matches the terminal (one ID) so /save, /resume, /sessions
        # all work without any ID translation.
        session = store.create(agent, is_real=True, session_id=agent.session.session_id)
        session.approval_bridge = bridge

    return {"session_id": session.session_id, "state": session.state}


@router.get("/sessions")
async def list_sessions(request: Request):
    """List all active sessions."""
    store: SessionStore = request.app.state.store
    return {
        "sessions": [
            {
                "session_id": s.session_id,
                "state": s.state,
                "created_at": s.created_at.isoformat(),
            }
            for s in store.list()
        ]
    }


@router.delete("/sessions/{session_id}")
async def delete_session(request: Request, session_id: str):
    """Delete a session (closes the real agent's LLM client / MCP)."""
    store: SessionStore = request.app.state.store
    session = store.pop(session_id)
    if session is None:
        raise HTTPException(status_code=404, detail="Session not found")

    # If it's a real Agent, exit its async context (close client).
    if hasattr(session.agent, "__aexit__") and not isinstance(session.agent, FakeAgent):
        await close_real_agent(session.agent)

    return {"status": "deleted", "session_id": session_id}


# ---------------------------------------------------------------------------
# The 9 features ported 1:1 from the terminal CLI (parent main.py).
# Each endpoint's body mirrors the matching slash-command block. Look up the
# "terminal:" comment to find the exact lines in main.py to cross-reference.
# ---------------------------------------------------------------------------


def _build_snapshot(agent) -> SessionSnapshot:
    """Build a SessionSnapshot from a live agent. (terminal: /save & /checkpoint)"""
    s = agent.session
    return SessionSnapshot(
        session_id=s.session_id,
        created_at=s.created_at,
        updated_at=s.updated_at,
        turn_count=s.turn_count,
        messages=s.context_manager.get_messages(),
        total_usage=s.context_manager.total_usage,
    )


# --- 1. /clear  (terminal: main.py _handle_command "elif command == '/clear'")
@router.post("/sessions/{session_id}/clear")
async def clear_session(request: Request, session_id: str):
    session = _get_real_session(request, session_id)
    session.agent.session.context_manager.clear()
    session.agent.session.loop_detector.clear()
    return {"status": "cleared", "session_id": session_id}


# --- 3. /stats  (terminal: "elif cmd_name == '/stats'")
@router.get("/sessions/{session_id}/stats")
async def session_stats(request: Request, session_id: str):
    session = _get_real_session(request, session_id)
    return session.agent.session.get_stats()


# --- 4. /mcp  (terminal: "elif cmd_name == '/mcp'")
@router.get("/sessions/{session_id}/mcp")
async def mcp_servers(request: Request, session_id: str):
    session = _get_real_session(request, session_id)
    servers = session.agent.session.mcp_manager.get_all_servers()
    return {"servers": servers, "count": len(servers)}


# --- 5. /save  (manual save into dedicated saved_sessions.json) ---
@router.post("/sessions/{session_id}/save")
async def save_session(request: Request, session_id: str):
    session = _get_real_session(request, session_id)
    entry = save_manual_session(
        get_saved_sessions_path(request),
        _build_snapshot(session.agent),
    )
    return {
        "status": "saved",
        "session_id": session_id,
        "title": entry["title"],
        "file": str(get_saved_sessions_path(request)),
    }


# --- 8. /checkpoint  (terminal: "elif cmd_name == '/checkpoint'")
@router.post("/sessions/{session_id}/checkpoint")
async def create_checkpoint(request: Request, session_id: str):
    session = _get_real_session(request, session_id)
    pm = PersistenceManager()
    checkpoint_id = pm.save_checkpoint(_build_snapshot(session.agent))
    return {"status": "checkpoint_created", "checkpoint_id": checkpoint_id}


# --- 6. /sessions (saved list — manually saved only) ---
@router.get("/sessions/saved")
async def list_saved_sessions(request: Request):
    sessions = list_manual_sessions(get_saved_sessions_path(request))
    return {"sessions": sessions, "count": len(sessions)}


@router.delete("/sessions/saved/{saved_session_id}")
async def delete_saved_session_route(request: Request, saved_session_id: str):
    removed = delete_manual_session(get_saved_sessions_path(request), saved_session_id)
    if not removed:
        raise HTTPException(status_code=404, detail="Saved session does not exist")
    return {"status": "deleted", "session_id": saved_session_id}


@router.get("/sessions/{session_id}/messages")
async def get_session_messages(request: Request, session_id: str):
    """Return full non-system conversation history for a live session."""
    store: SessionStore = request.app.state.store
    try:
        session = store.get(session_id)
    except KeyError:
        raise HTTPException(status_code=404, detail="Session not found")

    if not session.is_real:
        return {"session_id": session_id, "turn_count": 0, "messages": [], "token_usage": None}

    s = session.agent.session
    convo = [m for m in s.context_manager.get_messages() if m.get("role") != "system"]
    usage = s.context_manager.total_usage
    return {
        "session_id": session_id,
        "turn_count": s.turn_count,
        "messages": convo,
        "token_usage": usage.__dict__ if hasattr(usage, "__dict__") else usage,
    }


# --- 9. /restore  (terminal: "elif cmd_name == '/restore'")
class RestoreBody(BaseModel):
    checkpoint_id: str


@router.post("/sessions/{session_id}/restore")
async def restore_checkpoint(request: Request, session_id: str, body: RestoreBody):
    session = _get_real_session(request, session_id)
    pm = PersistenceManager()
    snapshot = pm.load_checkpoint(body.checkpoint_id)
    if not snapshot:
        raise HTTPException(status_code=404, detail="Checkpoint does not exist")
    await _swap_agent_session(session.agent, snapshot)
    return {"status": "restored", "checkpoint_id": body.checkpoint_id}


# --- 7. /resume  (terminal: "elif cmd_name == '/resume'")
class ResumeBody(BaseModel):
    session_id: str  # the SAVED session id to resume


@router.post("/sessions/resume")
async def resume_session(request: Request, body: ResumeBody):
    """Resume a manually saved session into a live session and return its messages."""
    snapshot = load_manual_session(get_saved_sessions_path(request), body.session_id)
    if not snapshot:
        raise HTTPException(status_code=404, detail="Saved session does not exist")

    store: SessionStore = request.app.state.store
    existing = store.pop(snapshot.session_id)
    if existing is not None and existing.is_real:
        await close_real_agent(existing.agent)

    config = get_agent_config()
    bridge = ApprovalBridge()
    agent = await create_real_agent(config, approval_bridge=bridge)
    await _swap_agent_session(agent, snapshot)
    live = store.create(agent, is_real=True, session_id=agent.session.session_id)
    live.approval_bridge = bridge

    convo = [m for m in agent.session.context_manager.get_messages() if m.get("role") != "system"]
    usage = agent.session.context_manager.total_usage
    return {
        "status": "resumed",
        "session_id": live.session_id,
        "turn_count": agent.session.turn_count,
        "messages": convo,
        "token_usage": usage.__dict__ if hasattr(usage, "__dict__") else usage,
    }


async def _swap_agent_session(agent, snapshot):
    """Rebuild agent.session from a snapshot and swap it in.

    Mirrors terminal main.py resume/restore (lines ~246-283 and ~317-351):
    create a fresh Session, initialize it, copy snapshot fields, replay
    messages, close the old client + MCP, then swap.
    """
    old = agent.session
    new = Session(config=agent.config)
    await new.initialize()
    new.session_id = snapshot.session_id
    new.created_at = snapshot.created_at
    new.updated_at = snapshot.updated_at
    new.turn_count = snapshot.turn_count
    new.context_manager.total_usage = snapshot.total_usage

    for msg in snapshot.messages:
        role = msg.get("role")
        if role == "system":
            continue
        elif role == "user":
            new.context_manager.add_user_messages(msg.get("content", ""))
        elif role == "assistant":
            new.context_manager.add_assistant_messages(
                msg.get("content", ""), msg.get("tool_calls")
            )
        elif role == "tool":
            new.context_manager.add_tool_result(
                msg.get("tool_call_id", ""), msg.get("content", "")
            )

    # Close the old session's client + MCP before swapping (terminal lines 277-280).
    if old is not None:
        await old.client.close()
        await old.mcp_manager.shutdown()

    agent.session = new
