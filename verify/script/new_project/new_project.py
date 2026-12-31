#!/usr/bin/env python3
"""new_project.py - bootstrap a chip project on this framework and keep its values.

Subcommands (run from anywhere; --root selects the target verify/ dir):
  bootstrap --dst <repo>        copy the framework per manifest.txt into a new repo
  detect   [--stage S]          candidate values per variable (JSON)
  scan     [--markdown]         structural scan of the design sources -> suggested
                                values for the verification-stage file lists (JSON)
  status   [--stage S]          every registered variable: answer / deferred / pending
  set id=value ... [--defer id] [--from answers.json]   record answers (validated)
  apply    [--stage S] [--dry-run]   write the answers into their target files (idempotent)
  check    [--stage S] [--markdown] [--lint [--top T] [--define N[=V]]] [--probe-license]   readiness report
  audit    [--markdown] [--tests]   framework self-audit (run in the framework repo); --tests: also every test_*.py
  resync   [--dry-run] [--delete F] [--base SHA]   pull this framework's HEAD into the
                                project at --root (3-way per carried file, conflicts -> .fw-new)

Stages: project (/new-project: framework migration) and verification
(/new-verification: inputs, config top level, register table, design file lists).
The registry is vars.json; the interviews live in the two skills.
Python 3.6+ (no 3.7-only APIs: no capture_output/text, no required subparsers).
"""
import argparse
import bisect
import csv
import datetime
import glob
import json
import os
import re
import shutil
import socket
import subprocess
import tempfile
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
SRC_VERIFY = os.path.dirname(os.path.dirname(HERE))
SRC_REPO = os.path.dirname(SRC_VERIFY)
TODAY = datetime.date.today().isoformat()
START = time.time()
NO_LIST = {"", "-", "none", "empty"}
STAGES = ("project", "verification")
DEFAULT_DESIGN_ROOT = "hdl"   # placeholder in the framework repo; a project sets design_root


# ----------------------------------------------------------------------------- io
def read_text(path):
    raw = open(path, encoding="utf-8", newline="", errors="replace").read()
    nl = "\r\n" if "\r\n" in raw else "\n"
    return raw.replace("\r\n", "\n"), nl


def write_text(path, text, nl="\n"):
    d = os.path.dirname(path)
    if d:
        os.makedirs(d, exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="") as f:
        f.write(text.replace("\n", nl))


def registry(here=None):
    with open(os.path.join(here or HERE, "vars.json"), encoding="utf-8") as f:
        return json.load(f)


def var_by_id(reg):
    return {v["id"]: v for v in reg["vars"]}


def stage_vars(reg, stage):
    return [v for v in reg["vars"] if stage in (None, "all", v["stage"])]


def answers_path(root):
    return os.path.join(root, "script", "new_project", "answers.json")


def load_answers(root):
    p = answers_path(root)
    if not os.path.isfile(p):
        return {"answers": {}, "deferred": [], "applied": {}}
    with open(p, encoding="utf-8") as f:
        a = json.load(f)
    for k, d in (("answers", {}), ("deferred", []), ("applied", {})):
        a.setdefault(k, d)
    return a


def save_answers(root, a):
    write_text(answers_path(root), json.dumps(a, indent=2, ensure_ascii=False) + "\n")


def die(msg):
    sys.stderr.write("new_project: ERROR: %s\n" % msg)
    sys.exit(2)


def _run(cmd, timeout=20, cwd=None):
    try:
        r = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                           universal_newlines=True, timeout=timeout, cwd=cwd)
        return r.returncode, r.stdout
    except (OSError, subprocess.SubprocessError):
        return 1, ""


def _which(name):
    return shutil.which(name)


def _posix(p):
    return p.replace("\\", "/")


def src_label():
    """How committed project files name the framework repo: the repository name of its remote
    ('origin', else the first remote), else the directory name - never the URL (it can expose an
    internal host or account) nor the machine-absolute path. Only recorded, next to the commit;
    resync locates the framework through the script it runs from."""
    rc, out = _run(["git", "-C", SRC_REPO, "remote"])
    remotes = out.split() if rc == 0 else []
    url = ""
    if remotes:
        rc, url = _run(["git", "-C", SRC_REPO, "remote", "get-url", "origin" if "origin" in remotes else remotes[0]])
        url = url.strip() if rc == 0 else ""
    name = re.split(r"[/\\:]", url.rstrip("/\\"))[-1]
    name = name[:-4] if name.endswith(".git") else name
    return name or os.path.basename(os.path.normpath(SRC_REPO))


def repo_of(root):
    return os.path.dirname(root)


def design_root(root, a=None):
    a = a or load_answers(root)
    return a["answers"].get("design_root") or a["applied"].get("design_root") or DEFAULT_DESIGN_ROOT


def resolve(repo, p):
    return p if os.path.isabs(p) else os.path.join(repo, p)


def repo_rel(repo, p):
    ap = os.path.abspath(p)
    rr = os.path.abspath(repo)
    if os.path.normcase(ap).startswith(os.path.normcase(rr) + os.sep):
        return _posix(os.path.relpath(ap, rr))
    return _posix(ap)


def default_of(var, root, a=None):
    d = var.get("default")
    if isinstance(d, str) and "{design_root}" in d:
        d = d.replace("{design_root}", design_root(root, a))
    return d


# ------------------------------------------------------------- filelist paths
FLAG_RE = re.compile(r"^(-[fFvy])\s+(.*)$")


def render_path(item):
    """Filelist path for a repo-root relative or absolute item; keeps -f/-F/-v/-y."""
    m = FLAG_RE.match(item)
    flag, p = (m.group(1) + " ", m.group(2)) if m else ("", item)
    if not (os.path.isabs(p) or p.startswith("$") or p.startswith("/")):
        p = "../../../" + p
    return flag + p


def unrender_path(text):
    m = FLAG_RE.match(text)
    flag, p = (m.group(1) + " ", m.group(2)) if m else ("", text)
    if p.startswith("../../../"):
        p = p[len("../../../"):]
    return flag + p


def _line_unrender(tpl, line):
    pre, _, post = tpl.partition("{p}")
    if line.startswith(pre) and (not post or line.endswith(post)):
        return unrender_path(line[len(pre):len(line) - len(post) if post else None])
    return line


# ------------------------------------------------------------------ target values
def _sh_get(text, var):
    m = re.search(r"^%s=(.*)$" % re.escape(var), text, re.M)
    if not m:
        return None
    v = m.group(1).strip()
    if len(v) >= 2 and v[0] == v[-1] and v[0] in "\"'":
        v = v[1:-1]
    return v


def _block_bounds(lines, start, end):
    s = next((i for i, l in enumerate(lines) if l.strip().startswith(start)), None)
    e = None
    if s is not None:
        e = next((i for i in range(s + 1, len(lines)) if lines[i].strip().startswith(end)), None)
    return s, e


def current_value(var, root):
    """Value currently held by the target file(s); None if not readable."""
    kind = var["kind"]
    path = os.path.join(root, var["file"]) if "file" in var else None
    try:
        if kind == "json_field":
            with open(path, encoding="utf-8") as f:
                v = json.load(f).get(var["key"])
            return str(v).lower() if isinstance(v, bool) else v
        if kind == "sh_var":
            v = _sh_get(read_text(path)[0], var["var"])
            if v is not None and var.get("repo_path"):
                v = v.replace("$database_path/", "")
            return v
        if kind == "text_file":
            pre, _, post = var["template"].partition("{v}")
            t = read_text(path)[0].strip()
            return t[len(pre):len(t) - len(post) if post else None] if t.startswith(pre) else t
        if kind == "filelist_block":
            lines = read_text(path)[0].split("\n")
            s, e = _block_bounds(lines, var["start"], var["end"])
            if s is None or e is None:
                return []
            return [_line_unrender(var["line"], l.strip()) for l in lines[s + 1:e]
                    if l.strip() and not l.strip().startswith("//")]
        if kind == "choice_rewrite":
            for key, snip in var["snippets"].items():
                text = read_text(os.path.join(root, key.split("#")[0]))[0]
                for choice, s in snip.items():
                    if s in text:
                        return choice
            return None
    except (OSError, ValueError):
        return None
    return None


def infer_from_rewrites(var, root):
    """Value a record_only var currently has in the docs, read through its rewrite pattern."""
    for rw in var.get("rewrites", []):
        pre, _, post = rw["pattern"].partition("{v}")
        # without a closing literal a lazy group would stop after one character: take an identifier
        # then; never accept a placeholder such as <mod>
        rx = re.compile(re.escape(pre) + (r"(.+?)" + re.escape(post) if post else r"([A-Za-z0-9_]+)"))
        for f in rw["files"]:
            p = os.path.join(root, f)
            if os.path.isfile(p):
                for m in rx.finditer(read_text(p)[0]):
                    if "<" not in m.group(1) and ">" not in m.group(1):
                        return m.group(1)
    return var.get("default")


# ------------------------------------------------------------------- design scan
SRC_EXT = (".v", ".sv", ".vp", ".svp", ".vg")
HDR_EXT = (".vh", ".svh", ".h", ".inc")
FL_EXT = (".f", ".flist", ".vc")
SKIP_DIRS = {"tb", "testbench", "sim", "simulation", "verif", "verification", "test", "tests",
             ".git", "__pycache__", "obj_dir", "work", "csrc"}
IP_DIRS = {"ip", "ips", "vendor", "third_party", "thirdparty", "3rdparty"}
GATE_DIRS = {"syn", "synth", "netlist", "netlists", "gate", "pnr", "apr", "layout"}
LIB_HINTS = ("stdcell", "std_cell", "stdcells", "lib", "libs", "libraries", "foundry")
BACKUP_RE = re.compile(r"(\.bak|\.orig|\.old|\.swp|~)$|^#")
TB_RE = re.compile(r"(^tb_|_tb\.|_tb_|^test_|_test\.)", re.I)
COMMENT_RE = re.compile(r"/\*.*?\*/|//[^\n]*", re.S)
MOD_RE = re.compile(r"^\s*(?:module|macromodule)\s+(?:automatic\s+|static\s+)?(\w+)", re.M)
IFC_RE = re.compile(r"^\s*(?:interface|program)\s+(?:automatic\s+|static\s+)?(\w+)", re.M)
PKG_RE = re.compile(r"^\s*package\s+(?:automatic\s+|static\s+)?(\w+)\s*;", re.M)
IMPORT_RE = re.compile(r"\bimport\s+(\w+)\s*::")
INCLUDE_RE = re.compile(r'`include\s+"([^"]+)"')
DEFINE_RE = re.compile(r"^\s*`define\s+\w+", re.M)
INST_RE = re.compile(r"^\s*([A-Za-z_]\w*)\b\s*(?:#\s*\((?:[^()]|\([^()]*\))*\)\s*)?([A-Za-z_]\w*)\s*(?:\[[^\]]*\]\s*)?\(", re.M)
KEYWORDS = set("""module macromodule endmodule interface endinterface program endprogram package endpackage
if else for foreach while do case casex casez endcase assign always always_ff always_comb always_latch
initial final function endfunction task endtask begin end fork join join_any join_none wire reg logic
bit byte int integer input output inout parameter localparam generate endgenerate genvar return
typedef struct union enum class endclass virtual import export assert assume cover property sequence
default disable wait repeat forever posedge negedge or and not nand nor xor xnor buf bufif0 bufif1
notif0 notif1 pmos nmos cmos tran tranif0 tranif1 rtran pullup pulldown supply0 supply1 tri real
string void automatic static const signed unsigned var specify endspecify defparam primitive
endprimitive table endtable config endconfig""".split())
STR_RE = re.compile(r'"(?:\\.|[^"\\\n])*"')
MACRO_USE_RE = re.compile(r"`([A-Za-z_]\w*)")
DEFINE_NAME_RE = re.compile(r"^\s*`define\s+(\w+)", re.M)
COND_RE = re.compile(r"^\s*`(ifdef|ifndef|elsif|else|endif)\b\s*(\w*)")
PLUSDEF_RE = re.compile(r"\+define\+([^\s]+)")
# an instance starts a statement: the previous code line ends one (or is a directive)
PREV_OK_RE = re.compile(r"(?:[;)]|\b(?:begin|end|generate|else|endgenerate|endcase)(?:\s*:\s*\w+)?)\s*$")
DIRECTIVES = set("""define undef undefineall ifdef ifndef elsif else endif include timescale celldefine
endcelldefine resetall default_nettype pragma protect endprotect protected endprotected line begin_keywords
end_keywords unconnected_drive nounconnected_drive __FILE__ __LINE__ uselib default_decay_time
default_trireg_strength delay_mode_distributed delay_mode_path delay_mode_unit delay_mode_zero
accelerate noaccelerate suppress_faults nosuppress_faults enable_portfaults disable_portfaults""".split())
STD_PKGS = {"std", "uvm_pkg"}
REG_COLS = ("RegName", "FieldName", "OffsetAddr", "EndAddr", "BitEnd")


def _classify(path, text):
    parts = [x.lower() for x in _posix(path).split("/")]
    name = parts[-1]
    if BACKUP_RE.search(name):
        return "skip:backup"
    if TB_RE.search(name):
        return "skip:testbench"
    if name.endswith(".vg") or "netlist" in name or set(parts[:-1]) & GATE_DIRS:
        return "gate"
    if name.endswith((".vp", ".svp")) or "`pragma protect" in text or "`protect" in text or set(parts[:-1]) & IP_DIRS:
        return "ip"
    if "`celldefine" in text and any(h in p for p in parts[:-1] for h in LIB_HINTS):
        return "lib"
    if name.endswith(HDR_EXT):
        return "header"
    body = COMMENT_RE.sub("", text)
    if DEFINE_RE.search(body) and not (MOD_RE.search(body) or PKG_RE.search(body) or IFC_RE.search(body)
                                       or re.search(r"^\s*class\s", body, re.M)):
        return "define"
    if PKG_RE.search(body):
        return "package"
    return "rtl"


def _strip(text):
    """Comments and string literals blanked; line numbers kept."""
    return STR_RE.sub('""', COMMENT_RE.sub(lambda m: "\n" * m.group(0).count("\n"), text))


def _cond_lines(lines):
    """Per line: (enclosing `ifdef/`ifndef branches, inside a `define body)."""
    stack, out, in_def = [], [], False
    for line in lines:
        m = COND_RE.match(line)
        if m:
            d, n = m.groups()
            if d in ("ifdef", "ifndef"):
                stack.append("`%s %s" % (d, n))
            elif d == "elsif" and stack:
                stack[-1] = "`elsif %s" % n
            elif d == "else" and stack:
                stack[-1] = "`else of " + stack[-1]
            elif d == "endif" and stack:
                stack.pop()
        is_def = in_def or bool(re.match(r"\s*`define\b", line))
        out.append((" / ".join(stack), is_def))
        in_def = is_def and line.rstrip().endswith("\\")
    return out


def _hdl_facts(body):
    """Instances (type, name, condition, line) and macro uses (name, condition, line) of a stripped body."""
    lines = body.split("\n")
    cond = _cond_lines(lines)
    starts, pos = [], 0
    for l in lines:
        starts.append(pos)
        pos += len(l) + 1
    insts = []
    for m in INST_RE.finditer(body):
        typ, inst = m.groups()
        if typ in KEYWORDS or inst in KEYWORDS:
            continue
        ln = bisect.bisect_right(starts, m.start(1)) - 1
        if cond[ln][1]:
            continue
        prev = next((l.strip() for l in reversed(lines[:ln]) if l.strip()), "")
        if prev and not prev.startswith("`") and not PREV_OK_RE.search(prev):
            continue
        insts.append((typ, inst, cond[ln][0], ln + 1))
    uses = []
    for ln, l in enumerate(lines):
        if COND_RE.match(l) or re.match(r"\s*`(?:undef|include)\b", l):
            continue
        dm = re.match(r"\s*`define\s+\w+", l)
        for m in MACRO_USE_RE.finditer(l, dm.end() if dm else 0):
            if m.group(1) not in DIRECTIVES:
                uses.append((m.group(1), cond[ln][0] or ("`define body" if cond[ln][1] else ""), ln + 1))
    switches = {m.group(2) for l in lines for m in [COND_RE.match(l)] if m and m.group(2)}
    return insts, uses, switches


def _fl_flag(p):
    """-F when the list's relative entries resolve against its own directory, else -f."""
    d, own, other = os.path.dirname(p), 0, 0
    try:
        lines = open(p, encoding="utf-8", errors="replace").read().splitlines()
    except OSError:
        return "-f"
    for l in lines:
        l = l.split("//")[0].strip()
        if l.startswith("+incdir+"):
            l = l[len("+incdir+"):].split("+")[0]
        elif l[:3] in ("-f ", "-F ", "-v ", "-y "):
            l = l[3:].strip()
        elif l.startswith(("+", "-")):
            continue
        if not l or l.startswith("$") or os.path.isabs(l):
            continue
        if os.path.exists(os.path.join(d, l)):
            own += 1
        else:
            other += 1
    return "-F" if own and own >= other else "-f"


