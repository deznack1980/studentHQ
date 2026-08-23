"""Load Canvas settings from the environment / a local .env file."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv

DEFAULT_CANVAS_BASE_URL = "https://learn.maricopa.edu"
# Typical Canvas page size; keep requests few while staying under common caps.
DEFAULT_PER_PAGE = 100
DEFAULT_TIMEOUT_SECONDS = 30.0


class ConfigError(RuntimeError):
    """Raised when required configuration is missing or invalid."""


@dataclass(frozen=True)
class Settings:
    canvas_base_url: str
    canvas_access_token: str
    timeout_seconds: float = DEFAULT_TIMEOUT_SECONDS
    per_page: int = DEFAULT_PER_PAGE

    def __repr__(self) -> str:
        # Never include the access token in debug output.
        return (
            f"Settings(canvas_base_url={self.canvas_base_url!r}, "
            f"canvas_access_token='[REDACTED]', "
            f"timeout_seconds={self.timeout_seconds}, per_page={self.per_page})"
        )


def load_settings(env_file: Path | None = None) -> Settings:
    """
    Load settings from process environment, optionally overlaying a .env file.

    Existing environment variables take precedence over values in the file.
    The access token is never written back to disk.
    """
    if env_file is not None:
        load_dotenv(env_file, override=False)
    else:
        # Walk from cwd so `python -m studenthq` works from the repo root.
        load_dotenv(override=False)

    base_url = (os.getenv("CANVAS_BASE_URL") or DEFAULT_CANVAS_BASE_URL).strip().rstrip("/")
    token = (os.getenv("CANVAS_ACCESS_TOKEN") or "").strip()

    if not token:
        raise ConfigError(
            "CANVAS_ACCESS_TOKEN is not set. Copy .env.example to .env and "
            "paste your Canvas access token locally. The token is never committed."
        )
    if not base_url.startswith("https://"):
        raise ConfigError("CANVAS_BASE_URL must be an https URL.")

    return Settings(canvas_base_url=base_url, canvas_access_token=token)
