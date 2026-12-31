# Verification Framework — Quick Start

A UVM-1.2 verification environment for one chip, **generated from a JSON config** and then extended by hand, with two simulation flows and a **multi-agent flow on Claude Code** that drives the work with you confirming every decision.

```mermaid
flowchart LR
  CFG["uvm_env_config_template.json<br/>modules + knobs"] --> GEN["gen_uvm_env.py --guvc"]
  GEN --> ENV["verify/ environment<br/>uvc · env · test · seq · tb_top · json"]
  ENV --> OEDA["oEDA: wsim_oeda<br/>Verilator · local · fast"]
  ENV --> VCS["VCS: wsim<br/>Linux host · LSF optional · sign-off"]
  OEDA -- "regressions: from passrate ≥ 80%<br/>single cases: when needed" --> VCS
```

This page is the map. The rules themselves live in `CLAUDE.md` (commands, generation, conventions) and the files `docs/framework/doc_map.md` lists; every section below points there.

**Framework repo vs. project.** The framework repository carries no chip: its config lists no modules and nothing generated is committed. A chip project is bootstrapped from it, gets its modules through `/new-verification`, and pulls later framework versions with `/new-project sync`.

---

## 1. Prerequisites (Linux)

| What | Needed for |
|---|---|
| Linux host with VCS and Verdi; LSF (`bsub`) optional | VCS flow, sign-off, coverage closure |
| **Verilator ≥ 5.054** (OSS CAD Suite) + **Accellera UVM-1.2** (`$UVM_HOME`) — recommended | oEDA flow (local bring-up and debug) |
| Python 3.6+ with `openpyxl` | generators, RAL model generation, `new_project.py` |
| bash | `wsim`, `wsim_oeda`, `file_manage.sh` |
| Claude Code, **started from `verify/`** | multi-agent flow (hooks, agents, skills live in `verify/.claude/`) |

- Older Verilator releases or a simulator-bundled UVM still run, with known incompatibilities: `/new-project` (P2) and `new_project.py check --stage project` report what this machine has, and `wsim_oeda` warns on every run. Setup and the reasons: `docs/framework/eda_setup.md`.
- **csh/tcsh users:** the flow scripts are bash and do not see variables set only in `~/.cshrc` — export `UVM_HOME` and source the OSS CAD Suite `environment` where bash sees them (`~/.bashrc` / `~/.profile`).

## 2. Layout

```
<repo>/
├── verify/                  ← this tree; start Claude Code here
│   ├── script/              ← SOURCE OF TRUTH: generators, flow scripts, new_project/
│   ├── uvc/<mod>/           ← one UVC per module (generated, then developed by hand)    ┐
│   ├── env/ test/ seq/      ← top env, base + leaf tests/sequences                      │ in a project,
│   ├── intf/                ← DUT ↔ interface signal connection per module              │ after the first
│   ├── tb_top/              ← tb tops, filelists, macros, configs                       │ --guvc
│   ├── json/                ← test-case definitions (json/case/<mod>.json)              ┘
│   ├── docs/                ← framework documents (framework/), memories, features, reports
│   └── .claude/             ← agents, skills, rules, hooks
├── sim/                     ← deployed wsim / wsim_oeda + scratch runs; progress/ = the progress page
├── deliver_bridge/          ← exchange with the design team
└── <design-root>/           ← RTL, IP, netlists, register table (chosen in /new-project)
```

## 3. Quick start A — a new chip project

```mermaid
flowchart TD
  A["① bootstrap.sh &lt;new-repo&gt;<br/><i>you, once</i>"] --> B["② /new-project<br/>identity · design root · toolchain · server · language"]
  B --> C["③ /new-verification &lt;requirement&gt;<br/>spec + RTL inputs → pipeline (section 6)"]
  C --> D["④ develop · debug · sign off"]
  D -. "framework update" .-> E["/new-project sync &lt;framework-repo&gt;"]
```

