#!/usr/bin/env python3
"""run_state - state of every run of an unfinished wsim / wsim_oeda invocation, and how far it is.

Used by progress.py ("Running now"). Reads only what the flows leave on disk:

  selected cases   case_list.txt (wsim_oeda) or <case|mod|group>.list (wsim), else the case JSON
  not started      no comp_<case>/ yet
  (a VCS case with comp_<case>/shared_with uses the compile of another case, -share_comp: it has that build's state)
  submitted        VCS: comp_<case>/ or the run dir is there, its log is not (LSF queue, job slot)
  building         oEDA: comp_<case>/ without build_dir; VCS: compile.log without cstatus.log
  queued           built, the run dir is not there yet
  simulating       sim.log without a result
  pass / fail / compile_error / ...   the result the flow wrote

Times keeps how long passed runs took (sim/progress/run_times.json: wall time, simulated time,
build time). A simulation is measured by its simulated time against the median of the last passed
runs, else by its wall time; without such a run nothing is predicted. Python 3.6+, standard library.
"""
import glob
import json
import os
import re

UNITS = {'s': 1e9, 'ms': 1e6, 'us': 1e3, 'ns': 1.0, 'ps': 1e-3, 'fs': 1e-6}
AT = re.compile(r'@\s*([\d.]+)\s*(s|ms|us|ns|ps|fs)?\s*:')
WALL = re.compile(r'\bwalltime\s+([\d.]+)\s*s\b')          # last lines of a Verilator run
KEEP = 10                                                   # samples per case
QUIET_MIN = 10
ACTIVE = ('simulating', 'building', 'submitted', 'queued', 'notstarted')
ORDER = ('fail', 'simulating', 'building', 'submitted', 'queued', 'notstarted', 'pass')


def mtime(path):
    try:
        return os.path.getmtime(path)
    except OSError:
        return 0


def read(path):
    try:
        with open(path, encoding='utf-8', errors='replace') as f:
            return f.read()
    except (OSError, IOError):
        return ''


def tail(path, size=8000):
    try:
        with open(path, 'rb') as f:
            f.seek(0, 2)
            f.seek(max(0, f.tell() - size))
            return f.read().decode('utf-8', 'replace')
    except (OSError, IOError):
        return ''


def sim_time(text):
    """Last simulated time a log names, in ns (without a unit: the bare number, comparable between runs of one case)"""
    hit = None
    for hit in AT.finditer(text):
        pass
    try:
        return float(hit.group(1)) * UNITS.get(hit.group(2), 1.0) if hit else None
    except ValueError:
        return None


