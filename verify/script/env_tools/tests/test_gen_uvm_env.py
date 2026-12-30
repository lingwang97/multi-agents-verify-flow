#!/usr/bin/env python3
"""Scenario test of gen_uvm_env.py: python3 script/env_tools/tests/test_gen_uvm_env.py  (prints FAILS: <n>, exit 1 on a failure)

Generates small environments in a temporary directory and checks what the generator promises: hand edits
survive every rerun, template changes arrive, overlaps are left as .gen-new, prune removes all of a module.
`new_project.py audit --tests` runs it together with the other test_*.py files.
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor

HERE = os.path.dirname(os.path.abspath(__file__))
TOOLS = os.path.dirname(HERE)                             # verify/script/env_tools
VERIFY = os.path.dirname(os.path.dirname(TOOLS))
GEN = os.path.join(TOOLS, "gen_uvm_env.py")
HAND = b"\n// HAND\n"
OLD_LINE = "// line of an older template"
# template lines the "older" generator gets an extra line in front of: (file, text that is there once)
OLD_TEMPLATES = (("gen_uvc.py", "class {name}_driver extends"), ("gen_uvm_env.py", "class {name}_test extends uvm_test"))
UVM_F = "tb_top/filelist/uvm.f"


def module(name, **keys):
    return dict(dict(name=name, has_tb_top=True, is_active=True, enable_ral=True, adapter_type=""), **keys)


def config():
    with open(os.path.join(VERIFY, "script", "uvm_env_config_template.json"), encoding="utf-8") as f:
        cfg = json.load(f)
    cfg.update(has_top_if_cfg=True, enable_ral=True, ral_frontdoor="",
               modules=[module("aa", adapter_type="apb"), module("bb"), module("cc", has_tb_top=False, is_active=False, enable_ral=False)],
               subsystems=[dict(name="ss", members=["aa", "bb"])])
    return cfg


def larger():
    """one more module, an adapter, a subsystem member"""
    cfg = config()
    cfg["modules"][1]["adapter_type"] = "apb"
    cfg["modules"][2]["has_tb_top"] = True
    cfg["modules"].append(module("dd"))
    cfg["subsystems"][0].update(members=["aa", "bb", "cc"], ral_frontdoor="aa")
    return cfg


def generate(cfg, out, *opts, **kw):
    """(exit code, output)"""
    os.makedirs(out, exist_ok=True)
    cp = out + ".json"
    with open(cp, "w", encoding="utf-8") as f:
        json.dump(cfg, f)
    r = subprocess.run([sys.executable, kw.get("gen", GEN), "-c", cp, "-o", out] + list(opts), stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    return r.returncode, r.stdout.decode("utf-8", "replace").replace("\\", "/")


def read(path):
    with open(path, "rb") as f:
        return f.read()


def tree(out, base=False):
    """{path: content} of an environment, with base=True also of .gen_base/"""
    got = {}
    for d, _, fs in os.walk(out):
        for f in fs:
            p = os.path.relpath(os.path.join(d, f), out).replace(os.sep, "/")
            if base or not p.startswith(".gen_base/"):
                got[p] = read(os.path.join(d, f)).replace(b"\r\n", b"\n")
    return got


def times(out):
    return {p: os.stat(os.path.join(out, p)).st_mtime_ns for p in tree(out, True)}


def append(out, *paths):
    for p in paths:
        with open(os.path.join(out, p), "ab") as f:
            f.write(HAND)


def unhand(files):
    return {p: t.replace(HAND, b"") for p, t in files.items()}


class Scenario:
    """One group of checks in a directory of its own; `first` is a freshly generated environment of config()"""
    def __init__(self, work, first, old, old_gen):
        self.dir, self.first, self.old, self.old_gen, self.lines, self.fails = work, first, old, old_gen, [], 0

    def check(self, ok, text, out=""):
        self.lines.append("%-4s %s" % ("ok" if ok else "FAIL", text))
        if not ok:
            self.fails += 1
            self.lines += ["       | " + l for l in out.splitlines()[-15:]]

    def copy(self, src, name):
        dst = os.path.join(self.dir, name)
        shutil.copytree(src, dst)
        return dst


def first_run(s):
    new = os.path.join(s.dir, "new")
    rc, out = generate(config(), new, "--guvc", "--dry-run")
    s.check(rc == 0 and not tree(new, True), "dry run into an empty directory writes nothing", out)
    files = tree(s.first)
    base = {p[len(".gen_base/"):]: t for p, t in tree(s.first, True).items() if p.startswith(".gen_base/")}
    s.check(files and files == base, "first run: .gen_base/ equals the tree")
    plain = os.path.join(s.dir, "plain")
    rc, out = generate(config(), plain)
    s.check(rc == 0 and not os.path.isdir(plain + "/uvc") and os.path.isfile(plain + "/env/top_env.sv"), "without --guvc no uvc/", out)
    # a file with CRLF and bytes that are no UTF-8
    p = plain + "/env/top_env.sv"
    text = read(os.path.join(s.first, "env", "top_env.sv")).replace(b"\r\n", b"\n").replace(b"\n", b"\r\n") + b"// \xc4\xe3\r\n"
    with open(p, "wb") as f:
        f.write(text)
    rc, out = generate(larger(), plain)
    got = read(p)
    s.check(rc == 0 and b"\xc4\xe3" in got and b"dd_env" in got and got.count(b"\n") == got.count(b"\r\n"), "CRLF and non-UTF-8 bytes survive a merge", out)


def hand_edits(s):
    v = s.copy(s.first, "v")
    files = list(tree(v))
    append(v, *files)
    before, stamps = tree(v, True), times(v)
    rc, out = generate(config(), v, "--guvc")
    s.check(rc == 0 and tree(v, True) == before and times(v) == stamps, "rerun with a hand edit in every file writes nothing", out)
    # bigger config; one file was deleted by hand
    gone = "seq/exit_chk_seq.sv"
    os.remove(os.path.join(v, gone))
    before = tree(v, True)
    rc, out = generate(larger(), v, "--guvc", "--dry-run")
    s.check(rc == 0 and tree(v, True) == before, "dry run of a config change writes nothing", out)
    rc, out = generate(larger(), v, "--guvc")
    now = tree(v)
    s.check(rc == 0 and all(HAND in now[p] for p in files if p != gone), "module, adapter and member added: hand edits kept", out)
    s.check(gone not in now, "a file deleted by hand stays deleted")
    fresh = os.path.join(s.dir, "fresh")
    generate(larger(), fresh, "--guvc")
    want = tree(fresh)
    want.pop(gone, None)
    diff = sorted(p for p in set(want) | set(now) if unhand(now).get(p) != want.get(p))
    s.check(not diff, "merged tree = fresh tree + hand edits", "\n".join(diff))
    os.remove(os.path.join(v, ".gen_base", gone))
    generate(larger(), v, "--guvc")
    s.check(gone in tree(v), "the deleted file comes back once its base copy is deleted")
    # the module leaves again
    less = larger()
    less["modules"].pop()
    rc, out = generate(less, v, "--guvc")
    s.check(rc == 0 and "No longer generated" in out and "uvc/dd" in out, "a removed module is reported", out)
    before = tree(v, True)
    rc, out = generate(less, v, "--prune")
    s.check("uvc/dd" in out and ".gen_base" in out and tree(v, True) == before, "--prune lists and deletes nothing", out)
    rc, out = generate(less, v, "--prune", "--yes")
    left = [p for p in tree(v, True) if "dd" in os.path.basename(p) or "/dd/" in p]
    s.check(rc == 0 and not left, "--prune --yes removes the module, .gen_base/ included", "\n".join(left) or out)
    rc, out = generate(less, v, "--guvc")
    s.check(rc == 0 and "No longer generated" not in out, "nothing is left over", out)


def conflict(s):
    v = s.copy(s.first, "v")
    p, cfg = os.path.join(v, UVM_F), config()
    line = next(l for l in read(p).splitlines(True) if b"uvc/cc/" in l)
    with open(p, "r+b") as f:
        text = f.read().replace(line, line.rstrip(b"\r\n") + b" // mine\n")
        f.seek(0)
        f.write(text)
        f.truncate()
    cfg["modules"].append(module("dd"))
    before = tree(v)[UVM_F]
    rc, out = generate(cfg, v, "--guvc", "--dry-run")
    s.check(rc == 3 and not os.path.exists(p + ".gen-new"), "dry run reports the overlap: exit 3, nothing written", out)
    rc, out = generate(cfg, v, "--guvc")
    now = tree(v)
    s.check(rc == 3 and now[UVM_F] == before and b"<<<<<<< current file" in now.get(UVM_F + ".gen-new", b""), "overlap: file untouched, .gen-new, exit 3", out)
    before = tree(v, True)
    rc, out = generate(cfg, v, "--guvc")
    s.check(rc == 1 and tree(v, True) == before, "the next run refuses while a .gen-new is there", out)
    os.replace(p + ".gen-new", p)
    rc, out = generate(cfg, v, "--guvc")
    s.check(rc == 0, "runs again after the overlap is resolved", out)


def template_change(s):
    edited = ("uvc/aa/src/aa_driver.sv", "test/base_test.sv", "env/top_scoreboard.sv")
    want, line = tree(s.first), OLD_LINE.encode()
    v = s.copy(s.old, "v")
    s.check(all(line in tree(v)[p] for p in edited[:2]), "the older generator wrote its line")
    append(v, *edited)
    plain = s.copy(v, "nobase")
    shutil.rmtree(os.path.join(plain, ".gen_base"))
    based = s.copy(plain, "basefrom")
    rc, out = generate(config(), v, "--guvc")
    now = tree(v)
    s.check(rc == 0 and unhand(now) == want and all(HAND in now[p] for p in edited), "newer template: change merged, hand edits kept", out)
    before = tree(plain)
    rc, out = generate(config(), plain, "--guvc")
    now = tree(plain)
    s.check(all(now[p] == before[p] for p in before), "project without .gen_base/: no file changed", out)
    rc, out = generate(config(), based, "--guvc", "--base-from", s.old)
    now = tree(based)
    s.check(rc == 0 and unhand(now) == want and all(HAND in now[p] for p in edited), "the same with --base-from: change merged, hand edits kept", out)


def overwrite(s):
    v = s.copy(s.first, "v")
    append(v, "uvc/aa/src/aa_driver.sv", "env/top_env.sv")
    before = tree(v, True)
    rc, out = generate(config(), v, "--guvc", "--overwrite")
    s.check(rc == 1 and tree(v, True) == before, "--overwrite alone stops", out)
    rc, out = generate(config(), v, "--guvc", "--overwrite", "--yes")
    now = tree(v)
    s.check(rc == 0 and HAND not in now["uvc/aa/src/aa_driver.sv"] and HAND in now["env/top_env.sv"], "--overwrite --yes replaces uvc/ only", out)
    g = os.path.join(s.dir, "g")
    os.makedirs(g + "/script")
    p = g + "/script/uvm_env_config_template.json"
    with open(p, "w") as f:
        f.write("x")
    r = subprocess.run([sys.executable, GEN, "--gcfg", "-o", g], stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    s.check(r.returncode == 1 and read(p) == b"x", "--gcfg leaves an existing config alone")
    r = subprocess.run([sys.executable, GEN, "--gcfg", "-o", os.path.join(s.dir, "g2")], stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    s.check(r.returncode == 0, "--gcfg into an empty directory")


def older_generator(work):
    """A copy of the generator whose templates have one line more each"""
    os.makedirs(work)
    for f in ("gen_uvm_env.py", "gen_uvc.py"):
        with open(os.path.join(TOOLS, f), encoding="utf-8", newline="") as fh:
            text = fh.read()
        for name, mark in OLD_TEMPLATES:
            if name == f:
                if text.count(mark) != 1:
                    sys.exit("FAIL %s: template text %r is there %d times, expected once - update OLD_TEMPLATES" % (f, mark, text.count(mark)))
                text = text.replace(mark, OLD_LINE + "\n" + mark)
        with open(os.path.join(work, f), "w", encoding="utf-8", newline="") as fh:
            fh.write(text)
    return os.path.join(work, "gen_uvm_env.py")


def main():
    work = tempfile.mkdtemp(prefix="gen_test_")
    try:
        old_gen = older_generator(os.path.join(work, "oldgen"))
        first, old = os.path.join(work, "first"), os.path.join(work, "old")
        with ThreadPoolExecutor(3) as pool:
            for rc, out in pool.map(lambda a: generate(config(), a[0], "--guvc", gen=a[1]), ((first, GEN), (old, old_gen))):
                if rc:
                    sys.exit("FAIL first run: exit %d\n%s" % (rc, out[-2000:]))

            def run(fn):
                d = os.path.join(work, fn.__name__)
                os.makedirs(d)
                s = Scenario(d, first, old, old_gen)
                try:
                    fn(s)
                except Exception as e:       # one broken group must not hide the others
                    s.check(False, "%s stopped: %s: %s" % (fn.__name__, type(e).__name__, e))
                return s
            done = list(pool.map(run, (hand_edits, template_change, conflict, first_run, overwrite)))
    finally:
        shutil.rmtree(work, ignore_errors=True)
    for s in done:
        print("\n".join(s.lines))
    fails = sum(s.fails for s in done)
    print("FAILS: %d" % fails)
    sys.exit(1 if fails else 0)


if __name__ == "__main__":
    main()
