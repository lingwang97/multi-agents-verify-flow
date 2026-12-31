#!/usr/bin/env python3
"""Regression matrix for path_guard.py - run after every edit of the hook:

    python3 .claude/hooks/test_path_guard.py

A syntax error in the hook is reported here as CRASH. In a session it blocks every
guarded call (hook with `"onFailure": "block"`) or lets every call through (without).
"""
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time

HOOK_DIR = os.path.dirname(os.path.abspath(__file__))
V = os.path.dirname(os.path.dirname(HOOK_DIR))  # verify/
R = os.path.dirname(V)                          # repo root
ENV = dict({k: v for k, v in os.environ.items() if k != "CLAUDE_CONFIG_DIR"}, CLAUDE_PROJECT_DIR=V)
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
    for m, e in [("default", "ask"), ("plan", "ask"), (None, "ask"), ("auto", "deny"),
                 ("acceptEdits", "deny"), ("bypassPermissions", "deny"), ("dontAsk", "deny")]:
        run("sub: edit script/ mode=%s" % m, e, "Edit", W(s), True, m)
    run("sub: CLAUDE.md lowercase", "ask", "Edit", W(os.path.join(V.lower() if os.name == "nt" else V, "claude.md")), True, "default")
    run("sub: .claude/rules mode=auto", "deny", "Write", W(os.path.join(V, ".claude", "rules", "x.md")), True, "auto")
    run("sub: msys path script/", "ask", "Edit", W("/c" + V[2:].replace("\\", "/") + "/script/sflow/wsim") if V[1] == ":" else W(os.path.join(V, "script", "sflow", "wsim")), True, "default")
    run("sub: relative path script/", "ask", "Edit", W("script/sflow/wsim"), True, "default", {"cwd": V})
    run("sub: notebook in .claude", "ask", "NotebookEdit", {"notebook_path": os.path.join(V, ".claude", "n.ipynb")}, True, "default")
    run("sub: deliver_bridge mode=auto", "allow", "Write", W(os.path.join(R, "deliver_bridge", "r.md")), True, "auto")
    run("main: edit script/ mode=auto", "allow", "Edit", W(s), False, "auto")
    run("sub: outside roots", "deny", "Write", W(os.path.join(os.path.dirname(R), "x.txt")), True, "default")
    run("main: outside roots", "deny", "Write", W(os.path.join(os.path.dirname(R), "x.txt")), False, "auto")
    run("main: commit w/o approval", "deny", "Bash", {"command": "git commit -m x"})
    run("main: commit with approval", "allow", "Bash", {"command": "COMMIT_APPROVED=1 git commit -m x"})
    run("sub: commit with approval", "deny", "Bash", {"command": "COMMIT_APPROVED=1 git commit -m x"}, True, "default")
    run("sub: other bash", "allow", "Bash", {"command": "git status"}, True, "auto")
    scope_cases()
    review_cases()
    config_dir_cases()
    seen_case()
    run("malformed input", "allow", "", {}, raw="not json")
    class_cases()
    rtl_cases()
    vcs_cases()
    print("FAILS: %d" % fails)
    sys.exit(1 if fails else 0)


def review_grant(proj, left=60):
    """A review grant that runs out in `left` seconds, in a throw-away project."""
    os.makedirs(os.path.join(proj, ".claude", "state"), exist_ok=True)
    with open(os.path.join(proj, ".claude", "state", "review_access.json"), "w") as f:
        json.dump({"grants": [{"task": "R1", "scope": "ma", "reason": "r", "until": time.time() + left}]}, f)


def scope_cases():
    """review_agent and deliver_agent write only the directories of their charter, in every mode."""
    global ENV
    saved, tmp = ENV, tempfile.mkdtemp(prefix="pg_scope_")
    ENV = dict(ENV, CLAUDE_PROJECT_DIR=os.path.join(tmp, "verify"))
    try:
        review_grant(os.path.join(tmp, "verify"))
        write_scopes(os.path.join(tmp, "verify"), tmp)
    finally:
        ENV = saved
        shutil.rmtree(tmp, ignore_errors=True)


