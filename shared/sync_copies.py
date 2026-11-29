#!/usr/bin/env python3
"""Copy shared/pps_shared into each skill that uses it, or check the copies.

Usage:
    python shared/sync_copies.py            # make every copy equal to the source
    python shared/sync_copies.py --check    # change nothing, list the differences

shared/pps_shared is the only place to edit the shared code. Each skill with a
.py file directly in skills/<name>/scripts that imports pps_shared carries a
copy in skills/<name>/scripts/pps_shared. With it, the skill folder works on
its own, also in AI tools that install only the skill folder. The copies are
committed, and a unit test fails while a copy differs from the source.

Without --check, missing and changed files are written and extra files are
deleted, so each copy equals the source byte for byte. One line is printed
per change. With --check, one line is printed per difference. __pycache__
folders and *.pyc files are ignored on both sides, and nothing outside the
copy folders is touched. The repo root is the folder above this script.

Exit codes: 0 success, 1 a copy differs (with --check) or a runtime error,
2 bad usage.
"""

import argparse
import ast
import os
import re
import sys
from pathlib import Path
from typing import Dict, List, Optional, Sequence

PACKAGE = "pps_shared"
SOURCE = Path("shared", PACKAGE)                # relative to the repo root
SYNC_COMMAND = "python shared/sync_copies.py"
IGNORED_FOLDERS = {"__pycache__"}
IGNORED_SUFFIXES = (".pyc",)
IMPORT_LINE = re.compile(r"^[ \t]*(?:import|from)[ \t]+pps_shared\b", re.MULTILINE)


def repo_root() -> Path:
    """The repo root: the folder above the folder that holds this script."""
    return Path(__file__).resolve().parent.parent


def imports_shared(script: Path) -> bool:
    """True when a Python file has "import pps_shared..." or "from pps_shared...".

    A file that does not parse (for example newer syntax) is searched line by line.
    """
    data = script.read_bytes()
    try:
        tree = ast.parse(data)
    except (SyntaxError, ValueError):
        return bool(IMPORT_LINE.search(data.decode("utf-8-sig", errors="replace")))
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            names = [alias.name for alias in node.names]
        elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
            names = [node.module]
        else:
            continue
        if any(name.split(".")[0] == PACKAGE for name in names):
            return True
    return False


def skills_using_shared(root: Path) -> List[str]:
    """Names of the skills with a .py file directly in scripts/ that imports pps_shared."""
    skills = root / "skills"
    if not skills.is_dir():
        return []
    found = []
    for skill in sorted(skills.iterdir(), key=lambda path: path.name):
        scripts = skill / "scripts"
        if scripts.is_dir() and any(imports_shared(path) for path in sorted(scripts.glob("*.py"))
                                    if path.is_file()):
            found.append(skill.name)
    return found


def copy_folder(root: Path, skill: str) -> Path:
    """Where a skill keeps its copy: skills/<name>/scripts/pps_shared."""
    return root / "skills" / skill / "scripts" / PACKAGE


def raise_error(error: OSError) -> None:
    """os.walk calls this for a folder it cannot list: stop instead of skipping it."""
    raise error


def read_tree(folder: Path) -> Dict[str, bytes]:
    """Every file under folder as {POSIX path relative to folder: bytes}.

    Skips __pycache__ folders and *.pyc files. Links to folders are not followed.
    """
    files = {}
    for dirpath, dirnames, filenames in os.walk(folder, onerror=raise_error):
        dirnames[:] = [name for name in dirnames if name not in IGNORED_FOLDERS]
        for name in filenames:
            if not name.endswith(IGNORED_SUFFIXES):
                path = Path(dirpath, name)
                files[path.relative_to(folder).as_posix()] = path.read_bytes()
    return files


def read_source(root: Path) -> Dict[str, bytes]:
    """The files of shared/pps_shared. Raises FileNotFoundError when it is missing."""
    source = root / SOURCE
    if not source.is_dir():
        raise FileNotFoundError(f"source folder not found: {source}")
    return read_tree(source)


def show(path: Path, root: Path) -> str:
    """A path relative to the repo root, with forward slashes, for messages."""
    return path.relative_to(root).as_posix()


def find_differences(root: Path, skills: Optional[List[str]] = None) -> List[str]:
    """One line per difference between the source and the copies. Changes nothing."""
    source = read_source(root)
    lines = []
    for skill in skills_using_shared(root) if skills is None else skills:
        folder = copy_folder(root, skill)
        if not folder.is_dir():
            lines.append(f"missing copy folder: {show(folder, root)}")
            continue
        copy = read_tree(folder)
        for rel in sorted(set(source) | set(copy)):
            if rel not in copy:
                kind = "missing file"
            elif rel not in source:
                kind = "extra file"
            elif copy[rel] != source[rel]:
                kind = "changed file"
            else:
                continue
            lines.append(f"{kind}: {show(folder / rel, root)}")
    return lines


def remove_empty_folders(folder: Path, top: Path) -> None:
    """Remove folder and then its parents while they are empty, up to (not including) top."""
    while folder != top:
        try:
            folder.rmdir()      # fails when the folder is not empty
        except OSError:
            return
        folder = folder.parent


def sync_copy(source: Dict[str, bytes], folder: Path, root: Path) -> List[str]:
    """Make one copy folder equal to the source. Returns one line per change."""
    copy = read_tree(folder) if folder.is_dir() else {}
    changes = []
    for rel in sorted(set(copy) - set(source)):
        path = folder / rel
        path.unlink()
        remove_empty_folders(path.parent, folder)
        changes.append(f"deleted: {show(path, root)}")
    for rel, data in sorted(source.items()):
        if copy.get(rel) != data:
            path = folder / rel
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(data)
            changes.append(f"{'updated' if rel in copy else 'added'}: {show(path, root)}")
    return changes


def sync(root: Path, skills: Optional[List[str]] = None) -> List[str]:
    """Make every copy equal to the source. Returns one line per change."""
    source = read_source(root)
    changes = []
    for skill in skills_using_shared(root) if skills is None else skills:
        changes += sync_copy(source, copy_folder(root, skill), root)
    return changes


def up_to_date_line(skills: List[str]) -> str:
    """The line printed when there is nothing to change."""
    if not skills:
        return f"No skill imports {PACKAGE}, so there are no copies."
    return f"All copies of shared/{PACKAGE} are up to date: {', '.join(skills)}."


def safe_console() -> None:
    """Never fail on characters the console cannot show (Windows code pages)."""
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure is not None:
            try:
                reconfigure(errors="replace")
            except (OSError, ValueError):
                pass


def main(argv: Optional[Sequence[str]] = None, root: Optional[Path] = None) -> int:
    """Run the command line and return the exit code. Tests pass a temp repo as root."""
    safe_console()
    parser = argparse.ArgumentParser(
        prog="sync_copies.py",
        description=f"Copy shared/{PACKAGE} into each skill whose scripts import it.")
    parser.add_argument("--check", action="store_true",
                        help="change nothing; list the differences and exit 1 if there are any")
    args = parser.parse_args(argv)
    root = repo_root() if root is None else root
    try:
        skills = skills_using_shared(root)
        lines = find_differences(root, skills) if args.check else sync(root, skills)
    except OSError as error:
        print(f"error: {error}", file=sys.stderr)
        return 1
    for line in lines:
        print(line)
    if not lines:
        print(up_to_date_line(skills))
    elif args.check:
        print(f"The copies are out of date. Run: {SYNC_COMMAND}")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
