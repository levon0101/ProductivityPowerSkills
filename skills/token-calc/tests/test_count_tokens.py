"""Unit tests for count_tokens.py. Standard library only.

Run from the repo root:
    python -m unittest discover -s skills/token-calc/tests -v

All fixtures live in temp folders, never in this repo. Walk tests replace the
git call, so they pass inside or outside a git repo. Git tests are skipped
when git is missing and do not read the user's own git config.

The file finder and the estimate live in shared/pps_shared, so mocks patch
those modules. Tests that only call shared functions are in shared/tests.
"""

import ast
import contextlib
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "count_tokens.py"
SHARED = Path(__file__).resolve().parents[3] / "shared"
sys.path.insert(0, str(SCRIPT.parent))

import count_tokens as ct  # noqa: E402  (needs the path set above)
from pps_shared import files as pps_files  # noqa: E402  (count_tokens put shared/ on the path)
from pps_shared import tokens as pps_tokens  # noqa: E402

REAL_OPEN = open


def write_files(root, files):
    """Create files under root. Values are bytes, or text saved as UTF-8 exactly as given."""
    for rel, content in files.items():
        path = Path(root, rel)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(content if isinstance(content, bytes) else content.encode("utf-8"))


def run_main(*args):
    """Call main() and return (exit code, stdout, stderr)."""
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        code = ct.main([str(arg) for arg in args])
    return code, out.getvalue(), err.getvalue()


def run_json(*args):
    """Call main() with --json and return the parsed report."""
    code, out, err = run_main(*args, "--json")
    if code != 0:
        raise AssertionError(f"exit code {code}: {err}")
    return json.loads(out)


def table_rows(output, title):
    """Return the data rows of the text table under the given title line."""
    lines = output.splitlines()
    rows = []
    for line in lines[lines.index(title) + 2:]:  # skip the title and the column names
        if not line.strip():
            break
        rows.append(line)
    return rows


def child_env():
    """Environment for a child Python: it may write bytecode, and it prints UTF-8."""
    env = {key: value for key, value in os.environ.items()
           if key not in ("PYTHONDONTWRITEBYTECODE", "PYTHONPYCACHEPREFIX")}
    env["PYTHONIOENCODING"] = "utf-8"
    return env


