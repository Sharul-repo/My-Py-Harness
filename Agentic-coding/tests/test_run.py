"""Smoke test run.py (single process). Launch, confirm / + /healthz, kill tree.
Run from parent:  uv run python Agentic-coding/tests/test_run.py
"""
import sys, os, io, time, subprocess, socket
sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8', errors='replace')
import httpx

WEB_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PARENT = os.path.dirname(WEB_DIR)
PY = sys.executable
RUN = os.path.join(WEB_DIR, "run.py")
PORT = 8000

def port_open(p):
    s = socket.socket(); s.settimeout(0.5)
    try:
        s.connect(("127.0.0.1", p)); return True
    except Exception:
        return False
    finally:
        s.close()

proc = subprocess.Popen([PY, RUN], cwd=PARENT,
    stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
    text=True, encoding='utf-8', errors='replace')

up = False
for _ in range(60):
    if port_open(PORT):
        up = True; break
    if proc.poll() is not None:
        print("run.py exited early")
        break
    time.sleep(0.5)

ok = up
if up:
    try:
        r = httpx.get(f"http://127.0.0.1:{PORT}/", timeout=5)
        ok = ok and r.status_code == 200 and "xterm" in r.text.lower()
        print(f"  GET / -> {r.status_code} (xterm={'xterm' in r.text.lower()})")
    except Exception as e:
        ok = False; print("  GET / failed:", e)
    try:
        r = httpx.get(f"http://127.0.0.1:{PORT}/healthz", timeout=5)
        ok = ok and r.status_code == 200
        print(f"  GET /healthz -> {r.status_code}")
    except Exception as e:
        ok = False; print("  healthz failed:", e)

subprocess.run(["taskkill", "/F", "/T", "/PID", str(proc.pid)], capture_output=True)
try:
    proc.wait(timeout=8)
except Exception:
    pass
time.sleep(1)
ok = ok and not port_open(PORT)
print(f"\nRUN.SMOKE {'PASS' if ok else 'FAIL'}")
sys.exit(0 if ok else 1)
