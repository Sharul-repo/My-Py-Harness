"""Comprehensive backend test - hits every endpoint."""
import sys
import os
import io
import json
import threading
import time
from datetime import datetime

# Fix Windows console encoding
sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8', errors='replace')

import httpx
import uvicorn

_DEFAULT_BACKEND = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))), "backend")
BACKEND_DIR = os.path.abspath(sys.argv[1] if len(sys.argv) > 1 else _DEFAULT_BACKEND)
sys.path.insert(0, BACKEND_DIR)

PORT = 8099
BASE = f"http://127.0.0.1:{PORT}"

from main import app  # noqa: E402

passed, failed, skipped = 0, 0, 0
results = []


def check(name, ok, detail=""):
    global passed, failed, skipped
    s = "PASS" if ok else "FAIL"
    line = f"  [{s}] {name}" + (f"  ({detail})" if detail else "")
    results.append(line)
    print(line)
    if ok:
        passed += 1
    else:
        failed += 1


def skip(name, reason=""):
    global skipped
    line = f"  [SKIP] {name}" + (f"  ({reason})" if reason else "")
    results.append(line)
    print(line)
    skipped += 1


def section(title):
    line = f"\n{'='*60}\n{title}\n{'='*60}"
    results.append(line)
    print(line)


def sse_collect(base, session_id, message, timeout=30.0):
    """Collect all SSE frames from the chat stream. Returns list of (event_name, data_dict)."""
    frames = []
    url = f"{base}/api/chat/stream"
    params = {"session_id": session_id, "message": message}
    try:
        with httpx.Client(timeout=httpx.Timeout(timeout, read=timeout)) as client:
            with client.stream("GET", url, params=params) as resp:
                if resp.status_code != 200:
                    return frames, f"HTTP {resp.status_code}"
                event_name = "message"
                for line in resp.iter_lines():
                    if line == "":
                        event_name = "message"
                        continue
                    if line.startswith("event:"):
                        event_name = line[6:].strip()
                    elif line.startswith("data:"):
                        raw = line[5:].strip()
                        try:
                            data = json.loads(raw)
                        except json.JSONDecodeError:
                            data = {"raw": raw}
                        frames.append((event_name, data))
    except Exception as e:
        return frames, str(e)
    return frames, None


