---
name: dir-tree
description: Show a project's folder and file tree (the project structure) in a short form, with file counts per folder. Can add estimated tokens per file and folder on request. Follows .gitignore, skips build, dependency and binary files, folds big folders, and marks entry points, config files, docs and test folders. Use when starting work in an unfamiliar project or repo, planning where a new feature goes, analyzing or reviewing a codebase, or when the user asks for the project structure, a file tree, or where files are.
compatibility: Requires Python 3.9 or later.
allowed-tools: Bash(python "${CLAUDE_SKILL_DIR}/scripts/dir_tree.py" *), Bash(python3 "${CLAUDE_SKILL_DIR}/scripts/dir_tree.py" *), Bash(py "${CLAUDE_SKILL_DIR}/scripts/dir_tree.py" *)
---

# Folder tree

A bundled script prints a short map of one folder: its folders with their file counts, its files, and markers on key files and folders. With `--tokens`, it also shows estimated tokens. It works offline, needs no API key, and only reads files.

## Run it

```bash
python "${CLAUDE_SKILL_DIR}/scripts/dir_tree.py" "<folder>"
```

- Claude Code fills in this skill's folder in these commands. In other tools, replace the placeholder that starts with `$` with the path of the folder that holds this SKILL.md.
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
| `-d` | Folders only, no file lines. File counts (and tokens, with `--tokens`) stay the same. |
| `-a` | List every file, binary ones too: no .gitignore and no skipped folders. Only .git, .hg and .svn stay skipped. |
| `--max-lines N` | Line budget for the tree (default 200, 0 = no limit). Big folders are folded to stay within it. The notes at the end do not count. |
| `--tokens` | Add estimated tokens to each folder and file line. Slower on big folders, because it reads every listed file in full. |

## How to read the output

- The first line is the mapped folder (the top folder) with its file count, for example `proj/ (21 files)`.
- Each indent step means "inside the folder above".
- `a/b/` is one line for a folder `a` that holds only the folder `b`. `docs/guide.md` is one line for a folder `docs` that holds only that file.
- `src/ (12 files)`: the number of listed files below that folder, at any depth. `main.py` is one file. `[binary]` (only with `-a`) is a binary file.
- `folded`: the content is not shown, only the totals. A folder is folded when its lines do not fit in the budget, when it holds more than 40 entries, or at the `-L` limit. With `--max-lines 0`, only `-L` folds.
- `+N more folders (M files)` and `+N more files`: lines of the top folder that did not fit in the budget.
- Markers come from names only. A joined line gets the markers of all its parts.
  - `[entry]`: an entry point, such as main.py, app.py, Program.cs or index.js.
  - `[config]`: a project or build file, such as package.json, pyproject.toml, *.csproj or Dockerfile.
  - `[docs]`: a docs file (README, CLAUDE.md, AGENTS.md, CONTRIBUTING, CHANGELOG) or a docs folder (docs, doc, documentation).
  - `[tests]`: a test folder (test, tests, `__tests__`, or a name that ends in .Tests or .Test).
- The notes after the tree:
  - `Listing:` how files were found. `git, follows .gitignore` in a git repo; `folder walk` outside git, which skips node_modules, build, dist, .venv, `__pycache__` and similar folders; `all files, no filters` with `-a`.
  - `Not listed:` binary files and unreadable files or folders that were left out.
  - `Folders not scanned:` skipped folders and how many of each, for example build or dependency folders in a folder walk, nested git repos, or .git with `-a`.
  - `Full map: N lines, about T tokens.`: the line budget hid part of the tree. N and T are the size of what the same command prints with `--max-lines 0`. When you need the hidden part: if the line says `run again with --max-lines 0`, do that and keep the other options; if it says `Too big for one run` (over 25,000 characters, more than Claude Code can safely pass to the model in full), run dir-tree on the folder you need.
  - Without a `Full map` line, `To see inside a folded folder, ...` means that only `-L` folded folders, so `--max-lines 0` would not show more.

With `--tokens`, the lines also show estimated tokens (`~T`):

- `proj/ (21 files, ~51k tokens)` and `src/ (12 files, ~30k)`: the tokens of all listed files below the folder. `main.py ~300`: the tokens of one file. `+N more files (~T)`: the tokens of the files not shown.
- A `[binary]` file has no estimate.
- The first note line also says `~ = estimated tokens`.

## When to add --tokens

- Add `--tokens` when you need to know which files are big or costly to read before you read them, or when the user asks about size, tokens, or what fits in context.
- It is slower on big folders, because it reads every listed file in full. Without it, the script reads only the start of each file, to tell text from binary.
- A file with a big number, for example `~50k`, is costly to read whole. Search it, or read only a part of it.

## Tips

- In an unfamiliar project, run it first. Then read only the files you need.
- To see inside one folded folder, run it on that folder, for example `"src/api"`. Run it again on the whole folder with `--max-lines 0` only when the `Full map` line suggests it.
- For a quick look at a big repo, use `-d` or `-L 2`.
- `-a` also shows ignored files, build and dependency folders, and binary files. It can be slow on big folders.
- Do not pipe the output into `head` or `tail`. Use `-L` or `--max-lines` instead.
- The map is built fresh on every run, and nothing is saved. After files change, run it again.

## How to answer

- When the user types `/dir-tree` or asks to see the tree, show the tree as printed, in a code block. When the user asks about the structure in words, give a short summary instead: the main folders, what they hold, and the key files.
- When you run it for your own work, do not paste it. Use it to choose what to read.

## Limits

- Token numbers (only with `--tokens`) are offline estimates (about 3 characters per token). Real counts depend on the model and the content.
- Only text files are listed, unless you use `-a`.
- Folders with no listed files are not shown: empty folders, and without `-a`, folders with only binary files.
- A link to a file is listed like a normal file. Links to folders are not followed.

## Errors

- Exit 1 with "error: path not found" or "error: not a folder": check the path and run again.
- Exit 1 with "error: shared code not found": the skill folder is incomplete. Install the whole skill folder again.
- Exit 2 means a bad option, for example `-L 0` or two folders. Check the options above.
