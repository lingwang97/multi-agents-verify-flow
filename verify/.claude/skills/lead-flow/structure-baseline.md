# Structure baseline (canonical home)

The environment structure the user confirmed with the partition is frozen in `docs/structure/baseline/`; the checkpoints below compare the real tree against it. Tool: `script/env_tools/envdiag.py`. What the baseline holds, how differences are classified, the marks in the views, exit codes and JSON schemas: `envdiag.py -h`. The full command of each check stands with the agent that runs it.

| When | Who | Check | Open result |
|---|---|---|---|
| config written after the partition decision | spec2json_agent | `--freeze docs/structure/baseline` with the user's confirmation as `--note` | - |
| after every `--guvc` | json2env_agent | `--compare`, view in `docs/structure/current`, logged | exit 2 (DRIFT) stops the task and goes to the user |
| completion gate of a module | dev_agent | `--compare ... --scope <mod> --strict`, logged | exit 2 (drift) or 3 (unplanned additions, planned items not found, manual checks) goes to the user |
| after a fix in a UVC component | debug_agent | the same | an addition of its own fix is taken back and handed to dev_agent; the rest as above |
| every review | review_agent | `--compare`, read-only (no `-o` / `--log`) | graded items of the review report |

- **Planned additions** are recorded before they are built: dev_agent adds the items of its module to `docs/structure/plan.json` when the feature list is confirmed (`docs/framework/approvals.md` "Shared records"), spec2json_agent puts them into the baseline overlay. What a check finds afterwards is the user's decision.
- **Resolution** is a user decision per item: plan it, accept it, confirm it (manual check), remove it / fix the tree, or re-baseline. The leader records it in `docs/structure/CHANGELOG.md`, and an accepted or confirmed item in `accepted.json` too.
- **Re-baseline** (`--freeze ... --rebaseline`; the old one moves to `history/`) after a config or partition change, or a framework sync that changed the templates (the check notes a changed generator hash).
- `baseline/` records a decision of the user and is protected (path_guard). It is not deliver_agent's design-document baseline.
