r"""Live E2E test against the FastAPI server (V2 UI assets + real LLM SSE turns + persistence).

Run: ..\.venv\Scripts\python.exe tests\test_live_e2e.py
"""
import io
import json
import os
import sys
import threading
import time

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace")

HERE = os.path.dirname(os.path.abspath(__file__))
WEB_DIR = os.path.dirname(HERE)
BACKEND_DIR = os.path.join(WEB_DIR, "backend")
os.chdir(BACKEND_DIR)
sys.path.insert(0, BACKEND_DIR)

import httpx
import uvicorn
from main import app  # noqa: E402

PORT = 8097
BASE = f"http://127.0.0.1:{PORT}"

passed = 0
failed = 0


def check(name, ok, detail=""):
    global passed, failed
    tag = "PASS" if ok else "FAIL"
    print(f"  [{tag}] {name}" + (f" ({detail})" if detail else ""))
    if ok:
        passed += 1
    else:
        failed += 1


def stream_turn(session_id: str, message: str, timeout: float = 120.0):
    frames = []
    with httpx.Client(timeout=httpx.Timeout(timeout, read=timeout)) as client:
        with client.stream(
            "GET",
            f"{BASE}/api/chat/stream",
            params={"session_id": session_id, "message": message},
        ) as resp:
            status = resp.status_code
            if status != 200:
                return status, frames
            ev_name = "message"
            for line in resp.iter_lines():
                if line == "":
                    ev_name = "message"
                    continue
                if line.startswith("event:"):
                    ev_name = line[6:].strip()
                elif line.startswith("data:"):
                    raw = line[5:].strip()
                    try:
                        data = json.loads(raw)
                    except json.JSONDecodeError:
                        data = {"raw": raw}
                    frames.append((ev_name, data))
    return 200, frames


