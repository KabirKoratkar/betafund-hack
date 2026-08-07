"""Environment loading shared by the proxy, dashboard, and helper scripts."""

from __future__ import annotations

import os
from pathlib import Path

from dotenv import load_dotenv

REPO_ROOT = Path(__file__).resolve().parents[1]


def load_environment() -> None:
    """Load secrets without overriding variables supplied by the process.

    The on-site credential bundle is named ``local.env``. Standard ``.env``
    remains supported, with ``local.env`` taking precedence when both exist.
    """
    load_dotenv(REPO_ROOT / "local.env", override=False)
    load_dotenv(REPO_ROOT / ".env", override=False)


def configured_value(name: str) -> str | None:
    """Return a real configuration value, excluding template placeholders."""
    value = os.getenv(name)
    if not value:
        return None

    normalized = value.strip().lower()
    placeholder_markers = (
        "your_username",
        "your_password",
        "your-key",
        "your_key",
        "your-everos",
        "abc12345",
    )
    if any(marker in normalized for marker in placeholder_markers):
        return None
    return value
