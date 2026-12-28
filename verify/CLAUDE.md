# CLAUDE.md

UVM-1.2 (SystemVerilog) verification environment for the design `chip`. Mostly generated from JSON by Python scripts, then hand-extended: per-module UVCs, a top env that assembles them, and the `wsim` shell/Makefile flow (VCS + Verdi, LSF dispatch, DPO).

- Launch Claude Code from `verify/` (this directory). Hooks, settings, agents, skills and rules all live in `verify/.claude/`; the repo root has no Claude config.
- Design database (RTL, IP, netlists, register table): repo-root relative (design root: `hdl`); a new project records its own with `/new-project`.
- `verify/` is the single UVM tree in the repo. Module list/state, bring-up checklist, open gaps and the machine/tool record: `docs/memory/arch_memory.md` — read it before structural changes (new module, flow branch, skill/script edit); framework maintenance rules R1–R9 live in `.claude/rules/maintenance.md`.
- Path-scoped rules in `.claude/rules/` load when you open matching files: `oeda-verilator.md` + `uvm-architecture.md` (`*.sv`), `generated-assembly.md` (template-pure assembly files), `filelists.md` (`*.f`), `flow-scripts.md` (`script/sflow`, deploy, `utils/`), `ral.md` (RAL / register table).

## Commands

VCS flow — the golden reference (Linux host with VCS/Verdi on PATH and a license - machine setup: `docs/ops/eda_setup.md`; LSF dispatch optional). Run from the repo-root `sim/` (sibling of `verify/`; `wsim` is deployed there by `file_manage.sh`):

```bash
./wsim -c <case>                         # run one test case
./wsim -c <case> -fsdb                   # + dump FSDB waveform (forces iteration=1)
./wsim -c <case> -seed 12345             # fixed seed (default: random)
./wsim -m <mod>                          # run all tests of module <mod>
./wsim -smoke | -stage1 | -stage2 | -full   # regression groups (from case JSON flags)
./wsim -l gate|post -corner typ|bst|wst  # gate/post-layout sim with SDF
./wsim -m <mod> -cm                      # coverage (code, SVA, covergroups); -m / groups merge it with urg into cov_<design>/
./wsim -gui                              # launch Verdi GUI
./wsim -m <mod> -j 4                     # local run (no LSF): at most 4 compile/sim jobs at a time (default WSIM_LOCAL_MAX_JOBS)
./wsim -h                                # full option list
```

- One directory per invocation: `sim/uvm_scratch_<case|mod|group>_<timestamp>_<mtm>_<corner>_<level>/` (`-tag <t>` adds `_<t>` after the timestamp; `-nopostfix` drops the timestamp, and `-nopostfix -tag <t>` gives the fixed name `uvm_scratch_<case|mod|group>_<t>`) with `comp_<case>/` (compile; `simv.vdb` with `-cm`), one `sim.log` per run, `result.txt` (every run + pass rate) and `fail_wave.txt` (rerun commands for failures). With `-cm`, a `-m`/group run also merges the coverage databases per compiled design (`<mod>` block level, `<ss>` subsystem, `top` system level) into `cov_<design>/`: `merged.vdb`, `urgReport/`, `merge_list.txt` - only cases whose runs all passed are merged, the excluded ones are listed; a urg problem is a warning and never changes the pass rate.
- Pass = no `UVM_ERROR`/`UVM_FATAL` in `sim.log`; other `result.txt` statuses: `FAIL`, `compile_error`, `sim_timeout`/`compile_timeout` (stopped by `-timeout`), `license_error`, `sim_setup_error`. An invocation with nothing to run also closes `result.txt` (`pass rate is: 0%. no run: ...`) and exits 1. Runtime plusargs: `./wsim -c <case> +NAME=value ...` (also `wsim_oeda`; placed before the case JSON plusargs, so they win).

## Open-source EDA flow (oEDA: `wsim_oeda`, Verilator)

Local fast-iteration flow, run natively on Linux: Verilator (>= 5.054; OSS CAD Suite or a standalone install) + UVM-1.2 + FST waves + `verilator_coverage`. Machine setup: `docs/ops/eda_setup.md`.

