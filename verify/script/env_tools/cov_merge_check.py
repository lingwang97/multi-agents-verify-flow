#!/usr/bin/env python3
"""cov_merge_check - what does urg do with the cases of a finished `wsim -cm` run?

urg can drop data, without failing, when it merges databases whose designs differ. Two questions,
answered by urg itself on the databases of the run (no compile, no simulation):

  1. merge modes: all selected databases are merged as `wsim -cm_merge all` does (plain), with
     `-flex_merge union` and with `-flex_merge modules`; one line each with the exit code, the number
     of urg warnings, the tests in the report and the totals - by instance and by module definition
     (the one to read for `modules`)
  2. compile configurations: one case per set of compile macros is merged with the reference case.
     More warnings than the reference gives with itself: the macros change the design (or a part of
     the testbench below tb_top). No further warning: nothing speaks against merging them - urg can
     also drop data without a word, so confirm it once with the totals of part 1 and the reports

Usage (from verify/; urg on PATH):
  python3 script/env_tools/cov_merge_check.py -d ../sim/<invocation dir>
  ... --design <mod>      # only this design (default: every cov_<design>/ of the run)
  ... --skip-modes | --skip-configs
  ... --timeout 1800      # seconds per urg call
The result is printed and written with the urg logs to <invocation dir>/merge_check/<design>/
(summary.txt; replaced by the next check), nothing else in the run is changed.
Exit 0 with a result, 2 when there is nothing to check or urg is missing.
"""
import argparse
import collections
import glob
import os
import re
import shutil
import subprocess
import sys

MODES = (('plain', []), ('union', ['-lca', '-flex_merge', 'union']), ('modules', ['-lca', '-flex_merge', 'modules']))
TOTALS = (('instances', 'Total Coverage Summary'), ('modules', 'Total Module Definition Coverage Summary'))


def read(path):
    try:
        with open(path, encoding='utf-8', errors='replace') as f:
            return f.read()
    except (OSError, IOError):
        return ''


def merged_cases(inv):
    """{design: [case, ...]} from the merge lists of the run; the parts of a split merge count as one design"""
    out = collections.OrderedDict()
    for p in sorted(glob.glob(os.path.join(inv, 'cov_*', 'merge_list.txt'))):
        design = re.sub(r'\.cfg\d+$', '', os.path.basename(os.path.dirname(p))[4:])
        for line in read(p).splitlines():
            w = line.split()
            if len(w) >= 2 and w[0] == 'merged':
                out.setdefault(design, []).append(w[1])
    return out


def macros_of(inv, case):
    """compile macros of a case: the first +define+ of its compile command, VCS_MACRO_OPT"""
    for w in read(os.path.join(inv, 'comp_' + case, 'com_cmd')).split():
        if w.startswith('+define+'):
            return frozenset(m for m in w[len('+define+'):].split('+') if m)
    return frozenset()


def totals(report):
    """{'instances': 'LINE 90.00 ...', 'modules': ...} of the dashboard.txt of a report"""
    lines, out = read(os.path.join(report, 'dashboard.txt')).splitlines(), {}
    for name, title in TOTALS:
        for i, line in enumerate(lines):
            if title in line:
                rows = [l.split() for l in lines[i + 1:i + 4] if l.strip()]
                if len(rows) >= 2 and len(rows[0]) == len(rows[1]):
                    out[name] = '  '.join('%s %s' % (k, v) for k, v in zip(*rows[:2]))
                break
    return out


def tests_in(report):
    m = re.search(r'[Nn]umber of [Tt]ests\D*(\d+)', read(os.path.join(report, 'dashboard.txt')))
    return m.group(1) if m else '?'


def urg(out, name, opts, dbs, timeout):
    """One merge: (exit code or 'timeout', warnings, report dir)"""
    log, report = os.path.join(out, name + '.log'), os.path.join(out, name + '.rpt')
    cmd = ['urg', '-full64'] + opts + ['-dir'] + dbs + ['-dbname', name, '-report', name + '.rpt', '-format', 'text']
    with open(log, 'w') as f:
        try:
            rc = subprocess.call(cmd, cwd=out, stdin=subprocess.DEVNULL, stdout=f, stderr=subprocess.STDOUT, timeout=timeout)
        except subprocess.TimeoutExpired:
            rc = 'timeout'
    return rc, len(re.findall(r'^Warning-\[', read(log), re.M)), report