class TempFolderTest(unittest.TestCase):
    """Gives each test an empty temp folder in self.root."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)


class WalkTest(TempFolderTest):
    """Like TempFolderTest, but git is never asked, so folders are walked."""

    def setUp(self):
        super().setUp()
        patcher = mock.patch.object(pps_files, "git_ls_files", return_value=None)
        self.git_mock = patcher.start()
        self.addCleanup(patcher.stop)


class EstimateTests(TempFolderTest):
    """The character rules and the token formula."""

    def tokens(self, content, *options):
        path = self.root / "sample.txt"
        path.write_bytes(content if isinstance(content, bytes) else content.encode("utf-8"))
        return run_json(path, *options)["estimated_tokens"]

    def test_hello_world_is_4_tokens(self):
        self.assertEqual(self.tokens("hello world\n"), 4)

    def test_indent_run_counts_as_one_character(self):
        path = self.root / "f.py"
        path.write_bytes(b"def f():\n        return 1\n")
        self.assertEqual(pps_tokens.measure_file(str(path))[:2], (19, 0))
        self.assertEqual(self.tokens("def f():\n        return 1\n"), 6)

    def test_crlf_and_lf_give_the_same_count(self):
        self.assertEqual(self.tokens("ab\r\ncd\r\n"), self.tokens("ab\ncd\n"))
        self.assertEqual(self.tokens("ab\r\ncd\r\n"), 2)

    def test_cjk_text_is_2_tokens(self):
        self.assertEqual(self.tokens("日本語"), 2)

    def test_one_character_is_1_token(self):
        self.assertEqual(self.tokens("a"), 1)

    def test_empty_file_is_a_text_file_with_0_tokens(self):
        path = self.root / "empty.txt"
        path.write_bytes(b"")
        report = run_json(path)
        self.assertEqual(report["files_counted"], 1)
        self.assertEqual(report["estimated_tokens"], 0)
        self.assertEqual(report["skipped"], {"binary": 0, "unreadable": 0, "excluded": 0})

    def test_chars_per_token_option(self):
        self.assertEqual(self.tokens("hello world\n", "--chars-per-token", "6"), 2)


class DetectionTests(WalkTest):
    """Text or binary, and which encoding."""

    def test_png_is_binary_without_being_read(self):
        write_files(self.root, {"image.png": "only text in here", "a.txt": "hello world\n"})
        opened = []

        def spy_open(file, *args, **kwargs):
            opened.append(os.path.basename(os.fspath(file)))
            return REAL_OPEN(file, *args, **kwargs)

        with mock.patch.object(pps_tokens, "open", spy_open, create=True):
            report = run_json(self.root)
        self.assertEqual(report["skipped"]["binary"], 1)
        self.assertEqual(report["files_counted"], 1)
        self.assertNotIn("image.png", opened)
        self.assertIn("a.txt", opened)

    def test_extension_check_ignores_case(self):
        write_files(self.root, {"PHOTO.JPG": "text", "a.txt": "x"})
        self.assertEqual(run_json(self.root)["skipped"]["binary"], 1)

    def test_nul_byte_means_binary(self):
        write_files(self.root, {"data.xyz": b"abc\x00def", "a.txt": "x"})
        report = run_json(self.root)
        self.assertEqual(report["skipped"]["binary"], 1)
        self.assertEqual(report["files_counted"], 1)

    def test_utf16_with_bom_counts_characters_not_bytes(self):
        path = self.root / "wide.txt"
        path.write_bytes("hello world\n".encode("utf-16"))
        report = run_json(path)
        self.assertEqual(report["files_counted"], 1)
        self.assertEqual(report["estimated_tokens"], 4)

    def test_many_control_bytes_mean_binary(self):
        data = bytes([1, 2, 3, 4, 5, 6, 7, 8, 0x0B, 0x0E, 0x0F, 0x10, 0x11, 0x80, 0x81]) * 50
        self.assertNotIn(b"\0", data)
        self.assertLess(pps_tokens.printable_share(data), 0.95)
        self.assertIsNone(pps_tokens.sniff_encoding(data))
        write_files(self.root, {"blob.dat": data, "a.txt": "x"})
        self.assertEqual(run_json(self.root)["skipped"]["binary"], 1)


class WalkTests(WalkTest):
    """Finding files without git."""

    def make_project(self):
        write_files(self.root, {
            "a.py": "print('a')\n",
            "b.md": "# B\n",
            "image.png": b"\x89PNG\r\n\x1a\n",
            "node_modules/x.js": "x = 1\n",
            ".git/config": "[core]\n",
        })

    def test_walk_skips_junk_folders_and_binary_files(self):
        self.make_project()
        report = run_json(self.root)
        self.assertEqual(report["targets"][0]["listing"], "walk")
        self.assertEqual(report["files_counted"], 2)
        self.assertEqual(report["skipped"]["binary"], 1)
        self.assertEqual(report["skipped_folders"], {".git": 1, "node_modules": 1})
        code, out, _ = run_main(self.root)
        self.assertEqual(code, 0)
        self.assertIn("folder walk", out)
        self.assertRegex(out, r"Folders not scanned: .*node_modules \(1\)")
        self.assertRegex(out, r"Folders not scanned: .*\.git \(1\)")

    def test_all_counts_junk_folders_but_not_git(self):
        self.make_project()
        report = run_json(self.root, "--all")
        paths = {row["path"] for row in report["top_files"]}
        self.assertEqual(report["targets"][0]["listing"], "all")
        self.assertEqual(paths, {"a.py", "b.md", "node_modules/x.js"})
        self.assertEqual(report["skipped_folders"], {".git": 1})
        self.git_mock.assert_not_called()

    def test_target_named_build_is_scanned(self):
        write_files(self.root, {"build/a.txt": "hello\n", "build/node_modules/x.js": "x\n"})
        report = run_json(self.root / "build")
        self.assertEqual(report["files_counted"], 1)
        self.assertEqual(report["top_files"][0]["path"], "a.txt")
        self.assertEqual(report["skipped_folders"], {"node_modules": 1})

    def test_folder_symlink_is_not_followed(self):
        write_files(self.root, {"real/a.txt": "hello\n", "other/b.txt": "x\n"})
        try:
            os.symlink(self.root / "other", self.root / "real" / "link",
                       target_is_directory=True)
        except (OSError, NotImplementedError):
            self.skipTest("cannot create symlinks here")
        report = run_json(self.root / "real")
        self.assertEqual([row["path"] for row in report["top_files"]], ["a.txt"])

    @unittest.skipUnless(os.name == "nt", "junctions exist only on Windows")
    def test_windows_junction_is_not_followed(self):
        import _winapi  # Windows only; CreateJunction is what CPython's own tests use
        if not hasattr(_winapi, "CreateJunction"):
            self.skipTest("this Python cannot create junctions")
        write_files(self.root, {"real/a.txt": "hello\n", "other/b.txt": "x\n"})
        _winapi.CreateJunction(str(self.root / "other"), str(self.root / "real" / "link"))
        report = run_json(self.root / "real")
        self.assertEqual([row["path"] for row in report["top_files"]], ["a.txt"])

    def test_unreadable_folder_counts_as_unreadable(self):
        write_files(self.root, {"ok.txt": "hello\n", "private/key.txt": "secret\n"})
        real_scandir = os.scandir

        def fake_scandir(path):
            if os.path.basename(os.fspath(path)) == "private":
                raise PermissionError(13, "Permission denied", os.fspath(path))
            return real_scandir(path)

        with mock.patch.object(pps_files.os, "scandir", fake_scandir):
            report = run_json(self.root)
        self.assertEqual(report["files_counted"], 1)
        self.assertEqual(report["skipped"]["unreadable"], 1)


@unittest.skipUnless(shutil.which("git"), "git is not installed")
class GitTests(TempFolderTest):
    """Finding files with git, in a temp repo that ignores the user's git config."""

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

    def test_gitignore_is_respected(self):
        write_files(self.repo, {
            ".gitignore": "*.log\nsecret/\n",
            "tracked.py": "x = 1\n",
            "untracked.md": "# notes\n",
            "debug.log": "noise\n",
            "secret/key.txt": "hidden\n",
        })
        self.git("add", "tracked.py")
        report = run_json(self.repo, "--top", "50")
        self.assertEqual(report["targets"][0]["listing"], "git")
        paths = {row["path"] for row in report["top_files"]}
        self.assertEqual(paths, {".gitignore", "tracked.py", "untracked.md"})

    def test_file_in_index_but_deleted_from_disk(self):
        write_files(self.repo, {"keep.txt": "hello\n", "gone.txt": "bye\n"})
        self.git("add", "keep.txt", "gone.txt")
        (self.repo / "gone.txt").unlink()
        code, out, err = run_main(self.repo, "--json")
        self.assertEqual(code, 0, err)
        report = json.loads(out)
        self.assertEqual(report["targets"][0]["listing"], "git")
        self.assertEqual(report["files_counted"], 1)
        self.assertEqual(report["skipped"], {"binary": 0, "unreadable": 0, "excluded": 0})

    def test_ignored_folder_falls_back_to_the_walk(self):
        write_files(self.repo, {".gitignore": "build/\n", "build/out.txt": "built\n"})
        report = run_json(self.repo / "build")
        self.assertEqual(report["targets"][0]["listing"], "walk")
        self.assertEqual(report["files_counted"], 1)

    def test_symlinked_file_counts_once(self):
        write_files(self.repo, {"AGENTS.md": "# Rules\n"})
        try:
            os.symlink(self.repo / "AGENTS.md", self.repo / "CLAUDE.md")
        except (OSError, NotImplementedError):
            self.skipTest("cannot create symlinks here")
        report = run_json(self.repo)
        self.assertEqual(report["targets"][0]["listing"], "git")
        self.assertEqual(report["files_counted"], 1)

    def test_nested_repo_is_reported_not_counted(self):
        write_files(self.repo, {"outer.txt": "hello\n", "nested/inner.txt": "inside\n"})
        self.git("init", "-q", "nested")
        report = run_json(self.repo)
        self.assertEqual(report["targets"][0]["listing"], "git")
        self.assertEqual(report["skipped_folders"], {"nested": 1})
        self.assertEqual([row["path"] for row in report["top_files"]], ["outer.txt"])
        code, out, _ = run_main(self.repo)
        self.assertEqual(code, 0)
        self.assertIn("Folders not scanned: nested (1)", out)

    def test_empty_submodule_is_reported_not_counted(self):
        write_files(self.repo, {"outer.txt": "hello\n"})
        (self.repo / "libs" / "sub").mkdir(parents=True)
        # A submodule entry (mode 160000) whose folder is empty, as before "git submodule update".
        self.git("update-index", "--add", "--cacheinfo", "160000," + "1" * 40 + ",libs/sub")
        report = run_json(self.repo)
        self.assertEqual(report["targets"][0]["listing"], "git")
        self.assertEqual(report["skipped_folders"], {"libs/sub": 1})
        self.assertEqual(report["files_counted"], 1)

    def test_folder_symlink_is_not_reported(self):
        write_files(self.repo, {"realdir/r.txt": "x\n"})
        try:
            os.symlink(self.repo / "realdir", self.repo / "linkdir", target_is_directory=True)
        except (OSError, NotImplementedError):
            self.skipTest("cannot create symlinks here")
        report = run_json(self.repo)
        self.assertEqual(report["skipped_folders"], {})
        self.assertEqual([row["path"] for row in report["top_files"]], ["realdir/r.txt"])

    def test_git_paths_are_relative_to_a_subfolder_target(self):
        write_files(self.repo, {"sub/c.txt": "hello\n", "sub/deeper/d.txt": "x\n"})
        report = run_json(self.repo / "sub")
        self.assertEqual(report["targets"][0]["listing"], "git")
        self.assertEqual({row["path"] for row in report["top_files"]}, {"c.txt", "deeper/d.txt"})


