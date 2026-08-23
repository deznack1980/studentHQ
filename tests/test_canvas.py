from __future__ import annotations

import unittest
from unittest.mock import MagicMock

from studenthq.canvas_client import CanvasClient, parse_next_link
from studenthq.config import Settings
from studenthq.exceptions import CanvasAuthError, CanvasHttpError, CanvasTimeoutError
from studenthq.models import parse_courses, parse_user


def _settings() -> Settings:
    return Settings(
        canvas_base_url="https://learn.maricopa.edu",
        canvas_access_token="secret-test-token-do-not-leak",
        timeout_seconds=5.0,
        per_page=2,
    )


class ParseUserTests(unittest.TestCase):
    def test_uses_name(self) -> None:
        user = parse_user({"id": 9, "name": "Alex Student", "login_id": "alex"})
        self.assertEqual(user.name, "Alex Student")
        self.assertEqual(user.id, 9)

    def test_missing_payload(self) -> None:
        user = parse_user(None)
        self.assertEqual(user.name, "Unknown user")
        self.assertIsNone(user.id)

    def test_falls_back_to_login_id(self) -> None:
        user = parse_user({"login_id": "jdoe"})
        self.assertEqual(user.name, "jdoe")


class ParseCourseTests(unittest.TestCase):
    def test_empty_list(self) -> None:
        self.assertEqual(parse_courses([]), [])

    def test_empty_response(self) -> None:
        self.assertEqual(parse_courses(None), [])

    def test_skips_malformed_items(self) -> None:
        courses = parse_courses([{"id": 1, "name": "CHEM 101"}, "nope", {}, {"id": 2}])
        self.assertEqual([c.name for c in courses], ["CHEM 101", "Untitled course (2)"])

    def test_wrapped_errors_object(self) -> None:
        self.assertEqual(parse_courses({"errors": [{"message": "no"}]}), [])


class LinkHeaderTests(unittest.TestCase):
    def test_next_link(self) -> None:
        header = (
            '<https://learn.maricopa.edu/api/v1/courses?page=2&per_page=100>; rel="current", '
            '<https://learn.maricopa.edu/api/v1/courses?page=3&per_page=100>; rel="next", '
            '<https://learn.maricopa.edu/api/v1/courses?page=1&per_page=100>; rel="first"'
        )
        self.assertEqual(
            parse_next_link(header),
            "https://learn.maricopa.edu/api/v1/courses?page=3&per_page=100",
        )

    def test_no_next(self) -> None:
        self.assertIsNone(parse_next_link('<https://example.edu/api/v1/courses?page=1>; rel="current"'))
        self.assertIsNone(parse_next_link(None))


class ClientBehaviorTests(unittest.TestCase):
    def test_auth_failure_does_not_include_token(self) -> None:
        session = MagicMock()
        response = MagicMock()
        response.status_code = 401
        response.url = "https://learn.maricopa.edu/api/v1/users/self"
        session.get.return_value = response
        client = CanvasClient(_settings(), session=session)
        with self.assertRaises(CanvasAuthError) as ctx:
            client.get_self()
        self.assertNotIn("secret-test-token-do-not-leak", str(ctx.exception))
        self.assertIn("401", str(ctx.exception))

    def test_http_error_redacts_token(self) -> None:
        session = MagicMock()
        response = MagicMock()
        response.status_code = 500
        response.url = "https://learn.maricopa.edu/api/v1/users/self?access_token=secret-test-token-do-not-leak"
        response.json.return_value = {}
        session.get.return_value = response
        client = CanvasClient(_settings(), session=session)
        with self.assertRaises(CanvasHttpError) as ctx:
            client.get_self()
        self.assertNotIn("secret-test-token-do-not-leak", str(ctx.exception))
        self.assertIn("[REDACTED]", str(ctx.exception))

    def test_timeout(self) -> None:
        import requests as req

        session = MagicMock()
        session.get.side_effect = req.Timeout("timed out")
        client = CanvasClient(_settings(), session=session)
        with self.assertRaises(CanvasTimeoutError):
            client.get_self()

    def test_pagination_collects_all_pages(self) -> None:
        session = MagicMock()
        first = MagicMock()
        first.status_code = 200
        first.content = b"[{}]"
        first.headers = {
            "Link": '<https://learn.maricopa.edu/api/v1/courses?page=2>; rel="next"'
        }
        first.json.return_value = [{"id": 1, "name": "Course A"}]
        first.url = "https://learn.maricopa.edu/api/v1/courses"

        second = MagicMock()
        second.status_code = 200
        second.content = b"[{}]"
        second.headers = {}
        second.json.return_value = [{"id": 2, "name": "Course B"}]
        second.url = "https://learn.maricopa.edu/api/v1/courses?page=2"

        session.get.side_effect = [first, second]
        client = CanvasClient(_settings(), session=session)
        courses = client.list_courses()
        self.assertEqual([c.name for c in courses], ["Course A", "Course B"])
        self.assertEqual(session.get.call_count, 2)

    def test_empty_body(self) -> None:
        session = MagicMock()
        response = MagicMock()
        response.status_code = 200
        response.content = b""
        response.headers = {}
        session.get.return_value = response
        client = CanvasClient(_settings(), session=session)
        user = client.get_self()
        self.assertEqual(user.name, "Unknown user")


if __name__ == "__main__":
    unittest.main()
