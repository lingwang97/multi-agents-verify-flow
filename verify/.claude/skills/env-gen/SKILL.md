---
name: env-gen
description: How the UVM environment is generated from the config with gen_uvm_env.py - build, add or remove a module or subsystem, prune, port template changes into existing modules, structure check and state-doc sync; config.md next to it holds every config key and its rules. json2env_agent has it from the start. Use before running the generator or changing script/uvm_env_config_template.json.
---

# Generating the environment

`script/uvm_env_config_template.json` is the source of truth for which modules and subsystems exist; `script/env_tools/gen_uvm_env.py --guvc` generates the tree from it. Commands run from `verify/`.

**Who runs it**: json2env_agent, dispatched after user approval. The main session runs the generator itself only for framework work or a task the user assigned to it directly; otherwise it dispatches. Whoever generates starts no simulation: the smoke run belongs to debug_agent (`sim-flow` skill).

**What a run rewrites and what it keeps**: `.claude/rules/generated-assembly.md` "File classes" - read it before the first run.

## Before a run

1. The work tree is committed, or you are ready to restore it: assembly files are rewritten without a question.
2. A config change is approved by the user and follows `config.md` (next to this file). Check it before generating: `python3 script/env_tools/config_view.py [-c <cfg>] [--brief]` prints the levels and runs the generator's rule check.

## Build or update

```bash
python3 script/env_tools/gen_uvm_env.py -c script/uvm_env_config_template.json --guvc     # the whole tree
python3 script/env_tools/gen_uvc.py -n <name> -o <dir> [-t <bus_type>]                    # a single UVC (adapter only with -t)
bash script/file_manage.sh                                                                # deploy sim/wsim*, tb_top/scripts/, utils/
```

- Existing module-private files and user-maintained skeletons are skipped, assembly files are rewritten. A first build is followed by the deploy.
- **Never pass `--overwrite` or `gen_uvc.py --yes` on your own**: they rewrite existing UVCs, and the hand-written code in them is lost. When the task asks for it, run without `--yes` first and hand the listed files to the user for the decision.
- A new module gets an inert `<mod>_smoke_test` / `_seq`, a block-capable one also `<mod>_smoke_block_test`: a starting point that runs, not a test.
- The design file lists (`rtl_file_lst.f`, `include.f`, `ip_file_lst.f`, gate and lib lists) are filled by the leader's design-input step (`/new-verification` stage 2b), not here.

## Add or remove a module or subsystem

1. **Add**: the entry goes into the config, then `--guvc` generates its files.
2. **Remove**: take the entry out of the config, rerun `--guvc`, then list the orphans with `-c <cfg> --prune`. Check the list before `--prune --yes`: prune takes every directory under `uvc/` that has no module in the config, also a UVC made with `gen_uvc.py` or by hand. An entry that is not part of the removal goes to the user.
3. **State documents in the same change** (`.claude/rules/maintenance.md` R2): the module table in arch_memory §0, the gaps in §2, `docs/modules/<mod>.md`. Instruction files name no modules (R1), so they do not change.

## Port template changes into existing modules

After a framework sync or a change of the generator, `--guvc` refreshes the assembly files only; module-private files that exist are never regenerated.

1. Copy `script/` to a scratch tree (`sim/_tpl_check/verify/script/`) and run `--guvc` there with this project's config.
2. Compare every module-private file of the existing modules with the scratch copy, and report the template-side hunks per module (hand extensions are not findings).
3. Do not edit the files: after user approval dev_agent ports the hunks module by module.

## After a run

1. **Structure check**, when `docs/structure/baseline/` exists: `python3 script/env_tools/envdiag.py --compare docs/structure/baseline -o docs/structure/current --log "json2env <change>"`. Exit 2 = DRIFT (a baseline fact removed or changed without a user decision, or the config changed since the freeze): stop and report the diff; the user decides (`.claude/skills/lead-flow/structure-baseline.md`).
2. **`git diff`**: every changed line belongs to the change you made. A lost hand edit in an assembly file is restored through its template, not in the file.
3. **Smoke case for debug_agent**: `<mod>_smoke_block_test` for a block-capable module, `<ss>_smoke_subsys_test` for a subsystem.
4. **Log** every structure change (date / change / reason / impact) in `docs/memory/fw_env_memory.md`; a step that projects bootstrapped earlier must do by hand gets a `- Existing projects:` line of its own (`maintenance.md` R8).
