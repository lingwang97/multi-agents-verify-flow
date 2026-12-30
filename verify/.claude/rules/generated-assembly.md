---
paths:
  - "env/*.sv"
  - "json/module.json"
  - "test/base_test.sv"
  - "seq/base_seq.sv"
  - "seq/*_sequence_lib.sv"
  - "seq/sys_init_seq.sv"
  - "seq/exit_chk_seq.sv"
  - "tb_top/filelist/uvm.f"
  - "tb_top/macro/tb_define.sv"
  - "tb_top/component/*.sv"
  - "script/env_tools/gen_uvm_env.py"
  - "script/env_tools/gen_uvc.py"
  - "script/uvm_env_config_template.json"
---

# File classes: who changes what, and when the user is asked (canonical home)

`script/env_tools/gen_uvm_env.py --guvc` generates the environment once; from then on it is developed by hand for the needs of the project. Only the framework itself and the records of the user's decisions are protected.

## File classes

| Class | Files | Who changes it | User asked first |
|---|---|---|---|
| **Framework** | `script/`, `.claude/`, `CLAUDE.md`, `README.md`, `docs/framework/`, the templates and READMEs under `docs/` and `deliver_bridge/`; the deployed copies `utils/`, `tb_top/scripts/`, `sim/wsim*` | the leader, or the agent it dispatches with the user's approval; the copies only through `script/file_manage.sh` | **yes** |
| **Decision records** | `script/uvm_env_config_template.json`, `docs/structure/baseline/`, `docs/structure/accepted.json` | whoever records the decision of the user | **yes** |
| **Module and subsystem files** | list below | dev_agent develops them, debug_agent fixes them; each only its own module or subsystem | no |
| **Shared environment files** | list below | dev_agent, the files its dispatch names; debug_agent for a fix, under the same condition | no |
| **Tool output** | `ral/`, `.gen_base/`, the runs under `sim/` | nobody by hand: rerun the tool | - |

path_guard asks for (default mode) or blocks (auto mode) a sub-agent's Write/Edit of the two protected classes and of nothing else in the environment.

- **Module files**: `uvc/<mod>/`, `test/<mod>_test.sv`, `seq/<mod>_seq.sv`, `seq/comm_<mod>_methods.sv`, `json/case/<mod>.json`, `intf/<mod>_if_conn.sv` and `_gpls.sv`; with a block level also `<mod>_block_base_test.sv` / `_seq.sv`, `tb_top_<mod>.sv`, `uvm_blk_<mod>.f`, `tb_top_<mod>.f`.
- **Subsystem files**: `<ss>_subsys_base_test.sv` / `_seq.sv`, `json/case/<ss>.json`, `tb_top_<ss>.sv`, `uvm_subsys_<ss>.f`, `tb_top_<ss>.f`.
- **Shared environment files** (every module compiles or depends on them, so one instance edits them at a time):
  - `env/top_env.sv`, `top_vseqr.sv`, `top_pkg.sv`, `top_if.sv`; `test/base_test.sv`; `seq/base_seq.sv`, `seq/<project>_sequence_lib.sv`; `json/module.json`; `tb_top/filelist/uvm.f`; `tb_top/macro/tb_define.sv`; `tb_top/component/`: most have an entry per module, which the generator adds for a new one.
  - Skeletons to fill in: the system top `tb_top_<project>.sv` / `.f` (chip DUT instance, clocks/reset, UPF); `env/top_scoreboard.sv` and `env/top_coverage.sv` (checks and coverage across modules); `env/top_if_pc.sv` (top interface signals, SVA, coverage; only with config `has_top_if_cfg: true`); `seq/sys_init_seq.sv`, `seq/exit_chk_seq.sv`; `intf/top_if_conn.sv` and `_gpls.sv`; `tb_top/config/*.cfg`; `tb_top/macro/rtl_define.f`.
  - Source lists in `tb_top/filelist/` (`rtl_file_lst.f`, `ip_file_lst.f`, `gate_file_lst.f`, `gate_ip_file_lst.f`, `lib_lst.f`, `gpls_lib_lst.f`, `include.f`): the design-input step of `/new-verification` fills them. Name a correction in the report, so that the leader runs the step again.

## Who works when

| Situation | Who | What |
|---|---|---|
| first generation | json2env_agent | generates and deploys, fills nothing in |
| module development | dev_agent, one per module | the module files, DUT wiring included |
| subsystem or system bring-up, work on shared files | one dev_agent at a time | the subsystem files and the shared files the dispatch names |
| a case fails | debug_agent | fixes by `.claude/skills/sim-flow/triage.md` section 7 |
| config or template changed | json2env_agent | reruns the generator, which merges the change into the existing files and keeps hand edits (`env-gen` skill); overlaps go to dev_agent |

## Generated file or template?

- **Only this project needs it**: change the generated file, without asking. A template that leaves something to be filled in is not a defect.
- **Every project would meet it** (a wrong or weak form of the generic code): fix the generated file for this project and put a **framework suggestion** into the report: template, what is wrong, proposed text. The leader changes the template after the user agreed; the next run merges it into the existing files.

## Editing the templates

A template change is a framework change: user approval first. A rerun of the generator merges it into the files that exist (`env-gen` skill).

- The `OPEN_EDA` guards of generated files come from the templates and are needed by both flows - keep them. What they do, all VCS-safe:
  - system top and block tops: guard the `sdf_annotate` `program` block; `dump_wave`: adds an FST branch
  - `top_pkg`: skips `` `include "uvm_pkg.sv" `` (VCS resolves it through `-ntb_opts uvm-1.2`, Verilator compiles `$UVM_HOME/src/uvm_pkg.sv`)
  - `base_seq` / `base_test` and the block and subsystem bases: `uvm_config_db` through a class-scope typedef; `<mod>_monitor`: `print_monitor_status` returns `void`
  - no guard, but needed by Verilator: `vif_declare` and the tops assign the vif and publish it in one `initial`
- Templates are Python strings: an SV escape such as `"\n"` must be written `\\n` in the template, or the generated file gets a raw line break inside a string literal (Verilator: syntax error).
