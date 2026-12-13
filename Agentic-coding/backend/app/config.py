"""Load the agent's Config for the FastAPI back-end.

Reuses the LOCAL config loader (backend/config/loader.py) which reads:
  1. System config: {user_data_dir}/ai-agent/config.toml
  2. Project config: {cwd}/.ai-agent/config.toml
  3. AGENT.MD (developer instructions)
  4. Env vars: API_KEY, BASE_URL

Also calls load_dotenv() so the .env file (created by the user) is picked up.

NOTE ON IMPORTS: `from config.loader import load_config` and
`from config.config import Config` resolve to the COPIES in this backend/
folder (backend/config/...), NOT the parent terminal project — because the
server runs with backend/ as the working directory (sys.path[0] == backend/).
VS Code may highlight the parent files (it resolves from the workspace root),
but that is an IDE-only artifact; at runtime the local copies are used.
"""
from __future__ import annotations

from pathlib import Path

from dotenv import load_dotenv

# Load .env from backend/ first, then fall back to the repo root .env.
_BACKEND_ROOT = Path(__file__).resolve().parent.parent
_REPO_ROOT = _BACKEND_ROOT.parent.parent
load_dotenv(_BACKEND_ROOT / ".env")
load_dotenv(_REPO_ROOT / ".env")

# Local copies (backend/config/...), resolved at runtime via sys.path[0].
from config.loader import load_config  # noqa: E402
from config.config import Config  # noqa: E402


def get_agent_config(cwd: Path | None = None) -> Config:
    """Build the agent Config the same way the terminal main.py does.

    Args:
        cwd: The working directory the agent operates in. Defaults to the
             current working directory (which should be backend/ when the
             FastAPI server runs).

    Returns:
        A fully-populated Config instance.
    """
    if cwd is None:
        cand = Path.cwd()
        backend_root = Path(__file__).resolve().parent.parent
        cwd = cand if (cand / ".ai-agent").is_dir() else (backend_root if (backend_root / ".ai-agent").is_dir() else cand)
    config = load_config(cwd)
    if config is None:
        # load_config can return None on unrecoverable errors; fall back to
        # a minimal default so the server can still start (LLM calls will fail
        # until a valid .env is provided).
        from config.config import ModelConfig
        config = Config(model=ModelConfig(name="gpt-4o-mini"))
    return config