def main():
    # Start server in background thread
    config = uvicorn.Config(app, host="127.0.0.1", port=PORT, log_level="warning")
    server = uvicorn.Server(config)
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()

    # Wait for server to be ready
    for _ in range(50):
        try:
            r = httpx.get(f"{BASE}/healthz", timeout=2)
            if r.status_code == 200:
                break
        except Exception:
            pass
        time.sleep(0.2)
    else:
        print("FATAL: Server did not start")
        return

    print(f"Server running on {BASE}")

    # ─── 1. Health ───────────────────────────────────────────────────
    section("1. Health Check")
    r = httpx.get(f"{BASE}/healthz")
    check("GET /healthz returns 200", r.status_code == 200)
    body = r.json()
    check("healthz has status=ok", body.get("status") == "ok")
    check("healthz has active_sessions", "active_sessions" in body)

    # ─── 2. Fake Session + SSE Stream ────────────────────────────────
    section("2. Fake Session + SSE Stream")
    r = httpx.post(f"{BASE}/api/sessions?fake=true")
    check("POST /api/sessions?fake=true returns 200", r.status_code == 200)
    fake_sid = r.json().get("session_id", "")
    check("session_id is non-empty", len(fake_sid) > 0)

    # Stream a message
    frames, err = sse_collect(BASE, fake_sid, "hello test")
    check("SSE stream returned frames", len(frames) > 0, f"{len(frames)} frames")
    if err:
        check("No SSE error", False, err)
    else:
        check("No SSE error", True)

    # Check expected event types
    event_types = [f[0] for f in frames]
    check("Has AGENT_START", "AGENT_START" in event_types)
    check("Has TEXT_DELTA", "TEXT_DELTA" in event_types)
    check("Has TOOL_CALL_START", "TOOL_CALL_START" in event_types)
    check("Has TOOL_CALL_COMPLETE", "TOOL_CALL_COMPLETE" in event_types)
    check("Has TEXT_COMPLETE", "TEXT_COMPLETE" in event_types)

    # ─── 3. List Sessions ────────────────────────────────────────────
    section("3. List Sessions")
    r = httpx.get(f"{BASE}/api/sessions")
    check("GET /api/sessions returns 200", r.status_code == 200)
    sessions = r.json().get("sessions", [])
    check("At least 1 session listed", len(sessions) >= 1)
    check("Fake session in list", any(s["session_id"] == fake_sid for s in sessions))

    # ─── 4. 404 for unknown session ──────────────────────────────────
    section("4. Error Handling")
    r = httpx.get(f"{BASE}/api/chat/stream?session_id=nonexistent&message=hi")
    check("Unknown session -> 404", r.status_code == 404)

    r = httpx.delete(f"{BASE}/api/sessions/nonexistent")
    check("DELETE unknown session -> 404", r.status_code == 404)

    # ─── 5. Tools (stateless) ────────────────────────────────────────
    section("5. Tools Endpoint (stateless)")
    r = httpx.get(f"{BASE}/api/tools")
    check("GET /api/tools returns 200", r.status_code == 200)
    tools = r.json().get("tools", [])
    check("Tools list is non-empty", len(tools) > 0, f"{len(tools)} tools")
    tool_names = [t["name"] for t in tools]
    check("Has read_file", "read_file" in tool_names)
    check("Has shell", "shell" in tool_names)

    # ─── 6. Config (requires real session) ───────────────────────────
    section("6. Config Endpoint (needs real session)")
    r = httpx.get(f"{BASE}/api/config?session_id={fake_sid}")
    # Fake session has no .config — should return a clean 400
    check("Config on fake session -> 400", r.status_code == 400, f"got {r.status_code}")
    r = httpx.patch(f"{BASE}/api/config?session_id={fake_sid}", json={"model": "x"})
    check("PATCH config on fake session -> 400", r.status_code == 400, f"got {r.status_code}")

    # ─── 7. Approve on fake session (should 400) ─────────────────────
    section("7. Approval on Fake Session")
    r = httpx.post(f"{BASE}/api/approve", json={
        "session_id": fake_sid,
        "approval_id": "test-123",
        "approved": True
    })
    check("Approve on fake session -> 400", r.status_code == 400)

    # ─── 8. Delete fake session ──────────────────────────────────────
    section("8. Delete Fake Session")
    r = httpx.delete(f"{BASE}/api/sessions/{fake_sid}")
    check("DELETE fake session -> 200", r.status_code == 200)
    r = httpx.get(f"{BASE}/api/sessions")
    sessions = r.json().get("sessions", [])
    check("Session no longer in list", not any(s["session_id"] == fake_sid for s in sessions))

    # ─── 9. Real Session (if .env has API key) ───────────────────────
    section("9. Real Session (LLM-backed)")
    has_key = os.path.exists(os.path.join(BACKEND_DIR, ".env"))
    if not has_key:
        skip("Real session test", "no .env file")
    else:
        r = httpx.post(f"{BASE}/api/sessions?fake=false", timeout=30)
        if r.status_code == 200:
            real_sid = r.json().get("session_id", "")
            check("Real session created", len(real_sid) > 0, real_sid[:12])

            # Config
            r = httpx.get(f"{BASE}/api/config?session_id={real_sid}")
            check("GET /api/config (real) -> 200", r.status_code == 200)
            if r.status_code == 200:
                cfg = r.json()
                check("Config has model", "model" in cfg)
                check("Config has approval", "approval" in cfg)

            # Tools with session
            r = httpx.get(f"{BASE}/api/tools?session_id={real_sid}")
            check("GET /api/tools (real session) -> 200", r.status_code == 200)

            # Stats
            r = httpx.get(f"{BASE}/api/sessions/{real_sid}/stats")
            check("GET /sessions/{id}/stats -> 200", r.status_code == 200)

            # MCP
            r = httpx.get(f"{BASE}/api/sessions/{real_sid}/mcp")
            check("GET /sessions/{id}/mcp -> 200", r.status_code == 200)

            # Clear
            r = httpx.post(f"{BASE}/api/sessions/{real_sid}/clear")
            check("POST /sessions/{id}/clear -> 200", r.status_code == 200)

            # Save
            r = httpx.post(f"{BASE}/api/sessions/{real_sid}/save")
            check("POST /sessions/{id}/save -> 200", r.status_code == 200)

            # List saved (verify only dedicated saved_sessions.json holds it + has title)
            r = httpx.get(f"{BASE}/api/sessions/saved")
            check("GET /sessions/saved -> 200", r.status_code == 200)
            check(
                "Saved list contains manually saved session",
                any(s.get("session_id") == real_sid for s in r.json().get("sessions", [])),
            )

            # Messages endpoint
            r_msgs = httpx.get(f"{BASE}/api/sessions/{real_sid}/messages")
            check("GET /sessions/{id}/messages -> 200", r_msgs.status_code == 200)
            check("Messages payload has messages list", isinstance(r_msgs.json().get("messages"), list))

            # Checkpoint
            r = httpx.post(f"{BASE}/api/sessions/{real_sid}/checkpoint")
            check("POST /sessions/{id}/checkpoint -> 200", r.status_code == 200)
            if r.status_code == 200:
                cp_id = r.json().get("checkpoint_id", "")
                # Restore
                r = httpx.post(f"{BASE}/api/sessions/{real_sid}/restore",
                               json={"checkpoint_id": cp_id})
                check("POST /sessions/{id}/restore -> 200", r.status_code == 200)

            # PATCH config (session-only + temp config.toml persistence test)
            r = httpx.patch(f"{BASE}/api/config?session_id={real_sid}",
                           json={"reasoning": "medium", "persist": False})
            check("PATCH /api/config (reasoning) -> 200", r.status_code == 200)

            import tempfile, tomli
            from pathlib import Path
            with tempfile.TemporaryDirectory() as tmpdir:
                tmp_toml = Path(tmpdir) / "config.toml"
                tmp_toml.write_text('hooks_enabled = false\n\n[model]\nname = "init-model"\ntemperature = 0.6\n', encoding="utf-8")
                app.state.config_toml_path = str(tmp_toml)
                try:
                    rp = httpx.patch(
                        f"{BASE}/api/config?session_id={real_sid}",
                        json={
                            "temperature": 0.35,
                            "context_window": 131072,
                            "max_turns": 42,
                            "cwd": str(Path(__file__).resolve().parent),
                            "reasoning": "high",
                            "persist": True,
                        },
                    )
                    check("PATCH /api/config (all fields + persist) -> 200", rp.status_code == 200, rp.text[:120])
                    saved_toml = tomli.loads(tmp_toml.read_text(encoding="utf-8"))
                    check("config.toml preserves hooks_enabled", saved_toml.get("hooks_enabled") is False)
                    check("config.toml saved temperature", saved_toml.get("model", {}).get("temperature") == 0.35)
                    check("config.toml saved context_window", saved_toml.get("model", {}).get("context_window") == 131072)
                    check("config.toml saved max_turns", saved_toml.get("max_turns") == 42)
                    check("config.toml saved reasoning", saved_toml.get("reasoning") == "high")
                finally:
                    app.state.config_toml_path = None

            # Resume (reuses same session_id, replaces entry in store, returns messages)
            r = httpx.post(f"{BASE}/api/sessions/resume",
                          json={"session_id": real_sid}, timeout=30)
            check("POST /sessions/resume -> 200", r.status_code == 200)
            if r.status_code == 200:
                rjson = r.json()
                resumed_sid = rjson.get("session_id", "")
                check("Resumed session has ID", len(resumed_sid) > 0)
                check("Resumed response includes messages", isinstance(rjson.get("messages"), list))

            # Clean up saved test entry so saved_sessions.json stays clean for the user
            r_del_saved = httpx.delete(f"{BASE}/api/sessions/saved/{real_sid}", timeout=10)
            check("DELETE /api/sessions/saved/{id} -> 200", r_del_saved.status_code == 200)

            # Delete the (resumed) session - same ID as original
            r = httpx.delete(f"{BASE}/api/sessions/{real_sid}", timeout=10)
            check("DELETE real session -> 200", r.status_code == 200)
        else:
            skip("Real session test", f"POST /api/sessions?fake=false -> {r.status_code}: {r.text[:100]}")

    # ─── Shutdown ────────────────────────────────────────────────────
    section("SHUTDOWN")
    server.should_exit = True
    thread.join(timeout=5)

    # ─── Summary ─────────────────────────────────────────────────────
    print(f"\n{'='*60}")
    print(f"RESULTS: {passed} passed, {failed} failed, {skipped} skipped")
    print(f"{'='*60}")

    # Write trace
    trace_path = os.path.join(BACKEND_DIR, f"test_trace_{datetime.now().strftime('%Y%m%d_%H%M%S')}.txt")
    with open(trace_path, "w", encoding="utf-8") as f:
        f.write("\n".join(results))
    print(f"Trace: {trace_path}")

    return failed == 0


if __name__ == "__main__":
    ok = main()
    sys.exit(0 if ok else 1)
