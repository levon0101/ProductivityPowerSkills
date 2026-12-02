"""Unit tests for shared/pps_shared/tree.py: the folder tree layout.

Run from the repo root:
    python -m unittest discover -s shared/tests -v

Standard library only. Every tree is built in memory, so no files are needed.
The skills' own tests check their full output (dir-tree's tests also cover
the merging, ordering and folding rules); these tests check what the shared
API gives a skill: its own line text, extra lines under file lines, the shown
rows in output order, the tool name in the hint, data on a file, and the
full map line (its rounding, its token rule and its size limit).
"""

import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from pps_shared import tokens as pps_tokens  # noqa: E402  (needs the path set above)
from pps_shared import tree  # noqa: E402
from pps_shared.tree import INDENT  # noqa: E402

# A small C# project. Values are token counts.
PROJECT = {
    "src/Program.cs": 30,
    "src/Models/User.cs": 20,
    "src/Models/Role.cs": 10,
    "tools/gen/Gen.cs": 5,
    "README.md": 3,
}
PROJECT_TREE = [
    "proj/",
    "  src/ (3 files)",
    "    Models/ (2 files)",
    "      Role.cs",
    "      User.cs",
    "    Program.cs",
    "  tools/gen/Gen.cs",
    "  README.md",
]
SUMMARY = "(a summary line)"


def tree_of(name, files):
    """Build a tree in memory. Values are token counts."""
    root = tree.FolderNode(name)
    for rel, tokens in files.items():
        tree.add_file(root, rel, tree.FileNode(rel.rsplit("/", 1)[-1], tokens))
    return root


def ones(prefix, count):
    """count files of 1 token each: {prefix + "f000.txt": 1, ...}."""
    return {f"{prefix}f{index:03d}.txt": 1 for index in range(count)}


def row_text(row):
    """A plain line: a file's path, or a folder's path with its file count."""
    path = "/".join(tree.display_name(name) for name in row.names)
    if row.file is not None:
        return path
    folded = ", folded" if row.folded else ""
    return f"{path}/ ({tree.plural(row.files, 'file')}{folded})"


def plain_text(extra_lines=None):
    """A TreeText with names and file counts, like dir-tree without --tokens."""
    return tree.TreeText(row=row_text,
                         more_folders=lambda rows: f"+{tree.plural(len(rows), 'more folder')}",
                         more_files=lambda rows: f"+{tree.plural(len(rows), 'more file')}",
                         extra_lines=extra_lines)


def plan_of(root, max_lines=tree.DEFAULT_MAX_LINES, dirs_only=False, level=None):
    """Plan a tree as a skill does: choose the root lines, then open folders."""
    plan = tree.plan_root(root, dirs_only, max_lines)
    tree.open_folders(plan, dirs_only, max_lines, level)
    return plan


def render(root, text=None, **options):
    """Plan and render a tree with the root line "<name>/". Returns (lines, plan)."""
    plan = plan_of(root, **options)
    return tree.render_tree(f"{root.name}/", plan, text or plain_text()), plan


class RenderTests(unittest.TestCase):
    """The skill writes each line; the tree code chooses the lines and adds the indent."""

    def test_rows_get_one_indent_step_per_level(self):
        lines, _ = render(tree_of("proj", PROJECT))
        self.assertEqual(lines, PROJECT_TREE)

    def test_summary_lines_get_the_rows_they_stand_for(self):
        files = {name: 1 for letter in "ABCDEF" for name in (f"{letter}/a", f"{letter}/b")}
        files.update({"x": 1, "y": 1, "z": 1})
        text = tree.TreeText(
            row=row_text,
            more_folders=lambda rows: "more folders: " + " ".join(map(row_text, rows)),
            more_files=lambda rows: "more files: " + " ".join(map(row_text, rows)))
        lines, plan = render(tree_of("root", files), text, max_lines=6)
        self.assertEqual(lines, [
            "root/",
            "  A/ (2 files, folded)",
            "  B/ (2 files, folded)",
            "  C/ (2 files, folded)",
            "  more folders: D/ (2 files) E/ (2 files) F/ (2 files)",
            "  more files: x y z",
        ])
        self.assertTrue(plan.folded and plan.summed_up)


