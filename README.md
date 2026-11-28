# ProductivityPowerSkills

A Claude Code plugin with small, ready-to-use skills that save time and tokens for people who work with AI agents. Install it once, and Claude uses each skill when your request needs it.

## Skills

### token-calc

Estimates how many tokens are in a file, a folder or a whole repo. It counts text files only, follows `.gitignore`, and skips binary files and build or dependency folders. It reports the total, the biggest files and the tokens per file type.

Example prompts:

- "How many tokens are in this folder?"
- "Which files in this repo use the most tokens?"
- "Do the files in docs fit in my context window?"

You can also call it directly by typing `/token-calc <path>`, or the full name `/productivity-power-skills:token-calc <path>`. For example, `/token-calc .` counts the current folder.

The numbers are an offline estimate (about 3 characters per token), not an exact count. Real counts depend on the model.

### dir-tree

Shows a project's folder and file tree in a short form, with the number of files in each folder. With `--tokens`, it also shows estimated tokens for each folder and file. It follows `.gitignore`, skips build, dependency and binary files, folds big folders, and marks entry points, config files, docs and test folders. Claude can also use it by itself when it starts work in a project, to choose which files to read.

Example prompts:

- "Show me the structure of this project."
- "Where should a new API endpoint go in this repo?"
- "Where are the tests in this codebase?"

You can also call it directly by typing `/dir-tree <folder>`, or the full name `/productivity-power-skills:dir-tree <folder>`. For example, `/dir-tree .` maps the current folder.

Options:

- `-L N`: show at most N levels.
- `-d`: folders only, no files.
- `-a`: every file, also ignored, build, dependency and binary files.
- `--max-lines N`: line budget for the tree (default 200, 0 = no limit).
- `--tokens`: add estimated tokens for each folder and file. It is slower on big folders, because it reads every listed file in full.

Sample output for this repo, with `--max-lines 12` to keep it short (the notes after the tree are left out):

```
ProductivityPowerSkills/ (22 files)
  .claude/agents/ (2 files)
    developer.md
    project-manager.md
  .claude-plugin/ (2 files, folded)
  docs/BACKLOG.md [docs]
  shared/ (8 files, folded)
  skills/ (6 files, folded)
  .gitignore
  CLAUDE.md [docs]
  README.md [docs]
```

A folded folder shows only its totals. To see inside it, run dir-tree on that folder. With `--tokens`, each line also shows estimated tokens, for example `src/ (12 files, ~30k)` or `main.py ~300`. These are offline estimates, as in token-calc.

## Install

In Claude Code, type:

```
/plugin marketplace add <owner>/<repo>
/plugin install productivity-power-skills@productivity-power-skills
```

On Claude Code 2.1.275 or later, one step is enough:

```
/plugin install productivity-power-skills --marketplace <owner>/<repo>
```

A local folder path also works in place of `<owner>/<repo>`, for example `./ProductivityPowerSkills`.

## Requirements

- Python 3.9 or later, run as `python`, `python3` or `py`.
- Works offline. No API key needed.

## Development

New work goes through two agents in `.claude/agents/`: the `project-manager` plans it and reviews it, and the `developer` builds it. See `CLAUDE.md` for the workflow. To talk to the project manager directly, run `claude --agent project-manager` in this folder.

Code that the skills share lives in `shared/pps_shared/`, and a skill never imports from another skill's folder.

Run all tests (in bash, or Git Bash on Windows):

```
(for d in shared/tests skills/*/tests; do python -m unittest discover -s "$d" || exit 1; done)
```

To test one part only, pass its folder, for example `python -m unittest discover -s skills/dir-tree/tests -v`.

## License

_To be decided._
