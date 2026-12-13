from __future__ import annotations
from pathlib import Path
from typing import AsyncGenerator,Any, Callable
from agent.events import AgentEvent,AgentEventType
from client.response import StreamEventType,ToolCall,ToolResultMessage
from config.config import Config
from .session import Session
import json
import uuid
from tools.base import ToolConfirmation, ConfirmationResult, ToolInvocation
from safety.approval import ApprovalContext, ApprovalDecision
from prompts.system_prompt import create_loop_breaker_prompt

class Agent():
    def __init__(
        self,
        config: Config,
        confirmation_callback: Callable[[ToolConfirmation], ConfirmationResult] | None = None,
        approval_bridge=None,
    ) -> None:
        self.config = config
        self.session: Session | None = Session(self.config)
        self.session.approval_manager.confirmation_callback = confirmation_callback
        # Web-UI non-blocking approval bridge (None for the terminal/CLI path).
        # When set, mutating tools that NEEDS_CONFIRMATION will yield an
        # APPROVAL_REQUEST event and await the bridge instead of blocking.
        self.approval_bridge = approval_bridge

    async def run(self, message : str) -> AsyncGenerator[AgentEvent|None]:
        await self.session.hook_system.trigger_before_agent(user_message=message)
        yield AgentEvent.agent_start(message=message)
        self.session.context_manager.add_user_messages(message)

        final_response: str | None = None
        usage = ""
        async for event in self._agentic_loop():
            yield event 

            if event.type == AgentEventType.TEXT_COMPLETE:
                final_response = event.data.get("content")
                # if event.type == AgentEventType.AGENT_USAGE:
                # print(f"\n\n event type is agent_usage , value : {event.data.get("usage")}")
                usage = event.data.get("usage","")

        # print(f"\n\n after agent logger \n\n")
        if usage:
            await self.session.hook_system.trigger_after_agent(user_message=message, agent_response= final_response , agent_usage= usage)

        else:
            await self.session.hook_system.trigger_after_agent(user_message=message, agent_response= final_response , agent_usage= None)
        # yield AgentEvent.agent_end(response=final_response)

        
    async def _agentic_loop(self)-> AsyncGenerator[AgentEvent,None]:
        max_turns=self.config.max_turns

        for turn_num in range(max_turns):
            self.session.increment_turn()
            response_text=""

            if self.session.context_manager.needs_compression():
                # print("needs compression check passed")
                summary,usage = await self.session.chat_compactor.compress(
                    self.session.context_manager
                )

                if summary and usage:
                    self.session.context_manager.replace_with_summary(summary)
                    # print(f"\ncontext got compressed \n , current messages = \n {print(*(m['content'][:20] for m in self.session.context_manager.get_messages() if m["role"] == "system"), sep="\n")}") 
                    self.session.context_manager.set_latest_usage(usage)
                    self.session.context_manager.add_usage(usage)


            tool_schema=self.session.tool_registry.get_schemas()
            # tool_schema=self.session.context_manager.tools
            # print (f"tool_schema in agentic loop : {tool_schema}")
            # tool_schema=None

            tool_calls_agentic_loop:list[ToolCall]=[]
            
            #completion always return StreamEvents ,we then later map it to respective
            #agent events so tha the agent.run() method get Agent event only
            
            usage = None
            # print(f"\n total messages carried forward : {self.session.context_manager.get_messages()} \n")
            async for event in self.session.client.chat_completion(
                messages=self.session.context_manager.get_messages(),
                tools=tool_schema if tool_schema else None,
                stream=True
                ):
                # usage = "hehehe"
                # print(event)
                if event.type == StreamEventType.TEXT_DELTA:
                    if event.text_delta:
                        content = event.text_delta.content
                        response_text += content
                        yield AgentEvent.text_delta(content=content)

                if event.type == StreamEventType.TOOL_CALL_COMPLETE:
                    if event.tool_call:
                        tool_calls_agentic_loop.append(event.tool_call)

                    # print(f" Usage in tool call :{event.tool_call.name} complete agent event : {event.usage}")
                    usage = event.usage
                elif event.type == StreamEventType.ERROR:
                    yield AgentEvent.agent_error(
                        error=event.error or "Unknown Error"
                    )
                elif event.type == StreamEventType.MESSAGE_COMPLETE:
                    usage = event.usage
                    # print(f" Usage in message complete : {event.usage}")
                    # yield AgentEvent.agent_usage(
                    #     usage=usage
                    # )
            

            self.session.context_manager.add_assistant_messages(
                    response_text or "",
                    (
                        [
                            {
                                "id": tc.call_id,
                                "type": "function",
                                "function": {
                                    "name": tc.name,
                                    "arguments": json.dumps(tc.arguments) if isinstance(tc.arguments, dict) else tc.arguments,
                                },
                            }
                            for tc in tool_calls_agentic_loop
                        ]
                        if tool_calls_agentic_loop
                        else None
                    ),
                )

            if response_text:
                yield AgentEvent.text_complete(response_text , usage = usage)
                self.session.loop_detector.record_action(
                    action_type=AgentEventType.TEXT_COMPLETE,
                    text=response_text
                )

            if not tool_calls_agentic_loop:
                #it's good to show the user that compaction took place, byt yeilding an agent event and later taking that and showing ot the TUI
                if usage:
                    self.session.context_manager.set_latest_usage(usage=usage)
                    self.session.context_manager.add_usage(usage=usage)

                self.session.context_manager.prune_tool_outputs()
                # print("\n\ntool output pruning happend\n\n")
                return

            tool_call_results: list[ToolResultMessage] = []

            for tool_call in tool_calls_agentic_loop:
                yield AgentEvent.tool_call_start(
                    tool_call.call_id,
                    tool_call.name,
                    tool_call.arguments,
                )

                self.session.loop_detector.record_action(
                    action_type=AgentEventType.TOOL_CALL_COMPLETE,
                    tool_name=tool_call.name,
                    tool_args=tool_call.arguments
                )

                # --- Web-UI non-blocking approval (only when a bridge is set) ---
                # Pre-check the approval decision. If it needs user confirmation,
                # yield an APPROVAL_REQUEST event and await the bridge (the
                # front-end posts /api/approve to resolve it). We then install a
                # one-shot confirmation_callback so invoke()'s internal re-check
                # auto-resolves with the user's decision (no second prompt).
                if self.approval_bridge is not None:
                    tool_obj = self.session.tool_registry.get(tool_call.name)
                    if tool_obj is not None:
                        _inv = ToolInvocation(params=tool_call.arguments, cwd=self.config.cwd)
                        _conf = await tool_obj.get_confirmation(_inv)
                        if _conf:
                            _ctx = ApprovalContext(
                                tool_name=tool_call.name,
                                params=tool_call.arguments,
                                is_mutating=tool_obj.is_mutating(tool_call.arguments),
                                affected_paths=_conf.affected_paths,
                                command=_conf.command,
                                is_dangerous=_conf.is_dangerous,
                            )
                            _decision = await self.session.approval_manager.check_approval(_ctx)
                            if _decision == ApprovalDecision.NEEDS_CONFIRMATION:
                                _approval_id = str(uuid.uuid4())
                                self.approval_bridge.register(_approval_id)
                                yield AgentEvent.approval_request(
                                    approval_id=_approval_id,
                                    call_id=tool_call.call_id,
                                    name=tool_call.name,
                                    description=_conf.description,
                                    command=_conf.command,
                                    is_dangerous=_conf.is_dangerous,
                                )
                                _approved, _comment = await self.approval_bridge.wait(_approval_id)
                                self.session.approval_manager.confirmation_callback = (
                                    lambda _c, _a=_approved, _cm=_comment: ConfirmationResult(
                                        approved=_a, comment=_cm
                                    )
                                )
                # ------------------------------------------------------------------

                result = await self.session.tool_registry.invoke(
                    tool_call.name,
                    tool_call.arguments,
                    cwd=self.config.cwd,
                    hook_system=self.session.hook_system,
                    approval_manager = self.session.approval_manager
                )
                
                yield AgentEvent.tool_call_complete(
                        tool_call.call_id,
                        tool_call.name,
                        result,
                    )
                # Get the output, fallback to a success string if it's completely empty
                raw_output = result.to_model_output()
                safe_output = raw_output if raw_output else "Action executed successfully with no output."               
                tool_call_results.append(
                    ToolResultMessage(
                        tool_call_id=tool_call.call_id,
                        content=safe_output,
                        is_error=not result.success,
                    )
                )

            #storing tool call details to out context manager
            for tool_result in tool_call_results:
                self.session.context_manager.add_tool_result(
                    tool_call_id=tool_result.tool_call_id,
                    content=tool_result.content
                )

            loop_detection_error = self.session.loop_detector.check_for_loop()
            if loop_detection_error:
                loop_prompt = create_loop_breaker_prompt(loop_detection_error)
                self.session.context_manager.add_user_messages(loop_prompt)
                # print(f" loop detected at line 188 error :{loop_detection_error}")
                continue 

            if usage:
                self.session.context_manager.set_latest_usage(usage=usage)
                self.session.context_manager.add_usage(usage=usage)

            self.session.context_manager.prune_tool_outputs()
            # print("\n\ntool output pruning happend\n\n")
        yield AgentEvent.agent_error(f"Maximum turns ({max_turns}) reached")
            
            
    async def  __aenter__(self):
        await self.session.initialize()
        return self

    async def __aexit__(
            self,
            exc_type,
            exc_val,
            exc_tb
            ) -> None :
        if self.session and self.session.client:
            await self.session.client.close()
            self.session = None
        
    

