#!/usr/bin/env python3
"""Show what a UVM environment config generates, as a level diagram of
uvm_env_config_template.json (or a proposal draft) - for choosing a level
partition, reviewing the config before `gen_uvm_env.py --guvc`, and review
meetings.

Usage (from script/):
  python3 config_view.py                                   # the project config, text diagram
  python3 config_view.py -c <draft.json> --title "Proposal B: 2 blocks + system" \\
      --subsystem ss_a=m1,m2                               # planned subsystem (annotation only)
  python3 config_view.py -c <draft.json> --svg <out.svg>   # + level box diagram (browser, Markdown, slides)
  python3 config_view.py -c <draft.json> --mermaid         # + Mermaid diagram for a .md file
  python3 config_view.py -c <draft.json> --files           # + generated files per module

Config description fields (all optional, spec2json fills them in the drafts):
  top-level "desc"  - the system's verification purpose, one line
  module "desc"     - the module's main verification task, one line
  --subsystem ...|task - the subsystem's purpose (annotation only)

Every view is derived from the JSON only, with the generator's own rule check
(gen_uvm_env.config_errors), so it always matches what --guvc would build.
The generator has no subsystem level: --subsystem groups are drawn as
planning-only (hand-built); a module belongs to at most one of them. Output
text is ASCII; exit status 1 when the config breaks a rule.
"""
import argparse
import json
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from gen_uvm_env import config_errors  # noqa: E402  (generator rules: single home)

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


def groups_of(facts, subs):
    """System content as groups: (subsystem name or None, [facts], task); members contiguous."""
    by = {f["name"]: f for f in facts}
    placed, out = set(), []
    for name, ms, task in subs:
        fs = [by[m] for m in ms if m in by]
        placed.update(ms)
        out.append((name, fs, task))
    rest = [f for f in facts if f["name"] not in placed]
    if rest:
        out.append((None, rest, ""))
    return out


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


