"""Unit tests for shared/pps_shared/files.py: finding files.

Run from the repo root:
    python -m unittest discover -s shared/tests -v

Standard library only. All fixtures live in temp folders, never in this repo.
Walk tests replace the git call, so they pass inside or outside a git repo.
Git tests are skipped when git is missing and do not read the user's own git
config.
"""

import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from pps_shared import files  # noqa: E402  (needs the path set above)


def write_files(root, contents):
    """Create files under root. Values are bytes, or text saved as UTF-8 exactly as given."""
    for rel, content in contents.items():
        path = Path(root, rel)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(content if isinstance(content, bytes) else content.encode("utf-8"))


def rel_paths(listing):
    """The sorted relative paths of a listing."""
    return sorted(entry.rel for entry in listing.entries)


class TempFolderTest(unittest.TestCase):
    """Gives each test an empty temp folder in self.root."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)


class GitLsFilesTests(TempFolderTest):
    """When git cannot help, git_ls_files gives None. These run with or without git."""

    def test_git_failure_or_timeout_gives_none(self):
        failed = subprocess.CompletedProcess([], 128, stdout=b"", stderr=b"")
        with mock.patch.object(files.subprocess, "run", return_value=failed):
            self.assertIsNone(files.git_ls_files(self.root))
        timeout = subprocess.TimeoutExpired("git", files.GIT_TIMEOUT_SECONDS)
        with mock.patch.object(files.subprocess, "run", side_effect=timeout):
            self.assertIsNone(files.git_ls_files(self.root))

    def test_git_output_is_deduplicated(self):
        done = subprocess.CompletedProcess([], 0, stdout=b"a.txt\0b.txt\0a.txt\0", stderr=b"")
        with mock.patch.object(files.subprocess, "run", return_value=done):
            self.assertEqual(files.git_ls_files(self.root), ["a.txt", "b.txt"])


class ListFolderTests(TempFolderTest):
    """list_folder: git first, then the walk; scan_all walks every folder."""

    def setUp(self):
        super().setUp()
        write_files(self.root, {
            "a.py": "x = 1\n",
            "sub/b.md": "# B\n",
            "node_modules/x.js": "x\n",
            ".git/config": "[core]\n",
            ".svn/entries": "12\n",
        })

    def test_walk_skips_junk_folders_when_git_gives_nothing(self):
        for answer in (None, []):
            with self.subTest(git_answer=answer):
                with mock.patch.object(files, "git_ls_files", return_value=answer):
                    listing = files.list_folder(self.root, scan_all=False)
                self.assertEqual(listing.method, "walk")
                self.assertEqual(rel_paths(listing), ["a.py", "sub/b.md"])
                self.assertEqual(dict(listing.skipped_folders),
                                 {".git": 1, ".svn": 1, "node_modules": 1})

    def test_scan_all_skips_only_version_control_folders(self):
        with mock.patch.object(files, "git_ls_files") as git:
            listing = files.list_folder(self.root, scan_all=True)
        git.assert_not_called()
        self.assertEqual(listing.method, "all")
        self.assertEqual(rel_paths(listing), ["a.py", "node_modules/x.js", "sub/b.md"])
        self.assertEqual(dict(listing.skipped_folders), {".git": 1, ".svn": 1})

    def test_git_answer_is_used_when_there_is_one(self):
        with mock.patch.object(files, "git_ls_files", return_value=["sub/b.md", "gone.txt"]):
            listing = files.list_folder(self.root, scan_all=False)
        self.assertEqual(listing.method, "git")
        self.assertEqual(listing.entries,
                         [files.Entry(str(self.root / "sub/b.md"), "sub/b.md", False)])


@unittest.skipUnless(shutil.which("git"), "git is not installed")
class GitTests(TempFolderTest):
    """list_folder with git, in a temp repo that ignores the user's git config."""

    def setUp(self):
        super().setUp()
        empty_config = self.root / "empty.gitconfig"
        empty_config.write_bytes(b"")
        env = mock.patch.dict(os.environ, {
            "GIT_CONFIG_GLOBAL": str(empty_config),
            "GIT_CONFIG_NOSYSTEM": "1",
        })
        env.start()
        self.addCleanup(env.stop)
        self.repo = self.root / "repo"
        self.repo.mkdir()
        self.git("init", "-q")

    def git(self, *args):
        subprocess.run(["git", "-C", str(self.repo), *args], check=True,
                       stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                       stderr=subprocess.DEVNULL)

    def test_gitignore_is_respected_and_nested_repos_are_reported(self):
        write_files(self.repo, {
            ".gitignore": "*.log\n",
            "tracked.py": "x = 1\n",
            "untracked.md": "# notes\n",
            "debug.log": "noise\n",
            "nested/inner.txt": "inside\n",
        })
        self.git("add", "tracked.py")
        self.git("init", "-q", "nested")
        listing = files.list_folder(self.repo, scan_all=False)
        self.assertEqual(listing.method, "git")
        self.assertEqual(rel_paths(listing), [".gitignore", "tracked.py", "untracked.md"])
        self.assertEqual(dict(listing.skipped_folders), {"nested": 1})


class PathProblemTests(TempFolderTest):
    """path_problem: the message for a PATH that is not an existing folder."""

    def test_folder_has_no_problem(self):
        self.assertEqual(files.path_problem(str(self.root)), "")

    def test_missing_empty_and_file_paths(self):
        missing = str(self.root / "does-not-exist")
        self.assertEqual(files.path_problem(missing), f"path not found: {missing}")
        self.assertEqual(files.path_problem(""), "path not found: (empty)")
        path = self.root / "a.txt"
        path.write_bytes(b"hello\n")
        self.assertEqual(files.path_problem(str(path)), f"not a folder: {path}")


class NameTests(unittest.TestCase):
    """is_excluded and extension_of."""

    def test_is_excluded_matches_the_path_leading_folders_and_names(self):
        self.assertTrue(files.is_excluded("b.md", ["*.md"]))
        self.assertTrue(files.is_excluded("sub/docs/deep.txt", ["docs"]))
        self.assertTrue(files.is_excluded("src/legacy/old.py", ["src/legacy"]))
        self.assertFalse(files.is_excluded("other/src/legacy/keep.py", ["src/legacy"]))
        self.assertFalse(files.is_excluded("a.py", ["*.md", "docs"]))

    def test_extension_of(self):
        self.assertEqual(files.extension_of("PHOTO.JPG"), ".jpg")
        self.assertEqual(files.extension_of("archive.tar.gz"), ".gz")
        self.assertEqual(files.extension_of(".bashrc"), "")
        self.assertEqual(files.extension_of("Makefile"), "")
        self.assertEqual(files.extension_of("name."), "")


if __name__ == "__main__":
    unittest.main()