```bash
# ① copy the framework into a new repo (chip-specific state is left behind)
bash verify/script/new_project/bootstrap.sh <new-repo>
cd <new-repo> && git init && cd verify && claude          # start Claude Code here

# ② and ③ inside Claude Code
/new-project
/new-verification <what to verify>
```

- Every value is **proposed from what the tools detect, then confirmed by you** — nothing is written before you approve the summary. Answers are recorded in `script/new_project/answers.json` (commit it).
- P2 checks the toolchain against the recommended versions; P3 sets the server values in `script/sflow/flow_env.sh` (LSF, python, DPO, and `agent_vcs_max_jobs`, the agents' concurrent VCS runs, default 3).

**Later framework updates** — in the project, run `/new-project sync <framework-repo>`: each carried file is compared three ways (the framework version the project last took, the framework's latest commit, the project's file) with the project's own values applied first. Untouched files take the update, edits on both sides are merged, a real conflict leaves the framework version in `<file>.fw-new` for you to resolve, and every file the framework deleted is confirmed one by one. Generated files and chip state are never touched — after a sync that changed the generators or flow scripts, redeploy (`bash script/file_manage.sh`) and let json2env_agent rerun `--guvc`: it merges the template changes into your generated files and keeps your edits.

## 4. Quick start B — run a case

```bash
bash verify/script/file_manage.sh          # deploy flow scripts into sim/ (after any change in script/ or a sync)
cd <repo>/sim
```

| Goal | oEDA (local, Verilator) | VCS (Linux host) |
|---|---|---|
| one case | `./wsim_oeda -c <case>` | `./wsim -c <case>` |
| repeat a failure with its seed (default: a new random seed per run) | `./wsim_oeda -c <case> -seed <n>` | `./wsim -c <case> -seed <n>` |
| waveform | FST by default for `-c`, off for regressions (`-wave` / `-nowave`) | `-fsdb` |
| coverage | `-covrpt` (line/toggle; merged for a regression); holes: `cov_gaps.py -t <mod>` (section 7) | `-cm` (code coverage, SVA and covergroups); a regression with `-cm` is merged by urg into `cov_<design>/` (`urgReport/`); when the cases of a design were compiled with different macros, `-cm_merge modules|split|all` decides how |
| several cases | `-c <case>,<case>,...`; which cases a change needs: `run_scope.py -m <mod>` (section 7) | `-c <case>,<case>,...` |
| regression | `-m <mod>`, `-smoke`, `-stage1`, `-stage2`, `-full` (`-j N` parallel runs, default 2) | `-m <mod>`, `-smoke`, `-stage1`, `-stage2`, `-full` (`-j N`: local jobs at a time without LSF) |
| fewer compiles | always: cases with the same options share a build | `-share_comp` (default off): the cases of one run with the same macros use one compile; when: `sim-flow` skill, `vcs.md` |
| runtime plusarg | `./wsim_oeda -c <case> +NAME=value` | `./wsim -c <case> +NAME=value` (no `+` inside a value) |
| guard a license wait | — | `-timeout <seconds>` |

**Pass** = simulator exit 0 and no `UVM_ERROR` / `UVM_FATAL` in `sim.log`. Results: inside the invocation dir - VCS `sim/uvm_scratch_<case|mod|group>_<timestamp>_.../` (`result.txt` + rerun commands in `fail_wave.txt`), oEDA `sim/uvm_scratch_oeda_<case|mod|group>_<timestamp>/` (`case_list.txt` = the selected cases, written first; `result.txt` closed by the pass-rate line, `fail_rerun.txt` for regressions; `-tag <t>`/`-nopostfix` fix the name like wsim).

- A **block-level case** carries `+<MOD>_BLOCK_TEST` in its `VCS_MACRO_OPT` (any position); both flows then compile `tb_top/filelist/uvm_blk_<mod>.f` with the top `tb_top_<mod>.sv`. A **subsystem-level case** carries `+<SS>_SUBSYS_TEST` and selects `uvm_subsys_<ss>.f` with `tb_top_<ss>.sv` the same way (config `subsystems` entries; structure: `.claude/rules/uvm-architecture.md`).
- `wsim_oeda` **shares one Verilator build** between cases with the same filelist, defines and wave/coverage flags (`sim/oeda_build/`) and **rebuilds by itself when a source changes** — a module regression usually compiles once or twice.

```mermaid
flowchart LR
  D["develop on oEDA"] --> P{"passrate ≥ 80%?"}
  P -- no --> D
  P -- "yes (recommended point)" --> V["VCS regressions"] --> S["converge + sign off<br/>(VCS only)"]
  D -. "a case that needs VCS,<br/>at any passrate" .-> C["single case on VCS"] -.-> D
```

An oEDA pass is **necessary, never sufficient**: functional coverage, SVA and gate-level runs exist only on VCS. Full option list: `./wsim -h`, `./wsim_oeda -h`; how to choose, judge and debug runs: the `sim-flow` skill (`/sim-flow`).

## 5. Quick start C — daily work

| Task | How |
|---|---|
| Add a test case | ask Claude to add one (add-test-case skill: test + sequence + JSON entry), then fill `body()` — guide: `.claude/skills/env-dev/` (components, test case, definition of done) |
| Define a test | `json/case/<mod>.json` entry: regression flags, `UVM_TESTNAME`, `VCS_MACRO_OPT`, `VCS_PLUSARGS_OPT` — never edit generated list files |
| Wire a DUT (block level) | DUT instance in `tb_top/tb_top/tb_top_<mod>.sv`, its ports bound to `dut_<port>` nets; the nets and their assigns to/from the interface in `intf/<mod>_if_conn.sv` (`_gpls.sv` for gate/post-layout) — `.claude/rules/uvm-architecture.md` "Interface connection" |
| Code that VCS and Verilator read differently | Verilator form under `` `ifdef OPEN_EDA ``, the VCS form unchanged under `` `else `` — `.claude/rules/oeda-verilator.md` |
| See where every module stands | `python3 script/env_tools/progress.py --watch 60`, then open `sim/progress/index.html` (section 6, "Progress page") |
| Debug a failed case | progress page → `Failing cases` or the module's case table: first error in its context, log, seed, rerun command, `Open at the error` (waveform) |
| Compare the two flows | `/conv-report`; at a glance: `oEDA and VCS disagree` on the progress page |
| Add / remove a module | via `/new-verification` (spec2json_agent → json2env_agent) — never by hand |
| New design files arrived | rerun `/new-verification` → design-input step shows what changed |

## 6. The multi-agent flow

The main Claude session is the **leader**: it plans, dispatches the agents and asks you; it does not write verification code (it edits the framework only when you ask and approve). Each agent handles one stage. Only debug_agent runs simulations: dev_agent writes a batch of cases and hands it over, debug_agent brings it to PASS and reports the coverage holes back. Modules run in parallel, with one editing instance (dev_agent or debug_agent) per module; more debug_agent instances may analyze failing cases of the same module without editing.

```mermaid
flowchart LR
  R(["requirement"]) --> I["intake<br/>inputs + plan"]
  I --> S1["1 spec2json_agent<br/>levels + config"]
  S1 --> S2["2 json2env_agent<br/>--guvc · deploy"]
  S2 --> S2b["2b design inputs<br/>scan → file lists"]
  S2b --> S3["3 dev_agent<br/>features · UVC · tests"]
  S3 -->|case batch| S4["4 debug_agent<br/>all simulations: oEDA → VCS"]
  S4 -->|coverage holes| S3
  S4 --> S5["5 review_agent"]
  S5 --> S6["6 deliver_agent<br/>→ design team"]
```

**You decide at these points** (the leader asks; nothing proceeds without your answer):

| ✋ Checkpoint | What you confirm |
|---|---|
| intake | which stages run; spec location (doc mode) or none (pre-research on RTL) |
| after spec2json_agent | module partition (each proposal shown as a level diagram of its config - text side by side, SVG in the browser), config, register-table location |
| design inputs | RTL / include / IP / macro lists proposed from a scan of the design root |
| feature list | the module's feature points before development starts |
| reference model | the plan before any model code is written |
| review | each review by review_agent, normally once per module after its oEDA regression passed; the result is a report in `docs/review/` |
| VCS runs | module regressions (each one, with what changed and why single cases are not enough), `-stage2` / `-full`, coverage and gate-level runs (each time) |
| RTL access | in doc mode, an agent may read RTL only for spec ambiguity / suspected issue / gray-box checks — per task, with your approval |
| commit | every commit (agents never commit) |

**VCS runs by agents** (canon: `sim-flow` skill, `vcs.md`): debug_agent runs single cases on its own, at any passrate, when a case needs VCS (it passes on oEDA, fails only on VCS, or oEDA cannot run or judge it); regressions and everything bigger wait for your approval - 80% oEDA passrate is the recommended point to start them, not a condition. At most `WSIM_AGENT_VCS_MAX_JOBS` (default 3) agent-started `wsim` runs at a time and one regression group at a time, in the background with `-timeout`. Sign-off stays yours. Without `vcs` on the host, the agent hands you the command list instead.

Hooks enforce the hard rails: agents write only under `verify/`, `deliver_bridge/`, `sim/`; edits of framework files, the environment config and the structure baseline by agents need your approval, the generated environment they develop freely; agents cannot commit; doc-mode RTL reads need a grant; only debug_agent starts simulations, and its VCS regressions, coverage, gate-level and DPO runs need a grant that the leader records after you approved. A further hook, `activity_log.py`, only records what each sub-agent does (paths and flow commands, no contents or prompts) for the progress page. Process details: `.claude/skills/lead-flow/SKILL.md` (how the leader works) and `docs/framework/approvals.md` (who approves what, RTL access).

### Progress page

```bash
# from verify/, in a terminal of your own - it works with and without agents
python3 script/env_tools/progress.py --watch 60     # refresh every 60 s; without --watch: one snapshot
python3 script/env_tools/progress.py --check [<mod>]  # format and rule check of the feature / PROGRESS / debug files
python3 script/env_tools/progress.py --demo -o <dir>  # the page with sample data
```

Open `sim/progress/index.html` in a browser that reaches `sim/` (the links to logs and reports need it). The page reloads itself when something changed and keeps your place. A section with more than 10 entries scrolls inside itself: `Rows` 10 / 20 / 50 / All in its title, `Rows per section` at the top for all of them; at most 70 % of the window high unless `All`.

| Where | What it shows |
|---|---|
| Overview: state | pass rate per flow over all RTL cases that a regression selects, gate / post-layout cases counted apart, the eight stages per module, alerts, decisions waiting for you |
| Overview: failures | `Failing cases` of all modules grouped by first error, with one command that reruns the group; `Regression comparison` (new failures, fixed, still failing); `oEDA and VCS disagree` |
| Overview: now | `Running now`: state of every selected case, progress and estimated remaining time; `Agents at work`: task, running call and latest checkpoint of each sub-agent |
| Structure | env structure from the code, now and baseline, with the differences linked to their source lines |
| Module page: plan | feature points against the latest results of their cases, sequences, tests, UVC files - sources open with the changes marked |
| Module page: cases | filter, last ten results per flow with the failing seeds, log, rerun, waveform at the first error (GTKWave / Verdi) |
| Module page: closure | bugs with the results of their cases, coverage holes and trend, covergroups below their goal with the uncovered bins (VCS), open gaps |

- File and run facts are measured; feature status, gaps and bugs are what the agents or you wrote. A result marked `older than the code` needs a rerun before you rely on it.
- It reads the invocation dirs still under `sim/`: deleted runs are gone from the history. It writes only under `sim/progress/`.
- That directory holds log excerpts and copies of the verification sources, never RTL - mind this before you pass it on.

How each number is counted and what every list and mark means: `progress.py -h`.

## 7. Commands and skills

| Command | Purpose |
|---|---|
| `/new-project` | set the project-level values after a bootstrap |
| `/new-project sync <framework-repo>` | pull a newer framework version into this project |
| `/new-verification <req>` | start a verification effort (intake → pipeline) |
| `/env-dev` | how to fill the generated environment: UVC components, reference model, test cases, definition of done (dev_agent has it loaded) |
| add-test-case *(ask Claude)* | scaffold test + sequence + JSON entry |
| `/env-gen` | how the environment is generated: config keys, add / remove a module, prune, structure check (json2env_agent has it loaded; you start the work with `/new-verification`) |
| `/sim-flow` | how to run, judge and debug simulations: scope, seeds, result files, VCS approval tiers, coverage merge, triage (agents load it by themselves) |
| `/conv-report` | oEDA vs VCS convergence report |
| `python3 script/env_tools/progress.py [--watch 60] [--text] [--check [<mod>]]` | progress of every module: page `sim/progress/index.html` + text summary; format check of the feature / PROGRESS / debug files (section 6) |
| `python3 script/env_tools/cov_gaps.py -t <mod>` | holes of the newest `-covrpt` run: zero-hit DUT points, stuck bits |
| `python3 script/env_tools/run_scope.py -m <mod> [--vcs]` | after an edit: the cases whose classes, modules or options changed since their last result, why, and the command to run; `--uses <class|module|file>`: the cases that use it |
| `python3 script/env_tools/cov_merge_check.py -d <wsim -cm run>` | compares the `urg` merge modes on the databases of a finished run and names the compile macros that change the merged design (`sim-flow` skill, `vcs.md`) |
| `/doctor prompt-audit [docs/]` | check instruction files / docs for stale or conflicting text |
| `python3 script/new_project/new_project.py status` | which project values are set, deferred, pending |
| `python3 script/new_project/new_project.py check --stage project` | readiness: project values, toolchain versions, leftovers of the source project |
| `python3 script/new_project/new_project.py audit --tests` | framework repo only: run before committing a framework change; `--tests` also runs every `test_*.py` under `.claude/` and `script/` |
| `python3 .claude/hooks/rtl_access.py mode` | current RTL-access mode and design root |
| `python3 .claude/hooks/vcs_access.py list` | VCS runs you approved that agents may start now |
| `python3 .claude/hooks/review_access.py list` | reviews you approved that review_agent may do now |
| `python3 script/env_tools/config_view.py [-c <cfg>] [--svg <file>] [--mermaid] [--files]` | level diagram of a config (system / subsystem / block; text, SVG box diagram for reviews, Mermaid), generated files, register-table need + generator rule check |
| `python3 script/env_tools/envdiag.py -c <cfg> -o <dir> [--overlay <ov.json>] [--text]` | UVM env structure per level, extracted from the code `--guvc` generates for the config (scratch tree; `--tree <verify>` reads an existing one): overview, UVC internals, register path, DUT boundary; Graphviz dot by default (`ENVDIAG_DOT`), built-in SVG fallback; `config_view.py --env/--env-svg` use it |
| `python3 script/env_tools/envdiag.py -c <cfg> --compare docs/structure/baseline [--scope <mod>]` | the real structure against the confirmed baseline (exit 2 = drift); the baseline itself: `.claude/skills/lead-flow/structure-baseline.md` |
| `python3 script/env_tools/gen_uvc.py -n <name> -o <dir> [-t <bus_type>]` | single UVC; for an existing one it lists the files that differ and stops, `--yes` rewrites them (hand edits are lost) |

## 8. Rules of thumb

```mermaid
flowchart LR
  subgraph FW["framework: you confirm every change"]
    A["script/ · .claude/ · CLAUDE.md · docs/framework/<br/>environment config · structure baseline"]
  end
  subgraph ENV["generated environment: developed freely"]
    M["module files<br/>uvc/&lt;mod&gt; · tests · tb_top_&lt;mod&gt; · intf/&lt;mod&gt;_if_conn<br/>one agent per module"]
    U["shared files<br/>top_env · base_test · uvm.f · source lists · system top<br/>one agent at a time"]
  end
  FW -- "gen_uvm_env.py --guvc: generates, later merges" --> ENV
```

1. **Edit `script/`, then deploy** — `sim/wsim*`, `tb_top/scripts/` and `utils/` are copies.
2. **Develop the generated files for your project** — a rerun of the generator merges its changes and keeps your edits. Change a template in `script/env_tools/` only when every project would need it.
3. **Commit before regenerating**; after it, check `git diff` + one smoke run (`./wsim_oeda -c <mod>_smoke_block_test`).
4. **Project-wide settings live only in `script/sflow/flow_env.sh`**; machine-specific ones (`UVM_HOME`, tool paths) stay environment variables.
5. **Every SV source compiles on both flows** — no `program` blocks outside an `` `ifndef OPEN_EDA `` guard, SVA only in `*_if_pc.sv` under `` `ifndef OPEN_EDA ``, a VCS/Verilator difference isolated with `` `ifdef OPEN_EDA `` / `` `else `` (VCS form untouched), comments never start with `verilator` (rules load automatically when you open `.sv` files).
6. **DUT ports bind to `dut_*` nets; the connection lives in `intf/`** — never wire the DUT straight to interface signals in the tb top.
7. **Flow scripts are LF with `#!` on line 1** (pinned by `.gitattributes`) — a CRLF copy or a misplaced shebang breaks them on Linux and under csh.
8. **Spec defines expected behaviour** — RTL never becomes the reference model.

## 9. Maintaining the framework (framework repo)

- Change generators, flow scripts, `new_project`, hooks or instruction files in the framework repo, then run `python3 script/new_project/new_project.py audit --tests` (every file classified in `manifest.txt`, no module names in carried text, agent names in full and with a charter, doc map and value registry complete, all self-tests pass) before committing.
- A new project-level value is registered in `script/new_project/vars.json` in the same change (`.claude/rules/maintenance.md` R7) — otherwise `/new-project` never asks for it.
- Smoke-test on the **local test fixture** — a chip environment kept on disk but never committed (`.git/info/exclude`); how to regenerate or restore it: `docs/memory/arch_memory.md` §0.
- Projects take the change with `/new-project sync`; a template change is then merged into their generated files by `--guvc`, hand edits stay.

## 10. Where to look next

| Question | Look at |
|---|---|
| Which document holds what | `docs/framework/doc_map.md` |
| Who approves what, how an agent gets RTL access | `docs/framework/approvals.md` |
| Basic commands, generation, conventions | `CLAUDE.md` |
| Generating the environment, config keys | `.claude/skills/env-gen/` |
| Writing UVC components and test cases | `.claude/skills/env-dev/` |
| Running, judging and debugging simulations | `.claude/skills/sim-flow/` |
| Progress of every module, right now | `sim/progress/index.html` (`progress.py --watch 60`) |
| Feature list, PROGRESS and bug-log format | `docs/features/README.md`, `docs/memory/debug/_template.md` |
| Current modules, open gaps, machine and tools | `docs/memory/arch_memory.md` (§0, §2, §3) |
| Framework maintenance rules | `.claude/rules/maintenance.md` (R1–R9) |
| Machine setup (oEDA toolchain, VCS/Verdi licenses and site environment) | `docs/framework/eda_setup.md` |
| A module's DUT facts and quirks | `docs/modules/<mod>.md` |
| Framework change history | `docs/memory/fw_env_memory.md` |
| Campaign reports | `docs/reports/` |

## 11. Troubleshooting

| Symptom | Fix |
|---|---|
| `register table not found` | set it in `/new-verification` (register-table step); RAL cases need it |
| `WARNING: Verilator x.y is older than the recommended 5.054` | install a recent OSS CAD Suite; until then isolate each incompatible form with `OPEN_EDA` (`docs/framework/eda_setup.md`) |
| `WARNING: <dir> is not UVM-1.2` / UVM parse errors on Verilator | point `UVM_HOME` at an Accellera UVM-1.2 tree, not a simulator-bundled one |
| Verilator syntax error at `uvm_config_db #(<pkg>::<type>)::get/set`, or a function without a return type | an older module generated before the fix: isolate it like the current templates do (class-scope `typedef` / `function void` under `` `ifdef OPEN_EDA ``) |
| oEDA keeps running old code after an edit | redeploy (`file_manage.sh`) — the current `wsim_oeda` rebuilds on source changes; to force a rebuild delete `sim/oeda_build/` |
| `./wsim` fails under csh, or `bash\r: bad interpreter` | redeploy the current scripts (shebang on line 1, LF); a CRLF copy: re-checkout or `sed -i 's/\r$//' <file>` |
| `simv: Command not found` | old Makefile that relied on `.` in `PATH` — sync, redeploy |
| `block-level filelist not found for <MOD>_BLOCK_TEST'` | old Makefile that kept the quote — sync, redeploy; check `tb_top/filelist/uvm_blk_<mod>.f` exists |
| `ERROR: compile outputs missing in comp_<case>` (`sim_setup_error`) | the compile left no `simv` / `simv.daidir`: read `comp_<case>/compile.log` and the printed directory listing |
| `[path_guard] BLOCKED … design database` | doc mode: the agent must file an RTL ACCESS REQUEST; the leader asks you |
| `[path_guard] BLOCKED: this wsim run needs the user's approval` | the agent proposes the run in its report; after your approval the leader records the grant |
| `[path_guard] BLOCKED … permission mode 'auto'` | switch to default mode (Shift+Tab) to approve the edit of a framework file, then re-dispatch |
| oEDA compile fails after a regeneration | check `git diff` on the merged files; template escapes (`\\n`) in `gen_uvm_env.py` |
| Edited a hook | run `python3 script/new_project/new_project.py audit --tests` before committing |
| Progress page: `This data is … old: progress.py is not running` | start `python3 script/env_tools/progress.py --watch 60` from `verify/`; after a sync restart a running one |
| Progress page: `total taken from the case JSON` under `Running now` | the deployed `wsim_oeda` is older than `case_list.txt`: `bash script/file_manage.sh` |
| Progress page: no running call under `Agents at work`, or agents only estimated (`~`) | `.claude/settings.json` needs the `activity_log.py` entries PreToolUse, PostToolUse, PostToolUseFailure, SubagentStart and SubagentStop; restart Claude Code after adding them |
| `gen_uvm_env.py` reports CONFLICT and stops the next time | a hand edit and a generator change overlap: take what is needed from `<file>.gen-new` into the file, delete the `.gen-new`, rerun |
| `<file>.fw-new` after a sync | a framework change collided with a local edit: compare (`git diff --no-index <file> <file>.fw-new`), merge by hand, delete the `.fw-new` |
| Project bootstrapped before sync existed | ask Claude to follow `<framework-repo>/verify/.claude/skills/new-project/sync.md` (the project's own copy has none until the first sync) |
| `bootstrap: the framework audit failed` | in the source repo run `python3 script/new_project/new_project.py audit` and fix each FAIL (classify the file in `manifest.txt`, reword a module name, add a doc-map row, register the value in `vars.json`) |
