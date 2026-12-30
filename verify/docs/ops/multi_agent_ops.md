# multi_agent_ops — approvals and document map

What every participant of the multi-agent flow is bound by: who approves which change (§1) and where each fact has its home (§4). How the leader runs the flow - roles, dispatches, handover, progress, escalation - is the `lead-flow` skill (`.claude/skills/lead-flow/SKILL.md`); what the hooks enforce: `.claude/rules/hooks.md`. The numbers §1 and §4 are cited across the tree, so they stay.

**Language rule:** all conversational output — leader/agent replies, reports, AskUserQuestion — is in Chinese; every file written into the project (this one included) is in English.

## 1. Tiered confirmation mode

Sub-agents cannot ask the user mid-run, so file confirmation is tiered:

- **Sub-agents may edit directly** (rollbackable artifacts): the module-private files of their own module or subsystem (list: `.claude/rules/generated-assembly.md` "File classes"), the skeletons marked "no approval needed" there, newly written test/seq/coverage code, `docs/features/`, `docs/review/`, agent memories under `docs/memory/`, `deliver_bridge/` reports, and two shared records with limits:
  - `docs/modules/<mod>.md` - own module only, stable facts that the module log (`docs/memory/dev|debug/<mod>.md`) already supports (promotion: maintenance.md R6); in doc mode a behaviour seen in the RTL goes in only after the user or the design side confirmed it (RTL access below).
  - `docs/structure/plan.json` - own module's items only, written when the user has confirmed the feature list and before the component is developed. An addition found later by the structure check is the user's decision (`.claude/skills/lead-flow/structure-baseline.md`): an agent never plans its own deviation afterwards. Use Edit, not Write - parallel dev instances share the file. review_agent checks new items against the confirmed features.
  Exception: a new reference model (`uvc/<mod>/src/<mod>_ref_model.sv`) is approval-gated — plan first, develop only after user approval (`env-dev` skill "Reference model").
