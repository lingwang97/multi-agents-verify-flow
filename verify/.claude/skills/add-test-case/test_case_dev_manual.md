# Test Case Development Manual

Contents: §1 purpose · §2 what a generated module looks like, customising a UVC · §3 writing a leaf test class (level, base class, sequencer, RAL, helpers, protocol wiring) · §4 JSON entry · §5 running and debugging · §6 definition of done.

## 1. Purpose & audience

This is a task-oriented guide for engineers writing a new test case in this `verify` UVM environment. It is **not** a UVM tutorial — it assumes you know UVM basics and want to know specifically what to do *in this repo*. For the overall architecture (naming conventions, `wsim` flow), read `CLAUDE.md` at the root of this tree first (filelist layering: `.claude/rules/filelists.md`); this manual only repeats what's needed inline. It is written for any module of the chip (`<mod>` below): which modules exist and how far each is customised is project state, kept in `docs/memory/arch_memory.md` §0 (open gaps: §2) and `docs/modules/<mod>.md`.

**Automating §3/§4:** this manual lives inside the `add-test-case` skill (`.claude/skills/add-test-case/`, next to `SKILL.md` and `add_test_case.py`) because the skill scaffolds the mechanical parts of §3 and §4 (the `test/`/`seq/` classes and the JSON entry) in one step, following the naming and inheritance rules below. Run `python3 .claude/skills/add-test-case/add_test_case.py --help` — you still fill in real stimulus (§3.4-3.6) by hand. Paths are relative to the verify root (`verify/`) unless stated otherwise.

## 2. The starting state: what a generated module looks like

`gen_uvm_env.py --guvc` generates every module's UVC from the same template (`script/env_tools/gen_uvc.py`). Until someone customises it, a module is **template output**:

- **Interface** (`uvc/<mod>/src/<mod>_if.sv`) declares only `rst`, `clk`, `card_sel` and a generic `<mod>_ctrl[31:0]` bus; the `//add common interface signal here` comment is the extension point for real protocol signals.
- **Driver** only drives `card_sel` (`// begin your drv logic here.` marks where real driving goes) — nothing else on the interface is driven.
- **Scoreboard** checks nothing: `main_phase` prints a banner and waits, the monitor's write method just logs the received transaction.
- **Coverage** has two generic covergroups on the ctrl signal (values 0-31, one bin each) — no protocol-state bins, no crosses.
- **`seq/comm_<mod>_methods.sv`** (reusable per-module helper tasks, `` `include ``-d into `base_seq`'s class body — `.claude/rules/uvm-architecture.md` "Test/sequence base") is an empty placeholder.
- **Tests and sequences**: `test/<mod>_test.sv` holds `<mod>_base_test` plus an inert `<mod>_smoke_test`; `seq/<mod>_seq.sv` holds `<mod>_base_seq` plus an empty `<mod>_smoke_seq`. A module generated with `has_tb_top: true` also gets the block-level pair `test/<mod>_block_base_test.sv` / `seq/<mod>_block_base_seq.sv` (with an inert `<mod>_smoke_block_test`), `tb_top/tb_top/tb_top_<mod>.sv` and `tb_top/filelist/uvm_blk_<mod>.f`.
- **JSON** (`json/case/<mod>.json`) starts with the inert smoke entries only: `<mod>_smoke_test` (system level, out of every regression group until the system bring-up) and, for a `has_tb_top` module, `<mod>_smoke_block_test` (in `smoke`/`stage1`/`full`); macro fields carry only the level token.

**Writing a test for a template module means filling in real content at every layer**, not just adding a JSON entry to something that already works end-to-end.

**Customising a UVC** - what a finished module typically has (patterns that worked in practice):

- **Interface**: the real protocol signals, plus the generated `checks_enable` / `coverage_enable` hooks.
- **Driver**: a small FSM per transfer; drive on the edge opposite to the DUT's sampling edge when the DUT uses blocking assignments, insert the idle cycles the protocol requires, and return a response (`item_done(rsp)`) when sequences need read data.
- **Monitor**: reconstructs complete transfers from the pins, forwards them to the scoreboard/coverage, and holds the oEDA-side procedural protocol checks (`` `ifdef OPEN_EDA ``) mirroring the SVA in `*_if_pc.sv`.
- **Scoreboard**: a real model of the expected behaviour (e.g. a model of the expected outputs or register state), derived from the spec - never from the RTL.
- **Coverage**: bins on protocol state and data classes (boundaries, errors, wait states), crosses where they matter.
- **Sequences**: reusable helpers (`<mod>_write/<mod>_read/<mod>_idle`-style) in the block base seq or `comm_<mod>_methods.sv`; helpers that need read data call `get_response`.
- **DUT wiring** (block level): the DUT instance in `tb_top/tb_top/tb_top_<mod>.sv` binds its ports to `dut_*` nets; the nets and their assigns to and from the interface live in `intf/<mod>_if_conn.sv` (`_gpls.sv` for gate/post-layout) - `.claude/rules/uvm-architecture.md` "Interface connection".
- **JSON**: one entry per scenario with only the macros the case needs.

