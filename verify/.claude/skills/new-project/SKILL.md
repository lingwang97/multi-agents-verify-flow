---
name: new-project
description: Guided framework migration for a new chip project bootstrapped from this verification framework - interviews the user for the project-level values (project identity and design-database root, machine tools, VCS/LSF server settings, agent language), writes them and checks readiness. Design inputs, register table and file lists come later in /new-verification. Use right after `script/new_project/bootstrap.sh`, or when the user invokes /new-project or asks to re-parameterize the project. With `sync <framework-repo>` it pulls a newer framework version into this project (3-way per carried file, project values kept, only new variables interviewed).
argument-hint: "[phase number to revisit] | sync <framework-repo>"
---

# New project setup (project stage: interview → apply → check)

`$ARGUMENTS` starting with `sync` → read `sync.md` next to this file (`.claude/skills/new-project/sync.md`) and follow it instead; otherwise run sections 0-4.

The leader (main session) runs this. Every value lives in the registry `script/new_project/vars.json` (stage `project`); every write goes through `script/new_project/new_project.py` (alias `NP` below = `python3 script/new_project/new_project.py`, run from `verify/`). Never edit the target files by hand during this procedure. Questions to the user follow the reply language of the CLAUDE.md Language rule (`reply_language`), whatever language the skill text, the registry prompts and the `NP` output are in: translate the variable prompts, option labels and table headers; variable ids, paths, commands and values stay verbatim. Files stay in the project file language.

## 0. Preconditions

- `script/new_project/answers.json` must contain `bootstrapped_from`. If it does not, this is the framework repo itself: stop and tell the user to run, by hand, `bash verify/script/new_project/bootstrap.sh <new-repo-root>`, then start Claude Code in `<new-repo-root>/verify` and rerun `/new-project`. `apply --stage project` refuses to run here anyway.
- Run `NP check --hooks` on its own, as a Bash call. `hooks` FAIL: Claude Code was not started in `verify/`, so the write guard, agents and skills settings of `verify/.claude/` are not active - stop and ask the user to restart Claude Code in `<repo>/verify`, then rerun `/new-project`. A `first-commit` WARN does not stop the setup; on a `claude_code` WARN advise the user to update Claude Code first.
- The bootstrapped repo has no `tb_top/` yet - the first `--guvc` (in `/new-verification`) generates it.

## 1. Interview (phases P1-P4)

1. Run `NP status --stage project` and `NP detect --stage project`; read each variable's prompt, choices, default and deferrability in `vars.json`.
2. Go phase by phase, skipping variables already answered unless the user asked to revisit a phase (`$ARGUMENTS`):
   - **P1 identity + roots**: `project_name`; `design_root` - the root of the design database (RTL, IP, netlists, register table), repo-root relative or absolute; `eda_root` - the shared EDA tools root, when set `apply` writes tool paths into `flow_env.sh` as `$EDA_ROOT/...` (the answer keeps the absolute path; `check` warns while this shell does not export EDA_ROOT). The repo's `hdl/` is only a placeholder for `design_root`: always ask, offering the directories `detect` found (with their HDL file counts) and "Other" for a path that does not exist yet (allowed; check warns until it lands).
   - **P2 machine tools**: its own steps below.
   - **P3 VCS server**: `wsim_python`, `lsf_enable`, `lsf_queue`, `lsf_hosts_file`, `lsf_submit_hosts`, `lsf_exec_host_regex`, `lsf_queue_sed`, `dpo_db`, `local_max_jobs` (parallel jobs of one local `wsim` run, default 4), `agent_vcs_max_jobs` (concurrent agent-started VCS runs, default 3). Bootstrap resets this section (`WSIM_PYTHON=python3`, LSF off, `WSIM_LOCAL_MAX_JOBS=4`, `WSIM_AGENT_VCS_MAX_JOBS=3`, the rest empty) - no old-server value survives; offer the detected candidates (`wsim_python`: PATH, the usual installs and Python/Anaconda installs under the EDA root, each marked with or without openpyxl).
   - **P4 language**: `reply_language`, `file_language`.
3. Ask with AskUserQuestion, at most 4 questions per call. Options in this order: detected candidates (say in the description where each came from), the value currently in the target ("keep current"), the registry default, "defer" for deferrable variables; free text through "Other".
4. Record each answered round right away: `NP set id=value ...`, `NP set --defer id` for deferrals (the call validates; on an error re-ask). Answers survive an interrupted session.

### P2 machine tools

What each tool is for, how to install it and what breaks without it: `docs/ops/eda_setup.md`. What this machine has and how to fix it: the findings of `NP detect --stage project` (`status`, `advice`) and `NP check --stage project`. Quote those; do not explain the tools from memory.

1. **Report the check-only tools** - `uvm_home`, `verilator`, `lz4`, `wave_viewer`, `graphviz_dot`, `vcs`, `verdi_home`, and from `check` also `cxx_coroutines`, `solver`, `vcs_license`: what was found, with versions.
   - READY → recommend using it. WARN → give the risk from the finding and offer "follow the advice" / "fix later".
   - Point out what blocks: `cxx_coroutines` stops every oEDA build, `solver` the first constrained `randomize()`. `wave_viewer` and `graphviz_dot` are optional and block nothing.
   - A viewer found only inside the OSS CAD Suite `bin/` still needs the suite in the shell setup.
   - Once `vcs` is on PATH, offer `NP check --stage project --probe-license` (compiles and runs a one-line module to confirm both licenses). License values are never shown.
