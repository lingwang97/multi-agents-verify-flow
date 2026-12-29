# CLAUDE.md

UVM-1.2 (SystemVerilog) verification environment for the design `chip`. Mostly generated from JSON by Python scripts, then hand-extended: per-module UVCs, a top env that assembles them, and the `wsim` shell/Makefile flow (VCS + Verdi, LSF dispatch, DPO).

- Launch Claude Code from `verify/` (this directory). Hooks, settings, agents, skills and rules all live in `verify/.claude/`; the repo root has no Claude config.
- Design database (RTL, IP, netlists, register table): repo-root relative (design root: `hdl`); a new project records its own with `/new-project`.
- `verify/` is the single UVM tree in the repo. Module list/state, bring-up checklist, open gaps and the machine/tool record: `docs/memory/arch_memory.md` — read it before structural changes (new module, flow branch, skill/script edit); framework maintenance rules R1–R9 live in `.claude/rules/maintenance.md`.
- Path-scoped rules in `.claude/rules/` load when you open matching files: `oeda-verilator.md` + `uvm-architecture.md` (`*.sv`), `generated-assembly.md` (template-pure assembly files), `filelists.md` (`*.f`), `flow-scripts.md` (`script/sflow`, deploy, `utils/`), `ral.md` (RAL / register table).

## Commands

Two flows, both run from the repo-root `sim/` (sibling of `verify/`; machine setup: `docs/ops/eda_setup.md`):

```bash
bash ../verify/script/file_manage.sh     # deploy the flow scripts into sim/ after a change under script/
./wsim_oeda -c <case>                    # oEDA: Verilator, local, FST waves - develop and debug here
./wsim -c <case>                         # VCS (Verdi, LSF, DPO): the golden reference and sign-off flow
./wsim_oeda -h ; ./wsim -h               # all options: -m <mod>, regression groups, coverage, seed, plusargs, ...
python3 ../verify/script/env_tools/progress.py [--watch 60]   # progress of every module: text summary + sim/progress/index.html
```

- **Pass** = simulator exit 0 and no `UVM_ERROR`/`UVM_FATAL` in the `sim.log` of the run; the results of an invocation are in `sim/uvm_scratch[_oeda]_<target>_<timestamp>.../result.txt`.
- **debug_agent runs every simulation, oEDA and VCS**; no other agent starts one, the main session only in a task the user assigned to it directly.
- **Load the `sim-flow` skill** before you dispatch, propose or start runs, or judge or debug a result: which cases an edit needs, seeds, waiting, result files, approval tiers, coverage, triage. debug_agent has it from the start.
- The system-level flow (`tb_top_chip.sv` + `uvm.f`) is not runnable until the system bring-up instantiates the design's DUT in that top (arch §1); block and subsystem cases select their own top by a macro (`sim-flow`).
- Per-module DUT facts, case macros and quirks: `docs/modules/<mod>.md`. Campaign reports: `docs/reports/`.

## Regenerating the environment

- `script/uvm_env_config_template.json` is the source of truth for which modules and subsystems exist; `script/env_tools/gen_uvm_env.py --guvc` generates the tree from it.
- What may be edited by hand:
  - **Module-private files** (`uvc/<mod>/`, the `<mod>_*` and `<ss>_*` tests, sequences, case JSON, block / subsystem tops and filelists): generated once, never overwritten - hand extension is safe.
  - **Assembly files** (`env/top_env.sv` and its packages, base test/sequence, `json/module.json`, `uvm.f`, `tb_top/component/`): rewritten on every run - never hand-edit them, change the template in the generator.
  - **User-maintained skeletons** (the system top `tb_top/tb_top/tb_top_chip.sv`, `env/top_scoreboard.sv`, `env/top_coverage.sv`, the source lists): generated once, then filled by hand.
- The full lists, the config knobs with their generator-enforced rules, the commands and what to do before and after a run: `.claude/rules/generated-assembly.md`. It loads by itself only when a file it covers is opened - read it before you change the config or run the generator.

## Test cases