- **Change plan + user approval required first**: anything under `script/` (generators/flow), `script/uvm_env_config_template.json`, the assembly files and the other user-maintained skeletons (lists: `generated-assembly.md`; the source lists and the system top's filelist belong to them), the deployed copies under `utils/`, `CLAUDE.md`, `.claude/`, `docs/ops/`, `docs/structure/baseline/` and `docs/structure/accepted.json`, cross-module shared files. Exception: the leader writes registry values into these files through `new_project.py apply` after the user confirms the summary table — `/new-project` (project stage) and the intake's register-table and design-input steps (verification stage) — and pulls a newer framework through `new_project.py resync` after the user confirms its dry-run table (`/new-project sync`). Sub-agent Write/Edit of these paths is gated by path_guard (prompt in default mode, block in auto-like modes); Bash-side writes stay advisory.

**RTL access** — the mode comes from the intake's `spec_dir` (`/new-verification` step 1):

- **Pre-research mode** (`spec_dir` none/unset): the reference RTL under the design root is the basis — agents read it freely.
- **Doc mode** (`spec_dir` is a document directory): verification is black-box by default — agents do not read the design RTL. Three reasons allow a request: **spec ambiguity** (a behaviour the documents allow to read two ways), **suspected issue** (contradictory spec, or failure localization pointing into the DUT), **gray-box verification** (internal signals/state: bound internal SVA, internal FSM coverage, hierarchical probes).
- **Request** — the agent stops and puts an RTL ACCESS REQUEST in its report: category, the exact question, the smallest file/module scope, how the answer will be used, and the no-RTL alternative (asking the design side).
- **Approval** — the leader relays it via AskUserQuestion: approve (scope may be narrowed) / reject / ask the design side instead (deliver_agent through `deliver_bridge/`). On approval the leader records a grant for that one dispatch — `python3 .claude/hooks/rtl_access.py grant --agent <agent> --path <scope> --category <c> --reason <r> --task <id>` — names it in the task prompt, and revokes it (`rtl_access.py revoke --task <id>`) when the report is back; the grant also gets a taskboard row.
- **Independence** — expected behaviour still comes from the specification. What the RTL shows may resolve an ambiguity or localize a problem, but an ambiguity resolution becomes a spec clarification confirmed by the user or the design side (sent through deliver_agent); the current RTL behaviour is never copied into a reference model or scoreboard expectation.
- **Records** — the agent logs reason, scope and findings in its module log (`docs/memory/dev|debug/<mod>.md`); gray-box feature points carry the method tag `gray-box (RTL access approved <date>)` in `docs/features/<mod>/`.
- **Enforcement** — path_guard blocks a sub-agent's Read/Grep/Glob of the design root (or a search rooted above it) in doc mode without a matching grant; Bash reads stay advisory. The structural design scan of intake stage 2b is not RTL behaviour reading and needs no grant.

- **VCS runs**: auto / proposed / confirm tiers - `.claude/skills/sim-flow/vcs.md`; the leader's part: `lead-flow` skill; enforced by path_guard.

- **git commit always requires user approval**: agents never commit (hook-hard-blocked); the leader compiles the impact analysis → user approves → the leader runs `COMMIT_APPROVED=1 git commit ...` (the hook's only escape hatch, leader-only).

## 4. Doc map (canonical index for the whole tree)

Retrieval entry point: **look up this table first** to find the canonical home of a fact class, then read that spot (framework policy additionally loads on demand from the path-scoped rules it names); other documents may keep a summary plus a pointer, never a full restatement (maintenance.md R6).

| File | Owner | Content (canonical level) |
|---|---|---|
| `verify/README.md` | people | quick start for engineers (setup, run, flow diagrams, checkpoints) - summary + pointers only, no canon |
| `verify/CLAUDE.md` | whole project (loaded every session) | overview, the basic commands, pass criterion, conventions; summary of the generated file classes |
| `.claude/rules/*.md` | whole project (path-scoped, load when matching files are opened) | **canon of Verilator/OPEN_EDA coding rules and dual-track property mechanism** (`oeda-verilator.md`), UVM conventions of the generated code (UVC pattern, handles, phases, DUT/interface wiring; `uvm-architecture.md`), RAL/reg-table flow behaviour (`ral.md`), criteria for a framework change and maintenance rules R1-R9 (`maintenance.md`), flow settings/deploy/script gotchas (`flow-scripts.md`), filelist conventions (`filelists.md`); **the generated file classes** and template editing (`generated-assembly.md`), what the hooks enforce and record (`hooks.md`) |
| `docs/ops/multi_agent_ops.md` | whole project | **approvals**: tiered confirmation and RTL access (§1); this doc map (§4) |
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
| `.claude/skills/` (lead-flow, env-gen, env-dev, sim-flow, add-test-case, conv-report, new-verification, new-project) | skills | **canon of leading the flow** (`lead-flow`: roles, dispatch, handover, completion, escalation in `SKILL.md`; `structure-baseline.md`), **canon of running and judging simulations, passrate definition** (`sim-flow`: `SKILL.md`, `oeda.md`, `vcs.md`, `triage.md`), **canon of generating the environment** (`env-gen`: `SKILL.md`, config keys `config.md`), **canon of developing the environment** (`env-dev`: components, reference model, definition of done in `SKILL.md`; `test-case.md` with the JSON keys; `structure.md` for system top, subsystem level and toggles), ops manuals, the new-chip setup (its sync procedure: `new-project/sync.md`) and **the intake canon** (`new-verification`) (open gaps: arch_memory §2) |
| `script/new_project/` | leader | new-chip bootstrap: `manifest.txt` (carry/reset/regen/state/exclude classification of every tracked file), `vars.json` (registry of every project value), `new_project.py` (+ `scan`: design-source suggestions, `check --lint`; `audit`: framework self-check - manifest/module-name/doc-map/registry coverage; `resync`: pull a newer framework into a project) and `bootstrap.sh`, `answers.json` (this project's recorded values) |
| `docs/structure/` (`baseline/`, `current/`, `history/`, `CHANGELOG.md`, `plan.json`, `accepted.json`) | spec2json (freeze), dev (`plan.json` items, DoD check), json2env / review (check), leader (resolution, `accepted.json`) | structure baseline: frozen env structure of the partition decision + checkpoint diffs (rules: `.claude/skills/lead-flow/structure-baseline.md`; tool `script/env_tools/envdiag.py --freeze/--compare`) (project state, never carried) |
| `docs/features/sys_function_splits.md` | spec2json | level-partition plan + per-level env-structure diagrams embedded from `docs/structure/baseline/` (project state: generated per project by stage 1, never carried by the framework) |
| `docs/reports/` | reports | verification campaign reports (`report_template.md` outline + conventions; one per campaign, append-only; leader compiles from agent outputs) |
| `deliver_bridge/README.md` | interface | design↔verification directory conventions |

**Key entries per hot file** (retrieval goes to file + section, not just the file):

- `verify/CLAUDE.md`: Commands (one case per flow, pass criterion, pointer to `sim-flow`) · "Generated files" (summary; canon: `generated-assembly.md`, `env-gen` skill) · Conventions (naming, deploy rule, language) · Multi-agent section (leader pointer). Non-obvious UVM facts and RalGen/reg-table behaviour live in `.claude/rules/uvm-architecture.md` / `ral.md`.
- `docs/memory/arch_memory.md`: §0 module/state table · §1 system bring-up checklist · §2 open development gaps · §3 machine and tools. Maintenance rules R1-R9 live in `.claude/rules/maintenance.md`.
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
| Dispatch an agent, take over its report, escalate | `lead-flow` skill |
| Change the multi-agent process | `lead-flow` skill, for approvals §1 — then sync the charter summaries |
| Change or repair a hook | `.claude/rules/hooks.md` |
| Is a dispatched task done or stuck? | `lead-flow` skill "Done, alive or stalled" + `script/env_tools/ops_watch.py` |
| Where does every module stand right now? | `lead-flow` skill "Progress view" (who runs it, when); what the page shows and means: `script/env_tools/progress.py -h` |

Entry format: a dated heading plus the fields of the log's `_template.md` (fw_env_memory and dev: change / reason / impact; debug: status / cases / symptom / root cause / fix / check changed / impact; deliver: status / design-side input / open items). The leader may read all memories; agents cross-reference as needed (review_agent must read dev/debug memories; deliver_agent reads debug memories and features progress). To change a rule: edit the canon first, sync the summaries, then grep the old wording for missed spots (R6); after changing `CLAUDE.md` or anything under `.claude/`, run `/doctor prompt-audit` in an interactive session (read-only report; default scope = CLAUDE.md + `.claude/` rules/skills/agents, pass `docs/` to cover the docs tree) and route its findings through the normal approval.
