---
name: conv-report
description: Generate the two-flow convergence report (oEDA vs VCS) for the verify environment - which cases passed on which flow and where coverage was collected. Use when asked for a convergence/closed-loop status, a two-flow comparison, or before sign-off of test cases.
---

# Convergence Report (oEDA vs VCS)

Read-only report over the repo-root `sim/` scratch trees. No simulation is run.

## Run it

```bash
python3 ${CLAUDE_SKILL_DIR}/conv_report.py          # all cases
python3 ${CLAUDE_SKILL_DIR}/conv_report.py --case <mod>   # substring filter
python3 ${CLAUDE_SKILL_DIR}/conv_report.py -o conv_report.txt   # + write sim/conv_report.txt
```

The script resolves the repo-root `sim/` from its own location, so it runs from any cwd on any host (paths are plain filesystem, no simulator needed).

## Output columns

| Column | Meaning |
|---|---|
| `case` | every case key of `json/case/*.json`, run or not; runs of a name that is no longer there (renamed or removed case) follow in a separate block and are not counted |
| `oEDA` | status of the case's last oEDA run (the `result.txt` of the newest `sim/uvm_scratch_oeda_*/` invocation dir that ran it) |
| `oEDA-cov` | `yes` if that invocation has a `-covrpt` annotated report (`cov_report_<case>/`) (line/toggle coverage) |
| `VCS` | status of the case in the newest `wsim` invocation dir that ran it (`sim/uvm_scratch_<case\|mod\|group>_<timestamp>_.../result.txt`; run names `<case>_<prefix>_iter<N>` are mapped back to the case) |
| `VCS-cov` | `yes` if that invocation has `comp_<case>/simv.vdb` (`-cm`) |

A status over several iterations is PASS only when every iteration passed, otherwise the first non-PASS status (`FAIL`, `compile_error`, `license_error`, `compile_timeout`, `sim_timeout`, `sim_setup_error`); `-` = the flow has not run the case. `license_error` is an environment blocker, not a test result (ops §3).

A case is **converged** only when it shows PASS in both `oEDA` and `VCS` columns;
the summary line counts those. Functional-coverage closure (`-fm`) is a separate
VCS step and is not in this report (sign-off rules: `verify/.claude/rules/two-flow.md`).

## Notes

- The report never fails (exit 0); empty columns mean that flow has not run the case.
