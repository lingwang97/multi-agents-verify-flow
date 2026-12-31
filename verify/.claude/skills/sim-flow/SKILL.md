---
name: sim-flow
description: How to run and judge simulations in this verify environment - which flow (oEDA = Verilator, VCS), which cases after an edit, seeds, waiting for a run, pass criterion, result files; with oeda.md (environment faults, waveforms on the command line, coverage, limits of Verilator), vcs.md (approval tiers, concurrency, coverage merge, license errors) and triage.md (localizing a failure). Use before dispatching, proposing or starting simulation runs, and when a run failed or its result has to be judged.
---

# Simulation flow

Canonical home of running and judging simulations. debug_agent runs all of them, on both flows; other agents hand their cases over. Read the other files when their moment comes:

- `.claude/skills/sim-flow/oeda.md` - before oEDA coverage is collected, before the first waveform, when a build fails for a reason outside the test: environment faults, limits of the flow.
- `.claude/skills/sim-flow/vcs.md` - before a VCS run is proposed or started: who may start what, how many at a time, coverage collection and merge, license errors.
- `.claude/skills/sim-flow/triage.md` - when a run did not pass: from the status to the root cause.

Options are not listed here: `./wsim -h`, `./wsim_oeda -h`, `<tool>.py -h`. Machine setup: `docs/framework/eda_setup.md`.

## Two flows

- **oEDA** (`wsim_oeda`, Verilator, FST waves): develop and debug here first. **VCS** (`wsim`): confirms and converges.
- Loop: a case on oEDA until it is stable -> the same case on VCS -> VCS regressions and coverage. A case that oEDA cannot run or judge goes to VCS directly; what oEDA cannot do: `oeda.md` "Limits of the oEDA flow".
- **An oEDA PASS is necessary but never sufficient: sign-off is VCS only, and the user's decision.**
- The flows are compared by pass/fail and coverage (conv-report skill), never cycle by cycle: their random streams differ.

## Run

From the repo-root `sim/`, after `bash ../verify/script/file_manage.sh` when something under `script/` changed:

```bash
./wsim_oeda -c <case>                    # one case, waves on; several in one call: -c <case>,<case>,... (waves off)
./wsim_oeda -m <mod> [-covrpt]           # module regression, with coverage (read it with cov_gaps.py: oeda.md); groups: -smoke | -stage1 | -stage2 | -full
./wsim -c <case> [-fsdb]                 # VCS, the same selection options
```

- Several cases go into one call: they share builds and one invocation dir. `wsim_oeda` rebuilds by itself when a source changed.
- What is compiled follows from the case's `VCS_MACRO_OPT`: `+<MOD>_BLOCK_TEST` = block level (`uvm_blk_<mod>.f`, top `tb_top_<mod>.sv`), `+<SS>_SUBSYS_TEST` = subsystem level (`uvm_subsys_<ss>.f`, `tb_top_<ss>.sv`), else system level (`uvm.f`). A subsystem or system top runs real cases only after its DUT instance is wired; the state is in `docs/memory/arch_memory.md` §0 and §1. Until then the inert `<ss>_smoke_subsys_test` only validates compile and UVM phases.

## Which cases

Name what changed since the last result and run the smallest set that can show an effect. Never start a regression only because an edit was made.

`python3 script/env_tools/run_scope.py -m <mod>` (from `verify/`; `--vcs` for the VCS results) names the set: it compares what each case is built from with its last result (`scope.json` in the invocation dir), prints the command and says whether the edit needs a module regression. Follow it. This table is the fallback where it cannot tell - run-time data files, a tool or flow change, results without `scope.json`:

| Changed since the last result | Run now | One module regression at the end of the round |
|---|---|---|
| nothing, or comments and documents only | nothing - quote the last result with its invocation dir | no, unless new seeds are the purpose |
| the test, sequence or JSON entry of single cases | these cases | no |
| a shared sequence or base class | the cases that use it (`run_scope.py --uses <class>`) | yes |
| driver, monitor, scoreboard, interface, config of a UVC | the failing cases and a few cases of different feature points | yes |
| RTL, filelist, top, register table | the failing cases, then `-smoke` | yes |

