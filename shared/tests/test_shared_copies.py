"""Unit tests for shared/sync_copies.py: the copies of pps_shared in the skills.

Run from the repo root:
    python -m unittest discover -s shared/tests -v

Standard library only. RealRepoTests check this repo: every copy must equal
shared/pps_shared. The other tests build a small fake repo in a temp folder.
"""

import ast
import contextlib
import io
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SHARED = Path(__file__).resolve().parents[1]
REPO = SHARED.parent
SCRIPT = SHARED / "sync_copies.py"
sys.path.insert(0, str(SHARED))

import sync_copies  # noqa: E402  (needs the path set above)

OUT_OF_DATE = "The copies are out of date. Run: python shared/sync_copies.py"
SOURCE_FILES = {
    "__init__.py": '"""Shared code."""\n',
    "files.py": "def list_folder():\n    return []\n",
    "sub/deep.py": "DEPTH = 2\n",
}
SKILL_FILES = {
    "skills/uses-import/scripts/a.py": "import pps_shared.files as files\n",
    "skills/uses-from/scripts/b.py": "import os\nfrom pps_shared.files import list_folder\n",
    # A file that does not parse is searched line by line.
    "skills/old-syntax/scripts/c.py": "from pps_shared import files\nprint 'old'\n",
    # No import: only a comment, a string, and a script below scripts/.
    "skills/no-import/scripts/d.py": "# pps_shared\nTEXT = 'from pps_shared import files'\n",
    "skills/no-import/scripts/tools/e.py": "import pps_shared\n",
    "skills/no-scripts/SKILL.md": "No scripts folder.\n",
}
USERS = ["old-syntax", "uses-from", "uses-import"]
EVERY_DIFFERENCE = [   # what make_every_difference() breaks
    "changed file: skills/uses-from/scripts/pps_shared/files.py",
    "extra file: skills/uses-from/scripts/pps_shared/old/notes.txt",
    "missing file: skills/uses-from/scripts/pps_shared/sub/deep.py",
    "missing copy folder: skills/uses-import/scripts/pps_shared",
]
EVERY_FIX = [
    "deleted: skills/uses-from/scripts/pps_shared/old/notes.txt",
    "updated: skills/uses-from/scripts/pps_shared/files.py",
    "added: skills/uses-from/scripts/pps_shared/sub/deep.py",
    "added: skills/uses-import/scripts/pps_shared/__init__.py",
    "added: skills/uses-import/scripts/pps_shared/files.py",
    "added: skills/uses-import/scripts/pps_shared/sub/deep.py",
]


def write_files(root, files):
    """Create files under root. Values are text, saved as UTF-8."""
    for rel, text in files.items():
        path = Path(root, rel)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(text.encode("utf-8"))


def snapshot(root):
    """Every file and folder under root, with the bytes of each file."""
    return {path.relative_to(root).as_posix(): path.read_bytes() if path.is_file() else None
            for path in root.rglob("*")}


class RealRepoTests(unittest.TestCase):
    """The copies in this repo."""

    def test_copies_equal_the_source(self):
        differences = sync_copies.find_differences(REPO)
        self.assertEqual(differences, [], "\n".join([OUT_OF_DATE] + differences))

    def test_skills_that_carry_a_copy(self):
        self.assertEqual(sync_copies.skills_using_shared(REPO),
                         ["cs-tree", "dir-tree", "token-calc"])


