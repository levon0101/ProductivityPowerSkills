"""Unit tests for dir_tree.py. Standard library only.

Run from the repo root:
    python -m unittest discover -s skills/dir-tree/tests -v

All fixtures live in temp folders, never in this repo. Walk tests replace the
git call, so they pass inside or outside a git repo. Git tests are skipped
when git is missing and do not read the user's own git config. Tests of the
line budget build the tree in memory, so they need no files at all. The last
tests check SKILL.md with plain string handling (no YAML library).

The tree layout, print_report and the number types live in pps_shared
(scripts/pps_shared, a copy of shared/pps_shared). dir_tree imports them, so
these tests reach them as dir_tree.<name>; tests that patch that code, such
as the closed-pipe tests, are in shared/tests.
"""

import ast
import contextlib
import io
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unicodedata
import unittest
from collections import Counter
from pathlib import Path, PurePosixPath, PureWindowsPath
from unittest import mock

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "dir_tree.py"
SKILL_FILE = Path(__file__).resolve().parents[1] / "SKILL.md"
TOKEN_CALC_SCRIPT = (Path(__file__).resolve().parents[2]
                     / "token-calc" / "scripts" / "count_tokens.py")
sys.path.insert(0, str(SCRIPT.parent))

import dir_tree as dt  # noqa: E402  (needs the path set above)
from pps_shared import files as pps_files  # noqa: E402  (the copy in scripts/pps_shared)
from pps_shared import tokens as pps_tokens  # noqa: E402

REAL_OPEN = open
FOLDED_HINT = "To see inside a folded folder, run dir-tree on that folder."
SMALL_MAP_END = " To see it all, run again with --max-lines 0."
BIG_MAP_END = " Too big for one run: run dir-tree on the folder you need."
BOX_DRAWING = re.compile("[\u2500-\u257f]")
FOLDER_LINE = re.compile(r"^ *\S.*/ \(\d[\d,]* files?, ~\d")

# The example from the task: 7 text files, one binary file, one junk folder.
DEMO_FILES = {
    "docs/guide.md": "x" * 600,          # 200 tokens: 3 ASCII characters per token
    "src/main.py": "x" * 900,            # 300
    "src/utils/helpers.py": "x" * 600,   # 200
    "tests/test_main.py": "x" * 300,     # 100
    "tests/test_utils.py": "x" * 150,    # 50
    "package.json": "x" * 120,           # 40
    "README.md": "x" * 300,              # 100
    "assets/logo.png": b"\x89PNG\r\n\x1a\n",
    "node_modules/x/index.js": "x = 1\n",  # 2
}
DEMO_TREE = [   # the default output: file counts, no token numbers
    "demo/ (7 files)",
    "  docs/guide.md [docs]",
    "  src/ (2 files)",
    "    utils/helpers.py",
    "    main.py [entry]",
    "  tests/ (2 files) [tests]",
    "    test_main.py",
    "    test_utils.py",
    "  package.json [config]",
    "  README.md [docs]",
]
DEMO_TREE_ALL = [
    "demo/ (9 files)",
    "  assets/logo.png [binary]",
    "  docs/guide.md [docs]",
    "  node_modules/x/index.js [entry]",
    *DEMO_TREE[2:],
]
DEMO_TREE_TOKENS = [   # with --tokens
    "demo/ (7 files, ~990 tokens)",
    "  docs/guide.md ~200 [docs]",
    "  src/ (2 files, ~500)",
    "    utils/helpers.py ~200",
    "    main.py ~300 [entry]",
    "  tests/ (2 files, ~150) [tests]",
    "    test_main.py ~100",
    "    test_utils.py ~50",
    "  package.json ~40 [config]",
    "  README.md ~100 [docs]",
]
DEMO_TREE_ALL_TOKENS = [
    "demo/ (9 files, ~992 tokens)",
    "  assets/logo.png [binary]",
    "  docs/guide.md ~200 [docs]",
    "  node_modules/x/index.js ~2 [entry]",
    *DEMO_TREE_TOKENS[2:],
]
LISTING_NOTE = "~ = estimated tokens (offline, about 3.0 characters per token)."

# The token parts of a line, in the order the project manager's sed script
# removes them. Each rule is used at most once per line, as in sed without "g".
TOKEN_PARTS = (
    (re.compile(r" ~ = estimated tokens \(offline, about [\d.]+ characters per token\)\.$"), ""),
    (re.compile(r", ~[\d.]+[kM]? tokens\)"), ")"),
    (re.compile(r" \(~[\d.]+[kM]?\)$"), ""),
    (re.compile(r", ~[\d.]+[kM]?(, folded)?\)"), r"\1)"),
    (re.compile(r" ~[\d.]+[kM]?( \[|$)"), r"\1"),
)

# Merging: a folder chain, folders with one file, a folder with a file and a subfolder.
MERGE_TOKENS = {
    ".claude/agents/a.md": 1000,
    ".claude/agents/b.md": 800,
    "docs/BACKLOG.md": 1600,
    "a/b/c.txt": 10,
    "src/main.py": 5,
    "src/utils/h.py": 5,
}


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
        code = dt.main([str(arg) for arg in args])
    return code, out.getvalue(), err.getvalue()


def split_output(out):
    """Return (tree lines, note lines): the parts before and after the first blank line."""
    lines = out.splitlines()
    blank = lines.index("")
    return lines[:blank], lines[blank + 1:]


def expected_full_map(*args):
    """The full map line for these arguments, worked out from a real run with --max-lines 0.

    The run gets the same arguments plus --max-lines 0 (the last value wins).
    Lines are the lines of its output; tokens are counted on its output as
    token-calc counts a file (CharCounter plus estimate_tokens), then rounded.
    The ending depends on the size limit in the pps_shared.tree module that
    dir_tree uses, read now, so a test can patch it.
    """
    code, out, err = run_main(*args, "--max-lines", "0")
    if code != 0:
        raise AssertionError(err)
    counter = pps_tokens.CharCounter()
    counter.add(out)
    tokens = pps_tokens.estimate_tokens(counter.ascii_chars, counter.other_chars)
    end = SMALL_MAP_END if len(out) <= dt.shared_tree.FULL_MAP_MAX_CHARS else BIG_MAP_END
    return (f"Full map: {len(out.splitlines()):,} lines, "
            f"about {dt.shared_tree.round_two_digits(tokens):,} tokens.{end}")


def split_full_map(out):
    """Return (the output lines without a last full map line, that line or "")."""
    lines = out.splitlines()
    if lines and lines[-1].startswith("Full map: "):
        return lines[:-1], lines[-1]
    return lines, ""


def tree_of(name, files):
    """Build a tree in memory. Values are token counts, or None for a binary file."""
    root = dt.FolderNode(name)
    for rel, tokens in files.items():
        item = dt.FileNode(rel.rsplit("/", 1)[-1], tokens or 0, tokens is None)
        dt.add_file(root, rel, item)
    return root


def show(root, dirs_only=False, max_lines=dt.DEFAULT_MAX_LINES, level=None, tokens=False):
    """Plan and render an in-memory tree. tokens=True is --tokens. Returns (tree lines, plan)."""
    plan = dt.plan_root(root, dirs_only, max_lines)
    dt.open_folders(plan, dirs_only, max_lines, level)
    return dt.render_tree(dt.root_label(PurePosixPath(root.name)), root, plan, tokens), plan


