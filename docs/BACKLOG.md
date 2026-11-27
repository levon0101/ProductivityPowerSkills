# Backlog

Kept by the project-manager agent.

## In progress

(nothing)

## Next (ideas, not started)

- **prompt-polisher**: turn a rough request into a clear task brief (goal, context, what "done" means).
- **session-handoff**: write a short "where we are, what is next" note so a new session or a teammate can continue.
- **context-audit**: find what fills an agent's context in a repo (CLAUDE.md, rules, skills, MCP tools) and suggest cuts. Could be a mode of token-calculator.
- **token-calculator: calibration**: tune the estimate against Anthropic's `count_tokens` API. Needs an API key.
- **token-calculator: cost**: estimate cost per model from a prices file with a "last updated" date.
- **token-calculator: live check**: load the plugin in a real session (`claude --plugin-dir .`), ask "how many tokens are in this folder?", and confirm that the skill triggers and that the `allowed-tools` rules stop the permission prompt. On Windows, also check whether `PowerShell(...)` rules are needed next to the `Bash(...)` ones. Headless check (2026-11-27): for "How many tokens are in this folder?" Claude chose the skill, but `claude -p` blocked the Skill call (it cannot show prompts), so the prompt part is still unchecked. It also tried the PowerShell tool before Bash.
- **token-calculator: nested repos**: an option to also count the files inside nested git repos and submodules. Today they are listed under "Folders not scanned".
- **token-calculator: --include GLOB**: count only matching files. Today the agent reads the file type's row in the "By extension" table.
- **token-calculator: README note**: say that git is optional, but without git the script does not follow .gitignore.
- **Publish prep (needs the user)**: a LICENSE (the plugin directory refuses a submission without one), author in plugin.json, an icon, and the GitHub owner/repo for the README install lines.

## Done

- **token-calculator** (2026-11-27): offline token estimate for files and folders. `skills/token-calculator/` has SKILL.md, `scripts/count_tokens.py` (git ls-files or a folder walk, text detection, about 3.0 characters per token for ASCII text and 1.5 for other characters, text and JSON reports) and 67 unit tests. README now has Skills, Install and Requirements sections. `claude plugin validate .` passes with warnings (no author, no LICENSE, no icon).