def text_view(cfg, facts, subs, title, errs):
    proj = cfg.get("project_name", "chip")
    top_ral = bool(cfg.get("enable_ral", True))
    L = [title] if title else []
    inner = TEXT_W - 4
    body = ["%s_env, chip RAL: %s, top_if: %s" % (cfg.get("env_name", "top"), "yes" if top_ral else "no",
                                                  "yes" if cfg.get("has_top_if_cfg") else "no")]
    body += _wrap("verifies: " + sys_desc(cfg), inner - 2)
    for name, fs, task in groups_of(facts, subs):
        chips = ["[%s]" % f["name"] for f in fs]
        if name is None:
            body += _wrap_chips(chips, inner)
        else:
            body += _box("SUBSYSTEM %s (planned, hand-built)" % name,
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
        sub_of = {m: n for n, ms, t in subs for m in ms}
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
def mermaid_view(cfg, facts, subs, title):
    proj = cfg.get("project_name", "chip")
    top_ral = bool(cfg.get("enable_ral", True))
    L = ["```mermaid", "flowchart TB"]
    if title:
        L.append("  %% " + title)
    L.append('  subgraph SYS["SYSTEM: tb_top_%s / %s_env / chip RAL: %s<br/>verifies: %s"]'
             % (proj, cfg.get("env_name", "top"), "yes" if top_ral else "no", _trunc(sys_desc(cfg), 60)))
    for name, fs, task in groups_of(facts, subs):
        ind = "    "
        if name is not None:
            L.append('    subgraph SS_%s["SUBSYSTEM %s (planned, hand-built): %s"]' % (name, name, _trunc(task, 48)))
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


def svg_view(cfg, facts, subs, title, errs):
    proj = cfg.get("project_name", "chip")
    top_ral = bool(cfg.get("enable_ral", True))
    E = []          # svg elements

    def rect(x, y, w, h, fill, stroke=COL["line"], dash=False, rx=8, sw=1.5):
        E.append('<rect x="%d" y="%d" width="%d" height="%d" rx="%d" fill="%s" stroke="%s" stroke-width="%s"%s/>'
                 % (x, y, w, h, rx, fill, stroke, sw, ' stroke-dasharray="6 4"' if dash else ""))

    def text(x, y, s, size=13, weight="normal", color="#0f172a", anchor="start"):
        E.append('<text x="%d" y="%d" font-size="%d" font-weight="%s" fill="%s" text-anchor="%s">%s</text>'
                 % (x, y, size, weight, color, anchor, _esc(s)))

    # chip metrics: every line hard-wrapped, so width/height always fit the content
    def chip_metrics(f):
        dl = _wrap(f["desc"], 22)
        w = max([CHIP_W] + [_est_w(l, 10) + 24 for l in dl])
        h = 56 + (14 if f["adapter"] else 0) + 13 * len(dl) + 8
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
        text(x + w // 2, y + 22, f["name"], 14, "bold", anchor="middle")
        t = f["mode"] + ("  |  RAL" if f["ral"] else "")
        text(x + w // 2, y + 38, t, 11, color=COL["ral"] if f["ral"] else COL["muted"], anchor="middle")
        dy = 52
        if f["adapter"]:
            text(x + w // 2, y + dy, "adapter " + f["adapter"], 11, color=COL["muted"], anchor="middle")
            dy += 14
        for i, l in enumerate(dl):
            text(x + w // 2, y + dy + 2 + i * 13, l, 10, color="#475569", anchor="middle")

    inner_w = MAX_W - 2 * PAD

    # lay out the groups inside the system box (flow layout, groups wrap as units);
    # every box is sized from its hard-wrapped text, so nothing can overflow onto a neighbour
    items = []      # (kind, name, fs, task_chunks, w, h, rows, row_hs)
    for name, fs, task in groups_of(facts, subs):
        if name is None:
            for f in fs:
                items.append(("chip", None, [f], [], cw[f["name"]], ch[f["name"]], None, None))
        else:
            tcl = _wrap(task or LEVEL_DESC["subsystem"], 40)
            avail = inner_w - 4 * PAD
            one_row = sum(cw[f["name"]] for f in fs) + GAP * (len(fs) - 1) + 2 * PAD
            boxw = min(max(one_row, max([0] + [_est_w(l, 10) + 24 for l in tcl])), avail)
            rows = _flow_rows(fs, boxw, cw)
            row_hs = [max(ch[f["name"]] for f, _ in row) for row in rows]
            task_h = 15 + 13 * len(tcl) + 4
            h = PAD + task_h + sum(row_hs) + GAP * (len(rows) - 1) + PAD
            items.append(("ss", name, fs, tcl, boxw, h, rows, row_hs))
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
    text(sys_x + sys_w - 16, sys_y + 26, "chip RAL: %s    top_if: %s" % ("yes" if top_ral else "no",
                                                                         "yes" if cfg.get("has_top_if_cfg") else "no"),
         12, color=COL["muted"], anchor="end")
    for i, l in enumerate(cap_lines):
        text(sys_x + 16, sys_y + 44 + i * 16, l, 12, color=COL["muted"])
    if not items:
        text(sys_x + 16, sys_y + 60 + sys_cap_h, "(no modules)", 13, color=COL["muted"])
    for (kind, name, fs, tcl, w, h, rows, row_hs), x, y in placed:
        if kind == "chip":
            chip(x, y, w, h, fs[0], cdl[fs[0]["name"]])
            continue
        rect(x, y, w, h, COL["ss"], stroke="#c2410c", dash=True, rx=10)
        text(x + 12, y + 18, "SUBSYSTEM %s  (planned, hand-built)" % name, 12, "bold", "#c2410c")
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
    for fill, label, stroke, dash in ((COL["active"], "active module (drives)", COL["line"], False),
                                      (COL["passive"], "passive module (monitor only)", COL["line"], False),
                                      (COL["ss"], "subsystem - planned, hand-built", "#c2410c", True),
                                      (COL["blk"], "BLOCK tag / box: also verified at block level", "#047857", False)):
        rect(lx, y - 12, 18, 14, fill, stroke=stroke, dash=dash, rx=3, sw=1.2)
        text(lx + 24, y, label, 12, color=COL["muted"])
        lx += 24 + int(6.4 * len(label)) + 28
    y += 24
    text(sys_x, y, "system: %s | subsystem: %s | block: %s" % (LEVEL_DESC["system"],
                                                               LEVEL_DESC["subsystem"], LEVEL_DESC["block"]),
         12, color=COL["muted"])
    y += 26
    text(sys_x, y, "register table: " + reg, 13)
    y += 22
    text(sys_x, y, "check: " + chk, 13, "bold", COL["ok"] if not errs else COL["err"])
    for e in errs:
        y += 18
        text(sys_x + 16, y, "- " + e, 12, color=COL["err"])
    W = max(sys_w + 2 * PAD, lx + PAD, 640)
    H = y + PAD + 8
    head = ['<svg xmlns="http://www.w3.org/2000/svg" width="%d" height="%d" viewBox="0 0 %d %d" '
            'font-family="Segoe UI, Helvetica, Arial, sans-serif">' % (W, H, W, H),
            '<rect width="100%" height="100%" fill="#ffffff"/>']
    if title:
        head.append('<text x="%d" y="34" font-size="20" font-weight="bold" fill="#0f172a">%s</text>' % (PAD, _esc(title)))
    return "\n".join(head + E + ["</svg>", ""])


# ------------------------------------------------------------------ files
def files_view(cfg, facts):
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
    return "\n".join(L)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("-c", "--config", default=os.path.join(HERE, "uvm_env_config_template.json"))
    ap.add_argument("--title", default="")
    ap.add_argument("--subsystem", action="append", default=[], metavar="NAME=m1,m2",
                    help="planned subsystem (annotation only - the generator has no subsystem level)")
    ap.add_argument("--svg", metavar="FILE", help="also write the level box diagram as SVG")
    ap.add_argument("--mermaid", action="store_true", help="also print a Mermaid diagram")
    ap.add_argument("--files", action="store_true", help="also print the generated files per module")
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
    print(text_view(cfg, facts, subs, args.title, errs))
    if args.svg:
        d = os.path.dirname(os.path.abspath(args.svg))
        os.makedirs(d, exist_ok=True)
        with open(args.svg, "w", encoding="utf-8", newline="\n") as fh:
            fh.write(svg_view(cfg, facts, subs, args.title, errs))
        print("svg: " + args.svg)
    if args.mermaid:
        print()
        print(mermaid_view(cfg, facts, subs, args.title))
    if args.files:
        print(files_view(cfg, facts))
    sys.exit(1 if errs else 0)


if __name__ == "__main__":
    main()
