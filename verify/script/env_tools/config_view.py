#!/usr/bin/env python3
"""Show what a UVM environment config generates, as a level diagram of
uvm_env_config_template.json (or a proposal draft) - for choosing a level
partition, reviewing the config before `gen_uvm_env.py --guvc`, and review
meetings.

Usage (from script/env_tools/):
  python3 config_view.py                                   # the project config, text diagram
  python3 config_view.py -c <draft.json> --title "Proposal B: 2 blocks + system" \\
      --subsystem ss_a=m1,m2                               # subsystem sketch (planning only)
  python3 config_view.py -c <draft.json> --svg <out.svg>   # + level box diagram (browser, Markdown, slides)
  python3 config_view.py -c <draft.json> --mermaid         # + Mermaid diagram for a .md file
  python3 config_view.py -c <draft.json> --files           # + generated files per module
  python3 config_view.py -c <draft.json> --env             # + per-level UVM env structure (text)
  python3 config_view.py -c <draft.json> --env-svg <pfx>   # + env-structure SVGs per level
  python3 config_view.py -c <draft.json> --env-mermaid     # + env-structure Mermaid

Config description fields (all optional, spec2json fills them in the drafts):
  top-level "desc"  - the system's verification purpose, one line
  module "desc"     - the module's main verification task, one line
  subsystem "desc"  - the subsystem's verification purpose, one line
  --subsystem ...|task - CLI-only subsystem sketch (planning only; a config
                         'subsystems' entry is what --guvc generates)

Every view is derived from the JSON only, with the generator's own rule check
(gen_uvm_env.config_errors), so it always matches what --guvc would build.
Config 'subsystems' entries are generator-managed (drive map = the externally
driven members, uvm_subsys_<ss>.f filelists, +<SS>_SUBSYS_TEST cases); CLI
--subsystem groups stay planning-only annotations (draft sketches). Output
text is ASCII; exit status 1 when the config breaks a rule.
"""
import argparse
import json
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from gen_uvm_env import config_errors, subsystem_facts  # noqa: E402  (generator rules: single home)

REQUIRED = ("name", "has_tb_top", "is_active")   # read without a default by the generator
TEXT_W = 74                                      # text diagram width (fits an option preview)

# what each level verifies - the same one-liners on every view
LEVEL_DESC = {
    "system": "cross-module interaction, chip integration, chip-wide RAL",
    "subsystem": "group integration before the chip level",
    "block": "module standalone: protocol, registers, features",
}


def sys_desc(cfg):
    """The system's own purpose line (top-level config 'desc'), else the generic level line."""
    return str(cfg.get("desc") or "").strip() or LEVEL_DESC["system"]


def _trunc(s, n):
    s = str(s).strip()
    return s if len(s) <= n else s[:max(1, n - 3)] + "..."


def _wrap(s, n):
    """Word-aware split into chunks of at most n chars - unlimited lines, nothing dropped,
    no chunk wider than n: the boxes size themselves from the chunks, so text cannot
    overflow or overlap a neighbour."""
    s = " ".join(str(s).strip().split())
    if not s:
        return []
    if len(s) <= n:
        return [s]
    out, cur = [], ""
    for w in s.split(" "):
        while len(w) > n:                    # token longer than the line: hard-split it
            if cur:
                out.append(cur)
                cur = ""
            out.append(w[:n])
            w = w[n:]
        cand = (cur + " " + w) if cur else w
        if len(cand) > n and cur:
            out.append(cur)
            cur = w
        else:
            cur = cand
    if cur:
        out.append(cur)
    return out


def _est_w(s, size):
    """Rendered width estimate of a string in the SVG font (px)."""
    return int(len(s) * size * 0.56) + 2


# ------------------------------------------------------------------ model
def parse_subsystems(specs, mods, errs):
    """NAME=m1,m2[|task] -> (name, members, task or '')."""
    out, owner = [], {}
    for s in specs:
        spec, _, task = s.partition("|")
        name, _, members = spec.partition("=")
        ms = [m.strip().lower() for m in members.split(",") if m.strip()]
        if not name or not ms:
            errs.append("--subsystem %r: expected NAME=mod1,mod2[|task]" % s)
            continue
        keep = []
        for m in ms:
            if m not in mods:
                errs.append("subsystem %s: module '%s' is not in the config" % (name, m))
            elif m in owner:
                errs.append("subsystem %s: module '%s' is already in subsystem %s (one subsystem per module)" % (name, m, owner[m]))
            else:
                owner[m] = name
                keep.append(m)
        out.append((name, keep, task.strip()))
    return out


def module_facts(m, top_ral):
    return {
        "name": str(m.get("name", "?")).lower(),
        "mode": "active" if m.get("is_active") else "passive",
        "if": bool(m.get("has_interface", True)),
        "cfg": bool(m.get("has_config", True)),
        "adapter": m.get("adapter_type", "") or "",
        "ral": bool(m.get("enable_ral", True)) and top_ral,
        "block": bool(m.get("has_tb_top")),
        "desc": str(m.get("desc") or "").strip(),   # the module's main verification task (one line)
    }


def check(cfg, errs):
    seen = set()
    for i, m in enumerate(cfg.get("modules", [])):
        for k in REQUIRED:
            if k not in m:
                errs.append("module #%d (%s) has no '%s' - the generator requires it" % (i + 1, m.get("name", "?"), k))
        n = str(m.get("name", "")).lower()
        if n and not re.fullmatch(r"[a-z_][a-z0-9_]*", n):
            errs.append("module name '%s' is not a lower-case identifier (it prefixes classes, packages, files)" % n)
        if n in seen:
            errs.append("module '%s' is listed twice" % n)
        seen.add(n)
    errs.extend(config_errors(cfg))


def groups_of(facts, subviews):
    """System content as groups: (subsystem name or None, [facts], task, planned); members
    contiguous. subviews = env_subviews(): config 'subsystems' entries (generated by --guvc)
    and CLI --subsystem sketches (planned)."""
    placed, out = set(), []
    for sv in subviews:
        placed.update(f["name"] for f in sv["fs"])
        out.append((sv["name"], sv["fs"], sv["desc"], sv["planned"]))
    rest = [f for f in facts if f["name"] not in placed]
    if rest:
        out.append((None, rest, "", False))
    return out


def ss_tag(planned):
    """Origin label of a subsystem: a config entry is generated, a CLI sketch is not."""
    return "planned, hand-built" if planned else "generated by --guvc"


def _role(f, driven):
    """The agent role at one level: drive = active. A level can override the config's
    is_active (block tests always drive; a subsystem drives only its 'drive' members),
    so the config value is shown when it differs."""
    r = "active" if driven else "passive"
    return r if r == f["mode"] else "%s (config: %s)" % (r, f["mode"])


def ral_label(cfg):
    """chip RAL state for the system headers: no / yes (frontdoor <mod> | backdoor only)."""
    if not cfg.get("enable_ral", True):
        return "no"
    fd = cfg.get("ral_frontdoor", "") or ""
    return "yes (frontdoor %s)" % fd if fd else "yes (backdoor only)"


def summary(cfg, facts, errs):
    top_ral = bool(cfg.get("enable_ral", True))
    need = (["system"] if top_ral and facts else []) + ["block %s" % f["name"] for f in facts if f["block"] and f["ral"]]
    reg = ("needed by " + ", ".join(need) + "  (WSIM_REG_TABLE)") if need else "not needed"
    chk = "OK" if not errs else "%d ERROR(S)" % len(errs)
    return reg, chk


