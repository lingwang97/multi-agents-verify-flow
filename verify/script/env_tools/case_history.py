#!/usr/bin/env python3
"""case_history - what the invocation dirs still on disk say about cases over time.

Used by progress.py:
  history      the last results of a case, and whether it passes and fails with the same code
  compare      the last two finished regressions of one target: new failures, fixed, still failing
  disagree     cases that pass on one flow and fail on the other
  check_point  a feature point against the results of the cases it names

Unstable: passed and failed in one regression, or changed between the two more than once with the same
verification sources of the case - the RTL is not looked at, so a single change is left alone.
An environment status (license, timeout of the compile, set-up) is no test result: it neither breaks
nor fixes a case.
Python 3.6+, standard library.
"""
import fnmatch
import os
import re

LAST = 10
ENV = ('compile_timeout', 'license_error', 'sim_setup_error')
GROUPS = ('smoke', 'stage1', 'stage2', 'full')
SUFFIXES = ('', '_test', '_block_test', '_subsys_test')


def read(path):
    try:
        with open(path, encoding='utf-8', errors='replace') as f:
            return f.read()
    except (OSError, IOError):
        return ''


def worst(results):
    """'pass', else the first failure of the runs of one case; an environment status only when nothing else failed"""
    bad = [r.lower() for r in results if r != 'PASS']
    return 'pass' if not bad else next((r for r in bad if r not in ENV), bad[0])


def kind(status):
    return 'pass' if status == 'pass' else 'env' if status in ENV else 'fail'


def fail_seeds(inv, cache):
    """{case: [seeds of its failed runs]} of an invocation"""
    if inv['dir'] not in cache:
        out = {}
        if inv['flow'] == 'oEDA':
            lines = read(os.path.join(inv['dir'], 'result.txt')).splitlines()
            lines += [read(os.path.join(s, 'result.line')) for s in inv['simdirs']] if inv['state'] != 'finished' else []
            hits = [(l.split()[0], re.search(r'\sseed=(\d+)', l)) for l in lines if len(l.split()) > 1 and l.split()[1] != 'PASS']
        else:
            hits = [(m.group(1), re.search(r'\s-seed\s+(\d+)', l)) for l in read(os.path.join(inv['dir'], 'fail_wave.txt')).splitlines()
                    for m in [re.search(r'\s-c\s+(\S+)', l)] if m]
        for case, m in hits:
            if m and m.group(1) not in out.setdefault(case, []):
                out[case].append(m.group(1))
        cache[inv['dir']] = out
    return cache[inv['dir']]


def history(case, invs, code_time, cache):
    """-> ({flow: [newest first: {t, target, state, ok, n, seeds, dir, old}]}, {flow: why it counts as unstable})"""
    out, unstable = {}, {}
    for inv in reversed(invs):                      # invs: oldest first
        rows = out.setdefault(inv['flow'], [])
        rs = [s for c, s in inv['runs'] if c == case] if len(rows) < LAST else []
        if rs:
            rows.append({'t': inv['start'] or inv['end'], 'target': inv['target'], 'state': worst(rs), 'ok': rs.count('PASS'), 'n': len(rs),
                         'seeds': fail_seeds(inv, cache).get(case, [])[:5], 'dir': inv['dir'], 'old': bool(code_time > (inv['start'] or inv['end']))})
    for flow, rows in out.items():
        fresh = [r for r in rows if not r['old'] and kind(r['state']) != 'env' and r['state'] != 'compile_error']
        split = next((r for r in fresh if 0 < r['ok'] < r['n']), None)
        if split:
            unstable[flow] = '%d of %d runs passed in one regression' % (split['ok'], split['n'])
        elif sum(x['state'] != y['state'] and 'pass' in (x['state'], y['state']) for x, y in zip(fresh, fresh[1:])) > 1:     # one change may be a fix or a new RTL
            unstable[flow] = '%d of the last %d results passed, the verification code did not change' % (sum(r['state'] == 'pass' for r in fresh), len(fresh))
    return {k: v for k, v in out.items() if v}, unstable


