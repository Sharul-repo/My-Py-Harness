from tools.builtin.edit_file import EditTool
from tools.builtin.glob import GlobTool
from tools.builtin.grep import GrepTool
from tools.builtin.list_dir import ListDirTool
from tools.builtin.memory import MemoryTool
from tools.builtin.read_file import ReadFileTool
from tools.builtin.shell import ShellTool
from tools.builtin.todo import TodosTool
from tools.builtin.web_fetch import WebFetchTool
from tools.builtin.web_search import WebSearchTool
from tools.builtin.write_file import WriteFileTool
from tools.builtin.langchain_sandbox_trial import CustomSandboxTool
from tools.builtin.datetime import DateTimeTool
from tools.builtin.shell_kill import ShellKillTool

__all__ = [
    "ReadFileTool",
    "WriteFileTool",
    "EditTool",
    "ShellTool",
    "ListDirTool",
    "GrepTool",
    "GlobTool",
    "WebSearchTool",
    "CustomSandboxTool",
    "WebFetchTool",
    "TodosTool",
    "MemoryTool",
    "DateTimeTool",
    "ShellKillTool"
]


def get_all_builtin_tools() -> list[type]:
    return [
        ReadFileTool,
        WriteFileTool,
        EditTool,
        ShellTool,
        ListDirTool,
        GrepTool,
        GlobTool,
        WebSearchTool,
        CustomSandboxTool,
        WebFetchTool,
        TodosTool,
        MemoryTool,
        DateTimeTool,
        ShellKillTool
    ]