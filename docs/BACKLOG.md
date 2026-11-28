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
- **Publish prep (needs the user)**: a LICENSE (the plugin directory refuses a submission without one), author in plugin.json, an icon, and the GitHub owner/repo for the README install lines. Also decide whether the shipped plugin should leave out the team files (CLAUDE.md, .claude/agents, docs): the plugin source is the repo root, and `claude plugin validate .` warns that CLAUDE.md at the plugin root is not loaded as project context (harmless today).

## Done

- **Short names** (2026-11-28): the user wanted a short way to call the skill and to keep the full names, like Claude Code's `/remote-control` and `/rc`. The skill is now `token-calc` and the plugin keeps its full name `productivity-power-skills`, so users type `/token-calc <path>`, or `/productivity-power-skills:token-calc <path>` in full. Why the plugin name stays: a plugin has only one name (`name` in plugin.json, which is also the skill prefix) and skill frontmatter has no field for extra names, but Claude Code adds the bare skill name as a short form by itself, unless another skill has the same bare name. The main session found this by reading Claude Code 2.1.332 on this PC; the earlier `/token-calculator .` test fits it. A first pass the same day renamed the plugin to `pps`; that was undone, so plugin.json and marketplace.json match commit 3abf43c again and the install id is `productivity-power-skills@productivity-power-skills`. The skill folder moved to `skills/token-calc/`; SKILL.md and the test docstring changed one line each, and the script is unchanged. README: skill heading, direct-call example and test path. 67 tests pass; `claude plugin validate .` passes and lists `productivity-power-skills:token-calc`, with warnings: no author, no icon, no LICENSE, and CLAUDE.md at the plugin root is not loaded as project context.
- **token-calculator** (2026-11-27, renamed to token-calc on 2026-11-28): offline token estimate for files and folders. `skills/token-calculator/` (now `skills/token-calc/`) has SKILL.md, `scripts/count_tokens.py` (git ls-files or a folder walk, text detection, about 3.0 characters per token for ASCII text and 1.5 for other characters, text and JSON reports) and 67 unit tests. README now has Skills, Install and Requirements sections. `claude plugin validate .` passes with warnings (no author, no LICENSE, no icon).
