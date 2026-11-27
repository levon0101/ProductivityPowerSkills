#!/usr/bin/env python3
"""Estimate how many tokens are in files and folders, offline.

Usage:
    python count_tokens.py [PATH ...] [--chars-per-token N] [--top N]
                           [--exclude GLOB] [--all] [--json]

Examples:
    python count_tokens.py                    # the current folder
    python count_tokens.py src README.md      # a folder and a file
    python count_tokens.py . --exclude "*.lock" --top 5
    python count_tokens.py . --json           # JSON for agents

Finding files: inside a git work tree the list comes from "git ls-files", so
.gitignore is respected; nested repos and submodules are reported as folders
not scanned. Otherwise the folder is walked and junk folders such as
node_modules, build and .venv are skipped. --all walks every folder except
.git, .hg and .svn. Binary files are skipped.

Estimate: ASCII characters / chars-per-token (default 3.0) plus other
characters / 1.5. A run of spaces or tabs counts as 1 character, and so does
CRLF. This is an offline estimate, not an exact tokenizer count.

The script only reads files; it never changes them.
Exit codes: 0 success, 1 runtime or input error, 2 bad usage.
"""

import argparse
import codecs
import fnmatch
import json
import math
import os
import re
import stat
import subprocess
import sys
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path
from typing import AbstractSet, Dict, Iterable, List, NamedTuple, Optional, Sequence, Set, Tuple

# Token ratios. Last reviewed: 2026-11-26.
# Anthropic's long-standing rule of thumb is about 3.5 English characters per
# token. Claude's newer tokenizer (since Opus 4.7, including the current
# Opus 5.5 and Sonnet 5.5) makes about 1.0x to 1.35x as many tokens for the
# same text, so 3.0 is a fair middle. Other alphabets, CJK and emoji split
# into more tokens, so non-ASCII characters get their own, smaller ratio.
# No tokenizer library on purpose: OpenAI tokenizers (tiktoken) undercount
# Claude tokens by about 15-20%.
CHARS_PER_TOKEN = 3.0
NON_ASCII_CHARS_PER_TOKEN = 1.5

DEFAULT_TOP = 10              # files and extensions shown in the report tables
SNIFF_BYTES = 8 * 1024        # bytes read to decide whether a file is text
PRINTABLE_THRESHOLD = 0.95    # share of printable bytes a non-UTF-8 text file needs
GIT_TIMEOUT_SECONDS = 30      # after this, give up on git and walk the folder

# Bytes read at a time while counting. Each read makes a new buffer of this
# size. A 1 MB buffer was slow to get on Windows (about 0.5 ms per small
# file); 64 KB is fast and still keeps memory small.
CHUNK_BYTES = 64 * 1024

# Files with these extensions are skipped as binary without being read.
BINARY_EXTENSIONS = frozenset({
    # images
    ".png", ".jpg", ".jpeg", ".gif", ".bmp", ".ico", ".webp", ".tif", ".tiff", ".psd", ".heic",
    # archives
    ".zip", ".gz", ".tgz", ".bz2", ".xz", ".7z", ".rar", ".tar", ".zst", ".jar", ".war", ".whl",
    # executables and libraries
    ".exe", ".dll", ".so", ".dylib", ".bin", ".o", ".a", ".lib", ".obj", ".class", ".pyc",
    ".pyo", ".wasm", ".pdb",
    # documents
    ".pdf", ".doc", ".docx", ".xls", ".xlsx", ".ppt", ".pptx", ".odt", ".ods", ".odp",
    # fonts
    ".ttf", ".otf", ".woff", ".woff2", ".eot",
    # audio and video
    ".mp3", ".wav", ".flac", ".ogg", ".m4a", ".aac", ".mp4", ".mov", ".avi", ".mkv", ".webm",
    # databases and data dumps
    ".db", ".sqlite", ".sqlite3", ".mdb", ".pkl", ".npy", ".npz", ".parquet",
    # disk images and installers
    ".iso", ".dmg", ".msi", ".apk",
})

