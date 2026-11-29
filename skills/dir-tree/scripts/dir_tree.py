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
import errno
import fnmatch
import os
import re
import sys
from collections import deque
from dataclasses import dataclass, field
from pathlib import Path, PurePath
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

from pps_shared.console import use_utf8_console  # noqa: E402  (needs the path set above)
from pps_shared.files import LISTING_LABELS, extension_of, list_folder  # noqa: E402
from pps_shared.tokens import CHARS_PER_TOKEN, check_file, file_kind  # noqa: E402

DEFAULT_MAX_LINES = 200   # line budget for the tree; the notes after it do not count
MAX_FOLDER_ENTRIES = 40   # a folder with more lines than this stays folded (not with --max-lines 0)
MAX_NOTE_FOLDERS = 10     # folder names shown on the "Folders not scanned" note
INDENT = "  "             # added per level
WINDOWS = os.name == "nt"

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
  [config] project or build file, [docs] docs, [tests] test folder.

finding files:
  In a git work tree the list comes from "git ls-files", so .gitignore is
  respected. Otherwise the folder is walked and junk folders (node_modules,
  build, dist, .venv, __pycache__ and others) are skipped. Binary files are
  listed only with -a.

exit codes: 0 success, 1 runtime or input error, 2 bad usage
"""

# Control characters, such as a newline in a file name, would break the layout.
_CONTROL_CHARS = {code: "?" for code in [*range(0x20), 0x7F]}


def compile_markers() -> List[Tuple[str, str, "re.Pattern[str]"]]:
    """Turn MARKER_RULES into (marker, kind, regex) with one regex per rule."""
    return [(marker, kind,
             re.compile("|".join(fnmatch.translate(pattern.casefold()) for pattern in patterns)))
            for marker, kind, patterns in MARKER_RULES]


_MARKERS = compile_markers()


@dataclass
class FileNode:
    """A listed file."""

    name: str
    tokens: int           # estimated tokens; 0 without --tokens
    binary: bool = False


@dataclass
class FolderNode:
    """A folder that holds at least one listed file, at any depth."""

    name: str
    folders: Dict[str, "FolderNode"] = field(default_factory=dict)
    files: List[FileNode] = field(default_factory=list)
    file_count: int = 0   # listed files below this folder, at any depth
    tokens: int = 0       # their estimated tokens; 0 without --tokens


@dataclass
class Scan:
    """The listed files of one folder, as a tree, and what was not listed."""

    root: FolderNode
    method: str           # "git", "walk" or "all"
    binary: int = 0       # binary files not listed
    unreadable: int = 0   # files and folders that could not be read
    skipped_folders: Dict[str, int] = field(default_factory=dict)


@dataclass
class Row:
    """One tree line below the root: a folder, a merged chain such as a/b/, or a file."""

    names: List[str]                         # joined with "/" on the line
    files: int                               # listed files on this line, at any depth
    tokens: int
    folder: Optional[FolderNode] = None      # folder lines: the folder that opens below
    file: Optional[FileNode] = None          # file lines: the file
    children: Optional[List["Row"]] = None   # the lines below, when the folder is open
    folded: bool = False


@dataclass
class Plan:
    """What the tree shows below the root line."""

    folder_rows: List[Row]      # root folder lines that are shown
    file_rows: List[Row]        # root file lines that are shown
    # Root lines that are not shown but summed up on one "+N more folders" or
    # "+N more files" line. Empty when there is no such line.
    more_folders: List[Row] = field(default_factory=list)
    more_files: List[Row] = field(default_factory=list)
    summed_up: bool = False     # some root lines are not shown
    folded: bool = False        # some folder is shown folded

    def line_count(self) -> int:
        """Lines below the root line, not counting the content of open folders."""
        return (len(self.folder_rows) + len(self.file_rows)
                + bool(self.more_folders) + bool(self.more_files))


# ---------------------------------------------------------------------------
# Command line
# ---------------------------------------------------------------------------

def whole_number(text: str, minimum: int) -> int:
    """Parse a whole number of at least `minimum`, or raise an argparse error."""
    try:
        value = int(text)
    except ValueError:
        raise argparse.ArgumentTypeError(f"not a whole number: {text}") from None
    if value < minimum:
        raise argparse.ArgumentTypeError(f"must be {minimum} or more: {text}")
    return value


def positive_int(text: str) -> int:
    """argparse type: a whole number of 1 or more."""
    return whole_number(text, 1)


def non_negative_int(text: str) -> int:
    """argparse type: a whole number of 0 or more."""
    return whole_number(text, 0)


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


def path_problem(raw: str) -> str:
    """Return an error message when PATH is not an existing folder, else ""."""
    if not raw or not os.path.exists(raw):
        return f"path not found: {raw or '(empty)'}"
    if not os.path.isdir(raw):
        return f"not a folder: {raw}"
    return ""


# ---------------------------------------------------------------------------
# Scanning (finding files and the estimate are in pps_shared)
# ---------------------------------------------------------------------------

def add_file(root: FolderNode, rel: str, item: FileNode) -> None:
    """Put a file into the tree, making its folders, and add it to each folder's totals."""
    folder = root
    folder.file_count += 1
    folder.tokens += item.tokens
    for part in rel.split("/")[:-1]:
        if not part:
            continue
        child = folder.folders.get(part)
        if child is None:
            child = folder.folders[part] = FolderNode(part)
        folder = child
        folder.file_count += 1
        folder.tokens += item.tokens
    folder.files.append(item)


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
# Rows: merging and order
# ---------------------------------------------------------------------------

