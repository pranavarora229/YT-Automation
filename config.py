"""Shared config: loads .env (next to this file) into a dict. Stdlib only."""
import os
from pathlib import Path

ROOT = Path(__file__).resolve().parent


def load_env(path=ROOT / ".env"):
    env = {}
    if path.exists():
        for line in path.read_text().splitlines():
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            k, v = line.split("=", 1)
            env[k.strip()] = v.strip().strip('"').strip("'")
    # Real environment variables win over .env
    env.update({k: v for k, v in os.environ.items() if k in env})
    return env


ENV = load_env()


def get(key, required=True):
    val = ENV.get(key) or os.environ.get(key)
    if required and not val:
        raise SystemExit(f"Missing {key} — set it in {ROOT / '.env'}")
    return val
