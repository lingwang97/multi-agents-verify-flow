#!/usr/bin/env python3
"""Test of the fault-injection option of wsim_oeda: python3 script/sflow/test_wsim_oeda.py  (prints FAILS: <n>, exit 1 on a failure)

Runs the real wsim_oeda and testjson2lst.py in a small checkout with a stand-in for Verilator, whose "simulation" writes
the log that belongs to the given fault. Needs bash >= 4.3, no simulator. `new_project.py audit --tests` runs it together
with the other test_*.py files. What the SystemVerilog side does with a fault is not tested here.
"""
import glob
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
SCRIPT = os.path.dirname(HERE)
CASE = "aa_smoke_block_test"
VERILATOR = """#!/bin/bash
[ "$1" == "--version" ] && { echo "Verilator 5.054 2026-01-01"; exit 0; }
mkdir -p obj_dir && cp "$(dirname "$0")/simv" obj_dir/simv && chmod +x obj_dir/simv
"""
SIMV = """#!/bin/bash
args=" $* "; err=0; total=""
note() { echo "UVM_INFO @ 5.000ns: reporter [INJECT] applied: uvm_test_top.env_h.agent_h.aa_monitor_h $1"; total=${2:-1}; }
error() { echo "UVM_ERROR ../../verify/uvc/aa/src/$1 @ 7.000ns: uvm_test_top.env_h.sb_h [sb] mismatch"; err=$((err + 1)); }
[[ "$args" == *" +BROKEN "* ]] && error aa_scoreboard.sv\\(9\\)
case "$args" in
    *+UVM_INJECT=aa.mon:drop:1\\ *)      note "item dropped"; error "aa_scoreboard.sv(12)"; error "aa_scoreboard.sv(12)"; error "aa_seq.sv(5)" ;;
    *+UVM_INJECT=aa.mon:dup:all\\ *)     note "item sent twice" 7 ;;
    *+UVM_INJECT=aa.mon:drop:2\\ *)      note "item dropped"; exit 134 ;;
    *+UVM_INJECT=aa.rsp:field:3:q\\[0\\]:ff\\ *) note "q[0] = 'hff"; error "aa_seq.sv(8)" ;;
esac
[ -n "$total" ] && echo "UVM_INFO base_env.sv(95) @ 9.000ns: uvm_test_top.env_h [INJECT] total: $total"
[[ "$args" =~ verilator\\+seed\\+([0-9]+) ]] && echo "seed ${BASH_REMATCH[1]}"
printf -- '--- UVM Report Summary ---\\nUVM_ERROR :    %d\\nUVM_FATAL :    0\\n' $err
"""
fails = 0


def check(name, ok, got=""):
    global fails
    print("%-4s %s" % ("ok" if ok else "FAIL", name) + ("" if ok else "  got: %s" % str(got)[-900:]))
    fails += not ok


class Tree:
    def __init__(self, root):
        self.root, self.sim = root, os.path.join(root, "sim")
        self.write("bin/verilator", VERILATOR, True)
        self.write("bin/simv", SIMV, True)
        self.write("uvm/src/uvm_pkg.sv", "")
        self.write("verify/json/module.json", json.dumps({"UVM_VCS_MACRO_OPT": "", "GLOBAL_VCS_MACOR_OPT": "", "REAL_CORE_OPT": "", "modules": {"aa": "case/aa.json"}}))
        self.cases()
        for f in ("verify/utils/dpi_func.c", "verify/tb_top/macro/tb_define.sv", "verify/tb_top/tb_top/tb_top_aa.sv", "verify/tb_top/macro/rtl_define.f") \
                + tuple("verify/tb_top/filelist/%s.f" % f for f in ("ip_file_lst", "include", "lib_lst", "rtl_file_lst")):
            self.write(f, "// aa\n")
        self.write("verify/tb_top/filelist/uvm_blk_aa.f", "../../../verify/tb_top/tb_top/tb_top_aa.sv\n")
        self.write("verify/script/sflow/flow_env.sh", 'WSIM_REG_TABLE=""\nWSIM_PYTHON="python3"\n')
        for src, dst in ((os.path.join(HERE, "wsim_oeda"), "sim/wsim_oeda"), (os.path.join(HERE, "testjson2lst.py"), "verify/tb_top/scripts/testjson2lst.py")):
            os.makedirs(os.path.dirname(os.path.join(root, dst)), exist_ok=True)
            shutil.copy(src, os.path.join(root, dst))
        shutil.copytree(os.path.join(SCRIPT, "env_tools"), os.path.join(root, "verify", "script", "env_tools"),
                        ignore=shutil.ignore_patterns("__pycache__", "tests"))

    def write(self, path, text, executable=False):
        p = os.path.join(self.root, *path.split("/"))
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, "w", encoding="utf-8", newline="\n") as f:
            f.write(text)
        if executable:
            os.chmod(p, 0o755)

    def cases(self, plusargs=""):
        case = {"stage1": "true", "stage2": "false", "smoke": "true", "full": "true", "codecoverage": "true", "iteration": "3",
                "UVM_TESTNAME": CASE, "VCS_MACRO_OPT": "+AA_BLOCK_TEST", "VCS_PLUSARGS_OPT": plusargs}
        self.write("verify/json/case/aa.json", json.dumps({"name": "aa", "COMMON_VCS_MACRO_OPT": "", "tests": {CASE: case}}))

    def run(self, *args):
        """(exit status, output, {fault: [verdict, applied, errors, by]}) of one wsim_oeda call; its run dirs are the only ones"""
        for d in glob.glob(os.path.join(self.sim, "*_scratch_*")):
            shutil.rmtree(d, ignore_errors=True)
        env = dict(os.environ, PATH=os.path.join(self.root, "bin") + os.pathsep + os.environ["PATH"], UVM_HOME=os.path.join(self.root, "uvm").replace("\\", "/"))
        p = subprocess.run(["bash", "wsim_oeda"] + list(args), cwd=self.sim, env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, universal_newlines=True)
        table = {}
        for f in glob.glob(os.path.join(self.sim, "inject_scratch_*", "inject.txt")):
            for line in open(f, encoding="utf-8").read().splitlines()[1:]:
                verdict, rest = line[:12].strip(), line[13:].split(None, 3)
                table[rest[2]] = [verdict, rest[0], rest[1], rest[3]]
        return p.returncode, p.stdout, table

    def dirs(self):
        return sorted(os.path.basename(d).split("_scratch_")[0] for d in glob.glob(os.path.join(self.sim, "*_scratch_*")))


