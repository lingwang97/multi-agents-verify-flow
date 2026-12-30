#!/usr/bin/env python3
"""ops_watch - is a dispatched task DONE, still ALIVE, or STALLED?

The leader's completion check (.claude/skills/lead-flow/SKILL.md): a missing or
"waiting for a background task" notification is never taken as the answer -
the leader runs this and reads the evidence on disk instead. Four signals:

  1. expected outputs  -e PATH|GLOB (repeatable): exists and non-empty - the
                       report / PROGRESS / log files the dispatch asked for
  2. runs              wsim / wsim_oeda invocation dirs under sim/ touched in the
                       window: finished (result.txt closed by its pass-rate line),
                       running, or aborted (unfinished, no simulator process left)
  3. processes         live wsim / wsim_oeda / verilator / simv / vcs processes that
                       work in this repo's sim/ (not those of other users or
                       projects on the host; POSIX `ps`; reported "n/a" where ps is unavailable)
  4. activity          newest write under docs/memory, docs/features, docs/review,
                       deliver_bridge and the sim/ invocation dirs; plus the
                       uncommitted-change count of the repo (`git status --porcelain`)

Verdict:
  DONE     every expected output present, no live process, no unfinished run
  ALIVE    a live process, or an unfinished run / write within --stall minutes
  STALLED  otherwise (expected output missing and nothing moving): take over -
           read what is on disk, re-dispatch from the last PROGRESS record

Usage (from verify/):
  python3 script/env_tools/ops_watch.py -e docs/features/<mod>/PROGRESS.md -e 'docs/review/*_<mod>_review.md'
  python3 script/env_tools/ops_watch.py -e ../sim/<invocation dir>/result.txt     # paths are relative to verify/
  python3 script/env_tools/ops_watch.py --since 120 --stall 20     # window / stall threshold (minutes)
Exit 0 DONE, 1 ALIVE, 2 STALLED. Read-only.
"""
import argparse
import glob
import os
import re
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))          # verify/script/env_tools
VERIFY = os.path.normpath(os.path.join(HERE, '..', '..'))
REPO = os.path.normpath(os.path.join(VERIFY, '..'))
SIM = os.path.join(REPO, 'sim')
ACTIVITY_ROOTS = [os.path.join(VERIFY, 'docs', 'memory'), os.path.join(VERIFY, 'docs', 'features'),
                  os.path.join(VERIFY, 'docs', 'review'), os.path.join(REPO, 'deliver_bridge')]
PROC_RE = re.compile(r'(^|[/\s])(wsim_oeda|wsim|verilator|verilator_bin\S*|simv|vcs)(\s|$)')
PASSRATE_RE = re.compile(r'^pass rate is:')


def newest_mtime(root, depth=3):
    """newest file mtime under root (bounded depth), (mtime, path)"""
    best = (0.0, None)
    if not os.path.isdir(root):
        return best
    base = root.rstrip(os.sep).count(os.sep)
    for d, dirs, files in os.walk(root):
        if d.count(os.sep) - base >= depth:
            dirs[:] = []
        for f in files:
            p = os.path.join(d, f)
            try:
                m = os.path.getmtime(p)
            except OSError:
                continue
            if m > best[0]:
                best = (m, p)
    return best


def in_sim(pid):
    """Does the process work in sim/ of this repo? Its working dir is readable for the own user's processes only;
    a host without /proc cannot tell, there every process counts"""
    if not os.path.isdir('/proc/self'):
        return True
    try:
        cwd = os.readlink('/proc/%d/cwd' % pid)
    except OSError:
        return False
    sim = os.path.realpath(SIM)
    return cwd == sim or cwd.startswith(sim + os.sep)


def processes():
    """[(pid, elapsed_s, args)] of the simulator/flow processes of this repo, None when ps is unavailable"""
    try:
        cp = subprocess.run(['ps', '-eo', 'pid=,etimes=,args='], stdout=subprocess.PIPE,
                            stderr=subprocess.PIPE, universal_newlines=True, timeout=10)  # 3.6-safe
    except (OSError, subprocess.SubprocessError):
        return None
    if cp.returncode != 0:          # a ps without POSIX -o (e.g. Git Bash/msys)
        return None
    out = cp.stdout
    me = os.getpid()
    res = []
    for line in out.splitlines():
        parts = line.strip().split(None, 2)
        if len(parts) < 3 or not parts[0].isdigit():
            continue
        pid, et, args = int(parts[0]), parts[1], parts[2]
        if pid == me or 'ops_watch' in args or 'grep' in args.split()[0]:
            continue
        if PROC_RE.search(args) and in_sim(pid):
            res.append((pid, int(et) if et.isdigit() else -1, args[:120]))
    return res


