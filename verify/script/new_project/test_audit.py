#!/usr/bin/env python3
"""Test of the text checks of `new_project.py audit`: python3 script/new_project/test_audit.py  (prints FAILS: <n>, exit 1 on a failure)

Feeds wrong and right lines to the checks of citations and agent names; a wrong line must be reported, a right one not.
"""
import os
import shutil
import sys
import tempfile

sys.dont_write_bytecode = True
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import new_project as np          # noqa: E402

VERIFY = os.path.dirname(os.path.dirname(HERE))
fails = 0


def check(name, ok, got=""):
    global fails
    print("%-4s %s" % ("ok" if ok else "FAIL", name) + ("" if ok else "  got: %s" % (got,)))
    fails += not ok


def lines(fn, verify, wrong, right):
    for text in wrong:
        got = fn(verify, {"t.md": [text]})
        check("reported: %s" % text, [x for x in got if x[0] == "t.md"], got)
    for text in right:
        got = [x for x in fn(verify, {"t.md": [text]}) if x[0] == "t.md"]
        check("accepted: %s" % text, not got, got)


def write(root, path, text):
    p = os.path.join(root, *path.split("/"))
    os.makedirs(os.path.dirname(p), exist_ok=True)
    with open(p, "w", encoding="utf-8") as f:
        f.write(text)


def citations():
    lines(np._section_ref_errors, VERIFY,
          ["`docs/ops/eda_setup.md`", "see ops §1", ".claude/rules/nope.md", '`docs/framework/approvals.md` "No such section"', "arch §9"],
          ["`docs/framework/eda_setup.md`", '`docs/framework/approvals.md` "RTL access"', "(`docs/framework/doc_map.md`)", "arch §1",
           "`.claude/agents/<x>.md`", ".claude/agents/*.md"])


def agents():
    charter = "---\nname: %s\ndescription: \"x\"\n%s---\n\nText\n"
    table = "# x\n\n## Roles and call rights\n\n| Agent | Invocation |\n|---|---|\n%s\n## Next\n\n| late_agent | x |\n"
    work = tempfile.mkdtemp(prefix="audit_test_")
    try:
        write(work, ".claude/agents/dev_agent.md", charter % ("dev_agent", "skills:\n  - lead-flow\n"))
        write(work, ".claude/agents/debug_agent.md", charter % ("debug_agent", ""))
        write(work, ".claude/agents/json2env_agent.md", charter % ("json2env_agent", ""))
        write(work, ".claude/skills/lead-flow/SKILL.md", table % "| dev_agent, debug_agent | x |\n| json2env_agent | x |\n")
        lines(np._agent_name_errors, work,
              ["ask gone_agent", "json2env rerun", "(dev/debug)", "dev → debug", "dev / debug / json2env_agent"],
              ["dev_agent / debug_agent", "class x extends base_agent;", "{name}_agent", "<mod>_agent", "`docs/memory/dev/debug.md`", "docs/memory/dev/",
               "debug the case", "../sim/json2env_runs/"])
        got = np._agent_name_errors(work, {})
        check("accepted: the charters", not got, got)
        for name, path, text, want in (
                ("name differs from the file", ".claude/agents/debug_agent.md", charter % ("dbg_agent", ""), "not the file name"),
                ("preload of an unknown skill", ".claude/agents/debug_agent.md", charter % ("debug_agent", "skills:\n  - lead-flow\n  - nope\n"), "'nope'"),
                ("charter without a row in the call table", ".claude/agents/late_agent.md", charter % ("late_agent", ""), "has no row")):
            write(work, path, text)
            got = np._agent_name_errors(work, {})
            check("reported: %s" % name, len(got) == 1 and want in got[0][2], got)
            write(work, ".claude/agents/debug_agent.md", charter % ("debug_agent", ""))
    finally:
        shutil.rmtree(work, ignore_errors=True)


citations()
agents()
print("FAILS: %d" % fails)
sys.exit(1 if fails else 0)