def main():
    t0, root = time.time(), tempfile.mkdtemp(prefix="wsim_oeda_test_")
    try:
        t = Tree(root)
        inj = "+UVM_INJECT="
        rc, out, table = t.run("-c", CASE, "-j", "6", inj + "aa.mon:drop:1", inj + "aa.mon:dup:all", inj + "aa.mon:drop:2", inj + "aa.rsp:field:3:q[0]:ff", inj + "aa.mon:drop:999")
        check("caught, with the messages behind it", table.get("aa.mon:drop:1") == ["caught", "1", "3", "aa_scoreboard.sv(12) x2, aa_seq.sv(5) x1"], out)
        check("not caught: applied, the case still passes", table.get("aa.mon:dup:all") == ["not caught", "7", "0", "-"], out)
        check("caught: the run dies without a summary", table.get("aa.mon:drop:2") == ["caught", "1", "-", "-"], out)
        check("caught on the response side, field with an index", table.get("aa.rsp:field:3:q[0]:ff") == ["caught", "1", "1", "aa_seq.sv(8) x1"], out)
        check("not applied is no verdict on the check", table.get("aa.mon:drop:999") == ["not applied", "0", "0", "-"], out)
        check("exit 1 while a fault is not caught", rc == 1, rc)
        check("no directory a report reads", t.dirs() == ["inject"], t.dirs())
        logs = [open(f, encoding="utf-8").read() for f in glob.glob(os.path.join(t.sim, "inject_scratch_*", "sim_*", "sim.log"))]
        seeds = set(l for text in logs for l in text.splitlines() if l.startswith("seed "))
        check("one run without a fault, one per fault, one seed", len(logs) == 6 and len(seeds) == 1, (len(logs), seeds))
        rc, out, table = t.run("-c", CASE, "-seed", "77", inj + "aa.mon:drop:1")
        check("exit 0 when every fault is caught, -seed kept", rc == 0 and "seed 77" in out, out)
        rc, out, table = t.run("-c", CASE, "+BROKEN", inj + "aa.mon:drop:1")
        check("no verdict when the case fails without a fault", rc == 1 and not table and "does not pass without a fault" in out, out)
        for args, why in (((inj + "aa.mon:drop",), "cannot read"), ((inj + "aa.rsp:drop:1",), "cannot read"), ((inj + "aa.mon:field:0:x:1",), "cannot read"),
                          (("+UVM_INJECT",), "cannot read"), ((inj + "aa.mon:drop:1", "-covrpt"), "coverage"), ((inj + "aa.mon:drop:1", "-m", "aa"), "exactly one case")):
            rc, out, _ = t.run("-c", CASE, *args)
            check("refused: " + " ".join(args), rc == 1 and why in out and not t.dirs(), out)
        rc, out, _ = t.run("-c", CASE, "+SOME=1")
        check("without a fault: as before", rc == 0 and t.dirs() == ["uvm"] and "(3/3 runs)" in out, out)
        t.cases("+A=1+UVM_INJECT=aa.mon:drop:1")
        for sel in (("-c", CASE), ("-m", "aa"), ("-smoke",)):
            rc, out, _ = t.run(*sel)
            check("refused: a fault in the case JSON, %s" % sel[0], rc == 1 and "+UVM_INJECT in VCS_PLUSARGS_OPT" in out and not t.dirs(), out)
        with open(os.path.join(HERE, "wsim"), encoding="utf-8") as f:
            text = f.read()
        check("wsim has its own branch that refuses it", 0 < text.find("\t+UVM_INJECT*)") < text.find("\t+*)"))
    finally:
        shutil.rmtree(root, ignore_errors=True)
    print("FAILS: %d  (%.0f s)" % (fails, time.time() - t0))
    sys.exit(1 if fails else 0)


if __name__ == "__main__":
    main()
