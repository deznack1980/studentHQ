"""Regression test for the accidental-write incident documented in
docs/TRAINING_READINESS_10Y.md / memory (923 unintended rows written to the
canonical prediction ledger on 2026-08-23 when `mlb_pick_engine` was
`import`-ed to check it loads cleanly).

mlb_pick_engine.py used to run its entire pick-generation pipeline (feature
load, prediction, ledger write) as unguarded top-level module code, so a bare
`import mlb_pick_engine` executed it. The fix wraps that logic in `main()`
behind `if __name__ == "__main__":`. This test proves a bare import no longer
writes to the ledger, using an isolated temp db (never the real
sports_intelligence.db) so the test itself can never repeat the incident.
"""
import os
import subprocess
import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT))

from SportsModel.migrations import apply_migrations  # noqa: E402


class MlbPickEngineImportSafetyTests(unittest.TestCase):
    def test_compiles_cleanly(self):
        result = subprocess.run(
            [sys.executable, "-m", "py_compile", str(REPO_ROOT / "mlb_pick_engine.py")],
            capture_output=True, text=True,
        )
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_bare_import_does_not_write_to_the_prediction_ledger(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            db_path = tmp_path / "sports_intelligence.db"
            apply_migrations(str(db_path))

            def row_count() -> int:
                conn = sqlite3.connect(db_path)
                try:
                    return conn.execute("SELECT COUNT(*) FROM predictions").fetchone()[0]
                finally:
                    conn.close()

            before = row_count()
            self.assertEqual(before, 0)

            env = os.environ.copy()
            env["PYTHONPATH"] = str(REPO_ROOT)
            result = subprocess.run(
                [sys.executable, "-c", "import mlb_pick_engine"],
                cwd=str(tmp_path), env=env, capture_output=True, text=True,
            )

            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            after = row_count()
            self.assertEqual(
                after, before,
                "Importing mlb_pick_engine must never write to the prediction "
                "ledger -- see the 2026-08-23 accidental-write incident.",
            )

    def test_module_has_no_unguarded_top_level_side_effects(self):
        import ast

        source = (REPO_ROOT / "mlb_pick_engine.py").read_text(encoding="utf-8")
        tree = ast.parse(source)

        allowed_top_level = (ast.Import, ast.ImportFrom, ast.FunctionDef, ast.Assign, ast.If)
        offending = [
            node for node in tree.body
            if not isinstance(node, allowed_top_level)
        ]
        self.assertEqual(
            offending, [],
            "Only imports, constant assignments, def main(), and the "
            "__main__ guard may live at module top level -- anything else "
            "(e.g. a bare pd.read_csv/for-loop/record_prediction call) would "
            "run on a plain `import`. See the 2026-08-23 accidental-write incident.",
        )

        # The only top-level `if` must be the __name__ guard, and its body
        # must be exactly `main()` -- not the pipeline logic itself.
        top_level_ifs = [node for node in tree.body if isinstance(node, ast.If)]
        self.assertEqual(len(top_level_ifs), 1)
        guard = top_level_ifs[0]
        self.assertEqual(len(guard.body), 1)
        call = guard.body[0]
        self.assertIsInstance(call, ast.Expr)
        self.assertIsInstance(call.value, ast.Call)
        self.assertEqual(call.value.func.id, "main")


if __name__ == "__main__":
    unittest.main()