def scan_runs(since_s):
    """invocation dirs touched within the window -> [(state, name, detail, mtime)]"""
    now = time.time()
    runs = []
    for d in glob.glob(os.path.join(SIM, 'uvm_scratch_*')):
        if not os.path.isdir(d):
            continue
        m, _ = newest_mtime(d, depth=2)
        m = max(m, os.path.getmtime(d))
        if now - m > since_s:
            continue
        res = os.path.join(d, 'result.txt')
        lines = []
        if os.path.isfile(res):
            lines = [l.strip() for l in open(res, encoding='utf-8', errors='replace') if l.strip()]
        closed = [l for l in lines if PASSRATE_RE.match(l)]
        runs_done = [l for l in lines if not PASSRATE_RE.match(l)]
        sims = glob.glob(os.path.join(d, 'sim_*'))
        if closed:
            runs.append(('finished', os.path.basename(d), closed[-1], m))
        else:
            pending = len([s for s in sims if os.path.isdir(s)
                           and not os.path.isfile(os.path.join(s, 'result.line'))])
            runs.append(('unfinished', os.path.basename(d),
                         '%d run line(s) so far, %d sim dir(s) without a result' % (len(runs_done), pending), m))
    return sorted(runs, key=lambda r: r[3])


def git_dirty():
    try:
        out = subprocess.run(['git', '-C', REPO, 'status', '--porcelain'], stdout=subprocess.PIPE,
                             stderr=subprocess.PIPE, universal_newlines=True, timeout=20)  # 3.6-safe
    except (OSError, subprocess.SubprocessError):
        return None
    return [l for l in out.stdout.splitlines() if l.strip()] if out.returncode == 0 else None


def age(sec):
    sec = int(sec)
    return '%dm%02ds' % (sec // 60, sec % 60) if sec < 3600 else '%dh%02dm' % (sec // 3600, sec % 3600 // 60)


def main():
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('-e', '--expect', action='append', default=[],
                    help='expected output path or glob, relative to verify/ (repeatable)')
    ap.add_argument('--since', type=float, default=240, help='run window in minutes (default 240)')
    ap.add_argument('--stall', type=float, default=20,
                    help='no write and no process for this many minutes = stalled (default 20)')
    args = ap.parse_args()
    now = time.time()
    out = []

    # 1. expected outputs
    missing = []
    for e in args.expect:
        pat = e if os.path.isabs(e) else os.path.join(VERIFY, e)
        hits = [p for p in glob.glob(pat) if os.path.isfile(p) and os.path.getsize(p) > 0]
        if hits:
            newest = max(hits, key=os.path.getmtime)
            out.append('expect   ok       %s (%s ago)' % (e, age(now - os.path.getmtime(newest))))
        else:
            missing.append(e)
            out.append('expect   MISSING  %s' % e)

    # 2. runs
    runs = scan_runs(args.since * 60)
    unfinished = [r for r in runs if r[0] == 'unfinished']
    for state, name, detail, m in runs:
        out.append('run      %-10s %s - %s (last write %s ago)' % (state, name, detail, age(now - m)))

    # 3. processes
    procs = processes()
    if procs is None:
        out.append('process  n/a      (no ps on this host - check the simulator processes by hand)')
    else:
        for pid, et, a in procs:
            out.append('process  live     pid %d, %s: %s' % (pid, age(et) if et >= 0 else '?', a))
        if not procs:
            out.append('process  none')

    # 4. activity + git
    last = max([newest_mtime(r) for r in ACTIVITY_ROOTS] + [(max([r[3] for r in runs] or [0.0]), 'sim/')],
               key=lambda x: x[0])
    if last[1]:
        out.append('activity last write %s ago: %s' % (age(now - last[0]), os.path.relpath(last[1], REPO)))
    else:
        out.append('activity none found')
    dirty = git_dirty()
    out.append('git      %s' % ('n/a' if dirty is None else '%d uncommitted path(s)' % len(dirty)))
    if dirty:
        out.extend('         ' + l for l in dirty[:8])

    recent = last[1] is not None and now - last[0] <= args.stall * 60
    live = bool(procs)
    aborted = [r for r in unfinished if not live and now - r[3] > args.stall * 60]
    if live or (unfinished and not aborted) or (missing and recent):
        verdict, code = 'ALIVE', 1
    elif not missing and not unfinished:
        verdict, code = 'DONE', 0
    else:
        verdict, code = 'STALLED', 2
    for r in aborted:
        out.append('note     %s looks aborted (unfinished, no process, no write for %s) - rerun it'
                   % (r[1], age(now - r[3])))
    out.append('VERDICT  %s' % verdict)
    print('\n'.join(out))
    return code


if __name__ == '__main__':
    sys.exit(main())