- Cases are JSON, not SV: `json/case/<mod>.json`, indexed by `json/module.json` (global/UVM-wide macros live there; subsystem case files `json/case/<ss>.json` join the same `modules` map, so `-m <ss>` and the regression groups cover them unchanged). Entry fields: regression booleans `stage1`/`stage2`/`smoke`/`full`; `codecoverage` (`"false"`: no coverage from this case, not even with `-cm` / `-covrpt`); `iteration`; `UVM_TESTNAME` (the key may differ from the class name); `VCS_MACRO_OPT` (compile `+define+`s); `VCS_PLUSARGS_OPT` (runtime plusargs). Never hand-edit list files.
- New leaf test: use the add-test-case skill (scaffolds test + seq + JSON entry, system, block or subsystem level), guided by `.claude/skills/add-test-case/test_case_dev_manual.md`. Current blockers: arch §2.

## Conventions

- Naming is load-bearing: module `foo` ⇒ class prefix `foo_`, package `foo_pkg`, interface `foo_if`, config-db keys `foo_vif`/`foo_cfg`, macro guards `__FOO_*__`. The generators assume it. Structural UVM facts (UVC pattern, top assembly, base classes, runtime toggles, DUT/interface wiring): `.claude/rules/uvm-architecture.md`.
- `script/` is the source of truth; `sim/wsim*`, `tb_top/scripts/` and `utils/` are deployed copies — edit under `script/`, then rerun `script/file_manage.sh`. Project-level flow settings live only in `script/sflow/flow_env.sh`; details: `.claude/rules/flow-scripts.md`, RAL: `.claude/rules/ral.md`.
- Language: conversational output (replies, reports and every question to the user - AskUserQuestion questions, options, previews) is in Chinese; every file written into the project is in English.
- Project facts, decisions and open items go into the files under `docs/` (map: ops §4), not into Claude Code's auto memory: that is kept per user and machine and does not travel with the repository.
- Committed files may carry shared-root absolute paths (`/eda/...`, `/tools/...`, `/project/...` - tool and design installs every user reaches) but never user-level absolute paths (`/home/<user>/...`, `/Users/...`): write those as `$HOME/...` or through a variable (`$UVM_HOME`). When the project defines `eda_root` (`/new-project` P1), tool paths in `flow_env.sh` are written as `$EDA_ROOT/...` and the rc exports it. `new_project.py check` warns on user-level paths in `flow_env.sh` and `answers.json`. A design database outside the repo is set once, as the design root, through `/new-project`.

## Multi-agent verification flow

- The main session is the **leader**: it schedules the `.claude/agents/` subagents (spec2json/json2env/dev/debug/deliver/review; one editing dev/debug instance per module) and edits files itself only for verification-flow code and for tasks the user assigns to it directly; other module verification work goes to the agents (scope and approvals: ops §0). debug_agent runs VCS within the approval tiers of the `sim-flow` skill (`vcs.md`). Rules (roles, tiered confirmation, scheduling, passrate/coverage, hooks, doc map): `docs/ops/multi_agent_ops.md` - the leader reads its §1-§3 before the first sub-agent dispatch or VCS run of a session, and `vcs.md` of the `sim-flow` skill before it proposes, dispatches or starts a VCS run; both again after a context compaction.
- Hard rails (path_guard hook, ops §6): agents write only under `verify/`, `deliver_bridge/`, `sim/`; sub-agent edits of source-of-truth files and new reference models need the user (prompt in default mode, blocked in auto mode); only the leader commits, with a `COMMIT_APPROVED=1` prefix after user approval; in doc mode sub-agents read the design RTL only with a per-dispatch grant the user approved (ops §1 RTL access); only debug_agent starts simulations, VCS regressions, coverage, gate/post and DPO runs only with a grant the leader records after user approval (`vcs.md`).
- On a brand-new verification request the leader runs the intake procedure (`/new-verification` skill). A new chip project is bootstrapped by `script/new_project/bootstrap.sh` and parameterized with `/new-project` first; later framework versions come in with `/new-project sync <framework-repo>`.
