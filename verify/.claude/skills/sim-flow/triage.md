# From a failed run to its cause

Work in this order. Each step needs only what the step before found; do not open a waveform or change code before steps 1-3.

## 1. Sort by status

| Status in `result.txt` | Meaning | Next |
|---|---|---|
| `license_error`, `sim_setup_error` | the host or the flow, not the test | stop, report (`vcs.md` "Execution"); no fix in the verification code |
| oEDA: a build or run that fails for want of a library, compiler or constraint solver | the host, shown as `compile_error` or `FAIL` | compare with `oeda.md` "Environment, not the test" first; stop, report |
| `compile_error` | first error of the compile log | the case's own edit, a missing file in the filelist (`.claude/rules/filelists.md`), a form the simulator rejects (`.claude/rules/oeda-verilator.md`), an unguarded property |
| `compile_timeout`, `sim_timeout` | stopped by `-timeout` | license queue or slow host: the log has not started or still grows. Hang: simulated time stands still, or an objection is never dropped |
| `FAIL` without a UVM report summary | the simulator ended early | the last lines of `sim.log`: fatal, null object, bad plusarg, crash |
| `FAIL` with errors | a check fired | step 2 |

## 2. Group the failures

Compare the first error of every failing run: same message, component and source line = one group, one cause to look for. The progress page lists the groups (`Failing cases`). Take the group with most cases first, and in it the case that fails earliest in simulated time.

## 3. Read the first error

The first `UVM_ERROR` / `UVM_FATAL` counts, later ones are usually its consequence. Note the time, the component, the source line, and the expected and actual value.

## 4. Reproduce

- Rerun that one case with its seed and a waveform: the command is in `fail_rerun.txt` / `fail_wave.txt` (oEDA: `-c <case> -seed <n>` dumps FST; VCS: `-fsdb`). Reading an FST without a viewer: `oeda.md` "Waveform on the command line".
- It passes with the same seed: something changed since (`run_scope.py -m <mod>` names it), or the result depends on event order or an uninitialized value. Find out which; a failure that went away is not fixed.

## 5. Follow the wrong value back

From the check towards the stimulus, stop at the first point that is wrong:

| Question | If not | Fault in |
|---|---|---|
| Does the spec ask for the expected value? | the check or reference model is wrong - or the spec is ambiguous | testbench, or the spec: stop |
| Is the actual value what the interface pins show at that time? | the monitor samples or decodes wrongly | testbench |
| Is the stimulus legal by the protocol, reset and configuration done? | driver, sequence or configuration | testbench |
| All of it right? | the DUT behaves differently from the spec | DUT: stop |

- **Testbench**: fix it within the scope tiers of your charter.
- **DUT suspected**: no workaround in the testbench. Report case, seed, time, expected and actual value, the spec section and the wave. If the cause has to be found inside the design in doc mode: RTL ACCESS REQUEST (ops §1).
- **Behaviour and spec do not match, or the spec allows two readings**: stop, report it for the user's decision.

Never make a case pass by hiding the failure: no check removed or relaxed, no severity lowered, no constraint narrowed around the failing value, no seed picked, no delay or longer timeout added, unless the cause you found asks for exactly that - then name it in the report.

## 6. The two flows disagree

| Case | Look for |
|---|---|
| passes on oEDA, fails on VCS | a check that exists only there (SVA); an X that Verilator, being two-state, does not show; a register without reset (VCS block and subsystem builds start registers at random values); event order between `initial` blocks or a race on the clock edge; a constraint solved differently; an `OPEN_EDA` branch that does something else than its `` `else `` |
| passes on VCS, fails on oEDA | a construct Verilator handles differently: isolate it by the rule in `oeda-verilator.md`, the VCS form unchanged; an `OPEN_EDA` check that is not equivalent to its SVA |

Reproduce on each flow with its own failing seed: the same number gives another stimulus on the other simulator.

## 7. Fix and confirm

1. One cause per fix. A check changed on one side of the dual-track pair is mirrored on the other.
2. The failing case with the failing seed, then without `-seed`.
3. The cases `run_scope.py -m <mod>` names, by `SKILL.md` "Which cases".
4. Bug log `docs/memory/debug/<mod>.md`: opened when you start on the bug, `fixed` only after item 2 passed.

**Give up in time**: after three fixes for one cause without new evidence, stop and report the hypotheses, what speaks for and against each, and what is missing (a waveform, RTL access, a spec answer).
