"""Environment-driven settings for the FinAlly backend.

Loads the repo-root ``.env`` (if present) before reading environment variables.
Missing ``.env`` is not an error — the simulator + mock LLM defaults keep the app
runnable with zero configuration.
"""

from __future__ import annotations

import os
from pathlib import Path

from dotenv import load_dotenv

# backend/app/config.py -> backend/app -> backend -> <repo root>
REPO_ROOT: Path = Path(__file__).resolve().parents[2]
ENV_FILE: Path = REPO_ROOT / ".env"

# Tolerate an absent .env: load_dotenv() is a no-op when the file is missing.
load_dotenv(dotenv_path=ENV_FILE, override=False)


def _env_bool(name: str, default: bool = False) -> bool:
    """Parse a boolean environment variable ('true'/'1'/'yes'/'on')."""
    raw = os.environ.get(name)
    if raw is None or not raw.strip():
        return default
    return raw.strip().lower() in {"true", "1", "yes", "on"}


def _env_str(name: str) -> str | None:
    """Read an environment variable, treating blank as unset."""
    raw = os.environ.get(name)
    if raw is None:
        return None
    raw = raw.strip()
    return raw or None


def _env_path(name: str, default: Path) -> Path:
    raw = _env_str(name)
    return Path(raw).expanduser().resolve() if raw else default


# --- Paths ---
DB_PATH: Path = _env_path("DB_PATH", REPO_ROOT / "db" / "finally.db")
STATIC_DIR: Path = _env_path("STATIC_DIR", REPO_ROOT / "frontend" / "out")

# --- Feature flags ---
DEV_MODE: bool = _env_bool("DEV_MODE", False)
LLM_MOCK: bool = _env_bool("LLM_MOCK", False)

# --- Secrets (both optional; absence selects a fallback implementation) ---
OPENROUTER_API_KEY: str | None = _env_str("OPENROUTER_API_KEY")
MASSIVE_API_KEY: str | None = _env_str("MASSIVE_API_KEY")

# --- Constants ---
SNAPSHOT_INTERVAL_SECONDS: int = 30
DEFAULT_USER_ID: str = "default"
STARTING_CASH: float = 10000.0

# CORS origin allowed in dev mode (Next.js dev server).
DEV_CORS_ORIGINS: list[str] = ["http://localhost:3000"]
