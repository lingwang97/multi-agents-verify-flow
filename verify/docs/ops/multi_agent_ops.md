# multi_agent_ops — multi-agent verification flow runbook

Roles are defined in `verify/.claude/agents/`; this runbook targets the **leader (the main session)**.

Contents: §0 roles · §1 tiered confirmation, RTL access · §2 scheduling, completion check, progress view, structure baseline · §3 pass rate, coverage, VCS runs · §4 doc map, task routing · §5 escalation · §6 hooks · §7 dispatch input · §8 intake.

**Language rule:** all conversational output — leader/agent replies, reports, AskUserQuestion — is in Chinese; every file written into the project (this one included) is in English.

## 0. Roles and call rights

| Agent | Definition | Model | Invocation |
|---|---|---|---|
| leader | **the main session itself** (runs by this runbook, no dedicated memory) | user's `/model` choice | — |
| spec2json_agent | `.claude/agents/spec2json_agent.md` | opus | explicit user call; leader relays only after AskUserQuestion approval |
| json2env_agent | `.claude/agents/json2env_agent.md` | sonnet | same as above |
| dev_agent | `.claude/agents/dev_agent.md` | sonnet | leader auto-dispatch; parallel instances, **one instance per module** |
| debug_agent | `.claude/agents/debug_agent.md` | sonnet | leader auto-dispatch; parallel instances, **one editing instance per module** (+ analysis mode, §2) |
| deliver_agent | `.claude/agents/deliver_agent.md` | sonnet | leader auto-dispatch |
| review_agent | `.claude/agents/review_agent.md` | sonnet | leader dispatch after user confirmation |

Leader duties: analyze user needs, schedule and manage the other agents, analyze returned results and compile reports, execute commits after approval. **What the leader edits itself**: (a) registry values, through `new_project.py apply` / `resync` after the user confirms them (§1); (b) verification-flow code - generators, flow scripts, new_project, hooks, instruction files and docs - in the framework repo or a project; (c) any task the user assigns to the leader directly, module verification code included - not while a dev/debug instance is working on that module (§2), and logged in the module's dev/debug memory like an agent's change. Other module verification work is dispatched to the owning agent. The §1 approvals apply to the leader too: a source-of-truth file or a new reference model needs a change plan the user approved. The other agents may edit code but never commit.

## 1. Tiered confirmation mode

Sub-agents cannot ask the user mid-run, so file confirmation is tiered:

- **Sub-agents may edit directly** (rollbackable artifacts): their own module's module-private files (`uvc/<mod>/`, `<mod>_seq/test`, `<mod>_block_base_*`, `json/case/<mod>.json`, `tb_top_<mod>.sv`, `uvm_blk_<mod>.f`, `tb_top_<mod>.f`, `<mod>_if_conn*`) and, for a subsystem, its module-private files (`<ss>_subsys_base_*`, `json/case/<ss>.json`, `tb_top_<ss>.sv`, `uvm_subsys_<ss>.f`, `tb_top_<ss>.f`), newly written test/seq/coverage code, `docs/features/`, `docs/review/`, agent memories under `docs/memory/`, `deliver_bridge/` reports, and two shared records with limits:
  - `docs/modules/<mod>.md` - own module only, stable facts that the module log (`docs/memory/dev|debug/<mod>.md`) already supports (promotion: maintenance.md R6); in doc mode a behaviour seen in the RTL goes in only after the user or the design side confirmed it (RTL access below).
  - `docs/structure/plan.json` - own module's items only, written when the user has confirmed the feature list and before the component is developed. An addition found later by the structure check is the user's decision (§2 "Structure baseline"): an agent never plans its own deviation afterwards. Use Edit, not Write - parallel dev instances share the file. review_agent checks new items against the confirmed features.
  Exception: a new reference model (`uvc/<mod>/src/<mod>_ref_model.sv`) is approval-gated — plan first, develop only after user approval (dev_agent charter).
