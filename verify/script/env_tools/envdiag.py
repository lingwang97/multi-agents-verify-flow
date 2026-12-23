#!/usr/bin/env python3
"""envdiag.py - UVM env structure diagrams derived from the generated code.

The structure is never hand-modelled: envdiag runs `gen_uvm_env.py --guvc` for a
config into a scratch tree (or reads an existing verify/ tree), extracts what the
SystemVerilog really builds (type_id::create with the UVM_ACTIVE condition,
.connect(), m_sequencer aliases, config_db keys, drv_is_active, RAL
set_sequencer, interface instances) into a model JSON, and renders it per level
and per relation - one view per relation, so lines do not cross between views.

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
  <p>_<lvl>.svg (+ .dot)         level overview: test, member envs + roles, vseqr, RAL, interfaces, DUT
  <p>_uvc_<mod>.svg (+ .dot)     UVC internals (template-exact); modules with the same shape share one view
  <p>_regpath_<lvl>.svg (+ .dot) register access path - only where the code wires a RAL frontdoor
  <p>_dut_<lvl>.svg (+ .dot)     DUT boundary by interface - only with overlay ports for that level

Renderer: Graphviz dot is the default (`ENVDIAG_DOT` overrides the binary, else
`dot` on PATH). `auto` falls back to the built-in config_view SVGs when dot is
missing (overview per level only); the .dot sources and the model are always written.

Overlay JSON (all keys optional; spec2json writes one per proposal):
  {"planned":   {"<mod>|_test|_test:<lvl>": ["hand-built item"]}, # dashed orange boxes; _test = every level
   "checks":    {"<mod>": [["<vplan id>", "<inst>", "what"]]}, # notes on UVC components
   "dut":       {"<lvl>": "DUT name"},
   "regpath":   {"<lvl>": {"pin_in": "...", "pin_out": "...", "notes": ["..."]}},
   "ports":     {"<lvl>": "<ports.tsv: name<TAB>width<TAB>I|O>"},  # path relative to the overlay; --freeze copies it into <baseline>/ports/
   "port_groups": {"<lvl>": {"<if group>": "<regex on port name>"}}}
A planned item is free text (manual check in --compare) or structured, the
plan.json schema below (mod/level come from the overlay key when omitted).

docs/structure/plan.json (planned items added after the freeze; dev_agent / spec2json):
  {"planned": [
    {"id": "P1", "mod": "<mod>", "class": "<class>", "inst": "<inst>", "under": "<inst>", "desc": "..."},
    {"id": "P2", "mod": "<mod>", "connect": ["<src>", "<dst>"], "desc": "..."},
    {"id": "P3", "level": "<lvl>", "class": "<class>", "inst": "<inst>", "desc": "..."}]}
  component item: "class" plus "mod" (a UVC component) or "level" (a component the test / top env
  of that level creates); optional "inst" = its instance name, "under" = an instance anywhere above
  it (needs "mod"). connection item: "connect" (the two ports as written in .connect()) plus "mod".
  One item is a component or a connection, never both; an item with "desc" only is a manual check.
  "feature" (feature-point id) is free. A wrong key or shape is an error (exit 1). Found when the
  component / connect exists; additions under a found component belong to its item.
docs/structure/accepted.json (user decisions, written by the leader):
  {"accepted": [{"fact": "<fact line, trailing * = prefix>", "change": "removed|added",
                 "reason": "<user decision, date>"}]}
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
import time

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
VERIFY_DIR = os.path.dirname(os.path.dirname(SCRIPT_DIR))      # verify/script/env_tools -> verify
REPO_DIR = os.path.dirname(VERIFY_DIR)
sys.path.insert(0, SCRIPT_DIR)

# ----------------------------------------------------------------- extraction
RE_CLASS = re.compile(r'^\s*class\s+(\w+)\s+extends\s+([\w:]+(?:\s*#\s*\([^)]*\))?)\s*;')
RE_APORT = re.compile(r'^\s*(uvm_analysis_(?:port|export|imp\w*))\s*#\s*\(([^)]*)\)\s*(\w+)\s*;')
RE_CREATE = re.compile(r'^\s*(\w+)\s*=\s*([\w:]+)::type_id::create\(')
RE_CONNECT = re.compile(r'^\s*([\w\.]+)\.connect\(\s*([\w\.]+)\s*\)')
RE_ALIAS = re.compile(r'^\s*(\w+)\s*=\s*(\w+)\.(\w+)\s*;')
RE_CFGGET = re.compile(r'uvm_config_db\s*#\s*\((.*?)\)\s*::\s*get\s*\([^"]*"[^"]*"\s*,\s*"(\w+)"')
RE_CFGSET = re.compile(r'uvm_config_db\s*#\s*\((.*?)\)\s*::\s*set\s*\([^"]*"[^"]*"\s*,\s*"(\w+)"')
RE_ACTIVE = re.compile(r'if\s*\(\s*(?:\w+\.)?is_active\s*==\s*UVM_ACTIVE\s*\)')
RE_DRVACT = re.compile(r'^\s*(\w+)_env_h\.drv_is_active\s*=\s*(UVM_\w+)')
RE_SETSEQR = re.compile(r'(\w+)\.default_map\.set_sequencer\(\s*([\w\.]+)\s*,\s*(\w+)\s*\)')
RE_IFINST = re.compile(r'^\s*(\w+_if)\s+(\w+)\s*\(\s*\)\s*;')
RE_INCLUDE = re.compile(r'`include\s+"([\w\.]+)"')


def _read(path):
    try:
        with open(path, encoding='utf-8', errors='replace') as f:
            return f.read()
    except OSError:
        return ''


def parse_sv(path):
    """Classes of one file: extends, analysis ports, creates (with the UVM_ACTIVE condition),
    connects, aliases, config_db gets/sets. Line-based: the generator templates put one
    statement per line; hand code in other shapes is not seen (said in every view)."""
    classes, cur = {}, None
    block, nxt = False, False   # inside "if(is_active == UVM_ACTIVE) begin...end" / next statement only
    for ln, line in enumerate(_read(path).splitlines(), 1):
        code = line.split('//', 1)[0]
        m = RE_CLASS.match(code)
        if m:
            cur = classes.setdefault(m.group(1), dict(extends=m.group(2).strip(), file=os.path.basename(path),
                                                      ports={}, creates=[], connects=[], aliases=[],
                                                      gets=[], sets=[]))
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
            cur['ports'][m.group(3)] = dict(kind=m.group(1), item=m.group(2).split(',')[0].strip())
        m = RE_CREATE.match(code)
        if m:
            cur['creates'].append(dict(inst=m.group(1), type=m.group(2).split('::')[-1], cond=cond, line=ln))
        m = RE_CONNECT.match(code)
        if m:
            cur['connects'].append(dict(src=m.group(1), dst=m.group(2), cond=cond, line=ln))
        m = RE_ALIAS.match(code)
        if m and 'type_id' not in code:
            cur['aliases'].append(dict(lhs=m.group(1), obj=m.group(2), field=m.group(3), cond=cond, line=ln))
        for g in RE_CFGGET.finditer(code):
            cur['gets'].append(dict(type=g.group(1).strip(), key=g.group(2)))
        for s in RE_CFGSET.finditer(code):
            cur['sets'].append(dict(type=s.group(1).strip(), key=s.group(2)))
    return classes


def extract_uvc(tree, mod):
    classes = {}
    for f in sorted(glob.glob(os.path.join(tree, 'uvc', mod, '*', '*.sv'))):
        classes.update(parse_sv(f))

    def build(cls, inst, depth=0):
        c = classes.get(cls, {})
        node = dict(inst=inst, type=cls, extends=c.get('extends', ''), ports=c.get('ports', {}),
                    gets=sorted({g['key'] for g in c.get('gets', [])}), children=[],
                    connects=c.get('connects', []), aliases=c.get('aliases', []), cond=False)
        if depth < 4:
            for cr in c.get('creates', []):
                base = classes.get(cr['type'], {}).get('extends', '').split('#')[0].strip()
                if cr['type'] in classes and base not in ('uvm_sequence_item', 'uvm_object'):
                    ch = build(cr['type'], cr['inst'], depth + 1)
                    ch['cond'] = cr['cond']
                    node['children'].append(ch)
        return node

    adapters = sorted(n for n, c in classes.items() if c['extends'].startswith('uvm_reg_adapter'))
    return dict(name=mod, env=build(mod + '_env', mod + '_env_h'), adapters=adapters,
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


def extract_level(tree, kind, name, test_files, tb_file, modules):
    """One verification level: who is built, who drives, RAL wiring, interfaces."""
    src = '\n'.join(_read(f) for f in test_files)
    creates = []
    for f in test_files:
        for c in parse_sv(f).values():
            creates += c['creates']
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
    tbsrc = _with_includes(tree, tb_file) if tb_file else ''
    ifs = [dict(type=m.group(1), inst=m.group(2), mod=m.group(1)[:-3])
           for m in map(RE_IFINST.match, tbsrc.splitlines()) if m]
    vif_sets = sorted({m.group(2) for m in RE_CFGSET.finditer(tbsrc)})
    if_conn = sorted({i[:-3] for i in RE_INCLUDE.findall(tbsrc) if re.match(r'\w+_if_conn\w*\.sv$', i)})
    return dict(kind=kind, name=name, test=[os.path.basename(f) for f in test_files],
                tb_top=os.path.basename(tb_file) if tb_file else None,
                members=members, drive={m: drive.get(m, 'UVM_PASSIVE') for m in members},
                ral_model=ral_model, ral=ral, adapters=adapters, vseqr=vseqr,
                interfaces=ifs, vif_sets=vif_sets, if_conn=if_conn,
                creates=sorted({(c['inst'], c['type']) for c in creates}))


def extract(tree, cfg):
    from gen_uvm_env import subsystem_facts
    mods = [str(m['name']).lower() for m in cfg.get('modules', [])]
    pid = cfg.get('project_name', 'chip')
    T = lambda *p: os.path.join(tree, *p)
    levels = []
    if mods:
        lv = extract_level(tree, 'system', pid, [T('test', 'base_test.sv'), T('env', 'top_env.sv')],
                           T('tb_top', 'tb_top', 'tb_top_%s.sv' % pid), mods)
        lv['id'] = 'system'
        levels.append(lv)
    for s in subsystem_facts(cfg):
        ss = s['name']
        lv = extract_level(tree, 'subsys', ss, [T('test', '%s_subsys_base_test.sv' % ss)],
                           T('tb_top', 'tb_top', 'tb_top_%s.sv' % ss), mods)
        lv['id'] = 'subsys_' + ss
        lv['desc'] = s.get('desc', '')
        levels.append(lv)
    for m in cfg.get('modules', []):
        n = str(m['name']).lower()
        if m.get('has_tb_top'):
            lv = extract_level(tree, 'block', n, [T('test', '%s_block_base_test.sv' % n)],
                               T('tb_top', 'tb_top', 'tb_top_%s.sv' % n), mods)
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
         grey='#64748b', miss='#fee2e2', miss_b='#b91c1c')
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


def nid(s):
    return re.sub(r'\W', '_', s)


def hdr(title, sub, rankdir='TB'):
    return ['digraph G {',
            '  graph [rankdir=%s, fontname="%s", fontsize=12, newrank=true, compound=true, nodesep=0.35, '
            'ranksep=0.55, labelloc=t, labeljust=l, pad=0.3, label=<<b><font point-size="18">%s</font></b><br/>'
            '<font point-size="11" color="%s">%s</font>>];' % (rankdir, FONT, esc(title), C['grey'], esc(sub)),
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


RAL_TEXT = {'missing': 'frontdoor NOT wired: member adapters exist, but no adapter / set_sequencer here '
                       '(system level: config ral_frontdoor is empty) - backdoor / hdl_path only',
            'n/a': 'no member has an adapter (config adapter_type empty): backdoor / hdl_path only'}


def view_overview(model, L, ov):
    out = hdr('%s - environment overview' % level_title(L),
              '%s | test %s | %s' % (L['tb_top'] or '-', ', '.join(L['test']), NOTE_SHAPE))
    out.append('  subgraph cluster_tb { label=<<b>tb top</b> %s>; style="rounded"; color="%s";'
               % (esc(L['tb_top'] or ''), C['dut_b']))
    out.append('    subgraph cluster_test { label=<<b>uvm_test</b> %s>; style="rounded,filled"; fillcolor="#f8fafc"; '
               'color="%s";' % (esc(', '.join(L['test'])), C['gen_b']))
    for mod in L['members']:
        u = model['uvcs'].get(mod)
        if not u:
            continue
        ak, ek = _kids(u, mod)
        role = 'active - drives' if L['drive'].get(mod) == 'UVM_ACTIVE' else 'passive - monitor only'
        prow = ''.join('<tr><td bgcolor="%s" align="left"><font point-size="9">%s</font></td></tr>' % (C['plan'], esc(plan_label(p)))
                       for p in ov.get('planned', {}).get(mod, []))
        out.append('      env_%s [shape=plaintext, style="", label=<<table border="1" cellborder="0" cellspacing="0" '
                   'cellpadding="3" color="%s" bgcolor="%s"><tr><td><b>%s_env</b></td></tr>'
                   '<tr><td><font point-size="9">drv_is_active = %s (%s)</font></td></tr>'
                   '<tr><td><font point-size="9">agent: %s</font></td></tr>'
                   '<tr><td><font point-size="9">env: %s</font></td></tr>%s</table>>];'
                   % (nid(mod), C['gen_b'], C['gen'], esc(mod), L['drive'].get(mod), role,
                      esc(' '.join(ak)), esc(' '.join(ek)), prow))
    if L['vseqr']:
        out.append('      vseqr [label=<<b>%s</b><br/><font point-size="9">-&gt; %s</font>>, fillcolor="%s", color="%s"];'
                   % (esc(L['vseqr']), esc(', '.join(m + '_seqr' for m in L['members'])), C['gen'], C['gen_b']))
    pl = ov.get('planned', {})
    for i, p in enumerate(pl.get('_test', []) + pl.get('_test:' + L['id'], [])):
        out.append('      plan_%d [label="%s", fillcolor="%s", color="%s", style="rounded,filled,dashed"];'
                   % (i, esc(plan_label(p)), C['plan'], C['plan_b']))
    if L['ral_model']:
        if L['ral']:
            out.append('      ral [label=<<b>RAL</b> %s>, fillcolor="%s", color="%s"];'
                       % (esc(L['ral_model']), C['ral'], C['ral_b']))
            for r in L['ral']:
                out.append('      ad_%s [label=<%s<br/><font point-size="9">frontdoor via %s</font>>, fillcolor="%s", '
                           'color="%s"];' % (nid(r['adapter']), esc(r['adapter']), esc(r['seqr']), C['ral'], C['ral_b']))
        else:
            st = ral_state(model, L)
            out.append('      ral [label=<<b>RAL</b> %s<br/><font point-size="9">%s</font>>, fillcolor="%s", color="%s"];'
                       % (esc(L['ral_model']), esc(RAL_TEXT[st]), C['miss'] if st == 'missing' else C['ral'],
                          C['miss_b'] if st == 'missing' else C['ral_b']))
    out.append('    }')
    ifmods = [i for i in L['interfaces'] if i['mod'] in L['members']]
    if ifmods:
        out.append('    { rank=same; %s }' % ' '.join('if_%s' % nid(i['mod']) for i in ifmods))
    for i in ifmods:
        key = i['mod'] + '_vif'
        out.append('    if_%s [label=<%s<br/><font point-size="9">%s%s</font>>, fillcolor="%s", color="%s"];'
                   % (nid(i['mod']), esc(i['type']), esc(i['inst']),
                      esc(' -> config_db "%s"' % key) if key in L['vif_sets'] else '', C['ifc'], C['ifc_b']))
    dut = ov.get('dut', {}).get(L['id'], '')
    out.append('    dut [label=<<b>DUT %s</b><br/><font point-size="9">instance + %d x intf/&lt;mod&gt;_if_conn.sv: '
               'hand work</font>>, fillcolor="%s", color="%s", width=6];'
               % (esc(dut), len([c for c in L['if_conn'] if not c.endswith('gpls')]), C['dut'], C['dut_b']))
    out.append('  }')
    for i in ifmods:
        act = L['drive'].get(i['mod']) == 'UVM_ACTIVE'
        out.append('  env_%s -> if_%s [label="vif", dir=%s];' % (nid(i['mod']), nid(i['mod']), 'both' if act else 'back'))
        out.append('  if_%s -> dut [dir=%s, color="%s"];' % (nid(i['mod']), 'both' if act else 'back', C['ifc_b']))
    if L['vseqr']:
        for m in L['members']:
            out.append('  vseqr -> env_%s [style=dotted, arrowhead=none];' % nid(m))
    for r in L['ral']:
        out.append('  ral -> ad_%s [color="%s"]; ad_%s -> env_%s [color="%s", label="set_sequencer", style=dashed];'
                   % (nid(r['adapter']), C['ral_b'], nid(r['adapter']), nid(r['host']), C['ral_b']))
    out += legend(STD_LEGEND) + ['}']
    return '\n'.join(out)


def uvc_signature(u, mod):
    def sig(n):
        return (n['type'].replace(mod, '<m>'), n['inst'].replace(mod, '<m>'), bool(n.get('cond')),
                tuple(p.replace(mod, '<m>') for p in sorted(n['ports'])),
                tuple((c['src'].replace(mod, '<m>'), c['dst'].replace(mod, '<m>'), c['cond']) for c in n['connects']),
                tuple(sig(k) for k in n['children']))
    return (sig(u['env']), tuple(a.replace(mod, '<m>') for a in u['adapters']))


def view_uvc(model, mod, same, ov):
    u = model['uvcs'][mod]
    sub = 'files: uvc/%s/ (%d) | * = created only when is_active == UVM_ACTIVE' % (mod, len(u['files']))
    if same:
        sub += ' | same shape: ' + ', '.join(same)
    out = hdr('UVC %s - internal structure (template-exact)' % mod, sub, 'LR')
    paths = {}

    def emit(node, path, indent):
        if node['children']:
            out.append('%ssubgraph cluster_%s { label=<<b>%s</b>  <font point-size="9">%s : %s</font>>; '
                       'style="rounded,filled"; fillcolor="%s"; color="%s";'
                       % (indent, nid(path), esc(node['inst']), esc(node['type']), esc(node['extends']),
                          '#eff6ff' if node['type'].endswith('_env') else '#ffffff', C['gen_b']))
            if node['ports']:
                out.append('%s  %s [label=<<font point-size="8">%s</font>>, shape=cds, fillcolor="%s", color="%s"];'
                           % (indent, nid(path), esc(', '.join(sorted(node['ports']))), C['gen'], C['gen_b']))
            else:
                out.append('%s  %s [label="", shape=point, width=0.01, style=invis];' % (indent, nid(path)))
            for k in node['children']:
                emit(k, path + '.' + k['inst'], indent + '  ')
            out.append('%s}' % indent)
        else:
            ports = ''.join('<tr><td align="left"><font point-size="8">%s %s</font></td></tr>'
                            % ('imp' if 'imp' in v['kind'] else 'ap', esc(p)) for p, v in sorted(node['ports'].items()))
            gets = ', '.join(node['gets'])
            out.append('%s%s [shape=plaintext, style="", label=<<table border="1" cellborder="0" cellspacing="0" '
                       'cellpadding="2" color="%s" bgcolor="%s" style="%s"><tr><td><b>%s%s</b></td></tr>'
                       '<tr><td><font point-size="8">%s</font></td></tr>%s%s</table>>];'
                       % (indent, nid(path), C['gen_b'], C['gen'], 'dashed' if node.get('cond') else 'rounded',
                          esc(node['inst']), '*' if node.get('cond') else '', esc(node['type']), ports,
                          ('<tr><td><font point-size="8" color="%s">config_db: %s</font></td></tr>' % (C['grey'], esc(gets)))
                          if gets else ''))
        paths[node['inst']] = path

    emit(u['env'], u['env']['inst'], '  ')

    def walk(node, path):
        for c in node['connects']:
            def res(expr):
                parts = expr.split('.')
                if len(parts) > 1 and any(k['inst'] == parts[0] for k in node['children']):
                    return nid(path + '.' + parts[0]), parts[-1]
                return nid(path), parts[-1]
            (sn, sp), (dn, dp) = res(c['src']), res(c['dst'])
            out.append('  %s -> %s [label="%s -> %s", style=%s, color="%s"];'
                       % (sn, dn, esc(sp), esc(dp), 'dashed' if c['cond'] else 'solid', C['gen_b']))
        for a in node['aliases']:
            if a['field'] == 'm_sequencer':
                out.append('  %s -> %s [label="%s = %s.m_sequencer (active)", style=dotted, color="%s", dir=none];'
                           % (nid(path + '.' + a['lhs']), nid(path + '.' + a['obj'] + '.m_sequencer'),
                              esc(a['lhs']), esc(a['obj']), C['grey']))
        for k in node['children']:
            walk(k, path + '.' + k['inst'])
    walk(u['env'], u['env']['inst'])

    for i, (cid, where, what) in enumerate(ov.get('checks', {}).get(mod, [])):
        out.append('  chk_%d [label=<<b>%s</b>%s>, fillcolor="%s", color="%s", shape=note];'
                   % (i, esc(cid), small(what), C['chk'], C['chk_b']))
        if where in paths:
            out.append('  chk_%d -> %s [style=dotted, arrowhead=none, color="%s"];' % (i, nid(paths[where]), C['chk_b']))
    for i, p in enumerate(ov.get('planned', {}).get(mod, [])):
        out.append('  plan_%d [label="%s", fillcolor="%s", color="%s", style="rounded,filled,dashed"];'
                   % (i, esc(plan_label(p)), C['plan'], C['plan_b']))
    for i, a in enumerate(u['adapters']):
        out.append('  adp_%d [label=<%s<br/><font point-size="8">uvm_reg_adapter: reg2bus/bus2reg stub</font>>, '
                   'fillcolor="%s", color="%s"];' % (i, esc(a), C['ral'], C['ral_b']))
    out += legend(STD_LEGEND[:3] + STD_LEGEND[4:5]) + ['}']
    return '\n'.join(out)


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
                      + '  (env/<type>.sv: generated once, hand-filled)')
        ifs = [i for i in L['interfaces'] if i['mod'] in L['members']]
        if ifs:
            L_.append('  if      ' + ', '.join('%s %s%s' % (i['type'], i['inst'], ' (vif set)' if i['mod'] + '_vif'
                                                            in L['vif_sets'] else '') for i in ifs))
        L_.append('  DUT     hand work: instance + %d if_conn file(s)' % len([c for c in L['if_conn']
                                                                            if not c.endswith('gpls')]))
    return '\n'.join(L_)


# -------------------------------------------------------------------- output
def find_dot():
    d = os.environ.get('ENVDIAG_DOT') or shutil.which('dot')
    return d if d and (os.path.isfile(d) or shutil.which(d)) else None


def write_views(model, ov, cfg, outdir, prefix, renderer, title, ov_dir):
    os.makedirs(outdir, exist_ok=True)
    dot_bin = find_dot() if renderer in ('auto', 'dot') else None
    if renderer == 'dot' and not dot_bin:
        raise RuntimeError('renderer dot: no Graphviz dot found (set ENVDIAG_DOT or put dot on PATH)')
    srcs = []
    for L in model['levels']:
        srcs.append(('%s_%s' % (prefix, L['id']), view_overview(model, L, ov)))
        if L['ral']:
            srcs.append(('%s_regpath_%s' % (prefix, L['id']), view_regpath(model, L, ov)))
        pf = ov.get('ports', {}).get(L['id'])
        if pf:
            ports = load_ports(pf if os.path.isabs(pf) else os.path.join(ov_dir, pf))
            if ports:
                srcs.append(('%s_dut_%s' % (prefix, L['id']), view_dut(L, ov, ports)))
    groups = {}
    for m in sorted(model['uvcs']):
        groups.setdefault(uvc_signature(model['uvcs'][m], m), []).append(m)
    for mods in sorted(groups.values()):
        srcs.append(('%s_uvc_%s' % (prefix, mods[0]), view_uvc(model, mods[0], mods[1:], ov)))
    written = []
    for name, src in srcs:
        dp = os.path.join(outdir, name + '.dot')
        with open(dp, 'w', encoding='utf-8', newline='\n') as f:
            f.write(src + '\n')
        written.append(dp)
        if dot_bin:
            sp = os.path.join(outdir, name + '.svg')
            r = subprocess.run([dot_bin, '-Tsvg', dp, '-o', sp], stdout=subprocess.PIPE, stderr=subprocess.PIPE, universal_newlines=True)  # 3.6-safe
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
    for mod, u in sorted(model['uvcs'].items()):
        p = 'uvc %s:' % mod
        out += ['%s adapter %s' % (p, a) for a in u['adapters']]

        def walk(n, path):
            out.append('%s comp %s : %s%s' % (p, path, n['type'], ' (active only)' if n.get('cond') else ''))
            out.extend('%s port %s.%s %s' % (p, path, k, v['kind']) for k, v in sorted(n['ports'].items()))
            out.extend('%s cfg_get %s %s' % (p, path, k) for k in n['gets'])
            out.extend('%s connect %s: %s -> %s%s' % (p, path, c['src'], c['dst'], ' (active only)' if c['cond'] else '')
                       for c in n['connects'])
            out.extend('%s alias %s: %s = %s.%s' % (p, path, a['lhs'], a['obj'], a['field'])
                       for a in n['aliases'] if a['field'] == 'm_sequencer')
            for k in n['children']:
                walk(k, path + '.' + k['inst'])
        walk(u['env'], u['env']['inst'])
    return sorted(set(out))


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


def freeze(cfg, bdir, note, overlay_path, title, renderer, rebaseline):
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
        overlay_items(ov.get('planned', {}))            # schema errors stop the freeze
        for lvl, pf in sorted(ov.get('ports', {}).items()):
            if not os.path.isfile(pf if os.path.isabs(pf) else os.path.join(src_dir, pf)):
                raise ValueError('overlay ports[%s]: %s not found (paths are relative to the overlay)' % (lvl, pf))
    stamp = time.strftime('%Y_%m_%d_%H_%M_%S')
    model, full = build_model(cfg)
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
    written, used_dot = write_views(model, ov, full, bdir, 'env_structure', renderer, title, ov_dir)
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
            if not it.get('mod'):
                probs.append('%s: "connect" needs "mod"' % name)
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
    or {"id", "mod", "connect": ["<src>", "<dst>"]} (a connection, as written in .connect()).
    A schema error raises ValueError."""
    root = os.path.dirname(os.path.abspath(bdir))
    path = os.path.join(root, 'plan.json')
    plan = _load_json(path, {'planned': []})
    if not isinstance(plan, dict) or 'planned' not in plan:
        raise ValueError('%s: must be an object with a "planned" list' % path)
    items = list(check_planned(plan['planned'], path))
    items += overlay_items(_load_json(os.path.join(bdir, 'overlay.json'), {}).get('planned', {}))
    return [({'desc': it} if isinstance(it, str) else it) for it in items]


