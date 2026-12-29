# debug memory: <module>

Per-module debug log of debug_agent. One file per module (`<mod>.md`), copy-created from this template. Entry format:

## <YYYY-MM-DD> <one-line bug title>
- Status: <open | fixed>
- Cases: <failing case names>
- Symptom:
- Root cause:
- Fix:
- Check changed: <no | what is now expected - spec: <document and section>>
- Impact:

`Check changed` is `no` unless the fix changed what is checked (scoreboard, reference model, assertion or its oEDA twin, coverage bin); then it names the new expectation and, behind `spec:`, the section that asks for it.

Checkpoint lines (one per finished sub-step - regression, fix round, VCS confirmation; ops §2) are list items of the form `- <YYYY-MM-DD HH:MM> [<oeda|vcs|cov>] <what was finished, with the invocation dir>`, kept under a `## Checkpoints` heading at the top of the file. `script/env_tools/progress.py` reads the `Status`, `Cases` and `Check changed` lines (case names as in the feature list; their latest results stand next to the bug) and the checkpoints.
