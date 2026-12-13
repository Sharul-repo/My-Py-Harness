import asyncio
import click
import sys
# from .agent.agent import  Agent
from config.loader import load_config
from config.config import Config
from agent.agent import Agent
from agent.agent import AgentEvent,AgentEventType
# from .UI.tui import TUI,get_console
from agent.persistence import PersistenceManager,SessionSnapshot
from agent.session import Session
from UI.tui import TUI, get_console
from UI.themes import list_themes
from pathlib import Path
from dotenv import load_dotenv
from config.config import ApprovalPolicy
from rich.markup import escape
console=get_console()

class CLI:
    def __init__(self,config:Config) -> None:
        self.config = config
        self.agent : Agent | None =  None
        self.tui: TUI= TUI(config=self.config ,console=console)
        
    async def run_single(self, message:str) -> str | None :
        async with Agent(config=self.config) as agent:
            self.agent =  agent
            return await self._process_message(message)

    async def run_interactive(self) -> str | None :
        # model=self.agent.client.chat_completion

        self.tui.print_welcome(
            "MY-PY Harness",
            lines=[
                f"model: {self.config.model_name}",
                f"cwd: {str(Path.cwd())}",
                "commands: /help /config /approval /model /theme /exit",
            ],
        )
        async with Agent(self.config , confirmation_callback= self.tui.handle_confirmation) as agent :
            self.agent = agent

            while True:
                try:
                    user_input = console.input("\n[user]>[/user] ").strip()
                    if not user_input:
                        continue

                    if user_input.startswith("/"):
                        should_continue = await self._handle_command(user_input)
                        if not should_continue:
                            break
                        continue

                    await self._process_message(user_input)
                except KeyboardInterrupt:
                    console.print("\n[dim]Use /exit to quite[/dim]")
                except EOFError:
                    break
                except Exception as e :
                    # If rich crashes, we fall back to standard Python print so it doesn't crash the session
                    # print(f"\n[System Failsafe] Caught unexpected error: {e}")
                    console.print("[dim_info]The session is still alive. You can continue typing.[/dim_info]")
        console.print("\n[dim]Goodbye![/dim]")

    def _get_tool_kind(self, tool_name: str) -> str | None:
        tool_kind = None
        tool = self.agent.session.tool_registry.get(tool_name)
        # print(f"tool in get tool kind {tool}")
        if not tool:
            tool_kind = None
        try: 
            tool_kind = tool.kind
        except Exception as e:
            tool_kind= "mcp"
        return tool_kind

    async def _process_message(self, message:str) -> str | None:
        if not self.agent:
            return None
        
        final_response: str | None = None
        assistand_streaming=False

        async for event in self.agent.run(message=message):
            # print(event)
            # print("\n")
            if event.type == AgentEventType.AGENT_START:
                # Start loading bar
                self.tui.start_loading("thinking")
            if event.type == AgentEventType.TEXT_DELTA:
                content=event.data.get("content","")
                if not assistand_streaming:
                    self.tui.begin_assistant()
                    assistand_streaming=True
                self.tui.stream_assistant_delta(content=content)
            elif event.type == AgentEventType.TEXT_COMPLETE:
                final_response = event.data.get("content")
                # console.print(final_response)
                if assistand_streaming:
                    self.tui.end_assistant()
                    assistand_streaming=False
            elif event.type == AgentEventType.AGENT_ERROR:
                error = event.data.get("error","Unknown Error")
                console.print(f"\n[error]Error : {error}[/error]")
            elif event.type == AgentEventType.TOOL_CALL_START:
                tool_name=event.data.get("name","unknown")
                # print(f"\nLLM decided to call this tool {tool_name} ,args:{event.data.get("arguments",{})} \n")
                tool_kind = self._get_tool_kind(tool_name)
                self.tui.tool_call_start(
                    call_id=event.data.get("call_id",""),
                    name=tool_name,
                    tool_kind=tool_kind,
                    arguments=event.data.get("arguments",{})
                )
            elif event.type == AgentEventType.TOOL_CALL_COMPLETE:
                tool_name=event.data.get("name","unknown")
                tool_kind = self._get_tool_kind(tool_name)
                self.tui.tool_call_complete(
                    call_id=event.data.get("call_id",""),
                    name=tool_name,
                    tool_kind=tool_kind,
                    success=event.data.get("success",False),
                    output=event.data.get("output",""),
                    error=event.data.get("error",""),
                    metadata=event.data.get("metadata",{}),
                    diff=event.data.get("diff",""),
                    truncated=event.data.get("truncated",""),
                    exit_code=event.data.get("exit_code",""),
                )
                

        return final_response
    
    async def _handle_command(self, command: str) -> bool:
        cmd = command.lower().strip()
        parts = cmd.split(maxsplit=1)
        cmd_name = parts[0]
        cmd_args = parts[1] if len(parts) > 1 else ""
        if cmd_name == "/exit" or cmd_name == "/quit":
            return False
        elif command == "/help":
            self.tui.show_help()
        elif command == "/clear":
            self.agent.session.context_manager.clear()
            self.agent.session.loop_detector.clear()
            console.print("[success]Conversation cleared [/success]")
        elif command == "/config":
            console.print("\n[bold]Current Configuration[/bold]")
            console.print(f"  Model: {self.config.model_name}")
            console.print(f"  Temperature: {self.config.temperature}")
            console.print(f"  Approval: {self.config.approval.value}")
            console.print(f"  Working Dir: {self.config.cwd}")
            console.print(f"  Max Turns: {self.config.max_turns}")
            console.print(f"  Hooks Enabled: {self.config.hooks_enabled}")
            console.print(f"  Theme: {self.tui.theme_spec.name} ({self.tui.theme_spec.key})")
        elif cmd_name in ("/theme", "/themes"):
            if cmd_args:
                try:
                    spec = self.tui.set_theme(cmd_args)
                    console.print(
                        f"[success]Theme changed to: {spec.name} ({spec.key}) (saved preference)[/success]"
                    )
                except ValueError:
                    valid_keys = ", ".join(t.key for t in list_themes())
                    console.print(f"[error]Unknown theme: {cmd_args}[/error]")
                    console.print(f"Available themes: {valid_keys}")
            else:
                self.tui.show_themes()
        elif cmd_name == "/model":
            if cmd_args:
                self.config.model_name = cmd_args
                # 2. Force-update the active agent's deep references!
                if self.agent and self.agent.session and self.agent.session.client:
                    self.agent.session.client.config.model_name = cmd_args
                console.print(f"[success]Model changed to: {cmd_args} [/success]")
            else:
                console.print(f"Current model: {self.config.model_name}")
        elif cmd_name == "/approval":
            if cmd_args:
                try:
                    approval = ApprovalPolicy(cmd_args)
                    self.config.approval = approval
                    console.print(
                        f"[success]Approval policy changed to: {cmd_args} [/success]"
                    )
                except:
                    console.print(
                        f"[error]Incorrect approval policy: {cmd_args} [/error]"
                    )
                    console.print(
                        f"Valid options: {', '.join(p for p in ApprovalPolicy)}"
                    )
            else:
                console.print(f"Current approval policy: {self.config.approval.value}")
        elif cmd_name in ("/reasoning", "/reasoning_effort"):
            valid = ("low", "medium", "high")
            if cmd_args:
                level = cmd_args.lower().strip()
                if level in valid:
                    self.agent.session.client.reasoning_effort = level
                    console.print(f"[success]Reasoning effort set to: {level}[/success]")
                else:
                    console.print(f"[error]Invalid level: {cmd_args}[/error]")
                    console.print(f"Valid options: {', '.join(valid)}")
            else:
                current = self.agent.session.client.reasoning_effort
                console.print(f"Current reasoning effort: [bold]{current}[/bold]")
                console.print(f"Usage: /reasoning <low|medium|high>")
        elif cmd_name == "/stats":
            stats = self.agent.session.get_stats()
            console.print("\n[bold]Session Statistics [/bold]")
            for key, value in stats.items():
                # escape() neutralizes any rogue brackets in the text
                safe_value = escape(str(value))
                console.print(f"   {key}: {safe_value}")
        elif cmd_name == "/tools":
            tools = self.agent.session.tool_registry.get_tools()
            console.print(f"\n[bold]Available tools ({len(tools)}) [/bold]")
            for tool in tools:
                console.print(f"  • {tool.name}")
        elif cmd_name == "/mcp":
            mcp_servers = self.agent.session.mcp_manager.get_all_servers()
            console.print(f"\n[bold]MCP Servers ({len(mcp_servers)}) [/bold]")
            for server in mcp_servers:
                status = server["status"]
                status_color = "status_ok" if status == "connected" else "status_fail"
                # FIX: Use [/] to close the color tag safely
                console.print(
                    f"  • {server['name']}: [{status_color}]{status}[/] ({server['tools']} tools)"
                )
        elif cmd_name == "/save":
            persistence_manager = PersistenceManager()
            session_snapshot = SessionSnapshot(
                session_id=self.agent.session.session_id,
                created_at=self.agent.session.created_at,
                updated_at=self.agent.session.updated_at ,
                turn_count=self.agent.session.turn_count,
                messages=self.agent.session.context_manager.get_messages(),
                total_usage=self.agent.session.context_manager.total_usage,
            )
            persistence_manager.save_session(session_snapshot)
            console.print(
                f"[success]Session saved: {self.agent.session.session_id}[/success]"
            )
        elif cmd_name == "/sessions":
            persistence_manager = PersistenceManager()
            sessions = persistence_manager.list_sessions()
            console.print("\n[bold]Saved Sessions[/bold]")
            for s in sessions:
                console.print(
                    f"  • {s['session_id']} (turns: {s['turn_count']}, updated: {s['updated_at']})"
                )
        elif cmd_name == "/resume":
            if not cmd_args:
                console.print(f"[error]Usage: /resume <session_id> [/error]")
            else:
                if len(self.agent.session.context_manager.get_messages()) > 2:
                    console.print(f"[error]Current Session will be wiped if not saved[/error]")
                persistence_manager = PersistenceManager()
                snapshot = persistence_manager.load_session(cmd_args)
                if not snapshot:
                    console.print(f"[error]Session does not exist [/error]")
                else:
                    session = Session(
                        config=self.config,
                    )
                    await session.initialize()
                    session.session_id = snapshot.session_id
                    session.created_at = snapshot.created_at
                    session.updated_at = snapshot.updated_at
                    session.turn_count = snapshot.turn_count
                    session.context_manager.total_usage = snapshot.total_usage

                    for msg in snapshot.messages:
                        if msg.get("role") == "system":
                            continue
                        elif msg["role"] == "user":
                            session.context_manager.add_user_messages(
                                msg.get("content", "")
                            )
                        elif msg["role"] == "assistant":
                            session.context_manager.add_assistant_messages(
                                msg.get("content", ""), msg.get("tool_calls")
                            )
                        elif msg["role"] == "tool":
                            session.context_manager.add_tool_result(
                                msg.get("tool_call_id", ""), msg.get("content", "")
                            )

                    await self.agent.session.client.close()
                    await self.agent.session.mcp_manager.shutdown()

                    self.agent.session = session
                    console.print(
                        f"[success]Resumed session: {self.agent.session.session_id}[/success]"
                    )
        elif cmd_name == "/loading":
            import UI.tui as tui_module
            if cmd_args.lower() in ("on", "enable", "true"):
                tui_module.LOADING_ENABLED = True
                console.print(f"[success]Loading bar enabled ✓[/success]")
            elif cmd_args.lower() in ("off", "disable", "false"):
                tui_module.LOADING_ENABLED = False
                self.tui.stop_loading()
                console.print(f"[success]Loading bar disabled ✓[/success]")
            else:
                status = "ON" if tui_module.LOADING_ENABLED else "OFF"
                console.print(f"Loading bar is currently: [bold]{status}[/bold]")
                console.print(f"Usage: /loading on | /loading off")
        elif cmd_name == "/checkpoint":
            try:    
                persistence_manager = PersistenceManager()
                session_snapshot = SessionSnapshot(
                    session_id=self.agent.session.session_id,
                    created_at=self.agent.session.created_at,
                    updated_at=self.agent.session.updated_at,
                    turn_count=self.agent.session.turn_count,
                    messages=self.agent.session.context_manager.get_messages(),
                    total_usage=self.agent.session.context_manager.total_usage,
                )
                checkpoint_id = persistence_manager.save_checkpoint(session_snapshot)
                console.print(f"[success]Checkpoint created: {checkpoint_id}[/success]")
            except Exception as e :
                console.print_exception(show_locals=True)

        elif cmd_name == "/restore":
            if not cmd_args:
                console.print(f"[error]Usage: /restore <checkpoint_id> [/error]")
            else:
                persistence_manager = PersistenceManager()
                snapshot = persistence_manager.load_checkpoint(cmd_args)
                if not snapshot:
                    console.print(f"[error]Checkpoint does not exist [/error]")
                else:
                    session = Session(
                        config=self.config,
                    )
                    await session.initialize()
                    session.session_id = snapshot.session_id
                    session.created_at = snapshot.created_at
                    session.updated_at = snapshot.updated_at
                    session.turn_count = snapshot.turn_count
                    session.context_manager.total_usage = snapshot.total_usage

                    for msg in snapshot.messages:
                        if msg.get("role") == "system":
                            continue
                        elif msg["role"] == "user":
                            session.context_manager.add_user_messages(
                                msg.get("content", "")
                            )
                        elif msg["role"] == "assistant":
                            session.context_manager.add_assistant_messages(
                                msg.get("content", ""), msg.get("tool_calls")
                            )
                        elif msg["role"] == "tool":
                            session.context_manager.add_tool_result(
                                msg.get("tool_call_id", ""), msg.get("content", "")
                            )

                    await self.agent.session.client.close()
                    await self.agent.session.mcp_manager.shutdown()

                    self.agent.session = session
        elif cmd_name == "/cmpt":
            messages = self.agent.session.context_manager.get_messages()
            f=True
            for msg in messages:
                if msg["role"] == "assistant" or "Assistant called tools:" not in msg["content"]:
                    f = False
            console.print(f"flag : {f}")        
        elif cmd_name == "/prune50":
            _50_tool_pruned = self.agent.session.context_manager.prune_50_tool_results() 
            if _50_tool_pruned == "Not needed":
                console.print(f"[error]count of messages less than [/error]")
            elif _50_tool_pruned == "Done":
                console.print(f"[success]50 % tool output pruned[/success]")

        else:
            console.print(f"[error]Unknown command: {cmd_name}[/error]")

        return True    
                

            



@click.command() 
@click.argument("prompt",required=False)
@click.option(
    '--cwd',
    '-c',
    type=click.Path(exists=False,file_okay=False,path_type=Path),
    help='Current working directory'
)
def main(
    prompt : str | None,
    cwd:Path | None 
):
    load_dotenv(Path(__file__).resolve().parent / ".env")
    # config = Config.model_dump
    # console.print(f"\nPrinting config dict skelton[error]{config}[/error]")

    if cwd is not None and not cwd.exists():
        console.print(f"[warning]Warning: Provided directory '{cwd}' does not exist. Falling back to current directory.[/warning]")
        cwd = Path.cwd()

    try:
        config = load_config(cwd=cwd) 
    except Exception as e :
        console.print(f"\n Config not found [error]Error : {e}[/error]")
        

    errors = config.validate()

    if errors:
        for error in errors:
            console.print(f"[error]{error}[/error]")

        sys.exit(1)

    cli=CLI(config)
        
    # print(f"\nprompt : {prompt}\n")
    if prompt:
        result=asyncio.run(cli.run_single(message=prompt))
        if result is None:
            # print("ending because result is None")
            sys.exit(1)
    else:
        asyncio.run(cli.run_interactive())


if __name__ == "__main__":
    main()
