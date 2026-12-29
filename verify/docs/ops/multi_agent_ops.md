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

- **Sub-agents may edit directly** (rollbackable artifacts): the module-private files of their own module or subsystem (list: `.claude/rules/generated-assembly.md` "File classes"), the skeletons marked "no approval needed" there, newly written test/seq/coverage code, `docs/features/`, `docs/review/`, agent memories under `docs/memory/`, `deliver_bridge/` reports, and two shared records with limits:
  - `docs/modules/<mod>.md` - own module only, stable facts that the module log (`docs/memory/dev|debug/<mod>.md`) already supports (promotion: maintenance.md R6); in doc mode a behaviour seen in the RTL goes in only after the user or the design side confirmed it (RTL access below).
  - `docs/structure/plan.json` - own module's items only, written when the user has confirmed the feature list and before the component is developed. An addition found later by the structure check is the user's decision (§2 "Structure baseline"): an agent never plans its own deviation afterwards. Use Edit, not Write - parallel dev instances share the file. review_agent checks new items against the confirmed features.
  Exception: a new reference model (`uvc/<mod>/src/<mod>_ref_model.sv`) is approval-gated — plan first, develop only after user approval (`env-dev` skill "Reference model").
- **Change plan + user approval required first**: anything under `script/` (generators/flow), `script/uvm_env_config_template.json`, the assembly files and the other user-maintained skeletons (lists: `generated-assembly.md`; the source lists and the system top's filelist belong to them), the deployed copies under `utils/`, `CLAUDE.md`, `.claude/`, `docs/ops/`, `docs/structure/baseline/` and `docs/structure/accepted.json`, cross-module shared files. Exception: the leader writes registry values into these files through `new_project.py apply` after the user confirms the summary table — `/new-project` (project stage) and the intake's register-table and design-input steps (verification stage) — and pulls a newer framework through `new_project.py resync` after the user confirms its dry-run table (`/new-project sync`). Sub-agent Write/Edit of these paths is gated by path_guard (§6: prompt in default mode, block in auto-like modes); Bash-side writes stay advisory.

**RTL access** — the mode comes from the intake's `spec_dir` (`/new-verification` step 1):

- **Pre-research mode** (`spec_dir` none/unset): the reference RTL under the design root is the basis — agents read it freely.
- **Doc mode** (`spec_dir` is a document directory): verification is black-box by default — agents do not read the design RTL. Three reasons allow a request: **spec ambiguity** (a behaviour the documents allow to read two ways), **suspected issue** (contradictory spec, or failure localization pointing into the DUT), **gray-box verification** (internal signals/state: bound internal SVA, internal FSM coverage, hierarchical probes).
- **Request** — the agent stops and puts an RTL ACCESS REQUEST in its report: category, the exact question, the smallest file/module scope, how the answer will be used, and the no-RTL alternative (asking the design side).
- **Approval** — the leader relays it via AskUserQuestion: approve (scope may be narrowed) / reject / ask the design side instead (deliver_agent through `deliver_bridge/`). On approval the leader records a grant for that one dispatch — `python3 .claude/hooks/rtl_access.py grant --agent <agent> --path <scope> --category <c> --reason <r> --task <id>` — names it in the task prompt (§7), and revokes it (`rtl_access.py revoke --task <id>`) when the report is back; the grant also gets a taskboard row.
- **Independence** — expected behaviour still comes from the specification. What the RTL shows may resolve an ambiguity or localize a problem, but an ambiguity resolution becomes a spec clarification confirmed by the user or the design side (sent through deliver_agent); the current RTL behaviour is never copied into a reference model or scoreboard expectation.
- **Records** — the agent logs reason, scope and findings in its module log (`docs/memory/dev|debug/<mod>.md`); gray-box feature points carry the method tag `gray-box (RTL access approved <date>)` in `docs/features/<mod>/`.
- **Enforcement** — path_guard blocks a sub-agent's Read/Grep/Glob of the design root (or a search rooted above it) in doc mode without a matching grant (§6); Bash reads stay advisory. The structural design scan of intake stage 2b is not RTL behaviour reading and needs no grant.

- **VCS runs**: auto / proposed / confirm tiers - `.claude/skills/sim-flow/vcs.md`; the leader's part: §3; enforced by path_guard (§6).

- **git commit always requires user approval**: agents never commit (hook-hard-blocked); the leader compiles the impact analysis → user approves → the leader runs `COMMIT_APPROVED=1 git commit ...` (the hook's only escape hatch, leader-only).

## 2. Scheduling discipline

- Parallel agents **≤ 6**.
- One **editing** dev/debug instance per module at a time (avoids file-conflict surface); cross-module parallelism is fine.
- **Analysis mode**: when one module has many failing cases with different symptoms, the leader may add up to 2 debug_agent instances that only analyze - dispatch line `mode: analysis`, a case list per instance (disjoint) and the invocation dir to read. They edit no file and start no simulation (the editing instance changes the sources under them); a case without a waveform is first rerun with waves by the editing instance. The leader passes their findings on to the editing instance, which fixes, reruns and writes the bug log. They count in the limit of 6.
- **Handover dev → debug**: debug_agent runs every simulation, oEDA and VCS; dev_agent and json2env_agent run none and end with a handover list. The leader then dispatches debug_agent on the module with that list, for json2env_agent with its smoke case. debug_agent brings the cases to PASS, runs the module regression with coverage and sets the feature status; the leader dispatches dev_agent again with the holes that need new stimulus and the defects that need new structure, or with the next batch. Who fixes what: `sim-flow` skill, `triage.md` section 7. One editing instance per module, so the two alternate on a module; other modules go on in parallel. The leader starts a simulation itself only in a task the user assigned to it directly (§0).
- **Changed checks**: debug_agent lists every check it changed (scoreboard, reference model, assertion, coverage bin) with the spec section behind it. The leader compares each one with that section before it takes over the result; a missing or doubtful section goes back to debug_agent, or the leader proposes a review_agent run to the user.
- **Runs**: load, collecting a run, waiting for it: `sim-flow` skill ("Wait for the run", `vcs.md` "Execution") - it holds for the leader too. A sub-agent that reports a run as still going has not finished: apply the completion check below.
- **Checkpoints on disk**: a sub-agent records each finished sub-step (feature batch, case batch, regression + coverage review, fix) as one line `- <YYYY-MM-DD HH:MM> [<stage>] <text>` in the Checkpoints section of its progress file (`docs/features/<mod>/PROGRESS.md` for dev, `docs/memory/debug/<mod>.md` for debug; formats: the templates next to them) when it finishes, not at the end of the dispatch - a session that ends or a dispatch that dies leaves the state readable, and a re-dispatch starts from the last record.
- **Completion is judged on disk, not by notification**: a sub-agent completion notification is one signal among four. When a notification says "waiting", or none arrives within the duration the dispatch expected (default 30 min of silence), the leader runs `python3 script/env_tools/ops_watch.py -e <expected output> ...` (expected outputs from the dispatch, §7): DONE → read the outputs and take over; ALIVE → check again later; STALLED → read what is on disk, then re-dispatch from the last checkpoint. The leader runs the same check before ending a session with sub-agents still running (they end with the session) and records unfinished ones on the taskboard.
- **Progress view**: `python3 script/env_tools/progress.py [--watch 60]` shows where every module stands - a text summary for the leader, the page `sim/progress/index.html` for the user; what it shows, how it counts and what its marks mean: `progress.py -h`. **Who runs it**: the leader, once when stage 1 is finished (config written, baseline frozen), then at every stage transition, every sub-agent report and before a decision goes to the user. The first time it gives the user the page path and the `--watch 60` command for a terminal of their own; it starts `--watch` in the background only when the user asks for it, and says that it ends with the session. The page only reads the disk, so a checkpoint, gap or bug status that is not written does not appear: agents run `progress.py --check [<mod>]` before they report. A result marked `older than the code` is rerun before anybody relies on it; for a `done` feature point whose case fails, correct the status or the case. The page replaces neither the structure check (next item) nor `ops_watch.py`, the completion check of one dispatch.
- **Structure baseline** (`docs/structure/`): the env structure the user confirmed with the partition is frozen, and the checkpoints compare the real tree against it (tool: `script/env_tools/envdiag.py`; what the baseline holds, how differences are classified, the marks in the views, exit codes and JSON schemas: `envdiag.py -h`; full commands: the charters):

  | When | Who | Check | Open result |
  |---|---|---|---|
  | config written after the partition decision | spec2json | `--freeze docs/structure/baseline` with the user's confirmation as `--note` | - |
  | after every `--guvc` | json2env | `--compare`, view in `docs/structure/current`, logged | exit 2 (DRIFT) stops the task and goes to the user |
  | completion gate of a module | dev_agent | `--compare ... --scope <mod> --strict`, logged | exit 2 (drift) or 3 (unplanned additions, planned items not found, manual checks) goes to the user |
  | after a fix in a UVC component | debug_agent | `--compare ... --scope <mod> --strict`, logged | an addition of its own fix is taken back and handed to dev_agent; the rest as above |
  | every review | review_agent | `--compare`, read-only (no `-o`/`--log`) | graded items of the review report |

  - **Planned additions** are recorded before they are built: dev_agent adds its module's items to `plan.json` when the feature list is confirmed (§1), spec2json puts them into the baseline overlay. What a check finds afterwards is the user's decision.
  - **Resolution** is a user decision per item: plan it, accept it, confirm it (manual check), remove it / fix the tree, or re-baseline. The leader records it in `docs/structure/CHANGELOG.md`, and an accepted or confirmed item in `accepted.json` too.
  - **Re-baseline** (`--freeze ... --rebaseline`; the old one moves to `history/`) after a config or partition change, or a framework sync that changed the templates (the check notes a changed generator hash).
  - `baseline/` is a source-of-truth path (path_guard). It is not deliver_agent's design-document baseline.

## 3. Dual-flow and coverage policy

- **How to run and judge** is canonized in the `sim-flow` skill, preloaded by debug_agent, which runs every simulation (§2 "Handover"): `SKILL.md` (flow order, scope of a run, seeds, waiting, pass criterion), `oeda.md` (oEDA environment faults, waveforms, coverage, limits), `vcs.md` (approval tiers, execution, merge mode, sign-off preparation), `triage.md` (failures). The leader loads the skill before the first debug dispatch of a session and reads `vcs.md` before any VCS proposal. This section holds the leader's part only.
- **Passrate definition**: counted by case, per module and flow, pre-sim and post-sim apart. Pre-sim (RTL): passed cases / all cases of `json/case/<mod>.json` that a regression selects at RTL, i.e. without `gate_only` and without `#` in the name (disabled). Post-sim: the `gate_post_sim` cases, one rate for `-l gate` and one for `-l post`; a case passes a level when the latest run of every corner it ran at passed. A case passes when every iteration of its latest run passed (simv exit 0, no `UVM_ERROR`/`UVM_FATAL` in `sim.log`); a case without a run counts as not passed. Refresh it with `./wsim_oeda -m <mod>` (VCS: `wsim`) and read it from `python3 script/env_tools/progress.py --text` (`oEDA <passed>/<all>`, `VCS <passed>/<all>`, `post-sim: gate <passed>/<all>  post <passed>/<all>`) or the progress page. The `pass rate is:` line of a `result.txt` counts the runs of that one invocation, every iteration: it marks a finished invocation and is not the passrate the 80% refers to.
- **VCS regressions** are proposed by the leader, normally when the module's oEDA passrate reaches 80%; that is a recommended point, not a condition. The question to the user has the content `vcs.md` "Who may start what" asks for, and for `-cm` the merge mode. After the approval the leader records the grant (`vcs_access.py grant`, `vcs.md` "Who may start what"), names in the dispatch the tier, the job share and, for `-cm`, `-cm_merge <mode>` (§7), and revokes the grant when the report is back.
- **Environment blockers** (`license_error`, no `vcs`): the leader relays them to the user with the invocation dir and dispatches no further VCS work until the user has fixed the host.
- **Sign-off** is VCS-only and the user's decision; an oEDA PASS is never enough.

## 4. Doc map (canonical index for the whole tree)

Retrieval entry point: **look up this table first** to find the canonical home of a fact class, then read that spot (framework policy additionally loads on demand from the path-scoped rules it names); other documents may keep a summary plus a pointer, never a full restatement (maintenance.md R6).

| File | Owner | Content (canonical level) |
|---|---|---|
| `verify/README.md` | people | quick start for engineers (setup, run, flow diagrams, checkpoints) - summary + pointers only, no canon |
| `verify/CLAUDE.md` | whole project (loaded every session) | overview, the basic commands, pass criterion, conventions; summary of the generated file classes |
| `.claude/rules/*.md` | whole project (path-scoped, load when matching files are opened) | **canon of Verilator/OPEN_EDA coding rules and dual-track property mechanism** (`oeda-verilator.md`), UVM conventions of the generated code (UVC pattern, handles, phases, DUT/interface wiring; `uvm-architecture.md`), RAL/reg-table flow behaviour (`ral.md`), maintenance rules R1-R9 (`maintenance.md`), flow settings/deploy/script gotchas (`flow-scripts.md`), filelist conventions (`filelists.md`); **the generated file classes** and template editing (`generated-assembly.md`) |
| `docs/ops/multi_agent_ops.md` | leader | **process canon**: roles/tiered confirmation/scheduling/passrate definition/hooks/this table |
| `docs/ops/eda_setup.md` | environment | Linux machine setup for both flows - oEDA toolchain, VCS/Verdi host (PATH, licenses, site init/modules), agent environment, pitfalls (carried; the project's own machine record is arch_memory §3) |
| `docs/memory/arch_memory.md` | whole project (spec2json and json2env update the module rows, R2; `/new-project` records §3) | **project state only**: architecture/module table §0, system bring-up §1, open gaps §2, machine and tools §3 (header TOC; framework policy lives in `.claude/rules/maintenance.md` and the `sim-flow` skill) |
| `docs/modules/<mod>.md` | cross-agent | **per-module DUT-knowledge canon**; stable facts distilled from process logs are promoted here per R6 |
| `docs/memory/fw_env_memory.md` | json2env_agent | environment framework change log |
| `docs/memory/dev/<mod>.md` | dev_agent | module development log (copy-create from `dev/_template.md`) |
| `docs/memory/debug/<mod>.md` | debug_agent | issue & fix log (copy-create from `debug/_template.md`) |
| `docs/memory/deliver/<mod>.md` | deliver_agent | delivery log (copy-create from `deliver/_template.md`) |
| `docs/memory/leader_taskboard.md` | leader | task board (updated on every dispatch/recall) |
| `docs/features/<mod>/`, `docs/features/README.md`, `docs/features/_features_template.md`, `docs/features/_PROGRESS_template.md` | dev_agent | feature list (`proposed` status requires user confirmation) + PROGRESS; the two templates fix the formats the progress view reads |
| `docs/review/` | review_agent | review report archive |
| `.claude/agents/*.md` | each agent | charter: role/flow/inline constraints/report format (enforcement subset of the canons) |
| `.claude/skills/` (env-gen, env-dev, sim-flow, add-test-case, conv-report, new-verification, new-project) | skills | **canon of running and judging simulations** (`sim-flow`: `SKILL.md`, `oeda.md`, `vcs.md`, `triage.md`), **canon of generating the environment** (`env-gen`: `SKILL.md`, config keys `config.md`), **canon of developing the environment** (`env-dev`: components, reference model, definition of done in `SKILL.md`; `test-case.md` with the JSON keys; `structure.md` for system top, subsystem level and toggles), ops manuals, the new-chip setup (its sync procedure: `new-project/sync.md`) and **the intake canon** (`new-verification`) (open gaps: arch_memory §2) |
| `script/new_project/` | leader | new-chip bootstrap: `manifest.txt` (carry/reset/regen/state/exclude classification of every tracked file), `vars.json` (registry of every project value), `new_project.py` (+ `scan`: design-source suggestions, `check --lint`; `audit`: framework self-check - manifest/module-name/doc-map/registry coverage; `resync`: pull a newer framework into a project) and `bootstrap.sh`, `answers.json` (this project's recorded values) |
| `docs/structure/` (`baseline/`, `current/`, `history/`, `CHANGELOG.md`, `plan.json`, `accepted.json`) | spec2json (freeze), dev (`plan.json` items, DoD check), json2env / review (check), leader (resolution, `accepted.json`) | structure baseline: frozen env structure of the partition decision + checkpoint diffs (§2 "Structure baseline"; tool `script/env_tools/envdiag.py --freeze/--compare`) (project state, never carried) |
| `docs/features/sys_function_splits.md` | spec2json | level-partition plan + per-level env-structure diagrams embedded from `docs/structure/baseline/` (project state: generated per project by stage 1, never carried by the framework) |
| `docs/reports/` | reports | verification campaign reports (`report_template.md` outline + conventions; one per campaign, append-only; leader compiles from agent outputs) |
| `deliver_bridge/README.md` | interface | design↔verification directory conventions |

**Key entries per hot file** (retrieval goes to file + section, not just the file):

- `verify/CLAUDE.md`: Commands (one case per flow, pass criterion, pointer to `sim-flow`) · "Generated files" (summary; canon: `generated-assembly.md`, `env-gen` skill) · Conventions (naming, deploy rule, language) · Multi-agent section (leader pointer). Non-obvious UVM facts and RalGen/reg-table behaviour live in `.claude/rules/uvm-architecture.md` / `ral.md`.
- `docs/memory/arch_memory.md`: §0 module/state table · §1 system bring-up checklist · §2 open development gaps · §3 machine and tools. Maintenance rules R1-R9 live in `.claude/rules/maintenance.md`.
- `docs/ops/multi_agent_ops.md`: contents line at its top.
- `docs/modules/<mod>.md`: DUT details/quirks/case macros per module.

**Task routing** (what am I trying to do → where to look):

| Task | Look at |
|---|---|
| Add/remove a module, change the config | `env-gen` skill (`SKILL.md`; config keys: `config.md`) |
| Run cases, judge a result, collect coverage | `sim-flow` skill (`SKILL.md`; oEDA coverage and environment faults: `oeda.md`; VCS: `vcs.md`) |
| Find the cause of a failure | `sim-flow` skill `triage.md` |
| Write UVC components, coverage, a reference model | `env-dev` skill (`SKILL.md`; above block level: `structure.md`) |
| Write a leaf test/seq | `add-test-case` skill for the scaffold, `env-dev` skill `test-case.md` for the content + arch §2 open gaps |
| Check a DUT behavior/quirk | `docs/modules/<mod>.md` |
| Change the framework/generator | `.claude/rules/generated-assembly.md` "Editing the templates" / `flow-scripts.md` + maintenance.md R5 → log to fw_env_memory |
| Dual-track property / coverage questions | `.claude/rules/oeda-verilator.md` + `sim-flow` skill (`oeda.md` and `vcs.md` "Coverage") |
| Locate any document | this map + the key-entries list above |
| Change the multi-agent process | this file (ops) — then sync the charter summaries |
| Is a dispatched task done or stuck? | §2 (completion check) + `script/env_tools/ops_watch.py` |
| Where does every module stand right now? | §2 (progress view: who runs it, when); what the page shows and means: `script/env_tools/progress.py -h` |

Entry format: a dated heading plus the fields of the log's `_template.md` (fw_env_memory and dev: change / reason / impact; debug: status / cases / symptom / root cause / fix / check changed / impact; deliver: status / design-side input / open items). The leader may read all memories; agents cross-reference as needed (review_agent must read dev/debug memories; deliver_agent reads debug memories and features progress). To change a rule: edit the canon first, sync the summaries, then grep the old wording for missed spots (R6); after changing `CLAUDE.md` or anything under `.claude/`, run `/doctor prompt-audit` in an interactive session (read-only report; default scope = CLAUDE.md + `.claude/` rules/skills/agents, pass `docs/` to cover the docs tree) and route its findings through the normal approval.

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
  - Tiered confirmation (§1): a sub-agent Write/Edit of a source-of-truth file (the "change plan" paths of §1; exact list: `SOT_*` in the hook) or the creation of `uvc/<mod>/src/<mod>_ref_model.sv` needs the user. The hook decides by the session's permission mode:
    - **default/plan** → permission prompt in the main session naming the agent (the user's answer is the approval; even with a leader-relayed approval the user is asked once more - intended);
    - **auto/acceptEdits/bypassPermissions/dontAsk** → hard block: those modes settle prompts without a human (in auto mode an `ask` goes through unprompted).
  After such a block the agent stops and reports; the user switches to default mode (Shift+Tab) and the leader re-dispatches. `arch_memory.md` stays ungated: it holds project state that json2env/spec2json update (maintenance.md R2).
  - After any edit of the hook run `python3 .claude/hooks/test_path_guard.py` (decision matrix).
  - A hook that cannot run (script error, no `python3`, timeout) blocks the call when its entry in `.claude/settings.json` has `"onFailure": "block"` (Claude Code version: `eda_setup.md` "Agent environment"), else the call goes through; `new_project.py audit` warns when it is missing. When every guarded call is blocked, repair the hook from a terminal outside Claude Code.
  - RTL access (§1): in doc mode a sub-agent Read/Grep/Glob of the design root - or a search rooted above it - is blocked unless `.claude/state/rtl_access.json` holds a grant for that agent and path (leader-only helper `.claude/hooks/rtl_access.py`; sub-agents cannot write `.claude/`). Mode and design root come from `script/new_project/answers.json` (`spec_dir`, `design_root`); pre-research mode is not gated.
  - Simulation runs (§2 "Handover", `vcs.md`): of the sub-agents only debug_agent may start `wsim` / `wsim_oeda` in Bash; its `wsim` runs of the tiers proposed and confirm are blocked unless `.claude/state/vcs_access.json` holds a matching grant (leader-only helper `.claude/hooks/vcs_access.py`; `grant` / `revoke` of both grant helpers are blocked for sub-agents). The hook reads the command line only: a run inside a script file or behind a variable is not seen. The main session is not gated.
- File-path writes inside Bash (generators, sed, scripts) are advisory only (string-level checks misfire too often): discipline comes from the agent charters + leader review; out-of-root file changes are done by the user, or on explicit user instruction.
- `activity_log.py` (PreToolUse, PostToolUse, PostToolUseFailure, SubagentStart, SubagentStop, all `async`; optional - the progress view works without it, and without PreToolUse it knows finished calls only) appends one line per start and end of a sub-agent tool call, sub-agent start/stop and leader dispatch (type, short description, id of the sub-agent) to `sim/progress/activity.jsonl` (untracked): tool name and repo-relative file path, for Bash only a `wsim`/`wsim_oeda` or tool-script command line and otherwise the program name, the run time and whether it failed - never file contents, tool output, error texts, prompts, search patterns or messages. It always exits 0. After any edit run `python3 .claude/hooks/test_activity_log.py`.
- `arch_memory_check.sh` (PreToolUse/Bash) keeps its original duty, the R2 module-state reminder, independent of this flow: it says once when `verify/` has no commit to compare with, and fires once per state when `script/uvm_env_config_template.json`, `json/module.json` or `script/env_tools/gen_uvm_env.py` have uncommitted changes. It only injects a reminder, by recipient: the main session evaluates and edits after the user confirms; json2env_agent and spec2json_agent sync the rows their approved dispatch covers and list them in the report; other sub-agents get none and do not use it up. State is kept per recipient in `.git/arch_memory_hook[.<agent>].state` (delete it to re-trigger).

## 7. Standard leader dispatch input

The description of the dispatch names the module and the goal (the progress view shows it as the task, §2). The task prompt must contain: target module/scope, spec basis (doc paths or a "pre-research mode" declaration), RTL access (pre-research: free; doc mode: "none" or the approved grant - category, scope, task id), whether it carries user approval (source-of-truth operations), for debug_agent the VCS tier the user approved, the job share and the merge mode (§3) or `mode: analysis` with its case list and invocation dir (§2), the expected outputs as paths (what `ops_watch.py -e` checks, §2; relative to `verify/`, so a run is `../sim/<invocation dir>/result.txt`) and the report requirements, on a re-dispatch the last checkpoint record to resume from (§2), and the relevant memory/features file paths. Check the returned report against the charter's report format; ask for missing items before folding into the user report.

## 8. New-requirement intake

On every brand-new verification request the leader runs the intake procedure; its canon is the `new-verification` skill (`.claude/skills/new-verification/SKILL.md`, `/new-verification <requirement>`): trigger test, project check, verification inputs (`spec_dir` sets the RTL-access mode of §1), the plan table (stages 1-6 incl. 2b design inputs) and its decision, the config/register-table and design-input steps. It never bypasses the gates of §1 and the charters.
