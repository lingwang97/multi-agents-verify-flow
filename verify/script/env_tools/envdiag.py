#!/usr/bin/env python3
"""envdiag.py - UVM env structure diagrams derived from the generated code.

The structure is never hand-modelled: envdiag runs `gen_uvm_env.py --guvc` for a
config into a scratch tree (or reads an existing verify/ tree), extracts what the
SystemVerilog really builds (type_id::create with the UVM_ACTIVE condition,
TLM ports and fifos, .connect() also across components, m_sequencer aliases,
config_db keys, drv_is_active, RAL set_sequencer, interface instances, the DUT
instance and the interfaces wired to it) into a model JSON, and renders it per
level and per UVC. What it sees but cannot draw (mailbox, event, callback, a
connection to a component it does not know) is listed in the view.

Usage (from anywhere):
  python3 envdiag.py -c <config.json> -o <dir> [--prefix env_structure]   # draft or project config
  python3 envdiag.py --tree <verify-dir> -o <dir>                         # an existing (hand-extended) tree
  python3 envdiag.py ... --overlay overlay.json   # planned items, check anchors, DUT ports (optional)
  python3 envdiag.py ... --text                   # print the structure as text (no files needed)
  python3 envdiag.py ... --renderer auto|dot|builtin
  python3 envdiag.py --selftest                   # extraction still matches the generator templates
  python3 envdiag.py -c <config> --freeze docs/structure/baseline --note "<user confirmation>" [--overlay ..] [--rebaseline]
  python3 envdiag.py --compare docs/structure/baseline [-o docs/structure/current] [--log "<checkpoint>"]
                    [--scope <mod|ss>] [--strict]
      # exit 0 OK, 2 DRIFT (unaccepted removed/changed baseline facts, or config changed),
      # 3 (--strict only) open items: unplanned additions, planned items not found, manual checks

Outputs in <dir> (<p> = --prefix, <lvl> = system | subsys_<ss> | blk_<mod>):
  <p>_model.json                 the extracted model (every view is rendered from it)
  <p>_<lvl>.svg (+ .dot)         the level with every component of its UVCs, the TLM lines, interfaces and DUT;
                                 a block level also holds sequences, configs and the register path
  <p>_<lvl>_ctrl.svg (+ .dot)    system / subsystem: sequences, sequencers, drivers, config objects, RAL
  <p>_uvc_<mod>.svg (+ .dot)     one UVC with every port and config_db key; modules with the same shape share one view
  <p>_regpath_<lvl>.svg (+ .dot) register access path - only where the code wires a RAL frontdoor
  <p>_dut_<lvl>.svg (+ .dot)     DUT boundary by interface - only with overlay ports for that level
  <p>_items.md                   planned items and check anchors: full text, component, status

Renderer: Graphviz dot is the default (`ENVDIAG_DOT` overrides the binary, else
`dot` on PATH). `auto` falls back to the built-in config_view SVGs when dot is
missing (overview per level only); the .dot sources and the model are always written.

--detail none (default) draws the structure with a count of the planned items; --detail plan adds the
open planned components / connections at their place, the ids of text items and (block and UVC views)
the check anchors.
Interfaces are one line env - interface - DUT, dashed until the design is instantiated and wired; the
signals, the DUT and the stimulus lines are shown but no facts: --compare does not track them.
The views of --compare -o mark the differences against the baseline: green "+" = planned or accepted,
red "!" = UNPLANNED; removed parts are not drawn, the "vs baseline" line counts and names them.
Sequences a test creates are stimulus and no part of the comparison: they need no planned item.

Baseline (--freeze <dir>, in a project docs/structure/baseline): config.json (the full config), facts.txt (one
line per structural fact, the unit --compare works on), the model, sys_structure.svg (level diagram), the
per-level env views, <p>_items.md (planned items and check anchors, with an overlay) and BASELINE.md (config
sha256, generator hash, user confirmation). These files stay as frozen; the views and the items table that
--compare writes with -o carry the present status, plan.json items included.
How --compare classifies: a baseline fact that is gone or changed without an entry in accepted.json, or a
changed config, is DRIFT. An added fact is planned (a structured planned item matches it), accepted
(accepted.json) or UNPLANNED. A structured planned item without a match is NOT FOUND, a free-text item a manual
check until accepted.json closes it. A schema error stops the check. A changed generator hash is noted only.

Overlay JSON (all keys optional; spec2json_agent writes one per proposal):
  {"planned":   {"<mod>|_test|_test:<lvl>": ["hand-built item"]}, # dashed orange boxes; _test = every level
   "checks":    {"<mod>": [["<vplan id>", "<component>", "what"]]}, # notes on UVC components: instance name
                                                               # or its short form ("monitor" = <mod>_monitor_h)
   "dut":       {"<lvl>": "DUT name"},
   "regpath":   {"<lvl>": {"pin_in": "...", "pin_out": "...", "notes": ["..."]}},
   "ports":     {"<lvl>": "<ports.tsv: name<TAB>width<TAB>I|O>"},  # path relative to the overlay; --freeze copies it into <baseline>/ports/
   "port_groups": {"<lvl>": {"<if group>": "<regex on port name>"}}}
A planned item is free text (manual check in --compare) or structured, the
plan.json schema below (mod/level come from the overlay key when omitted).

docs/structure/plan.json (planned items added after the freeze; dev_agent / spec2json_agent):
  {"planned": [
    {"id": "A1", "mod": "<mod>", "class": "<class>", "inst": "<inst>", "under": "<inst>", "desc": "..."},
    {"id": "A2", "mod": "<mod>", "connect": ["<src>", "<dst>"], "desc": "..."},
    {"id": "A3", "level": "<lvl>", "class": "<class>", "inst": "<inst>", "desc": "..."},
    {"id": "A4", "level": "<lvl>", "connect": ["<src>", "<dst>"], "desc": "..."}]}
  component item: "class" plus "mod" (a UVC component) or "level" (a component the test / top env
  of that level creates); optional "inst" = its instance name, "under" = an instance anywhere above
  it (needs "mod"). connection item: "connect" (the two ports as written in .connect()) plus "mod",
  or "level" for one written in the test, top_env or a component of the level (top_scoreboard); a new
  port or fifo it ends in belongs to it.
  One item is a component or a connection, never both; an item with "desc" only is a manual check.
  "under" takes an instance name or its short form. "desc" is one short phrase. Ids are unique over
  the overlay and plan.json; overlay items without one are numbered P1, P2, ... (plan.json: N1, ...).
  "feature" (feature-point id) is free. A wrong key or shape is an error (exit 1). Found when the
  component / connect exists; additions under a found component belong to its item.
docs/structure/accepted.json (user decisions, written by the leader):
  {"accepted": [{"fact": "<fact line, trailing * = prefix>", "change": "removed|added",
                 "reason": "<user decision, date>"},
                {"item": "<id of a text item>", "reason": "<user confirmation, date>"}]}   # closes a manual check
"""
import argparse
import glob
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import textwrap
import time

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
VERIFY_DIR = os.path.dirname(os.path.dirname(SCRIPT_DIR))      # verify/script/env_tools -> verify
REPO_DIR = os.path.dirname(VERIFY_DIR)
sys.path.insert(0, SCRIPT_DIR)

# ----------------------------------------------------------------- extraction
RE_CLASS = re.compile(r'^\s*class\s+(\w+)\s+extends\s+([\w:]+(?:\s*#\s*\([^)]*\))?)\s*;')
RE_APORT = re.compile(r'^\s*(uvm_(?:(?:analysis|(?:(?:non)?blocking_)?(?:put|get|peek|get_peek|transport))_(?:port|export|imp\w*)'
                      r'|tlm_(?:analysis_)?fifo))\s*#\s*\(((?:[^()]|\([^()]*\))*)\)\s*(\w+(?:\s*,\s*\w+)*)\s*(?:\[[^\]]*\]\s*)?;')
RE_CREATE = re.compile(r'^\s*(\w+)\s*=\s*([\w:]+)(?:\s*#\s*\([^)]*\))?::type_id::create\(')
RE_CONNECT = re.compile(r'(?:^|[\s;)])([A-Za-z_][\w\.\[\]]*)\.connect\s*\(\s*([\w\.\[\]]+)\s*\)')
RE_DECL = re.compile(r'^\s*(?:(?:local|protected)\s+)?(\w+)\s+(\w+)\s*;')
RE_WRITE = re.compile(r'(\w+)\.write\s*\(')
RE_OTHER = re.compile(r'^\s*(?:(?:local|protected|static)\s+)*(mailbox|uvm_event|uvm_callbacks|uvm_tlm_\w*socket\w*)\b\s*(?:#\s*\((?:[^()]|\([^()]*\))*\))?\s*(\w+)')
RE_SUBSEQR = re.compile(r'^\s*vseqr_h\.\w+\s*=\s*(\w+)_env_h\.\w+\s*;', re.M)
RE_ALIAS = re.compile(r'^\s*(\w+)\s*=\s*(\w+)\.(\w+)\s*;')
RE_CFGGET = re.compile(r'uvm_config_db\s*#\s*\((.*?)\)\s*::\s*get\s*\([^"]*"[^"]*"\s*,\s*"(\w+)"')
RE_CFGSET = re.compile(r'uvm_config_db\s*#\s*\((.*?)\)\s*::\s*set\s*\([^"]*"[^"]*"\s*,\s*"(\w+)"')
RE_ACTIVE = re.compile(r'if\s*\(\s*(?:\w+\.)?is_active\s*==\s*UVM_ACTIVE\s*\)')
RE_DRVACT = re.compile(r'^\s*(\w+)_env_h\.drv_is_active\s*=\s*(UVM_\w+)')
RE_SETSEQR = re.compile(r'(\w+)\.default_map\.set_sequencer\(\s*([\w\.]+)\s*,\s*(\w+)\s*\)')
RE_IFINST = re.compile(r'^\s*(\w+_if)\s+(\w+)\s*\(\s*\)\s*;')
RE_SEQ = re.compile(r'_v?seq(uence)?$')      # not <mod>_seqr / _sequencer
DESC_MAX = 80   # longer item texts get a note
RE_INCLUDE = re.compile(r'`include\s+"([\w\.]+)"')


def _read(path):
    try:
        with open(path, encoding='utf-8', errors='replace') as f:
            return f.read()
    except OSError:
        return ''


def _uncomment(src):
    """Source without comments; the line count stays."""
    src = re.sub(r'/\*.*?\*/', lambda m: '\n' * m.group(0).count('\n'), src, flags=re.S)
    return re.sub(r'//[^\n]*', '', src)


def _statements(src):
    """(line number, code) of the uncommented source; a create / connect / config_db call written
    over several lines comes as one."""
    held, start = '', 0
    for ln, code in enumerate(_uncomment(src).splitlines(), 1):
        if held:
            held += ' ' + code.strip()
        elif code.count('(') > code.count(')') and re.search(r'\.connect\b|type_id::create|uvm_config_db', code):
            held, start = code.rstrip(), ln
        else:
            yield ln, code
            continue
        if held.count('(') <= held.count(')') or ln - start > 8:
            yield start, held
            held = ''
    if held:
        yield start, held


def parse_sv(path):
    """Classes of one file: extends, TLM ports and fifos, creates (with the UVM_ACTIVE condition),
    connects, aliases, config_db gets/sets, member declarations. By pattern: a connection in a shape
    it does not know, and links that are no TLM (mailbox, event, callback), go to "other" and are
    listed in the views."""
    classes, cur = {}, None
    block, nxt = False, False   # inside "if(is_active == UVM_ACTIVE) begin...end" / next statement only
    for ln, code in _statements(_read(path)):
        m = RE_CLASS.match(code)
        if m:
            cur = classes.setdefault(m.group(1), dict(extends=m.group(2).strip(), file=os.path.basename(path),
                                                      ports={}, creates=[], connects=[], aliases=[],
                                                      gets=[], sets=[], decls={}, words=set(), writes=set(), other=[]))
            block = nxt = False
            continue
        if cur is None:
            continue
        if RE_ACTIVE.search(code):
            if code.rstrip().endswith('begin'):
                block = True
            else:
                nxt = True
            continue
        if block and re.match(r'^\s*end\b', code):
            block = False
            continue
        cond = block or nxt
        if nxt and code.strip():
            nxt = False
        m = RE_APORT.match(code)
        if m:
            for name in re.split(r'\s*,\s*', m.group(3)):
                cur['ports'][name] = dict(kind=m.group(1), item=m.group(2).split(',')[0].strip())
        m = RE_CREATE.match(code)
        if m:
            cur['creates'].append(dict(inst=m.group(1), type=m.group(2).split('::')[-1], cond=cond, line=ln))
        found = [tuple(re.sub(r'^this\.', '', x) for x in m.groups()) for m in RE_CONNECT.finditer(code)]
        for src, dst in found:
            cur['connects'].append(dict(src=src, dst=dst, cond=cond, line=ln))
        if len(re.findall(r'\.connect\s*\(', code)) > len(found):
            cur['other'].append(' '.join(code.split())[:DESC_MAX])
        m = RE_ALIAS.match(code)
        if m and 'type_id' not in code:
            cur['aliases'].append(dict(lhs=m.group(1), obj=m.group(2), field=m.group(3), cond=cond, line=ln))
        m = RE_DECL.match(code)
        if m:
            cur['decls'].setdefault(m.group(2), m.group(1))
        else:
            cur['words'].update(re.findall(r'\w+', code))
        m = RE_OTHER.match(code)
        if m:
            cur['other'].append('%s %s' % m.groups())
        cur['writes'].update(RE_WRITE.findall(code))
        for g in RE_CFGGET.finditer(code):
            cur['gets'].append(dict(type=g.group(1).strip(), key=g.group(2)))
        for s in RE_CFGSET.finditer(code):
            cur['sets'].append(dict(type=s.group(1).strip(), key=s.group(2)))
    return classes


RE_COMP_BASE = re.compile(r'^(uvm|base)_(component|env|agent|driver|monitor|scoreboard|subscriber|sequencer|'
                          r'virtual_sequencer|push_\w+|reg_predictor|test)$')


def is_component(cls, classes):
    """cls extends a UVM component (or one of the framework's base classes)."""
    seen = set()
    while cls in classes and cls not in seen:
        seen.add(cls)
        cls = classes[cls]['extends'].split('#')[0].strip()
    return bool(RE_COMP_BASE.match(cls))


def build_node(classes, cls, inst, depth=0, known=()):
    """Instance tree below one component. known: component classes defined elsewhere (handles)."""
    c = classes.get(cls, {})
    made = {x['inst'] for x in c.get('creates', [])}
    ports = {}
    for p, v in c.get('ports', {}).items():
        ports[p] = dict(v)
        if v['kind'] == 'uvm_analysis_port' and p not in c['writes'] and \
                not any(p in (x['src'], x['dst']) for x in c['connects']):
            ports[p]['idle'] = True         # declared, never written or passed on
    node = dict(inst=inst, type=cls, extends=c.get('extends', ''), ports=ports,
                gets=sorted({g['key'] for g in c.get('gets', [])}), children=[],
                connects=c.get('connects', []), aliases=c.get('aliases', []), cond=False,
                handles={n: t for n, t in sorted(c.get('decls', {}).items()) if n not in made and n in c['words']
                         and (t in known or t in classes and is_component(t, classes))},
                other=c.get('other', []))
    if depth < 4:
        for cr in c.get('creates', []):
            base = classes.get(cr['type'], {}).get('extends', '').split('#')[0].strip()
            if cr['type'] in classes and base not in ('uvm_sequence_item', 'uvm_object') or cr['type'] == 'uvm_reg_predictor':
                ch = build_node(classes, cr['type'], cr['inst'], depth + 1, known)
                ch['cond'] = cr['cond']
                node['children'].append(ch)
    return node


