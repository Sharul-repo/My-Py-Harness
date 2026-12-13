"""A fake agent that mimics the real Agent's public interface.

The real agent (agent/agent.py) exposes::

    async def run(self, message: str) -> AsyncGenerator[AgentEvent, None]

FakeAgent has the *exact same* signature and yields the *same* AgentEvent
shapes (built via the real AgentEvent classmethods), so the SSE route does not
care which one it is. This lets us prove the whole SSE pipeline end-to-end
before wiring in the real (LLM-backed) agent.
"""
from __future__ import annotations

import asyncio
from typing import AsyncGenerator

from agent.events import AgentEvent


class FakeAgent:
    """Yields a small, deterministic, realistic-looking event sequence."""

    def __init__(self, name: str = "fake-agent") -> None:
        self.name = name

    async def run(self, message: str) -> AsyncGenerator[AgentEvent, None]:
        # 1. Lifecycle start
        yield AgentEvent.agent_start(message)

        # 2. A bit of streaming text
        for chunk in ["Sure, let me ", "look into ", f"`{message}`."]:
            yield AgentEvent.text_delta(chunk)
            await asyncio.sleep(0.05)  # simulate LLM latency

        # 3. A tool call (start + complete)
        call_id = "fake-call-1"
        yield AgentEvent.tool_call_start(
            call_id=call_id,
            name="read_file",
            arguments={"path": "main.py"},
        )
        await asyncio.sleep(0.1)
        # tool_call_complete needs a ToolResult; build a minimal real one.
        from tools.base import ToolResult

        yield AgentEvent.tool_call_complete(
            call_id=call_id,
            name="read_file",
            result=ToolResult(success=True, output="def main():\n    print('hi')\n"),
        )

        # 4. Final text
        yield AgentEvent.text_delta("\n\nDone reading the file.")
        await asyncio.sleep(0.05)

        # 5. Completion (usage=None is fine for the fake)
        yield AgentEvent.text_complete("Sure, let me look into `main.py`.\n\nDone reading the file.", None)
