# Document map

The home of every fact class of this tree. Look here when you do not know which file holds a fact or where a new one belongs; other documents may keep a summary and a pointer, never a full restatement (`.claude/rules/maintenance.md` R6). `new_project.py audit` reads the table "Documents": every framework `.md` needs its path in the first column. `docs/framework/` holds the framework's own documents, the same in every project; the generated UVM environment is not described there, project facts go into the other directories of `docs/`.

## Documents

| File | Owner | Content (canonical level) |
|---|---|---|
| `verify/README.md` | people | quick start for engineers (setup, run, flow diagrams, checkpoints) - summary + pointers only, no canon |
| `verify/CLAUDE.md` | whole project (loaded every session) | overview, the basic commands, pass criterion, conventions (naming, deploy rule, languages), hard rails of the multi-agent flow; summary of the file classes |
| `.claude/rules/*.md` | whole project (path-scoped, load when matching files are opened) | **canon of Verilator/OPEN_EDA coding rules and dual-track property mechanism** (`oeda-verilator.md`), UVM conventions of the generated code (UVC pattern, handles, phases, DUT/interface wiring; `uvm-architecture.md`), RAL/reg-table flow behaviour (`ral.md`), criteria for a framework change and maintenance rules R1-R9 (`maintenance.md`), flow settings/deploy/script gotchas (`flow-scripts.md`), filelist conventions (`filelists.md`); **the file classes: who changes what, when the user is asked** and template editing (`generated-assembly.md`), what the hooks enforce and record (`hooks.md`) |
| `docs/framework/approvals.md` | whole project | **approvals**: who approves what, limits of the shared records, the RTL access procedure |
| `docs/framework/doc_map.md` | whole project | this map |
| `docs/framework/eda_setup.md` | environment | Linux machine setup for both flows - oEDA toolchain, VCS/Verdi host (PATH, licenses, site init/modules), agent environment, pitfalls (carried; the project's own machine record is arch_memory §3) |
| `docs/memory/arch_memory.md` | whole project (spec2json_agent and json2env_agent update the module rows, R2; `/new-project` records §3) | **project state only**: architecture/module table §0, system bring-up §1, open gaps §2, machine and tools §3 (header TOC; framework policy lives in `.claude/rules/maintenance.md` and the `sim-flow` skill) |
| `docs/modules/<mod>.md` | cross-agent | **per-module DUT-knowledge canon**; stable facts distilled from process logs are promoted here per R6 |
| `docs/memory/fw_env_memory.md` | leader, json2env_agent | environment framework change log |
| `docs/memory/dev/<mod>.md` | dev_agent | module development log (copy-create from `dev/_template.md`) |
| `docs/memory/debug/<mod>.md` | debug_agent | issue & fix log (copy-create from `debug/_template.md`) |
| `docs/memory/deliver/<mod>.md` | deliver_agent | delivery log (copy-create from `deliver/_template.md`) |
| `docs/memory/leader_taskboard.md` | leader | task board (updated on every dispatch/recall) |
| `docs/features/<mod>/`, `docs/features/README.md`, `docs/features/_features_template.md`, `docs/features/_PROGRESS_template.md` | dev_agent; debug_agent sets `partial` / `done` and adds open gaps | feature list (`proposed` status requires user confirmation) + PROGRESS; the two templates fix the formats the progress view reads |
| `docs/review/` | review_agent | review report archive |
| `.claude/agents/*.md` | each agent | charter: role/flow/inline constraints/report format (enforcement subset of the canons) |
| `.claude/skills/` (lead-flow, env-gen, env-dev, sim-flow, false-pass, add-test-case, conv-report, new-verification, new-project) | skills | **canon of leading the flow** (`lead-flow`: roles, dispatch, handover, completion, escalation in `SKILL.md`; `structure-baseline.md`), **canon of running and judging simulations, passrate definition** (`sim-flow`: `SKILL.md`, `oeda.md`, `vcs.md`, `triage.md`), **canon of generating the environment** (`env-gen`: `SKILL.md`, config keys `config.md`), **canon of developing the environment** (`env-dev`: components, reference model, definition of done in `SKILL.md`; `test-case.md` with the JSON keys; `structure.md` for system top, subsystem level and toggles), **canon of judging whether a pass proves anything** (`false-pass`), ops manuals, the new-chip setup (its sync procedure: `new-project/sync.md`) and **the intake canon** (`new-verification`) (open gaps: arch_memory §2) |
| `script/new_project/` | leader | new-chip bootstrap: `manifest.txt` (carry/reset/regen/state/exclude classification of every tracked file), `vars.json` (registry of every project value), `new_project.py` (+ `scan`: design-source suggestions, `check --lint`; `audit`: framework self-check - manifest/module-name/doc-map/registry coverage; `resync`: pull a newer framework into a project) and `bootstrap.sh`, `answers.json` (this project's recorded values) |
| `docs/structure/` (`baseline/`, `current/`, `history/`, `CHANGELOG.md`, `plan.json`, `accepted.json`) | spec2json_agent (freeze), dev_agent (`plan.json` items, DoD check), json2env_agent / debug_agent / review_agent (check), leader (resolution, `accepted.json`) | structure baseline: frozen env structure of the partition decision + checkpoint diffs (rules: `.claude/skills/lead-flow/structure-baseline.md`; tool `script/env_tools/envdiag.py --freeze/--compare`) (project state, never carried) |
| `docs/features/sys_function_splits.md` | spec2json_agent | level-partition plan + per-level env-structure diagrams embedded from `docs/structure/baseline/` (project state: generated per project by stage 1, never carried by the framework) |
| `docs/reports/` | reports | verification campaign reports (`report_template.md` outline + conventions; one per campaign, append-only; leader compiles from agent outputs) |
| `deliver_bridge/README.md` | interface | design↔verification directory conventions |

## Not obvious from the table

| Question | Look at |
|---|---|
| Change the framework or a generator template | `.claude/rules/generated-assembly.md` "Editing the templates", `.claude/rules/flow-scripts.md`, `.claude/rules/maintenance.md` R4-R8; log in `docs/memory/fw_env_memory.md` |
| Dual-track properties, coverage per flow | `.claude/rules/oeda-verilator.md` with `.claude/skills/sim-flow/oeda.md` and `.claude/skills/sim-flow/vcs.md` "Coverage" |
| Is a dispatched task done or stuck? | `lead-flow` skill "Done, alive or stalled", `script/env_tools/ops_watch.py` |
| Where does every module stand? | `script/env_tools/progress.py -h`; who runs it and when: `lead-flow` skill "Progress view" |
| Change how the agents work together | `lead-flow` skill, for approvals `docs/framework/approvals.md`; then sync the charters |

## Logs

An entry is a dated heading plus the fields of the log's `_template.md` (`fw_env_memory.md` and `dev/`: change / reason / impact; `debug/`: status / cases / symptom / root cause / fix / check changed / impact; `deliver/`: status / design-side input / open items). The leader may read all logs; review_agent must read the logs in `dev/` and `debug/`, deliver_agent the logs in `debug/` and the feature progress.

After a change of `CLAUDE.md`, `.claude/` or the framework documents under `docs/`, run `/doctor prompt-audit` in an interactive session (a read-only report; name `docs/` to cover it too) and take its findings through the normal approval.