def uvc_classes(tree, mod):
    classes = {}
    for f in sorted(glob.glob(os.path.join(tree, 'uvc', mod, '*', '*.sv'))):
        classes.update(parse_sv(f))
    return classes


def extract_uvc(tree, mod):
    classes = uvc_classes(tree, mod)
    adapters = sorted(n for n, c in classes.items() if c['extends'].startswith('uvm_reg_adapter'))
    return dict(name=mod, env=build_node(classes, mod + '_env', mod + '_env_h'), adapters=adapters,
                files=sorted({c['file'] for c in classes.values()}))


def _with_includes(tree, path, seen=None):
    """Source of a tb top plus the tb_top/component files it `includes (vif_declare.sv ...)."""
    seen = seen if seen is not None else set()
    if path in seen:
        return ''
    seen.add(path)
    src = _read(path)
    out = [src]
    for inc in RE_INCLUDE.findall(src):
        p = os.path.join(tree, 'tb_top', 'component', inc)
        if os.path.isfile(p):
            out.append(_with_includes(tree, p, seen))
    return '\n'.join(out)


def _close(src, at):
    """Index after the parenthesis that closes the one at src[at], or -1."""
    depth = 0
    for i in range(at, len(src)):
        depth += {'(': 1, ')': -1}.get(src[i], 0)
        if not depth:
            return i + 1
    return -1


SV_WORDS = set('module program interface task function return else assign initial always always_ff always_comb if for foreach '
               'while repeat begin end class covergroup property sequence assert assume cover bind typedef import wait '
               'force release case fork default clocking modport generate final do new'.split())


def find_dut(src):
    """The design instance of a tb top: {module, inst, more, conn}, or None. Of several module instances
    the one with the most connections; interfaces and instances without connections do not count."""
    src, hits = _uncomment(src), []
    for m in re.finditer(r'^[ \t]*([A-Za-z_]\w*)\s*(?:(#)\s*\(|\s(\w+)\s*\()', src, re.M):
        mod, inst, at = m.group(1), m.group(3), m.end() - 1
        if mod in SV_WORDS or mod.endswith('_if'):
            continue
        if m.group(2):                      # parameters first
            at = _close(src, at)
            n = re.compile(r'\s*(\w+)\s*\(').match(src, at) if at > 0 else None
            if not n:
                continue
            inst, at = n.group(1), n.end() - 1
        end = _close(src, at)
        if end > 0 and src[at + 1:end - 1].strip() and re.compile(r'\s*;').match(src, end):
            hits.append((src.count(',', at, end), mod, inst, src[at + 1:end - 1]))
    if not hits:
        return None
    best = max(hits, key=lambda h: h[0])
    return dict(module=best[1], inst=best[2], more=sorted({h[2] for h in hits} - {best[2]}), conn=best[3])


def extract_level(tree, kind, name, test_files, tb_file, modules, known=()):
    """One verification level: who is built, who drives, RAL wiring, interfaces."""
    src = '\n'.join(_read(f) for f in test_files)
    creates = []
    classes = {}                             # the level's own components: env/ and the test files
    for f in sorted(glob.glob(os.path.join(tree, 'env', '*.sv'))):
        classes.update(parse_sv(f))
    comps, connects, other, cfgs = [], [], [], set()
    for f in test_files:
        for cn, c in sorted(parse_sv(f).items()):
            classes.setdefault(cn, c)
            creates += c['creates']
            at = 'top_env' if cn == 'top_env' else 'test'
            connects += [dict(x, at=at) for x in c['connects']]
            other += c['other']
            cfgs |= {x['key'] for x in c['sets'] if x['key'].endswith('_cfg')}
            comps += [(at, x) for x in c['creates']]
    members = [c['type'][:-4] for c in creates if c['type'].endswith('_env') and c['type'][:-4] in modules]
    drive = {}
    for ln in src.splitlines():
        m = RE_DRVACT.match(ln.split('//', 1)[0])
        if m:
            drive[m.group(1)] = m.group(2)
    ral = [dict(ral=m.group(1), seqr=m.group(2), adapter=m.group(3),
                host=m.group(2).split('_env_h')[0]) for m in RE_SETSEQR.finditer(src)]
    ral_model = next((c['type'] for c in creates if c['type'] == 'ral_gen_main'), None)
    adapters = [dict(inst=c['inst'], type=c['type']) for c in creates if c['type'].endswith('_adapter')]
    vseqr = next((c['type'] for c in creates if c['type'].endswith('virtual_sequencer')), None)
    own, seen = [], set()                   # what the test / top env creates besides envs, vseqr, RAL, cfgs, sequences
    for at, c in comps:
        t = c['type']
        if t in ('top_env', 'ral_gen_main', vseqr) or (c['inst'], t) in seen or RE_SEQ.search(t) or \
                t.endswith(('_cfg', '_adapter', '_item')) or t.endswith('_env') and t[:-4] in modules or \
                t in classes and not is_component(t, classes):
            continue
        seen.add((c['inst'], t))
        own.append(dict(at=at, node=dict(build_node(classes, t, c['inst'], 0, set(known) | {'top_env'}), cond=c['cond'])))
    tbsrc = _with_includes(tree, tb_file) if tb_file else ''
    ifs = [dict(type=m.group(1), inst=m.group(2), mod=m.group(1)[:-3])
           for m in map(RE_IFINST.match, tbsrc.splitlines()) if m]
    vif_sets = sorted({m.group(2) for m in RE_CFGSET.finditer(tbsrc)})
    if_conn = sorted({i[:-3] for i in RE_INCLUDE.findall(tbsrc) if re.match(r'\w+_if_conn\w*\.sv$', i)})
    dut = find_dut(tbsrc)
    linked = []                             # interfaces the design is wired to
    for i in ifs:
        conn = _uncomment(_read(os.path.join(tree, 'intf', i['mod'] + '_if_conn.sv'))) if i['mod'] + '_if_conn' in if_conn else ''
        if dut and re.search(r'\b%s\.' % i['inst'], dut['conn'] + ' '.join(re.findall(r'\bassign\b[^;]*;', conn))):
            linked.append(i['mod'])
    if dut:
        dut = {k: v for k, v in dut.items() if k != 'conn'}
    return dict(kind=kind, name=name, test=[os.path.basename(f) for f in test_files],
                tb_top=os.path.basename(tb_file) if tb_file else None,
                members=members, drive={m: drive.get(m, 'UVM_PASSIVE') for m in members},
                ral_model=ral_model, ral=ral, adapters=adapters, vseqr=vseqr,
                interfaces=ifs, vif_sets=vif_sets, if_conn=if_conn, dut=dut, linked=linked,
                comps=own, connects=connects, other=other, cfgs=sorted(cfgs),
                sub_seqrs=[m for m in RE_SUBSEQR.findall(_uncomment(src)) if m in members],
                creates=sorted({(c['inst'], c['type']) for c in creates}))


def extract(tree, cfg):
    from gen_uvm_env import subsystem_facts
    mods = [str(m['name']).lower() for m in cfg.get('modules', [])]
    pid = cfg.get('project_name', 'chip')
    T = lambda *p: os.path.join(tree, *p)
    known = set()
    for m in mods:
        cl = uvc_classes(tree, m)
        known |= {c for c in cl if is_component(c, cl)}
    levels = []
    if mods:
        lv = extract_level(tree, 'system', pid, [T('test', 'base_test.sv'), T('env', 'top_env.sv')],
                           T('tb_top', 'tb_top', 'tb_top_%s.sv' % pid), mods, known)
        lv['id'] = 'system'
        levels.append(lv)
    for s in subsystem_facts(cfg):
        ss = s['name']
        lv = extract_level(tree, 'subsys', ss, [T('test', '%s_subsys_base_test.sv' % ss)],
                           T('tb_top', 'tb_top', 'tb_top_%s.sv' % ss), mods, known)
        lv['id'] = 'subsys_' + ss
        lv['desc'] = s.get('desc', '')
        levels.append(lv)
    for m in cfg.get('modules', []):
        n = str(m['name']).lower()
        if m.get('has_tb_top'):
            lv = extract_level(tree, 'block', n, [T('test', '%s_block_base_test.sv' % n)],
                               T('tb_top', 'tb_top', 'tb_top_%s.sv' % n), mods, known)
            lv['id'] = 'blk_' + n
            levels.append(lv)
    return dict(project=pid, source=None, levels=levels, uvcs={m: extract_uvc(tree, m) for m in mods})


# ------------------------------------------------------------ generation
def full_config(cfg):
    """A draft may carry only modules/subsystems: fill the generator's top-level keys from
    the project config, then from the generator defaults."""
    from gen_uvm_env import generate_default_config
    out = {k: v for k, v in generate_default_config().items() if k not in ('modules', 'subsystems')}
    try:
        with open(os.path.join(VERIFY_DIR, 'script', 'uvm_env_config_template.json'), encoding='utf-8') as f:
            proj = json.load(f)
        out.update({k: v for k, v in proj.items() if k not in ('modules', 'subsystems')})
    except (OSError, ValueError):
        pass
    out.update(cfg)
    out.setdefault('modules', [])
    return out


def generate_tree(cfg, work):
    """--guvc for cfg into work/verify; returns (tree, log path)."""
    os.makedirs(work, exist_ok=True)
    cp = os.path.join(work, 'config.json')
    with open(cp, 'w', encoding='utf-8') as f:
        json.dump(cfg, f, indent=1)
    tree = os.path.join(work, 'verify')
    log = os.path.join(work, 'gen.log')
    with open(log, 'w', encoding='utf-8') as lf:
        r = subprocess.run([sys.executable, os.path.join(SCRIPT_DIR, 'gen_uvm_env.py'), '-c', cp, '--guvc',
                            '-o', tree], stdout=lf, stderr=subprocess.STDOUT, cwd=work)
    if r.returncode != 0:
        raise RuntimeError('gen_uvm_env.py --guvc failed (exit %d) - see %s' % (r.returncode, log))
    return tree, log


def work_dir():
    base = os.path.join(REPO_DIR, 'sim', 'envdiag_work')
    return os.path.join(base, '%s_%d' % (time.strftime('%Y_%m_%d_%H_%M_%S'), os.getpid()))


# -------------------------------------------------------------------- render (dot)
C = dict(gen='#dbeafe', gen_b='#1e40af', plan='#fff7ed', plan_b='#c2410c', dut='#e2e8f0', dut_b='#334155',
         ral='#ede9fe', ral_b='#6d28d9', ifc='#ecfdf5', ifc_b='#047857', chk='#fef9c3', chk_b='#a16207',
         grey='#64748b', miss='#fee2e2', miss_b='#b91c1c',
         ok='#dcfce7', ok_b='#15803d', new='#fee2e2', new_b='#dc2626')
FONT = 'Arial'   # metric-compatible fonts on every host (Liberation Sans on Linux)
NOTE_SHAPE = 'derived from the generated SV by pattern; hand code in other shapes is not shown'


def esc(s):
    return str(s).replace('&', '&amp;').replace('<', '&lt;').replace('>', '&gt;').replace('"', '&quot;')


def small(text, size=9):
    """'<br/>' + small-font line, or '' for empty text (Graphviz 2.38 rejects an empty <font>)."""
    return '<br/><font point-size="%d">%s</font>' % (size, esc(text)) if text else ''


def plan_label(p):
    """Display text of a planned item: a string, or a structured item (plan.json schema)."""
    if isinstance(p, str):
        return p
    t = p.get('desc') or ' '.join(x for x in (p.get('class'), p.get('inst')) if x) or \
        ' -> '.join(p.get('connect') or []) or '?'
    return ('%s: %s' % (p['id'], t)) if p.get('id') else t


WRAP = 40       # label wrap width (characters)


def wrapped(text, size=9):
    """Escaped text wrapped at WRAP characters, as small-font HTML-label lines ('' when empty)."""
    lines = textwrap.wrap(str(text or ''), WRAP)
    return '<font point-size="%d">%s</font>' % (size, '<br/>'.join(esc(x) for x in lines)) if lines else ''


def with_ids(items, prefix, used=()):
    """Items with an id (<prefix><n> where none is given) and their kind: component | connection |
    text. An id used twice raises ValueError - accepted.json and the views refer to items by id."""
    items, used, dup = [dict(it) for it in items], set(used), []
    for it in items:
        if it.get('id'):
            it['id'] = str(it['id'])
            (dup.append(it['id']) if it['id'] in used else used.add(it['id']))
    if dup:
        raise ValueError('planned item id used twice: %s - rename one (items without an id are numbered P1, P2, ...)'
                         % ', '.join(sorted(set(dup))))
    n = 0
    for it in items:
        if not it.get('id'):
            n += 1
            while prefix + str(n) in used:
                n += 1
            it['id'] = prefix + str(n)
            used.add(it['id'])
        it['kind'] = 'connection' if it.get('connect') else 'component' if it.get('class') else 'text'
    return items


def set_status(items, cur, acc=(), missing='planned'):
    """Status of every item against the facts of a tree: in the code | <missing> | manual check |
    confirmed (a text item the user confirmed: accepted.json "item")."""
    done = {str(a['item']): a.get('reason', '') for a in acc if a.get('item')}
    for it in items:
        if it['kind'] == 'text':
            it['status'] = 'confirmed' if it['id'] in done else 'manual check'
            it['reason'] = done.get(it['id'], '')
        else:
            it['status'] = 'in the code' if _match_planned(it, cur)[0] else missing
    return items


def is_open(it):
    return it.get('status') not in ('in the code', 'confirmed')


def inst_is(inst, name):
    """An instance name, or its short form: "monitor" names <mod>_monitor_h and m_monitor."""
    base = re.sub(r'_h$', '', inst)
    return name in (inst, base) or base.endswith('_' + name)


def uvc_nodes(u):
    """[(path, node)] of every instance of one UVC env."""
    out = []

    def go(n, path):
        out.append((path, n))
        for k in n['children']:
            go(k, path + '.' + k['inst'])
    go(u['env'], u['env']['inst'])
    return out


def resolve_where(u, where):
    """Instance paths a mount point names: exact instance / path first, else the short name."""
    paths = [p for p, _n in uvc_nodes(u)]
    return [p for p in paths if where in (p, p.split('.')[-1]) or p.endswith('.' + where)] or \
        [p for p in paths if inst_is(p.split('.')[-1], where)]


def check_overlay(model, ov, items):
    """(errors, notes) of an overlay / plan.json against the structure: an error is an item or
    check that names a module, level or component that does not exist (it would not be drawn)."""
    errs, notes = [], []
    levels = {L['id'] for L in model['levels']}
    for it in items:
        mod, lvl = it.get('mod'), it.get('level')
        u = model['uvcs'].get(mod)
        if mod and not u:
            errs.append('planned item %s: no module "%s" in the config' % (it['id'], mod))
        elif not mod and lvl and lvl != '*' and lvl not in levels:
            errs.append('planned item %s: no level "%s" (levels: %s)' % (it['id'], lvl, ', '.join(sorted(levels))))
        if it.get('class') and RE_SEQ.search(it['class']):
            errs.append('planned item %s: "%s" is a sequence - stimulus belongs in the feature list, the structure '
                        'check does not track it' % (it['id'], it['class']))
        if u and it.get('under'):
            hit = resolve_where(u, it['under'])
            own = [x for x in items if x is not it and x.get('mod') == mod and it['under'] == x.get('inst')]
            if len(hit) != 1 and not own:
                errs.append('planned item %s: "under": "%s" %s' % (it['id'], it['under'], _hits(u, hit)))
    long = [it['id'] for it in items if len(it.get('desc') or '') > DESC_MAX]
    if long:
        notes.append('desc over %d characters in %s: keep one short phrase, the reasons belong in '
                     'docs/features/sys_function_splits.md' % (DESC_MAX, ' '.join(long)))
    texts = [it['id'] for it in items if it['kind'] == 'text']
    if texts:
        notes.append('text items %s: --compare cannot find them in the code, the user confirms each - give "class" or '
                     '"connect" to an item that is a component or a connection' % ' '.join(texts))
    for mod, rows in sorted(ov.get('checks', {}).items()):
        u = model['uvcs'].get(mod)
        if not u:
            errs.append('checks: no module "%s" in the config' % mod)
            continue
        for row in rows:
            if not (isinstance(row, list) and len(row) == 3 and all(isinstance(x, str) for x in row)):
                errs.append('checks of %s: expected ["<id>", "<component>", "<what>"], got %s' % (mod, json.dumps(row)))
                continue
            hit = resolve_where(u, row[1])
            if len(hit) != 1:
                errs.append('check %s of %s: component "%s" %s' % (row[0], mod, row[1], _hits(u, hit)))
    return errs, notes


