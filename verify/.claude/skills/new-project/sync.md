# Sync mode (`/new-project sync <framework-repo>`)

The procedure of `/new-project` when its argument starts with `sync`; `NP` and the reply-language rule are those of `SKILL.md` next to this file.

Pulls the framework's committed HEAD into this project. Only carried files and the framework part of one reset file (`flow_env.sh`) are touched; `arch_memory` (project state), generated files and chip state never are. Alias `FW` = `python3 <framework-repo>/verify/script/new_project/new_project.py --root .` (run from this `verify/`) - always the FRAMEWORK's script: this project's copy may predate sync, and the sync replaces it.

1. **Preconditions**: `answers.json` has `bootstrapped_from`; the project's working tree is committed (or the user accepts syncing onto uncommitted edits); `<framework-repo>` is a git repo - ask for its path if `$ARGUMENTS` has none.
2. **Plan**: `FW resync --dry-run --markdown`; show the table and the NOTE lines. Actions: `take` (framework change, untouched here), `merge` (both changed, merged cleanly), `add` (new framework file), `keep` (changed here only), `conflict` (framework version will be written to `<file>.fw-new`, the project file stays), `delete?` (removed in the framework, unchanged here), `removed-modified` (removed there, edited here - kept). Every file is shown with the project's own values already applied, so identity tokens never show up as differences.
3. **Confirm**: AskUserQuestion - sync / stop. These are source-of-truth files; this confirmation is the user approval (ops §1). Then ask about **each** `delete?` file separately (delete / keep; at most 4 per call) - never delete in bulk.
4. **Run**: `FW resync --delete <file> ...` (one `--delete` per confirmed file). It records `synced_from` (framework commit, date, its values) in `answers.json`; the next sync compares against that commit.
5. **Conflicts**: for each `<file>.fw-new`: show `git diff --no-index <file> <file>.fw-new`, propose the merged text (keep the project's own edits, take the framework's), apply it after the user agrees, delete the `.fw-new`. A `removed-modified` file: ask keep or delete.
6. **New variables** (NOTE line): interview only those, by their phase (section 1 of `SKILL.md`), then `NP set` / `NP apply --stage project` / `NP check --stage project` with this project's (now synced) `NP`.
7. **Follow-ups** from the NOTE lines:
   - flow scripts changed → `bash script/file_manage.sh`;
   - generator/templates changed → propose a json2env dispatch: (a) commit first, `--guvc`, `git diff`, then one smoke run by debug_agent - this refreshes the assembly files; (b) module-private files of modules that already exist are never regenerated, so json2env copies `script/` to a scratch tree (`sim/_tpl_check/verify/script/`), runs `--guvc` there with this project's config, diffs every module-private file of the existing modules against the project's copy and reports the template-side hunks per module; after the user approves, dev_agent ports them module by module (hand extensions stay); new config keys are part of the same dispatch;
   - `hand migration [<entry>]: <action>` → the framework logged a step it cannot carry (module-private files, reset or state files such as arch_memory, a one-time conflict). Show the list, check each against this project (skip what is already done), and do the rest with the user's approval - edits of source-of-truth or module-private files go through the owning agent.
8. **Record**: `docs/memory/fw_env_memory.md` entry (date / synced framework `<old>` → `<new>` / take-merge-add-delete counts, conflicts and how resolved / follow-ups and hand migrations done or open); taskboard rows for open follow-ups. Ask the user to run `/doctor prompt-audit`, then commit with approval (`COMMIT_APPROVED=1`, including `answers.json`).

## Gotcha

- Sync takes the framework's last commit, not its uncommitted edits (a NOTE says so). If the recorded base commit is gone from the framework repo (rewritten history), every difference becomes a conflict - pass `--base <sha>` when the user knows the right one.
