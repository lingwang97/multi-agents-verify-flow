---
paths:
  - "**/*.sv"
  - "**/*.svh"
  - "script/env_tools/gen_uvm_env.py"
  - "script/env_tools/gen_uvc.py"
---

# UVM conventions the generated code relies on

What to write in each component and when it is done: `env-dev` skill (`.claude/skills/env-dev/SKILL.md`); system top, subsystem level and runtime toggles: `structure.md` next to it. Naming of classes, packages and config-db keys: `verify/CLAUDE.md` Conventions. Verilator/OPEN_EDA coding rules: `.claude/rules/oeda-verilator.md`.

- **UVC pattern**: every `uvc/<mod>/` has the `gen_uvc.py` shape (`src/`, `env/<mod>_env` + `<mod>_pkg`, `script/uvm.f`). Follow it: a new interface signal goes into `<mod>_if.sv`, is sampled in the monitor and covered in `<mod>_coverage.sv`; a new class file is `include`d in `<mod>_pkg.sv` before its first use.
- **Base classes and handles**: agent, env, monitor and scoreboard extend `utils/base_uvc/base_*`; `drv_is_active` lives on `base_env`. The handles are named `<mod>_monitor_h` / `<mod>_scoreboard_h`: the check and coverage switches find them by that name.
- **Phases**: reset in `reset_phase`, register and warm-up initialization in `configure_phase`, stimulus in `main_phase`.
- **Tops**: the block top is `tb_top/tb_top/tb_top_<mod>.sv`; the module in it is always called `tb_top` (`` `define TB_TOP tb_top `` in `tb_define.sv`).
- **Interface connection** (block level): `tb_top_<mod>.sv` holds the interface instance and its initialization (vif + `uvm_config_db` in one `initial`), clk/rst and the DUT instance, whose ports bind only to `dut_<port>` nets. `intf/<mod>_if_conn.sv` declares those nets and connects them to the interface (Part 1 ports, Part 2 gray-box internals read hierarchically); `<mod>_if_conn_gpls.sv` is the gate/post-layout variant, selected by `GPL_SIM`. The include sits before the DUT instance. System level: `tb_top/component/if_conn.sv` includes the per-module files.
