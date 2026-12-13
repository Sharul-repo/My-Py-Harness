r"""Thorough end-to-end verification of the `shell` tool via FastAPI SSE:
1. Success with stdout (`exit_code == 0`)
2. Failure with stdout + stderr + non-zero exit code (`exit_code == 2`)
3. Captures real SSE frames for EventRenderer Rich-box replay in Node.

Run: ..\.venv\Scripts\python.exe tests\test_shell_e2e.py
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
from dotenv import load_dotenv
from main import app  # noqa: E402

PORT = 8094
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


def stream_shell(session_id: str, message: str):
    frames = []
    with httpx.Client(timeout=httpx.Timeout(120, read=120)) as c:
        with c.stream(
            "GET",
            f"{BASE}/api/chat/stream",
            params={"session_id": session_id, "message": message},
        ) as resp:
            if resp.status_code != 200:
                return resp.status_code, frames
            ev = "message"
            for line in resp.iter_lines():
                if line == "":
                    ev = "message"
                    continue
                if line.startswith("event:"):
                    ev = line[6:].strip()
                elif line.startswith("data:"):
                    raw = line[5:].strip()
                    frames.append((ev, json.loads(raw)))
    return 200, frames


def main():
    load_dotenv(os.path.join(BACKEND_DIR, ".env"))
    load_dotenv(os.path.join(os.path.dirname(WEB_DIR), ".env"))
    server = uvicorn.Server(
        uvicorn.Config(app, host="127.0.0.1", port=PORT, log_level="warning")
    )
    t = threading.Thread(target=server.run, daemon=True)
    t.start()
    for _ in range(40):
        try:
            if httpx.get(f"{BASE}/healthz", timeout=1).status_code == 200:
                break
        except Exception:
            time.sleep(0.2)

    r = httpx.post(f"{BASE}/api/sessions?fake=false", timeout=30)
    check("Create real session", r.status_code == 200)
    sid = r.json()["session_id"]

    base_url = os.environ.get("BASE_URL", "").rstrip("/")
    api_key = os.environ.get("API_KEY", "")
    model = (
        httpx.get(
            f"{base_url}/models",
            headers={"Authorization": f"Bearer {api_key}"},
            timeout=10,
        )
        .json()["data"][0]["id"]
    )
    httpx.patch(
        f"{BASE}/api/config",
        params={"session_id": sid},
        json={"model": model, "approval": "yolo", "persist": False},
        timeout=10,
    )

    print("\n=== 1. SHELL SUCCESS WITH STDOUT (exit_code == 0) ===")
    st1, frames1 = stream_shell(
        sid,
        'Run the shell tool with command "echo shell_approval_ok" and tell me what printed.',
    )
    check("SSE 200 (shell ok)", st1 == 200)
    tc1 = [f[1] for f in frames1 if f[0] == "TOOL_CALL_COMPLETE" and f[1].get("name") == "shell"]
    check("Received TOOL_CALL_COMPLETE for shell", len(tc1) >= 1)
    if tc1:
        check("Shell exit_code == 0", tc1[0].get("exit_code") == 0)
        check("Shell success is True", tc1[0].get("success") is True)
        check("Shell output contains shell_approval_ok", "shell_approval_ok" in (tc1[0].get("output") or ""))

    print("\n=== 2. SHELL FAILURE WITH STDOUT + STDERR (exit_code == 2) ===")
    st2, frames2 = stream_shell(
        sid,
        'Run the shell tool once with command "echo out_before_fail & echo err_line 1>&2 & exit /b 2" (do not create any files) and report the exit code.',
    )
    check("SSE 200 (failing shell)", st2 == 200)
    tc2 = [f[1] for f in frames2 if f[0] == "TOOL_CALL_COMPLETE" and f[1].get("name") == "shell"]
    check("Received TOOL_CALL_COMPLETE for failing shell", len(tc2) >= 1)
    if tc2:
        check("Failing shell success is False", tc2[0].get("success") is False)
        check("Failing shell exit_code == 2", tc2[0].get("exit_code") == 2, f"got {tc2[0].get('exit_code')}")
        out2 = tc2[0].get("output") or ""
        check("Failing shell captured stdout + stderr", "out_before_fail" in out2 and "err_line" in out2, repr(out2))

    out_file = os.path.join(HERE, "_shell_e2e_frames.json")
    with open(out_file, "w", encoding="utf-8") as fp:
        json.dump([frames1, frames2], fp, indent=2)

    httpx.delete(f"{BASE}/api/sessions/{sid}", timeout=10)
    server.should_exit = True
    t.join(timeout=4)
    print(f"\nSHELL E2E RESULTS: {passed} passed, {failed} failed")
    sys.exit(0 if failed == 0 else 1)


if __name__ == "__main__":
    main()