def main():
    server = uvicorn.Server(
        uvicorn.Config(app, host="127.0.0.1", port=PORT, log_level="warning")
    )
    t = threading.Thread(target=server.run, daemon=True)
    t.start()

    for _ in range(50):
        try:
            r = httpx.get(f"{BASE}/healthz", timeout=1)
            if r.status_code == 200:
                break
        except Exception:
            time.sleep(0.2)

    print("=== 1. V2 STATIC ASSETS ===")
    for path in [
        "/",
        "/style.css",
        "/app.js",
        "/js/api.js",
        "/js/ansi.js",
        "/js/terminal.js",
        "/js/commands.js",
        "/js/panels.js",
    ]:
        r = httpx.get(f"{BASE}{path}", timeout=5)
        check(f"GET {path}", r.status_code == 200, f"{len(r.text)} bytes")

    print("\n=== 2. REAL SESSION + CONFIG + TOOLS + MCP ===")
    r = httpx.post(f"{BASE}/api/sessions?fake=false", timeout=30)
    check("POST /api/sessions?fake=false", r.status_code == 200, r.text[:80])
    sid = r.json()["session_id"]

    cfg = httpx.get(f"{BASE}/api/config", params={"session_id": sid}, timeout=10).json()
    check("GET /api/config has model", bool(cfg.get("model")), cfg.get("model", ""))

    # Switch model dynamically via PATCH /api/config to whatever model BASE_URL currently serves
    from dotenv import load_dotenv
    load_dotenv(os.path.join(BACKEND_DIR, ".env"))
    load_dotenv(os.path.join(os.path.dirname(WEB_DIR), ".env"))
    base_url = os.environ.get("BASE_URL", "")
    api_key = os.environ.get("API_KEY", "")
    if base_url:
        try:
            mr = httpx.get(
                base_url.rstrip("/") + "/models",
                headers={"Authorization": f"Bearer {api_key}"},
                timeout=10,
            )
            if mr.status_code == 200:
                models = [m.get("id") for m in mr.json().get("data", []) if m.get("id")]
                if models and cfg.get("model") not in models:
                    pr = httpx.patch(
                        f"{BASE}/api/config",
                        params={"session_id": sid},
                        json={"model": models[0], "persist": False},
                        timeout=10,
                    )
                    check(
                        f"PATCH /api/config model -> {models[0]}",
                        pr.status_code == 200,
                        pr.text[:80],
                    )
        except Exception as e:
            print(f"  [INFO] /models lookup skipped: {e}")

    tools = httpx.get(f"{BASE}/api/tools", params={"session_id": sid}, timeout=10).json()
    check("GET /api/tools >= 15", tools.get("count", 0) >= 15, f"count={tools.get('count')}")
    mcp = httpx.get(f"{BASE}/api/sessions/{sid}/mcp", timeout=10)
    check("GET /api/sessions/{id}/mcp", mcp.status_code == 200, str(mcp.json()))

    prompts = [
        ("list_dir", "Use the list_dir tool on '.' and list 3 entries you see."),
        (
            "read_file",
            "Use the read_file tool on 'main.py' with offset 1 and limit 12, then state in one sentence what framework it imports.",
        ),
        (
            "grep",
            "Use the grep tool to search for 'SessionStore' in 'app' and state which file defines it.",
        ),
    ]

    captured_turns = []
    print("\n=== 3. LIVE LLM TURNS ===")
    for expected_tool, prompt in prompts:
        print(f"\n  >> INPUT: {prompt}")
        status, frames = stream_turn(sid, prompt)
        check(f"SSE 200 for {expected_tool}", status == 200)
        etypes = [f[0] for f in frames]
        tool_starts = [f[1] for f in frames if f[0] == "TOOL_CALL_START"]
        tool_completes = [f[1] for f in frames if f[0] == "TOOL_CALL_COMPLETE"]
        text_complete = [f[1] for f in frames if f[0] == "TEXT_COMPLETE"]
        errors = [f[1] for f in frames if f[0] == "AGENT_ERROR"]

        check(f"No AGENT_ERROR ({expected_tool})", len(errors) == 0, str(errors[:1]))
        check(
            f"Called {expected_tool}",
            any(tc.get("name") == expected_tool for tc in tool_completes)
            or any(ts.get("name") == expected_tool for ts in tool_starts),
            f"tools={[tc.get('name') for tc in tool_completes]}",
        )
        check(
            f"Tool succeeded ({expected_tool})",
            any(tc.get("success") is True for tc in tool_completes),
        )
        final_text = text_complete[-1].get("content", "") if text_complete else ""
        check(f"LLM returned response ({expected_tool})", len(final_text.strip()) > 0)
        print(f"  << TOOLS: {[tc.get('name') for tc in tool_completes]}")
        print(f"  << RESPONSE: {final_text.strip()[:240]}")
        captured_turns.append(
            {
                "prompt": prompt,
                "frames": frames,
                "response": final_text.strip(),
            }
        )

    print("\n=== 4. STATS, SAVE, CHECKPOINT, RESTORE, PATCH CONFIG, CLEAR, DELETE ===")
    stats = httpx.get(f"{BASE}/api/sessions/{sid}/stats", timeout=10).json()
    check(
        "Stats turn_count >= 3 and total_tokens > 0",
        stats.get("turn_count", 0) >= 3
        and stats.get("token_usage", {}).get("total_tokens", 0) > 0,
        f"turns={stats.get('turn_count')}, tokens={stats.get('token_usage', {}).get('total_tokens')}",
    )

    r_save = httpx.post(f"{BASE}/api/sessions/{sid}/save", timeout=10)
    check("POST /save", r_save.status_code == 200)
    saved = httpx.get(f"{BASE}/api/sessions/saved", timeout=10).json()
    check(
        "Saved list contains session",
        any(s.get("session_id") == sid for s in saved.get("sessions", [])),
    )

    r_msgs = httpx.get(f"{BASE}/api/sessions/{sid}/messages", timeout=10)
    check("GET /messages -> 200", r_msgs.status_code == 200)
    check(
        "GET /messages has user & assistant messages",
        len(r_msgs.json().get("messages", [])) >= 4,
        f"count={len(r_msgs.json().get('messages', []))}",
    )

    r_cp = httpx.post(f"{BASE}/api/sessions/{sid}/checkpoint", timeout=10)
    check("POST /checkpoint", r_cp.status_code == 200)
    cp_id = r_cp.json().get("checkpoint_id", "")

    r_patch = httpx.patch(
        f"{BASE}/api/config",
        params={"session_id": sid},
        json={"reasoning": "medium", "persist": False},
        timeout=10,
    )
    check("PATCH /api/config reasoning=medium", r_patch.status_code == 200)

    r_restore = httpx.post(
        f"{BASE}/api/sessions/{sid}/restore",
        json={"checkpoint_id": cp_id},
        timeout=20,
    )
    check("POST /restore", r_restore.status_code == 200)

    # Delete active session, then resume from saved file and verify conversation restored
    httpx.delete(f"{BASE}/api/sessions/{sid}", timeout=10)
    r_res = httpx.post(f"{BASE}/api/sessions/resume", json={"session_id": sid}, timeout=30)
    check("POST /sessions/resume -> 200", r_res.status_code == 200)
    res_msgs = r_res.json().get("messages", []) if r_res.status_code == 200 else []
    check("Resumed session returns conversation messages", len(res_msgs) >= 4, f"count={len(res_msgs)}")

    r_clear = httpx.post(f"{BASE}/api/sessions/{sid}/clear", timeout=10)
    check("POST /clear", r_clear.status_code == 200)

    r_del_saved = httpx.delete(f"{BASE}/api/sessions/saved/{sid}", timeout=10)
    check("DELETE /api/sessions/saved/{id}", r_del_saved.status_code == 200)

    r_del = httpx.delete(f"{BASE}/api/sessions/{sid}", timeout=10)
    check("DELETE /api/sessions/{id}", r_del.status_code == 200)

    # Save captured frames to scratch for optional JS EventRenderer replay verification
    out_path = os.path.join(HERE, "_live_e2e_frames.json")
    with open(out_path, "w", encoding="utf-8") as fp:
        json.dump(captured_turns, fp, indent=2, default=str)
    print(f"\nSaved live frames to {out_path}")

    server.should_exit = True
    t.join(timeout=5)
    print(f"\nLIVE E2E RESULTS: {passed} passed, {failed} failed")
    sys.exit(0 if failed == 0 else 1)


if __name__ == "__main__":
    main()