def scan_design(root):
    a = load_answers(root)
    repo = repo_of(root)
    droot = design_root(root, a)
    rdir = a["answers"].get("rtl_dir") or droot
    base = resolve(repo, rdir)
    res = {"design_root": droot, "rtl_dir": rdir, "stats": {}, "suggestions": {}, "tops": [], "warnings": []}
    if not os.path.isdir(base):
        res["warnings"].append("scan root %s does not exist yet" % rdir)
        return res
    files, filelists, csvs = [], [], []
    for d, dirs, fs in os.walk(base):
        dirs[:] = sorted(x for x in dirs if x.lower() not in SKIP_DIRS)
        for f in sorted(fs):
            p = os.path.join(d, f)
            low = f.lower()
            if low.endswith(SRC_EXT + HDR_EXT):
                files.append(p)
            elif low.endswith(FL_EXT):
                filelists.append(p)
            elif low.endswith(".csv"):
                csvs.append(p)
    info = {}
    for p in files:
        try:
            text = open(p, encoding="utf-8", errors="replace").read(2 * 1024 * 1024)
        except OSError:
            continue
        cat = _classify(os.path.relpath(p, base), text)
        body = _strip(text) if not cat.startswith("skip") else ""
        insts, uses, switches = _hdl_facts(body) if body else ([], [], set())
        info[p] = {"cat": cat, "mods": MOD_RE.findall(body), "ifcs": IFC_RE.findall(body),
                   "pkgs": PKG_RE.findall(body), "imports": set(IMPORT_RE.findall(body)),
                   "includes": INCLUDE_RE.findall(COMMENT_RE.sub("", text)) if body else [],
                   "defines": set(DEFINE_NAME_RE.findall(body)), "uses": uses, "switches": switches,
                   "insts": insts if cat in ("rtl", "ip", "package") else []}
    stats = {}
    for i in info.values():
        stats[i["cat"]] = stats.get(i["cat"], 0) + 1
    res["stats"] = stats

    def R(p):
        return repo_rel(repo, p)

    def by(c):
        return [p for p in sorted(info) if info[p]["cat"] == c]

    # modules / hierarchy
    defined = {}
    for p, i in info.items():
        for m in i["mods"]:
            defined.setdefault(m, []).append(p)
    for m, ps in sorted(defined.items()):
        if len(ps) > 1:
            res["warnings"].append("module %s defined in %d files: %s" % (m, len(ps), ", ".join(R(x) for x in ps)))
    children = {}
    for p, i in info.items():
        if i["cat"] not in ("rtl", "ip", "package"):
            continue
        for m in i["mods"]:
            children.setdefault(m, set())
        own = i["mods"][0] if i["mods"] else None
        for typ, _inst, _cond, _ln in i["insts"]:
            if not own:
                continue
            children.setdefault(own, set()).add(typ)
    instantiated = set(c for cs in children.values() for c in cs)
    known = set(defined) | set(n for i in info.values() for n in i["ifcs"])
    missing = sorted(c for c in instantiated if c not in known)
    plain, condl = [], []
    for c in missing:
        sites = [(p, cd, ln) for p, i in info.items() for t, _n, cd, ln in i["insts"] if t == c]
        if all(cd for _p, cd, _l in sites):
            condl.append("%s [%s - %s:%d]" % (c, sites[0][1], R(sites[0][0]), sites[0][2]))
        else:
            plain.append(c)
    if plain:
        res["warnings"].append("instantiated but not defined in the scan (IP/library missing?): %s" % ", ".join(plain[:20]))
    if condl:
        res["warnings"].append("instantiated only under a conditional branch and not defined in the scan "
                               "(missing only when that branch is compiled): %s" % "; ".join(condl[:10]))

    # packages: imported but defined nowhere in the scan
    pkg_def = set(n for i in info.values() for n in i["pkgs"])
    miss_pkg = {}
    for p, i in info.items():
        for n in i["imports"]:
            if n not in pkg_def and n not in STD_PKGS:
                miss_pkg.setdefault(n, []).append(R(p))
    if miss_pkg:
        res["warnings"].append("package imported but not defined in the scan (package file missing from the design tree?): %s"
                               % "; ".join("%s (%s)" % (n, ", ".join(ps[:2])) for n, ps in sorted(miss_pkg.items())[:20]))

    # macros: used but `defined nowhere in the scan (sources, headers, design file lists' +define+)
    mdef = set(n for i in info.values() for n in i["defines"])
    for fl in filelists:
        try:
            mdef |= {y.split("=")[0] for x in PLUSDEF_RE.findall(open(fl, encoding="utf-8", errors="replace").read())
                     for y in x.split("+") if y}
        except OSError:
            pass
    undef = {}
    for p, i in info.items():
        for n, cd, ln in i["uses"]:
            if n not in mdef:
                undef.setdefault(n, []).append((cd, R(p), ln))
    hard = {n: s for n, s in undef.items() if any(not cd for cd, _p, _l in s)}
    soft = {n: s for n, s in undef.items() if n not in hard}
    fmt = lambda d: "; ".join("%s (%s:%d)" % (n, s[0][1], s[0][2]) for n, s in sorted(d.items())[:15])
    if hard:
        res["warnings"].append("macro used outside any `ifdef but `defined nowhere in the scan - compile fails unless "
                               "a +define+ / rtl_define.f supplies it: %s" % fmt(hard))
    if soft:
        res["warnings"].append("macro used only under `ifdef / in a `define body and `defined nowhere in the scan: %s" % fmt(soft))
    sw = sorted(set(n for i in info.values() for n in i["switches"]) - mdef)
    res["switches"] = sw

    def size(m, seen=None):
        seen = seen if seen is not None else set()
        if m in seen:
            return 0
        seen.add(m)
        return 1 + sum(size(c, seen) for c in children.get(m, ()) if c in defined)
    rtl_mods = [m for p in by("rtl") for m in info[p]["mods"]]
    tops = sorted((m for m in rtl_mods if m not in instantiated), key=lambda m: -size(m))
    res["tops"] = [{"module": m, "instances_below": size(m) - 1, "file": R(defined[m][0])} for m in tops]

    # rtl_files: packages (import order) then RTL
    pkgs = by("package")
    order, placed = [], set()
    pkg_of = {n: p for p in pkgs for n in info[p]["pkgs"]}

    def place(p, stack=()):
        if p in placed or p in stack:
            return
        for imp in sorted(info[p]["imports"]):
            if imp in pkg_of and pkg_of[imp] != p:
                place(pkg_of[imp], stack + (p,))
        placed.add(p)
        order.append(p)
    for p in pkgs:
        place(p)
    rtl_list = [R(p) for p in order + by("rtl")]
    fl_rank = sorted(filelists, key=lambda p: (0 if re.search(r"rtl|design|top|src", os.path.basename(p), re.I) else 1, len(p)))
    sugg = {}
    skipped = ", ".join("%s %d" % (k, v) for k, v in sorted(stats.items()) if k.startswith("skip")) or "none"
    if fl_rank:
        fl0 = _fl_flag(fl_rank[0])
        sugg["rtl_files"] = {"value": [fl0 + " " + R(fl_rank[0])], "confidence": "high",
                             "reasons": ["design filelist found: %s - referencing it keeps the list maintained by the design side" % R(fl_rank[0])]
                             + (["its relative entries resolve against its own directory - referenced with -F "
                                 "(paths inside the list relative to the list; VCS and wsim_oeda)"] if fl0 == "-F" else []),
                             "alternatives": [{"value": rtl_list, "note": "explicit list from the scan (%d files)" % len(rtl_list)}]
                             + [{"value": [_fl_flag(p) + " " + R(p)], "note": "other filelist"} for p in fl_rank[1:4]]}
    else:
        sugg["rtl_files"] = {"value": rtl_list, "confidence": "medium" if rtl_list else "low",
                             "reasons": ["%d package file(s) first (import order), then %d RTL file(s); skipped: %s"
                                         % (len(order), len(by("rtl")), skipped)],
                             "alternatives": []}

    # include dirs: where the `included headers actually are
    headers = {}
    for p in files:
        headers.setdefault(os.path.basename(p), []).append(p)
    inc_dirs, unresolved = [], set()
    for p, i in info.items():
        if i["cat"] in ("rtl", "package", "ip", "define", "header"):
            for inc in i["includes"]:
                hits = headers.get(os.path.basename(inc), [])
                if hits:
                    d = R(os.path.dirname(hits[0]))
                    sub = _posix(os.path.dirname(inc))
                    if sub and d.endswith(sub):
                        d = d[:-len(sub)].rstrip("/")
                    if d not in inc_dirs:
                        inc_dirs.append(d)
                else:
                    unresolved.add(inc)
    if unresolved:
        res["warnings"].append("`include not found in the scan: %s" % ", ".join(sorted(unresolved)[:20]))
    hdr_dirs = sorted({R(os.path.dirname(p)) for p in by("header")})
    sugg["include_dirs"] = {"value": sorted(inc_dirs), "confidence": "high" if inc_dirs else "medium",
                            "reasons": ["directories of the headers the sources `include"] if inc_dirs else ["no `include found"],
                            "alternatives": [{"value": hdr_dirs, "note": "every directory holding headers"}] if hdr_dirs else []}
    included = {os.path.basename(x) for i in info.values() for x in i["includes"]}
    defs = [R(p) for p in by("define") if os.path.basename(p) not in included]
    sugg["rtl_define_files"] = {"value": defs, "confidence": "medium",
                                "reasons": ["define-only files (only `define/`ifdef) that no source `includes"] if defs else ["no stand-alone macro file found"],
                                "alternatives": []}
    sugg["ip_files"] = {"value": [R(p) for p in by("ip")], "confidence": "medium",
                        "reasons": ["files under ip/vendor dirs or encrypted (.vp/.svp, `pragma protect)"], "alternatives": []}
    sugg["gate_files"] = {"value": [R(p) for p in by("gate")], "confidence": "medium",
                          "reasons": ["files under syn/netlist/gate dirs or *.vg / *netlist*"], "alternatives": []}
    sugg["std_libs"] = {"value": ["-v " + R(p) for p in by("lib")], "confidence": "low",
                        "reasons": ["`celldefine files under lib/stdcell dirs - check against the foundry kit"], "alternatives": []}
    sugg["rtl_tops"] = {"value": [t["module"] for t in res["tops"][:1]], "confidence": "medium" if res["tops"] else "low",
                        "reasons": ["module not instantiated by any other RTL module, largest hierarchy first"],
                        "alternatives": [{"value": [t["module"]], "note": "%d instances below (%s)" % (t["instances_below"], t["file"])}
                                         for t in res["tops"][1:6]]}
    # register table: CSVs with the RalGen columns, anywhere under the design root or the
    # spec directory (a register table often ships with the design documents); without a
    # recorded spec_dir the usual spec locations are searched
    droot_abs = resolve(repo, droot)
    sdir = a["answers"].get("spec_dir")
    spec_roots = ([sdir] if sdir and sdir != "none" else
                  [] if sdir == "none" else ["verify/docs/spec", "docs/spec", "spec"])
    reg_csvs = set(csvs) | set(glob.glob(os.path.join(droot_abs, "**", "*.csv"), recursive=True))
    for sr in spec_roots:
        sp = resolve(repo, sr)
        if os.path.isdir(sp):
            reg_csvs |= set(glob.glob(os.path.join(sp, "**", "*.csv"), recursive=True))
    regs = []
    for p in sorted(reg_csvs):
        try:
            with open(p, encoding="utf-8", errors="replace", newline="") as f:
                for row in csv.reader(f):
                    if any(c.strip() for c in row):
                        if all(c in row for c in REG_COLS):
                            regs.append(R(p))
                        break
        except (OSError, csv.Error):
            pass
    sugg["reg_table"] = {"value": regs[0] if regs else None,
                         "confidence": "high" if len(regs) == 1 else ("medium" if regs else "low"),
                         "reasons": ["CSV with the RalGen columns %s" % "/".join(REG_COLS)] if regs else ["no CSV with the RalGen columns found under the design root or %s" % (", ".join(spec_roots) or "a spec directory")],
                         "alternatives": [{"value": r, "note": "also matches"} for r in regs[1:5]]}
    # diff against what is recorded / written now
    vb = var_by_id(registry())
    for k, s in sugg.items():
        cur = a["answers"].get(k)
        if cur is None and k in vb and vb[k]["kind"] == "filelist_block":
            cur = current_value(vb[k], root)
        if isinstance(s["value"], list) and isinstance(cur, list):
            s["diff"] = {"added": [x for x in s["value"] if x not in cur], "removed": [x for x in cur if x not in s["value"]]}
        s["current"] = cur
    res["suggestions"] = sugg
    return res


# ----------------------------------------------------------------------- detect
def _python_candidates(eda_root=None):
    seen, out = set(), []
    eda = []   # Python / Anaconda installs under the shared EDA root, up to <root>/<Vendor>/<ver>/bin
    for er in [x for x in (eda_root, os.environ.get("EDA_ROOT")) if x]:
        er = os.path.expandvars(er)
        for pat in ("*/bin/python3", "*/*/bin/python3", "*/*/*/bin/python3"):
            eda += sorted(p for p in glob.glob(os.path.join(er, pat))
                          if re.search(r"python|conda", p[len(er):], re.I))
    for c in [_which("python3"), _which("python"), "/opt/anaconda3/bin/python", "/usr/bin/python3"] + eda:
        if not c or c in seen or not os.path.exists(c):
            continue
        seen.add(c)
        rc, _ = _run([c, "-c", "import openpyxl"])
        out.append({"value": c, "note": "openpyxl ok" if rc == 0 else "no openpyxl"})
    return out


def _hdl_dirs(repo, maxdepth=3):
    out = []
    skip = {"verify", "sim", "deliver_bridge", ".git", ".claude", "docs", "tools"}
    for entry in sorted(os.listdir(repo)):
        top = os.path.join(repo, entry)
        if entry in skip or not os.path.isdir(top):
            continue
        n = 0
        for d, dirs, fs in os.walk(top):
            if d[len(top):].count(os.sep) >= maxdepth:
                dirs[:] = []
            n += sum(1 for f in fs if f.lower().endswith(SRC_EXT + HDR_EXT))
        if n:
            out.append({"value": entry, "note": "%d HDL files" % n})
    return out


# ------------------------------------------------------------------ shell setup
SHELL_TAG = "# verification-flow toolchain (added by /new-project)"


def _home_rel(path):
    """$HOME-relative form for shell rc lines. '~' and '$HOME' prefixes are normalized textually
    (never resolved against the user running new_project.py); a path under the real home is
    folded to $HOME, any other absolute path is kept as-is."""
    p = _posix(str(path).strip())
    if p.startswith("-") or p.startswith("$") or "/" not in p:
        # compiler flags (-I/usr/include), variable references ($EDA_ROOT/...) and non-path
        # values: verbatim
        return p
    if p.startswith("~"):
        p = "$HOME/" + p.lstrip("~").lstrip("/")
    elif not p.startswith("$HOME") and not p.startswith("/"):
        home = _posix(os.path.expanduser("~")).rstrip("/") + "/"
        ap = _posix(os.path.abspath(p))
        p = ("$HOME/" + ap[len(home):]) if ap.startswith(home) else ap
    return re.sub(r"//+", "/", p)


def shell_setup_lines(shell, entries):
    """rc lines for the entries: [('env', NAME, VALUE), ('source', '', FILE), ('path', '', DIR),
    ('site', INIT, MODULES)]. csh/tcsh: setenv + the suite bin/ on path (the OSS CAD Suite
    `environment` is a POSIX-sh script and cannot be sourced from csh); bash/zsh: export + source.
    'site' is the site EDA environment: its init script (sourced only when present) followed by
    `module load <MODULES>`, written as one if-block (one rc element)."""
    out = ["", SHELL_TAG]
    for kind, a, b in entries:
        if kind == "env":
            out.append('setenv %s "%s"' % (a, b) if shell == "csh" else 'export %s="%s"' % (a, b))
        elif kind == "source":
            out.append('source "%s"' % b)
        elif kind == "path":
            out.append('set path = ( "%s" $path )' % b if shell == "csh" else 'export PATH="%s:$PATH"' % b)
        elif kind == "site":
            load = ("    module load %s" % " ".join(b)) if b else ""
            if a and shell == "csh":
                out.append("\n".join(x for x in ('if ( -f "%s" ) then' % a, '    source "%s"' % a, load, "endif") if x))
            elif a:
                out.append("\n".join(x for x in ('if [ -f "%s" ]; then' % a, '    source "%s"' % a, load, "fi") if x))
            elif load:
                out.append(load.strip())
    return out


def _rc_line_present(line, existing):
    """True when an equivalent line is already in the rc file, compared line by line: the same
    variable set (comments do not count), or a source/path line carrying the same quoted path.
    A substring inside an unrelated line does not count - a hand-written tool line containing
    /project/eda is not an existing EDA_ROOT setting."""
    if line.startswith("if ") and "\n" in line:   # site block: present when its init is sourced
        line = next(l.strip() for l in line.split("\n") if l.strip().startswith("source "))
    if line.startswith("module load "):
        want = set(line.split()[2:])
        return any(want <= set(el.split()[2:]) for el in existing.splitlines() if el.strip().startswith("module load "))
    qs = re.findall(r'"([^"]*)"', line)
    if line.startswith("source ") and qs:
        return any(el.lstrip().startswith("source ") and qs[0] in re.findall(r'"([^"]*)"', el)
                   for el in existing.splitlines())
    if ("set path" in line or "PATH=" in line) and qs:
        # a PATH line - compare by the dir it adds, not by the variable (PATH is always set);
        # the bash form quotes "<dir>:$PATH", so drop the tail after the colon
        d = qs[0].split(":")[0]
        for el in existing.splitlines():
            if ("set path" not in el and "PATH=" not in el):
                continue
            el_qs = re.findall(r'"([^"]*)"', el)
            toks = []
            for x in re.split(r'[()\s:]', el.replace("export PATH=", "").replace("set path =", "").replace("=", "")):
                x = x.strip('"').strip()
                if x and x not in ("$path", "$PATH"):
                    toks.append(x)
            if d in toks or d in el_qs:
                return True
        return False
    m = re.match(r"setenv\s+(\w+)\s", line) or re.match(r"export\s+(\w+)=", line)
    if m:
        return re.search(r"^\s*(?:setenv\s+%s\s|export\s+%s=)" % (m.group(1), m.group(1)), existing, re.M) is not None
    return False


def _rc_env_value(var, existing):
    """The value the rc file currently sets for var (first match), or None."""
    m = re.search(r'^\s*(?:setenv\s+%s\s+(?:"([^"]*)"|(\S+))|export\s+%s=(?:"([^"]*)"|(\S+)))' % (var, var),
                  existing, re.M)
    if not m:
        return None
    return next((g.strip('"') for g in m.groups() if g is not None), None)


def _eda_expand(s, eda):
    """s with $EDA_ROOT / ${EDA_ROOT} replaced by the EDA root value, so a line written in the
    $EDA_ROOT/... form and its absolute spelling compare as the same line."""
    if not eda:
        return s
    eda = eda.rstrip("/")
    return s.replace("${EDA_ROOT}", eda).replace("$EDA_ROOT", eda)


SHELL_RC = {"csh": "~/.cshrc", "bash": "~/.bashrc", "zsh": "~/.zshrc"}


def _shell_kind(name):
    """csh | bash | zsh of a shell path or name; '' when it is none of them."""
    n = (name or "").rsplit("/", 1)[-1].lower()
    return next((k for k in ("csh", "zsh", "bash") if k in n), "")


def _login_shell():
    """The login shell of the user database (local or NIS/LDAP); '' where there is none (Windows)."""
    try:
        import pwd
        return pwd.getpwuid(os.getuid()).pw_shell or ""
    except (ImportError, KeyError, AttributeError):
        return ""


def rc_shell(override=None):
    """The shell whose rc gets the tool env. The login shell counts, not $SHELL: a terminal, a job or
    Claude Code itself may run with another $SHELL. An unknown shell means csh (user decision)."""
    if override:
        return override
    login, env = _login_shell(), os.environ.get("SHELL") or ""
    kl, ke = _shell_kind(login), _shell_kind(env)
    if kl and ke and kl != ke:
        die("the login shell is %s (%s) but $SHELL is %s (%s): ask the user which one starts their terminals and rerun "
            "with --shell %s or --shell %s" % (login, SHELL_RC[kl], env, SHELL_RC[ke], kl, ke))
    return kl or ke or "csh"


def write_shell_setup(entries, shell_override, doit, replace=False):
    """Append the tool-env lines to the login shell rc: SHELL_RC of rc_shell(). Dry-run by default: returns
    (rc_file, add_lines, skipped, replaced); writes only with doit=True. Existing lines are kept,
    except with replace=True: a variable the rc sets to a different value gets its setenv/export
    line(s) rewritten in place (the rc is first copied to <rc>.bak)."""
    kind = rc_shell(shell_override)
    rc = os.path.expanduser(SHELL_RC[kind])
    lines = shell_setup_lines(kind, [(k, _home_rel(a) if k == "site" and a else a,
                                      v if k == "site" else _home_rel(v)) for k, a, v in entries])
    existing = read_text(rc)[0] if os.path.isfile(rc) else ""
    # the EDA root the comparison expands: the value being written, else the rc's, else the shell's
    eda = (next((v for k, a, v in entries if k == "env" and a == "EDA_ROOT"), None)
           or _rc_env_value("EDA_ROOT", existing) or os.environ.get("EDA_ROOT"))
    existing_x = _eda_expand(existing, eda)
    add, skipped, replaced = [], [], []
    for l in lines:
        if l == SHELL_TAG or l == "" or not _rc_line_present(_eda_expand(l, eda), existing_x):
            add.append(l)
            continue
        m = re.match(r"(?:setenv|export)\s+(\w+)", l)
        if m and "PATH=" not in l and "set path" not in l:
            cur = _rc_env_value(m.group(1), existing)
            proposed = _rc_env_value(m.group(1), l)
            if cur is not None and _eda_expand(cur, eda) != _eda_expand(proposed or "", eda):
                if replace:
                    replaced.append((m.group(1), cur, l))
                else:
                    skipped.append(l + "   (rc holds a different value: %s - rerun with --replace to rewrite it)" % cur)
            else:
                skipped.append(l)
        else:
            skipped.append(l)
    if not any(l and l != SHELL_TAG for l in add):
        add = []                       # nothing new: no orphan tag header
    if doit and replaced:
        shutil.copy2(rc, rc + ".bak")
        text, nl = read_text(rc)
        for var, _cur, l in replaced:
            text = re.sub(r"^[ \t]*(?:setenv[ \t]+%s[ \t]|export[ \t]+%s=)[^\n]*$" % (var, var),
                          lambda _m: l, text, flags=re.M)
        write_text(rc, text, nl)
    if doit and add:
        with open(rc, "a", encoding="utf-8", newline="") as f:
            f.write("\n".join(add) + "\n")
    return rc, add, skipped, replaced


# ------------------------------------------------------------- oEDA toolchain
# Recommended versions: docs/framework/eda_setup.md "Recommended toolchain" (single home).
VERILATOR_RECOMMENDED = (5, 54)
VERILATOR_GUESS = ("~/tools/oss-cad-suite/bin/verilator", "/opt/oss-cad-suite/bin/verilator",
                   "/tools/oss-cad-suite/bin/verilator", "/usr/local/oss-cad-suite/bin/verilator")
UVM_GUESS = ("~/tools/uvm-1.2", "/opt/uvm-1.2", "/tools/uvm-1.2", "/usr/local/uvm-1.2")
VENDOR_HINTS = ("synopsys", "/vcs", "questa", "mentor", "xcelium", "cadence", "/etc/uvm")
TOOLCHAIN_IDS = ("verilator", "uvm_home", "lz4", "wave_viewer", "vcs", "verdi_home")   # P2 ids reported by toolchain_findings()
WAVE_VIEWERS = ("surfer", "gtkwave")


def verilator_info():
    """First Verilator found (PATH, then the usual OSS CAD Suite places) -> dict or None."""
    w = _which("verilator")
    cands = [w] if w else [os.path.expanduser(c) for c in VERILATOR_GUESS] + \
        sorted(glob.glob(os.path.expanduser("~/*/oss-cad-suite*/bin/verilator")))
    for c in cands:
        if c and os.path.isfile(c):
            rc, out = _run([c, "--version"])
            m = re.search(r"Verilator\s+(\d+)\.(\d+)", out)
            return {"path": c, "on_path": bool(w), "version": (int(m.group(1)), int(m.group(2))) if m else None,
                    "text": out.strip().split("\n")[0] if out.strip() else ""}
    return None


def uvm_info(path):
    """UVM tree at path -> {path, version '1.2'|..., origin accellera|vendor|unknown} or None."""
    if not path or not os.path.isfile(os.path.join(path, "src", "uvm_pkg.sv")):
        return None
    ver = None
    vd = os.path.join(path, "src", "macros", "uvm_version_defines.svh")
    if os.path.isfile(vd):
        txt = read_text(vd)[0]
        ma = re.search(r"^`define\s+UVM_MAJOR_REV\s+(\d+)", txt, re.M)
        mi = re.search(r"^`define\s+UVM_MINOR_REV\s+(\w+)", txt, re.M)
        if ma and mi:
            ver = "%s.%s" % (ma.group(1), mi.group(1))
    low = os.path.realpath(path).replace("\\", "/").lower()
    vcs_home = (os.environ.get("VCS_HOME") or "").lower()
    if any(h in low for h in VENDOR_HINTS) or (vcs_home and low.startswith(vcs_home)):
        origin = "vendor"
    elif any("accellera" in read_text(f)[0].lower()
             for f in glob.glob(os.path.join(path, "*.txt")) + glob.glob(os.path.join(path, "README*"))):
        origin = "accellera"
    else:
        origin = "unknown"
    return {"path": path, "version": ver, "origin": origin}