class FakeRepoTests(unittest.TestCase):
    """A fake repo in a temp folder: shared/pps_shared and five skills, no copies yet."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        write_files(self.root / "shared" / "pps_shared", SOURCE_FILES)
        write_files(self.root, SKILL_FILES)

    def copy(self, skill):
        return self.root / "skills" / skill / "scripts" / "pps_shared"

    def make_every_difference(self):
        """Sync, then break the copies as listed in EVERY_DIFFERENCE."""
        sync_copies.sync(self.root)
        copy = self.copy("uses-from")
        (copy / "files.py").write_bytes(b"edited by hand\n")
        write_files(copy, {"old/notes.txt": "not in the source\n"})
        (copy / "sub" / "deep.py").unlink()
        shutil.rmtree(self.copy("uses-import"))

    def run_main(self, *args):
        """Call main() on the fake repo. Returns (exit code, stdout lines, stderr)."""
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = sync_copies.main(list(args), root=self.root)
        return code, out.getvalue().splitlines(), err.getvalue()

    def run_script(self, *args):
        """Run a copy of sync_copies.py saved in the fake repo's shared folder."""
        script = self.root / "shared" / SCRIPT.name
        shutil.copyfile(SCRIPT, script)
        env = dict(os.environ, PYTHONIOENCODING="utf-8")
        result = subprocess.run([sys.executable, str(script), *args], stdin=subprocess.DEVNULL,
                                stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=env,
                                timeout=120)
        return (result.returncode, result.stdout.decode("utf-8").splitlines(),
                result.stderr.decode("utf-8", "replace"))

    def test_each_difference_is_reported(self):
        self.assertEqual(sync_copies.find_differences(self.root),
                         [f"missing copy folder: skills/{skill}/scripts/pps_shared"
                          for skill in USERS])
        self.make_every_difference()
        self.assertEqual(sync_copies.find_differences(self.root), EVERY_DIFFERENCE)

    def test_sync_fixes_every_difference_and_a_second_sync_changes_nothing(self):
        self.make_every_difference()
        self.assertEqual(sync_copies.sync(self.root), EVERY_FIX)
        self.assertEqual(sync_copies.find_differences(self.root), [])
        self.assertEqual(sync_copies.sync(self.root), [])
        for skill in USERS:
            with self.subTest(skill=skill):
                self.assertEqual(snapshot(self.copy(skill)),
                                 snapshot(self.root / "shared" / "pps_shared"))
        self.assertFalse((self.copy("uses-from") / "old").exists())  # the emptied folder

    def test_skill_without_an_import_gets_no_copy(self):
        self.assertEqual(sync_copies.skills_using_shared(self.root), USERS)
        sync_copies.sync(self.root)
        self.assertFalse(self.copy("no-import").exists())
        self.assertFalse((self.root / "skills" / "no-import" / "scripts" / "tools"
                          / "pps_shared").exists())
        self.assertFalse((self.root / "skills" / "no-scripts" / "scripts").exists())

    def test_pycache_is_ignored_on_both_sides(self):
        write_files(self.root / "shared" / "pps_shared",
                    {"__pycache__/files.cpython-39.pyc": "bytecode", "stray.pyc": "bytecode"})
        sync_copies.sync(self.root)
        copy = self.copy("uses-from")
        self.assertEqual(list(copy.rglob("__pycache__")), [])
        self.assertEqual(list(copy.rglob("*.pyc")), [])
        write_files(copy, {"__pycache__/files.cpython-39.pyc": "bytecode"})
        self.assertEqual(sync_copies.find_differences(self.root), [])
        self.assertEqual(sync_copies.sync(self.root), [])
        self.assertTrue((copy / "__pycache__" / "files.cpython-39.pyc").is_file())

    def test_check_mode_writes_nothing(self):
        self.make_every_difference()
        before = snapshot(self.root)
        code, out, err = self.run_main("--check")
        self.assertEqual((code, err), (1, ""))
        self.assertEqual(out, EVERY_DIFFERENCE + [OUT_OF_DATE])
        self.assertEqual(snapshot(self.root), before)

    def test_command_line_exit_codes(self):
        # The script finds the repo root from its own location: the fake repo.
        self.make_every_difference()
        self.assertEqual(self.run_script("--check"), (1, EVERY_DIFFERENCE + [OUT_OF_DATE], ""))
        self.assertEqual(self.run_script(), (0, EVERY_FIX, ""))
        up_to_date = "All copies of shared/pps_shared are up to date: " + ", ".join(USERS) + "."
        self.assertEqual(self.run_script("--check"), (0, [up_to_date], ""))
        self.assertEqual(self.run_script(), (0, [up_to_date], ""))

    def test_bad_usage_exits_2(self):
        with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit) as caught:
            sync_copies.main(["--no-such-option"], root=self.root)
        self.assertEqual(caught.exception.code, 2)

    def test_missing_source_gives_one_error_line(self):
        shutil.rmtree(self.root / "shared" / "pps_shared")
        code, out, err = self.run_main("--check")
        self.assertEqual((code, out), (1, []))
        self.assertTrue(err.startswith("error: source folder not found: "), err)
        self.assertEqual(len(err.splitlines()), 1, err)


class CodeTests(unittest.TestCase):
    """Rules for sync_copies.py, the same as for the modules in pps_shared."""

    @classmethod
    def setUpClass(cls):
        cls.source = SCRIPT.read_text(encoding="utf-8")
        cls.tree = ast.parse(cls.source)

    def test_parses_as_python_3_9(self):
        ast.parse(self.source, feature_version=(3, 9))

    def test_imports_only_the_standard_library(self):
        if not hasattr(sys, "stdlib_module_names"):
            self.skipTest("needs Python 3.10 or newer to list standard modules")
        imported = set()
        for node in ast.walk(self.tree):
            if isinstance(node, ast.Import):
                imported.update(alias.name.split(".")[0] for alias in node.names)
            elif isinstance(node, ast.ImportFrom) and node.level == 0:
                imported.add(node.module.split(".")[0])
        self.assertEqual(imported - set(sys.stdlib_module_names), set())

    def test_docstring_with_usage(self):
        self.assertIn("Usage:", ast.get_docstring(self.tree) or "")

    def test_no_em_dashes(self):
        self.assertNotIn(chr(0x2014), self.source)  # the em dash character


if __name__ == "__main__":
    unittest.main()