def without_tokens(line):
    """The line with its token parts removed, as the project manager's sed script does."""
    for pattern, replacement in TOKEN_PARTS:
        line = pattern.sub(replacement, line, count=1)
    return line


def ones(prefix, count):
    """count files of 1 token each: {prefix + "f000.txt": 1, ...}."""
    return {f"{prefix}f{index:03d}.txt": 1 for index in range(count)}


def shared_totals(folder):
    """(text files, tokens) for a folder from list_folder plus check_file, as token-calc counts."""
    count = tokens = 0
    for entry in pps_files.list_folder(folder, False).entries:
        extension = pps_files.extension_of(entry.rel.rsplit("/", 1)[-1])
        status, size, _ = pps_tokens.check_file(entry.path, entry.rel, extension, (),
                                                pps_tokens.CHARS_PER_TOKEN)
        if status == "text":
            count += 1
            tokens += size
    return count, tokens


def child_env():
    """Environment for a child Python: it may write bytecode, and it prints UTF-8."""
    env = {key: value for key, value in os.environ.items()
           if key not in ("PYTHONDONTWRITEBYTECODE", "PYTHONPYCACHEPREFIX")}
    env["PYTHONIOENCODING"] = "utf-8"
    return env


def split_frontmatter(text):
    """Return (fields, body): "key: value" lines between the first two --- lines, and the rest."""
    lines = text.splitlines()
    ends = [index for index, line in enumerate(lines) if line.strip() == "---"]
    if len(ends) < 2 or ends[0] != 0:
        return {}, text
    fields = {}
    for line in lines[1:ends[1]]:
        key, colon, value = line.partition(":")
        if colon:
            fields[key.strip()] = value.strip()
    return fields, "\n".join(lines[ends[1] + 1:])


class CountingFile:
    """An open file that adds the bytes each read() returns to counts[key]."""

    def __init__(self, stream, counts, key):
        self.stream, self.counts, self.key = stream, counts, key

    def read(self, size=-1):
        data = self.stream.read(size)
        self.counts[self.key] += len(data)
        return data

    def seek(self, *args):
        return self.stream.seek(*args)

    def __enter__(self):
        return self

    def __exit__(self, *exc_info):
        self.stream.close()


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

    def demo(self):
        """Write the example project to self.root/demo and return its path."""
        demo = self.root / "demo"
        write_files(demo, DEMO_FILES)
        return demo

    def tree(self, *args):
        """Run main() and return (tree lines, note lines). Fails on a non-zero exit."""
        code, out, err = run_main(*args)
        self.assertEqual(code, 0, err)
        self.assertIsNone(BOX_DRAWING.search(out), out)
        return split_output(out)


class ShortNumberTests(unittest.TestCase):
    """Token numbers: "~" plus a short number."""

    def test_examples_from_the_task(self):
        examples = {
            0: "0", 7: "7", 999: "999", 1000: "1k", 1049: "1k", 1050: "1.1k", 1600: "1.6k",
            9949: "9.9k", 9950: "10k", 26400: "26k", 999499: "999k", 999500: "1M",
            1250000: "1.3M", 2000000: "2M", 9950000: "10M", 12345678: "12M",
        }
        for count, text in examples.items():
            with self.subTest(count=count):
                self.assertEqual(dt.short_number(count), text)

    def test_more_edges(self):
        examples = {1001: "1k", 9999: "10k", 10000: "10k", 10499: "10k", 10500: "11k",
                    99950: "100k", 1049999: "1M", 1050000: "1.1M", 9949999: "9.9M",
                    10500000: "11M"}
        for count, text in examples.items():
            with self.subTest(count=count):
                self.assertEqual(dt.short_number(count), text)


class DefaultOutputTests(WalkTest):
    """Without --tokens: file counts only, and no token numbers anywhere."""

    def test_demo_project(self):
        tree, notes = self.tree(self.demo())
        self.assertEqual(tree, DEMO_TREE)
        self.assertEqual(notes, [
            "Listing: folder walk.",
            "Not listed: 1 binary. Folders not scanned: node_modules (1).",
        ])

    def test_all_shows_binary_files(self):
        tree, notes = self.tree(self.demo(), "-a")
        self.assertEqual(tree, DEMO_TREE_ALL)
        self.assertEqual(notes, ["Listing: all files, no filters."])

    def test_dirs_only(self):
        tree, _ = self.tree(self.demo(), "-d")
        self.assertEqual(tree, [
            "demo/ (7 files)",
            "  docs/ (1 file) [docs]",
            "  src/ (2 files)",
            "    utils/ (1 file)",
            "  tests/ (2 files) [tests]",
        ])

    def test_one_file_and_empty_folder(self):
        write_files(self.root / "one", {"a.txt": "x" * 30})
        tree, _ = self.tree(self.root / "one")
        self.assertEqual(tree, ["one/ (1 file)", "  a.txt"])
        (self.root / "empty").mkdir()
        tree, notes = self.tree(self.root / "empty")
        self.assertEqual(tree, ["empty/ (0 files)"])
        self.assertEqual(notes, ["Listing: folder walk."])

    def test_folded_folder_and_more_lines(self):
        files = {**ones("big/", 41), **ones("", 300)}
        write_files(self.root / "proj", {rel: "abc" for rel in files})
        tree, notes = self.tree(self.root / "proj")
        self.assertEqual(tree[1], "  big/ (41 files, folded)")
        self.assertEqual(tree[-1], "  +103 more files")
        self.assertEqual(len(tree), dt.DEFAULT_MAX_LINES)
        self.assertEqual(notes[0], "Listing: folder walk.")

    def test_more_folders_and_more_files(self):
        files = {f"d{index:03d}/{name}": 1 for index in range(250) for name in ("x", "y")}
        files.update(ones("", 3))
        lines, _ = show(tree_of("root", files))
        self.assertEqual(lines[0], "root/ (503 files)")
        self.assertEqual(lines[197], "  d196/ (2 files, folded)")
        self.assertEqual(lines[-2], "  +53 more folders (106 files)")
        self.assertEqual(lines[-1], "  +3 more files")


class SameLinesTests(WalkTest):
    """With and without --tokens, the same lines in the same order; only token parts differ."""

    def test_only_the_token_parts_differ(self):
        demo = self.demo()
        write_files(demo, {rel: "abc" for rel in ones("big/", 41)})
        # options: whether the line budget hides something, so a full map line ends the notes
        cases = {(): True, ("-a",): True, ("-d",): False, ("-L", "1"): False,
                 ("--max-lines", "0"): False, ("--max-lines", "3"): True,
                 ("--max-lines", "6"): True}
        for options, hidden in cases.items():
            with self.subTest(options=options):
                code, plain, _ = run_main(demo, *options)
                tokens_code, with_tokens, _ = run_main(demo, *options, "--tokens")
                self.assertEqual((code, tokens_code), (0, 0))
                self.assertNotIn("~", plain)
                self.assertIn("~", with_tokens)
                # The full map line gives the size of each run's own full map,
                # so its numbers differ. Both runs have it in the same cases.
                plain_lines, plain_map = split_full_map(plain)
                token_lines, token_map = split_full_map(with_tokens)
                self.assertEqual((bool(plain_map), bool(token_map)), (hidden, hidden))
                self.assertEqual([without_tokens(line) for line in token_lines], plain_lines)

    def test_in_memory_trees(self):
        files = {f"d{index:03d}/{name}": 7 for index in range(250) for name in ("x", "y")}
        files.update({**ones("", 3), "z/logo.png": None, "z/a/b/c.txt": 1234})
        for max_lines in (0, 3, 200):
            with self.subTest(max_lines=max_lines):
                plain, _ = show(tree_of("root", files), max_lines=max_lines)
                with_tokens, _ = show(tree_of("root", files), max_lines=max_lines, tokens=True)
                self.assertEqual([without_tokens(line) for line in with_tokens], plain)


