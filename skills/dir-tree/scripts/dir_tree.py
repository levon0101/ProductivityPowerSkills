#!/usr/bin/env python3
"""Print a short map of a folder: its folders, files, file counts and key files.

Usage:
    python dir_tree.py [PATH] [-L N] [-d] [-a] [--max-lines N] [--tokens]

Examples:
    python dir_tree.py                   # the current folder
    python dir_tree.py src -L 2          # src, two levels deep
    python dir_tree.py . -d              # folders only
    python dir_tree.py . --max-lines 0   # no line budget
    python dir_tree.py . --tokens        # with estimated tokens

Each line is a folder with its file count, or a file. A folder that holds
only one folder or only one file is joined with it on one line, for example
"docs/guide.md". To keep the map under the line budget (default 200 lines),
big folders are folded: they show their totals but not their content.
When the budget hides part of the map, the last note gives the size of the
full map (--max-lines 0) and what to run next.
Markers point at key files and folders: [entry], [config], [docs] and
[tests].

--tokens adds estimated tokens to each line, for example "docs/guide.md ~200".
It reads every listed file in full, so it is slower on big folders. Without
it, only the first bytes of each file are read, to tell text from binary.

Finding files: inside a git work tree the list comes from "git ls-files", so
.gitignore is respected. Otherwise the folder is walked and junk folders such
as node_modules, build and .venv are skipped. Only text files are listed. -a
lists every file, binary ones too, and skips only .git, .hg and .svn.

The script only reads files; it never changes them.
Exit codes: 0 success, 1 runtime or input error, 2 bad usage.
"""

import argparse
import fnmatch
import os
import re
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List, Optional, Sequence, Tuple

# Bootstrap: load the shared code from pps_shared/ next to this script. That
# folder is a copy of <repo>/shared/pps_shared made by shared/sync_copies.py,
# so this skill folder works on its own, also in tools other than Claude
# Code. Edit shared/pps_shared, never the copy. dont_write_bytecode stops
# Python from writing __pycache__ into the skill folder.
sys.dont_write_bytecode = True
_SCRIPTS = Path(__file__).resolve().parent
if not (_SCRIPTS / "pps_shared").is_dir():
    print(f"error: shared code not found: {_SCRIPTS / 'pps_shared'}. Copy or install the whole "
          "skill folder, with its scripts/pps_shared folder.", file=sys.stderr)
    sys.exit(1)
sys.path.insert(0, str(_SCRIPTS))

# The tree layout and line budget live in pps_shared.tree; this script adds what
# dir-tree shows on each line. Some names (split_root, name_key and others) are
# imported only so the tests can reach them as dir_tree.<name>.
from pps_shared import tree as shared_tree  # noqa: E402  (needs the path set above)
from pps_shared.console import (  # noqa: E402
    non_negative_int, positive_int, print_report, use_utf8_console)
from pps_shared.files import LISTING_LABELS, extension_of, list_folder, path_problem  # noqa: E402
from pps_shared.tokens import CHARS_PER_TOKEN, check_file, file_kind  # noqa: E402
from pps_shared.tree import (  # noqa: E402, F401
    DEFAULT_MAX_LINES, MAX_FOLDER_ENTRIES, FileNode, FolderNode, Plan, Row, TreeText, add_file,
    display_name, full_map_text, hint_text, left_out_text, name_key, open_folders, plan_root,
    plural, root_label, skipped_folders_text, split_root)

TOOL_NAME = "dir-tree"    # the hint and the full map line tell the user to run it

