"""Quick check that the V2 frontend modules and assets are served correctly."""
import sys
import os

WEB_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(WEB_DIR, "backend"))
os.chdir(os.path.join(WEB_DIR, "backend"))

from main import app
from fastapi.testclient import TestClient

client = TestClient(app)

r = client.get("/")
print(f"GET / -> {r.status_code} ({len(r.text)} bytes)")
assert r.status_code == 200
assert "xterm" in r.text
assert "addon-canvas" in r.text
assert 'type="module" src="app.js"' in r.text

for asset, marker in [
    ("/app.js", "EventRenderer"),
    ("/style.css", "--bg-canvas"),
    ("/js/api.js", "createSession"),
    ("/js/ansi.js", "renderToolResultBox"),
    ("/js/terminal.js", "TerminalController"),
    ("/js/commands.js", "executeSlashCommand"),
    ("/js/panels.js", "PanelsController"),
    ("/js/themes.js", "tokyo-night"),
]:
    resp = client.get(asset)
    print(f"GET {asset} -> {resp.status_code} ({len(resp.text)} bytes)")
    assert resp.status_code == 200
    assert marker in resp.text

r = client.get("/healthz")
print(f"GET /healthz -> {r.status_code} {r.json()}")
assert r.status_code == 200

assert not os.path.exists(os.path.join(WEB_DIR, "frontend", "gradio"))

print("\nAll checks passed")