def _oss_bin_dir():
    """bin/ of the OSS CAD Suite that provides verilator (its environment also ships surfer/gtkwave)."""
    v = verilator_info()
    if v and os.path.isdir(os.path.dirname(v["path"])):
        return os.path.dirname(v["path"])
    return None


SUITE_BIN_GUESS = ("~/tools/oss-cad-suite/bin", "/opt/oss-cad-suite/bin", "/tools/oss-cad-suite/bin",
                   "/usr/local/oss-cad-suite/bin")


def _suite_bin_dirs():
    """Candidate bin/ dirs of an installed OSS CAD Suite: the dir that provides verilator
    first, then the usual locations and ~/*/oss-cad-suite*/bin. A viewer is 'installed' when
    it sits in any of them even if the session's PATH does not include them (the session shell
    rarely has the suite environment sourced)."""
    out = []
    for p in [_oss_bin_dir()] + [os.path.expanduser(g) for g in SUITE_BIN_GUESS] + \
            sorted(glob.glob(os.path.expanduser("~/*/oss-cad-suite*/bin"))):
        if p and os.path.isdir(p) and p not in out:
            out.append(p)
    return out


def _sibling_tools(verilator_path, tools):
    """Standalone installs next to Verilator under a shared tools root:
    <root>/<Vendor>/<tool>-<version>/bin/<tool> (root = three levels above the verilator bin),
    or directly <root>/<tool>-*/bin/<tool>. Some sites install every tool separately instead of
    one OSS CAD Suite; their bin dirs often sit outside the session PATH."""
    out = {t: [] for t in tools}
    binp = os.path.dirname(os.path.normpath(verilator_path))          # .../<ver>/bin
    root = os.path.dirname(os.path.dirname(os.path.dirname(binp)))    # shared tools root (maybe)
    if not os.path.isdir(root):
        return out
    for t in tools:
        pats = [os.path.join(root, "*", "*", "bin", t),          # <Vendor>/<tool>-<ver>/bin
                os.path.join(root, t + "-*", "bin", t)]          # <tool>-<ver>/bin
        seen = set()
        for pat in pats:
            for p in sorted(glob.glob(pat)):
                if os.path.isfile(p) and p not in seen:
                    seen.add(p)
                    out[t].append(p)
    return out


def _viewer_version(path):
    """'surfer x.y' / 'gtkwave [v]x.y[.z]' or '' - best effort, empty on failure."""
    name = os.path.basename(path).lower()
    rc, out = _run([path, "--version" if "surfer" in name else "-V"], timeout=30)
    m = re.search(r"(\d+\.\d+(\.\d+)?)", out or "")
    return m.group(1) if m else ""


VCS_RELEASE_RE = re.compile(r"\b[A-Z]-20\d\d\.\d\d(?:-[A-Z]*\d+)*")


def _vcs_version(path="vcs"):
    """VCS release from `vcs -ID` (e.g. X-2025.06-SP2-6); '' when vcs is absent or prints none."""
    m = VCS_RELEASE_RE.search(_run([path, "-ID"], timeout=120)[1] or "")
    return m.group(0) if m else ""


def _vcs_info():
    """VCS executable: PATH first, then $VCS_HOME/bin, then standalone installs next to
    Verilator under a shared tools root. -> dict(path, on_path) or None."""
    p = _which("vcs")
    if p:
        return {"path": p, "on_path": True}
    vh = os.path.join(os.environ.get("VCS_HOME") or "", "bin", "vcs")
    if os.path.isfile(vh):
        return {"path": vh, "on_path": False}
    v = verilator_info()
    sib = _sibling_tools(v["path"], ("vcs",))["vcs"] if v and v.get("path") else []
    if sib:
        return {"path": sib[0], "on_path": False}
    # a Synopsys tree installs VCS next to Verdi: <root>/verdi/<ver> -> <root>/vcs/<ver>/bin/vcs
    vd = _verdi_info()
    if vd and vd.get("home"):
        sroot = os.path.dirname(os.path.dirname(os.path.normpath(vd["home"])))
        hits = []
        for pat in ("vcs*/*/bin/vcs", "VCS*/*/bin/vcs", "vcs*/bin/vcs", "VCS*/bin/vcs"):
            hits += [p for p in glob.glob(os.path.join(sroot, pat)) if os.path.isfile(p)]
        if hits:
            return {"path": sorted(set(hits))[-1], "on_path": False}
    return None


def _verdi_info():
    """Verdi executable + its VCS PLI (the FSDB dumper VCS links itself from $VERDI_HOME)."""
    p = _which("verdi")
    home = os.environ.get("VERDI_HOME") or ""
    if not p and home and os.path.isfile(os.path.join(home, "bin", "verdi")):
        p = os.path.join(home, "bin", "verdi")
    if not p:
        v = verilator_info()
        sib = _sibling_tools(v["path"], ("verdi",))["verdi"] if v and v.get("path") else []
        p = sib[0] if sib else None
    if not p:
        return None
    home = home or os.path.dirname(os.path.dirname(p))   # <root>/Verdi/verdi-<ver> from the binary path
    pli = os.path.join(home, "share", "PLI", "VCS", "linux64")
    pli_ok = all(os.path.isfile(os.path.join(pli, f)) for f in ("novas.tab", "pli.a"))
    return {"path": p, "on_path": bool(_which("verdi")), "home": home, "pli_ok": pli_ok}


def _git_info():
    """'git --version' first line, or None."""
    if not _which("git"):
        return None
    rc, out = _run(["git", "--version"])
    return out.strip().splitlines()[0][:40] if rc == 0 and out.strip() else "git"


def _bash_make_flock():
    """(ok, report) for the oEDA build prerequisites: bash >= 4.3 (the run queue), flock
    (build serialization, util-linux), GNU make (the Makefiles)."""
    notes, good = [], True
    rc, out = _run(["bash", "--version"])
    m = re.search(r"version (\d+)\.(\d+)", out or "")
    bv = (int(m.group(1)), int(m.group(2))) if m else None
    if bv and bv >= (4, 3):
        notes.append("bash %d.%d" % bv)
    else:
        good = False
        notes.append("bash %s (< 4.3 - the wsim_oeda run queue needs >= 4.3)" % ("%d.%d" % bv if bv else "unknown"))
    if _which("flock"):
        notes.append("flock found")
    else:
        good = False
        notes.append("flock MISSING (build serialization needs it, util-linux)")
    rc, out = _run(["make", "--version"])
    if rc == 0 and "GNU Make" in (out or ""):
        notes.append("GNU make found")
    else:
        good = False
        notes.append("GNU make MISSING (the flow Makefiles need it)")
    return good, "; ".join(notes)


def _cxx_name():
    """The C++ compiler Verilator will use (first on PATH): 'path' plus a short version tag."""
    cxx = _which("c++") or _which("g++") or _which("clang++")
    if not cxx:
        return None, ""
    rc, o = _run([cxx, "--version"], timeout=30)
    tag = (o or "").strip().split("\n")[0][:60] if rc == 0 else ""
    return cxx, tag


def coroutine_probe(cxxflags=""):
    """(ok, compiler tag) whether the C++ compiler Verilator builds simv with compiles a
    coroutine program. Verilator --timing (every UVM build of wsim_oeda) generates coroutines and
    its verilated.mk calls the first g++ on PATH (CXX = g++, -std=gnu++17 -fcoroutines); g++ < 10
    has no <coroutine> (RHEL 8's system g++ 8.5), so the first build fails although verilator
    itself runs. ok is None when no compiler is found."""
    cxx = _which("g++") or _which("c++") or _which("clang++")
    if not cxx:
        return None, ""
    rc, o = _run([cxx, "--version"], timeout=30)
    tag = (o or "").strip().split("\n")[0][:60] if rc == 0 else cxx
    import tempfile
    d = tempfile.mkdtemp(prefix="np_coro_")
    try:
        src = os.path.join(d, "t.cpp")
        with open(src, "w") as fh:
            fh.write("#include <coroutine>\nstruct T { struct promise_type { T get_return_object() { return {}; }\n"
                     "  std::suspend_never initial_suspend() { return {}; } std::suspend_never final_suspend() noexcept "
                     "{ return {}; }\n  void return_void() {} void unhandled_exception() {} }; };\n"
                     "T f() { co_return; }\nint main() { f(); return 0; }\n")
        for std in (["-std=gnu++17", "-fcoroutines"], ["-std=c++20"]):   # verilated.mk flags first; clang: c++20
            rc, _ = _run([cxx] + std + cxxflags.split() + ["-c", src, "-o", os.path.join(d, "t.o")], timeout=60)
            if rc == 0:
                return True, tag
        return False, tag
    finally:
        shutil.rmtree(d, ignore_errors=True)


def solver_info():
    """Constraint solver for Verilator randomize() with constraints: $VERILATOR_SOLVER, else
    z3 (Verilator's default 'z3 --in'), else cvc5. -> (level, detail)."""
    env = (os.environ.get("VERILATOR_SOLVER") or "").strip()
    if env:
        exe = env.split()[0]
        if _which(exe) or os.path.isfile(exe):
            return "READY", "VERILATOR_SOLVER=%s" % env
        return "WARN", "VERILATOR_SOLVER=%s but %s is not found - constrained randomize() fails" % (env, exe)
    z3 = _which("z3")
    if z3:
        rc, o = _run([z3, "--version"], timeout=20)
        return "READY", "%s (%s)" % ((o or "z3").strip().split("\n")[0][:40], z3)
    cvc5 = _which("cvc5")
    hint = ("constrained randomize() then fails at time 0 (UVM_FATAL from the first cfg/seq randomize) - "
            "put z3 on PATH (OSS CAD Suite ships it in bin/; or the OS z3 package) or export VERILATOR_SOLVER")
    if cvc5:
        return "WARN", "z3 not on PATH, cvc5 found (%s): export VERILATOR_SOLVER='cvc5 --incremental' - %s" % (cvc5, hint)
    return "WARN", "no constraint solver (z3/cvc5) on PATH and VERILATOR_SOLVER unset: " + hint


def _sys_lz4_headers():
    """True when the OS lz4/zlib development headers are installed where compilers normally
    find them (/usr/include, Debian multiarch)."""
    for p in ("/usr/include/lz4.h", "/usr/include/x86_64-linux-gnu/lz4.h", "/usr/include/zlib.h",
              "/usr/include/x86_64-linux-gnu/zlib.h"):
        if os.path.isfile(p):
            return True
    return False


