#!/usr/bin/env python3
"""Regression matrix for path_guard.py - run after every edit of the hook:

    python3 .claude/hooks/test_path_guard.py

A syntax error in the hook is reported here as CRASH. In a session it blocks every
guarded call (hook with `"onFailure": "block"`) or lets every call through (without).
"""
import json
import os
import subprocess
import sys
import tempfile

HOOK_DIR = os.path.dirname(os.path.abspath(__file__))
V = os.path.dirname(os.path.dirname(HOOK_DIR))  # verify/
R = os.path.dirname(V)                          # repo root
ENV = dict({k: v for k, v in os.environ.items() if k != "CLAUDE_CONFIG_DIR"}, CLAUDE_PROJECT_DIR=V)


def _project():
    """Project name as path_guard derives it (answers.json, fallback 'chip')."""
    try:
        with open(os.path.join(V, "script", "new_project", "answers.json"), encoding="utf-8") as f:
            a = json.load(f)
        return ((a.get("applied") or {}).get("project_name") or (a.get("answers") or {}).get("project_name") or "chip").strip()
    except (OSError, ValueError):
        return "chip"
SUB = {"agent_id": "a1", "agent_type": "dev_agent"}
fails = 0


def run(label, expect, tool, ti, sub=False, mode=None, extra=None, raw=None):
    global fails
    d = {"tool_name": tool, "tool_input": ti}
    if sub:
        d.update(SUB)
    if mode:
        d["permission_mode"] = mode
    if extra:
        d.update(extra)
    p = subprocess.run([sys.executable, os.path.join(HOOK_DIR, "path_guard.py")],
                       input=raw if raw is not None else json.dumps(d),
                       stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                       universal_newlines=True, env=ENV, cwd=V)
    if p.returncode not in (0, 2):
        got = "CRASH"
    elif p.returncode == 2:
        got = "deny"
    else:
        got = "ask" if '"ask"' in p.stdout else "allow"
    ok = got == expect
    fails += not ok
    print("%s %-42s expect=%-5s got=%s" % ("PASS" if ok else "FAIL", label, expect, got))


def W(p):
    return {"file_path": p}


