"""Rules for the shared code itself: every module in shared/pps_shared.

Run from the repo root:
    python -m unittest discover -s shared/tests -v

Standard library only.
"""

import ast
import sys
import unittest
from pathlib import Path

PACKAGE = Path(__file__).resolve().parents[1] / "pps_shared"
sys.path.insert(0, str(PACKAGE.parent))

from pps_shared import tokens  # noqa: E402  (needs the path set above)

RATIO_NAMES = {"CHARS_PER_TOKEN", "NON_ASCII_CHARS_PER_TOKEN"}


class SharedCodeTests(unittest.TestCase):
    """Python 3.9, standard library only, no em dashes, ratios in one place."""

    @classmethod
    def setUpClass(cls):
        cls.sources = {path.name: path.read_text(encoding="utf-8")
                       for path in sorted(PACKAGE.glob("*.py"))}

    def test_package_has_its_modules(self):
        self.assertLessEqual({"__init__.py", "console.py", "files.py", "tokens.py", "tree.py"},
                             set(self.sources))

    def test_parses_as_python_3_9(self):
        for name, source in self.sources.items():
            with self.subTest(module=name):
                ast.parse(source, feature_version=(3, 9))

    def test_imports_only_the_standard_library(self):
        # Relative imports stay inside pps_shared. Anything else must be standard
        # library, so the shared code cannot import from skills/.
        if not hasattr(sys, "stdlib_module_names"):
            self.skipTest("needs Python 3.10 or newer to list standard modules")
        for name, source in self.sources.items():
            imported = set()
            for node in ast.walk(ast.parse(source)):
                if isinstance(node, ast.Import):
                    imported.update(alias.name.split(".")[0] for alias in node.names)
                elif isinstance(node, ast.ImportFrom) and node.level == 0:
                    imported.add(node.module.split(".")[0])
            with self.subTest(module=name):
                self.assertEqual(imported - set(sys.stdlib_module_names), set())

    def test_every_module_has_a_docstring(self):
        for name, source in self.sources.items():
            with self.subTest(module=name):
                self.assertTrue(ast.get_docstring(ast.parse(source)))

    def test_token_ratios_and_review_date(self):
        self.assertIn("Last reviewed: 2026-11-26", self.sources["tokens.py"])
        self.assertEqual(tokens.CHARS_PER_TOKEN, 3.0)
        self.assertEqual(tokens.NON_ASCII_CHARS_PER_TOKEN, 1.5)

    def test_token_ratios_are_set_in_tokens_py_only(self):
        for name, source in self.sources.items():
            assigned = {node.id for node in ast.walk(ast.parse(source))
                        if isinstance(node, ast.Name) and isinstance(node.ctx, ast.Store)}
            with self.subTest(module=name):
                expected = RATIO_NAMES if name == "tokens.py" else set()
                self.assertEqual(assigned & RATIO_NAMES, expected)

    def test_no_em_dashes(self):
        for name, source in self.sources.items():
            with self.subTest(module=name):
                self.assertNotIn(chr(0x2014), source)  # the em dash character


if __name__ == "__main__":
    unittest.main()