def lib_versions(out):
    """'10803 1.2.11' (LZ4_versionNumber = major*10000 + minor*100 + patch, zlibVersion) -> 'lz4 1.8.3, zlib 1.2.11'."""
    m = re.match(r"\s*(\d+)\s+(\S+)", out or "")
    if not m:
        return ""
    n = int(m.group(1))
    return "lz4 %d.%d.%d, zlib %s" % (n // 10000, n // 100 % 100, n % 100, m.group(2))


def link_probe(libs, cxxflags="", ldflags=""):
    """(ok, versions) whether the C++ compiler compiles AND links a program including the
    headers against libs (None when no compiler); versions = reported library versions.
    cxxflags/ldflags are the WSIM_OEDA_CXXFLAGS/WSIM_OEDA_LDFLAGS from the environment - the
    probe must build exactly like the waved oEDA build does (wsim_oeda passes them to
    Verilator --CFLAGS/--LDFLAGS), otherwise it reports a failure the real build does not have.
    Verilator links FST tracing with -llz4 -lz (verilated.mk), so a missing lz4/zlib development
    package makes every waved oEDA build fail at link time while -nowave builds still pass.
    Note: the probe uses the same compiler Verilator will use (the first on PATH), so a compiler
    with its own sysroot fails here exactly like the waved build will."""
    cxx = _which("c++") or _which("g++") or _which("clang++")
    if not cxx:
        return None, ""
    import tempfile
    d = tempfile.mkdtemp(prefix="np_link_")
    try:
        src, out = os.path.join(d, "t.cpp"), os.path.join(d, "t.out")
        with open(src, "w") as f:
            f.write('#include <lz4.h>\n#include <zlib.h>\n#include <cstdio>\n'
                    'int main() { printf("%d %s", LZ4_versionNumber(), zlibVersion()); return 0; }\n')
        rc, o = _run([cxx, src, "-o", out] + cxxflags.split() + list(libs) + ldflags.split(), timeout=60)
        if rc != 0:
            return False, ""
        return True, lib_versions(_run([out], timeout=20)[1])
    finally:
        shutil.rmtree(d, ignore_errors=True)


LICENSE_ERR_RE = re.compile(r"Failed to obtain license|Cannot find license file|Licensed number of users already "
                            r"reached|Unable to checkout|License checkout failed", re.I)
LICENSE_VARS = ("SNPSLMD_LICENSE_FILE", "LM_LICENSE_FILE")


def probe_vcs_license(vcs):
    """Compile + run a one-line module with vcs (no -licqueue: fail fast). -> (level, message)."""
    d = tempfile.mkdtemp(prefix="np_vcs_probe_")
    try:
        with open(os.path.join(d, "t.sv"), "w") as f:
            f.write('module t; initial begin $display("NP_PROBE_OK"); $finish; end endmodule\n')
        rc, out = _run([vcs, "-full64", "-sverilog", "t.sv", "-l", "comp.log"], timeout=600, cwd=d)
        if LICENSE_ERR_RE.search(out or ""):
            return ("FAIL", "probe: VCS compile license not obtained (%s)" % LICENSE_ERR_RE.search(out).group(0))
        if rc != 0 or not os.path.isfile(os.path.join(d, "simv")):
            first = next((l for l in (out or "").splitlines() if "rror" in l), "exit %d" % rc)
            return ("FAIL", "probe: VCS compile failed, not a license message - %s" % first.strip()[:120])
        rc, out = _run(["./simv", "-l", "sim.log"], timeout=300, cwd=d)
        if LICENSE_ERR_RE.search(out or ""):
            return ("FAIL", "probe: compiled, but the VCS runtime license was not obtained (%s)" % LICENSE_ERR_RE.search(out).group(0))
        if "NP_PROBE_OK" in (out or ""):
            return ("READY", "probe: VCS compile + run OK (licenses obtained)")
        return ("FAIL", "probe: simv exit %d without the probe output" % rc)
    finally:
        shutil.rmtree(d, ignore_errors=True)


def toolchain_findings(root=None, probe_license=False):
    """{id: (level, detail)} for the TOOLCHAIN_IDS plus the machine prerequisites
    (lsf / shell_tools / git) - /new-project P2 and check. root = the project verify/
    whose flow_env.sh holds WSIM_LSF_ENABLE."""
    reg = registry()
    lsf_on = False
    if root:
        fe = os.path.join(root, reg["flow_env_file"])
        if os.path.isfile(fe):
            lsf_on = _sh_get(read_text(fe)[0], "WSIM_LSF_ENABLE") == "TRUE"
    rec = "%d.%03d" % VERILATOR_RECOMMENDED
    doc = "docs/framework/eda_setup.md"
    out = {}
    v = verilator_info()
    if not v:
        out["verilator"] = ("WARN", "not found - install a recent OSS CAD Suite (Verilator >= %s) and source its environment (%s)" % (rec, doc))
    else:
        vs = "%d.%03d" % v["version"] if v["version"] else "unknown version"
        where = "" if v["on_path"] else " - found at %s but not on PATH: source %s in the shell that runs wsim_oeda" % (
            v["path"], os.path.join(os.path.dirname(os.path.dirname(v["path"])), "environment"))
        if not v["version"] or v["version"] < VERILATOR_RECOMMENDED:
            out["verilator"] = ("WARN", "Verilator %s is below the recommended %s: older releases reject some UVM/SV forms "
                                "(5.040: uvm_config_db #(pkg::type)::get/set, functions without a return type) - the framework "
                                "isolates the known ones under OPEN_EDA, new code may hit more; install a recent OSS CAD Suite, "
                                "or isolate each incompatible form with OPEN_EDA%s" % (vs, rec, where))
        else:
            out["verilator"] = ("WARN" if where else "READY", "Verilator %s (recommended >= %s)%s" % (vs, rec, where))
    env = os.environ.get("UVM_HOME")
    active = uvm_info(env) if env else uvm_info(os.path.expanduser("~/tools/uvm-1.2"))
    others = [u for u in [uvm_info(os.path.expanduser(g)) for g in UVM_GUESS] +
              [uvm_info(os.path.join(os.environ.get("VCS_HOME", ""), "etc", d)) for d in ("uvm-1.2", "uvm")]
              if u and (not active or os.path.realpath(u["path"]) != os.path.realpath(active["path"]))]
    good = [u for u in others if u["origin"] == "accellera" and u["version"] == "1.2"]
    fetch = "download Accellera UVM 1.2 (accellera.org, UVM downloads), unpack it to ~/tools/uvm-1.2 and export UVM_HOME"
    if not active:
        lead = "UVM_HOME=%s has no src/uvm_pkg.sv" % env if env else "UVM_HOME not set and ~/tools/uvm-1.2 missing"
        if good:
            out["uvm_home"] = ("WARN", "%s; Accellera UVM-1.2 found at %s - export UVM_HOME=%s" % (lead, good[0]["path"], good[0]["path"]))
        elif others:
            out["uvm_home"] = ("WARN", "%s; only %s (UVM %s, %s) found - a simulator-bundled UVM can carry vendor code Verilator "
                               "cannot parse; %s" % (lead, others[0]["path"], others[0]["version"], others[0]["origin"], fetch))
        else:
            out["uvm_home"] = ("WARN", "%s; no UVM found - %s" % (lead, fetch))
    elif active["version"] != "1.2":
        out["uvm_home"] = ("WARN", "UVM %s at %s: the framework targets UVM-1.2 (RAL, phasing and deprecated APIs differ in 1.1d "
                           "and IEEE 1800.2); %s" % (active["version"] or "of unknown version", active["path"], fetch))
    elif active["origin"] == "vendor":
        out["uvm_home"] = ("WARN", "UVM-1.2 at %s is simulator-bundled: it can carry vendor code Verilator cannot parse - use "
                           "Accellera UVM-1.2 for the oEDA flow (%s); VCS keeps its own via -ntb_opts uvm-1.2" % (active["path"], fetch))
    else:
        note = "" if active["origin"] == "accellera" else " (origin not identified as Accellera - check its README)"
        out["uvm_home"] = ("READY", "UVM-1.2 at %s%s%s" % (active["path"], " (Accellera, recommended)" if not note else "", note))
    # FST tracing links -llz4 -lz: without the dev packages the default (waved) oEDA build fails at link time
    if not v:
        out["lz4"] = ("WARN", "not probed - Verilator not found (FST waveforms need the lz4 and zlib development packages, %s)" % doc)
    else:
        cxxf = os.environ.get("WSIM_OEDA_CXXFLAGS", "")
        ldf = os.environ.get("WSIM_OEDA_LDFLAGS", "")
        ok, ver = link_probe(["-llz4", "-lz"], cxxf, ldf)
        if ok is None:
            out["lz4"] = ("WARN", "not probed - no C++ compiler on PATH (Verilator needs one to build simv)")
        elif ok:
            withn = " (probe used WSIM_OEDA_CXXFLAGS/LDFLAGS from the environment)" if (cxxf or ldf) else ""
            out["lz4"] = ("READY", "lz4 + zlib headers and link%s%s (FST waveform builds)" % (" - " + ver if ver else "", withn))
        elif cxxf or ldf:
            out["lz4"] = ("WARN", "the probe still fails with the current WSIM_OEDA_CXXFLAGS=%s WSIM_OEDA_LDFLAGS=%s - "
                          "check the paths (header dir in CXXFLAGS, library dir in LDFLAGS) - %s" % (cxxf, ldf, doc))
        elif _sys_lz4_headers():
            _, cxx_tag = _cxx_name()
            out["lz4"] = ("WARN", "lz4/zlib ARE installed (/usr/include) but the C++ compiler on PATH (%s) cannot see them: "
                          "it carries its own sysroot (typical for a conda/pip compiler) and skips the system include/lib "
                          "paths - every waved oEDA build fails at compile time. Fix: export WSIM_OEDA_CXXFLAGS=-I/usr/include "
                          "and WSIM_OEDA_LDFLAGS=-L/usr/lib64 (Debian: -L/usr/lib/x86_64-linux-gnu); wsim_oeda passes them to "
                          "Verilator --CFLAGS/--LDFLAGS. Or drop the conda compiler from PATH for flow shells - %s" % (cxx_tag or "compiler", doc))
        else:
            out["lz4"] = ("WARN", "lz4/zlib development headers or libraries missing: every waved oEDA build fails at link "
                          "time or compile time (-nowave still passes) - install liblz4-dev + zlib1g-dev (Debian/Ubuntu) or "
                          "lz4-devel + zlib-devel (RHEL/CentOS/Rocky) - %s" % doc)
    # Verilator --timing builds need C++20 coroutines; constrained randomize() needs a solver
    if v:
        ok, tag = coroutine_probe(os.environ.get("WSIM_OEDA_CXXFLAGS", ""))
        if ok is None:
            out["cxx_coroutines"] = ("WARN", "not probed - no C++ compiler on PATH (Verilator needs one to build simv)")
        elif ok:
            out["cxx_coroutines"] = ("READY", "C++20 coroutines compile (%s) - Verilator --timing builds" % tag)
        else:
            out["cxx_coroutines"] = ("WARN", "the C++ compiler (%s) cannot compile C++20 coroutines: every oEDA build fails "
                                     "(Verilator --timing; its makefile calls the first g++ on PATH) - put a g++ >= 10 first on PATH "
                                     "in the flow shell rc (RHEL/Rocky 8: gcc-toolset-12/13 'enable' script) - %s" % (tag, doc))
        out["solver"] = solver_info()
    # waveform viewers: optional GUIs; the OSS CAD Suite ships both, other sites install
    # each tool standalone next to Verilator; a headless server views waves elsewhere
    sib = _sibling_tools(v["path"], WAVE_VIEWERS) if v and v.get("path") else {}
    found = []
    for t in WAVE_VIEWERS:
        p = _which(t)
        if p:
            found.append((t, p, True))
            continue
        for cand in [os.path.join(b, t) for b in _suite_bin_dirs()] + sib.get(t, []):
            if os.path.isfile(cand):
                found.append((t, cand, False))
                break
    if found:
        parts = []
        for t, p, on in found:
            ver = _viewer_version(p)
            parts.append("%s%s (%s%s)" % (t, " " + ver if ver else "", p,
                                          " on PATH" if on else
                                          " - not on this session's PATH; add its bin to PATH (or source the tool environment) to use it"))
        out["wave_viewer"] = ("READY" if any(f[2] for f in found) else "WARN", "; ".join(parts))
    else:
        hint = "; looked on PATH and in %s" % (", ".join(_suite_bin_dirs()) or "the usual OSS CAD Suite locations")
        out["wave_viewer"] = ("WARN", "no FST viewer found (surfer / gtkwave - both ship with the OSS CAD Suite)%s - "
                              "optional: only needed to look at waveforms; a headless server can view them elsewhere" % hint)
    vc = _vcs_info()
    if vc:
        ver = _vcs_version(vc["path"])
        if vc["on_path"]:
            out["vcs"] = ("READY", "vcs%s (on PATH)" % ((" - " + ver) if ver else ""))
        else:   # wsim runs vcs through make from PATH: found elsewhere is not usable yet
            out["vcs"] = ("WARN", "vcs%s found at %s but not on this session's PATH - wsim cannot run it; add its bin "
                          "(or the site init / module load: shell-setup --site-init/--module) to the rc"
                          % ((" - " + ver) if ver else "", vc["path"]))
        # license: only whether it is configured (values are never printed); --probe-license tries it
        lv = [v for v in LICENSE_VARS if os.environ.get(v)]
        if probe_license:
            out["vcs_license"] = probe_vcs_license(vc["path"])
        elif lv:
            out["vcs_license"] = ("READY", "%s set (value not shown) - `check --probe-license` compiles and runs a "
                                  "one-line module to confirm both licenses" % "/".join(lv))
        else:
            out["vcs_license"] = ("WARN", "neither %s is set in this session - VCS compiles then fail with 'Cannot find "
                                  "license file' unless the site environment sets them; put them (or the site init) in "
                                  "the rc, restart Claude Code, confirm with `check --probe-license` (docs/framework/eda_setup.md)"
                                  % " nor ".join(LICENSE_VARS))
    else:
        out["vcs"] = ("WARN", "vcs not found (PATH, $VCS_HOME, installs next to Verilator or Verdi) - the VCS flow then runs as "
                      "a command list for the user (debug_agent)")
    # LSF dispatch prerequisites (the P3 switch WSIM_LSF_ENABLE lives in the project's flow_env.sh)
    bsub, bqueues = _which("bsub"), _which("bqueues")
    if bsub and bqueues:
        out["lsf"] = ("READY", "bsub and bqueues available%s" %
                      ("" if lsf_on else " - WSIM_LSF_ENABLE is FALSE, wsim runs locally"))
    elif lsf_on:
        out["lsf"] = ("WARN", "WSIM_LSF_ENABLE is TRUE but %s is not on PATH - wsim cannot dispatch; "
                      "configure LSF or turn the switch off" % ("bsub" if not bsub else "bqueues"))
    else:
        out["lsf"] = ("WARN", "LSF tools not on PATH (bsub/bqueues) - fine while WSIM_LSF_ENABLE is FALSE; "
                      "local runs only")
    good, note = _bash_make_flock()
    out["shell_tools"] = ("READY" if good else "WARN", note + "  (bash/flock/make run the oEDA builds)")
    g = _git_info()
    out["git"] = ("READY", g) if g else ("WARN", "git not on PATH - bootstrap, /new-project sync and the deploy diffing need it")
    vd = _verdi_info()
    if vd:
        if vd["pli_ok"] and not os.environ.get("VERDI_HOME"):
            out["verdi_home"] = ("WARN", "Verdi found (%s) but VERDI_HOME is not set - VCS links the FSDB dumper from it, so -fsdb "
                            "runs have no wave; export VERDI_HOME=%s in the rc" % (vd["path"], vd["home"]))
        elif vd["pli_ok"] and vd["on_path"]:
            out["verdi_home"] = ("READY", "Verdi (%s on PATH) - -fsdb dumps novas.fsdb through its VCS PLI, -gui opens it" % vd["path"])
        elif vd["pli_ok"]:
            out["verdi_home"] = ("WARN", "Verdi found via $VERDI_HOME/its install dir (%s) but not on PATH - -fsdb dumps work "
                            "(VCS PLI), -gui and opening waves do not; add its bin (or the module load) to the rc" % vd["path"])
        else:
            out["verdi_home"] = ("WARN", "Verdi found (%s) but its VCS PLI %s/share/PLI/VCS/linux64/ (novas.tab, pli.a) is "
                            "missing - VCS cannot link the FSDB dumper, -fsdb runs have no wave; check the installation" % (vd["path"], vd["home"]))
    else:
        out["verdi_home"] = ("WARN", "Verdi not found (PATH, $VERDI_HOME, installs next to Verilator) - -fsdb waveform dump "
                        "and -gui need it; plain VCS runs work without it")
    return out


EDA_MODULE_RE = re.compile(r"vcs|verdi|synopsys|snps", re.I)


def _rc_files():
    return [x for x in ("~/.cshrc", "~/.tcshrc", "~/.login", "~/.bashrc", "~/.bash_profile", "~/.profile", "~/.zshrc",
                        "~/.zprofile") if os.path.isfile(os.path.expanduser(x))]


def _module_candidates():
    """Modules to record: the ones loaded in this shell (LOADEDMODULES), else those an rc file loads."""
    out = []
    loaded = [m for m in os.environ.get("LOADEDMODULES", "").split(":") if m]
    eda = [m for m in loaded if EDA_MODULE_RE.search(m)]
    if eda:
        rest = [m for m in loaded if m not in eda]
        out.append({"value": eda, "note": "loaded in this shell (LOADEDMODULES)" + ("; also loaded: " + ", ".join(rest) if rest else "")})
    for p in _rc_files():
        mods = [m for l in read_text(os.path.expanduser(p))[0].splitlines() for h in [re.match(r"\s*module\s+(?:load|add)\s+([^#;]+)", l)] if h
                for m in h.group(1).split() if EDA_MODULE_RE.search(m)]
        if mods and all(c["value"] != mods for c in out):
            out.append({"value": mods, "note": "module load in %s" % p})
    return out


def _site_init_candidates():
    """Shared init scripts: those an rc file sources, then init/setup scripts next to the module files."""
    out, home = [], _posix(os.path.expanduser("~")).rstrip("/") + "/"

    def add(path, note):
        path = _posix(path)
        if path.startswith("/") and not path.startswith((home, "/etc/")) and os.path.isfile(path) \
                and all(c["value"] != path for c in out):
            out.append({"value": path, "note": note})
    for p in _rc_files():
        for l in read_text(os.path.expanduser(p))[0].splitlines():
            m = re.search(r"(?:^|[\s;&])(?:source|\.)\s+[\"']?(/[^\s\"';]+)", l.split("#", 1)[0])
            if m and not m.group(1).endswith("/environment"):       # the OSS CAD Suite environment is no site init
                add(m.group(1), "sourced in %s" % p)
    for d in [x for x in os.environ.get("MODULEPATH", "").split(":") if x]:
        for base in (d, os.path.dirname(d.rstrip("/"))):
            for pat in ("init*.csh", "init*.sh", "setup*.csh", "setup*.sh"):
                for f in sorted(glob.glob(os.path.join(base, pat))):
                    add(f, "next to the module files (%s) - confirm that it is the site init" % _posix(d))
    return out[:8]


def detect(root, stage=None):
    reg = registry()
    repo = repo_of(root)
    a = load_answers(root)
    scan = None
    out = {}
    tc = None   # toolchain findings, computed once on first use
    for var in stage_vars(reg, stage):
        if var["kind"] in ("detect_only", "record_only"):
            cur = a["applied"].get(var["id"]) or (infer_from_rewrites(var, root) if var.get("rewrites") else None)
        else:
            cur = current_value(var, root)
        d = {"current": cur, "default": default_of(var, root, a), "candidates": []}
        if var["id"] in TOOLCHAIN_IDS:
            tc = tc or toolchain_findings(root)
            d["status"], d["advice"] = tc[var["id"]]
        how = var.get("detect", "")
        if how.startswith("env:"):
            v = os.environ.get(how[4:])
            d["candidates"] = [{"value": v, "note": "exists" if v and os.path.isdir(v) else "path missing"}] if v else []
        elif how.startswith("path:"):
            w = _which(how[5:])
            d["candidates"] = [{"value": w, "note": "on PATH"}] if w else []
            if var["id"] == "vcs":
                vc = _vcs_info()
                if vc:
                    if not vc["on_path"]:
                        d["candidates"].append({"value": vc["path"], "note": "via $VCS_HOME, next to Verilator or next to Verdi"})
                    ver = _vcs_version(vc["path"])
                    if ver:
                        d["version"] = ver
            if var["id"] == "verdi_home":
                vd = _verdi_info()
                if vd:
                    if not vd["on_path"] or not vd["home"] or os.environ.get("VERDI_HOME") != vd["home"]:
                        d["candidates"].append({"value": vd["home"], "note": "found at %s" % vd["path"]})
                    d["pli"] = "ok" if vd["pli_ok"] else "VCS PLI missing (-fsdb fails)"
        elif how == "python":
            d["candidates"] = _python_candidates(a["answers"].get("eda_root") or a["applied"].get("eda_root"))
        elif how == "eda_root":
            v = verilator_info()
            cands = []
            if v and v.get("path"):
                cands.append(os.path.dirname(os.path.dirname(os.path.dirname(
                    os.path.dirname(os.path.normpath(v["path"]))))))   # shared root above <Vendor>/<ver>/bin
            cands += ["/project/eda", "/tools", "/opt/eda"]
            seen = set()
            for c in cands:
                c = _posix(c)
                if c and c not in seen and c != "/" and os.path.isdir(c):
                    seen.add(c)
                    d["candidates"].append({"value": c, "note": "exists (%s)" % ("contains the Verilator install" if c == cands[0] else "common location")})
        elif how == "design_root":
            d["candidates"] = _hdl_dirs(repo)
            if not any(c["value"] == DEFAULT_DESIGN_ROOT for c in d["candidates"]):
                d["candidates"].append({"value": DEFAULT_DESIGN_ROOT, "note": "framework placeholder"})
        elif how == "spec_dir":
            for c in ("verify/docs/spec", "docs/spec", "spec", "doc", "docs", design_root(root, a) + "/doc"):
                p = resolve(repo, c)
                if os.path.isdir(p):
                    n = sum(len(f) for _, _, f in os.walk(p))
                    d["candidates"].append({"value": c, "note": "%d files" % n})
            d["candidates"].append({"value": "none", "note": "pre-research mode"})
        elif how == "rtl_dir":
            dr = design_root(root, a)
            base = resolve(repo, dr)
            if os.path.isdir(base):
                d["candidates"].append({"value": dr, "note": "design root"})
                for sub in sorted(os.listdir(base)):
                    if os.path.isdir(os.path.join(base, sub)) and sub.lower() not in SKIP_DIRS:
                        d["candidates"].append({"value": repo_rel(repo, os.path.join(base, sub)), "note": ""})
        elif how.startswith("scan:"):
            scan = scan if scan is not None else scan_design(root)
            s = scan["suggestions"].get(how[5:])
            if s:
                d["candidates"] = [{"value": s["value"], "note": "scan (%s): %s" % (s["confidence"], "; ".join(s["reasons"]))}] + \
                                  [{"value": x["value"], "note": x["note"]} for x in s.get("alternatives", [])]
                if "diff" in s:
                    d["diff"] = s["diff"]
        elif how == "eda_modules":
            d["candidates"] = _module_candidates()
        elif how == "site_init":
            d["candidates"] = _site_init_candidates()
        elif how == "bsub":
            w = _which("bsub")
            d["candidates"] = [{"value": "TRUE", "note": "bsub on PATH: %s" % w}] if w else []
        elif how == "lsf_queues":
            if _which("bqueues"):
                rc, so = _run(["bqueues", "-o", "QUEUE_NAME", "-noheader"])
                d["candidates"] = [{"value": q, "note": "bqueues"} for q in so.split() if rc == 0]
        elif how == "lsf_hosts_file":
            pats = ["/lsf/conf/lsbatch/*/configdir/lsb.hosts"]
            if os.environ.get("LSF_ENVDIR"):
                pats.append(os.path.join(os.environ["LSF_ENVDIR"], "lsbatch", "*", "configdir", "lsb.hosts"))
            for p in pats:
                d["candidates"] += [{"value": f, "note": ""} for f in sorted(glob.glob(p))]
        elif how == "host":
            h = os.environ.get("HOST") or socket.gethostname()
            parts = h.split("-")
            d["candidates"] = [{"value": parts[2] if len(parts) > 2 else "", "note": "from host %s" % h}]
        out[var["id"]] = d
    return out


# ------------------------------------------------------------------- set/status
def _structured(var):
    """A json_field holding a JSON structure (no scalar type), e.g. the config `subsystems` list."""
    return var["kind"] == "json_field" and "type" not in var and not var.get("list")


def validate(var, raw):
    if _structured(var):
        if not isinstance(raw, str):
            return raw
        try:
            return json.loads(raw)
        except ValueError as e:
            die("%s: not valid JSON (%s) - give the value as JSON, or id=@file.json" % (var["id"], e))
    if var.get("list"):
        if raw.strip().lower() in NO_LIST:
            return []
        if raw.strip().startswith("["):     # a JSON array, e.g. '["a.v", "b.v"]'
            try:
                items = json.loads(raw)
            except ValueError as e:
                die("%s: starts with '[' but is not a JSON array (%s) - give a JSON array of strings or a,b,c" % (var["id"], e))
            if not all(isinstance(x, str) for x in items):
                die("%s: a JSON list value holds only strings" % var["id"])
            return [x.strip() for x in items if x.strip()]
        return [x.strip() for x in re.split(r"[,\n]", raw) if x.strip()]
    v = raw.strip()
    if var.get("type") == "bool" or var.get("validate") == "^(true|false)$":
        v = v.lower()
    if "choices" in var and v not in var["choices"]:
        die("%s: '%s' not in %s" % (var["id"], v, var["choices"]))
    if var.get("validate") and not re.match(var["validate"], v):
        die("%s: '%s' does not match %s" % (var["id"], v, var["validate"]))
    if '"' in v:
        die("%s: double quotes are not allowed" % var["id"])
    return v


def cmd_set(root, pairs, defers, src=None):
    vb = var_by_id(registry())
    a = load_answers(root)
    if src:  # prefill from another project's answers.json (values re-validated)
        with open(src, encoding="utf-8") as f:
            other = json.load(f)
        for k, v in other.get("answers", {}).items():
            if k in vb:
                a["answers"][k] = validate(vb[k], v if _structured(vb[k]) else
                                           "\n".join(v) if isinstance(v, list) else str(v))
        for k in other.get("deferred", []):
            if k in vb and k not in a["answers"] and k not in a["deferred"]:
                a["deferred"].append(k)
    for p in pairs:
        if "=" not in p:
            die("expected id=value, got '%s'" % p)
        k, raw = p.split("=", 1)
        if k not in vb:
            die("unknown variable '%s'" % k)
        if raw.startswith("@"):   # id=@file: the value is the file's content (JSON values)
            try:
                raw = read_text(os.path.abspath(raw[1:]))[0].strip()
            except OSError as e:
                die("%s: cannot read %s (%s)" % (k, raw[1:], e))
        a["answers"][k] = validate(vb[k], raw)
        if k in a["deferred"]:
            a["deferred"].remove(k)
    for k in defers:
        if k not in vb:
            die("unknown variable '%s'" % k)
        if not vb[k].get("deferrable"):
            die("%s cannot be deferred" % k)
        a["answers"].pop(k, None)
        if k not in a["deferred"]:
            a["deferred"].append(k)
    save_answers(root, a)
    print("recorded: %s" % ", ".join((["prefill:" + src] if src else []) + [p.split("=", 1)[0] for p in pairs]
                                     + ["defer:" + k for k in defers]))


def _state(v, a):
    if v["kind"] == "detect_only":
        return "check-only"
    if v["id"] in a["answers"]:
        return "answered"
    if v["id"] in a["deferred"]:
        return "deferred"
    return "pending"


def cmd_status(root, stage):
    a = load_answers(root)
    print("%-12s %-5s %-20s %-10s %-38s %s" % ("stage", "phase", "id", "state", "answer/default", "current"))
    for v in stage_vars(registry(), stage):
        cur = current_value(v, root) if v["kind"] not in ("detect_only", "record_only") else a["applied"].get(v["id"])
        ans = a["answers"].get(v["id"], default_of(v, root, a) or "")
        print("%-12s %-5s %-20s %-10s %-38s %s" % (v["stage"], v["phase"], v["id"], _state(v, a), str(ans)[:38], str(cur)[:60]))


# ------------------------------------------------------------------------ apply
def _apply_var(var, value, root, applied, dry, log):
    kind = var["kind"]
    if var.get("owner"):
        log.append("skip %s: owned by %s (check compares only)" % (var["id"], var["owner"]))
        return True
    if kind == "json_field":
        path = os.path.join(root, var["file"])
        text, nl = read_text(path)
        data = json.loads(text)
        newv = (value == "true") if var.get("type") == "bool" else value
        if data.get(var["key"]) != newv:
            data[var["key"]] = newv
            log.append("%s: %s = %s" % (var["file"], var["key"], json.dumps(newv)))
            if not dry:
                write_text(path, json.dumps(data, indent=2, ensure_ascii=False) + "\n", nl)
    elif kind == "sh_var":
        path = os.path.join(root, var["file"])
        text, nl = read_text(path)
        v = value
        if var.get("repo_path") and v and not os.path.isabs(v) and not v.startswith("$"):
            v = "$database_path/" + v
        line = '%s="%s"' % (var["var"], v)
        new, n = re.subn(r"^%s=.*$" % re.escape(var["var"]), lambda m: line, text, flags=re.M)
        if n == 0:
            die("%s: variable %s not found in %s" % (var["id"], var["var"], var["file"]))
        if new != text:
            log.append("%s: %s" % (var["file"], line))
            if not dry:
                write_text(path, new, nl)
    elif kind == "text_file":
        path = os.path.join(root, var["file"])
        content = var["template"].replace("{v}", value)
        old = read_text(path)[0] if os.path.exists(path) else None
        if old is None or old.strip() != content:
            log.append("%s: %s" % (var["file"], content))
            if not dry:
                write_text(path, content + "\n", read_text(path)[1] if old is not None else "\n")
    elif kind == "filelist_block":
        path = os.path.join(root, var["file"])
        if not os.path.exists(path):
            log.append("WARN %s: not generated yet (run --guvc first) - %s not written" % (var["file"], var["id"]))
            return False
        text, nl = read_text(path)
        lines = text.split("\n")
        s, e = _block_bounds(lines, var["start"], var["end"])
        if s is None or e is None:
            log.append("WARN %s: markers '%s' missing - appended" % (var["file"], var["start"]))
            while lines and lines[-1] == "":
                lines.pop()
            lines += ["", var["start"], var["end"], ""]
            s, e = len(lines) - 3, len(lines) - 2
        body = [var["line"].replace("{p}", render_path(x)) for x in value]
        new = "\n".join(lines[:s + 1] + body + lines[e:])
        if new != text:
            log.append("%s: %d line(s) in the '%s' block" % (var["file"], len(body), var["start"].strip("/ -")))
            if not dry:
                write_text(path, new, nl)
    elif kind == "choice_rewrite":
        old = applied.get(var["id"]) or current_value(var, root)
        if old and old != value:
            for key, snip in var["snippets"].items():
                fpath = os.path.join(root, key.split("#")[0])
                text, nl = read_text(fpath)
                if snip[old] in text:
                    log.append("%s: '%s' snippet -> '%s'" % (key.split("#")[0], old, value))
                    if not dry:
                        write_text(fpath, text.replace(snip[old], snip[value]), nl)
                else:
                    log.append("WARN %s: '%s' snippet not found - edit by hand" % (key.split("#")[0], old))
    for rw in var.get("rewrites", []):
        old = applied.get(var["id"])
        if not old or old == value:
            continue
        o, n = rw["pattern"].replace("{v}", old), rw["pattern"].replace("{v}", value)
        for f in rw["files"]:
            fpath = os.path.join(root, f)
            if not os.path.exists(fpath):
                continue
            text, nl = read_text(fpath)
            if o in text:
                log.append("%s: '%s' -> '%s' (x%d)" % (f, o, n, text.count(o)))
                if not dry:
                    write_text(fpath, text.replace(o, n), nl)
    return True


def cmd_apply(root, stage, dry, force):
    a = load_answers(root)
    todo = [v for v in stage_vars(registry(), stage) if v["id"] in a["answers"]]
    if any(v["stage"] == "project" for v in todo) and "bootstrapped_from" not in a and not force:
        die("project-stage values rewrite identity tokens and are applied only in a bootstrapped repo "
            "(answers.json has no 'bootstrapped_from'). Use --stage verification here, or --force.")
    log = []
    for var in todo:
        value = a["answers"][var["id"]]
        if var.get("rewrites") and var["id"] not in a["applied"]:
            # the value the files hold now: from the target file when the variable has one
            # (read before _apply_var writes it), else inferred through the rewrite patterns
            base = current_value(var, root) if var["kind"] in ("json_field", "text_file", "sh_var") else None
            base = base or infer_from_rewrites(var, root)
            if base:
                a["applied"][var["id"]] = base
        ok = _apply_var(var, value, root, a["applied"], dry, log)
        if not dry and ok and var["kind"] != "detect_only" and not var.get("owner"):
            a["applied"][var["id"]] = value
    # committed files reference the shared EDA root as $EDA_ROOT/... (the rc file exports it);
    # the answer keeps the absolute path so later applies still resolve
    er = a["answers"].get("eda_root") or a["applied"].get("eda_root")
    if er:
        fname, prefix = registry()["flow_env_file"], _posix(er).rstrip("/") + "/"
        log = [l.replace(prefix, "$EDA_ROOT/") if l.startswith(fname + ": ") else l for l in log]   # shown as written
        fe = os.path.join(root, fname)
        if os.path.isfile(fe):
            txt, nl = read_text(fe)
            new = txt.replace(prefix, "$EDA_ROOT/")
            if new != txt:
                if not dry:
                    write_text(fe, new, nl)
                log.append("%s: paths below %s written as $EDA_ROOT/..." % (fname, prefix))
    if not dry:
        save_answers(root, a)
    print(("planned changes (dry run):" if dry else "applied changes:") if log else "nothing to change")
    for l in log:
        print("  " + l)


# ------------------------------------------------------------------------ check
def _lint(root, a, top, defines=()):
    repo = repo_of(root)
    verilator = _which("verilator")
    files = ["verify/tb_top/macro/rtl_define.f", "verify/tb_top/filelist/include.f",
             "verify/tb_top/filelist/ip_file_lst.f", "verify/tb_top/filelist/rtl_file_lst.f"]
    files = [f for f in files if os.path.isfile(os.path.join(repo, f))]
    tops = [top] if top else (a["answers"].get("rtl_tops") or [])
    args = ["--lint-only", "-Wno-fatal", "-Wno-lint", "-Wno-style"] + (["--top-module", tops[0]] if tops else [])
    args += ["+define+" + d for d in defines]
    for f in files:
        args += ["-f", "../../../" + f]
    cmd = "verilator " + " ".join(args)
    if not verilator:
        return [("WARN", "lint", "verilator not on PATH - run in <repo>/sim/_np_lint/l1 (depth 3): " + cmd)]
    wd = os.path.join(repo, "sim", "_np_lint", "l1")   # depth 3, like comp_<case>/
    os.makedirs(wd, exist_ok=True)
    rc, out = _run([verilator] + args, timeout=600, cwd=wd)
    shutil.rmtree(os.path.join(repo, "sim", "_np_lint"), ignore_errors=True)
    errs = [l for l in out.splitlines() if l.startswith("%Error")]
    if rc == 0 and not errs:
        return [("READY", "lint", "verilator --lint-only clean (top %s)" % (tops[0] if tops else "auto"))]
    return [("FAIL", "lint", e[:160]) for e in errs[:10]] or [("FAIL", "lint", "verilator exit %d" % rc)]


HOOK_SEEN_S = 600      # a mark older than this belongs to an earlier command


def _hook_loaded(root, repo):
    """The guard blocks when it is called; does Claude Code call it? path_guard.py marks the Bash call that
    starts this check (sim/.path_guard_seen) - no mark means the session did not load verify/.claude."""
    try:
        with open(os.path.join(repo, "sim", ".path_guard_seen")) as f:
            age = START - float(f.read().strip())
    except (OSError, ValueError):
        age = None
    if os.environ.get("CLAUDECODE") != "1":
        return ("WARN", "hooks", "path_guard blocks when called; not checked whether Claude Code loads it - run this check "
                "from a Claude Code session started in %s" % _posix(root))
    if age is not None and age < HOOK_SEEN_S:
        return ("READY", "hooks", "path_guard is loaded by this Claude Code session and blocks a sub-agent write outside the repo")
    return ("FAIL", "hooks", "this Claude Code session did not run path_guard - the write guard is off. Hooks load only when "
            "Claude Code is started in %s itself, not in a directory above or below it: restart it there. (Commands typed "
            "with a leading ! do not pass the hooks: let Claude run the check.)" % _posix(root))


CLAUDE_CODE_MIN = (2, 1, 295)   # onFailure on hooks; home of the reason: docs/framework/eda_setup.md "Agent environment"


def _claude_code_finding():
    """Version of the Claude Code that runs this session, else of the `claude` on PATH."""
    need = ".".join(str(x) for x in CLAUDE_CODE_MIN)
    m = None
    for exe in (os.environ.get("CLAUDE_CODE_EXECPATH"), _which("claude")):   # the first can be a plain node
        m = m or (exe and re.search(r"(\d+)\.(\d+)\.(\d+) \(Claude Code\)", _run([exe, "--version"])[1]))
    if not m:
        return ("WARN", "claude_code", "version not found - run `claude --version` by hand (needed: %s or later)" % need)
    if tuple(int(x) for x in m.groups()) < CLAUDE_CODE_MIN:
        return ("WARN", "claude_code", "%s.%s.%s is older than %s: `onFailure` of the write guard has no documented effect "
                "there, so a guard that fails to run may let calls through - update Claude Code "
                "(docs/framework/eda_setup.md \"Agent environment\")" % (m.groups() + (need,)))
    return ("READY", "claude_code", "%s.%s.%s (needed: %s or later)" % (m.groups() + (need,)))


def guard_findings(root, repo):
    """[(level, item, detail)]: does the write guard really block here, is Claude Code new enough for it, and is
    there a commit to go back to"""
    res = [_claude_code_finding()]
    guard = os.path.join(root, ".claude", "hooks", "path_guard.py")
    probe = {"tool_name": "Write", "tool_input": {"file_path": os.path.join(os.path.dirname(repo), "path_guard_probe.txt")},
             "agent_id": "check", "agent_type": "dev_agent"}
    if not _which("python3"):
        res.append(("FAIL", "hooks", "python3 is not on PATH - no hook starts: Claude Code blocks every guarded call "
                    "(path_guard with onFailure \"block\") or lets it through unchecked (without)"))
    elif not os.path.isfile(guard):
        res.append(("FAIL", "hooks", "%s is missing" % repo_rel(root, guard)))
    else:
        try:
            r = subprocess.run(["python3", guard], input=json.dumps(probe), stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                               universal_newlines=True, timeout=20, cwd=root, env=dict(os.environ, CLAUDE_PROJECT_DIR=root))
            rc, err = r.returncode, " ".join(r.stderr.split())
        except (OSError, subprocess.SubprocessError) as e:
            rc, err = -1, str(e)
        if rc == 2 and "[path_guard]" in err:
            res.append(_hook_loaded(root, repo))
        else:
            res.append(("FAIL", "hooks", "path_guard did not block a sub-agent write outside the repo (exit %s) %s" % (rc, err[-160:])))
    if _which("git"):
        if _run(["git", "-C", repo, "rev-parse", "--verify", "-q", "HEAD"])[0] != 0:
            res.append(("WARN", "first-commit", "no commit yet - nothing to go back to before a regeneration, and the "
                        "module-state reminder cannot compare: review the files, then commit them"))
        elif not _run(["git", "-C", repo, "ls-files", "--", "verify/CLAUDE.md"])[1].strip():
            res.append(("WARN", "first-commit", "verify/ is not tracked by git - review it, then add and commit it"))
    return res


def cmd_check(root, stage, markdown, lint, top, defines=(), probe_license=False):
    reg = registry()
    a = load_answers(root)
    repo = repo_of(root)
    ans = a["answers"]
    res = []
    tc = None   # toolchain findings, computed once on first use
    for v in stage_vars(reg, stage):
        i = v["id"]
        if v["kind"] == "detect_only" and i in TOOLCHAIN_IDS:
            tc = tc or toolchain_findings(root, probe_license)
            res.append((tc[i][0], i, tc[i][1]))
            continue
        if v["kind"] == "detect_only":
            how = v["detect"]
            ok = bool(os.environ.get(how[4:])) if how.startswith("env:") else bool(_which(how[5:]))
            res.append(("READY" if ok else "WARN", i, "found" if ok else "not found on this machine (%s)" % how))
            continue
        if i in a["deferred"]:
            res.append(("PENDING", i, "deferred by the user"))
            continue
        if i not in ans:
            if v.get("owner") and v["kind"] == "json_field":
                cur = current_value(v, root)   # the owner writes the target; no recorded answer needed
                if cur not in (None, ""):
                    res.append(("READY", i, "config holds %s (owner %s; no answer recorded - nothing to compare)"
                                % (json.dumps(cur, ensure_ascii=False)[:80], v["owner"])))
                    continue
                res.append(("PENDING", i, "not written yet - the owner (%s) writes it" % v["owner"]))
                continue
            res.append(("PENDING", i, "not answered yet"))
            continue
        if v["kind"] in ("record_only", "choice_rewrite"):
            if (v["kind"] == "choice_rewrite" or v.get("rewrites")) and a["applied"].get(i) != ans[i]:
                res.append(("FAIL", i, "answer %r not applied yet - run apply" % ans[i]))
                continue
        else:
            if v["kind"] == "filelist_block" and not os.path.exists(os.path.join(root, v["file"])):
                res.append(("PENDING", i, "%s not generated yet (--guvc), then apply" % v["file"]))
                continue
            cur = current_value(v, root)
            er = _posix(a["applied"].get("eda_root") or ans.get("eda_root") or "").rstrip("/")
            cmp_ans = ans[i]
            if er and isinstance(cmp_ans, str) and cmp_ans.startswith(er + "/"):
                cmp_ans = "$EDA_ROOT" + cmp_ans[len(er):]     # compare in the file's normalized form
            if cur != cmp_ans:
                who = "the owner (%s) writes it" % v["owner"] if v.get("owner") else "run apply"
                res.append(("FAIL", i, "target holds %r, answer is %r - %s" % (cur, ans[i], who)))
                continue
        res.append(("READY", i, str(ans[i])[:80]))

    if stage in (None, "all", "project"):
        tc = tc or toolchain_findings(root, probe_license)
        for k in sorted(k for k in tc if k not in TOOLCHAIN_IDS):
            res.append((tc[k][0], k, tc[k][1]))
        res.extend(guard_findings(root, repo))
        dr = ans.get("design_root")
        if dr and not os.path.isdir(resolve(repo, dr)):
            res.append(("WARN", "design_root", "%s does not exist yet - fine if the design lands later" % dr))
        er = a["applied"].get("eda_root") or ans.get("eda_root")
        if er:
            fe = os.path.join(root, reg["flow_env_file"])
            if os.path.isfile(fe):
                for ln_no, line in enumerate(read_text(fe)[0].splitlines(), 1):
                    if _posix(er).rstrip("/") + "/" in line:
                        res.append(("WARN", "eda-root", "%s:%d holds the raw shared-EDA root - run apply again to write "
                                    "$EDA_ROOT/... (maintenance: CLAUDE.md Conventions)" % (repo_rel(root, fe), ln_no)))
            fe_txt = read_text(os.path.join(root, reg["flow_env_file"]))[0] if os.path.isfile(os.path.join(root, reg["flow_env_file"])) else ""
            if re.search(r"\$EDA_ROOT", fe_txt) and not os.environ.get("EDA_ROOT"):
                res.append(("WARN", "eda-root", "flow_env.sh references $EDA_ROOT but this shell does not set it - "
                            "export EDA_ROOT (the P2 shell-setup writes it into the rc)"))
        py = ans.get("wsim_python")
        if py:
            if not os.path.exists(py):
                res.append(("WARN", "wsim_python", "%s not found on this machine" % py))
            elif _run([py, "-c", "import openpyxl"])[0] != 0:
                res.append(("WARN", "wsim_python", "%s has no openpyxl (RalGen needs it)" % py))
        # source-project residue: identity values and module names of the repo this one was bootstrapped from
        bf = a.get("bootstrapped_from") or {}
        scan = set()
        for pat in reg.get("residue_files", []) + [f for v in reg["vars"] for rw in v.get("rewrites") or [] for f in rw["files"]]:
            scan.update(glob.glob(os.path.join(root, pat)))
        texts = [(repo_rel(root, f), read_text(f)[0].split("\n")) for f in sorted(scan) if os.path.isfile(f)]
        seen = set()
        olds = [(i, o) for src in (bf, a.get("synced_from") or {}) for i, o in sorted((src.get("source_values") or {}).items())]
        for i, old in olds:
            v = var_by_id(reg).get(i)
            new = ans.get(i, a["applied"].get(i))
            if not v or not v.get("rewrites") or not isinstance(old, str) or not old or old == new:
                continue
            for rw in v["rewrites"]:
                needle = rw["pattern"].replace("{v}", old)
                for f, lines in texts:
                    for n, line in enumerate(lines, 1):
                        if needle in line and (f, n, needle) not in seen:
                            seen.add((f, n, needle))
                            res.append(("WARN", "source-value", "%s:%d still says '%s' (%s of the source project)" % (f, n, needle, i)))
        cur_mods = set(known_modules(root))
        # a source module that is a module (or the project name) of this project is no residue
        own = cur_mods | {str(x) for x in (ans.get("project_name"), a["applied"].get("project_name")) if x}
        rx = module_name_re([m for m in bf.get("source_modules") or [] if m not in own])
        if rx:
            for f, lines in texts:
                for n, line in enumerate(lines, 1):
                    hit = rx.search(line)
                    if hit:
                        res.append(("WARN", "source-module", "%s:%d names '%s', a module of the source project (maintenance.md R1)" % (f, n, hit.group(0))))
        # user-level absolute paths in committed value files: a shared EDA-root path (/eda/...,
        # /tools/...) is fine - every user reaches it; /home/<user>/... breaks on any other account
        up_rx = re.compile(r"(?<![\w$])/(?:home|Users|mnt/[a-zA-Z]/Users)/[A-Za-z0-9_.-]+/")
        up_seen = set()
        for f in [os.path.join(root, reg["flow_env_file"]), answers_path(root)]:
            if not os.path.isfile(f):
                continue
            rel = repo_rel(root, f)
            for n, line in enumerate(read_text(f)[0].split("\n"), 1):
                m = up_rx.search(line)
                if m and (rel, m.group(0)) not in up_seen:
                    up_seen.add((rel, m.group(0)))
                    res.append(("WARN", "user-path", "%s:%d holds a user-level absolute path (%s...) - write it as "
                                "$HOME/... or through a variable; shared EDA-root paths may stay absolute (CLAUDE.md Conventions)"
                                % (rel, n, m.group(0))))
        if ans.get("lsf_enable") == "TRUE":
            for k in ("lsf_queue", "lsf_hosts_file"):
                if k in a["deferred"] or not ans.get(k):
                    res.append(("WARN", "lsf_enable", "LSF is on but %s is not set - wsim cannot dispatch" % k))
            hf = ans.get("lsf_hosts_file")
            if hf and not os.path.isfile(hf):
                res.append(("WARN", "lsf_hosts_file", "%s not found on this machine" % hf))
            if not _which("bsub"):
                res.append(("WARN", "lsf_enable", "bsub not on PATH on this machine"))
        bash = _which("bash")
        if bash:
            for s in ("script/sflow/wsim", "script/sflow/wsim_oeda", "script/sflow/flow_env.sh"):
                rc = subprocess.run([bash, "-n", _posix(os.path.join(root, s))],
                                    stdout=subprocess.PIPE, stderr=subprocess.PIPE).returncode
                res.append(("READY" if rc == 0 else "FAIL", "bash -n", s))

    if stage in (None, "all", "verification"):
        for k in ("rtl_files", "ip_files", "rtl_define_files", "gate_files", "gate_ip_files", "std_libs", "gpls_libs"):
            for item in ans.get(k, []):
                m = FLAG_RE.match(item)
                p = m.group(2) if m else item
                if not os.path.isfile(resolve(repo, p)):
                    res.append(("FAIL", k, "missing file %s" % p))
        for d in ans.get("include_dirs", []):
            if not os.path.isdir(resolve(repo, d)):
                res.append(("FAIL", "include_dirs", "missing dir %s" % d))
        rt = ans.get("reg_table")
        if rt and ans.get("top_enable_ral", "true") == "true" and not os.path.isfile(resolve(repo, rt)):
            res.append(("WARN", "reg_table", "CSV not present yet (%s) - RAL cases fail until it lands" % rt))
        try:
            with open(os.path.join(root, reg["config_file"]), encoding="utf-8") as f:
                cfg = json.load(f)
            if not cfg.get("enable_ral", True) and any(m.get("enable_ral", True) or m.get("adapter_type") for m in cfg.get("modules", [])):
                res.append(("FAIL", "config", "top-level enable_ral=false but a module keeps RAL/adapter"))
            res.append(("READY" if cfg.get("modules") else "PENDING", "modules",
                        "%d module(s) in the config" % len(cfg["modules"]) if cfg.get("modules")
                        else "no modules yet - spec2json_agent proposes them, json2env_agent runs --guvc"))
        except (OSError, ValueError) as e:
            res.append(("FAIL", "config", str(e)))
        if lint:
            res += _lint(root, a, top, defines)

    order = {"FAIL": 0, "PENDING": 1, "WARN": 2, "READY": 3}
    res.sort(key=lambda r: order[r[0]])
    counts = {k: sum(1 for r in res if r[0] == k) for k in order}
    if markdown:
        print("| Level | Item | Detail |\n|---|---|---|")
        for r in res:
            print("| %s | `%s` | %s |" % r)
    else:
        for r in res:
            print("%-8s %-20s %s" % r)
    print("\nsummary: " + ", ".join("%s %d" % (k, counts[k]) for k in order))
    sys.exit(1 if counts["FAIL"] else 0)


def cmd_scan(root, markdown):
    res = scan_design(root)
    if not markdown:
        print(json.dumps(res, indent=2, ensure_ascii=False))
        return
    print("scan root: `%s` (design root `%s`) - %s" % (res["rtl_dir"], res["design_root"],
          ", ".join("%s %d" % kv for kv in sorted(res["stats"].items())) or "no HDL files"))
    print("\n| Variable | Suggestion | Confidence | Why | vs current |\n|---|---|---|---|---|")
    for k, s in res["suggestions"].items():
        v = s["value"]
        shown = ("%d item(s): %s" % (len(v), ", ".join(v[:3]) + (" ..." if len(v) > 3 else ""))) if isinstance(v, list) else str(v)
        d = s.get("diff")
        dd = ("+%d / -%d" % (len(d["added"]), len(d["removed"]))) if d else ""
        print("| `%s` | %s | %s | %s | %s |" % (k, shown, s["confidence"], "; ".join(s["reasons"]), dd))
    if res["tops"]:
        print("\ntop candidates: " + ", ".join("%s (%d below)" % (t["module"], t["instances_below"]) for t in res["tops"][:6]))
    if res.get("switches"):
        print("\n`ifdef/`ifndef switches never defined in the scan (choose per target - rtl_define.f or `check --lint --define`): "
              + ", ".join(res["switches"][:30]))
    for w in res["warnings"]:
        print("WARN: " + w)


# -------------------------------------------------------------------- bootstrap
def _glob_re(pat):
    out, i = "", 0
    while i < len(pat):
        if pat.startswith("**/", i):
            out += "(?:.*/)?"
            i += 3
        elif pat.startswith("**", i):
            out += ".*"
            i += 2
        elif pat[i] == "*":
            out += "[^/]*"
            i += 1
        elif pat[i] == "?":
            out += "[^/]"
            i += 1
        else:
            out += re.escape(pat[i])
            i += 1
    return re.compile("^" + out + "$")


def _manifest(full=False, here=None):
    carry, reset, withs, excl, regen, state = [], [], {}, [], [], []
    for line in open(os.path.join(here or HERE, "manifest.txt"), encoding="utf-8"):
        line = "" if line.lstrip().startswith("#") else line.split("#", 1)[0].strip()
        if not line:
            continue
        parts = line.split()
        if parts[0] == "carry":
            carry.append(_glob_re(parts[1]))
        elif parts[0] == "reset":
            reset.append((parts[1], parts[2]))
        elif parts[0].startswith("with:"):
            withs.setdefault(parts[0][5:], []).append(_glob_re(parts[1]))
        elif parts[0] == "exclude":
            excl.append(_glob_re(parts[1]))
        elif parts[0] == "regen":
            regen.append(_glob_re(parts[1]))
        elif parts[0] == "state":
            state.append(_glob_re(parts[1]))
    if full:
        return carry, reset, withs, excl, regen, state
    return carry, reset, withs, excl


def classify(f, m=None):
    """Manifest class of a repo-relative file: exclude > reset > carry/with > regen > state."""
    carry, reset, withs, excl, regen, state = m or _manifest(full=True)
    if any(e.match(f) for e in excl):
        return "exclude"
    if f in {p for p, _ in reset}:
        return "reset"
    if any(p.match(f) for p in carry):
        return "carry"
    for flag, pats in withs.items():
        if any(p.match(f) for p in pats):
            return "with:" + flag
    if any(p.match(f) for p in regen):
        return "regen"
    if any(p.match(f) for p in state):
        return "state"
    return None


def known_modules(verify):
    """Module names a verify tree knows: json/module.json, uvc/<mod>/ dirs and json/case/<mod>.json.
    The framework repo lists no modules in module.json; its generated environment is a local,
    untracked fixture - its names must still count as source-project names."""
    names = set()
    try:
        with open(os.path.join(verify, "json", "module.json"), encoding="utf-8") as fh:
            names.update(json.load(fh).get("modules", {}))
    except (OSError, ValueError):
        pass
    uvc = os.path.join(verify, "uvc")
    if os.path.isdir(uvc):
        names.update(d for d in os.listdir(uvc) if os.path.isdir(os.path.join(uvc, d)))
    names.update(os.path.basename(p)[:-5] for p in glob.glob(os.path.join(verify, "json", "case", "*.json")))
    return sorted(n for n in names if re.fullmatch(r"[A-Za-z_]\w*", n))


def module_name_py_re(mods):
    """Module names in Python code: inside a string or path ("<mod>", "<mod>_x.sv", /<mod>/),
    not identifiers (gen_reg_model's reg_* variables are no module names)."""
    if not mods:
        return None
    alt = "|".join(re.escape(m) for m in sorted(mods, key=len, reverse=True))
    return re.compile(r"""(?<=["'/])(?:%s)(?=["'/._])""" % alt)


def module_name_re(mods):
    """Module names in an 'own-code' context: <mod>_<uvm-ish suffix> or a backticked bare name."""
    if not mods:
        return None
    alt = "|".join(re.escape(m) for m in sorted(mods, key=len, reverse=True))
    sfx = "smoke|test|seq|block|base|env|if|driver|monitor|scoreboard|sequencer|seqr|adapter|cfg|pkg|agent|coverage"
    return re.compile(r"\b(?:%s)_(?:%s)\w*|(?<!`)`(?:%s)`(?!`)" % (alt, sfx, alt))


DOC_MAP = "docs/framework/doc_map.md"


def _doc_map_globs(text):
    """First-column backticked paths of the doc map's table "Documents", as fnmatch globs."""
    m = re.search(r"(?ms)^## Documents\s*$.*?(?=^## |\Z)", text)
    out = []
    for line in (m.group(0) if m else "").split("\n"):
        if not line.startswith("|"):
            continue
        cell = line.split("|")[1]
        for p in re.findall(r"`([^`]+)`", cell):
            g = re.sub(r"<[^>]+>", "*", p)
            if g.startswith("verify/"):
                g = g[len("verify/"):]
            if g.endswith("/"):
                g += "*"
            out.append(g)
    return out


# documents cited by section number: how a citation names them, and the file
SECTION_DOCS = (
    (r"(?:\barch|arch_memory(?:\.md)?`?)", "docs/memory/arch_memory.md"),
)


def _bridge_texts(repo, carried):
    """{path as seen from verify/: lines} of the carried documents in deliver_bridge/, which cite verify/ too"""
    return {"../" + f: read_text(os.path.join(repo, f))[0].split("\n") for f in carried
            if f.startswith("deliver_bridge/") and f.endswith(".md") and os.path.isfile(os.path.join(repo, f))}


def _section_ref_errors(verify, texts):
    """[(file, line, detail)] of citations whose section does not exist. texts = {verify-relative path: lines}.
    Checked: <doc> §N[.M] with its /, - and `and` lists, a quoted name behind it, `<file>.md` "<name>", every .md path
    below .claude/, docs/framework/ and its old name docs/ops/, and the numbered sections of the retired operations runbook ("ops" plus a number)."""
    def body(rel):
        p = os.path.join(verify, *rel.split("/"))
        return read_text(p)[0] if os.path.isfile(p) else None
    docs = []
    for rx, rel in SECTION_DOCS:
        t = body(rel)
        if t is not None:
            parts = re.split(r"(?m)^#{2,3} (\d+(?:\.\d+)?)\.? ", t)
            secs = dict(zip(parts[1::2], parts[2::2]))
            docs.append((re.compile(rx + r" \(?§(\d+(?:\.\d+)?)((?:(?:/|-|–|, | and )§\d+(?:\.\d+)?)*)(?: \"([^\"]+)\")?"), rel, t, secs))
    path_rx = re.compile(r"(?<![\w./<-])(?:verify/)?((?:\.claude|docs/framework|docs/ops)/[\w./-]+\.md)\b")
    file_rx = re.compile(r"`((?:verify/)?(?:\.claude|docs)/[\w./-]+\.md|(?:verify/)?CLAUDE\.md)`,? \(?\"([^\"]+)\"")
    out, cache = [], {}
    for f, lines in texts.items():
        for n, line in enumerate(lines, 1):
            for rx, rel, t, secs in docs:
                for m in rx.finditer(line):
                    for num in [m.group(1)] + re.findall(r"§(\d+(?:\.\d+)?)", m.group(2)):
                        if num not in secs:
                            out.append((f, n, "cites §%s of %s - no such section" % (num, rel)))
                    if m.group(3) and m.group(1) in secs and m.group(3) not in secs[m.group(1)]:
                        out.append((f, n, "cites \"%s\" in §%s of %s - not there" % (m.group(3), m.group(1), rel)))
            if re.search(r"\bops §\d", line):
                out.append((f, n, "cites a numbered ops section - retired: docs/framework/approvals.md or %s" % DOC_MAP))
            for m in path_rx.finditer(line):
                if not os.path.isfile(os.path.join(verify, *m.group(1).split("/"))):
                    out.append((f, n, "names %s - no such file" % m.group(1)))
            for m in file_rx.finditer(line):
                rel = m.group(1)[len("verify/"):] if m.group(1).startswith("verify/") else m.group(1)
                if rel not in cache:
                    cache[rel] = body(rel)
                if cache[rel] is not None and m.group(2) not in cache[rel]:
                    out.append((f, n, "cites \"%s\" in %s - not there" % (m.group(2), rel)))
    return out


# agent short names that are ordinary words: found only in a list ("<a>/<b>"); every other short name is found anywhere
AGENT_WORDS = ("dev", "debug", "deliver", "review")
UVM_AGENTS = ("base_agent", "uvm_agent")        # UVM classes, no agents of the flow
AUDIT_SAMPLES = "script/new_project/test_audit.py"      # holds wrong citations and names on purpose
CALL_TABLE = (".claude/skills/lead-flow/SKILL.md", "## Roles and call rights")


def _agent_name_errors(verify, texts):
    """[(file, line or 0, detail)]: names of flow agents without a charter in .claude/agents/, abbreviated names, and charters
    whose name, preloaded skills or row in the call-rights table do not fit. texts = {verify-relative path: lines}."""
    d = os.path.join(verify, ".claude", "agents")
    names = sorted(f[:-3] for f in (os.listdir(d) if os.path.isdir(d) else []) if f.endswith("_agent.md"))
    if not names:
        return [(".claude/agents", 0, "holds no <name>_agent.md")]
    out = []
    sec = re.search(r"(?ms)^%s\s*$(.*?)(?=^## |\Z)" % re.escape(CALL_TABLE[1]), read_text(os.path.join(verify, *CALL_TABLE[0].split("/")))[0]
                    if os.path.isfile(os.path.join(verify, *CALL_TABLE[0].split("/"))) else "")
    rows = "\n".join(l for l in sec.group(1).split("\n") if l.startswith("|")) if sec else ""
    for a in names:
        f = ".claude/agents/%s.md" % a
        head = read_text(os.path.join(d, a + ".md"))[0].replace("\r\n", "\n").split("\n---", 1)[0]
        m = re.search(r"(?m)^name:\s*(\S+)", head)
        if not m or m.group(1) != a:
            out.append((f, 0, "`name:` is %s, not the file name" % (m.group(1) if m else "missing")))
        m = re.search(r"(?m)^skills:(.*(?:\n[ \t]*- .*)*)", head)
        for sk in re.findall(r"[\w-]*\w", m.group(1)) if m else []:
            if not os.path.isfile(os.path.join(verify, ".claude", "skills", sk, "SKILL.md")):
                out.append((f, 0, "preloads the skill '%s' - no such skill" % sk))
        if not re.search(r"\b%s\b" % a, rows):
            out.append((f, 0, "has no row in %s \"%s\"" % (CALL_TABLE[0], CALL_TABLE[1].lstrip("# "))))
    short = [a[:-len("_agent")] for a in names]
    strict = [s for s in short if s not in AGENT_WORDS]
    full_rx = re.compile(r"(?<![\w}>])[a-z][a-z0-9]*_agent\b")
    alt = "|".join(map(re.escape, short))
    list_rx = re.compile(r"(?<![\w./-])(?:%s)(?: ?(?:/|→|->|\+) ?(?:%s))+(?![\w/.-])" % (alt, alt))
    bare_rx = re.compile(r"\b(?:%s)\b" % "|".join(map(re.escape, strict))) if strict else None
    for f, lines in texts.items():
        for n, line in enumerate(lines, 1):
            for a in sorted(set(full_rx.findall(line))):
                if a not in names and a not in UVM_AGENTS:
                    out.append((f, n, "names %s - no such charter in .claude/agents/" % a))
            m = (bare_rx.search(line) if bare_rx else None) or list_rx.search(line)
            if m:
                out.append((f, n, "abbreviates an agent name ('%s') - write <name>_agent" % m.group(0)))
    return out


def _script_layout_errors(verify, files):
    """[(file, detail)]: files under script/ that break script/README "Where a new file goes" or have no line there, and names
    it lists that do not exist. files = verify-relative paths."""
    files = [f for f in files if f.startswith("script/") and f != "script/README"]
    p = os.path.join(verify, "script", "README")
    readme = read_text(p)[0] if os.path.isfile(p) else ""
    out, known = [], {os.path.basename(f) for f in files}
    for f in files:
        name, tests = os.path.basename(f), os.path.basename(f).startswith("test_")
        if not tests and not f.startswith("script/utils/") and not re.search(r"(?<![\w.-])%s(?![\w-]|\.\w)" % re.escape(name), readme):
            out.append((f, "has no line in script/README"))
        if not (f.startswith("script/env_tools/") and f.endswith(".py")):
            continue
        d, main = f[len("script/env_tools/"):].rpartition("/")[0], re.search(r"(?m)^if __name__ == ", read_text(os.path.join(verify, f))[0])
        if tests != (d == "tests"):
            out.append((f, "tests are test_<tool>.py in script/env_tools/tests/, and nothing else is there"))
        elif not tests and d == "" and not main:
            out.append((f, "has no command line - a module that is only imported goes to script/env_tools/lib/"))
        elif d == "lib" and main:
            out.append((f, "has a command line - a command goes to script/env_tools/, lib/ is for modules that are only imported"))
    for name in re.findall(r"(?m)^ {4}([\w-]+\.(?:py|sh|json|txt|c|sv|svh))\b", readme):
        if name not in known:
            out.append(("script/README", "lists %s - no such file under script/" % name))
    return out


# sections every new project receives as they are and then fills: (repo path, heading, placeholder marker)
PLACEHOLDER_SECTIONS = (("verify/docs/memory/arch_memory.md", "## 3. Machine and tools", "To be filled in"),)


def audit(repo):
    """Framework self-audit: manifest coverage, module names in carried instruction text,
    doc-map coverage of carried .md files, registry coverage, section references. Returns [(level, item, detail)]."""
    import fnmatch
    m = _manifest(full=True)
    res = []
    files = _source_files_of(repo)
    carried = []
    # in a project the manifest governs the framework files only: design data, specs and other
    # project files outside verify/ are not the framework's to classify
    in_project = "bootstrapped_from" in load_answers(os.path.join(repo, "verify"))
    outside = []
    for f in files:
        c = classify(f, m)
        if c is None and in_project and not f.startswith("verify/"):
            outside.append(f)
        elif c is None:
            res.append(("FAIL", "manifest", "unclassified file %s - add it to manifest.txt (carry/reset/regen/state/exclude)" % f))
        elif c in ("carry", "reset"):
            carried.append(f)
    if outside:
        tops = sorted({f.split("/")[0] for f in outside})
        res.append(("READY", "manifest", "project: %d file(s) outside verify/ not classified (project data: %s)"
                    % (len(outside), ", ".join(tops[:8]))))
    verify = os.path.join(repo, "verify")
    # module names of this repo in carried instruction/doc text (maintenance.md R1)
    mods = known_modules(verify)
    # a module name that is also a directory of the framework itself (utils/reg/) is framework
    # vocabulary in code - Python is scanned for the others only
    fw_dirs = {p for f in carried for p in f.split("/")[:-1]}
    rx, rx_py = module_name_re(mods), module_name_py_re([x for x in mods if x not in fw_dirs])
    text_files = [f for f in carried if f.endswith((".md", ".sh", ".json", ".py")) and classify(f, m) == "carry"]
    if rx:
        for f in text_files:
            r = rx_py if f.endswith(".py") else rx
            for n, line in enumerate(read_text(os.path.join(repo, f))[0].split("\n"), 1):
                hit = r.search(line)
                if hit:
                    res.append(("FAIL", "module-name", "%s:%d names a module (%s) - carried files stay module-agnostic (maintenance.md R1)" % (f, n, hit.group(0))))
    # every occurrence of a registered project value in carried text must sit in a file of its rewrite
    # (otherwise apply leaves the source project's value behind in the new one - maintenance.md R7)
    vtexts = {}
    for f in carried:
        if f.startswith("verify/") and classify(f, m) == "carry" and f.endswith((".md", ".py", ".sh", ".json", ".txt")):
            vtexts[f[len("verify/"):]] = read_text(os.path.join(repo, f))[0].split("\n")
    seen = set()
    for v in registry()["vars"]:
        if not v.get("rewrites"):
            continue
        cv = infer_from_rewrites(v, verify) if v["kind"] == "record_only" else current_value(v, verify)
        if not isinstance(cv, str) or not cv:
            continue
        for rw in v["rewrites"]:
            needle = rw["pattern"].replace("{v}", cv)
            for f, lines in vtexts.items():
                if f in rw["files"] or f.startswith("script/new_project/"):
                    continue
                for n, line in enumerate(lines, 1):
                    if needle in line and (f, n, needle) not in seen:
                        seen.add((f, n, needle))
                        res.append(("FAIL", "rewrite", "%s:%d holds '%s' but is not in the %s rewrite files of vars.json (maintenance.md R7)"
                                    % (f, n, needle, v["id"])))
    # doc-map coverage of carried .md files
    dm = os.path.join(verify, *DOC_MAP.split("/"))
    globs = _doc_map_globs(read_text(dm)[0]) if os.path.isfile(dm) else []
    if not globs:
        res.append(("FAIL", "doc-map", "%s is missing or has no table under '## Documents'" % DOC_MAP))
    for f in carried:
        if not f.endswith(".md") or not globs:
            continue
        rel = f[len("verify/"):] if f.startswith("verify/") else f
        if not any(fnmatch.fnmatch(rel, g) or fnmatch.fnmatch(f, g) for g in globs):
            res.append(("FAIL", "doc-map", "%s is carried but not in %s" % (f, DOC_MAP)))
    # citations of a section: number and quoted name must exist (maintenance.md R6). The framework log cites
    # sections as they were at its time
    vtexts.pop(AUDIT_SAMPLES, None)
    cited = dict(vtexts, **_bridge_texts(repo, carried))
    if "verify/docs/memory/arch_memory.md" in carried:
        cited["docs/memory/arch_memory.md"] = read_text(os.path.join(verify, "docs", "memory", "arch_memory.md"))[0].split("\n")
    for f, n, why in _section_ref_errors(verify, cited):
        res.append(("FAIL", "section-ref", "%s:%d %s (maintenance.md R6)" % (f, n, why)))
    # layout of script/ and its README
    for f, why in _script_layout_errors(verify, [f[len("verify/"):] for f in files if f.startswith("verify/script/")]):
        res.append(("FAIL", "script-layout", "%s %s" % (f, why)))
    # names of the flow's agents: a charter behind every name, written in full
    for f, n, why in _agent_name_errors(verify, vtexts):
        res.append(("FAIL", "agent-name", "%s%s %s" % (f, ":%d" % n if n else "", why)))
    # a section the project fills stays a placeholder in the framework: bootstrap copies it into every project
    if "bootstrapped_from" not in load_answers(verify):
        for f, head, mark in PLACEHOLDER_SECTIONS:
            p = os.path.join(repo, f)
            sec = re.search(r"(?ms)^%s\s*$(.*?)(?=^## |\Z)" % re.escape(head), read_text(p)[0]) if os.path.isfile(p) else None
            if sec is None or mark not in sec.group(1):
                res.append(("FAIL", "placeholder", "%s: section '%s' must stay the placeholder ('%s') in the framework - it is copied into every new project"
                            % (f, head, mark)))
    # registry coverage: flow_env variables and config top-level keys
    reg = registry()
    sh_vars = {v["var"] for v in reg["vars"] if v["kind"] == "sh_var"}
    fe = os.path.join(verify, reg["flow_env_file"])
    for var in re.findall(r"^(WSIM_\w+)=", read_text(fe)[0], re.M) if os.path.isfile(fe) else []:
        if var not in sh_vars:
            res.append(("FAIL", "registry", "%s in flow_env.sh is not registered in vars.json (maintenance.md R7)" % var))
    keys = {v["key"] for v in reg["vars"] if v["kind"] == "json_field"} | set(reg.get("fixed_config_keys", []))
    try:
        with open(os.path.join(verify, reg["config_file"]), encoding="utf-8") as fh:
            for k in json.load(fh):
                if k not in keys:
                    res.append(("FAIL", "registry", "config key %s is neither registered nor listed in fixed_config_keys (maintenance.md R7)" % k))
    except (OSError, ValueError):
        pass
    # '- Existing projects:' must start its own line, or resync never prints it (maintenance.md R8)
    fe = os.path.join(verify, "docs", "memory", "fw_env_memory.md")
    for n, line in enumerate(read_text(fe)[0].split("\n") if os.path.isfile(fe) else [], 1):
        if re.search(r"\S.*(?<!`)%s" % re.escape(MIGRATION_TAG), line):     # quoted mentions are fine
            res.append(("FAIL", "migration", "fw_env_memory.md:%d: '%s' inside a line - put it on its own line, "
                        "resync reads only lines that start with it (maintenance.md R8)" % (n, MIGRATION_TAG)))
    # a framework change to arch_memory (a reset file: projects keep their own) reaches a project
    # only as a hand-migration line - every such commit's fw_env entry names it (R8)
    res.extend(_arch_migration_check(repo))
    # carried Python runs on the project machines' python3, which may be 3.6 (RHEL/Rocky 8)
    py37 = re.compile(r"\bcapture_output\s*=|\btext\s*=\s*True|\bfrom\s+dataclasses\b|"
                      r"from\s+__future__\s+import\s+annotations|\.fromisoformat\(|\basyncio\.run\(|"
                      r"\badd_subparsers\([^)]*required\s*=|\bbreakpoint\(\)")
    for f in carried:
        if f.endswith(".py") and classify(f, m) == "carry":
            for n, line in enumerate(read_text(os.path.join(repo, f))[0].split("\n"), 1):
                code = line.split("#", 1)[0]
                hit = py37.search(code)
                if hit:
                    res.append(("FAIL", "python3.6", "%s:%d uses %s - Python 3.7+ only; carried scripts stay "
                                "3.6-compatible (stdout/stderr=PIPE + universal_newlines)" % (f, n, hit.group(0).strip())))
    # interpreter names: Linux hosts may have no `python` - a hook started as `python` fails to start,
    # which Claude Code treats as a non-blocking error (the guard silently allows everything)
    for f in carried:
        p = os.path.join(repo, f)
        if f.endswith(".py"):
            first = read_text(p)[0].split("\n", 1)[0].strip()
            if re.match(r"#!\s*/usr/bin/env\s+python\s*$", first):
                res.append(("FAIL", "python3", "%s:1 shebang names `python` - use `#!/usr/bin/env python3`" % f))
        elif f.endswith("settings.json"):
            try:
                hooks = json.loads(read_text(p)[0]).get("hooks", {})
            except ValueError:
                continue
            entries = [h for ev in hooks.values() for g in ev for h in g.get("hooks", [])]
            if any("path_guard.py" in json.dumps(h) and h.get("onFailure") != "block" for h in entries):
                res.append(("WARN", "onFailure", "%s: the path_guard hook has no \"onFailure\": \"block\" - when it fails to run, "
                            "Claude Code lets the call through (.claude/rules/hooks.md)" % f))
            cmds = [h.get("command", "") for h in entries]
            for c in cmds:
                if re.match(r"\s*python\s", c):
                    res.append(("FAIL", "python3", "%s: hook command starts with `python` - use `python3` (%s)" % (f, c[:70])))
        elif f.endswith(".md") and ("/.claude/agents/" in "/" + f or f.endswith("/SKILL.md")):
            m = re.match(r"---\n(.*?)\n---", read_text(p)[0], re.S)
            for ln in (m.group(1).split("\n") if m else []):
                k, _, v = ln.partition(":")
                v = v.strip()
                if v and v[0] not in "\"'[{|>" and (": " in v or " #" in v):
                    res.append(("FAIL", "frontmatter", "%s: `%s` value holds ': ' or ' #' unquoted - strict YAML readers "
                                "fail; wrap the value in double quotes" % (f, k.strip())))
    # names a function reads but nothing defines (a NameError on a path nobody ran yet)
    for f in files:
        if f.startswith("verify/") and f.endswith(".py"):
            for n, name in _undefined_names(os.path.join(repo, f)):
                res.append(("FAIL", "undefined", "%s:%d: '%s' is used but never defined" % (f, n, name)))
    # resync end to end on a scratch bootstrap: take / merge / conflict / add + recorded commit
    # (bootstrap runs this audit itself: the selftest's own bootstrap and resync skip it)
    if not os.environ.get("NP_RESYNC_SELFTEST") and "bootstrapped_from" not in load_answers(verify):
        res.append(_resync_selftest(repo))
    # envdiag draws the env structure from the generated code: its extraction must still
    # match the generator templates (a template change that breaks a pattern fails here)
    ed = os.path.join(verify, "script", "env_tools", "envdiag.py")
    if os.path.isfile(ed):
        r = subprocess.run([sys.executable, ed, "--selftest"], stdout=subprocess.PIPE, stderr=subprocess.PIPE, universal_newlines=True)
        detail = " ".join((r.stdout + r.stderr).split())[:600]
        res.append(("READY" if r.returncode == 0 else "FAIL", "envdiag",
                    detail if r.returncode else "selftest OK - extraction matches the generator templates"))
    else:
        res.append(("FAIL", "envdiag", "%s is missing - its selftest cannot run" % os.path.relpath(ed, verify).replace(os.sep, "/")))
    if not any(r[0] == "FAIL" for r in res):
        res.append(("READY", "audit", "%d files classified, %d carried, no module names, doc map and registry complete" % (len(files), len(carried))))
    return res


def _arch_migration_check(repo):
    """FAIL for each commit (since the hand-migration mechanism exists) and for the
    uncommitted work tree that change arch_memory.md while none of the fw_env entries they
    add carries a '- Existing projects:' line mentioning arch_memory / arch section."""
    arch, fe = "verify/docs/memory/arch_memory.md", "verify/docs/memory/fw_env_memory.md"

    def git(*a):        # bytes + utf-8: the diffs hold non-ASCII text (the locale codec may not)
        rc, so = _git_bytes(repo, list(a))
        return so.decode("utf-8", "replace") if rc == 0 and so else ""

    first = git("log", "--reverse", "--format=%H", "-S" + MIGRATION_TAG, "--", fe).split()
    fe_p = os.path.join(repo, fe)
    if not first or not os.path.isfile(fe_p):
        return []
    lines = {}
    for head, line in _fw_migrations(read_text(fe_p)[0]):
        lines.setdefault(head, []).append(line)

    def heads(diff):
        return [l[4:].strip() for l in diff.splitlines() if l.startswith("+## ")]

    todo = [(c, heads(git("show", "--format=", c, "--", fe)))
            for c in git("rev-list", first[0] + "^..HEAD", "--", arch).split()]
    if git("diff", "HEAD", "--name-only", "--", arch).strip():
        todo.append(("work tree", heads(git("diff", "HEAD", "--", fe))))
    out = []
    for c, hs in todo:
        if any(re.search(r"\barch(_memory| ?§)", l) for h in hs for l in lines.get(h, [])):
            continue
        out.append(("FAIL", "migration", "%s changes arch_memory.md but %s - add a '%s' line naming the arch_memory "
                    "edit to its fw_env entry, or the projects never learn it (maintenance.md R8)"
                    % (c if c == "work tree" else c[:7], "adds no fw_env entry" if not hs else "its fw_env entry ('%s') has none" % hs[0][:60],
                       MIGRATION_TAG)))
    return out


def _undefined_names(path):
    """[(line, name)] of global names read in a module that neither it nor builtins define
    (stdlib symtable; a file with 'import *' is skipped)."""
    import builtins
    import symtable
    try:
        src = read_text(path)[0]
        top = symtable.symtable(src, path, "exec")
    except (SyntaxError, ValueError, OSError):
        return []
    if re.search(r"^\s*from\s+\S+\s+import\s+\*", src, re.M):
        return []
    defined = set(dir(builtins)) | {"__file__", "__name__", "__doc__", "__builtins__", "__spec__",
                                    "__loader__", "__package__", "__path__", "__annotations__"}
    tables = [top]
    i = 0
    while i < len(tables):
        tables.extend(tables[i].get_children())
        i += 1
    for t in tables:
        for sy in t.get_symbols():
            if (t is top and (sy.is_assigned() or sy.is_imported() or sy.is_namespace())) or \
                    (t is not top and sy.is_declared_global() and sy.is_assigned()):
                defined.add(sy.get_name())
    bad = {}
    for t in tables:
        for sy in t.get_symbols():
            if sy.is_referenced() and sy.is_global() and sy.get_name() not in defined:
                bad.setdefault(sy.get_name(), t.get_lineno())
    lines = src.split("\n")
    out = []
    for name, start in sorted(bad.items()):
        rx = re.compile(r"\b%s\b" % re.escape(name))
        n = next((i for i in range(max(start, 1), len(lines) + 1) if rx.search(lines[i - 1])), start)
        out.append((n, name))
    return out


def _resync_selftest(repo):
    """Bootstrap a scratch project from this framework, shape four carried files against an
    older framework commit (take / merge / conflict / add), run resync --base <old> dry and
    for real, then check the result and that a second run finds nothing to do."""
    import difflib
    rc, head = _run(["git", "-C", repo, "rev-parse", "--short", "HEAD"])
    if rc != 0:
        return ("WARN", "resync", "skipped - the framework is not a git repo")
    head = head.strip()
    m = _manifest(full=True)
    _, dirty = _run(["git", "-C", repo, "status", "--porcelain"])
    dirty = {p.strip().strip('"') for l in dirty.splitlines() for p in l[3:].split(" -> ")}      # a rename names both files

    def show(c, f):
        r, b = _git_bytes(repo, ["show", "%s:%s" % (c, f)])
        return b.decode("utf-8").replace("\r\n", "\n") if r == 0 else None

    pick = None
    for k in range(1, 60):
        base = "HEAD~%d" % k
        r, so = _run(["git", "-C", repo, "diff", "--name-status", base, "HEAD", "--", "verify"], timeout=60)
        if r != 0:
            break
        ch = [l.split("\t") for l in so.splitlines()]
        cand = [x[1] for x in ch if len(x) == 2 and x[1].endswith(".md") and classify(x[1], m) == "carry"
                and x[1] not in dirty]
        adds = [x[1] for x in ch if len(x) == 2 and x[0] == "A" and classify(x[1], m) == "carry" and x[1] not in dirty]
        if not adds or len(cand) < 3:
            continue
        roles = {}
        for f in cand:
            if len(roles) == 3:
                break
            if f in adds:
                continue
            B, T = show(base, f), show("HEAD", f)
            if not B or not T or B == T:
                continue
            bl, tl = B.split("\n"), T.split("\n")
            ops = [o for o in difflib.SequenceMatcher(None, bl, tl).get_opcodes() if o[0] != "equal"]
            if "conflict" not in roles and any(o[0] == "replace" for o in ops):
                roles["conflict"] = (f, B, next(o for o in ops if o[0] == "replace")[1])
            elif "merge" not in roles and bl[:3] == tl[:3] and ops[0][1] >= 3:
                roles["merge"] = (f, B, None)
            elif "take" not in roles:
                roles["take"] = (f, B, None)
        if len(roles) == 3 and adds:
            pick = (base, roles, adds[0])
            break
    if pick is None:
        return ("WARN", "resync", "skipped - no older commit gives take/merge/conflict/add cases")
    base, roles, addf = pick
    rc, base_sha = _run(["git", "-C", repo, "rev-parse", "--short", base])
    base_sha = base_sha.strip()
    os.makedirs(os.path.join(repo, "sim"), exist_ok=True)
    work = tempfile.mkdtemp(prefix="_np_resync_selftest_", dir=os.path.join(repo, "sim"))   # one per run: audits may overlap
    dst = os.path.join(work, "repo")
    me = os.path.abspath(__file__)
    env = dict(os.environ, NP_RESYNC_SELFTEST="1")
    try:
        r = subprocess.run([sys.executable, me, "bootstrap", "--dst", dst], stdout=subprocess.PIPE, stderr=subprocess.PIPE, universal_newlines=True,
                           env=env, timeout=300)
        if r.returncode != 0:
            return ("FAIL", "resync", "selftest bootstrap failed: " + " ".join((r.stdout + r.stderr).split())[:300])
        pv = os.path.join(dst, "verify")

        def put(f, text):
            with open(os.path.join(dst, f), "w", encoding="utf-8", newline="\n") as fh:
                fh.write(text)

        f_take, B, _ = roles["take"]
        put(f_take, B)
        f_merge, B, _ = roles["merge"]
        put(f_merge, "\n".join(B.split("\n")[:1] + ["<!-- resync selftest: local edit -->"] + B.split("\n")[1:]))
        f_conf, B, li = roles["conflict"]
        bl = B.split("\n")
        bl[li] = "resync selftest: conflicting local edit"
        put(f_conf, "\n".join(bl))
        os.remove(os.path.join(dst, addf))

        def resync(*extra):
            rr = subprocess.run([sys.executable, me, "--root", pv, "resync"] + list(extra), stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                universal_newlines=True, env=env, timeout=300)
            rows = {}
            for l in rr.stdout.splitlines():
                p = l.split()
                if len(p) >= 2 and p[0] in ("take", "merge", "conflict", "add", "keep", "delete?", "delete", "removed-modified"):
                    rows[p[1]] = p[0]
            return rr, rows

        want = {f_take: "take", f_merge: "merge", f_conf: "conflict", addf: "add"}
        errs = []
        for dry in (True, False):
            rr, rows = resync("--base", base_sha, *(["--dry-run"] if dry else []))
            if rr.returncode != 0:
                return ("FAIL", "resync", "selftest resync crashed: %s | bootstrap: %s"
                        % (" ".join(rr.stderr.split())[-400:], " ".join(r.stdout.split())[:200]))
            errs += ["%s%s: %s, expected %s" % ("dry " if dry else "", f, rows.get(f), a)
                     for f, a in want.items() if rows.get(f) != a]
        T_take, T_merge = show("HEAD", f_take), show("HEAD", f_merge)
        if _read_opt(os.path.join(dst, f_take)) != T_take:
            errs.append("take did not write the framework version")
        got = _read_opt(os.path.join(dst, f_merge)) or ""
        if "resync selftest: local edit" not in got or got.replace("<!-- resync selftest: local edit -->\n", "") != T_merge:
            errs.append("merge lost a side")
        if not os.path.isfile(os.path.join(dst, f_conf + ".fw-new")):
            errs.append("conflict wrote no .fw-new")
        if not os.path.isfile(os.path.join(dst, addf)):
            errs.append("add did not create the file")
        rec = (load_answers(pv).get("synced_from") or {})
        if rec.get("commit") != head or rec.get("base") != base_sha:
            errs.append("answers.json synced_from records commit %r base %r, expected %s / %s"
                        % (rec.get("commit"), rec.get("base"), head, base_sha))
        rr, rows = resync("--dry-run")      # second sync from the recorded commit: nothing to do
        busy = sorted(f for f, a in rows.items() if a != "keep")
        if rr.returncode != 0 or busy:
            errs.append("second resync not idle: %s" % (busy or " ".join(rr.stderr.split())[-200:]))
        if errs:
            return ("FAIL", "resync", "selftest (base %s): %s" % (base_sha, "; ".join(errs)))
        return ("READY", "resync", "selftest OK against %s: take/merge/conflict/add, recorded commit, idle rerun" % base_sha)
    finally:
        shutil.rmtree(work, ignore_errors=True)


def _run_tests(repo):
    """[(level, "tests", detail)]: every test_*.py under .claude/ and script/, found by name, at most 4 at a time.
    A test exits 0 when all its checks passed."""
    from concurrent.futures import ThreadPoolExecutor
    files = [f for f in _source_files_of(repo) if re.match(r"verify/(\.claude|script)/(.*/)?test_\w+\.py$", f)]
    if not files:
        return [("FAIL", "tests", "no test_*.py found under verify/.claude and verify/script")]

    def run(f):
        t0 = time.time()
        try:
            r = subprocess.run([sys.executable, os.path.join(repo, f)], stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                               cwd=os.path.join(repo, "verify"), env=dict(os.environ, PYTHONIOENCODING="utf-8"), timeout=600)
            rc, out = r.returncode, r.stdout.decode("utf-8", "replace")
        except subprocess.TimeoutExpired:
            rc, out = 1, "no end after 600 s"
        name, secs = f[len("verify/"):], time.time() - t0
        if rc == 0:
            return ("READY", "tests", "%s OK (%.0f s)" % (name, secs))
        lines = [l.strip() for l in out.splitlines() if l.strip()]
        bad = [l for l in lines if l.startswith("FAIL") and not l.startswith("FAILS:")] or lines[-3:]
        return ("FAIL", "tests", "%s: exit %d: %s" % (name, rc, " ; ".join(bad[:5])[:500]))
    with ThreadPoolExecutor(4) as pool:
        return list(pool.map(run, files))


def cmd_audit(markdown, tests):
    if tests:
        from concurrent.futures import ThreadPoolExecutor
        with ThreadPoolExecutor(1) as pool:
            more = pool.submit(_run_tests, SRC_REPO)
            res = audit(SRC_REPO) + more.result()
    else:
        res = audit(SRC_REPO)
    if markdown:
        print("| Level | Item | Detail |\n|---|---|---|")
        for r in res:
            print("| %s | `%s` | %s |" % r)
    else:
        for r in res:
            print("%-8s %-12s %s" % r)
    fails = sum(1 for r in res if r[0] == "FAIL")
    print("\nsummary: FAIL %d" % fails)
    sys.exit(1 if fails else 0)


def _source_files_of(repo):
    # tracked files plus untracked-but-not-ignored ones (framework edits not committed yet)
    rc, so = _run(["git", "-C", repo, "ls-files", "--cached", "--others", "--exclude-standard"], timeout=60)
    if rc == 0 and so.strip():
        return sorted({l.strip() for l in so.splitlines() if l.strip() and os.path.isfile(os.path.join(repo, l.strip()))})
    files = []
    for d, _, fs in os.walk(repo):
        if ".git" in d.split(os.sep):
            continue
        files += [repo_rel(repo, os.path.join(d, f)) for f in fs]
    return files


def _source_files():
    return _source_files_of(SRC_REPO)


def _sections(text):
    parts = re.split(r"(?m)^(## .*)$", text)
    return parts[0], [(parts[i], parts[i + 1]) for i in range(1, len(parts), 2)]


def _reset(kind, src_text, ctx):
    if kind == "config":
        cfg = json.loads(src_text)
        cfg["modules"] = []
        return json.dumps(cfg, indent=2, ensure_ascii=False) + "\n"
    if kind == "flow_env":
        # site values belong to the old server: neutral values until /new-project sets them
        neutral = {"WSIM_REG_TABLE": "", "WSIM_PYTHON": "python3", "WSIM_LSF_ENABLE": "FALSE",
                   "WSIM_LSF_QUEUE": "", "WSIM_LSF_HOSTS_FILE": "", "WSIM_LSF_SUBMIT_HOSTS": "",
                   "WSIM_LSF_EXEC_HOST_REGEX": "", "WSIM_LSF_QUEUE_SED": "", "WSIM_DPO_DB": "",
                   "WSIM_LOCAL_MAX_JOBS": "4", "WSIM_AGENT_VCS_MAX_JOBS": "3"}
        out = src_text
        for k, v in neutral.items():
            out = re.sub(r"^%s=.*$" % k, lambda m, k=k, v=v: '%s="%s"' % (k, v), out, flags=re.M)
        return out
    if kind == "arch":
        pre, secs = _sections(src_text)
        pre = re.sub(r"Last updated [^\n]*", "Last updated %s (bootstrapped from %s @ %s; change history: git log)."
                     % (TODAY, ctx["src"], ctx["sha"]), pre, count=1)
        out = [pre]
        for head, body in secs:
            num = re.match(r"## (\d+)\.", head)
            n = num.group(1) if num else ""
            if n == "0":
                # framework intro/fixture text lives in this section's body: replaced by the
                # chip's module-table skeleton (the fixture never reaches a project)
                out.append(head + "\n\n| Module | UVC state (adapter_type / enable_ral) | Block-level support | Notes |\n"
                           "|---|---|---|---|\n\n- Filled by json2env_agent after the first `--guvc` of this chip.\n")
            else:
                # generic, every new chip has them too: §1 bring-up checklist, §2 open gaps, §3 machine placeholder
                out.append(head + body)
        return "".join(out)
    if kind == "fw_env":
        pre, _ = _sections(src_text)
        return pre.rstrip("\n") + ("\n\n## %s Initialization\n- Change: environment bootstrapped from `%s` (commit %s) by "
                                   "`script/new_project/new_project.py bootstrap`; framework carried per `script/new_project/manifest.txt`, "
                                   "chip-specific state reset, `tb_top/` left to the first `--guvc`.\n- Reason: new chip project on this framework.\n"
                                   "- Impact: nothing generated yet - run `/new-project`, then the `/new-verification` intake.\n") % (TODAY, ctx["src"], ctx["sha"])
    if kind == "taskboard":
        hdr = []
        for l in src_text.split("\n"):
            hdr.append(l)
            if l.startswith("|---"):
                break
        rows = [
            "| %s | New-project setup (`/new-project`: identity, design root, tools, server settings, language) | global | leader | /new-project | in progress | bootstrapped from `%s` @ %s |" % (TODAY, ctx["src"], ctx["sha"]),
            "| %s | First real VCS case + one LSF dispatch on this server | global | user | — | pending | after `/new-project` and the first `--guvc`; confirms the flow_env.sh site section |" % TODAY,
        ]
        return "\n".join(hdr + rows) + "\n"
    if kind == "answers":
        return json.dumps({"bootstrapped_from": {"repo": ctx["src"], "commit": ctx["sha"], "date": TODAY, "with": ctx["with"],
                                                 "source_values": dict(ctx["applied"]), "source_modules": ctx["modules"]},
                           "answers": {}, "deferred": [], "applied": ctx["applied"]}, indent=2, ensure_ascii=False) + "\n"
    die("unknown reset kind '%s'" % kind)


def cmd_bootstrap(dst, with_flags, force):
    dst = os.path.abspath(dst)
    if os.path.exists(os.path.join(dst, "verify")) and not force:
        die("%s/verify already exists (use --force to overwrite framework files)" % dst)
    carry, reset, withs, excl = _manifest()
    for w in with_flags:
        if w not in withs:
            die("unknown --with flag '%s' (manifest has: %s)" % (w, ", ".join(withs)))
    fails = [r for r in audit(SRC_REPO) if r[0] == "FAIL"]
    if fails:
        for r in fails:
            print("FAIL     %-12s %s" % r[1:], file=sys.stderr)
        die("the framework audit failed (%d item(s)) - fix the source repo first (`new_project.py audit`)" % len(fails))
    rc, sha = _run(["git", "-C", SRC_REPO, "rev-parse", "--short", "HEAD"])
    applied = {}
    for v in registry()["vars"]:
        if v.get("rewrites") or v["kind"] == "choice_rewrite":
            cv = infer_from_rewrites(v, SRC_VERIFY) if v["kind"] == "record_only" else current_value(v, SRC_VERIFY)
            if cv:
                applied[v["id"]] = cv
    src_mods = known_modules(SRC_VERIFY)
    ctx = {"src": src_label(), "sha": sha.strip() if rc == 0 else "unknown", "with": with_flags,
           "applied": applied, "modules": src_mods}
    reset_paths = {p for p, _ in reset}
    patterns = carry + [p for w in with_flags for p in withs[w]]
    copied = 0
    for f in _source_files():
        if f in reset_paths or any(e.match(f) for e in excl) or not any(p.match(f) for p in patterns):
            continue
        s, d = os.path.join(SRC_REPO, f), os.path.join(dst, f)
        if not os.path.isfile(s):
            continue
        os.makedirs(os.path.dirname(d), exist_ok=True)
        shutil.copy2(s, d)
        copied += 1
    for p, kind in reset:
        s = os.path.join(SRC_REPO, p)
        src_text, nl = read_text(s) if os.path.isfile(s) else ("", "\n")
        write_text(os.path.join(dst, p), _reset(kind, src_text, ctx), nl)
    print("bootstrap: %d framework files copied, %d files reset -> %s" % (copied, len(reset), dst))
    print("next steps:\n  cd %s\n"
          "  git init                  (if this is a new repo)\n"
          "  git add -A && git status  (review what goes in)\n"
          "  git commit -m \"Bootstrap verification framework\"   (what a regeneration can go back to)\n"
          "  cd verify && start Claude Code here, then run /new-project" % dst)


# ----------------------------------------------------------------------- resync
# reset files with a framework part. arch_memory is NOT synced any more: it is pure
# project state (renumbered 2026-11-26) - framework policy flows through the carried
# rule files (.claude/rules/*) via normal take/merge.
SYNC_RESET = ("verify/script/sflow/flow_env.sh",)
GEN_PREFIXES = ("verify/script/env_tools/gen_uvm_env.py", "verify/script/env_tools/gen_uvc.py", "verify/script/base_uvc/", "verify/script/utils/")
DEPLOY_PREFIXES = ("verify/script/sflow/", "verify/script/file_manage")


def _git_bytes(repo, args, timeout=120):
    try:
        r = subprocess.run(["git", "-C", repo, "-c", "core.autocrlf=false"] + args,
                           stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=timeout)
        return r.returncode, r.stdout
    except (OSError, subprocess.SubprocessError):
        return 1, b""


def _materialize(repo, commit, dst):
    """Framework tree of <commit> (verify/, deliver_bridge/, .gitignore) under dst; LF line ends."""
    import io as _io
    import tarfile
    rc, out = _git_bytes(repo, ["ls-tree", "--name-only", commit])
    tops = [t for t in out.decode("utf-8", "replace").split() if t in ("verify", "deliver_bridge", ".gitignore")]
    rc, out = _git_bytes(repo, ["archive", "--format=tar", commit, "--"] + tops)
    if rc != 0:
        die("git archive %s failed in %s" % (commit, repo))
    with tarfile.open(fileobj=_io.BytesIO(out)) as tf:
        members = [m for m in tf.getmembers() if m.isfile()]
        for m in members:
            p = os.path.join(dst, m.name)
            os.makedirs(os.path.dirname(p), exist_ok=True)
            with open(p, "wb") as fh:
                fh.write(tf.extractfile(m).read())
            if m.mode & 0o111:
                os.chmod(p, os.stat(p).st_mode | 0o111)
    return sorted(m.name for m in members)


def _fw_values(reg, vroot):
    """Project values a framework tree carries in its files (what bootstrap records as 'applied')."""
    out = {}
    for v in reg["vars"]:
        if v.get("rewrites") or v["kind"] == "choice_rewrite":
            cv = infer_from_rewrites(v, vroot) if v["kind"] == "record_only" else current_value(v, vroot)
            if cv:
                out[v["id"]] = cv
    return out


def _render(tree, proj_root, pa):
    """Apply the project's values to a materialized framework tree, in place; returns the framework values."""
    here = os.path.join(tree, "verify", "script", "new_project")
    if not os.path.isfile(os.path.join(here, "vars.json")):
        return {}
    reg = registry(here)
    vroot = os.path.join(tree, "verify")
    fw = _fw_values(reg, vroot)
    applied, log = dict(fw), []
    for v in reg["vars"]:
        v = dict(v)
        v.pop("owner", None)
        if v["kind"] == "sh_var":
            pv = current_value(v, proj_root)
            fe = os.path.join(vroot, v["file"])
            if pv is None or not os.path.isfile(fe) or _sh_get(read_text(fe)[0], v["var"]) is None:
                continue
        elif v.get("rewrites") or v["kind"] == "choice_rewrite":
            pv = pa.get(v["id"])
            if not pv or v["id"] not in fw:
                continue
            if v["kind"] == "json_field":
                v["kind"] = "record_only"     # its target is the reset config; only the rewrites matter here
        else:
            continue
        _apply_var(v, pv, vroot, applied, False, log)
    return fw


def _merge3(ours, base, theirs):
    """git merge-file on three texts -> (merged text, conflict count)."""
    import tempfile
    d = tempfile.mkdtemp(prefix="np_merge_")
    try:
        paths = []
        for n, t in (("ours", ours), ("base", base), ("theirs", theirs)):
            p = os.path.join(d, n)
            with open(p, "w", encoding="utf-8", newline="") as fh:
                fh.write(t)
            paths.append(p)
        r = subprocess.run(["git", "merge-file", "-p", "-L", "project", "-L", "base", "-L", "framework"] + paths,
                           stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        if r.returncode < 0:
            return None, -1
        return r.stdout.decode("utf-8", "replace"), r.returncode
    finally:
        shutil.rmtree(d, ignore_errors=True)


MIGRATION_TAG = "- Existing projects:"


def _fw_migrations(text):
    """(entry heading, action) for every '- Existing projects:' line of a fw_env_memory text."""
    out, head = [], ""
    for line in text.split("\n"):
        if line.startswith("## "):
            head = line[3:].strip()
        elif line.startswith(MIGRATION_TAG):
            out.append((head, line[len(MIGRATION_TAG):].strip()))
    return out


def _read_opt(path):
    if not os.path.isfile(path):
        return None
    try:
        with open(path, "rb") as fh:
            raw = fh.read()
        return raw.decode("utf-8").replace("\r\n", "\n")
    except UnicodeDecodeError:
        return raw          # binary: compared as bytes, never merged


def cmd_resync(root, dry, deletes, base_override, markdown):
    root = os.path.abspath(root)
    if os.path.normcase(root) == os.path.normcase(SRC_VERIFY):
        die("--root is the framework itself; run this framework's new_project.py with --root <project>/verify")
    a = load_answers(root)
    if "bootstrapped_from" not in a:
        die("%s was not bootstrapped from this framework (answers.json has no 'bootstrapped_from')" % root)
    proj = repo_of(root)
    prev = a.get("synced_from") or a["bootstrapped_from"]
    base = base_override or prev.get("commit")
    rc, head = _run(["git", "-C", SRC_REPO, "rev-parse", "--short", "HEAD"])
    head = head.strip()
    if rc != 0:
        die("the framework at %s is not a git repo" % SRC_REPO)
    has_base = bool(base) and _git_bytes(SRC_REPO, ["cat-file", "-e", base + "^{commit}"])[0] == 0
    withs = (a["bootstrapped_from"] or {}).get("with") or []
    pa = dict(a["applied"])
    pa.update({k: v for k, v in a["answers"].items() if isinstance(v, str)})

    tmp = os.path.join(proj, "sim", "_np_resync")
    shutil.rmtree(tmp, ignore_errors=True)
    rows, notes = [], []
    try:
        tb, tt = os.path.join(tmp, "base"), os.path.join(tmp, "theirs")
        files_t = set(_materialize(SRC_REPO, "HEAD", tt))
        files_b = set(_materialize(SRC_REPO, base, tb)) if has_base else set()
        fw_t = _render(tt, root, pa)
        if has_base:
            _render(tb, root, pa)
        mt = _manifest(full=True, here=os.path.join(tt, "verify", "script", "new_project"))
        mb_here = os.path.join(tb, "verify", "script", "new_project")
        mb = _manifest(full=True, here=mb_here) if os.path.isfile(os.path.join(mb_here, "manifest.txt")) else None

        def synced(f, m):
            if m is None:
                return False
            c = classify(f, m)
            return c == "carry" or (c or "").startswith("with:") and c[5:] in withs or f in SYNC_RESET

        cand = sorted({f for f in files_t if synced(f, mt)} | {f for f in files_b if synced(f, mb)})
        changed_fw = []
        for f in cand:
            O = _read_opt(os.path.join(proj, f))
            B = _read_opt(os.path.join(tb, f)) if f in files_b and synced(f, mb) else None
            T = _read_opt(os.path.join(tt, f)) if f in files_t and synced(f, mt) else None
            if B != T:
                changed_fw.append(f)
            if T == O:
                continue
            if T is None:
                if B is None:
                    continue
                if O is None:
                    continue
                if f in SYNC_RESET or f.endswith("arch_memory.md"):
                    rows.append(("keep", f, "framework dropped it from sync; kept"))
                elif O == B:
                    if f in deletes:
                        rows.append(("delete", f, "removed in the framework; deleted (confirmed)"))
                        if not dry:
                            os.remove(os.path.join(proj, f))
                    else:
                        rows.append(("delete?", f, "removed in the framework, unchanged here - confirm with --delete %s" % f))
                else:
                    rows.append(("removed-modified", f, "removed in the framework but edited here - kept, decide by hand"))
                continue
            out = None
            if O is None:
                act, out, why = "add", T, "new framework file"
            elif B == T:
                rows.append(("keep", f, "changed here only"))
                continue
            elif O == B:
                act, out, why = "take", T, "framework change, untouched here"
            elif isinstance(O, bytes) or isinstance(T, bytes) or B is None or isinstance(B, bytes):
                act, why = "conflict", "changed on both sides" if B is not None else "differs and no base to compare"
            else:
                merged, n = _merge3(O, B, T)
                if n == 0 and merged is not None:
                    act, out, why = "merge", merged, "both sides changed, merged cleanly"
                else:
                    act, why = "conflict", "%d conflicting hunk(s)" % n if n > 0 else "merge failed"
            dst = os.path.join(proj, f)
            if act == "conflict":
                full_t = T
                rows.append(("conflict", f, why + " - framework version in %s.fw-new" % os.path.basename(f)))
                if not dry:
                    if isinstance(full_t, bytes):
                        with open(dst + ".fw-new", "wb") as fh:
                            fh.write(full_t)
                    else:
                        write_text(dst + ".fw-new", full_t, read_text(dst)[1] if os.path.isfile(dst) else "\n")
                continue
            rows.append((act, f, why))
            if dry:
                continue
            if isinstance(out, bytes):
                os.makedirs(os.path.dirname(dst), exist_ok=True)
                with open(dst, "wb") as fh:
                    fh.write(out)
            else:
                write_text(dst, out, read_text(dst)[1] if os.path.isfile(dst) else "\n")
            src = os.path.join(tt, f)
            if act == "add" and os.path.isfile(src) and os.stat(src).st_mode & 0o111:
                os.chmod(dst, os.stat(dst).st_mode | 0o111)

        # what else the user must know
        reg_t = registry(os.path.join(tt, "verify", "script", "new_project"))
        known = set(a["answers"]) | set(a["deferred"]) | set(a["applied"])
        base_ids = {x["id"] for x in registry(mb_here)["vars"]} if os.path.isfile(os.path.join(mb_here, "vars.json")) else set()
        new_vars = [v["id"] for v in reg_t["vars"] if v["id"] not in known and v["kind"] != "detect_only"
                    and v["id"] not in base_ids]
        if new_vars:
            notes.append("new registered variables (pending, interview them): " + ", ".join(new_vars))
        try:
            with open(os.path.join(tt, "verify", reg_t["config_file"]), encoding="utf-8") as fh:
                kt = set(json.load(fh))
            with open(os.path.join(root, reg_t["config_file"]), encoding="utf-8") as fh:
                kp = set(json.load(fh))
            if kt - kp:
                notes.append("config top-level keys new in the framework: %s (json2env_agent adds them)" % ", ".join(sorted(kt - kp)))
        except (OSError, ValueError):
            pass
        if any(f.startswith(GEN_PREFIXES) for f in changed_fw):
            notes.append("generator/templates changed - dispatch json2env_agent: commit first, then --guvc --dry-run, --guvc, "
                         "git diff and the affected cases: it merges the template changes into the existing files and keeps hand "
                         "edits (an environment without .gen_base/ needs the original texts first: env-gen skill, Template changes)")
        # hand migrations the framework logged for existing projects: '- Existing projects:' lines of
        # fw_env entries that are new since the base commit (the project's own fw_env is reset at bootstrap)
        fe = "verify/docs/memory/fw_env_memory.md"
        fe_t = _read_opt(os.path.join(tt, fe))
        fe_b = _read_opt(os.path.join(tb, fe)) if has_base else None
        if isinstance(fe_t, str):
            seen_b = set(_fw_migrations(fe_b)) if isinstance(fe_b, str) else set()
            for entry, line in _fw_migrations(fe_t):     # not 'head': that is the synced commit
                if (entry, line) not in seen_b:
                    notes.append("hand migration [%s]: %s" % (entry, line))
        if any(f.startswith(DEPLOY_PREFIXES) for f in changed_fw):
            notes.append("flow scripts changed - redeploy: bash verify/script/file_manage.sh")
        rc, st = _run(["git", "-C", SRC_REPO, "status", "--porcelain", "--", "verify", "deliver_bridge"])
        if rc == 0 and st.strip():
            notes.append("the framework has uncommitted changes - only its HEAD (%s) is synced" % head)
        if not has_base:
            notes.append("base commit %r not found in the framework - 2-way compare, every difference is a conflict" % base)
        if not dry:
            for v in reg_t["vars"]:      # a framework value now in the files of a value this project never set
                if v["id"] in fw_t and v["id"] not in a["applied"] and v["id"] not in a["answers"]:
                    a["applied"][v["id"]] = fw_t[v["id"]]
            a["synced_from"] = {"repo": src_label(), "commit": head, "date": TODAY,
                                "base": base if has_base else None, "source_values": fw_t}
            save_answers(root, a)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)

    order = ["conflict", "removed-modified", "delete?", "delete", "add", "take", "merge", "keep"]
    rows.sort(key=lambda r: (order.index(r[0]), r[1]))
    print("resync %s: framework %s -> %s (base %s)%s" % (proj, prev.get("commit"), head, base if has_base else "none",
                                                       " - DRY RUN, nothing written" if dry else ""))
    if markdown:
        print("\n| Action | File | Detail |\n|---|---|---|")
        for r in rows:
            print("| %s | `%s` | %s |" % r)
    else:
        for r in rows:
            print("%-17s %-60s %s" % r)
    for n in notes:
        print("NOTE: " + n)
    counts = {k: sum(1 for r in rows if r[0] == k) for k in order}
    print("\nsummary: " + ", ".join("%s %d" % (k, c) for k, c in counts.items() if c) if rows else "\nsummary: already in sync")


# ------------------------------------------------------------------------- main
def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--root", default=SRC_VERIFY, help="target verify/ directory (default: the one holding this script)")
    sub = ap.add_subparsers(dest="cmd")  # required= is 3.7+; checked below
    b = sub.add_parser("bootstrap")
    b.add_argument("--dst", required=True, help="new repo root")
    b.add_argument("--with", dest="withs", action="append", default=[], help="optional manifest group (a with:<flag> line in manifest.txt)")
    b.add_argument("--force", action="store_true")
    for name in ("detect", "status"):
        x = sub.add_parser(name)
        x.add_argument("--stage", choices=STAGES + ("all",), default="all")
    sc = sub.add_parser("scan")
    sc.add_argument("--markdown", action="store_true")
    s = sub.add_parser("set")
    s.add_argument("pairs", nargs="*", metavar="id=value",
                   help="value to record; a list variable takes a,b,c or a JSON array of strings; "
                        "id=@file reads the value from a file")
    s.add_argument("--defer", action="append", default=[])
    s.add_argument("--from", dest="src", help="prefill from another project's answers.json")
    p = sub.add_parser("apply")
    p.add_argument("--stage", choices=STAGES + ("all",), default="all")
    p.add_argument("--dry-run", action="store_true")
    p.add_argument("--force", action="store_true")
    c = sub.add_parser("check")
    c.add_argument("--stage", choices=STAGES + ("all",), default="all")
    c.add_argument("--markdown", action="store_true")
    c.add_argument("--hooks", action="store_true", help="only the write guard: does it block, did this Claude Code session load it, is Claude Code new enough")
    c.add_argument("--lint", action="store_true", help="verilator --lint-only of the design file lists (verification stage)")
    c.add_argument("--top", help="top module for --lint (default: rtl_tops answer)")
    c.add_argument("--probe-license", action="store_true", help="project stage: compile + run a one-line module with vcs to confirm the compile and runtime licenses")
    c.add_argument("--define", action="append", default=[], metavar="NAME[=VAL]",
                   help="extra +define+ for --lint (repeatable), e.g. a target switch the scan listed")
    au = sub.add_parser("audit", help="framework self-audit (run in the framework repo before committing framework changes)")
    au.add_argument("--markdown", action="store_true")
    au.add_argument("--tests", action="store_true", help="also run every test_*.py under .claude/ and script/")
    rs = sub.add_parser("resync", help="pull this framework's HEAD into the project at --root (run THIS repo's script)")
    rs.add_argument("--dry-run", action="store_true")
    rs.add_argument("--delete", action="append", default=[], help="repo-relative file removed in the framework: delete it (user-confirmed)")
    rs.add_argument("--base", help="framework commit the project last synced to (default: answers.json synced_from / bootstrapped_from)")
    rs.add_argument("--markdown", action="store_true")
    sh = sub.add_parser("shell-setup",
                        help="append the tool env lines to the login shell rc (~/.cshrc for csh/tcsh or an unknown "
                             "shell, ~/.bashrc for bash, ~/.zshrc for zsh); dry-run unless --doit")
    sh.add_argument("--env", action="append", default=[], metavar="NAME=VALUE", help="variable to set (repeatable)")
    sh.add_argument("--source", action="append", default=[], metavar="FILE", help="environment script to source (bash rc only; the OSS CAD Suite environment is POSIX sh)")
    sh.add_argument("--path", action="append", default=[], metavar="DIR", help="directory to prepend to PATH (repeatable)")
    sh.add_argument("--site-init", metavar="FILE", help="site EDA init script (init.csh for csh, the .sh one for bash), sourced when present")
    sh.add_argument("--module", action="append", default=[], metavar="NAME", help="environment module to load after --site-init (repeatable, e.g. vcs/<ver>)")
    sh.add_argument("--shell", choices=("csh", "bash", "zsh"), help="the shell whose rc is written (default: the login shell; needed when "
                    "it differs from $SHELL)")
    sh.add_argument("--replace", action="store_true", help="rewrite in place a variable the rc already sets to a different value (rc copied to <rc>.bak first)")
    sh.add_argument("--doit", action="store_true", help="write (default: print what would be added)")
    args = ap.parse_args()
    if not args.cmd:
        ap.print_help()
        sys.exit(2)
    root = os.path.abspath(args.root)
    if args.cmd == "bootstrap":
        cmd_bootstrap(args.dst, args.withs, args.force)
    elif args.cmd == "detect":
        print(json.dumps(detect(root, args.stage), indent=2, ensure_ascii=False))
    elif args.cmd == "scan":
        cmd_scan(root, args.markdown)
    elif args.cmd == "status":
        cmd_status(root, args.stage)
    elif args.cmd == "set":
        cmd_set(root, args.pairs, args.defer, args.src)
    elif args.cmd == "apply":
        cmd_apply(root, args.stage, args.dry_run, args.force)
    elif args.cmd == "check" and args.hooks:
        res = guard_findings(root, repo_of(root))
        for r in res:
            print("%-8s %-12s %s" % r)
        sys.exit(1 if any(r[0] == "FAIL" for r in res) else 0)
    elif args.cmd == "check":
        cmd_check(root, args.stage, args.markdown, args.lint, args.top, args.define, args.probe_license)
    elif args.cmd == "audit":
        cmd_audit(args.markdown, args.tests)
    elif args.cmd == "resync":
        cmd_resync(root, args.dry_run, set(args.delete), args.base, args.markdown)
    elif args.cmd == "shell-setup":
        entries = [("env",) + tuple(e.split("=", 1)) for e in args.env]
        entries += [("source", "", e) for e in args.source] + [("path", "", e) for e in args.path]
        if args.site_init or args.module:
            entries.append(("site", args.site_init or "", args.module))
        rc, add, skipped, replaced = write_shell_setup(entries, args.shell, args.doit, args.replace)
        print("shell rc: %s%s" % (rc, " - %d line(s) added, %d replaced" % (len(add), len(replaced))
                                  if args.doit and (add or replaced) else " - DRY RUN, rerun with --doit to write"))
        for var, cur, l in replaced:
            print("  ~ %s: %s  ->  %s%s" % (var, cur, l, "" if args.doit else "   (with --doit; backup <rc>.bak)"))
        for l in add:
            if l and l != SHELL_TAG:
                print("  + " + l)
        for l in skipped:
            if l and l != SHELL_TAG:
                print("  = already present: " + l)
        if args.shell is None:
            print("(login shell %s; $SHELL %s)" % (_login_shell() or "unknown", os.environ.get("SHELL") or "not set"))


if __name__ == "__main__":
    main()