Record the module's DUT facts, quirks and case macros in `docs/modules/<mod>.md`.

## 3. Step-by-step: writing a new leaf test class

### 3.1 Decide block-level vs. system-level vs. subsystem-level

- **System-level** (full chip): extend the generated `<mod>_base_test` / `<mod>_base_seq`.
- **Block-level** (single IP): the case's `VCS_MACRO_OPT` carries `+<MOD>_BLOCK_TEST`, which selects `tb_top/filelist/uvm_blk_<mod>.f` (both flows derive it from the define — `CLAUDE.md` "Block-level flow"). Extra compile defines for one case are appended: `+<MOD>_BLOCK_TEST+<EXTRA_DEFINE>`. Block level needs the module's block base pair (§2); which modules have it: arch_memory §0.
- **Subsystem-level** (a config `subsystems` entry, members verified as a group): the case's `VCS_MACRO_OPT` carries `+<SS>_SUBSYS_TEST`, which selects `tb_top/filelist/uvm_subsys_<ss>.f` the same way. Subsystem level needs the subsystem's base pair `test/<ss>_subsys_base_test.sv` + `seq/<ss>_subsys_base_seq.sv` (generated by `--guvc`); the tb top `tb_top_<ss>.sv` and its if_conn/DUT wiring are hand work. The config entry's `drive` map decides which members' UVCs drive the subsystem boundary (their `drv_is_active` is `UVM_ACTIVE` in the base test); the other members are monitor-only — do not start sequences on them unless the test intends internal stimulus.

### 3.2 Pick a base to extend

**System-level:**
```systemverilog
// test/<mod>_test.sv
class <mod>_<function>_test extends <mod>_base_test;
  `uvm_component_utils(<mod>_<function>_test)
  function new(string name = "<mod>_<function>_test", uvm_component parent);
    super.new(name, parent);
  endfunction
  task main_phase(uvm_phase phase);
    <mod>_<function>_seq seq;
    super.main_phase(phase);
    phase.raise_objection(this);
    seq = <mod>_<function>_seq::type_id::create("seq");
    seq.start(vseqr_h.<mod>_seqr_h);   // see §3.3 for the targets
    phase.drop_objection(this);
  endtask
endclass
```
```systemverilog
// seq/<mod>_seq.sv
class <mod>_<function>_seq extends <mod>_base_seq;
  `uvm_object_utils(<mod>_<function>_seq)
  function new(string name="<mod>_<function>_seq"); super.new(name); endfunction
  task body();
    super.body();
    // real stimulus goes here — see §3.4/§3.5
  endtask
endclass
```

**Block-level:** extend `<mod>_block_base_test` / `<mod>_block_base_seq` the same way and start on `<mod>_env_h.vseqr_h`. A module generated with `enable_ral: true` gets RAL wiring in its block base (shape below); with `enable_ral: false` the block base has no RAL.

```systemverilog
// test/<mod>_block_base_test.sv - build_phase
ral  = RAL_PKG::ral_gen_main::type_id::create("ral", this);
ral.configure(null, "");
ral.build();
ral.set_coverage(UVM_CVR_ALL);
ral.lock_model();
ral.reset();
ral.set_hdl_path_root("tb_top"); //need to be updated
uvm_config_db#(RAL_PKG::ral_gen_main)::set(uvm_root::get(), "*", "ral", ral);
// connect_phase
ral.default_map.set_sequencer(<mod>_env_h.vseqr_h, <mod>_adapter_h);
ral.default_map.set_auto_predict(1);
```

