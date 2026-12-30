#!/usr/bin/env python3
"""Scenario test of run_scope.py: python3 script/env_tools/tests/test_run_scope.py  (prints FAILS: <n>, exit 1 on a failure)

Generates an environment of two modules in a temporary directory, records results there the way the flows
do, edits one thing at a time and compares the cases run_scope.py names with the ones that use it. Runs no
simulation. `new_project.py audit --tests` runs it together with the other test_*.py files.
"""
import contextlib
import io
import os
import re
import shutil
import sys
import tempfile

sys.dont_write_bytecode = True
HERE = os.path.dirname(os.path.abspath(__file__))
TOOLS = os.path.dirname(HERE)                             # verify/script/env_tools
SCRIPT = os.path.dirname(TOOLS)
sys.path.insert(0, HERE)
import test_gen_uvm_env as gen_test          # noqa: E402  (config and generator call)

SMOKE, TWO, SYS = "aa_smoke_block_test", "aa_two_block_test", "aa_smoke_test"       # SYS: system level, uses both modules
DRV, SEQ, TEST = "uvc/aa/src/aa_driver.sv", "seq/aa_block_base_seq.sv", "test/aa_block_base_test.sv"
CASES = "json/case/aa.json"
fails = 0


def check(name, ok, out=""):
    global fails
    print("%-4s %s" % ("ok" if ok else "FAIL", name))
    if not ok:
        fails += 1
        print("\n".join("       | " + l for l in out.splitlines()[:25]))


class Copy:
    """The scratch checkout: <work>/verify and <work>/sim, with run_scope.py loaded from it"""
    def __init__(self, work):
        self.verify, self.sim, self.runs = os.path.join(work, "verify"), os.path.join(work, "sim"), 0
        tools = os.path.join(self.verify, "script", "env_tools")
        shutil.copytree(TOOLS, tools, ignore=shutil.ignore_patterns("__pycache__"))
        shutil.copytree(os.path.join(SCRIPT, "utils"), os.path.join(self.verify, "utils"))
        os.makedirs(self.sim)
        cfg = gen_test.config()
        cfg.update(enable_ral=False, subsystems=[], modules=[gen_test.module(m, enable_ral=False) for m in ("aa", "bb")])
        rc, out = gen_test.generate(cfg, self.verify, "--guvc", gen=os.path.join(tools, "gen_uvm_env.py"))
        if rc:
            sys.exit("FAIL environment: exit %d\n%s" % (rc, out[-2000:]))
        # a second block-level case with a sequence of its own
        self.change(SEQ, lambda s: s + "\nclass aa_two_block_seq extends aa_block_base_seq;\n  int n;\nendclass\n")
        self.change(TEST, lambda s: s + "\nclass aa_two_block_test extends aa_block_base_test;\n  aa_two_block_seq q;\nendclass\n")
        entry = '"%s": {"smoke": "false", "UVM_TESTNAME": "%s", "VCS_MACRO_OPT": "+AA_BLOCK_TEST", "VCS_PLUSARGS_OPT": ""},\n    ' % (TWO, TWO)
        self.change(CASES, lambda s: s.replace('"%s"' % SYS, entry + '"%s"' % SYS, 1))
        sys.path.insert(0, tools)
        import run_scope
        self.tool = run_scope
        if not os.path.samefile(run_scope.VERIFY, self.verify):
            sys.exit("FAIL run_scope.py was loaded from %s, not from the copy" % run_scope.VERIFY)

    def change(self, path, fn):
        """Edit a file of the copy; returns the undo"""
        p = os.path.join(self.verify, path)
        with open(p, encoding="utf-8", newline="") as f:
            old = f.read()
        new = fn(old)
        if new == old:
            sys.exit("FAIL the edit of %s changed nothing - the generated text is a different one now" % path)

        def put(text):
            with open(p, "w", encoding="utf-8", newline="") as f:
                f.write(text)
        put(new)
        return lambda: put(old)

    def run(self, *opts):
        """(exit code, output) of run_scope.py"""
        argv, out = sys.argv, io.StringIO()
        sys.argv = ["run_scope.py"] + list(opts)
        try:
            with contextlib.redirect_stdout(out):
                rc = self.tool.main()
        finally:
            sys.argv = argv
        return rc, out.getvalue()

    def record(self, cases, failing=(), vcs=False, status="FAIL", plusargs="", snapshot=True):
        """A finished invocation dir with result.txt and, like the flows, scope.json"""
        self.runs += 1
        d = os.path.join(self.sim, "uvm_scratch_%saa_2026_01_01_%02d_00_00%s" % ("" if vcs else "oeda_", self.runs, "___rtl" if vcs else ""))
        for c in cases:
            os.makedirs(os.path.join(d, "comp_" + c))
        if snapshot:
            self.run("--snapshot", d, "--cases", ",".join(cases), "--plusargs=" + plusargs)
        res = os.path.join(d, "result.txt")
        with open(res, "w") as f:
            for i, c in enumerate(cases):
                f.write("%s\t\t%s\tseed=%d\n" % (c + ("_iter0" if vcs else ""), status if c in failing else "PASS", 100 + i))
            f.write("pass rate is: 100%.\n")
        at = os.path.getmtime(res) - 1000 + self.runs         # the order of the runs, whatever the clock resolution
        os.utime(res, (at, at))
        return d