def median(vals):
    vals = sorted(v for v in vals if v is not None)
    return vals[len(vals) // 2] if vals else None


def selection(tests):
    """{case: (pre-sim, post-sim)} of the "tests" of a json/case file, the way testjson2lst.py selects them for a module
    or group: '#' in the name = disabled (left out), gate_only = never at RTL, gate_post_sim = at -l gate|post"""
    on = lambda v, k: v.get(k) == 'true'
    return {c: (not on(v, 'gate_only'), on(v, 'gate_post_sim')) for c, v in (tests or {}).items() if isinstance(v, dict) and '#' not in c}


LEVEL = re.compile(r'^.*_(|min|max|typ)_(|typ|bst|wst)_(rtl|gate|post|prepost)(?:_[a-z]+)*$', re.I)


def vcs_flow(inv_dir, simdirs):
    """(flow name, wsim options) of a wsim invocation: ('VCS', '') at RTL, ('VCS post wst', ' -l post -corner wst') after it.
    Every level and corner is a flow of its own. The level is in the dir name and the run dirs; a fixed name (-nopostfix -tag)
    without run dirs shows it only in the defines of the compile log"""
    m = LEVEL.match(os.path.basename(inv_dir))
    ran = [r.group(1).lower() for r in (re.search(r'_iter\d+_([A-Za-z]+)$', os.path.basename(s)) for s in simdirs) if r]
    level = ran[0] if ran else m.group(3).lower() if m else ''
    corner, mtm = (m.group(2).lower(), m.group(1).lower()) if m else ('', '')
    if not m and level in ('', 'gate', 'post'):
        for log in sorted(glob.glob(os.path.join(inv_dir, 'comp_*', 'compile.log')))[:1]:
            try:
                with open(log, encoding='utf-8', errors='replace') as f:
                    head = f.read(100000)
            except (OSError, IOError):
                head = ''
            level = level or ('post' if '+define+POST_SIM' in head else 'gate' if '+define+GPL_SIM' in head else '')
            corner = next((c for c, d in (('wst', 'MIN'), ('bst', 'MAX')) if '+define+CORNER_' + d in head), '')
    if level not in ('gate', 'post'):
        return 'VCS', ''
    corner = corner or 'typ'                    # the Makefile default
    return ' '.join(['VCS', level, corner] + ([mtm] if mtm else [])), ' -l %s -corner %s%s' % (level, corner, ' -mtm ' + mtm if mtm else '')


def results(inv_dir):
    """{run name or case: status} of result.txt"""
    out = {}
    for line in read(os.path.join(inv_dir, 'result.txt')).splitlines():
        p = line.split()
        if len(p) >= 2 and not line.startswith('pass rate is:'):
            out[p[0]] = p[1]
    return out


def run_name(simdir):
    m = re.match(r'^(?:[A-Z]+_)?sim_(.*_iter(\d+))', os.path.basename(simdir))
    return (m.group(1), int(m.group(2))) if m else ('', 0)


def run_result(simdir, oeda, res):
    if oeda:
        p = read(os.path.join(simdir, 'result.line')).split()
        return p[1] if len(p) > 1 else ''
    return res.get(run_name(simdir)[0], '')


def has_wave(simdir, oeda):
    return os.path.isfile(os.path.join(simdir, 'wave.fst')) if oeda else bool(glob.glob(os.path.join(simdir, '*.fsdb')))


def started(simdir, oeda):
    """When a run began: wsim copies its Makefile first; an oEDA run dir gets its files at the start"""
    return mtime(simdir) if oeda else mtime(os.path.join(simdir, 'Makefile')) or mtime(simdir)


class Times:
    def __init__(self, path):
        self.path, self.changed = path, False
        try:
            got = json.loads(read(path) or '{}')
        except ValueError:
            got = {}
        seen, runs = [got.get(k) if isinstance(got, dict) else None for k in ('seen', 'runs')]
        num = lambda v: isinstance(v, (int, float))
        good = lambda r: isinstance(r, list) and len(r) == 3 and num(r[0]) and num(r[1]) and (r[2] is None or num(r[2]))
        self.d = {'seen': seen if isinstance(seen, dict) else {},
                  'runs': {k: [r for r in v if good(r)] for k, v in runs.items() if isinstance(v, list)} if isinstance(runs, dict) else {}}

    def add(self, key, sample):
        row = self.d['runs'].setdefault(key, [])
        if sample not in row:
            row.append(sample)
            self.d['runs'][key] = sorted(row)[-KEEP:]
            self.changed = True

    def usual(self, key):
        """(median wall seconds, median simulated ns, samples) of a key"""
        row = self.d['runs'].get(key) or []
        return median([r[1] for r in row]), median([r[2] for r in row]), len(row)

    def usual_run(self, flow, case, wave):
        """The same case with the same dump setting, else with the other one (its simulated time still holds)"""
        got = self.usual('%s|%s|%d' % (flow, case, wave))
        if got[2]:
            return got
        s, n, k = self.usual('%s|%s|%d' % (flow, case, not wave))
        return s, n, k

    def learn(self, inv, case_of_dir, case_mod):
        """Take the durations of a finished invocation once"""
        name, stamp = os.path.basename(inv['dir']), int(mtime(os.path.join(inv['dir'], 'result.txt')))
        if inv['state'] != 'finished' or self.d['seen'].get(name) == stamp:
            return
        self.d['seen'][name], self.changed = stamp, True
        oeda, res, count = inv['flow'] == 'oEDA', results(inv['dir']), {}
        for s in inv['simdirs']:
            case = case_of_dir(s)
            if case not in case_mod or count.get(case, 0) >= 3 or run_result(s, oeda, res) != 'PASS':
                continue
            count[case] = count.get(case, 0) + 1
            log = os.path.join(s, 'sim.log')
            text = tail(log)
            wall = WALL.search(text) if oeda else None
            wall = float(wall.group(1)) if wall else mtime(log) - started(s, oeda) if not oeda else None
            if wall is not None and wall >= 0:
                self.add('%s|%s|%d' % (inv['flow'], case, has_wave(s, oeda)), [int(mtime(log)), round(wall, 1), sim_time(text)])
        for comp in glob.glob(os.path.join(inv['dir'], 'comp_*')):
            case = os.path.basename(comp)[5:]
            if case not in case_mod:
                continue
            if oeda:
                build = read(os.path.join(comp, 'build_dir')).strip()
                a, b, key = mtime(os.path.join(build, 'uvm_oeda.f')), mtime(os.path.join(build, '.build_key')), 'oEDA|build|' + case_mod[case]
                if not build or b < inv['start']:      # an older build was used again
                    continue
            else:
                a, b, key = mtime(os.path.join(comp, 'Makefile')), mtime(os.path.join(comp, 'cstatus.log')), 'VCS|build|' + case
                if read(os.path.join(comp, 'cstatus.log')).strip() != 'PASS':
                    continue
            if a and 0 < b - a < 6 * 3600:
                self.add(key, [int(b), round(b - a, 1), None])

    def save(self, names, write):
        """write(path, text) when something changed; names: the invocation dirs that still exist"""
        kept = {k: v for k, v in self.d['seen'].items() if k in names}
        if self.changed or kept != self.d['seen']:
            self.d['seen'], self.changed = kept, False
            write(self.path, json.dumps(self.d, sort_keys=True))


def plan_of(inv_dir, oeda):
    """({case: runs}, {option: value}) the invocation selected; ({}, {}) when it left no list"""
    plan, opts = {}, {}
    if oeda:
        for line in read(os.path.join(inv_dir, 'case_list.txt')).splitlines():
            p = line.split()
            if line.startswith('#'):
                opts = dict(x.split('=', 1) for x in p[1:] if '=' in x)
            elif len(p) == 2 and p[1].isdigit():
                plan[p[0]] = int(p[1])
    else:
        for path in glob.glob(os.path.join(inv_dir, '*.list')):
            for line in read(path).splitlines():
                m = re.match(r'^testname=(\S+)\s+iter=(\d+)', line)
                if m:
                    plan[m.group(1)] = max(1, int(m.group(2)))
    return plan, opts


def one_run(inv, plan, case_of_dir):
    """wsim -seed / -fsdb: one run per case whatever the list says; it is named <case>_iter0 instead of <case>_<mod|group>_iter<N>"""
    return inv['flow'] != 'oEDA' and any(plan.get(case_of_dir(s), 1) > 1 and run_name(s)[0] == case_of_dir(s) + '_iter0' for s in inv['simdirs'])


def look(inv, plan, opts, case_of_dir, case_mod, now, times):
    """State of every run of an unfinished invocation.
    -> {'cases': [{case, mod, state, runs, done, bad, active: [...], left}], 'left': s or None, 'blind': runs without history, 'phase'}"""
    d, oeda, flow = inv['dir'], inv['flow'] == 'oEDA', inv['flow']
    res, by_case = results(d), {}
    for s in inv['simdirs']:
        by_case.setdefault(case_of_dir(s), {})[run_name(s)[1]] = s
    single = one_run(inv, plan, case_of_dir)
    out, sims, blind, builds, built_mods, running = [], 0.0, 0, {}, set(), []
    for case in list(plan) + sorted(c for c in by_case if c not in plan and c in case_mod):
        mod = case_mod.get(case, '')
        dirs = by_case.get(case, {})
        n = max(1 if single else plan.get(case, 1), max(dirs) + 1 if dirs else 1)
        comp = os.path.join(d, 'comp_' + case)
        row = {'case': case, 'mod': mod, 'runs': n, 'done': 0, 'bad': 0, 'active': [], 'left': None, 'min': 0, 'usual': None, 'log': ''}
        tally = {}
        if case in res:                                     # the build (or its set-up) failed: no run follows
            row.update(state=res[case].lower(), done=n, bad=n)
            log = os.path.join(read(os.path.join(comp, 'build_dir')).strip() or comp, 'compile.log')
            row['log'] = log if os.path.isfile(log) else ''
            out.append(row)
            continue
        owner = '' if oeda or os.path.isfile(os.path.join(comp, 'cstatus.log')) else read(os.path.join(comp, 'shared_with')).strip()
        if owner:                                           # -share_comp: waits for the compile of another case
            comp = os.path.join(d, owner)
        if not os.path.isdir(comp):
            build = 'notstarted'
        elif oeda:
            build = '' if os.path.isfile(os.path.join(comp, 'build_dir')) else 'building'
        else:
            build = '' if os.path.isfile(os.path.join(comp, 'cstatus.log')) else 'building' if os.path.isfile(os.path.join(comp, 'compile.log')) else 'submitted'
        bkey = '%s|build|%s' % (flow, mod if oeda else owner[5:] or case)
        if build and not dirs:
            usual = times.usual(bkey)[0]
            if build != 'notstarted':
                since = mtime(comp) if oeda else mtime(os.path.join(comp, 'Makefile')) or mtime(comp)
                row['min'] = max(0, int((now - since) // 60))
                row['log'] = os.path.join(comp, 'compile.log') if build == 'building' and not oeda else ''
                builds[bkey] = max(0.0, usual - (now - since)) if usual else 0.0
            elif usual:
                builds.setdefault(bkey, usual)
            row['usual'] = usual
        elif oeda:
            built_mods.add(bkey)
        for i in range(n):
            s = dirs.get(i)
            if s is None:
                state = build or 'queued'
            else:
                got = run_result(s, oeda, res)
                log = os.path.join(s, 'sim.log')
                state = ('pass' if got == 'PASS' else 'fail') if got else 'simulating' if os.path.isfile(log) else 'submitted'
                if got and got != 'PASS':
                    row['why'], row['log'] = got.lower(), row['log'] or (log if os.path.isfile(log) else '')
            tally[state] = tally.get(state, 0) + 1
            if state in ('pass', 'fail'):
                continue
            wall, end_ns, k = times.usual_run(flow, case, has_wave(s, oeda) if s else opts.get('wave', '') == 'TRUE')
            left = wall
            if state == 'simulating':
                spent = max(0.0, now - started(s, oeda))
                at = sim_time(tail(log))
                part = at / end_ns if at is not None and end_ns else spent / wall if wall else None
                late = bool(wall) and spent > 1.5 * wall and spent - wall > 60
                pct = min(95, int(100 * part)) if part is not None else None
                if part is not None and wall is not None:
                    left = spent * (1 - part) / part if late and at is not None and 0.05 < part < 1 else max(0.0, wall * (1 - part))
                quiet = int((now - mtime(log)) // 60)
                row['active'].append({'iter': i, 'dir': s, 'log': log, 'min': int(spent // 60), 'pct': pct, 'left': None if left is None or (part or 0) >= 1 else int(left),
                                      'usual': wall, 'late': late, 'quiet': quiet if quiet >= QUIET_MIN else 0, 'at': at})
                running.append(left or 0.0)
            if left is None:
                blind += 1
            else:
                sims += left
        row['done'], row['bad'] = tally.get('pass', 0) + tally.get('fail', 0), tally.get('fail', 0)
        row['state'] = next((k for k in ACTIVE if tally.get(k)), None) or ('fail' if row['bad'] else 'pass')
        out.append(row)
    known = [k for k in builds if k not in built_mods]
    ahead = sum(builds[k] for k in known)
    busy = sum(1 for r in out if r['state'] in ('building', 'submitted') or r['active'])
    par = max(1, int(opts['jobs']) if opts.get('jobs', '').isdigit() else busy)
    total = sum(r['runs'] for r in out)
    done = sum(r['done'] for r in out)
    left = ahead + max(running + [sims / par]) if oeda else max(running + [(ahead + sims) / par])
    return {'cases': out, 'total': total, 'done': done, 'left': int(left) if left > 0 or not blind else None, 'blind': blind,
            'phase': 'merging coverage' if total and done == total else ''}