def compare(invs, targets, case_mod):
    """The newest two finished invocations of every regression target (module, subsystem, group) and flow, newest first"""
    by, out = {}, []
    for inv in invs:
        if inv['state'] == 'finished' and inv['runs'] and (inv['target'] in targets or inv['target'] in GROUPS):
            by.setdefault((inv['flow'], inv['target']), []).append(inv)
    for (flow, target), group in by.items():
        if len(group) < 2:
            continue
        old, new = sorted(group, key=lambda i: i['start'] or i['end'])[-2:]
        res = []
        for inv in (old, new):
            d = {}
            for c, s in inv['runs']:
                if c in case_mod:
                    d.setdefault(c, []).append(s)
            res.append({c: worst(v) for c, v in d.items()})
        a, b = res
        row = {'flow': flow, 'target': target, 't': [old['start'] or old['end'], new['start'] or new['end']], 'dirs': [old['dir'], new['dir']],
               'pass': [[sum(v == 'pass' for v in r.values()), len(r)] for r in res], 'broke': [], 'fixed': [], 'still': [], 'env': [], 'added': [], 'gone': sorted(set(a) - set(b))}
        for c in sorted(b):
            now, was = kind(b[c]), kind(a[c]) if c in a else ''
            key = 'env' if 'env' in (now, was) else 'added' if not was else {'passfail': 'broke', 'failpass': 'fixed', 'failfail': 'still'}.get(was + now)
            if key:
                row[key].append(c)
        out.append(row)
    return sorted(out, key=lambda r: -r['t'][1])


def disagree(row):
    """True when the latest results of a case row (progress.py: 'oeda', 'vcs') contradict each other"""
    return set(kind(row[k]) if row[k] != '-' else '' for k in ('oeda', 'vcs')) == {'pass', 'fail'}


def named_cases(text, mod, cases):
    """Cases column of a feature point -> (known cases, names that no case has). `cases`: every case name of the project.
    Module prefix and _test / _block_test / _subsys_test may be left out, * is a wildcard"""
    known, unknown = [], []
    for word in re.findall(r'[A-Za-z_*?][\w*?]*', text if text != '-' else ''):
        tries = [p + word + s for p in ('', mod + '_') for s in SUFFIXES]
        hits = [c for c in cases if c in tries or ('*' in word or '?' in word) and any(fnmatch.fnmatchcase(c, x) for x in tries)] if word.strip('*?_') else []
        known += [c for c in hits if c not in known]
        if not hits and (word.endswith('_test') or word.startswith(mod + '_')) and word not in unknown:
            unknown.append(word)
    return known, unknown


def check_point(f, mod, rows):
    """The cases a feature point names and what speaks against its status `done`. rows: {case: row of progress.py}
    -> ([case, ...], [unknown name, ...], [[level, text], ...])"""
    known, unknown = named_cases(f['cases'], mod, rows)
    if f['status'] != 'done':
        return known, unknown, []
    states = {c: [rows[c][k] for k in (('oeda', 'vcs') if rows[c].get('pre', True) else ('gate', 'post'))] for c in known}      # RTL results; the netlist ones of a gate_only case
    fails = [c for c in known if any(s != '-' and kind(s) == 'fail' for s in states[c])]
    never = [c for c in known if c not in fails and 'pass' not in states[c]]
    old = [c for c in known if c not in fails and c not in never and all(i.get('stale') for i in rows[c]['info'].values() if i['result'] == 'pass')]
    return known, unknown, [[lv, '%s: %s' % (t, ', '.join(cs[:3]) + (' + %d more' % (len(cs) - 3) if len(cs) > 3 else ''))] for lv, t, cs in (
        ('serious', 'failing', fails), ('warning', 'no result yet', never), ('warning', 'no such case', unknown), ('note', 'passed before the last code change', old)) if cs] + (
            [] if known or unknown else [['note', 'names no case' if f['cases'] == '-' else 'names no known case']])