class ExtraLinesTests(unittest.TestCase):
    """cs-tree need 1: extra lines under a file line, such as a file's types and members."""

    MEMBERS = {
        "Program.cs": ["class Program", INDENT + "Main()"],
        "User.cs": ["class User"],
        "Gen.cs": ["class Gen"],
    }

    def test_extra_lines_go_one_step_deeper_under_each_file_line(self):
        called = []

        def members(row):
            called.append(row.names[-1])
            return self.MEMBERS.get(row.file.name, [])

        lines, _ = render(tree_of("proj", PROJECT), plain_text(members))
        self.assertEqual(lines, [
            "proj/",
            "  src/ (3 files)",
            "    Models/ (2 files)",
            "      Role.cs",
            "      User.cs",
            "        class User",
            "    Program.cs",
            "      class Program",
            "        Main()",          # the skill's own INDENT goes one step deeper
            "  tools/gen/Gen.cs",      # a merged line that ends in a file is a file line
            "    class Gen",
            "  README.md",
        ])
        # Called for file lines only, top to bottom; never for folder lines.
        self.assertEqual(called, ["Role.cs", "User.cs", "Program.cs", "Gen.cs", "README.md"])

    def test_no_extra_lines_gives_the_plain_tree(self):
        for extra_lines in (None, lambda row: []):
            with self.subTest(extra_lines=extra_lines):
                lines, _ = render(tree_of("proj", PROJECT), plain_text(extra_lines))
                self.assertEqual(lines, PROJECT_TREE)


class ShownRowsTests(unittest.TestCase):
    """cs-tree need 2: the shown rows in output order, with their depth."""

    def test_rows_and_depths_of_a_small_tree(self):
        plan = plan_of(tree_of("proj", PROJECT))
        self.assertEqual([("/".join(row.names), depth) for row, depth in tree.shown_rows(plan)], [
            ("src", 1), ("Models", 2), ("Role.cs", 3), ("User.cs", 3), ("Program.cs", 2),
            ("tools/gen/Gen.cs", 1), ("README.md", 1)])

    def test_same_rows_and_order_as_the_rendered_tree(self):
        summed_up = {name: 1 for letter in "ABCDEF" for name in (f"{letter}/a", f"{letter}/b")}
        summed_up.update(ones("", 3))
        cases = {
            "open folders": (PROJECT, {}),
            "level 1": (PROJECT, {"level": 1}),
            "dirs only": (PROJECT, {"dirs_only": True}),
            "folded and open": ({**ones("big/", 41), **ones("ok/", 40), **ones("", 3)}, {}),
            "summed up": (summed_up, {"max_lines": 6}),
            "no limit": ({**ones("big/", 41), **ones("a/b/", 2), **ones("", 250)},
                         {"max_lines": 0}),
        }
        text = tree.TreeText(row_text, lambda rows: SUMMARY, lambda rows: SUMMARY)
        for name, (files, options) in cases.items():
            with self.subTest(case=name):
                lines, plan = render(tree_of("root", files), text, **options)
                expected = [line for line in lines[1:] if line != INDENT + SUMMARY]
                walked = [INDENT * depth + row_text(row) for row, depth in tree.shown_rows(plan)]
                self.assertEqual(walked, expected)

    def test_extra_lines_while_they_fit_in_the_budget(self):
        # The way cs-tree adds members: plan as usual (each file is one line),
        # then walk the file rows top to bottom and give a file its lines
        # while they fit in the budget that is left.
        members = {
            "Program.cs": ["class Program", INDENT + "Main()"],
            "User.cs": ["class User", INDENT + "Name", INDENT + "Email"],
            "Role.cs": ["enum Role"],
            "Gen.cs": ["class Gen"],
        }
        root = tree.FolderNode("proj")
        for rel in PROJECT:
            name = rel.rsplit("/", 1)[-1]
            tree.add_file(root, rel, tree.FileNode(name, data=members.get(name)))
        max_lines = 12
        plan = plan_of(root, max_lines=max_lines)
        left = max_lines - len(tree.render_tree("proj/", plan, plain_text()))
        self.assertEqual(left, 4)
        chosen = {}
        for row, _ in tree.shown_rows(plan):
            extra = row.file.data if row.file is not None and row.file.data else []
            if extra and len(extra) <= left:
                chosen[id(row)] = extra
                left -= len(extra)
        text = plain_text(lambda row: chosen.get(id(row), []))
        lines = tree.render_tree("proj/", plan, text)
        self.assertEqual(lines, [
            "proj/",
            "  src/ (3 files)",
            "    Models/ (2 files)",
            "      Role.cs",
            "        enum Role",
            "      User.cs",
            "        class User",
            "          Name",
            "          Email",
            "    Program.cs",           # 2 more lines would not fit
            "  tools/gen/Gen.cs",
            "  README.md",
        ])
        self.assertEqual(len(lines), max_lines)