def main():
    s = os.path.join(V, "script", "env_tools", "gen_uvm_env.py")
    rm = os.path.join(V, "uvc", "mod_a", "src", "mod_a_ref_model.sv")
    for m, e in [("default", "ask"), ("plan", "ask"), (None, "ask"), ("auto", "deny"),
                 ("acceptEdits", "deny"), ("bypassPermissions", "deny"), ("dontAsk", "deny")]:
        run("sub: edit script/ mode=%s" % m, e, "Edit", W(s), True, m)
    run("sub: CLAUDE.md lowercase", "ask", "Edit", W(os.path.join(V.lower() if os.name == "nt" else V, "claude.md")), True, "default")
    run("sub: .claude/rules mode=auto", "deny", "Write", W(os.path.join(V, ".claude", "rules", "x.md")), True, "auto")
    run("sub: uvm.f", "ask", "Edit", W(os.path.join(V, "tb_top", "filelist", "uvm.f")), True, "default")
    run("sub: top_env.sv", "ask", "Edit", W(os.path.join(V, "env", "top_env.sv")), True, "default")
    run("sub: component/dump_wave.sv", "ask", "Edit", W(os.path.join(V, "tb_top", "component", "dump_wave.sv")), True, "default")
    run("sub: json/module.json", "ask", "Edit", W(os.path.join(V, "json", "module.json")), True, "default")
    run("sub: msys path script/", "ask", "Edit", W("/c" + V[2:].replace("\\", "/") + "/script/sflow/wsim") if V[1] == ":" else W(os.path.join(V, "script", "sflow", "wsim")), True, "default")
    run("sub: relative path script/", "ask", "Edit", W("script/sflow/wsim"), True, "default", {"cwd": V})
    run("sub: notebook in .claude", "ask", "NotebookEdit", {"notebook_path": os.path.join(V, ".claude", "n.ipynb")}, True, "default")
    run("sub: create ref model", "ask", "Write", W(rm), True, "default")
    run("sub: create ref model mode=auto", "deny", "Write", W(rm), True, "auto")
    run("sub: edit ref model mode=auto", "allow", "Edit", W(rm), True, "auto")
    run("sub: uvc driver mode=auto", "allow", "Edit", W(os.path.join(V, "uvc", "mod_a", "src", "mod_a_driver.sv")), True, "auto")
    run("sub: json/case/<mod>.json mode=auto", "allow", "Edit", W(os.path.join(V, "json", "case", "mod_a.json")), True, "auto")
    run("sub: uvm_blk_<mod>.f mode=auto", "allow", "Edit", W(os.path.join(V, "tb_top", "filelist", "uvm_blk_mod_a.f")), True, "auto")
    run("sub: tb_top_<mod>.f mode=auto", "allow", "Edit", W(os.path.join(V, "tb_top", "filelist", "tb_top_mod_a.f")), True, "auto")
    run("sub: uvm_subsys_<ss>.f mode=auto", "allow", "Edit", W(os.path.join(V, "tb_top", "filelist", "uvm_subsys_ss_a.f")), True, "auto")
    run("sub: tb_top_<ss>.f mode=auto", "allow", "Edit", W(os.path.join(V, "tb_top", "filelist", "tb_top_ss_a.f")), True, "auto")
    run("sub: system top tb_top_<project>.f", "ask", "Edit", W(os.path.join(V, "tb_top", "filelist", "tb_top_%s.f" % _project())), True, "default")
    run("sub: env/top_scoreboard.sv", "ask", "Edit", W(os.path.join(V, "env", "top_scoreboard.sv")), True, "default")
    run("sub: env/top_coverage.sv mode=auto", "deny", "Edit", W(os.path.join(V, "env", "top_coverage.sv")), True, "auto")
    run("sub: source list rtl_file_lst.f mode=auto", "deny", "Edit", W(os.path.join(V, "tb_top", "filelist", "rtl_file_lst.f")), True, "auto")
    run("sub: arch_memory mode=auto", "allow", "Edit", W(os.path.join(V, "docs", "memory", "arch_memory.md")), True, "auto")
    run("sub: docs/ops runbook", "ask", "Edit", W(os.path.join(V, "docs", "ops", "multi_agent_ops.md")), True, "default")
    run("sub: docs/ops mode=auto", "deny", "Edit", W(os.path.join(V, "docs", "ops", "eda_setup.md")), True, "auto")
    run("sub: docs/features mode=auto", "allow", "Write", W(os.path.join(V, "docs", "features", "x", "x_features.md")), True, "auto")
    run("sub: deliver_bridge mode=auto", "allow", "Write", W(os.path.join(R, "deliver_bridge", "r.md")), True, "auto")
    run("main: edit script/ mode=auto", "allow", "Edit", W(s), False, "auto")
    run("sub: outside roots", "deny", "Write", W(os.path.join(os.path.dirname(R), "x.txt")), True, "default")
    run("main: outside roots", "deny", "Write", W(os.path.join(os.path.dirname(R), "x.txt")), False, "auto")
    run("main: commit w/o approval", "deny", "Bash", {"command": "git commit -m x"})
    run("main: commit with approval", "allow", "Bash", {"command": "COMMIT_APPROVED=1 git commit -m x"})
    run("sub: commit with approval", "deny", "Bash", {"command": "COMMIT_APPROVED=1 git commit -m x"}, True, "default")
    run("sub: other bash", "allow", "Bash", {"command": "git status"}, True, "auto")
    scope_cases()
    config_dir_cases()
    seen_case()
    run("malformed input", "allow", "", {}, raw="not json")
    dyn_cases()
    rtl_cases()
    print("FAILS: %d" % fails)
    sys.exit(1 if fails else 0)