def name_key(name: str) -> Tuple[str, str]:
    """Sort key: by name ignoring case, then by the exact name."""
    return name.casefold(), name


def chain_row(folder: FolderNode, dirs_only: bool) -> Row:
    """The line for a folder, joined with its only folder or (without -d) its only file."""
    names = [folder.name]
    files, tokens = folder.file_count, folder.tokens
    while True:
        if not folder.files and len(folder.folders) == 1:
            folder = next(iter(folder.folders.values()))
            names.append(folder.name)
        elif not dirs_only and not folder.folders and len(folder.files) == 1:
            item = folder.files[0]
            return Row(names + [item.name], files, tokens, file=item)
        else:
            return Row(names, files, tokens, folder=folder)


def child_rows(folder: FolderNode, dirs_only: bool) -> Tuple[List[Row], List[Row]]:
    """The lines under a folder as (folder lines, file lines), each sorted by name."""
    folder_rows = [chain_row(sub, dirs_only)
                   for sub in sorted(folder.folders.values(), key=lambda sub: name_key(sub.name))]
    if dirs_only:
        return folder_rows, []
    file_rows = [Row([item.name], 1, item.tokens, file=item)
                 for item in sorted(folder.files, key=lambda item: name_key(item.name))]
    return folder_rows, file_rows


def entry_count(folder: FolderNode, dirs_only: bool) -> int:
    """How many lines a folder shows when it is open."""
    return len(folder.folders) + (0 if dirs_only else len(folder.files))


# ---------------------------------------------------------------------------
# Line budget: what the root shows and which folders open
# ---------------------------------------------------------------------------

def split_root(folders: int, files: int, room: int) -> Tuple[int, int]:
    """How many root folder and file lines to show in `room` lines.

    Folders come first. Lines that are not shown are summed up in one
    "+N more folders" and one "+N more files" line, which also need room.
    A summary does not stand for one line only: that line is shown instead
    (with a budget under 3 lines this cannot always be kept).
    """
    if folders + files <= room:
        return folders, files
    if folders + min(files, 1) <= room:
        shown_folders = folders
    else:
        shown_folders = max(room - 1 - min(files, 1), 0)
    left = room - shown_folders - (shown_folders < folders)
    shown_files = files if files <= left else max(left - 1, 0)
    return shown_folders, shown_files


def plan_root(root: FolderNode, dirs_only: bool, max_lines: int) -> Plan:
    """Choose the root lines to show; the root itself is always open."""
    folder_rows, file_rows = child_rows(root, dirs_only)
    shown_folders, shown_files = len(folder_rows), len(file_rows)
    if max_lines:
        shown_folders, shown_files = split_root(shown_folders, shown_files, max_lines - 1)
    hidden_folders, hidden_files = folder_rows[shown_folders:], file_rows[shown_files:]
    plan = Plan(folder_rows[:shown_folders], file_rows[:shown_files],
                summed_up=bool(hidden_folders or hidden_files))
    room = max_lines - 1 - plan.line_count()
    if hidden_folders and room > 0:   # room is short only with a budget under 3 lines
        plan.more_folders = hidden_folders
        room -= 1
    if hidden_files and room > 0:
        plan.more_files = hidden_files
    return plan


def open_folders(plan: Plan, dirs_only: bool, max_lines: int, level_limit: Optional[int]) -> None:
    """Open folders breadth-first while their lines fit in the budget; fold the others."""
    left = max_lines - 1 - plan.line_count()
    queue = deque((row, 1) for row in plan.folder_rows if row.folder is not None)
    while queue:
        row, level = queue.popleft()
        count = entry_count(row.folder, dirs_only)
        if count == 0:
            continue  # nothing to show (possible with -d): a plain folder line
        too_deep = level_limit is not None and level >= level_limit
        too_big = max_lines > 0 and (count > MAX_FOLDER_ENTRIES or count > left)
        if too_deep or too_big:
            row.folded = plan.folded = True
            continue
        sub_folders, sub_files = child_rows(row.folder, dirs_only)
        row.children = sub_folders + sub_files
        left -= count
        queue.extend((child, level + 1) for child in sub_folders if child.folder is not None)


# ---------------------------------------------------------------------------
# Text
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


def plural(count: int, word: str) -> str:
    """"1 file", "2 files", "1,234 files"."""
    return f"{count:,} {word}" + ("" if count == 1 else "s")


def display_name(name: str) -> str:
    """The name with control characters replaced by "?"."""
    return name.translate(_CONTROL_CHARS)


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


