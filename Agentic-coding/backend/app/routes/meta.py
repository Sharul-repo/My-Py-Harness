"""Metadata routes: list tools, read/patch runtime config + persist config.toml.

GET   /api/tools?session_id=...  -> list available tools (MCP-aware if a session)
GET   /api/config?session_id=... -> current config summary
PATCH /api/config                -> update config on a live session & optionally persist to config.toml
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Optional

import tomli
from fastapi import APIRouter, HTTPException, Query, Request
from pydantic import BaseModel

from config.config import ApprovalPolicy, ModelConfig
from prompts.system_prompt import get_system_prompt
from tools.registry import create_default_registry

router = APIRouter()

BACKEND_DIR = Path(__file__).resolve().parent.parent.parent


def get_project_config_path(request: Request | None = None) -> Path:
    """Resolve the active project config.toml path (with optional test override)."""
    if request is not None:
        override = getattr(request.app.state, "config_toml_path", None)
        if override:
            return Path(override)
    return BACKEND_DIR / ".ai-agent" / "config.toml"


def _format_toml_value(val: Any) -> str:
    if isinstance(val, bool):
        return "true" if val else "false"
    if isinstance(val, (int, float)):
        return repr(val)
    if isinstance(val, Path):
        return json.dumps(str(val))
    if isinstance(val, list):
        return "[" + ", ".join(_format_toml_value(v) for v in val) + "]"
    return json.dumps(str(val))


def _dump_toml(data: dict[str, Any]) -> str:
    """Serialize a config dict into clean TOML and round-trip verify with tomli."""
    lines: list[str] = [
        "# Backend agent config for the Agentic Coding web UI.",
    ]

    # Top-level scalars first
    for k, v in data.items():
        if isinstance(v, dict) or (isinstance(v, list) and v and all(isinstance(x, dict) for x in v)):
            continue
        lines.append(f"{k} = {_format_toml_value(v)}")

    # Nested [table] sections (and nested dicts such as [mcp_servers.name])
    def _emit_table(prefix: str, tbl: dict[str, Any]) -> None:
        scalars = {k: v for k, v in tbl.items() if not isinstance(v, dict)}
        subtables = {k: v for k, v in tbl.items() if isinstance(v, dict)}
        if scalars or not subtables:
            lines.append("")
            lines.append(f"[{prefix}]")
            for sk, sv in scalars.items():
                lines.append(f"{sk} = {_format_toml_value(sv)}")
        for subk, subv in subtables.items():
            _emit_table(f"{prefix}.{subk}", subv)

    for k, v in data.items():
        if isinstance(v, dict):
            _emit_table(k, v)

    # [[array_of_tables]] last (e.g., [[hooks]])
    for k, v in data.items():
        if isinstance(v, list) and v and all(isinstance(x, dict) for x in v):
            for item in v:
                lines.append("")
                lines.append(f"[[{k}]]")
                for ik, iv in item.items():
                    lines.append(f"{ik} = {_format_toml_value(iv)}")

    rendered = "\n".join(lines) + "\n"
    tomli.loads(rendered)  # Validate TOML syntax before touching disk
    return rendered


def _persist_to_config_toml(path: Path, updates: dict[str, Any]) -> str:
    """Merge updated config keys into config.toml while preserving untouched entries."""
    existing: dict[str, Any] = {}
    if path.is_file():
        with open(path, "rb") as fp:
            existing = tomli.load(fp)

    model_tbl = dict(existing.get("model") or {})
    if "model" in updates:
        model_tbl["name"] = updates["model"]
    if "temperature" in updates:
        model_tbl["temperature"] = updates["temperature"]
    if "context_window" in updates:
        model_tbl["context_window"] = updates["context_window"]
    if model_tbl:
        existing["model"] = model_tbl

    for top_key in ("approval", "max_turns", "cwd", "reasoning"):
        if top_key in updates:
            existing[top_key] = updates[top_key]

    rendered = _dump_toml(existing)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(rendered, encoding="utf-8")
    return str(path)


@router.get("/tools")
async def list_tools(request: Request, session_id: Optional[str] = Query(None)):
    """List tools. With a session_id, includes MCP tools; otherwise builtins only."""
    store = request.app.state.store

    if session_id:
        try:
            session = store.get(session_id)
        except KeyError:
            raise HTTPException(status_code=404, detail="Session not found")
        registry = session.agent.session.tool_registry
    else:
        # Stateless listing: buildins + subagents, no MCP (no connections).
        from app.config import get_agent_config

        config = get_agent_config()
        registry = create_default_registry(config=config)

    tools = []
    for tool in registry.get_tools():
        tools.append(
            {
                "name": tool.name,
                "description": tool.description,
                "kind": getattr(tool.kind, "name", str(tool.kind)),
            }
        )
    return {"tools": tools, "count": len(tools)}


class ConfigPatch(BaseModel):
    model: Optional[str] = None
    approval: Optional[str] = None
    reasoning: Optional[str] = None  # low | medium | high  (terminal: /reasoning)
    temperature: Optional[float] = None
    context_window: Optional[int] = None
    max_turns: Optional[int] = None
    cwd: Optional[str] = None
    persist: bool = True


@router.get("/config")
async def get_config_route(request: Request, session_id: str = Query(...)):
    """Return the live session's config summary."""
    store = request.app.state.store
    try:
        session = store.get(session_id)
    except KeyError:
        raise HTTPException(status_code=404, detail="Session not found")

    if not session.is_real:
        raise HTTPException(
            status_code=400, detail="Config requires a real (non-fake) session"
        )

    cfg = session.agent.config
    return {
        "model": cfg.model.name,
        "temperature": cfg.model.temperature,
        "context_window": cfg.model.context_window,
        "approval": cfg.approval.value,
        "max_turns": cfg.max_turns,
        "cwd": str(cfg.cwd),
        "mcp_servers": list(cfg.mcp_servers.keys()),
        "reasoning": session.agent.session.client.reasoning_effort,
        "config_path": str(get_project_config_path(request)),
    }


