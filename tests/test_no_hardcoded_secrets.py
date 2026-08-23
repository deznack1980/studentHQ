"""Regression tests for the credential-exposure incident documented in
docs/credential_remediation.md: two Odds-API-style keys were hardcoded into
tracked files (API_KEY.txt, task_scheduler_setup.txt) and reached git history.

These tests catch a literal secret being re-introduced into any tracked file,
and confirm the one credential this codebase actually needs (ODDS_API_KEY)
is only ever read from the environment, never from a file or a default.
"""
import inspect
import subprocess
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent

# Matches `key/secret/token/password/bearer = "<16+ char literal>"` in any language's
# assignment syntax (Python, PowerShell, JSON-ish, shell). This is the same shape used
# to find the two real incidents during the credential audit.
CREDENTIAL_LITERAL_PATTERN = (
    r"(api[_-]?key|apikey|secret|token|password|bearer)\s*[:=]\s*"
    r"['\"][A-Za-z0-9_\-]{16,}['\"]"
)

# Lines that are safe even though they mention a credential-ish word: env-var reads,
# error-message strings, placeholders, and this test file's own pattern definition.
ALLOWLIST_SUBSTRINGS = (
    "os.environ",
    "os.getenv",
    "<your-odds-api-key>",
    "YOUR_GMAIL",
    "YOUR_APP_PASSWORD",
    "does not read API_KEY.txt",
)


def _tracked_text_files() -> list[Path]:
    result = subprocess.run(
        ["git", "ls-files"], cwd=REPO_ROOT, capture_output=True, text=True, check=True,
    )
    return [REPO_ROOT / line for line in result.stdout.splitlines() if line.strip()]


class NoHardcodedSecretsTests(unittest.TestCase):
    def test_no_tracked_file_contains_a_credential_literal(self):
        import re

        pattern = re.compile(CREDENTIAL_LITERAL_PATTERN, re.IGNORECASE)
        offenders: list[str] = []
        for path in _tracked_text_files():
            if path == Path(__file__).resolve():
                continue  # this file legitimately contains the pattern as a string
            if not path.exists() or path.is_dir():
                continue
            try:
                text = path.read_text(encoding="utf-8", errors="ignore")
            except (UnicodeDecodeError, OSError):
                continue
            for lineno, line in enumerate(text.splitlines(), start=1):
                if any(safe in line for safe in ALLOWLIST_SUBSTRINGS):
                    continue
                if pattern.search(line):
                    offenders.append(f"{path.relative_to(REPO_ROOT)}:{lineno}")
        self.assertEqual(
            offenders, [],
            f"Found credential-shaped literals in tracked files: {offenders}. "
            "Secrets must come from environment variables only.",
        )

    def test_task_scheduler_setup_has_no_32_char_hex_key(self):
        """The exact regression: a real ODDS_API_KEY value was pasted into this file."""
        import re

        path = REPO_ROOT / "task_scheduler_setup.txt"
        text = path.read_text(encoding="utf-8")
        matches = re.findall(r"\b[0-9a-f]{32}\b", text)
        self.assertEqual(matches, [], "task_scheduler_setup.txt must not contain a literal API key")

    def test_load_odds_api_key_reads_only_from_environment(self):
        import config

        source = inspect.getsource(config._load_odds_api_key)
        self.assertIn("os.environ", source)
        self.assertNotIn("yaml.safe_load", source)
        self.assertNotIn("open(", source)

    def test_missing_odds_api_key_env_var_raises_rather_than_falling_back(self):
        import os
        from unittest.mock import patch

        import config

        env_without_key = {k: v for k, v in os.environ.items() if k != "ODDS_API_KEY"}
        with patch.dict(os.environ, env_without_key, clear=True):
            with self.assertRaises(ValueError):
                config._load_odds_api_key()


if __name__ == "__main__":
    unittest.main()