class ReadTests(WalkTest):
    """Without --tokens, no file is read past its first SNIFF_BYTES bytes."""

    def test_default_mode_reads_only_the_first_bytes(self):
        demo = self.demo()
        write_files(demo, {"src/big.py": "x = 1\n" * 20000})   # 120,000 bytes
        opened, read = [], Counter()

        def counting_open(file, *args, **kwargs):
            name = os.path.basename(os.fspath(file))
            opened.append(name)
            return CountingFile(REAL_OPEN(file, *args, **kwargs), read, name)

        def read_in_full(*args, **kwargs):
            raise AssertionError("a file was read in full")

        with mock.patch.object(pps_tokens, "open", counting_open, create=True):
            with mock.patch.object(dt, "check_file", read_in_full), \
                    mock.patch.object(pps_tokens, "measure_file", read_in_full):
                tree, _ = self.tree(demo)
            self.assertIn("    big.py", tree)
            # Each text file is opened once; logo.png has a binary extension, so it is not.
            self.assertEqual(sorted(opened), sorted([
                "README.md", "big.py", "guide.md", "helpers.py", "main.py", "package.json",
                "test_main.py", "test_utils.py"]))
            self.assertEqual(read["big.py"], pps_tokens.SNIFF_BYTES)
            self.assertLessEqual(max(read.values()), pps_tokens.SNIFF_BYTES)
            # With --tokens the same counter sees big.py read in full.
            read.clear()
            self.tree(demo, "--tokens")
        self.assertEqual(read["big.py"], pps_tokens.SNIFF_BYTES + 120000)


class LineFormatTests(WalkTest):
    """Each kind of line with --tokens, from real files."""

    def test_demo_project_with_tokens(self):
        tree, notes = self.tree(self.demo(), "--tokens")
        self.assertEqual(tree, DEMO_TREE_TOKENS)
        self.assertEqual(notes, [
            f"Listing: folder walk. {LISTING_NOTE}",
            "Not listed: 1 binary. Folders not scanned: node_modules (1).",
        ])

    def test_demo_project_with_all(self):
        tree, notes = self.tree(self.demo(), "-a", "--tokens")
        self.assertEqual(tree, DEMO_TREE_ALL_TOKENS)
        self.assertEqual(notes, [f"Listing: all files, no filters. {LISTING_NOTE}"])
        self.git_mock.assert_not_called()

    def test_one_file_is_singular(self):
        write_files(self.root / "one", {"a.txt": "x" * 30})
        tree, _ = self.tree(self.root / "one", "--tokens")
        self.assertEqual(tree, ["one/ (1 file, ~10 tokens)", "  a.txt ~10"])

    def test_empty_folder(self):
        (self.root / "empty").mkdir()
        tree, notes = self.tree(self.root / "empty", "--tokens")
        self.assertEqual(tree, ["empty/ (0 files, ~0 tokens)"])
        self.assertEqual(len(notes), 1)

    def test_folded_and_more_lines(self):
        files = {**ones("big/", 41), **ones("", 300)}
        write_files(self.root / "proj", {rel: "abc" for rel in files})
        tree, notes = self.tree(self.root / "proj", "--tokens")
        self.assertEqual(tree[1], "  big/ (41 files, ~41, folded)")
        self.assertEqual(tree[-1], "  +103 more files (~103)")
        self.assertEqual(len(tree), dt.DEFAULT_MAX_LINES)

    def test_drive_root_label_uses_the_path(self):
        self.assertEqual(dt.root_label(PureWindowsPath("C:/")), "C:/")
        self.assertEqual(dt.root_label(PureWindowsPath("C:\\Users\\proj")), "proj/")
        self.assertEqual(dt.root_label(PurePosixPath("/")), "/")
        self.assertEqual(dt.root_label(PurePosixPath("/home/me/proj")), "proj/")

    def test_control_characters_in_names_do_not_break_lines(self):
        root = tree_of("proj", {"bad\nname.txt": 1, "ok.txt": 1})
        lines, _ = show(root, tokens=True)
        self.assertEqual(lines, ["proj/ (2 files, ~2 tokens)", "  bad?name.txt ~1", "  ok.txt ~1"])


class OrderTests(WalkTest):
    """Folders first, then files; each sorted with casefold, ties by exact name."""

    def test_folders_first_and_casefold_order(self):
        write_files(self.root / "proj", {
            "Zeta.txt": "x", "alpha.txt": "x", "beta/x.txt": "x",
            "Gamma/y.txt": "x", "Gamma/z.txt": "x",
        })
        tree, _ = self.tree(self.root / "proj", "--tokens")
        self.assertEqual(tree, [
            "proj/ (5 files, ~5 tokens)",
            "  beta/x.txt ~1",
            "  Gamma/ (2 files, ~2)",
            "    y.txt ~1",
            "    z.txt ~1",
            "  alpha.txt ~1",
            "  Zeta.txt ~1",
        ])

    def test_ties_are_sorted_by_the_exact_name(self):
        # Names that differ only in case cannot share a folder on Windows, so in memory.
        root = tree_of("proj", {"a.txt": 1, "A.txt": 2, "b/x": 1, "B/y": 1})
        lines, _ = show(root, tokens=True)
        self.assertEqual(lines, [
            "proj/ (4 files, ~5 tokens)", "  B/y ~1", "  b/x ~1", "  A.txt ~2", "  a.txt ~1"])
        self.assertLess(dt.name_key("A"), dt.name_key("a"))


class MergeTests(unittest.TestCase):
    """Joining a folder with its only folder or its only file."""

    def test_chains_and_one_file_folders(self):
        lines, _ = show(tree_of("proj", MERGE_TOKENS), tokens=True)
        self.assertEqual(lines, [
            "proj/ (6 files, ~3.4k tokens)",
            "  .claude/agents/ (2 files, ~1.8k)",
            "    a.md ~1k",
            "    b.md ~800",
            "  a/b/c.txt ~10",
            "  docs/BACKLOG.md ~1.6k [docs]",
            "  src/ (2 files, ~10)",
            "    utils/h.py ~5",
            "    main.py ~5 [entry]",
        ])

    def test_folder_with_a_file_and_a_subfolder_is_not_merged(self):
        root = tree_of("proj", {"src/main.py": 1, "src/lib/a.py": 1, "x.txt": 1})
        lines, _ = show(root, tokens=True)
        self.assertIn("  src/ (2 files, ~2)", lines)
        self.assertIn("    lib/a.py ~1", lines)

    def test_root_is_never_merged(self):
        lines, _ = show(tree_of("solo", {"inner/x.txt": 4}), tokens=True)
        self.assertEqual(lines, ["solo/ (1 file, ~4 tokens)", "  inner/x.txt ~4"])
        lines, _ = show(tree_of("solo", {"inner/x.txt": 1, "inner/y.txt": 1}), tokens=True)
        self.assertEqual(lines, ["solo/ (2 files, ~2 tokens)", "  inner/ (2 files, ~2)",
                                 "    x.txt ~1", "    y.txt ~1"])

    def test_dirs_only_keeps_a_one_file_folder_as_a_folder_line(self):
        lines, _ = show(tree_of("proj", MERGE_TOKENS), dirs_only=True, tokens=True)
        self.assertEqual(lines, [
            "proj/ (6 files, ~3.4k tokens)",
            "  .claude/agents/ (2 files, ~1.8k)",
            "  a/b/ (1 file, ~10)",
            "  docs/ (1 file, ~1.6k) [docs]",
            "  src/ (2 files, ~10)",
            "    utils/ (1 file, ~5)",
        ])


