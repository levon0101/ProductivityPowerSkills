# ProductivityPowerSkills

A Claude Code plugin with small, ready-to-use skills that save time and tokens for people who work with AI agents. Install it once, and Claude uses each skill when your request needs it. The skills also work in other AI coding tools that read the open Agent Skills format, such as Codex, OpenCode and GitHub Copilot.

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

A folded folder shows only its totals. To see inside it, run dir-tree on that folder. When the line budget hides part of the tree, the last note gives the size of the full map and the next step: run again with `--max-lines 0`, or run dir-tree on one folder if the full map is too big. With `--tokens`, each line also shows estimated tokens, for example `src/ (12 files, ~30k)` or `main.py ~300`. These are offline estimates, as in token-calc.

### cs-tree

Shows a map of the C# types in a .NET project: a folder tree of its .cs files, with the classes, interfaces, records, structs, enums and delegates in each file and their base types. With `--members`, it also shows constructors, methods, properties, indexers and events. It follows `.gitignore`, skips generated code (EF Core migrations, Designer files, obj and bin), and folds big folders as dir-tree does. Claude can also use it by itself before it adds a feature to a C# project, to see what lives where.

Example prompts:

- "Show me the classes and interfaces in this C# project."
- "Where should a new service go in this .NET solution?"
- "What do the constructors and methods of the services in the Application project look like?"

You can also call it directly by typing `/cs-tree <folder>`, or the full name `/productivity-power-skills:cs-tree <folder>`. For example, `/cs-tree src --members` maps the src folder with the members of each type.

Options:

- `-L N`: show at most N levels.
- `-a`: every .cs file, also ignored files, obj and bin folders, and generated code.
- `--max-lines N`: line budget for the tree (default 200, 0 = no limit).
- `--members`: add the constructors, methods, properties, indexers and events of each type, while they fit in the line budget.

Sample output for a small ASP.NET Core project, cut to its first 13 lines (the rest of the tree and the notes are left out):

```
TodoApi/ (39 .cs files)
  TodoApi.Api/ (7 files)
    Endpoints/ (5 files)
      CommentEndpoints.cs: static class CommentEndpoints
      ProjectEndpoints.cs: static class ProjectEndpoints
      TagEndpoints.cs: static class TagEndpoints
      TodoEndpoints.cs: static class TodoEndpoints
      UserEndpoints.cs: static class UserEndpoints
    ErrorHandling/AppExceptionHandler.cs: class AppExceptionHandler : IExceptionHandler
    Program.cs
  TodoApi.Application/ (16 files)
    Dtos/ (6 files)
      CommentDtos.cs: record CommentDto, CreateCommentRequest
```

With `--members`, a file line is followed by its types, each with its members one step deeper. A part of that output:

```
Services/LogEmailSender.cs
  class LogEmailSender(ILogger<LogEmailSender> logger) : IEmailSender
    Task SendAsync(string to, string subject, string body, CancellationToken ct)
```

The C# reader is a careful best effort in plain Python, not a compiler, so unusual code can be misread.

## Install

### Claude Code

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

### Other AI coding tools

Each skill folder works on its own. Codex, OpenCode, GitHub Copilot (CLI and VS Code), Gemini CLI (skills are still experimental there), Cursor and other tools can use them.

With the `skills` installer (needs Node.js):

```
npx skills add <owner>/<repo> -a codex -a opencode
```

- `-a` picks the tools, one per `-a`. Tool ids include `codex`, `opencode`, `github-copilot` and `cursor`.
- `-g` installs the skills for all your projects. Without it, they go into the current project.
- `npx skills add <owner>/<repo> --list` lists the skills without installing them.

By hand: copy the folders `skills/token-calc`, `skills/dir-tree` and `skills/cs-tree`, each with all its subfolders, into the tool's skills folder:

| Tool | For all projects | For one project |
|---|---|---|
| Codex | `~/.agents/skills/` | `.agents/skills/` |
| OpenCode | `~/.config/opencode/skills/` or `~/.agents/skills/` | `.agents/skills/` |
| GitHub Copilot | `~/.copilot/skills/` or `~/.agents/skills/` | `.github/skills/` or `.agents/skills/` |
| Gemini CLI | `~/.gemini/skills/` or `~/.agents/skills/` | `.agents/skills/` |
| Cursor | `~/.cursor/skills/` | `.agents/skills/` |

Python 3.9 or later is needed in every tool.

Other tools may ask before they run a script. That is normal: the rules that skip the prompt (`allowed-tools`) work only in Claude Code.

**Warning for Claude Code users:** use the plugin. Do not also install the skills with `npx skills add -a claude-code`, with `--all` (it includes Claude Code), or by copying them into `~/.claude/skills/`. Claude Code would then list each skill twice, and the plugin's skills would need their full name, for example `/productivity-power-skills:dir-tree`.

## Requirements

- Python 3.9 or later, run as `python`, `python3` or `py`.
- Works offline. No API key needed.

## Development

New work goes through two agents in `.claude/agents/`: the `project-manager` plans it and reviews it, and the `developer` builds it. See `CLAUDE.md` for the workflow. To talk to the project manager directly, run `claude --agent project-manager` in this folder.

Code that the skills share lives in `shared/pps_shared/`, and a skill never imports from another skill's folder. Each skill that uses the shared code carries a copy in `skills/<name>/scripts/pps_shared/`, so a skill folder works on its own. Edit only `shared/pps_shared/`, then run `python shared/sync_copies.py`. A test fails while a copy is out of date.

Run all tests (in bash, or Git Bash on Windows):

```
(for d in shared/tests skills/*/tests; do python -m unittest discover -s "$d" || exit 1; done)
```

To test one part only, pass its folder, for example `python -m unittest discover -s skills/dir-tree/tests -v`.

## License

_To be decided._
