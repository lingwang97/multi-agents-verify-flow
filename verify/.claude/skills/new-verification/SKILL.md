---
name: new-verification
description: Intake procedure for a brand-new verification requirement. The leader checks the project setup, asks for the verification inputs (specification / RTL location), proposes the standard pipeline (spec2json_agent → json2env_agent → design inputs → dev_agent / debug_agent → review_agent → deliver_agent) with per-stage scope and skip hints, then drives the interactive steps - config and register-table confirmation, and the design-input step that scans the design sources and proposes the file lists for the user to confirm. Use when a new module/feature-set/level verification effort starts, or when the user invokes /new-verification.
argument-hint: "<requirement>"
---

# New-requirement intake (leader)

The leader runs this procedure on every brand-new verification request, for the requirement at the end. This skill is the canon of the intake; roles and dispatch are in the `lead-flow` skill, approvals in `docs/framework/approvals.md`.

`NP` = `python3 script/new_project/new_project.py`, run from `verify/`. Every value the procedure needs is a registry variable of stage `verification` (`script/new_project/vars.json`), read with `NP detect|scan`, recorded with `NP set` and written with `NP apply --stage verification` only after the user confirms. Interview style everywhere: AskUserQuestion, at most 4 questions per call, options = detected/scanned candidates (with where they came from), "keep current", default, "defer"; free text through "Other". Questions to the user follow the reply language of the CLAUDE.md Language rule (`reply_language`), whatever language the skill text, the registry prompts and the `NP` output are in: translate the variable prompts, option labels and table headers; variable ids, paths, commands and values stay verbatim.

## Trigger test

Run this only when the request starts a NEW verification effort (new module, new feature set, new level). A continuation request ("continue debugging <mod>") gets only a next-step proposal, never the full pipeline. Before proposing, do a light state check: arch §0 (does the module exist? block support?), taskboard (in-flight work), `docs/features/<mod>/` (existing feature lists), relevant memories.

## Step 0 - project check

In a bootstrapped repo (`script/new_project/answers.json` has `bootstrapped_from`) run `NP status --stage project`; if project values are still pending, offer `/new-project` first (run it now / continue anyway).

## Step 1 - verification inputs

`NP detect --stage verification`; ask `spec_dir` (architecture/design/plan documents, or `none` = pre-research mode on reference RTL) and `rtl_dir` (inside the design database; design root: `verify/CLAUDE.md`); `NP set`. `spec_dir` sets the RTL-access mode (`docs/framework/approvals.md` "RTL access"); both go into the plan table and the spec2json_agent task.

## Step 2 - plan table and decision

Present the stages as a plan table personalized to the requirement; per stage state what it would do HERE, the inputs it uses, expected outputs, and whether it can be skipped with the reason:

| Stage | Agent | What it does here | Skip when |
|---|---|---|---|
| 1 | spec2json_agent | level partition → `docs/features/sys_function_splits.md` + config proposal | module & levels already partitioned |
| 2 | json2env_agent | env build/update (`--guvc`, deploy); the smoke case is run by debug_agent | env for the target already exists (check arch §0 / fw_env_memory) |
| 2b | leader | design inputs: scan → suggested design file lists → user confirms → apply + check + lint | no RTL yet (defer all; rerun when it lands) |
| 3 | dev_agent_N | confirmed feature list + UVC/test/seq/coverage development, in case batches; alternates with stage 4 (`lead-flow` skill "Handover") | — (core stage) |
| 4 | debug_agent_N | every simulation: oEDA debug → VCS regressions (recommended from passrate ≥ 80%; single cases any time) & convergence | — (core stage) |
| 5 | review_agent | independent review of code and checks, false passes included, once the module regression on oEDA passes and best before the first VCS regression of stage 4; P0/P1/P2 report | the user leaves it out, e.g. for a simple module. Keeping it plans the stage only: the leader asks again before each review (`lead-flow` skill "Review") |
| 6 | deliver_agent | status feedback to the design side | optional — user decides |

Ask via AskUserQuestion: (a) adopt the full pipeline; (b) adopt with named stages skipped; (c) custom instructions. The pipeline is an entry suggestion only - **it never bypasses existing gates** (spec2json_agent / json2env_agent invocation approvals, feature-list confirmation, approvals of framework files and decision records all still apply, per `docs/framework/approvals.md` and the charters). Write the decision and the final plan to `docs/memory/leader_taskboard.md` and update it at every stage transition.

## After stage 1 - partition, config and register table

