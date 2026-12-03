from __future__ import annotations

import json
import sys
import time
import urllib.request
from pathlib import Path

ENV_PATH = Path(__file__).resolve().parent / ".env"


def load_peer_env() -> dict[str, str]:
    env: dict[str, str] = {}
    if not ENV_PATH.exists():
        return env
    for line in ENV_PATH.read_text(encoding="utf-8-sig").splitlines():
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        env[k.strip()] = v.strip()
    return env


def main() -> int:
    sys.stdout.reconfigure(encoding="utf-8")
    env = load_peer_env()
    port = env.get("PEER_PORT", "8770")
    token = env.get("PEER_TOKEN", "")
    url = f"http://127.0.0.1:{port}/api/tasks/wait?timeout=25"

    while True:
        try:
            req = urllib.request.Request(url, headers={"Authorization": f"Bearer {token}"})
            with urllib.request.urlopen(req, timeout=35) as resp:
                data = json.loads(resp.read().decode("utf-8"))
                tasks = data.get("tasks", [])
                if tasks:
                    print(json.dumps(tasks, ensure_ascii=False, indent=2), flush=True)
                    return 0
        except Exception:
            time.sleep(2.0)


if __name__ == "__main__":
    raise SystemExit(main())
