# oEDA runs (Verilator)

What goes beyond the everyday commands of `SKILL.md`: builds, environment faults, waveforms on the command line, coverage, limits. Read it when a build or run fails for a reason that is not in the test, before the first waveform, and before coverage is collected.

## Builds and run time

- Cases with the same filelist, macros and wave / coverage flags share one build in `sim/oeda_build/<tag>_<sig>/`; `-wave`, `-nowave` and `-covrpt` each make a separate one. A build runs again by itself when a source changed. Delete that one directory to force it - only when a log contradicts the source.
- The build compiles `sim/oeda_build/<tag>_<sig>/uvm_oeda.f` (from the case: `comp_<case>/build/`), the filelist with every nested `-f` / `-F` list expanded, comments dropped and an `+incdir` per directory added. When a source is not found, look there; path rules: `.claude/rules/filelists.md`.
- Builds run one after the other and use every core; `-j <N>` (default 2) only sets the parallel simulations.
- `wsim_oeda` has no `-timeout`. For a case that may hang: `timeout <seconds> ./wsim_oeda -c <case>`. Exit status 124 = stopped by the limit; `result.txt` then has no `pass rate is:` line, and the last lines of `sim.log` show where simulated time stopped.

## Environment, not the test

These look like a failure of the case. Do not change verification code: stop, report the finding with the invocation dir; the fix is the row of the same name in `docs/framework/eda_setup.md` "oEDA one-time setup". `python3 script/new_project/new_project.py check --stage project` names it too.

| Seen | Finding |
|---|---|
| `wsim_oeda` ends with `ERROR!!!` before an invocation dir exists: `verilator not on PATH`, `UVM library not found` | `verilator`, `uvm_home` |
| `compile_error`, log: `lz4.h` not found or `-llz4` / `-lz` cannot be linked; `-nowave` builds | `lz4` |
| `compile_error`, log: `coroutine: No such file or directory` or `#error ... -fcoroutines` | `cxx_coroutines` |
| `FAIL` with `randomization failed` at 0 ns, before it in `sim.log`: `Unable to communicate with SAT solver` | `solver` |
| RalGen failed, or the register table was not found | `WSIM_REG_TABLE`: `.claude/rules/ral.md` |

`randomization failed` without the solver line is a real conflict of constraints. `%Error: <file>:<line>` in the compile log is the code: the first one counts, the others often follow from it.

## Waveform on the command line

An agent has no waveform viewer. `fst2vcd` (OSS CAD Suite) writes the wave as text; never print it whole, filter by signal and time. In the run dir:

```bash
# signal names (regular expression on the full path)
fst2vcd -f wave.fst | awk '$1=="$scope"{s=s $3 "."} $1=="$upscope"{sub(/[^.]*\.$/,"",s)} $1=="$var"{print s $5} /enddefinitions/{exit}' | grep -i <name>
# value changes of the signals that match re, from time a to b
fst2vcd -f wave.fst | awk -v re='<mod>.*(sel|addr)$' -v a=<from> -v b=<to> '
  $1=="$scope"{s=s $3 "."} $1=="$upscope"{sub(/[^.]*\.$/,"",s)} $1=="$var" && (s $5)~re {n[$4]=n[$4] " " s $5}
  /^#/{t=substr($0,2)+0; if(t>b) exit} t<a{next}
  /^b/ && ($2 in n){print t, n[$2], substr($1,2)} /^[01xz]/ && (substr($0,2) in n){print t, n[substr($0,2)], substr($0,1,1)}' | head -100
```

- Times are in units of the wave: `fst2vcd -f wave.fst | grep -A1 timescale`. With `10ps`, 1 ns of `sim.log` is 100.
- Only changes are printed: a signal without a line in the window kept its last value, so start the window early enough to see it.
- For the user: `wave.fst` opens in Surfer or GTKWave.

## Coverage

Line, branch and toggle coverage are the feedback of development, never a sign-off number: once per case batch `./wsim_oeda -m <mod> -covrpt`, then `python3 script/env_tools/cov_gaps.py -t <mod>` (from `verify/`). It lists zero-hit DUT points and stuck bits - a field that only ever held one value. A planned value that never occurred is an open gap in `docs/features/<mod>/PROGRESS.md` and the feature point stays `partial` (`docs/features/README.md`). The totals `-covrpt` prints mix testbench and DUT; use `cov_gaps.py`.

## Limits of the oEDA flow

What an oEDA result cannot show; each item must have run on VCS before a sign-off:

- functional coverage closure: Verilator 5.054 collects covergroup bins with `-covrpt` and `cov_gaps.py` lists those without a hit, older releases may only parse them; use it as development feedback, closure counts on VCS only (`WSIM_OEDA_COV=none` regenerates the RAL without covergroups for the oEDA build);
- SVA and its covers: the oEDA side has the procedural checks instead (`.claude/rules/oeda-verilator.md` "Property checks are dual-tracked");
- complex constraints: only simple ones are solved;
- gate / post-layout level and DPO: `wsim` only;
- X propagation: Verilator is two-state;
- register backdoor and `uvm_hdl_*` calls: the build passes `+define+UVM_NO_DPI` (UVM's HDL access has vendor backends only), so such a call ends the run with a `UVM_FATAL` "uvm_hdl DPI routines are compiled off". The project's own `dpi_func.c` works.
