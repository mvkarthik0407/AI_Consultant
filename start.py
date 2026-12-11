"""One-command launcher for the entire AI Tech Consultant system (Tasks 1, 2, 3 + UI)."""

from __future__ import annotations

import os
import signal
import subprocess
import sys
import time
from pathlib import Path

import httpx
from dotenv import load_dotenv


ROOT = Path(__file__).resolve().parent
load_dotenv(ROOT / ".env")


def wait_for_health(url: str, label: str, timeout_sec: float = 45.0) -> bool:
    deadline = time.time() + timeout_sec
    while time.time() < deadline:
        try:
            r = httpx.get(url, timeout=2.0)
            if r.status_code == 200:
                print(f"  [OK] {label} ready at {url}")
                return True
        except Exception:
            pass
        time.sleep(0.5)
    print(f"  [WARN] {label} did not respond at {url} within {timeout_sec}s")
    return False


def main() -> None:
    procs: list[tuple[str, subprocess.Popen]] = []
    env = os.environ.copy()

    print("Starting AI Tech Consultant services...")

    # 1. Task 1 — Knowledge Brain (Python FastAPI :8001)
    t1_cmd = [
        sys.executable,
        "-m",
        "uvicorn",
        "app.main:app",
        "--host",
        env.get("KNOWLEDGE_BRAIN_HOST", "127.0.0.1"),
        "--port",
        env.get("KNOWLEDGE_BRAIN_PORT", "8001"),
    ]
    procs.append(("Task 1 (Knowledge Brain)", subprocess.Popen(t1_cmd, cwd=ROOT / "task1-knowledge-brain", env=env)))

    kb_port = env.get("KNOWLEDGE_BRAIN_PORT", "8001")
    kb_base = f"http://127.0.0.1:{kb_port}"
    if wait_for_health(f"{kb_base}/health", "Task 1 Knowledge Brain"):
        try:
            h = httpx.get(f"{kb_base}/health", timeout=3.0).json()
            if h.get("active_articles", 0) == 0:
                seed = httpx.post(f"{kb_base}/demo/seed", timeout=15.0).json()
                print(f"  [SEED] Loaded {seed.get('total', 0)} sample Brilliant Directories articles into Task 1.")
        except Exception as exc:
            print(f"  [WARN] Could not auto-seed sample KB: {exc}")

    # 2. Task 2 — Inbox Agent (TypeScript Node 26 :8002)
    t2_cmd = ["node", "src/server.ts"]
    procs.append(("Task 2 (Inbox Agent)", subprocess.Popen(t2_cmd, cwd=ROOT / "task2-inbox-agent", env=env)))
    wait_for_health(f"http://127.0.0.1:{env.get('INBOX_AGENT_PORT', '8002')}/health", "Task 2 Inbox Agent")

    # 3. Task 3 — Meeting to Scope (Python FastAPI :8003)
    t3_cmd = [
        sys.executable,
        "-m",
        "uvicorn",
        "app.main:app",
        "--host",
        env.get("MEETING_SCOPE_HOST", "127.0.0.1"),
        "--port",
        env.get("MEETING_SCOPE_PORT", "8003"),
    ]
    procs.append(("Task 3 (Meeting to Scope)", subprocess.Popen(t3_cmd, cwd=ROOT / "task3-meeting-to-scope", env=env)))
    wait_for_health(f"http://127.0.0.1:{env.get('MEETING_SCOPE_PORT', '8003')}/health", "Task 3 Meeting to Scope")

    # 4. Unified Next.js UI (:3000 or $PORT in cloud)
    ui_dir = ROOT / "ui"
    ui_port = env.get("PORT", env.get("UI_PORT", "3000"))
    prod_mode = "--prod" in sys.argv
    if (ui_dir / "node_modules").exists():
        npm_bin = "npm.cmd" if os.name == "nt" else "npm"
        ui_args = (
            [npm_bin, "run", "start", "--", "-H", "0.0.0.0", "-p", ui_port]
            if prod_mode
            else [npm_bin, "run", "dev", "--", "-p", ui_port]
        )
        procs.append(("Unified Web UI", subprocess.Popen(ui_args, cwd=ui_dir, env=env)))
        print(f"  [UI] Starting Next.js console on port {ui_port} ({'prod' if prod_mode else 'dev'})")
    else:
        print("  [INFO] ui/node_modules not found. Run 'cd ui && npm install' once to enable the Web UI on :3000.")

    print("\nAll services running. Press Ctrl+C to stop.")

    def _shutdown(*_args) -> None:
        print("\nShutting down services...")
        for name, p in procs:
            if p.poll() is None:
                print(f"  Stopping {name}...")
                p.terminate()
        for _name, p in procs:
            try:
                p.wait(timeout=5)
            except subprocess.TimeoutExpired:
                p.kill()
        sys.exit(0)

    signal.signal(signal.SIGINT, _shutdown)
    if hasattr(signal, "SIGTERM"):
        signal.signal(signal.SIGTERM, _shutdown)

    while True:
        time.sleep(1.0)
        for name, p in procs:
            if p.poll() is not None:
                print(f"[WARN] {name} exited with code {p.returncode}")
                _shutdown()


if __name__ == "__main__":
    main()
