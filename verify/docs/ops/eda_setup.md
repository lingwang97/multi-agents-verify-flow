# EDA machine setup (Linux) - oEDA and VCS flows

> Division of labor: day-to-day commands and the pass criterion are canonized in `verify/CLAUDE.md` (VCS and oEDA sections), the Verilator/OPEN_EDA coding rules in `.claude/rules/oeda-verilator.md`, what agents do when a run hits a license or environment error in `docs/ops/multi_agent_ops.md` §3; this file covers only how a Linux machine is set up for the two flows. Record the project's toolchain below once the flows run - versions and the environment variables they rely on; shared EDA-root paths may stay absolute, user-level paths are written as `$HOME/...` (CLAUDE.md Conventions).

## Recommended toolchain

- **Verilator >= 5.054** (a recent OSS CAD Suite). Older releases reject some UVM/SystemVerilog forms - 5.040, for example, cannot parse `uvm_config_db #(<pkg>::<type>)::get/set` and rejects a function without a return type. The framework isolates the known cases under `OPEN_EDA` (`.claude/rules/oeda-verilator.md`); new code on an older release may hit more.
- **Accellera UVM-1.2** source tree. A simulator-bundled UVM can carry vendor code Verilator cannot parse; UVM 1.1d and IEEE 1800.2 differ in RAL, phasing and deprecated APIs.
- `/new-project` (P2) and `new_project.py check --stage project` report what this machine has against these versions, plus the lz4/zlib link probe, the C++ coroutine probe, the constraint solver, the waveform viewers, Graphviz `dot`, and for VCS the `vcs`/`verdi_home`/`vcs_license` findings below; `wsim_oeda` prints a warning on every run when Verilator or UVM differs. All toolchain-version findings are warnings - other versions still run.

## oEDA one-time setup