def root_label(path: PurePath) -> str:
    """The root folder's name with a slash, or the whole path for a drive root."""
    if path.name:
        return display_name(path.name) + "/"
    text = display_name(path.as_posix())
    return text if text.endswith("/") else text + "/"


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


def row_lines(row: Row, depth: int, tokens: bool) -> List[str]:
    """A line and, when its folder is open, every line below it."""
    lines = []
    stack = [(row, depth)]
    while stack:
        row, depth = stack.pop()
        lines.append(INDENT * depth + row_text(row, tokens))
        if row.children:
            stack.extend((child, depth + 1) for child in reversed(row.children))
    return lines


def render_tree(label: str, root: FolderNode, plan: Plan, tokens: bool) -> List[str]:
    """All tree lines: the root line, then the root's lines with open folders below them.

    The plan decides which lines appear; `tokens` only adds the token numbers.
    """
    lines = [root_text(label, root, tokens)]
    for row in plan.folder_rows:
        lines += row_lines(row, 1, tokens)
    if plan.more_folders:
        lines.append(INDENT + more_folders_text(plan.more_folders, tokens))
    for row in plan.file_rows:
        lines += row_lines(row, 1, tokens)
    if plan.more_files:
        lines.append(INDENT + more_files_text(plan.more_files, tokens))
    return lines


def skipped_folders_text(skipped: Dict[str, int]) -> str:
    """"node_modules (3), .git (1)": most first, at most MAX_NOTE_FOLDERS names."""
    ranked = sorted(skipped.items(), key=lambda pair: (-pair[1], pair[0]))
    text = ", ".join(f"{display_name(name)} ({count:,})"
                     for name, count in ranked[:MAX_NOTE_FOLDERS])
    if len(ranked) > MAX_NOTE_FOLDERS:
        text += f", +{len(ranked) - MAX_NOTE_FOLDERS:,} more"
    return text


def hint_text(plan: Plan) -> str:
    """How to see what is folded or summed up, or "" when nothing is hidden."""
    folded = "To see inside a folded folder, run dir-tree on that folder"
    if plan.folded and plan.summed_up:
        return f'{folded}; to see what "+N more" hides, raise --max-lines.'
    if plan.folded:
        return f"{folded}."
    if plan.summed_up:
        return 'To see what "+N more" hides, raise --max-lines (0 means no limit).'
    return ""


def note_lines(scan: Scan, plan: Plan, tokens: bool) -> List[str]:
    """The notes after the tree: how files were listed, what was left out, hints."""
    label = LISTING_LABELS.get(scan.method, scan.method)
    listing = f"Listing: {label}."
    if tokens:
        listing += (f" ~ = estimated tokens (offline, about {CHARS_PER_TOKEN!r} characters "
                    "per token).")
    lines = [listing]
    left_out = [f"{count:,} {kind}" for kind, count
                in (("binary", scan.binary), ("unreadable", scan.unreadable)) if count]
    parts = []
    if left_out:
        parts.append(f"Not listed: {', '.join(left_out)}.")
    if scan.skipped_folders:
        parts.append(f"Folders not scanned: {skipped_folders_text(scan.skipped_folders)}.")
    if parts:
        lines.append(" ".join(parts))
    hint = hint_text(plan)
    if hint:
        lines.append(hint)
    return lines


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------

def point_stdout_at_devnull() -> None:
    """Point the stdout file descriptor at os.devnull; do nothing if stdout has none."""
    try:
        target = sys.stdout.fileno()
        devnull = os.open(os.devnull, os.O_WRONLY)
    except (AttributeError, OSError, ValueError):
        return  # stdout is not a real file (for example in tests)
    try:
        os.dup2(devnull, target)
    except OSError:
        pass
    finally:
        os.close(devnull)


def is_closed_pipe(error: OSError) -> bool:
    """True when a write failed because the reader closed the pipe.

    Windows raises OSError EINVAL, not BrokenPipeError, when the reader was
    gone before the write (CPython's subprocess module checks the same).
    """
    return isinstance(error, BrokenPipeError) or (WINDOWS and error.errno == errno.EINVAL)


def print_report(text: str) -> bool:
    """Print and flush the text. Return False when the reader closed the pipe early.

    A reader such as "head -2" can close the pipe before all text is written.
    Then the rest of stdout goes to os.devnull, so the flush Python makes on
    exit does not fail again with an "Exception ignored" message.
    """
    try:
        print(text, flush=True)
    except OSError as error:
        if not is_closed_pipe(error):
            raise
        point_stdout_at_devnull()
        return False
    return True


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
    plan = plan_root(scan.root, args.dirs_only, args.max_lines)
    open_folders(plan, args.dirs_only, args.max_lines, args.level)
    lines = (render_tree(root_label(path), scan.root, plan, args.tokens) + [""]
             + note_lines(scan, plan, args.tokens))
    if not print_report("\n".join(lines)):
        return 1  # the reader closed the pipe early: stop quietly
    return 0


if __name__ == "__main__":
    use_utf8_console()
    sys.exit(main())