def _match_planned(item, cur):
    """Facts that implement a structured item -> (matched facts, prefixes owned by it)."""
    if not (item.get('class') or item.get('connect')):
        return None, []
    hits, owned = [], []
    if item.get('connect') and item.get('mod'):
        src, dst = item['connect'][:2]
        for f in cur:
            m = re.match(r'^uvc %s: connect (\S+): (\S+) -> (\S+?)( \(active only\))?$' % re.escape(item['mod']), f)
            if m and m.group(2) == src and m.group(3) == dst:
                hits.append(f)
        return hits, [('fact', f) for f in hits]
    for f in cur:
        if item.get('mod'):
            m = re.match(r'^uvc %s: comp (\S+) : (\w+)' % re.escape(item['mod']), f)
        else:
            lvl = r'\w+' if item.get('level') == '*' else re.escape(item.get('level', ''))
            m = re.match(r'^%s: create (\w+) : (\w+)$' % lvl, f)
        if not m or m.group(2) != item['class']:
            continue
        path = m.group(1)
        if item.get('inst') and path.split('.')[-1] != item['inst']:
            continue
        if item.get('under') and item['under'] not in path.split('.')[:-1]:
            continue
        hits.append(f)
        owned.append(('comp', item['mod'], path) if item.get('mod') else ('fact', f))
    return hits, owned