def scope_cases():
    """review_agent and deliver_agent write only the directories of their charter, in every mode."""
    drv = os.path.join(V, "uvc", "mod_a", "src", "mod_a_driver.sv")
    rv, dl, db = {"agent_type": "review_agent"}, {"agent_type": "deliver_agent"}, os.path.join(R, "deliver_bridge")
    state = os.path.join(os.path.expanduser("~"), ".claude", "projects", "p", "m.md")
    for m in ("default", "auto"):
        run("review: own report mode=%s" % m, "allow", "Write", W(os.path.join(V, "docs", "review", "r.md")), True, m, rv)
        run("review: uvc driver mode=%s" % m, "deny", "Edit", W(drv), True, m, rv)
        run("review: script/ mode=%s" % m, "deny", "Edit", W(os.path.join(V, "script", "x.py")), True, m, rv)
        run("deliver: status report mode=%s" % m, "allow", "Write", W(os.path.join(db, "deliver_status_m_d.md")), True, m, dl)
        run("deliver: own log mode=%s" % m, "allow", "Edit", W(os.path.join(V, "docs", "memory", "deliver", "m.md")), True, m, dl)
        run("deliver: design/ mode=%s" % m, "deny", "Edit", W(os.path.join(db, "design", "spec.md")), True, m, dl)
        run("deliver: uvc driver mode=%s" % m, "deny", "Edit", W(drv), True, m, dl)
    run("review: look-alike dir docs/review_x", "deny", "Write", W(os.path.join(V, "docs", "review_x", "r.md")), True, "auto", rv)
    run("review: ../ out of docs/review", "deny", "Write", W(os.path.join(V, "docs", "review", "..", "ops", "x.md")), True, "auto", rv)
    run("review: relative path", "allow", "Write", W("docs/review/r.md"), True, "auto", dict(rv, cwd=V))
    run("review: deliver_bridge", "deny", "Write", W(os.path.join(db, "r.md")), True, "auto", rv)
    run("review: session state", "allow", "Write", W(state), True, "auto", rv)
    run("deliver: other agent's log", "deny", "Edit", W(os.path.join(V, "docs", "memory", "debug", "m.md")), True, "auto", dl)
    run("debug: uvc driver (no scope)", "allow", "Edit", W(drv), True, "auto", {"agent_type": "debug_agent"})


def config_dir_cases():
    """The session state follows CLAUDE_CONFIG_DIR."""
    global ENV
    cfg = os.path.join(os.path.dirname(R), "pg_cfg")
    home_state = os.path.join(os.path.expanduser("~"), ".claude", "projects", "m.md")
    saved = ENV
    ENV = {k: v for k, v in ENV.items() if k != "CLAUDE_CONFIG_DIR"}
    try:
        run("config dir unset: ~/.claude/projects", "allow", "Write", W(home_state))
        run("config dir unset: other place", "deny", "Write", W(os.path.join(cfg, "projects", "m.md")))
        ENV = dict(ENV, CLAUDE_CONFIG_DIR=cfg)
        run("config dir set: its projects/", "allow", "Write", W(os.path.join(cfg, "projects", "m.md")))
        run("config dir set: its settings", "deny", "Write", W(os.path.join(cfg, "settings.json")))
        run("config dir set: ~/.claude/projects", "deny", "Write", W(home_state))
    finally:
        ENV = saved


def seen_case():
    """`new_project.py check` leaves the mark the check reads; other commands do not."""
    global fails
    with tempfile.TemporaryDirectory() as d:
        proj, mark = os.path.join(d, "verify"), os.path.join(d, "sim", ".path_guard_seen")
        os.makedirs(proj)
        got = []
        for cmd in ("git status", "python3 script/new_project/new_project.py status",
                    "cd x && python3 script/new_project/new_project.py check --hooks"):
            subprocess.run([sys.executable, os.path.join(HOOK_DIR, "path_guard.py")], cwd=proj, universal_newlines=True,
                           input=json.dumps({"tool_name": "Bash", "tool_input": {"command": cmd}}),
                           env=dict(os.environ, CLAUDE_PROJECT_DIR=proj))
            got.append(os.path.isfile(mark))
        ok = got == [False, False, True]
        fails += not ok
        print("%s %-42s got=%s" % ("PASS" if ok else "FAIL", "mark for new_project.py check", got))