def review_cases():
    """review_agent does nothing without a grant; nobody else is affected and only the main session records one."""
    global ENV, fails
    saved, tmp = ENV, tempfile.mkdtemp(prefix="pg_review_")
    proj = os.path.join(tmp, "verify")
    ENV = dict(ENV, CLAUDE_PROJECT_DIR=proj)
    os.makedirs(os.path.join(proj, ".claude", "hooks"))
    calls = [("Read", W(os.path.join(proj, "CLAUDE.md"))), ("Grep", {"pattern": "x", "path": proj}), ("Glob", {"pattern": "**/*.sv", "path": proj}),
             ("Bash", {"command": "git status"}), ("Write", W(os.path.join(proj, "docs", "review", "r.md")))]
    rv = {"agent_type": "review_agent"}

    def every(label, expect, sub=True, agent=rv):
        for tool, ti in calls:
            run("review: %s, %s" % (label, tool), expect, tool, ti, sub, "auto", agent if sub else None)
    try:
        every("no grant", "deny")
        every("no grant, debug_agent", "allow", agent={"agent_type": "debug_agent"})
        every("no grant, main session", "allow", sub=False)
        review_grant(proj)
        every("grant", "allow")
        run("review: sub-agent records a grant", "deny", "Bash",
            {"command": "python3 .claude/hooks/review_access.py grant --task x --scope ma --reason y"}, True, "auto", rv)
        review_grant(proj, -1)
        every("expired grant", "deny")
        # the helper itself, on a copy: its state file belongs to the project it lies in
        tool = shutil.copy(os.path.join(HOOK_DIR, "review_access.py"), os.path.join(proj, ".claude", "hooks"))
        for args, expect in ((["grant", "--task", "T1", "--scope", "ma", "--reason", "r"], "allow"), (["revoke", "--task", "T0"], "allow"),
                             (["revoke", "--task", "T1"], "deny")):
            rc = subprocess.run([sys.executable, tool] + args, stdout=subprocess.PIPE).returncode
            fails += rc != 0
            run("review: after review_access.py %s" % " ".join(args[:3]), expect, *calls[0], sub=True, mode="auto", extra=rv)
    finally:
        ENV = saved
        shutil.rmtree(tmp, ignore_errors=True)


def write_scopes(V, R):
    drv = os.path.join(V, "uvc", "mod_a", "src", "mod_a_driver.sv")
    rv, dl, db = {"agent_type": "review_agent"}, {"agent_type": "deliver_agent"}, os.path.join(R, "deliver_bridge")
    state = os.path.join(os.path.expanduser("~"), ".claude", "projects", "p", "m.md")
    for m in ("default", "auto"):
        run("review_agent: own report mode=%s" % m, "allow", "Write", W(os.path.join(V, "docs", "review", "r.md")), True, m, rv)
        run("review_agent: uvc driver mode=%s" % m, "deny", "Edit", W(drv), True, m, rv)
        run("review_agent: script/ mode=%s" % m, "deny", "Edit", W(os.path.join(V, "script", "x.py")), True, m, rv)
        run("deliver_agent: status report mode=%s" % m, "allow", "Write", W(os.path.join(db, "deliver_status_m_d.md")), True, m, dl)
        run("deliver_agent: own log mode=%s" % m, "allow", "Edit", W(os.path.join(V, "docs", "memory", "deliver", "m.md")), True, m, dl)
        run("deliver_agent: design/ mode=%s" % m, "deny", "Edit", W(os.path.join(db, "design", "spec.md")), True, m, dl)
        run("deliver_agent: uvc driver mode=%s" % m, "deny", "Edit", W(drv), True, m, dl)
    run("review_agent: look-alike dir docs/review_x", "deny", "Write", W(os.path.join(V, "docs", "review_x", "r.md")), True, "auto", rv)
    run("review_agent: ../ out of docs/review", "deny", "Write", W(os.path.join(V, "docs", "review", "..", "framework", "x.md")), True, "auto", rv)
    run("review_agent: relative path", "allow", "Write", W("docs/review/r.md"), True, "auto", dict(rv, cwd=V))
    run("review_agent: deliver_bridge", "deny", "Write", W(os.path.join(db, "r.md")), True, "auto", rv)
    run("review_agent: session state", "allow", "Write", W(state), True, "auto", rv)
    run("deliver_agent: other agent's log", "deny", "Edit", W(os.path.join(V, "docs", "memory", "debug", "m.md")), True, "auto", dl)
    run("debug_agent: uvc driver (no scope)", "allow", "Edit", W(drv), True, "auto", {"agent_type": "debug_agent"})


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


