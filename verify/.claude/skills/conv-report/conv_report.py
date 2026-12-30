#!/usr/bin/env python3
"""conv_report - two-flow convergence report (oEDA vs VCS).

Prints, for every case of verify/json/case/*.json (run or not), what the repo-root sim/
scratch trees hold:
  case | oEDA result | oEDA coverage report | VCS result | VCS coverage
over the pre-sim (RTL) cases, and in a list of its own the post-sim cases (gate_post_sim)
with their results at -l gate and -l post. Disabled cases ('#' in the name) are left out.
Runs of a name the case JSON no longer holds (renamed or removed cases) are listed
separately and not counted.

Usage (from anywhere; paths resolved relative to this script):
  python3 conv_report.py                 # all cases of the case JSON
  python3 conv_report.py --case apb      # substring filter on case name
  python3 conv_report.py -o conv.txt     # also write sim/conv_report.txt

Where the results come from:
  oEDA  sim/uvm_scratch_oeda_<case|mod|group>_<timestamp>/result.txt - one dir
        per wsim_oeda invocation (-tag adds a name, -nopostfix drops the timestamp), its
        lines name every case the invocation ran. The newest invocation that
        ran a case wins.
  VCS   sim/uvm_scratch_<case|mod|group>_<timestamp>_..._<level>/result.txt (one
        dir per wsim invocation; -tag / -nopostfix as above). Its lines
        name a run "<case>_<prefix>_iter<N>" (prefix: empty for -c, the module
        for -m, the group for -smoke/-stage*/-full) and are mapped back to the
        case keys of verify/json/case/*.json. The newest invocation that ran a
        case wins - per level and corner: a gate or post-layout run never
        replaces an RTL result.
A case's status over its iterations: PASS only when every iteration passed,
otherwise the first non-PASS status (FAIL, compile_error, license_error,
compile_timeout, sim_timeout, sim_setup_error).

Read-only. Exit 0 always (a report, not a checker).
"""
import argparse
import glob
import json
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))  # verify/.claude/skills/conv-report
REPO = os.path.normpath(os.path.join(HERE, '..', '..', '..', '..'))
SIM = os.path.join(REPO, 'sim')
VERIFY = os.path.join(REPO, 'verify')
OEDA_PREFIX = 'uvm_scratch_oeda_'
VCS_PREFIX = 'uvm_scratch_'
sys.path.insert(0, os.path.join(VERIFY, 'script', 'env_tools', 'lib'))
import run_state  # noqa: E402  (level of a wsim invocation, case selection)
GROUPS = ('smoke', 'stage1', 'stage2', 'full')


def known_names():
    """({case: (pre-sim, post-sim)}, module names) from the case JSON database (may be empty)"""
    cases, modules = {}, set()
    try:
        with open(os.path.join(VERIFY, 'json', 'module.json'), encoding='utf-8') as f:
            mods = json.load(f).get('modules', {})
    except (OSError, ValueError):
        mods = {}
    for mod, rel in mods.items():
        if '#' in mod:
            continue
        modules.add(mod)
        try:
            with open(os.path.join(VERIFY, 'json', rel), encoding='utf-8') as f:
                cases.update(run_state.selection(json.load(f).get('tests')))
        except (OSError, ValueError):
            pass
    return cases, modules


def merge_status(statuses):
    """PASS only when every run passed; otherwise the first non-PASS status"""
    for s in statuses:
        if s != 'PASS':
            return s
    return 'PASS' if statuses else None


def read_lines(path):
    """[(name, status)] from a result.txt, skipping the pass-rate line"""
    out = []
    try:
        lines = open(path, encoding='utf-8', errors='replace').readlines()
    except OSError:
        return out
    for line in lines:
        parts = line.split()
        if len(parts) >= 2 and parts[0] != 'pass':
            out.append((parts[0], parts[1]))
    return out


def vcs_case_name(run_name, cases, prefixes):
    """'<case>_<prefix>_iter<N>' -> '<case>' (prefix empty for a -c run)"""
    base = re.sub(r'_iter\d+$', '', run_name)
    if base.endswith('_'):
        return base[:-1]
    if base in cases:
        return base
    for p in sorted(prefixes, key=len, reverse=True):
        if base.endswith('_' + p) and (not cases or base[:-len(p) - 1] in cases):
            return base[:-len(p) - 1]
    return base


def scan_oeda():
    """case -> (status, newest invocation dir that ran it)

    One dir per wsim_oeda invocation (result.txt names every case it ran).
    The newest result.txt that lists a case wins.
    """
    best = {}   # case -> (mtime, statuses, dir)
    for d in glob.glob(os.path.join(SIM, OEDA_PREFIX + '*')):
        f = os.path.join(d, 'result.txt')
        if not os.path.isfile(f):
            continue
        mtime = os.path.getmtime(f)
        runs = {}
        for name, st in read_lines(f):
            runs.setdefault(name, []).append(st)
        for case, sts in runs.items():
            if case not in best or mtime > best[case][0]:
                best[case] = (mtime, sts, d)
    return {c: (merge_status(sts), d) for c, (m, sts, d) in best.items()}


