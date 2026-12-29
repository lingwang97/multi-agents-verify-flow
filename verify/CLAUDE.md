# CLAUDE.md

UVM-1.2 (SystemVerilog) verification environment for the design `chip`. Mostly generated from JSON by Python scripts, then hand-extended: per-module UVCs, a top env that assembles them, and the `wsim` shell/Makefile flow (VCS + Verdi, LSF dispatch, DPO).

- Launch Claude Code from `verify/` (this directory). Hooks, settings, agents, skills and rules all live in `verify/.claude/`; the repo root has no Claude config.
- Design database (RTL, IP, netlists, register table): repo-root relative (design root: `hdl`); a new project records its own with `/new-project`.
- `verify/` is the single UVM tree in the repo. Module list/state, bring-up checklist, open gaps and the machine/tool record: `docs/memory/arch_memory.md` — read it before structural changes (new module, flow branch, skill/script edit); framework maintenance rules R1–R9 live in `.claude/rules/maintenance.md`.
- Path-scoped rules in `.claude/rules/` load when you open matching files: `oeda-verilator.md` + `uvm-architecture.md` (`*.sv`), `generated-assembly.md` (template-pure assembly files), `filelists.md` (`*.f`), `flow-scripts.md` (`script/sflow`, deploy, `utils/`), `ral.md` (RAL / register table).

## Commands

VCS flow — the golden reference (Linux host with VCS/Verdi on PATH and a license - machine setup: `docs/ops/eda_setup.md`; LSF dispatch optional). Run from the repo-root `sim/` (sibling of `verify/`; `wsim` is deployed there by `file_manage.sh`):

```bash
./wsim -c <case>                         # run one test case; several: -c <case>,<case>,...
./wsim -c <case> -fsdb                   # + dump FSDB waveform (forces iteration=1)
./wsim -c <case> -seed <n>               # repeat a run with its seed (default: random)
./wsim -m <mod>                          # run all tests of module <mod>
./wsim -smoke | -stage1 | -stage2 | -full   # regression groups (from case JSON flags)
./wsim -l gate|post -corner typ|bst|wst  # gate/post-layout sim with SDF
./wsim -m <mod> -cm                      # coverage (code, SVA, covergroups); -m / groups merge it with urg into cov_<design>/
./wsim -m <mod> -cm -cm_merge modules|split|all|list   # cases of a design compiled with different macros: how to merge them (ops §3) | only list them
./wsim -gui                              # launch Verdi GUI
./wsim -m <mod> -j 4                     # local run (no LSF): at most 4 compile/sim jobs at a time (default WSIM_LOCAL_MAX_JOBS)
./wsim -m <mod> -share_comp              # compile once for the cases with the same compile options (default off; when: ops §3)
./wsim -h                                # full option list
```

- One directory per invocation: `sim/uvm_scratch_<case|mod|group>_<timestamp>_<mtm>_<corner>_<level>/` (`-tag <t>` adds `_<t>` after the timestamp; `-nopostfix` drops the timestamp, and `-nopostfix -tag <t>` gives the fixed name `uvm_scratch_<case|mod|group>_<t>`) with `comp_<case>/` (compile; `simv.vdb` with `-cm`; with `-share_comp` links to the compile named in its `shared_with`), one `sim.log` per run, `result.txt` (every run + pass rate), `fail_wave.txt` (rerun commands for failures) and, when a `-fsdb` dump failed, `wave_error.txt` (a warning, the result does not change). With `-cm`, a `-m`/group run also merges the coverage databases per compiled design (`<mod>` block level, `<ss>` subsystem, `top` system level) into `cov_<design>/` (`cov_<design>.cfg<N>/` with `-cm_merge split`; who chooses the mode: ops §3): `merged.vdb`, `urgReport/`, `merge_list.txt` - only cases whose runs all passed are merged, the excluded ones are listed; a urg problem is a warning and never changes the pass rate.
- Pass = no `UVM_ERROR`/`UVM_FATAL` in `sim.log`; other `result.txt` statuses: `FAIL`, `compile_error`, `sim_timeout`/`compile_timeout` (stopped by `-timeout`), `license_error`, `sim_setup_error`. An invocation with nothing to run also closes `result.txt` (`pass rate is: 0%. no run: ...`) and exits 1. Runtime plusargs: `./wsim -c <case> +NAME=value ...` (also `wsim_oeda`; placed before the case JSON plusargs, so they win).

## Open-source EDA flow (oEDA: `wsim_oeda`, Verilator)

Local fast-iteration flow, run natively on Linux: Verilator (>= 5.054; OSS CAD Suite or a standalone install) + UVM-1.2 + FST waves + `verilator_coverage`. Machine setup: `docs/ops/eda_setup.md`.