def _hits(u, hit):
    return 'is ambiguous: ' + ', '.join(hit) if hit else \
        'does not exist (instances: %s)' % ', '.join(p.split('.')[-1] for p, _n in uvc_nodes(u))


def nid(s):
    return re.sub(r'\W', '_', s)


def hdr(title, sub, rankdir='TB', note='', newrank=True):
    return ['digraph G {',
            '  graph [rankdir=%s, fontname="%s", fontsize=12, %scompound=true, nodesep=0.35, '
            'ranksep=0.55, labelloc=t, labeljust=l, pad=0.3, label=<<b><font point-size="18">%s</font></b><br/>'
            '<font point-size="11" color="%s">%s</font>%s>];' % (rankdir, FONT, 'newrank=true, ' if newrank else '', esc(title), C['grey'], esc(sub),
                                                                 '<br/><font point-size="11">%s</font>' % esc(note) if note else ''),
            '  node [fontname="%s", fontsize=11, shape=box, style="rounded,filled", fillcolor=white, color="%s"];'
            % (FONT, C['grey']),
            '  edge [fontname="%s", fontsize=9, color="%s", arrowsize=0.7];' % (FONT, C['grey'])]


def legend(rows):
    cells = ''.join('<tr><td bgcolor="%s" width="18"> </td><td align="left">%s</td></tr>' % (c, esc(t))
                    for c, t in rows)
    return ['  legend [shape=plaintext, style="", label=<<table border="0" cellborder="1" cellspacing="0" '
            'cellpadding="3"><tr><td colspan="2"><b>legend</b></td></tr>%s</table>>];' % cells]


STD_LEGEND = [(C['gen'], 'generated by --guvc (extracted from the SV)'),
              (C['plan'], 'planned / hand-built (overlay)'),
              (C['ral'], 'register model path'), (C['ifc'], 'interface instance in the tb top'),
              (C['chk'], 'check / coverage anchor (overlay)'), (C['dut'], 'DUT (hand-wired instance)'),
              (C['miss'], 'not wired in the generated code')]


def level_title(L):
    return {'system': 'SYSTEM %s', 'subsys': 'SUBSYSTEM %s', 'block': 'BLOCK %s'}[L['kind']] % L['name']


def _short(c, mod):
    n = 'vseqr' if c['inst'] == 'vseqr_h' else c['type'].replace(mod + '_', '')
    return n + ('*' if c.get('cond') else '')


def _kids(u, mod):
    env = u['env']
    agent = next((c for c in env['children'] if c['type'].endswith('_agent')), None)
    ak = [_short(c, mod) for c in (agent or {}).get('children', [])]
    ek = [_short(c, mod) for c in env['children'] if not c['type'].endswith('_agent')]
    return ak, ek


def ral_state(model, L):
    """'wired' | 'missing' (a member UVC has an adapter class but the level does not wire it -
    a generator gap) | 'n/a' (no member has an adapter: frontdoor not configured) | None (no RAL)."""
    if not L['ral_model']:
        return None
    if L['ral']:
        return 'wired'
    has_ad = any(model['uvcs'].get(m, {}).get('adapters') for m in L['members'])
    return 'missing' if has_ad else 'n/a'


def plan_count(items, detail):
    """"planned: 5" / "planned: 2 of 5 open" / "planned: 5, all done"; the open ids with detail plan."""
    n, op = len(items), [it['id'] for it in items if is_open(it)]
    if not n:
        return ''
    t = 'planned: %d' % n if len(op) == n else 'planned: %d of %d open' % (len(op), n) if op else 'planned: %d, all done' % n
    return t + (' (%s)' % ' '.join(op) if op and detail == 'plan' else '')


def plan_body(it):
    """Label lines of a planned component."""
    return '<br/>%s%s' % (esc(' : '.join(x for x in (it.get('inst'), it.get('class')) if x)),
                          ('<br/>' + wrapped(it['desc'])) if it.get('desc') else '')


CUR_LEGEND = [(C['gen'], 'unchanged: as in the baseline'),
              (C['ok'], '+ added: planned or accepted'), (C['new'], '! added: UNPLANNED - the user decides')]
MARK = {'ok': '+ ', 'new': '! '}
DELTA_KINDS = ('comp', 'create', 'port', 'connect', 'cfg_get')


def tree_delta(delta, owner):
    """Differences of one UVC ("uvc <mod>") or level ("<level>") against the baseline: (added, was). added: {('comp', path) |
    ('port', path, port) | ('cfg_get', path, key) | ('connect', path, src, dst): (kind, tag)};
    was: {path: baseline class} of the removed or retyped components."""
    add, was = {}, {}
    for f, (kind, tag) in sorted((delta or {}).items()):
        m = re.match(r'^%s: (%s) (.*)$' % (re.escape(owner), '|'.join(DELTA_KINDS)), f)
        if not m:
            continue
        k, w = m.group(1), m.group(2).split(' ')
        if k in ('comp', 'create'):
            key = ('comp', w[0])
            if kind == 'gone':
                was[w[0]] = w[2]
        elif k == 'port':
            key = (k,) + tuple(w[0].rsplit('.', 1))
        elif k == 'cfg_get':
            key = (k, w[0], w[1])
        else:
            key = (k, w[0].rstrip(':'), w[1], w[3])
        if kind != 'gone':
            add[key] = (kind, tag)
    return add, was


def delta_line(delta, prefix, paths=()):
    """("vs baseline" text, fill colour) of the facts starting with prefix; removed parts are only
    named here, never drawn. paths: the instances that exist now (a retyped one is not removed)."""
    n, gone, comps = dict(ok=0, new=0, gone=0), 0, []
    for f, (kind, _t) in sorted((delta or {}).items()):
        if not f.startswith(prefix):
            continue
        n[kind] += 1
        if kind == 'gone':
            m = re.match(r'^(?:uvc )?\S+: (?:comp|create) (\S+) : ', f)
            if m and m.group(1) not in paths and not any(m.group(1).startswith(c + '.') for c in comps):
                comps.append(m.group(1))
    if not any(n.values()):
        return 'vs baseline: no structural change', C['gen']
    t = ', '.join(x % n[k] for k, x in (('ok', '+%d planned/accepted'), ('new', '+%d UNPLANNED'), ('gone', '-%d removed')) if n[k])
    if comps:
        t += ' (%s)' % ', '.join(c.split('.')[-1] for c in comps)
    return 'vs baseline: ' + t, C['new'] if n['new'] or n['gone'] else C['ok']


def uvc_signature(u, mod):
    def sig(n):
        return (n['type'].replace(mod, '<m>'), n['inst'].replace(mod, '<m>'), bool(n.get('cond')),
                tuple(p.replace(mod, '<m>') for p in sorted(n['ports'])),
                tuple((c['src'].replace(mod, '<m>'), c['dst'].replace(mod, '<m>'), c['cond']) for c in n['connects']),
                tuple(sig(k) for k in n['children']))
    return (sig(u['env']), tuple(a.replace(mod, '<m>') for a in u['adapters']))


RAL_TEXT = {'missing': 'frontdoor NOT wired: member adapters exist, but no adapter / set_sequencer here '
                       '(system level: config ral_frontdoor is empty) - backdoor / hdl_path only',
            'n/a': 'no member has an adapter (config adapter_type empty): backdoor / hdl_path only'}
CTRL = '#c2410c'     # stimulus lines
WIRE = '#475569'     # interface / DUT lines


class Pic(object):
    """One picture. mode: 'uvc' (one UVC, every port and config_db key), 'all' (a block level in one
    picture), 'data' (components, TLM, interfaces, DUT) or 'ctrl' (sequences, sequencers, configs, RAL)."""

    def __init__(self, mode, items=(), detail='none'):
        self.mode, self.detail, self.items = mode, detail, list(items)
        self.out, self.edges, self.missed = [], [], []
        self.nodes, self.rows, self.known, self.pinst = set(), set(), {}, {}


def pid(path, port):
    return nid(path) + '__' + nid(port)


def shown(P, node, act):
    """Is an instance drawn in this picture? act: its UVC drives at this level."""
    if P.mode != 'uvc' and node.get('cond') and not act:
        return False
    if node['children']:
        return any(shown(P, k, act) for k in node['children']) or P.mode != 'ctrl'
    if P.mode == 'data':
        return node['inst'] != 'vseqr_h'     # the stimulus path is the other picture
    if P.mode == 'ctrl':
        return node['type'].endswith(('sequencer', '_driver')) or any(k.endswith('_cfg') for k in node['gets'])
    return True


def _port_text(P, name, v):
    k = v['kind']
    if 'fifo' in k:
        return '[fifo] ' + name
    if P.mode != 'uvc':
        return name
    return '%s %s' % ('imp' if '_imp' in k else 'ap' if k == 'uvm_analysis_port' else k.replace('uvm_', ''), name)


def draw_node(P, node, path, act, add, was, host, indent, extra=''):
    """One instance (a box, or a cluster with its children); host: {container path: planned components}."""
    out, ch = P.out, add.get(('comp', path))
    P.known[path] = node
    fill, line = (C[ch[0]], C[ch[0] + '_b']) if ch else (C['gen'], C['gen_b'])
    tag = '' if not ch else '<font point-size="8" color="%s">%s</font>' % (
        line, esc(MARK[ch[0]] + ch[1] + (' (was %s)' % was[path] if path in was else '')))
    if node['children']:
        out.append('%ssubgraph cluster_%s { label=<<b>%s</b>  <font point-size="9">%s</font>%s%s>; '
                   'style="rounded,filled"; fillcolor="%s"; color="%s";'
                   % (indent, nid(path), esc(node['inst']),
                      esc(node['type'] + (' : ' + node['extends'] if P.mode == 'uvc' else '')), ' ' + tag if tag else '', extra,
                      '#eff6ff' if node['type'].endswith('_env') else '#ffffff', line))
        ports = sorted(node['ports']) if P.mode != 'ctrl' else []
        for p in ports:
            c = add.get(('port', path, p))
            out.append('%s  %s [label=<<font point-size="8">%s</font>>, shape=cds, fillcolor="%s", color="%s"];'
                       % (indent, pid(path, p), esc((MARK[c[0]] if c else '') + p), C[c[0]] if c else C['gen'],
                          C[c[0] + '_b'] if c else C['gen_b']))
        if not ports:
            out.append('%s  %s [label="", shape=point, width=0.01, style=invis];' % (indent, nid(path)))
        for k in node['children']:
            if shown(P, k, act):
                draw_node(P, k, path + '.' + k['inst'], act, add, was, host, indent + '  ')
        for it in host.get(path, []):
            draw_planned(P, it, indent + '  ')
        out.append('%s}' % indent)
        return

    def part(key, text):
        """A port / config_db entry; marked when it is new in a component that is not."""
        c = None if ch else add.get(key)
        return '<font color="%s">%s</font>' % (C[c[0] + '_b'], esc(MARK[c[0]] + text)) if c else esc(text)
    rows = '<tr><td>%s</td></tr>' % tag if tag else ''
    if P.mode != 'ctrl':
        for p, v in sorted(node['ports'].items()):
            if P.mode != 'uvc' and v.get('idle') and ('port', path, p) not in add:
                continue                     # an analysis port nothing writes says nothing in a level picture
            rows += '<tr><td align="left" port="%s"><font point-size="8">%s</font></td></tr>' % (
                nid(p), part(('port', path, p), _port_text(P, p, v)))
            P.rows.add((nid(path), nid(p)))
    gets = [k for k in node['gets'] if P.mode == 'uvc' or ('cfg_get', path, k) in add
            and P.mode != 'ctrl' or P.mode == 'ctrl' and k.endswith('_cfg')]
    if gets:
        rows += '<tr><td><font point-size="8" color="%s">%s: %s</font></td></tr>' % (
            C['grey'], 'cfg' if P.mode == 'ctrl' else 'config_db', ', '.join(part(('cfg_get', path, k), k) for k in gets))
    out.append('%s%s [shape=plaintext, style="", label=<<table border="%d" cellborder="0" cellspacing="0" '
               'cellpadding="2" color="%s" bgcolor="%s" style="%s"><tr><td><b>%s%s</b></td></tr>'
               '<tr><td><font point-size="8">%s</font></td></tr>%s</table>>];'
               % (indent, nid(path), 2 if ch and ch[0] == 'new' else 1, line, fill,
                  'dashed' if node.get('cond') else 'rounded',
                  esc(node['inst']), '*' if node.get('cond') else '', esc(node['type']), rows))
    P.nodes.add(nid(path))


def draw_planned(P, it, indent):
    P.out.append('%splan_%s [label=<<b>%s</b>%s>, fillcolor="%s", color="%s", style="rounded,filled,dashed"];'
                 % (indent, nid(it['id']), esc(it['id']), plan_body(it), C['plan'], C['plan_b']))


def draw_planned_text(P, items, name, indent):
    txt = [it['id'] for it in items if it['kind'] == 'text']
    if txt:
        P.out.append('%s%s [label=<<b>%s</b><br/><font point-size="8">text items: see the items table</font>>, '
                     'fillcolor="%s", color="%s", style="rounded,filled,dashed"];'
                     % (indent, name, esc(' '.join(txt)), C['plan'], C['plan_b']))


def resolve(P, path, expr):
    """(instance path, port) an expression written inside the component at path ('' = test / top env)
    names; port None: a child this picture leaves out (active only); (None, None): not understood.
    A first name that is a handle stands for the one instance of its class."""
    parts = re.sub(r'\[[^\]]*\]', '', expr).split('.')
    base = path + '.' if path else ''
    if parts[0] in (P.known.get(path) or {}).get('handles', {}):
        t = P.known[path]['handles'][parts[0]]
        hit = [p for p, n in P.known.items() if n['type'] == t]
        if t == 'top_env':
            base, parts = '', parts[1:]
        elif len(hit) == 1:
            base, parts = hit[0] + '.', parts[1:]
    elif not path and parts[0] == 'top_env_h':
        parts = parts[1:]
    for n in range(len(parts), -1, -1):
        p = (base + '.'.join(parts[:n])).rstrip('.')
        if p in P.known:
            rest, node = parts[n:], P.known[p]
            if rest and any(k['inst'] == rest[0] for k in node['children']):
                return p, None
            if len(rest) == 1 or rest and rest[0] in node['ports']:     # one name: may be an inherited port
                return p, rest[0]
            return None, None
    return None, None


def _end(P, path, port):
    """Node (and port row) a line ends at; None when the instance is not in the picture."""
    if P.known[path]['children']:
        ports = sorted(P.known[path]['ports']) if P.mode != 'ctrl' else []
        return pid(path, port if port in ports else ports[0]) if ports else nid(path)
    if nid(path) not in P.nodes:
        return None
    return nid(path) + (':' + nid(port) if P.mode != 'uvc' and (nid(path), nid(port)) in P.rows else '')


