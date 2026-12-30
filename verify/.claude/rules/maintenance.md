---
paths:
  - "CLAUDE.md"
  - ".claude/agents/**"
  - ".claude/hooks/**"
  - ".claude/rules/**"
  - ".claude/skills/**/SKILL.md"
  - ".claude/skills/**/*.py"
  - ".claude/skills/new-project/**"
  - "docs/framework/doc_map.md"
  - "docs/memory/fw_env_memory.md"
  - "script/env_tools/**"
  - "script/new_project/**"
  - "script/sflow/**"
  - "script/utils/**"
  - "script/file_manage.sh"
---

# Maintenance rules (R1-R9)

Framework maintenance policy. Project state - module table, bring-up checklist, open gaps, machine record - stays in `docs/memory/arch_memory.md`; these rules govern how documents, generators and the project registry are kept in sync. They load when a framework file is opened: `CLAUDE.md`, `.claude/`, the doc map, the framework log or the tools under `script/` (not the environment config). Project records (`docs/memory/arch_memory.md`, `docs/modules/`, `docs/features/`, the agent logs), case JSON, the reference files of the skills and the other files of `docs/framework/` do not load them - agents and people read those during their work; read this file yourself before you change one of them.

### Criteria for a framework change

Weigh every proposal against these four and name the trade-off:

- **Efficient**: does it load only for whoever needs it, when they need it? No text that changes no decision.
- **Accurate**: one home per fact, a trigger that does not depend on somebody remembering it, wording checked against the code.
- **Extensible**: does a new module, agent or project need no edit of it?
- **Maintainable**: how many places does the next change touch, and does a check (audit, hook, test) find a missed one?

Where an instruction belongs: others must know it -> shared file (`CLAUDE.md`; a procedure only some need: a file it points to, like `docs/framework/approvals.md`); it holds when a file is opened -> rule; it starts with a task or has several readers -> skill; one agent needs it every time -> its charter.

### R1. Instruction files stay module-agnostic
- **Rule:** no instruction file (CLAUDE.md, `.claude/rules/`, `.claude/agents/`, the skills) names the chip's modules - examples use `<mod>` / `<case>`. The add-test-case script reads the valid modules from `json/module.json` and detects block-level support from the block base files, so adding or removing a module needs no instruction-file edit.
- **Why:** a hard-coded module list goes stale on any rename (the script then rejects the module), and a bootstrapped chip would inherit the previous chip's module names in every instruction file.
- **Check:** `python3 .claude/skills/add-test-case/add_test_case.py --module <new> ...` is accepted right after `--guvc`; `grep` for the module names over the instruction files finds nothing.

### R2. Adding or removing a module or subsystem → update the state documents
- **Rule:** in the same change, update the module table in arch_memory §0, the open-gap list in §2 and `docs/modules/<mod>.md` (create it for a new module when DUT facts exist; remove it with the module). A subsystem add/remove changes the module table's level column the same way (the subsystem's name and members), and `--prune` must be run when one is removed.
- **Why:** these hold the per-module state every agent reads first; stale rows mislead tooling and people.
- **Automatic reminder:** the `arch_memory_check.sh` hook (triggers and state: `.claude/rules/hooks.md`) injects a once-per-state reminder when the module-defining files change: the main session edits after the user confirms, json2env_agent / spec2json_agent sync within their approved dispatch.
- **Procedure:** `env-gen` skill "Add or remove a module or subsystem".
- **Check:** re-verify arch §2 whenever RAL, adapters, block-level flow, subsystem level or the generated case JSON change.

### R3. Prefer the skill over hand-writing leaf test cases
- New leaf tests/seqs/JSON entries are scaffolded with the add-test-case skill, then the `body()` TODO is filled in - canon CLAUDE.md "Test cases"; usage, naming (`--function <fp>_block` style) and `--macro-opt` behaviour live in the skill, the classes and JSON keys in `.claude/skills/env-dev/test-case.md`; per-module naming conventions in `docs/modules/<mod>.md`. dev_agent enforces this (charter).

### R4. Edit `script/`, then deploy
- Canon: CLAUDE.md Conventions + `.claude/rules/flow-scripts.md`. `script/` is the source of truth; the deployed copies (`sim/wsim*`, `tb_top/scripts/`, `utils/`) are refreshed only by rerunning `script/file_manage.sh`.
- **New script:** where it goes and its line in the overview: `script/README` "Where a new file goes" (`new_project.py audit` checks both).

