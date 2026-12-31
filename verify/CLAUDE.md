# CLAUDE.md

UVM-1.2 (SystemVerilog) verification environment for the design `chip`. Mostly generated from JSON by Python scripts, then hand-extended: per-module UVCs, a top env that assembles them, and the `wsim` shell/Makefile flow (VCS + Verdi, LSF dispatch, DPO).

- Launch Claude Code from `verify/` (this directory). Hooks, settings, agents, skills and rules all live in `verify/.claude/`; the repo root has no Claude config.
- Design database (RTL, IP, netlists, register table): repo-root relative (design root: `hdl`); a new project records its own with `/new-project`.
- `verify/` is the single UVM tree in the repo. Module list/state, bring-up checklist, open gaps and the machine/tool record: `docs/memory/arch_memory.md` — read it before you add or remove a module or bring up a subsystem or the system level. Before a framework change (skill, script, rule, hook) read the maintenance rules R1–R9 in `.claude/rules/maintenance.md`.
- Path-scoped rules in `.claude/rules/` load when you open matching files: `oeda-verilator.md` + `uvm-architecture.md` (`*.sv`), `generated-assembly.md` (generated files), `filelists.md` (`*.f`), `flow-scripts.md` (`script/sflow`, `script/utils`, deploy), `ral.md` (register tools, `ral/`), `hooks.md` (`.claude/hooks/`), `maintenance.md` (framework files).

## Commands

Two flows, both run from the repo-root `sim/` (sibling of `verify/`; machine setup: `docs/framework/eda_setup.md`):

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

## Generated files

`script/env_tools/gen_uvm_env.py --guvc` generates most of the tree from `script/uvm_env_config_template.json`; after that the files are developed by hand for the project. Who changes which file (canon: `.claude/rules/generated-assembly.md`):

- **Module and subsystem files** (everything named after one: `uvc/<mod>/`, tests, sequences, case JSON, tops, filelists) and the **shared environment files** (`env/`, base test/sequence, `json/module.json`, `uvm.f`, source lists, system top): dev_agent and debug_agent edit them without asking; the shared ones only when the dispatch names them, one instance at a time.
- **Framework files** (`script/`, `.claude/`, this file, `docs/framework/`, the templates under `docs/`; deployed copies `utils/`, `tb_top/scripts/`, `sim/wsim*`) and the **records of the user's decisions** (environment config, `docs/structure/baseline/`, `accepted.json`): only after the user confirmed.
- A generator rerun merges its changes into the existing files and keeps hand edits. What only this project needs goes into the generated file; what every project would need is a framework suggestion in the report.

Load the `env-gen` skill before you change the config or run the generator; normally json2env_agent does both, after user approval.

## Test cases

- Cases are JSON entries, not SV: `json/case/<mod>.json` (subsystem: `<ss>.json`), indexed by `json/module.json`, which also holds the macros of all modules. The run lists are built from them - never write those by hand. Keys: `.claude/skills/env-dev/test-case.md` "JSON entry".
- New test: the `add-test-case` skill scaffolds test, sequence and JSON entry. Before you fill it, or write, change or review UVC code, load the `env-dev` skill: what each component must do, where expected values come from, the definition of done. dev_agent and review_agent have it from the start. Current blockers: arch §2.

## Conventions

- Naming is load-bearing: module `foo` ⇒ class prefix `foo_`, package `foo_pkg`, interface `foo_if`, config-db keys `foo_vif`/`foo_cfg`, macro guards `__FOO_*__`. The generators assume it. Structural UVM facts (UVC pattern, base classes, DUT/interface wiring): `.claude/rules/uvm-architecture.md`.
- `script/` is the source of truth; `sim/wsim*`, `tb_top/scripts/` and `utils/` are deployed copies — edit under `script/`, then rerun `script/file_manage.sh`. Project-level flow settings live only in `script/sflow/flow_env.sh`; details: `.claude/rules/flow-scripts.md`, RAL: `.claude/rules/ral.md`.
- Language: conversational output (replies, reports and every question to the user - AskUserQuestion questions, options, previews) is in Chinese; every file written into the project is in English. What tools read stays in English in any case, with a half-width colon: section headings, table columns, field names, stage tags and status words (`no` and `none` included) of the templates under `docs/`, of the taskboard and of `docs/structure/`; JSON keys and code identifiers.
- Project facts, decisions and open items go into the files under `docs/` (map: `docs/framework/doc_map.md`), not into Claude Code's auto memory: that is kept per user and machine and does not travel with the repository.
- Committed files may carry shared-root absolute paths (`/eda/...`, `/tools/...`, `/project/...` - tool and design installs every user reaches) but never user-level absolute paths (`/home/<user>/...`, `/Users/...`): write those as `$HOME/...` or through a variable (`$UVM_HOME`). When the project defines `eda_root` (`/new-project` P1), tool paths in `flow_env.sh` are written as `$EDA_ROOT/...` and the rc exports it. `new_project.py check` warns on user-level paths in `flow_env.sh` and `answers.json`. A design database outside the repo is set once, as the design root, through `/new-project`.

## Multi-agent verification flow

- The main session is the **leader**: it schedules the `.claude/agents/` subagents (spec2json_agent, json2env_agent, dev_agent, debug_agent, review_agent, deliver_agent; one editing instance of dev_agent or debug_agent per module) and edits files itself only for verification-flow code and for tasks the user assigns to it directly; other module verification work goes to the agents (scope: `lead-flow` skill). debug_agent runs VCS within the approval tiers of the `sim-flow` skill (`vcs.md`). **The leader loads the `lead-flow` skill before the first sub-agent dispatch or VCS run of a session** (roles, dispatch, handover, completion, escalation) and reads `vcs.md` of the `sim-flow` skill before it proposes, dispatches or starts a VCS run, again after a context compaction. Who approves what and how RTL access is requested: `docs/framework/approvals.md`.
- Hard rails (path_guard hook, `.claude/rules/hooks.md`): agents write only under `verify/`, `deliver_bridge/`, `sim/`; sub-agent edits of framework files and of the records of user decisions need the user (prompt in default mode, blocked in auto mode); only the leader commits, with a `COMMIT_APPROVED=1` prefix after user approval; in doc mode sub-agents read the design RTL only with a per-dispatch grant the user approved; review_agent runs only with a grant the leader records after the user approved that review; of the sub-agents only debug_agent starts simulations, VCS regressions, coverage, gate/post and DPO runs only with a grant the leader records after user approval (`vcs.md`).
- On a brand-new verification request the leader runs the intake procedure (`/new-verification` skill). A new chip project is bootstrapped by `script/new_project/bootstrap.sh` and parameterized with `/new-project` first; later framework versions come in with `/new-project sync <framework-repo>`.
