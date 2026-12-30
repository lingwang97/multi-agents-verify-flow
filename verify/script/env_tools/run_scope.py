#!/usr/bin/env python3
"""run_scope - which cases have to run again after an edit.

wsim (at RTL) and wsim_oeda store in every invocation dir what each case was built from: scope.json, a
hash of every class, module, package and file the case reaches, and of its options. This script takes the
same picture of the present sources and compares, case by case, with the last finished result of the case.

  affected    something the case uses differs from its last result - the changed items are named
  no record   never run, or the last result has no scope.json: counts as affected
  unchanged   a rerun can only show another seed

A case reaches: the class in UVM_TESTNAME and the module tb_top, every class / module / interface / package
named in their text, and so on. Comments and white space do not count, neither does an edit that was taken
back; git and file times are not used. `ifdef branches are not evaluated, so the answer is on the safe side.

Not looked at: data files read at run time ($readmemh), the flow scripts, the tool versions, the UVM library.
Files over 3 MB (netlists) are compared as a whole, and count for every case that compiles them.

Usage (from verify/):
  python3 script/env_tools/run_scope.py                 # oEDA, every module: affected cases + commands
  python3 script/env_tools/run_scope.py -m <mod>        # one module (several: -m a,b)
  python3 script/env_tools/run_scope.py -m <mod> --vcs  # against the last VCS results at RTL
  ... --max 12                                          # cases of the first run when many are affected (default 8)
  python3 script/env_tools/run_scope.py --uses <class|module|file>   # the cases that use it; no results needed
  python3 script/env_tools/run_scope.py --snapshot <invocation dir> --cases a,b [--plusargs +A=1]   # called by the flows

The first run of many affected cases: the failing ones, then smoke cases, then the cases that differ most in
what they use. Exit 0, also when nothing has to run; 2 for an unknown module, case or name.
Python 3.6+, standard library only.
"""
import argparse
import hashlib
import json
import os
import re
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))          # verify/script/env_tools
REPO = os.path.normpath(os.path.join(HERE, '..', '..', '..'))
VERIFY = os.path.join(REPO, 'verify')
SIM = os.path.join(REPO, 'sim')
CWD = os.path.join(SIM, 'x', 'y')                          # the filelists are written for a dir three levels below the repo
LISTS = ('macro/rtl_define.f', 'filelist/ip_file_lst.f', 'filelist/include.f', 'filelist/lib_lst.f', 'filelist/rtl_file_lst.f')
BIG = 3 * 1024 * 1024
NAME = 'scope.json'
VERSION = 1

COMMENT = re.compile(r'("(?:\\.|[^"\\\n])*")|//[^\n]*|/\*.*?\*/', re.S)
CLASS = re.compile(r'^[ \t]*(?:(?:virtual|interface)[ \t]+)?class\s+(?:automatic\s+|static\s+)?(\w+)\b.*?\bendclass\b(?:\s*:\s*\w+)?', re.S | re.M)
DESIGN = re.compile(r'^[ \t]*(module|macromodule|interface|program)\s+(?!class\b)(?:automatic\s+|static\s+)?(\w+)\b.*?\bend(?:module|interface|program)\b(?:\s*:\s*\w+)?',
                    re.S | re.M)
PACKAGE = re.compile(r'^[ \t]*package\s+(?:automatic\s+|static\s+)?(\w+)\b.*?\bendpackage\b(?:\s*:\s*\w+)?', re.S | re.M)
# body of a method declared extern: belongs to its class
BODY = re.compile(r'^[ \t]*(?:virtual\s+|static\s+)?(function|task)\b[^;(]*?\b(\w+)\s*::\s*\w+\s*[;(].*?\bend\1\b(?:\s*:\s*[\w:]+)?', re.S | re.M)
INCLUDE = re.compile(r'^[ \t]*`include\s+"([^"]+)"[^\n]*', re.M)
WORD = re.compile(r'[A-Za-z_]\w*')
# file-level lines without a meaning of their own
EMPTY = re.compile(r'^\s*(?:`(?:ifn?def|elsif|else|endif|undef|timescale|default_nettype|resetall|celldefine|endcelldefine)\b.*|`define\s+\w+\s*|import\b[^;]*;\s*|;?\s*)$')


