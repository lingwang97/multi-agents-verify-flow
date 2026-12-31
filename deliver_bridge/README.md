# deliver_bridge

Interface directory between the design engineers and the verification team. The verification side is maintained by deliver_agent (dispatched by the leader).

Transport: the content of this directory is **committed to the repository** - the design side reads it by pulling the repo; `design/` updates are committed by whoever has write access brings them in. The verification side's own delivery log lives in `verify/docs/memory/deliver/` (internal record, not the hand-off material).

- `deliver_status_<mod>_<date>.md`: verification status feedback (per module/subsystem/system: progress, issues found & fixes, design risk items).
- `design_issue_<mod>_<date>.md`: suspected design issues found by verification, filed after the user approved it. One `## I<n> <short title>` section per issue: symptom, expected behaviour with the spec reference, reproduction (case, seed, flow), possible impact, `Status: open (<date>)`; a new issue is a new section or a new dated file. The status reports refer to it.
- `clarify_<mod>_<date>.md`: questions the verification side needs the design side to answer (spec ambiguities, RTL-behaviour confirmations; `verify/docs/framework/approvals.md` "RTL access"). One `## Q<n> <short title>` section per question (context, the question, what verification assumes until answered); the design side answers by appending `Answer (<name>, <date>): ...` lines **under that question's section**, never under another heading. A follow-up question is a new `## Q<n>` section appended at the end of the same file; a new campaign starts a new dated file.
- `design/`: design-doc baseline and updates (placed by the design side); deliver_agent compares consistency and escalates mismatches to the user before proceeding.

Convention: append-only on both sides — never rewrite history; when an issue closes, append a status line to the original file (`open` → `fixed`/`waived` + date); a clarification closes with a status line under its question (`answered` / `withdrawn` + date).
