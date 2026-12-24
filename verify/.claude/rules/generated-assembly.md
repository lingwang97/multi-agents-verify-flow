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
---

# Generated assembly files: never hand-edit

The files matched here are **template-pure**: `gen_uvm_env.py --guvc` rewrites them on every run (canon: `verify/CLAUDE.md` "Regenerating the environment").

- Do not hand-edit them — the next regeneration silently drops the change. Lift the change into the matching template in `script/env_tools/gen_uvm_env.py`, regenerate, then check `git diff` + one smoke run (`./wsim_oeda -c <mod>_smoke_block_test` for a block-capable module).
- The same holds for the `OPEN_EDA` guards in `top_pkg`, `dump_wave`, `vif_declare`: fix the template and regenerate. The tops `tb_top_*` come from the same script but are generated once and never rewritten: fix the template for new modules and the existing `tb_top_*` files by hand.
- Templates are Python strings: an SV escape such as `"\n"` must be written `\\n` in the template, or the generated file gets a raw line break inside a string literal (Verilator: syntax error).
- Commit (or be ready to `git checkout --`) before regenerating.
- The opposite class - module-private files (generated once, then hand-extended) and the user-maintained skeletons (the system top `tb_top/tb_top/tb_top_<project>.sv`, `env/top_scoreboard.sv`, `env/top_coverage.sv`, `env/top_if_pc.sv`, `tb_top/filelist/` source lists, `tb_top/macro/rtl_define.f`, `tb_top/config/*.cfg`) - is canonized in `verify/CLAUDE.md` ("Regenerating the environment"); this file only marks the template-pure ones.