# Markers at the end of a line. Names match case-insensitively; "*" stands for
# any text. "file" rules check file names, "folder" rules check folder names.
MARKER_RULES = (
    ("entry", "file", (
        "main.py", "__main__.py", "app.py", "manage.py", "Program.cs", "main.go", "main.rs",
        "main.c", "main.cpp", "Main.java", "Main.kt", "main.swift", "index.js", "index.ts",
        "main.js", "main.ts", "server.js", "server.ts", "app.js", "app.ts")),
    ("config", "file", (
        "package.json", "pyproject.toml", "setup.py", "setup.cfg", "requirements.txt", "Pipfile",
        "Cargo.toml", "go.mod", "pom.xml", "build.gradle", "build.gradle.kts", "CMakeLists.txt",
        "Makefile", "Dockerfile", "docker-compose.yml", "docker-compose.yaml", "compose.yml",
        "compose.yaml", "tsconfig.json", "appsettings.json", "global.json",
        "Directory.Build.props", "nuget.config", "Gemfile", "composer.json", "plugin.json",
        "marketplace.json", "*.csproj", "*.fsproj", "*.vbproj", "*.sln", "*.slnx")),
    ("docs", "file", ("README*", "CLAUDE.md", "AGENTS.md", "CONTRIBUTING*", "CHANGELOG*")),
    ("docs", "folder", ("docs", "doc", "documentation")),
    # No "spec" or "specs": such folders often hold specifications, not tests.
    ("tests", "folder", ("test", "tests", "__tests__", "*.tests", "*.test")),
)
MARKER_ORDER = ("entry", "config", "docs", "tests")   # order on a line

HELP_EPILOG = """\
output:
  A folder line is "name/ (N files)" and a file line is "name". With
  --tokens, they are "name/ (N files, ~T)" and "name ~T", where T is the
  estimated tokens. A folder with only one folder or one file inside is
  joined with it on one line. A folded folder shows its totals only; run the
  script on that folder to see inside it. Markers: [entry] entry point,
  [config] project or build file, [docs] docs, [tests] test folder. When
  the line budget hides part of the map, the last note tells how big the
  full map is and what to run next.

finding files:
  In a git work tree the list comes from "git ls-files", so .gitignore is
  respected. Otherwise the folder is walked and junk folders (node_modules,
  build, dist, .venv, __pycache__ and others) are skipped. Binary files are
  listed only with -a.

exit codes: 0 success, 1 runtime or input error, 2 bad usage
"""


def compile_markers() -> List[Tuple[str, str, "re.Pattern[str]"]]:
    """Turn MARKER_RULES into (marker, kind, regex) with one regex per rule."""
    return [(marker, kind,
             re.compile("|".join(fnmatch.translate(pattern.casefold()) for pattern in patterns)))
            for marker, kind, patterns in MARKER_RULES]


_MARKERS = compile_markers()


@dataclass
class Scan:
    """The listed files of one folder, as a tree, and what was not listed."""

    root: FolderNode
    method: str           # "git", "walk" or "all"
    binary: int = 0       # binary files not listed
    unreadable: int = 0   # files and folders that could not be read
    skipped_folders: Dict[str, int] = field(default_factory=dict)


# ---------------------------------------------------------------------------
# Command line (the number types are in pps_shared)
# ---------------------------------------------------------------------------

