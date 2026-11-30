"""Find the files of a folder: git first, then a folder walk.

Inside a git work tree the list comes from "git ls-files", so .gitignore is
respected; nested repos and submodules are reported as folders not scanned.
Otherwise the folder is walked and junk folders such as node_modules, build
and .venv are skipped. Neither git nor the walk goes through folder links.

Usage:
    from pps_shared.files import list_folder, path_problem
    problem = path_problem(raw_path)   # "" when it is an existing folder
    listing = list_folder(Path("."), scan_all=False)
    for entry in listing.entries:
        print(entry.rel)
"""

import fnmatch
import os
import stat
import subprocess
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path
from typing import AbstractSet, Dict, Iterable, List, NamedTuple, Optional, Sequence

GIT_TIMEOUT_SECONDS = 30      # after this, give up on git and walk the folder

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


def path_problem(raw: str) -> str:
    """Return an error message when a PATH from the command line is not an existing folder.

    Returns "" for an existing folder.
    """
    if not raw or not os.path.exists(raw):
        return f"path not found: {raw or '(empty)'}"
    if not os.path.isdir(raw):
        return f"not a folder: {raw}"
    return ""


def list_folder(folder: Path, scan_all: bool) -> Listing:
    """Find the files of one folder: git first, then the folder walk.

    With scan_all, walk every folder except .git, .hg and .svn, and do not ask git.
    """
    if scan_all:
        return walk_folder(folder, VCS_FOLDERS, "all")
    names = git_ls_files(folder)
    if names:
        return git_listing(folder, names)
    return walk_folder(folder, JUNK_FOLDERS, "walk")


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
