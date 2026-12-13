"""Dedicated persistence store for manually saved web UI sessions.

Stores manually saved sessions in a standalone JSON file
(`backend/.ai-agent/saved_sessions.json` by default) so the Saved Sessions
sidebar lists only conversations the user explicitly saved and can resume them
with full message history.
"""
from __future__ import annotations

from datetime import datetime
import json
from pathlib import Path
from typing import Any

from agent.persistence import SessionSnapshot
from client.response import TokenUsage

DEFAULT_SAVED_SESSIONS_FILE = (
    Path(__file__).resolve().parent.parent / ".ai-agent" / "saved_sessions.json"
)


def _extract_title(messages: list[dict[str, Any]]) -> str:
    for msg in messages:
        if msg.get("role") == "user":
            text = " ".join(str(msg.get("content") or "").split())
            if text:
                return text[:72] + ("…" if len(text) > 72 else "")
    return "Untitled session"


def _read_store(path: Path) -> dict[str, dict[str, Any]]:
    if not path.is_file():
        return {}
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
        sessions = raw.get("sessions", {}) if isinstance(raw, dict) else {}
        return sessions if isinstance(sessions, dict) else {}
    except Exception:
        return {}


def _write_store(path: Path, sessions: dict[str, dict[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = path.with_suffix(".tmp")
    tmp_path.write_text(
        json.dumps({"sessions": sessions}, indent=2, default=str),
        encoding="utf-8",
    )
    tmp_path.replace(path)


def save_manual_session(path: Path, snapshot: SessionSnapshot) -> dict[str, Any]:
    """Persist one manually saved SessionSnapshot into `saved_sessions.json`."""
    sessions = _read_store(path)
    convo_messages = [m for m in snapshot.messages if m.get("role") != "system"]
    entry = {
        "session_id": snapshot.session_id,
        "title": _extract_title(convo_messages),
        "created_at": snapshot.created_at.isoformat(),
        "updated_at": snapshot.updated_at.isoformat(),
        "turn_count": snapshot.turn_count,
        "message_count": len(convo_messages),
        "messages": convo_messages,
        "total_usage": (
            snapshot.total_usage.__dict__
            if hasattr(snapshot.total_usage, "__dict__")
            else dict(snapshot.total_usage or {})
        ),
    }
    sessions[snapshot.session_id] = entry
    _write_store(path, sessions)
    return entry


def list_manual_sessions(path: Path) -> list[dict[str, Any]]:
    """Return metadata summaries of manually saved sessions sorted newest-first."""
    sessions = _read_store(path)
    out: list[dict[str, Any]] = []
    for data in sessions.values():
        msgs = [m for m in (data.get("messages") or []) if m.get("role") != "system"]
        out.append(
            {
                "session_id": data["session_id"],
                "title": data.get("title") or _extract_title(msgs),
                "created_at": data.get("created_at", ""),
                "updated_at": data.get("updated_at", ""),
                "turn_count": int(data.get("turn_count", 0)),
                "message_count": int(data.get("message_count", len(msgs))),
            }
        )
    out.sort(key=lambda x: x.get("updated_at", ""), reverse=True)
    return out


def load_manual_session(path: Path, session_id: str) -> SessionSnapshot | None:
    """Load one manually saved session as a SessionSnapshot."""
    sessions = _read_store(path)
    data = sessions.get(session_id)
    if not data:
        return None
    usage_raw = data.get("total_usage") or {}
    return SessionSnapshot(
        session_id=data["session_id"],
        created_at=datetime.fromisoformat(data["created_at"]),
        updated_at=datetime.fromisoformat(data["updated_at"]),
        turn_count=int(data.get("turn_count", 0)),
        messages=list(data.get("messages") or []),
        total_usage=TokenUsage(
            prompt_tokens=int(usage_raw.get("prompt_tokens", 0)),
            completion_tokens=int(usage_raw.get("completion_tokens", 0)),
            total_tokens=int(usage_raw.get("total_tokens", 0)),
            cached_tokens=int(usage_raw.get("cached_tokens", 0)),
            reasoning_tokens=int(usage_raw.get("reasoning_tokens", 0)),
        ),
    )


def delete_manual_session(path: Path, session_id: str) -> bool:
    """Remove a saved session from `saved_sessions.json`."""
    sessions = _read_store(path)
    if session_id not in sessions:
        return False
    del sessions[session_id]
    _write_store(path, sessions)
    return True