class GitFallbackTests(TempFolderTest):
    """When git cannot help, the walk is used. These run with or without git."""

    def test_missing_git_falls_back_to_the_walk(self):
        write_files(self.root, {"a.txt": "hello\n", ".git/HEAD": "ref: refs/heads/main\n"})
        with mock.patch.object(pps_files.subprocess, "run",
                               side_effect=FileNotFoundError("git")):
            report = run_json(self.root)
        self.assertEqual(report["targets"][0]["listing"], "walk")
        self.assertEqual(report["files_counted"], 1)
        self.assertEqual(report["skipped_folders"], {".git": 1})


class ExcludeTests(WalkTest):
    """--exclude matching."""

    def setUp(self):
        super().setUp()
        write_files(self.root, {
            "a.py": "x = 1\n",
            "b.md": "# B\n",
            "docs/guide.txt": "guide\n",
            "sub/docs/deep.txt": "deep\n",
            "src/legacy/old.py": "old\n",
            "src/new.py": "new\n",
            "other/src/legacy/keep.py": "keep\n",
        })

    def counted(self, *options):
        report = run_json(self.root, "--top", "50", *options)
        return {row["path"] for row in report["top_files"]}, report["skipped"]["excluded"]

    def test_extension_pattern(self):
        paths, excluded = self.counted("--exclude", "*.md")
        self.assertNotIn("b.md", paths)
        self.assertEqual(excluded, 1)
        self.assertEqual(len(paths), 6)

    def test_folder_name_anywhere(self):
        paths, excluded = self.counted("--exclude", "docs")
        self.assertEqual(excluded, 2)
        self.assertFalse(any("docs/" in path for path in paths))

    def test_leading_path_only(self):
        paths, excluded = self.counted("--exclude", "src/legacy")
        self.assertEqual(excluded, 1)
        self.assertNotIn("src/legacy/old.py", paths)
        self.assertIn("other/src/legacy/keep.py", paths)
        self.assertIn("src/new.py", paths)

    def test_repeated_option_and_trailing_slash(self):
        paths, excluded = self.counted("--exclude", "docs/", "--exclude", "*.md")
        self.assertEqual(excluded, 3)

    def test_file_target_matches_its_name(self):
        report = run_json(self.root / "b.md", "--exclude", "*.md")
        self.assertEqual(report["files_counted"], 0)
        self.assertEqual(report["skipped"]["excluded"], 1)


