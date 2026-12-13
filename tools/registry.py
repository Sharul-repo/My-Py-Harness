from typing import Any
# import logging
from tools.base import Tool,ToolResult,ToolInvocation,ConfirmationResult
from tools.builtin import ReadFileTool,get_all_builtin_tools
from tools.subagents import get_default_subagent_definitions,SubagentTool
from config.config import Config
from pathlib import Path
from safety.approval import ApprovalManager,ApprovalContext,ApprovalDecision
from hooks.hook_system import HookSystem

# logger = logging.getLogger(__name__)

class ToolRegistry:
    def __init__(self,config : Config) -> None:
        self._tools:dict[str,Tool] = {}
        self._mcp_tools: dict[str, Tool] = {}
        self.config:Config = config

    @property
    def connected_mcp_servers(self) -> list[Tool]:
        return self._mcp_tools.values()

    def register(self,tool:Tool) -> None:
        if tool.name in self._tools:
            # logger.warning(f"Overwriting existing tool : {tool.name}")
            pass

        self._tools[tool.name] = tool
        # logger.debug(f"Registered tool: {tool.name}")

    def register_mcp_tool(self, tool: Tool) -> None:
        self._mcp_tools[tool.name] = tool
        # logger.debug(f"Registered MCP tool: {tool.name}")
        # print(f"Registered MCP tool: {tool.name}")

    def unregister(self,name:str) -> bool:
        if name in self._tools:
            del self._tools[name]
            return True
        return False 
        
    def get(self,name:str) -> Tool | None:
        if name in self._tools:
            return self._tools[name]
        return None
    
    def get_tools(self) -> list[Tool]:
        tools:list[Tool]=[]

        for tool in self._tools.values():
            tools.append(tool)

        for mcp_tool in self._mcp_tools.values():
            tools.append(mcp_tool)

        if self.config.allowed_tools:
            allow_set=set(self.config.allowed_tools)
            tools = [t for t in tools if t.name in allow_set]

        return tools

    def get_schemas(self) -> list[dict[str,Any]] :
        # return [tool.to_openai_schema() for tool in self.get_tools()]
        result = []
        for tool in self.get_tools():
            # print(f"type of tool is {type(tool)}, repr of tool is {repr(tool)}")
            try:
                result.append(tool.to_openai_schema())
            except Exception as e:
                # print(f"\n\n\nErro while appending tool to result while comverting to openai_schema for the tool {tool} : \nException {e}")
                continue
        return result
            
    async def invoke(
        self,
        name: str | None,
        params: dict[str, Any] | None,
        cwd: Path,
        hook_system: HookSystem,
        approval_manager: ApprovalManager | None = None,
    ) -> ToolResult:
        tool:Tool|None = self.get(name)
        if tool is None:
            result = ToolResult.error_result(
                f"Unknown tool: {name}",
                metadata={"tool_name": name},
            )
            await hook_system.trigger_after_tool(name, params, result)
            return result

        validation_errors = tool.validate_params(params)# this returns empty if no errors in validating params  
        if validation_errors:
            result = ToolResult.error_result(
                f"Invalid parameters: {'; '.join(validation_errors)}",
                metadata={
                    "tool_name": name,
                    "validation_errors": validation_errors,
                },
            )

            await hook_system.trigger_after_tool(name, params, result)

            return result

        # await hook_system.trigger_before_tool(name, params)
        invocation = ToolInvocation(
            params=params,
            cwd=cwd,
        )
        if approval_manager:
            # Block sensitive file access for ALL tools (read and write)
            if approval_manager.check_sensitive_paths(params):
                result = ToolResult.error_result(
                    "Operation rejected: access to sensitive files is not allowed"
                )
                await hook_system.trigger_after_tool(name, params, result)
                return result

            confirmation = await tool.get_confirmation(invocation)
            if confirmation:
                context = ApprovalContext(
                    tool_name=name,
                    params=params,
                    is_mutating=tool.is_mutating(params),
                    affected_paths=confirmation.affected_paths,
                    command=confirmation.command,
                    is_dangerous=confirmation.is_dangerous,
                )

                decision = await approval_manager.check_approval(context)
                if decision == ApprovalDecision.REJECTED:
                    result = ToolResult.error_result(
                        "Operation rejected by safety policy"
                    )
                    # await hook_system.trigger_after_tool(name, params, result)
                    return result
                elif decision == ApprovalDecision.NEEDS_CONFIRMATION:
                    confirm_result = approval_manager.request_confirmation(confirmation)

                    if not confirm_result.approved:
                        msg = "User rejected the operation"
                        if confirm_result.comment:
                            msg += f" — Comment: {confirm_result.comment}"
                        result = ToolResult.error_result(msg)
                        # await hook_system.trigger_after_tool(name, params, result)
                        return result

        try:
            result = await tool.execute(invocation)
        except Exception as e:
            # logger.exception(f"Tool {name} raised unexpected error \n")
            result = ToolResult.error_result(
                f"Internal error: {str(e)}",
                metadata={
                    "tool_name",
                    name,
                },
            )

        await hook_system.trigger_after_tool(name, params, result)
        return result


def create_default_registry(config: Config) -> ToolRegistry:
    registry = ToolRegistry(config) 

    # c=0
    for tool_class in get_all_builtin_tools():
        # c+=1
        # print(f"\ninside create default registry's for loop \n iterartion : {c} = {tool_class}\n")
        try:
            registry.register(tool_class(config))
        except Exception as e:
            # print(f"\nException inside create default registry's for loop while registering tool \n iterartion : {e} = {tool_class}\n")
            pass

    for subagent_def in get_default_subagent_definitions():
        registry.register(SubagentTool(config, subagent_def))

    return registry

         