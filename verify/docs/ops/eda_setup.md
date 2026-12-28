# EDA machine setup (Linux) - oEDA and VCS flows

> Division of labor: day-to-day commands and the pass criterion are canonized in `verify/CLAUDE.md` (VCS and oEDA sections), the Verilator/OPEN_EDA coding rules in `.claude/rules/oeda-verilator.md`, what agents do when a run hits a license or environment error in `docs/ops/multi_agent_ops.md` §3; this file covers only how a Linux machine is set up for the two flows. What one project's machine has - versions, variables, the rc file - is recorded in `docs/memory/arch_memory.md` §3, not here.

## Recommended toolchain

- **Verilator >= 5.054** (a recent OSS CAD Suite). Older releases reject some UVM/SystemVerilog forms - 5.040, for example, cannot parse `uvm_config_db #(<pkg>::<type>)::get/set` and rejects a function without a return type. The framework isolates the known cases under `OPEN_EDA` (`.claude/rules/oeda-verilator.md`); new code on an older release may hit more.
- **Accellera UVM-1.2** source tree. A simulator-bundled UVM can carry vendor code Verilator cannot parse; UVM 1.1d and IEEE 1800.2 differ in RAL, phasing and deprecated APIs.
- Other versions still run: a version finding is a warning, repeated by `wsim_oeda` on every run.

What this machine has against all of the below: `python3 script/new_project/new_project.py check --stage project` (names in parentheses are its findings; each prints the fix). `/new-project` P2 goes through them and writes the variables into the login rc.

## oEDA one-time setup