**Subsystem-level:** extend `<ss>_subsys_base_test` / `<ss>_subsys_base_seq` the same way; the base test creates the member envs directly (no `top_env`), wires the subsystem's `ral_frontdoor` member onto the ONE chip RAL model (`ral.default_map.set_sequencer(<mod>_env_h.vseqr_h, <mod>_adapter_h);` - one bus sequencer per map; register accesses go over that member's bus) and sets `drv_is_active` per the config drive map. A subsystem seq coordinates members: start member sequences from the leaf seq's `body()` via `seq.start(<mod>_env_h.vseqr_h)` on the drive members, and coordinate cross-module timing with plain waits on the member vifs (`<mod>_vif`, fetched by the base seq).

The generated `reg2<bus>` adapter is a stub (bare field copy): write the real bus conversion before trusting a RAL access, and prove the path with one real `ral.<reg>.write()/read()`. The adapter sets `provides_responses = 1` because the generated driver returns a response (`item_done(rsp)`): the driver must put a read's sampled data into `rsp` (`rsp.data`), which `bus2reg` reads. Until then the adapter is an open gap of the module (`docs/features/<mod>/PROGRESS.md` **Open gaps**); whether the generated RAL wiring itself is validated: arch_memory §2.

### 3.3 Start a sequence on the (virtual) sequencer

`top_virtual_sequencer` (`env/top_vseqr.sv`) exposes a `ral` handle plus one sub-sequencer per module (`<mod>_sequencer <mod>_seqr_h;`). Start a **chip-wide** sequence with `seq.start(vseqr_h)`; a sequence that drives one module's UVC with `seq.start(vseqr_h.<mod>_seqr_h)`. Block-level tests start on the module env's own sequencer, `<mod>_env_h.vseqr_h`.

### 3.4 Drive registers via RAL, once the model exists

`utils/reg/uvm_reg_macros.sv` defines shorthand macros for register access, e.g.:
```systemverilog
`define WR_REG(module,reg,value)  ral.``module``.reg_``reg``.wr(value)
`define RD_REG(module,reg,value)  ral.``module``.reg_``reg``.rd(value)
```
These assume every register handle is named `reg_<regname>` under a block named `<module>`. The naming is deterministic — `utils/reg/gen_reg_model.py` names each block instance after the CSV `BlockName` with its first 4 characters stripped, lower-cased (`BLK_<X>` → `<x>`), and each register instance after its `RegName`, lower-cased (`REG_<NAME>` → `reg_<name>`; the `_type` suffix is the class name, not the handle), and `wr`/`rd` are tasks of `uvm_base_reg` (`utils/reg/uvm_base_reg.sv`). So the macros work when the CSV names follow the table convention (`BlockName = BLK_<X>`, `RegName = REG_<NAME>`). The RAL model is generated at runtime (`ral/ral_reg_model.sv`, top class `ral_gen_main`) from the register-table CSV at `$WSIM_REG_TABLE`; plain `ral.<block>.<reg>.write(status, data, .parent(this));` calls always work. A module without registers (`enable_ral: false`) does not use RAL at all.

### 3.5 Fill in per-module helpers