class BudgetTests(unittest.TestCase):
    """Folding and the line budget, on trees built in memory."""

    def test_level_1_opens_before_level_2(self):
        # 5 lines are left after the root's 3 lines. Breadth-first opens A and B.
        # Depth-first would open A and A1 and fold B; last-in-first-out would open C first.
        root = tree_of("root", {"A/A1/f1": 1, "A/A1/f2": 1, "A/a.txt": 1,
                                "B/b1": 1, "B/b2": 1, "B/b3": 1, "C/c1": 1, "C/c2": 1})
        lines, _ = show(root, max_lines=9, tokens=True)
        self.assertEqual(lines, [
            "root/ (8 files, ~8 tokens)",
            "  A/ (3 files, ~3)",
            "    A1/ (2 files, ~2, folded)",
            "    a.txt ~1",
            "  B/ (3 files, ~3)",
            "    b1 ~1",
            "    b2 ~1",
            "    b3 ~1",
            "  C/ (2 files, ~2, folded)",
        ])

    def test_folder_that_does_not_fit_is_folded_and_a_later_one_opens(self):
        root = tree_of("root", {**ones("A/", 10), **ones("B/", 2)})
        lines, _ = show(root, max_lines=8, tokens=True)
        self.assertEqual(lines, [
            "root/ (12 files, ~12 tokens)",
            "  A/ (10 files, ~10, folded)",
            "  B/ (2 files, ~2)",
            "    f000.txt ~1",
            "    f001.txt ~1",
        ])

    def test_41_entries_fold_and_40_entries_open(self):
        root = tree_of("root", {**ones("big/", 41), **ones("ok/", 40)})
        lines, plan = show(root, tokens=True)
        self.assertEqual(lines[1], "  big/ (41 files, ~41, folded)")
        self.assertEqual(lines[2], "  ok/ (40 files, ~40)")
        self.assertEqual(len(lines), 43)
        self.assertTrue(plan.folded)

    def test_max_lines_0_opens_everything(self):
        files = {**ones("big/", 41), **ones("ok/", 40), **ones("", 300),
                 "deep/a/b/one.txt": 1, "deep/a/b/two.txt": 1, "deep/c.txt": 1}
        lines, plan = show(tree_of("root", files), max_lines=0)
        # root, 3 root folders, 300 root files, big, ok, deep (a/b/ and c.txt), a/b
        self.assertEqual(len(lines), 1 + 3 + 300 + 41 + 40 + 2 + 2)
        self.assertFalse(any("folded" in line or "more" in line for line in lines))
        self.assertFalse(plan.folded or plan.summed_up)

    def test_root_with_300_files_stays_within_the_budget(self):
        lines, plan = show(tree_of("root", ones("", 300)), tokens=True)
        self.assertEqual(len(lines), 200)
        self.assertEqual(lines[198], "  f197.txt ~1")
        self.assertEqual(lines[-1], "  +102 more files (~102)")
        self.assertTrue(plan.summed_up)

    def test_root_with_too_many_folders_sums_up_folders_and_files(self):
        files = {f"d{index:03d}/{name}": 1 for index in range(250) for name in ("x", "y")}
        files.update(ones("", 3))
        lines, plan = show(tree_of("root", files), tokens=True)
        self.assertEqual(len(lines), 200)
        self.assertEqual(lines[197], "  d196/ (2 files, ~2, folded)")
        self.assertEqual(lines[-2], "  +53 more folders (106 files, ~106)")
        self.assertEqual(lines[-1], "  +3 more files (~3)")
        self.assertTrue(all(line.endswith(", folded)") for line in lines[1:198]))

    def test_a_summary_never_stands_for_one_line(self):
        self.assertEqual(dt.split_root(300, 1, 199), (197, 1))
        self.assertEqual(dt.split_root(199, 1, 199), (197, 1))
        self.assertEqual(dt.split_root(198, 2, 199), (198, 0))
        self.assertEqual(dt.split_root(0, 300, 199), (0, 198))
        self.assertEqual(dt.split_root(198, 1, 199), (198, 1))

    def test_tiny_budgets_stay_within_the_budget(self):
        files = {**ones("A/", 2), **ones("B/", 2), **ones("C/", 2), **ones("", 3)}
        for max_lines in range(1, 8):
            with self.subTest(max_lines=max_lines):
                lines, _ = show(tree_of("root", files), max_lines=max_lines, tokens=True)
                self.assertLessEqual(len(lines), max_lines)
                self.assertEqual(lines[0], "root/ (9 files, ~9 tokens)")

    def test_other_budgets_stay_within_the_budget(self):
        root = tree_of("root", {**ones("A/", 10), **ones("B/", 2)})
        for max_lines in (5, 8, 12, 13, 50):
            with self.subTest(max_lines=max_lines):
                lines, _ = show(root, max_lines=max_lines)
                self.assertLessEqual(len(lines), max_lines)


class LevelTests(WalkTest):
    """-L N: the root's entries are level 1, and a merged line is one level."""

    def test_level_1_folds_every_root_folder(self):
        write_files(self.root / "proj", {"A/x": "x", "A/y": "x", "B/sub/p": "x",
                                         "B/sub/q": "x", "B/r": "x", "z": "x"})
        tree, notes = self.tree(self.root / "proj", "-L", "1", "--tokens")
        self.assertEqual(tree, [
            "proj/ (6 files, ~6 tokens)",
            "  A/ (2 files, ~2, folded)",
            "  B/ (3 files, ~3, folded)",
            "  z ~1",
        ])
        self.assertIn("To see inside a folded folder, run dir-tree on that folder.", notes)

    def test_merged_line_counts_as_one_level(self):
        root = tree_of("root", {"a/b/c/x.txt": 1, "a/b/c/y.txt": 1})
        lines, _ = show(root, level=1, tokens=True)
        self.assertEqual(lines, ["root/ (2 files, ~2 tokens)", "  a/b/c/ (2 files, ~2, folded)"])
        lines, _ = show(root, level=2, tokens=True)
        self.assertEqual(lines, ["root/ (2 files, ~2 tokens)", "  a/b/c/ (2 files, ~2)",
                                 "    x.txt ~1", "    y.txt ~1"])

    def test_folders_at_the_last_level_fold(self):
        root = tree_of("root", {"a/b/c/d/x": 1, "a/b/c/d/y": 1, "a/b/c/e": 1})
        lines, _ = show(root, level=2, tokens=True)
        self.assertEqual(lines, ["root/ (3 files, ~3 tokens)", "  a/b/c/ (3 files, ~3)",
                                 "    d/ (2 files, ~2, folded)", "    e ~1"])