def build_parser() -> argparse.ArgumentParser:
    """Create the command line parser."""
    parser = argparse.ArgumentParser(
        prog="dir_tree.py",
        description="Print a short map of a folder: folders, files, file counts and key files.\n"
                    "With --tokens, also estimated tokens.",
        epilog=HELP_EPILOG,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument("path", nargs="?", default=".", metavar="PATH",
                        help="the folder to map (default: the current folder)")
    parser.add_argument("-L", "--level", type=positive_int, metavar="N",
                        help="show at most N levels; the root's entries are level 1")
    parser.add_argument("-d", "--dirs-only", action="store_true",
                        help="folders only, no file lines")
    parser.add_argument("-a", "--all", action="store_true",
                        help="list every file, binary ones too: no .gitignore, no junk-folder "
                             "list; only .git, .hg and .svn are skipped")
    parser.add_argument("--max-lines", type=non_negative_int, default=DEFAULT_MAX_LINES,
                        metavar="N",
                        help="line budget for the tree; big folders are folded to stay within "
                             "it; 0 means no limit (default: %(default)s)")
    parser.add_argument("--tokens", action="store_true",
                        help="add estimated tokens to each folder and file line; this reads "
                             "every listed file in full, so it is slower on big folders")
    return parser


# ---------------------------------------------------------------------------
# Scanning (finding files, the estimate and the tree are in pps_shared)
# ---------------------------------------------------------------------------

def scan_folder(path: Path, scan_all: bool, with_tokens: bool, chars_per_token: float) -> Scan:
    """List the files of a folder and build the tree of the files that are listed.

    With with_tokens, every file is read in full for its estimated tokens.
    Without it, only the first bytes of a file are read, to tell text from
    binary, and every token count is 0.
    """
    listing = list_folder(path, scan_all)
    scan = Scan(FolderNode(path.name), listing.method, unreadable=listing.unreadable,
                skipped_folders=dict(listing.skipped_folders))
    for entry in listing.entries:
        name = entry.rel.rsplit("/", 1)[-1]
        if with_tokens:
            status, tokens, _ = check_file(entry.path, entry.rel, extension_of(name), (),
                                           chars_per_token)
        else:
            status, tokens = file_kind(entry.path, extension_of(name)), 0
        if status == "text" or (status == "binary" and scan_all):
            add_file(scan.root, entry.rel, FileNode(name, tokens, status == "binary"))
        elif status == "binary":
            scan.binary += 1
        else:
            scan.unreadable += 1
    return scan


# ---------------------------------------------------------------------------
# Text (the layout and the shared text parts are in pps_shared)
# ---------------------------------------------------------------------------

def with_tenths(tenths: int) -> str:
    """12 -> "1.2" and 10 -> "1" (no trailing ".0")."""
    whole, tenth = divmod(tenths, 10)
    return f"{whole}.{tenth}" if tenth else str(whole)


def short_number(count: int) -> str:
    """Write a token count in short form: 999, 1.6k, 26k, 1.2M, 12M (round half up)."""
    if count < 1000:
        return str(count)
    tenths = (count + 50) // 100              # tenths of a thousand
    if tenths < 100:
        return with_tenths(tenths) + "k"
    thousands = (count + 500) // 1000
    if thousands < 1000:
        return f"{thousands}k"
    tenths = (count + 50_000) // 100_000      # tenths of a million
    if tenths < 100:
        return with_tenths(tenths) + "M"
    return f"{(count + 500_000) // 1_000_000}M"


def markers_of(name: str, kind: str) -> List[str]:
    """The markers whose rules match a file or folder name."""
    folded_case = name.casefold()
    return [marker for marker, rule_kind, regex in _MARKERS
            if rule_kind == kind and regex.match(folded_case)]


def marker_text(names: Sequence[str], ends_in_file: bool) -> str:
    """Markers for a line: those of every part, each once, in MARKER_ORDER."""
    found = set()
    for index, name in enumerate(names):
        is_file = ends_in_file and index == len(names) - 1
        found.update(markers_of(name, "file" if is_file else "folder"))
    return "".join(f" [{marker}]" for marker in MARKER_ORDER if marker in found)


def root_text(label: str, root: FolderNode, tokens: bool) -> str:
    """The first line: the root folder with its file count, and with `tokens` its tokens."""
    total = f", ~{short_number(root.tokens)} tokens" if tokens else ""
    return f"{label} ({plural(root.file_count, 'file')}{total})" + marker_text([root.name], False)


def row_text(row: Row, tokens: bool) -> str:
    """One folder or file line, without the indent. Token numbers only with `tokens`."""
    path = "/".join(display_name(name) for name in row.names)
    if row.file is not None:
        if row.file.binary:
            path += " [binary]"
        elif tokens:
            path += f" ~{short_number(row.tokens)}"
        return path + marker_text(row.names, True)
    total = f", ~{short_number(row.tokens)}" if tokens else ""
    folded = ", folded" if row.folded else ""
    return (f"{path}/ ({plural(row.files, 'file')}{total}{folded})"
            + marker_text(row.names, False))


def more_folders_text(rows: Sequence[Row], tokens: bool) -> str:
    """The summary line for root folder lines that are not shown."""
    files = sum(row.files for row in rows)
    total = f", ~{short_number(sum(row.tokens for row in rows))}" if tokens else ""
    return f"+{plural(len(rows), 'more folder')} ({plural(files, 'file')}{total})"


def more_files_text(rows: Sequence[Row], tokens: bool) -> str:
    """The summary line for root file lines that are not shown."""
    text = f"+{plural(len(rows), 'more file')}"
    if tokens:
        text += f" (~{short_number(sum(row.tokens for row in rows))})"
    return text


def tree_text(tokens: bool) -> TreeText:
    """How dir-tree writes the tree lines; token numbers only with `tokens`."""
    return TreeText(row=lambda row: row_text(row, tokens),
                    more_folders=lambda rows: more_folders_text(rows, tokens),
                    more_files=lambda rows: more_files_text(rows, tokens))


def render_tree(label: str, root: FolderNode, plan: Plan, tokens: bool) -> List[str]:
    """All tree lines: the root line, then the root's lines with open folders below them.

    The plan decides which lines appear; `tokens` only adds the token numbers.
    """
    return shared_tree.render_tree(root_text(label, root, tokens), plan, tree_text(tokens))


def note_lines(scan: Scan, plan: Plan, tokens: bool, full_map: str = "") -> List[str]:
    """The notes after the tree: how files were listed, what was left out, and a last note.

    The last note is full_map when it is given (the line budget hid part of
    the tree), else the hint about folded folders when -L folded some.
    """
    label = LISTING_LABELS.get(scan.method, scan.method)
    listing = f"Listing: {label}."
    if tokens:
        listing += (f" ~ = estimated tokens (offline, about {CHARS_PER_TOKEN!r} characters "
                    "per token).")
    lines = [listing]
    left_out = left_out_text((("binary", scan.binary), ("unreadable", scan.unreadable)),
                             scan.skipped_folders)
    if left_out:
        lines.append(left_out)
    last = full_map or hint_text(plan, TOOL_NAME)
    if last:
        lines.append(last)
    return lines


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------

def planned_tree(scan: Scan, label: str, args: argparse.Namespace,
                 max_lines: int) -> Tuple[List[str], Plan]:
    """The tree lines for this line budget, with the other options from args, and the plan."""
    plan = plan_root(scan.root, args.dirs_only, max_lines)
    open_folders(plan, args.dirs_only, max_lines, args.level)
    return render_tree(label, scan.root, plan, args.tokens), plan


def report_lines(scan: Scan, label: str, args: argparse.Namespace) -> List[str]:
    """Every output line: the tree, a blank line and the notes.

    When the line budget hid part of the tree, the last note is the full map
    line: how big the output of the same command with --max-lines 0 is. The
    budget hid something when that output's tree has more lines.
    """
    tree, plan = planned_tree(scan, label, args, args.max_lines)
    full_map = ""
    if args.max_lines and (plan.folded or plan.summed_up):   # else the full tree is the same
        full_tree, full_plan = planned_tree(scan, label, args, 0)
        if len(full_tree) > len(tree):   # not when only -L folded folders
            full_lines = full_tree + [""] + note_lines(scan, full_plan, args.tokens)
            full_map = full_map_text(full_lines, TOOL_NAME)
    return tree + [""] + note_lines(scan, plan, args.tokens, full_map)


def main(argv: Optional[Sequence[str]] = None) -> int:
    """Run the tool and return the exit code."""
    try:
        args = build_parser().parse_args(argv)
    except SystemExit as stop:  # argparse stops after --help (0) or bad usage (2)
        return stop.code if isinstance(stop.code, int) else 2
    problem = path_problem(args.path)
    if problem:
        print(f"error: {problem}", file=sys.stderr)
        return 1
    path = Path(os.path.abspath(args.path))
    try:
        scan = scan_folder(path, args.all, args.tokens, CHARS_PER_TOKEN)
    except (OSError, OverflowError) as error:
        print(f"error: {error}", file=sys.stderr)
        return 1
    lines = report_lines(scan, root_label(path), args)
    if not print_report("\n".join(lines)):
        return 1  # the reader closed the pipe early: stop quietly
    return 0


if __name__ == "__main__":
    use_utf8_console()
    sys.exit(main())