```bash
# from the repo-root sim/
bash ../verify/script/file_manage.sh     # deploys sim/wsim_oeda next to sim/wsim
./wsim_oeda -c <case>                    # build + run one case (FST dump on by default)
./wsim_oeda -c <case> -seed 1            # fixed seed (iteration forced to 1, like wsim)
./wsim_oeda -m <mod>                     # all cases of a module (waves off; -wave to dump)
./wsim_oeda -smoke | -stage1 | -stage2 | -full   # regression groups (same selection as wsim)
./wsim_oeda -m <mod> -j 4                # parallel simulations (default 2; builds run one at a time)
./wsim_oeda ... -nowave | -covrpt        # no waves / + verilator_coverage report
./wsim_oeda ... -tag <t> | -nopostfix    # name added to the dir / no timestamp (fixed name; rerun starts clean)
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

- `script/uvm_env_config_template.json` is the source of truth for which modules exist. Per-module knobs: `is_active`, `has_interface`, `has_config`, `adapter_type`, `enable_ral`, `has_tb_top`; `adapter_type: ""` = no adapter, non-empty generates the `reg2<bus>` adapter and requires `enable_ral: true`; `enable_ral: false` (default true) drops the RAL from block-level files, and a top-level `false` requires every module `false` + `adapter_type: ""` (ONE chip model) — both rules are generator-enforced. Top-level `ral_frontdoor` names the module whose UVC carries system-level register access (its adapter + sequencer are wired onto the chip map in `top_env`; the module needs `adapter_type` and `is_active: true`; empty = backdoor / hdl_path only, generator-enforced); `ral_hdl_path_root` (default `tb_top`) is the chip RAL backdoor root set at the system bring-up: the hierarchy the register table's HdlPath entries are relative to (usually the DUT instance; a TB model's path where one stands in for the register file). Subsystem level is a top-level `subsystems` list: each entry `{name, members, drive, desc[, ral_frontdoor]}` names the members and which of them receive external stimulus (`drive`, default all members; the others stay monitor-only), and `ral_frontdoor` the drive member whose adapter carries register access (default: the only adapter member if it drives, else none - with two or more adapter members it must be set); generator-enforced rules (name uniqueness across modules/project, members valid and one subsystem per module, `drive ⊆ members`, the `ral_frontdoor` rules) run through the same `config_errors` check the diagrams use. RalGen / reg-table behaviour: `.claude/rules/ral.md`.
- **Module-private files are generated once, never overwritten**: `gen_uvm_env.py` skips existing `uvc/<mod>/`, `<mod>_seq/test.sv`, `<mod>_block_base_*`, `<ss>_subsys_base_*`, `json/case/<mod>.json` + `json/case/<ss>.json`, `tb_top_<mod>.sv` + `tb_top_<ss>.sv`, `uvm_blk_<mod>.f` + `uvm_subsys_<ss>.f`/`tb_top_<mod>.f`/`tb_top_<ss>.f`, `<mod>_if_conn*` — hand extension is safe.
- **Assembly files are template-pure, rewritten on every run**: top_env, top_vseqr, top_pkg, top_if, base_seq/test, chip_sequence_lib, `json/module.json`, uvm.f, tb_define, and `tb_top/component/` (vif_declare, dump_wave, if_conn, tb_sdf). Never hand-edit them; lift changes into the `script/env_tools/gen_uvm_env.py` templates.
- **User-maintained skeletons are generated once, never overwritten**: the system top `tb_top/tb_top/tb_top_chip.sv` (chip DUT instance, clocks/reset, UPF - hand work of the system bring-up), the system-level env skeletons `env/top_scoreboard.sv`, `env/top_coverage.sv` (cross-module checking / coverage, created by `top_env`, each connecting itself to the module monitors) and - only with config `has_top_if_cfg: true` - `env/top_if_pc.sv` (top interface signals, SVA, coverage; included by the generated `env/top_if.sv`), `tb_top/filelist/` source lists, `tb_top/macro/rtl_define.f`, `tb_top/config/*.cfg`. The generator writes only the skeleton; the design content comes from the `/new-verification` design-input step, VCS configs by hand.
- Commit (or be ready to `git checkout --`) before regenerating; afterwards check `git diff` + one smoke run (`./wsim_oeda -c <mod>_smoke_block_test` for a block-capable module, `-c <ss>_smoke_subsys_test` when the config carries subsystems). `--guvc` also emits inert `<mod>_smoke_test`/`_seq` — a runnable starting point, not a real test.
- Module/subsystem add/remove (`--guvc`, then `--prune [--yes]` for orphans): json2env_agent charter. No instruction file names modules (the add-test-case skill reads `json/module.json`); only the state docs change - `.claude/rules/maintenance.md` R1/R2.

```bash
# from verify/ (the tools live in script/env_tools/, the config in script/)
python3 script/env_tools/gen_uvm_env.py --gcfg                          # emit a config template
python3 script/env_tools/config_view.py [-c <cfg>] [--svg <f>] [--mermaid] [--files]  # level diagram of a config + rule check
python3 script/env_tools/config_view.py -c <cfg> --brief [--title <t>]           # compact one-line-per-level preview (option previews)
python3 script/env_tools/config_view.py -c <cfg> --env | --env-svg <pfx> | --env-mermaid  # per-level UVM env structure (text / SVGs / Mermaid)
python3 script/env_tools/envdiag.py -c <cfg> -o <dir> [--overlay <ov.json>] [--text]   # env structure extracted from the generated code (Graphviz dot; --env/--env-svg use it)
python3 script/env_tools/envdiag.py -c <cfg> --freeze docs/structure/baseline --note "<confirmation>" | --compare docs/structure/baseline [--scope <mod>] [--strict]  # structure baseline (ops §2)
python3 script/env_tools/gen_uvm_env.py -c script/uvm_env_config_template.json --guvc   # generate UVCs + base_seq + base_test (--overwrite [--yes] rewrites existing uvc/<mod>/: hand edits are lost)
python3 script/env_tools/gen_uvc.py -n <name> -o <dir> [-t <bus_type>]  # single UVC (adapter only with -t; -p overrides parent dir; existing files that differ: lists them and stops, --yes rewrites them)
python3 script/env_tools/gen_uvm_env.py -c ... --prune [--yes]         # list/delete files of modules or subsystems gone from the config
```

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
