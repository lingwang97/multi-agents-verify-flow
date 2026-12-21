# oEDA local flow - machine setup (Linux)

> Division of labor: day-to-day commands and the pass criterion are canonized in `verify/CLAUDE.md` (oEDA section), the Verilator/OPEN_EDA coding rules in `.claude/rules/oeda-verilator.md`; this file covers only how a Linux machine is set up for the oEDA flow. Record the project's toolchain below once the flow runs - versions and the environment variables it relies on; shared EDA-root paths may stay absolute, user-level paths are written as `$HOME/...` (CLAUDE.md Conventions).

## Recommended toolchain

- **Verilator >= 5.054** (a recent OSS CAD Suite). Older releases reject some UVM/SystemVerilog forms - 5.040, for example, cannot parse `uvm_config_db #(<pkg>::<type>)::get/set` and rejects a function without a return type. The framework isolates the known cases under `OPEN_EDA` (`.claude/rules/oeda-verilator.md`); new code on an older release may hit more.
- **Accellera UVM-1.2** source tree. A simulator-bundled UVM can carry vendor code Verilator cannot parse; UVM 1.1d and IEEE 1800.2 differ in RAL, phasing and deprecated APIs.
- `/new-project` (P2) and `new_project.py check --stage project` report what this machine has against these versions, plus the lz4/zlib link probe, the C++ coroutine probe, the constraint solver and the waveform viewers below; `wsim_oeda` prints a warning on every run when Verilator or UVM differs. All are warnings - other versions still run.

## One-time setup

- Verilator: unpack the OSS CAD Suite and source its `environment` in the shell that runs the flow (`source <oss-cad-suite>/environment`); `verilator --version` must answer.
- UVM-1.2 library: `export UVM_HOME=<path>/uvm-1.2` (`wsim_oeda` default: `$HOME/tools/uvm-1.2`). Use a plain Accellera UVM-1.2 source tree - a simulator-bundled UVM can carry vendor code Verilator cannot parse.
- Python 3 with openpyxl for RalGen: `WSIM_PYTHON` in `script/sflow/flow_env.sh`, else `/usr/bin/python3` (the OSS CAD Suite python3 has no openpyxl).
- lz4 and zlib development libraries: Verilator links FST waveform tracing with `-llz4 -lz`, so they are required for the default (waved) build - `liblz4-dev zlib1g-dev` (Debian/Ubuntu) or `lz4-devel zlib-devel` (RHEL/CentOS/Rocky). The C++ compiler Verilator uses must find them.
- Compiler with its own sysroot: a conda/pip compiler on PATH (e.g. conda-forge gcc 14) searches only its sysroot, not `/usr/include` + `/usr/lib64`, so the waved build fails to find `lz4.h` even with the OS packages installed - while `-nowave` passes and `new_project.py check` reports "installed but the compiler cannot see them". Fix: `export WSIM_OEDA_CXXFLAGS=-I/usr/include WSIM_OEDA_LDFLAGS=-L/usr/lib64` (Debian: `-L/usr/lib/x86_64-linux-gnu`) in the same rc file as the rest of the tool env; keep the newer compiler - an older system gcc may not serve Verilator `--timing`.
- C++ compiler with coroutines: every UVM build uses Verilator `--timing`, which generates C++20 coroutines; Verilator's makefile calls the first `g++` on PATH (`-std=gnu++17 -fcoroutines`), so it must be g++ >= 10 (or clang >= 14). RHEL/Rocky 8 ships g++ 8.5 without `<coroutine>`: put a newer one first on PATH in the flow shell rc (e.g. the `gcc-toolset-12/13` `enable` script) - `export CXX` does not reach Verilator's makefile. `new_project.py check` compiles a small coroutine program with that `g++` (`cxx_coroutines`).
- Constraint solver: `randomize()` with constraints runs an SMT solver at simulation time - `z3` on PATH (Verilator's default, `z3 --in`; the OSS CAD Suite ships it in `bin/`, else the OS `z3` package), or another one through `VERILATOR_SOLVER` (e.g. `cvc5 --incremental`). Without one the first constrained `randomize()` fails at 0 ns with a UVM_FATAL. `check` reports it as `solver`.
- Waveforms: an FST viewer - Surfer or GTKWave, both shipped in the OSS CAD Suite `bin/` (on PATH once its `environment` is sourced). Optional: a headless server can leave viewing to another machine.

## Pitfalls

- csh/tcsh login shells: `wsim_oeda` is a bash script and does not see variables set only in `~/.cshrc` through its own shell (`setenv` values reach child processes fine - the pitfall is the OSS CAD Suite `environment`, a POSIX-sh script that cannot be sourced from csh). `/new-project` P2 writes the variables for you: `setenv`/path lines into `~/.cshrc` (csh/tcsh or an unknown shell), `export` + `source environment` into `~/.bashrc` (bash/zsh). In a shell opened before the write, or after changing a value, export them by hand.
- Builds live in `sim/oeda_build/<tag>_<sig>/` (three levels below the repo root, matching the `.f` path depth), shared by every case with the same filelist, defines and wave/coverage flags (`-wave`/`-nowave`, `-covrpt` give separate builds); delete the directory to force a rebuild. Builds are serialized with `flock` (util-linux) and the run queue needs bash >= 4.3.
- Simulations run `-j 2` in parallel by default; raise `-j` on a machine with more cores and memory (each Verilator build already uses every core).
- First build fails in the C++ compile with `coroutine: No such file or directory` (or `#error ... -fcoroutines`): the `g++` first on PATH is older than 10 - see One-time setup.
- UVM_FATAL at 0 ns from a `randomize()` call (Verilator reports the solver could not be started): no `z3` on PATH and no `VERILATOR_SOLVER`.
- Default build fails at link time but `-nowave` passes: the lz4/zlib development libraries are missing (FST tracing needs them; `wsim_oeda` prints the install hint).

## This machine

Project state: each project records its toolchain here - versions, packages, variable names (`$UVM_HOME`, `<oss-cad-suite>/environment`); shared EDA-root paths may stay absolute, user-level paths as `$HOME/...`. The framework keeps this section a placeholder - the file is carried, so `/new-project sync` merges framework changes into the sections above and leaves this one to the project.

- To be filled in: OSS CAD Suite path and Verilator version, `UVM_HOME`, `WSIM_PYTHON`, lz4/zlib packages, waveform viewer.
