# progress: <module>

Progress record of one module (`docs/features/<mod>/PROGRESS.md`), copy-created from this template. The four section headings are fixed - `script/env_tools/progress.py` reads them; keep a section and write `- none` when it is empty.

## Checkpoints
One line per finished sub-step, written when it finishes (ops §2). Stage tag: `feat`, `uvc`, `ref`, `tests`, `oeda`, `vcs`, `cov` or `review`.
- <YYYY-MM-DD HH:MM> [<stage>] <what was finished, with the invocation dir or file when there is one>

## Reference model
- Assessment: <needed | not needed> - <rationale>
- Plan: <none | submitted YYYY-MM-DD | approved YYYY-MM-DD>
- Status: <not started | in development | integrated>

## Waiting for user
Every decision the work is waiting for; the line is removed when the answer arrived.
- <YYYY-MM-DD> <what must be decided or approved>

## Open gaps
Every value, mode or check known to be untested (`docs/features/README.md`); removed only when covered.
- <FPxx> <what is not tested>