class DirsOnlyTests(WalkTest):
    """-d: folder lines only, with the same counts."""

    def test_no_file_lines_and_the_same_counts(self):
        demo = self.demo()
        default_tree, _ = self.tree(demo, "--tokens")
        tree, _ = self.tree(demo, "-d", "--tokens")
        self.assertEqual(tree, [
            "demo/ (7 files, ~990 tokens)",
            "  docs/ (1 file, ~200) [docs]",
            "  src/ (2 files, ~500)",
            "    utils/ (1 file, ~200)",
            "  tests/ (2 files, ~150) [tests]",
        ])
        self.assertTrue(all(FOLDER_LINE.match(line) for line in tree))
        self.assertEqual(tree[0], default_tree[0])
        self.assertIn("  src/ (2 files, ~500)", default_tree)

    def test_leaf_folders_are_not_marked_folded(self):
        root = tree_of("root", {"A/x": 1, "A/y": 1, "B/s1/p": 1, "B/s2/q": 1})
        lines, plan = show(root, dirs_only=True, max_lines=3, tokens=True)
        self.assertEqual(lines, ["root/ (4 files, ~4 tokens)", "  A/ (2 files, ~2)",
                                 "  B/ (2 files, ~2, folded)"])
        lines, _ = show(root, dirs_only=True, level=1, tokens=True)
        self.assertEqual(lines[1], "  A/ (2 files, ~2)")
        self.assertEqual(lines[2], "  B/ (2 files, ~2, folded)")


class ListingTests(WalkTest):
    """What is listed by default and with -a."""

    def test_binary_files_and_junk_folders_only_with_all(self):
        demo = self.demo()
        default_tree, default_notes = self.tree(demo, "--tokens")
        all_tree, all_notes = self.tree(demo, "-a", "--tokens")
        self.assertFalse(any("logo.png" in line or "node_modules" in line
                             for line in default_tree))
        self.assertIn("Not listed: 1 binary. Folders not scanned: node_modules (1).",
                      default_notes)
        self.assertIn("  assets/logo.png [binary]", all_tree)
        self.assertIn("  node_modules/x/index.js ~2 [entry]", all_tree)
        self.assertFalse(any(line.startswith("Not listed") for line in all_notes))

    def test_all_still_skips_version_control_folders(self):
        write_files(self.root / "proj", {"a.txt": "x", ".git/config": "[core]\n"})
        tree, notes = self.tree(self.root / "proj", "-a", "--tokens")
        self.assertEqual(tree, ["proj/ (1 file, ~1 tokens)", "  a.txt ~1"])
        self.assertIn("Folders not scanned: .git (1).", notes)

    def test_empty_and_binary_only_folders_do_not_appear(self):
        write_files(self.root / "proj", {"a.txt": "x", "images/a.png": b"\x89PNG",
                                         "images/b.jpg": b"\xff\xd8"})
        (self.root / "proj" / "empty").mkdir()
        tree, notes = self.tree(self.root / "proj", "--tokens")
        self.assertEqual(tree, ["proj/ (1 file, ~1 tokens)", "  a.txt ~1"])
        self.assertIn("Not listed: 2 binary.", notes)
        tree, _ = self.tree(self.root / "proj", "-a", "--tokens")
        self.assertIn("  images/ (2 files, ~0)", tree)
        self.assertIn("    a.png [binary]", tree)
        self.assertFalse(any("empty" in line for line in tree))


class TotalsTests(WalkTest):
    """The root line has the same numbers as list_folder plus check_file (as token-calc)."""

    def test_root_totals_match_the_shared_code(self):
        project = self.root / "proj"
        write_files(project, {
            "big.txt": "a" * 37035,
            "ru.md": "привет мир\n" * 40,
            "crlf.txt": "line one\r\nline two\r\n" * 30,
            "indent.py": "def f():\n        return 1\n" * 25,
            "wide.txt": "hello world\n".encode("utf-16"),
            "empty.txt": "",
            "sub/deep/a.cs": "class A { }\n" * 99,
            "sub/b.json": '{"k": 1}\n' * 7,
            "logo.png": b"\x89PNG",
            "blob.dat": b"abc\x00def",
        })
        count, tokens = shared_totals(project)
        self.assertEqual(count, 8)
        self.assertGreater(tokens, 12345)
        tree, _ = self.tree(project, "--tokens")
        self.assertEqual(tree[0], f"proj/ ({count:,} files, ~{dt.short_number(tokens)} tokens)")
        scan = dt.scan_folder(project, False, True, pps_tokens.CHARS_PER_TOKEN)
        self.assertEqual((scan.root.file_count, scan.root.tokens), (count, tokens))
        self.assertEqual(scan.binary, 2)
        # Without --tokens: the same files are listed, and every token count is 0.
        tree, _ = self.tree(project)
        self.assertEqual(tree[0], f"proj/ ({count:,} files)")
        scan = dt.scan_folder(project, False, False, pps_tokens.CHARS_PER_TOKEN)
        self.assertEqual((scan.root.file_count, scan.root.tokens, scan.binary), (count, 0, 2))


class NoteTests(WalkTest):
    """The notes after the tree."""

    def test_clean_project_has_one_note_line(self):
        write_files(self.root / "proj", {"a.py": "x = 1\n", "b.md": "# B\n"})
        _, notes = self.tree(self.root / "proj", "--tokens")
        self.assertEqual(notes, [f"Listing: folder walk. {LISTING_NOTE}"])
        _, notes = self.tree(self.root / "proj")
        self.assertEqual(notes, ["Listing: folder walk."])

    def test_skipped_folders_without_binary_files(self):
        write_files(self.root / "proj", {"a.py": "x\n", "node_modules/m.js": "x\n"})
        _, notes = self.tree(self.root / "proj")
        self.assertEqual(notes[1], "Folders not scanned: node_modules (1).")

    def test_unreadable_files_are_counted(self):
        write_files(self.root / "proj", {"ok.txt": "x" * 30, "locked.txt": "secret\n",
                                         "logo.png": b"\x89PNG"})

        def fake_open(file, *args, **kwargs):
            if os.path.basename(os.fspath(file)) == "locked.txt":
                raise PermissionError(13, "Permission denied", os.fspath(file))
            return REAL_OPEN(file, *args, **kwargs)

        with mock.patch.object(pps_tokens, "open", fake_open, create=True):
            tree, notes = self.tree(self.root / "proj", "--tokens")
            all_tree, all_notes = self.tree(self.root / "proj", "-a", "--tokens")
            plain_tree, plain_notes = self.tree(self.root / "proj")
        self.assertEqual(tree, ["proj/ (1 file, ~10 tokens)", "  ok.txt ~10"])
        self.assertEqual(notes[1], "Not listed: 1 binary, 1 unreadable.")
        self.assertNotIn("  locked.txt", "\n".join(all_tree))
        self.assertEqual(all_notes[1], "Not listed: 1 unreadable.")
        self.assertEqual(plain_tree, ["proj/ (1 file)", "  ok.txt"])
        self.assertEqual(plain_notes[1], "Not listed: 1 binary, 1 unreadable.")

    def test_last_note_only_when_something_is_hidden(self):
        write_files(self.root / "small", {"a.txt": "x", "sub/b.txt": "x", "sub/c.txt": "x"})
        _, notes = self.tree(self.root / "small")
        self.assertFalse(any("To see" in line or "Full map" in line for line in notes))
        _, notes = self.tree(self.root / "small", "-L", "1")
        self.assertEqual(notes[-1], FOLDED_HINT)
        write_files(self.root / "wide", {f"f{index}.txt": "x" for index in range(6)})
        _, notes = self.tree(self.root / "wide", "--max-lines", "4")
        self.assertEqual(notes[-1], expected_full_map(self.root / "wide", "--max-lines", "4"))

    def test_ratio_comes_from_the_constant(self):
        write_files(self.root / "proj", {"a.txt": "x" * 30})
        with mock.patch.object(dt, "CHARS_PER_TOKEN", 2.5):
            tree, notes = self.tree(self.root / "proj", "--tokens")
        self.assertEqual(tree[1], "  a.txt ~12")
        self.assertIn("about 2.5 characters per token", notes[0])

    def test_long_list_of_skipped_folders_is_cut(self):
        skipped = {f"libs/repo{index:02d}": 1 for index in range(12)}
        text = dt.skipped_folders_text(skipped)
        self.assertTrue(text.startswith("libs/repo00 (1), libs/repo01 (1)"))
        self.assertTrue(text.endswith("libs/repo09 (1), +2 more"))
        self.assertEqual(dt.skipped_folders_text({"build": 1, "__pycache__": 190, "venv": 1}),
                         "__pycache__ (190), build (1), venv (1)")


