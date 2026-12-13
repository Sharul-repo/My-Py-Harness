"""Comprehensive backend test: approval flow + all session endpoints.

Carefully designed to:
  - Trigger APPROVAL_REQUEST deterministically (write_file to path OUTSIDE cwd)
  - Intercept the approval inline (POST /api/approve while stream is open)
  - Test both approve and reject scenarios
  - Test ALL session management endpoints
  - Keep messages SHORT to avoid context pruning issues

Run from parent:
  uv run python Agentic-coding/tests/backend/test_comprehensive.py Agentic-coding/backend
"""
import sys
import os
import time
import json
import threading
from datetime import datetime

import httpx
import uvicorn

_DEFAULT_BACKEND = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))), "backend")
BACKEND_DIR = os.path.abspath(sys.argv[1] if len(sys.argv) > 1 else _DEFAULT_BACKEND)
sys.path.insert(0, BACKEND_DIR)

from main import app  # noqa: E402

# --- Trace logger ---
TRACE = []
PORT = 8016
T0 = datetime.now()


def trace(msg):
    ts = datetime.now().strftime("%H:%M:%S.%f")[:-3]
    line = f"[{ts}] {msg}"
    TRACE.append(line)
    print(line)


def section(title):
    line = f"\n{'='*70}\n{title}\n{'='*70}"
    TRACE.append(line)
    print(line)


def check(name, ok, detail=""):
    s = "PASS" if ok else "FAIL"
    line = f"  [{s}] {name}" + (f" -- {detail}" if detail else "")
    TRACE.append(line)
    print(line)
    return ok


passed, failed, skipped = 0, 0, 0


def record(ok=True, skip=False):
    global passed, failed, skipped
    if skip:
        skipped += 1
    elif ok:
        passed += 1
    else:
        failed += 1


def write_trace():
    p = os.path.join(BACKEND_DIR, f"test_trace_{T0.strftime('%Y%m%d_%H%M%S')}.txt")
    with open(p, "w", encoding="utf-8") as f:
        f.write("\n".join(TRACE))
    return p


# --- SSE consumer that can intercept APPROVAL_REQUEST ---
def consume_sse_with_approval(base, session_id, message, approval_action=None, timeout=120.0):
    """Consume SSE stream. If approval_action is set ('approve'/'reject'),
    intercepts APPROVAL_REQUEST and POSTs the decision inline.
    
    Returns (status, frames_list, duration_ms, error)
    """
    url = f"{base}/api/chat/stream"
    params = {"session_id": session_id, "message": message}
    frames = []
    t_start = time.monotonic()
    approval_done = False

    with httpx.Client(timeout=httpx.Timeout(timeout, read=timeout)) as client:
        with client.stream("GET", url, params=params) as resp:
            status = resp.status_code
            if status != 200:
                body = ""
                try:
                    for chunk in resp.iter_text():
                        body += chunk
                except:
                    pass
                return status, frames, (time.monotonic() - t_start) * 1000, body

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
                    except:
                        continue

                    # Log key events
                    if data.get("type") == "TEXT_DELTA":
                        frames.append(("log", f"TEXT: {data.get('content', '')[:80]!r}"))
                    elif data.get("type") == "TOOL_CALL_START":
                        frames.append(("log", f"TOOL_START: {data.get('name')} {json.dumps(data.get('arguments', {}))[:100]}"))
                    elif data.get("type") == "TOOL_CALL_COMPLETE":
                        out = (data.get("output") or data.get("error") or "")[:150]
                        frames.append(("log", f"TOOL_DONE: {data.get('name')} ok={data.get('success')} out={out!r}"))
                    elif data.get("type") == "APPROVAL_REQUEST":
                        frames.append(("log", f"APPROVAL_REQUEST: id={data.get('approval_id')} tool={data.get('name')} cmd={data.get('command')!r}"))
                        # Intercept and respond!
                        if approval_action and not approval_done:
                            approval_id = data.get("approval_id")
                            approved = approval_action == "approve"
                            trace(f"  -> Intercepting approval! Sending {approval_action} for {approval_id}")
                            r = httpx.post(f"{base}/api/approve", json={
                                "session_id": session_id,
                                "approval_id": approval_id,
                                "approved": approved,
                            }, timeout=10)
                            trace(f"  -> POST /api/approve: {r.status_code} {r.text[:100]}")
                            approval_done = True
                    elif data.get("type") == "TEXT_COMPLETE":
                        frames.append(("log", f"COMPLETE: {data.get('content', '')[:150]!r}"))
                    elif data.get("type") == "AGENT_ERROR":
                        frames.append(("log", f"ERROR: {data.get('error', '')[:150]!r}"))

    duration = (time.monotonic() - t_start) * 1000
    return status, frames, duration, None