class HintTests(unittest.TestCase):
    """cs-tree need 3: the hint names the tool to run on a folded folder.

    The skills show the hint only when the line budget hid nothing, so only
    folders folded by -L are left for it. What the budget hides is told by
    the full map line instead (FullMapTests).
    """

    FOLDED = "To see inside a folded folder, run {} on that folder."

    def test_tool_name_in_the_folded_hint(self):
        plan = plan_of(tree_of("proj", PROJECT), level=1)
        self.assertTrue(plan.folded and not plan.summed_up)
        for tool in ("dir-tree", "cs-tree"):
            with self.subTest(tool=tool):
                self.assertEqual(tree.hint_text(plan, tool), self.FOLDED.format(tool))

    def test_folded_and_summed_up_gives_only_the_folded_hint(self):
        plan = plan_of(tree_of("root", {**ones("A/", 3), **ones("B/", 3), **ones("", 5)}),
                       max_lines=5)
        self.assertTrue(plan.folded and plan.summed_up)
        self.assertEqual(tree.hint_text(plan, "dir-tree"), self.FOLDED.format("dir-tree"))
        self.assertNotIn("+N more", tree.hint_text(plan, "dir-tree"))

    def test_summed_up_only_gives_no_hint(self):
        plan = plan_of(tree_of("root", ones("", 6)), max_lines=4)
        self.assertTrue(plan.summed_up and not plan.folded)
        self.assertEqual(tree.hint_text(plan, "cs-tree"), "")

    def test_nothing_hidden_gives_no_hint(self):
        plan = plan_of(tree_of("proj", PROJECT))
        self.assertFalse(plan.folded or plan.summed_up)
        self.assertEqual(tree.hint_text(plan, "cs-tree"), "")


class RoundingTests(unittest.TestCase):
    """Token numbers on the full map line: 2 significant digits, round half up."""

    def test_examples_from_the_task(self):
        examples = {7: 7, 99: 99, 149: 150, 3449: 3400, 3456: 3500, 38912: 39000,
                    305123: 310000, 999999: 1000000}
        for count, rounded in examples.items():
            with self.subTest(count=count):
                self.assertEqual(tree.round_two_digits(count), rounded)

    def test_edges(self):
        examples = {0: 0, 1: 1, 100: 100, 104: 100, 105: 110, 994: 990, 995: 1000,
                    1049: 1000, 1050: 1100, 99499: 99000, 99500: 100000, 12345678: 12000000}
        for count, rounded in examples.items():
            with self.subTest(count=count):
                self.assertEqual(tree.round_two_digits(count), rounded)


class FullMapTests(unittest.TestCase):
    """full_map_text: the size of the full output and what to run next."""

    SMALL_END = " To see it all, run again with --max-lines 0."
    BIG_END = " Too big for one run: run {} on the folder you need."

    def test_small_map(self):
        lines = ["proj/ (2 files)", "  a.txt", "  b.txt", "", "Listing: folder walk."]
        # The text with its newlines has 55 characters. Each 2-space indent is
        # a run of blanks and counts as 1, so 53 are counted: 53 / 3 = 17.7,
        # which rounds to 18 tokens.
        self.assertEqual(tree.full_map_text(lines, "dir-tree"),
                         "Full map: 5 lines, about 18 tokens. To see it all, run again with "
                         "--max-lines 0.")

    def test_thousands_commas(self):
        lines = ["x" * 99] * 1200   # 120,000 characters with the newlines: 40,000 tokens
        self.assertEqual(tree.full_map_text(lines, "dir-tree"),
                         "Full map: 1,200 lines, about 40,000 tokens."
                         + self.BIG_END.format("dir-tree"))

    def test_boundary_between_small_and_big(self):
        self.assertEqual(tree.FULL_MAP_MAX_CHARS, 25_000)
        lines = ["x" * 99] * 250    # 250 lines of 100 characters with the newline
        self.assertEqual(len("\n".join(lines) + "\n"), tree.FULL_MAP_MAX_CHARS)
        # 25,000 / 3 = 8,333 tokens, which rounds to 8,300.
        self.assertEqual(tree.full_map_text(lines, "cs-tree"),
                         "Full map: 250 lines, about 8,300 tokens." + self.SMALL_END)
        lines[0] += "x"             # one character more
        self.assertEqual(tree.full_map_text(lines, "cs-tree"),
                         "Full map: 250 lines, about 8,300 tokens. Too big for one run: run "
                         "cs-tree on the folder you need.")

    def test_limit_is_read_when_called(self):
        lines = ["proj/ (2 files)", "  a.txt", "  b.txt", "", "Listing: folder walk."]
        with mock.patch.object(tree, "FULL_MAP_MAX_CHARS", 54):   # the text has 55 characters
            self.assertTrue(tree.full_map_text(lines, "dir-tree").endswith(
                self.BIG_END.format("dir-tree")))
        with mock.patch.object(tree, "FULL_MAP_MAX_CHARS", 55):
            self.assertTrue(tree.full_map_text(lines, "dir-tree").endswith(self.SMALL_END))

    def test_non_ascii_characters_use_their_own_ratio(self):
        lines = ["папка/ (1 file)", "  файл.txt", "", "Listing: folder walk."]
        # 50 characters; the indent counts as 1, so 49 are counted: 9 Cyrillic
        # letters and 40 ASCII characters. 40 / 3 + 9 / 1.5 = 19.3, so 19
        # tokens (49 / 3 would give 16).
        self.assertEqual(tree.full_map_text(lines, "dir-tree"),
                         "Full map: 4 lines, about 19 tokens." + self.SMALL_END)

    def test_limit_counts_characters_not_bytes(self):
        lines = ["é" * 49]          # 50 characters, but 99 bytes in UTF-8
        with mock.patch.object(tree, "FULL_MAP_MAX_CHARS", 50):
            # 49 / 1.5 + 1 / 3 = 33 tokens
            self.assertEqual(tree.full_map_text(lines, "dir-tree"),
                             "Full map: 1 line, about 33 tokens." + self.SMALL_END)

    def test_same_count_as_the_token_calc_rule(self):
        # Indents, blanks and non-ASCII letters: the counts must be token-calc's.
        lines = ["    " + "é" * (index % 7) + f"file  {index:04d}.txt" for index in range(900)]
        lines += ["", "Listing: folder walk."]
        counter = pps_tokens.CharCounter()
        counter.add("\n".join(lines) + "\n")
        expected = pps_tokens.estimate_tokens(counter.ascii_chars, counter.other_chars)
        self.assertGreater(expected, 1000)
        self.assertIn(f", about {tree.round_two_digits(expected):,} tokens.",
                      tree.full_map_text(lines, "dir-tree"))


