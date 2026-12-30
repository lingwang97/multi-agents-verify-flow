---
paths:
  - "**/*.f"
---

# Filelist conventions

- Paths are relative to the scratch run dir and use the `../../../verify/...` prefix. The VCS `comp_<case>/` and `sim_*` scene dirs, the oEDA invocation dirs' `comp_<case>/` + `sim_<case>_iterN/` and the oEDA build dirs `sim/oeda_build/<tag>_<sig>/` sit three levels below the repo root; keep that depth assumption when editing `.f` files.
- Relative `+incdir+` and file paths resolve against the compile cwd — the reason for the depth-3 scratch layout.
- `tb_top/filelist/uvm.f` (system level) order: base packages `global_pkg` → `reg_mdl_pkg` → `ral_reg_model` → `base_uvc_pkg`, then each UVC's `uvc/<mod>/script/uvm.f`, then `tb_top_<project>.f` and `top_pkg.sv`. SV package/include order matters — insert new files at the matching layer. The generator adds the UVC of a new module and keeps lines added by hand.
- Block level uses `tb_top/filelist/uvm_blk_<mod>.f` + `tb_top_<mod>.f` instead (selected by `+<MOD>_BLOCK_TEST`); these belong to the module. Both flow scripts derive the filelist from the token (lower-cased module name), so a new block-level module only needs its `uvm_blk_<mod>.f`; a missing file stops with a clear error (Makefile `$(error)` / `wsim_oeda` `die`).
- Subsystem level uses `tb_top/filelist/uvm_subsys_<ss>.f` + `tb_top_<ss>.f` the same way (selected by `+<SS>_SUBSYS_TEST`, both flows derive the lower-cased subsystem name from the token). The subsys filelist and base pair are generated per config `subsystems` entry; the member `uvc/<mod>/script/uvm.f` lists and the member `intf/<mod>_if_conn*.sv` files are reused as-is, so a subsystem needs no per-member filelist edit.
- `tb_top/filelist/*.f` also select RTL vs gate vs IP sources per sim level (`rtl_file_lst.f` lists the RTL). The design content of the source lists and `include.f` comes from the `/new-verification` design-input step (`new_project.py scan` → user confirms → `apply`); a correction by hand is reported to the leader, so that the step does not undo it.
- Nested lists: the paths inside a `-f` list resolve against the compile cwd, on oEDA with the directory of the including list as fallback; the paths inside a `-F` list resolve against that list itself. An oEDA compile that cannot find a source: `.claude/skills/sim-flow/oeda.md` "Builds and run time".
- Who edits which list: `.claude/rules/generated-assembly.md` "File classes" (`uvm.f`, the source lists, `include.f` and `tb_top_<project>.f` are shared environment files, the others belong to their module or subsystem).