# Version control folders: never scanned, not even with --all.
VCS_FOLDERS = frozenset({".git", ".hg", ".svn"})

# Folders the walk does not enter without --all: dependencies, build output,
# caches and editor settings. Only folders below a target are checked.
JUNK_FOLDERS = VCS_FOLDERS | frozenset({
    "node_modules", "__pycache__", ".venv", "venv", "dist", "build", "out", "target", "bin",
    "obj", ".idea", ".vs", ".gradle", ".next", ".nuxt", "coverage", ".cache", ".tox",
    ".mypy_cache", ".pytest_cache", ".ruff_cache", ".terraform",
})

# How a target was listed, as shown on its "Scanned:" line.
LISTING_LABELS = {
    "git": "git, follows .gitignore",
    "walk": "folder walk",
    "all": "all files, no filters",
    "file": "single file",
}

# Byte order marks and the codec that decodes them (the codec drops the mark).
# UTF-32 comes first: its little-endian mark starts with the UTF-16 one.
BOMS = (
    (codecs.BOM_UTF32_LE, "utf-32"),
    (codecs.BOM_UTF32_BE, "utf-32"),
    (codecs.BOM_UTF16_LE, "utf-16"),
    (codecs.BOM_UTF16_BE, "utf-16"),
    (codecs.BOM_UTF8, "utf-8-sig"),
)

# Bytes that are not printable: control bytes other than tab, LF, FF and CR, and DEL.
NON_PRINTABLE_BYTES = bytes(b for b in range(0x20) if b not in b"\t\n\x0c\r") + b"\x7f"

BLANKS = frozenset(" \t")
BLANK_RUN = re.compile(r"[ \t]{2,}")

HELP_EPILOG = """\
estimate:
  Per file: ASCII characters / N + other characters / 1.5, rounded.
  A run of spaces or tabs counts as 1 character, and so does CRLF.
  This is an offline estimate, not an exact tokenizer count.

finding files:
  In a git work tree the list comes from "git ls-files", so .gitignore is
  respected; nested repos and submodules are reported as folders not
  scanned. Otherwise the folder is walked and junk folders (node_modules,
  build, dist, .venv, __pycache__ and others) are skipped. Binary files are
  skipped by extension or by looking at their first 8 KB.

exit codes: 0 success, 1 runtime or input error, 2 bad usage
"""


@dataclass
class Target:
    """One PATH from the command line."""

    path: Path          # absolute, symlinks not resolved
    kind: str           # "file" or "folder"
    listing: str = ""   # "git", "walk", "all" or "file"; set while scanning


class Entry(NamedTuple):
    """One file found in a target."""

    path: str       # path to open
    rel: str        # path relative to the target, forward slashes
    is_link: bool   # a symlink, so its real path must be looked up


@dataclass
class Listing:
    """The files found for one target."""

    method: str             # "git", "walk", "all" or "file"
    entries: List[Entry]
    skipped_folders: Dict[str, int] = field(default_factory=Counter)
    unreadable: int = 0


@dataclass
class CountedFile:
    """A text file that was counted."""

    path: str        # display path, forward slashes
    tokens: int
    size: int        # bytes
    extension: str   # lowercase with the dot, or "" when there is none


@dataclass
class ScanResult:
    """Everything the report needs."""

    targets: List[Target]
    files: List[CountedFile] = field(default_factory=list)
    skipped: Dict[str, int] = field(
        default_factory=lambda: {"binary": 0, "unreadable": 0, "excluded": 0})
    skipped_folders: Dict[str, int] = field(default_factory=Counter)


# ---------------------------------------------------------------------------
# Command line
# ---------------------------------------------------------------------------

def positive_float(text: str) -> float:
    """argparse type: a finite number greater than 0."""
    try:
        value = float(text)
    except ValueError:
        raise argparse.ArgumentTypeError(f"not a number: {text}") from None
    if not (value > 0 and math.isfinite(value)):
        raise argparse.ArgumentTypeError(f"must be a number greater than 0: {text}")
    return value


