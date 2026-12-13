"""FastAPI back-end for the Agentic Coding web UI.

Run (from the backend/ directory, with the parent project's venv):
    uvicorn main:app --host 127.0.0.1 --port 8000

The agent-core packages (agent/, client/, config/, ...) live in this same
directory and are imported as LOCAL packages. Because uvicorn is started with
backend/ as the working directory, sys.path[0] == backend/, so every
`from agent...` / `from config...` / `from tools...` import below resolves to
the copies in THIS folder — NOT the parent terminal project. (VS Code may still
highlight the parent files because it resolves from the workspace root; that's
an IDE-only artifact and does not affect runtime.)
"""
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.session_store import SessionStore
from app.routes import chat, sessions, approve, meta


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Application lifespan: setup on startup, cleanup on shutdown.

    Replaces the deprecated @app.on_event("startup"/"shutdown") decorators.
    """
    # --- startup ---
    # Nothing heavy to pre-warm; agents are created lazily per session.
    yield
    # --- shutdown ---
    # Close all live real agents (LLM client + MCP) cleanly.
    from app.agent_factory import close_real_agent

    for session in app.state.store.list():
        if session.is_real:
            await close_real_agent(session.agent)
    app.state.store._sessions.clear()


app = FastAPI(title="Agentic Coding API", version="0.1.0", lifespan=lifespan)

# Prevent browser caching of ES modules / styles so UI updates apply immediately on refresh.
@app.middleware("http")
async def _no_cache_frontend(request, call_next):
    response = await call_next(request)
    if not request.url.path.startswith("/api/"):
        response.headers["Cache-Control"] = "no-store, no-cache, must-revalidate"
    return response

# The xterm.js front-end is served same-origin from this same app (see the
# StaticFiles mount below), so CORS is not required for it. Kept as a permissive
# safety net in case a tool is ever opened from a different origin.
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)

# In-memory registry of live sessions (session_id -> Session).
app.state.store = SessionStore()

app.include_router(chat.router, prefix="/api")
app.include_router(sessions.router, prefix="/api")
app.include_router(approve.router, prefix="/api")
app.include_router(meta.router, prefix="/api")


@app.get("/healthz")
async def healthz():
    return {"status": "ok", "active_sessions": app.state.store.count()}


# ── Serve the web UI (xterm.js front-end) ─────────────────────────────────
# The front-end is plain static files (index.html / app.js / style.css) in the
# sibling `frontend/` directory. Mounting at "/" catches every path that the
# /api/* routers and /healthz above did NOT match, so the API always wins.
# `html=True` makes "/" serve index.html. This lets a single uvicorn process
# serve BOTH the API and the UI — one port, no CORS, no second server.
from pathlib import Path
from fastapi.staticfiles import StaticFiles

_FRONTEND_DIR = Path(__file__).resolve().parent.parent / "frontend"
if _FRONTEND_DIR.is_dir():
    app.mount("/", StaticFiles(directory=str(_FRONTEND_DIR), html=True), name="frontend")


if __name__ == "__main__":
    import uvicorn

    uvicorn.run("main:app", host="127.0.0.1", port=8000, reload=False)