class FullMapTests(WalkTest):
    """The last note when the line budget hides part of the tree: how big the full map is."""

    def big_folder(self):
        """Write proj/big with 41 files of 3 characters (over the 40-entry rule); return proj."""
        project = self.root / "proj"
        write_files(project, {rel: "abc" for rel in ones("big/", 41)})
        return project

    def mixed_project(self):
        """big/ (41 files) and many/ (41 folders) fold by the budget; src/sub/deep/ is level 2."""
        project = self.big_folder()
        write_files(project, {f"many/d{index:02d}/a.txt": "abc" for index in range(41)})
        write_files(project, {"src/sub/deep/x.txt": "abc", "src/sub/deep/y.txt": "abc",
                              "src/a.txt": "abc"})
        return project

    def assert_full_map(self, folder, *options):
        """The run ends with the full map line of a real --max-lines 0 run with the same options.

        No other note gives a hint. Returns (tree lines, note lines).
        """
        tree, notes = self.tree(folder, *options)
        self.assertEqual(notes[-1], expected_full_map(folder, *options))
        self.assertEqual([note for note in notes if note.startswith("Full map")], notes[-1:])
        for note in notes:
            for text in ("To see inside", "+N more", "raise --max-lines"):
                self.assertNotIn(text, note)
        return tree, notes

    def assert_no_full_map(self, notes):
        self.assertFalse(any("Full map" in note for note in notes), notes)

    def test_nothing_hidden_keeps_the_notes(self):
        tree, notes = self.tree(self.demo())
        self.assertEqual(tree, DEMO_TREE)
        self.assertEqual(notes, ["Listing: folder walk.",
                                 "Not listed: 1 binary. Folders not scanned: node_modules (1)."])

    def test_hidden_only_by_level_keeps_the_hint(self):
        for options in (["-L", "1"], ["-L", "1", "--tokens"], ["-L", "1", "-d"]):
            with self.subTest(options=options):
                _, notes = self.tree(self.demo(), *options)
                self.assertEqual(notes[-1], FOLDED_HINT)
                self.assert_no_full_map(notes)

    def test_folded_by_the_budget_suggests_max_lines_0(self):
        tree, notes = self.assert_full_map(self.big_folder())
        self.assertEqual(tree, ["proj/ (41 files)", "  big/ (41 files, folded)"])
        # The full output: 2 tree lines, 41 file lines, the blank line and the
        # Listing note, so 45 lines. Counted as token-calc does (an indent
        # counts as 1 character), they have 467 characters: 156 tokens.
        self.assertEqual(notes, [
            "Listing: folder walk.",
            "Full map: 45 lines, about 160 tokens. To see it all, run again with --max-lines 0."])

    def test_too_big_for_one_run(self):
        with mock.patch.object(dt.shared_tree, "FULL_MAP_MAX_CHARS", 100):
            _, notes = self.assert_full_map(self.big_folder())
        self.assertEqual(notes[-1], "Full map: 45 lines, about 160 tokens. Too big for one run: "
                                    "run dir-tree on the folder you need.")

    def test_summed_up_root_lines(self):
        write_files(self.root / "wide", {f"f{index}.txt": "x" for index in range(6)})
        tree, notes = self.assert_full_map(self.root / "wide", "--max-lines", "4")
        self.assertEqual(tree[-1], "  +4 more files")
        self.assertEqual(notes, [
            "Listing: folder walk.",
            "Full map: 9 lines, about 29 tokens. To see it all, run again with --max-lines 0."])

    def test_folded_and_summed_up(self):
        files = {**ones("big/", 41), **ones("", 300)}
        write_files(self.root / "proj", {rel: "abc" for rel in files})
        tree, notes = self.assert_full_map(self.root / "proj")
        self.assertEqual((tree[1], tree[-1]), ("  big/ (41 files, folded)", "  +103 more files"))
        self.assertEqual(len(notes), 2)

    def test_numbers_follow_the_other_options(self):
        project = self.mixed_project()
        for options in (["--tokens"], ["-d"], ["-d", "--tokens"], ["-a"], ["-L", "2"],
                        ["-L", "2", "--tokens"], ["-L", "2", "-d"], ["--max-lines", "30"]):
            with self.subTest(options=options):
                self.assert_full_map(project, *options)

    def test_level_2_with_folding_by_the_budget(self):
        project = self.mixed_project()
        tree, _ = self.assert_full_map(project, "-L", "2")
        self.assertIn("  big/ (41 files, folded)", tree)        # the 40-entry rule
        self.assertIn("    sub/deep/ (2 files, folded)", tree)  # -L 2
        # The full map is the -L 2 --max-lines 0 output: big/ opens, sub/deep/
        # stays folded, so that output ends with the hint.
        code, full, _ = run_main(project, "-L", "2", "--max-lines", "0")
        self.assertEqual(code, 0)
        self.assertIn("    sub/deep/ (2 files, folded)", full.splitlines())
        self.assertEqual(full.splitlines()[-1], FOLDED_HINT)

    def test_max_lines_0_has_no_full_map_line(self):
        project = self.mixed_project()
        for options, notes_expected in (([], ["Listing: folder walk."]),
                                        (["-d"], ["Listing: folder walk."]),
                                        (["-L", "2"], ["Listing: folder walk.", FOLDED_HINT])):
            with self.subTest(options=options):
                _, notes = self.tree(project, "--max-lines", "0", *options)
                self.assertEqual(notes, notes_expected)


