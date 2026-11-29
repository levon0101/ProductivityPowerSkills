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
import json
import math
import os
import sys
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List, Optional, Sequence, Set, Tuple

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
from pps_shared.files import (  # noqa: E402
    LISTING_LABELS, Entry, Listing, extension_of, list_folder)
from pps_shared.tokens import CHARS_PER_TOKEN, NON_ASCII_CHARS_PER_TOKEN, check_file  # noqa: E402

DEFAULT_TOP = 10              # files and extensions shown in the report tables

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
# Finding files (the finder itself is in pps_shared.files)
# ---------------------------------------------------------------------------

def list_target(target: Target, scan_all: bool) -> Listing:
    """Find the files of one target: git first, then the folder walk."""
    if target.kind == "file":
        return Listing("file", [Entry(str(target.path), target.path.name, True)])
    return list_folder(target.path, scan_all)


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
# Counting (reading and the estimate are in pps_shared.tokens)
# ---------------------------------------------------------------------------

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