class TargetTests(WalkTest):
    """Several targets and single files."""

    def symlink(self, link, target, is_dir=False):
        try:
            os.symlink(target, link, target_is_directory=is_dir)
        except (OSError, NotImplementedError):
            self.skipTest("cannot create symlinks here")

    def test_folder_and_file_inside_it_count_the_file_once(self):
        write_files(self.root, {"a.py": "x = 1\n", "b.md": "# B\n"})
        report = run_json(self.root, self.root / "a.py")
        self.assertEqual(report["files_counted"], 2)
        self.assertEqual(len(report["targets"]), 2)

    def test_file_symlink_next_to_its_target_counts_once(self):
        write_files(self.root, {"AGENTS.md": "# Rules\n", "other.txt": "x\n"})
        self.symlink(self.root / "CLAUDE.md", self.root / "AGENTS.md")
        report = run_json(self.root)
        self.assertEqual(report["files_counted"], 2)

    def test_folder_and_a_link_to_it_count_each_file_once(self):
        write_files(self.root, {"real/a.txt": "hello\n", "real/b.txt": "world\n"})
        self.symlink(self.root / "alias", self.root / "real", is_dir=True)
        report = run_json(self.root / "real", self.root / "alias")
        self.assertEqual(report["files_counted"], 2)

    def test_single_file_in_text_mode(self):
        path = self.root / "one.txt"
        path.write_bytes(b"hello world\n")
        code, out, _ = run_main(path)
        self.assertEqual(code, 0)
        lines = out.splitlines()
        self.assertEqual(lines[0], "Estimated tokens: 4")
        self.assertIn(f"Scanned: {path.as_posix()} (single file)", out)
        self.assertIn("Files counted: 1 (12 B)", out)
        self.assertNotIn("Top files by tokens:", out)
        self.assertNotIn("By extension:", out)

    def test_single_file_in_json_mode(self):
        path = self.root / "one.txt"
        path.write_bytes(b"hello world\n")
        report = run_json(path)
        self.assertEqual(report["targets"][0]["kind"], "file")
        self.assertEqual(report["targets"][0]["listing"], "file")
        self.assertEqual(report["estimated_tokens"], 4)
        self.assertEqual(report["total_bytes"], 12)

    def test_file_target_ignores_the_junk_list(self):
        write_files(self.root, {"node_modules/x.js": "x = 1\n"})
        report = run_json(self.root / "node_modules" / "x.js")
        self.assertEqual(report["files_counted"], 1)