class FileDataTests(unittest.TestCase):
    """cs-tree need 4: a file node carries what the skill read from the file."""

    def test_file_node_carries_the_skill_data(self):
        types = ["class User", "class Role"]
        item = tree.FileNode("Models.cs", data=types)
        root = tree.FolderNode("proj")
        tree.add_file(root, "src/Models.cs", item)
        tree.add_file(root, "src/Program.cs", tree.FileNode("Program.cs", data=["class Program"]))
        plan = plan_of(root)
        rows = {row.names[-1]: row for row, _ in tree.shown_rows(plan)}
        self.assertIs(rows["Models.cs"].file, item)
        self.assertIs(rows["Models.cs"].file.data, types)

        def with_type_count(row):
            if row.file is None:
                return row_text(row)
            return f"{row_text(row)} ({tree.plural(len(row.file.data), 'type')})"

        text = tree.TreeText(with_type_count, lambda rows: SUMMARY, lambda rows: SUMMARY)
        self.assertEqual(tree.render_tree("proj/", plan, text), [
            "proj/", "  src/ (2 files)", "    Models.cs (2 types)", "    Program.cs (1 type)"])

    def test_dir_tree_calls_still_work(self):
        binary = tree.FileNode("logo.png", 0, True)    # FileNode(name, tokens, binary)
        text = tree.FileNode("a.md", 5)
        self.assertEqual((binary.name, binary.tokens, binary.binary, binary.data),
                         ("logo.png", 0, True, None))
        self.assertEqual((text.tokens, text.binary, text.data), (5, False, None))
        self.assertEqual(tree.FileNode("x.cs").tokens, 0)
        root = tree.FolderNode("proj")
        tree.add_file(root, "img/logo.png", binary)
        tree.add_file(root, "a.md", text)
        self.assertEqual((root.file_count, root.tokens), (2, 5))
        self.assertEqual((root.folders["img"].file_count, root.folders["img"].tokens), (1, 0))


class NoteTests(unittest.TestCase):
    """left_out_text: the skill passes in the kinds it counted."""

    def test_kinds_are_passed_in(self):
        self.assertEqual(tree.left_out_text((("binary", 1), ("unreadable", 0)),
                                            {"node_modules": 1}),
                         "Not listed: 1 binary. Folders not scanned: node_modules (1).")
        self.assertEqual(tree.left_out_text((("generated", 1234), ("unreadable", 2)), {}),
                         "Not listed: 1,234 generated, 2 unreadable.")
        self.assertEqual(tree.left_out_text((("unreadable", 1), ("binary", 2)), {}),
                         "Not listed: 1 unreadable, 2 binary.")   # in the order passed in
        self.assertEqual(tree.left_out_text((("binary", 0),), {"obj": 2, "bin": 2}),
                         "Folders not scanned: bin (2), obj (2).")

    def test_nothing_left_out_gives_no_text(self):
        self.assertEqual(tree.left_out_text((("binary", 0), ("unreadable", 0)), {}), "")
        self.assertEqual(tree.left_out_text((), {}), "")


if __name__ == "__main__":
    unittest.main()
