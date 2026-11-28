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

Run the tests:

```
python -m unittest discover -s skills/token-calc/tests -v
```

## License

_To be decided._