class OutputTests(WalkTest):
    """The text report and the JSON output."""

    def make_project(self):
        write_files(self.root, {
            "a.py": "value = 1\n" * 30,
            "b.md": "# Title\n",
            "sub/c.txt": "hello world\n",
            "logo.png": b"\x89PNG",
        })

    def test_text_report_sections_in_order(self):
        self.make_project()
        code, out, _ = run_main(self.root)
        self.assertEqual(code, 0)
        lines = out.splitlines()
        self.assertRegex(lines[0], r"^Estimated tokens: \d[\d,]*$")
        prefixes = ["Scanned: ", "Files counted: ", "Skipped: ", "Top files by tokens:",
                    "By extension:", "Note: "]
        positions = [next(i for i, line in enumerate(lines) if line.startswith(prefix))
                     for prefix in prefixes]
        self.assertEqual(positions, sorted(positions))
        self.assertRegex(out, r"Files counted: 3 \(\d+ B\)")
        self.assertIn("Skipped: 1 binary, 0 unreadable, 0 excluded", out)
        self.assertTrue(lines[-1].startswith("Note: offline estimate"))
        self.assertIn("3.0", lines[-1])

    def test_thousands_separators(self):
        write_files(self.root, {"big.txt": "a" * 37035, "small.txt": "b"})
        code, out, _ = run_main(self.root)
        self.assertTrue(out.startswith("Estimated tokens: 12,346\n"))

    def test_top_1_shows_one_file_and_one_extension_plus_other(self):
        self.make_project()  # 3 extensions: .py, .txt, .md
        code, out, _ = run_main(self.root, "--top", "1")
        self.assertEqual(len(table_rows(out, "Top files by tokens:")), 1)
        extension_lines = table_rows(out, "By extension:")
        self.assertEqual([line.split()[0] for line in extension_lines], [".py", "(other)"])
        report = run_json(self.root, "--top", "1")
        self.assertEqual([row["path"] for row in report["top_files"]], ["a.py"])
        self.assertEqual([row["extension"] for row in report["by_extension"]],
                         [".py", "(other)"])

    def test_top_0_hides_the_tables(self):
        self.make_project()
        code, out, _ = run_main(self.root, "--top", "0")
        self.assertEqual(code, 0)
        self.assertNotIn("Top files by tokens:", out)
        self.assertNotIn("By extension:", out)
        report = run_json(self.root, "--top", "0")
        self.assertEqual(report["top_files"], [])
        self.assertEqual(report["by_extension"], [])

    def test_other_row_keeps_the_totals(self):
        write_files(self.root, {"a.py": "x" * 30, "b.md": "y" * 20, "c.txt": "z" * 10,
                                "d.json": "{}" * 3})
        report = run_json(self.root, "--top", "2")
        rows = report["by_extension"]
        self.assertEqual([row["extension"] for row in rows], [".py", ".md", "(other)"])
        self.assertEqual(rows[-1]["files"], 2)  # .txt and .json
        self.assertEqual(sum(row["tokens"] for row in rows), report["estimated_tokens"])
        self.assertEqual(sum(row["files"] for row in rows), report["files_counted"])

    def test_no_other_row_when_every_extension_fits(self):
        write_files(self.root, {"a.py": "x" * 30, "b.md": "y" * 20, "c.txt": "z" * 10})
        report = run_json(self.root, "--top", "3")
        self.assertEqual([row["extension"] for row in report["by_extension"]],
                         [".py", ".md", ".txt"])
        code, out, _ = run_main(self.root, "--top", "3")
        self.assertEqual(len(table_rows(out, "By extension:")), 3)
        self.assertNotIn("(other)", out)

    def test_no_extension_row(self):
        write_files(self.root, {"Makefile": "all:\n", "a.py": "x\n"})
        report = run_json(self.root)
        self.assertIn("(none)", {row["extension"] for row in report["by_extension"]})

    def test_paths_are_relative_with_forward_slashes(self):
        self.make_project()
        report = run_json(self.root)
        self.assertEqual({row["path"] for row in report["top_files"]},
                         {"a.py", "b.md", "sub/c.txt"})
        code, out, _ = run_main(self.root)
        self.assertIn("sub/c.txt", out)
        self.assertNotIn("sub\\c.txt", out)

    def test_ties_are_sorted_by_path(self):
        write_files(self.root, {"b.txt": "same", "a.txt": "same", "c.txt": "same"})
        report = run_json(self.root)
        self.assertEqual([row["path"] for row in report["top_files"]],
                         ["a.txt", "b.txt", "c.txt"])

    def test_json_has_all_keys_and_is_ascii(self):
        write_files(self.root, {"файл.txt": "привет мир\n", "a.py": "x = 1\n"})
        code, out, err = run_main(self.root, "--json")
        self.assertEqual(code, 0, err)
        self.assertTrue(out.isascii())
        report = json.loads(out)
        for key in ["estimated_tokens", "files_counted", "total_bytes", "chars_per_token",
                    "non_ascii_chars_per_token", "targets", "skipped", "skipped_folders",
                    "top_files", "by_extension", "note"]:
            self.assertIn(key, report)
        self.assertEqual(set(report["targets"][0]), {"path", "kind", "listing"})
        self.assertEqual(set(report["skipped"]), {"binary", "unreadable", "excluded"})
        self.assertEqual(set(report["top_files"][0]), {"path", "tokens", "bytes", "share_percent"})
        self.assertEqual(set(report["by_extension"][0]),
                         {"extension", "files", "tokens", "share_percent"})
        self.assertIn("файл.txt", {row["path"] for row in report["top_files"]})
        self.assertEqual(report["chars_per_token"], 3.0)
        self.assertEqual(report["non_ascii_chars_per_token"], 1.5)

    def test_empty_folder(self):
        code, out, err = run_main(self.root)
        self.assertEqual(code, 0, err)
        self.assertTrue(out.startswith("Estimated tokens: 0\n"))
        self.assertIn("Files counted: 0 (0 B)", out)
        report = run_json(self.root)
        self.assertEqual(report["estimated_tokens"], 0)
        self.assertEqual(report["top_files"], [])

    def test_non_ascii_name_in_a_piped_subprocess(self):
        write_files(self.root, {"файл.txt": "привет мир\n", "b.txt": "hello\n"})
        env = {key: value for key, value in os.environ.items()
               if key not in ("PYTHONIOENCODING", "PYTHONUTF8")}
        # --all always walks the folder, so git plays no part here.
        result = subprocess.run(
            [sys.executable, str(SCRIPT), str(self.root), "--all"],
            stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            env=env, timeout=120)
        self.assertEqual(result.returncode, 0, result.stderr.decode("utf-8", "replace"))
        self.assertIn("файл.txt", result.stdout.decode("utf-8"))

    def test_help_lists_every_option_and_the_method(self):
        code, out, _ = run_main("--help")
        self.assertEqual(code, 0)
        for text in ["--chars-per-token", "--top", "--exclude", "--all", "--json", "1.5"]:
            self.assertIn(text, out)


