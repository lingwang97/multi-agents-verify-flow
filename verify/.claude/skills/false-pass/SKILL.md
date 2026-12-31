---
name: false-pass
description: Find out whether a passing test case proves anything - cases that pass although nothing was checked, the expected value came from the DUT, or the error does not count. Six questions, how to follow a DUT fault to its error message, and the check matrix. review_agent has it from the start. Use when the user asks whether the results of a module can be trusted. Not while cases are written or debugged; the review stage that the user approves looks for false passes (lead-flow skill).
---

# False passes

Both flows count `UVM_ERROR` and `UVM_FATAL`, nothing else. A case therefore also passes when its check is absent, blind or silent. A pass proves something only when a wrong DUT would have failed.

## The method

For every feature point name one **DUT fault that violates it** (a wrong bit, a lost transfer, a response too late). Follow the fault through the code: pins → monitor → comparison → report, for a check in a sequence pins → driver → response → comparison → report. The point is covered only when a `UVM_ERROR` comes out at the end.

First run `python3 script/env_tools/progress.py --check <mod>` (from `verify/`). It finds two kinds by itself: a `done` or `partial` point whose case passed with `checked 0 items`, and an assertion whose failure is no UVM error. It cannot see the others.

## Six questions

| Question | False pass when |
|---|---|
| Was anything compared? | `checked 0 items` in the newest passing `sim.log` (scoreboards and `` `SEQ_CHECK_EQ `` print this line; an `if` with `uvm_error` in a sequence is a check too, but not counted), or far fewer than the transfers the sequence sends (a scoreboard from before `n_checked` prints no such line: find another proof in the log); checks switched off (`set_*_checks_enable`, `checks_enable`); `n_checked` counted where nothing is compared |
| Is the expected value independent? | it is taken from the DUT output, from the same monitored item or from the RTL, or no spec section asks for it; a register read is compared with the mirror value that the same read has just updated |
| Does every deviation reach the error branch? | an item is skipped without a message (unknown address, empty queue, other length, `if` without `else`); entries left at the end are not reported; `!=` against an X is not true, so the error is never taken: compare with `!==` |
| Does the error count? | it is a `uvm_info`, `uvm_warning`, `$display` or `$error`; an assertion has no `else` branch with `uvm_report_error`; a severity override or report catcher lowers it |
| Did the scenario happen? | the name or feature point promises more than the sequence sends; the result of a `randomize()` is ignored; the objection drops before the last answer; no covered bin or `cover property` shows it; a check in a sequence sits in a branch or loop that never ran, or the wait before it ended by its timeout without an error |
| Does this flow see the check at all? | the property exists as SVA only and the pass is from oEDA |

## Who uses it, and when

After development, never during it: the cases of the module pass on oEDA, or are open gaps.

- **Review** (review_agent, after the user approved the review): all feature points in scope, with the matrix below. Whoever wrote a check does not judge it.
- **The user asks for a module** (`/false-pass <mod>`): the main session does the same, puts the matrix into the reply, writes no report and changes nothing.

A false pass is fixed like any other testbench defect: "Who fixes what" in `.claude/skills/sim-flow/triage.md` section 7. The feature point goes back to `partial` with an open gap until a rerun shows the comparison.

## Check matrix

One row per feature point:

| Column | Content |
|---|---|
| FP | ID of the feature point |
| Check | file:line of the comparison or assertion |
| Spec | document and section the expected value comes from |
| Case | newest passing case, flow, its `checked <n> items` |
| Fault | the DUT fault you followed |
| Verdict | `caught`, `not caught` (with the place where the fault gets lost) or `open` (reading cannot decide it). An `open` row whose fault can be injected is simulated: `inject.md` next to this file; add `(simulated)` to the verdict that comes from it |
