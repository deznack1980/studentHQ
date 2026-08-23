"""Parse Canvas JSON payloads without assuming every field is present."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class CanvasUser:
    id: int | None
    name: str
    short_name: str | None
    login_id: str | None


@dataclass(frozen=True)
class CanvasCourse:
    id: int | None
    name: str
    course_code: str | None
    workflow_state: str | None


def _as_int(value: Any) -> int | None:
    if isinstance(value, bool) or value is None:
        return None
    if isinstance(value, int):
        return value
    if isinstance(value, str) and value.strip().isdigit():
        return int(value.strip())
    return None


def _as_str(value: Any) -> str | None:
    if value is None:
        return None
    text = str(value).strip()
    return text or None


def parse_user(payload: Any) -> CanvasUser:
    if not isinstance(payload, dict):
        return CanvasUser(id=None, name="Unknown user", short_name=None, login_id=None)

    name = (
        _as_str(payload.get("name"))
        or _as_str(payload.get("short_name"))
        or _as_str(payload.get("sortable_name"))
        or _as_str(payload.get("login_id"))
        or "Unknown user"
    )
    return CanvasUser(
        id=_as_int(payload.get("id")),
        name=name,
        short_name=_as_str(payload.get("short_name")),
        login_id=_as_str(payload.get("login_id")),
    )


def parse_course(payload: Any) -> CanvasCourse | None:
    if not isinstance(payload, dict):
        return None
    name = (
        _as_str(payload.get("name"))
        or _as_str(payload.get("course_code"))
        or None
    )
    course_id = _as_int(payload.get("id"))
    if name is None and course_id is None:
        return None
    if name is None:
        name = f"Untitled course ({course_id})"
    return CanvasCourse(
        id=course_id,
        name=name,
        course_code=_as_str(payload.get("course_code")),
        workflow_state=_as_str(payload.get("workflow_state")),
    )


def parse_courses(payload: Any) -> list[CanvasCourse]:
    if payload is None:
        return []
    if isinstance(payload, dict):
        # Canvas sometimes wraps lists; also surface API error objects.
        if "errors" in payload:
            return []
        inner = payload.get("courses")
        if isinstance(inner, list):
            payload = inner
        else:
            return []
    if not isinstance(payload, list):
        return []
    courses: list[CanvasCourse] = []
    for item in payload:
        course = parse_course(item)
        if course is not None:
            courses.append(course)
    return courses