- A round = the edits made for one goal (a batch of new cases, a group of bugs). It ends with at most one module regression, not one per edit.
- A sign-off, a reported passrate and a reported coverage total need a module regression newer than the last change of UVC, test, sequence, JSON and RTL: a partial run can miss a side effect, and coverage totals exist for whole modules only. The progress page marks results older than the verification code; it does not look at the RTL.

## Seeds

Every run takes a new random seed, in both flows. `-seed <n>` only repeats a run: a failure with its seed until it passes, then again without `-seed`. It forces one iteration. A result with a fixed seed is no evidence for the other values of a random stimulus.

## Wait for the run

- Whoever starts a run collects it: wait for every run you started, background runs included, and read its invocation dir before you report. Never end the turn on a "waiting for the background task" note. A run that outlives its time limit is named in the report with its invocation dir.
- Start a long run as a background task and wait for its completion notice. Where a shell has to wait: the PID (`wait <pid>`, `kill -0 <pid>`) or the `pass rate is:` line of `result.txt`, with a time limit. Never poll with `pgrep -f` or `ps | grep`: the pattern matches the waiting command itself and the loop never ends.
- Before the report no background shell of yours is still running.

## Judge the result

**Pass** = simulator exit 0 and no `UVM_ERROR` / `UVM_FATAL` in `sim.log`. A pass of a case whose scoreboard compares nothing proves nothing: `false-pass` skill.

One dir per invocation, `sim/uvm_scratch_oeda_<target>_<timestamp>/` or `sim/uvm_scratch_<target>_<timestamp>_.../` (`-tag <t>`: a name behind the timestamp; `-nopostfix -tag <t>`: a fixed name, a rerun replaces it):

| File | oEDA | VCS |
|---|---|---|
| `result.txt` | every run with its seed; the `pass rate is:` line closes a finished invocation | the same, without seeds |
| rerun commands of failures | `fail_rerun.txt` (more than one case) | `fail_wave.txt` |
| compile log | `comp_<case>/build/compile.log` (shared build in `sim/oeda_build/`) | `comp_<case>/compile.log` |
| log and wave of a run | `sim_<case>_iter<N>/sim.log`, `wave.fst` | `*sim_<case>*_iter<N>_<level>/sim.log`, `novas.fsdb` with `-fsdb` (`wave_error.txt`: dumps that failed) |

- Statuses other than PASS: `FAIL`, `compile_error`, and on VCS `sim_timeout` / `compile_timeout` (stopped by `-timeout`), `license_error`, `sim_setup_error`. What to do with each: `triage.md`.
- `pass rate is: 0%. no run: <reason>` with exit status 1: nothing was selected or started; the reason is a wrong name, group or option, not a test result.

### Passrate of a module

Counted by case, per module and flow, pre-sim and post-sim apart. A case passes when every iteration of its latest run passed; a case without a run counts as not passed.

- **Pre-sim** (RTL): passed cases / all cases of `json/case/<mod>.json` that a regression selects at RTL, i.e. without `gate_only` and without `#` in the name (disabled).
- **Post-sim**: the `gate_post_sim` cases, one rate for `-l gate` and one for `-l post`; a case passes a level when the latest run of every corner it ran at passed.

Refresh it with `./wsim_oeda -m <mod>` (VCS: `wsim`) and read it from `python3 script/env_tools/progress.py --text` (`oEDA <passed>/<all>`, `VCS <passed>/<all>`, `post-sim: gate <passed>/<all>  post <passed>/<all>`) or the progress page, never from your own count. The `pass rate is:` line of a `result.txt` counts the runs of that one invocation, every iteration: it marks a finished invocation and is not the passrate the 80% of `vcs.md` refers to.

## Report

Name the scope and its reason ("scoreboard changed: 4 failing cases, then `-m <mod>`"), the invocation dirs, and the passrate with its date.
