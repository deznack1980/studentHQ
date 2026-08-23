from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from studenthq.config import ConfigError, Settings, load_settings
from studenthq.security import redact


class RedactTests(unittest.TestCase):
    def test_redacts_raw_token_and_bearer(self) -> None:
        token = "abc123xyz"
        text = f"Authorization: Bearer {token} token={token}"
        out = redact(text, token)
        self.assertNotIn(token, out)
        self.assertIn("[REDACTED]", out)


class SettingsTests(unittest.TestCase):
    def test_repr_hides_token(self) -> None:
        settings = Settings(
            canvas_base_url="https://learn.maricopa.edu",
            canvas_access_token="super-secret",
        )
        self.assertNotIn("super-secret", repr(settings))
        self.assertIn("[REDACTED]", repr(settings))

    def test_missing_token_raises(self) -> None:
        env = {"CANVAS_BASE_URL": "https://learn.maricopa.edu"}
        with patch.dict(os.environ, env, clear=True):
            with self.assertRaises(ConfigError):
                load_settings(env_file=Path(os.devnull))

    def test_env_file_does_not_override_existing_env(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            env_path = Path(tmp) / ".env"
            env_path.write_text(
                "CANVAS_BASE_URL=https://from-file.example\nCANVAS_ACCESS_TOKEN=from-file\n",
                encoding="utf-8",
            )
            env = {
                "CANVAS_BASE_URL": "https://learn.maricopa.edu",
                "CANVAS_ACCESS_TOKEN": "from-process",
            }
            with patch.dict(os.environ, env, clear=True):
                settings = load_settings(env_file=env_path)
            self.assertEqual(settings.canvas_base_url, "https://learn.maricopa.edu")
            self.assertEqual(settings.canvas_access_token, "from-process")


if __name__ == "__main__":
    unittest.main()