def draw_connect(P, path, c, add, at=None):
    """One .connect() written in the component at path (at: its name in the facts, when it has no path)."""
    (sp, sn), (dp, dn) = resolve(P, path, c['src']), resolve(P, path, c['dst'])
    if not sp or not dp:
        if P.mode != 'ctrl':
            P.missed.append('%s -> %s' % (c['src'], c['dst']))
        return
    if sn is None or dn is None:
        return
    a, b = _end(P, sp, sn), _end(P, dp, dn)
    if not a or not b:
        return
    ch = add.get(('connect', at or path, c['src'], c['dst']))
    col = C[ch[0] + '_b'] if ch else C['gen_b']
    if P.mode == 'uvc':
        P.edges.append('  %s -> %s [label="%s%s -> %s", style=%s, color="%s"%s];'
                       % (a, b, MARK[ch[0]] if ch else '', esc(sn), esc(dn), 'dashed' if c['cond'] else 'solid', col,
                          ', fontcolor="%s", penwidth=%s' % (col, '2' if ch[0] == 'new' else '1.4') if ch else ''))
    elif sn == 'seq_item_port':
        P.edges.append('  %s -> %s [color="%s"];' % (b, a, C[ch[0] + '_b'] if ch else CTRL))
    elif P.mode != 'ctrl':
        kind = P.known[sp]['ports'].get(sn, {}).get('kind', '')
        P.edges.append('  %s -> %s [color="%s", penwidth=%s%s];'
                       % (a, b, col, '2.2' if ch and ch[0] == 'new' else '1.5',
                          ', dir=back' if re.search(r'_(get|peek)_', kind) else ''))


def draw_links(P, node, path, add):
    """The lines written inside one instance and below it."""
    for c in node['connects']:
        draw_connect(P, path, c, add)
    for a in node['aliases']:
        if a['field'] == 'm_sequencer':
            x, y = path + '.' + a['lhs'], path + '.' + a['obj'] + '.m_sequencer'
            if P.mode == 'uvc':
                P.edges.append('  %s -> %s [label="%s = %s.m_sequencer (active)", style=dotted, color="%s", dir=none];'
                               % (nid(x), nid(y), esc(a['lhs']), esc(a['obj']), C['grey']))
            elif nid(x) in P.nodes and nid(y) in P.nodes:
                P.edges.append('  %s -> %s [style=dotted, color="%s"];' % (nid(x), nid(y), CTRL))
    if P.mode != 'ctrl':
        for h, t in sorted(node.get('handles', {}).items()):
            hit = [p for p, n in P.known.items() if n['type'] == t and p != path]
            to = _end(P, hit[0], '') if len(hit) == 1 else None
            if to and nid(path) in P.nodes:
                P.edges.append('  %s -> %s [label="handle %s", style=dashed, color="%s", fontcolor="%s"];'
                               % (nid(path), to, esc(h), C['grey'], C['grey']))
            elif t != 'top_env':
                P.missed.append('%s: handle %s %s' % (node['inst'], t, h))
    if P.mode != 'ctrl':
        P.missed += ['%s: %s' % (node['inst'], x) for x in node.get('other', [])]
    for k in node['children']:
        if path + '.' + k['inst'] in P.known:
            draw_links(P, k, path + '.' + k['inst'], add)


def draw_uvc(P, u, act, ov, delta, indent, extra=''):
    """Components of one UVC with its open planned items and check anchors (detail plan)."""
    mod = u['name']
    items = [it for it in P.items if it.get('mod') == mod and is_open(it)] if P.detail == 'plan' and P.mode != 'ctrl' else []
    add, was = tree_delta(delta, 'uvc ' + mod)
    host, side, root = {}, [], u['env']['inst']     # container path -> planned components; leaf mounts
    nodes = dict(uvc_nodes(u))
    pinst = {}
    for it in items:
        if it['kind'] == 'component':
            pinst[it.get('inst') or it['class']] = it
    P.pinst.update(pinst)

    def mount(it, depth=0):
        """Container path of a planned component; notes the line to a leaf / planned parent."""
        if not it.get('under'):
            return root
        hit = resolve_where(u, it['under'])
        if len(hit) == 1 and nodes[hit[0]]['children']:
            return hit[0]
        if len(hit) == 1:                    # under a leaf: drawn next to it, joined by a line
            side.append((nid(hit[0]), it))
            return hit[0].rsplit('.', 1)[0]
        up = pinst.get(it['under'])
        if up is None or up is it or depth > 5:
            return root
        side.append(('plan_' + nid(up['id']), it))
        n = len(side)
        at = mount(up, depth + 1)
        del side[n:]                         # the parent adds its own line
        return at
    for it in items:
        if it['kind'] == 'component':
            host.setdefault(mount(it), []).append(it)
    draw_node(P, u['env'], root, act, add, was, host, indent, extra)
    if any(it['kind'] == 'text' for it in items):
        P.out.append('%ssubgraph cluster_%s {' % (indent, nid(root)))
        draw_planned_text(P, items, 'plan_text' if P.mode == 'uvc' else 'plan_text_' + nid(mod), indent + '  ')
        P.out.append('%s}' % indent)
    draw_links(P, u['env'], root, add)
    for at, it in side:
        P.edges.append('  %s -> plan_%s [style=dashed, arrowhead=none, color="%s"];' % (at, nid(it['id']), C['plan_b']))
    for it in items:                         # planned connections between known / planned instances
        if it['kind'] == 'connection':
            draw_planned_connection(P, it, lambda inst: resolve_where(u, inst), pinst)
    notes = {}                               # one note per component; with several UVCs they would hide the picture
    for cid, where, what in ov.get('checks', {}).get(mod, []) if P.detail == 'plan' and P.mode in ('uvc', 'all') else []:
        hit = resolve_where(u, where)
        if len(hit) == 1 and _end(P, hit[0], ''):    # else: reported by check_overlay
            notes.setdefault(hit[0], []).append((cid, what))
    pre = 'chk_' if P.mode == 'uvc' else 'chk_%s_' % nid(mod)
    for i, (path, rows) in enumerate(sorted(notes.items())):
        P.edges.append('  %s%d [label=<%s>, fillcolor="%s", color="%s", shape=note];'
                       % (pre, i, '<br/>'.join('<b>%s</b>%s' % (esc(c), '<br/>' + wrapped(w, 8) if w else '')
                                               for c, w in rows), C['chk'], C['chk_b']))
        P.edges.append('  %s%d -> %s [style=dotted, arrowhead=none, color="%s"];' % (pre, i, nid(path), C['chk_b']))


def draw_planned_connection(P, it, find, pinst):
    ends = []
    for x in it['connect']:
        inst = x.split('.')[0]
        hit = find(inst)
        ends.append('plan_' + nid(pinst[inst]['id']) if inst in pinst else
                    nid(hit[0]) if len(hit) == 1 and nid(hit[0]) in P.nodes else None)
    if all(ends):
        P.edges.append('  %s -> %s [label="%s: %s", style=dashed, color="%s", fontcolor="%s"];'
                       % (ends[0], ends[1], esc(it['id']), esc(' -> '.join(x.split('.')[-1] for x in it['connect'])),
                          C['plan_b'], C['plan_b']))


def missed_note(P):
    """What the extraction saw but cannot draw is listed, never dropped without a word."""
    rows = sorted(set(P.missed))
    if not rows:
        return []
    return ['  missed [shape=note, fillcolor="%s", color="%s", label=<<b>not drawn - read the code</b><br/>%s>];'
            % (C['chk'], C['chk_b'], '<br/>'.join(wrapped(x, 8) for x in rows[:12])
               + ('<br/>+%d more' % (len(rows) - 12) if len(rows) > 12 else ''))]


def view_uvc(model, mod, same, ov, items=(), detail='none', delta=None):
    u = model['uvcs'][mod]
    sub = 'files: uvc/%s/ (%d) | * = created only when is_active == UVM_ACTIVE' % (mod, len(u['files']))
    if same:
        sub += ' | same shape: ' + ', '.join(same)
    note = ''
    if delta is not None:
        note = delta_line(delta, 'uvc %s: ' % mod, [p for p, _n in uvc_nodes(u)])[0]
    P = Pic('uvc', items, detail)
    draw_uvc(P, u, True, ov, delta, '  ')
    for i, a in enumerate(u['adapters']):
        P.out.append('  adp_%d [label=<%s<br/><font point-size="8">uvm_reg_adapter: reg2bus/bus2reg stub</font>>, '
                     'fillcolor="%s", color="%s"];' % (i, esc(a), C['ral'], C['ral_b']))
    lg = STD_LEGEND[:1] if delta is None else CUR_LEGEND
    return '\n'.join(hdr('UVC %s - internal structure (%s)' % (mod, 'real code' if delta is not None else 'template-exact'),
                         sub, 'LR', note) + P.out + P.edges + missed_note(P)
                     + legend(lg + (STD_LEGEND[1:3] + STD_LEGEND[4:5] if detail == 'plan' else STD_LEGEND[2:3])) + ['}'])


LEVEL_TITLE = {'all': 'complete environment', 'data': 'components and data flow',
               'ctrl': 'stimulus, configuration and register access'}


def _small_note(text, color):
    return '<br/>' + '<br/>'.join('<font point-size="9" color="%s">%s</font>' % (color, esc(x))
                                  for x in textwrap.wrap(text, 70)) if text else ''


def view_level(model, L, ov, items=(), detail='none', delta=None, part='all'):
    """One verification level with every component of its UVCs. Interfaces are a sketch: one line
    env - interface - DUT, dashed until the design is instantiated and wired."""
    P = Pic(part, items, detail)
    data, ctrl = part != 'ctrl', part != 'data'
    out, many = P.out, L['kind'] != 'block'
    members = [m for m in L['members'] if m in model['uvcs']]
    act = {m: L['drive'].get(m) == 'UVM_ACTIVE' for m in members}
    mine = [it for it in items if not it.get('mod') and it.get('level') in ('*', L['id'])]
    add, was = tree_delta(delta, L['id'])
    note = []
    if delta is not None:
        note.append('level ' + delta_line(delta, L['id'] + ': ', [i for i, _t in L['creates']])[0])
    if mine and data:
        note.append('level items ' + plan_count(mine, detail))
    out.append('  subgraph cluster_tb { label=<<b>tb_top</b>  %s>; style="rounded"; color="%s";'
               % (esc(L['tb_top'] or ''), C['dut_b']))
    out.append('  subgraph cluster_test { label=<<b>uvm_test_top</b>  %s>; style="rounded,filled"; fillcolor="#f8fafc"; '
               'color="%s";' % (esc(L['test'][0]), C['gen_b']))
    if ctrl:
        out.append('    seqs [label=<<b>test sequences</b>>, shape=ellipse, fillcolor="#ffedd5", color="%s"];' % CTRL)
        if many and L['cfgs']:
            out.append('    cfgs [label=<<b>config objects</b><br/><font point-size="9">%s</font>>, shape=note, '
                       'fillcolor="#f1f5f9", color="%s"];' % ('<br/>'.join(esc(k) for k in L['cfgs']), C['grey']))
        for k in [] if many else L['cfgs']:
            out.append('    cfg_%s [label=<<b>%s</b><br/><font point-size="8">config object</font>>, shape=note, '
                       'fillcolor="#f1f5f9", color="%s"];' % (nid(k), esc(k), C['grey']))
        for r in L['ral']:
            out.append('    ad_%s [label="%s", fillcolor="%s", color="%s"];'
                       % (nid(r['adapter']), esc(r['adapter']), C['ral'], C['ral_b']))

    def level_comps(at):
        for c in L['comps']:
            if c['at'] == at and (data or c['node']['inst'] != 'vseqr_h' and shown(P, c['node'], True)):
                draw_node(P, c['node'], c['node']['inst'], True, add, was, {}, '    ')
    if data and detail == 'plan':
        for it in mine:
            if is_open(it) and it['kind'] == 'component':
                P.pinst[it.get('inst') or it['class']] = it
                draw_planned(P, it, '    ')
        draw_planned_text(P, [it for it in mine if is_open(it)], 'plan_text', '    ')
    level_comps('test')
    outer = 'cluster_test'
    if L['kind'] == 'system':
        outer = 'cluster_top'
        out.append('    subgraph cluster_top { label=<<b>top_env_h</b>  <font point-size="9">top_env</font>>; '
                   'style="rounded,filled"; fillcolor="#eff6ff"; color="%s";' % C['gen_b'])
    if ctrl and L['ral_model']:
        st = ral_state(model, L)
        out.append('    ral [label=<<b>RAL</b> %s%s>, fillcolor="%s", color="%s"];'
                   % (esc(L['ral_model']), '<br/>' + wrapped(RAL_TEXT[st], 8) if st in RAL_TEXT else '',
                      C['miss'] if st == 'missing' else C['ral'], C['miss_b'] if st == 'missing' else C['ral_b']))
    if ctrl and L['vseqr']:
        out.append('    vseqr_h [label=<<b>vseqr_h</b><br/><font point-size="8">%s</font>>, fillcolor="%s", color="%s"];'
                   % (esc(L['vseqr']), C['gen'], C['gen_b']))
        P.nodes.add('vseqr_h')
    level_comps('top_env')
    links = []
    for m in members:
        u = model['uvcs'][m]
        extra = ''
        if data:
            extra = _small_note(plan_count([it for it in items if it.get('mod') == m], detail), C['plan_b'])
            if delta is not None:
                row = delta_line(delta, 'uvc %s: ' % m, [p for p, _n in uvc_nodes(u)])
                if row[1] != C['gen']:
                    extra += _small_note(row[0], C['new_b'] if row[1] == C['new'] else C['ok_b'])
        draw_uvc(P, u, act[m], ov, delta, '    ', extra)
    if L['kind'] == 'system':
        out.append('    }')
    out.append('  }')
    for c in L['comps']:                     # after the UVCs: these lines end in their instances
        if c['node']['inst'] in P.known:
            draw_links(P, c['node'], c['node']['inst'], add)
    for c in L['connects']:
        draw_connect(P, '', c, add, c['at'])
    if data:
        P.missed += L['other']
        for it in mine if detail == 'plan' else []:
            if is_open(it) and it['kind'] == 'connection':
                draw_planned_connection(P, it, lambda inst: [p for p in P.known if p.split('.')[-1] == inst], P.pinst)
    if ctrl:
        starts = ['vseqr_h'] if L['vseqr'] else [nid(m + '_env_h.vseqr_h') for m in members if act[m] or not many]
        links += ['  seqs -> %s [color="%s"];' % (x, CTRL) for x in starts if x in P.nodes]
        links += ['  vseqr_h -> %s [style=dotted, color="%s"];' % (nid(m + '_env_h.vseqr_h'), CTRL)
                  for m in L['sub_seqrs'] if nid(m + '_env_h.vseqr_h') in P.nodes]
        for r in L['ral']:
            links.append('  ral -> ad_%s [color="%s"];' % (nid(r['adapter']), C['ral_b']))
            if nid(r['seqr']) in P.nodes:
                links.append('  ad_%s -> %s [color="%s"];' % (nid(r['adapter']), nid(r['seqr']), C['ral_b']))
        for p, n in sorted(P.known.items()) if not many else []:
            links += ['  cfg_%s -> %s [style=dashed, color="%s", constraint=false];' % (nid(k), nid(p), '#94a3b8')
                      for k in n['gets'] if k in L['cfgs'] and nid(p) in P.nodes]
    ifs = [i for i in L['interfaces'] if i['mod'] in members]
    if data:
        links += draw_boundary(P, L, ov, ifs, act, outer)
    out.append('  }')
    key = []
    if data:
        key.append((C['gen_b'], '&#8594; TLM data'))
    key.append((CTRL, '&#8594; stimulus / sequence items'))
    if ctrl:
        key += [(C['grey'], 'cfg: config object used' if many else '- - config object'), (C['ral_b'], '&#8594; register access')][:1 + bool(L['ral_model'])]
    if data:
        key.append((WIRE, '&#8596; interface signals (dashed: not wired to the DUT)'))
        if detail == 'plan':
            key += [(C['plan_b'], '- - planned, not in the code'), (C['chk_b'], 'check anchor')][:2 if part == 'all' else 1]
        if delta is not None:
            key += [(C['ok_b'], '+ added: planned / accepted'), (C['new_b'], '! added: UNPLANNED')]
    key = '  key [shape=plaintext, style="", label=<<table border="0" cellborder="0" cellpadding="1">%s</table>>];' \
        % ''.join('<tr><td align="left"><font color="%s">%s</font></td></tr>' % k for k in key)
    head = hdr('%s - %s' % (level_title(L), LEVEL_TITLE[part]),
               '%s | %s | * = active only | from the code' % (L['tb_top'] or '-', ', '.join(L['test'])),
               'LR', ' | '.join(note), newrank=False)
    return '\n'.join(head + [key] + out + P.edges + links + (missed_note(P) if data else []) + ['}'])