def show(macros):
    return '+' + '+'.join(sorted(macros)) if macros else '(no further macro)'


def check(inv, design, cases, args):
    """Lines of the result of one design"""
    out = os.path.join(inv, 'merge_check', design)
    shutil.rmtree(out, ignore_errors=True)
    os.makedirs(out)
    db = lambda c: os.path.join(inv, 'comp_' + c, 'simv.vdb')
    cases = [c for c in cases if os.path.isdir(db(c))]
    lines = []

    def say(text):
        print(text)
        sys.stdout.flush()
        lines.append(text)
    configs = collections.OrderedDict()
    for c in cases:
        configs.setdefault(macros_of(inv, c), []).append(c)
    say('design %s: %d case(s) with a database, %d compile configuration(s)' % (design, len(cases), len(configs)))
    if not cases:
        return lines

    if not args.skip_modes:
        say('  merge modes (logs and reports: %s)' % out)
        for name, opts in MODES:
            rc, warn, report = urg(out, name, opts, [db(c) for c in cases], args.timeout)
            say('    %-8s exit %s, %d warning(s), %s test(s) in the report' % (name, rc, warn, tests_in(report)))
            for kind, text in sorted(totals(report).items()):
                say('             by %-10s %s' % (kind, text))

    if not args.skip_configs and len(configs) > 1:
        ref = max(configs, key=lambda m: len(configs[m]))
        rc, base, _ = urg(out, 'cfg_ref', [], [db(configs[ref][0])] * 2, args.timeout)
        if rc != 0:
            say('  configurations: urg cannot merge the reference case %s with itself (exit %s) - see cfg_ref.log' % (configs[ref][0], rc))
            return lines
        say('  configurations against case %s (%d case(s) like it, %d warning(s) with itself)' % (configs[ref][0], len(configs[ref]), base))
        same, differ = set(), []
        for i, m in enumerate([x for x in configs if x != ref], 1):
            rc, warn, _ = urg(out, 'cfg_%d' % i, [], [db(configs[ref][0]), db(configs[m][0])], args.timeout)
            other = m ^ ref
            if rc != 0:
                verdict = 'unknown, urg exit %s' % rc
            elif warn > base:
                verdict = 'DIFFERS'
                differ.append(other)
            else:
                verdict = 'no warn'
                same |= other
            say('    cfg_%-3d %-8s %d warning(s), %d case(s) like %s; only here: %s; only in the reference: %s' % (
                i, verdict, warn, len(configs[m]), configs[m][0], show(m - ref), show(ref - m)))
        if same:
            say('  no urg warning, probably no effect on the merge: ' + ' '.join('+' + x for x in sorted(same)))
        for group in sorted(set(frozenset(d - same) for d in differ), key=sorted):
            say('  changes the merged design: ' + (('one or more of ' if len(group) > 1 else '') + ' '.join('+' + x for x in sorted(group))
                                                  if group else 'a combination of macros that give no warning alone'))
    return lines


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('-d', '--dir', required=True, help='wsim invocation dir of a -cm module / group run')
    ap.add_argument('--design', help='only this design')
    ap.add_argument('--skip-modes', action='store_true', help='do not compare the merge modes')
    ap.add_argument('--skip-configs', action='store_true', help='do not compare the compile configurations')
    ap.add_argument('--timeout', type=int, default=1800, help='seconds per urg call (default 1800)')
    args = ap.parse_args()
    inv = os.path.abspath(args.dir)
    designs = merged_cases(inv)
    if args.design:
        designs = {k: v for k, v in designs.items() if k == args.design}
    if not designs:
        sys.stderr.write('cov_merge_check: no merged case in %s/cov_*/merge_list.txt - needs a finished wsim -cm run of a module or group\n' % inv)
        return 2
    if not shutil.which('urg'):
        sys.stderr.write('cov_merge_check: urg is not on PATH (docs/framework/eda_setup.md)\n')
        return 2
    for design, cases in designs.items():
        lines = check(inv, design, cases, args)
        with open(os.path.join(inv, 'merge_check', design, 'summary.txt'), 'w') as f:
            f.write('\n'.join(lines) + '\n')
    return 0


if __name__ == '__main__':
    sys.exit(main())