def read(path):
    try:
        with open(path, encoding='utf-8', errors='replace') as f:
            return f.read()
    except (OSError, IOError):
        return ''


def load(path):
    try:
        return json.loads(read(path) or '{}')
    except ValueError:
        return {}


def digest(text):
    return hashlib.md5(' '.join(text.split()).encode('utf-8', 'replace')).hexdigest()[:12]


def shown(path):
    return os.path.relpath(path, REPO).replace(os.sep, '/')


class Source:
    """One file: its named units {(kind, name): text}, the rest of the text, its includes"""
    def __init__(self, path):
        self.path, self.units, self.includes = path, {}, []
        try:
            st = os.stat(path)
        except OSError:
            st = None
        self.whole = st is not None and (st.st_size > BIG or not re.search(r'\.(sv|svh|v|vh|svi|vp|svp|inc)$', path, re.I))
        if self.whole:
            text = read(path) if st.st_size <= BIG else '%d %d' % (st.st_size, st.st_mtime_ns)
            self.rest, self.own = text, True
            return
        text = COMMENT.sub(lambda m: m.group(1) or ' ', read(path))
        self.includes = INCLUDE.findall(text)
        text = INCLUDE.sub('', text)

        def take(kind, name):
            def keep(m):
                key = (kind, m.group(name))
                self.units[key] = self.units.get(key, '') + '\n' + m.group(0)
                return '\n'
            return keep
        text = CLASS.sub(take('class', 1), text)
        text = BODY.sub(take('class', 2), text)
        text = DESIGN.sub(take('module', 2), text)
        text = PACKAGE.sub(take('package', 1), text)
        self.rest = text
        self.own = any(not EMPTY.match(l) for l in text.splitlines())       # macros, typedefs, bind, ... outside of every unit


class Level:
    """The sources behind one top filelist and what refers to what"""
    def __init__(self, filelist, sources):
        self.files, self.incdirs, self.seen, self.sources = [], [], set(), sources
        for f in LISTS:
            self.walk(os.path.join(VERIFY, 'tb_top', f), CWD)
        self.files.append(os.path.join(VERIFY, 'tb_top', 'macro', 'tb_define.sv'))
        self.files.append(os.path.join(VERIFY, 'utils', 'dpi_func.c'))
        self.found = os.path.isfile(filelist)
        self.walk(filelist, CWD)
        self.text, self.edges, self.roots, self.where = {}, {}, set(), {}
        self.link()

    def walk(self, path, base, own_dir=False):
        """A filelist, read the way wsim_oeda does: -f paths from the run dir or the list's dir, -F from the list's dir"""
        path = os.path.realpath(path)
        if path in self.seen or not os.path.isfile(path):
            return
        self.seen.add(path)
        here = os.path.dirname(path)

        def at(p):
            p = os.path.expandvars(p)
            if os.path.isabs(p):
                return os.path.normpath(p)
            a, b = os.path.normpath(os.path.join(CWD, p)), os.path.normpath(os.path.join(here, p))
            return b if own_dir or not os.path.exists(a) else a
        for line in read(path).splitlines():
            line = line.split('//')[0].strip()
            if not line or line.startswith('#'):
                continue
            if line[:3] in ('-f ', '-F '):
                self.walk(at(line[3:].strip()), here, line[1] == 'F')
            elif line.startswith('+incdir+'):
                self.incdirs += [at(d) for d in line[8:].strip().split('+') if d]
            elif line.startswith('-v '):
                self.files.append(at(line[3:].strip()))
            elif line.startswith('-y '):
                d = at(line[3:].strip())
                self.files += [os.path.join(d, f) for f in sorted(os.listdir(d)) if re.search(r'\.s?v$', f)] if os.path.isdir(d) else []
            elif line[0] not in '+-':
                self.files.append(at(line))

    def link(self):
        ral = os.path.join(VERIFY, 'ral') + os.sep
        self.dirs = list(dict.fromkeys(self.incdirs))
        todo, holder, own = [(f, None) for f in self.files], {}, {}
        texts = {}                                      # unit -> its text(s)
        while todo:
            path, parent = todo.pop(0)
            if path.startswith(ral):                    # written by the flow from the register table
                self.roots.add('register table')
                texts.setdefault('register table', [register_table()])
                self.where['register table'] = 'WSIM_REG_TABLE'
                continue
            if not os.path.isfile(path):
                continue
            if path not in self.sources:
                self.sources[path] = Source(path)
            src, top = self.sources[path], 'file ' + shown(path)
            if parent:
                holder.setdefault(top, set()).add(parent)
            if top in own:
                continue
            own[top] = src.own
            texts.setdefault(top, []).append(src.rest)
            self.where[top] = shown(path)
            names = ['%s %s' % k for k in src.units]
            for k, text in src.units.items():
                texts.setdefault('%s %s' % k, []).append(text)
                self.where['%s %s' % k] = shown(path)
                self.edges.setdefault('%s %s' % k, set()).add(top)
            packs = [n for n in names if n.startswith('package ')]
            self.edges.setdefault(top, set())
            if src.own and not parent:                  # compiled by itself: its macros and typedefs hold for all that follows
                self.roots.add(top)
            for inc in src.includes:
                hit = next((p for p in (os.path.normpath(os.path.join(d, inc)) for d in [os.path.dirname(path)] + self.dirs) if os.path.isfile(p)), None)
                if hit:
                    todo.append((hit, top))
                    self.edges.setdefault('includes ' + shown(hit), set()).update(packs)
        # an included file stands in the scope of the including one, and brings its macros along
        for top, parents in holder.items():
            self.edges[top] |= parents | self.edges.pop('includes ' + top[5:], set())
            if own[top]:
                for p in parents:
                    self.edges[p].add(top)
        for k in [k for k in self.edges if k.startswith('includes ')]:
            del self.edges[k]
        by_name = {}
        for u in texts:
            if u.split(' ')[0] in ('class', 'module', 'package'):
                by_name.setdefault(u.split(' ', 1)[1], []).append(u)
        self.by_name = by_name
        for u, ts in texts.items():
            self.text[u] = digest('\n'.join(sorted(ts)))
            e = self.edges.setdefault(u, set())
            for w in set(WORD.findall('\n'.join(ts))):
                e.update(by_name.get(w, ()))
            e.discard(u)
        self.roots.update(by_name.get('tb_top') or [u for u in texts if u.startswith('module ')])

    def reach(self, names):
        """{unit: hash} of all that the named classes, the top module and the roots lead to"""
        todo = list(self.roots) + [u for n in names for u in self.by_name.get(n, ())]
        got = set()
        while todo:
            u = todo.pop()
            if u not in got:
                got.add(u)
                todo.extend(self.edges.get(u, ()))
        return {u: self.text[u] for u in got if u in self.text}