```bash
# from the repo-root sim/
bash ../verify/script/file_manage.sh     # deploys sim/wsim_oeda next to sim/wsim
./wsim_oeda -c <case>                    # build + run one case (FST dump on by default); several: -c <case>,<case>,... (waves off)
./wsim_oeda -c <case> -seed <n>          # repeat a run with its seed, 1 or higher (iteration forced to 1, like wsim; default: random)
./wsim_oeda -m <mod>                     # all cases of a module (waves off; -wave to dump)
./wsim_oeda -smoke | -stage1 | -stage2 | -full   # regression groups (same selection as wsim)
./wsim_oeda -m <mod> -j 4                # parallel simulations (default 2; builds run one at a time)
./wsim_oeda ... -nowave | -covrpt        # no waves / + verilator_coverage report
./wsim_oeda ... -tag <t> | -nopostfix    # name added to the dir / no timestamp (fixed name; rerun starts clean)
python3 ../verify/script/env_tools/run_scope.py -m <mod> [--vcs]   # after an edit: the affected cases and the command to run (ops §3)
python3 ../verify/script/env_tools/cov_gaps.py -t <mod>   # holes of the newest -covrpt run: zero-hit DUT points, stuck bits
python3 ../verify/script/env_tools/progress.py [--watch 60]   # progress of every module: text summary + sim/progress/index.html
```

- Limits: covergroups are parsed but not collected (`*_coverage.sv` converges on VCS only); only simple constraints; no SVA (dual-track rule: `.claude/rules/oeda-verilator.md`); no gate/post level. VCS stays the sign-off flow (`.claude/rules/two-flow.md`).
- Builds are shared: cases with the same filelist, defines and wave/coverage flags use one Verilator build in `sim/oeda_build/`, rebuilt automatically when a source changes (`WSIM_OEDA_COV=none` regenerates the RAL without covergroups). One invocation dir per run, like wsim: `sim/uvm_scratch_oeda_<case|mod|group>_<timestamp>/` (`-tag <t>` adds `_<t>`, `-nopostfix` drops the timestamp; a rerun of a fixed name starts clean) holding `comp_<case>/` (build link into `oeda_build/` + `build_dir` pointer), `sim_<case>_iterN/` (one dir per run), `result.txt` (every run, closed by the `pass rate is:` line - its presence marks a finished invocation, in both flows), `fail_rerun.txt` (rerun commands, groups), `case_list.txt` (the selected cases and their runs, written first), and with `-covrpt` `cov_report_<case>/` (+ merged `cov_<mod|group>/` for groups) - nothing is written outside the invocation dir, so concurrent invocations never collide. Exit status 0 only when every run passed.
- Pass = simv exit 0 and no `UVM_ERROR`/`UVM_FATAL` in `sim_<case>_iterN/sim.log`. The `-covrpt` summary mixes TB+UVC+DUT; DUT-only numbers are in the annotated `cov_report_<case>/<dut>.v` (`%000000` = zero-hit, `~` = partial).
- **Block-level flow**: a case whose `VCS_MACRO_OPT` carries `+<MOD>_BLOCK_TEST` makes both flows compile `tb_top/filelist/uvm_blk_<mod>.f` with top `tb_top/tb_top/tb_top_<mod>.sv` instead of `uvm.f` (supported modules: arch §0). Block tests also use their own register-init config. The system-level flow (`tb_top_chip.sv` + `uvm.f`) is not runnable until the system bring-up instantiates the design's DUT in that top (arch §1) - RTL in the design root alone is not enough.
- **Subsystem-level flow**: a case whose `VCS_MACRO_OPT` carries `+<SS>_SUBSYS_TEST` makes both flows compile `tb_top/filelist/uvm_subsys_<ss>.f` with top `tb_top_<ss>.sv` the same way (config `subsystems` entries; structure: `.claude/rules/uvm-architecture.md` "Subsystem level"). It shares the block branches of the Makefile (tb-relative filelists, RTL source lists, `+vcs+initreg+random` register init). Like the system top, `tb_top_<ss>.sv` needs the DUT instance hand-wired before real cases run; the inert `<ss>_smoke_subsys_test` validates compile + UVM phases without it.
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

- The main session is the **leader**: it schedules the `.claude/agents/` subagents (spec2json/json2env/dev/debug/deliver/review; one editing dev/debug instance per module) and edits files itself only for verification-flow code and for tasks the user assigns to it directly; other module verification work goes to the agents (scope and approvals: ops §0). debug_agent runs VCS within the ops §3 tiers (auto / proposed / confirm). Rules (roles, tiered confirmation, scheduling, passrate/coverage, hooks, doc map): `docs/ops/multi_agent_ops.md` - the leader reads its §1-§3 before the first sub-agent dispatch or VCS run of a session, and again after a context compaction.
- Hard rails (path_guard hook, ops §6): agents write only under `verify/`, `deliver_bridge/`, `sim/`; sub-agent edits of source-of-truth files and new reference models need the user (prompt in default mode, blocked in auto mode); only the leader commits, with a `COMMIT_APPROVED=1` prefix after user approval; in doc mode sub-agents read the design RTL only with a per-dispatch grant the user approved (ops §1 RTL access).
- On a brand-new verification request the leader runs the intake procedure (`/new-verification` skill). A new chip project is bootstrapped by `script/new_project/bootstrap.sh` and parameterized with `/new-project` first; later framework versions come in with `/new-project sync <framework-repo>`.
