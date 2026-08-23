"""Terminal command: verify Canvas authentication and list active courses."""

from __future__ import annotations

import argparse
import sys

from studenthq.canvas_client import CanvasClient
from studenthq.config import ConfigError, load_settings
from studenthq.exceptions import CanvasAuthError, CanvasError, CanvasTimeoutError
from studenthq.security import redact


def format_report(*, authenticated: bool, user_name: str, course_names: list[str]) -> str:
    lines = [
        "StudentHQ Canvas Connection",
        "---------------------------",
        f"Canvas authentication: {'SUCCESS' if authenticated else 'FAILED'}",
    ]
    if authenticated:
        lines.append(f"User: {user_name}")
        lines.append(f"Courses found: {len(course_names)}")
        if course_names:
            for index, name in enumerate(course_names, start=1):
                lines.append(f"{index}. {name}")
        else:
            lines.append("No active courses were returned by Canvas.")
    return "\n".join(lines)


def run_connection_check() -> int:
    try:
        settings = load_settings()
    except ConfigError as exc:
        print("StudentHQ Canvas Connection")
        print("---------------------------")
        print("Canvas authentication: FAILED")
        print(str(exc))
        return 1

    try:
        with CanvasClient(settings) as client:
            user = client.get_self()
            courses = client.list_courses(enrollment_state="active")
    except CanvasAuthError as exc:
        print("StudentHQ Canvas Connection")
        print("---------------------------")
        print("Canvas authentication: FAILED")
        print(redact(str(exc), settings.canvas_access_token))
        return 1
    except CanvasTimeoutError as exc:
        print("StudentHQ Canvas Connection")
        print("---------------------------")
        print("Canvas authentication: FAILED")
        print(redact(str(exc), settings.canvas_access_token))
        return 1
    except CanvasError as exc:
        print("StudentHQ Canvas Connection")
        print("---------------------------")
        print("Canvas authentication: FAILED")
        print(redact(str(exc), settings.canvas_access_token))
        return 1

    print(format_report(authenticated=True, user_name=user.name, course_names=[c.name for c in courses]))
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m studenthq",
        description="StudentHQ Phase 1 — test Canvas API connectivity (read-only).",
    )
    parser.add_argument(
        "command",
        nargs="?",
        default="connect",
        choices=["connect"],
        help="connect: GET /api/v1/users/self and list active courses",
    )
    args = parser.parse_args(argv)
    if args.command == "connect":
        return run_connection_check()
    return 2


if __name__ == "__main__":
    sys.exit(main())