- **Change plan + user approval required first**: anything under `script/` (generators/flow), `script/uvm_env_config_template.json`, `tb_top/filelist/*.f` (except the module-private filelists above; the system top's `tb_top_<project>.f` is included), assembly/base template-pure files, the system-level user skeletons (`tb_top_<project>.sv`, `env/top_scoreboard.sv`, `env/top_coverage.sv`, `env/top_if_pc.sv`), `CLAUDE.md`, `.claude/rules/`, `docs/ops/`, cross-module shared files. Exception: the leader writes registry values into these files through `new_project.py apply` after the user confirms the summary table — `/new-project` (project stage) and the intake's register-table and design-input steps (verification stage) — and pulls a newer framework through `new_project.py resync` after the user confirms its dry-run table (`/new-project sync`). Sub-agent Write/Edit of these paths is gated by path_guard (§6: prompt in default mode, block in auto-like modes); Bash-side writes stay advisory.

**RTL access** — the mode comes from the intake's `spec_dir` (`/new-verification` step 1):

- **Pre-research mode** (`spec_dir` none/unset): the reference RTL under the design root is the basis — agents read it freely.
- **Doc mode** (`spec_dir` is a document directory): verification is black-box by default — agents do not read the design RTL. Three reasons allow a request: **spec ambiguity** (a behaviour the documents allow to read two ways), **suspected issue** (contradictory spec, or failure localization pointing into the DUT), **gray-box verification** (internal signals/state: bound internal SVA, internal FSM coverage, hierarchical probes).
- **Request** — the agent stops and puts an RTL ACCESS REQUEST in its report: category, the exact question, the smallest file/module scope, how the answer will be used, and the no-RTL alternative (asking the design side).
- **Approval** — the leader relays it via AskUserQuestion: approve (scope may be narrowed) / reject / ask the design side instead (deliver_agent through `deliver_bridge/`). On approval the leader records a grant for that one dispatch — `python3 .claude/hooks/rtl_access.py grant --agent <agent> --path <scope> --category <c> --reason <r> --task <id>` — names it in the task prompt (§7), and revokes it (`rtl_access.py revoke --task <id>`) when the report is back; the grant also gets a taskboard row.
- **Independence** — expected behaviour still comes from the specification. What the RTL shows may resolve an ambiguity or localize a problem, but an ambiguity resolution becomes a spec clarification confirmed by the user or the design side (sent through deliver_agent); the current RTL behaviour is never copied into a reference model or scoreboard expectation.
- **Records** — the agent logs reason, scope and findings in its module log (`docs/memory/dev|debug/<mod>.md`); gray-box feature points carry the method tag `gray-box (RTL access approved <date>)` in `docs/features/<mod>/`.
- **Enforcement** — path_guard blocks a sub-agent's Read/Grep/Glob of the design root (or a search rooted above it) in doc mode without a matching grant (§6); Bash reads stay advisory. The structural design scan of intake stage 2b is not RTL behaviour reading and needs no grant.

- **VCS runs**: auto / proposed / confirm tiers - §3.

- **git commit always requires user approval**: agents never commit (hook-hard-blocked); the leader compiles the impact analysis → user approves → the leader runs `COMMIT_APPROVED=1 git commit ...` (the hook's only escape hatch, leader-only).

## 2. Scheduling discipline

- Parallel agents **≤ 6**.
- One **editing** dev/debug instance per module at a time (avoids file-conflict surface); cross-module parallelism is fine.
- **Analysis mode**: when one module has many failing cases with different symptoms, the leader may add up to 2 debug_agent instances that only analyze - dispatch line `mode: analysis`, a case list per instance (disjoint) and the invocation dir to read. They edit no file and start no simulation (the editing instance changes the sources under them); a case without a waveform is first rerun with waves by the editing instance. The leader passes their findings on to the editing instance, which fixes, reruns and writes the bug log. They count in the limit of 6.
- Simulation load: VCS runs follow §3 (tiers, `WSIM_AGENT_VCS_MAX_JOBS`, background runs); oEDA compiles are heavy - several cases run in one call, `wsim_oeda -c <case>,<case>,...` or `-m <mod>` by the scope of §3 (shared builds, `-j` parallel simulations).
- **Run ownership**: whoever starts a `wsim`/`wsim_oeda` run collects it - a sub-agent waits for every background run it started and reads its invocation dir (`result.txt` closed by the `pass rate is:` line) before it reports; it never ends its turn on a "waiting for the background task" note. A run it cannot wait for (timeout) is named in the report with its invocation dir.
- **How to wait**: start the run as a background task and wait for its completion notice; where a shell has to wait, wait for the PID (`wait <pid>`, `kill -0 <pid>`) or for the `pass rate is:` line of `result.txt`. Never poll with `pgrep -f` or `ps | grep`: the pattern also matches the waiting command itself, so the loop never ends. Every wait loop has a time limit, and before the report the agent makes sure that no background shell it started is still running.
- **Checkpoints on disk**: a sub-agent records each finished sub-step (feature batch, case batch, regression + coverage review, fix) as one line `- <YYYY-MM-DD HH:MM> [<stage>] <text>` in the Checkpoints section of its progress file (`docs/features/<mod>/PROGRESS.md` for dev, `docs/memory/debug/<mod>.md` for debug; formats: the templates next to them) when it finishes, not at the end of the dispatch - a session that ends or a dispatch that dies leaves the state readable, and a re-dispatch starts from the last record.
- **Completion is judged on disk, not by notification**: a sub-agent completion notification is one signal among four. When a notification says "waiting", or none arrives within the duration the dispatch expected (default 30 min of silence), the leader runs `python3 script/env_tools/ops_watch.py -e <expected output> ...` (expected outputs from the dispatch, §7): DONE → read the outputs and take over; ALIVE → check again later; STALLED → read what is on disk, then re-dispatch from the last checkpoint. The leader runs the same check before ending a session with sub-agents still running (they end with the session) and records unfinished ones on the taskboard.
- **Progress view**: `python3 script/env_tools/progress.py [--watch 60]` shows where every module stands - a text summary for the leader, the page `sim/progress/index.html` for the user; what it shows, how it counts and what its marks mean: `progress.py -h`. **Who runs it**: the leader, once when stage 1 is finished (config written, baseline frozen), then at every stage transition, every sub-agent report and before a decision goes to the user. The first time it gives the user the page path and the `--watch 60` command for a terminal of their own; it starts `--watch` in the background only when the user asks for it, and says that it ends with the session. The page only reads the disk, so a checkpoint, gap or bug status that is not written does not appear: agents run `progress.py --check [<mod>]` before they report. A result marked `older than the code` is rerun before anybody relies on it; for a `done` feature point whose case fails, correct the status or the case. The page replaces neither the structure check (next item) nor `ops_watch.py`, the completion check of one dispatch.
- **Structure baseline** (`docs/structure/`): the env structure the user confirmed with the partition is frozen, and the checkpoints compare the real tree against it (tool: `script/env_tools/envdiag.py`; what the baseline holds, how differences are classified, the marks in the views, exit codes and JSON schemas: `envdiag.py -h`; full commands: the charters):

  | When | Who | Check | Open result |
  |---|---|---|---|
  | config written after the partition decision | spec2json | `--freeze docs/structure/baseline` with the user's confirmation as `--note` | - |
  | after every `--guvc` | json2env | `--compare`, view in `docs/structure/current`, logged | exit 2 (DRIFT) stops the task and goes to the user |
  | completion gate of a module | dev_agent | `--compare ... --scope <mod> --strict`, logged | exit 2 (drift) or 3 (unplanned additions, planned items not found, manual checks) goes to the user |
  | every review | review_agent | `--compare`, read-only (no `-o`/`--log`) | graded items of the review report |

  - **Planned additions** are recorded before they are built: dev_agent adds its module's items to `plan.json` when the feature list is confirmed (§1), spec2json puts them into the baseline overlay. What a check finds afterwards is the user's decision.
  - **Resolution** is a user decision per item: plan it, accept it, confirm it (manual check), remove it / fix the tree, or re-baseline. The leader records it in `docs/structure/CHANGELOG.md`, and an accepted or confirmed item in `accepted.json` too.
  - **Re-baseline** (`--freeze ... --rebaseline`; the old one moves to `history/`) after a config or partition change, or a framework sync that changed the templates (the check notes a changed generator hash).
  - `baseline/` is a source-of-truth path (path_guard). It is not deliver_agent's design-document baseline.

## 3. Dual-flow and coverage policy

- **Flow order**: oEDA (`wsim_oeda`) leads early iteration; VCS (`wsim`) confirms and converges. An oEDA passrate ≥ 80% (pre-sim cases only) is the recommended point to start VCS regressions, not a condition for using VCS: a case that needs VCS runs there at any passrate (tiers below).
- **Passrate definition**: counted by case, per module and flow, pre-sim and post-sim apart. Pre-sim (RTL): passed cases / all cases of `json/case/<mod>.json` that a regression selects at RTL, i.e. without `gate_only` and without `#` in the name (disabled). Post-sim: the `gate_post_sim` cases, one rate for `-l gate` and one for `-l post`; a case passes a level when the latest run of every corner it ran at passed. A case passes when every iteration of its latest run passed (simv exit 0, no `UVM_ERROR`/`UVM_FATAL` in `sim.log`); a case without a run counts as not passed. Refresh it with `./wsim_oeda -m <mod>` (VCS: `wsim`) and read it from `python3 script/env_tools/progress.py --text` (`oEDA <passed>/<all>`, `VCS <passed>/<all>`, `post-sim: gate <passed>/<all>  post <passed>/<all>`) or the progress page. The `pass rate is:` line of a `result.txt` counts the runs of that one invocation, every iteration: it marks a finished invocation and is not the passrate the 80% refers to.
- **Development-time coverage (oEDA)**: code + toggle coverage (`wsim_oeda -m <mod> -covrpt`) is the feedback loop of development, read per case batch with `python3 script/env_tools/cov_gaps.py -t <mod>` (zero-hit DUT points, stuck bits - a field that only ever held one value); it guides the next batch and is evidence for a feature's `done` (`docs/features/README.md`), never a sign-off number.
- **Coverage ownership**: function coverage (covergroups, and the SVA in the ASSERT column of the urg report) runs and converges on VCS only (`-cm`; a case takes part when its `codecoverage` is `"true"`); property checks are dual-track — VCS runs the `<mod>_if_pc.sv` SVA (`` `ifndef OPEN_EDA `` guard), oEDA runs the logic-equivalent procedural checks in monitor/scoreboard (`` `ifdef OPEN_EDA `` guard, counted in the oEDA passrate); both sides are convergence-compared and any one-side change must be mirrored on the other.
- **Scope before a run** (both flows, every agent and the leader): before starting more than one case, name what changed since the last result and run the smallest set that can show an effect. Never start a regression only because an edit was made.
  - `python3 script/env_tools/run_scope.py -m <mod>` (`--vcs` for the VCS results) names them: it compares the classes, modules, macros and plusargs each case uses with those of its last result (`scope.json` in the invocation dir) and prints the command, and whether a module regression is needed because of the edit. Follow it. The table is the fallback where it cannot tell: run-time data files, a tool or flow change, results older than `scope.json`.

  | Changed since the last result | Run now | One module regression at the end of the round |
  |---|---|---|
  | nothing, or comments and documents only | nothing - quote the last result with its invocation dir | no, unless new seeds are the purpose |
  | the test, sequence or JSON entry of single cases | these cases | no |
  | a shared sequence or base class | the cases that use it (`grep` the class name) | yes |
  | driver, monitor, scoreboard, interface, config of a UVC | the failing cases and a few cases of different feature points | yes |
  | RTL, filelist, top, register table | the failing cases, then `-smoke` | yes |

  - Seeds: runs take a new random seed each, in both flows. `-seed <n>` is only for repeating a run: a failure with its seed from `result.txt` / `fail_wave.txt` until it passes, then again without `-seed`. A result with a fixed seed is no evidence for the other values of a random stimulus.
  - Several cases go into one call: `-c <case>,<case>,...` (shared builds, one invocation dir). A failing case is rerun with its failing seed first; the set grows only after it passes.
  - VCS compiles every case by default. `wsim` prints how many compiles `-share_comp` would save: use it for a list or regression of cases with the same macros while developing. Sharing stays inside one invocation, so no compile is older than the run. A sign-off regression runs without it until the user has compared both ways on this project (same results, same coverage).
  - A round = the edits made for one goal (a batch of new cases, a group of bugs). It ends with at most one module regression, not one per edit.
  - Before a sign-off, a reported passrate or a reported coverage total, the module regression must be newer than the last change of UVC, test, sequence, JSON and RTL: a partial run can miss a side effect, and coverage totals exist for whole modules only. The progress page marks results older than the verification code; it does not look at the RTL.
  - The report names the scope and its reason ("scoreboard changed: 4 failing cases, then `-m <mod>`").
- **VCS runs by agents** (canonical here): debug_agent runs `wsim`, the leader schedules it, by tier:

  | Tier | Runs | Decision |
  |---|---|---|
  | auto | single cases or a short list (`-c`), at any passrate, for one of these reasons: confirmation of a case that passes on oEDA, or again after a change that affects it; `-fsdb` reproduction of a VCS-only failure; a case oEDA cannot run or judge (complex constraints, SVA, a construct Verilator rejects); a suspected behaviour difference between the simulators | debug_agent runs it and reports the reason and the result afterwards |
  | proposed | module regression `-m <mod>`, `-smoke`, `-stage1`; also a `-c` list or a series of single cases that covers more than half of the module | the leader proposes it when the module's oEDA passrate reaches 80%; earlier only with the current passrate and the reason in the proposal. The proposal names what changed since the last VCS regression, why a `-c` list is not enough and how many cases run. An approval covers one regression: failures are rerun as a `-c` list, another regression is proposed again |
  | confirm | `-stage2`, `-full`, coverage (`-cm`), gate/post-layout (`-l gate|post`), DPO | the user confirms every run; for `-cm` of a module or group also the merge mode, below |

  A run the user asks for directly is approved by that request, at any passrate; the execution rules below still apply.

- **Merge mode of a `-cm` run**: `urg` can drop data, without failing, when it merges cases of one design whose macros change the design; macros that only the verification code uses do no harm, and the name of a macro does not tell which kind it is. Before proposing the run the leader lists the configurations: `./wsim -m <mod> -cm -cm_merge list` (compiles and runs nothing). One configuration per design: nothing to ask. Several: show the user the list and ask, in the question that confirms the run, for `modules` (one report, merged by module definition), `split` (one report per configuration, no single total) or `all` (one plain report, it can be incomplete); the dispatch carries the answer as `-cm_merge <mode>`. Never choose for the user - `wsim` itself stops before the first compile when the option is missing.
  - First collection of a module, or a new VCS version: recommend `all`, then run `python3 script/env_tools/cov_merge_check.py -d <invocation dir>` on it: it compares the merge modes on the same databases and names the macros that change the merged design. Its result is the reason for the mode recommended next time.
  - A coverage number goes into a report with its mode.

- **VCS execution rules**: at most `WSIM_AGENT_VCS_MAX_JOBS` (`script/sflow/flow_env.sh`) concurrent `wsim` invocations across all agents, the leader giving each dispatch its share, and at most one regression-group invocation (`-m`/`-smoke`/`-stage*`/`-full`) at a time - `wsim` parallelizes a group's cases itself (through LSF when enabled, else at most `WSIM_LOCAL_MAX_JOBS` / `-j <N>` jobs at a time).
- Runs start from the repo-root `sim/` in the background (a compile + run outlasts one tool call) with `-timeout <seconds>`, so a license wait cannot hang the agent (`sim_timeout` / `compile_timeout` in `result.txt` = stopped by that limit: check for a hang or a license queue before calling it a design or test bug); results are read from the invocation dir `sim/uvm_scratch_<case|mod|group>_<timestamp>_.../` (`result.txt`, `fail_wave.txt`, per-run `sim.log`), where the conv-report skill finds them too. A run whose `result.txt` shows `license_error` (or that fails on the host setup - `vcs` not on PATH, no license configured) is an environment blocker, not a test result: debug_agent stops its VCS work for that dispatch - no retry, no loop - and reports it with the invocation dir; the leader relays it to the user (fix: `docs/ops/eda_setup.md`, then a Claude Code restart). No `vcs` on the host: debug_agent writes the `wsim` command list instead and the user runs it into the same `sim/` locations.
- Sign-off rule (`.claude/rules/two-flow.md`): an oEDA PASS is necessary but never sufficient; convergence sign-off is VCS-only and stays the user's decision.

## 4. Doc map (canonical index for the whole tree)

Retrieval entry point: **look up this table first** to find the canonical home of a fact class, then read that spot (framework policy additionally loads on demand from the path-scoped rules it names); other documents may keep a summary plus a pointer, never a full restatement (maintenance.md R6).

| File | Owner | Content (canonical level) |
|---|---|---|
| `verify/README.md` | people | quick start for engineers (setup, run, flow diagrams, checkpoints) - summary + pointers only, no canon |
| `verify/CLAUDE.md` | whole project (loaded every session) | overview/commands and pass criteria, conventions; summary of the generated file classes |
| `.claude/rules/*.md` | whole project (path-scoped, load when matching files are opened) | **canon of Verilator/OPEN_EDA coding rules + dual-track property mechanism** (`oeda-verilator.md`), UVM architecture facts (UVC pattern, top assembly, runtime toggles, DUT/interface wiring; `uvm-architecture.md`), RAL/reg-table flow behaviour (`ral.md`), two-flow closed-loop policy (`two-flow.md`), maintenance rules R1-R9 (`maintenance.md`), flow settings/deploy/script gotchas (`flow-scripts.md`), filelist conventions (`filelists.md`); **the generated file classes, config-knob rules and generator commands** (`generated-assembly.md`) |
| `docs/ops/multi_agent_ops.md` | leader | **process canon**: roles/tiered confirmation/scheduling/passrate/hooks/this table |
| `docs/ops/eda_setup.md` | environment | Linux machine setup for both flows - oEDA toolchain, VCS/Verdi host (PATH, licenses, site init/modules), agent environment, pitfalls (carried; the project's own machine record is arch_memory §3) |
| `docs/memory/arch_memory.md` | whole project (spec2json and json2env update the module rows, R2; `/new-project` records §3) | **project state only**: architecture/module table §0, system bring-up §1, open gaps §2, machine and tools §3 (header TOC; framework policy lives in `.claude/rules/maintenance.md` / `two-flow.md`) |
| `docs/modules/<mod>.md` | cross-agent | **per-module DUT-knowledge canon**; stable facts distilled from process logs are promoted here per R6 |
| `docs/memory/fw_env_memory.md` | json2env_agent | environment framework change log |
| `docs/memory/dev/<mod>.md` | dev_agent | module development log (copy-create from `dev/_template.md`) |
| `docs/memory/debug/<mod>.md` | debug_agent | issue & fix log (copy-create from `debug/_template.md`) |
| `docs/memory/deliver/<mod>.md` | deliver_agent | delivery log (copy-create from `deliver/_template.md`) |
| `docs/memory/leader_taskboard.md` | leader | task board (updated on every dispatch/recall) |
| `docs/features/<mod>/`, `docs/features/README.md`, `docs/features/_features_template.md`, `docs/features/_PROGRESS_template.md` | dev_agent | feature list (`proposed` status requires user confirmation) + PROGRESS; the two templates fix the formats the progress view reads |
| `docs/review/` | review_agent | review report archive |
| `.claude/agents/*.md` | each agent | charter: role/flow/inline constraints/report format (enforcement subset of the canons) |
| `.claude/skills/` (add-test-case, conv-report, new-verification, new-project) | skills | ops manuals, the new-chip setup (its sync procedure: `new-project/sync.md`) and **the intake canon** (`new-verification`) (open gaps: arch_memory §2) |
| `script/new_project/` | leader | new-chip bootstrap: `manifest.txt` (carry/reset/regen/state/exclude classification of every tracked file), `vars.json` (registry of every project value), `new_project.py` (+ `scan`: design-source suggestions, `check --lint`; `audit`: framework self-check - manifest/module-name/doc-map/registry coverage; `resync`: pull a newer framework into a project) and `bootstrap.sh`, `answers.json` (this project's recorded values) |
| `docs/structure/` (`baseline/`, `current/`, `history/`, `CHANGELOG.md`, `plan.json`, `accepted.json`) | spec2json (freeze), dev (`plan.json` items, DoD check), json2env / review (check), leader (resolution, `accepted.json`) | structure baseline: frozen env structure of the partition decision + checkpoint diffs (§2 "Structure baseline"; tool `script/env_tools/envdiag.py --freeze/--compare`) (project state, never carried) |
| `docs/features/sys_function_splits.md` | spec2json | level-partition plan + per-level env-structure diagrams embedded from `docs/structure/baseline/` (project state: generated per project by stage 1, never carried by the framework) |
| `docs/reports/` | reports | verification campaign reports (`report_template.md` outline + conventions; one per campaign, append-only; leader compiles from agent outputs) |
| `deliver_bridge/README.md` | interface | design↔verification directory conventions |

**Key entries per hot file** (retrieval goes to file + section, not just the file):

- `verify/CLAUDE.md`: Commands (wsim usage, pass criterion) · oEDA section (wsim_oeda usage, pass criterion, block-level flow) · "Regenerating the environment" (summary; canon with the config knobs: `generated-assembly.md`) · Conventions (naming, deploy rule, language) · Multi-agent section (leader pointer). Non-obvious UVM facts and RalGen/reg-table behaviour live in `.claude/rules/uvm-architecture.md` / `ral.md`.
- `docs/memory/arch_memory.md`: §0 module/state table · §1 system bring-up checklist · §2 open development gaps · §3 machine and tools. Maintenance rules R1-R9 and the two-flow policy live in `.claude/rules/maintenance.md` / `two-flow.md`.
- `docs/ops/multi_agent_ops.md`: contents line at its top.
- `docs/modules/<mod>.md`: DUT details/quirks/case macros per module.

**Task routing** (what am I trying to do → where to look):

| Task | Look at |
|---|---|
| Add/remove a module | `.claude/rules/generated-assembly.md` + maintenance.md R2 (state docs) + log the change in fw_env_memory |
| Run/simulate a case | CLAUDE Commands (wsim / wsim_oeda) + pass criterion |
| Write a leaf test/seq | add-test-case manual (§3/§4) + arch §2 open gaps + maintenance.md R3 |
| Check a DUT behavior/quirk | `docs/modules/<mod>.md` |
| Change the framework/generator | `.claude/rules/generated-assembly.md` / `flow-scripts.md` + maintenance.md R5 → log to fw_env_memory |
| Dual-track property / coverage questions | `.claude/rules/oeda-verilator.md` + ops §3 + `.claude/rules/two-flow.md` |
| Locate any document | this map + the key-entries list above |
| Change the multi-agent process | this file (ops) — then sync the charter summaries |
| Is a dispatched task done or stuck? | §2 (completion check) + `script/env_tools/ops_watch.py` |
| Where does every module stand right now? | §2 (progress view: who runs it, when); what the page shows and means: `script/env_tools/progress.py -h` |

Entry format: a dated heading plus the fields of the log's `_template.md` (fw_env_memory and dev: change / reason / impact; debug: status / cases / symptom / root cause / fix / impact; deliver: status / design-side input / open items). The leader may read all memories; agents cross-reference as needed (review_agent must read dev/debug memories; deliver_agent reads debug memories and features progress). To change a rule: edit the canon first, sync the summaries, then grep the old wording for missed spots (R6); after changing `CLAUDE.md` or anything under `.claude/`, run `/doctor prompt-audit` in an interactive session (read-only report; default scope = CLAUDE.md + `.claude/` rules/skills/agents, pass `docs/` to cover the docs tree) and route its findings through the normal approval.

## 5. Escalation paths (agent never decides alone)

| Trigger | Handling |
|---|---|
| RTL access needed in doc mode (spec ambiguity / suspected issue / gray-box) | agent stops with an RTL ACCESS REQUEST → leader AskUserQuestion (approve / narrow / reject / ask the design side) → per-dispatch grant (`rtl_access.py`), revoked when the report is back (§1 RTL access) |
| Feature point contradicts the spec docs | agent stops and reports → leader AskUserQuestion → proceed only on user decision |
| oEDA/VCS flow or script defect | propose → user approval → fix (sources in `script/`) |
| Suspected design issue | reported in the status report / agent report → leader AskUserQuestion → on approval deliver_agent files `deliver_bridge/design_issue_<mod>_<date>.md` |
| New feature point | deliver_agent proposes the plan → user confirms → leader dispatches dev_agent |
| Module add/remove | spec2json proposes the config → user approves → json2env runs `--guvc`/`--prune` + R2 state sync |

## 6. Hook guardrails

- **path_guard** (`.claude/hooks/path_guard.py`; a call is a sub-agent call when the hook input carries `agent_id`):
  - Write/Edit outside `verify/`, `deliver_bridge/`, `sim/` → hard block for everyone (session/memory state is whitelisted: `projects/` in `~/.claude`, or in `CLAUDE_CONFIG_DIR` when it is set).
  - Write scope: `review_agent` may Write/Edit only `docs/review/`, `deliver_agent` only `deliver_bridge/` (without `design/`) and `docs/memory/deliver/` → hard block elsewhere, in every permission mode (`AGENT_WRITE_SCOPE` in the hook).
  - `git commit` from a sub-agent → hard block, even with `COMMIT_APPROVED=1`; from the main session → blocked unless the command carries `COMMIT_APPROVED=1` (leader-only, after user approval).
  - Tiered confirmation (§1): a sub-agent Write/Edit of a source-of-truth file (`script/**`, `.claude/**`, `utils/**`, `docs/ops/**`, `CLAUDE.md`, `docs/structure/baseline/**`, `docs/structure/accepted.json`, `json/module.json`, `tb_top/filelist/*.f` except the module-private `uvm_blk_<mod>.f`/`uvm_subsys_<ss>.f`/`tb_top_<mod|ss>.f`, the system top `tb_top_<project>.sv`/`.f`, the system-level skeletons `env/top_scoreboard.sv`/`top_coverage.sv`/`top_if_pc.sv`, the template-pure assembly files) or the creation of `uvc/<mod>/src/<mod>_ref_model.sv` needs the user. The hook decides by the session's permission mode:
    - **default/plan** → permission prompt in the main session naming the agent (the user's answer is the approval; even with a leader-relayed approval the user is asked once more - intended);
    - **auto/acceptEdits/bypassPermissions/dontAsk** → hard block: those modes settle prompts without a human (in auto mode an `ask` goes through unprompted).
  After such a block the agent stops and reports; the user switches to default mode (Shift+Tab) and the leader re-dispatches. `arch_memory.md` stays ungated: it holds project state that json2env/spec2json update (maintenance.md R2).
  - After any edit of the hook run `python3 .claude/hooks/test_path_guard.py` (decision matrix).
  - A hook that cannot run (script error, no `python3`, timeout) blocks the call when its entry in `.claude/settings.json` has `"onFailure": "block"` (Claude Code version: `eda_setup.md` "Agent environment"), else the call goes through; `new_project.py audit` warns when it is missing. When every guarded call is blocked, repair the hook from a terminal outside Claude Code.
  - RTL access (§1): in doc mode a sub-agent Read/Grep/Glob of the design root - or a search rooted above it - is blocked unless `.claude/state/rtl_access.json` holds a grant for that agent and path (leader-only helper `.claude/hooks/rtl_access.py`; sub-agents cannot write `.claude/`). Mode and design root come from `script/new_project/answers.json` (`spec_dir`, `design_root`); pre-research mode is not gated.
- File-path writes inside Bash (generators, sed, scripts) are advisory only (string-level checks misfire too often): discipline comes from the agent charters + leader review; out-of-root file changes are done by the user, or on explicit user instruction.
- `activity_log.py` (PreToolUse, PostToolUse, PostToolUseFailure, SubagentStart, SubagentStop, all `async`; optional - the progress view works without it, and without PreToolUse it knows finished calls only) appends one line per start and end of a sub-agent tool call, sub-agent start/stop and leader dispatch (type, short description, id of the sub-agent) to `sim/progress/activity.jsonl` (untracked): tool name and repo-relative file path, for Bash only a `wsim`/`wsim_oeda` or tool-script command line and otherwise the program name, the run time and whether it failed - never file contents, tool output, error texts, prompts, search patterns or messages. It always exits 0. After any edit run `python3 .claude/hooks/test_activity_log.py`.
- `arch_memory_check.sh` (PreToolUse/Bash) keeps its original duty, the R2 module-state reminder, independent of this flow: it says once when `verify/` has no commit to compare with, and fires once per state when `script/uvm_env_config_template.json`, `json/module.json` or `script/env_tools/gen_uvm_env.py` have uncommitted changes. It only injects a reminder, by recipient: the main session evaluates and edits after the user confirms; json2env_agent and spec2json_agent sync the rows their approved dispatch covers and list them in the report; other sub-agents get none and do not use it up. State is kept per recipient in `.git/arch_memory_hook[.<agent>].state` (delete it to re-trigger).

## 7. Standard leader dispatch input

The description of the dispatch names the module and the goal (the progress view shows it as the task, §2). The task prompt must contain: target module/scope, spec basis (doc paths or a "pre-research mode" declaration), RTL access (pre-research: free; doc mode: "none" or the approved grant - category, scope, task id), whether it carries user approval (source-of-truth operations), for debug_agent the VCS tier the user approved and the job share (§3) or `mode: analysis` with its case list and invocation dir (§2), the expected outputs as paths (what `ops_watch.py -e` checks, §2; relative to `verify/`, so a run is `../sim/<invocation dir>/result.txt`) and the report requirements, on a re-dispatch the last checkpoint record to resume from (§2), and the relevant memory/features file paths. Check the returned report against the charter's report format; ask for missing items before folding into the user report.

## 8. New-requirement intake

On every brand-new verification request the leader runs the intake procedure; its canon is the `new-verification` skill (`.claude/skills/new-verification/SKILL.md`, `/new-verification <requirement>`): trigger test, project check, verification inputs (`spec_dir` sets the RTL-access mode of §1), the plan table (stages 1-6 incl. 2b design inputs) and its decision, the config/register-table and design-input steps. It never bypasses the gates of §1 and the charters.