def register_table():
    env = os.path.join(VERIFY, 'script', 'sflow', 'flow_env.sh')
    table = os.environ.get('WSIM_REG_TABLE')
    if table is None:
        try:
            table = subprocess.check_output(['bash', '-c', '. "$1" >/dev/null 2>&1; printf %s "$WSIM_REG_TABLE"', '-', env],
                                            stderr=subprocess.DEVNULL, timeout=20).decode('utf-8', 'replace')
        except (OSError, subprocess.SubprocessError):
            table = ''
    return read(table) + read(os.path.join(VERIFY, 'utils', 'reg', 'gen_reg_model.py')) if table else ''


class Env:
    """The cases of the JSON database and what each is built from now"""
    def __init__(self):
        self.sources, self.levels, self.cases, self.mods = {}, {}, {}, {}
        top = load(os.path.join(VERIFY, 'json', 'module.json'))
        glob_opt = top.get('UVM_VCS_MACRO_OPT', '') + top.get('GLOBAL_VCS_MACOR_OPT', '')
        for mod, path in (top.get('modules') or {}).items():
            d = load(os.path.normpath(os.path.join(VERIFY, 'json', path)))
            self.mods[mod] = []
            for case, v in (d.get('tests') or {}).items():
                if not isinstance(v, dict) or '#' in case or v.get('gate_only') == 'true':
                    continue
                macros = glob_opt + d.get('COMMON_VCS_MACRO_OPT', '') + v.get('VCS_MACRO_OPT', '')
                if v.get('exclude'):
                    macros = macros.replace(v['exclude'], '')
                self.mods[mod].append(case)
                self.cases[case] = {'mod': mod, 'macros': macros, 'plus': v.get('VCS_PLUSARGS_OPT', ''), 'test': v.get('UVM_TESTNAME') or case,
                                    'smoke': v.get('smoke') == 'true'}

    def level(self, case):
        words = self.cases[case]['macros'].split('+')
        name = next((w for w in words if w.endswith('_BLOCK_TEST')), None)
        sub = next((w for w in words if w.endswith('_SUBSYS_TEST')), None)
        f = 'uvm_blk_%s.f' % name[:-11].lower() if name else 'uvm_subsys_%s.f' % sub[:-12].lower() if sub else 'uvm.f'
        if f not in self.levels:
            self.levels[f] = Level(os.path.join(VERIFY, 'tb_top', 'filelist', f), self.sources)
        return self.levels[f]

    def picture(self, case, plusargs=''):
        """{unit: hash} of the case, its options among them. plusargs: given on the command line of the flow"""
        c = self.cases[case]
        got = self.level(case).reach([c['test']] + WORD.findall(c['plus']))
        got['macros'], got['plusargs'], got['UVM_TESTNAME'] = c['macros'], c['plus'] + (' ' + plusargs if plusargs else ''), c['test']
        return got


