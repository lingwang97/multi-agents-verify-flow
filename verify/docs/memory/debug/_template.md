# debug memory: <module>

Per-module debug log of debug_agent. One file per module (`<mod>.md`), copy-created from this template. Entry format:

## <YYYY-MM-DD> <one-line bug title>
- Status: <open | fixed>
- Cases: <failing case names>
- Symptom:
- Root cause:
- Fix:
- Impact:

Checkpoint lines (one per finished sub-step - regression, fix round, VCS confirmation; ops §2) are list items of the form `- <YYYY-MM-DD HH:MM> [<oeda|vcs|cov>] <what was finished, with the invocation dir>`, kept under a `## Checkpoints` heading at the top of the file. `script/env_tools/progress.py` reads the `Status` and `Cases` lines (case names as in the feature list; their latest results stand next to the bug) and the checkpoints.