class ErrorTests(WalkTest):
    """Exit codes and bad input."""

    def test_missing_path_exits_1(self):
        missing = self.root / "does-not-exist"
        code, out, err = run_main(missing)
        self.assertEqual(code, 1)
        self.assertIn("path not found", err)
        self.assertIn("does-not-exist", err)
        self.assertEqual(out, "")

    def test_bad_usage_exits_2(self):
        for args in (["--top", "-1"], ["--chars-per-token", "0"], ["--chars-per-token", "-2"],
                     ["--chars-per-token", "nan"], ["--top", "x"], ["--no-such-option"]):
            with self.subTest(args=args):
                code, _, err = run_main(*args)
                self.assertEqual(code, 2)
                self.assertIn("usage:", err)

    def test_unreadable_file_is_counted_as_unreadable(self):
        write_files(self.root, {"ok.txt": "hello world\n", "locked.txt": "secret\n"})

        def fake_open(file, *args, **kwargs):
            if os.path.basename(os.fspath(file)) == "locked.txt":
                raise PermissionError(13, "Permission denied", os.fspath(file))
            return REAL_OPEN(file, *args, **kwargs)

        with mock.patch.object(pps_tokens, "open", fake_open, create=True):
            code, out, err = run_main(self.root, "--json")
        self.assertEqual(code, 0, err)
        report = json.loads(out)
        self.assertEqual(report["skipped"]["unreadable"], 1)
        self.assertEqual(report["files_counted"], 1)
        self.assertEqual(report["estimated_tokens"], 4)