# the generated environment and the project records: developed by the agents, never intercepted
FREE = """uvc/mod_a/src/mod_a_driver.sv uvc/mod_a/src/mod_a_ref_model.sv uvc/mod_a/env/mod_a_pkg.sv uvc/mod_a/script/uvm.f
env/top_env.sv env/top_vseqr.sv env/top_pkg.sv env/top_if.sv env/top_if_pc.sv env/top_scoreboard.sv env/top_coverage.sv
test/base_test.sv test/mod_a_test.sv seq/base_seq.sv seq/x_sequence_lib.sv seq/mod_a_seq.sv seq/sys_init_seq.sv seq/exit_chk_seq.sv
json/module.json json/case/mod_a.json intf/mod_a_if_conn.sv intf/top_if_conn.sv
tb_top/tb_top/tb_top_x.sv tb_top/component/dump_wave.sv tb_top/component/vif_declare.sv tb_top/macro/tb_define.sv tb_top/macro/rtl_define.f
tb_top/config/xprop.cfg tb_top/filelist/uvm.f tb_top/filelist/tb_top_x.f tb_top/filelist/uvm_blk_mod_a.f tb_top/filelist/uvm_subsys_ss_a.f
tb_top/filelist/rtl_file_lst.f tb_top/filelist/include.f docs/memory/arch_memory.md docs/memory/debug/mod_a.md docs/modules/mod_a.md
docs/features/mod_a/mod_a_features.md docs/reports/r.md docs/structure/plan.json""".split()
# framework files, their deployed copies and the records of the user's decisions
GATED = """script/uvm_env_config_template.json script/sflow/flow_env.sh .claude/agents/dev_agent.md docs/framework/eda_setup.md
utils/global_pkg.sv tb_top/scripts/Makefile docs/structure/baseline/facts.txt docs/structure/accepted.json
../sim/wsim ../sim/wsim_oeda""".split()


def class_cases():
    """Every file class of .claude/rules/generated-assembly.md; the framework's files come from manifest.txt."""
    carried = []
    with open(os.path.join(V, "script", "new_project", "manifest.txt"), encoding="utf-8") as f:
        for w in (l.split() for l in f):
            if w[:1] == ["carry"]:
                p = w[1].replace("**", "new_file")
                carried.append(p[len("verify/"):] if p.startswith("verify/") else "../" + p)
    for f in FREE:
        run("dev_agent: %s" % f, "allow", "Write", W(os.path.join(V, *f.split("/"))), True, "auto")
    for f in GATED + [f for f in carried if not f.startswith("../.git")]:
        run("dev_agent: %s" % f, "deny", "Write", W(os.path.join(V, *f.split("/"))), True, "auto")
    run("dev_agent: docs template, default mode", "ask", "Edit", W(os.path.join(V, "docs", "memory", "dev", "_template.md")), True, "default")
    run("main: CLAUDE.md", "allow", "Edit", W(os.path.join(V, "CLAUDE.md")), False, "auto")


def rtl_cases():
    """RTL-access gate, on a throw-away project (answers.json + grants) - the real tree is untouched."""
    global ENV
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
        run("rtl: granted path, other agent", "deny", "Read", W(rtl), True, "auto", {"agent_type": "deliver_agent"})
        grants([{"task": "T2", "agent": "*", "paths": ["design/rtl/spi.v"], "category": "spec-ambiguity", "reason": "r"}])
        run("rtl: wildcard agent, exact file", "allow", "Read", W(other), True, "auto", {"agent_type": "debug_agent"})
    finally:
        ENV = saved
        shutil.rmtree(tmp, ignore_errors=True)


