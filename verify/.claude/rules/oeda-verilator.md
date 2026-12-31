---
paths:
  - "**/*.sv"
  - "**/*.svh"
  - "script/env_tools/gen_uvm_env.py"
  - "script/env_tools/gen_uvc.py"
---

# Verilator / OPEN_EDA coding rules (canonical home)

Every SV source must compile on both flows: VCS (sign-off) and oEDA (Verilator, `+define+OPEN_EDA`). Running and judging, sign-off policy: `sim-flow` skill.

## Coding rules

- A VCS/Verilator compatibility difference is isolated with `` `ifdef OPEN_EDA `` / `` `else ``: the Verilator form goes in the `OPEN_EDA` branch, the `` `else `` branch keeps the VCS form unchanged (never rewrite VCS sign-off code for Verilator's sake). Verilator versions differ in what they accept, so the guard holds even where the new form looks portable.
- No `program` blocks outside an `` `ifndef OPEN_EDA `` guard (Verilator does not support them).
- Assign a vif and `uvm_config_db::set` it in ONE `initial` block — Verilator gives no ordering guarantee between initial blocks.
- Keep constraints simple; tests that need complex constraints must pass on VCS.
- Dequeue only with `pop_front()` / `pop_back()` (or `delete(i)`), never by re-assigning a slice of the queue to itself (`q = q[1:$];`, `q = q[0:$-1];`): Verilator does not handle the self-slice as a dequeue the way VCS does, and the slice copies the whole queue on every call. Check `size()` before popping.
- A package-scoped type is not a type argument of `uvm_config_db #(...)`: under `OPEN_EDA` use a class-scope typedef (`typedef <mod>_pkg::<mod>_base_cfg <mod>_cfg_t;`), as the generated base tests do. Older Verilator releases (5.040 was one) cannot parse the direct form.
- Give every function a return type, `void` included.
- Never start a comment with `verilator` (`// verilator ...` is parsed as a lint pragma → `%Error-BADVLTPRAGMA`).
- Covergroups are fine to write: both flows compile them, closure counts on VCS only. All limits of an oEDA result: `sim-flow` skill, `oeda.md`.

## Property checks are dual-tracked

- VCS side: SVA concurrent assertions / property coverage live only in `<mod>_if_pc.sv`, wholly wrapped in `` `ifndef OPEN_EDA ``.
- Every assertion with a trigger (`a |-> b`) has a `cover property` of that scenario next to it, and a feature point with the method "property assertion" has at least one per planned scenario: an assertion that never fails can also be one that never triggered. Names `p_<x>` / `a_<x>` / `c_<x>`; gate the assertions with `checks_enable`, the covers with `coverage_enable` of the interface. Covers are collected with `wsim -cm` only and need no oEDA twin (`progress.py --check` names a file with assertions and no cover).
- Every assertion reports its failure in an `else` branch with `uvm_report_error`: the flows count UVM errors only, a bare SVA failure or `$error` leaves the case passing (`progress.py --check` names such an assertion).
- oEDA side: logic-equivalent procedural checks live in the monitor/scoreboard, wrapped in `` `ifdef OPEN_EDA ``; they count toward the oEDA passrate.
- Bare SVA must never appear in an unguarded file. A changed check on one side must be mirrored on the other (review-enforced).

The guards the generated files already have: `.claude/rules/generated-assembly.md` "Editing the templates".
