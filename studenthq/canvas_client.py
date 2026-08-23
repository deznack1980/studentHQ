"""Read-only Canvas REST client (Phase 1: current user + courses)."""

from __future__ import annotations

import re
from typing import Any, Iterator
from urllib.parse import urljoin

import requests

from studenthq.config import Settings
from studenthq.exceptions import CanvasAuthError, CanvasError, CanvasHttpError, CanvasTimeoutError
from studenthq.models import CanvasCourse, CanvasUser, parse_courses, parse_user
from studenthq.security import redact

# Canvas pagination: Link: <url>; rel="next"
_LINK_NEXT_RE = re.compile(r'<([^>]+)>\s*;\s*rel="next"', re.IGNORECASE)


def parse_next_link(link_header: str | None) -> str | None:
    """Extract the rel=next URL from a Canvas/RFC 5988 Link header."""
    if not link_header:
        return None
    match = _LINK_NEXT_RE.search(link_header)
    return match.group(1) if match else None


class CanvasClient:
    """Authenticated GET-only client. Never logs the access token."""

    def __init__(self, settings: Settings, session: requests.Session | None = None) -> None:
        self._settings = settings
        self._session = session or requests.Session()
        self._session.headers.update(
            {
                "Authorization": f"Bearer {settings.canvas_access_token}",
                "Accept": "application/json",
                "User-Agent": "StudentHQ/0.1 (personal-mvp; read-only)",
            }
        )

    def close(self) -> None:
        self._session.close()

    def __enter__(self) -> CanvasClient:
        return self

    def __exit__(self, *args: object) -> None:
        self.close()

    def get_self(self) -> CanvasUser:
        payload = self._get_json("/api/v1/users/self")
        return parse_user(payload)

    def list_courses(self, enrollment_state: str = "active") -> list[CanvasCourse]:
        """Return courses for the current user, following pagination."""
        params = {
            "enrollment_state": enrollment_state,
            "per_page": self._settings.per_page,
        }
        items: list[CanvasCourse] = []
        for page in self._paginate("/api/v1/courses", params=params):
            items.extend(parse_courses(page))
        return items

    def _paginate(self, path: str, params: dict[str, Any] | None = None) -> Iterator[Any]:
        url = self._url(path)
        query = params
        while url:
            payload, next_url = self._get_json_and_next(url, params=query)
            yield payload
            url = next_url
            query = None  # subsequent pages already include query string

    def _get_json(self, path: str, params: dict[str, Any] | None = None) -> Any:
        payload, _next = self._get_json_and_next(self._url(path), params=params)
        return payload

    def _get_json_and_next(
        self, url: str, params: dict[str, Any] | None = None
    ) -> tuple[Any, str | None]:
        try:
            response = self._session.get(
                url,
                params=params,
                timeout=self._settings.timeout_seconds,
            )
        except requests.Timeout as exc:
            raise CanvasTimeoutError(
                self._safe(f"Canvas request timed out after {self._settings.timeout_seconds:.0f}s.")
            ) from exc
        except requests.RequestException as exc:
            raise CanvasError(self._safe(f"Could not reach Canvas: {exc}")) from exc

        if response.status_code in (401, 403):
            raise CanvasAuthError(self._auth_message(response.status_code))
        if response.status_code >= 400:
            raise CanvasHttpError(
                self._http_message(response),
                status_code=response.status_code,
            )

        if response.status_code == 204 or not response.content:
            return [], parse_next_link(response.headers.get("Link"))

        try:
            payload = response.json()
        except ValueError as exc:
            raise CanvasError("Canvas returned a non-JSON response.") from exc

        if isinstance(payload, dict) and payload.get("errors") and response.status_code >= 400:
            raise CanvasHttpError(self._http_message(response), status_code=response.status_code)

        return payload, parse_next_link(response.headers.get("Link"))

    def _url(self, path: str) -> str:
        return urljoin(self._settings.canvas_base_url + "/", path.lstrip("/"))

    def _auth_message(self, status_code: int) -> str:
        if status_code == 401:
            return (
                "Canvas rejected the access token (HTTP 401). "
                "Confirm CANVAS_ACCESS_TOKEN in your local .env is a current "
                "token from Canvas Account → Settings → New Access Token."
            )
        return (
            "Canvas denied access (HTTP 403). The token may lack permission "
            "for this resource, or the institution may restrict the API."
        )

    def _http_message(self, response: requests.Response) -> str:
        hint = ""
        try:
            body = response.json()
            if isinstance(body, dict) and body.get("errors"):
                hint = " Canvas reported an error payload (details omitted)."
        except ValueError:
            hint = ""
        return self._safe(f"Canvas HTTP {response.status_code} for {response.url}.{hint}")

    def _safe(self, message: str) -> str:
        return redact(message, self._settings.canvas_access_token)