def draw_boundary(P, L, ov, ifs, act, outer):
    """Interfaces and DUT; returns the lines. One interface is a box, several are one table."""
    out, links, dut = P.out, [], L['dut']
    more = '<br/><font point-size="8">+ %s</font>' % esc(', '.join(dut['more'][:4])) if dut and dut['more'] else ''
    if dut:
        out.append('    dut [label=<<b>DUT</b><br/>%s<br/><font point-size="8">%s</font>%s>, fillcolor="#cbd5e1", '
                   'color="%s", penwidth=2, height=1.5];' % (esc(dut['module']), esc(dut['inst']), more, C['dut_b']))
    else:
        out.append('    dut [label=<<b>DUT</b>%s<br/><font point-size="9">not instantiated yet</font>>, '
                   'style="rounded,dashed", color="%s", height=1.3];'
                   % (small(ov.get('dut', {}).get(L['id'], ''), 10), WIRE))
    if not ifs:
        return links

    def anchor(m):
        """A drawn node of the env the line starts from (cut at the env border by ltail)."""
        own = [p for p in P.known if p.startswith(m + '_env_h.') and nid(p) in P.nodes]
        own.sort(key=lambda p: (not p.endswith('m_driver'), 'coverage' not in p, p))
        return nid(own[0]) if own else nid(m + '_env_h')
    if len(ifs) == 1:
        i = ifs[0]
        out.append('    ifs [label=<<b>%s</b>>, fillcolor="%s", color="%s"];' % (esc(i['type']), C['dut'], WIRE))
        a, tail = anchor(i['mod']), 'cluster_' + nid(i['mod'] + '_env_h')
    else:
        rows = ''.join('<tr><td align="left">%s</td><td align="left"><font point-size="8" color="%s">%s%s</font></td></tr>'
                       % (esc(i['type']), WIRE, 'drive + monitor' if act[i['mod']] else 'monitor only',
                          '' if i['mod'] in L['linked'] else ' - not connected') for i in ifs)
        out.append('    ifs [shape=plaintext, style="", label=<<table border="1" cellborder="0" cellspacing="0" cellpadding="4" '
                   'style="rounded" bgcolor="%s" color="%s"><tr><td colspan="2"><b>interfaces</b></td></tr>%s</table>>];'
                   % (C['dut'], WIRE, rows))
        a, tail = anchor(ifs[len(ifs) // 2]['mod']), outer
    way = 'both' if any(act[i['mod']] for i in ifs) else 'back'
    links.append('  %s -> ifs [ltail=%s, color="%s", penwidth=2.2, dir=%s];' % (a, tail, WIRE, way))
    links.append('  ifs -> dut [color="%s", penwidth=2.2, %s];'
                 % (WIRE, 'dir=' + way if any(i['mod'] in L['linked'] for i in ifs) else 'style=dashed, arrowhead=none'))
    return links


def view_regpath(model, L, ov):
    rp = ov.get('regpath', {}).get(L['id'], {})
    out = hdr('%s - register access path (RAL frontdoor)' % level_title(L),
              '; '.join('default_map.set_sequencer(%s, %s)' % (r['seqr'], r['adapter']) for r in L['ral'])
              + ' - generated in ' + ', '.join(L['test']), 'LR')
    out.append('  ral [label=<<b>RAL</b> %s>, fillcolor="%s", color="%s"];' % (esc(L['ral_model'] or ''), C['ral'], C['ral_b']))
    dut = ov.get('dut', {}).get(L['id'], '')
    out.append('  dut [label=<<b>DUT %s</b>>, fillcolor="%s", color="%s"];' % (esc(dut), C['dut'], C['dut_b']))
    for r in L['ral']:
        h = nid(r['host'])
        out.append('  ad_%s [label=<<b>%s</b><br/><font point-size="9">reg2bus: uvm_reg_bus_op -&gt; %s item</font>>, '
                   'fillcolor="%s", color="%s"];' % (h, esc(r['adapter']), esc(r['host']), C['ral'], C['ral_b']))
        out.append('  sq_%s [label=<<b>%s</b><br/><font point-size="9">= agent m_sequencer when active</font>>, '
                   'fillcolor="%s", color="%s"];' % (h, esc(r['seqr']), C['gen'], C['gen_b']))
        out.append('  dr_%s [label=<<b>%s_driver</b>%s>, fillcolor="%s", color="%s"];'
                   % (h, esc(r['host']), small(rp.get('pin_in', '')), C['gen'], C['gen_b']))
        out.append('  mo_%s [label=<<b>%s_monitor</b>%s>, fillcolor="%s", color="%s"];'
                   % (h, esc(r['host']), small(rp.get('pin_out', '')), C['gen'], C['gen_b']))
        out.append('  ral -> ad_%s -> sq_%s -> dr_%s -> dut;' % (h, h, h))
        out.append('  dut -> mo_%s [color="%s"];' % (h, C['ifc_b']))
        out.append('  mo_%s -> ral [label="read data -> auto predict (bus2reg)", style=dashed, constraint=false, '
                   'color="%s"];' % (h, C['ral_b']))
    if rp.get('notes'):
        out.append('  notes [shape=note, fillcolor="%s", color="%s", label=<%s<br align="left"/>>];'
                   % (C['chk'], C['chk_b'], '<br align="left"/>'.join(esc(n) for n in rp['notes'])))
    out += ['}']
    return '\n'.join(out)


def load_ports(path):
    ports = []
    for ln in _read(path).splitlines():
        f = ln.rstrip('\n').split('\t')
        if len(f) >= 3 and f[0].strip():
            ports.append(dict(name=f[0].strip(), w=f[1].strip(), dir=f[2].strip().upper()[:1]))
    return ports


def view_dut(L, ov, ports):
    groups = ov.get('port_groups', {}).get(L['id'], {})
    dut = ov.get('dut', {}).get(L['id'], '')
    out = hdr('%s - DUT boundary: %s (%d ports)' % (level_title(L), dut, len(ports)),
              'grouping from the overlay | ports bind to dut_* nets in intf/<mod>_if_conn.sv (hand work)', 'LR')
    assigned = {}
    for p in ports:
        g = next((g for g, rx in sorted(groups.items()) if re.match(rx, p['name'])), '_unassigned')
        assigned.setdefault(g, []).append(p)
    rows = ''.join('<tr><td port="%s" align="left">%s  <font point-size="8">(%d in / %d out)</font></td></tr>'
                   % (nid(g), esc(g + '_if' if g != '_unassigned' else 'UNASSIGNED'),
                      sum(p['dir'] == 'I' for p in ps), sum(p['dir'] == 'O' for p in ps))
                   for g, ps in sorted(assigned.items()))
    out.append('  dut [shape=plaintext, style="", label=<<table border="2" cellborder="1" cellspacing="0" cellpadding="3" '
               'color="%s" bgcolor="%s"><tr><td><b>%s</b></td></tr>%s</table>>];' % (C['dut_b'], C['dut'], esc(dut), rows))
    for g, ps in sorted(assigned.items()):
        if g == '_unassigned':
            continue
        prow = ''.join('<tr><td align="left"><font point-size="8">%s %s%s</font></td></tr>'
                       % ('&#8594;' if p['dir'] == 'I' else '&#8592;', esc(p['name']),
                          '[%d:0]' % (int(p['w']) - 1) if p['w'].isdigit() and int(p['w']) > 1 else '') for p in ps)
        out.append('  g_%s [shape=plaintext, style="", label=<<table border="1" cellborder="0" cellspacing="0" '
                   'cellpadding="1" color="%s" bgcolor="%s"><tr><td><b>%s_if</b></td></tr>%s</table>>];'
                   % (nid(g), C['ifc_b'], C['ifc'], esc(g), prow))
        out.append('  dut:%s:e -> g_%s:w [dir=both, color="%s"];' % (nid(g), nid(g), C['ifc_b']))
    out += ['}']
    return '\n'.join(out)


# ---------------------------------------------------------------------- text
SYS_COMPONENTS = ('top_scoreboard', 'top_coverage')   # system-level skeletons top_env creates


def text_view(model, title=''):
    L_ = [title] if title else ['UVM ENV STRUCTURE (%s)' % NOTE_SHAPE]
    L_.append('legend: * = created only when is_active == UVM_ACTIVE | role = drv_is_active at this level')
    for L in model['levels']:
        L_.append('')
        head = '%s  %s -> %s' % (level_title(L), L['tb_top'] or '-', ', '.join(L['test']))
        L_.append(head + (('   ' + L['desc']) if L.get('desc') else ''))
        for m in L['members']:
            u = model['uvcs'].get(m)
            ak, ek = _kids(u, m) if u else ([], [])
            role = 'active (drives)' if L['drive'].get(m) == 'UVM_ACTIVE' else 'passive (monitor only)'
            L_.append('  %-20s %-24s agent[%s] env[%s]' % (m + '_env', role, ' '.join(ak), ' '.join(ek)))
        if L['vseqr']:
            L_.append('  vseqr   %s -> %s' % (L['vseqr'], ', '.join(m + '_seqr' for m in L['members'])))
        if L['ral_model']:
            if L['ral']:
                for r in L['ral']:
                    L_.append('  RAL     %s -> %s -> %s (frontdoor)' % (L['ral_model'], r['adapter'], r['seqr']))
            else:
                L_.append('  RAL     %s created, %s' % (L['ral_model'], RAL_TEXT[ral_state(model, L)]))
        sysc = [c for c in L.get('creates', []) if c[1] in SYS_COMPONENTS]
        if sysc:
            L_.append('  system  ' + ', '.join('%s %s' % (t, i) for i, t in sysc)
                      + '  (env/<type>.sv: skeleton, filled by hand)')
        ifs = [i for i in L['interfaces'] if i['mod'] in L['members']]
        if ifs:
            L_.append('  if      ' + ', '.join('%s %s%s' % (i['type'], i['inst'], ' (vif set)' if i['mod'] + '_vif'
                                                            in L['vif_sets'] else '') for i in ifs))
        if L['dut']:
            L_.append('  DUT     %s %s, wired to: %s' % (L['dut']['module'], L['dut']['inst'],
                                                         ', '.join(m + '_if' for m in L['linked']) or 'no interface yet'))
        else:
            L_.append('  DUT     not instantiated yet (hand work: instance + %d if_conn file(s))'
                      % len([c for c in L['if_conn'] if not c.endswith('gpls')]))
    return '\n'.join(L_)


# -------------------------------------------------------------------- output
def find_dot():
    d = os.environ.get('ENVDIAG_DOT') or shutil.which('dot')
    return d if d and (os.path.isfile(d) or shutil.which(d)) else None


def items_table(model, ov, items, prefix):
    """<prefix>_items.md: the full text of every planned item and check anchor."""
    def row(*xs):
        return '| %s |' % ' | '.join(str(x or '-').replace('|', '\\|').replace('\n', ' ') for x in xs)
    out = ['# %s: planned items and check anchors' % prefix, '',
           'Written by `envdiag.py` next to the views - do not edit.']
    if items:
        out += ['', '## Planned items', '', row('ID', 'Module / level', 'Kind', 'Component / connection', 'Status', 'Text'),
                '|---|---|---|---|---|---|']
        for it in items:
            what = ' -> '.join(it['connect']) if it.get('connect') else \
                ' '.join(x for x in (it.get('class'), it.get('inst'), 'under ' + it['under'] if it.get('under') else '') if x)
            st = it['status'] + (': ' + it['reason'] if it.get('reason') else '')
            out.append(row(it['id'], it.get('mod') or it.get('level'), it['kind'], what, st, it.get('desc')))
    if ov.get('checks'):
        out += ['', '## Check anchors', '', row('ID', 'Module', 'Component', 'Text'), '|---|---|---|---|']
        for mod, rows in sorted(ov['checks'].items()):
            for cid, where, text in rows:
                hit = resolve_where(model['uvcs'][mod], where) if mod in model['uvcs'] else []
                out.append(row(cid, mod, hit[0].split('.')[-1] if len(hit) == 1 else where + ' (NOT MATCHED)', text))
    return '\n'.join(out) + '\n'


def write_views(model, ov, cfg, outdir, prefix, renderer, title, ov_dir, detail='none', items=None, delta=None):
    """items: planned items with their status (--compare); default: those of the overlay.
    delta: {fact: ('ok' | 'new' | 'gone', tag)} against the baseline (--compare)."""
    if items is None:
        items = set_status(with_ids(overlay_items(ov.get('planned', {})), 'P'), facts(model))
    os.makedirs(outdir, exist_ok=True)
    dot_bin = find_dot() if renderer in ('auto', 'dot') else None
    if renderer == 'dot' and not dot_bin:
        raise RuntimeError('renderer dot: no Graphviz dot found (set ENVDIAG_DOT or put dot on PATH)')
    srcs = []
    for L in model['levels']:
        for part in ('all',) if L['kind'] == 'block' else ('data', 'ctrl'):
            srcs.append(('%s_%s%s' % (prefix, L['id'], '_ctrl' if part == 'ctrl' else ''),
                         view_level(model, L, ov, items, detail, delta, part)))
        if L['ral']:
            srcs.append(('%s_regpath_%s' % (prefix, L['id']), view_regpath(model, L, ov)))
        pf = ov.get('ports', {}).get(L['id'])
        if pf:
            ports = load_ports(pf if os.path.isabs(pf) else os.path.join(ov_dir, pf))
            if ports:
                srcs.append(('%s_dut_%s' % (prefix, L['id']), view_dut(L, ov, ports)))
    groups = {}
    for m in sorted(model['uvcs']):
        # a module with its own items or checks gets its own picture: merged, they would be lost
        own = any(f.startswith('uvc %s: ' % m) for f in delta or {}) or detail == 'plan' and (any(it.get('mod') == m for it in items) or ov.get('checks', {}).get(m))
        groups.setdefault((uvc_signature(model['uvcs'][m], m), m if own else ''), []).append(m)
    for mods in sorted(groups.values()):
        srcs.append(('%s_uvc_%s' % (prefix, mods[0]), view_uvc(model, mods[0], mods[1:], ov, items, detail, delta)))
        for m in mods[1:]:                  # the picture of an earlier run with other grouping
            for ext in ('.dot', '.svg'):
                old = os.path.join(outdir, '%s_uvc_%s%s' % (prefix, m, ext))
                if os.path.isfile(old):
                    os.remove(old)
    written = []
    if items or ov.get('checks'):
        ip = os.path.join(outdir, prefix + '_items.md')
        with open(ip, 'w', encoding='utf-8', newline='\n') as f:
            f.write(items_table(model, ov, items, prefix))
        written.append(ip)
    for name, src in srcs:
        dp = os.path.join(outdir, name + '.dot')
        with open(dp, 'w', encoding='utf-8', newline='\n') as f:
            f.write(src + '\n')
        written.append(dp)
        if dot_bin:
            sp = os.path.join(outdir, name + '.svg')
            for extra in ([], ['-Gnewrank=true']):       # an old Graphviz can fail to rank nested clusters one way
                r = subprocess.run([dot_bin, '-Tsvg', dp, '-o', sp] + extra, stdout=subprocess.PIPE,
                                   stderr=subprocess.PIPE, universal_newlines=True)          # 3.6-safe
                if r.returncode == 0 and 'trouble in init_rank' not in r.stderr:
                    break
            if r.returncode != 0:
                raise RuntimeError('dot failed on %s: %s' % (dp, (r.stderr or '').strip()[:400]))
            written.append(sp)
    if not dot_bin and renderer in ('auto', 'builtin'):
        written += builtin_svgs(cfg, outdir, prefix, title)
    return written, bool(dot_bin)


def builtin_svgs(cfg, outdir, prefix, title):
    """Fallback without Graphviz: the config_view overview SVG per level (config-derived)."""
    import config_view as cv
    errs = []
    cv.check(cfg, errs)
    top_ral = bool(cfg.get('enable_ral', True))
    facts = [cv.module_facts(m, top_ral) for m in cfg.get('modules', [])]
    subviews = cv.env_subviews(cfg, facts, [], errs)
    out = []
    for suffix, svg in cv.env_svg_views(cfg, facts, subviews, title, errs):
        p = os.path.join(outdir, '%s_%s.svg' % (prefix, suffix))
        with open(p, 'w', encoding='utf-8', newline='\n') as f:
            f.write(svg)
        out.append(p)
    return out


def build_model(cfg=None, tree=None, keep=False):
    """(model, cfg). With cfg only: generate a scratch tree; with tree: read it."""
    if tree:
        tree = os.path.abspath(tree)
        if cfg is None:
            with open(os.path.join(tree, 'script', 'uvm_env_config_template.json'), encoding='utf-8') as f:
                cfg = json.load(f)
        cfg = full_config(cfg)
        model = extract(tree, cfg)
        model['source'] = 'tree'
        return model, cfg
    cfg = full_config(cfg)
    from gen_uvm_env import config_errors
    errs = config_errors(cfg)
    if errs:
        raise ValueError('config breaks a generator rule: ' + '; '.join(errs))
    w = work_dir()
    try:
        t, _ = generate_tree(cfg, w)
        model = extract(t, cfg)
        model['source'] = 'generated'
    finally:
        if not keep:
            shutil.rmtree(w, ignore_errors=True)
            try:
                os.rmdir(os.path.dirname(w))     # sim/envdiag_work/ when no other run uses it
            except OSError:
                pass
    return model, cfg



# --------------------------------------------------------- structure baseline
# A structure baseline freezes the env structure at the partition decision
# (docs/structure/baseline/); later checkpoints compare the real tree against it
# fact by fact. Facts are one line each, so a diff is a set difference: a baseline
# fact that is gone (or changed - it shows as gone + new) is drift and blocks; a new
# fact is an addition (phase 2 classifies additions as planned / unplanned).
BASELINE_FILES = ('config.json', 'facts.txt', 'BASELINE.md')


def generator_hash():
    """sha256 over the generator templates (newline-normalized), first 16 hex digits."""
    h = hashlib.sha256()
    for n in ('gen_uvm_env.py', 'gen_uvc.py'):
        with open(os.path.join(SCRIPT_DIR, n), 'rb') as f:
            h.update(f.read().replace(b'\r\n', b'\n'))
    return h.hexdigest()[:16]


def config_hash(cfg):
    return hashlib.sha256(json.dumps(full_config(cfg), sort_keys=True).encode('utf-8')).hexdigest()[:16]




def is_stimulus(fact):
    """A sequence a test creates: stimulus, not structure - every new test would be a difference."""
    m = re.match(r'^[^ :]+: create \S+ : (\S+)$', fact)
    return bool(m and RE_SEQ.search(m.group(1)))


def _node_facts(p, n, path):
    """Facts of one instance and everything below it; p: "uvc <mod>:" or "<level>:"."""
    out = ['%s comp %s : %s%s' % (p, path, n['type'], ' (active only)' if n.get('cond') else '')]
    out.extend('%s port %s.%s %s' % (p, path, k, v['kind']) for k, v in sorted(n['ports'].items()))
    out.extend('%s cfg_get %s %s' % (p, path, k) for k in n['gets'])
    out.extend('%s connect %s: %s -> %s%s' % (p, path, c['src'], c['dst'], ' (active only)' if c['cond'] else '')
               for c in n['connects'])
    out.extend('%s alias %s: %s = %s.%s' % (p, path, a['lhs'], a['obj'], a['field'])
               for a in n['aliases'] if a['field'] == 'm_sequencer')
    for k in n['children']:
        out += _node_facts(p, k, path + '.' + k['inst'])
    return out


def facts(model):
    """The model as sorted one-line facts (the unit of comparison)."""
    out = []
    for L in model['levels']:
        p = L['id'] + ':'
        out.append('%s level %s test=%s tb_top=%s' % (p, L['kind'], ','.join(L['test']), L['tb_top']))
        out += ['%s member %s %s' % (p, m, L['drive'].get(m)) for m in L['members']]
        if L['vseqr']:
            out.append('%s vseqr %s' % (p, L['vseqr']))
        if L['ral_model']:
            out.append('%s ral_model %s' % (p, L['ral_model']))
        out += ['%s ral_frontdoor %s -> %s' % (p, r['adapter'], r['seqr']) for r in L['ral']]
        out += ['%s if %s %s%s' % (p, i['type'], i['inst'], ' vif_set' if i['mod'] + '_vif' in L['vif_sets'] else '')
                for i in L['interfaces']]
        out += ['%s if_conn %s' % (p, c) for c in L['if_conn']]
        out += ['%s create %s : %s' % (p, i, t) for i, t in L.get('creates', [])]
        out += ['%s connect %s: %s -> %s%s' % (p, c['at'], c['src'], c['dst'], ' (active only)' if c['cond'] else '')
                for c in L['connects']]
        for c in L['comps']:                 # their "comp" line is the create above; parts below it have one
            out += [f for f in _node_facts(p, c['node'], c['node']['inst'])
                    if not f.startswith('%s comp %s :' % (p, c['node']['inst']))]
    for mod, u in sorted(model['uvcs'].items()):
        p = 'uvc %s:' % mod
        out += ['%s adapter %s' % (p, a) for a in u['adapters']]

        out += _node_facts(p, u['env'], u['env']['inst'])
    return sorted(f for f in set(out) if not is_stimulus(f))


def _read_meta(bdir):
    meta = {}
    for ln in _read(os.path.join(bdir, 'BASELINE.md')).splitlines():
        m = re.match(r'^- (\w[\w ]*\w): `([^`]*)`', ln)
        if m:
            meta[m.group(1)] = m.group(2)
    return meta


def _changelog(bdir, text):
    p = os.path.join(os.path.dirname(os.path.abspath(bdir)), 'CHANGELOG.md')
    head = '' if os.path.isfile(p) else ('# Structure baseline changelog\n\nOne section per checkpoint: the diff of the '
                                         'real tree against `baseline/` and how it was resolved (user decision).\n')
    with open(p, 'a', encoding='utf-8', newline='\n') as f:
        f.write(head + '\n' + text.rstrip('\n') + '\n')
    return p


def warn(lines, tag='WARN'):
    for ln in lines:
        print('%s: %s' % (tag, ln), file=sys.stderr)


def freeze(cfg, bdir, note, overlay_path, title, renderer, rebaseline, detail='none'):
    """Write the structure baseline for cfg into bdir (refuses an existing one unless
    rebaseline; the old one moves to <parent>/history/<stamp>/)."""
    if not note:
        raise ValueError('--freeze needs --note "<the user confirmation being recorded>"')
    # every input is read before anything is written: a wrong path must leave the old baseline as it is
    ov, src_dir = {}, None
    if overlay_path:
        with open(overlay_path, encoding='utf-8') as f:
            ov = json.load(f)
        src_dir = os.path.dirname(os.path.abspath(overlay_path))
        items = with_ids(overlay_items(ov.get('planned', {})), 'P')     # schema errors stop the freeze
        for lvl, pf in sorted(ov.get('ports', {}).items()):
            if not os.path.isfile(pf if os.path.isabs(pf) else os.path.join(src_dir, pf)):
                raise ValueError('overlay ports[%s]: %s not found (paths are relative to the overlay)' % (lvl, pf))
    stamp = time.strftime('%Y_%m_%d_%H_%M_%S')
    model, full = build_model(cfg)
    if overlay_path:
        errs, notes = check_overlay(model, ov, items)
        if errs:                            # frozen as it is, a wrong mount could only be fixed by a re-baseline
            raise ValueError('overlay does not match the structure:\n  - ' + '\n  - '.join(errs))
        warn(notes, 'note')
    if os.path.isdir(bdir) and os.listdir(bdir):
        if not rebaseline:
            raise ValueError('%s already holds a baseline - re-baselining needs user approval and --rebaseline' % bdir)
        hist = os.path.join(os.path.dirname(os.path.abspath(bdir)), 'history', stamp)
        os.makedirs(os.path.dirname(hist), exist_ok=True)
        shutil.move(bdir, hist)
        if src_dir and not os.path.isdir(src_dir):      # the overlay lay in the moved baseline
            src_dir = os.path.join(hist, os.path.relpath(src_dir, os.path.abspath(bdir)))
    os.makedirs(bdir, exist_ok=True)
    with open(os.path.join(bdir, 'config.json'), 'w', encoding='utf-8', newline='\n') as f:
        json.dump(full, f, indent=2, sort_keys=True)
    ov_dir = bdir
    if overlay_path:
        # the port tables the overlay names (paths relative to the overlay) are copied into
        # <baseline>/ports/ and the baseline overlay points there - the baseline is self-contained
        for lvl, pf in sorted(ov.get('ports', {}).items()):
            src = pf if os.path.isabs(pf) else os.path.join(src_dir, pf)
            dst = 'ports/%s_%s' % (lvl, os.path.basename(src))
            os.makedirs(os.path.join(bdir, 'ports'), exist_ok=True)
            shutil.copyfile(src, os.path.join(bdir, dst))
            ov['ports'][lvl] = dst
        with open(os.path.join(bdir, 'overlay.json'), 'w', encoding='utf-8', newline='\n') as f:
            json.dump(ov, f, indent=2, ensure_ascii=False)
            f.write('\n')
    with open(os.path.join(bdir, 'env_structure_model.json'), 'w', encoding='utf-8', newline='\n') as f:
        json.dump(model, f, indent=1, sort_keys=True)
    fl = facts(model)
    with open(os.path.join(bdir, 'facts.txt'), 'w', encoding='utf-8', newline='\n') as f:
        f.write('\n'.join(fl) + '\n')
    written, used_dot = write_views(model, ov, full, bdir, 'env_structure', renderer, title, ov_dir, detail)
    import config_view as cv            # the level box diagram of the same config
    errs = []
    cv.check(full, errs)
    top_ral = bool(full.get('enable_ral', True))
    fx = [cv.module_facts(m, top_ral) for m in full.get('modules', [])]
    with open(os.path.join(bdir, 'sys_structure.svg'), 'w', encoding='utf-8', newline='\n') as f:
        f.write(cv.svg_view(full, fx, cv.env_subviews(full, fx, [], errs), title, errs))
    with open(os.path.join(bdir, 'BASELINE.md'), 'w', encoding='utf-8', newline='\n') as f:
        f.write('# Structure baseline\n\nFrozen env structure of the partition decision - the benchmark every '
                'later checkpoint compares against (`envdiag.py --compare`). Changed only by a re-baseline '
                'with user approval.\n\n'
                '- frozen: `%s`\n- config sha256: `%s`\n- generator hash: `%s`\n- facts: `%d`\n- renderer: `%s`\n'
                '- confirmation: `%s`\n\nFiles: `config.json` (the full config), `facts.txt` (the comparison unit), '
                '`env_structure_model.json`, `sys_structure.svg` (level diagram), `env_structure_*.svg/.dot` '
                '(per-level views)%s.\n'
                % (time.strftime('%Y-%m-%d %H:%M'), config_hash(full), generator_hash(), len(fl),
                   'dot' if used_dot else 'built-in', note.replace('`', "'"),
                   (', `overlay.json`' + (' + `ports/` (the port tables it names)' if ov.get('ports') else ''))
                   if overlay_path else ''))
    log = _changelog(bdir, '## %s %s\n\n- %s: config `%s`, generator `%s`, %d facts.\n- Confirmation: %s\n'
                     % (time.strftime('%Y-%m-%d %H:%M'), 're-baseline' if rebaseline else 'baseline frozen',
                        'Re-baselined (previous moved to history/%s)' % stamp if rebaseline else 'Frozen',
                        config_hash(full), generator_hash(), len(fl), note))
    return fl, log


def _load_json(path, default):
    if not os.path.isfile(path):
        return default
    with open(path, encoding='utf-8') as f:
        return json.load(f)


PLAN_KEYS = ('id', 'mod', 'level', 'class', 'inst', 'under', 'connect', 'desc', 'feature')


def check_planned(items, where):
    """Raise ValueError naming every item that breaks the plan.json schema (module docstring):
    a misspelt key would otherwise be ignored and widen the match."""
    probs = []
    if not isinstance(items, list):
        raise ValueError('%s: "planned" must be a list of items' % where)
    for n, it in enumerate(items, 1):
        if isinstance(it, str):
            continue                                    # free text: manual check
        if not isinstance(it, dict):
            probs.append('item %d: must be a string or an object' % n)
            continue
        name = 'item %d%s' % (n, ' (%s)' % it['id'] if it.get('id') else '')
        bad = sorted(set(it) - set(PLAN_KEYS))
        if bad:
            probs.append('%s: unknown key %s%s - allowed: %s'
                         % (name, ', '.join(bad), ' (use "under")' if 'parent' in bad else '', ', '.join(PLAN_KEYS)))
        con = it.get('connect')
        if con is not None:
            if not (isinstance(con, list) and len(con) == 2 and all(isinstance(x, str) and x.strip() for x in con)):
                probs.append('%s: "connect" must be ["<src>", "<dst>"], got %s' % (name, json.dumps(con)))
            if not (it.get('mod') or it.get('level')):
                probs.append('%s: "connect" needs "mod" or "level"' % name)
            if it.get('class'):
                probs.append('%s: "class" and "connect" are two items - split them' % name)
        elif it.get('class'):
            if not (it.get('mod') or it.get('level')):
                probs.append('%s: "class" needs "mod" or "level"' % name)
            if it.get('under') and not it.get('mod'):
                probs.append('%s: "under" needs "mod"' % name)
        elif it.get('inst') or it.get('under'):
            probs.append('%s: "inst"/"under" need "class"' % name)
        elif not it.get('desc'):
            probs.append('%s: needs "class", "connect" or "desc"' % name)
    if probs:
        raise ValueError('%s: %d schema error(s) (envdiag.py docstring, "plan.json"):\n  - %s'
                         % (where, len(probs), '\n  - '.join(probs)))
    return items


def overlay_items(planned):
    """Overlay "planned" map -> items, with mod / level taken from the key."""
    items = []
    for key, lst in planned.items():
        if not isinstance(lst, list):
            raise ValueError('overlay planned[%s]: must be a list of items' % key)
        for it in lst:
            it = dict(it) if isinstance(it, dict) else {'desc': it}     # free text: manual check
            if key.startswith('_test:'):
                it.setdefault('level', key[6:])
            elif key == '_test':
                it.setdefault('level', '*')                             # every level
            else:
                it.setdefault('mod', key)
            items.append(it)
    return check_planned(items, 'overlay')


def planned_items(bdir):
    """Planned items: docs/structure/plan.json ("planned": [item]) + the baseline overlay
    ("planned": {"<mod>|_test|_test:<lvl>": [item]}). Item: a string (manual check) or
    {"id", "mod" | "level", "class", ["inst"], ["under"], ["desc"], ["feature"]} (a component)
    or {"id", "mod" | "level", "connect": ["<src>", "<dst>"]} (a connection, as written in .connect()).
    A schema error raises ValueError."""
    root = os.path.dirname(os.path.abspath(bdir))
    path = os.path.join(root, 'plan.json')
    plan = _load_json(path, {'planned': []})
    if not isinstance(plan, dict) or 'planned' not in plan:
        raise ValueError('%s: must be an object with a "planned" list' % path)
    # the overlay first: its P<n> numbers must not move when plan.json grows
    items = with_ids(overlay_items(_load_json(os.path.join(bdir, 'overlay.json'), {}).get('planned', {})), 'P')
    return items + with_ids([it if isinstance(it, dict) else {'desc': it} for it in check_planned(plan['planned'], path)],
                            'N', [it['id'] for it in items])


def _match_planned(item, cur):
    """Facts that implement a structured item -> (matched facts, prefixes owned by it)."""
    if not (item.get('class') or item.get('connect')):
        return None, []
    hits, owned = [], []
    lvl = r'(?!uvc )\w+' if item.get('level') == '*' else re.escape(item.get('level') or '')
    if item.get('connect'):
        src, dst = item['connect'][:2]
        for f in cur:
            m = re.match(r'^%s: connect (\S+): (\S+) -> (\S+?)( \(active only\))?$'
                         % ('uvc ' + re.escape(item['mod']) if item.get('mod') else lvl), f)
            if m and m.group(2) == src and m.group(3) == dst:
                hits.append(f)
        return hits, [('fact', f) for f in hits]
    for f in cur:
        if item.get('mod'):
            m = re.match(r'^uvc %s: comp (\S+) : (\w+)' % re.escape(item['mod']), f)
        else:
            m = re.match(r'^%s: (?:create|comp) (\S+) : (\w+)' % lvl, f)
        if not m or m.group(2) != item['class']:
            continue
        path = m.group(1)
        if item.get('inst') and path.split('.')[-1] != item['inst']:
            continue
        up = path.split('.')[:-1]
        if item.get('under') and not any(inst_is(x, item['under']) for x in up) \
                and not ('.'.join(up) + '.').startswith(item['under'] + '.'):
            continue
        hits.append(f)
        owned.append(('comp', f.split(':')[0], path))
    return hits, owned


def _owns(owner, fact):
    """True when an added fact belongs to a planned item: the fact itself, or for a component
    every fact under its path plus the connections whose src/dst name its instance."""
    if owner[0] == 'fact':
        return fact == owner[1]
    _, tree, path = owner
    pre = tree + ': '
    if not fact.startswith(pre):
        return False
    words = fact[len(pre):].split(' ')
    if len(words) < 2:
        return False
    fpath = words[1].rstrip(':')
    if fpath == path or fpath.startswith(path + '.'):
        return True
    inst = path.split('.')[-1]
    return words[0] == 'connect' and any(w == inst or w.startswith(inst + '.') for w in words[2:])


def _end_ports(fact):
    """Port paths a connect fact names, without the fact's own prefix and the port kind."""
    m = re.match(r'^(.+?): connect (\S+): (\S+) -> (\S+)', fact)
    if not m:
        return []
    at = '' if m.group(2) in ('test', 'top_env') else m.group(2) + '.'
    ends = [e for x in m.groups()[2:] for e in (x, x.rsplit('.', 1)[0])]
    return ['%s: port %s%s' % (m.group(1), at, e) for e in ends]


def _accepted(root):
    return _load_json(os.path.join(root, 'accepted.json'), {}).get('accepted', [])


def _is_accepted(fact, change, acc):
    for a in acc:
        if a.get('change', change) != change:
            continue
        pat = a.get('fact', '')
        if pat == fact or (pat.endswith('*') and fact.startswith(pat[:-1])):
            return a
    return None


def _in_scope(fact, scope):
    if not scope:
        return True
    return fact.startswith('uvc %s:' % scope) or fact.startswith('blk_%s:' % scope) or \
        re.search(r'\b%s(_\w+)?\b' % re.escape(scope), fact.split(':', 1)[1] if ':' in fact else fact) is not None


def compare(bdir, tree, out, title, renderer, log_name, scope=None, strict=False, detail='none'):
    """Compare the real tree against the baseline. Returns (report text, exit code):
    0 OK, 2 DRIFT (unaccepted removed/changed baseline facts or a changed config),
    3 open items with --strict (planned not found, unplanned additions, manual checks)."""
    miss = [n for n in BASELINE_FILES if not os.path.isfile(os.path.join(bdir, n))]
    if miss:
        raise ValueError('%s is not a structure baseline (missing %s)' % (bdir, ', '.join(miss)))
    root = os.path.dirname(os.path.abspath(bdir))
    meta = _read_meta(bdir)
    base = [l for l in _read(os.path.join(bdir, 'facts.txt')).splitlines()
            if l.strip() and not is_stimulus(l)]         # a baseline frozen by an older version holds them
    model, cfg = build_model(None, tree)
    cur = facts(model)
    acc = _accepted(root)
    removed_all = sorted(set(base) - set(cur))
    added_all = sorted(set(cur) - set(base))
    removed = [f for f in removed_all if _in_scope(f, scope)]
    added = [f for f in added_all if _in_scope(f, scope)]
    rem_open = [f for f in removed if not _is_accepted(f, 'removed', acc)]
    rem_acc = [f for f in removed if f not in rem_open]
    # classify additions: planned (item id) / accepted / unplanned
    ov = _load_json(os.path.join(bdir, 'overlay.json'), {})
    all_items = set_status(planned_items(bdir), cur, acc, 'not found')
    warn(check_overlay(model, ov, all_items)[0])
    items = [it for it in all_items
             if not scope or it.get('mod') == scope or scope in str(it.get('level', '')).split('_')]
    found, missing, manual, confirmed = [], [], [], []
    for it in items:
        if it['kind'] == 'text':
            (manual if is_open(it) else confirmed).append(it)
        else:
            (missing if is_open(it) else found).append(it)
    # every addition: planned (item id) / accepted / UNPLANNED; the views show the whole tree, whatever the scope
    owners = [(o, it['id']) for it in all_items for o in _match_planned(it, cur)[1]]
    cls = {}
    for f in added_all:
        own = [i for o, i in owners if o == ('fact', f)] or [i for o, i in owners if _owns(o, f)]
        a = None if own else _is_accepted(f, 'added', acc)
        cls[f] = 'planned ' + own[0] if own else 'accepted (%s)' % a.get('reason', '') if a else 'UNPLANNED'
    ends = {e: cls[f] for f in added_all if cls[f] != 'UNPLANNED' for e in _end_ports(f)}
    for f in added_all:                     # a new port / fifo belongs to the planned connection that ends in it
        if cls[f] == 'UNPLANNED':
            cls[f] = ends.get(f.rsplit(' ', 1)[0], 'UNPLANNED')
    delta = {f: ('new', c) if c == 'UNPLANNED' else ('ok', c.split(' (')[0]) for f, c in cls.items()}
    delta.update((f, ('gone', '')) for f in removed_all)
    unplanned = [f for f in added if cls[f] == 'UNPLANNED']
    ch, gh = config_hash(cfg), generator_hash()
    notes = []
    if ch != meta.get('config sha256'):
        notes.append('config changed since the baseline (%s -> %s): re-baseline with user approval, or revert '
                     'the config' % (meta.get('config sha256'), ch))
    if gh != meta.get('generator hash'):
        notes.append('generator templates changed since the baseline (%s -> %s, e.g. a framework sync): a '
                     'mechanical re-baseline with user approval when the diff is only template-driven'
                     % (meta.get('generator hash'), gh))
    texts = {it['id'] for it in all_items if it['kind'] == 'text'}
    notes += ['accepted.json names "%s", which is no text item' % a['item'] for a in acc
              if a.get('item') and str(a['item']) not in texts]
    drift = bool(rem_open) or ch != meta.get('config sha256')
    open_items = bool(missing or unplanned or manual)
    state = 'DRIFT' if drift else ('OPEN ITEMS' if open_items else 'OK')
    R_ = ['STRUCTURE CHECK against %s (frozen %s)%s: %s' % (bdir, meta.get('frozen', '?'),
                                                             ' scope %s' % scope if scope else '', state),
          '  baseline facts %d, current %d | removed/changed %d (%d accepted) | added %d (%d unplanned) | '
          'planned items %d found, %d not found, %d manual, %d confirmed'
          % (len(base), len(cur), len(removed), len(rem_acc), len(added), len(unplanned),
             len(found), len(missing), len(manual), len(confirmed))]
    R_ += ['  note: ' + n for n in notes]
    if rem_open:
        R_.append('  DRIFT - removed or changed (in the baseline, not in the tree; fix, accept or re-baseline):')
        R_ += ['    - ' + l for l in rem_open]
    if rem_acc:
        R_.append('  removed, accepted (accepted.json):')
        R_ += ['    - ' + l for l in rem_acc]
    if missing:
        R_.append('  planned, NOT FOUND in the code (implement, or the user drops / reshapes the item):')
        R_ += ['    ? %s' % plan_label(it) for it in missing]
    if unplanned:
        R_.append('  UNPLANNED additions (the user decides: add to plan.json or accepted.json, or remove):')
        R_ += ['    + ' + l for l in unplanned]
    if manual:
        R_.append('  manual check (free-text planned items - confirm by reading the code; the user decision goes into '
                  'accepted.json as {"item": "<id>", "reason": "..."}):')
        R_ += ['    ~ %s' % plan_label(it) for it in manual]
    done = [f for f in added if cls[f] != 'UNPLANNED']
    if done:
        R_.append('  added, planned or accepted:')
        R_ += ['    + %s   [%s]' % (l, cls[l]) for l in done]
    report = '\n'.join(R_)
    if out:
        os.makedirs(out, exist_ok=True)
        with open(os.path.join(out, 'facts.txt'), 'w', encoding='utf-8', newline='\n') as f:
            f.write('\n'.join(cur) + '\n')
        with open(os.path.join(out, 'env_structure_model.json'), 'w', encoding='utf-8', newline='\n') as f:
            json.dump(model, f, indent=1, sort_keys=True)
        with open(os.path.join(out, 'diff.txt'), 'w', encoding='utf-8', newline='\n') as f:
            f.write(report + '\n')
        write_views(model, ov, cfg, out, 'env_structure', renderer, title, bdir, detail, all_items, delta)
    if log_name:
        _changelog(bdir, '## %s %s - %s\n\n```\n%s\n```\n\n- Resolution: %s\n'
                   % (time.strftime('%Y-%m-%d %H:%M'), log_name, state, report,
                      'pending - the leader records the user decision (fix the tree, accepted.json, plan.json, '
                      're-baseline)' if (drift or open_items) else 'none needed'))
    return report, (2 if drift else (3 if strict and open_items else 0))


# ------------------------------------------------------------------ selftest
SELFTEST_CFG = {
    "modules": [
        {"name": "zza", "is_active": True, "has_interface": True, "has_config": True, "adapter_type": "apb",
         "enable_ral": True, "has_tb_top": True},
        {"name": "zzb", "is_active": False, "has_interface": True, "has_config": True, "adapter_type": "",
         "enable_ral": True, "has_tb_top": False},
        {"name": "zzc", "is_active": False, "has_interface": True, "has_config": True, "adapter_type": "apb",
         "enable_ral": True, "has_tb_top": False}],
    "subsystems": [{"name": "zzs", "members": ["zza", "zzb", "zzc"], "drive": ["zza"], "desc": "selftest",
                    "ral_frontdoor": "zza"}],
    "ral_frontdoor": "zza"}


SELFTEST_SB = '''class h_sb extends uvm_scoreboard;
  uvm_tlm_analysis_fifo #(h_item) f;
  uvm_tlm_fifo #(h_item) g;
  uvm_blocking_get_port #(h_item) a, b;
  mailbox #(h_item) mb;
  h_mon mon_h;
  h_mon old_h;      // never used: no link
  h_item it;
  /* x.connect(y);
     z.connect(y); */
  function void connect_phase(uvm_phase phase);
    super.connect_phase(phase);   // q.connect(r);
    x_h.y_h.ap.connect(
        f.analysis_export);
    if (on) this.a.connect(g.get_export);
    foreach (x_h.ap[i]) x_h.ap[i].connect(f.analysis_export);
    get_x().ap.connect(f.analysis_export);
    void'(mon_h.is_active);
  endfunction
endclass
'''
SELFTEST_TB = '''module tb_top();
  zza_if zza_pif();
  // old_top u_old (.a(a), .b(b), .c(c), .d(d));
  clk_gen u_clk (.clk(clk));
  chip_top #(.W (32), .F (f(1))) u_dut (
    .a (dut_a),
    .b (dut_b));
  task t(int a); endtask
endmodule
'''


def selftest():
    """Every relation the views draw is still extracted from the current generator templates."""
    cfg = dict(SELFTEST_CFG)
    cfg['enable_ral'] = True
    model, _ = build_model(cfg)
    lv = {L['id']: L for L in model['levels']}
    probs = []

    def need(ok, what):
        if not ok:
            probs.append(what)
    need(set(lv) == {'system', 'subsys_zzs', 'blk_zza'}, 'levels system/subsys/blk: got %s' % sorted(lv))
    s, ss, b = lv.get('system', {}), lv.get('subsys_zzs', {}), lv.get('blk_zza', {})
    need(s.get('members') == ['zza', 'zzb', 'zzc'], 'system members from top_env creates')
    need(s.get('drive') == {'zza': 'UVM_ACTIVE', 'zzb': 'UVM_PASSIVE', 'zzc': 'UVM_PASSIVE'},
         'system drive map from drv_is_active')
    need(bool(s.get('vseqr')), 'system virtual sequencer')
    need(s.get('ral_model') == 'ral_gen_main', 'system RAL model create')
    need({t for _i, t in s.get('creates', [])} >= set(SYS_COMPONENTS), 'system top_scoreboard/top_coverage create')
    need([r['host'] for r in s.get('ral', [])] == ['zza'], 'system RAL frontdoor (ral_frontdoor) set_sequencer')
    need([i['mod'] for i in s.get('interfaces', [])][-3:] == ['zza', 'zzb', 'zzc'],
         'system interfaces via vif_declare include')
    need(ss.get('drive') == {'zza': 'UVM_ACTIVE', 'zzb': 'UVM_PASSIVE', 'zzc': 'UVM_PASSIVE'}, 'subsystem drive map')
    need([r['host'] for r in ss.get('ral', [])] == ['zza'], 'subsystem RAL set_sequencer: the ral_frontdoor member only')
    need(set(ss.get('vif_sets', [])) >= {'zza_vif', 'zzb_vif'}, 'subsystem vif config_db sets')
    need(b.get('members') == ['zza'] and b.get('drive') == {'zza': 'UVM_ACTIVE'}, 'block env + drive')
    need([r['host'] for r in b.get('ral', [])] == ['zza'], 'block RAL set_sequencer')
    u = model['uvcs'].get('zza', {})
    ak, ek = _kids(u, 'zza') if u else ([], [])
    need({'monitor', 'sequencer*', 'driver*', 'scoreboard'} <= set(ak), 'agent children with UVM_ACTIVE condition: %s' % ak)
    need('coverage' in ek and 'vseqr' in ek, 'env children (coverage, vseqr): %s' % ek)
    agent = next((c for c in u.get('env', {}).get('children', []) if c['type'].endswith('_agent')), {})
    need(len(agent.get('connects', [])) >= 2, 'agent .connect() statements')
    need(any(a['field'] == 'm_sequencer' for a in u.get('env', {}).get('aliases', [])), 'vseqr = agent.m_sequencer alias')
    need(u.get('adapters') == ['zza_reg2apb_adapter'], 'adapter class')
    fl = facts(model)
    need(fl == facts(model) and 'system: ral_frontdoor zza_adapter_h -> zza_env_h.vseqr_h' in fl,
         'structure facts (baseline comparison unit) deterministic and complete')
    # hand code: shapes the templates do not use
    d = tempfile.mkdtemp()
    try:
        for n, t in (('sb.sv', SELFTEST_SB), ('mon.sv', 'class h_mon extends uvm_monitor;\nendclass\n')):
            with open(os.path.join(d, n), 'w') as f:
                f.write(t)
        cl = parse_sv(os.path.join(d, 'mon.sv'))
        cl.update(parse_sv(os.path.join(d, 'sb.sv')))
        n = build_node(cl, 'h_sb', 'sb_h')
    finally:
        shutil.rmtree(d, ignore_errors=True)
    need({k: v['kind'] for k, v in n['ports'].items()} == {'f': 'uvm_tlm_analysis_fifo', 'g': 'uvm_tlm_fifo',
                                                           'a': 'uvm_blocking_get_port', 'b': 'uvm_blocking_get_port'},
         'fifos and put / get ports: %s' % n['ports'])
    need([(c['src'], c['dst']) for c in n['connects']] == [('x_h.y_h.ap', 'f.analysis_export'), ('a', 'g.get_export'),
                                                           ('x_h.ap[i]', 'f.analysis_export')],
         'connects over lines, after a condition, not in comments: %s' % n['connects'])
    need(n['handles'] == {'mon_h': 'h_mon'} and [x.split(' ')[0] for x in n['other']] == ['mailbox', 'get_x().ap.connect(f.analysis_export);'],
         'handles and links that cannot be drawn: %s %s' % (n['handles'], n['other']))
    dut = find_dut(SELFTEST_TB)
    need(dut and (dut['module'], dut['inst'], dut['more']) == ('chip_top', 'u_dut', ['u_clk']), 'design instance: %s' % dut)
    need(find_dut(_read(os.path.join(SCRIPT_DIR, 'nothere'))) is None and b.get('dut', 0) is None and b.get('linked') == [],
         'no design instance in the generated tb top')
    if b.get('members') and u:
        v = view_level(model, b, {})
        need('not instantiated yet' in v and 'ifs -> dut' in v and 'style=dashed, arrowhead=none];' in v.split('ifs -> dut')[1].split('\n')[0]
             and v.count('-> ifs') == 1, 'block view: one interface line, dashed without a DUT')
        w = view_level(model, dict(b, dut=dict(module='chip_top', inst='u_dut', more=[]), linked=['zza']), {})
        need('dir=both' in w.split('ifs -> dut')[1].split('\n')[0] and 'chip_top' in w, 'block view: wired DUT')
        need(all(x in v for x in ('zza_monitor_h', 'm_driver', 'zza_scoreboard_h', 'zza_coverage_h', 'seqs -> ', 'cfg_zza_cfg -> ',
                                  'ral -> ad_')) and 'not drawn - read the code' not in v, 'block view: every component and link')
        v, w = view_level(model, s, {}, part='data'), view_level(model, s, {}, part='ctrl')
        need('top_scoreboard_h' in v and 'top_coverage_h' in v and 'zzc_monitor_h' in v and v.count('-> ifs') == 1
             and 'zzb_env_h_zzb_agent_h_m_driver' not in v, 'system data view: every component, passive UVCs without driver')
        need(w.count('  vseqr_h -> zz') == 3 and 'dut [' not in w and 'zza_monitor_h' not in w, 'system control view')
    # planned items: every documented form matches, every wrong form is refused
    pf = ['uvc m: comp env.x.sb : m_sb', 'uvc m: comp env.y.sb : m_sb', 'uvc m: connect env: a.ap -> b.imp',
          'system: create rm_h : m_rm', 'system: connect sb_h: env_h.m.ap -> f.analysis_export']
    for it, hits in (({'mod': 'm', 'class': 'm_sb', 'under': 'x'}, pf[:1]),
                     ({'mod': 'm', 'class': 'm_sb', 'inst': 'sb'}, pf[:2]),
                     ({'mod': 'm', 'connect': ['a.ap', 'b.imp']}, pf[2:3]),
                     ({'level': 'system', 'class': 'm_rm'}, pf[3:4]), ({'level': '*', 'class': 'm_rm'}, pf[3:4]),
                     ({'level': 'system', 'connect': ['env_h.m.ap', 'f.analysis_export']}, pf[4:])):
        need(_match_planned(check_planned([it], 'selftest')[0], pf)[0] == hits, 'planned item match: %s' % it)
    need('system: port sb_h.f' in _end_ports(pf[4]) and 'uvc m: port env.b.imp' in _end_ports(pf[2]), 'ports of a planned connection')
    for it in ({'mod': 'm', 'class': 'm_sb', 'parent': 'x'}, {'mod': 'm', 'connect': ['a.ap -> b.imp']},
               {'connect': ['a', 'b']}, {'mod': 'm', 'class': 'c', 'connect': ['a', 'b']}, {'class': 'c'},
               {'level': 'system', 'class': 'c', 'under': 'x'}, {'mod': 'm', 'inst': 'x'}, {'id': 'P1'}, 5):
        try:
            check_planned([it], 'selftest')
            need(False, 'planned item accepted against the schema: %s' % it)
        except ValueError:
            pass
    # views of the items: ids, status, mounts, a view of its own per module with items
    ov = {'planned': {'zza': ['long text', {'class': 'zza_ref_model', 'inst': 'ref_h', 'under': 'agent', 'desc': 'x ' * 30},
                              {'id': 'P2', 'connect': ['zza_monitor_h.frame_collected_port', 'ref_h.imp']},
                              {'class': 'zza_sub', 'under': 'ref_h'}, {'class': 'zza_monitor'}],
                      'zzc': ['c text'], '_test:system': [{'class': 'top_rm', 'inst': 'rm_h'}]},
          'checks': {'zza': [['F1', 'monitor', 'a'], ['F2', 'zza_monitor_h', 'b']]}}
    its = set_status(with_ids(overlay_items(ov['planned']), 'P'), fl, [{'item': 'P1', 'reason': 'ok'}])
    by = {it['id']: it for it in its}
    need([it['id'] for it in its] == ['P1', 'P3', 'P2', 'P4', 'P5', 'P6', 'P7'], 'item numbering skips used ids')
    need((by['P1']['status'], by['P3']['status'], by['P5']['status'], by['P6']['status'])
         == ('confirmed', 'planned', 'in the code', 'manual check'), 'item status')
    need(check_overlay(model, ov, its)[0] == [], 'overlay mounts: %s' % check_overlay(model, ov, its)[0])
    if u:
        v0, v1 = view_uvc(model, 'zza', [], ov, its), view_uvc(model, 'zza', [], ov, its, 'plan')
        need('plan_' not in v0 and 'chk_' not in v0, 'default view holds the structure only')
        ag = v1[v1.index('subgraph cluster_zza_env_h_zza_agent_h'):]
        need('plan_P3 [' in ag and max(len(x) for x in re.findall(r'point-size="9">([^<]*)<', ag[ag.index('plan_P3 ['):]
                                                              .split('\n')[0])) <= WRAP, 'planned component in its container, wrapped')
        need('zza_env_h_zza_agent_h_zza_monitor_h -> plan_P2' not in v1 and
             'zza_env_h_zza_agent_h_zza_monitor_h -> plan_P3 ' in v1, 'planned connection drawn between its ends')
        need('plan_P3 -> plan_P4 ' in v1, 'planned component under a planned one')
        need('plan_P5' not in v1 and 'plan_text' not in v1, 'finished items are not drawn as planned')
        need(v1.count('chk_0 ->') == 1 and 'chk_1' not in v1, 'check anchors of one component share one note')
    need('planned: 3 of 5 open' in view_level(model, s, ov, its, part='data'), 'item count in the env box')
    need('long text' in items_table(model, ov, its, 'p') and 'confirmed: ok' in items_table(model, ov, its, 'p'), 'items table')
    # differences against a baseline
    ag = 'zza_env_h.zza_agent_h'
    df = {'uvc zza: comp %s.zza_monitor_h : zza_monitor' % ag: ('ok', 'planned P5'),
          'uvc zza: comp %s.zza_monitor_h : old_monitor' % ag: ('gone', ''),
          'uvc zza: port %s.zza_scoreboard_h.zza_scoreboard_main_ap x' % ag: ('new', 'UNPLANNED'),
          'uvc zza: connect %s: zza_monitor_h.frame_collected_port -> coverage_ap' % ag: ('new', 'UNPLANNED'),
          'uvc zza: comp %s.gone_h : zza_gone' % ag: ('gone', ''), 'uvc zza: comp %s.gone_h.sub_h : zza_sub' % ag: ('gone', ''),
          'system: create rm_h : top_rm': ('ok', 'accepted')}
    if u:
        v = view_uvc(model, 'zza', [], ov, its, 'none', df)
        need('+ planned P5 (was old_monitor)' in v and '! imp zza_scoreboard_main_ap' in v
             and '! frame_collected_port -> coverage_ap' in v, 'differences marked in the UVC view')
        need('-3 removed (gone_h)' in v and v.count('gone_h') == 1, 'removed parts named, not drawn')
    v = view_level(model, s, ov, its, 'none', df, 'data')
    need('level vs baseline: +1' in v and '-3 removed (gone_h)' in v and '+ planned P5 (was old_monitor)' in v,
         'differences in the level view')
    need('vs baseline' not in view_level(model, s, ov, its, part='data'), 'no difference line without a comparison')
    need([is_stimulus(x) for x in ('blk_a: create seq : a_x_block_seq', 'system: create v : top_vseq',
                                   'blk_a: create s : a_sequencer', 'system: create r : a_seqr', 'uvc a: comp x : a_seq')]
         == [True, True, False, False, False], 'sequence creates are no structure')
    for bad in ({'planned': {'nomod': ['x']}}, {'planned': {'_test:nolvl': ['x']}}, {'checks': {'nomod': []}},
                {'planned': {'zza': [{'class': 'c', 'under': 'nothere'}]}}, {'checks': {'zza': [['F', 'nothere', 'x']]}},
                {'checks': {'zza': [['F', 'monitor']]}}):
        need(len(check_overlay(model, bad, with_ids(overlay_items(bad.get('planned', {})), 'P'))[0]) == 1,
             'overlay error reported: %s' % bad)
    try:
        with_ids([{'id': 'A'}, {'id': 'A'}], 'P')
        need(False, 'duplicate item id refused')
    except ValueError:
        pass
    return probs


# ---------------------------------------------------------------------- main
def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('-c', '--config', help='config JSON (draft or project); generated into a scratch tree')
    ap.add_argument('--tree', help='read an existing verify/ tree instead of generating')
    ap.add_argument('--overlay', help='overlay JSON (planned items, checks, DUT ports)')
    ap.add_argument('-o', '--out', help='output directory for the model, .dot and .svg files')
    ap.add_argument('--prefix', default='env_structure')
    ap.add_argument('--title', default='')
    ap.add_argument('--renderer', choices=('auto', 'dot', 'builtin'), default='auto')
    ap.add_argument('--detail', choices=('none', 'plan'), default='none',
                    help='none (default): the structure plus a count of the planned items; plan: also the planned '
                         'components / connections and the check anchors')
    ap.add_argument('--text', action='store_true', help='print the structure as text')
    ap.add_argument('--keep-work', action='store_true', help='keep the scratch tree under sim/envdiag_work/')
    ap.add_argument('--selftest', action='store_true')
    ap.add_argument('--freeze', metavar='DIR', help='write the structure baseline of -c <config> into DIR')
    ap.add_argument('--note', help='--freeze: the user confirmation recorded in BASELINE.md / CHANGELOG.md')
    ap.add_argument('--rebaseline', action='store_true', help='--freeze over an existing baseline (user-approved)')
    ap.add_argument('--compare', metavar='DIR', help='compare --tree (default: this verify/) against the baseline DIR')
    ap.add_argument('--log', metavar='CHECKPOINT', help='--compare: append the result to CHANGELOG.md')
    ap.add_argument('--scope', metavar='MOD', help='--compare: report only the facts and planned items of one module')
    ap.add_argument('--strict', action='store_true',
                    help='--compare: exit 3 on open items (planned not found, unplanned additions, manual checks)')
    a = ap.parse_args()
    if a.freeze or a.compare:
        try:
            if a.freeze:
                if not a.config:
                    ap.error('--freeze needs -c <config>')
                with open(a.config, encoding='utf-8') as f:
                    fl, log = freeze(json.load(f), a.freeze, a.note, a.overlay, a.title, a.renderer, a.rebaseline,
                                     a.detail)
                print('baseline frozen: %s (%d facts) - logged in %s' % (a.freeze, len(fl), log))
                sys.exit(0)
            report, code = compare(a.compare, a.tree or VERIFY_DIR, a.out, a.title, a.renderer, a.log,
                                   a.scope, a.strict, a.detail)
            print(report)
            sys.exit(code)
        except (RuntimeError, ValueError, OSError) as e:
            print('ERROR: %s' % e, file=sys.stderr)
            sys.exit(1)
    if a.selftest:
        try:
            probs = selftest()
        except Exception as e:      # noqa: BLE001 - report any failure as a selftest failure
            probs = ['%s: %s' % (type(e).__name__, e)]
        print('envdiag selftest: %s' % ('OK' if not probs else 'FAIL'))
        for p in probs:
            print('  - ' + p)
        sys.exit(1 if probs else 0)
    if not a.config and not a.tree:
        ap.error('give -c <config> or --tree <verify-dir>')
    cfg = None
    if a.config:
        with open(a.config, encoding='utf-8') as f:
            cfg = json.load(f)
    try:
        model, cfg = build_model(cfg, a.tree, a.keep_work)
    except (RuntimeError, ValueError, OSError) as e:
        print('ERROR: %s' % e, file=sys.stderr)
        sys.exit(1)
    ov, ov_dir = {}, os.getcwd()
    if a.overlay:
        with open(a.overlay, encoding='utf-8') as f:
            ov = json.load(f)
        ov_dir = os.path.dirname(os.path.abspath(a.overlay))
        try:
            errs, notes = check_overlay(model, ov, with_ids(overlay_items(ov.get('planned', {})), 'P'))
        except ValueError as e:
            print('ERROR: %s' % e, file=sys.stderr)
            sys.exit(1)
        warn(errs)
        warn(notes, 'note')
    if a.text:
        print(text_view(model, a.title))
    if a.out:
        os.makedirs(a.out, exist_ok=True)
        with open(os.path.join(a.out, '%s_model.json' % a.prefix), 'w', encoding='utf-8', newline='\n') as f:
            json.dump(model, f, indent=1, sort_keys=True)
        try:
            written, used_dot = write_views(model, ov, cfg, a.out, a.prefix, a.renderer, a.title, ov_dir,
                                            a.detail)
        except RuntimeError as e:
            print('ERROR: %s' % e, file=sys.stderr)
            sys.exit(1)
        if not used_dot:
            print('note: Graphviz dot not found (ENVDIAG_DOT / PATH) - wrote the .dot sources and %s'
                  % ('the built-in overview SVGs' if a.renderer != 'dot' else 'no SVG'))
        for p in written:
            if p.endswith('.svg'):
                print('svg: ' + p)


if __name__ == '__main__':
    main()
