"""Focused approval-flow test.

Triggers APPROVAL_REQUEST by asking the agent to write a file to a path
OUTSIDE the configured cwd, targeting the system temp dir (definitely
outside cwd).

Run from Agentic-coding:
    uv run python tests/backend/test_approval.py backend
"""
import sys, os, io, json, time, threading, tempfile
from datetime import datetime

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8', errors='replace')

import httpx
import uvicorn

_DEFAULT_BACKEND = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))), "backend")
BACKEND_DIR = os.path.abspath(sys.argv[1] if len(sys.argv) > 1 else _DEFAULT_BACKEND)
sys.path.insert(0, BACKEND_DIR)
from main import app  # noqa: E402

PORT = 8098
BASE = f"http://127.0.0.1:{PORT}"
passed, failed = 0, 0

def check(name, ok, detail=""):
    global passed, failed
    tag = "PASS" if ok else "FAIL"
    print(f"  [{tag}] {name}" + (f"  ({detail})" if detail else ""))
    if ok: passed += 1
    else: failed += 1

def sse_with_approval(session_id, message, action="approve", timeout=120.0):
    """Stream SSE. On APPROVAL_REQUEST, POST the decision. Returns (frames, approval_id)."""
    frames = []
    approval_id = None
    url = f"{BASE}/api/chat/stream"
    params = {"session_id": session_id, "message": message}
    with httpx.Client(timeout=httpx.Timeout(timeout, read=timeout)) as client:
        with client.stream("GET", url, params=params) as resp:
            if resp.status_code != 200:
                return frames, None, f"HTTP {resp.status_code}"
            for line in resp.iter_lines():
                if line == "":
                    continue
                if line.startswith("event:"):
                    etype = line[6:].strip()
                    frames.append(etype)
                elif line.startswith("data:"):
                    raw = line[5:].strip()
                    try:
                        data = json.loads(raw)
                    except json.JSONDecodeError:
                        continue
                    if data.get("type") == "APPROVAL_REQUEST":
                        approval_id = data.get("approval_id")
                        print(f"  [INFO] Got APPROVAL_REQUEST: id={approval_id} tool={data.get('name')}")
                        if action:
                            r = httpx.post(f"{BASE}/api/approve", json={
                                "session_id": session_id,
                                "approval_id": approval_id,
                                "approved": (action == "approve"),
                            }, timeout=10)
                            print(f"  [INFO] POST /api/approve -> {r.status_code}")
    return frames, approval_id, None

# --- Start server ---
config = uvicorn.Config(app, host="127.0.0.1", port=PORT, log_level="warning")
server = uvicorn.Server(config)
thread = threading.Thread(target=server.run, daemon=True)
thread.start()
for _ in range(50):
    try:
        httpx.get(f"{BASE}/healthz", timeout=2)
        break
    except Exception:
        time.sleep(0.2)

print(f"Server on {BASE}")
# Target path: system temp (definitely outside cwd)
target = os.path.join(tempfile.gettempdir(), "_approval_test_tmp.txt")
print(f"Target path (outside cwd): {target}")
# Clean up any leftover
if os.path.exists(target):
    os.remove(target)

# === TEST 1: APPROVE ===
print(f"\n{'='*60}")
print("TEST 1: APPROVE - write_file outside cwd")
print(f"{'='*60}")
r = httpx.post(f"{BASE}/api/sessions?fake=false", timeout=30)
if r.status_code != 200:
    print(f"  [SKIP] Cannot create real session: {r.text[:200]}")
else:
    sid = r.json()["session_id"]
    msg = f'Use the write_file tool to create a file at this exact path: "{target}" with content "approval test". Do not use any other tool.'
    frames, aid, err = sse_with_approval(sid, msg, action="approve")
    if err:
        check("Stream OK", False, err)
    else:
        check("Stream OK", True, f"{len(frames)} events")
        check("APPROVAL_REQUEST emitted", aid is not None)
        check("File created after approval", os.path.exists(target), target)
        # Cleanup
        if os.path.exists(target):
            os.remove(target)
    httpx.delete(f"{BASE}/api/sessions/{sid}", timeout=10)

# === TEST 2: REJECT ===
print(f"\n{'='*60}")
print("TEST 2: REJECT - write_file outside cwd")
print(f"{'='*60}")
target2 = os.path.join(tempfile.gettempdir(), "_approval_reject_tmp.txt")
if os.path.exists(target2):
    os.remove(target2)

r = httpx.post(f"{BASE}/api/sessions?fake=false", timeout=30)
if r.status_code != 200:
    print(f"  [SKIP] Cannot create real session: {r.text[:200]}")
else:
    sid = r.json()["session_id"]
    msg = f'Use the write_file tool to create a file at this exact path: "{target2}" with content "should not exist". Do not use any other tool.'
    frames, aid, err = sse_with_approval(sid, msg, action="reject")
    if err:
        check("Stream OK", False, err)
    else:
        check("Stream OK", True, f"{len(frames)} events")
        check("APPROVAL_REQUEST emitted", aid is not None)
        check("File NOT created (rejected)", not os.path.exists(target2))
    httpx.delete(f"{BASE}/api/sessions/{sid}", timeout=10)

# === Shutdown ===
server.should_exit = True
thread.join(timeout=5)

print(f"\n{'='*60}")
print(f"RESULTS: {passed} passed, {failed} failed")
print(f"{'='*60}")
sys.exit(0 if failed == 0 else 1)
