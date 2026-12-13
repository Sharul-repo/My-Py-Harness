"""Create and close real Agent instances for sessions.

The agent core's Agent is an async context manager:
  - __aenter__ -> session.initialize()  (connect MCP servers, build ContextManager)
  - __aexit__  -> close the LLM client

For a *persistent* web session we enter the context manager ONCE at session
creation (MCP stays connected, conversation history is retained) and exit it at
session deletion. Both calls happen on the same uvicorn event loop, so this is
safe.

confirmation_callback is passed as None for now (auto-approve). The interactive
approval flow (APPROVAL_REQUEST SSE event + /api/approve) is a later step.
"""
from __future__ import annotations

from pathlib import Path
import tomli

from agent.agent import Agent
from config.config import Config


def _read_saved_reasoning(cwd: Path) -> str | None:
    """Read persisted `reasoning` effort from project config.toml if present."""
    candidates = [
        Path(__file__).resolve().parent.parent / ".ai-agent" / "config.toml",
        cwd / ".ai-agent" / "config.toml",
    ]
    for path in candidates:
        if path.is_file():
            try:
                with open(path, "rb") as fp:
                    data = tomli.load(fp)
                val = data.get("reasoning") or (data.get("model") or {}).get("reasoning")
                if isinstance(val, str) and val.lower().strip() in ("low", "medium", "high"):
                    return val.lower().strip()
            except Exception:
                pass
    return None


async def create_real_agent(config: Config, approval_bridge=None) -> Agent:
    """Build an Agent and enter its async context (initialize the session).

    Args:
        config: The agent Config.
        approval_bridge: An ApprovalBridge for non-blocking web approvals.
                         Pass None to use the default (auto-approve) behavior.
    """
    agent = Agent(config, confirmation_callback=None, approval_bridge=approval_bridge)
    await agent.__aenter__()  # session.initialize(): MCP + ContextManager
    saved_reasoning = _read_saved_reasoning(config.cwd)
    if saved_reasoning and agent.session and agent.session.client:
        agent.session.client.reasoning_effort = saved_reasoning
    return agent


async def close_real_agent(agent: Agent) -> None:
    """Exit the Agent's async context (close the LLM client)."""
    try:
        await agent.__aexit__(None, None, None)
    except Exception:
        # Best-effort cleanup; never let a close failure mask the real error.
        pass
