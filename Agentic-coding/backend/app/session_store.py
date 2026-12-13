"""In-memory registry of live agent sessions.

Maps session_id -> Session. In the fake-agent phase each session's `agent` is a
FakeAgent; later it becomes the real Agent. The interface (create/get/delete/
list/count) is deliberately small so it can be swapped for Redis/DB later.
"""
from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from datetime import datetime


@dataclass
class Session:
    session_id: str
    agent: object  # FakeAgent (dev) or real Agent
    is_real: bool = False  # True → close via Agent.__aexit__; False → no cleanup
    created_at: datetime = field(default_factory=datetime.now)
    state: str = "idle"  # idle | streaming
    approval_bridge: object | None = None  # ApprovalBridge (real sessions only)


class SessionStore:
    def __init__(self) -> None:
        self._sessions: dict[str, Session] = {}

    def create(self, agent: object, is_real: bool = False, session_id: str | None = None) -> Session:
        """Create a session entry.

        Args:
            agent: The agent instance (FakeAgent or real Agent).
            is_real: True if it's a real Agent (needs cleanup on delete).
            session_id: Explicit ID to use. If None, generates a new UUID.
                        For real agents, pass agent.session.session_id so the
                        web ID == the agent ID (matching terminal behavior).
        """
        sid = session_id or str(uuid.uuid4())
        session = Session(session_id=sid, agent=agent, is_real=is_real)
        self._sessions[sid] = session
        return session

    def get(self, session_id: str) -> Session:
        try:
            return self._sessions[session_id]
        except KeyError:
            raise KeyError(f"Unknown session_id: {session_id}")

    def pop(self, session_id: str) -> Session | None:
        """Remove and return a session, or None if it doesn't exist."""
        return self._sessions.pop(session_id, None)

    def delete(self, session_id: str) -> bool:
        return self.pop(session_id) is not None

    def list(self) -> list[Session]:
        return list(self._sessions.values())

    def count(self) -> int:
        return len(self._sessions)