def snapshot(env, inv, cases, plusargs):
    units, index, out = [], {}, {}
    for case in cases:
        if case in env.cases:
            row = []
            for item in sorted(env.picture(case, plusargs).items()):
                if item not in index:
                    index[item] = len(units)
                    units.append(item)
                row.append(index[item])
            out[case] = row
    tmp = os.path.join(inv, NAME + '.tmp')
    with open(tmp, 'w', encoding='utf-8') as f:
        json.dump({'version': VERSION, 'units': units, 'cases': out}, f, separators=(',', ':'))
    os.replace(tmp, os.path.join(inv, NAME))


def last_results(env, flow):
    """{case: (state, invocation, snapshot units or None, failing seeds)} of the last finished run of each case at RTL"""
    sys.path[:0] = [os.path.join(HERE, 'lib'), HERE]
    import case_history
    import progress
    case_mod = {c: v['mod'] for c, v in env.cases.items()}
    out, snaps, seeds = {}, {}, {}
    for inv in reversed(progress.scan_invocations(case_mod, time.time(), 0, [])):
        if inv['flow'] != flow or inv['state'] != 'finished':
            continue
        runs = {}
        for c, s in inv['runs']:
            runs.setdefault(c, []).append(s)
        for case, rs in runs.items():
            state = case_history.worst(rs)
            if case not in case_mod or case in out or case_history.kind(state) == 'env':
                continue
            if inv['dir'] not in snaps:
                d = load(os.path.join(inv['dir'], NAME))
                snaps[inv['dir']] = d if d.get('version') == VERSION else {}
            d = snaps[inv['dir']]
            row = d.get('cases', {}).get(case)
            units = dict(tuple(d['units'][i]) for i in row) if row is not None else None
            out[case] = (state, inv['dir'], units, case_history.fail_seeds(inv, seeds).get(case, []))
    return out


def first_run(env, cases, failing, pictures, limit):
    """At most limit of the cases: failing ones, smoke cases, then those that add most units not used yet"""
    picked, used = [], set()
    pools = [[c for c in cases if c in failing], [c for c in cases if env.cases[c]['smoke']], list(cases)]
    for pool in pools:
        while len(picked) < limit:
            rest = [c for c in pool if c not in picked]
            if not rest:
                break
            best = max(rest, key=lambda c: len(set(pictures[c]) - used))        # the first one wins a draw
            picked.append(best)
            used |= set(pictures[best])
    return picked