- Verilator: unpack the OSS CAD Suite and source its `environment` in the shell that runs the flow (`source <oss-cad-suite>/environment`); `verilator --version` must answer.
- UVM-1.2 library: `export UVM_HOME=<path>/uvm-1.2` (`wsim_oeda` default: `$HOME/tools/uvm-1.2`). Use a plain Accellera UVM-1.2 source tree - a simulator-bundled UVM can carry vendor code Verilator cannot parse.
- Python 3 with openpyxl for RalGen: `WSIM_PYTHON` in `script/sflow/flow_env.sh`, else `/usr/bin/python3` (the OSS CAD Suite python3 has no openpyxl).
- lz4 and zlib development libraries: Verilator links FST waveform tracing with `-llz4 -lz`, so they are required for the default (waved) build - `liblz4-dev zlib1g-dev` (Debian/Ubuntu) or `lz4-devel zlib-devel` (RHEL/CentOS/Rocky). The C++ compiler Verilator uses must find them.
- Compiler with its own sysroot: a conda/pip compiler on PATH (e.g. conda-forge gcc 14) searches only its sysroot, not `/usr/include` + `/usr/lib64`, so the waved build fails to find `lz4.h` even with the OS packages installed - while `-nowave` passes and `new_project.py check` reports "installed but the compiler cannot see them". Fix: `export WSIM_OEDA_CXXFLAGS=-I/usr/include WSIM_OEDA_LDFLAGS=-L/usr/lib64` (Debian: `-L/usr/lib/x86_64-linux-gnu`) in the same rc file as the rest of the tool env; keep the newer compiler - an older system gcc may not serve Verilator `--timing`.
- C++ compiler with coroutines: every UVM build uses Verilator `--timing`, which generates C++20 coroutines; Verilator's makefile calls the first `g++` on PATH (`-std=gnu++17 -fcoroutines`), so it must be g++ >= 10 (or clang >= 14). RHEL/Rocky 8 ships g++ 8.5 without `<coroutine>`: put a newer one first on PATH in the flow shell rc (e.g. the `gcc-toolset-12/13` `enable` script) - `export CXX` does not reach Verilator's makefile. `new_project.py check` compiles a small coroutine program with that `g++` (`cxx_coroutines`).
- Constraint solver: `randomize()` with constraints runs an SMT solver at simulation time - `z3` on PATH (Verilator's default, `z3 --in`; the OSS CAD Suite ships it in `bin/`, else the OS `z3` package), or another one through `VERILATOR_SOLVER` (e.g. `cvc5 --incremental`). Without one the first constrained `randomize()` fails at 0 ns with a UVM_FATAL. `check` reports it as `solver`.
- Waveforms: an FST viewer - Surfer or GTKWave, both shipped in the OSS CAD Suite `bin/` (on PATH once its `environment` is sourced). Optional: a headless server can leave viewing to another machine.
- Graphviz (optional, both flows): `dot` renders the env-structure diagrams of `script/env_tools/envdiag.py` (also used by `config_view.py --env-svg`). Install the OS `graphviz` package so that `dot` is on PATH, or point `ENVDIAG_DOT` at the binary; without it the tools write the `.dot` sources and fall back to the built-in SVGs. No simulation or structure check needs it. `check` reports it as `graphviz_dot` and looks on PATH only, so it stays WARN when only `ENVDIAG_DOT` is set.

## VCS / Verdi host

- `vcs` and `verdi` on PATH: `wsim` runs VCS through make from PATH, and `-gui` / opening an FSDB need `verdi` there; `VERDI_HOME` alone serves only the `-fsdb` dump (its VCS PLI). `check` reports a tool found elsewhere (`$VCS_HOME`, next to Verdi or Verilator) as WARN.
- Licenses: VCS reads `SNPSLMD_LICENSE_FILE` (or `LM_LICENSE_FILE`). They are machine-level - set them in the login rc or let the site init set them, never in `flow_env.sh` (`.claude/rules/flow-scripts.md`). `check` reports only whether one is set (`vcs_license`, values never shown); `new_project.py check --stage project --probe-license` compiles and runs a one-line module with the `vcs` on PATH and tells apart: no license configured / compile license not obtained / runtime license not obtained / OK.
- Site environment: where the site sets up the tools by an init script plus environment modules (e.g. `source <site>/init.csh` + `module load vcs/<ver> verdi/<ver>`), record them as `eda_site_init` / `eda_modules` (P2) and write them with `new_project.py shell-setup --site-init <init> --module <name> ...` - one if-exists block (`source`, then `module load`), the csh form into `~/.cshrc`, the bash form (give the `.sh` init) into `~/.bashrc`.
- License queueing is built in: the compile runs with `-licqueue` and simv with `+vcs+lic+wait` (`script/sflow/Makefile`), so a busy license server makes a run wait, bounded by `-timeout`. A license that is not configured or not obtainable at all fails the compile at once: `wsim` records `license_error` in `result.txt` (also `compile_timeout`, `compile_error`) and closes the invocation; license messages in the log of a compile that did produce `simv` are only a queue wait. A runtime license that cannot be obtained is `license_error` too, a simulation stopped by `-timeout` is `sim_timeout`. Without LSF a group run starts at most `WSIM_LOCAL_MAX_JOBS` jobs at a time (`flow_env.sh`, `-j`): keep it within the license count.

- DPO (`-dpo learn|apply|apply_reco|refer`) writes the shared database under `WSIM_DPO_DB` (`flow_env.sh`, P3 `dpo_db`); `wsim` stops before any compile when it is empty, missing or not writable for the user. Who may write is that directory's permission - the database owner grants it (group or ACL); there is no user list in the scripts.

## Agent environment

- Claude Code and every agent it starts run their shell commands in the environment Claude Code was launched with. A change to the rc (`shell-setup --doit`, a new `module load`, a license variable) reaches new login shells only: restart Claude Code before rechecking (`new_project.py check`, `--probe-license`) or running `wsim`/`wsim_oeda`; until then a command can run through a login shell (`csh -c '...'` / `bash -lc '...'`).

## Pitfalls

- csh/tcsh login shells: `wsim_oeda` is a bash script and does not see variables set only in `~/.cshrc` through its own shell (`setenv` values reach child processes fine - the pitfall is the OSS CAD Suite `environment`, a POSIX-sh script that cannot be sourced from csh). `/new-project` P2 writes the variables for you: `setenv`/path lines into `~/.cshrc` (csh/tcsh or an unknown shell), `export` + `source environment` into `~/.bashrc` (bash/zsh). In a shell opened before the write, or after changing a value, export them by hand.
- Builds live in `sim/oeda_build/<tag>_<sig>/` (three levels below the repo root, matching the `.f` path depth), shared by every case with the same filelist, defines and wave/coverage flags (`-wave`/`-nowave`, `-covrpt` give separate builds); delete the directory to force a rebuild. Builds are serialized with `flock` (util-linux) and the run queue needs bash >= 4.3.
- Simulations run `-j 2` in parallel by default; raise `-j` on a machine with more cores and memory (each Verilator build already uses every core).
- First build fails in the C++ compile with `coroutine: No such file or directory` (or `#error ... -fcoroutines`): the `g++` first on PATH is older than 10 - see oEDA one-time setup.
- UVM_FATAL at 0 ns from a `randomize()` call (Verilator reports the solver could not be started): no `z3` on PATH and no `VERILATOR_SOLVER`.
- Default build fails at link time but `-nowave` passes: the lz4/zlib development libraries are missing (FST tracing needs them; `wsim_oeda` prints the install hint).
- VCS `result.txt` shows `license_error` (`compile.log`: `Cannot find license file`, `Failed to obtain license`, `Licensed number of users already reached`): an environment problem, not a test result - check the license variables in the shell that ran `wsim` (Agent environment above), then `--probe-license`.
- `vcs: Command not found` from make although `check` found VCS: it was found off PATH - add its bin or the site `module load` to the rc and restart.

## This machine

Project state: each project records its toolchain here - versions, packages, variable names (`$UVM_HOME`, `<oss-cad-suite>/environment`, the license variable names, the site init and modules); shared EDA-root paths may stay absolute, user-level paths as `$HOME/...`. The framework keeps this section a placeholder - the file is carried, so `/new-project sync` merges framework changes into the sections above and leaves this one to the project.

- To be filled in: OSS CAD Suite path and Verilator version, `UVM_HOME`, `WSIM_PYTHON`, lz4/zlib packages, waveform viewer; VCS and Verdi versions, license variable names (set or not - never the values), site init script and modules, the rc file that holds them.
