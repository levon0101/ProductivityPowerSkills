"""Lay out a folder tree within a line budget, folding big folders.

Build the tree with add_file, choose the lines with plan_root and
open_folders, then write them with render_tree. The skill writes the text of
each line through a TreeText, so this module knows nothing about what a skill
shows on a line (token numbers, markers, C# types). It only reads names and
counts.

Layout rules: folders come before files, each sorted by name ignoring case. A
folder that holds only one folder, or (without dirs_only) only one file,
shares its line with it, for example "docs/guide.md". The root's lines come
first; those that do not fit are summed up on one "+N more folders" and one
"+N more files" line. Then folders open breadth-first while their lines fit;
a folder with more than MAX_FOLDER_ENTRIES lines stays folded. A budget of 0
means no limit.

The last note after the tree: when the line budget hid part of the tree,
full_map_text says how big the full output is (the same command with a
budget of 0) and what to run next. Otherwise hint_text points at the folders
that -L folded, if any.

Usage:
    from pps_shared.tree import (FileNode, FolderNode, TreeText, add_file, full_map_text,
                                 hint_text, open_folders, plan_root, render_tree, shown_rows)
    root = FolderNode("proj")
    add_file(root, "src/main.py", FileNode("main.py"))
    plan = plan_root(root, dirs_only=False, max_lines=200)
    open_folders(plan, dirs_only=False, max_lines=200, level_limit=None)
    text = TreeText(row=row_text, more_folders=more_folders_text, more_files=more_files_text)
    lines = render_tree("proj/ (1 file)", plan, text)
    for row, depth in shown_rows(plan):   # the same rows, in output order
        ...
    # The last note. Plan and render the same tree again with max_lines=0.
    # When that tree has more lines, the budget hid something: the last note
    # is the full map line, made from every line of that full output.
    last = full_map_text(full_lines, "dir-tree") if hidden else hint_text(plan, "dir-tree")
"""

from collections import deque
from dataclasses import dataclass, field
from pathlib import PurePath
from typing import Any, Callable, Dict, Iterator, List, Optional, Sequence, Tuple

from .tokens import CharCounter, estimate_tokens

DEFAULT_MAX_LINES = 200   # line budget for the tree; the notes after it do not count
MAX_FOLDER_ENTRIES = 40   # a folder with more lines than this stays folded (not with a budget of 0)
MAX_NOTE_FOLDERS = 10     # folder names shown on the "Folders not scanned" note
INDENT = "  "             # added per level

# Full map size limit. Last checked: 2026-12-01.
# Claude Code passes up to about 30,000 characters of one command's output to
# the model whole. Above that, it saves the output to a file, and the model
# sees only a 2 KB preview. The lower number leaves room, for example for
# CRLF line ends on Windows. A full map up to this size can be shown in one
# run; a bigger one is better read one folder at a time.
FULL_MAP_MAX_CHARS = 25_000

# Control characters, such as a newline in a file name, would break the layout.
_CONTROL_CHARS = {code: "?" for code in [*range(0x20), 0x7F]}


@dataclass
class FileNode:
    """A listed file."""

    name: str
    tokens: int = 0       # a number the folders add up, for example estimated tokens
    binary: bool = False
    data: Any = None      # what the skill read from the file, for example its C# types


@dataclass
class FolderNode:
    """A folder that holds at least one listed file, at any depth."""

    name: str
    folders: Dict[str, "FolderNode"] = field(default_factory=dict)
    files: List[FileNode] = field(default_factory=list)
    file_count: int = 0   # listed files below this folder, at any depth
    tokens: int = 0       # the sum of their tokens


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


@dataclass
class TreeText:
    """How a skill writes each kind of tree line. The plan decides which lines appear.

    Each function returns a line without its indent; render_tree adds the indent.
    """

    row: Callable[[Row], str]                      # a folder line or a file line
    more_folders: Callable[[Sequence[Row]], str]   # the "+N more folders" line for these rows
    more_files: Callable[[Sequence[Row]], str]     # the "+N more files" line for these rows
    # Lines under a file line, one indent step deeper, for example the file's
    # types. A line may start with INDENT steps of its own to go deeper still.
    # None: no lines under file lines.
    extra_lines: Optional[Callable[[Row], Sequence[str]]] = None


# ---------------------------------------------------------------------------
# Building the tree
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


# ---------------------------------------------------------------------------
# Rows: merging and order
# ---------------------------------------------------------------------------

def name_key(name: str) -> Tuple[str, str]:
    """Sort key: by name ignoring case, then by the exact name."""
    return name.casefold(), name


def chain_row(folder: FolderNode, dirs_only: bool) -> Row:
    """The line for a folder, joined with its only folder or (without dirs_only) its only file."""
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
    """Open folders breadth-first while their lines fit in the budget; fold the others.

    level_limit is the deepest level shown, where the root's lines are level 1,
    or None for no limit.
    """
    left = max_lines - 1 - plan.line_count()
    queue = deque((row, 1) for row in plan.folder_rows if row.folder is not None)
    while queue:
        row, level = queue.popleft()
        count = entry_count(row.folder, dirs_only)
        if count == 0:
            continue  # nothing to show (possible with dirs_only): a plain folder line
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
# Walking the shown rows and writing the lines
# ---------------------------------------------------------------------------