def tags(f):
    t = [f["mode"]] + (["RAL"] if f["ral"] else []) + (["adapter " + f["adapter"]] if f["adapter"] else [])
    return t


# ------------------------------------------------------------------ text
def _wrap_chips(chips, width):
    rows, cur = [], ""
    for c in chips:
        if cur and len(cur) + 2 + len(c) > width:
            rows.append(cur)
            cur = c
        else:
            cur = (cur + "  " + c) if cur else c
    if cur:
        rows.append(cur)
    return rows or [""]


def _box(title, body, width, edge="-", corner="+"):
    head = "%s%s %s " % (corner, edge * 2, title)
    lines = [head + edge * max(0, width - len(head) - 1) + corner]
    lines += ["| %-*s |" % (width - 4, b) for b in body]
    lines.append(corner + edge * (width - 2) + corner)
    return lines


def text_view(cfg, facts, subviews, title, errs):
    proj = cfg.get("project_name", "chip")
    top_ral = bool(cfg.get("enable_ral", True))
    L = [title] if title else []
    inner = TEXT_W - 4
    body = ["%s_env, chip RAL: %s, top_if: %s" % (cfg.get("env_name", "top"), ral_label(cfg),
                                                  "yes" if cfg.get("has_top_if_cfg") else "no")]
    body += _wrap("verifies: " + sys_desc(cfg), inner - 2)
    for name, fs, task, planned in groups_of(facts, subviews):
        chips = ["[%s]" % f["name"] for f in fs]
        if name is None:
            body += _wrap_chips(chips, inner)
        else:
            body += _box("SUBSYSTEM %s (%s)" % (name, ss_tag(planned)),
                         _wrap(task or LEVEL_DESC["subsystem"], inner - 10) +
                         _wrap_chips(chips, inner - 4), inner)
    if not facts:
        body.append("(no modules)")
    L += _box("SYSTEM  tb_top_%s.sv" % proj, body, TEXT_W, edge="=")
    blocks = [f for f in facts if f["block"]]
    if blocks:
        L.append("   | block level - " + LEVEL_DESC["block"])
        boxes = []
        for f in blocks:
            dlines = _wrap(f["desc"], 34) or ["(no desc)"]
            w = max(len("BLOCK %s" % f["name"]) + 6, len("tb_top_%s.sv" % f["name"]) + 4,
                    max(len(l) for l in dlines) + 4, 18)
            boxes.append(_box("BLOCK %s" % f["name"],
                              dlines + ["tb_top_%s.sv" % f["name"], "RAL" if f["ral"] else "no RAL",
                                        ("adapter " + f["adapter"]) if f["adapter"] else ""], w))
        row, roww = [], 0
        for b in boxes + [None]:
            if b is None or (row and roww + len(b[0]) + 1 > TEXT_W):
                h = max((len(bx) for bx in row), default=0)
                for i in range(h):
                    L.append(" ".join(bx[i] if i < len(bx) else " " * len(bx[0]) for bx in row))
                row, roww = [], 0
            if b is not None:
                row.append(b)
                roww += len(b[0]) + 1
    w = max([len(f["name"]) for f in facts] + [6])
    if facts:
        L.append("")
        L.append("%-*s  %-7s  %-3s  %-7s  %-9s  %-34s  %s" % (w, "module", "drive", "RAL", "adapter", "if/cfg", "task", "level"))
        sub_of = {f["name"]: sv["name"] for sv in subviews for f in sv["fs"]}
        for f in facts:
            lv = ["system"] + (["subsystem " + sub_of[f["name"]]] if f["name"] in sub_of else []) + (["block"] if f["block"] else [])
            L.append("%-*s  %-7s  %-3s  %-7s  %-9s  %-34s  %s" % (w, f["name"], f["mode"], "yes" if f["ral"] else "no",
                                                         f["adapter"] or "-",
                                                         "/".join(x for x, on in (("if", f["if"]), ("cfg", f["cfg"])) if on) or "-",
                                                         _trunc(f["desc"], 34) or "-",
                                                         " + ".join(lv)))
    reg, chk = summary(cfg, facts, errs)
    L.append("")
    L.append("register table: " + reg)
    L.append("check: " + chk)
    L.extend("  - " + e for e in errs)
    return "\n".join(L)


# ------------------------------------------------------------------ mermaid
def _brief_mod(f, driven=None):
    """name + compact tags: A/P (agent role at that level), R (RAL), adapter bus."""
    role = ("A" if driven else "P") if driven is not None else ("A" if f["mode"] == "active" else "P")
    return "%s(%s)" % (f["name"], ",".join([role] + (["R"] if f["ral"] else []) + ([f["adapter"]] if f["adapter"] else [])))


def brief_view(cfg, facts, subviews, title, errs):
    """Compact preview: one line per level (option previews of a partition choice)."""
    reg, chk = summary(cfg, facts, errs)
    L = ["%s: %d module(s), chip RAL %s, check %s" % (title or "config", len(facts), ral_label(cfg), chk)]
    if facts:
        L.append("  system   top_env: " + " ".join(_brief_mod(f) for f in facts))
    for sv in subviews:
        L.append("  subsys   %s [%s]: %s%s%s" % (
            sv["name"], "planned" if sv["planned"] else "generated",
            " ".join(_brief_mod(f, f["name"] in sv["drive"]) for f in sv["fs"]),
            "  frontdoor " + sv["fd"] if sv.get("fd") else "",
            "  - " + _trunc(sv["desc"], 50) if sv["desc"] else ""))
    blocks = [f for f in facts if f["block"]]
    if blocks:
        L.append("  block    " + " ".join(_brief_mod(f, True) for f in blocks))
    for f in facts:
        if f["desc"]:
            L.append("  %-8s %s" % (f["name"], _trunc(f["desc"], 70)))
    L.append("  reg table %s" % reg)
    L.append("  legend: A/P = agent active/passive at that level, R = RAL, apb/... = adapter bus")
    L.extend("  ERROR: " + e for e in errs)
    return "\n".join(L)


def mermaid_view(cfg, facts, subviews, title):
    proj = cfg.get("project_name", "chip")
    top_ral = bool(cfg.get("enable_ral", True))
    L = ["```mermaid", "flowchart TB"]
    if title:
        L.append("  %% " + title)
    L.append('  subgraph SYS["SYSTEM: tb_top_%s / %s_env / chip RAL: %s<br/>verifies: %s"]'
             % (proj, cfg.get("env_name", "top"), ral_label(cfg), _trunc(sys_desc(cfg), 60)))
    for name, fs, task, planned in groups_of(facts, subviews):
        ind = "    "
        if name is not None:
            L.append('    subgraph SS_%s["SUBSYSTEM %s (%s): %s"]' % (name, name, ss_tag(planned), _trunc(task, 48)))
            ind = "      "
        for f in fs:
            bits = ", ".join(tags(f)) + (": " + _trunc(f["desc"], 44) if f["desc"] else "")
            L.append('%sM_%s["%s<br/>%s"]' % (ind, f["name"], f["name"], bits))
        if name is not None:
            L.append("    end")
    L.append("  end")
    blocks = [f for f in facts if f["block"]]
    if blocks:
        L.append('  subgraph BLK["BLOCK LEVEL: %s"]' % LEVEL_DESC["block"])
        for f in blocks:
            bits = "RAL" if f["ral"] else "no RAL"
            if f["desc"]:
                bits += "<br/>" + _trunc(f["desc"], 44)
            L.append('    B_%s["tb_top_%s<br/>%s"]' % (f["name"], f["name"], bits))
        L.append("  end")
        for f in blocks:
            L.append("  M_%s -.-> B_%s" % (f["name"], f["name"]))
    L.append("```")
    return "\n".join(L)


