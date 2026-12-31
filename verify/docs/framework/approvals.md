# Approvals and RTL access

What needs the user's approval and how to get it. A sub-agent cannot ask the user during its run: it stops and puts the request into its report, the leader asks. Read `.claude/rules/maintenance.md` before you change this file.

## Who approves what

| Change or action | Approval |
|---|---|
| the environment: files of the own module or subsystem, the shared files the dispatch names | none (classes and lists: `.claude/rules/generated-assembly.md` "File classes") |
| `docs/features/`, `docs/review/`, the agent logs under `docs/memory/`, reports in `deliver_bridge/` | none; two shared records have limits, see below |
| framework files with their deployed copies, records of the user's decisions (the two protected classes) | the user approves a change plan first: files, what changes, why |
| a new reference model, or other responsibilities of an existing one | the user approves its plan first (`env-dev` skill "Reference model"); no hook checks this |
| reading the design RTL in doc mode | a grant per dispatch, "RTL access" below |
| a review by review_agent | the user, each time; the leader records a grant (`.claude/skills/lead-flow/SKILL.md` "Review") |
| a VCS run | by tier: `.claude/skills/sim-flow/vcs.md` "Who may start what" |
| a commit | always the user: the leader presents the impact analysis and commits with the `COMMIT_APPROVED=1` prefix after the approval; sub-agents never commit |

- **Already approved by their own confirmation**: registry values the leader writes with `new_project.py apply` after the user confirmed the summary table (`/new-project`, and the register-table and design-input steps of `/new-verification`), and a newer framework taken over with `new_project.py resync` after the user confirmed its dry-run table (`/new-project sync`).
- path_guard asks or blocks when a sub-agent writes a protected file with Write/Edit (`.claude/rules/hooks.md`); writes from Bash are not checked, the rule applies to them all the same.
- An improvement of the framework goes into the report as a framework suggestion.

## Shared records

- `docs/modules/<mod>.md`: own module only, stable facts that the module log (`docs/memory/dev|debug/<mod>.md`) already supports. In doc mode a behaviour seen in the RTL goes in only after the user or the design side confirmed it.
- `docs/structure/plan.json`: items of the own module only, written when the user has confirmed the feature list and before the component is developed. An addition the structure check finds later is the user's decision (`.claude/skills/lead-flow/structure-baseline.md`): an agent never plans its own deviation afterwards. Use Edit, not Write - parallel dev instances share the file. review_agent checks new items against the confirmed features.

## RTL access

The mode comes from the intake's `spec_dir` (`/new-verification` step 1):

- **Pre-research mode** (`spec_dir` none or unset): the reference RTL under the design root is the basis, agents read it freely.
- **Doc mode** (`spec_dir` is a document directory): verification is black-box, agents do not read the design RTL. Three reasons allow a request:
  - **spec ambiguity**: a behaviour the documents allow to read two ways;
  - **suspected issue**: a contradictory spec, or a failure whose cause points into the DUT;
  - **gray-box verification**: internal signals or state - bound internal SVA, internal FSM coverage, hierarchical probes.

The procedure in doc mode:

1. **Request** - the agent stops and puts an RTL ACCESS REQUEST into its report: category, the exact question, the smallest file or module scope, how the answer will be used, and the way without RTL (asking the design side).
2. **Approval** - the leader asks with AskUserQuestion: approve (the scope may be narrowed) / reject / ask the design side instead (deliver_agent through `deliver_bridge/`). After a yes it records a grant for that one dispatch - `python3 .claude/hooks/rtl_access.py grant --agent <agent> --path <scope> --category <c> --reason <r> --task <id>` - names it in the task prompt and gives it a taskboard row.
3. **Use** - expected behaviour still comes from the specification. What the RTL shows may resolve an ambiguity or localize a problem, but a resolved ambiguity becomes a spec clarification that the user or the design side confirms (sent through deliver_agent); RTL behaviour is never copied into a reference model or a scoreboard expectation.
4. **Record** - the agent logs reason, scope and findings in its module log; a gray-box feature point carries the method tag `gray-box (RTL access approved <date>)` in `docs/features/<mod>/`.
5. **Revoke** - when the report is back the leader removes the grant: `rtl_access.py revoke --task <id>`.

path_guard blocks a sub-agent's Read/Grep/Glob of the design root, or a search rooted above it, without a matching grant; reads from Bash are not checked. The structural design scan of the intake (stage 2b) reads no RTL behaviour and needs no grant.