2. **Ask** `eda_site_init` (the site EDA init script, e.g. a shared `init.csh`) and `eda_modules` (the `module load` list, e.g. `vcs/<ver>`, `verdi/<ver>`) when the site sets up VCS/Verdi and their licenses that way, "none"/"defer" otherwise. `NP detect` offers the modules loaded in this shell and the init scripts the rc files source or that sit next to the module files - candidates to confirm, not answers.
3. **Shell setup**: ask whether to write the tool env into the login shell's rc. On yes, one `NP shell-setup` call with ALL confirmed entries, in this order:

   | When | Argument |
   |---|---|
   | `eda_root` is set | `--env EDA_ROOT=<abs>` first; the tool paths after it as `$EDA_ROOT/...` |
   | UVM installed | `--env UVM_HOME=<dir>` |
   | Verilator or the viewer comes from a suite not on PATH | bash/zsh: `--source <suite>/environment`; csh: `--path <suite>/bin` |
   | Verdi installed | `--env VERDI_HOME=<dir>` |
   | `lz4` WARN names the compiler's sysroot | `--env WSIM_OEDA_CXXFLAGS=... --env WSIM_OEDA_LDFLAGS=...` (both, values from the finding) |
   | `cxx_coroutines` WARN | `--path <newer gcc>/bin` |
   | `solver` WARN | `--path <dir of z3>` or `--env VERILATOR_SOLVER=...` |
   | `eda_site_init` / `eda_modules` answered | `--site-init <init script> --module <name> ...` - the init script for the rc's shell: `.csh` for csh, `.sh` for bash/zsh |

   - The login shell of the user database decides the rc. When it differs from `$SHELL`, `shell-setup` stops: ask which shell starts the user's terminals and pass it with `--shell`.
   - Without `--doit` it is a dry run: show the lines added and the ones skipped as already present, check that every finding is covered, and let the user approve before `--doit`. Re-running is safe.
   - A variable the rc sets to another value is skipped with a note; `--replace` rewrites it (the dry run shows `old -> new`; the rc is copied to `<rc>.bak` first).
4. **Restart**: the rc reaches new shells only - after `--doit` ask the user to restart Claude Code before rechecking or running `wsim`/`wsim_oeda`.
5. **Record** the outcome in `docs/memory/arch_memory.md` §3 (replace its placeholder, at most 10 lines): the rc file that holds the variables, license variable names (never values), confirmed tool versions with the date, site init and modules, accepted WARNs with the reason. Paths follow CLAUDE.md Conventions: `$EDA_ROOT/...` when `eda_root` is set, else shared-root absolutes; user-level paths as `$HOME/...`.

## 2. Confirm and apply

1. Show one summary table: phase, variable, new value, current value, deferred items. AskUserQuestion: apply / revise a phase / stop. These targets are source-of-truth files; this confirmation is the user approval (ops §1).
2. `NP apply --stage project --dry-run`, show the planned changes, then `NP apply --stage project`. A `WARN ... snippet not found` line means an expected text was edited by hand - show it and fix that spot with the user.
3. `NP check --stage project`. FAIL items must be resolved; PENDING and WARN items are reported, not blockers. A `source-value` WARN is an identity value of the source project (recorded at bootstrap) left outside the rewrite files, a `source-module` WARN a module name of the source project - reword the spot generically (maintenance.md R1) and, in the framework repo, add the file to that variable's rewrite files.

## 3. Record

- `docs/memory/leader_taskboard.md`: close the "New-project setup" row (done, date); add ONE pending row for everything deferred or missing ("deferred setup items - list: `new_project.py status` / `check --stage project`", trigger: when they land). The list itself lives in `answers.json`; do not copy it.
- `docs/memory/fw_env_memory.md`: one line: date, "parameterized by /new-project", the framework commit. The values are in `answers.json`; do not repeat them.
- Put the `NP check --stage project --markdown` table in the report to the user.

## 4. Next stage

First ask the user to run `/doctor prompt-audit` (user-typed - Claude cannot invoke it), with the scope spelled out: `verify/CLAUDE.md` and all of `verify/.claude/` including the reference files under `.claude/skills/*/` (manuals, templates): `apply` rewrote CLAUDE.md (and the ops runbook when a language changed), and this is the cheapest moment to catch leftovers of the old project (`check` already covers the source project's identity values and its module names). Fix its findings with the user's approval.

Then ask (AskUserQuestion) whether to start the verification intake now: yes → invoke the `new-verification` skill with the chip as the requirement; no → stop and say `/new-verification` starts it later. Tell the user what comes there: specification/RTL inputs, module partition and config (spec2json), register table, `--guvc`, then the design-input step that scans the design root and proposes the file lists for confirmation. Do not continue without the answer.

Commit only after the user approves (leader, `COMMIT_APPROVED=1`), including `answers.json` - the project's record of these values.

## Gotchas

- A new framework value must be registered in `vars.json` (with its `stage`) in the same change that introduces it (`.claude/rules/maintenance.md` R7), otherwise no interview asks it.
- `project_name` and `design_root` rewrite identity tokens in `CLAUDE.md` only (`rewrites` in the registry; `apply` does it, never hand-edit them). Every other instruction file writes `tb_top_<project>` / `<project>_sequence_lib` and refers to CLAUDE.md for the design root.
- Module-level values and everything under `tb_top/` belong to `/new-verification`.
