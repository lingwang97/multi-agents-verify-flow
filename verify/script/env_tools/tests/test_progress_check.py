#!/usr/bin/env python3
"""Test of the false-pass checks of progress.py: python3 script/env_tools/tests/test_progress_check.py  (prints FAILS: <n>, exit 1 on a failure)

Builds a small checkout with results of both flows in a temporary directory and compares what `progress.py --check`
reports with what is wrong there: a passed case that compared nothing, an assertion whose failure is no UVM error.
Runs no simulation. `new_project.py audit --tests` runs it together with the other test_*.py files.
"""
import contextlib
import io
import json
import os
import re
import shutil
import sys
import tempfile

sys.dont_write_bytecode = True
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
import progress                      # noqa: E402

FEATS = "# features: aa\n\n| ID | Feature point | Method | Status | Cases | Evidence |\n|---|---|---|---|---|---|\n%s"
PROG = ("# progress: aa\n\n## Checkpoints\n- none\n\n## Reference model\n- Assessment: not needed - simple\n- Plan: none\n- Status: not started\n\n"
        "## Waiting for user\n- none\n\n## Open gaps\n- FP05 the rest\n")
LINE = "UVM_INFO aa_scoreboard.sv(40) @ 900: uvm_test_top.%s [aa_scoreboard] checked %d items\n"
fails = 0


def check(name, ok, got=""):
    global fails
    print("%-4s %s" % ("ok" if ok else "FAIL", name) + ("" if ok else "  got: %s" % (got,)))
    fails += not ok


class Tree:
    def __init__(self, root):
        self.root = root
        cases = ["aa_%s_block_test" % c for c in ("good", "blind", "old", "sva", "mixed", "fixed", "vcs", "fail")] + ["aa_ss_test"]
        self.write("verify/script/uvm_env_config_template.json", json.dumps({"project_name": "chip", "modules": [{"name": "aa", "has_tb_top": True}]}))
        self.write("verify/json/case/aa.json", json.dumps({"tests": {c: {"UVM_TESTNAME": c, "iteration": "1"} for c in cases}}))
        self.write("verify/docs/features/aa/PROGRESS.md", PROG)

    def write(self, path, text):
        p = os.path.join(self.root, *path.split("/"))
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, "w", encoding="utf-8") as f:
            f.write(text)

    def run(self, stamp, results, oeda=True):
        """one invocation dir. results: [(case, status, [comparisons per scoreboard] or None), ...], one entry per iteration"""
        d = "sim/uvm_scratch_%saa_2026_12_31_%s" % ("oeda_" if oeda else "", stamp)
        lines, seen = [], {}
        for case, state, counts in results:
            n = seen[case] = seen.get(case, 0) + 1
            lines.append("%s\t\t%s\tseed=%d" % (case, state, n) if oeda else "%s_aa_iter%d\t\t%s" % (case, n, state))
            log = "".join(LINE % ("env_%d" % i, c) for i, c in enumerate(counts)) if counts is not None else "no scoreboard line\n"
            self.write("%s/sim_%s_%s/sim.log" % (d, case if oeda else case + "_aa", "iter%d" % n + ("" if oeda else "_rtl")),
                       log + "--- UVM Report Summary ---\nUVM_ERROR :    0\nUVM_FATAL :    0\n")
        self.write(d + "/result.txt", "\n".join(lines) + "\npass rate is: 100%\n")
        t = 1800000000 + int(stamp.replace("_", ""))              # the later stamp is the newer result
        os.utime(os.path.join(self.root, *(d + "/result.txt").split("/")), (t, t))

    def features(self, *rows):
        self.write("verify/docs/features/aa/aa_features.md", FEATS % "".join("| %s | x | %s | %s | %s | sim/cov |\n" % r for r in rows))

    def findings(self):
        out, argv = io.StringIO(), sys.argv
        sys.argv = ["progress.py", "--root", self.root, "--check", "aa"]
        try:
            with contextlib.redirect_stdout(out):
                rc = progress.main()
        finally:
            sys.argv = argv
        return rc, out.getvalue()