def get_events(frames):
    """Extract just the event type names from frames list."""
    return [f for f in frames if isinstance(f, str)]


def get_logs(frames):
    """Extract just the log entries from frames list."""
    return [f[1] for f in frames if isinstance(f, tuple)]


# --- Start server ---
CONFIG = uvicorn.Config(app, host="127.0.0.1", port=PORT, log_level="warning")
server = uvicorn.Server(CONFIG)
thread = threading.Thread(target=server.run, daemon=True)
thread.start()

base = f"http://127.0.0.1:{PORT}"
for _ in range(50):
    try:
        httpx.get(f"{base}/healthz", timeout=1.0)
        break
    except:
        time.sleep(0.1)
else:
    print("SERVER DID NOT START")
    sys.exit(1)

# --- Header ---
section(f"COMPREHENSIVE BACKEND TEST -- {T0.strftime('%Y-%m-%d %H:%M:%S')}")
trace(f"Server: {base}")
trace(f"Backend: {BACKEND_DIR}")
try:
    from app.config import get_agent_config
    cfg = get_agent_config()
    trace(f"Model: {cfg.model.name}")
    trace(f"Approval: {cfg.approval.value}")
    trace(f"CWD: {cfg.cwd}")
    trace(f"API key: {'set' if cfg.api_key else 'MISSING'}")
except Exception as e:
    trace(f"Config error: {e}")

# =====================================================================
# PART A: APPROVAL FLOW (the critical test)
# =====================================================================
section("PART A: APPROVAL FLOW")

# A1: APPROVE scenario
# Strategy: ask the LLM to write a file to a path OUTSIDE cwd.
# The agent's cwd is BACKEND_DIR. We'll target a path in the parent dir
# (which is outside cwd) to trigger NEEDS_CONFIRMATION.
trace("A1: APPROVE -- write_file to path outside cwd")
r = httpx.post(f"{base}/api/sessions", params={"fake": "false"}, timeout=30)
if r.status_code != 200:
    trace(f"SKIP: {r.text}")
    record(skip=True)
else:
    sid = r.json()["session_id"]
    # Set approval to on-request (it's default, but be explicit)
    httpx.patch(f"{base}/api/config", params={"session_id": sid},
                json={"approval": "on-request"}, timeout=10)

    # Target path: parent of BACKEND_DIR (outside cwd)
    outside_path = os.path.join(os.path.dirname(BACKEND_DIR), "_approval_test.txt")
    msg = f'Use the write_file tool to create a file at this exact path: "{outside_path}" with content "approval test". Do not use any other tool.'
    trace(f"Message: {msg[:100]!r}")

    status, frames, duration, err = consume_sse_with_approval(
        base, sid, msg, approval_action="approve", timeout=120
    )
    trace(f"Status: {status}, Duration: {duration:.0f}ms")
    for log in get_logs(frames):
        trace(f"  {log}")

    events = get_events(frames)
    check("A1: status 200", status == 200)
    check("A1: APPROVAL_REQUEST emitted", "APPROVAL_REQUEST" in events)
    check("A1: TOOL_CALL_COMPLETE present", "TOOL_CALL_COMPLETE" in events)
    check("A1: TEXT_COMPLETE present", "TEXT_COMPLETE" in events)

    # Verify the file was created (approved)
    file_exists = os.path.exists(outside_path)
    check("A1: file created (approved)", file_exists, f"path={outside_path}")

    # Clean up
    if file_exists:
        os.remove(outside_path)
        trace("  Cleaned up test file")
    httpx.delete(f"{base}/api/sessions/{sid}", timeout=15)
    record("APPROVAL_REQUEST" in events)

time.sleep(1)

# A2: REJECT scenario
trace("\nA2: REJECT -- write_file to path outside cwd")
r = httpx.post(f"{base}/api/sessions", params={"fake": "false"}, timeout=30)
if r.status_code != 200:
    trace(f"SKIP: {r.text}")
    record(skip=True)
else:
    sid = r.json()["session_id"]
    httpx.patch(f"{base}/api/config", params={"session_id": sid},
                json={"approval": "on-request"}, timeout=10)

    outside_path2 = os.path.join(os.path.dirname(BACKEND_DIR), "_approval_reject.txt")
    msg = f'Use the write_file tool to create a file at this exact path: "{outside_path2}" with content "should not exist". Do not use any other tool.'
    trace(f"Message: {msg[:100]!r}")

    status, frames, duration, err = consume_sse_with_approval(
        base, sid, msg, approval_action="reject", timeout=120
    )
    trace(f"Status: {status}, Duration: {duration:.0f}ms")
    for log in get_logs(frames):
        trace(f"  {log}")

    events = get_events(frames)
    check("A2: status 200", status == 200)
    check("A2: APPROVAL_REQUEST emitted", "APPROVAL_REQUEST" in events)
    check("A2: TOOL_CALL_COMPLETE present", "TOOL_CALL_COMPLETE" in events)

    # Verify the file was NOT created (rejected)
    file_exists = os.path.exists(outside_path2)
    check("A2: file NOT created (rejected)", not file_exists, f"exists={file_exists}")

    # Clean up if it somehow exists
    if file_exists:
        os.remove(outside_path2)
    httpx.delete(f"{base}/api/sessions/{sid}", timeout=15)
    record("APPROVAL_REQUEST" in events and not file_exists)