def named(out, key="run"):
    """The cases of the `run:` line"""
    m = re.search(r"(?m)^  %s: .*? -c (\S+)" % key, out)
    if m:
        return set(m.group(1).split(","))
    return {SMOKE, TWO, SYS} if re.search(r"(?m)^  %s: .*? -m aa" % key, out) else set()


def scenarios(c):
    every, block = {SMOKE, TWO, SYS}, {SMOKE, TWO}

    def expect(name, cases, *texts, **kw):
        rc, out = c.run("-m", "aa", *kw.get("opts", ()))
        check(name, rc == 0 and named(out) == set(cases) and all(re.search(t, out) for t in texts), out)

    def edit(name, path, fn, cases, *texts, **kw):
        undo = c.change(path, fn)
        expect(name, cases, *texts, **kw)
        undo()

    def body(cls, text="  int extra;\n"):
        """adds a line at the end of a class"""
        return lambda s: re.sub(r"(?s)(\bclass %s\b.*?\n)([ \t]*endclass)" % cls, lambda m: m.group(1) + text + m.group(2), s, 1)

    expect("no result yet: every case has to run", every, "3 without a record")
    first = c.record(sorted(every))
    expect("nothing changed", (), "3 unchanged", "run: +nothing")
    edit("comment and white space only", DRV, lambda s: "// note\n\n" + s.replace("\n", "\n\n", 3), (), "0 affected")
    edit("one sequence: only its case", SEQ, body("aa_two_block_seq"), {TWO}, "1 affected", "class aa_two_block_seq")
    expect("the edit taken back", (), "0 affected")
    edit("driver: every case of the module", DRV, body("aa_driver"), every, "class aa_driver")
    edit("driver of the other module: only the system case", "uvc/bb/src/bb_driver.sv", body("bb_driver"), {SYS}, "class bb_driver")
    edit("base test of the block level", TEST, body("aa_block_base_test"), block, "class aa_block_base_test")
    edit("a class nobody uses", TEST, lambda s: s + "\nclass aa_new_block_test extends aa_block_base_test;\nendclass\n", ())
    edit("a global macro", "tb_top/macro/tb_define.sv", lambda s: "`define ZZ 1\n" + s, every, "tb_define.sv")
    edit("macro of one case", CASES, lambda s: s.replace('+AA_BLOCK_TEST", "VCS_PLUSARGS_OPT"', '+AA_BLOCK_TEST+N=2", "VCS_PLUSARGS_OPT"', 1), {TWO}, "macros")
    edit("plusargs of one case", CASES, lambda s: s.replace('"VCS_PLUSARGS_OPT": ""}', '"VCS_PLUSARGS_OPT": "+N=2"}', 1), {TWO}, "plusargs")
    edit("regression flag", CASES, lambda s: s.replace('"stage1":"false"', '"stage1":"true"', 1), ())
    c.record([SMOKE, TWO], failing=[TWO])
    expect("failing, nothing changed", (), "1 of them failing", r"failing, nothing changed: %s \(seed 101\)" % TWO)
    edit("the failing case first, with its seed", DRV, body("aa_driver"), {TWO}, "seed: +./wsim_oeda -c %s -seed 101" % TWO, "one module regression", opts=("--max", "1"))
    c.record([SMOKE], plusargs="+A=1")
    expect("a run with a plusarg of its own is no reference", {SMOKE}, "plusargs")
    expect("oEDA results do not count for VCS", every, "3 without a record", opts=("--vcs",))
    c.record([SMOKE], failing=[SMOKE], vcs=True, status="license_error")
    c.record([TWO], vcs=True)
    expect("VCS: a license error is no result", {SMOKE, SYS}, r"run: +\./wsim -c", opts=("--vcs",))
    os.remove(os.path.join(first, "scope.json"))
    expect("last result without scope.json", {SMOKE, SYS}, "1 without a record")
    for name, opts, want, text in (("--uses class", ("--uses", "aa_two_block_seq"), 0, r"^aa: %s\s*$" % TWO),
                                   ("--uses class of the other module", ("--uses", "bb_driver"), 0, r"(?m)^aa: %s$" % SYS),
                                   ("--uses unknown name", ("--uses", "nope"), 2, "ERROR"), ("-m unknown module", ("-m", "nope"), 2, "ERROR")):
        rc, out = c.run(*opts)
        check(name, rc == want and re.search(text, out), out)


def main():
    work = tempfile.mkdtemp(prefix="scope_test_")
    try:
        scenarios(Copy(work))
    finally:
        shutil.rmtree(work, ignore_errors=True)
    print("FAILS: %d" % fails)
    sys.exit(1 if fails else 0)


if __name__ == "__main__":
    main()
