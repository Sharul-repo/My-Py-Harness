r"""Full-stack functional test: backend serves V2 static UI + SSE flow.
Run from parent or Agentic-coding:  ..\.venv\Scripts\python.exe tests/test_web.py
"""
import sys, os, io, time, threading, json

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace")
HERE = os.path.dirname(os.path.abspath(__file__))
WEB_DIR = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(WEB_DIR, "backend"))
import httpx, uvicorn
from main import app

PORT = 8096
BASE = f"http://127.0.0.1:{PORT}"
server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=PORT, log_level="warning"))
t = threading.Thread(target=server.run, daemon=True)
t.start()
for _ in range(50):
    try:
        httpx.get(f"{BASE}/healthz", timeout=1)
        break
    except Exception:
        time.sleep(0.2)

passed, failed = 0, 0


def check(name, ok, detail=""):
    global passed, failed
    print(f"  [{'PASS' if ok else 'FAIL'}] {name}" + (f"  ({detail})" if detail else ""))
    if ok:
        passed += 1
    else:
        failed += 1


# 1. Static files served (including V2 ES modules)
print("\nSTATIC FILES")
r = httpx.get(f"{BASE}/", timeout=5)
check("GET / serves index.html (200)", r.status_code == 200, f"len={len(r.text)}")
check("index.html references xterm", "xterm" in r.text.lower())
check("index.html references addon-canvas", "addon-canvas" in r.text.lower())
check("index.html loads app.js as module", 'type="module" src="app.js"' in r.text)

for asset, marker in [
    ("/app.js", "new TerminalController"),
    ("/style.css", "--bg-canvas"),
    ("/js/api.js", 'method: "POST"'),
    ("/js/ansi.js", "renderToolResultBox"),
    ("/js/terminal.js", "InputLineEditor"),
    ("/js/commands.js", "/checkpoint"),
    ("/js/panels.js", "PanelsController"),
    ("/js/themes.js", "tokyo-night"),
]:
    resp = httpx.get(f"{BASE}{asset}", timeout=5)
    check(f"GET {asset} (200)", resp.status_code == 200 and marker in resp.text, f"len={len(resp.text)}")

check("legacy frontend/gradio removed", not os.path.exists(os.path.join(HERE, "frontend", "gradio")))

# 2. API still works (not shadowed by static mount)
print("\nAPI (must not be shadowed by '/')")
r = httpx.get(f"{BASE}/healthz", timeout=5)
check("GET /healthz (200)", r.status_code == 200, r.text[:50])

# 3. SSE flow with a fake session
print("\nSSE FLOW")
r = httpx.post(f"{BASE}/api/sessions?fake=true", timeout=10)
check("create fake session (200)", r.status_code == 200)
sid = r.json().get("session_id", "")
check("got session_id", len(sid) > 0, sid[:12])

frames = []
try:
    with httpx.Client(timeout=httpx.Timeout(30, read=30)) as c:
        with c.stream(
            "GET", f"{BASE}/api/chat/stream", params={"session_id": sid, "message": "hello"}
        ) as resp:
            check("SSE stream 200", resp.status_code == 200)
            event = "message"
            for line in resp.iter_lines():
                if line == "":
                    event = "message"
                    continue
                if line.startswith("event:"):
                    event = line[6:].strip()
                elif line.startswith("data:"):
                    try:
                        data = json.loads(line[5:].strip())
                    except Exception:
                        data = {}
                    frames.append((event, data))
except Exception as e:
    check("SSE stream readable", False, str(e))

types = [f[0] for f in frames]
check("SSE emitted frames", len(frames) > 0, f"{len(frames)} frames")
check("has TEXT_DELTA", "TEXT_DELTA" in types)
check("has TOOL_CALL_START", "TOOL_CALL_START" in types)
check("TEXT_DELTA has 'content'", any("content" in f[1] for f in frames if f[0] == "TEXT_DELTA"))

# cleanup
httpx.delete(f"{BASE}/api/sessions/{sid}", timeout=10)

server.should_exit = True
t.join(timeout=5)
print(f"\nRESULTS: {passed} passed, {failed} failed")
sys.exit(0 if failed == 0 else 1)