Put reusable tasks (register read/write wrappers, wait-for-signal helpers, etc.) in `seq/comm_<mod>_methods.sv`. It is `` `include ``-d inside `base_seq`'s class body, so anything defined there becomes a member task of `base_seq` and every `<mod>_base_seq` subclass — no import needed. Block-level helpers can live in the module's block base seq instead; a helper that waits for the driver's response must call `get_response` when the driver does `item_done(rsp)`.

### 3.6 Wire the interface/driver/monitor/scoreboard/coverage for the real protocol

If your test exercises real protocol behaviour (not just register writes through RAL), add real signals. Follow the UVC-pattern rule (`.claude/rules/uvm-architecture.md`): a new interface signal is added in `*_if.sv`, sampled in the monitor and covered in `*_coverage.sv`. The scoreboard needs a real check replacing the generated stub (§2) before a passing run means anything (§5). Property checks are dual-tracked (SVA in `*_if_pc.sv` for VCS, procedural equivalents in the monitor/scoreboard for oEDA — `.claude/rules/oeda-verilator.md`).

## 4. Registering the test in JSON (not in SV)

Test cases are **not** enumerated in SV — they're JSON entries in `json/case/<mod>.json`, turned into a `.list` line by `tb_top/scripts/testjson2lst.py` (source `script/sflow/testjson2lst.py`).

### 4.1 Required fields

Every test entry must have these 9 keys (`testStruct` in `testjson2lst.py`); the script additionally honours the optional keys `gate_only`, `gate_post_sim`, `core_netlist` (gate/post-level selection) and `exclude` (a substring removed from that entry's `VCS_MACRO_OPT`):

| Key | Meaning |
|---|---|
| `stage1` | `"true"`/`"false"` — included in a `-stage1` regression run |
| `stage2` | `"true"`/`"false"` — included in a `-stage2` regression run |
| `smoke` | `"true"`/`"false"` — included in a `-smoke` run |
| `full` | `"true"`/`"false"` — included in a `-full` run |
| `codecoverage` | `"true"` = the case takes part in coverage; collected only when the run has `wsim -cm` / `wsim_oeda -covrpt` too. `"false"` = never collected or merged, code coverage, SVA and covergroups alike: for a case whose hits prove nothing (forced signals, injected faults). Every case has the key |
| `iteration` | how many times the test repeats (with different random seeds) |
| `UVM_TESTNAME` | the actual `+UVM_TESTNAME=` — **must match a real class name** |
| `VCS_MACRO_OPT` | compile-time `+define+`s specific to this test |
| `VCS_PLUSARGS_OPT` | runtime `+plusargs` — `""` is valid, but the **key must be present** (read unconditionally; a missing key raises `KeyError`) |

Only the literal string `"true"` counts for the regression groups. Running a single case by name (`wsim -c <key>`) bypasses this filter.

### 4.2 JSON key vs. `UVM_TESTNAME` — these can differ

The dict **key** (e.g. `"<mod>_burst_long_test"`) is the label you pass to `wsim -c <key>`; the `UVM_TESTNAME` **value** is the class actually run. Two keys can point at the same class with different `iteration` / `VCS_MACRO_OPT` — that is how one test class gets several regression entries with different knobs.

### 4.3 Only the macros a case needs

When you add a real test, use only the macros/plusargs the case really needs, and make sure `UVM_TESTNAME` matches the class you wrote in §3.

## 5. Running and debugging

From the repo-root `sim/` (full option lists: `CLAUDE.md` Commands and oEDA sections):

```bash
./wsim_oeda -c <key> [-covrpt]            # local oEDA run (Verilator; no functional coverage)
./wsim -c <key>                           # VCS run
./wsim -c <key> -fsdb                     # + waveform (forces iteration=1)
./wsim -c <key> -seed <n>                 # repeat a failure with its seed (both flows); otherwise no -seed
./wsim -m <mod>                           # all tests of a module
./wsim -smoke | -stage1 | -stage2 | -full # regression groups
```

Pass/fail is decided by grepping `UVM_ERROR`/`UVM_FATAL` counts in `sim.log`; results roll up into `result.txt`, and a rerun command for a VCS failure lands in `fail_wave.txt`.

**Caveat**: on a template module (§2) the scoreboard compares nothing, so zero `UVM_ERROR`/`UVM_FATAL` does **not** mean the test verified anything. Don't call a test done until its scoreboard (§3.6) has a real check.

## 6. Definition of done for a leaf test

Before calling a new test case finished, confirm:

- [ ] Any new protocol signals are added to `*_if.sv`, sampled in the monitor, and covered in `*_coverage.sv`.
- [ ] Every new assertion with a trigger in `*_if_pc.sv` has its `cover property` (`.claude/rules/oeda-verilator.md`).
- [ ] The driver drives real protocol behaviour, not just `card_sel`.
- [ ] The scoreboard has a real check (not the generated stub).
- [ ] Coverage has meaningful bins/crosses beyond the generic value bins (0-31, one bin each).
- [ ] The sequence calls `.start()` on the correct (virtual) sequencer (§3.3).
- [ ] The JSON entry carries only the macros/plusargs the case needs (§4.3) and `UVM_TESTNAME` matches an actual class.
- [ ] The case runs with zero `UVM_ERROR`/`UVM_FATAL` **and** you've confirmed the scoreboard actually exercised the intended behaviour.
