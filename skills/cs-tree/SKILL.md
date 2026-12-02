---
name: cs-tree
description: Map of the C# types in a .NET project as a folder tree, to see what lives where. Lists the classes, interfaces, records, structs, enums and delegates in each .cs file with their base types, and with an option their constructors, methods and properties. Works offline, follows .gitignore, and skips generated code (EF Core migrations, Designer files, obj, bin). Use when working in a C# or .NET codebase, before adding a feature, to find where a class, interface, service or DTO lives, or when the user asks for the C# structure or a class map.
compatibility: Requires Python 3.9 or later.
allowed-tools: Bash(python "${CLAUDE_SKILL_DIR}/scripts/cs_tree.py" *), Bash(python3 "${CLAUDE_SKILL_DIR}/scripts/cs_tree.py" *), Bash(py "${CLAUDE_SKILL_DIR}/scripts/cs_tree.py" *)
---

# C# type map

A bundled script prints a folder tree of the .cs files in a project, with the types in each file and their base types. With `--members`, it also shows constructors, methods, properties, indexers and events. It works offline, needs no API key, and only reads files.

## Run it

```bash
python "${CLAUDE_SKILL_DIR}/scripts/cs_tree.py" "<folder>"
```

- Claude Code fills in this skill's folder in these commands. In other tools, replace the placeholder that starts with `$` with the path of the folder that holds this SKILL.md.
- Keep the double quotes around the script path. They matter on Windows.
- If the user gives no folder, pass `.` (the current working folder).
- Pass the user's options through. For example, for `/cs-tree src --members`, run `python "${CLAUDE_SKILL_DIR}/scripts/cs_tree.py" "src" --members`.
- It maps one folder per run. For two folders, run it twice.
- If `python` is not found or prints "Python was not found" (the Microsoft Store message on Windows), run the same command with `py` (Windows) or `python3` (macOS, Linux):

```bash
py "${CLAUDE_SKILL_DIR}/scripts/cs_tree.py" "<folder>"
python3 "${CLAUDE_SKILL_DIR}/scripts/cs_tree.py" "<folder>"
```

## Options

| Option | What it does |
|---|---|
| `-L N` | Show at most N levels. The entries of the mapped folder are level 1. Folders at the last level are folded. |
| `-a` | List every .cs file: no .gitignore, no skipped folders (so obj and bin too), and generated files too. Only .git, .hg and .svn stay skipped. |
| `--max-lines N` | Line budget for the tree (default 200, 0 = no limit). Big folders are folded to stay within it. The notes at the end do not count. |
| `--members` | Add the constructors, methods, properties, indexers and events of each type, while they fit in the line budget. |

## How to read the output

- The first line is the mapped folder with its number of .cs files, for example `Api/ (39 .cs files)`. A folder line is `Dtos/ (6 files)`. Each indent step means "inside the folder above". `Services/LogEmailSender.cs` is a folder joined with its only file.
- A file line is `Name.cs: <types>`, for example `AppDbContext.cs: class AppDbContext : DbContext, IAppDbContext`. Types are in source order, with base types after the colon.
- Only `static`, `abstract` and `partial` are kept as modifiers. `record` also stands for `record class`.
- Types of one kind in a row without base types share the kind word: `record TodoDto, TodoQuery`. Groups are separated by `;`. After 30 types, a line ends with `+N more types`.
- `Outer.Inner` is a nested type. A namespace in front of a name, as in `Company.Utils.StringHelper`, means the namespace does not follow the folder name.
- A file with no types, such as a `Program.cs` with top-level statements, shows just its name.
- Private members, private nested types and fields are never shown.
- `folded`, `+N more folders` and `+N more files` work as in dir-tree.
- With `--members`, the file line is just `Name.cs`. Below it, each type has its own line, with its primary constructor or record parameters. Below each type are its members: `TodoService(IAppDbContext db)` is a constructor, `Task SendAsync(string to, CancellationToken ct)` a method, `string Title` a property, `string this[int index]` an indexer, and `event EventHandler Changed` an event. An enum lists its values: `enum Priority { Low, Medium, High }`.
- The notes after the tree:
  - `Listing:` how files were found, as in dir-tree.
  - `Not listed:` generated files (see Limits) and unreadable files. `Folders not scanned:` skipped folders, such as obj and bin in a folder walk.
  - `Members not shown for N files`: those files kept their one-line form, to stay within the budget.
  - `Braces did not balance in N files`: the reader could not follow these files to the end, so their types may be incomplete.
  - `Full map: N lines, about T tokens.`: the line budget hid part of the map. N and T are the size of what the same command prints with `--max-lines 0`. When you need the hidden part: if the line says `run again with --max-lines 0`, do that and keep the other options; if it says `Too big for one run` (over 25,000 characters, more than Claude Code can safely pass to the model in full), run cs-tree on the folder you need.
  - Without a `Full map` line, `To see inside a folded folder, ...` means that only `-L` folded folders, so `--max-lines 0` would not show more.

## When to add --members

- Add `--members` when you need constructor dependencies, method signatures or properties, for example before you call a service or add a method next to similar ones.
- Run it on one project or folder, for example `"src/MyApp.Application"`, not on a whole big repo. Files whose members do not fit in the budget keep their one-line form.
- On a small project, `--members --max-lines 0` is fine: it shows everything.

## Tips

- In an unfamiliar C# project, run it first. Then read only the files you need.
- To see inside one folded folder, run it on that folder. Run it again on the whole folder with `--max-lines 0` only when the `Full map` line suggests it.
- For a quick look at a big solution, use `-L 2`.
- For files that are not C# (config, docs, scripts), use dir-tree.
- Do not pipe the output into `head` or `tail`. Use `-L` or `--max-lines` instead.
- The map is built fresh on every run, and nothing is saved. After files change, run it again.

## How to answer

- When the user types `/cs-tree` or asks to see the map, show it as printed, in a code block. When the user asks about the structure in words, give a short summary instead: the projects, the main folders and the key types.
- When you run it for your own work, do not paste it. Use it to choose what to read.

## Limits

- The reader is a careful best effort in plain Python, not a compiler. Unusual code can be misread.
- In an `#if` group, only the first branch is read.
- Generated code is skipped unless you use `-a`: files below a folder named obj, bin or Migrations, names ending in .Designer.cs, .g.cs, .g.i.cs or .generated.cs, and files whose first comments say `<auto-generated>`.
- Only .cs files are read, not .razor, .xaml, .vb or .fs files.
- A string default value may show as `"..."`.

## Errors

- Exit 1 with "error: path not found" or "error: not a folder": check the path and run again.
- Exit 1 with "error: shared code not found" or "error: C# reader not found": the skill folder is incomplete. Install the whole skill folder again.
- Exit 2 means a bad option, for example `-L 0` or two folders. Check the options above.