| Need | How | Without it |
|---|---|---|
| Verilator (`verilator`) | unpack the OSS CAD Suite and source its `environment` in the shell that runs the flow; csh: put its `bin/` on PATH (the script is POSIX sh). `verilator --version` must answer | no build |
| UVM-1.2 library (`uvm_home`) | `export UVM_HOME=<path>/uvm-1.2` (`wsim_oeda` default: `$HOME/tools/uvm-1.2`) | `wsim_oeda` stops; a simulator-bundled UVM gives parse errors |
| Python 3 with openpyxl, for RalGen | `WSIM_PYTHON` in `script/sflow/flow_env.sh`, else `/usr/bin/python3` (the suite's python3 has no openpyxl) | cases that compile the RAL model fail |
| lz4 and zlib development libraries (`lz4`) | `liblz4-dev zlib1g-dev` (Debian/Ubuntu), `lz4-devel zlib-devel` (RHEL/CentOS/Rocky) | the default (waved) build fails at link time, `-nowave` passes: FST tracing links `-llz4 -lz` |
| the same libraries visible to the compiler (`lz4`: "installed but the compiler cannot see them") | a conda/pip compiler on PATH searches only its own sysroot: `export WSIM_OEDA_CXXFLAGS=-I/usr/include WSIM_OEDA_LDFLAGS=-L/usr/lib64` (Debian: `-L/usr/lib/x86_64-linux-gnu`) in the rc of the tool env. Keep the newer compiler | `lz4.h` not found although the packages are installed, `-nowave` passes |
| g++ >= 10 or clang >= 14 (`cxx_coroutines`) | Verilator's makefile takes the first `g++` on PATH: put a newer one first in the rc (RHEL/Rocky 8 ships 8.5: `enable` script of `gcc-toolset-12/13`). `export CXX` does not reach that makefile | first build stops with `coroutine: No such file or directory` or `#error ... -fcoroutines`: every UVM build uses `--timing`, C++20 coroutines |
| SMT solver (`solver`) | `z3` on PATH (default; in the suite's `bin/` or the OS package), or another one through `VERILATOR_SOLVER` (e.g. `cvc5 --incremental`) | UVM_FATAL at 0 ns from the first constrained `randomize()` |
| FST viewer (`wave_viewer`), optional | Surfer or GTKWave, both in the suite's `bin/` | view the waves on another machine |
| Graphviz `dot` (`graphviz_dot`), optional | OS package `graphviz`, or `ENVDIAG_DOT=<binary>` (then the finding stays WARN: it looks on PATH only) | `envdiag.py` and `config_view.py --env-svg` write `.dot` sources and fall back to the built-in SVGs; no simulation or structure check needs it |
| `flock` (util-linux), bash >= 4.3 (`shell_tools`) | OS packages | without `flock` the builds of concurrent runs are not serialized (warning); `wsim_oeda` stops on an older bash |

## VCS / Verdi host

- **PATH** (`vcs`, `verdi_home`): `wsim` runs VCS through make from PATH, and `-gui` / opening an FSDB need `verdi` there; `VERDI_HOME` serves only the `-fsdb` dump: VCS links the dumper of that install itself, the Makefile names no `novas.tab` / `pli.a` (a second dumper leaves the design signals out of the wave). A dump that failed is a WARNING of `wsim` and a line in `wave_error.txt` of the invocation dir; the result of the case does not change. `check` reports a tool found elsewhere (`$VCS_HOME`, next to Verdi or Verilator) as WARN; make then says `vcs: Command not found` - add its bin or the site `module load` to the rc.
- **Licenses** (`vcs_license`): VCS reads `SNPSLMD_LICENSE_FILE` (or `LM_LICENSE_FILE`), machine-level values: set them in the login rc or let the site init set them, never in `flow_env.sh` (`.claude/rules/flow-scripts.md`). `check` reports only whether one is set, never the value; `check --stage project --probe-license` compiles and runs a one-line module and tells apart: no license configured / compile license not obtained / runtime license not obtained / OK.
- **`license_error` in `result.txt`** (`compile.log`: `Cannot find license file`, `Failed to obtain license`, `Licensed number of users already reached`) is an environment problem, not a test result: check the license variables in the shell that ran `wsim`, then `--probe-license`.
- **License queueing** is built in: the compile runs with `-licqueue` and simv with `+vcs+lic+wait` (`script/sflow/Makefile`), so a busy server makes a run wait, bounded by `-timeout` (`compile_timeout` / `sim_timeout`). A license that is not configured or not obtainable at all fails at once (`license_error`, compile or runtime). License messages in the log of a compile that did produce `simv` are only a queue wait. Without LSF a group run starts at most `WSIM_LOCAL_MAX_JOBS` jobs at a time (`flow_env.sh`, `-j`): keep it within the license count.
- **Site environment**: a site init script plus environment modules (e.g. `source <site>/init.csh` + `module load vcs/<ver> verdi/<ver>`) are recorded as `eda_site_init` / `eda_modules` (P2); `new_project.py shell-setup --site-init <init> --module <name> ...` writes them into the rc as one if-exists block.
- **DPO** (`-dpo learn|apply|apply_reco|refer`) writes the shared database under `WSIM_DPO_DB` (`flow_env.sh`, P3 `dpo_db`); `wsim` stops before any compile when it is empty, missing or not writable for the user. Who may write is that directory's permission - the database owner grants it (group or ACL); there is no user list in the scripts.

## Agent environment

- **Claude Code >= 2.1.295** (`claude_code`; `claude --version`), the same on every host of the project: the write guard relies on the hook field `onFailure`, and Claude Code ignores agent and skill fields it does not know without an error. **`python3` on PATH** (`hooks`): every hook is started with it.
- Claude Code and every agent it starts run their shell commands in the environment Claude Code was launched with. A change to the rc (`shell-setup --doit`, a new `module load`, a license variable) reaches new login shells only: restart Claude Code before rechecking (`new_project.py check`, `--probe-license`) or running `wsim`/`wsim_oeda`; until then a command can run through a login shell (`csh -c '...'` / `bash -lc '...'`).

## Pitfalls

- csh/tcsh login shells: `wsim_oeda` is a bash script; `setenv` values reach it, but plain `set` variables and the suite's `environment` do not. `shell-setup` writes `setenv`/path lines into `~/.cshrc` (csh/tcsh or an unknown shell), `export` + `source environment` into `~/.bashrc` (bash) or `~/.zshrc` (zsh does not read `~/.bashrc`); the login shell decides, and it asks for `--shell` when `$SHELL` is another one.
- Builds live in `sim/oeda_build/<tag>_<sig>/` (three levels below the repo root, matching the `.f` path depth), shared by every case with the same filelist, defines and wave/coverage flags (`-wave`/`-nowave`, `-covrpt` give separate builds); delete the directory to force a rebuild.
- Simulations run `-j 2` in parallel by default; raise `-j` on a machine with more cores and memory (each Verilator build already uses every core).