def vcs_cases():
    """Simulation runs of sub-agents, on a throw-away project (case JSON + grants)."""
    global ENV, fails
    sys.path.insert(0, HOOK_DIR)
    import vcs_access
    tmp = tempfile.mkdtemp(prefix="pg_vcs_")
    proj = os.path.join(tmp, "verify")
    os.makedirs(os.path.join(proj, "json", "case"))
    os.makedirs(os.path.join(proj, ".claude", "state"))
    for mod in ("ma", "mb"):
        with open(os.path.join(proj, "json", "case", mod + ".json"), "w") as f:
            json.dump({"tests": dict([("%s_t%d" % (mod, i), {}) for i in range(4)] + [(mod + "_g", {"gate_only": "true"}), ("#off", {})])}, f)
    saved = ENV
    ENV = dict(os.environ, CLAUDE_PROJECT_DIR=proj)
    dbg = {"agent_type": "debug_agent"}

    def grants(*runs, **kw):
        with open(os.path.join(proj, ".claude", "state", "vcs_access.json"), "w") as f:
            json.dump({"grants": [{"task": "T", "run": r, "reason": "r", "until": time.time() + kw.get("left", 60)} for r in runs]}, f)

    def d(expect, cmd, agent=dbg, mode="auto"):
        run("%s: %s" % (agent["agent_type"][:5] if agent else "main", cmd.replace("\n", "~")[:60]), expect, "Bash", {"command": cmd}, bool(agent), mode, agent)
    try:
        # who may simulate
        review_grant(proj)
        for a in ("dev_agent", "json2env_agent", "review_agent", "general-purpose"):
            d("deny", "cd ../sim && ./wsim_oeda -c ma_t0", {"agent_type": a})
            d("deny", "cd ../sim && ./wsim -c ma_t0", {"agent_type": a}, "default")
        dev = {"agent_type": "dev_agent"}
        for c in ("./wsim_oeda -h", "./wsim_oeda --help", "grep -n wsim ../sim/wsim", "ls ../sim/uvm_scratch_oeda_ma/", "cat script/sflow/wsim_oeda | head",
                  "echo 'run ./wsim -m ma'", "cat >> log.md <<'EOF'\n./wsim -m ma\nEOF\ngit status", "git log # ./wsim -m ma",
                  "bash script/file_manage.sh", "python3 script/env_tools/run_scope.py -m ma"):
            d("allow", c, dev)
        d("allow", "./wsim -m ma", None)
        # debug_agent without a grant
        grants()
        for c in ("./wsim_oeda -m ma -covrpt", "./wsim_oeda -full", "./wsim -c ma_t0", "./wsim -c ma_t0,ma_t1 -fsdb -timeout 600", "./wsim -h",
                  "./wsim -m ma -cm -cm_merge list", "./wsim -c ma_t0 -l rtl -tag full", "./wsim -c ma_t0 -l RTL", "tail ../sim/wsim.log; ./wsim -c mb_t3 +MODE=-m",
                  "for c in ma_t0 ma_t1; do ./wsim -c $c; done", "echo './wsim -m ma' >> proposal.md"):
            d("allow", c)
        for c in ("./wsim -m ma", "./wsim -smoke", "./wsim -stage1", "./wsim -stage2", "./wsim -full", "./wsim -c ma_t0 -cm", "./wsim -c ma_t0 -l gate",
                  "./wsim --level post -c ma_t0", "./wsim -c ma_t0 -dpo learn", "./wsim -c ma_t0,ma_t1,ma_t2",
                  "cd ../sim && ./wsim -m ma -timeout 60 > r.log 2>&1 &", "nohup ./wsim -m ma &", "timeout -s KILL 600 ./wsim -m ma", "nice -n 5 ../sim/wsim -m ma",
                  "FOO=1 ./wsim -m ma", "bash -c 'cd ../sim; ./wsim -m ma'", "bash ../sim/wsim -m ma", "out=$(./wsim -m ma)", 'echo "$(./wsim -m ma)"',
                  "if ./wsim -m ma; then echo ok; fi", "(cd ../sim; ./wsim -m ma)", "./wsim \\\n  -m ma", "bash <<EOF\n./wsim -m ma\nEOF",
                  "./wsim -c ma_t0; ./wsim -m ma", "./wsim -c ma_t0 $OPTS", "for m in ma mb; do ./wsim -m $m; done", "echo ma | xargs -I{} ./wsim -m {}",
                  "eval ./wsim -m ma", 'cat <<EOF > x\nfoo\nEOF\n./wsim "-m" "ma"'):
            d("deny", c)
        # with a grant
        grants("wsim -m ma")
        for e, c in (("allow", "cd ../sim && ./wsim -m ma -timeout 3600 -j 4 -tag r1"), ("allow", "./wsim -c ma_t0,ma_t1,ma_t2"), ("deny", "./wsim -m mb"),
                     ("deny", "./wsim -m ma -cm -cm_merge all"), ("deny", "./wsim -m ma -l gate"), ("deny", "./wsim -full"), ("deny", "./wsim -c mb_t0,mb_t1,mb_t2"),
                     ("deny", "./wsim -m ma; ./wsim -m mb")):
            d(e, c)
        d("deny", "./wsim -m ma", dev)
        grants("./wsim -m ma -cm -cm_merge split")
        for e, c in (("allow", "./wsim -cm_merge split -cm -m ma"), ("allow", "./wsim -m ma -cm"), ("allow", "./wsim -c ma_t1 -cm"), ("deny", "./wsim -c mb_t1 -cm"),
                     ("deny", "./wsim -m ma -cm -cm_merge all")):
            d(e, c)
        grants("wsim -smoke -l gate", "wsim -c mb_t0,mb_t1 -dpo learn")
        for e, c in (("allow", "./wsim -l gate -smoke"), ("allow", "./wsim -l gate -c ma_g"), ("deny", "./wsim -smoke"), ("deny", "./wsim -l post -smoke"),
                     ("allow", "./wsim -c mb_t1 -dpo learn"), ("deny", "./wsim -c mb_t2 -dpo learn"), ("deny", "./wsim -c mb_t1 -dpo apply")):
            d(e, c)
        grants("wsim -m ma", left=-1)
        d("deny", "./wsim -m ma")
        # sub-agents record no grants
        d("deny", "python3 .claude/hooks/vcs_access.py grant --task x --run 'wsim -m ma' --reason y")
        d("deny", "cd /x && python3 -B .claude/hooks/rtl_access.py grant --agent '*' --path hdl --category gray-box --reason y --task x")
        d("allow", "python3 .claude/hooks/vcs_access.py list")
        d("allow", "python3 .claude/hooks/vcs_access.py grant --task x --run 'wsim -m ma' --reason y", None)
    finally:
        ENV = saved
        shutil.rmtree(tmp, ignore_errors=True)
    # the option list of vcs_access.py against the option parser of wsim
    with open(os.path.join(V, "script", "sflow", "wsim"), encoding="utf-8") as f:
        parser = f.read().split('case "$1" in', 1)[1].split("\n    esac", 1)[0]
    script = set()
    for m in re.finditer(r"^\s*(-[^\s)]*)\)\n(.*?);;", parser, re.M | re.S):
        if re.search(r"^\s*shift\b", m.group(2), re.M):
            script |= set(m.group(1).split("|"))
    ok = len(script) > 20 and script == set(vcs_access.VALUE_OPTS)
    fails += not ok
    print("%s %-42s %s" % ("PASS" if ok else "FAIL", "wsim options with a value", sorted(script ^ set(vcs_access.VALUE_OPTS))))


if __name__ == "__main__":
    main()
