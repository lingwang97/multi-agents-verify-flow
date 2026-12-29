# Writing a test case

A case is a test class, a sequence class and a JSON entry. The `add-test-case` skill creates all three in the right files; the stimulus in `body()` is written by hand. Paths are relative to `verify/`.

## Level and base class

| Level | Base test / sequence | Selected by `VCS_MACRO_OPT` | Needs |
|---|---|---|---|
| block (one module) | `<mod>_block_base_test` / `_seq` | `+<MOD>_BLOCK_TEST` | config `has_tb_top: true` (modules that have it: arch_memory §0) |
| subsystem (a config `subsystems` entry) | `<ss>_subsys_base_test` / `_seq` | `+<SS>_SUBSYS_TEST` | the subsystem entry; DUT instance and wiring in `tb_top_<ss>.sv` are hand work |
| system (full chip) | `<mod>_base_test` / `<mod>_base_seq` | - | the system bring-up (arch_memory §1) |

Both flows derive the filelist and the top from the macro. More compile defines for one case are appended: `+<MOD>_BLOCK_TEST+<EXTRA_DEFINE>`.

The test raises the objection, starts the sequence and drops the objection:

```systemverilog
task main_phase(uvm_phase phase);
  <mod>_<function>_seq seq;
  super.main_phase(phase);
  phase.raise_objection(this);
  seq = <mod>_<function>_seq::type_id::create("seq");
  seq.start(<mod>_env_h.vseqr_h);
  phase.drop_objection(this);
endtask
```

There is no drain time: the phase ends when the sequence returns. When the DUT still answers after the last item, wait for that answer before the objection is dropped, or the last transfers are never checked.

## Sequencer

| Level | Start on |
|---|---|
| block | `<mod>_env_h.vseqr_h` |
| subsystem | `<member>_env_h.vseqr_h` of a member in the config's `drive` list; the scaffold uses the first member. The other members only monitor: they have no driver |
| system, one module | `vseqr_h.<mod>_seqr_h` |
| system, chip-wide | `vseqr_h` (`top_virtual_sequencer`: a `ral` handle and one sub-sequencer per module) |

A subsystem sequence coordinates its members from `body()`: it starts member sequences on their sequencers and synchronizes them with waits on the member vifs (`<mod>_vif`, fetched by the base sequence).

## Phases

The base tests implement every run-time phase; override the one you need and call `super` first. An override that takes simulated time holds its own objection.

| Phase | Use |
|---|---|
| `build_phase` | cfg type overrides, before `super.build_phase()` (`structure.md`) |
| `start_of_simulation_phase` | the cfg objects are randomized here; switch checks and coverage here |
| `reset_phase` | reset operations |
| `configure_phase` | register initialization, warm-up |
| `main_phase` | the stimulus of the case |
| `shutdown_phase` | power-down, end-of-test sequences |

## Register access

- A module with `enable_ral: true` gets the register model `ral` in its base test and sequence; with an adapter it is wired to the module's sequencer. A subsystem has one bus for register access, that of its `ral_frontdoor` member.
- `ral.<block>.<reg>.write(status, data, .parent(this))` and `.read(...)` always work.
- `utils/reg/uvm_reg_macros.sv` has short forms: `` `WR_REG(<block>, <name>, value) `` is `ral.<block>.reg_<name>.wr(value)`, `` `RD_REG `` the read. `wr` / `rd` use the front door.
- Back door (VCS only): the block and subsystem bases set the root `tb_top`; override it in the test with the path of the DUT instance (`ral.set_hdl_path_root(...)`), system level: config `ral_hdl_path_root`.
- Names come from the register table, in lower case: block `BLK_<X>` → `<x>` (the first four characters are dropped), register `REG_<NAME>` → `reg_<name>`. The macros need tables that follow this pattern.
- The generated `reg2<bus>` adapter is a stub (`SKILL.md` "What each layer needs"). It has `provides_responses = 1`, so the driver must put read data into `rsp.data`.

## Helpers

Tasks that several sequences need go into the block base sequence, or into `seq/comm_<mod>_methods.sv`: that file is `` `include ``-d in the class body of `base_seq`, so its tasks are members of every system-level sequence, without an import.

## JSON entry

Cases are entries of `json/case/<mod>.json` (subsystem: `<ss>.json`) under `"tests"`; `tb_top/scripts/testjson2lst.py` turns them into the run list. The key is the name for `-c <key>`; it may differ from the class, so one class can serve several entries with different macros.

| Key | Meaning |
|---|---|
| `stage1`, `stage2`, `smoke`, `full` | `"true"` = part of that regression group; only this exact string counts. `-c` ignores them |
| `codecoverage` | `"true"` = takes part in coverage, collected only in runs with `wsim -cm` / `wsim_oeda -covrpt`. `"false"` = never collected or merged, for a case whose hits prove nothing (forced signals, injected faults) |
| `iteration` | how often the case runs, each time with another random seed |
| `UVM_TESTNAME` | the test class, must exist |
| `VCS_MACRO_OPT` | compile defines of this case, `+A+B=1` |
| `VCS_PLUSARGS_OPT` | runtime plusargs, may be `""` |

All nine keys are required: a missing one stops the list generation. Optional: `gate_only`, `gate_post_sim`, `core_netlist` (gate and post-layout runs), `exclude` (a text removed from the compile defines of this case).

Macros for all cases of a file: `COMMON_VCS_MACRO_OPT` at its top; for all modules: `json/module.json`. Give a case only the macros it needs: every distinct set is a compile of its own.
