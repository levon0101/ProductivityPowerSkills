# Backlog

Kept by the project-manager agent.

## In progress

(nothing)

## Next (ideas, not started)

- **prompt-polisher**: turn a rough request into a clear task brief (goal, context, what "done" means).
- **session-handoff**: write a short "where we are, what is next" note so a new session or a teammate can continue.
- **context-audit**: find what fills an agent's context in a repo (CLAUDE.md, rules, skills, MCP tools) and suggest cuts. Could be a mode of token-calc.
- **token-calc: calibration**: tune the estimate against Anthropic's `count_tokens` API. Needs an API key.
- **token-calc: cost**: estimate cost per model from a prices file with a "last updated" date.
- **token-calc: live check**: load the plugin in a real session (`claude --plugin-dir .`), ask "how many tokens are in this folder?", and confirm that the skill triggers and that the `allowed-tools` rules stop the permission prompt. On Windows, also check whether `PowerShell(...)` rules are needed next to the `Bash(...)` ones. Headless check (2026-11-27): for "How many tokens are in this folder?" Claude chose the skill, but `claude -p` blocked the Skill call (it cannot show prompts), so the prompt part is still unchecked. It also tried the PowerShell tool before Bash. Direct call (2026-11-28, before the rename): in a fresh session, `/token-calculator .` loaded the skill and ran the script. Still to check: `/token-calc .` and `/productivity-power-skills:token-calc .`, once the user's install is replaced with `productivity-power-skills@productivity-power-skills`.
- **token-calc: no-path call**: say in SKILL.md what to do when the user types `/token-calc` with no path (count `.`, or ask).
- **token-calc: name clash note**: `/token-calc` works only while no other skill has the bare name `token-calc`; then users need the full name `/productivity-power-skills:token-calc`. Add one README sentence once the live check confirms this.
- **token-calc: nested repos**: an option to also count the files inside nested git repos and submodules. Today they are listed under "Folders not scanned".
- **token-calc: --include GLOB**: count only matching files. Today the agent reads the file type's row in the "By extension" table.
- **token-calc: README note**: say that git is optional, but without git the script does not follow .gitignore.
- **.gitattributes**: add `* text=auto eol=lf`, so git on Windows stops warning "LF will be replaced by CRLF" for this repo's files (they are LF only today).
- **Publish prep (needs the user)**: a LICENSE (the plugin directory refuses a submission without one), author in plugin.json, an icon, and the GitHub owner/repo for the README install lines. Also decide whether the shipped plugin should leave out the team files (CLAUDE.md, .claude/agents, docs): the plugin source is the repo root, and `claude plugin validate .` warns that CLAUDE.md at the plugin root is not loaded as project context (harmless today). Regenerate the README dir-tree sample before a release; its numbers drift as files change.
- **dir-tree: live check**: in a new session, try `/dir-tree .` and `/productivity-power-skills:dir-tree .`, check that the `allowed-tools` rules stop the permission prompt, and see whether Claude uses it by itself for a request like "where should a new endpoint go?". `claude plugin details` (2026-11-28) already lists dir-tree, read from this repo folder. A `claude -p` test uses the user's plan: ask first.
- **dir-tree: key files in folded folders**: after the tree, list up to about 15 marked files that sit inside folded folders, with their full paths. Big repos need this most, because their entry points and project files are often folded.
- **dir-tree: symbols** (the user asked for this "later"): an option that lists the classes and functions in each file.
- **dir-tree: opening order**: folders open breadth-first in name order. In AiSchematics this spent 38 of the 200 lines on test file names, while the folders under src/ stayed folded. Try opening smaller folders first, or folders that hold [entry] or [config] files. Review the 200-line default at the same time (about 2.2k tokens on a 1,829-file repo).
- **dir-tree: -I GLOB**: skip matching files and folders, like Ubuntu tree's `-I`. `pps_shared.files.is_excluded` already does the matching.
- **dir-tree: links**: show `name -> target` for file links and count a linked file's tokens once. Today a link is listed like a normal file and counted again.
- **Shared output helpers**: dir-tree's `print_report` stops quietly when the reader closes the pipe early (also the Windows EINVAL case). token-calc uses the same plain print, so a big output piped into `head` likely prints a traceback (not reproduced: its output is usually small). Move `print_report` and the argparse whole-number helpers that both scripts have into `pps_shared`, and use them in both skills.
- **token-calc: help text from constants**: build the "1.5" in the help text and docstring from `NON_ASCII_CHARS_PER_TOKEN`, so a ratio change cannot leave stale help text.
- **CI**: run all tests on Windows, macOS and Linux, with Python 3.9 and the newest Python. So far only Windows with Python 3.12 and 3.13 has run them; 3.9 is only checked by parsing.

