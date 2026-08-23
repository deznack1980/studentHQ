"""Canvas API errors that never include credentials."""

from __future__ import annotations


class CanvasError(RuntimeError):
    """Base class for Canvas client failures."""


class CanvasAuthError(CanvasError):
    """Token missing, invalid, expired, or rejected (typically HTTP 401)."""


class CanvasHttpError(CanvasError):
    """Non-success HTTP response that is not an auth failure."""

    def __init__(self, message: str, status_code: int | None = None) -> None:
        super().__init__(message)
        self.status_code = status_code


class CanvasTimeoutError(CanvasError):
    """Request exceeded the configured timeout."""
