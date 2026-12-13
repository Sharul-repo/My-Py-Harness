"""Start the Agentic Coding web UI (single process).

The FastAPI back-end serves BOTH the API and the xterm.js front-end, so there
is just one process and one port.

Usage:
    uv run Agentic-coding/run.py
    # or: python Agentic-coding/run.py

Opens:  http://127.0.0.1:8000

Ctrl+C to stop.
"""
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
BACKEND_DIR = os.path.join(HERE, "backend")
PORT = os.environ.get("AGENT_PORT", "8000")


def main():
    sys.path.insert(0, BACKEND_DIR)
    import uvicorn

    print(f"[run] Agentic Coding -> http://127.0.0.1:{PORT}")
    print("[run] (API + terminal UI on the same port) Press Ctrl+C to stop.\n")
    try:
        uvicorn.run("main:app", host="127.0.0.1", port=int(PORT), reload=False)
    except KeyboardInterrupt:
        print("\n[run] Bye.")


if __name__ == "__main__":
    main()