## Done

- **dir-tree and shared code** (2026-11-28): the user asked for a skill that gives the AI a project's file and folder structure before it adds a feature or analyzes a project. They chose the name `dir-tree` (Ubuntu already has `tree`), and they wanted the file finder to live once, in a shared folder that both skills use, with token-calc using the shared code and not the other way round.
  - `shared/pps_shared/` holds `files.py` (git ls-files or a folder walk), `tokens.py` (text detection and the estimate; the only place the token ratios live) and `console.py`, with 28 tests in `shared/tests/`. A script finds it three folders above its own folder. It sets `sys.dont_write_bytecode`, so running it writes no `__pycache__`. When the folder is missing, it prints one "error: shared code not found" line and exits 1.
  - token-calc now imports from pps_shared. Its output did not change: both saved `--json --top 50` baselines match byte for byte, and 18 old-versus-new runs (text, JSON, folder walk, --all, --exclude, several targets, errors, --help) match in stdout, stderr and exit code. 62 tests; 9 old tests moved to shared/tests.
  - `skills/dir-tree/`: SKILL.md (82 lines), `scripts/dir_tree.py` and 78 tests.
    - Options follow Ubuntu tree: `-L N`, `-d`, `-a`, plus `--max-lines N` (default 200, 0 = no limit).
    - Folders open breadth-first while they fit in the line budget. A folder with more than 40 entries stays folded. A folder that holds only one folder or one file shares its line (`.claude/agents/`, `docs/BACKLOG.md`).
    - Markers come from names: [entry], [config], [docs], [tests]. `spec` folders are not marked [tests], because in AiSchematics they held specifications.
    - Output is plain 2-space indentation. Non-ASCII names print safely, and closing the pipe early prints no traceback.
    - The root totals equal token-calc's for the same folder (checked on 4 folders). AiSchematics (1,829 files): 200 tree lines, about 2.2k tokens, 0.45 s, the same time as token-calc. This repo: 31 tree lines, about 300 tokens.
  - README: a dir-tree section, an all-tests loop and a shared-code sentence.
  - `claude plugin validate .` lists both skills, with the same warnings as before. plugin.json stays at 0.1.0. No live session check yet (it would use the user's plan).
  - The main session changed one line in dir-tree's SKILL.md: when the user types `/dir-tree` or asks to see the tree, Claude shows the tree; a question in words gets a short summary.
  - CLAUDE.md (the user approved it the same day): `shared/` in the layout, the rule that shared code lives once in `shared/pps_shared/`, and an all-tests loop that also runs `shared/tests`.

- **Short names** (2026-11-28): the user wanted a short way to call the skill and to keep the full names, like Claude Code's `/remote-control` and `/rc`. The skill is now `token-calc` and the plugin keeps its full name `productivity-power-skills`, so users type `/token-calc <path>`, or `/productivity-power-skills:token-calc <path>` in full. Why the plugin name stays: a plugin has only one name (`name` in plugin.json, which is also the skill prefix) and skill frontmatter has no field for extra names, but Claude Code adds the bare skill name as a short form by itself, unless another skill has the same bare name. The main session found this by reading Claude Code 2.1.332 on this PC; the earlier `/token-calculator .` test fits it. A first pass the same day renamed the plugin to `pps`; that was undone, so plugin.json and marketplace.json match commit 3abf43c again and the install id is `productivity-power-skills@productivity-power-skills`. The skill folder moved to `skills/token-calc/`; SKILL.md and the test docstring changed one line each, and the script is unchanged. README: skill heading, direct-call example and test path. 67 tests pass; `claude plugin validate .` passes and lists `productivity-power-skills:token-calc`, with warnings: no author, no icon, no LICENSE, and CLAUDE.md at the plugin root is not loaded as project context.
- **token-calculator** (2026-11-27, renamed to token-calc on 2026-11-28): offline token estimate for files and folders. `skills/token-calculator/` (now `skills/token-calc/`) has SKILL.md, `scripts/count_tokens.py` (git ls-files or a folder walk, text detection, about 3.0 characters per token for ASCII text and 1.5 for other characters, text and JSON reports) and 67 unit tests. README now has Skills, Install and Requirements sections. `claude plugin validate .` passes with warnings (no author, no LICENSE, no icon).
