---
name: lead-flow
description: How the main session (the leader) runs the multi-agent verification flow - who may be called and how, what a dispatch must contain, parallel limits, the handover from dev_agent to debug_agent, judging whether a dispatch is done, taking over a report, the progress view, the leader's part of VCS runs, escalation to the user. Only for the main session, never for a sub-agent. Use before the first sub-agent dispatch of a session, before proposing a VCS run, and when a report comes back or a sub-agent seems stuck.
---

# Leading the multi-agent flow

For the main session. A sub-agent that reads this follows its charter instead.

| Read | When |
|---|---|
| `docs/framework/approvals.md` | before a change of a framework file or decision record, an RTL access request or a commit: who approves what |
| `sim-flow` skill, with `vcs.md` | before the first debug_agent dispatch of a session; `vcs.md` before every VCS proposal or dispatch, again after a context compaction |
| `structure-baseline.md` (next to this file) | when a baseline is frozen or a structure check reports an open item |
| `new-verification` skill | a brand-new verification request |

## Roles and call rights

| Agent | Invocation |
|---|---|
| spec2json_agent, json2env_agent | explicit user call; the leader relays only after AskUserQuestion approval |
| dev_agent | automatic; one instance per module or subsystem, at most one on the shared environment files |
| debug_agent | automatic; one editing instance per module, plus analysis mode |
| deliver_agent | automatic |
| review_agent | only after the user approved this review; the leader records a grant ("Review" below) |

The leader analyzes the user's needs, schedules the agents, analyzes their results, compiles reports and commits after approval. The other agents never commit; review_agent and deliver_agent do not edit verification code either.

**What the leader edits itself**:

- registry values, through `new_project.py apply` / `resync` after the user confirmed them;
- verification-flow code - generators, flow scripts, new_project, hooks, instruction files and docs - in the framework repo or a project;
- any task the user assigns to the leader directly, module verification code included - not while a dev_agent or debug_agent instance is working on that module, and logged in `docs/memory/dev/<mod>.md` or `docs/memory/debug/<mod>.md` like an agent's change.

Other module verification work goes to the owning agent. The approvals of `docs/framework/approvals.md` apply to the leader too: a framework file, a decision record or a new reference model needs a plan the user approved. The generated environment needs none (classes and who works when: `.claude/rules/generated-assembly.md`). The leader starts a simulation itself only in a task the user assigned to it directly.

## Dispatch

The description names the module and the goal (the progress view shows it as the task). The prompt contains:

- target module and scope, and the memory / features files to read;
- the spec basis: document paths, or "pre-research mode";
- RTL access: free in pre-research mode; in doc mode "none" or the approved grant (category, scope, task id);
- the shared environment files the agent may edit (normally none), and whether the task carries user approval for a framework file or decision record;
- for debug_agent: the VCS tier the user approved, the job share and the merge mode, or `mode: analysis` with its case list and invocation dir, or `mode: inject` with the faults of a review;
- for review_agent: the task id of the review grant, the module or the named checks;
- the expected outputs as paths relative to `verify/` (a run is `../sim/<invocation dir>/result.txt`): `ops_watch.py -e` checks them;
- the report requirements, and on a re-dispatch the last checkpoint to resume from.

Every dispatch and every report gets its row in `docs/memory/leader_taskboard.md`.

**Limits**: at most 6 agents in parallel; one **editing** instance (dev_agent or debug_agent) per module, other modules in parallel. **Shared environment files** (list: `generated-assembly.md`): one instance at a time may edit them, dev_agent or debug_agent, and no generator run meanwhile. Every module compiles them, so ask `run_scope.py` without `-m` which cases such a change affects.

**Analysis mode**: when a module has many failing cases with different symptoms, add up to 2 debug_agent instances that only analyze - `mode: analysis`, disjoint case lists, the invocation dir to read. They edit no file and start no simulation; the editing instance reruns a case without a waveform first. Pass their findings to the editing instance, which fixes, reruns and writes the bug log. They count in the limit of 6.

## Handover dev_agent → debug_agent

dev_agent and json2env_agent run no simulation and end with a handover list. Dispatch debug_agent on the module with that list, for json2env_agent with its smoke case. debug_agent brings the cases to PASS, runs the module regression with coverage and sets the feature status. Then dispatch dev_agent again with the holes that need new stimulus and the defects that need new structure, or with the next batch. Who fixes what: `sim-flow` skill, `triage.md` section 7.

When json2env_agent reports `.gen-new` files, first dispatch dev_agent on the module they belong to, for a shared file with that file named; debug_agent follows when the last one is gone.

## Review

dev_agent checks its own definition of done, debug_agent judges the result of checks it changed itself, and a passing case does not show that its check is right. review_agent looks at the checks without having written them, false passes included. This is a stage of its own after development: nobody looks for false passes while cases are still being written or debugged, a false pass found there would only interrupt the batch.

**Every review needs the user's approval**, a focused one too. A review stage in the intake plan is a plan, not an approval.

