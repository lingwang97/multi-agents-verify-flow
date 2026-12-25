# features: <module>

Feature list of one module (`docs/features/<mod>/<mod>_features.md`), copy-created from this template. One row per feature point. The column names and their order are fixed - `script/env_tools/progress.py` reads this table, and `progress.py --check <mod>` reports a row it cannot read.

| ID | Feature point | Method | Status | Cases | Evidence |
|---|---|---|---|---|---|
| FP01 | <what the DUT must do, one sentence> | <property assertion / uvm_component check / reference model / directed testcase / random cases> | proposed | - | - |

- **Status** starts with one of `proposed`, `confirmed`, `in-dev`, `partial`, `done` (meaning and the evidence rule: `docs/features/README.md`). `partial` continues with what is missing: `partial - narrow transfers never sent`.
- **Cases**: the case names that check the point (without the module prefix is fine, `*` is a wildcard), `-` while there is none. The progress page shows their latest results next to the point.
- **Evidence**: for `done`, the path that shows the planned coverage hit (a `cov_report_<case>/` dir, a cov_gaps report, a VCS coverage report); `-` otherwise.
