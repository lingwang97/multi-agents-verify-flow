#!/usr/bin/env python3
"""Show what a UVM environment config generates - a structure view of
uvm_env_config_template.json (or a proposal draft) for choosing a level
partition and reviewing the config before `gen_uvm_env.py --guvc`.

Usage (from script/):
  python3 config_view.py                                   # the project config
  python3 config_view.py -c <draft.json> --title "Proposal B" \\
      --subsystem ss_a=m1,m2                               # planned subsystem (annotation only)
  python3 config_view.py -c <draft.json> --mermaid         # + Mermaid diagram for a .md file
  python3 config_view.py -c <draft.json> --files           # + generated files per module

The view is derived from the JSON only, with the generator's own rule check
(gen_uvm_env.config_errors), so it always matches what --guvc would build.
The generator has no subsystem level: --subsystem groups are shown as
planning-only (hand-built). Exit status 1 when the config breaks a rule.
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


def parse_subsystems(specs, mods, errs):
    out = []
    for s in specs:
        name, _, members = s.partition("=")
        ms = [m.strip().lower() for m in members.split(",") if m.strip()]
        if not name or not ms:
            errs.append("--subsystem %r: expected NAME=mod1,mod2" % s)
            continue
        for m in ms:
            if m not in mods:
                errs.append("subsystem %s: module '%s' is not in the config" % (name, m))
        out.append((name, ms))
    return out


def module_facts(m, top_ral):
    name = str(m.get("name", "?")).lower()
    ral = bool(m.get("enable_ral", True))
    return {
        "name": name,
        "mode": "active" if m.get("is_active") else "passive",
        "if": "if" if m.get("has_interface", True) else "-",
        "cfg": "cfg" if m.get("has_config", True) else "-",
        "adapter": m.get("adapter_type", "") or "",
        "ral": ral and top_ral,
        "block": bool(m.get("has_tb_top")),
    }


def check(cfg, errs):
    mods = cfg.get("modules", [])
    seen = set()
    for i, m in enumerate(mods):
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


def ascii_view(cfg, facts, subs, title, errs):
    top_ral = bool(cfg.get("enable_ral", True))
    proj = cfg.get("project_name", "chip")
    w = max([len(f["name"]) for f in facts] + [4])
    L = []
    if title:
        L.append(title)
    L.append("system   %s_env  tb_top_%s.sv + uvm.f   chip RAL: %s   top_if: %s"
             % (cfg.get("env_name", "top"), proj, "yes" if top_ral else "no",
                "yes" if cfg.get("has_top_if_cfg") else "no"))
    for i, f in enumerate(facts):
        tree = "`-" if i == len(facts) - 1 else "|-"
        blk = "block: tb_top_%s.sv + uvm_blk_%s.f" % (f["name"], f["name"]) if f["block"] else "block: -"
        L.append("%s %-*s  %-7s %-2s %-3s  adapter %-6s RAL %-3s  %s"
                 % (tree, w, f["name"], f["mode"], f["if"], f["cfg"], f["adapter"] or "-",
                    "yes" if f["ral"] else "no", blk))
    if not facts:
        L.append("`- (no modules)")
    for name, ms in subs:
        L.append("subsystem %s = %s   (planning only: no generator support, hand-built)" % (name, " + ".join(ms)))
    need = (["system"] if top_ral and facts else []) + ["block %s" % f["name"] for f in facts if f["block"] and f["ral"]]
    L.append("register table: %s" % ("needed by " + ", ".join(need) + "  (WSIM_REG_TABLE)" if need else "not needed"))
    L.append("check: " + ("OK" if not errs else "%d ERROR(S)" % len(errs)))
    L.extend("  - " + e for e in errs)
    return "\n".join(L)


def mermaid_view(cfg, facts, subs, title):
    top_ral = bool(cfg.get("enable_ral", True))
    proj = cfg.get("project_name", "chip")
    L = ["```mermaid", "flowchart TB"]
    if title:
        L.append("  %% " + title)
    L.append('  SYS["system: %s_env<br/>tb_top_%s, uvm.f<br/>chip RAL: %s"]'
             % (cfg.get("env_name", "top"), proj, "yes" if top_ral else "no"))
    for f in facts:
        bits = [f["mode"]] + (["adapter " + f["adapter"]] if f["adapter"] else []) + (["RAL"] if f["ral"] else [])
        L.append('  M_%s["%s<br/>%s"]' % (f["name"], f["name"], ", ".join(bits)))
        L.append("  SYS --> M_%s" % f["name"])
        if f["block"]:
            L.append('  B_%s(["block: tb_top_%s"])' % (f["name"], f["name"]))
            L.append("  M_%s -.-> B_%s" % (f["name"], f["name"]))
    for name, ms in subs:
        L.append('  subgraph SS_%s["subsystem %s (planning only, hand-built)"]' % (name, name))
        L.extend("    M_%s" % m for m in ms)
        L.append("  end")
    L.append("```")
    return "\n".join(L)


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
        if f["if"] == "if":
            asm.append("`%s_vif` in base_seq/base_test" % n)
        if f["cfg"] == "cfg":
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
    print(ascii_view(cfg, facts, subs, args.title, errs))
    if args.mermaid:
        print()
        print(mermaid_view(cfg, facts, subs, args.title))
    if args.files:
        print(files_view(cfg, facts))
    sys.exit(1 if errs else 0)


if __name__ == "__main__":
    main()