def walk_row(row: Row, depth: int) -> Iterator[Tuple[Row, int]]:
    """A row and, when its folder is open, every row below it, in output order, with depths."""
    stack = [(row, depth)]
    while stack:
        row, depth = stack.pop()
        yield row, depth
        if row.children:
            stack.extend((child, depth + 1) for child in reversed(row.children))


def shown_rows(plan: Plan) -> Iterator[Tuple[Row, int]]:
    """Every shown row in output order, with its depth; the root's rows are depth 1.

    The "+N more" lines are not rows, so they are left out. A skill can walk
    the file rows top to bottom and give a file extra lines while they fit in
    the budget that is left.
    """
    for row in plan.folder_rows + plan.file_rows:
        yield from walk_row(row, 1)


def row_lines(row: Row, depth: int, text: TreeText) -> List[str]:
    """A line and, when its folder is open, every line below it.

    With text.extra_lines, the skill's extra lines follow each file line.
    """
    lines = []
    for item, item_depth in walk_row(row, depth):
        indent = INDENT * item_depth
        lines.append(indent + text.row(item))
        if item.file is not None and text.extra_lines is not None:
            lines += [indent + INDENT + line for line in text.extra_lines(item)]
    return lines


def render_tree(root_line: str, plan: Plan, text: TreeText) -> List[str]:
    """All tree lines: the root line, then the root's lines with open folders below them.

    The plan decides which lines appear; the skill's TreeText writes them.
    """
    lines = [root_line]
    for row in plan.folder_rows:
        lines += row_lines(row, 1, text)
    if plan.more_folders:
        lines.append(INDENT + text.more_folders(plan.more_folders))
    for row in plan.file_rows:
        lines += row_lines(row, 1, text)
    if plan.more_files:
        lines.append(INDENT + text.more_files(plan.more_files))
    return lines


# ---------------------------------------------------------------------------
# Text parts that every tree skill writes the same way
# ---------------------------------------------------------------------------

def plural(count: int, word: str) -> str:
    """"1 file", "2 files", "1,234 files"."""
    return f"{count:,} {word}" + ("" if count == 1 else "s")


def display_name(name: str) -> str:
    """The name with control characters replaced by "?"."""
    return name.translate(_CONTROL_CHARS)


def root_label(path: PurePath) -> str:
    """The root folder's name with a slash, or the whole path for a drive root."""
    if path.name:
        return display_name(path.name) + "/"
    text = display_name(path.as_posix())
    return text if text.endswith("/") else text + "/"


def skipped_folders_text(skipped: Dict[str, int]) -> str:
    """"node_modules (3), .git (1)": most first, at most MAX_NOTE_FOLDERS names."""
    ranked = sorted(skipped.items(), key=lambda pair: (-pair[1], pair[0]))
    text = ", ".join(f"{display_name(name)} ({count:,})"
                     for name, count in ranked[:MAX_NOTE_FOLDERS])
    if len(ranked) > MAX_NOTE_FOLDERS:
        text += f", +{len(ranked) - MAX_NOTE_FOLDERS:,} more"
    return text


def left_out_text(counts: Sequence[Tuple[str, int]], skipped: Dict[str, int]) -> str:
    """"Not listed: 1 binary. Folders not scanned: node_modules (1).", or "" for nothing.

    counts holds (kind, count) pairs, such as ("binary", 1), in the order to
    show them; a count of 0 is left out. skipped maps folder names to how
    often they were skipped.
    """
    left_out = [f"{count:,} {kind}" for kind, count in counts if count]
    parts = []
    if left_out:
        parts.append(f"Not listed: {', '.join(left_out)}.")
    if skipped:
        parts.append(f"Folders not scanned: {skipped_folders_text(skipped)}.")
    return " ".join(parts)


def hint_text(plan: Plan, tool: str) -> str:
    """How to see inside a folded folder, or "" when no folder is folded.

    The skills use it only when the line budget hid nothing (otherwise the
    full map line takes its place), so the folded folders here are the ones
    that -L folded. tool is the skill's name, such as "dir-tree": the hint
    tells the user to run it on a folded folder.
    """
    if plan.folded:
        return f"To see inside a folded folder, run {tool} on that folder."
    return ""


def round_two_digits(count: int) -> int:
    """Round a count to 2 significant digits, half up: 149 -> 150, 3,456 -> 3,500.

    Counts under 100 stay as they are.
    """
    if count < 100:
        return count
    step = 10 ** (len(str(count)) - 2)
    return (count + step // 2) // step * step


def full_map_text(full_lines: Sequence[str], tool: str) -> str:
    """The note that tells how big the full map is and what to run next.

    full_lines is every line of the full output: what the same command prints
    with --max-lines 0 (the tree lines, the blank line and the notes). Tokens
    are token-calc's estimate of that text, rounded to 2 digits. When the text
    has at most FULL_MAP_MAX_CHARS characters, the note says to run again with
    --max-lines 0; otherwise it says to run tool, such as "dir-tree", on the
    folder that is needed.
    """
    text = "\n".join(full_lines) + "\n"
    counter = CharCounter()
    counter.add(text)
    tokens = round_two_digits(estimate_tokens(counter.ascii_chars, counter.other_chars))
    size = f"Full map: {plural(len(full_lines), 'line')}, about {tokens:,} tokens."
    if len(text) <= FULL_MAP_MAX_CHARS:
        return f"{size} To see it all, run again with --max-lines 0."
    return f"{size} Too big for one run: run {tool} on the folder you need."
