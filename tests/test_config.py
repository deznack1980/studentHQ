import unittest

from config import _clean_api_key


class ConfigTests(unittest.TestCase):
    def test_clean_api_key_removes_wrapping_quotes_and_whitespace(self):
        self.assertEqual(_clean_api_key('  "abc123"  '), "abc123")
        self.assertEqual(_clean_api_key("  'abc123'  "), "abc123")

    def test_clean_api_key_handles_missing_value(self):
        self.assertEqual(_clean_api_key(None), "")


if __name__ == "__main__":
    unittest.main()