class MarkerTests(unittest.TestCase):
    """Markers: names match case-insensitively; a merged line gets the markers of its parts."""

    def test_file_markers(self):
        examples = {
            "Program.cs": ["entry"], "PROGRAM.CS": ["entry"], "main.py": ["entry"],
            "index.ts": ["entry"], "Main.java": ["entry"],
            "TodoApi.Api.csproj": ["config"], "TodoApi.slnx": ["config"], "App.SLN": ["config"],
            "Dockerfile": ["config"], "package.json": ["config"], "plugin.json": ["config"],
            "README.md": ["docs"], "readme": ["docs"], "CHANGELOG.txt": ["docs"],
            "Contributing.md": ["docs"], "CLAUDE.md": ["docs"], "agents.md": ["docs"],
            "notes.md": [], "docs": [], "tests": [], "main.pyc": [], "setup.py": ["config"],
        }
        for name, markers in examples.items():
            with self.subTest(name=name):
                self.assertEqual(dt.markers_of(name, "file"), markers)

    def test_folder_markers(self):
        examples = {
            "docs": ["docs"], "Doc": ["docs"], "documentation": ["docs"], "tests": ["tests"],
            "Test": ["tests"], "__tests__": ["tests"], "TodoApi.Tests": ["tests"],
            "foo.test": ["tests"], "README": [], "src": [], "main.py": [], "testdata": [],
            "latest": [],
            # "spec" folders often hold specifications, not tests, so they get no marker.
            "spec": [], "specs": [], "Spec": [],
        }
        for name, markers in examples.items():
            with self.subTest(name=name):
                self.assertEqual(dt.markers_of(name, "folder"), markers)

    def test_merged_lines_get_the_markers_of_all_parts_once(self):
        self.assertEqual(dt.marker_text(["tests", "test_x.py"], True), " [tests]")
        self.assertEqual(dt.marker_text(["docs", "guide.md"], True), " [docs]")
        self.assertEqual(dt.marker_text(["docs", "README.md"], True), " [docs]")
        self.assertEqual(dt.marker_text(["src", "main.py"], True), " [entry]")
        self.assertEqual(dt.marker_text(["docs", "tests"], False), " [docs] [tests]")
        self.assertEqual(dt.marker_text(["tests", "docs", "README.md"], True), " [docs] [tests]")
        self.assertEqual(dt.marker_text(["main.py"], False), "")
        self.assertEqual(dt.marker_text(["docs", "spec"], False), " [docs]")  # as in AiSchematics

    def test_marker_rules_are_one_table(self):
        self.assertEqual({marker for marker, _, _ in dt.MARKER_RULES}, set(dt.MARKER_ORDER))
        self.assertEqual({kind for _, kind, _ in dt.MARKER_RULES}, {"file", "folder"})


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
            "tracked.py": "x" * 30,
            "untracked.md": "x" * 3,
            "debug.log": "noise\n",
            "secret/key.txt": "hidden\n",
        })
        self.git("add", "tracked.py")
        code, out, err = run_main(self.repo, "--tokens")
        self.assertEqual(code, 0, err)
        tree, notes = split_output(out)
        self.assertEqual(tree, ["repo/ (3 files, ~16 tokens)", "  .gitignore ~5",
                                "  tracked.py ~10", "  untracked.md ~1"])
        self.assertEqual(notes, [f"Listing: git, follows .gitignore. {LISTING_NOTE}"])

    def test_nested_repo_is_a_folder_not_scanned(self):
        write_files(self.repo, {"outer.txt": "hello\n", "nested/inner.txt": "inside\n"})
        self.git("init", "-q", "nested")
        code, out, err = run_main(self.repo, "--tokens")
        self.assertEqual(code, 0, err)
        tree, notes = split_output(out)
        self.assertEqual(tree, ["repo/ (1 file, ~2 tokens)", "  outer.txt ~2"])
        self.assertEqual(notes[1], "Folders not scanned: nested (1).")

    def test_root_totals_match_the_shared_code(self):
        write_files(self.repo, {".gitignore": "*.log\n", "a.py": "x" * 3000,
                                "src/b.py": "y" * 4500, "src/c/d.md": "z" * 99, "e.log": "q",
                                "logo.png": b"\x89PNG"})
        self.assertEqual(pps_files.list_folder(self.repo, False).method, "git")
        count, tokens = shared_totals(self.repo)
        self.assertEqual((count, tokens), (4, 2535))
        code, out, err = run_main(self.repo, "--tokens")
        self.assertEqual(code, 0, err)
        self.assertEqual(out.splitlines()[0], "repo/ (4 files, ~2.5k tokens)")


class ErrorTests(WalkTest):
    """Exit codes and bad input."""

    def test_missing_path_exits_1(self):
        missing = self.root / "does-not-exist"
        code, out, err = run_main(missing)
        self.assertEqual((code, out), (1, ""))
        self.assertEqual(err, f"error: path not found: {missing}\n")

    def test_empty_path_exits_1(self):
        code, _, err = run_main("")
        self.assertEqual(code, 1)
        self.assertEqual(err, "error: path not found: (empty)\n")

    def test_file_path_exits_1(self):
        path = self.root / "a.txt"
        path.write_bytes(b"hello\n")
        code, out, err = run_main(path)
        self.assertEqual((code, out), (1, ""))
        self.assertEqual(err, f"error: not a folder: {path}\n")

    def test_bad_usage_exits_2(self):
        for args in (["-L", "0"], ["-L", "x"], ["-L", "-1"], ["--max-lines", "-1"],
                     ["--max-lines", "x"], [self.root, self.root], ["--no-such-option"],
                     ["-t"], ["--tokens=1"]):   # --tokens has no short letter and no value
            with self.subTest(args=args):
                code, out, err = run_main(*args)
                self.assertEqual((code, out), (2, ""))
                self.assertIn("usage:", err)

    def test_help_lists_every_option(self):
        code, out, _ = run_main("--help")
        self.assertEqual(code, 0)
        # Only the names: Python 3.13 writes "-L, --level N" where 3.12 writes "-L N, --level N".
        for text in ["-L", "--level", "-d, --dirs-only", "-a, --all", "--max-lines", "exit codes"]:
            self.assertIn(text, out)
        self.assertRegex(out, r"(?m)^ +--tokens +add estimated tokens")
        self.assertIn("reads every listed file in full", " ".join(out.split()))

    def test_options_are_read(self):
        args = dt.build_parser().parse_args(["src", "-L", "2", "-d", "-a", "--max-lines", "0",
                                             "--tokens"])
        self.assertEqual(
            (args.path, args.level, args.dirs_only, args.all, args.max_lines, args.tokens),
            ("src", 2, True, True, 0, True))
        args = dt.build_parser().parse_args([])
        self.assertEqual(
            (args.path, args.level, args.dirs_only, args.all, args.max_lines, args.tokens),
            (".", None, False, False, 200, False))


