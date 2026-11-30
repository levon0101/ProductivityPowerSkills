# ProductivityPowerSkills

A Claude Code plugin with small, ready-to-use Agent Skills that save time and tokens for people who work with AI agents.

## Layout

```
.claude-plugin/
  plugin.json          plugin manifest (name: productivity-power-skills)
  marketplace.json     lets people add this repo as a plugin marketplace
skills/<skill-name>/   one folder per skill, shipped with the plugin
  SKILL.md             instructions the agent reads
  scripts/             Python scripts the skill runs
    pps_shared/        copy of shared/pps_shared, made by shared/sync_copies.py (do not edit)
  tests/               unit tests for the scripts
shared/                code the skills share, shipped with the plugin
  pps_shared/          Python package: file finder, token estimate, tree layout, console output (edit here)
  sync_copies.py       copies pps_shared into each skill whose scripts import it
  tests/               unit tests for the shared code, and the check that the copies match
.claude/agents/        the team that builds this repo (not shipped)
  project-manager.md
  developer.md
docs/BACKLOG.md        planned and finished work, kept by the project-manager
```

## Team workflow

The user gives direction. The `project-manager` agent turns it into small tasks, hands each one to the `developer` agent, and reviews the result.

- New skill, feature or change request: send it to the `project-manager` agent with the user's own words. It plans, delegates to `developer`, reviews, updates `docs/BACKLOG.md`, and returns a report.
- If the project-manager returns questions, ask the user. Do not answer them yourself.
- Small fixes (a typo, one line) can be done directly, without the team.
- To talk to the project manager directly, start Claude Code with `claude --agent project-manager`.

## Skill conventions

- `SKILL.md` frontmatter: `name` (kebab-case, same as the folder) and `description` (what it does, then "Use when ..."; under 1,000 characters).
- Keep `SKILL.md` short (under 200 lines). Put logic in scripts: a script runs without filling the agent's context.
- Refer to bundled files with `${CLAUDE_SKILL_DIR}`, inside double quotes: `python "${CLAUDE_SKILL_DIR}/scripts/x.py"`. The quotes matter on Windows, where the path has backslashes. Use it only in those paths, never in prose: Claude Code replaces it everywhere in SKILL.md. Other tools do not fill it in, so each SKILL.md says to use the folder that holds SKILL.md instead.
- Scripts: Python 3.9+, standard library only, and they must run on Windows, macOS and Linux. Use `pathlib`, read text as UTF-8 with a fallback, and never crash on odd input.
- Code that two or more skills need lives once in `shared/pps_shared/`; edit it only there. `python shared/sync_copies.py` copies it into `scripts/pps_shared/` of each skill whose scripts import it, so a skill folder works on its own, also in other AI tools. Commit the copies; a test fails while one is out of date. A script loads the copy next to it: copy the bootstrap block from the top of `skills/token-calc/scripts/count_tokens.py`. Never import from another skill's folder.
- Every script gets unit tests (stdlib `unittest`) in `skills/<name>/tests/`.
- Skills work offline and need no API key, unless that is the point of the skill.
- Data that goes stale (prices, model limits) lives in one data file with a "last updated" date.

## Commands

```bash
# Tests for one skill
python -m unittest discover -s skills/<name>/tests -v

# Tests for the shared code
python -m unittest discover -s shared/tests -v

# All tests: shared code and every skill
(for d in shared/tests skills/*/tests; do python -m unittest discover -s "$d" || exit 1; done)

# Update the copies of the shared code after editing shared/pps_shared
python shared/sync_copies.py

# Check the plugin and marketplace files
claude plugin validate .
```

Run `claude plugin validate .` after changing `.claude-plugin/` or adding a skill. Plugin names must not start with `claude-` or `anthropic-`.

## Writing style

- Simple English, short sentences.
- No em dashes.
- Do not commit or push unless the user asks.
