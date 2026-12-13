from datetime import datetime
import uuid
# from tools.discovery import ToolDiscoveryManager
from config.config import Config
from config.loader import get_data_dir
import json
from client.llm_client import LLMClient
from context.manager import ContextManager
from tools.registry import create_default_registry
from tools.mcp.mcp_manager import MCPManager
from context.compaction import ChatCompactor
from safety.approval import ApprovalManager
from hooks.hook_system import HookSystem 
from context.loop_detector import LoopDetector
from typing import Any

class Session:
    def __init__(self , config : Config):
        self.config = config
        self.client = LLMClient(self.config)
        self.tool_registry = create_default_registry(config=config)
        self.context_manager : ContextManager | None = None
        # self.discovery_manager = ToolDiscoveryManager(
        #     self.config,
        #     self.tool_registry,
        # )
        self.mcp_manager = MCPManager(config=self.config)
        self.session_id = str(uuid.uuid4())
        self.created_at = datetime.now()
        self.updated_at = datetime.now()
        self.turn_count = 0
        # self.discovery_manager.discover_all()
        self.chat_compactor : ChatCompactor = ChatCompactor(self.client)
        self.approval_manager : ApprovalManager | None = ApprovalManager(
            self.config.approval,
            self.config.cwd,
        )
        self.hook_system : HookSystem = HookSystem(config=self.config)
        self.loop_detector : LoopDetector = LoopDetector()

    async def initialize(self) -> None:
        await self.mcp_manager.initialize()
        self.mcp_manager.register_tools(self.tool_registry)
        # self.discovery_manager.discover_all()
        self.context_manager = ContextManager(
            config=self.config,
            user_memory=self._load_memory(),
            tools=self.tool_registry.get_tools()
        )



    def _load_memory(self) -> str | None:
        data_dir = get_data_dir()
        data_dir.mkdir(parents=True, exist_ok=True)
        path = data_dir / "user_memory.json"

        if not path.exists():
            return None

        try:
            content = path.read_text(encoding="utf-8")
            data = json.loads(content)
            entries:dict = data.get('entries',{})
            if not entries:
                return None

            lines = ["User preferences and notes :"]
            for key , value in entries.items():
                lines.append(f"- {key}: {value}")
                
            return "\n".join(lines)
        
        except Exception:
            return None
    
    def increment_turn(self) -> int:
        self.turn_count += 1
        self.updated_at = datetime.now()

        return self.turn_count

    def get_current_turn(self) -> int:
        self.updated_at = datetime.now()
        return self.turn_count
    
    def get_stats(self) -> dict[str, Any]:
        return {
            "session_id": self.session_id,
            "created_at": self.created_at.isoformat(),
            "turn_count": self.turn_count,
            "message_count": self.context_manager.message_count,
            "token_usage": self.context_manager.total_usage,
            "tools_count": len(self.tool_registry.get_tools()),
            "mcp_servers": len(self.tool_registry.connected_mcp_servers),
            "starting_message" : self.context_manager.get_messages()[2:4]
        }    