def _owns(owner, fact):
    """True when an added fact belongs to a planned item: the fact itself, or for a component
    every fact under its path plus the connections whose src/dst name its instance."""
    if owner[0] == 'fact':
        return fact == owner[1]
    _, mod, path = owner
    pre = 'uvc %s: ' % mod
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


def compare(bdir, tree, out, title, renderer, log_name, scope=None, strict=False):
    """Compare the real tree against the baseline. Returns (report text, exit code):
    0 OK, 2 DRIFT (unaccepted removed/changed baseline facts or a changed config),
    3 open items with --strict (planned not found, unplanned additions, manual checks)."""
    miss = [n for n in BASELINE_FILES if not os.path.isfile(os.path.join(bdir, n))]
    if miss:
        raise ValueError('%s is not a structure baseline (missing %s)' % (bdir, ', '.join(miss)))
    root = os.path.dirname(os.path.abspath(bdir))
    meta = _read_meta(bdir)
    base = [l for l in _read(os.path.join(bdir, 'facts.txt')).splitlines() if l.strip()]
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
    items = [it for it in planned_items(bdir)
             if not scope or it.get('mod') == scope or scope in str(it.get('level', '')).split('_')]
    cls = {}
    found, missing, manual = [], [], []
    for it in items:
        hits, owned = _match_planned(it, cur)
        if hits is None:
            manual.append(it)
            continue
        (found if hits else missing).append(it)
        for f in added:
            if any(_owns(o, f) for o in owned):
                cls.setdefault(f, 'planned %s' % (it.get('id') or plan_label(it)))
    for f in added:
        if f not in cls:
            a = _is_accepted(f, 'added', acc)
            cls[f] = ('accepted (%s)' % a.get('reason', '')) if a else 'UNPLANNED'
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
    drift = bool(rem_open) or ch != meta.get('config sha256')
    open_items = bool(missing or unplanned or manual)
    state = 'DRIFT' if drift else ('OPEN ITEMS' if open_items else 'OK')
    R_ = ['STRUCTURE CHECK against %s (frozen %s)%s: %s' % (bdir, meta.get('frozen', '?'),
                                                             ' scope %s' % scope if scope else '', state),
          '  baseline facts %d, current %d | removed/changed %d (%d accepted) | added %d (%d unplanned) | '
          'planned items %d found, %d not found, %d manual'
          % (len(base), len(cur), len(removed), len(rem_acc), len(added), len(unplanned),
             len(found), len(missing), len(manual))]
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
        R_.append('  manual check (free-text planned items - confirm by reading the code):')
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
        ov = _load_json(os.path.join(bdir, 'overlay.json'), {})
        write_views(model, ov, cfg, out, 'env_structure', renderer, title, bdir)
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
    # planned items: every documented form matches, every wrong form is refused
    pf = ['uvc m: comp env.x.sb : m_sb', 'uvc m: comp env.y.sb : m_sb', 'uvc m: connect env: a.ap -> b.imp',
          'system: create rm_h : m_rm']
    for it, hits in (({'mod': 'm', 'class': 'm_sb', 'under': 'x'}, pf[:1]),
                     ({'mod': 'm', 'class': 'm_sb', 'inst': 'sb'}, pf[:2]),
                     ({'mod': 'm', 'connect': ['a.ap', 'b.imp']}, pf[2:3]),
                     ({'level': 'system', 'class': 'm_rm'}, pf[3:]), ({'level': '*', 'class': 'm_rm'}, pf[3:])):
        need(_match_planned(check_planned([it], 'selftest')[0], pf)[0] == hits, 'planned item match: %s' % it)
    for it in ({'mod': 'm', 'class': 'm_sb', 'parent': 'x'}, {'mod': 'm', 'connect': ['a.ap -> b.imp']},
               {'connect': ['a', 'b']}, {'mod': 'm', 'class': 'c', 'connect': ['a', 'b']}, {'class': 'c'},
               {'level': 'system', 'class': 'c', 'under': 'x'}, {'mod': 'm', 'inst': 'x'}, {'id': 'P1'}, 5):
        try:
            check_planned([it], 'selftest')
            need(False, 'planned item accepted against the schema: %s' % it)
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
                    fl, log = freeze(json.load(f), a.freeze, a.note, a.overlay, a.title, a.renderer, a.rebaseline)
                print('baseline frozen: %s (%d facts) - logged in %s' % (a.freeze, len(fl), log))
                sys.exit(0)
            report, code = compare(a.compare, a.tree or VERIFY_DIR, a.out, a.title, a.renderer, a.log,
                                   a.scope, a.strict)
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
    if a.text:
        print(text_view(model, a.title))
    if a.out:
        os.makedirs(a.out, exist_ok=True)
        with open(os.path.join(a.out, '%s_model.json' % a.prefix), 'w', encoding='utf-8', newline='\n') as f:
            json.dump(model, f, indent=1, sort_keys=True)
        try:
            written, used_dot = write_views(model, ov, cfg, a.out, a.prefix, a.renderer, a.title, ov_dir)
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