def scan_vcs(cases, modules):
    """{flow: {case: (status, invocation dir)}} from the newest wsim invocation that ran it; flow: 'VCS' = RTL,
    'VCS gate typ', 'VCS post wst' ... after it"""
    prefixes = set(modules) | set(GROUPS)
    flows = {'VCS': {}}   # flow -> case -> (mtime, statuses, dir)
    for d in glob.glob(os.path.join(SIM, VCS_PREFIX + '*')):
        base = os.path.basename(d)
        if base.startswith(OEDA_PREFIX):
            continue
        f = os.path.join(d, 'result.txt')
        if not os.path.isfile(f):
            continue
        mtime = os.path.getmtime(f)
        runs = {}
        for name, st in read_lines(f):
            runs.setdefault(vcs_case_name(name, cases, prefixes), []).append(st)
        best = flows.setdefault(run_state.vcs_flow(d, glob.glob(os.path.join(d, '*sim_*_iter*')))[0], {})
        for case, sts in runs.items():
            if case not in best or mtime > best[case][0]:
                best[case] = (mtime, sts, d)
    return {f: {c: (merge_status(sts), d) for c, (m, sts, d) in best.items()} for f, best in flows.items()}


def post_block(cases, flows):
    """Lines of the post-sim list and its summary. A level is PASS when every corner the case ran at passed"""
    if not cases:
        return [], ''
    corners = {k: sorted(f for f in flows if f.startswith('VCS ' + k)) for k in ('gate', 'post')}
    got = {k: {c: [(f.split(' ', 2)[2], flows[f][c][0]) for f in corners[k] if c in flows[f]] for c in cases} for k in corners}
    show = lambda rs: (merge_status([s for _, s in rs]) + ' (%s)' % ', '.join(n for n, s in rs if s == merge_status([t for _, t in rs]))) if rs else '-'
    width = max([42] + [len(c) for c in cases])
    head = '%-*s %-30s %-30s' % (width, 'post-sim case (VCS -l gate|post)', 'gate (corners)', 'post (corners)')
    lines = ['', head, '-' * len(head)] + ['%-*s %-30s %-30s' % (width, c, show(got['gate'][c]), show(got['post'][c])) for c in cases]
    count = lambda k: '%s PASS %d/%d run' % (k, sum(1 for c in cases if got[k][c] and all(s == 'PASS' for _, s in got[k][c])), sum(1 for c in cases if got[k][c]))
    return lines, 'post-sim: %d case(s); %s, %s' % (len(cases), count('gate'), count('post'))


def cov_mark(case, scratch, flow):
    if not scratch:
        return '-'
    if flow == 'oEDA':
        # annotated report: the invocation dir keeps cov_report_<case>/
        return 'yes' if os.path.isdir(os.path.join(scratch, 'cov_report_' + case)) else 'no'
    # comp_<case>/com_cmd is the compile command: -cm stands there when the case collected coverage.
    # simv.vdb says nothing - VCS creates it without -cm too
    try:
        with open(os.path.join(scratch, 'comp_' + case, 'com_cmd'), encoding='utf-8', errors='replace') as f:
            return 'yes' if '-cm' in f.read().split() else 'no'
    except OSError:
        return 'no'


def main():
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('--case', default='', help='substring filter on case name')
    ap.add_argument('-o', '--output', default=None,
                    help='also write the report to this file (default: stdout only)')
    args = ap.parse_args()

    known_cases, modules = known_names()
    oeda = scan_oeda()
    flows = scan_vcs(known_cases, modules)
    vcs = flows['VCS']

    found = set(oeda) | set(vcs)
    cases = sorted(c for c in (known_cases or found) if args.case in c and (known_cases.get(c, (True,))[0]))
    stale = sorted(c for c in found - set(known_cases) if args.case in c) if known_cases else []

    width = max([42] + [len(c) for c in cases + stale])
    head = '%-*s %-15s %-8s %-15s %-8s' % (width, 'case', 'oEDA', 'oEDA-cov', 'VCS', 'VCS-cov')
    lines = [head, '-' * len(head)]
    for c in cases + stale:
        if stale and c == stale[0]:
            lines.append('')
            lines.append('not in json/case (renamed, removed or disabled) - not counted:')
        o_st, o_dir = oeda.get(c, ('-', None))
        v_st, v_dir = vcs.get(c, ('-', None))
        lines.append('%-*s %-15s %-8s %-15s %-8s' % (
            width, c, o_st, cov_mark(c, o_dir, 'oEDA'), v_st, cov_mark(c, v_dir, 'VCS')))
    more, post = post_block(sorted(c for c, on in known_cases.items() if on[1] and args.case in c), flows)
    report = '\n'.join(lines + more) + '\n'
    print(report, end='')

    both = [c for c in cases if oeda.get(c, ('',))[0] == 'PASS' and vcs.get(c, ('',))[0] == 'PASS']
    o_pass = sum(1 for c in cases if oeda.get(c, ('',))[0] == 'PASS')
    v_pass = sum(1 for c in cases if vcs.get(c, ('',))[0] == 'PASS')
    not_run = sum(1 for c in cases if c not in found)
    summary = ('' if known_cases else 'WARNING: no case read from json/case/*.json - the list holds only cases that ran\n')
    summary += ('summary: %d RTL case(s), %d never run; oEDA PASS %d/%d run, VCS PASS %d/%d run; '
               '%d converged (PASS on both flows)' % (
                   len(cases), not_run, o_pass, sum(1 for c in cases if c in oeda),
                   v_pass, sum(1 for c in cases if c in vcs), len(both)))
    summary += '\n' + post if post else ''
    print(summary)
    if args.output:
        out = args.output if os.path.isabs(args.output) else os.path.join(SIM, args.output)
        with open(out, 'w', encoding='utf-8') as f:
            f.write(report + summary + '\n')
        print('written:', out)
    return 0


if __name__ == '__main__':
    sys.exit(main())
