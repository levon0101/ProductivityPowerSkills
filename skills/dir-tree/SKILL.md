---
name: dir-tree
description: Show a project's folder and file tree (the project structure) in a short form, with estimated tokens. Follows .gitignore, skips build, dependency and binary files, folds big folders, and marks entry points, config files, docs and test folders. Use when starting work in an unfamiliar project or repo, planning where a new feature goes, analyzing or reviewing a codebase, or when the user asks for the project structure, a file tree, or where files are.
allowed-tools: Bash(python "${CLAUDE_SKILL_DIR}/scripts/dir_tree.py" *), Bash(python3 "${CLAUDE_SKILL_DIR}/scripts/dir_tree.py" *), Bash(py "${CLAUDE_SKILL_DIR}/scripts/dir_tree.py" *)
---

# Folder tree

A bundled script prints a short map of one folder: its folders and files, the estimated tokens of each, and markers on key files and folders. It works offline, needs no API key, and only reads files.

## Run it

```bash
python "${CLAUDE_SKILL_DIR}/scripts/dir_tree.py" "<folder>"
```

- Keep the double quotes around the script path. They matter on Windows.
- If the user gives no folder, pass `.` (the current working folder).
- Pass the user's options through. For example, for `/dir-tree src -L 2`, run `python "${CLAUDE_SKILL_DIR}/scripts/dir_tree.py" "src" -L 2`.
- It maps one folder per run. For two folders, run it twice.
- If `python` is not found or prints "Python was not found" (the Microsoft Store message on Windows), run the same command with `py` (Windows) or `python3` (macOS, Linux):

```bash
py "${CLAUDE_SKILL_DIR}/scripts/dir_tree.py" "<folder>"
python3 "${CLAUDE_SKILL_DIR}/scripts/dir_tree.py" "<folder>"
```

## Options

| Option | What it does |
|---|---|
| `-L N` | Show at most N levels. The entries of the mapped folder are level 1. Folders at the last level are folded. |
| `-d` | Folders only, no file lines. File counts and tokens stay the same. |
| `-a` | List every file, binary ones too: no .gitignore and no skipped folders. Only .git, .hg and .svn stay skipped. |
| `--max-lines N` | Line budget for the tree (default 200, 0 = no limit). Big folders are folded to stay within it. The notes at the end do not count. |

## How to read the output

- The first line is the mapped folder (the top folder) with its totals, for example `proj/ (21 files, ~51k tokens)`.
- Each indent step means "inside the folder above".
- `a/b/` is one line for a folder `a` that holds only the folder `b`. `docs/guide.md` is one line for a folder `docs` that holds only that file.
- `src/ (12 files, ~30k)`: the listed files below that folder, at any depth, and their estimated tokens. `main.py ~300` is one file and its tokens. `[binary]` (only with `-a`) is a binary file, with no token estimate.
- `folded`: the content is not shown, only the totals. A folder is folded when its lines do not fit in the budget, when it holds more than 40 entries, or at the `-L` limit. With `--max-lines 0`, only `-L` folds.
- `+N more folders (...)` and `+N more files (...)`: lines of the top folder that did not fit in the budget, with their totals.
- Markers come from names only. A joined line gets the markers of all its parts.
  - `[entry]`: an entry point, such as main.py, app.py, Program.cs or index.js.
  - `[config]`: a project or build file, such as package.json, pyproject.toml, *.csproj or Dockerfile.
  - `[docs]`: a docs file (README, CLAUDE.md, AGENTS.md, CONTRIBUTING, CHANGELOG) or a docs folder (docs, doc, documentation).
  - `[tests]`: a test folder (test, tests, `__tests__`, or a name that ends in .Tests or .Test).
- The notes after the tree:
  - `Listing:` how files were found. `git, follows .gitignore` in a git repo; `folder walk` outside git, which skips node_modules, build, dist, .venv, `__pycache__` and similar folders; `all files, no filters` with `-a`.
  - `Not listed:` binary files and unreadable files or folders that were left out.
  - `Folders not scanned:` skipped folders and how many of each, for example build or dependency folders in a folder walk, nested git repos, or .git with `-a`.
  - A last line says how to see what is folded or summed up, when something is.

## Tips

- In an unfamiliar project, run it first. Then read only the files you need.
- To see inside a folded folder, run it on that folder, for example `"src/api"`. This is better than raising `--max-lines` for the whole repo.
- For a quick look at a big repo, use `-d` or `-L 2`.
- A file with a big number, for example `~50k`, is costly to read whole. Search it, or read only a part of it.
- `-a` also shows ignored files, build and dependency folders, and binary files. It can be slow on big folders.
- Do not pipe the output into `head` or `tail`. Use `-L` or `--max-lines` instead.
- The map is built fresh on every run, and nothing is saved. After files change, run it again.

## How to answer

- When the user types `/dir-tree` or asks to see the tree, show the tree as printed, in a code block. When the user asks about the structure in words, give a short summary instead: the main folders, what they hold, and the key files.
- When you run it for your own work, do not paste it. Use it to choose what to read.

## Limits

- Token numbers are offline estimates (about 3 characters per token). Real counts depend on the model and the content.
- Only text files are listed, unless you use `-a`.
- Folders with no listed files are not shown: empty folders, and without `-a`, folders with only binary files.
- A link to a file is listed like a normal file. Links to folders are not followed.

## Errors

- Exit 1 with "error: path not found" or "error: not a folder": check the path and run again.
- Exit 1 with "error: shared code not found": the plugin folder is incomplete. Reinstall the whole plugin.
- Exit 2 means a bad option, for example `-L 0` or two folders. Check the options above.