Partition choice: first print every proposal's `config_view.py --brief` output (one line per level: members with agent role, RAL, adapter, frontdoor) in the reply, one code block per proposal under its letter, copied verbatim from the report (never redrawn or trimmed). Then one AskUserQuestion (single select), one option per spec2json_agent proposal, the recommended one first; the user sees only label and description of an option, so the label carries the letter and the description one sentence on what sets the proposal apart. The full text diagram and `--env` text stay in the report and the SVGs - point the user to them for detail. Before asking, name the run directory spec2json_agent reported (`sim/spec2json_proposals/<run>/` in the repo-root `sim/`, i.e. `../sim/` from `verify/`) and list each proposal's SVGs - the level diagram `<letter>.svg` and the env-structure set `<letter>_env_*.svg` - so the user can open them in a browser. Say in the question that a subsystem given as a config `subsystems` entry is generated by `--guvc`, while one drawn only from a `--subsystem` sketch is planning-only. Ask spec2json_agent to shortlist when it returned more than 4. With a single proposal the question still needs two options: "adopt it" (its brief view printed before, as above) and "ask for changes" (the user's notes go back to spec2json_agent); give spec2json_agent's reason for having no alternative in the question.

Then AskUserQuestion on spec2json_agent's config proposal, including the top-level `enable_ral` / `has_top_if_cfg` / `ral_frontdoor` (which module's bus carries system register access; empty = backdoor only) (registry owner spec2json_agent). If `enable_ral` is true, ask `reg_table`: candidates from `NP scan` (CSVs carrying the RalGen columns), current value, "defer"; `NP set reg_table=...` and `NP apply --stage verification` (writes `WSIM_REG_TABLE`). spec2json_agent then writes the approved config and freezes the structure baseline from it (`docs/structure/baseline/`, the user's partition + config confirmation recorded as `--note`; `.claude/skills/lead-flow/structure-baseline.md`); `NP check --stage verification` compares the top-level values: record the confirmed ones with `NP set` (`subsystems` is JSON - `NP set subsystems=@<file>.json`); an owner value with no recorded answer is reported from the config as is.

Then start the progress view: run `python3 script/env_tools/progress.py` once and give the user the path of `sim/progress/index.html` (repo root) and the `--watch 60` command for a terminal of their own. From here on refresh it as the `lead-flow` skill "Progress view" says.

## After stage 2 - when modules were added or removed

The R2 sync rewrote the state docs (arch §0/§2, `docs/modules/`): ask the user to run `/doctor prompt-audit docs/` (user-typed); findings are fixed with approval. Instruction files name no modules (maintenance.md R1), so they need no audit here. Not needed when only design lists changed. (`/new-project` asks for the same audit once, before this intake.)

## Stage 2b - design inputs (after json2env_agent's `--guvc` created `tb_top/`)

`NP scan --markdown`, then per list variable present the scan suggestion with its reasons and confidence and, on a rerun, the +added/-removed diff against the current list, printed in the reply before the question; an option's description only sums it up (e.g. "+3 / -1 files").

- Round A: `rtl_files` (a design-side filelist referenced with `-f`, or `-F` when its relative paths are relative to the list itself, vs the explicit scanned list), `include_dirs`, `rtl_define_files`, `ip_files`, `rtl_tops`.
- Round B (gate level, default "defer"): `gate_files`, `gate_ip_files`, `std_libs`, `gpls_libs`.

The scan WARN lines (modules, packages or macros used but defined nowhere in the scan, each with a location and its `ifdef branch) and the `ifdef switches it lists are design questions for the user - a missing IP/package file, or a macro/target switch that belongs in `rtl_define.f`; ask, do not guess.

Summary table → confirm → `NP apply --stage verification` → `NP check --stage verification --lint [--define NAME[=VAL]]` (Verilator lint of the lists, `--define` for a target switch not yet in `rtl_define.f`; where Verilator is not on PATH, run the printed command where it is) → deferred items: one taskboard row for all of them, pointing at `NP status --stage verification` (`answers.json` holds the list); one fw_env entry. Later `--guvc` runs keep them. The scan reads structure only (file, module, package, include names); it is not RTL behaviour reading, so the rule of `docs/framework/approvals.md` "RTL access" does not apply - in doc mode its hierarchy output feeds the file lists and the tb_top DUT wiring, not the spec analysis.

## New chip

A new chip project is first bootstrapped (`script/new_project/bootstrap.sh`, run by the user) and parameterized with `/new-project` (project stage: identity, design root, tools, server settings, language); that skill ends by asking whether to start this intake. A newer framework version is pulled into an existing project with `/new-project sync <framework-repo>`.

Requirement: $ARGUMENTS