# ------------------------------------------------------------------ svg
def _esc(s):
    return str(s).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;").replace('"', "&quot;")


CHIP_W, GAP, PAD = 150, 16, 18    # chip: width fits the wrapped desc; height is dynamic
MAX_W = 1080
COL = {"active": "#dbeafe", "passive": "#eef0f3", "sys": "#f8fafc", "ss": "#fff7ed", "blk": "#ecfdf5",
       "line": "#334155", "muted": "#64748b", "ok": "#15803d", "err": "#b91c1c", "ral": "#7c3aed"}


def _flow_rows(fs, boxw, cw):
    """Greedy rows of (fact, x) inside a box of width boxw (PAD padding, GAP between chips)."""
    rows, row, x = [], [], PAD
    for f in fs:
        w = cw[f["name"]]
        if row and x + w > boxw - PAD:
            rows.append(row)
            row, x = [], PAD
        row.append((f, x))
        x += w + GAP
    if row:
        rows.append(row)
    return rows or [[]]


def svg_view(cfg, facts, subviews, title, errs):
    proj = cfg.get("project_name", "chip")
    top_ral = bool(cfg.get("enable_ral", True))
    E = []          # svg elements

    def rect(x, y, w, h, fill, stroke=COL["line"], dash=False, rx=8, sw=1.5):
        E.append('<rect x="%d" y="%d" width="%d" height="%d" rx="%d" fill="%s" stroke="%s" stroke-width="%s"%s/>'
                 % (x, y, w, h, rx, fill, stroke, sw, ' stroke-dasharray="6 4"' if dash else ""))

    def text(x, y, s, size=13, weight="normal", color="#0f172a", anchor="start"):
        E.append('<text x="%d" y="%d" font-size="%d" font-weight="%s" fill="%s" text-anchor="%s">%s</text>'
                 % (x, y, size, weight, color, anchor, _esc(s)))

    # register frontdoor per level (FRONTDOOR badge) and subsystem members that only
    # monitor there (not in the entry's 'drive'): both facts come from the generator rules
    fd_lv = {}
    if top_ral and cfg.get("ral_frontdoor"):
        fd_lv.setdefault(str(cfg["ral_frontdoor"]).lower(), []).append("sys")
    mon_ss = set()
    for sv in subviews:
        if sv.get("fd"):
            fd_lv.setdefault(sv["fd"], []).append("subsys")
        if not sv["planned"]:
            mon_ss.update(f["name"] for f in sv["fs"] if f["name"] not in sv["drive"])

    def fd_badge(f):
        lv = fd_lv.get(f["name"])
        return ("FRONTDOOR " + "+".join(lv)) if lv else ""

    # chip metrics: every line hard-wrapped, so width/height always fit the content
    def chip_metrics(f):
        dl = _wrap(f["desc"], 22)
        bw = (_est_w(fd_badge(f), 9) + 12) if fd_badge(f) else 0
        w = max([CHIP_W, bw + (54 if f["block"] else 0) + 12] + [_est_w(l, 10) + 24 for l in dl])
        h = (56 + (14 if f["adapter"] else 0) + (14 if f["name"] in mon_ss else 0)
             + 13 * len(dl) + 8)
        return w, max(h, 64), dl

    cw, ch, cdl = {}, {}, {}
    for f in facts:
        cw[f["name"]], ch[f["name"]], cdl[f["name"]] = chip_metrics(f)

    def chip(x, y, w, h, f, dl):
        rect(x, y, w, h, COL[f["mode"]], stroke="#047857" if f["block"] else COL["line"],
             rx=10, sw=2.2 if f["block"] else 1.5)
        if f["block"]:      # this module also has its own block-level tb top (box in the BLOCK LEVEL band)
            rect(x + w - 50, y - 9, 46, 17, "#047857", stroke="#047857", rx=8, sw=1)
            text(x + w - 27, y + 3, "BLOCK", 10, "bold", "#ffffff", anchor="middle")
        if fd_badge(f):     # this module's adapter carries register access at that level
            bw = _est_w(fd_badge(f), 9) + 12
            rect(x + 4, y - 9, bw, 17, COL["ral"], stroke=COL["ral"], rx=8, sw=1)
            text(x + 4 + bw // 2, y + 3, fd_badge(f), 9, "bold", "#ffffff", anchor="middle")
        text(x + w // 2, y + 22, f["name"], 14, "bold", anchor="middle")
        t = f["mode"] + ("  |  RAL" if f["ral"] else "")
        text(x + w // 2, y + 38, t, 11, color=COL["ral"] if f["ral"] else COL["muted"], anchor="middle")
        dy = 52
        if f["adapter"]:
            text(x + w // 2, y + dy, "adapter " + f["adapter"], 11, color=COL["muted"], anchor="middle")
            dy += 14
        if f["name"] in mon_ss:
            text(x + w // 2, y + dy, "subsys: monitor only", 11, "bold", "#c2410c", anchor="middle")
            dy += 14
        for i, l in enumerate(dl):
            text(x + w // 2, y + dy + 2 + i * 13, l, 10, color="#475569", anchor="middle")

    inner_w = MAX_W - 2 * PAD

    # lay out the groups inside the system box (flow layout, groups wrap as units);
    # every box is sized from its hard-wrapped text, so nothing can overflow onto a neighbour
    items = []      # (kind, name, fs, task_chunks, w, h, rows, row_hs, planned)
    for name, fs, task, planned in groups_of(facts, subviews):
        if name is None:
            for f in fs:
                items.append(("chip", None, [f], [], cw[f["name"]], ch[f["name"]], None, None, False))
        else:
            tcl = _wrap(task or LEVEL_DESC["subsystem"], 40)
            avail = inner_w - 4 * PAD
            one_row = sum(cw[f["name"]] for f in fs) + GAP * (len(fs) - 1) + 2 * PAD
            boxw = min(max(one_row, max([0] + [_est_w(l, 10) + 24 for l in tcl])), avail)
            rows = _flow_rows(fs, boxw, cw)
            row_hs = [max(ch[f["name"]] for f, _ in row) for row in rows]
            task_h = 15 + 13 * len(tcl) + 4
            h = PAD + task_h + sum(row_hs) + GAP * (len(rows) - 1) + PAD
            items.append(("ss", name, fs, tcl, boxw, h, rows, row_hs, planned))
    top = 56 if title else 24
    sys_x, sys_y = PAD, top
    cap_lines = _wrap(sys_desc(cfg), int((inner_w - 32) / 6.2))
    sys_cap_h = 16 * len(cap_lines) + 8
    cx, cy, rowh, used_w = sys_x + PAD, sys_y + 44 + sys_cap_h, 0, 0
    placed = []
    for it in items:
        if cx + it[4] > sys_x + inner_w - PAD and cx > sys_x + PAD:
            cx, cy, rowh = sys_x + PAD, cy + rowh + GAP, 0
        placed.append((it, cx, cy))
        used_w = max(used_w, cx + it[4] - sys_x)
        cx += it[4] + GAP
        rowh = max(rowh, it[5])
    sys_w = max(used_w + PAD, 520)
    sys_h = (cy + rowh + PAD - sys_y) if items else 110
    rect(sys_x, sys_y, sys_w, sys_h, COL["sys"], sw=2.2, rx=12)
    text(sys_x + 16, sys_y + 26, "SYSTEM   tb_top_%s.sv   (%s_env, uvm.f)" % (proj, cfg.get("env_name", "top")), 16, "bold")
    text(sys_x + sys_w - 16, sys_y + 26, "chip RAL: %s    top_if: %s" % (ral_label(cfg),
                                                                         "yes" if cfg.get("has_top_if_cfg") else "no"),
         12, color=COL["muted"], anchor="end")
    for i, l in enumerate(cap_lines):
        text(sys_x + 16, sys_y + 44 + i * 16, l, 12, color=COL["muted"])
    if not items:
        text(sys_x + 16, sys_y + 60 + sys_cap_h, "(no modules)", 13, color=COL["muted"])
    for (kind, name, fs, tcl, w, h, rows, row_hs, planned), x, y in placed:
        if kind == "chip":
            chip(x, y, w, h, fs[0], cdl[fs[0]["name"]])
            continue
        rect(x, y, w, h, COL["ss"], stroke="#c2410c", dash=planned, rx=10)
        text(x + 12, y + 18, "SUBSYSTEM %s  (%s)" % (name, ss_tag(planned)), 12, "bold", "#c2410c")
        for i, l in enumerate(tcl):
            text(x + 12, y + 33 + i * 13, l, 10, color="#9a3412")
        task_h = 15 + 13 * len(tcl) + 4
        yy = y + PAD + task_h
        for row, rh in zip(rows, row_hs):
            for f, fx in row:
                chip(x + fx, yy, cw[f["name"]], ch[f["name"]], f, cdl[f["name"]])
            yy += rh + GAP

    # block level band below the system box; matched to the BLOCK-tagged modules by name
    blocks = [f for f in facts if f["block"]]
    y = sys_y + sys_h
    if blocks:
        limit = sys_x + max(sys_w, 3 * (CHIP_W + GAP))
        band_y = y + 26
        text(sys_x + 2, band_y + 16, "BLOCK LEVEL - %s   (own tb top + uvm_blk_<mod>.f)" % LEVEL_DESC["block"],
             14, "bold", "#047857")
        bx, byy, row_bot = sys_x, band_y + 30, 0

        def blk_metrics(f):
            bl = _wrap(f["desc"], 28)
            bw = max([190] + [_est_w(l, 10.5) + 26 for l in bl])
            bh = 36 + 13 * len(bl) + 34
            return bw, bh, bl

        bm = {f["name"]: blk_metrics(f) for f in blocks}
        for f in blocks:
            bw, bh, bl = bm[f["name"]]
            if bx + bw > limit and bx > sys_x:
                bx, byy = sys_x, row_bot + GAP
            rect(bx, byy, bw, bh, COL["blk"], stroke="#047857", rx=10, sw=1.8)
            text(bx + bw // 2, byy + 22, f["name"], 14, "bold", anchor="middle")
            for i, l in enumerate(bl):
                text(bx + bw // 2, byy + 38 + i * 13, l, 10.5, color="#475569", anchor="middle")
            text(bx + bw // 2, byy + 38 + 13 * len(bl) + 4, "tb_top_%s.sv" % f["name"], 11,
                 color=COL["muted"], anchor="middle")
            text(bx + bw // 2, byy + 38 + 13 * len(bl) + 20, "RAL" if f["ral"] else "no RAL", 11,
                 color=COL["ral"] if f["ral"] else COL["muted"], anchor="middle")
            row_bot = max(row_bot, byy + bh)
            bx += bw + GAP
        y = row_bot

    # legend + summary
    reg, chk = summary(cfg, facts, errs)
    y += 34
    lx = sys_x
    legend = [(COL["active"], "active module (drives)", COL["line"], False),
              (COL["passive"], "passive module (monitor only)", COL["line"], False),
              (COL["ss"], "subsystem (config entry, generated)", "#c2410c", False)]
    if any(sv["planned"] for sv in subviews):
        legend.append((COL["ss"], "subsystem sketch (--subsystem, planning only)", "#c2410c", True))
    legend.append((COL["blk"], "BLOCK tag / box: also verified at block level", "#047857", False))
    if fd_lv:
        legend.append((COL["ral"], "FRONTDOOR tag: its bus carries register access (sys / subsys)", COL["ral"], False))
    if mon_ss:
        legend.append(("#ffffff", "subsys: monitor only - not driven at the subsystem boundary", "#c2410c", False))
    lx0, lmax, lw_max = lx, max(sys_x + sys_w, 900), lx
    for fill, label, stroke, dash in legend:
        lw = 24 + int(6.4 * len(label)) + 28
        if lx > lx0 and lx + lw > lmax:      # wrap the legend instead of widening the picture
            lx, y = lx0, y + 22
        rect(lx, y - 12, 18, 14, fill, stroke=stroke, dash=dash, rx=3, sw=1.2)
        text(lx + 24, y, label, 12, color=COL["muted"])
        lx += lw
        lw_max = max(lw_max, lx)
    y += 24
    lvl_line = "system: %s | subsystem: %s | block: %s" % (LEVEL_DESC["system"],
                                                               LEVEL_DESC["subsystem"], LEVEL_DESC["block"])
    text(sys_x, y, lvl_line, 12, color=COL["muted"])
    lw_max = max(lw_max, sys_x + _est_w(lvl_line, 12), sys_x + _est_w("register table: " + reg, 13))
    y += 26
    text(sys_x, y, "register table: " + reg, 13)
    y += 22
    text(sys_x, y, "check: " + chk, 13, "bold", COL["ok"] if not errs else COL["err"])
    for e in errs:
        y += 18
        text(sys_x + 16, y, "- " + e, 12, color=COL["err"])
    W = max(sys_w + 2 * PAD, lw_max + PAD, 640, (_est_w(title, 20) + 2 * PAD) if title else 0)
    H = y + PAD + 8
    head = ['<svg xmlns="http://www.w3.org/2000/svg" width="%d" height="%d" viewBox="0 0 %d %d" '
            'font-family="Segoe UI, Helvetica, Arial, sans-serif">' % (W, H, W, H),
            '<rect width="100%" height="100%" fill="#ffffff"/>']
    if title:
        head.append('<text x="%d" y="34" font-size="20" font-weight="bold" fill="#0f172a">%s</text>' % (PAD, _esc(title)))
    return "\n".join(head + E + ["</svg>", ""])


# ---------------------------------------------------- env structure (per level)
def env_subviews(cfg, facts, cli_subs, errs):
    """Subsystem data for the env-structure views. Config 'subsystems' entries are real
    (drive map = the externally driven members, generator-validated); CLI --subsystem
    annotations stay planning-only (drive defaults to all members). A module owned by
    both a config and a CLI subsystem is an error."""
    from gen_uvm_env import subsystem_facts as _ssf  # local alias: the same single home
    by = {f["name"]: f for f in facts}
    out, owner = [], {}
    for s in subsystem_facts(cfg):
        fs = [by[m] for m in s["members"] if m in by]
        out.append({"name": s["name"], "fs": fs, "drive": set(s["drive"]),
                    "desc": s["desc"], "planned": False, "fd": s["ral_frontdoor"]})
        for m in s["members"]:
            owner[m] = s["name"]
    for name, ms, task in cli_subs:
        fs = [by[m] for m in ms if m in by]
        out.append({"name": name, "fs": fs, "drive": set(ms), "desc": task, "planned": True, "fd": None})
        for m in ms:
            if m in owner:
                errs.append("module '%s' is in config subsystem %s and CLI subsystem %s - "
                            "the env views need one subsystem per module" % (m, owner[m], name))
            owner[m] = name
    return out


def _env_line(f, driven):
    comps = "[seqr drv mon sb cov]" if driven else "[seqr mon sb cov]"
    bits = [comps, _role(f, driven), "adapter " + f["adapter"] if f["adapter"] else "",
            "RAL" if f["ral"] else ""]
    return "%-20s %s" % (f["name"] + "_env", "  ".join(b for b in bits if b))


def _env_ral_chain(f):
    return "chip model -> reg2%s adapter -> %s vseqr (frontdoor; hdl_path: to be updated)" % (
        f["adapter"], f["name"])


def env_subsys_text(sv):
    """Built-in text section of one subsystem (used for CLI sketches next to the envdiag view)."""
    L = []
    L.append("")
    tag = ss_tag(sv["planned"])
    L.append("SUBSYSTEM %s  tb_top_%s.sv  (%s)   %s" % (sv["name"], sv["name"], tag,
                                                        _trunc(sv["desc"], 40)))
    L.append("  tb_top_%s -> %s_subsys_base_test (member envs created directly, no top_env)"
             % (sv["name"], sv["name"]))
    for f in sv["fs"]:
        driven = f["name"] in sv["drive"]
        suffix = "  <-- external stimulus" if driven else "  (internal: driven through the interconnect)"
        L.append("  " + _env_line(f, driven) + suffix)
    for f in [x for x in sv["fs"] if x["adapter"] and sv.get("fd") in (None, x["name"])]:
        L.append("  RAL     " + _env_ral_chain(f))
    L.append("  flow    seq -> seqr -> drv -> DUT -> mon -> sb/cov (drv only on drive members)")
    L.append("  files   test/<ss>_subsys_base_test.sv, seq/<ss>_subsys_base_seq.sv, tb_top_<ss>.sv,")
    L.append("          uvm_subsys_<ss>.f, json/case/<ss>.json (macro +<SS>_SUBSYS_TEST)")
    L.append("  tbd     sb logic, virtual seq content, DUT instance + if_conn wiring (hand)")
    return L


def env_text_view(cfg, facts, subviews, title, errs):
    pid = cfg.get("project_name", "chip")
    top_ral = bool(cfg.get("enable_ral", True))
    L = [title] if title else ["UVM ENV STRUCTURE (derived from the config; UVC shape per gen_uvc.py)"]
    L.append("legend: generated = generator skeleton | planned = hand-built | tbd = dev_agent fill-in")
    L.append("")
    L.append("SYSTEM  tb_top_%s.sv -> top_env" % pid)
    for f in facts:
        L.append("  " + _env_line(f, f["mode"] == "active"))
    vseqr = ", ".join(f["name"] + "_seqr" for f in facts) or "(no modules)"
    L.append("  vseqr   top_virtual_sequencer -> %s   (virtual seqs: tbd)" % vseqr)
    fd = str(cfg.get("ral_frontdoor", "") or "").lower()
    fdf = next((f for f in facts if f["name"] == fd and f["adapter"]), None)
    if top_ral and fdf:
        L.append("  RAL     " + _env_ral_chain(fdf) + "   (config ral_frontdoor)")
    elif top_ral and facts:
        L.append("  RAL     chip model created; frontdoor not wired (config ral_frontdoor is empty): "
                 "backdoor / hdl_path only")
    L.append("  top_if  %s" % ("yes" if cfg.get("has_top_if_cfg") else "no"))
    L.append("  flow    seq -> seqr -> drv -> DUT -> mon -> sb/cov   (drv only on active modules)")
    L.append("  tbd     sb check logic, comm_<mod>_methods, adapter conversion (stub), chip hdl_path (config ral_hdl_path_root)")

    for sv in subviews:
        L += env_subsys_text(sv)

    blocks = [f for f in facts if f["block"]]
    for f in blocks:
        L.append("")
        L.append("BLOCK %s  tb_top_%s.sv -> %s_block_base_test (agent always active)" % (
            f["name"], f["name"], f["name"]))
        L.append("  " + _env_line(f, True))
        if f["adapter"]:
            L.append("  RAL     block wiring: " + _env_ral_chain(f))
        L.append("  files   test/<mod>_block_base_test.sv, seq/<mod>_block_base_seq.sv,")
        L.append("          tb_top_<mod>.sv, uvm_blk_<mod>.f (macro +<MOD>_BLOCK_TEST)")

    reg, chk = summary(cfg, facts, errs)
    L.append("")
    L.append("register table: " + reg)
    L.append("check: " + chk)
    L.extend("  - " + e for e in errs)
    return "\n".join(L)


def env_mermaid_view(cfg, facts, subviews, title):
    """One Mermaid flowchart per level (system / each subsystem / each block), joined
    by blank lines - paste the wanted section into a .md file."""
    pid = cfg.get("project_name", "chip")
    top_ral = bool(cfg.get("enable_ral", True))
    blocks_out = []

    def node_id(n):
        return "".join(c for c in n if c.isalnum() or c == "_")

    def env_label(f, driven):
        comps = "seqr / drv / mon / sb / cov" if driven else "seqr / mon / sb / cov"
        bits = [_role(f, driven) + (" - drives" if driven else " - monitor-only")]
        if f["adapter"]:
            bits.append("adapter " + f["adapter"])
        if f["ral"]:
            bits.append("RAL")
        return "%s_env&lt;br/&gt;%s&lt;br/&gt;%s" % (f["name"], comps, ", ".join(bits))

    def chain_section(hdr, kind, envs, drive_of, dut, extra):
        L = ["```mermaid", "flowchart TB"]
        if title:
            L.append("  %% " + title)
        L.append('  TB["%s"]' % hdr)
        L.append('  subgraph ENV["%s"]' % kind)
        for f in envs:
            L.append('    E_%s["%s"]' % (node_id(f["name"]), env_label(f, drive_of(f))))
        L.append("  end")
        for f in envs:
            if drive_of(f):
                L.append('  E_%s --> IF_%s' % (node_id(f["name"]), node_id(f["name"])))
            else:
                L.append('  IF_%s -.-> E_%s' % (node_id(f["name"]), node_id(f["name"])))
            if f["if"]:
                L.append('  IF_%s --> DUT' % node_id(f["name"]))
        if extra:
            L.extend(extra)
        L.append('  DUT["%s"]' % dut)
        L.append("```")
        return L

    if facts:
        extra = []
        fd = str(cfg.get("ral_frontdoor", "") or "").lower()
        if top_ral and any(f["name"] == fd and f["adapter"] for f in facts):
            aid = node_id(fd) + "_ad"
            extra += ['  RAL["chip RAL model (frontdoor: config ral_frontdoor)"]',
                      '  RAL --> %s' % aid, '  %s -.-> E_%s' % (aid, node_id(fd))]
        elif top_ral:   # ral_frontdoor empty: the generator wires no system frontdoor
            extra.append('  RAL["chip RAL model (frontdoor not wired - ral_frontdoor empty: backdoor / hdl_path only)"]')
        if facts:
            extra.insert(0, '  VSQR["top_virtual_sequencer -> %s (virtual seqs tbd)"] -.-> ENV'
                         % ", ".join(f["name"] + "_seqr" for f in facts))
        blocks_out.append("\n".join(chain_section(
            "tb_top_%s.sv (vif + config_db, one initial)" % pid,
            "top_env", facts, lambda f: f["mode"] == "active",
            "DUT %s (chip; if_conn dut_* nets, hand work)" % pid, extra)))
    for sv in subviews:
        extra = []
        for f in sv["fs"]:
            if f["adapter"] and sv.get("fd") in (None, f["name"]):   # config entry: its ral_frontdoor only
                aid = node_id(sv["name"]) + "_" + node_id(f["name"]) + "_ad"
                extra.append('  RAL --> %s' % aid)
                extra.append('  %s -.-> E_%s' % (aid, node_id(f["name"])))
        if extra:
            extra.insert(0, '  RAL["chip RAL model (frontdoor; hdl_path tbd)"]')
        extra.append('  T["%s_subsys_base_test: member envs created directly, no top_env; '
                     'seqs start on (mod)_env.vseqr_h (tbd)"] --- ENV' % sv["name"])
        blocks_out.append("\n".join(chain_section(
            "tb_top_%s.sv (%s)" % (sv["name"], ss_tag(sv["planned"])),
            "%s_subsys_base_test" % sv["name"], sv["fs"], lambda f, sv=sv: f["name"] in sv["drive"],
            "SUBSYSTEM DUT %s (hand instance)" % sv["name"], extra)))
    for f in [x for x in facts if x["block"]]:
        blocks_out.append("\n".join(chain_section(
            "tb_top_%s.sv (clk/rst from template)" % f["name"],
            "%s_block_base_test" % f["name"], [f], lambda f: True,
            "DUT %s (module; if_conn dut_* nets, hand work)" % f["name"],
            ['  RAL["chip RAL model - block wiring (unvalidated)"] --> %s_ad --> E_%s'
             % (node_id(f["name"]), node_id(f["name"]))] if f["adapter"] else [])))
    return "\n\n".join(blocks_out)


# ---------------------------------------------- env structure SVG (per level)
def env_svg_views(cfg, facts, subviews, title, errs):
    """Per-level env-structure SVGs as [(suffix, svg_string)]: _system, one
    _subsys_<ss> per subsystem, one _blk_<mod> per block-capable module.
    Bands top-down: tb_top -> env band (vseqr bar + env boxes) -> RAL/adapter row ->
    interface row -> DUT; arrows carry the data-flow (stimulus down, observe up,
    RAL frontdoor purple, vif/config_db into the env band)."""
    pid = cfg.get("project_name", "chip")
    top_ral = bool(cfg.get("enable_ral", True))
    E = []                       # svg elements
    marker_colors = []

    def rect(x, y, w, h, fill, stroke=COL["line"], dash=False, rx=8, sw=1.5):
        E.append('<rect x="%d" y="%d" width="%d" height="%d" rx="%d" fill="%s" stroke="%s" stroke-width="%s"%s/>'
                 % (x, y, w, h, rx, fill, stroke, sw, ' stroke-dasharray="6 4"' if dash else ""))

    def text(x, y, s, size=13, weight="normal", color="#0f172a", anchor="start"):
        E.append('<text x="%d" y="%d" font-size="%s" font-weight="%s" fill="%s" text-anchor="%s">%s</text>'
                 % (x, y, size, weight, color, anchor, _esc(s)))

    def arrow(x1, y1, x2, y2, color, dash=False, w=1.5, both=False):
        mid = (' stroke-dasharray="%s"' % ("8 5" if dash else ("2 3" if color == COL["ral"] else ""))) \
            if dash or color == COL["ral"] else ""
        sw = ' stroke-width="%s"' % w if w != 1.5 else ""
        if both:
            E.append('<line x1="%d" y1="%d" x2="%d" y2="%d" stroke="%s"%s%s '
                     'marker-start="url(#arr_%s)" marker-end="url(#arr_%s)"/>'
                     % (x1, y1, x2, y2, color, mid, sw, color[1:], color[1:]))
        else:
            E.append('<line x1="%d" y1="%d" x2="%d" y2="%d" stroke="%s"%s%s marker-end="url(#arr_%s)"/>'
                     % (x1, y1, x2, y2, color, mid, sw, color[1:]))
        if color[1:] not in marker_colors:
            marker_colors.append(color[1:])

    def env_box_metrics(f, driven):
        name = f["name"] + "_env"
        w = max(150, _est_w(name, 13) + 28)
        comps = "[seqr drv mon sb cov]" if driven else "[seqr mon sb cov]"
        tag = _role(f, driven) + ((" | adapter " + f["adapter"]) if f["adapter"] else "") + (" | RAL" if f["ral"] else "")
        return w, 64, name, comps, tag

    def env_box(x, y, w, h, name, comps, tag, planned):
        fill = COL["ss"] if planned else COL["active"]
        stroke = "#c2410c" if planned else COL["line"]
        rect(x, y, w, h, fill, stroke=stroke, dash=planned, rx=10, sw=1.8)
        text(x + w // 2, y + 20, name, 13, "bold", anchor="middle")
        text(x + w // 2, y + 36, comps, 10.5, color="#475569", anchor="middle")
        text(x + w // 2, y + 51, tag, 10.5, color=COL["ral"] if "RAL" in tag else COL["muted"], anchor="middle")

    def render(heading, kind, envs, drive_of, dut_label, planned, ral_chain, vseqr_line, fd=None):
        nonlocal E
        E = []
        marker_colors.clear()
        inner_w = MAX_W - 2 * PAD
        top = 44 if title else 24
        # band A: tb top
        rect(PAD, top, inner_w, 40, COL["sys"], sw=2, rx=10)
        text(PAD + 14, top + 25, heading, 14, "bold")
        b_y = top + 40 + 34
        arrow(PAD + 40, top + 40, PAD + 40, b_y, COL["muted"], w=1.2)
        text(PAD + 52, (top + 40 + b_y) // 2 + 4, "vif + cfg via config_db (one initial)", 10.5, color=COL["muted"])
        # band B: env band (title bar + env grid). Size it first and draw it before its
        # content: SVG paints in document order, so a later band rect would hide the boxes.
        bar_h = 24 if vseqr_line else 0
        grid_y = b_y + bar_h + (12 if bar_h else 0)
        metrics = {f["name"]: env_box_metrics(f, drive_of(f)) for f in envs}
        rows = _flow_rows(envs, inner_w - 2 * PAD,
                          {n: m[0] for n, m in metrics.items()})
        row_hs = [max([metrics[f["name"]][1] for f, _ in row], default=0) for row in rows]
        grid_h = sum(row_hs) + GAP * max(0, len(row_hs) - 1)
        band_b_h = bar_h + (12 if bar_h else 0) + grid_h + PAD
        rect(PAD, b_y, inner_w, band_b_h, COL["ss"] if planned else COL["sys"],
             stroke="#c2410c" if planned else COL["line"], dash=planned, rx=12, sw=2)
        if vseqr_line:
            rect(PAD, b_y, inner_w, bar_h, COL["sys"], rx=6, sw=1)
            text(PAD + 12, b_y + 16, vseqr_line, 11, color=COL["muted"])
        env_pos = {}
        ry = grid_y
        for row, rh in zip(rows, row_hs):
            for f, fx in row:
                w, h, name, comps, tag = metrics[f["name"]]
                env_box(PAD + fx, ry, w, h, name, comps, tag, planned)
                env_pos[f["name"]] = (PAD + fx + w // 2, ry + h)   # (cx, bottom)
            ry += rh + GAP
        # band B2: RAL + adapter chips
        ral_y = b_y + band_b_h + 16
        # fd: system level - only the config ral_frontdoor module is wired (None = every adapter)
        ral_items = [(f, "reg2%s  %s" % (f["adapter"], f["name"])) for f in envs
                     if f["adapter"] and (fd is None or f["name"] == fd)]
        if ral_chain and ral_items:
            rx = PAD + 6
            rect(rx, ral_y, 150, 26, COL["sys"], stroke=COL["ral"], rx=8, sw=1.4)
            text(rx + 75, ral_y + 17, "RAL chip model", 11, "bold", COL["ral"], anchor="middle")
            rx += 170
            chip_pos = {}
            for f, label in ral_items:
                cw = _est_w(label, 11) + 26
                rect(rx, ral_y, cw, 26, "#f5f3ff", stroke=COL["ral"], rx=8, sw=1.4)
                text(rx + cw // 2, ral_y + 17, label, 11, COL["ral"], anchor="middle")
                chip_pos[f["name"]] = (rx, rx + cw)
                rx += cw + 14
            rect_next = ral_y + 26 + 34
        else:
            chip_pos, rect_next = {}, ral_y
        # band C: interface chips
        if_y = rect_next
        ifs = [f for f in envs if f["if"]]
        if_pos = {}
        ix = PAD + 6
        for f in ifs:
            label = f["name"] + "_if"
            cw = _est_w(label, 11) + 24
            rect(ix, if_y, cw, 26, "#ffffff", stroke=COL["muted"], rx=8, sw=1.2)
            text(ix + cw // 2, if_y + 17, label, 11, COL["muted"], anchor="middle")
            if_pos[f["name"]] = (ix + cw // 2, ix, ix + cw)
            ix += cw + 14
        # band D: DUT box
        dut_y = if_y + 26 + 30
        rect(PAD + 60, dut_y, inner_w - 120, 40, "#eef2f7", stroke=COL["line"], rx=10, sw=2)
        text(PAD + inner_w // 2, dut_y + 25, dut_label, 13, "bold", anchor="middle")
        text(PAD + inner_w // 2, dut_y + 54, "if_conn: dut_* nets per member (hand work)", 10.5,
             color=COL["muted"], anchor="middle")
        # arrows: stimulus (env -> if) and observe (if -> env), offset +-7;
        # RAL frontdoor (adapter chip -> member env, dotted purple) + adapter -> RAL box
        for f in envs:
            if f["name"] not in if_pos:
                continue
            gx, gy = env_pos[f["name"]]
            icx = if_pos[f["name"]][0]
            if drive_of(f):
                arrow(gx - 7, gy, icx - 7, if_y, COL["line"])
            arrow(icx + 7, if_y, gx + 7, gy, COL["muted"], dash=True, w=1.2)
            arrow(if_pos[f["name"]][0], if_y + 26, if_pos[f["name"]][0], dut_y, COL["muted"], w=1)
        if ral_chain:
            rx0 = PAD + 6
            for f, _label in ral_items:
                cx0, cx1 = chip_pos[f["name"]]
                acx = (cx0 + cx1) // 2
                arrow(acx, ral_y, acx, env_pos[f["name"]][1], COL["ral"])
                if cx0 >= rx0 + 150:
                    arrow(rx0 + 150, ral_y + 13, cx0, ral_y + 13, COL["ral"])
                    rx0 = cx1
        # legend + tbd
        ly = dut_y + 40 + 24
        lx = PAD
        for stroke, label, dash in ((COL["line"], "stimulus: drv -> DUT (drive members)", False),
                                    (COL["muted"], "observe: DUT -> mon -> sb/cov", True),
                                    (COL["ral"], "RAL frontdoor (adapter -> member vseqr)", False)):
            arrow(lx, ly, lx + 34, ly, stroke, dash=dash, w=1.5)
            text(lx + 42, ly + 4, label, 11, color=COL["muted"])
            lx += 42 + int(6.4 * len(label)) + 26
        reg, chk = summary(cfg, facts, errs)
        ly += 24
        text(PAD, ly, "tbd: sb check logic, comm methods, adapter conversion (stub), RAL hdl_path (config ral_hdl_path_root), virtual seqs", 11, color=COL["muted"])
        ly += 22
        text(PAD, ly, "register table: " + reg, 12)
        ly += 20
        text(PAD, ly, "check: " + chk, 12, "bold", COL["ok"] if not errs else COL["err"])
        for e in errs[:3]:
            ly += 17
            text(PAD + 14, ly, "- " + e, 11, color=COL["err"])
        if planned:     # drawn last (on top), right-aligned inside the tb_top band
            text(PAD + inner_w - 14, top + 25, "PLANNED, HAND-BUILT", 13, "bold", "#c2410c", anchor="end")
        # markers
        W = max(MAX_W, lx + PAD, (_est_w(title, 18) + 2 * PAD) if title else 0)
        H = ly + PAD + 6
        head = ['<svg xmlns="http://www.w3.org/2000/svg" width="%d" height="%d" viewBox="0 0 %d %d" '
                'font-family="Segoe UI, Helvetica, Arial, sans-serif">' % (W, H, W, H),
                '<rect width="100%" height="100%" fill="#ffffff"/>']
        if title:
            head.append('<text x="%d" y="30" font-size="18" font-weight="bold" fill="#0f172a">%s</text>' % (PAD, _esc(title)))
        for c in marker_colors:
            head.append('<defs><marker id="arr_%s" viewBox="0 0 10 10" refX="9" refY="5" '
                        'markerWidth="7" markerHeight="7" orient="auto-start-reverse">'
                        '<path d="M0,0 L10,5 L0,10 z" fill="#%s"/></marker></defs>' % (c, c))
        return "\n".join(head + E + ["</svg>", ""])

    out = []
    if facts:
        vs = "top_virtual_sequencer -> %s   (virtual seqs: tbd)" % ", ".join(
            f["name"] + "_seqr" for f in facts)
        out.append(("system", render(
            "SYSTEM  tb_top_%s.sv" % pid, "top_env", facts,
            (lambda f: f["mode"] == "active"),
            "DUT %s (chip)" % pid, False, top_ral, vs,
            fd=str(cfg.get("ral_frontdoor", "") or "").lower())))
    for sv in subviews:
        if not sv["fs"]:
            continue
        out.append(("subsys_" + sv["name"], render(
            "SUBSYSTEM %s  tb_top_%s.sv" % (sv["name"], sv["name"]), "%s_subsys_base_test" % sv["name"],
            sv["fs"], (lambda f, sv=sv: f["name"] in sv["drive"]),
            "SUBSYSTEM DUT %s" % sv["name"], sv["planned"], bool(top_ral), None, fd=sv.get("fd"))))
    for f in [x for x in facts if x["block"]]:
        out.append(("blk_" + f["name"], render(
            "BLOCK %s  tb_top_%s.sv" % (f["name"], f["name"]), "%s_block_base_test" % f["name"],
            [f], (lambda f: True), "DUT %s (module)" % f["name"], False,
            bool(f["adapter"] and f["ral"]),
            None)))
    return out


# ------------------------------------------------------------------ files
def files_view(cfg, facts, subviews=()):
    L = ["", "| Module | Generated once (module-private) | Assembly wiring |", "|---|---|---|"]
    for f in facts:
        n = f["name"]
        priv = ["`uvc/%s/`%s" % (n, " (+ reg2%s adapter)" % f["adapter"] if f["adapter"] else ""),
                "`test/%s_test.sv`" % n, "`seq/%s_seq.sv`" % n, "`json/case/%s.json`" % n,
                "`intf/%s_if_conn(_gpls).sv`" % n]
        if f["block"]:
            priv += ["`test/%s_block_base_test.sv`" % n, "`seq/%s_block_base_seq.sv`" % n,
                     "`tb_top/tb_top/tb_top_%s.sv`" % n, "`tb_top/filelist/uvm_blk_%s.f`" % n,
                     "case macro `+%s_BLOCK_TEST`" % n.upper()]
        asm = ["`%s_env_h` in top_env (%s)" % (n, "UVM_ACTIVE" if f["mode"] == "active" else "passive: monitor only"),
               "`%s_seqr_h` in the virtual sequencer" % n]
        if f["if"]:
            asm.append("`%s_vif` in base_seq/base_test" % n)
        if f["cfg"]:
            asm.append("`%s_cfg_h` in base_seq/base_test" % n)
        if f["block"]:
            asm.append("block RAL wiring: %s" % ("yes" if f["ral"] else "no"))
        L.append("| %s | %s | %s |" % (n, "<br>".join(priv), "<br>".join(asm)))
    if cfg.get("has_top_if_cfg"):
        L.append("| (top) | `intf/top_if_conn(_gpls).sv` | `top_if`/`top_if_pc`, `top_vif` in base_seq/base_test |")
    for sv in subviews:
        n = sv["name"]
        drive = ", ".join(sorted(sv["drive"])) or "(none)"
        L.append("| (subsystem %s%s) | `test/%s_subsys_base_test.sv`, `seq/%s_subsys_base_seq.sv`, "
                 "`tb_top/tb_top/tb_top_%s.sv`, `tb_top/filelist/uvm_subsys_%s.f`, `tb_top/filelist/tb_top_%s.f`, "
                 "`json/case/%s.json` (macro `+%s_SUBSYS_TEST`) | members' envs created directly, "
                 "no top_env; drive map: %s; chip RAL via member adapters: %s |"
                 % (n, ", planned hand-built" if sv["planned"] else "", n, n, n, n, n, n,
                    n.upper(), drive, "yes" if any(f["adapter"] for f in sv["fs"]) else "no"))
    return "\n".join(L)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("-c", "--config", default=os.path.join(os.path.dirname(HERE), "uvm_env_config_template.json"))
    ap.add_argument("--title", default="")
    ap.add_argument("--subsystem", action="append", default=[], metavar="NAME=m1,m2",
                    help="subsystem sketch, drawn as planning-only (a config 'subsystems' entry is "
                         "what --guvc generates; the views show both)")
    ap.add_argument("--svg", metavar="FILE", help="also write the level box diagram as SVG")
    ap.add_argument("--mermaid", action="store_true", help="also print a Mermaid diagram")
    ap.add_argument("--brief", action="store_true",
                    help="print only the compact one-line-per-level preview (option previews), then exit")
    ap.add_argument("--files", action="store_true", help="also print the generated files per module")
    ap.add_argument("--env", action="store_true", help="also print the per-level UVM env structure as text")
    ap.add_argument("--env-svg", metavar="PREFIX",
                    help="also write env-structure SVGs: <prefix>_system.svg, <prefix>_subsys_<ss>.svg, <prefix>_blk_<mod>.svg")
    ap.add_argument("--env-mermaid", action="store_true",
                    help="also print env-structure Mermaid (one flowchart per level; built-in, config-derived)")
    ap.add_argument("--renderer", choices=("auto", "dot", "builtin"), default="auto",
                    help="env-structure SVGs: envdiag with Graphviz dot (auto falls back to the built-in SVG "
                         "when dot is missing) or the built-in SVG only")
    args = ap.parse_args()
    try:
        with open(args.config, encoding="utf-8") as fh:
            cfg = json.load(fh)
    except (OSError, ValueError) as e:
        print("ERROR: cannot read %s: %s" % (args.config, e), file=sys.stderr)
        sys.exit(2)
    errs = []
    check(cfg, errs)
    top_ral = bool(cfg.get("enable_ral", True))
    facts = [module_facts(m, top_ral) for m in cfg.get("modules", [])]
    subs = parse_subsystems(args.subsystem, {f["name"] for f in facts}, errs)
    subviews = env_subviews(cfg, facts, subs, errs)
    if args.brief:
        print(brief_view(cfg, facts, subviews, args.title, errs))
        sys.exit(1 if errs else 0)
    print(text_view(cfg, facts, subviews, args.title, errs))
    if args.svg:
        d = os.path.dirname(os.path.abspath(args.svg))
        os.makedirs(d, exist_ok=True)
        with open(args.svg, "w", encoding="utf-8", newline="\n") as fh:
            fh.write(svg_view(cfg, facts, subviews, args.title, errs))
        print("svg: " + args.svg)
    if args.mermaid:
        print()
        print(mermaid_view(cfg, facts, subviews, args.title))
    if args.files:
        print(files_view(cfg, facts, subviews))
    # env structure: extracted from the generated code by envdiag (gen_uvm_env --guvc into a
    # scratch tree); CLI --subsystem sketches are not generated, so they keep the built-in view
    env_model = env_cfg = None
    if args.env or (args.env_svg and args.renderer != "builtin"):
        try:
            import envdiag
            env_model, env_cfg = envdiag.build_model(dict(cfg))
        except Exception as e:      # noqa: BLE001 - any failure falls back to the built-in view
            print("note: envdiag could not derive the env structure (%s) - built-in view used" % e, file=sys.stderr)
    sketches = [sv for sv in subviews if sv["planned"]]
    if args.env:
        print()
        if env_model is not None:
            print(envdiag.text_view(env_model, args.title))
            for sv in sketches:
                print("\n".join(env_subsys_text(sv)))
        else:
            print(env_text_view(cfg, facts, subviews, args.title, errs))
    if args.env_svg:
        d = os.path.dirname(os.path.abspath(args.env_svg)) or "."
        os.makedirs(d, exist_ok=True)
        builtin = [sv["name"] for sv in sketches] if env_model is not None else None
        if env_model is not None:
            try:
                written, used_dot = envdiag.write_views(env_model, {}, env_cfg, d, os.path.basename(args.env_svg),
                                                        args.renderer, args.title, os.getcwd())
            except RuntimeError as e:
                print("ERROR: %s" % e, file=sys.stderr)
                sys.exit(1)
            if not used_dot:
                print("note: Graphviz dot not found (ENVDIAG_DOT / PATH) - built-in SVGs written, .dot sources kept")
            for fp in written:
                if fp.endswith(".svg"):
                    print("svg: " + fp)
        for suffix, svg in env_svg_views(cfg, facts, subviews, args.title, errs):
            if builtin is not None and suffix not in ["subsys_" + n for n in builtin]:
                continue
            fp = "%s_%s.svg" % (args.env_svg, suffix)
            with open(fp, "w", encoding="utf-8", newline="\n") as fh:
                fh.write(svg)
            print("svg: " + fp)
    if args.env_mermaid:
        print()
        print(env_mermaid_view(cfg, facts, subviews, args.title))
    sys.exit(1 if errs else 0)


if __name__ == "__main__":
    main()