# =====================================================================
# PART B: SESSION MANAGEMENT ENDPOINTS
# =====================================================================
section("PART B: SESSION MANAGEMENT")

# Create a real session for all B tests
r = httpx.post(f"{base}/api/sessions", params={"fake": "false"}, timeout=30)
if r.status_code != 200:
    trace(f"SKIP ALL B: {r.text}")
    record(skip=True)
    record(skip=True)
    record(skip=True)
    record(skip=True)
    record(skip=True)
    record(skip=True)
    record(skip=True)
    record(skip=True)
    record(skip=True)
    record(skip=True)
else:
    sid = r.json()["session_id"]
    trace(f"Session: {sid}")

    # B1: /stats
    trace("\nB1: GET /stats")
    r = httpx.get(f"{base}/api/sessions/{sid}/stats", timeout=10)
    trace(f"  {r.status_code} {r.text[:200]}")
    check("B1: stats 200", r.status_code == 200)
    check("B1: has session_id", r.json().get("session_id") == sid)
    check("B1: has turn_count", "turn_count" in r.json())
    record(r.status_code == 200)

    # B2: /mcp
    trace("\nB2: GET /mcp")
    r = httpx.get(f"{base}/api/sessions/{sid}/mcp", timeout=10)
    trace(f"  {r.status_code} {r.text[:200]}")
    check("B2: mcp 200", r.status_code == 200)
    check("B2: has servers key", "servers" in r.json())
    record(r.status_code == 200)

    # B3: /tools
    trace("\nB3: GET /tools")
    r = httpx.get(f"{base}/api/tools?session_id={sid}", timeout=15)
    trace(f"  {r.status_code} count={r.json().get('count')}")
    check("B3: tools 200", r.status_code == 200)
    check("B3: has tools", r.json().get("count", 0) > 0)
    record(r.status_code == 200)

    # B4: /config (GET)
    trace("\nB4: GET /config")
    r = httpx.get(f"{base}/api/config?session_id={sid}", timeout=10)
    trace(f"  {r.status_code} {r.text[:200]}")
    check("B4: config 200", r.status_code == 200)
    check("B4: has model", "model" in r.json())
    record(r.status_code == 200)

    # B5: /config (PATCH - reasoning)
    trace("\nB5: PATCH /config (reasoning=medium)")
    r = httpx.patch(f"{base}/api/config", params={"session_id": sid},
                    json={"reasoning": "medium"}, timeout=10)
    trace(f"  {r.status_code} {r.text[:200]}")
    check("B5: patch 200", r.status_code == 200)
    check("B5: updated reasoning", r.json().get("updated", {}).get("reasoning") == "medium")
    record(r.status_code == 200)

    # B6: /clear
    trace("\nB6: POST /clear")
    r = httpx.post(f"{base}/api/sessions/{sid}/clear", timeout=10)
    trace(f"  {r.status_code} {r.text[:200]}")
    check("B6: clear 200", r.status_code == 200)
    record(r.status_code == 200)

    # B7: /save
    trace("\nB7: POST /save")
    r = httpx.post(f"{base}/api/sessions/{sid}/save", timeout=10)
    trace(f"  {r.status_code} {r.text[:200]}")
    check("B7: save 200", r.status_code == 200)
    record(r.status_code == 200)

    # B8: /sessions (saved list)
    trace("\nB8: GET /sessions/saved")
    r = httpx.get(f"{base}/api/sessions/saved", timeout=10)
    trace(f"  {r.status_code} count={r.json().get('count')}")
    check("B8: saved list 200", r.status_code == 200)
    saved_ids = [s["session_id"] for s in r.json().get("sessions", [])]
    check("B8: our session in list", sid in saved_ids)
    record(r.status_code == 200 and sid in saved_ids)

    # B9: /checkpoint
    trace("\nB9: POST /checkpoint")
    r = httpx.post(f"{base}/api/sessions/{sid}/checkpoint", timeout=10)
    trace(f"  {r.status_code} {r.text[:200]}")
    check("B9: checkpoint 200", r.status_code == 200)
    cp_id = r.json().get("checkpoint_id")
    check("B9: has checkpoint_id", cp_id is not None)
    record(r.status_code == 200 and cp_id is not None)

    # B10: /restore
    trace(f"\nB10: POST /restore (checkpoint={cp_id[:20] if cp_id else 'N/A'}...)")
    if cp_id:
        r = httpx.post(f"{base}/api/sessions/{sid}/restore",
                       json={"checkpoint_id": cp_id}, timeout=20)
        trace(f"  {r.status_code} {r.text[:200]}")
        check("B10: restore 200", r.status_code == 200)
        record(r.status_code == 200)
    else:
        trace("  SKIP: no checkpoint_id")
        record(skip=True)

    # B11: /resume
    trace("\nB11: POST /resume")
    r = httpx.post(f"{base}/api/sessions/resume",
                   json={"session_id": sid}, timeout=30)
    trace(f"  {r.status_code} {r.text[:200]}")
    check("B11: resume 200", r.status_code == 200)
    resumed_sid = r.json().get("session_id")
    check("B11: resumed session_id matches", resumed_sid == sid)
    record(r.status_code == 200)

    # Clean up the resumed session (it's a new live session with same ID)
    if resumed_sid:
        httpx.delete(f"{base}/api/sessions/{resumed_sid}", timeout=15)

    # B12: /resume non-existent
    trace("\nB12: POST /resume (non-existent)")
    r = httpx.post(f"{base}/api/sessions/resume",
                   json={"session_id": "nonexistent-123"}, timeout=10)
    trace(f"  {r.status_code} {r.text[:200]}")
    check("B12: resume 404", r.status_code == 404)
    record(r.status_code == 404)

    # B13: /restore non-existent checkpoint
    trace("\nB13: POST /restore (non-existent checkpoint)")
    r = httpx.post(f"{base}/api/sessions/{sid}/restore",
                   json={"checkpoint_id": "nonexistent_cp"}, timeout=10)
    trace(f"  {r.status_code} {r.text[:200]}")
    check("B13: restore 404", r.status_code == 404)
    record(r.status_code == 404)

