---
paths:
  - "env/top_env.sv"
  - "env/top_vseqr.sv"
  - "env/top_pkg.sv"
  - "env/top_if.sv"
  - "json/module.json"
  - "test/base_test.sv"
  - "seq/base_seq.sv"
  - "seq/*_sequence_lib.sv"
  - "tb_top/filelist/uvm.f"
  - "tb_top/macro/tb_define.sv"
  - "tb_top/component/*.sv"
  - "script/env_tools/gen_uvm_env.py"
  - "script/env_tools/gen_uvc.py"
  - "script/uvm_env_config_template.json"
---

# Generated environment: file classes, config knobs, generator (canonical home)

## File classes

- **Module-private files are generated once, never overwritten**: `gen_uvm_env.py` skips existing `uvc/<mod>/`, `<mod>_seq/test.sv`, `<mod>_block_base_*`, `<ss>_subsys_base_*`, `json/case/<mod>.json` + `json/case/<ss>.json`, `tb_top_<mod>.sv` + `tb_top_<ss>.sv`, `uvm_blk_<mod>.f` + `uvm_subsys_<ss>.f`/`tb_top_<mod>.f`/`tb_top_<ss>.f`, `<mod>_if_conn*` - hand extension is safe.
- **Assembly files are template-pure, rewritten on every run**: top_env, top_vseqr, top_pkg, top_if, base_seq/test, `<project>_sequence_lib`, `json/module.json`, uvm.f, tb_define, and `tb_top/component/` (vif_declare, dump_wave, if_conn, tb_sdf). Never hand-edit them: the next regeneration silently drops the change. Lift it into the matching template in `script/env_tools/gen_uvm_env.py` (source-of-truth edit: user approval).
- **User-maintained skeletons are generated once, never overwritten**; the design content comes from the `/new-verification` design-input step, VCS configs by hand:
  - the system top `tb_top/tb_top/tb_top_<project>.sv` (chip DUT instance, clocks/reset, UPF - hand work of the system bring-up);
  - `env/top_scoreboard.sv`, `env/top_coverage.sv` (cross-module checking / coverage, created by `top_env`, each connecting itself to the module monitors);
  - only with config `has_top_if_cfg: true`: `env/top_if_pc.sv` (top interface signals, SVA, coverage; included by the generated `env/top_if.sv`);
  - `tb_top/filelist/` source lists (`rtl_file_lst.f`, `ip_file_lst.f`, `gate_file_lst.f`, `gate_ip_file_lst.f`, `lib_lst.f`, `gpls_lib_lst.f`, `include.f`), `tb_top/macro/rtl_define.f`, `tb_top/config/*.cfg`.

## Config knobs

All rules below are enforced by the generator (`config_errors`; `config_view.py` runs the same check).

- **Per module**: `is_active`, `has_interface`, `has_config`, `adapter_type`, `enable_ral`, `has_tb_top`.
- **`adapter_type`**: `""` = no adapter; non-empty generates the `reg2<bus>` adapter and requires `enable_ral: true`.
- **`enable_ral`** (default true): `false` drops the RAL from the block-level files; a top-level `false` requires every module `false` + `adapter_type: ""` (ONE chip model).
- **`ral_frontdoor`** (top level): the module whose UVC carries system-level register access - its adapter + sequencer are wired onto the chip map in `top_env`. It needs `adapter_type` and `is_active: true`; empty = backdoor / hdl_path only.
- **`ral_hdl_path_root`** (top level, default `tb_top`): the chip RAL backdoor root, set at the system bring-up: the hierarchy the register table's HdlPath entries are relative to (usually the DUT instance; a TB model's path where one stands in for the register file).
- **`subsystems`** (top level): a list of `{name, members, drive, desc[, ral_frontdoor]}`.
  - `drive`: the members that receive external stimulus, default all; the others stay monitor-only. `drive ⊆ members`.
  - `ral_frontdoor`: the drive member whose adapter carries register access. Default: the only adapter member if it drives, else none; with two or more adapter members it must be set.
  - Names are unique across modules and project, members must be valid modules, a module belongs to one subsystem at most.
- RalGen / reg-table behaviour: `.claude/rules/ral.md`.

## Running the generator

1. Commit (or be ready to `git checkout --`) before regenerating.
2. Run `--guvc`; for a module or subsystem that left the config then `--prune [--yes]`. Module/subsystem add/remove: json2env_agent charter; only the state docs change with it (`.claude/rules/maintenance.md` R1/R2).
3. Check `git diff` + one smoke run, in the agent flow by debug_agent (`./wsim_oeda -c <mod>_smoke_block_test` for a block-capable module, `-c <ss>_smoke_subsys_test` when the config carries subsystems) and, when a baseline exists, the structure check (ops §2 "Structure baseline"). `--guvc` also emits inert `<mod>_smoke_test`/`_seq` - a runnable starting point, not a real test.

```bash
# from verify/ (the tools live in script/env_tools/, the config in script/); all options: <tool> -h
python3 script/env_tools/gen_uvm_env.py --gcfg                          # emit a config template
python3 script/env_tools/gen_uvm_env.py -c script/uvm_env_config_template.json --guvc   # generate UVCs + base_seq + base_test (--overwrite [--yes] rewrites existing uvc/<mod>/: hand edits are lost)
python3 script/env_tools/gen_uvm_env.py -c ... --prune [--yes]         # list/delete files of modules or subsystems gone from the config
python3 script/env_tools/gen_uvc.py -n <name> -o <dir> [-t <bus_type>]  # single UVC (adapter only with -t; -p overrides parent dir; existing files that differ: lists them and stops, --yes rewrites them)
python3 script/env_tools/config_view.py [-c <cfg>] [--brief] [--svg <f>] [--env] [--env-svg <pfx>]  # level diagram / env structure of a config + rule check
python3 script/env_tools/envdiag.py -c <cfg> -o <dir> | --freeze <dir> | --compare <dir>   # env structure extracted from the generated code; structure baseline
```

## Editing the templates

- The `OPEN_EDA` guards in `top_pkg`, `dump_wave`, `vif_declare` are template text: fix the template and regenerate. The tops `tb_top_*` come from the same script but are generated once: fix the template for new modules and the existing `tb_top_*` files by hand.
- Templates are Python strings: an SV escape such as `"\n"` must be written `\\n` in the template, or the generated file gets a raw line break inside a string literal (Verilator: syntax error).