@router.patch("/config")
async def patch_config(request: Request, body: ConfigPatch, session_id: str = Query(...)):
    """Update live session config and optionally persist to config.toml."""
    store = request.app.state.store
    try:
        session = store.get(session_id)
    except KeyError:
        raise HTTPException(status_code=404, detail="Session not found")

    if not session.is_real:
        raise HTTPException(
            status_code=400, detail="Config requires a real (non-fake) session"
        )

    cfg = session.agent.config
    updated: dict[str, Any] = {}

    if body.model is not None:
        clean_model = body.model.strip()
        if not clean_model:
            raise HTTPException(status_code=400, detail="Model name cannot be empty")
        cfg.model = ModelConfig(
            name=clean_model,
            temperature=cfg.model.temperature,
            context_window=cfg.model.context_window,
        )
        if session.agent.session.context_manager:
            session.agent.session.context_manager._model_name = cfg.model.name
        updated["model"] = cfg.model.name

    if body.temperature is not None:
        if body.temperature < 0.0 or body.temperature > 2.0:
            raise HTTPException(
                status_code=400, detail="Temperature must be between 0.0 and 2.0"
            )
        cfg.model = ModelConfig(
            name=cfg.model.name,
            temperature=float(body.temperature),
            context_window=cfg.model.context_window,
        )
        updated["temperature"] = cfg.model.temperature

    if body.context_window is not None:
        if body.context_window < 1024:
            raise HTTPException(
                status_code=400, detail="Context window must be at least 1024"
            )
        cfg.model = ModelConfig(
            name=cfg.model.name,
            temperature=cfg.model.temperature,
            context_window=int(body.context_window),
        )
        updated["context_window"] = cfg.model.context_window

    if body.approval is not None:
        try:
            policy = ApprovalPolicy(body.approval)
        except ValueError:
            valid = [p.value for p in ApprovalPolicy]
            raise HTTPException(
                status_code=400,
                detail=f"Invalid approval policy. Valid: {valid}",
            )
        cfg.approval = policy
        cfg.aproval = policy
        session.agent.session.approval_manager.approval_policy = policy
        updated["approval"] = policy.value

    if body.max_turns is not None:
        if body.max_turns < 1 or body.max_turns > 2000:
            raise HTTPException(
                status_code=400, detail="max_turns must be between 1 and 2000"
            )
        cfg.max_turns = int(body.max_turns)
        updated["max_turns"] = cfg.max_turns

    if body.cwd is not None:
        clean_cwd = body.cwd.strip()
        if not clean_cwd:
            raise HTTPException(status_code=400, detail="Working directory cannot be empty")
        resolved_cwd = Path(clean_cwd).expanduser().resolve()
        if not resolved_cwd.is_dir():
            raise HTTPException(
                status_code=400,
                detail=f"Working directory does not exist: {resolved_cwd}",
            )
        cfg.cwd = resolved_cwd
        session.agent.session.approval_manager.cwd = resolved_cwd
        if session.agent.session.context_manager:
            session.agent.session.context_manager._system_prompt = get_system_prompt(
                cfg,
                session.agent.session._load_memory(),
                session.agent.session.tool_registry.get_tools(),
            )
        updated["cwd"] = str(resolved_cwd)

    if body.reasoning is not None:
        valid = ("low", "medium", "high")
        level = body.reasoning.lower().strip()
        if level not in valid:
            raise HTTPException(
                status_code=400,
                detail=f"Invalid reasoning level. Valid: {list(valid)}",
            )
        session.agent.session.client.reasoning_effort = level
        updated["reasoning"] = level

    persisted_path = None
    if body.persist and updated:
        persisted_path = _persist_to_config_toml(get_project_config_path(request), updated)

    return {"status": "ok", "updated": updated, "persisted": persisted_path}
