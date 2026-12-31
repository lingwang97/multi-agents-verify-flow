---
name: env-dev
description: How to fill the generated UVM environment of a module by hand - what interface, driver, monitor, scoreboard, coverage, sequences and DUT wiring must do, where expected values come from, when a reference model is needed, and the definition of done; with test-case.md (test and sequence classes, phases, register access, JSON entry) and structure.md (system top, subsystem level, runtime toggles). dev_agent and review_agent have it from the start. Use before writing, changing or reviewing UVC components, tests, sequences or coverage.
---

# Developing a module's environment

`--guvc` generates every module from the same template. Until somebody fills it, a module checks nothing: the driver moves only `card_sel`, the scoreboard compares nothing, the sequences are empty. This skill says what has to be filled in and when it is done.

| Read | When |
|---|---|
| `test-case.md` (next to this file) | before you write a test, a sequence or a JSON entry |
| `structure.md` | for system or subsystem level work, for switching checks and coverage off, for a cfg type of your own |
| `.claude/rules/oeda-verilator.md`, `uvm-architecture.md` | load by themselves with the first `.sv` file: forms Verilator accepts, dual-track properties, naming, wiring |
| `docs/modules/<mod>.md` | first: DUT facts, quirks and case macros of the module |

What you may edit, and when a finding belongs into the template instead: `.claude/rules/generated-assembly.md`. The generated files are there to be developed: no question to the user for the files of your module or subsystem and the shared files your dispatch names.

## Order of work

1. Work in case batches: the code and the cases of a few related feature points. The first batch of a module is its UVC and one case, so that a compile problem shows before more code builds on it.
2. Within a batch: interface signals and DUT wiring → driver and sequence → monitor → scoreboard → coverage and properties → tests and JSON entries.
3. Scaffold tests and sequences with the `add-test-case` skill, never by hand.
4. Record stable DUT facts, quirks and case macros of the module in `docs/modules/<mod>.md`.
5. Go through the definition of done below, then hand the batch over (agents: to debug_agent, which runs every simulation).

## What each layer needs

Three transaction classes, one per direction: `<mod>_sequence_item` from sequence to driver (and back as the response), `<mod>_item` from monitor to scoreboard, `<mod>_coverage_item` from monitor to coverage. A new field goes into every class that needs it, with its `uvm_field_*` line. Without that line `clone` and `compare` skip it, and a review cannot inject a fault into it.

- **Interface** (`uvc/<mod>/src/<mod>_if.sv`): the real protocol signals at `//add common interface signal here`; keep `checks_enable` / `coverage_enable`. A new signal is also sampled in the monitor and covered.
- **Reset**: `rst` of the interface is active high; the block top holds it for 20 clocks and the driver waits for `~vif.rst`. For a DUT with active-low reset invert it in `intf/<mod>_if_conn.sv`, not in the driver.
- **DUT wiring**: the DUT instance in `tb_top/tb_top/tb_top_<mod>.sv` binds to `dut_<port>` nets, `intf/<mod>_if_conn.sv` connects them (`uvm-architecture.md` "Interface connection").
- **Driver**: a small state machine per transfer in `do_drive`. Drive on the edge opposite to the DUT's sampling edge when the DUT uses blocking assignments, insert the idle cycles the protocol asks for, and put read data into `rsp`: the driver returns a response with `item_done(rsp)`. Keep the generated `fault_inject::rsp` line before it; it does nothing in a normal run.
- **Monitor**: rebuilds complete transfers from the pins only, never from what the driver was told. Create a new item for every transfer before you write it to the port: a scoreboard that queues handles of one reused object sees all entries change. It also holds the procedural protocol checks of the oEDA side. Keep the generated `fault_port` of the main port: to everything connected it is a plain `uvm_analysis_port`.
- **Scoreboard**: compares every observed transfer with the expected behaviour, inside `if (checks_enable)`, and reports a mismatch as `UVM_ERROR` with expected value, actual value and address or index. Increment `n_checked` with each comparison: `report_phase` prints `checked <n> items`, which shows whether a passing case checked anything. Entries still queued at the end are an error (`check_phase`).
- **Coverage**: bins on protocol states and data classes (boundaries, errors, wait states), crosses where the feature point asks for them. The two generated covergroups (values 0-31) are placeholders: replace them.
- **Properties**: SVA in `<mod>_if_pc.sv`, the equivalent check in monitor or scoreboard, a `cover property` for each trigger (`oeda-verilator.md` "Property checks are dual-tracked").
- **Sequences**: reusable helpers (`<mod>_write`, `<mod>_read`, `<mod>_idle`) in the block base sequence or `seq/comm_<mod>_methods.sv`. A helper that needs read data calls `get_response`. A check of every transfer belongs in the scoreboard; a sequence checks only what its scenario alone knows (register values after reset, the error answer to an illegal access), with `` `SEQ_CHECK_EQ(<what>, <actual>, <expected>) ``: it raises the `UVM_ERROR` and is counted, a hand-written `if` is not.
- **Register adapter** (`reg2<bus>`): generated as a plain field copy. Write the real bus conversion and prove it with one real register write and read; until then it is an open gap of the module.

## Expected values come from the specification

Never derive them from the RTL, not in a scoreboard, a reference model or an assertion: a check copied from the design cannot find its bugs. Where the specification is silent or allows two readings, stop and report it. In doc mode reading the RTL needs an approved request (`docs/framework/approvals.md` "RTL access").

## Reference model

Needed when the expected behaviour is more than inline scoreboard checks can express: data transformation, stateful or algorithmic behaviour, relations across signals, sequences of several transfers.

**Plan first, code after the user approved the plan**, not even an empty file before. The plan names: the file `uvc/<mod>/src/<mod>_ref_model.sv` (class `<mod>_ref_model`), its responsibilities per feature point, the API (monitor transactions in, expected values out), where the scoreboard calls it, the include in `uvc/<mod>/env/<mod>_pkg.sv` before the scoreboard, Verilator compatibility, the effort. A later change of its responsibilities needs a new approval. No hook checks this.

## Definition of done

A case is ready for the handover when:

- [ ] New protocol signals are in `<mod>_if.sv`, sampled in the monitor and covered in `<mod>_coverage.sv`.
- [ ] The driver drives real protocol behaviour, not just `card_sel`.
- [ ] The monitor creates a new item per transfer.
- [ ] The scoreboard has a real check, counts it in `n_checked`, and takes its expected values from the specification; the same holds for a check in a sequence (`` `SEQ_CHECK_EQ ``).
- [ ] Coverage has bins and crosses for the planned scenarios, not the generated placeholders.
- [ ] Every property has both sides, and every assertion with a trigger its `cover property`.
- [ ] The sequence starts on the right sequencer (`test-case.md` "Sequencer").
- [ ] The JSON entry carries only the macros and plusargs the case needs, and `UVM_TESTNAME` is an existing class.
- [ ] After the handover (debug_agent): the case ran without `UVM_ERROR` / `UVM_FATAL`, and the log shows that the intended behaviour was compared (`checked <n> items`, n > 0, printed by the scoreboard and for the checks in sequences).
