# VCS runs

Canonical home of who may start which VCS run and how it is executed. `SKILL.md` (which cases, seeds, waiting, judging) applies too.

## Who may start what

debug_agent runs `wsim`, the leader schedules it:

| Tier | Runs | Decision |
|---|---|---|
| auto | single cases or a short list (`-c`), at any passrate, for one of these reasons: confirmation of a case that passes on oEDA, or again after a change that affects it; `-fsdb` reproduction of a VCS-only failure; a case oEDA cannot run or judge (complex constraints, SVA, a construct Verilator rejects); a suspected behaviour difference between the simulators | debug_agent runs it and reports the reason and the result afterwards |
| proposed | module regression `-m <mod>`, `-smoke`, `-stage1`; also a `-c` list or a series of single cases that covers more than half of the module | the user approves the leader's proposal. Recommended from an oEDA passrate of 80% (pre-sim cases); earlier only with the current passrate and the reason in the proposal |
| confirm | `-stage2`, `-full`, coverage (`-cm`), gate/post-layout (`-l gate`, `-l post`), DPO | the user confirms every run; for `-cm` of a module or group also the merge mode, below |

- A proposal names what changed since the last VCS regression, why a `-c` list is not enough and how many cases run.
- An approval covers one regression: failures are rerun as a `-c` list, another regression is proposed again.
- A run the user asks for directly is approved by that request, at any passrate; the execution rules still apply.
- oEDA stays the first choice for everything without one of the reasons above.
- **Grant**: after the approval the leader records the run for the dispatch - `python3 .claude/hooks/vcs_access.py grant --task <id> --run "wsim -m <mod> -cm -cm_merge <mode>" --reason "<approval>"` - and removes it when the report is back (`revoke --task <id>`; it expires after 24 hours). Without a matching grant path_guard blocks debug_agent's runs of the tiers proposed and confirm. The grant fixes target, level, `-cm` with its mode and `-dpo`; it also covers `-c` reruns of cases of its target. It does not count: one approval stays one regression.
- After a block: propose the run in the report. Never split it into single cases, start it from a script file or hide it in a variable.

## Execution

- At most `WSIM_AGENT_VCS_MAX_JOBS` (`script/sflow/flow_env.sh`) concurrent `wsim` invocations across all agents - the leader gives each dispatch its share - and at most one regression (`-m`, `-smoke`, `-stage1`, `-stage2`, `-full`) at a time. `wsim` runs the cases of a group in parallel itself: through LSF when enabled, else at most `WSIM_LOCAL_MAX_JOBS` / `-j <N>` jobs.
- Start it in the background with `-timeout <seconds>`, so a license queue cannot hang the agent.
- `license_error` in `result.txt`, `vcs` not on PATH or another host-setup failure is an environment blocker, not a test result: stop the VCS work of this dispatch - no retry, no loop - and report it with the invocation dir. The leader relays it to the user (fix: `docs/ops/eda_setup.md`, then a Claude Code restart).
- No `vcs` on the host: write the `wsim` command list into the report; the user runs it into the same `sim/`.
- Every case is compiled on its own. `wsim` prints how many compiles `-share_comp` would save: use it while developing, for a list or regression of cases with the same macros (`comp_<case>/shared_with` names the shared compile). Sharing stays inside one invocation, so no compile is older than the run. A sign-off regression runs without it until the user has compared both ways on this project - same results, same coverage.

## Coverage (`-cm`)

Functional coverage (covergroups) and the SVA with their covers (ASSERT column) converge on VCS only. A case takes part when its `codecoverage` is `"true"`. A `-c` run collects without merging; a module or group run merges per compiled design into `cov_<design>/` (`merged.vdb`, `urgReport/`, `merge_list.txt`): only cases whose runs all passed, the excluded ones are listed. A `urg` problem is a warning and never changes the pass rate.

**Merge mode.** `urg` can drop data, without failing, when it merges cases of one design whose macros change the design. Macros that only the verification code uses do no harm, and the name of a macro does not tell which kind it is.

1. Before the run is proposed, the leader lists the configurations: `./wsim -m <mod> -cm -cm_merge list` (compiles and runs nothing). One configuration per design: nothing to ask.
2. Several: show the user the list and ask, in the question that confirms the run, for
   - `modules` - one report, merged by module definition;
   - `split` - one report per configuration (`cov_<design>.cfg<N>/`), no single total;
   - `all` - one plain report, it can be incomplete.
3. The dispatch carries the answer as `-cm_merge <mode>`. Never choose for the user; `wsim` stops before the first compile when the option is missing.

First collection of a module, or a new VCS version: recommend `all`, then run `python3 script/env_tools/cov_merge_check.py -d <invocation dir>` on it. It compares the merge modes on the same databases and names the macros that change the merged design; its result is the reason for the mode recommended next time. A coverage number goes into a report with its mode.

## Convergence

A case has converged when it passes on both flows: `python3 .claude/skills/conv-report/conv_report.py`. Before a sign-off, go through `.claude/rules/oeda-verilator.md` "Limits of the oEDA flow": what oEDA never checked must have run on VCS, and check the derived register width once the real register table is in use (`.claude/rules/ral.md`).
