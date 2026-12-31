# arch_memory

Project state for this verify tree: the architecture/module table (in a chip project this section holds the chip's module table), the system bring-up checklist, the open development gaps and the machine and tools the flows run on. Read before structural changes and append project state here - not policy: framework rules live in the carried rule files (`.claude/rules/maintenance.md` and the other canons of `docs/framework/doc_map.md`) and history lives in the logs. Renumbering rule: `.claude/rules/maintenance.md` R6. Last updated 2026-12-31. Change history: `git log -- docs/memory/arch_memory.md` (framework changes: `docs/memory/fw_env_memory.md`).

**TOC**: §0 architecture state → §1 system bring-up checklist → §2 open development gaps → §3 machine and tools.

---

## 0. Current architecture state

This repository is the **framework**: `script/uvm_env_config_template.json` lists no modules, and nothing generated (`uvc/ env/ test/ seq/ intf/ json/ tb_top/ utils/`, `sim/`) or chip-specific (`hdl/`, `docs/modules/`, module logs and feature lists) is committed. A chip project gets its modules through `/new-verification` (spec2json_agent → json2env_agent) after `bootstrap.sh` and `/new-project`; there this section holds the chip's module table.

- **Local test fixture** (framework development only, never committed): a five-module environment kept on disk and excluded through `.git/info/exclude` (pattern list there) - `apb_master` (fully customised UVC, DUT `hdl/rtl/apb_v3_sram.v`, `enable_ral: false`, block level), `efuse` (template, block level, RAL), `reg`/`ro`/`uart` (templates). Config: `verify/local/uvm_env_config.json`. Regenerate from `verify/` with `python script/env_tools/gen_uvm_env.py -c local/uvm_env_config.json --guvc`, deploy with `file_manage.sh`; the framework smoke is `./wsim_oeda -c apb_master_smoke_block_test` (block cases of RAL modules also need a register-table CSV). A fresh clone has no fixture: restore it from tag `soc-pid003-snapshot` (`git checkout soc-pid003-snapshot -- verify/uvc verify/env verify/test verify/seq verify/intf verify/json verify/tb_top hdl`, then `git reset -q` on the same paths so they stay untracked; the old config is `git show soc-pid003-snapshot:verify/script/uvm_env_config_template.json`, with `project_name` set to the framework's). The restored tree has no `.gen_base/`, so a plain `--guvc` leaves most changed files at the old template. First run the tag's own generator on a scratch copy of its `script/` with the old config unchanged (`cd <scratch>/script && python gen_uvm_env.py -c uvm_env_config_template.json --guvc`; it writes to `../`), then the current one with the same config and `--base-from <scratch>`, finish the `.gen-new` files, and change `project_name` in a second run.
- Module source of truth (in a project): `script/uvm_env_config_template.json` and `json/module.json`. Config-knob semantics and the generator-enforced rules are canonized in `.claude/skills/env-gen/config.md`. RalGen gating is canonized in `.claude/rules/ral.md`.

---

## 1. System-level bring-up checklist (once the chip RTL lands; do not start early)

Progress: the change that completes an item prefixes it with `[done <YYYY-MM-DD>]` and keeps its text (later items build on it); a partly done item gets `[partial: <what is left>]`.

1. The chip RTL lands under the design root and is listed in `tb_top/filelist/rtl_file_lst.f` through the `/new-verification` design-input step (stage 2b) (the generated system top `tb_top_<project>.sv` has clk/rst from the template; DUT instantiation is hand work, not generatable).
2. The real register-table CSV is provided at the `WSIM_REG_TABLE` location (`verify/script/sflow/flow_env.sh`; the location is asked in the `/new-verification` register-table step and written through `new_project.py set/apply`; placing the file is the user's action) -> triggers RalGen real model AND the derived-width validation (width derivation: `.claude/rules/ral.md` - check `verify/ral/ral_reg_width` covers the real widest register, especially sliced registers).
3. System-level register init: the VCS Makefile passes `+vcs+initreg+config+Makefile.initreg.cfg`, and `wsim` copies `tb_top/config/initreg.cfg` to that run-dir file (generated once with `modtree tb_top 0 random` = every register of the design and TB random; edit it for the chip, one entry per line). A system-level case without the file ends as `sim_setup_error`. Confirm on the first real VCS run that the init is applied: `VCS_PRINT_INITREG_INITIALIZATION=1` writes the values to `vcs_initreg_random_value.txt`; when `modtree` has no effect, try `defaultvalue random`.
4. Chip DUT instance in `tb_top_<project>.sv` (a generator rerun merges template changes and keeps hand work), its wiring to the UVC interfaces in `intf/<mod>_if_conn.sv` / `top_if_conn.sv` (included through `tb_top/component/if_conn.sv`; same `dut_*` net convention as the block level, `.claude/rules/uvm-architecture.md` "Interface connection") - hand work per DUT. Set the config `ral_hdl_path_root` to the hierarchy root the register table's HdlPath entries are relative to - usually the DUT instance (e.g. `tb_top.u_chip`); where the register file is not in the DUT (a TB model stands in for it), that model's path - the chip RAL backdoor root that the generated `top_env` uses.
5. System smoke stimuli: the generated `<mod>_smoke_test` classes are inert and their case entries are out of every regression group; fill their bodies (add-test-case skill covers scaffolding), then switch the entries' `smoke`/`stage1`/`full` flags on.

## 2. Open development gaps

Confirmed gaps of the generated environment that a developer hits when writing tests. IDs are stable - a closed gap leaves its number unused. **Lifecycle:** when a gap closes, delete its row here, log the fix in `docs/memory/fw_env_memory.md` (state lives here, history there).

No open gaps.

## 3. Machine and tools

What this project's flows run on, at most 10 lines, updated when a tool or the rc file changes. Recorded by `/new-project` (P2); setup steps and recommended versions: `docs/framework/eda_setup.md`. Tool paths as `$EDA_ROOT/...` or shared-root absolutes, user-level paths as `$HOME/...`; license variables by name only, never their values.

- To be filled in: the rc file that holds the tool variables; license variable names (set or not); confirmed tool versions with the date (Verilator, UVM, VCS, Verdi, compiler, lz4/zlib, waveform viewer); site init script and modules; findings of `new_project.py check --stage project` accepted as they are, with the reason.