### R5. The generator merges, it never replaces hand work
- **Rule:** after the first run the generated files are developed in the project. `gen_uvm_env.py` keeps its last output in `.gen_base/` and merges only the difference to its new output into the existing files; an overlap is left as `<file>.gen-new`. A new generated file goes through the same path: write it with `write_new` into the staging tree, never straight into the environment. Canon: `.claude/rules/generated-assembly.md` (file classes, templates) and the `env-gen` skill (running the generator).
- **Scope of a framework change:** what is wrong or weak in the generic code. Text a project has to add for its own design is no template defect.
- **History (framework lifts):** the **framework repo's** `fw_env_memory.md` and its git log (R6) - a project's `fw_env_memory.md` starts at its bootstrap and holds none of it.

### R6. Documentation governance: canonical homes, summary+link, citation sweeps
- **Rule:** every fact class has ONE canonical home; other docs keep a short summary plus a pointer, never a full restatement. The canonical map - the home of every fact class - is `docs/framework/doc_map.md`; keep it there, not a second list here. Rule/doc change history is the **framework repo's** git log - a project's log starts at its bootstrap, so history questions route to the framework repository (arch_memory keeps only a Last-updated date).
- **Promotion:** per-agent logs (`fw_env_memory`, `dev/`, `debug/`, `deliver/`, taskboard) record *what happened*; a stable fact distilled from a log is **promoted** into `docs/modules/<mod>.md` and the log entry marked "promoted" — never copy canon into logs.
- **Carried vs project files:** a carried file (`manifest.txt` class `carry`) never points into the content of a reset or state file - a fw_env entry, a deployment record, a taskboard row: in a project those files start fresh and the pointer dangles. Point at the canon instead.
- **Anchors:** arch_memory holds only project state; renumbering it requires a grep-guided citation sweep over every `arch §N` reference in every spelling (e.g. `arch_memory.md` §N, "§0 ... and §N"). When a policy changes: edit the canonical home first, then sync the summaries.
- **Why:** a policy restated in several files needs synchronized edits on every change, and §-number references drift when sections move.
- **Check:** before editing a rule, find its canonical home via the doc map; grep the old wording afterwards to catch missed summaries. `new_project.py audit` fails on a reference to something that does not exist: `arch §N`, a quoted section name behind a file or § reference, a `.md` path under `.claude/` or `docs/framework/`, and the retired `ops` section numbers; and on an agent name without a charter or written short (`<name>_agent` in full everywhere). Cite a section by file and quoted name; only `arch_memory` keeps numbers.

### R7. New project values are registered in `script/new_project/vars.json`
- **Rule:** any new value a project must define (a `flow_env.sh` setting, a top-level config knob, a filelist the user fills, an identity token in docs) is added to `vars.json` in the same change, with its `stage` (project → `/new-project`, verification → `/new-verification`), target, prompt, validation and deferrability; files a new chip must carry or reset go into `manifest.txt`.
- **Why:** `/new-project` interviews exactly what the registry lists - an unregistered value is silently skipped and the new project inherits the old chip's value.
- **Check:** `python3 script/new_project/new_project.py audit --tests` before committing any framework change (every `test_*.py` under `.claude/` and `script/` passes, every tracked file classified in `manifest.txt`, no module names in carried text, every carried `.md` in the doc map, every `flow_env.sh` variable / config key registered, every occurrence of a registered value inside its rewrite files; bootstrap refuses to run while it fails). For bigger changes also bootstrap into a scratch dir under `sim/`, `new_project.py set/apply/check`, `--guvc` one module, one oEDA smoke.

### R8. A framework change that existing projects must finish by hand gets an `Existing projects:` line
- **Rule:** when a framework change needs a hand step in projects bootstrapped earlier - a template change the generator cannot merge by itself (a file split, renamed or moved), an edit to a reset or state file (arch_memory, taskboard), a one-time sync conflict - its `docs/memory/fw_env_memory.md` entry carries one line starting exactly `- Existing projects:` that names the action.
- **Why:** a project's fw_env is reset at bootstrap, so neither sync nor `--guvc` carries these steps; `new_project.py resync` prints every such line of the framework entries new since the project's base commit as a `hand migration` NOTE (new-project `sync.md`, step 7).
- **Check:** before committing, every fw_env entry whose Impact mentions projects already bootstrapped has the tagged line, on a line of its own (`new_project.py audit` fails on the tag inside a line - resync would never print it - and on a commit or work tree that changes `arch_memory.md` without such a line naming the arch_memory edit).

### R9. Skill commands
- **Rule:** a skill's SKILL.md calls its scripts as `python3 ${CLAUDE_SKILL_DIR}/<script>.py`. `${CLAUDE_SKILL_DIR}` is substituted only in SKILL.md: charters, manuals and other files read as plain files use the repo-relative path (`python3 .claude/skills/<skill>/<script>.py`).
- **Why:** the scripts are mode 644 in git, so a bare path is not executable on Linux; in a file read with Read the variable stays a literal string.
- **Check:** `grep -rn 'CLAUDE_SKILL_DIR' .claude` hits only SKILL.md files, each preceded by `python3`, and this rule file.