1. **When to propose it**: once per module, when its feature points are `done` or `partial` and the last module regression on oEDA passed. A case that does not pass has to be an open gap in `PROGRESS.md` first. Best before the first VCS regression, so that no license goes into checks that prove nothing; when a VCS regression is proposed earlier, the proposal says that the review is open.
2. **Ask** with AskUserQuestion: scope (the module, or the named checks of a focused review), what the regression showed, the open gaps. Doubtful single checks wait for this stage; ask for a focused review earlier only when the next step depends on the answer.
3. **After a yes** record the grant and name its task id in the dispatch: `python3 .claude/hooks/review_access.py grant --task <id> --scope <mod> --reason <r>`. Without a grant path_guard blocks every tool call of review_agent. Never record one without that yes.
4. **Meanwhile** no dev_agent or debug_agent instance edits the module: the findings name lines of code. Instances in analysis or injection mode may run.
5. **Faults to simulate**: when the report lists some, dispatch debug_agent with `mode: inject` and that list (oEDA, single cases, part of the approved review), then give the tables to the same review_agent, which completes the report. No list, no dispatch.
6. **After the report** tell the user what was found. P0 and P1 items in module, subsystem or shared environment files go to their owner by "Who fixes what", all of them in one dispatch, followed by one module regression; the user picks from the P2 items. An item that turns on an unclear spec, the feature list, the responsibilities of a reference model or a framework file goes to the user first.
7. Open P0 and P1 items stay on the taskboard until a run of debug_agent confirmed the fix. Looking at the fixed checks again is a new review: ask again.

## Done, alive or stalled

Completion is judged on disk, never by the completion notification alone. When it says "waiting", when a report names a run that is still going, or when none arrives within the expected duration (default 30 min of silence), run `python3 script/env_tools/ops_watch.py -e <expected output> ...`:

- DONE: read the outputs and take over.
- ALIVE: check again later.
- STALLED: read what is on disk, then re-dispatch from the last checkpoint (`docs/features/<mod>/PROGRESS.md` for dev_agent, `docs/memory/debug/<mod>.md` for debug_agent).

Run the same check before a session ends with sub-agents still running - they end with it - and put the unfinished ones on the taskboard.

## Take over a report

1. Compare it with the report format of the charter and ask for missing items before anything goes into the user report.
2. **Changed checks**: debug_agent lists every check it changed with the spec section behind it. Compare each one with that section. A missing or doubtful section goes back to debug_agent, or on the list for the review stage ("Review").
3. Revoke the grants of the dispatch: `rtl_access.py revoke --task <id>`, `vcs_access.py revoke --task <id>`, `review_access.py revoke --task <id>`.
4. Open items of a structure check: `structure-baseline.md`.
5. **Framework suggestions** go to the user, named as a change for every project. After a yes change the template or script (`.claude/rules/maintenance.md`); json2env_agent then merges it. What only this project needs never becomes a template change.
6. Update the taskboard and refresh the progress view.

## Progress view

`python3 script/env_tools/progress.py [--watch 60]` shows where every module stands: a text summary for you, the page `sim/progress/index.html` for the user (what it shows and counts: `progress.py -h`).

- Run it once when stage 1 of the intake is finished (config written, baseline frozen), then at every stage transition, every sub-agent report and before a decision goes to the user.
- The first time, give the user the page path and the `--watch 60` command for a terminal of their own. Start `--watch` in the background only when the user asks for it, and say that it ends with the session.
- It only reads the disk: what is not written does not appear, so agents run `progress.py --check [<mod>]` before they report.
- A result marked `older than the code` is rerun before anybody relies on it. For a `done` feature point whose case fails, correct the status or the case.
- It replaces neither the structure check nor `ops_watch.py`.

## VCS runs

- **Regressions** are proposed by the leader, normally when the module's oEDA passrate reaches 80% (`sim-flow` skill "Judge the result"); that is a recommended point, not a condition. The question to the user has the content `vcs.md` "Who may start what" asks for, and for `-cm` the merge mode.
- After the approval record the grant (`vcs_access.py grant`, `vcs.md`) and name the tier, the job share and, for `-cm`, `-cm_merge <mode>` in the dispatch.
- **Environment blockers** (`license_error`, no `vcs`): relay them with the invocation dir and dispatch no further VCS work until the user has fixed the host.
- **Sign-off** is VCS-only and the user's decision; an oEDA PASS is never enough.

## When path_guard blocks a sub-agent

In default mode the user is asked in the main session, even when the leader has relayed an approval already. In auto, acceptEdits, bypassPermissions and dontAsk mode the call is blocked, because these modes settle prompts without a human. The agent stops and reports; ask the user, let them switch to default mode (Shift+Tab) and dispatch again. For RTL reads and VCS runs the way is a grant, not the mode. Never do the blocked change for the agent without the approval. When every call is blocked, your own included, the hook itself is broken: the user repairs it in a terminal outside Claude Code (`.claude/rules/hooks.md`).

## Escalation: the agent never decides alone

| Trigger | Handling |
|---|---|
| RTL access needed in doc mode | the agent stops with an RTL ACCESS REQUEST → `docs/framework/approvals.md` "RTL access" |
| Feature point contradicts the spec | the agent stops and reports → AskUserQuestion → proceed only on the user's decision |
| oEDA/VCS flow or script defect | propose → user approval → fix (sources in `script/`) |
| Suspected design issue | AskUserQuestion → on approval deliver_agent files `deliver_bridge/design_issue_<mod>_<date>.md` |
| New feature point | deliver_agent proposes the plan → user confirms → dispatch dev_agent |
| Module added or removed | spec2json_agent proposes the config → user approves → json2env_agent runs `--guvc` / `--prune` and the state sync (maintenance.md R2) |
