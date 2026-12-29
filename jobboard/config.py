"""Paths and environment settings."""
from __future__ import annotations

import os
from pathlib import Path

from dotenv import dotenv_values

ROOT = Path(__file__).resolve().parent.parent
DATA = Path(os.environ.get("JOBBOARD_DATA", ROOT / "data"))
WATCHLIST = ROOT / "config" / "companies.yaml"
SOURCES = ROOT / "config" / "sources.yaml"
_env = dotenv_values(ROOT / ".env")


def env(name: str, default: str = "") -> str:
    return os.environ.get(name) or _env.get(name) or default


def api_key() -> str:
    return env("ANTHROPIC_API_KEY") or env("CLAUDE_API_KEY")


SNAPSHOT = env("JOBBOARD_SNAPSHOT")      # another snapshot URL, or "off"
MODEL = env("JOBBOARD_MODEL", "claude-opus-5-6")
PORT = int(env("PORT", "8770"))
USER_AGENT = "job-board/0.1 (personal internship aggregator)"


def ensure_dirs() -> None:
    for d in ("", "resumes", "output", "letters"):
        (DATA / d).mkdir(parents=True, exist_ok=True)