def report(env, mods, flow, limit):
    script = './wsim_oeda' if flow == 'oEDA' else './wsim'
    last = last_results(env, flow)
    for mod in mods:
        cases = env.mods[mod]
        pictures = {c: env.picture(c) for c in cases}
        fresh, changed, why, failing, quiet = [], [], {}, [], []
        for c in cases:
            state, inv, units, _ = last.get(c, ('', '', None, []))
            if state and state != 'pass':
                failing.append(c)
            if units is None:
                fresh.append(c)
                continue
            now = pictures[c]
            diff = [u for u in set(now) | set(units) if now.get(u) != units.get(u)]
            if diff:
                changed.append(c)
                for u in diff:
                    why.setdefault((u, 'changed' if u in now and u in units else 'new' if u in now else 'gone'), []).append(c)
            elif state != 'pass':
                quiet.append(c)
        run = fresh + changed
        print('%s (%s): %d case(s) - %d affected, %d without a record, %d unchanged%s'
              % (mod, flow, len(cases), len(changed), len(fresh), len(cases) - len(run), ' (%d of them failing)' % len(quiet) if quiet else ''))
        for f in sorted(set(lv.name for lv in missing(env, cases))):
            print('  WARNING: %s not found: its cases cannot be judged' % f)
        lost = [c for c in cases if env.cases[c]['test'] not in env.level(c).by_name]
        if lost:
            print('  WARNING: test class not found in the filelist of: %s' % some(lost))
        rows = sorted(why.items(), key=lambda x: (-len(x[1]), x[0]))
        for (u, how), cs in rows[:12]:
            at = env.level(cs[0]).where.get(u, '')
            print('  %-7s %s%s -> %s' % (how, u, '  (%s)' % at if at and not u.startswith('file ') else '', 'all cases' if len(cs) == len(cases) else some(cs)))
        if len(rows) > 12:
            print('  ... %d more' % (len(rows) - 12))
        if quiet:
            print('  failing, nothing changed: %s' % some(['%s%s' % (c, ' (seed %s)' % last[c][3][0] if last[c][3] else '') for c in quiet]))
        if not run:
            print('  run:     nothing%s' % (' - quote the last result: ' + ', '.join(sorted(set(shown(last[c][1]) for c in cases))[-3:]) if cases else ''))
            continue
        for c in [c for c in run if c in failing and last[c][3]][:3]:
            print('  seed:    %s -c %s -seed %s      # failed with it' % (script, c, last[c][3][0]))
        first = first_run(env, run, set(failing), pictures, limit) if len(run) > limit else run
        print('  run:     %s %s' % (script, '-m ' + mod if len(first) == len(cases) else '-c ' + ','.join(first)))
        rest = len(run) - len(first)
        print('  after:   ' + ('one module regression at the end of the round, %d affected case(s) are not in this run: %s -m %s' % (rest, script, mod) if rest else
                               'no module regression because of these changes; sign-off, passrate and coverage: sim-flow skill'))


def missing(env, cases):
    out = []
    for f, lv in env.levels.items():
        lv.name = 'tb_top/filelist/' + f
        if not lv.found and any(env.level(c) is lv for c in cases):
            out.append(lv)
    return out


def some(names, n=6):
    return ', '.join(names[:n]) + (' ... (%d)' % len(names) if len(names) > n else '')


def uses(env, what):
    want = shown(os.path.abspath(what)) if os.path.exists(what) else what
    known = False
    for mod, cases in env.mods.items():
        hits = []
        for c in cases:
            lv = env.level(c)
            units = [u for u in lv.text if u.split(' ', 1)[-1] == want or lv.where.get(u) == want]
            known = known or bool(units)
            if units and set(units) & set(env.picture(c)):
                hits.append(c)
        if hits:
            print('%s: %s' % (mod, 'all %d case(s)' % len(cases) if len(hits) == len(cases) and len(cases) > 6 else ', '.join(hits)))
    if not known:
        print('ERROR: %s: no class, module or file of this name in the filelists' % what)
        return 2
    return 0


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('-m', '--module')
    ap.add_argument('--vcs', action='store_true')
    ap.add_argument('--max', type=int, default=8)
    ap.add_argument('--uses')
    ap.add_argument('--snapshot')
    ap.add_argument('--cases', default='')
    ap.add_argument('--plusargs', default='')
    a = ap.parse_args()
    env = Env()
    if a.snapshot:
        snapshot(env, a.snapshot, [c for c in a.cases.split(',') if c], a.plusargs)
        return 0
    if a.uses:
        return uses(env, a.uses)
    mods = [m for m in a.module.split(',') if m] if a.module else list(env.mods)
    bad = [m for m in mods if m not in env.mods]
    if bad or not mods:
        print('ERROR: ' + ('not in json/module.json: %s' % ', '.join(bad) if bad else 'json/module.json has no modules'))
        return 2
    report(env, mods, 'VCS' if a.vcs else 'oEDA', max(1, a.max))
    return 0


if __name__ == '__main__':
    sys.exit(main())
