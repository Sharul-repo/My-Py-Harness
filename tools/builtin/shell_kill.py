import asyncio
import os
import signal
import sys
from tools.base import Tool, ToolConfirmation, ToolInvocation, ToolKind, ToolResult
from pydantic import BaseModel, Field


class ShellKillParams(BaseModel):
    pid: int = Field(..., description="The process ID (PID) of the background process to kill")
    force: bool = Field(
        False,
        description="If True, use SIGKILL (immediate kill). If False, send SIGTERM first and wait up to 5 seconds before forcing."
    )


class ShellKillTool(Tool):
    name = "shell_kill"
    kind = ToolKind.SHELL
    description = (
        "Kill a background process started by the shell tool."
        "Accepts a PID and optionally forces immediate termination."
        "Use this to kill background tasks started by the shell tool"
    )

    schema = ShellKillParams

    async def get_confirmation(
        self, invocation: ToolInvocation
    ) -> ToolConfirmation | None:
        params = ShellKillParams(**invocation.params)
        return ToolConfirmation(
            tool_name=self.name,
            params=invocation.params,
            description=f"Kill process (PID: {params.pid}){' [FORCE]' if params.force else ''}",
            is_dangerous=True,
        )

    async def execute(self, invocation: ToolInvocation) -> ToolResult:
        params = ShellKillParams(**invocation.params)
        pid = params.pid

        if pid <= 0:
            return ToolResult.error_result(f"Invalid PID: {pid}")

        # Check if process exists
        if not self._pid_exists(pid):
            return ToolResult.error_result(
                f"Process with PID {pid} is not running (or already terminated)."
            )

        if params.force:
            # Immediate kill
            success = self._kill_process(pid, force=True)
            if success:
                return ToolResult(
                    success=True,
                    output=f"Process {pid} killed (SIGKILL).",
                    metadata={"pid": pid, "forced": True},
                )
            else:
                return ToolResult.error_result(
                    f"Failed to kill process {pid}. It may have already exited."
                )
        else:
            # Graceful: SIGTERM first, then SIGKILL after 5s
            self._kill_process(pid, force=False)

            # Wait up to 5 seconds for process to exit
            for _ in range(50):
                await asyncio.sleep(0.1)
                if not self._pid_exists(pid):
                    return ToolResult(
                        success=True,
                        output=f"Process {pid} terminated gracefully (SIGTERM).",
                        metadata={"pid": pid, "forced": False},
                    )

            # Still alive after 5s — force kill
            self._kill_process(pid, force=True)
            await asyncio.sleep(0.1)

            if not self._pid_exists(pid):
                return ToolResult(
                    success=True,
                    output=f"Process {pid} did not respond to SIGTERM within 5s. Force killed (SIGKILL).",
                    metadata={"pid": pid, "forced": True},
                )

            return ToolResult.error_result(
                f"Unable to kill process {pid}. It may be in an unrecoverable state."
            )

    def _pid_exists(self, pid: int) -> bool:
        """Check if a process with the given PID is currently running."""
        if sys.platform == "win32":
            try:
                os.kill(pid, 0)
                return True
            except (OSError, ProcessLookupError):
                return False
        else:
            try:
                os.kill(pid, 0)
                return True
            except ProcessLookupError:
                return False
            except PermissionError:
                return True  # Process exists but we don't have permission

    def _kill_process(self, pid: int, force: bool) -> bool:
        """Send a kill signal to the process and its process group."""
        if sys.platform == "win32":
            try:
                if force:
                    # On Windows, taskkill /F kills the process tree
                    os.system(f"taskkill /F /PID {pid} /T >nul 2>&1")
                else:
                    os.kill(pid, signal.SIGTERM)
                return True
            except (OSError, ProcessLookupError):
                return False
        else:
            try:
                # Kill the entire process group (start_new_session=True was used)
                pgid = os.getpgid(pid)
                if force:
                    os.killpg(pgid, signal.SIGKILL)
                else:
                    os.killpg(pgid, signal.SIGTERM)
                return True
            except (OSError, ProcessLookupError):
                # Fallback: kill just the process directly
                try:
                    if force:
                        os.kill(pid, signal.SIGKILL)
                    else:
                        os.kill(pid, signal.SIGTERM)
                    return True
                except (OSError, ProcessLookupError):
                    return False