class BootstrapTests(TempFolderTest):
    """The block that finds <plugin root>/shared, run as a real script in a temp tree."""

    def copy_script(self, plugin):
        """Copy count_tokens.py to plugin/skills/token-calc/scripts and return the copy."""
        scripts = plugin / "skills" / "token-calc" / "scripts"
        scripts.mkdir(parents=True)
        copy = scripts / SCRIPT.name
        shutil.copyfile(SCRIPT, copy)
        return copy

    def run_python(self, *args):
        """Run a child Python and return (exit code, stdout, stderr) as text."""
        result = subprocess.run(
            [sys.executable, *[str(arg) for arg in args]], stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=child_env(), timeout=120)
        return (result.returncode, result.stdout.decode("utf-8", "replace"),
                result.stderr.decode("utf-8", "replace"))

    def assert_one_error_line(self, code, out, err):
        self.assertEqual(code, 1, err)
        self.assertEqual(out, "")
        self.assertNotIn("Traceback", err)
        lines = err.splitlines()
        self.assertEqual(len(lines), 1, err)
        self.assertTrue(lines[0].startswith("error: shared code not found: "), err)
        self.assertIn("whole plugin folder", lines[0])
        return lines[0]

    def test_missing_shared_folder_gives_one_error_line(self):
        plugin = self.root / "plugin"
        copy = self.copy_script(plugin)  # no shared folder next to skills/
        line = self.assert_one_error_line(*self.run_python(copy, self.root))
        self.assertIn(str(plugin.resolve() / "shared" / "pps_shared"), line)

    def test_too_short_path_gives_one_error_line(self):
        # Run the script's code as if it were saved at the top of the drive, where
        # there are not three folders above its folder.
        runner = ("import sys\n"
                  "source = open(sys.argv[1], encoding='utf-8').read()\n"
                  "fake = '/count_tokens.py'\n"
                  "names = {'__name__': '__main__', '__file__': fake}\n"
                  "exec(compile(source, fake, 'exec'), names)\n")
        line = self.assert_one_error_line(*self.run_python("-c", runner, SCRIPT, self.root))
        self.assertIn("pps_shared", line)

    def test_running_the_script_writes_no_pycache(self):
        plugin = self.root / "plugin"
        copy = self.copy_script(plugin)
        shutil.copytree(SHARED, plugin / "shared",
                        ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
        write_files(self.root / "data", {"a.txt": "hello world\n"})
        self.assertEqual(list(self.root.rglob("__pycache__")), [])
        # --all always walks the folder, so git plays no part here.
        code, out, err = self.run_python(copy, self.root / "data", "--all")
        self.assertEqual(code, 0, err)
        self.assertTrue(out.startswith("Estimated tokens: 4"), out)
        self.assertEqual(list(self.root.rglob("__pycache__")), [])


class CodeTests(unittest.TestCase):
    """Rules for the script itself. shared/tests checks the shared modules."""

    @classmethod
    def setUpClass(cls):
        cls.source = SCRIPT.read_text(encoding="utf-8")

    def test_parses_as_python_3_9(self):
        ast.parse(self.source, feature_version=(3, 9))

    def test_imports_only_the_standard_library(self):
        if not hasattr(sys, "stdlib_module_names"):
            self.skipTest("needs Python 3.10 or newer to list standard modules")
        imported = set()
        for node in ast.walk(ast.parse(self.source)):
            if isinstance(node, ast.Import):
                imported.update(alias.name.split(".")[0] for alias in node.names)
            elif isinstance(node, ast.ImportFrom) and node.module:
                imported.add(node.module.split(".")[0])
        self.assertIn("pps_shared", imported)
        self.assertEqual(imported - set(sys.stdlib_module_names) - {"pps_shared"}, set())

    def test_usage_docstring_and_constants(self):
        self.assertIn("Usage:", ct.__doc__)
        self.assertEqual(ct.CHARS_PER_TOKEN, 3.0)
        self.assertEqual(ct.NON_ASCII_CHARS_PER_TOKEN, 1.5)

    def test_token_ratios_come_from_the_shared_code(self):
        # The ratios and their "Last reviewed" date live in pps_shared/tokens.py only.
        assigned = {node.id for node in ast.walk(ast.parse(self.source))
                    if isinstance(node, ast.Name) and isinstance(node.ctx, ast.Store)}
        self.assertNotIn("CHARS_PER_TOKEN", assigned)
        self.assertNotIn("NON_ASCII_CHARS_PER_TOKEN", assigned)
        self.assertNotIn("Last reviewed", self.source)
        self.assertIs(ct.CHARS_PER_TOKEN, pps_tokens.CHARS_PER_TOKEN)
        self.assertIs(ct.NON_ASCII_CHARS_PER_TOKEN, pps_tokens.NON_ASCII_CHARS_PER_TOKEN)

    def test_no_em_dashes(self):
        self.assertNotIn(chr(0x2014), self.source)  # the em dash character


if __name__ == "__main__":
    unittest.main()