def dyn_cases():
    """Project-derived SOT names come from answers.json at runtime - throw-away project."""
    global ENV
    import shutil
    import tempfile
    tmp = tempfile.mkdtemp(prefix="pg_dyn_")
    proj = os.path.join(tmp, "verify")
    os.makedirs(os.path.join(proj, "script", "new_project"))
    saved = ENV
    ENV = dict(os.environ, CLAUDE_PROJECT_DIR=proj)

    def answers(name):
        with open(os.path.join(proj, "script", "new_project", "answers.json"), "w") as f:
            json.dump({"answers": {}, "applied": {"project_name": name}}, f)
    try:
        answers("foo7")
        run("dyn: seq/foo7_sequence_lib.sv", "ask", "Edit", W(os.path.join(proj, "seq", "foo7_sequence_lib.sv")), True, "default")
        run("dyn: tb_top_foo7 top", "ask", "Write", W(os.path.join(proj, "tb_top", "tb_top", "tb_top_foo7.sv")), True, "default")
        run("dyn: other project's lib not gated", "allow", "Edit", W(os.path.join(proj, "seq", "bar_sequence_lib.sv")), True, "default")
        answers("")
        chip_lib = os.path.join(proj, "seq", "ch" + "ip_sequence_lib.sv")  # fallback literal, not a rewrite target
        run("dyn: no name -> chip fallback gated", "ask", "Edit", W(chip_lib), True, "default")
        run("dyn: no name, foo7 not gated", "allow", "Edit", W(os.path.join(proj, "seq", "foo7_sequence_lib.sv")), True, "default")
        os.remove(os.path.join(proj, "script", "new_project", "answers.json"))
        run("dyn: missing answers -> chip fallback", "ask", "Edit", W(chip_lib), True, "default")
    finally:
        ENV = saved
        shutil.rmtree(tmp, ignore_errors=True)


def rtl_cases():
    """RTL-access gate, on a throw-away project (answers.json + grants) - the real tree is untouched."""
    global ENV
    import shutil
    import tempfile
    tmp = tempfile.mkdtemp(prefix="pg_rtl_")
    proj = os.path.join(tmp, "verify")
    os.makedirs(os.path.join(proj, "script", "new_project"))
    os.makedirs(os.path.join(proj, ".claude", "state"))
    os.makedirs(os.path.join(tmp, "design", "rtl", "ip_a"))
    rtl = os.path.join(tmp, "design", "rtl", "ip_a", "ip_a.v")
    other = os.path.join(tmp, "design", "rtl", "spi.v")
    saved = ENV
    ENV = dict(os.environ, CLAUDE_PROJECT_DIR=proj)

    def answers(spec):
        with open(os.path.join(proj, "script", "new_project", "answers.json"), "w") as f:
            json.dump({"answers": {"design_root": "design", "spec_dir": spec}, "applied": {}}, f)

    def grants(g):
        with open(os.path.join(proj, ".claude", "state", "rtl_access.json"), "w") as f:
            json.dump({"grants": g}, f)
    try:
        answers("none")
        grants([])
        run("rtl: pre-research, sub Read RTL", "allow", "Read", W(rtl), True, "auto")
        answers("docs/spec")
        run("rtl: doc mode, sub Read RTL, no grant", "deny", "Read", W(rtl), True, "auto")
        run("rtl: doc mode, main session Read RTL", "allow", "Read", W(rtl), False, "auto")
        run("rtl: doc mode, sub Read verify file", "allow", "Read", W(os.path.join(proj, "CLAUDE.md")), True, "auto")
        run("rtl: doc mode, sub Grep in design root", "deny", "Grep", {"pattern": "x", "path": os.path.join(tmp, "design")}, True, "auto")
        run("rtl: doc mode, sub Grep repo root (above)", "deny", "Grep", {"pattern": "x", "path": tmp}, True, "auto")
        run("rtl: doc mode, sub Grep verify/", "allow", "Grep", {"pattern": "x", "path": proj}, True, "auto")
        run("rtl: doc mode, sub Glob abs pattern in RTL", "deny", "Glob", {"pattern": os.path.join(tmp, "design", "**", "*.v"), "path": proj}, True, "auto")
        grants([{"task": "T1", "agent": "dev_agent", "paths": ["design/rtl/ip_a/**"], "category": "gray-box", "reason": "r"}])
        run("rtl: granted agent, granted path", "allow", "Read", W(rtl), True, "auto")
        run("rtl: granted agent, other path", "deny", "Read", W(other), True, "auto")
        run("rtl: granted path, other agent", "deny", "Read", W(rtl), True, "auto", {"agent_type": "review_agent"})
        grants([{"task": "T2", "agent": "*", "paths": ["design/rtl/spi.v"], "category": "spec-ambiguity", "reason": "r"}])
        run("rtl: wildcard agent, exact file", "allow", "Read", W(other), True, "auto", {"agent_type": "debug_agent"})
    finally:
        ENV = saved
        shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    main()