def non_negative_int(text: str) -> int:
    """argparse type: a whole number of 0 or more."""
    try:
        value = int(text)
    except ValueError:
        raise argparse.ArgumentTypeError(f"not a whole number: {text}") from None
    if value < 0:
        raise argparse.ArgumentTypeError(f"must be 0 or more: {text}")
    return value


def build_parser() -> argparse.ArgumentParser:
    """Create the command line parser."""
    parser = argparse.ArgumentParser(
        prog="count_tokens.py",
        description="Estimate how many tokens are in files and folders, offline.",
        epilog=HELP_EPILOG,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument(
        "paths", nargs="*", metavar="PATH",
        help="files or folders to scan (default: the current folder)")
    parser.add_argument(
        "--chars-per-token", type=positive_float, default=CHARS_PER_TOKEN, metavar="N",
        help="characters per token for ASCII text (default: %(default)s)")
    parser.add_argument(
        "--top", type=non_negative_int, default=DEFAULT_TOP, metavar="N",
        help="show the N biggest files and the N biggest extensions, with the remaining "
             "extensions in one (other) row; 0 hides both tables (default: %(default)s)")
    parser.add_argument(
        "--exclude", action="append", metavar="GLOB",
        help="skip files when GLOB (fnmatch) matches the path relative to the folder, "
             "a leading folder path, or any single file or folder name; repeatable. "
             'Examples: "*.md", docs, src/legacy')
    parser.add_argument(
        "--all", action="store_true",
        help="scan every file: no .gitignore, no junk-folder list; "
             "only .git, .hg and .svn are skipped")
    parser.add_argument(
        "--json", action="store_true",
        help="print JSON for agents instead of the text report")
    return parser


def parse_targets(raw_paths: Sequence[str]) -> Tuple[List[Target], List[str]]:
    """Turn PATH arguments into targets. Returns (targets, error messages)."""
    targets: List[Target] = []
    problems: List[str] = []
    for raw in raw_paths or ["."]:
        if not raw or not os.path.exists(raw):
            problems.append(f"path not found: {raw or '(empty)'}")
            continue
        path = Path(os.path.abspath(raw))
        if path.is_dir():
            targets.append(Target(path, "folder"))
        elif path.is_file():
            targets.append(Target(path, "file", "file"))
        else:
            problems.append(f"not a file or folder: {raw}")
    return targets, problems


def clean_patterns(patterns: Optional[Sequence[str]]) -> List[str]:
    """Drop a trailing slash, so "docs/" works like "docs"."""
    return [pattern.rstrip("/\\") or pattern for pattern in patterns or []]


# ---------------------------------------------------------------------------
# Finding files
# ---------------------------------------------------------------------------

def git_ls_files(folder: Path) -> Optional[List[str]]:
    """List the files git sees in folder: tracked, plus untracked ones not ignored.

    Returns paths relative to folder, or None when git is missing, fails
    (not a repo, dubious ownership) or times out.
    """
    command = [
        "git", "-c", "core.fsmonitor=false", "-C", str(folder),
        "ls-files", "-z", "--cached", "--others", "--exclude-standard",
    ]
    try:
        result = subprocess.run(
            command, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL, timeout=GIT_TIMEOUT_SECONDS, check=False)
    except (OSError, subprocess.SubprocessError):
        return None
    if result.returncode != 0:
        return None
    names = (os.fsdecode(raw) for raw in result.stdout.split(b"\0") if raw)
    return list(dict.fromkeys(names))  # a merge conflict can list a path more than once


def git_listing(folder: Path, names: Iterable[str]) -> Listing:
    """Keep the git entries that are regular files on disk.

    A git entry that is a real folder is a nested repo or a submodule. Its
    files are not counted; the folder is reported as not scanned instead.
    """
    entries: List[Entry] = []
    skipped: Dict[str, int] = Counter()
    unreadable = 0
    for name in names:
        path = str(folder / name)
        try:
            mode = os.lstat(path).st_mode
            is_link = stat.S_ISLNK(mode)
            if is_link:
                mode = os.stat(path).st_mode
        except (FileNotFoundError, NotADirectoryError):
            continue  # deleted from disk, or a broken link
        except OSError:
            unreadable += 1
            continue
        if stat.S_ISREG(mode):
            entries.append(Entry(path, name, is_link))
        elif stat.S_ISDIR(mode) and not is_link:  # links to folders are skipped, as in the walk
            skipped[name.rstrip("/")] += 1  # an untracked nested repo ends with "/"
    return Listing("git", entries, skipped, unreadable)


def is_junction(entry: "os.DirEntry[str]") -> bool:
    """True for a Windows junction, a folder link that the walk does not follow."""
    if os.name != "nt":
        return False
    check = getattr(entry, "is_junction", None)  # Python 3.12 and newer
    if check is not None:
        return check()
    tag = getattr(entry.stat(follow_symlinks=False), "st_reparse_tag", 0)
    return tag == stat.IO_REPARSE_TAG_MOUNT_POINT


def walk_folder(root: Path, skip_names: AbstractSet[str], method: str) -> Listing:
    """Walk root without following folder links or entering skip_names folders."""
    entries: List[Entry] = []
    skipped: Dict[str, int] = Counter()
    unreadable = 0
    pending = [(str(root), "")]
    while pending:
        folder, rel_folder = pending.pop()
        try:
            with os.scandir(folder) as scan:
                children = list(scan)
        except OSError:
            unreadable += 1  # a folder we may not list
            continue
        for child in children:
            rel = f"{rel_folder}/{child.name}" if rel_folder else child.name
            try:
                if child.is_dir(follow_symlinks=False):
                    if child.name in skip_names:
                        skipped[child.name] += 1
                    elif not is_junction(child):
                        pending.append((child.path, rel))
                elif child.is_file():
                    entries.append(Entry(child.path, rel, child.is_symlink()))
            except OSError:
                unreadable += 1
    return Listing(method, entries, skipped, unreadable)


def list_target(target: Target, scan_all: bool) -> Listing:
    """Find the files of one target: git first, then the folder walk."""
    if target.kind == "file":
        return Listing("file", [Entry(str(target.path), target.path.name, True)])
    if scan_all:
        return walk_folder(target.path, VCS_FOLDERS, "all")
    names = git_ls_files(target.path)
    if names:
        return git_listing(target.path, names)
    return walk_folder(target.path, JUNK_FOLDERS, "walk")


def is_excluded(rel: str, patterns: Sequence[str]) -> bool:
    """True when a pattern matches the path, a leading folder path or any single name."""
    parts = rel.split("/")
    candidates = {rel}
    candidates.update("/".join(parts[:end]) for end in range(1, len(parts)))
    candidates.update(parts)
    return any(fnmatch.fnmatch(name, pattern) for pattern in patterns for name in candidates)


def extension_of(name: str) -> str:
    """Return the lowercase extension with its dot, or "" (".bashrc" has none)."""
    dot = name.rfind(".")
    if 0 < dot < len(name) - 1:
        return name[dot:].lower()
    return ""


def real_path_key(path: str) -> str:
    """Return the resolved path, in a form that compares equal for the same file."""
    try:
        return os.path.normcase(os.path.realpath(path))
    except (OSError, ValueError):
        return os.path.normcase(os.path.abspath(path))


def entry_key(folder_key: str, entry: Entry) -> str:
    """Return the resolved path of a file, used to count each file once.

    Neither git nor the walk goes through folder links, so a file that is not
    a link itself resolves to its folder's resolved path plus its relative
    path. Only links need the slower lookup.
    """
    if entry.is_link or not folder_key:
        return real_path_key(entry.path)
    return os.path.normcase(os.path.join(folder_key, entry.rel))


def display_base(path: Path, cwd: Path) -> str:
    """Return path relative to cwd when it is inside cwd, else the absolute path."""
    try:
        relative = path.relative_to(cwd).as_posix()
    except ValueError:
        return path.as_posix()
    return "" if relative == "." else relative


# ---------------------------------------------------------------------------
# Reading and counting
# ---------------------------------------------------------------------------

def is_utf8(data: bytes) -> bool:
    """True when data is valid UTF-8. A character cut off at the end is fine."""
    try:
        codecs.getincrementaldecoder("utf-8")().decode(data, final=False)
    except UnicodeDecodeError:
        return False
    return True


def printable_share(data: bytes) -> float:
    """Share of bytes that are printable (bytes 0x80-0xFF count as printable)."""
    non_printable = len(data) - len(data.translate(None, NON_PRINTABLE_BYTES))
    return 1.0 - non_printable / len(data)


def sniff_encoding(head: bytes) -> Optional[str]:
    """Decide from the first bytes of a file how to decode it. None means binary."""
    if not head:
        return "utf-8"  # an empty file is text with 0 tokens
    for bom, encoding in BOMS:
        if head.startswith(bom):
            return encoding
    if b"\0" in head:
        return None
    if is_utf8(head):
        return "utf-8"
    if printable_share(head) >= PRINTABLE_THRESHOLD:
        return "latin-1"  # an old code page such as cp1252: one character per byte
    return None


class CharCounter:
    """Count characters with the estimate rules, one piece of text at a time.

    A run of spaces and tabs counts as 1 character and CRLF counts as 1,
    also when the run or the CRLF is split between two pieces.
    """

    def __init__(self) -> None:
        self.chars = 0
        self.other_chars = 0   # characters outside ASCII
        self._last = ""        # last character of the previous piece

    def add(self, text: str) -> None:
        """Count one piece of decoded text."""
        if not text:
            return
        collapsed = BLANK_RUN.sub(" ", text)
        count = len(collapsed) - collapsed.count("\r\n")
        first = text[0]
        if (first in BLANKS and self._last in BLANKS) or (first == "\n" and self._last == "\r"):
            count -= 1  # continues a run or a CRLF from the previous piece
        self.chars += count
        if not text.isascii():
            self.other_chars += len(text) - len(text.encode("ascii", "ignore"))
        self._last = text[-1]

    @property
    def ascii_chars(self) -> int:
        """Counted characters inside ASCII."""
        return self.chars - self.other_chars


def measure_file(path: str, chunk_size: int = CHUNK_BYTES) -> Optional[Tuple[int, int, int]]:
    """Count the characters of a text file, reading it in chunks.

    Returns (ascii_chars, other_chars, size_in_bytes), or None when the file
    looks binary. Raises OSError when the file cannot be read.
    """
    with open(path, "rb") as stream:
        encoding = sniff_encoding(stream.read(SNIFF_BYTES))
        if encoding is None:
            return None
        stream.seek(0)
        decoder = codecs.getincrementaldecoder(encoding)(errors="replace")
        counter = CharCounter()
        size = 0
        while True:
            chunk = stream.read(chunk_size)
            if not chunk:
                break
            size += len(chunk)
            counter.add(decoder.decode(chunk))
        counter.add(decoder.decode(b"", final=True))
    return counter.ascii_chars, counter.other_chars, size


def estimate_tokens(ascii_chars: int, other_chars: int,
                    chars_per_token: float = CHARS_PER_TOKEN) -> int:
    """Turn character counts into whole tokens. Text with any character is at least 1."""
    raw = ascii_chars / chars_per_token + other_chars / NON_ASCII_CHARS_PER_TOKEN
    tokens = int(raw + 0.5)  # round half up
    if tokens == 0 and (ascii_chars or other_chars):
        return 1
    return tokens


def check_file(path: str, rel: str, extension: str, excludes: Sequence[str],
               chars_per_token: float) -> Tuple[str, int, int]:
    """Return (status, tokens, size). Status: text, excluded, binary or unreadable."""
    if excludes and is_excluded(rel, excludes):
        return "excluded", 0, 0
    if extension in BINARY_EXTENSIONS:
        return "binary", 0, 0
    try:
        measured = measure_file(path)
    except OSError:
        return "unreadable", 0, 0
    if measured is None:
        return "binary", 0, 0
    ascii_chars, other_chars, size = measured
    return "text", estimate_tokens(ascii_chars, other_chars, chars_per_token), size


def scan_targets(targets: List[Target], excludes: Sequence[str], scan_all: bool,
                 chars_per_token: float) -> ScanResult:
    """List, filter and count the files of every target. Each file counts once."""
    result = ScanResult(targets)
    seen: Set[str] = set()
    single_folder = len(targets) == 1 and targets[0].kind == "folder"
    cwd = Path.cwd()
    for target in targets:
        listing = list_target(target, scan_all)
        target.listing = listing.method
        result.skipped_folders.update(listing.skipped_folders)
        result.skipped["unreadable"] += listing.unreadable
        base = "" if single_folder else display_base(target.path, cwd)
        folder_key = real_path_key(str(target.path)) if target.kind == "folder" else ""
        for entry in listing.entries:
            key = entry_key(folder_key, entry)
            if key in seen:
                continue
            seen.add(key)
            if target.kind == "file":
                display = base
            else:
                display = f"{base}/{entry.rel}" if base else entry.rel
            extension = extension_of(entry.rel.rsplit("/", 1)[-1])
            status, tokens, size = check_file(entry.path, entry.rel, extension, excludes,
                                              chars_per_token)
            if status == "text":
                result.files.append(CountedFile(display, tokens, size, extension))
            else:
                result.skipped[status] += 1
    return result


# ---------------------------------------------------------------------------
# Report
# ---------------------------------------------------------------------------

def share(tokens: int, total: int) -> float:
    """Percent of the total, 1 decimal. 0.0 when the total is 0."""
    return round(100.0 * tokens / total, 1) if total else 0.0


def extension_rows(files: Sequence[CountedFile], total: int, limit: int) -> List[dict]:
    """Group files by extension: the `limit` biggest, then one (other) row for the rest."""
    if limit <= 0:
        return []
    groups: Dict[str, List[int]] = {}
    for item in files:
        group = groups.setdefault(item.extension or "(none)", [0, 0])
        group[0] += 1
        group[1] += item.tokens
    rows = sorted(groups.items(), key=lambda pair: (-pair[1][1], -pair[1][0], pair[0]))
    if len(rows) > limit:
        rest = [group for _, group in rows[limit:]]
        other = [sum(group[0] for group in rest), sum(group[1] for group in rest)]
        rows = rows[:limit] + [("(other)", other)]
    return [
        {"extension": name, "files": count, "tokens": tokens, "share_percent": share(tokens, total)}
        for name, (count, tokens) in rows
    ]


def estimate_note(chars_per_token: float) -> str:
    """One line that says how the numbers were made."""
    return (
        f"offline estimate at {chars_per_token!r} characters per token for ASCII text and "
        f"{NON_ASCII_CHARS_PER_TOKEN!r} for other characters; exact counts vary by model."
    )


def build_report(result: ScanResult, chars_per_token: float, top: int) -> dict:
    """Collect the numbers for the text report and the JSON output."""
    total = sum(item.tokens for item in result.files)
    ranked = sorted(result.files, key=lambda item: (-item.tokens, item.path))
    folders = sorted(result.skipped_folders.items(), key=lambda pair: (-pair[1], pair[0]))
    return {
        "estimated_tokens": total,
        "files_counted": len(result.files),
        "total_bytes": sum(item.size for item in result.files),
        "chars_per_token": chars_per_token,
        "non_ascii_chars_per_token": NON_ASCII_CHARS_PER_TOKEN,
        "targets": [
            {"path": target.path.as_posix(), "kind": target.kind, "listing": target.listing}
            for target in result.targets
        ],
        "skipped": dict(result.skipped),
        "skipped_folders": dict(folders),
        "top_files": [
            {"path": item.path, "tokens": item.tokens, "bytes": item.size,
             "share_percent": share(item.tokens, total)}
            for item in ranked[:top]
        ],
        "by_extension": extension_rows(result.files, total, top),
        "note": estimate_note(chars_per_token),
    }


def human_size(size: int) -> str:
    """Format a byte count, for example 380.2 KB."""
    if size < 1024:
        return f"{size} B"
    value = size / 1024
    for unit in ("KB", "MB", "GB"):
        if round(value, 1) < 1024:
            return f"{value:.1f} {unit}"
        value /= 1024
    return f"{value:,.1f} TB"


def format_table(headers: Sequence[str], rows: Sequence[Sequence[str]], align: str) -> List[str]:
    """Format rows as columns. `align` has one "<" (left) or ">" (right) per column."""
    widths = [max(len(row[col]) for row in [headers, *rows]) for col in range(len(headers))]
    lines = []
    for row in [headers, *rows]:
        cells = [cell.rjust(width) if side == ">" else cell.ljust(width)
                 for cell, width, side in zip(row, widths, align)]
        lines.append(("  " + "  ".join(cells)).rstrip())
    return lines


def format_text(report: dict) -> str:
    """Build the short text report."""
    skipped = report["skipped"]
    lines = [f"Estimated tokens: {report['estimated_tokens']:,}"]
    for target in report["targets"]:
        lines.append(f"Scanned: {target['path']} ({LISTING_LABELS[target['listing']]})")
    lines.append(
        f"Files counted: {report['files_counted']:,} ({human_size(report['total_bytes'])})")
    lines.append(f"Skipped: {skipped['binary']:,} binary, {skipped['unreadable']:,} unreadable, "
                 f"{skipped['excluded']:,} excluded")
    if report["skipped_folders"]:
        folders = ", ".join(f"{name} ({count:,})"
                            for name, count in report["skipped_folders"].items())
        lines.append(f"Folders not scanned: {folders}")
    if report["files_counted"] > 1 and report["top_files"]:
        lines += ["", "Top files by tokens:"]
        lines += format_table(
            ["tokens", "share", "path"],
            [[f"{row['tokens']:,}", f"{row['share_percent']:.1f}%", row["path"]]
             for row in report["top_files"]],
            ">><")
        lines += ["", "By extension:"]
        lines += format_table(
            ["extension", "files", "tokens", "share"],
            [[row["extension"], f"{row['files']:,}", f"{row['tokens']:,}",
              f"{row['share_percent']:.1f}%"] for row in report["by_extension"]],
            "<>>>")
    lines += ["", f"Note: {report['note']}"]
    return "\n".join(lines)


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------

def use_utf8_console() -> None:
    """Make stdout and stderr write UTF-8 and never fail on odd characters."""
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure is not None:
            try:
                reconfigure(encoding="utf-8", errors="replace")
            except (OSError, ValueError):
                pass


def main(argv: Optional[Sequence[str]] = None) -> int:
    """Run the tool and return the exit code."""
    try:
        args = build_parser().parse_args(argv)
    except SystemExit as stop:  # argparse stops after --help (0) or bad usage (2)
        return stop.code if isinstance(stop.code, int) else 2
    try:
        targets, problems = parse_targets(args.paths)
        for problem in problems:
            print(f"error: {problem}", file=sys.stderr)
        if problems:
            return 1
        result = scan_targets(targets, clean_patterns(args.exclude), args.all,
                              args.chars_per_token)
    except (OSError, OverflowError) as error:
        print(f"error: {error}", file=sys.stderr)
        return 1
    report = build_report(result, args.chars_per_token, args.top)
    print(json.dumps(report, indent=2) if args.json else format_text(report))
    return 0


if __name__ == "__main__":
    use_utf8_console()
    sys.exit(main())
