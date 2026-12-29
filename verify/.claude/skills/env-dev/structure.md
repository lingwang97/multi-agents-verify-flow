# Environment structure above the block level, runtime toggles

## System top

- `env/top_env.sv` creates every `<mod>_env`, the virtual sequencer `top_virtual_sequencer` (`env/top_vseqr.sv`) and the register model (`ral.set_hdl_path_root(<config ral_hdl_path_root>)`).
- `test/base_test.sv` and `seq/base_seq.sv` hold a vif and a cfg handle for every module, so any system-level test or sequence reaches all of them.
- With config `ral_frontdoor: <mod>` it also creates `<mod>_adapter_h` and wires it: `ral.default_map.set_sequencer(<mod>_env_h.vseqr_h, <mod>_adapter_h)`, `set_auto_predict(1)`. One chip map takes one bus sequencer; empty = no front door at system level.
- **Checks across modules** go into `env/top_scoreboard.sv`, their coverage into `env/top_coverage.sv` (`top_scoreboard_h` / `top_coverage_h`). `top_env` is rewritten by every generator run, so both connect themselves: each `$cast`s its parent to `top_env` in its own `connect_phase` and connects to `<mod>_env_h.<mod>_agent_h.<mod>_monitor_h.<mod>_monitor_main_ap`. A system reference model is a member of `top_scoreboard`; larger helpers go into files of their own, `include`d there.
- **System-level SVA** goes into `env/top_if_pc.sv`, under the same dual-track rule as `<mod>_if_pc.sv`. The file exists only with config `has_top_if_cfg: true`; a file added by hand without it is not compiled.

## Subsystem level

One config `subsystems` entry, the block pattern for several members:

- `<ss>_subsys_base_test` creates the member envs directly (no `top_env`). Only the members in `drive` get `drv_is_active = UVM_ACTIVE`: they take the stimulus from outside. The others monitor only, the design between the modules drives them.
- Register access runs over the `ral_frontdoor` member, its adapter and sequencer on the one chip register model. The adapters of other members are not wired; without a front-door member there is backdoor access only.
- `<ss>_subsys_base_seq` fetches the vifs and cfg objects of the members.
- `tb_top_<ss>.sv` holds an interface instance per member with its vif publication (one `initial` for all), a placeholder clock `tb_clk` and the `if_conn` include of each member. The subsystem's DUT instance is hand work.
- `uvm_subsys_<ss>.f` compiles the members' `uvc/<mod>/script/uvm.f` lists and the base pair.

## Runtime toggles

Checks and coverage are switched per component instance, in `start_of_simulation_phase` of a test:

| Call | Switches |
|---|---|
| `set_mon_checks_enable(.name("<mod>_monitor_h"), .enable(OFF))` | checks in the monitor (`checks_enable`) |
| `set_mon_cov_enable(...)` | the monitor's path to the coverage component (`cov_enable`), neither checks nor scoreboard |
| `set_sb_checks_enable(.name("<mod>_scoreboard_h"), ...)` | scoreboard checks |
| `set_if_checks_enable(.name("<mod>_if"), ...)`, `set_if_cov_enable(...)` | assertions and covers in the interface |

They write the arrays `MON_CHECKS_ENABLE`, `MON_COVERAGE_ENABLE`, `SB_CHECKS_ENABLE`, `IF_CHECKS_ENABLE`, `IF_COVERAGE_ENABLE` of `utils/global_pkg.sv`, keyed by instance name - the reason for the fixed handle names. `set_enable_flag_debug()` of the system-level `base_test` prints them. A check you write must test its switch.

## Configuration objects

`<mod>_base_cfg` objects are created in `build_phase` of the base test and randomized in `start_of_simulation_phase`. `set_<mod>_cfg_type("<class>")`, called in a test before `super.build_phase()`, selects another class; the generated `<mod>_cfg` (a tighter constraint) is an example that nothing uses until a test selects it.
