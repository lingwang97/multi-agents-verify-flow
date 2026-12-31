---
name: false-pass
description: Find out whether a passing test case proves anything - cases that pass although nothing was checked, the expected value came from the DUT, or the error does not count. Six questions, how to follow a DUT fault to its error message, and the check matrix. review_agent has it from the start. Use before you write or change a check (scoreboard, reference model, assertion), before you accept the first pass of a new case, and when the user asks whether the results of a module can be trusted.
---

# False passes

Both flows count `UVM_ERROR` and `UVM_FATAL`, nothing else. A case therefore also passes when its check is absent, blind or silent. A pass proves something only when a wrong DUT would have failed.

## The method

For every feature point name one **DUT fault that violates it** (a wrong bit, a lost transfer, a response too late). Follow the fault through the code: pins → monitor → comparison → report. The point is covered only when a `UVM_ERROR` comes out at the end.

First run `python3 script/env_tools/progress.py --check <mod>` (from `verify/`). It finds two kinds by itself: a `done` or `partial` point whose case passed with `checked 0 items`, and an assertion whose failure is no UVM error. It cannot see the others.

## Six questions

| Question | False pass when |
|---|---|
| Was anything compared? | `checked 0 items` in the newest passing `sim.log`, or far fewer than the transfers the sequence sends (a scoreboard from before `n_checked` prints no such line: find another proof in the log); checks switched off (`set_*_checks_enable`, `checks_enable`); `n_checked` counted where nothing is compared |
| Is the expected value independent? | it is taken from the DUT output, from the same monitored item or from the RTL, or no spec section asks for it |
| Does every deviation reach the error branch? | an item is skipped without a message (unknown address, empty queue, other length, `if` without `else`); entries left at the end are not reported; `!=` against an X is not true, so the error is never taken: compare with `!==` |
| Does the error count? | it is a `uvm_info`, `uvm_warning`, `$display` or `$error`; an assertion has no `else` branch with `uvm_report_error`; a severity override or report catcher lowers it |
| Did the scenario happen? | the name or feature point promises more than the sequence sends; the result of a `randomize()` is ignored; the objection drops before the last answer; no covered bin or `cover property` shows it |
| Does this flow see the check at all? | the property exists as SVA only and the pass is from oEDA |

## Who uses it how

- **Writing or changing a check** (dev_agent, debug_agent): go through the six questions for that check before you hand it over or rerun it. Name the fault it catches in the handover or in the bug log.
- **Accepting a first pass** (debug_agent): questions 1 and 5, with the log of the run.
- **Review** (review_agent): all feature points in scope, with the matrix below. Only the reviewer fills it in: whoever wrote the check does not judge it.
- **The user asks for a module**: do the review part, put the matrix into the reply and change nothing.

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
| Verdict | `caught`, `not caught` (with the place where the fault gets lost) or `open` (reading cannot decide it; the fault would have to be simulated) |
