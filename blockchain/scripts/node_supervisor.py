"""Runs ONE Besu node and stops it gracefully on Windows (Stage 8).

Windows has no SIGTERM. Killing ``java.exe`` would skip Besu's shutdown hooks (RocksDB
would not be closed cleanly). This supervisor therefore runs in its own (hidden) console
together with the Besu JVM. To stop, ``besunet.py stop`` creates the node's ``stop.request``
file; the supervisor then sends CTRL+C to its console – the JVM receives it like a
terminal Ctrl+C and runs Besu's normal shutdown (database closed, peers disconnected).
Only if Besu has not exited after the timeout is it terminated (and that is recorded).

Usage (started by besunet.py, never by hand):
    python node_supervisor.py <node_dir> <java_exe> <argfile>
"""

from __future__ import annotations

import ctypes
import json
import os
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

CTRL_C_EVENT = 0


def now() -> str:
    return datetime.now(timezone.utc).isoformat()


def main() -> int:
    node_dir, java, argfile = Path(sys.argv[1]), sys.argv[2], sys.argv[3]
    stop_file = node_dir / "stop.request"
    state_file = node_dir / "supervisor.json"
    stop_file.unlink(missing_ok=True)
    log = open(node_dir / "besu.log", "ab", buffering=0)
    log.write(f"\n===== supervisor start {now()} =====\n".encode())
    # The "ignore CTRL+C" flag is inherited from whoever started us (shells often set it). Clear it BEFORE
    # creating the JVM so the JVM receives CTRL+C and runs Besu's normal shutdown.
    ctypes.windll.kernel32.SetConsoleCtrlHandler(None, False)
    child = subprocess.Popen([java, f"@{argfile}"], stdout=log, stderr=subprocess.STDOUT, cwd=str(node_dir))
    # Ignore CTRL+C in THIS process only (set after the child was created: the flag is inherited).
    ctypes.windll.kernel32.SetConsoleCtrlHandler(None, True)
    state = {"supervisorPid": os.getpid(), "javaPid": child.pid, "startedAt": now(), "status": "running"}
    state_file.write_text(json.dumps(state), encoding="utf-8")
    while True:
        code = child.poll()
        if code is not None:
            state.update(status="exited", exitCode=code, endedAt=now())
            break
        if stop_file.exists():
            state.update(status="stopping", stopRequestedAt=now())
            state_file.write_text(json.dumps(state), encoding="utf-8")
            ctypes.windll.kernel32.GenerateConsoleCtrlEvent(CTRL_C_EVENT, 0)
            try:
                code = child.wait(timeout=90)
                state.update(status="stopped", graceful=True, exitCode=code, endedAt=now())
            except subprocess.TimeoutExpired:
                child.kill()
                code = child.wait()
                state.update(status="killed", graceful=False, exitCode=code, endedAt=now())
            break
        time.sleep(0.5)
    stop_file.unlink(missing_ok=True)
    state_file.write_text(json.dumps(state), encoding="utf-8")
    log.write(f"===== supervisor end {now()} {state['status']} =====\n".encode())
    return 0


if __name__ == "__main__":
    sys.exit(main())