# =====================================================================
# PART C: EDGE CASES
# =====================================================================
section("PART C: EDGE CASES")

# C1: Approve on fake session (should 400)
trace("\nC1: POST /approve on fake session")
r = httpx.post(f"{base}/api/sessions", params={"fake": "true"}, timeout=10)
fake_sid = r.json()["session_id"]
r = httpx.post(f"{base}/api/approve", json={
    "session_id": fake_sid, "approval_id": "x", "approved": True
}, timeout=10)
trace(f"  {r.status_code} {r.text[:200]}")
check("C1: approve on fake -> 400", r.status_code == 400)
record(r.status_code == 400)
httpx.delete(f"{base}/api/sessions/{fake_sid}", timeout=10)

# C2: Approve unknown approval_id on real session
trace("\nC2: POST /approve unknown approval_id")
r = httpx.post(f"{base}/api/sessions", params={"fake": "false"}, timeout=30)
if r.status_code == 200:
    rsid = r.json()["session_id"]
    r = httpx.post(f"{base}/api/approve", json={
        "session_id": rsid, "approval_id": "unknown-id", "approved": True
    }, timeout=10)
    trace(f"  {r.status_code} {r.text[:200]}")
    check("C2: unknown approval -> 404", r.status_code == 404)
    record(r.status_code == 404)
    httpx.delete(f"{base}/api/sessions/{rsid}", timeout=15)
else:
    record(skip=True)

# C3: Invalid PATCH config values
trace("\nC3: PATCH /config invalid values")
r = httpx.post(f"{base}/api/sessions", params={"fake": "false"}, timeout=30)
if r.status_code == 200:
    rsid = r.json()["session_id"]
    r = httpx.patch(f"{base}/api/config", params={"session_id": rsid},
                    json={"reasoning": "invalid"}, timeout=10)
    check("C3: invalid reasoning -> 400", r.status_code == 400)
    r = httpx.patch(f"{base}/api/config", params={"session_id": rsid},
                    json={"approval": "invalid"}, timeout=10)
    check("C3: invalid approval -> 400", r.status_code == 400)
    record(r.status_code == 400)
    httpx.delete(f"{base}/api/sessions/{rsid}", timeout=15)
else:
    record(skip=True)
    record(skip=True)

# =====================================================================
# SUMMARY
# =====================================================================
section("SUMMARY")
trace(f"Passed: {passed}")
trace(f"Failed: {failed}")
trace(f"Skipped: {skipped}")
trace(f"Total: {passed + failed + skipped}")
trace(f"Duration: {(datetime.now() - T0).total_seconds():.1f}s")

trace_path = write_trace()
trace(f"\nTrace: {trace_path}")

server.should_exit = True
thread.join(timeout=5)
print(f"\nDone. Trace: {trace_path}")
sys.exit(1 if failed else 0)