class SubprocessTests(TempFolderTest):
    """The script as a real program, its output piped."""

    def test_non_ascii_name_in_a_piped_subprocess(self):
        write_files(self.root / "proj", {"папка/файл.txt": "привет мир\n", "b.txt": "hello\n"})
        env = {key: value for key, value in os.environ.items()
               if key not in ("PYTHONIOENCODING", "PYTHONUTF8")}
        # -a always walks the folder, so git plays no part here.
        result = subprocess.run(
            [sys.executable, str(SCRIPT), str(self.root / "proj"), "-a", "--tokens"],
            stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            env=env, timeout=120)
        self.assertEqual(result.returncode, 0, result.stderr.decode("utf-8", "replace"))
        # NFC: an older macOS file system returns names with decomposed letters.
        out = unicodedata.normalize("NFC", result.stdout.decode("utf-8"))
        self.assertIn("  папка/файл.txt ~", out)
        self.assertIsNone(BOX_DRAWING.search(out))
        self.assertEqual(result.stderr, b"")

    def run_and_close_early(self, lines_to_read, *args):
        """Run the script, read some lines, then close the pipe as "| head" does.

        Returns (lines read, exit code, stderr text).
        """
        command = [sys.executable, str(SCRIPT), *[str(arg) for arg in args]]
        with subprocess.Popen(command, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                              stderr=subprocess.PIPE, env=child_env()) as proc:
            try:
                lines = [proc.stdout.readline() for _ in range(lines_to_read)]
                proc.stdout.close()
                code = proc.wait(timeout=120)
            finally:
                proc.kill()  # no effect when it has ended
            err = proc.stderr.read().decode("utf-8", "replace")
        return lines, code, err

    def test_reader_that_stops_early_gets_no_error_text(self):
        # About 160 KB of output: more than a pipe buffer (4 KB to 64 KB) and the
        # reader's buffer, so the script is still writing when the pipe closes.
        write_files(self.root / "proj",
                    {f"{index:04d}{'x' * 120}.txt": "x" for index in range(1200)})
        lines, code, err = self.run_and_close_early(1, self.root / "proj", "-a",
                                                    "--max-lines", "0", "--tokens")
        self.assertTrue(lines[0].startswith(b"proj/ (1,200 files, ~"), lines)
        self.assertEqual(err, "")  # no traceback and no "Exception ignored" message
        self.assertEqual(code, 1)  # 0 would mean the pipe never closed early

    def test_reader_that_is_gone_before_the_output_gets_no_error_text(self):
        # The pipe closes before the script prints. Windows then raises OSError
        # EINVAL, and the short text stays in Python's buffer until the exit.
        write_files(self.root / "proj", {"a.txt": "x" * 30})
        _, code, err = self.run_and_close_early(0, self.root / "proj", "-a")
        self.assertEqual(err, "")
        self.assertEqual(code, 1)


class BootstrapTests(TempFolderTest):
    """The block that loads scripts/pps_shared, run as a real script in a temp folder."""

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
        self.assertIn("whole skill folder", lines[0])
        return lines[0]

    def test_script_without_its_pps_shared_folder_gives_one_error_line(self):
        scripts = self.root / "dir-tree" / "scripts"
        scripts.mkdir(parents=True)
        copy = scripts / SCRIPT.name
        shutil.copyfile(SCRIPT, copy)  # only the script, no pps_shared folder next to it
        line = self.assert_one_error_line(*self.run_python(copy, self.root))
        self.assertIn(str(scripts.resolve() / "pps_shared"), line)

    def test_skill_folder_works_alone_and_writes_no_pycache(self):
        # Installed as other tools do it: only the skill folder, with no shared/
        # folder anywhere above it.
        skill = self.root / ".agents" / "skills" / "dir-tree"
        shutil.copytree(SCRIPT.parents[1], skill,
                        ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
        write_files(self.root / "data", {"a.txt": "hello world\n"})
        self.assertEqual(list(self.root.rglob("__pycache__")), [])
        # -a always walks the folder, so git plays no part here.
        code, out, err = self.run_python(skill / "scripts" / SCRIPT.name, self.root / "data",
                                         "-a", "--tokens")
        self.assertEqual(code, 0, err)
        self.assertTrue(out.startswith("data/ (1 file, ~4 tokens)"), out)
        self.assertEqual(list(self.root.rglob("__pycache__")), [])


class CodeTests(unittest.TestCase):
    """Rules for the script itself."""

    @classmethod
    def setUpClass(cls):
        cls.source = SCRIPT.read_text(encoding="utf-8")
        cls.tree = ast.parse(cls.source)

    def test_parses_as_python_3_9(self):
        ast.parse(self.source, feature_version=(3, 9))

    def test_imports_only_the_standard_library_and_pps_shared(self):
        imported = set()
        for node in ast.walk(self.tree):
            if isinstance(node, ast.Import):
                imported.update(alias.name.split(".")[0] for alias in node.names)
            elif isinstance(node, ast.ImportFrom) and node.module:
                imported.add(node.module.split(".")[0])
        self.assertIn("pps_shared", imported)
        self.assertNotIn("count_tokens", imported)
        if not hasattr(sys, "stdlib_module_names"):
            self.skipTest("needs Python 3.10 or newer to list standard modules")
        self.assertEqual(imported - set(sys.stdlib_module_names) - {"pps_shared"}, set())

    def test_usage_docstring(self):
        self.assertIn("Usage:", dt.__doc__)
        self.assertIn("python dir_tree.py [PATH] [-L N] [-d] [-a] [--max-lines N] [--tokens]",
                      dt.__doc__)
        self.assertIn("python dir_tree.py . --tokens", dt.__doc__)

    def test_no_em_dashes(self):
        self.assertNotIn(chr(0x2014), self.source)  # the em dash character

    def test_named_constants(self):
        self.assertEqual(dt.DEFAULT_MAX_LINES, 200)
        self.assertEqual(dt.MAX_FOLDER_ENTRIES, 40)

    def test_token_ratio_comes_from_the_shared_code(self):
        assigned = {node.id for node in ast.walk(self.tree)
                    if isinstance(node, ast.Name) and isinstance(node.ctx, ast.Store)}
        self.assertNotIn("CHARS_PER_TOKEN", assigned)
        self.assertIs(dt.CHARS_PER_TOKEN, pps_tokens.CHARS_PER_TOKEN)

    @unittest.skipUnless(TOKEN_CALC_SCRIPT.is_file(), "token-calc is not next to dir-tree")
    def test_bootstrap_block_is_the_same_as_token_calc(self):
        def block(text):
            start = text.index("# Bootstrap:")
            last_line = "sys.path.insert(0, str(_SCRIPTS))\n"
            return text[start:text.index(last_line, start) + len(last_line)]

        self.assertEqual(block(self.source),
                         block(TOKEN_CALC_SCRIPT.read_text(encoding="utf-8")))


class SkillFileTests(unittest.TestCase):
    """SKILL.md: the frontmatter and the house rules."""

    QUOTED_SCRIPT = '"${CLAUDE_SKILL_DIR}/scripts/dir_tree.py"'

    @classmethod
    def setUpClass(cls):
        cls.text = SKILL_FILE.read_text(encoding="utf-8")
        cls.fields, cls.body = split_frontmatter(cls.text)

    def test_name_is_the_folder_name(self):
        self.assertEqual(SKILL_FILE.parent.name, "dir-tree")
        self.assertEqual(self.fields.get("name"), SKILL_FILE.parent.name)

    def test_description(self):
        description = self.fields.get("description", "")
        self.assertIn("Use when", description)
        self.assertLess(len(description), 1000)
        for text in (": ", " #"):  # these would break a plain YAML value
            self.assertNotIn(text, description)

    def test_allowed_tools_cover_python_python3_and_py(self):
        tools = self.fields.get("allowed-tools", "")
        for command in ("python", "python3", "py"):
            with self.subTest(command=command):
                self.assertIn(f"Bash({command} {self.QUOTED_SCRIPT} *)", tools)

    def test_body_quotes_the_skill_dir(self):
        self.assertIn(self.QUOTED_SCRIPT, self.body)
        quoted = re.findall(r'"\$\{CLAUDE_SKILL_DIR\}/[^"\s]+"', self.body)
        self.assertEqual(len(quoted), self.body.count("${CLAUDE_SKILL_DIR}"))

    def test_under_200_lines(self):
        self.assertLess(len(self.text.splitlines()), 200)

    def test_no_em_dashes(self):
        self.assertNotIn(chr(0x2014), self.text)  # the em dash character


if __name__ == "__main__":
    unittest.main()