def passes(t):
    t.run("10_00_00", [("aa_good_block_test", "PASS", [12]), ("aa_blind_block_test", "PASS", [0]), ("aa_old_block_test", "PASS", None),
                       ("aa_sva_block_test", "PASS", [0]), ("aa_mixed_block_test", "PASS", [0]), ("aa_mixed_block_test", "PASS", [7]),
                       ("aa_fixed_block_test", "PASS", [0]), ("aa_ss_test", "PASS", [0, 5]), ("aa_fail_block_test", "FAIL", [0])])
    t.run("11_00_00", [("aa_fixed_block_test", "PASS", [3])])
    t.run("12_00_00", [("aa_vcs_block_test", "PASS", [0]), ("aa_good_block_test", "PASS", [12])], oeda=False)
    t.features(("FP01", "uvm_component check", "done", "good, ss"), ("FP02", "directed testcase", "done", "blind"), ("FP03", "random cases", "done", "old, mixed, fixed, fail"),
               ("FP04", "property assertion", "done", "sva"), ("FP05", "directed testcase", "partial - the rest", "vcs"), ("FP06", "directed testcase", "in-dev", "blind"))
    rc, out = t.findings()
    hits = [l for l in out.splitlines() if "without one counted comparison" in l]
    check("reported: a done point whose case compared nothing", rc == 1 and any("FP02 is done, but aa_blind_block_test passed on oEDA" in l for l in hits), out)
    check("reported: the same for a partial point on VCS", any("FP05 is partial, but aa_vcs_block_test passed on VCS" in l for l in hits), out)
    check("accepted: real comparisons, one iteration or scoreboard with some, a later run, a failed run, no count in the log, assertion only, not claimed yet",
          len(hits) == 2 and len(out.splitlines()) == 2, out)
    t.features(("FP01", "uvm_component check", "done", "good"))
    rc, out = t.findings()
    check("no finding: exit 0", rc == 0 and "no finding" in out, out)
    # a direct test: the scoreboard compares nothing, the sequence does; the line is the one base_env.sv prints
    with open(os.path.join(HERE, "..", "..", "utils", "base_uvc", "base_env.sv"), encoding="utf-8") as f:
        line = re.search(r'`uvm_info\("(SEQ_CHECK)", \$sformatf\("([^"]*)", N_SEQ_CHECKED\)', f.read())
    check("base_env.sv prints the comparisons done in sequences", line, "no such line")
    t.run("13_00_00", [("aa_blind_block_test", "PASS", [0])])
    log = os.path.join(t.root, "sim", "uvm_scratch_oeda_aa_2026_12_31_13_00_00", "sim_aa_blind_block_test_iter1", "sim.log")
    for n, want in ((0, 1), (8, 0)):
        with open(log, "w", encoding="utf-8") as f:
            f.write(LINE % ("sb", 0) + "UVM_INFO base_env.sv(92) @ 900: uvm_test_top.env_h [%s] %s\n" % (line.group(1), line.group(2).replace("%0d", str(n)) + " " * n))
        t.features(("FP02", "directed testcase", "done", "blind"))
        check("direct test, %d comparisons in the sequence: %s" % (n, "reported" if want else "accepted"), t.findings()[0] == want, t.findings()[1])


def assertions():
    head = "`ifndef OPEN_EDA\nproperty p; @(posedge clk) a |-> b; endproperty\n"
    for name, text, want in (
            ("no else branch", "a_x: assert property (p);", ["a_x"]),
            ("$error", 'a_x: assert property (p) else $error("late");', ["a_x"]),
            ("uvm_info", 'a_x: assert property (p) else `uvm_info("x", "late", UVM_LOW)', ["a_x"]),
            ("inline property, two lines", "a_x: assert property (@(posedge clk) disable iff (rst || !checks_enable)\n  a |-> ##[1:4] b);\na_y: assert property (p) else `uvm_error(\"x\", \"y\")", ["a_x"]),
            ("else of the next assertion does not count", "a_x: assert property (p);\nproperty q; b; endproperty\na_y: assert property (q) else uvm_report_error(id, \"y\");", ["a_x"]),
            ("else of a macro branch does not count", "a_x: assert property (p);\n`else\n`uvm_error(\"x\", \"y\")", ["a_x"]),
            ("uvm_report_error", 'a_x: assert property (p) else uvm_report_error(id, "late");', []),
            ("begin ... end", 'a_x: assert property (p) else begin\n  n++; $display("x");\n  `uvm_error("x", "late")\nend', []),
            ("a task of the project", "a_x: assert property (p) else report_late(1);", []),
            ("in a comment", "// a_x: assert property (p);\n/* a_y: assert property (p); */", []),
            ("cover property", "c_x: cover property (p);", [])):
        got = progress.silent_asserts(head + text + "\n`endif\n")
        check(("reported: " if want else "accepted: ") + name, [g[1] for g in got] == want, got)
    check("line number of the assertion", progress.silent_asserts("/* x\n y */\n\na_x: assert property (p);\n") == [(4, "a_x")])


def main():
    work = tempfile.mkdtemp(prefix="progress_test_")
    try:
        t = Tree(work)
        passes(t)
        t.write("verify/uvc/aa/src/aa_if_pc.sv", "a_x: assert property (p);\nc_x: cover property (p);\n")
        rc, out = t.findings()
        check("--check names file, line and assertion", rc == 1 and "uvc/aa/src/aa_if_pc.sv:1: a failure of a_x is no UVM error" in out, out)
        assertions()
    finally:
        shutil.rmtree(work, ignore_errors=True)
    print("FAILS: %d" % fails)
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
