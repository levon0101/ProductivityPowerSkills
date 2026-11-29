---
name: token-calc
description: Estimate how many tokens are in a file, a folder or a whole repo, offline and with no API key. Counts text files only (code, docs, config), follows .gitignore, skips binary files and build or dependency folders, and reports the total, the biggest files and the tokens per file type. Use when the user asks how many tokens a file, folder, project or repo has, whether some files fit in a context window, or which files or file types use the most tokens.
compatibility: Requires Python 3.9 or later.
allowed-tools: Bash(python "${CLAUDE_SKILL_DIR}/scripts/count_tokens.py" *), Bash(python3 "${CLAUDE_SKILL_DIR}/scripts/count_tokens.py" *), Bash(py "${CLAUDE_SKILL_DIR}/scripts/count_tokens.py" *)
---

# Token calculator

A bundled script estimates the tokens in files and folders. It works offline, needs no API key, and only reads files.

## Run it

```bash
python "${CLAUDE_SKILL_DIR}/scripts/count_tokens.py" "<path>"
```

- Claude Code fills in this skill's folder in these commands. In other tools, replace the placeholder that starts with `$` with the path of the folder that holds this SKILL.md.
- Keep the double quotes around the script path. They matter on Windows.
- You can pass several files or folders, for example: `python "${CLAUDE_SKILL_DIR}/scripts/count_tokens.py" docs README.md`
- For "this folder", "this repo" or "this project", pass `.` (the current working folder).
- If `python` is not found or prints "Python was not found" (the Microsoft Store message on Windows), run the same command with `py` (Windows) or `python3` (macOS, Linux):

```bash
py "${CLAUDE_SKILL_DIR}/scripts/count_tokens.py" "<path>"
python3 "${CLAUDE_SKILL_DIR}/scripts/count_tokens.py" "<path>"
```

## Options

| Option | What it does |
|---|---|
| `--exclude GLOB` | Skip files whose path, folder or name matches GLOB, for example `"*.lock"` or `docs`. Repeat it for more patterns. |
| `--all` | Count every file: no .gitignore and no skipped folders. Only .git, .hg and .svn stay skipped. |
| `--top N` | Show the N biggest files and file types (default 10). The other file types go in one "(other)" row. |
| `--chars-per-token N` | Characters per token for ASCII text (default 3.0). Change it only if the user asks. |
| `--json` | Print JSON instead of the text report. |

## Tips

- Answer from the default text report. It is short. Use `--json` only when you must process the numbers further; the JSON is about 3 times longer.
- For one file type, read its row in the "By extension" table. If it is folded into "(other)", run again with a bigger `--top`, for example `--top 30`.
- Use `--all` to include files that .gitignore ignores or that sit in node_modules, build and similar folders.
- Use `--exclude` to skip lock files or generated files: `python "${CLAUDE_SKILL_DIR}/scripts/count_tokens.py" . --exclude "*.lock" --exclude "*.min.js"`
- Pass files or folders as paths, not quoted glob patterns such as `"*.md"`.
- To count a folder listed under "Folders not scanned", pass that folder as a path.

## How to answer

1. Lead with the total, rounded, for example "about 21,000 tokens".
2. Say it is an offline estimate: about 3 characters per token, and real counts depend on the model and the content.
3. Mention what was not counted when it matters: binary or unreadable files (the "Skipped:" line), files that .gitignore ignores (when "Scanned:" says "follows .gitignore"), and anything under "Folders not scanned".
4. Name the biggest files when the user asks what is big, or when it helps.
5. For "does it fit in my context window", compare the total with the window size the user gives, or the one for their model. If you do not know it, ask. Leave a margin: the count is an estimate, and the window also holds the conversation and the reply.
6. Do not paste the whole report unless the user asks.

## Limits

- It is an estimate, not an exact count. An exact count needs Anthropic's token counting API, which this skill does not use.
- It does not estimate cost.

## Errors

- Exit 1 usually means a wrong path (the script prints "error: path not found"). Check the path and run again.
- Exit 1 with "error: shared code not found": the skill folder is incomplete. Install the whole skill folder again.
- Exit 2 means a bad option. Check the options above.
