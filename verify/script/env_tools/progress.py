#!/usr/bin/env python3
"""progress - where does every module's verification stand right now?

Reads what is on disk (nothing is asked from a running agent) and writes one
snapshot plus its views under sim/progress/:

  status.json      the snapshot (per module: agent state, the 8 stages, feature
                   points, UVC files, reference model, cases, runs, bugs,
                   coverage, open gaps; on top: decisions waiting for the user,
                   alerts, simulations running now, trends, env structure)
  index.html       the dashboard, self-contained (no external resource); reloads itself when something changed and
                   comes back to the same tab, scroll position and opened details. Every
                   section can be collapsed, and one with more than 10 entries scrolls inside
                   itself: 10 / 20 / 50 / All per section or for all of them (both remembered
                   by the browser). Links to the logs work where the browser reaches sim/
  waves/           one viewer file per failed run with a waveform (GTKWave .gtkw, Verdi .rc):
                   interface signals of the module loaded, cursor at the first error
  src/             source pages of the UVC, sequence, test and env files with line numbers and the
                   changes against the generated file / the last commit (src_view.py)
  stamp.js         what the open page looks at to see whether there is something new
  structure/       envdiag.py output: the env structure as it is in the code now, compared
                   with docs/structure/baseline (made again only when a source changed)

Sources: script/uvm_env_config_template.json, json/case/*.json,
docs/features/<mod>/ (feature list, PROGRESS.md), docs/memory/dev|debug/<mod>.md,
docs/memory/leader_taskboard.md, docs/review/, uvc/<mod>/, seq/, test/ and the
wsim / wsim_oeda invocation dirs under sim/ (result.txt, sim.log, coverage.dat;
the urg text reports `cov_<design>[.cfg<N>]/urgReport/dashboard.txt` of a VCS -cm regression),
sim/progress/activity.jsonl (what each sub-agent does now, read by agent_log.py - written by the
.claude/hooks/activity_log.py hook when it is registered) and
sim/progress/history.jsonl (one line per changed snapshot, for the trends);
for the structure pictures and differences the generated SV files, docs/structure/ and
envdiag.py (it never writes to docs/structure/ from here, and logs no checkpoint).
sim/progress/run_times.json keeps how long passed runs took, for the remaining time of a running one.
Measured values (files, runs, coverage) and self-reported ones (feature status,
gaps, bug log) are kept apart on the page; a `partial` point is never counted as
verified. A finish time is estimated for simulations only, never for the verification work.
How the numbers on the overview are counted:
  pass rate            cases whose latest run passed / the cases json/case/*.json selects for it (disabled ones, '#' in
                       the name, never count): oEDA and VCS over the pre-sim (RTL) cases = all without gate_only;
                       post-sim, apart from them, over the gate_post_sim cases, for -l gate and -l post - a case passes
                       a level when the latest run of every corner it ran at passed. Not run, passed without a stimulus,
                       passed without a comparison (every "checked <n> items" line of the run says 0)
                       and older than the code (a UVC, test or sequence file changed after the run) are named next to it
  agents active        sub-agents with a logged action and no end within --active minutes, or longer while
                       a call of theirs or a simulation of their module runs; without the hook estimated from file times (~)
  simulations running  runs with a sim.log and no result inside the wsim / wsim_oeda commands that are not
                       finished; such a command counts as running while it writes (20 min) or has a process here
What the lists and marks mean:
  older than the code  the run was made before the last change of its UVC, test or sequence: rerun it first
  Failing cases        the latest failures of all modules by first error, with one command that reruns the group
  Regression comparison   the last finished regression of a module or group against the one before
  oEDA and VCS disagree   the latest results of a case contradict each other
  unstable             passed and failed in one regression, or changed between the two more than once
                       while the verification code stayed the same (RTL changes are not looked at)
  feature points, bugs    shown with the latest results of the cases they name. A `done` point whose case fails, has no
                       result or does not exist is an alert; an open bug whose cases pass and a fixed one whose case
                       fails get a note; a fix that changed a check shows what it changed (--check: it must
                       name the spec section). The page changes neither the feature list nor the bug log
  Running now          every selected case: not started, waiting for a job (LSF or a local slot), building, queued,
                       simulating, result. Progress = simulated time (else wall time) against the last passed runs of
                       the case: an estimate that stops at 95 %; a case that never passed has none
  no log output for N min   a hint to look at the log - a long quiet phase of a test looks the same
  Agents at work       the task is the description of the dispatch. `no result`: the call was refused or cancelled; one
                       that waits for a permission looks like a running one. Agents that ended or fell silent in the
                       last 12 hours stand below
  tab marks            red dot: failing cases or serious alerts; yellow triangle: warnings or a decision waiting for the user
  Open at the error    starts the viewer with a file of sim/progress/waves/ that is rewritten or removed by the next
                       run: save your own signal lists elsewhere
  history              only what is still under sim/: deleted invocation dirs are gone from the lists (the trends on
                       the overview come from history.jsonl)
sim/progress/ holds log excerpts and copies of the verification sources, never RTL: mind that before passing it on.

Usage (from verify/):
  python3 script/env_tools/progress.py                 # one snapshot + text summary
  python3 script/env_tools/progress.py --watch 60      # refresh every 60 s until Ctrl-C
  python3 script/env_tools/progress.py --text          # text summary only, no page written
  python3 script/env_tools/progress.py --check [<mod> ...]   # format + rule check of the feature / PROGRESS /
                                                       # debug files (exit 1 on a finding); writes nothing
  python3 script/env_tools/progress.py --demo -o <dir>  # page from built-in sample data (layout reference)
  ... --active 15    minutes without a write before a module counts as not being worked on
  ... --root <repo>  another checkout (default: the repo this script lives in)
Read-only outside sim/progress/. Python 3.6+, standard library only.
"""
import argparse
import base64
import glob
import hashlib
import html
import json
import os
import re
import shlex
import shutil
import struct
import subprocess
import sys
import time
import zlib
from urllib.parse import quote

HERE = os.path.dirname(os.path.abspath(__file__))          # verify/script/env_tools
sys.path[:0] = [os.path.join(HERE, 'lib'), HERE]
import cov_gaps      # noqa: E402  (coverage.dat parser, DUT/TB source filter)
import ops_watch     # noqa: E402  (process list)
import agent_log     # noqa: E402  (the sub-agents and what they do)
import case_history  # noqa: E402  (results of the cases over time)
import run_state     # noqa: E402  (states and remaining time of unfinished runs)
import struct_links  # noqa: E402  (source lines of the structure entries)
import urg_groups    # noqa: E402  (covergroups of a urg report)
import src_view      # noqa: E402  (source pages with the changes marked)
import wave_cfg      # noqa: E402  (viewer files that open a waveform at the error)

REPO = os.path.normpath(os.path.join(HERE, '..', '..', '..'))
VERIFY = os.path.join(REPO, 'verify')
SIM = os.path.join(REPO, 'sim')
GEN_BASE = '.gen_base'            # below verify/: the untouched generator output (gen_uvm_env.py)

e = html.escape
STAGES = [('feat', 'Features'), ('uvc', 'UVC components'), ('ref', 'Reference model'), ('tests', 'Tests / seqs'),
          ('oeda', 'oEDA sim / debug'), ('vcs', 'VCS confirm'), ('cov', 'Coverage'), ('review', 'Review / deliver')]
RESULTS = ('oeda', 'vcs', 'gate', 'post')                  # results of a case: pre-sim (RTL) per flow, post-sim (VCS) per level
FEAT_ORDER = [('done', 'done'), ('partial', 'partial'), ('in-dev', 'in dev'), ('confirmed', 'confirmed'), ('proposed', 'proposed')]
FEAT_KEYS = [k for k, _ in FEAT_ORDER]
TS_RE = re.compile(r'_(\d{4})_(\d{2})_(\d{2})_(\d{2})_(\d{2})_(\d{2})')
DATE_RE = re.compile(r'(\d{4}-\d{2}-\d{2})(?:[ T](\d{2}:\d{2}))?')
ENV_STATUS = ('compile_error', 'license_error', 'compile_timeout', 'sim_setup_error')
STUB_MARK = 'TODO: real stimulus'
URG_PAGES = (('dashboard', 'dashboard'), ('hierarchy', 'hierarchy'), ('modules', 'modlist'), ('groups', 'groups'), ('assertions', 'asserts'), ('tests', 'tests'))
STAGE_SEC = {'feat': 'feat', 'uvc': 'uvc', 'ref': 'ref', 'tests': 'tests', 'oeda': 'runs', 'vcs': 'runs', 'cov': 'cov', 'review': 'review'}      # stage -> section of the module page
NEED_SEC = {'Feature list': 'feat', 'Reference model': 'ref', 'VCS tier': 'tests', 'Waiting for user': 'gaps'}
LOGS = {'old': {}, 'new': {}}      # first_error() results of logs that did not change since
NO_BASE = set()                   # (unit, generator time) whose reference copy could not be made


def set_root(root):
    global REPO, VERIFY, SIM
    REPO = os.path.abspath(root)
    VERIFY = os.path.join(REPO, 'verify')
    SIM = os.path.join(REPO, 'sim')
    cov_gaps.REPO, cov_gaps.SIM = REPO, SIM
    ops_watch.REPO, ops_watch.SIM, ops_watch.VERIFY = REPO, SIM, VERIFY


# ------------------------------------------------------------------ small helpers
def read(path):
    try:
        with open(path, encoding='utf-8', errors='replace') as f:
            return f.read()
    except (OSError, IOError):
        return ''


def load_json(path, default):
    try:
        with open(path, encoding='utf-8') as f:
            return json.load(f)
    except (OSError, IOError, ValueError):
        return default


def write_atomic(path, body):
    """Replace a file in one step: a reloading browser or a second progress.py never sees half of it."""
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = '%s.%d.tmp' % (path, os.getpid())
    with open(tmp, 'w', encoding='utf-8', newline='\n') as f:
        f.write(body)
    replace_file(tmp, path)


def replace_file(src, dst):
    for n in range(20):
        try:
            return os.replace(src, dst)
        except PermissionError:          # Windows: another process has the target open right now
            if n == 19:
                raise
            time.sleep(0.1)


def tree_digest(root):
    """Digest of the files below root: a cache cut short by a crash or a killed run does not match its record."""
    h = hashlib.sha256()
    for d, dirs, files in os.walk(root):
        dirs.sort()
        for f in sorted(files):
            if f not in ('.stamp', 'state.json') and not f.endswith('.tmp'):
                h.update(os.path.relpath(os.path.join(d, f), root).encode('utf-8'))
                with open(os.path.join(d, f), 'rb') as fh:
                    h.update(fh.read())
    return h.hexdigest()


def mtime(path):
    try:
        return os.path.getmtime(path)
    except OSError:
        return 0.0


def newest(paths):
    """(mtime, path) of the newest file among files / directory trees"""
    best = (0.0, None)
    for p in paths:
        if os.path.isdir(p):
            for d, _, files in os.walk(p):
                for f in files:
                    m = mtime(os.path.join(d, f))
                    if m > best[0]:
                        best = (m, os.path.join(d, f))
        elif os.path.isfile(p):
            m = mtime(p)
            if m > best[0]:
                best = (m, p)
    return best


def rel(path):
    return os.path.relpath(path, REPO).replace('\\', '/')


def stamp(t, fmt='%m-%d %H:%M'):
    return time.strftime(fmt, time.localtime(t)) if t else '-'


def age_txt(sec):
    m = int(sec // 60)
    return '%d min' % m if m < 60 else ('%d h %02d min' % (m // 60, m % 60) if m < 2880 else '%d d' % (m // 1440))


def pct(a, b):
    return int(round(100.0 * a / b)) if b else None


def clean(cell):
    return re.sub(r'[`*]', '', cell).strip()


def case_cell(cell):
    """Cases column: a * is a wildcard there unless it is markdown (**bold**, *italic*)"""
    return re.sub(r'(?<![\w*])(\*{1,2})([^\s*][^*]*?)\1(?![\w*])', r'\2', cell.replace('`', '')).strip() or '-'


def md_tables(text):
    """every markdown table as (header cells lower-case, rows of cells)"""
    out, cur = [], None
    for line in text.splitlines():
        s = line.strip()
        if s.startswith('|') and s.count('|') >= 2:
            cells = [c.strip() for c in s.strip('|').split('|')]
            if cur is None:
                cur = ([c.lower() for c in cells], [])
            elif not all(re.match(r'^:?-{2,}:?$', c) for c in cells if c):
                cur[1].append(cells)
        elif cur is not None:
            out.append(cur)
            cur = None
    if cur is not None:
        out.append(cur)
    return out


def col(head, *names):
    for n in names:
        for i, h in enumerate(head):
            if n in h:
                return i
    return None


def section_items(text, title_re):
    """list items under every heading matching title_re (up to the next heading)"""
    items, on = [], False
    for line in text.splitlines():
        if re.match(r'^\s*(#{1,6}\s|\*\*[^*]+\*\*\s*:?\s*$)', line):
            on = bool(re.search(title_re, line, re.I))
            continue
        m = re.match(r'^\s*[-*+]\s+(.*\S)', line)
        if on and m and not re.match(r'^(none|n/a|-)\.?$', clean(m.group(1)), re.I) and not clean(m.group(1)).startswith('<'):
            items.append(clean(m.group(1)))
    return items


# ------------------------------------------------------------------ static inputs
def load_config():
    cfg = load_json(os.path.join(VERIFY, 'script', 'uvm_env_config_template.json'), {})
    units, member = [], {}
    for s in cfg.get('subsystems') or []:
        if isinstance(s, dict) and s.get('name'):
            member.update((str(x).lower(), 'subsystem ' + s['name'].lower()) for x in s.get('members') or [])
    for m in cfg.get('modules') or []:
        if isinstance(m, dict) and m.get('name'):
            name = m['name'].lower()
            level = ' + '.join(x for x in ('block' if m.get('has_tb_top') else '', member.get(name, '')) if x) or 'system'
            units.append({'name': name, 'kind': 'module', 'level': level, 'adapter': m.get('adapter_type') or ''})
    for s in cfg.get('subsystems') or []:
        if isinstance(s, dict) and s.get('name'):
            units.append({'name': s['name'].lower(), 'kind': 'subsystem', 'adapter': '',
                          'members': [str(x).lower() for x in s.get('members') or []],
                          'level': 'subsystem (%s)' % ' + '.join(s.get('members') or [])})
    return cfg.get('project_name') or 'chip', units


def load_cases(name):
    """[(case, UVM_TESTNAME, iteration)] of json/case/<name>.json without the disabled ones"""
    d = load_json(os.path.join(VERIFY, 'json', 'case', name + '.json'), {})
    out = []
    for case, v in (d.get('tests') or {}).items():
        if isinstance(v, dict) and '#' not in case:
            try:
                it = int(v.get('iteration') or 1)
            except ValueError:
                it = 1
            out.append((case, v.get('UVM_TESTNAME') or case, it))
    return out


def case_levels(name):
    """({case: (pre-sim, post-sim)}, number of disabled cases) of json/case/<name>.json"""
    tests = load_json(os.path.join(VERIFY, 'json', 'case', name + '.json'), {}).get('tests') or {}
    return run_state.selection(tests), sum(1 for c in tests if '#' in c)


def flow_order(flow):
    return {'oEDA': 0, 'VCS': 1}.get(flow, 2), flow


def result_key(flow):
    """Which result of a case row a flow belongs to: oeda, vcs, gate, post"""
    return flow.split()[1] if ' ' in flow else flow.lower()


def parse_features(name):
    path = os.path.join(VERIFY, 'docs', 'features', name, name + '_features.md')
    text = read(path)
    feats = []
    for head, rows in md_tables(text):
        ci = col(head, 'status')
        if ci is None:
            continue
        cid, cdesc, cmeth = col(head, 'id'), col(head, 'desc', 'feature', 'point'), col(head, 'method')
        ccase, cev = col(head, 'case', 'test'), col(head, 'evidence')
        for r in rows:
            def g(i):
                return (clean(r[i]) if i is not None and i < len(r) else '') or '-'
            raw = g(ci)
            st = raw.lower()
            key = next((k for k in ('in-dev', 'proposed', 'confirmed', 'partial', 'done') if st.startswith(k)), None)
            if key is None and st.startswith('in dev'):
                key = 'in-dev'
            extra = raw[len(key):].strip(' -:;,') if key else raw
            ev = g(cev)
            feats.append({'id': g(cid), 'desc': g(cdesc), 'method': g(cmeth), 'status': key or 'other', 'cases': case_cell(r[ccase]) if ccase is not None and ccase < len(r) else '-',
                          'evidence': ' - '.join(x for x in (extra, ev if ev != '-' else '') if x) or '-',
                          'raw': raw, 'missing': extra if key else '', 'ev': ev})
    if not feats:        # no table: list items carrying a status word
        for line in text.splitlines():
            m = re.match(r'^\s*[-*+]\s+(.*)', line)
            s = re.search(r'\b(proposed|confirmed|in-dev|partial|done)\b', line, re.I)
            if m and s:
                body = clean(m.group(1))
                fid = re.match(r'^([A-Za-z]+[-_]?\d+)\b[:.\s-]*', body)
                feats.append({'id': fid.group(1) if fid else '-', 'desc': body[fid.end():] if fid else body, 'method': '-',
                              'status': s.group(1).lower(), 'cases': '-', 'evidence': '-'})
    counts = {k: sum(1 for f in feats if f['status'] == k) for k in FEAT_KEYS}
    cols = [h for h, rows in md_tables(text) if col(h, 'status') is not None]
    return {'path': path if text else None, 'list': feats, 'counts': counts, 'cols': cols[0] if cols else None}


def parse_memory(path):
    """## <date> <title> entries with their '- Key: value' lines"""
    out, cur = [], None
    for line in read(path).splitlines():
        m = re.match(r'^##\s+(\d{4}-\d{2}-\d{2})\s+(.*\S)', line)
        if m:
            cur = {'date': m.group(1), 'title': clean(m.group(2)), 'f': {}}
            out.append(cur)
            continue
        k = re.match(r'^\s*[-*]\s+\**([A-Za-z ]+?)\**\s*:\s*(.*)', line)
        if cur is not None and k:
            cur['f'][k.group(1).strip().lower()] = clean(k.group(2))
    return out


def check_changed(entry):
    """what a bug fix changed in the checks: '' = nothing, or an entry older than the field"""
    v = entry['f'].get('check changed')
    if v is None or re.match(r'(no|none|-)\s*([-.,;:(].*)?$', v, re.I):
        return ''
    if not v or v.startswith('<'):    # not filled in yet: normal while the bug is open
        return '' if re.match(r'open\b', entry['f'].get('status', ''), re.I) else '(not filled in)'
    return v


CKPT_RE = re.compile(r'^\s*(?:[-*+]\s+)?\**(\d{4}-\d{2}-\d{2}(?:[ T]\d{2}:\d{2})?)\**\s*(?:\[(\w+)\])?\s*[:|\-]?\s*(.*\S)')


def checkpoints(path):
    """dated one-line records: [(date [time], '[stage] text')]"""
    out = []
    text = read(path)
    lines = section_items(text, r'checkpoints') if re.search(r'^#{1,6}\s+Checkpoints\s*$', text, re.I | re.M) else text.splitlines()
    for line in lines:
        m = CKPT_RE.match(line)
        if m and not line.lstrip().startswith('#'):
            out.append((m.group(1).replace('T', ' '), ('[%s] ' % m.group(2) if m.group(2) else '') + clean(m.group(3))))
    return out


def section_kv(text, title_re):
    """'- Key: value' lines under the heading matching title_re -> {key: value}"""
    out = {}
    for item in section_items(text, title_re):
        k, sep, v = item.partition(':')
        if sep and not v.strip().startswith('<'):
            out[k.strip().lower()] = v.strip()
    return out


def parse_date(text):
    m = DATE_RE.search(text or '')
    try:
        return time.mktime(time.strptime('%s %s' % (m.group(1), m.group(2) or '00:00'), '%Y-%m-%d %H:%M')) if m else 0
    except (ValueError, OverflowError):
        return 0


def taskboard():
    rows = []
    for head, body in md_tables(read(os.path.join(VERIFY, 'docs', 'memory', 'leader_taskboard.md'))):
        cm, co, cs, cd, ct = col(head, 'module', 'scope'), col(head, 'owner', 'agent'), col(head, 'status'), col(head, 'date'), col(head, 'task')
        if cm is None or cs is None:
            continue
        for r in body:
            def g(i):
                return clean(r[i]) if i is not None and i < len(r) else ''
            rows.append({'scope': g(cm), 'owner': g(co), 'status': g(cs), 'date': g(cd), 'task': g(ct)})
    return rows


# ------------------------------------------------------------------ UVC files
def uvc_baseline(unit):
    """dir holding the untouched generator output of this UVC: the generator's own copy, else (environment of
    an older generator) generated again (cached under sim/progress/.baseline)"""
    kept = os.path.join(VERIFY, GEN_BASE, 'uvc', unit['name'])
    if os.path.isdir(kept):
        return kept
    gen = os.path.join(VERIFY, 'script', 'env_tools', 'gen_uvc.py')
    base = os.path.join(SIM, 'progress', '.baseline', '%s_%s' % (unit['name'], unit['adapter'] or 'none'))
    tag = os.path.join(base, '.stamp')
    if not os.path.isfile(gen):
        return None
    if (unit['name'], mtime(gen)) in NO_BASE:
        return None
    if mtime(tag) < mtime(gen) or read(tag).strip() != tree_digest(base):
        NO_BASE.add((unit['name'], mtime(gen)))
        shutil.rmtree(base, ignore_errors=True)
        cmd = [sys.executable, gen, '-n', unit['name'], '-o', base, '--yes'] + (['-t', unit['adapter']] if unit['adapter'] else [])
        try:
            r = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=60)
        except (OSError, subprocess.SubprocessError):
            return None
        if r.returncode != 0:
            return None
        write_atomic(tag, tree_digest(base) + '\n')
        NO_BASE.discard((unit['name'], mtime(gen)))
    return base


def base_of(unit):
    if 'base' not in unit:
        unit['base'] = uvc_baseline(unit)
    return unit['base']


def source_files(units):
    """{path below verify/: generated counterpart or None} of the files that get a source page"""
    out = {}
    for u in units:
        root = os.path.join(VERIFY, 'uvc', u['name'])
        if u['kind'] == 'module' and os.path.isdir(root):
            base = base_of(u)
            for d, _, fs in os.walk(root):
                for f in fs:
                    if f.endswith(('.sv', '.svh')):
                        q = os.path.join(d, f)
                        ref = os.path.join(base, os.path.relpath(q, root)) if base else None
                        out[os.path.relpath(q, VERIFY).replace(os.sep, '/')] = ref if ref and os.path.isfile(ref) else None
    for k in ('seq', 'test', 'env'):
        for q in glob.glob(os.path.join(VERIFY, k, '*.sv*')):
            if q.endswith(('.sv', '.svh')):
                ref = os.path.join(VERIFY, GEN_BASE, k, os.path.basename(q))
                out[k + '/' + os.path.basename(q)] = ref if os.path.isfile(ref) else None
    return out


def own_writes(unit, paths):
    """The files among paths (files or trees) that somebody edited after the generator wrote them.

    A file counts when it differs from the untouched generator output. Without one (a file of an environment
    of an older generator outside uvc/, a file added by hand): one written within a minute of json/module.json
    or of an unchanged file of this UVC came from the generator (or the checkout)."""
    root = os.path.join(VERIFY, 'uvc', unit['name'])
    base = base_of(unit) if unit['kind'] == 'module' and os.path.isdir(root) else None
    born, out, rest = [mtime(os.path.join(VERIFY, 'json', 'module.json'))], [], []
    for p in paths:
        for f in [os.path.join(d, x) for d, _, fs in os.walk(p) for x in fs] if os.path.isdir(p) else [p]:
            ref = os.path.join(base, os.path.relpath(f, root)) if base and f.startswith(root + os.sep) else \
                os.path.join(VERIFY, GEN_BASE, os.path.relpath(f, VERIFY))
            if os.path.isfile(ref) and same_code(ref, f):
                born.append(mtime(f))
            elif os.path.isfile(ref) or (base and f.startswith(root + os.sep)):
                out.append(f)
            else:
                rest.append(f)
    return out + [f for f in rest if not any(abs(mtime(f) - t) <= 60 for t in born)]


def same_code(ref, path):
    """Nothing but comments and blank lines differ (e.g. a stub of an older generator)"""
    code = lambda p: [l for l in (re.sub(r'//.*', '', x).strip() for x in read(p).splitlines()) if l and not re.match(r'`(ifn?def|endif)\b', l)]
    return norm_lines(ref) == norm_lines(path) or code(ref) == code(path)


def sva_count(text):
    """(assertions, cover properties) of a source, comments left out"""
    text = re.sub(r'//[^\n]*|/\*.*?\*/', '', text, flags=re.S)
    return [len(re.findall(r'\b%s\s+property\b' % k, text)) for k in ('assert', 'cover')]


def silent_asserts(text):
    """[(line, label)] of the assertions whose failure is no UVM error: no else branch, or one that only prints. The flows count
    UVM_ERROR and UVM_FATAL, so such a case passes. An else branch that calls something unknown is taken as right"""
    text = re.sub(r'//[^\n]*|/\*.*?\*/', lambda m: re.sub(r'[^\n]', ' ', m.group(0)), text, flags=re.S)
    starts = list(re.finditer(r'(?:\b(\w+)\s*:\s*)?\bassert\s+property\b', text))
    out = []
    for m in starts:
        end = re.compile(r'\b(?:assert|assume|cover|restrict)\s+(?:property|sequence)\b|(?<!\w)(?:property|sequence)\s+\w+|`(?:endif|else|elsif|ifn?def)\b').search(text, m.end())
        body = text[m.end():end.start() if end else len(text)]
        alt = re.search(r'\belse\b(.*)', body, re.S)
        if not alt or (not re.search(r'uvm_(?:report_)?(?:error|fatal)\b', alt.group(1)) and
                       re.search(r'\$(?:error|warning|info|display|fatal|write)\b|uvm_(?:report_)?(?:info|warning)\b', alt.group(1))):
            out.append((text.count('\n', 0, m.start()) + 1, m.group(1) or 'an assertion without a name'))
    return out


def norm_lines(path):
    return [l.rstrip() for l in read(path).splitlines()]


def uvc_files(unit, now, active_s, pages):
    src = os.path.join(VERIFY, 'uvc', unit['name'], 'src')
    if unit['kind'] != 'module' or not os.path.isdir(src):
        return []
    base = base_of(unit)
    out = []
    for f in sorted(os.listdir(src)):
        p = os.path.join(src, f)
        if not f.endswith(('.sv', '.svh')) or not os.path.isfile(p):
            continue
        cur = norm_lines(p)
        ref = os.path.join(base, 'src', f) if base else None
        shown = pages.get('uvc/%s/src/%s' % (unit['name'], f)) or {}
        if ref and os.path.isfile(ref):
            add, rem = shown['gen'] if shown.get('gen') else src_view.compare(norm_lines(ref), cur)[0::2]
            add = add if isinstance(add, int) else len(add)
            changed, state = '+%d / -%d' % (add, rem), ('pending' if add + rem == 0 or same_code(ref, p) else 'done')
        elif base:
            changed, state = '+%d' % len(cur), 'done'
            add = len(cur)
        else:
            changed, state, add = '?', 'na', 0
        m = mtime(p)
        if state == 'done' and now - m <= active_s:
            state = 'active'
        text = '\n'.join(cur)
        facts = []
        sva = sva_count(text)
        for n, label in ((len(re.findall(r'\bcovergroup\b', text)), 'covergroup'), (sva[0], 'SVA'), (sva[1], 'cover property'), (len(re.findall(r'\bconstraint\b', text)), 'constraint')):
            if n or (label == 'cover property' and sva[0]):
                facts.append('%d %s' % (n, label))
        if 'TODO' in text:
            facts.append('%d TODO' % text.count('TODO'))
        note = ['added by hand'] if (base and not (ref and os.path.isfile(ref))) else (['generated stub'] if state == 'pending' else [])
        out.append({'name': f, 'page': page_path(shown), 'git': shown.get('git'), 'state': state, 'changed': changed, 'last': stamp(m) if state != 'pending' else '-',
                    'note': note[0] if note else '', 'facts': ', '.join(facts)})
    return out


def page_path(shown):
    return 'sim/progress/src/' + shown['page'] if shown else ''


def ref_model(unit, texts, kv=None):
    root = os.path.join(VERIFY, 'uvc', unit['name'])
    files = [p for p in glob.glob(os.path.join(root, '**', '*'), recursive=True)
             if os.path.isfile(p) and re.search(r'(ref[_]?model|refmod|_rm\.sv$)', os.path.basename(p), re.I)]
    said = ''
    for t in texts:
        for line in t.splitlines():
            if re.search(r'ref(erence)?[ _-]?model', line, re.I) and not line.lstrip().startswith('#'):
                said = clean(line.lstrip(' -*+|'))
    kv = kv or {}
    rm = {'state': 'na', 'file': '-', 'integrated': '-', 'last': '-', 'said': said[:240] or '-',
          'assessment': kv.get('assessment', '-'), 'plan': kv.get('plan', '-'), 'rstatus': kv.get('status', '-'), 'note': ['no reference model file']}
    if rm['assessment'].lower().startswith('not needed'):
        rm['note'] = ['not needed (self-reported)']
    elif rm['plan'].lower().startswith('submitted'):
        rm.update(state='blocked', note=['plan waits for your approval'])
    elif rm['assessment'].lower().startswith('needed'):
        rm.update(state='pending', note=['needed, file not written yet'])
    if files:
        f = max(files, key=mtime)
        stem = os.path.splitext(os.path.basename(f))[0]
        users = [os.path.basename(p) for p in glob.glob(os.path.join(root, '**', '*.sv'), recursive=True)
                 if p != f and stem in read(p)]
        rm.update(state='done' if users else 'active', file=', '.join(rel(x) for x in files),
                  integrated=['referenced in %s', ', '.join(sorted(users)[:4])] if users else 'not referenced by any UVC file yet',
                  last=stamp(mtime(f)))
        rm['note'] = rm['integrated']
    return rm


def seq_bodies(name):
    """seq class name -> 'filled' | 'stub' | 'empty' (nothing but super calls and messages, as generated)"""
    out = {}
    for path in glob.glob(os.path.join(VERIFY, 'seq', '*%s*.sv' % name)):
        for m in re.finditer(r'^\s*class\s+(\w+)\b(.*?)^\s*endclass', read(path), re.S | re.M):
            body = re.search(r'\btask\s+body\b[^;]*;(.*?)\bendtask', m.group(2), re.S)
            code = re.sub(r'//[^\n]*|/\*.*?\*/|\bsuper\.body\s*\(\s*\)\s*;|`uvm_info\s*\([^\n]*', '', body.group(1), flags=re.S) if body else 'x'
            out[m.group(1)] = 'stub' if STUB_MARK in m.group(2) else ('filled' if code.strip() else 'empty')
    return out


# ------------------------------------------------------------------ simulation runs
UVM_AT_RE = re.compile(r'^(?:UVM_ERROR|UVM_FATAL)\s+(?:(\S+)\((\d+)\)\s+)?@\s*([\d.]+\s?\w*)\s*:\s*(\S+)')


def first_error(log, before=4, after=4):
    """The first error of a log: {sig, line, time, comp, src, text: [[line number, text]...]}, None without one"""
    prev, hit = [], None
    try:
        with open(log, encoding='utf-8', errors='replace') as f:
            for n, line in enumerate(f, 1):
                line = line.rstrip()
                if hit:
                    hit['text'].append([n, line[:300]])
                    if n >= hit['line'] + after:
                        break
                    continue
                if re.match(r'^\s*(UVM_ERROR|UVM_FATAL)\s+(?!:)', line) or line.startswith('%Error') or line.startswith('Error-['):
                    m = UVM_AT_RE.match(line.strip())
                    hit = {'sig': re.sub(r'^\s*(UVM_\w+)\s+\S+\(\d+\)\s+@', r'\1 @', line.strip())[:170], 'line': n,
                           'time': m.group(3) if m else '', 'comp': m.group(4) if m else '',
                           'src': '%s:%s' % (os.path.basename(m.group(1)), m.group(2)) if m and m.group(1) else '',
                           'text': prev + [[n, line[:300]]]}
                    continue
                prev = (prev + [[n, line[:300]]])[-before:] if before else []
    except (OSError, IOError):
        return None
    return hit


def known_error(log, after=4):
    """first_error() of a log, read again only when the log changed"""
    try:
        st = os.stat(log)
    except OSError:
        return None
    key = 'v1|%d|%s|%d|%d' % (after, log, st.st_size, int(st.st_mtime * 1000))
    if key not in LOGS['new']:
        LOGS['new'][key] = LOGS['old'][key] if key in LOGS['old'] else first_error(log, after=after)
    return LOGS['new'][key]


def compared(log):
    """Comparisons a run reports ("checked <n> items" of every scoreboard and of `SEQ_CHECK_EQ, added up); None when none says so"""
    try:
        st = os.stat(log)
    except OSError:
        return None
    key = 'c1|%s|%d|%d' % (log, st.st_size, int(st.st_mtime * 1000))
    if key not in LOGS['new']:
        got = re.findall(r'\bchecked (\d+) items\b', run_state.tail(log, 1000000))      # printed in report_phase
        LOGS['new'][key] = LOGS['old'][key] if key in LOGS['old'] else sum(int(n) for n in got) if got else None
    return LOGS['new'][key]


def blind_cases(invs, case_mod):
    """{case: [flow, ...]} of the cases whose latest run on a flow passed while no iteration compared anything"""
    last, out = {}, {}
    for inv in invs:                                    # oldest first
        got = {}
        for c, s in inv['runs']:
            if c in case_mod:
                got.setdefault(c, []).append(s)
        last.update({(c, inv['flow']): (inv, v) for c, v in got.items()})
    dirs = {}
    for (case, flow), (inv, states) in sorted(last.items(), key=lambda x: (x[0][0], flow_order(x[0][1]))):
        if any(s != 'PASS' for s in states):
            continue
        if inv['dir'] not in dirs:
            dirs[inv['dir']] = {}
            for s in inv['simdirs']:
                dirs[inv['dir']].setdefault(sim_case(s, case_mod), []).append(s)
        counts = [compared(os.path.join(s, 'sim.log')) for s in dirs[inv['dir']].get(case, [])]
        counts = [n for n in counts if n is not None]
        if counts and not any(counts):
            out.setdefault(case, []).append(flow)
    return out


AT_RE = re.compile(r'([\w./\\:~-]+\.svh?)(?:\((\d+)\)|"?,\s*(\d+)|:(\d+))')


def source_at(err, pages, names):
    """[source page, line] of the first place below verify/ that an error names, [] without one"""
    for n, text in err['text'] if err else []:
        if n < err['line']:
            continue
        for m in AT_RE.finditer(text):
            path = os.path.normpath(m.group(1)).replace('\\', '/')
            path = path.rsplit('verify/', 1)[-1]
            path = path if path in pages else names.get(os.path.basename(path), '')
            if path:
                return [page_path(pages[path]), int(m.group(2) or m.group(3) or m.group(4))]
    return []


def tail_lines(log, count=10):
    """Last lines of a log without line numbers (a failed run whose log names no error)"""
    try:
        with open(log, 'rb') as f:
            f.seek(0, 2)
            f.seek(max(0, f.tell() - 8000))
            return [['', l.rstrip()[:300]] for l in f.read().decode('utf-8', 'replace').splitlines() if l.strip()][-count:]
    except (OSError, IOError):
        return []


def last_line(log):
    try:
        with open(log, 'rb') as f:
            f.seek(0, 2)
            f.seek(max(0, f.tell() - 4000))
            lines = [l.strip() for l in f.read().decode('utf-8', 'replace').splitlines() if l.strip()]
            return lines[-1][:170] if lines else ''
    except (OSError, IOError):
        return ''


def case_of(run, case_mod):
    """case key of a run name: wsim writes "<case>_iter<N>" or "<case>_<mod|group>_iter<N>", wsim_oeda the case"""
    if run in case_mod:
        return run
    base = re.sub(r'_iter\d+$', '', run).rstrip('_')
    if base in case_mod:
        return base
    hits = [c for c in case_mod if base.startswith(c + '_')]
    return max(hits, key=len) if hits else run


def has_process(d, start, now, procs):
    """Is one of the flow / simulator processes of this machine working for this invocation dir?"""
    d, sim = os.path.realpath(d), os.path.realpath(SIM)
    for pid, elapsed, args in procs or []:
        try:
            cwd = os.readlink('/proc/%d/cwd' % pid)
        except (OSError, AttributeError):        # another user's process, already gone, or no /proc
            continue
        if cwd == d or cwd.startswith(d + os.sep):
            return True
        # wsim_oeda stays in sim/ (and builds in oeda_build/): it started when the dir got its time stamp
        if cwd == sim and 'wsim' in args and start and elapsed >= 0 and abs(now - elapsed - start) <= 15:
            return True
    return False


def simulating(simdirs, oeda, ended, case_mod, now):
    """[{case, dir, log, min}] of the runs of an unfinished invocation that have a log but no result yet"""
    out = []
    for s in simdirs:
        log = os.path.join(s, 'sim.log')
        run = re.match(r'^(?:[A-Z]+_)?sim_(.*_iter\d+)', os.path.basename(s))
        if not os.path.isfile(log) or (os.path.isfile(os.path.join(s, 'result.line')) if oeda else run and run.group(1) in ended):
            continue
        out.append({'case': sim_case(s, case_mod) or os.path.basename(s), 'dir': rel(s), 'log': rel(log), 'age': int((now - mtime(log)) // 60)})
    return sorted(out, key=lambda x: x['dir'])


def scan_invocations(case_mod, now, stall_s, procs):
    """every wsim / wsim_oeda invocation dir whose cases belong to a known module"""
    invs = []
    for d in glob.glob(os.path.join(SIM, 'uvm_scratch_*')):
        if not os.path.isdir(d):
            continue
        base = os.path.basename(d)
        oeda = base.startswith('uvm_scratch_oeda_')
        rest = base[len('uvm_scratch_oeda_' if oeda else 'uvm_scratch_'):]
        ts = TS_RE.search(rest)
        target = rest[:ts.start()] if ts else rest
        res = os.path.join(d, 'result.txt')
        runs, closed, ended = [], False, set()
        for line in read(res).splitlines():
            if line.startswith('pass rate is:'):
                closed = True
                continue
            p = line.split()
            if len(p) >= 2:
                ended.add(p[0])
                runs.append((p[0] if oeda else case_of(p[0], case_mod), p[1]))
        simdirs = [s for s in glob.glob(os.path.join(d, 'sim_*_iter*' if oeda else '*sim_*_iter*')) if os.path.isdir(s)]
        started = set(sim_case(s, case_mod) for s in simdirs)
        cases = set(c for c, _ in runs) | started | set(os.path.basename(c)[5:] for c in glob.glob(os.path.join(d, 'comp_*')))
        mods = set(case_mod[c] for c in cases if c in case_mod)
        if not mods:
            continue
        if ts:
            try:
                start = time.mktime(tuple(int(x) for x in ts.groups()) + (0, 0, -1))
            except (ValueError, OverflowError):
                start = 0
        else:
            start = min([mtime(c) for c in glob.glob(os.path.join(d, 'comp_*'))] or [mtime(d)])
        last = max([mtime(res), mtime(d)] + [mtime(s) for s in simdirs] + [mtime(os.path.join(s, 'sim.log')) for s in simdirs])
        if closed:
            state = 'finished'
        elif now - last <= stall_s or has_process(d, start, now, procs):
            state = 'running'
        else:
            state = 'aborted'
        if not closed and oeda:       # runs finished so far sit in the run dirs
            done_dirs = [s for s in simdirs if os.path.isfile(os.path.join(s, 'result.line'))]
            runs = runs + [tuple(read(os.path.join(s, 'result.line')).split()[:2]) for s in done_dirs
                           if len(read(os.path.join(s, 'result.line')).split()) >= 2]
        flow, level = ('oEDA', '') if oeda else run_state.vcs_flow(d, simdirs)
        plan, opts = run_state.plan_of(d, oeda) if state != 'finished' else ({}, {})
        mods |= set(case_mod[c] for c in plan if c in case_mod)
        invs.append({'dir': d, 'flow': flow, 'level': level, 'target': target, 'runs': runs, 'state': state, 'plan': plan, 'opts': opts,
                     'start': start, 'end': mtime(res) if closed else last, 'mods': sorted(mods), 'simdirs': simdirs,
                     'now': simulating(simdirs, oeda, ended, case_mod, now) if state == 'running' else [],
                     'cov': bool(glob.glob(os.path.join(d, 'sim_*_iter*', 'coverage.dat')))})
    return sorted(invs, key=lambda i: i['end'])


def sim_case(path, case_mod):
    """case of a run dir: sim_<case>_iterN (oEDA), [REALCORE_|FAKECORE_]sim_<run name>_<level> (VCS)"""
    m = re.match(r'^(?:[A-Z]+_)?sim_(.*_iter\d+)', os.path.basename(path))
    return case_of(re.sub(r'_iter\d+$', '', m.group(1)), case_mod) if m else ''


def run_info(inv, case, result, case_mod):
    """Where to look at the result of one case in one invocation: log, first error, seed, waveform, rerun command.
    With several iterations it is the first failed one (the newest when all passed)."""
    oeda = inv['flow'] == 'oEDA'
    info = {'flow': inv['flow'], 'result': result, 'dir': rel(inv['dir']), 'log': '', 'seed': '', 'wave': '', 'err': None, 'tail': [], 'iters': 0}
    dirs = sorted((s for s in inv['simdirs'] if sim_case(s, case_mod) == case), key=mtime)
    info['iters'] = len(dirs)
    pick = None
    if oeda:
        lines = {s: read(os.path.join(s, 'result.line')).split() for s in dirs}
        pick = next((s for s in dirs if len(lines[s]) > 1 and lines[s][1] != 'PASS'), None)
        m = re.search(r'seed=(\d+)', ' '.join(lines.get(pick or (dirs[-1] if dirs else ''), [])))
        info['seed'] = m.group(1) if m else ''
        if pick:
            info['err'] = known_error(os.path.join(pick, 'sim.log'))
    elif result != 'pass':
        for s in dirs:
            info['err'] = known_error(os.path.join(s, 'sim.log'))
            if info['err']:
                pick = s
                break
    pick = pick or (dirs[-1] if dirs else None)
    if pick and os.path.isfile(os.path.join(pick, 'sim.log')):
        info['log'], info['dir'] = rel(os.path.join(pick, 'sim.log')), rel(pick)
        if not oeda:
            with open(os.path.join(pick, 'sim.log'), encoding='utf-8', errors='replace') as f:
                m = re.search(r'\+ntb_random_seed=(\d+)', f.read(200000))      # simv prints its command line first
            info['seed'] = m.group(1) if m else ''
        waves = [w for w in sorted(glob.glob(os.path.join(pick, 'wave.fst' if oeda else '*.fsdb'))) if os.path.getsize(w)]
        info['wave'] = rel(waves[0]) if waves else ''
    elif result != 'pass':                       # no simulation: the compile log
        comp = os.path.join(inv['dir'], 'comp_' + case)
        log = os.path.join(read(os.path.join(comp, 'build_dir')).strip() or comp, 'compile.log')
        if os.path.isfile(log):
            info['log'], info['err'] = rel(log), known_error(log, after=6)
    if result != 'pass' and info['log'] and not info['err']:
        info['tail'] = tail_lines(os.path.join(REPO, info['log']))
    # the flow writes the rerun commands of a failed group with its plusargs; otherwise case + seed
    cmds = [l.strip() for l in read(os.path.join(inv['dir'], 'fail_rerun.txt' if oeda else 'fail_wave.txt')).splitlines()
            if re.search(r'\s-c\s+%s(\s|$)' % re.escape(case), l)] if result != 'pass' else []
    own = [l for l in cmds if info['seed'] and re.search(r'-seed\s+%s(\s|$)' % info['seed'], l)]
    info['rerun'] = (own or cmds or ['./%s -c %s%s%s' % ('wsim_oeda' if oeda else 'wsim', case, '' if oeda else ' -fsdb',
                                                         ' -seed ' + info['seed'] if info['seed'] else '')])[0]
    if inv.get('level') and not re.search(r'\s-l\s', info['rerun']):       # written by a wsim older than 2026-12-25
        info['rerun'] = re.sub(r'(\s-c\s+\S+)', lambda m: m.group(1) + inv['level'], info['rerun'], count=1)
    return info


def wave_command(info):
    """Shell command that opens the waveform of a run, relative to sim/"""
    if not info['wave']:
        return ''
    path = shlex.quote(os.path.relpath(os.path.join(REPO, info['wave']), SIM).replace('\\', '/'))
    if info['flow'] == 'oEDA':
        return '%s %s' % (next((v for v in ('gtkwave', 'surfer') if shutil.which(v)), 'gtkwave'), path)
    return 'verdi -ssf %s' % path


def view_file(info, mods):
    """Viewer file of a failed run below sim/progress/waves/; '' when the viewer or the waveform allows none.
    Made again only when the waveform, an interface or wave_cfg.py is newer."""
    oeda = info['flow'] == 'oEDA'
    if info['result'] == 'pass' or not info['wave'] or (oeda and not info['open'].startswith('gtkwave ')):
        return ''
    wave = os.path.join(REPO, info['wave'])
    out = os.path.join(SIM, 'progress', 'waves', os.path.relpath(os.path.dirname(wave), SIM) + ('.gtkw' if oeda else '.rc'))
    ifs = [(m, os.path.join(VERIFY, 'uvc', m, 'src', m + '_if.sv')) for m in mods]
    if mtime(out) > max([mtime(wave), mtime(wave_cfg.__file__)] + ([] if oeda else [mtime(p) for _, p in ifs])):
        return out
    at = info['err']['time'] if info['err'] else ''
    try:
        if oeda:
            made = wave_cfg.write_gtkw(wave, out, mods, at)
        else:
            tops = [read(p) for p in glob.glob(os.path.join(VERIFY, 'tb_top', 'tb_top', 'tb_top_*.sv'))]
            made = wave_cfg.write_rc(wave, out, [(m, read(p)) for m, p in ifs], at, tops)
    except (OSError, ValueError, IndexError, struct.error, zlib.error):      # still being written, damaged, not readable
        return ''
    return out if made else ''


def view_command(info, view):
    """The open command of the run with its viewer file"""
    if not view:
        return ''
    return '%s %s%s' % (info['open'], '' if info['flow'] == 'oEDA' else '-sswr ', shlex.quote(os.path.relpath(view, SIM).replace('\\', '/')))


def drop_old_views(keep):
    """Remove the viewer files of runs that are no longer the latest failed ones"""
    for d, _, files in os.walk(os.path.join(SIM, 'progress', 'waves'), topdown=False):
        try:
            for f in files:
                if f.endswith(('.gtkw', '.rc')) and os.path.join(d, f) not in keep:
                    os.remove(os.path.join(d, f))
            if not os.listdir(d):
                os.rmdir(d)
        except OSError:                          # another progress.py was faster, or the file is open
            pass


def cov_of(inv, cases, cache):
    """DUT coverage of the given cases in one oEDA invocation: {page: [hit, total]}, holes, stuck bits"""
    dats = [p for c in sorted(cases) for p in glob.glob(os.path.join(inv['dir'], 'sim_%s_iter*' % c, 'coverage.dat'))]
    if not dats:
        return None
    key = 'v5|%s|%s|%d' % (os.path.basename(inv['dir']), ','.join(sorted(cases)), int(max(mtime(p) for p in dats)))
    if key in cache:
        return cache[key]
    points = {}
    for p in dats:
        cov_gaps.parse_dat(p, points)
    uvm_home = os.environ.get('UVM_HOME', '')
    stats, holes, tog = {}, [], {}
    for count, a in points.values():
        fname = a.get('filename', '?')
        if cov_gaps.is_tb_source(fname, uvm_home):
            continue
        page = a.get('page', 'v_?').split('/')[0]
        st = stats.setdefault(page, [0, 0])
        st[1] += 1
        st[0] += 1 if count > 0 else 0
        if page.startswith('v_toggle'):
            m = cov_gaps.TOGGLE_DIR_RE.match(a.get('comment', '?'))
            sig = (a.get('hier', '') + '.' if a.get('hier') else '') + (m.group('sig') if m else a.get('comment', '?'))
            tog[sig] = tog.get(sig, 0) + count
        elif count == 0 and not page.startswith('v_cover'):
            holes.append(['%s:%s' % (os.path.basename(fname), a.get('lineno', '?')), page[2:], a.get('comment', '')[:80]])
    stuck = sorted(s for s, n in tog.items() if n == 0)
    res = {'stats': stats, 'holes': sorted(holes)[:30], 'nholes': len(holes), 'stuck': stuck[:20], 'nstuck': len(stuck)}
    cache[key] = res
    return res


def last_checkpoint(a):
    """Newest checkpoint of the sub-agent's module in the file its type writes: [when, text, written since it started] or None"""
    path = {'dev_agent': ('docs', 'features', a['mod'], 'PROGRESS.md'), 'debug_agent': ('docs', 'memory', 'debug', a['mod'] + '.md')}.get(a['type'])
    rows = checkpoints(os.path.join(VERIFY, *path)) if path and a['mod'] else []
    if not rows:
        return None
    when, text = max(rows, key=lambda x: parse_date(x[0]))
    return [when, text[:160], parse_date(when) >= a['t0'] - 60]


def agent_rows(found, now, pages):
    """The sub-agents of agent_log in the form of the snapshot: times as text, files with their source page"""
    for a in found:
        a['age_min'], a['since'] = int((now - a['t']) // 60), stamp(a['t0'])
        a['last'], a['min'] = stamp(a['t'], '%m-%d %H:%M'), int((a['t'] - a['t0']) // 60)
        a['busy_min'] = int((now - a.pop('busy')) // 60) if 'busy' in a else None
        a['ckpt'] = last_checkpoint(a)
        a['files'] = [[f, page_path(pages[f[7:]]) if f.startswith('verify/') and f[7:] in pages else ''] for f in a['files']]
        for x in a['acts']:
            x['t'] = stamp(x['t'], '%H:%M:%S')
        for x in a['sims']:
            x['dir'] = rel(x['dir'])
    return found


def newest_code(unit, own):
    """(mtime, path) of the newest source a case depends on: UVC(s), its test and sequences (own), the block/subsystem bases"""
    mods = unit.get('members') or [unit['name']]
    if 'code' not in unit:
        unit['code'] = max([(mtime(f), f) for m in mods for f in glob.glob(os.path.join(VERIFY, 'uvc', m, '**', '*.sv'), recursive=True)] +
                           [(mtime(f), f) for k in ('seq', 'test') for f in glob.glob(os.path.join(VERIFY, k, '%s_*base*.sv' % unit['name']))] + [(0, '')])
    return max([unit['code']] + [(mtime(f), f) for f in own])


def merged_cov(inv_dir, design):
    """Merged coverage of one design in a wsim -cm invocation dir: ({'line': 92, ...}, dashboard.txt, note) or None.
    -cm_merge split leaves one report per compile configuration (cov_<design>.cfg<N>/): the lowest value of each
    metric counts and the report with the lowest score is the one shown"""
    one = os.path.join(inv_dir, 'cov_%s' % design, 'urgReport', 'dashboard.txt')
    if os.path.isfile(one):
        m = re.search(r'^configs +(\d+) (.*)', read(os.path.join(inv_dir, 'cov_%s' % design, 'merge_list.txt')), re.M)
        if m and 'by module definition' in m.group(2):
            return (urg_scores(one, 'Total Module Definition Coverage Summary') or urg_scores(one), one,
                    '%s compile configurations merged by module definition' % m.group(1))
        return urg_scores(one), one, '%s compile configurations merged together, can be incomplete' % m.group(1) if m else ''
    found = [(urg_scores(p), p) for p in sorted(glob.glob(os.path.join(inv_dir, 'cov_%s.cfg*' % design, 'urgReport', 'dashboard.txt')))]
    found = [(s, p) for s, p in found if s]
    if not found:
        return None
    low = min(found, key=lambda x: x[0].get('score', 101))
    return ({k: min(s[k] for s, _ in found if k in s) for k in set(k for s, _ in found for k in s)}, low[1],
            'lowest value of %d compile configurations; the report shown is %s' % (len(found), os.path.relpath(low[1], inv_dir).split(os.sep)[0]))


def urg_dashboard(inv_dir, name, target):
    """coverage of a urg text report inside a VCS invocation dir: ({'line': 92, 'group': 40, ...}, report dir, note) or None

    wsim -cm merges per compiled design into cov_<design>/urgReport/: the module's own one is
    taken; the system-level one (cov_top) only when the run was started for this module.
    """
    got = merged_cov(inv_dir, name)
    if not got:
        # a report made by hand, at most two levels down: the compile dirs below hold thousands of files
        hits = [h for deep in ((), ('*',), ('*', '*')) for h in glob.glob(os.path.join(inv_dir, *(deep + ('dashboard.txt',))))
                if not os.path.relpath(h, inv_dir).startswith('cov_')]
        best = max(hits, key=mtime) if hits else ''
        top = merged_cov(inv_dir, 'top') if target == name else None
        got = top if top and (not best or mtime(top[1]) > mtime(best)) else (urg_scores(best), best, '') if best else None
    return (got[0], os.path.dirname(got[1]), got[2]) if got and got[0] else None


def urg_scores(path, title='Total Coverage Summary'):
    """{'score': 81, 'line': 92, 'group': 40, ...} of the total line of a dashboard.txt, below the given title"""
    lines = read(path).splitlines()
    for i, line in enumerate(lines):
        if title in line:
            rows = [l.split() for l in lines[i + 1:i + 4] if l.strip()]
            if len(rows) >= 2 and len(rows[0]) == len(rows[1]):
                out = {}
                for k, v in zip(rows[0], rows[1]):
                    try:
                        out[k.lower()] = int(round(float(v)))
                    except ValueError:
                        pass
                return out
    return {}


def urg_trend(invs, name):
    """Line and functional coverage of the finished VCS -cm runs of a module, oldest first: {'line': [[when, %], ...], 'group': ...}"""
    out = {'line': [], 'group': []}
    for inv in [i for i in invs if i['flow'] == 'VCS' and i['state'] == 'finished'][-40:]:
        d = (merged_cov(inv['dir'], name) or ({},))[0]
        for k in out:
            if k in d:
                out[k].append([stamp(inv['end']), d[k]])
    return {k: v[-12:] for k, v in out.items()}


def open_groups(report, name, whole, cache, used):
    """Covergroups of a urg report below their goal, lowest first, and how many reach it. whole: the report covers the system, not only the module"""
    paths = urg_groups.files(report)
    if not paths:
        return [], 0
    key = 'g1|%s|%d|%d' % (rel(report), int(max(mtime(p) for p in paths)), sum(os.path.getsize(p) for p in paths))
    if key not in cache:
        cache[key] = urg_groups.load(report)
    used[key] = 1
    mine = [g for g in cache[key] if not whole or re.search(r'(^|::)%s_' % re.escape(name), g['name'])]
    low = sorted((g for g in mine if g['score'] < g['goal']), key=lambda g: g['score'])
    return low[:12], len(mine) - len(low)


def group_source(group, pages, texts):
    """[page, line] of `covergroup <x>` of <package>::<class>::<x> in the sources of the module"""
    parts = re.sub(r'#\(.*?\)|\{.*', '', group).split('::')
    for q, text in sorted(texts.items()):
        m = re.search(r'\bcovergroup\s+%s\b' % re.escape(parts[-1].strip()), text)
        if m and (len(parts) < 3 or re.search(r'\bclass\s+%s\b' % re.escape(parts[-2]), text)):
            return [page_path(pages[q]), text.count('\n', 0, m.start()) + 1]
    return []


def struct_sources(envs, units, pages):
    """Source line of every structure entry: envs['src'] = {module or level: {entry: [page, line]}}"""
    envs['src'] = {}
    for n, c in envs['by'].items():
        entries = [x for k in PARTS for x in c[k]]
        if not entries:
            continue
        u = next((u for u in units if u['name'] == n), None)
        roots = ['uvc/%s/' % m for m in (u.get('members') or [n])] if u else ['uvc/']
        src = struct_links.Sources({q: read(os.path.join(VERIFY, *q.split('/'))) for q in pages if q.startswith(tuple(roots) + ('env/', 'test/'))})
        hits = {x: struct_links.locate(x, src, n) for x in entries}
        envs['src'][n] = {x: [page_path(pages[h[0]]), h[1]] for x, h in hits.items() if h}


def lint(name, blind):
    """format and rule findings of one module's feature / PROGRESS / debug files and signs of a false pass. blind: blind_cases()"""
    out = []
    lost = sorted(c for c, on in case_levels(name)[0].items() if not any(on))
    if lost:
        out.append('json/case/%s.json: gate_only without gate_post_sim, no regression selects it: %s' % (name, ', '.join(lost[:4])))
    for q in glob.glob(os.path.join(VERIFY, 'uvc', name, 'src', '*_if_pc.sv')):
        for line, label in silent_asserts(read(q)):
            out.append('uvc/%s/src/%s:%d: a failure of %s is no UVM error, the case would pass - report it with uvm_report_error in the else branch'
                       % (name, os.path.basename(q), line, label))
        sva = sva_count(read(q))
        if sva[0] and not sva[1]:
            out.append('uvc/%s/src/%s: %d assertions and no cover property - nothing shows that they ever triggered' % (name, os.path.basename(q), sva[0]))
    for b in parse_memory(os.path.join(VERIFY, 'docs', 'memory', 'debug', name + '.md')):
        if not re.match(r'^(open|fixed)\b', b['f'].get('status', ''), re.I):
            out.append('docs/memory/debug/%s.md: "%s %s" has no "- Status: open|fixed" line' % (name, b['date'], b['title'][:50]))
        chk = check_changed(b)
        if chk and not re.search(r'\bspec\b\s*:\s*[^\s<>-]', chk, re.I):
            out.append('docs/memory/debug/%s.md: "%s %s" changed a check without "spec: <section>" in its "- Check changed:" line'
                       % (name, b['date'], b['title'][:50]))
    feats = parse_features(name)
    fdir = os.path.join(VERIFY, 'docs', 'features', name)
    prog = read(os.path.join(fdir, 'PROGRESS.md'))
    if not feats['path']:
        return out + (['%s: no feature list (docs/features/%s/%s_features.md)' % (name, name, name)] if os.path.isdir(fdir) else [])
    fn = '%s_features.md' % name
    if feats['cols'] is None:
        out.append('%s: no table with a Status column - copy the table of docs/features/_features_template.md' % fn)
    else:
        for want in ('id', 'feature', 'method', 'status', 'cases', 'evidence'):
            if col(feats['cols'], want) is None:
                out.append('%s: column "%s" is missing' % (fn, want))
    gaps = section_items(prog, r'open gaps?')
    every = [c for u in load_config()[1] for c, _, _ in load_cases(u['name'])]
    for f in feats['list']:
        known, unknown = case_history.named_cases(f['cases'], name, every) if f['status'] in ('done', 'partial') else ([], [])
        for c in known if not re.match(r'property assertion\s*$', f['method'], re.I) else []:
            if c in blind:
                out.append('%s: %s is %s, but %s passed on %s without one counted comparison ("checked 0 items") - a check in its sequence counts with `SEQ_CHECK_EQ' % (fn, f['id'], f['status'], c, ' and '.join(blind[c])))
        if unknown:
            out.append('%s: %s names a case that json/case/ does not have: %s' % (fn, f['id'], ', '.join(unknown[:4])))
        if f['status'] == 'other':
            out.append('%s: %s has the status "%s" - it must start with proposed, confirmed, in-dev, partial or done' % (fn, f['id'], f.get('raw', '?')))
        elif f['status'] == 'done' and f.get('ev', '-') in ('-', ''):
            out.append('%s: %s is done without an evidence path' % (fn, f['id']))
        elif f['status'] == 'partial':
            if not f.get('missing'):
                out.append('%s: %s is partial but does not say what is missing ("partial - <what>")' % (fn, f['id']))
            if f['id'] != '-' and not any(re.search(r'(^|[^\w])%s([^\w]|$)' % re.escape(f['id']), g) for g in gaps):
                out.append('PROGRESS.md: %s is partial but no Open gaps item names it' % f['id'])
    if not prog:
        out.append('PROGRESS.md: missing (copy docs/features/_PROGRESS_template.md)')
    else:
        for head in ('Checkpoints', 'Reference model', 'Waiting for user', 'Open gaps'):
            if not re.search(r'^#{1,6}\s+%s\s*$' % head, prog, re.I | re.M):
                out.append('PROGRESS.md: section "## %s" is missing' % head)
        for item in section_items(prog, r'checkpoints'):
            if not CKPT_RE.match(item) or not re.match(r'^\d{4}-\d{2}-\d{2}[ T]\d{2}:\d{2}\s+\[(feat|uvc|ref|tests|oeda|vcs|cov|review)\]', item):
                out.append('PROGRESS.md: checkpoint is not "<YYYY-MM-DD HH:MM> [<stage>] <text>": %s' % item[:70])
        kv = section_kv(prog, r'reference model')
        for key in ('assessment', 'plan', 'status'):
            if re.search(r'^#{1,6}\s+Reference model\s*$', prog, re.I | re.M) and key not in kv:
                out.append('PROGRESS.md: Reference model has no "- %s:" line' % key.capitalize())
    return out


def history(modules, now):
    """append the snapshot summary to history.jsonl when it changed; return the last 60 records"""
    path = os.path.join(SIM, 'progress', 'history.jsonl')
    cur = {m['name']: [m['features']['done'], sum(m['features'].values()), m['pass']['oeda']['pass'], m['pass']['oeda']['total'],
                       m['pass']['vcs']['pass'], m['pass']['vcs']['total'], m['coverage']['line'],
                       ''.join(s['state'][0] for s in m['stages'])] for m in modules}
    recs = []
    for line in read(path).splitlines()[-400:]:
        try:
            recs.append(json.loads(line))
        except ValueError:
            pass
    if cur and (not recs or recs[-1].get('m') != cur):
        rec = {'t': int(now), 'm': cur}
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, 'a', encoding='utf-8', newline='\n') as f:
            f.write(json.dumps(rec, sort_keys=True) + '\n')
        recs.append(rec)
    return recs[-60:]


# ------------------------------------------------------------------ collect
def collect(active_min=15):
    now = time.time()
    active_s = active_min * 60
    project, units = load_config()
    cases = {u['name']: load_cases(u['name']) for u in units}
    case_mod = {c: n for n, cl in cases.items() for c, _, _ in cl}
    code = {'seq': {}, 'test': {}}               # class -> (path, line, text)
    for k in code:
        for p in glob.glob(os.path.join(VERIFY, k, '*.sv')):
            text = read(p)
            for c in re.finditer(r'^[ \t]*class\s+(\w+).*?(?=^\s*endclass|\Z)', text, re.S | re.M):
                code[k][c.group(1)] = (p, text.count('\n', 0, c.start()) + 1, c.group(0))
    pages = src_view.Pages(VERIFY, os.path.join(SIM, 'progress', 'src')).update(source_files(units))
    names = {}
    for q in pages:                              # a log that names a file without its directory
        names[os.path.basename(q)] = '' if os.path.basename(q) in names else q

    def class_page(k, c):
        q, line, _ = code[k][c]
        shown = pages.get(k + '/' + os.path.basename(q))
        return ['%s#L%d' % (page_path(shown), line), c] if shown else []

    def seqs_of(test):
        """Sequence classes of a test: <case>_seq by the naming rule, then the ones its class names"""
        rule = re.sub(r'_test$', '_seq', test)
        used = set(re.findall(r'\w+', code['test'][test][2])) if test in code['test'] else set()
        return ([rule] if rule in code['seq'] else []) + sorted(c for c in used if c in code['seq'] and c != rule and 'base' not in c)
    log_cache = os.path.join(SIM, 'progress', 'log_cache.json')
    LOGS['old'], LOGS['new'] = LOGS['new'] or load_json(log_cache, {}), {}
    procs = ops_watch.processes()
    invs = scan_invocations(case_mod, now, max(active_s, 1200), procs)
    blind = blind_cases(invs, case_mod)
    board = taskboard()
    activity, found = agent_log.load(os.path.join(SIM, 'progress', 'activity.jsonl'), now, [u['name'] for u in units], case_mod)
    hook = os.path.isfile(os.path.join(SIM, 'progress', 'activity.jsonl'))
    working, over = [agent_rows(x, now, pages) for x in agent_log.split(found, invs, now, active_s)]
    cache_path = os.path.join(SIM, 'progress', 'cov_cache.json')
    cache = load_json(cache_path, {})
    used = {}
    needs, alerts, live, modules = [], [], [], []
    views = set()

    times = run_state.Times(os.path.join(SIM, 'progress', 'run_times.json'))
    which = lambda s: sim_case(s, case_mod)
    for inv in invs:
        times.learn(inv, which, case_mod)
    times.save(set(os.path.basename(i['dir']) for i in invs), write_atomic)
    seed_cache = {}
    levels, disabled = {}, {}
    for u in units:
        got, disabled[u['name']] = case_levels(u['name'])
        levels.update(got)
    selected = {(c, u['name']): it for u in units for c, _, it in cases[u['name']] if levels[c][0]}

    def durations(target, flow):
        ds = sorted(i['end'] - i['start'] for i in invs if i['state'] == 'finished' and i['target'] == target
                    and i['flow'] == flow and i['start'] and i['end'] > i['start'])
        return ds[len(ds) // 2] if ds else None

    for u in units:
        name = u['name']
        mine = [i for i in invs if name in i['mods']]
        my_cases = cases[name]
        feats = parse_features(name)
        fdir = os.path.join(VERIFY, 'docs', 'features', name)
        prog_path = os.path.join(fdir, 'PROGRESS.md')
        devm, dbgm = [os.path.join(VERIFY, 'docs', 'memory', k, name + '.md') for k in ('dev', 'debug')]
        prog_text = read(prog_path)
        comps = uvc_files(u, now, active_s, pages)
        rm = ref_model(u, [prog_text, read(devm)], section_kv(prog_text, r'reference model'))
        bodies = seq_bodies(name)

        # ---- cases: latest result per flow, rounds, failure streak
        crow = []
        for case, test, _ in my_cases:
            seqs = seqs_of(test)
            row = {'name': case, 'seqs': [x for x in (class_page('seq', c) for c in seqs[:4]) if x], 'test': class_page('test', test) if test in code['test'] else [],
                   'body': (bodies.get(seqs[0], '-') if seqs else '-') if test in code['test'] else 'none', 'oeda': '-', 'vcs': '-', 'gate': '-', 'post': '-', 'pre': levels[case][0], 'gls': levels[case][1], 'rounds': 0, 'sig': ''}
            streak = {}
            for inv in mine:
                st = [s for c, s in inv['runs'] if c == case]
                if not st:
                    continue
                row['rounds'] += 1
                worst = 'pass' if all(s == 'PASS' for s in st) else next(s for s in st if s != 'PASS').lower()
                part = inv['flow'] if ' ' in inv['flow'] else 'pre'              # the corners of one campaign are no repeated debug rounds
                streak[part] = 0 if worst == 'pass' else streak.get(part, 0) + 1
                row.setdefault('last', {})[inv['flow']] = (inv, worst)
            for flow, (_, worst) in sorted(row.get('last', {}).items()):
                if row[result_key(flow)] in ('-', 'pass'):                       # a level passes when every corner it ran at does
                    row[result_key(flow)] = worst
            row['info'] = {}
            src = newest_code(u, [code['seq'][c][0] for c in seqs] + ([code['test'][test][0]] if test in code['test'] else []))
            row['hist'], row['unstable'] = case_history.history(case, mine, src[0], seed_cache)
            for h in [x for v in row['hist'].values() for x in v]:
                h['t'], h['dir'] = stamp(h['t']), rel(h['dir'])
            for inv, worst in sorted(row.pop('last', {}).values(), key=lambda x: -x[0]['end']):
                info = run_info(inv, case, worst, case_mod)
                info['open'] = wave_command(info)
                info['at'] = source_at(info['err'], pages, names)
                info['stale'] = rel(src[1]) if src[0] > (inv['start'] or inv['end']) else ''
                view = view_file(info, u.get('members') or [name])
                views.add(view)
                info['view'] = view_command(info, view)
                row['info'][inv['flow']] = info
                if worst != 'pass' and info['err']:
                    row['sig'] = row['sig'] or info['err']['sig']
            if streak and max(streak.values()) >= 3:
                alerts.append({'level': 'serious', 'mod': name, 'text': ['%s failed %d runs in a row - the debug loop is not converging', case, max(streak.values())], 'sec': 'tests', 'case': case})
            for flow, state in ((f, row['info'][f]['result']) for f in sorted(row['info'], key=flow_order)):
                if state == 'compile_error':
                    alerts.append({'level': 'serious', 'mod': name, 'text': ['%s does not build on %s (compile_error)', case, flow], 'sec': 'tests', 'case': case + '/' + flow})
                elif state in ENV_STATUS:
                    alerts.append({'level': 'warning', 'mod': name, 'text': ['%s: %s on %s - an environment problem, not a test result', case, state, flow], 'sec': 'tests', 'case': case + '/' + flow})
            crow.append(row)
        passes = {}
        for k in RESULTS:
            rows = [c for c in crow if c['pre' if k in ('oeda', 'vcs') else 'gls']]
            ok = [c for c in rows if c[k] == 'pass']
            unseen = [c for c in ok if c['body'] not in ('stub', 'empty', 'none') and any(result_key(f) == k for f in blind.get(c['name'], []))]
            passes[k] = {'pass': len(ok), 'total': len(rows), 'blind': len(unseen), 'run': sum(1 for c in rows if c[k] != '-'), 'empty': sum(1 for c in ok if c['body'] in ('stub', 'empty', 'none')),
                         'stale': sum(1 for c in rows if any(i.get('stale') for f, i in c['info'].items() if result_key(f) == k))}
        unseen = [c['name'] for c in crow if c['name'] in blind and c['body'] not in ('stub', 'empty', 'none')]
        if unseen:
            alerts.append({'level': 'serious', 'mod': name, 'text': ['%d case(s) passed without one counted comparison (checked 0 items): %s', len(unseen), ', '.join(unseen[:4])], 'sec': 'tests', 'case': unseen[0]})

        # ---- runs of this module
        runs = []
        for age, inv in enumerate(reversed(mine[-50:])):
            st = [s for c, s in inv['runs'] if case_mod.get(c) == name]
            dur = inv['end'] - inv['start'] if inv['start'] and inv['end'] > inv['start'] else 0
            plan = inv['plan'] or run_state.plan_of(inv['dir'], inv['flow'] == 'oEDA')[0]
            if plan:
                once = run_state.one_run(inv, plan, which)
                expect = sum(1 if once else it for c, it in plan.items() if case_mod.get(c) == name)
            else:                                   # an older wsim_oeda leaves no list
                expect = sum(it for c, _, it in my_cases if levels[c][0]) if inv['target'] == name and inv['state'] != 'finished' else len(st)
            expect = max(expect, len([s for s in inv['simdirs'] if case_mod.get(sim_case(s, case_mod)) == name]))
            runs.append({'when': stamp(inv['start'] or inv['end']), 'flow': inv['flow'], 'target': inv['target'], 'state': inv['state'],
                         'pass': st.count('PASS'), 'fail': len(st) - st.count('PASS'), 'total': max(expect, len(st)),
                         'min': int(round(dur / 60.0)), 'dir': rel(inv['dir'])})
            if inv['state'] == 'aborted' and age < 12:      # an old one is history, not something to rerun
                alerts.append({'level': 'serious', 'mod': name, 'text': ['run %s has no result and no write for %s - it looks aborted, rerun it',
                                                                         os.path.basename(inv['dir']), age_txt(now - inv['end'])], 'sec': 'runs'})
            if inv['state'] == 'running' and not any(l['dir'] == rel(inv['dir']) for l in live):
                typ = durations(inv['target'], inv['flow'])
                el = now - inv['start'] if inv['start'] else 0
                logs = [os.path.join(s, 'sim.log') for s in inv['simdirs']]
                tail = last_line(max(logs, key=mtime)) if logs else ''
                # an older wsim_oeda leaves no list: a module run selects the cases of the module, a case run one
                plan = inv['plan'] or {c: it for (c, m), it in selected.items() if m == inv['target'] or c == inv['target']}
                got = run_state.look(inv, plan, inv['opts'], which, case_mod, now, times)
                for c in got['cases']:
                    c['log'] = rel(c['log']) if c['log'] else ''
                    for x in c['active']:
                        x['dir'], x['log'] = rel(x['dir']), rel(x['log'])
                        if x['quiet']:
                            alerts.append({'level': 'warning', 'mod': c['mod'] or name, 'text': ['%s (%s): no log output for %d min', c['case'], inv['flow'], x['quiet']],
                                           'sec': 'tests', 'case': c['case']})
                live.append({'mod': ', '.join(inv['mods']), 'flow': inv['flow'], 'target': inv['target'], 'elapsed': int(el // 60),
                             'typical': int(typ // 60) if typ else None, 'done': got['done'], 'total': got['total'],
                             'pass': got['done'] - sum(c['bad'] for c in got['cases']), 'fail': sum(c['bad'] for c in got['cases']), 'dir': rel(inv['dir']), 'tail': tail,
                             'now': inv['now'], 'cases': got['cases'], 'left': got['left'], 'blind': got['blind'], 'phase': got['phase'],
                             'listed': bool(inv['plan'])})
                if typ and el > 2 * typ and el - typ > 300:
                    alerts.append({'level': 'warning', 'mod': name, 'text': ['run %s is at %s; the same target usually takes %s',
                                                                             inv['target'], age_txt(el), age_txt(typ)], 'sec': 'runs'})

        # ---- coverage (oEDA -covrpt runs, DUT sources only)
        cnames = set(c for c, _, _ in my_cases)
        trend, tl, cur = [], [], None
        covs = [i for i in mine if i['flow'] == 'oEDA' and i['cov']]
        # a run of some cases says nothing about the module: it counts only while there is no regression
        for inv in ([i for i in covs if i['target'] == name or i['target'] in case_history.GROUPS] or covs)[-10:]:
            c = cov_of(inv, cnames, cache)
            if not c:
                continue
            used['v5|%s|%s|' % (os.path.basename(inv['dir']), ','.join(sorted(cnames)))] = 1
            cur = (c, inv)
            ln = c['stats'].get('v_line')
            if ln and ln[1]:
                trend.append(pct(ln[0], ln[1]))
                tl.append(stamp(inv['end']))
        cov = {'line': None, 'toggle': None, 'branch': None, 'func': None, 'vcs': None, 'vcs_src': '-', 'trend': trend, 'trend_t': tl, 'holes': [], 'nholes': 0, 'src': '-'}
        if cur:
            c, inv = cur
            for k, page in (('line', 'v_line'), ('toggle', 'v_toggle'), ('branch', 'v_branch')):
                st = c['stats'].get(page)
                cov[k] = pct(st[0], st[1]) if st else None
            cg = [v for p, v in c['stats'].items() if p.startswith('v_cover')]
            if cg:
                cov['func'] = pct(sum(v[0] for v in cg), sum(v[1] for v in cg))
            cov['holes'] = c['holes'] + [[s, 'toggle', 'bit never toggled'] for s in c['stuck']]
            cov['nholes'] = c['nholes'] + c['nstuck']
            cov['src'] = rel(inv['dir'])
        cov['vcs'], cov['vcs_src'] = None, '-'
        cov['vcs_trend'], cov['groups'], cov['groups_full'] = urg_trend(mine, name), [], 0
        for inv in reversed([i for i in mine if i['flow'] == 'VCS']):
            u_cov = urg_dashboard(inv['dir'], name, inv['target'])
            if u_cov:
                cov['vcs'], cov['vcs_src'], cov['vcs_note'] = u_cov[0], rel(inv['dir']), u_cov[2]
                cov['vcs_html'] = [[t, rel(os.path.join(u_cov[1], f + '.html'))] for t, f in URG_PAGES if os.path.isfile(os.path.join(u_cov[1], f + '.html'))]
                cov['groups'], cov['groups_full'] = open_groups(u_cov[1], name, re.search(r'[/\\]cov_top(\.cfg\d+)?[/\\]', u_cov[1]) is not None, cache, used)
                texts = {q: read(os.path.join(VERIFY, *q.split('/'))) for q in pages if q.startswith(tuple('uvc/%s/' % x for x in u.get('members') or [name]) + ('env/',))} if cov['groups'] else {}
                cov['groups'] = [dict(g, at=group_source(g['name'], pages, texts)) for g in cov['groups']]
                break

        # ---- self-reported: gaps, blockers, bugs, events
        gaps = section_items(prog_text, r'open gaps?')
        for b in section_items(prog_text, r'blocker|waiting for|pending (user|approval)|awaiting'):
            since = parse_date(b) or mtime(prog_path)
            needs.append({'mod': name, 'kind': 'Waiting for user', 'text': b[:200], 'wait': age_txt(now - since), 'where': rel(prog_path)})
            if now - since > 24 * 3600:
                alerts.append({'level': 'warning', 'mod': name, 'text': ['a decision has been open for %s: %s', age_txt(now - since), b[:120]], 'sec': 'gaps'})
        if rm['state'] == 'blocked':
            needs.append({'mod': name, 'kind': 'Reference model', 'text': ['development plan %s - approve it before the model is written', rm['plan']],
                          'wait': age_txt(now - (parse_date(rm['plan']) or mtime(prog_path))), 'where': rel(prog_path)})
        findings = lint(name, blind)
        if findings:
            alerts.append({'level': 'warning', 'mod': name, 'text': ['%d format or rule findings in the progress files - progress.py --check %s', len(findings), name], 'sec': 'feat'})
        bugs = []
        for n, b in enumerate(parse_memory(dbgm), 1):
            fix, bst = b['f'].get('fix', ''), b['f'].get('status', '').lower()
            is_open = bst.startswith('open') or (not bst.startswith('fixed') and (not fix or re.match(r'^(open|pending|tbd|todo|none|-|\?|<)', fix, re.I)))
            bugs.append({'id': 'B%d' % n, 'state': 'open' if is_open else 'fixed', 'title': b['title'], 'cause': b['f'].get('root cause', '-') or '-', 'date': b['date'], 'cases': b['f'].get('cases', '-') or '-', 'check': check_changed(b),
                         'days': max(0, int((now - parse_date(b['date'])) // 86400)) if is_open and parse_date(b['date']) else None})
        bugs.reverse()
        ev = [(d, 'dev_agent', t) for d, t in checkpoints(prog_path)] + [(d, 'debug_agent', t) for d, t in checkpoints(dbgm)]
        ev += [(x['date'], 'dev_agent', x['title']) for x in parse_memory(devm)] + [(x['date'], 'debug_agent', 'bug: ' + x['title']) for x in parse_memory(dbgm)]
        ev += [(stamp(i['end'], '%Y-%m-%d %H:%M'), 'sim', '%s %s %s: %d of %d passed' % (
            i['flow'], i['target'], i['state'], [s for _, s in i['runs']].count('PASS'), len(i['runs']))) for i in mine if i['state'] != 'running']
        ev += [(stamp(i['start'] or i['end'], '%Y-%m-%d %H:%M'), 'sim', '%s %s started' % (i['flow'], i['target'])) for i in mine if i['state'] == 'running']
        events = [[d, w, t[:200]] for d, w, t in sorted(set(ev), reverse=True)[:100]]

        # ---- review
        def about(pat):
            return [p for p in glob.glob(pat) if re.search(r'(^|[_\W])%s([_\W]|$)' % re.escape(name), os.path.basename(p))]
        reviews = about(os.path.join(VERIFY, 'docs', 'review', '*.md'))
        papers = [('review report', p) for p in reviews]
        for p in about(os.path.join(REPO, 'deliver_bridge', '*.md')):
            kind = re.match(r'deliver_status|design_issue|design_clarif\w*', os.path.basename(p))
            papers.append((kind.group(0).replace('_', ' ') if kind else 'design interface', p))
        papers = [{'kind': k, 'file': rel(p), 'date': stamp(mtime(p), '%Y-%m-%d %H:%M')} for k, p in sorted(papers, key=lambda x: -mtime(x[1]))[:12]]

        # ---- agent state (inferred from files; the taskboard names the agent)
        gen = [os.path.join(VERIFY, 'uvc', name), os.path.join(VERIFY, 'json', 'case', name + '.json')]
        gen += glob.glob(os.path.join(VERIFY, 'seq', '*%s*' % name)) + glob.glob(os.path.join(VERIFY, 'test', '*%s*' % name))
        edited = own_writes(u, gen)
        lw = newest([fdir, devm, dbgm] + edited)
        running_inv = [i for i in mine if i['state'] == 'running']
        rows = [r for r in board if re.search(r'(^|[^\w])%s([^\w]|$)' % re.escape(name), r['scope']) and not re.match(r'^(done|closed|cancel)', r['status'], re.I)]
        owner = rows[-1]['owner'] if rows else ''
        ran_real = any('smoke' not in c and case_mod.get(c) == name for i in mine for c, _ in i['runs'])
        debug_side = (mtime(dbgm) or ran_real) and max([mtime(dbgm)] + [i['end'] for i in mine]) > max(mtime(devm), mtime(prog_path), newest([p for p in edited if p.startswith(gen[0] + os.sep)])[0])
        typ = next((t for t in ('debug_agent', 'dev_agent', 'review_agent') if t.split('_')[0] in owner.lower()), None)
        typ = typ or ('-' if not lw[1] and not mine else ('debug_agent' if debug_side else 'dev_agent'))
        last_any = max([lw[0]] + [i['end'] for i in mine])
        if running_inv:
            state, act = 'running', ['simulation running: %s %s', running_inv[-1]['flow'], running_inv[-1]['target']]
        elif lw[1] and now - lw[0] <= active_s:
            state, act = 'running', ['last write: %s', rel(lw[1])]
        elif feats['counts']['proposed']:
            state, act = 'waiting', ['feature list proposed - waiting for your confirmation']
        elif any(i['state'] == 'aborted' for i in mine[-1:]):
            state, act = 'stalled', ['last run has no result and nothing is writing']
        elif not last_any:
            state, act = 'idle', ['generated, no development yet' if any(os.path.exists(p) for p in gen) else 'not started']
        else:
            state, act = 'idle', ['no write for %s', age_txt(now - last_any)]
        agent = {'type': typ, 'state': state, 'age_min': int((now - last_any) // 60) if last_any else None,
                 'since': rows[-1]['date'] if rows else '-', 'activity': act,
                 'source': 'file times + sim dirs' + (' + taskboard' if rows else '')}
        acts = activity.get(name) or []
        mine_act = [r for r in acts if r.get('ev') != 'dispatch']
        here = [a for a in working if a['mod'] == name]
        if here:
            agent.update(type=here[0]['type'], since=here[0]['since'], source='activity hook', age_min=here[0]['age_min'], state='running', task=here[0]['task'])
            if not running_inv:
                agent['activity'] = here[0]['activity']
        else:
            ended = mine_act[-1] if mine_act and mine_act[-1]['t'] >= last_any - 120 else None
            if ended:
                agent.update(type=next((r['atype'] for r in reversed(mine_act) if r.get('aid') == ended.get('aid') and r.get('atype')), agent['type']),
                             source='activity hook', age_min=int((now - ended['t']) // 60))
                if ended.get('ev') == 'stop' and not running_inv:
                    agent['activity'] = ['agent ended at %s', stamp(ended['t'], '%H:%M')]
                    if state == 'running':
                        agent['state'] = 'waiting' if feats['counts']['proposed'] else 'idle'
            # no sub-agent behind it: the user or the leader ran the simulation or edited the files
            if running_inv:
                agent['label'] = 'simulation running'
            elif agent['state'] == 'running' and hook:
                agent['label'] = 'files edited'
        agent['also'] = here[1:]
        seen_act = []
        for r in mine_act + [r for r in acts if r.get('ev') == 'dispatch']:
            text = {'stop': 'agent ended', 'start': 'agent started', 'dispatch': 'dispatched: ' + (r.get('what') or '')}.get(
                r.get('ev'), '%s %s' % (r.get('tool') or '', r.get('what') or ''))
            if not seen_act or seen_act[-1][2] != text:
                seen_act.append((stamp(r['t'], '%Y-%m-%d %H:%M'), (r.get('atype') or 'agent').replace('_agent', ''), text))
        events = [list(x) for x in sorted(set(tuple(x) for x in events) | set(seen_act[-50:]), reverse=True)[:100]]
        if rows and agent['state'] == 'idle' and last_any and now - last_any > 3600 and not feats['counts']['proposed']:
            alerts.append({'level': 'warning', 'mod': name, 'text': ['open on the taskboard (%s), but nothing was written for %s', rows[-1]['status'][:60], age_txt(now - last_any)]})
        for r in rows:
            if re.search(r'await|waiting for (the )?user|user confirmation|user approval', r['status'], re.I):
                needs.append({'mod': name, 'kind': 'Taskboard', 'text': ('%s - %s' % (r['task'], r['status']))[:200], 'wait': r['date'], 'where': 'docs/memory/leader_taskboard.md'})

        # ---- decisions the flow itself asks for
        fc = feats['counts']
        if fc['proposed']:
            needs.append({'mod': name, 'kind': 'Feature list', 'text': ['%d proposed feature points wait for your confirmation', fc['proposed']],
                          'wait': age_txt(now - mtime(feats['path'])), 'where': rel(feats['path'])})
        op = pct(passes['oeda']['pass'], passes['oeda']['total'])
        # single cases run on VCS at any time (sim-flow vcs.md): only a VCS result for half of the oEDA-passing cases counts as a regression
        if op is not None and op >= 80 and passes['vcs']['run'] * 2 < passes['oeda']['pass'] and sum(1 for c in crow if c['oeda'] != '-') > 1:
            needs.append({'mod': name, 'kind': 'VCS tier', 'text': ['oEDA pass rate %d%% >= 80%%: a good time to start the VCS module regression (your approval)', op],
                          'wait': '-', 'where': '.claude/skills/sim-flow/vcs.md'})

        # ---- stages
        changed = [c for c in comps if c['state'] in ('done', 'active')]
        real = [c for c in crow if 'smoke' not in c['name']]
        real_pass = [c for c in real if c['oeda'] == 'pass' and c['body'] in ('filled', '-')]
        stubs = [c for c in real if c['body'] in ('stub', 'empty', 'none')]      # the generated smoke cases are empty by design
        written = [c for c in real if c['body'] != 'none']

        def run_stage(key, flow):
            p, t = passes[key]['pass'], passes[key]['total']
            if any(i['state'] == 'running' and i['flow'] == flow for i in mine):
                return 'active', ['running, %d / %d pass', p, t]
            if not passes[key]['run']:
                return 'pending', ''
            return ('done' if p == t and written and not stubs else 'active'), ['%d / %d pass', p, t]
        st = []
        st.append(('pending', ['no feature list']) if not feats['list'] else
                  (('blocked', ['%d proposed, waiting for you', fc['proposed']]) if fc['proposed'] else ('done', ['%d points', len(feats['list'])])))
        st.append(('pending', '') if not changed else (('done' if real_pass and not any(c['state'] == 'active' for c in comps) else 'active'),
                                                       ['%d of %d files changed', len(changed), len(comps)]))
        st.append((rm['state'], rm['note']))
        st.append(('pending', ['%d generated cases only', len(crow)] if crow else '') if not written else
                  (('active' if stubs else 'done'), ['%d cases, %d not written yet', len(crow), len(stubs)]))
        st.append(run_stage('oeda', 'oEDA'))
        st.append(run_stage('vcs', 'VCS'))
        if cov['vcs']:
            st.append(('active', ['VCS: ' + ', '.join('%s %d%%' % (k, v) for k, v in sorted(cov['vcs'].items()) if k in ('line', 'group', 'score'))]))
        else:
            st.append(('pending', '') if cov['line'] is None else ('active', ['line %d%%, %d holes', cov['line'], cov['nholes']]))
        st.append(('done', os.path.basename(max(reviews, key=mtime))) if reviews else ('pending', ''))
        stages = [{'key': k, 'label': l, 'state': s, 'note': n} for (k, l), (s, n) in zip(STAGES, st)]

        modules.append({'name': name, 'level': u['level'], 'agent': agent, 'stages': stages, 'features': fc,
                        'feature_list': feats['list'], 'pass': passes, 'coverage': cov, 'components': comps, 'ref_model': rm,
                        'cases': crow, 'disabled': disabled[name], 'runs': runs, 'bugs': bugs,
                        'gaps': gaps, 'events': events, 'papers': papers})

    # ---- pass-rate trend: replay the finished oEDA invocations
    seen, tt, tv = {}, [], []
    for inv in [i for i in invs if i['flow'] == 'oEDA' and i['state'] == 'finished']:
        for c, s in inv['runs']:
            if c in case_mod and levels[c][0]:
                seen[c] = s == 'PASS' and seen.get((c, inv['dir']), True)
                seen[(c, inv['dir'])] = seen[c]
        tt.append(stamp(inv['end']))
        tv.append(pct(sum(1 for k, v in seen.items() if v and not isinstance(k, tuple)), sum(1 for x in levels.values() if x[0])))
    drop_old_views(views)
    if LOGS['new'] != LOGS['old'] or not os.path.isfile(log_cache):
        write_atomic(log_cache, json.dumps(LOGS['new']))
    if cache != load_json(cache_path, {}) or used:
        write_atomic(cache_path, json.dumps({k: v for k, v in cache.items() if any(k.startswith(p) for p in used)}))
    ft, fv = [], []
    for h in history(modules, now):
        tot = sum(v[1] for v in h['m'].values())
        if tot and (not fv or fv[-1] != pct(sum(v[0] for v in h['m'].values()), tot)):
            ft.append(stamp(h['t']))
            fv.append(pct(sum(v[0] for v in h['m'].values()), tot))
    envs = env_structure([u['name'] for u in units], now)
    struct_sources(envs, units, pages)
    if envs['error']:
        alerts.append({'level': 'warning', 'mod': 'structure', 'text': ['the structure check failed, the Structure page is older: %s', envs['error']]})
    for x in envs['notes']:
        if x.startswith('config changed'):
            alerts.append({'level': 'critical', 'mod': 'structure', 'text': x})
    for n, c in sorted(envs['by'].items()):
        if c['gone']:
            alerts.append({'level': 'critical', 'mod': n, 'text': ['structure drift: %d baseline part(s) gone or changed - see Structure', len(c['gone'])], 'sec': 'struct'})
        elif c['unplanned']:
            alerts.append({'level': 'warning', 'mod': n, 'text': ['structure: %d unplanned addition(s) - see Structure', len(c['unplanned'])], 'sec': 'struct'})
    if envs['pending']:
        needs.append({'mod': 'structure', 'kind': 'Structure check', 'text': ['checkpoint "%s" waits for a decision', envs['pending']],
                      'wait': age_txt(now - (parse_date(envs['pending']) or now)), 'where': 'verify/docs/structure/CHANGELOG.md'})
    # ---- results over time: needs the rows of every module (a point may name a case of its subsystem)
    rows_of = {x['name']: x for m in modules for x in m['cases']}
    for x in rows_of.values():
        x['differs'] = case_history.disagree(x)
        x['points'], x['bugs'] = [], []
    for m in modules:
        weak = {'serious': [], 'warning': []}
        for f in m['feature_list']:
            f['known'], f['unknown'], f['against'] = case_history.check_point(f, m['name'], rows_of)
            for c in f['known']:
                rows_of[c]['points'].append(f['id'] if case_mod.get(c) == m['name'] else m['name'] + ' ' + f['id'])
            level = next((lv for lv in ('serious', 'warning') if any(a[0] == lv for a in f['against'])), None)
            if level:
                weak[level].append(f['id'])
        for level, text in (('serious', 'done, but a case that checks it fails: %s'), ('warning', 'done, but a case that checks it has no result or does not exist: %s')):
            if weak[level]:
                alerts.append({'level': level, 'mod': m['name'], 'text': ['%d feature point(s) ' + text, len(weak[level]), ', '.join(weak[level][:8])], 'sec': 'feat'})
        for b in m['bugs']:
            b['known'], b['unknown'] = case_history.named_cases(b['cases'], m['name'], rows_of)
            got = [rows_of[c][k] for c in b['known'] for k in RESULTS if rows_of[c][k] != '-']
            old = any(i.get('stale') for c in b['known'] for i in rows_of[c]['info'].values())
            b['note'] = 'its cases pass now: close it?' if b['state'] == 'open' and got and set(got) == {'pass'} and not old else \
                'a case of it fails' if b['state'] == 'fixed' and any(case_history.kind(s) == 'fail' for s in got) else ''
            for c in b['known'] if b['state'] == 'open' else []:
                rows_of[c]['bugs'].append(b['id'] if case_mod.get(c) == m['name'] else m['name'] + ' ' + b['id'])
        m['weak'] = len(weak['serious']) + len(weak['warning'])
    compared = case_history.compare(invs, set(u['name'] for u in units), case_mod)
    for x in compared:
        x['t'], x['dirs'] = [stamp(t) for t in x['t']], [rel(p) for p in x['dirs']]
        x['open'] = [c for c in x['broke'] if rows_of[c]['info'].get(x['flow'], {}).get('result') != 'pass']      # not fixed by a later run
        for mod in sorted(set(case_mod[c] for c in x['open'])):
            cs = [c for c in x['open'] if case_mod[c] == mod]
            alerts.append({'level': 'serious', 'mod': mod, 'text': ['%d case(s) passed in the %s regression %s before the last one and fail now: %s', len(cs), x['flow'], x['target'], ', '.join(cs[:4])],
                           'sec': 'cmp'})
    for m in modules:
        m['flag'] = module_flag(m, alerts, needs)
    return {'project': project, 'generated': stamp(now, '%Y-%m-%d %H:%M:%S'), 'demo': False, 'refresh_s': 60,
            'needs_user': needs, 'alerts': alerts, 'structure': envs, 'runs_live': live,
            'trend': {'t': tt[-12:], 'oeda': tv[-12:], 'ft': ft[-12:], 'feat': fv[-12:]},
            'hook': hook, 't': int(now), 'agents': working if hook else
            [{'type': m['agent']['type'], 'mod': m['name'], 'activity': m['agent']['activity'], 'age_min': m['agent']['age_min'], 'since': m['agent']['since']}
             for m in modules if m['agent']['state'] == 'running' and not m['agent'].get('label')], 'ended': over[:10], 'compared': compared, 'modules': modules}


# ------------------------------------------------------------------ sample data (layout reference)
# ---------------------------------------------------------------- env structure (envdiag.py)
def structure_sources():
    """Every file the structure is read from, and what it is compared against."""
    out = []
    for pat in (('uvc', '*', '*', '*.sv'), ('env', '*.sv'), ('test', '*base_test.sv'), ('tb_top', 'tb_top', '*.sv'), ('tb_top', 'component', '*.sv'),
                ('intf', '*.sv'), ('script', 'uvm_env_config_template.json'), ('script', 'env_tools', 'envdiag.py'),
                ('docs', 'structure', '*.json'), ('docs', 'structure', 'baseline', '*')):
        out += glob.glob(os.path.join(VERIFY, *pat))
    return sorted(out)


def owner_of(fact):
    m = re.match(r'^(?:uvc |blk_|subsys_)(\w+):', fact) or re.match(r'^(\w+):', fact)
    return m.group(1) if m else 'system'


PARTS = ('gone', 'unplanned', 'missing', 'manual', 'done')
DIFF_SECTION = (('DRIFT - ', 'gone'), ('planned, NOT FOUND', 'missing'), ('UNPLANNED ', 'unplanned'), ('manual check', 'manual'), ('added, planned', 'done'))


def structure_dirs():
    return os.path.join(SIM, 'progress', 'structure'), os.path.join(VERIFY, 'docs', 'structure', 'baseline')


def run_envdiag(out, base):
    """envdiag.py into a private dir, then its files into out one by one -> error text ('' = fine)."""
    tmp = '%s.%d.tmp' % (out, os.getpid())
    cmd = [sys.executable, os.path.join(HERE, 'envdiag.py'), '-o', tmp, '--tree', VERIFY] + (['--compare', base] if base else [])
    try:
        r = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=300)
        if r.returncode not in (0, 2, 3):
            msg = r.stderr.decode('utf-8', 'replace').strip()
            msg = msg[max(0, msg.rfind('ERROR:')):].replace(REPO + os.sep, '')
            return re.sub(r'\s+', ' ', msg)[:400] or 'envdiag.py exit %d' % r.returncode
        new = os.listdir(tmp)
        os.makedirs(out, exist_ok=True)
        for f in new:
            replace_file(os.path.join(tmp, f), os.path.join(out, f))
        for f in os.listdir(out):
            if f not in new and f != 'state.json' and not f.endswith('.tmp'):
                try:
                    os.remove(os.path.join(out, f))
                except OSError:
                    pass
        return ''
    except (OSError, subprocess.SubprocessError) as x:
        return str(x)[:300]
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def env_structure(names, now):
    """The env structure as it is in the code now against the frozen baseline (docs/structure/baseline)."""
    out, base = structure_dirs()
    has = os.path.isfile(os.path.join(base, 'facts.txt'))
    d = {'baseline': has, 'read': '-', 'frozen': '-', 'state': 'na', 'error': '', 'notes': [], 'pending': '',
         'by': {n: {k: [] for k in PARTS} for n in names}}
    files = structure_sources()
    if not any(os.sep + 'uvc' + os.sep in f for f in files):
        return d
    key = ['%s %d %s' % (rel(f), os.path.getsize(f), mtime(f)) for f in files if os.path.isfile(f)]
    key = hashlib.sha256('\n'.join(key + [os.environ.get('ENVDIAG_DOT') or shutil.which('dot') or '']).encode('utf-8')).hexdigest()
    spath = os.path.join(out, 'state.json')
    st = load_json(spath, {})
    if st.get('key') != key or st.get('files') != tree_digest(out) or (st.get('error') and now - mtime(spath) > 600):
        err = run_envdiag(out, base if has else None)
        st = {'key': key, 'error': err, 'read': st.get('read', '-') if err else stamp(now, '%Y-%m-%d %H:%M:%S'), 'files': tree_digest(out)}
        write_atomic(spath, json.dumps(st))
    d.update(read=st.get('read', '-'), error=st.get('error', ''))
    log = re.split(r'(?m)^## ', read(os.path.join(VERIFY, 'docs', 'structure', 'CHANGELOG.md')))
    pend = [x.split('\n', 1)[0].strip() for x in log if re.search(r'(?m)^- Resolution: pending', x)]
    d['pending'] = pend[-1] if pend else ''
    if not has:
        return d
    lines = read(os.path.join(out, 'diff.txt')).splitlines()
    m = re.search(r'\(frozen ([^)]*)\).*: (DRIFT|OPEN ITEMS|OK)$', lines[0] if lines else '')
    if m:
        d['frozen'], d['state'] = m.group(1), {'DRIFT': 'critical', 'OPEN ITEMS': 'warning', 'OK': 'done'}[m.group(2)]
    owner = {}
    try:
        import envdiag
        owner = {it['id']: it.get('mod') or it.get('level') or 'system' for it in envdiag.planned_items(base)}
    except (ImportError, ValueError):
        pass
    sec = None
    for ln in lines[1:]:
        if ln.startswith('  note: '):
            d['notes'].append(ln[8:])
        if not ln.startswith('    '):
            sec = next((k for t, k in DIFF_SECTION if ln.strip().startswith(t)), None)
        elif sec:
            body = ln.strip()[2:]
            own = owner.get(body.split(':', 1)[0], 'system') if sec in ('missing', 'manual') else owner_of(body)
            own = re.sub(r'^(blk|subsys)_', '', own)
            d['by'].setdefault('system' if own == '*' else own, {k: [] for k in PARTS})[sec].append(body)
    return d


def sstate(c):
    return ('critical', 'drift') if c['gone'] else ('warning', 'open items') if c['unplanned'] or c['missing'] or c['manual'] else ('done', 'as planned')


def pictures(d):
    """{"cur/<view>" | "base/<view>": data URI} of the envdiag views, for one self-contained page."""
    st, pics = d.get('structure'), {}
    if not st:
        return pics
    out, base = structure_dirs()
    for tag, dirname in (('cur', out), ('base', base if st['baseline'] else None)):
        for p in sorted(glob.glob(os.path.join(dirname, 'env_structure_*.svg'))) if dirname else []:
            k = os.path.basename(p)[len('env_structure_'):-4]
            body = read(p)
            pics[tag + '/' + k] = 'data:image/svg+xml;base64,' + base64.b64encode(body.encode('utf-8')).decode()
            m = re.search(r'same shape: ([\w, ]+)', body)
            for other in m.group(1).split(', ') if m else []:
                pics.setdefault(tag + '/uvc_' + other.strip(), '@' + tag + '/' + k)
        p = os.path.join(dirname, 'sys_structure.svg') if dirname else ''
        if os.path.isfile(p):
            pics.setdefault('cur/levels', '@base/levels')
            pics[tag + '/levels'] = 'data:image/svg+xml;base64,' + base64.b64encode(read(p).encode('utf-8')).decode()
    return pics


def demo():
    def stages(states, notes=None):
        notes = notes or {}
        return [{'key': k, 'label': l, 'state': s, 'note': notes.get(k, '')} for (k, l), s in zip(STAGES, states)]

    def runs(ok, total, run, empty=0, stale=0):
        return {'pass': ok, 'total': total, 'run': run, 'empty': empty, 'blind': 0, 'stale': stale}

    def comp(n, s, ch, last, note, facts=''):
        return {'name': n, 'state': s, 'changed': ch, 'last': last, 'note': note, 'facts': facts}

    def case(n, body, oeda, rounds, err=None, gls=False):
        run = 'sim/uvm_scratch_oeda_mod_a_2026_12_23_14_10_05/sim_%s_iter0' % n
        built = oeda != 'compile_error'
        info = {'flow': 'oEDA', 'result': oeda, 'dir': run, 'log': run + '/sim.log' if built else 'sim/oeda_build/mod_a/compile.log', 'seed': '271828' if built else '',
                'wave': run + '/wave.fst' if oeda == 'pass' else '', 'err': err, 'tail': [], 'iters': 1,
                'rerun': './wsim_oeda -c %s%s' % (n, ' -seed 271828' if built else '')}
        info['open'] = 'gtkwave %s/wave.fst' % run[4:] if info['wave'] else ''
        info.update(view='', stale='', at=[])
        row = {'name': n, 'body': body, 'oeda': oeda, 'vcs': '-', 'gate': '-', 'post': '-', 'pre': True, 'gls': gls, 'rounds': rounds, 'sig': err['sig'] if err else '', 'info': {'oEDA': info}}
        if gls:                                  # one netlist run, no post-layout run yet
            run = 'sim/uvm_scratch_mod_a_2026_12_23_16_02_11__typ_gate/sim_%s_mod_a_iter0_gate' % n
            row['gate'] = 'pass'
            row['info']['VCS gate typ'] = dict(info, flow='VCS gate typ', result='pass', dir=run, log=run + '/sim.log', wave='', open='', err=None, rerun='./wsim -c %s -l gate -corner typ -fsdb -seed 7' % n)
        return row
    mod_a = {
        'name': 'mod_a', 'level': 'block',
        'agent': {'type': 'debug_agent', 'state': 'running', 'age_min': 2, 'since': '2026-12-23',
                  'activity': ['simulation running: %s %s', 'oEDA', 'mod_a'], 'source': 'file times + sim dirs + taskboard'},
        'stages': stages(['done', 'done', 'done', 'done', 'active', 'pending', 'active', 'pending'],
                         {'feat': ['%d points', 14], 'uvc': ['%d of %d files changed', 7, 8], 'tests': ['%d cases, %d not written yet', 6, 1],
                          'oeda': ['running, %d / %d pass', 4, 6], 'cov': ['line %d%%, %d holes', 78, 6]}),
        'features': {'done': 7, 'partial': 3, 'in-dev': 2, 'confirmed': 2, 'proposed': 0},
        'pass': {'oeda': runs(4, 6, 6, 1, 1), 'vcs': runs(0, 6, 0), 'gate': runs(2, 2, 2), 'post': runs(0, 2, 0)}, 'disabled': 0,
        'coverage': {'line': 78, 'toggle': 64, 'branch': 71, 'func': None, 'vcs': None, 'vcs_src': '-', 'trend': [31, 44, 52, 61, 70, 74, 78],
                     'trend_t': ['12-21 17:10', '12-22 09:40', '12-22 11:30', '12-22 15:02', '12-22 17:59', '12-23 11:25', '12-23 14:31'],
                     'nholes': 6, 'src': 'sim/uvm_scratch_oeda_mod_a_2026_12_23_14_10_05',
                     'holes': [['mod_a_core.v:212', 'line', 'error-response branch'], ['mod_a_core.v:340', 'branch', 'size < 4 path'],
                               ['mod_a_fifo.v:88', 'line', 'full && write'], ['tb_top.dut.cfg_reg[7]', 'toggle', 'bit never toggled']]},
        'components': [comp('mod_a_base_cfg.sv', 'done', '+29 / -1', '12-21 16:30', '', '3 constraint'),
                       comp('mod_a_coverage.sv', 'done', '+77 / -4', '12-22 14:08', '', '5 covergroup'),
                       comp('mod_a_driver.sv', 'done', '+212 / -9', '12-22 10:40', ''),
                       comp('mod_a_if.sv', 'done', '+48 / -3', '12-21 16:02', ''),
                       comp('mod_a_if_pc.sv', 'done', '+58 / -0', '12-22 15:20', '', '4 SVA, 3 cover property'),
                       comp('mod_a_monitor.sv', 'done', '+164 / -6', '12-22 11:15', ''),
                       comp('mod_a_ref_model.sv', 'done', '+240', '12-23 11:47', 'added by hand'),
                       comp('mod_a_scoreboard.sv', 'active', '+131 / -12', '12-23 15:31', '', '1 TODO'),
                       comp('mod_a_sequencer.sv', 'pending', '+0 / -0', '-', 'generated stub')],
        'ref_model': {'state': 'done', 'file': 'verify/uvc/mod_a/src/mod_a_ref_model.sv', 'integrated': ['referenced in %s', 'mod_a_pkg.sv, mod_a_scoreboard.sv'],
                      'last': '12-23 11:47', 'said': '-', 'assessment': 'needed - data transformation + FIFO ordering',
                      'plan': 'approved 2026-12-21', 'rstatus': 'integrated', 'note': ['referenced in %s', 'mod_a_pkg.sv, mod_a_scoreboard.sv']},
        'feature_list': [
            {'id': 'FP01', 'desc': 'reset values and idle behaviour', 'method': 'directed + SVA', 'status': 'done', 'cases': 'reset_block', 'evidence': 'cov_report: reset branches hit'},
            {'id': 'FP04', 'desc': 'prescaler programming', 'method': 'random', 'status': 'partial', 'cases': 'cfg_rand_block', 'evidence': 'cfg_reg[7:4] stuck at 0'},
            {'id': 'FP09', 'desc': 'error response handling', 'method': 'directed', 'status': 'in-dev', 'cases': 'err_resp_block', 'evidence': '-'},
            {'id': 'FP13', 'desc': 'low-power entry / exit', 'method': 'directed', 'status': 'confirmed', 'cases': '-', 'evidence': '-'}],
        'cases': [case('mod_a_smoke_block_test', 'filled', 'pass', 4, gls=True), case('mod_a_reset_block_test', 'filled', 'pass', 3, gls=True),
                  case('mod_a_write_read_block_test', 'filled', 'pass', 3), case('mod_a_size_rand_block_test', 'filled', 'pass', 3),
                  case('mod_a_fifo_stress_block_test', 'filled', 'fail', 3, {
                      'sig': 'UVM_ERROR @ 18450ns: mod_a_scoreboard [CMP] exp 0x3c got 0x00', 'line': 212, 'time': '18450ns', 'comp': 'mod_a_scoreboard',
                      'src': 'mod_a_scoreboard.sv:88', 'text': [[211, 'UVM_INFO mod_a_monitor.sv(61) @ 18450ns: mod_a_monitor [MON] read addr 0x20 data 0x00'],
                                                                [212, 'UVM_ERROR mod_a_scoreboard.sv(88) @ 18450ns: mod_a_scoreboard [CMP] exp 0x3c got 0x00'],
                                                                [213, 'UVM_INFO mod_a_driver.sv(45) @ 18460ns: mod_a_driver [DRV] write addr 0x24 data 0x5a']]}),
                  case('mod_a_err_resp_block_test', 'stub', 'compile_error', 1, {
                      'sig': '%Error: mod_a_seq.sv:120: syntax error', 'line': 31, 'time': '', 'comp': '', 'src': '', 'text': [[31, '%Error: mod_a_seq.sv:120: syntax error']]})],
        'runs': [{'when': '12-23 15:33', 'flow': 'oEDA', 'target': 'mod_a', 'state': 'running', 'pass': 1, 'fail': 0, 'total': 6, 'min': 4, 'dir': 'sim/uvm_scratch_oeda_mod_a_2026_12_23_15_33_02'},
                 {'when': '12-23 14:10', 'flow': 'oEDA', 'target': 'mod_a', 'state': 'finished', 'pass': 4, 'fail': 2, 'total': 6, 'min': 21, 'dir': 'sim/uvm_scratch_oeda_mod_a_2026_12_23_14_10_05'},
                 {'when': '12-23 11:02', 'flow': 'oEDA', 'target': 'mod_a', 'state': 'finished', 'pass': 3, 'fail': 3, 'total': 6, 'min': 23, 'dir': 'sim/uvm_scratch_oeda_mod_a_2026_12_23_11_02_40'}],
        'bugs': [{'id': 'B3', 'state': 'open', 'title': 'FIFO overflow: expected data differs after full', 'cause': '-', 'date': '2026-12-23'},
                 {'id': 'B2', 'state': 'fixed', 'title': 'monitor samples one cycle late', 'cause': 'sampled on ready, not valid && ready', 'date': '2026-12-22'}],
        'gaps': ['narrow transfers (size < 4) never sent - FP06', 'prescaler values other than 0 - FP04'],
        
        'events': [['2026-12-23 14:31', 'sim', 'oEDA mod_a finished: 4 of 6 passed'], ['2026-12-23', 'debug_agent', 'bug: FIFO overflow: expected data differs after full'],
                   ['2026-12-22', 'dev_agent', 'case batch 2 written (size_rand, fifo_stress)']]}
    mod_b = {
        'name': 'mod_b', 'level': 'block',
        'agent': {'type': 'dev_agent', 'state': 'running', 'age_min': 1, 'since': '2026-12-23', 'activity': ['%s %s', 'Edit', 'verify/uvc/mod_b/src/mod_b_driver.sv'],
                  'source': 'activity hook'},
        'stages': stages(['done', 'active', 'blocked', 'pending', 'active', 'pending', 'pending', 'pending'],
                         {'feat': ['%d points', 15], 'uvc': ['%d of %d files changed', 3, 8], 'ref': ['plan waits for your approval'], 'oeda': ['%d / %d pass', 1, 1]}),
        'features': {'done': 0, 'partial': 0, 'in-dev': 4, 'confirmed': 11, 'proposed': 0}, 'pass': {'oeda': runs(1, 1, 1, 1), 'vcs': runs(0, 1, 0), 'gate': runs(0, 0, 0), 'post': runs(0, 0, 0)}, 'disabled': 0,
        'coverage': {'line': None, 'toggle': None, 'branch': None, 'func': None, 'vcs': None, 'vcs_src': '-', 'trend': [], 'trend_t': [], 'holes': [], 'nholes': 0, 'src': '-'},
        'components': [comp('mod_b_driver.sv', 'active', '+88 / -4', '12-23 15:34', ''), comp('mod_b_if.sv', 'done', '+36 / -2', '12-23 14:41', ''),
                       comp('mod_b_monitor.sv', 'done', '+12 / -0', '12-23 14:50', '', '2 TODO'), comp('mod_b_scoreboard.sv', 'pending', '+0 / -0', '-', 'generated stub')],
        'ref_model': {'state': 'blocked', 'file': '-', 'integrated': '-', 'last': '-', 'said': '-', 'assessment': 'needed - stateful protocol translation',
                      'plan': 'submitted 2026-12-23', 'rstatus': 'not started', 'note': ['plan waits for your approval']},
        'feature_list': [{'id': 'FP01', 'desc': 'reset and link bring-up', 'method': 'directed', 'status': 'in-dev', 'cases': '-', 'evidence': '-'}],
        'cases': [case('mod_b_smoke_block_test', 'filled', 'pass', 1)],
        'runs': [{'when': '12-23 14:22', 'flow': 'oEDA', 'target': 'mod_b_smoke_block_test', 'state': 'finished', 'pass': 1, 'fail': 0, 'total': 1, 'min': 6, 'dir': 'sim/uvm_scratch_oeda_mod_b_smoke_block_test_2026_12_23_14_22_10'}],
        'bugs': [], 'gaps': [], 
        'events': [['2026-12-23', 'dev_agent', 'ref-model assessment: needed - plan submitted']]}
    mod_c = {
        'name': 'mod_c', 'level': 'block',
        'agent': {'type': 'dev_agent', 'state': 'waiting', 'age_min': 47, 'since': '2026-12-23', 'activity': ['feature list proposed - waiting for your confirmation'], 'source': 'file times + sim dirs'},
        'stages': stages(['blocked'] + ['pending'] * 7, {'feat': ['%d proposed, waiting for you', 9]}),
        'features': {'done': 0, 'partial': 0, 'in-dev': 0, 'confirmed': 0, 'proposed': 9}, 'pass': {k: runs(0, 0, 0) for k in RESULTS}, 'disabled': 0,
        'coverage': {'line': None, 'toggle': None, 'branch': None, 'func': None, 'vcs': None, 'vcs_src': '-', 'trend': [], 'trend_t': [], 'holes': [], 'nholes': 0, 'src': '-'},
        'components': [], 'ref_model': {'state': 'na', 'file': '-', 'integrated': '-', 'last': '-', 'said': '-', 'assessment': '-', 'plan': '-', 'rstatus': '-', 'note': ['no reference model file']},
        'feature_list': [{'id': 'FP01', 'desc': 'register access', 'method': 'RAL frontdoor', 'status': 'proposed', 'cases': '-', 'evidence': '-'}],
        'cases': [], 'runs': [], 'bugs': [], 'gaps': [], 'events': []}
    inv = 'sim/uvm_scratch_oeda_mod_a_2026_12_23_15_33_02'
    run = {'iter': 0, 'dir': inv, 'log': inv + '/sim.log', 'at': None}

    def lc(name, state, **more):
        return dict({'case': name, 'mod': 'mod_a', 'state': state, 'runs': 1, 'done': 0, 'bad': 0, 'active': [], 'left': None, 'min': 0, 'usual': None, 'log': ''}, **more)
    return {
        'project': 'chip', 'generated': '2026-12-23 15:37:00', 'demo': True, 'refresh_s': 60, 't': 0,
        'agents': [{'aid': 'a1', 'type': 'debug_agent', 'mod': 'mod_a', 'task': 'debug mod_a fifo tests', 'activity': ['%s %s', 'Bash', 'wsim_oeda -m mod_a'], 'busy_min': 4, 'age_min': 4, 'since': '12-23 13:58',
                    'ckpt': ['2026-12-23 15:20', '[oeda] fix round 2: 4 of 6 cases pass', True], 'calls': 41, 'nfiles': 1, 'files': [['verify/uvc/mod_a/src/mod_a_scoreboard.sv', '']],
                    'sims': [{'flow': 'oEDA', 'target': 'mod_a', 'state': 'running', 'dir': inv}],
                    'acts': [{'t': '15:33:02', 'tool': 'Bash', 'what': 'wsim_oeda -m mod_a', 'sec': None, 'state': 'running'},
                             {'t': '15:32:10', 'tool': 'Edit', 'what': 'verify/uvc/mod_a/src/mod_a_scoreboard.sv', 'sec': 0.1, 'state': ''},
                             {'t': '15:30:44', 'tool': 'Bash', 'what': 'wsim_oeda -c mod_a_reg_rw_block_test', 'sec': 71, 'state': 'failed'}]},
                   {'aid': 'a2', 'type': 'dev_agent', 'mod': 'mod_b', 'task': 'develop mod_b driver and monitor', 'activity': ['%s %s', 'Edit', 'verify/uvc/mod_b/src/mod_b_driver.sv'], 'age_min': 1, 'since': '12-23 14:40'}],
        'needs_user': [{'mod': 'mod_c', 'kind': 'Feature list', 'text': ['%d proposed feature points wait for your confirmation', 9], 'wait': '47 min', 'where': 'verify/docs/features/mod_c/mod_c_features.md'},
                       {'mod': 'mod_b', 'kind': 'Reference model', 'text': ['development plan %s - approve it before the model is written', 'submitted 2026-12-23'], 'wait': '1 h 09 min', 'where': 'verify/docs/features/mod_b/PROGRESS.md'}],
        'alerts': [{'level': 'serious', 'mod': 'mod_a', 'text': ['%s failed %d runs in a row - the debug loop is not converging', 'mod_a_fifo_stress_block_test', 3], 'sec': 'tests', 'case': 'mod_a_fifo_stress_block_test'},
                   {'level': 'warning', 'mod': 'mod_a', 'text': ['%s does not build on %s (compile_error)', 'mod_a_err_resp_block_test', 'oEDA'], 'sec': 'tests', 'case': 'mod_a_err_resp_block_test/oEDA'}],
        'runs_live': [{'mod': 'mod_a', 'flow': 'oEDA', 'target': 'mod_a', 'elapsed': 4, 'typical': 22, 'done': 2, 'total': 6, 'pass': 1, 'fail': 1, 'left': 1080, 'blind': 1, 'phase': '',
                       'listed': True, 'dir': inv, 'tail': 'UVM_INFO @ 9120ns: mod_a_fifo_stress_seq: burst 14/64', 'now': [{}, {}],
                       'cases': [lc('mod_a_smoke_block_test', 'pass', done=1), lc('mod_a_reg_rw_block_test', 'fail', done=1, bad=1),
                                 lc('mod_a_fifo_stress_block_test', 'simulating', active=[dict(run, min=3, pct=22, left=640, usual=820.0, late=False, quiet=0)]),
                                 lc('mod_a_size_rand_block_test', 'simulating', active=[dict(run, min=14, pct=61, left=300, usual=700.0, late=False, quiet=12)]),
                                 lc('mod_a_err_resp_block_test', 'queued'), lc('mod_a_reset_block_test', 'notstarted')]}],
        'trend': {'t': ['12-22 17:59', '12-23 11:25', '12-23 14:22', '12-23 14:31'], 'oeda': [50, 50, 57, 71],
                  'ft': ['12-22 11:30', '12-22 17:59', '12-23 14:31'], 'feat': [5, 13, 18]}, 'hook': True,
        'modules': [mod_a, mod_b, mod_c]}


# ------------------------------------------------------------------ text + HTML views
ICON = {'done': '\u2713', 'active': '\u25b6', 'blocked': '!', 'pending': '\u25cb', 'na': '\u2013', 'running': '\u25b6',
        'waiting': '\u2759\u2759', 'idle': '\u25cb', 'stalled': '!', 'pass': '\u2713', 'fail': '\u2715', 'warning': '\u25b2',
        'serious': '\u25b2', 'critical': '\u2715', 'finished': '\u2713', 'aborted': '!', 'open': '\u2715', 'fixed': '\u2713'}

def M(x):
    """a message: plain text (from a project file - shown as written) or [template, args...]"""
    if isinstance(x, list):
        try:
            return x[0] % tuple(x[1:])
        except (TypeError, ValueError):
            return ' '.join(str(a) for a in x)
    return x or ''


def scls(state):
    return state if state in ICON else ('fail' if state in ENV_STATUS + ('sim_timeout',) else 'pending')


STATES = (('pass', 'pass', 'p'), ('fail', 'failed', 'x'), ('simulating', 'simulating', 's'), ('building', 'building', 'b'), ('submitted', 'waiting for a job', 'q'),
          ('queued', 'queued', 'q'), ('notstarted', 'not started', 'r'))
STATE_CHIP = {'pass': 'pass', 'simulating': 'running', 'building': 'active', 'submitted': 'pending', 'queued': 'pending', 'notstarted': 'pending'}


def state_counts(cases):
    out = dict.fromkeys([k for k, _, _ in STATES], 0)
    for c in cases:
        out[c['state'] if c['state'] in out else 'fail'] += 1
    return out


def state_words(cases):
    n = state_counts(cases)
    return ', '.join('%d %s' % (n[k], w) for k, w, _ in STATES if n[k])


def state_bar(cases):
    n = state_counts(cases)
    return '<span class="pf wide">%s</span>' % ''.join('<span class="%s" style="flex:%d" title="%d %s"></span>' % (cl, n[k], n[k], w) for k, w, cl in STATES if n[k])


def dur_txt(sec):
    return 'less than 1 min' if sec < 60 else age_txt(sec)


def about(sec):
    return dur_txt(sec) if sec < 60 else 'about ' + dur_txt(sec)


def left_txt(r):
    """'' or ', about 6 min left' of an invocation"""
    if r.get('phase'):
        return ', ' + r['phase']
    if r['left'] is None:
        return ', no passed run yet to estimate from'
    return ', %s left' % about(r['left']) + (' + %d runs without history' % r['blind'] if r['blind'] else '')


def text_view(d):
    out = ['%s %s - %s' % ('Verification progress', d['project'], d['generated'])]
    for n in d['needs_user']:
        out.append('  [%s] %s - %s: %s' % ('DECIDE', n['mod'], n['kind'], M(n['text'])))
    for a in d['alerts']:
        out.append('  [%s] %s: %s' % (a['level'].upper(), a['mod'], M(a['text'])))
    if not d['modules']:
        out.append('  ' + 'no modules in the config yet')
    for m in d['modules']:
        f, c = m['features'], m['coverage']
        marks = ''.join({'done': '#', 'active': '>', 'blocked': '!', 'pending': '.', 'na': '-'}[s['state']] for s in m['stages'])
        o, v = m['pass']['oeda'], m['pass']['vcs']
        out.append('  %-14s [%s] %-22s %s %d/%d  oEDA %s  VCS %s  %s %s' % (
            m['name'], marks, m['agent'].get('label') or ('%s %s' % (m['agent']['type'], m['agent']['state'])).strip('- '), 'features',
            f['done'], sum(f.values()), '%d/%d' % (o['pass'], o['total']) if o['run'] else '-', '%d/%d' % (v['pass'], v['total']) if v['run'] else '-',
            'line cov', '%d%%' % c['line'] if c['line'] is not None else '-'))
        if m['pass']['gate']['total']:
            out.append('  %-14s  post-sim: %s' % ('', '  '.join('%s %s' % (k, '%d/%d' % (p['pass'], p['total']) if p['run'] else '-/%d' % p['total']) for k, p in ((k, m['pass'][k]) for k in ('gate', 'post')))))
        out.append('  %-14s  %s' % ('', M(m['agent']['activity'])))
        out += ['  %-14s  + %s: %s' % ('', x['type'], M(x['activity'])) for x in m['agent'].get('also', [])]
    for a in d.get('agents') or []:
        if a.get('task'):
            out.append('  [%s] %s %s: %s - now: %s' % ('AGENT', a['type'], a['mod'] or 'whole project', a['task'], M(a['activity'])))
    for r in d['runs_live']:
        out.append('  [%s] %s %s %s: %d min, %d / %d runs finished%s - %s' % ('RUNNING', r['mod'], r['flow'], r['target'], r['elapsed'], r['done'], r['total'],
                                                                                   left_txt(r), state_words(r['cases'])))
    out.append('  ' + 'stages: ' + ' '.join('%d %s' % (i + 1, l) for i, (_, l) in enumerate(STAGES)) + '   # ' + 'done' + '  > ' + 'active' + '  ! ' + 'blocked' + '  . ' + 'pending')
    return '\n'.join(out)


def chip(state, text=None):
    text = state if text is None else text
    return '<span class="chip s-%s"><i>%s</i>%s</span>' % (scls(state), ICON.get(scls(state), ''), e(text))


def meter(val, label=''):
    if val is None:
        return '<span class="mute">%s</span>' % e((label or '-'))
    return ('<span class="meter" title="%s%%"><span class="track"><span class="fill" style="width:%d%%"></span></span>'
            '<b>%d%%</b></span>' % (val, max(2, val), val))


def ratio(p):
    if not p['run']:
        return '<span class="mute">not run</span>' + ('<span class="sub">0 / %d</span>' % p['total'] if p['total'] else '')
    return meter(pct(p['pass'], p['total'])) + '<span class="sub">%d / %d%s</span>' % (p['pass'], p['total'], ''.join(', ' + x for x in pass_notes(p)))


def post_ratio(m):
    """Pass rates of the post-sim cases, one line per level"""
    if not m['pass']['gate']['total']:
        return '<span class="mute">no case</span>'
    return ''.join('<span class="sim"><span class="sub inl">%s</span> %s</span>' % (k, ratio(m['pass'][k])) for k in ('gate', 'post'))


def pass_notes(p):
    """What stands behind a pass rate over all cases"""
    return ['%d %s' % (n, t) for n, t in ((p['run'] - p['pass'], 'failed'), (p['total'] - p['run'], 'not run'),
                                          (p['empty'], 'passed without a stimulus'), (p['blind'], 'passed without a comparison'), (p['stale'], 'older than the code')) if n]


def jump(mod, sec, text, case=''):
    """Link inside the page: module tab, its section (unfolded), and one case there; text is html"""
    return '<a class="jp" href="#%s" onclick="return jump(%s)">%s</a>' % (e(mod), e(json.dumps([mod, sec, case])[1:-1]), text)


def stepper(stages, mod, big=False):
    out = ['<ol class="steps%s">' % (' big' if big else '')]
    for s in stages:
        note = M(s['note'])
        tip = s['label'] + ': ' + s['state'] + (' - ' + note if note else '')
        body = '<i>%s</i>' % ICON[s['state']]
        if big:
            body += '<b>%s</b><em>%s</em>' % (e(s['label']), e(note or s['state']))
        out.append('<li class="s-%s" title="%s">%s</li>' % (s['state'], e(tip), jump(mod, STAGE_SEC[s['key']], body)))
    return ''.join(out) + '</ol>'


def featbar(f, legend=False):
    tot = sum(f.values())
    if not tot:
        return '<span class="mute">%s</span>' % 'no feature list'
    seg = ''.join('<span class="f-%s" style="flex:%d" title="%s: %d"></span>' % (k.replace('-', ''), f[k], lab, f[k])
                  for k, lab in FEAT_ORDER if f.get(k))
    txt = '<span class="sub">%s</span>' % ('%d / %d done' % (f['done'], tot) + ((', ' + '%d partial' % f['partial']) if f['partial'] else ''))
    leg = ''
    if legend:
        leg = '<div class="legend">' + ''.join('<span><i class="f-%s"></i>%s %d</span>' % (k.replace('-', ''), lab, f.get(k, 0))
                                               for k, lab in FEAT_ORDER) + '</div>'
    return '<span class="fbar">%s</span>%s%s' % (seg, txt, leg)


def linechart(labels, name, vals, title):
    if len(vals) < 2:
        return '<p class="mute">needs at least two points</p>'
    W, H, Lm, R, T, B = 560, 190, 34, 130, 14, 26
    n = len(labels)
    xs = [Lm + (W - Lm - R) * i / float(n - 1) for i in range(n)]

    def y(v):
        return T + (H - T - B) * (1 - v / 100.0)
    o = ['<svg viewBox="0 0 %d %d" role="img" aria-label="%s">' % (W, H, e(title))]
    for g in (0, 50, 100):
        o.append('<line class="grid" x1="%d" x2="%d" y1="%.1f" y2="%.1f"/><text class="tick" x="%d" y="%.1f" text-anchor="end">%d%%</text>'
                 % (Lm, W - R, y(g), y(g), Lm - 6, y(g) + 4, g))
    for i in (0, n - 1):
        o.append('<text class="tick" x="%.1f" y="%d" text-anchor="%s">%s</text>' % (xs[i], H - 8, 'start' if i == 0 else 'end', e(labels[i])))
    o.append('<polyline class="ln" points="%s"/>' % ' '.join('%.1f,%.1f' % (xs[i], y(v)) for i, v in enumerate(vals)))
    for i, v in enumerate(vals):
        o.append('<circle class="pt" cx="%.1f" cy="%.1f" r="4"/><circle class="hit" cx="%.1f" cy="%.1f" r="11"><title>%s - %s: %d%%</title></circle>'
                 % (xs[i], y(v), xs[i], y(v), e(name), e(labels[i]), v))
    o.append('<text class="endlab" x="%.1f" y="%.1f">%s %d%%</text></svg>' % (xs[-1] + 10, y(vals[-1]) + 4, e(name), vals[-1]))
    rows = ''.join('<tr><td>%s</td><td class="num">%d%%</td></tr>' % (e(labels[i]), vals[i]) for i in range(n))
    o.append('<details class="tv"><summary>%s</summary><table><tr><th>%s</th><th class="num">%s</th></tr>%s</table></details>'
             % ('Table view', 'when', e(name), rows))
    return ''.join(o)


def table(head, rows, cls='', tags=None):
    if not rows:
        return '<p class="mute">%s</p>' % 'nothing yet'
    return '<div class="scroll"><table class="%s"><tr>%s</tr>%s</table></div>' % (
        cls, ''.join('<th>%s</th>' % e(h) for h in head), ''.join('<tr%s>%s</tr>' % (' data-f=\"%s\"' % e(tags[n]) if tags else '', ''.join('<td>%s</td>' % c for c in r)) for n, r in enumerate(rows)))


def card(title, body, sub='', cid=''):
    return '<section class="card"%s><h3>%s%s</h3>%s</section>' % (' id="%s"' % cid if cid else '', e(title), ('<span>%s</span>' % e(sub)) if sub else '', body)


def agent_chip(a):
    return chip(a['state'], a['label'] if a.get('label') else (a['type'] + ' ' + a['state']) if a['type'] != '-' else a['state'])


def also_line(a):
    return ''.join('<span class="sub act">+ %s: %s</span>' % (e(x['type']), e(M(x['activity']))) for x in a.get('also', []))


def live_case(c, r, outdir):
    """Row of one selected case of a running invocation"""
    word = dict((k, w) for k, w, _ in STATES).get(c['state'], c['state'])
    state = chip(STATE_CHIP.get(c['state'], c['state'] if c['state'] in ICON else 'fail'), c.get('why') or word if c['state'] == 'fail' else word)
    runs = '%d / %d%s' % (c['done'], c['runs'], ', <b>%d failed</b>' % c['bad'] if c['bad'] and c['runs'] > 1 else '')
    prog, links = [], []
    for x in c['active'][:4]:
        note = 'no log output for %d min' % x['quiet'] if x['quiet'] else 'longer than usual (%s)' % dur_txt(x['usual']) if x['late'] else \
            '%s left' % about(x['left']) if x['left'] is not None else 'near its usual end' if x['pct'] is not None else 'no passed run yet to compare with'
        prog.append('<span class="sim">%s%s<span class="sub inl%s"> %s</span></span>' % (
            meter(x['pct']) if x['pct'] is not None else '', e(' %d min' % x['min'] if x['min'] else ' <1 min'), ' warn' if x['quiet'] or x['late'] else '', e(note)))
        links.append('<span class="sim nw">%s %s</span>' % (file_link(x['log'], 'log' + (' %d' % x['iter'] if c['runs'] > 1 else ''), outdir), file_link(x['dir'], 'directory', outdir)))
    if len(c['active']) > 4:
        prog.append('<span class="sub">+ %d more</span>' % (len(c['active']) - 4))
    if c['state'] in ('building', 'submitted') and not c['active']:
        prog.append(e(('%d min' % c['min'] if c['min'] else '<1 min') + (', usually %s' % dur_txt(c['usual']) if c['usual'] else '')))
    if c['log']:
        links.append(file_link(c['log'], 'compile log' if os.path.basename(c['log']) == 'compile.log' else 'log of the failure', outdir))
    return [jump(c['mod'], 'tests', '<code>%s</code>' % e(c['case']), c['case'] + '/' + r['flow']) if c['mod'] else '<code>%s</code>' % e(c['case']), state, runs, ''.join(prog), ''.join(links)]


def live_block(r, outdir):
    """One wsim / wsim_oeda command: head line, then its modules with their cases"""
    rank = {k: n for n, k in enumerate(run_state.ORDER)}
    out = ['<div class="inv"><p><b>%s</b> <code>%s</code> - %s<span class="sub">%s</span></p>' % (
        e(r['flow']), e(r['target']), e('%d min%s' % (r['elapsed'], left_txt(r))),
        '%s%s' % (e('%d of %d runs finished, %d failed%s - ' % (r['done'], r['total'], r['fail'], '' if r['listed'] else ' (total taken from the case JSON)')), file_link(r['dir'], r['dir'], outdir)))]
    mods = sorted(set(c['mod'] for c in r['cases']))
    for m in mods:
        cs = sorted((c for c in r['cases'] if c['mod'] == m), key=lambda c: (rank.get(c['state'], 0), c['case']))
        out.append('<details class="lm" data-k="%s"%s><summary><b>%s</b> %s <span class="sub inl">%s</span></summary>%s%s</details>' % (
            e('live/%s/%s/%s' % (r['flow'], r['target'], m)), ' open' if len(r['cases']) <= 12 or len(mods) == 1 else '', e(m or 'other cases'), state_bar(cs), e(state_words(cs)),
            table(['Case', 'State', 'Runs', 'Progress', 'Open'], [live_case(c, r, outdir) for c in cs[:80]], 'live'),
            '<p class="sub">%s</p>' % e('+ %d more: %s' % (len(cs) - 80, state_words(cs[80:]))) if len(cs) > 80 else ''))
    return ''.join(out) + ('<p class="sub">last log line: <code>%s</code></p>' % e(r['tail']) if r['tail'] else '') + '</div>'


def idle_block(ms, live):
    """Latest result of every case of the modules (per flow) that no running command works on"""
    busy, rows = set((c['mod'], result_key(r['flow'])) for r in live for c in r['cases']), []
    for m in ms:
        for flow, k in (('oEDA', 'oeda'), ('VCS', 'vcs')) + ((('VCS gate', 'gate'), ('VCS post', 'post')) if m['pass']['gate']['total'] else ()):
            if (m['name'], k) in busy:
                continue
            cs = [{'case': x['name'], 'state': {'-': 'notstarted'}.get(x[k], x[k])} for x in m['cases'] if x['pre' if k in ('oeda', 'vcs') else 'gls']]
            if not cs:
                continue

            def names(want):
                hit = [c['case'] for c in cs if want(c['state'])]
                return ''.join('<span class="sim">%s</span>' % jump(m['name'], 'tests', e(c), c + ('' if ' ' in flow else '/' + flow)) for c in hit[:6]) + (
                    '<span class="sub">+ %d more</span>' % (len(hit) - 6) if len(hit) > 6 else '') or '<span class="mute">-</span>'
            rows.append([jump(m['name'], 'tests', '<b>%s</b>' % e(m['name'])), flow, state_bar(cs) + '<span class="sub">%s</span>' % e(state_words(cs).replace('not started', 'never run')),
                         names(lambda s: s not in ('pass', 'notstarted')), names(lambda s: s == 'notstarted')])
    return '<details data-k="live/idle"><summary>Modules not running: latest result of every case <span class="mute">%d</span></summary>%s</details>' % (
        len(rows), table(['Module', 'Flow', 'Cases', 'Failed', 'Never run'], rows)) if rows else ''


def rerun_all(infos):
    """One command line that runs the failed cases again, one after the other"""
    return '; '.join(dict.fromkeys(i['rerun'] for i in infos if i['result'] != 'pass' and i.get('rerun')))


def module_flag(m, alerts, needs):
    """Mark of the module's tab: ['red' | 'yellow', why] or None"""
    bad = len(set(x['name'] for x in m['cases'] for i in x['info'].values() if i['result'] != 'pass'))
    mine = [a for a in alerts if a['mod'] == m['name']]
    red = (['%d failing case%s' % (bad, '' if bad == 1 else 's')] if bad else []) + [M(a['text']) for a in mine if a['level'] in ('critical', 'serious')]
    yellow = ['waits for you: %s' % n['kind'] for n in needs if n['mod'] == m['name']] + [M(a['text']) for a in mine if a['level'] not in ('critical', 'serious')]
    why = red + yellow
    return ['red' if red else 'yellow', '; '.join(why[:4]) + ('; ...' if len(why) > 4 else '')] if why else None


def agent_more(a, outdir):
    """Last actions, edited files and simulations of a sub-agent, folded"""
    if not a.get('calls'):
        return ''
    count = lambda n, w: '%d %s%s' % (n, w, '' if n == 1 else 's')
    acts = table(['Started', 'Action', 'Took'], [[e(x['t']), '%s <code>%s</code>' % (e(x['tool']), e(x['what'])),
                                                  '<b>%s</b>' % e(x['state']) if x['state'] else '-' if x['sec'] is None else e('%g s' % x['sec'] if x['sec'] < 100 else dur_txt(x['sec']))] for x in a['acts']], 'live')
    files = ''.join('<li><code>%s</code></li>' % (file_link(pg, f, outdir) if pg else e(f)) for f, pg in a['files'])
    sims = ''.join('<li>%s <a href="%s" target="_blank" rel="noopener">%s</a> %s</li>' % (e(x['flow']), e(href(x['dir'] + '/result.txt', outdir)), e(x['target']), chip(x['state'])) for x in a['sims'])
    return '<details data-k="agent/%s"><summary>%s</summary>%s%s%s</details>' % (
        e(a['aid']), e(', '.join([count(a['calls'], 'action')] + ([count(a['nfiles'], 'file') + ' edited'] if files else []) + ([count(len(a['sims']), 'simulation')] if sims else []))), acts,
        '<p class="sub">Edited files%s</p><ul class="plain">%s</ul>' % (e(' (newest %d of %d)' % (len(a['files']), a['nfiles']) if a['nfiles'] > len(a['files']) else ''), files) if files else '',
        '<p class="sub">Simulations it started</p><ul class="plain">%s</ul>' % sims if sims else '')


def agents_card(d, outdir):
    def who(a, sub):
        return '<b>%s</b><span class="sub nw">%s</span>' % (e(a['type']), e(sub))

    def mod(a):
        return '<a href="#%s" onclick="return show(\'%s\')">%s</a>' % (a['mod'], a['mod'], e(a['mod'])) if a['mod'] else '<span class="mute">whole project</span>'

    def ckpt(a):
        c = a.get('ckpt')
        return '%s<span class="sub">%s</span>' % (e(c[1]), e(c[0] + ('' if c[2] else ' - before this agent started'))) if c else '<span class="mute">-</span>'
    task = lambda a: e(a.get('task') or '') or '<span class="mute">-</span>'
    rows = []
    for a in d.get('agents') or []:
        busy = a.get('busy_min')
        now = '%s min' % busy if busy else 'less than 1 min'
        sign = 'running for %s' % now if busy is not None else 'last action %s ago' % dur_txt((a['age_min'] or 0) * 60)
        rows.append([who(a, 'since %s' % a['since']), mod(a), task(a), '%s<span class="sub">%s</span>%s' % (e(M(a['activity'])), e(sign), agent_more(a, outdir)), ckpt(a)])
    out = '<div data-n="%d">%s' % (len(rows), table(['Agent', 'Module', 'Task', 'Doing now', 'Latest checkpoint'], rows, 'agents'))
    if d.get('ended'):
        out += '<details data-k="agents/ended"><summary>Ended in the last 12 hours <span class="mute">%d</span></summary>%s</details>' % (len(d['ended']), table(
            ['Agent', 'Module', 'Task', 'What it did', 'Latest checkpoint'],
            [[who(a, '%s, %s' % (a['last'], 'took %s' % dur_txt(a['min'] * 60))), mod(a), task(a),
              ('' if a['ended'] == 'ended' else '<b>%s</b>' % e(a['ended'])) + (agent_more(a, outdir) or '<span class="mute">-</span>'), ckpt(a)] for a in d['ended']], 'agents'))
    return card('Agents at work', out + '</div>', 'sub-agents that started and did not end; the leader is not listed' if d.get('hook') else
                'estimated from file times: the activity hook is not registered', 'c-agents')


def failures(ms):
    """[{text, at, cases: [(module, case, flow)]}] of the latest failed results, the same error together, most cases first"""
    out = {}
    for m in ms:
        for x in m['cases']:
            for flow, i in sorted(x['info'].items()):
                if i['result'] == 'pass':
                    continue
                sig = re.sub(r'^(UVM_\w+)\s+@\s*[^:]*:\s*\S+\s*', r'\1 ', i['err']['sig']) if i['err'] else '%s - no error line in the log' % i['result']
                key = re.sub(r"\d*'?h[0-9a-fA-F_xz]+\b|0x[0-9a-fA-F]+|\b[0-9a-f]*\d[0-9a-f]*\b", '#', sig)
                g = out.setdefault(key, {'text': sig, 'at': [], 'cases': [], 'infos': []})
                g['at'] = g['at'] or i.get('at') or []
                g['infos'].append(i)
                g['cases'].append((m['name'], x['name'], flow))
    return sorted(out.values(), key=lambda g: (-len(g['cases']), g['text']))


def overview(d, outdir):
    ms = d['modules']
    f = {k: sum(m['features'].get(k, 0) for m in ms) for k in FEAT_KEYS}
    op, vp, gp, pp = [{x: sum(m['pass'][k][x] for m in ms) for x in ('pass', 'total', 'run', 'empty', 'blind', 'stale')} for k in RESULTS]
    ag, live = d['agents'], d['runs_live']
    sims = sum(len(r['now']) for r in live)

    def rate(p):
        return ('%d%%' % pct(p['pass'], p['total'])) if p['run'] else ('not run' if p['total'] else '-')
    tiles = [('Agents active', ('' if d.get('hook') else '~') + str(len(ag)),
              '%d waiting for you' % sum(1 for m in ms if m['agent']['state'] == 'waiting') + ('' if d.get('hook') else ' - estimated from file times'), 'c-agents'),
             ('Feature points verified', '%d / %d' % (f['done'], sum(f.values())), '%d partial are not counted' % f['partial'] + (' - %d done without passing cases' % sum(m.get('weak', 0) for m in ms) if any(m.get('weak') for m in ms) else ''), 'c-modules'),
             ('oEDA pass rate', rate(op), ' - '.join(['%d / %d RTL cases, latest run each' % (op['pass'], op['total'])] + pass_notes(op)), 'c-modules'),
             ('VCS pass rate', rate(vp), ' - '.join(['sign-off flow, %d / %d RTL cases' % (vp['pass'], vp['total'])] + (pass_notes(vp) if vp['run'] else [])), 'c-modules'),
             ('Simulations running', str(sims), 'in %d wsim / wsim_oeda command%s%s' % (len(live), '' if len(live) == 1 else 's', ' - building or between runs' if live and not sims else ''), 'c-running')]
    if gp['total']:
        tiles.insert(4, ('Post-sim pass rate', ' / '.join(rate(p) for p in (gp, pp)), 'gate / post - ' + ' - '.join('%s: %s' % (k, ', '.join(['%d / %d cases' % (p['pass'], p['total'])] + (pass_notes(p) if p['run'] else [])))
                                                                                                              for k, p in (('gate', gp), ('post', pp))), 'c-modules'))
    out = ['<div class="tiles">%s</div>' % ''.join('<a class="tile" href="#overview" onclick="return go(\'%s\')"><span>%s</span><b>%s</b><em>%s</em></a>' % (i, e(a), e(b), e(c)) for a, b, c, i in tiles)]
    need = ''.join('<li><i class="ic s-waiting">%s</i><div><b>%s</b><p>%s</p><span class="sub">waiting %s - %s</span></div></li>'
                   % (ICON['waiting'], jump(n['mod'], NEED_SEC.get(n['kind'], ''), e('%s - %s' % (n['mod'], n['kind']))), e(M(n['text'])), e(n['wait']), doc_link(n['where'], outdir)) for n in d['needs_user'])
    al = ''.join('<li><i class="ic s-%s">%s</i><div><b>%s</b><p>%s</p></div></li>'
                 % (a['level'], ICON[a['level']], jump(a['mod'], a.get('sec', ''), e('%s - %s' % (a['mod'], a['level'])), a.get('case', '')), e(M(a['text']))) for a in d['alerts'])
    none = '<p class="mute">%s</p>' % 'nothing'
    out.append('<div class="two">%s%s</div>' % (card('Waiting for your decision', '<ul class="msgs">%s</ul>' % need if need else none),
                                                card('Alerts', '<ul class="msgs">%s</ul>' % al if al else none)))
    rows = []
    for m in ms:
        a = m['agent']
        age = '' if a['age_min'] is None else '<span class="sub">%s</span>' % e('last write %s ago' % age_txt(a['age_min'] * 60))
        rows.append(['<a href="#%s" onclick="return show(\'%s\')"><b>%s</b></a><span class="sub">%s</span>' % (m['name'], m['name'], e(m['name']), e(m['level'])),
                     agent_chip(a) + '<span class="sub act">%s</span>%s' % (e(M(a['activity'])), age + also_line(a)),
                     stepper(m['stages'], m['name']), featbar(m['features']), ratio(m['pass']['oeda']), ratio(m['pass']['vcs'])] + ([post_ratio(m)] if gp['total'] else []) + [
                     meter(m['coverage']['line'], 'no data'), '%d' % sum(1 for b in m['bugs'] if b['state'] == 'open'), '%d' % len(m['gaps'])])
    legend = '<div class="legend">%s ' % 'Stages:' + ''.join('<span>%d %s</span>' % (i + 1, l) for i, (_, l) in enumerate(STAGES)) + \
        ' &nbsp;|&nbsp; ' + ''.join('<span><i class="st s-%s">%s</i>%s</span>' % (s, ICON[s], s) for s in ('done', 'active', 'blocked', 'pending', 'na')) + '</div>'
    body = table(['Module', 'Agent / current activity', 'Stages 1-8', 'Feature points', 'oEDA pass', 'VCS pass'] + (['Post-sim pass'] if gp['total'] else []) + ['DUT line cov', 'Open bugs', 'Open gaps'], rows, 'mods')
    out.append(card('Modules', (body + legend) if rows else '<p class="mute">%s</p>' % 'no modules in the config yet', 'click a module for details', 'c-modules'))
    fails = failures(ms)
    out.append(card('Failing cases', table(['First error (without time and component)', 'Results', 'Cases', 'Source'], [
        ['<code>%s</code>%s' % (e(g['text']), command_row('Rerun all %d' % len(g['cases']) if len(g['cases']) > 1 else 'Rerun', rerun_all(g['infos']), True)), '%d' % len(g['cases']),
         ''.join('<span class="sim">%s <span class="sub inl">%s</span></span>' % (jump(m, 'tests', e(c), c + '/' + fl), e(fl)) for m, c, fl in g['cases'][:8]) +
         ('<span class="sub">+ %d more</span>' % (len(g['cases']) - 8) if len(g['cases']) > 8 else ''),
         file_link('%s#L%d' % tuple(g['at']), '%s:%d' % (os.path.basename(g['at'][0])[:-5], g['at'][1]), outdir) if g['at'] else '<span class="mute">-</span>'] for g in fails]),
        'latest result of each case and flow; errors that differ only in numbers are one line', 'c-fails'))
    out.append(card('Regression comparison', table(CMP_HEAD, compared_rows(d, '', outdir)), 'the last finished regression of each module or group against the one before', 'c-cmp'))
    out.append(differ_card(ms, outdir))
    out.append(agents_card(d, outdir))
    out.append(card('Running now', '<div data-n="%d">' % len(live) + (''.join(live_block(r, outdir) for r in live) or '<p class="mute">nothing is running</p>') + idle_block(ms, live) + '</div>',
                    'state of every selected case; the remaining time comes from earlier passed runs of the same case', 'c-running'))
    t = d['trend']
    covs = ''.join('<div><h4>%s</h4>%s</div>' % (e(m['name']), linechart(m['coverage']['trend_t'], 'line cov', m['coverage']['trend'], m['name']))
                   for m in ms if len(m['coverage']['trend']) > 1)
    out.append('<div class="two">%s%s%s</div>' % (
        card('Feature points verified over time', linechart(t.get('ft', []), 'verified', t.get('feat', []), 'feature points verified'),
             'share of all feature points with status done; one point per change'),
        card('oEDA pass rate over time', linechart(t['t'], 'oEDA pass', t['oeda'], 'oEDA pass rate'), 'share of all RTL cases that exist today, latest result of each'),
        card('DUT line coverage per module', covs or '<p class="mute">%s</p>' % 'needs at least two finished runs', 'one chart per module, oEDA -covrpt runs')))
    return ''.join(out)


PART = (('gone', 'Gone or changed since the baseline'), ('unplanned', 'Added without a plan'), ('missing', 'Planned, not in the code yet'),
        ('manual', 'To confirm by reading the code'), ('done', 'Added as planned or accepted'))


def seg(viewer, group, opts):
    """A row of buttons that picks one part of the picture shown by a viewer."""
    return '<div class="seg" role="group">%s</div>' % ''.join(
        '<button data-w="%s" data-g="%s" data-x="%s" onclick="pick(this)">%s</button>' % (viewer, group, x, e(l)) for x, l in opts)


def viewer(vid, groups, first):
    """Picture viewer; the picture key is <version>/<level><view> (JS: draw())."""
    return ('<div class="viewer" id="w-%s" data-first="%s"><div class="bar">%s<button class="zoom" onclick="zoom(this)">Full size</button></div>'
            '<div class="canvas"><img alt=""><p class="mute">no picture for this choice</p></div></div>'
            % (vid, e(json.dumps(first)), ''.join(seg(vid, g, o) for g, o in groups if len(o) > 1)))


def counts(c):
    return ''.join('<span class="cnt%s"><b>%d</b>%s</span>' % (' z' if not c[k] else '', len(c[k]), e(l)) for k, l in
                   (('gone', 'gone'), ('unplanned', 'unplanned'), ('missing', 'planned, missing'), ('manual', 'to confirm'), ('done', 'as planned')))


def short_fact(x):
    return e(re.sub(r'\b\w+_env_h\.(?:\w+_agent_h\.)?', '', re.sub(r'^(?:uvc \w+|\w+): ', '', x)))


def fact_line(x, text, src, outdir):
    """One structure entry, linked to its source line when that was found"""
    at = (src or {}).get(x)
    code = '<code title="%s">%s</code>' % (e(x), text)
    return '<li>%s</li>' % ('<a href="%s" target="_blank" rel="noopener">%s</a>' % (e(href('%s#L%d' % tuple(at), outdir)), code) if at else code)


def diff_lists(c, src, outdir):
    return ''.join('<details%s><summary>%s <span class="mute">%d</span></summary><ul class="plain facts">%s</ul></details>'
                   % (' open' if k in ('gone', 'unplanned') else '', e(l), len(c[k]), ''.join(fact_line(x, short_fact(x), src, outdir) for x in c[k]))
                   for k, l in PART if c[k]) or '<p class="mute">no difference and no open item</p>'


def structure_view(d, pics, outdir):
    st = d['structure']
    if not any(k.startswith('cur/') for k in pics):
        why = st['error'] or ('no picture: Graphviz dot is not installed (PATH or ENVDIAG_DOT)' if st['read'] != '-' else 'no environment generated yet')
        return card('Structure', '<p class="mute">%s</p>' % e(why))
    word = {'critical': 'drift', 'warning': 'open items', 'done': 'as planned', 'na': 'not checked' if st['baseline'] else 'no baseline'}[st['state']]
    head = '<div class="mhead"><h2>Structure</h2>%s<p class="sub">code read %s%s</p></div>' % (
        chip(st['state'], word), e(st['read']), e(' - baseline frozen %s' % st['frozen']) if st['baseline'] else ' - no baseline: differences are not marked')
    if st['notes']:
        head += '<ul class="plain sub">%s</ul>' % ''.join('<li>%s</li>' % e(x) for x in st['notes'])
    if st['error']:
        head += '<p class="demo">%s</p>' % e('the last structure check failed, the content below is older: ' + st['error'])
    keys = sorted({k.split('/', 1)[1] for k in pics if not k.split('/', 1)[1].startswith(('uvc_', 'regpath_', 'dut_', 'levels'))} - {''})
    lv = [k for k in keys if not k.endswith('_ctrl')]
    lv.sort(key=lambda k: (k != 'system', not k.startswith('subsys_'), k))
    label = lambda k: 'Partition' if k == 'levels' else 'System' if k == 'system' else 'Subsystem ' + k[7:] if k.startswith('subsys_') else 'Block ' + k[4:]
    if 'cur/levels' in pics:
        lv.insert(0, 'levels')
    ver = [('cur', 'Now'), ('base', 'Baseline')] if st['baseline'] else [('cur', 'Now')]
    tot = {k: [x for c in st['by'].values() for x in c[k]] for k, _ in PART}
    out = [head.replace('</div>', '<div class="srow">%s</div></div>' % counts(tot), 1) if st['state'] != 'na' else head]
    rows = [['<b>%s</b>' % e(n), chip(*sstate(c))] + ['<span class="%s">%d</span>' % ('' if c[k] else 'mute', len(c[k])) for k in ('gone', 'unplanned', 'missing', 'manual', 'done')]
            for n, c in sorted(st['by'].items(), key=lambda x: (x[0] not in [m['name'] for m in d['modules']], x[0]))]
    out.append(card('UVM environment by level', viewer('s', [('l', [(k, label(k)) for k in lv]), ('p', [('', 'Components and data'), ('_ctrl', 'Stimulus, config, registers')]), ('v', ver)],
                                                       {'l': 'system' if 'system' in lv else lv[0], 'p': '', 'v': 'cur'}), 'extracted from the code by envdiag.py; green + as planned, red ! unplanned'))
    if st['state'] != 'na':
        allc = {k: [(n, x) for n, c in sorted(st['by'].items()) for x in c[k]] for k, _ in PART}
        lists = ''.join('<details%s><summary>%s <span class="mute">%d</span></summary><ul class="plain facts">%s</ul></details>'
                        % (' open' if k in ('gone', 'unplanned') else '', e(l), len(allc[k]), ''.join(fact_line(x, e(('%s: ' % n if k in ('missing', 'manual') else '') + x), (st.get('src') or {}).get(n), outdir) for n, x in allc[k]))
                        for k, l in PART if allc[k])
        out.append('<div class="two">%s%s</div>' % (
            card('Against the baseline', table(['Module / level', 'State', 'Gone', 'Unplanned', 'Planned, missing', 'To confirm', 'As planned'], rows, 'nums')),
            card('What differs', lists or '<p class="mute">no difference and no open item</p>')))
    return ''.join(out)


def module_structure(m, d, pics, outdir):
    """The structure card of one module page."""
    st, n = d.get('structure') or {}, m['name']
    c = st.get('by', {}).get(n)
    if c is None or not any(k.startswith('cur/') for k in pics):
        return ''
    kinds = [(k, l) for k, l in (('blk_' + n, 'Block level'), ('uvc_' + n, 'UVC internals'), ('subsys_' + n, 'Components and data'),
                                ('subsys_' + n + '_ctrl', 'Stimulus, config, registers')) if 'cur/' + k in pics or 'base/' + k in pics]
    ver = [('cur', 'Now'), ('base', 'Baseline')] if st['baseline'] else [('cur', 'Now')]
    body = '<div class="srow">%s%s</div>' % (chip(*sstate(c)), counts(c)) if st['state'] != 'na' else ''
    body += viewer('m-' + n, [('l', kinds), ('v', ver)], {'l': kinds[0][0] if kinds else '', 'p': '', 'v': 'cur'})
    return card('Structure', body + (diff_lists(c, (st.get('src') or {}).get(n), outdir) if st['state'] != 'na' else ''), 'extracted from the code - read %s; an entry opens its source line' % st['read'], 's-%s-struct' % n)


def href(path, outdir):
    """Link from the page to a file of the repo"""
    try:
        return quote(os.path.relpath(os.path.join(REPO, path), outdir).replace('\\', '/'), safe='/#')
    except ValueError:                           # another drive (Windows)
        return 'file:///' + quote(os.path.join(REPO, path).replace('\\', '/'), safe='/:#')


def file_link(path, text, outdir):
    return '<a href="%s" target="_blank" rel="noopener">%s</a>' % (e(href(path, outdir)), e(text))


def doc_link(where, outdir):
    """'<path>' or '<path>, section 3' as a link when the file is there"""
    path, sep, more = where.partition(', ')
    path = path if path.startswith(('verify/', 'deliver_bridge/')) else 'verify/' + path
    return file_link(path, path, outdir) + e(sep + more) if os.path.isfile(os.path.join(REPO, path)) else e(where)


def case_tags(x):
    """What the filter of the case table can ask for"""
    return ' '.join([t for t, yes in (('fail', any(x[k] not in ('-', 'pass') for k in RESULTS)), ('nooeda', x['pre'] and x['oeda'] == '-'), ('novcs', x['pre'] and x['vcs'] == '-'),
                                      ('postsim', x['gls']), ('nopost', x['gls'] and '-' in (x['gate'], x['post'])),
                                      ('nostim', x['body'] in ('stub', 'empty', 'none')), ('old', any(i.get('stale') for i in x['info'].values())), ('differs', x.get('differs')), ('unstable', x.get('unstable'))) if yes])


def case_filter(mod, tags):
    opts = [('', 'All'), ('fail', 'Failed'), ('nooeda', 'Not run on oEDA'), ('novcs', 'Not run on VCS'), ('nostim', 'No stimulus'), ('old', 'Older than the code'), ('differs', 'Flows differ'), ('unstable', 'Unstable')]
    if any('postsim' in t.split() for t in tags):
        opts[4:4] = [('postsim', 'Post-sim cases'), ('nopost', 'Gate or post not run')]
    return '<div class="bar filter" data-m="%s"><div class="seg">%s</div><input type="search" placeholder="Case name" aria-label="Case name"><span class="sub inl"></span></div>' % (
        e(mod), ''.join('<button data-x="%s">%s %d</button>' % (k, l, sum(1 for t in tags if not k or k in t.split())) for k, l in opts))


def strip(x, outdir):
    """The last results of a case as squares per flow, newest on the right; each opens the result list of its regression"""
    out = []
    for flow, rows in sorted((x.get('hist') or {}).items(), key=lambda k: flow_order(k[0])):
        out.append('<span class="hist"><i>%s</i>%s</span>' % (e(flow[4:] if ' ' in flow else flow), ''.join('<a class="%s%s" href="%s" target="_blank" rel="noopener" title="%s">%s</a>' % (
            case_history.kind(h['state']), ' old' if h['old'] else '', e(href(h['dir'] + '/result.txt', outdir)),
            e('%s %s: %s, %d of %d passed%s%s' % (h['t'], h['target'], h['state'], h['ok'], h['n'], ', failing seed ' + ', '.join(h['seeds']) if h['seeds'] else '', ' - older than the code' if h['old'] else '')),
            {'pass': '\u2713', 'env': '?'}.get(case_history.kind(h['state']), '\u2715')) for h in reversed(rows))))
    return ''.join(out) + ''.join('<span class="sub warn" title="%s">unstable on %s</span>' % (e(t), e(f)) for f, t in sorted((x.get('unstable') or {}).items())) or '<span class="mute">-</span>'


def hist_block(mod, x, outdir):
    rows = [(f, h) for f, v in sorted((x.get('hist') or {}).items(), key=lambda k: flow_order(k[0])) for h in v]
    if len(rows) < 2:
        return ''
    return '<details class="hist" data-k="hist/%s/%s"><summary><b>History</b> <span class="mute">%s</span></summary>%s</details>' % (e(mod), e(x['name']), e('last %d results' % len(rows)) + ''.join(
        e('; %s: %s' % k) for k in sorted((x.get('unstable') or {}).items())), table(['When', 'Flow', 'Regression', 'Result', 'Passed', 'Failing seeds'], [
            ['<span class="nw">%s</span>' % e(h['t']), e(f), file_link(h['dir'], h['target'], outdir), chip(h['state'] if h['state'] in ICON else 'fail', h['state']) + ('<span class="sub">older than the code</span>' if h['old'] else ''),
             '%d / %d' % (h['ok'], h['n']), e(', '.join(h['seeds'])) or '-'] for f, h in rows], 'mini'))


def point_cases(f, rows, mod):
    """Cases column of a feature point: the text as written, the cases it stands for with their latest results"""
    if not f.get('known') and not f.get('unknown'):
        return e(f.get('cases', '-'))
    mark = lambda s: '<i class="hm %s">%s</i>' % (('none', '\u2013') if s == '-' else {'pass': ('pass', '\u2713'), 'env': ('env', '?')}.get(case_history.kind(s), ('fail', '\u2715')))
    keys = lambda x: ((('oEDA', 'oeda'), ('VCS', 'vcs')) if x['pre'] else ()) + ((('gate', 'gate'), ('post', 'post')) if x['gls'] else ())
    out = ['<span class="sim">%s <span class="sub inl nw">%s</span></span>' % (jump(rows[c][0], 'tests', e(c), c), ' '.join('%s %s' % (t, mark(rows[c][1][k])) for t, k in keys(rows[c][1]))) for c in f['known'][:8]]
    out += ['<span class="sub">+ %d more</span>' % (len(f['known']) - 8)] if len(f['known']) > 8 else []
    return ''.join(out + ['<span class="sim">%s <b class="sub inl warn">no such case</b></span>' % e(n) for n in f['unknown']])


def compared_rows(d, mod, outdir):
    """Table rows: the last regression of each target against the one before; mod: only the cases of one module"""
    owner = {x['name']: m['name'] for m in d['modules'] for x in m['cases']}
    rows = []
    for x in d.get('compared') or []:
        def names(key):
            cs = [c for c in x[key] if not mod or owner.get(c) == mod]
            return ''.join('<span class="sim">%s%s</span>' % (jump(owner[c], 'tests', e(c), c + '/' + x['flow']) if c in owner else e(c),
                                                              ' <span class="sub inl">passed since</span>' if key == 'broke' and c not in x['open'] else '') for c in cs[:6]) + (
                '<span class="sub">+ %d more</span>' % (len(cs) - 6) if len(cs) > 6 else '') or '<span class="mute">-</span>'
        if mod and x['target'] != mod and not any(owner.get(c) == mod for k in ('broke', 'fixed', 'still') for c in x[k]):
            continue
        rest = [('%d %s' % (len([c for c in x[k] if not mod or owner.get(c) == mod]), t)) for k, t in (('added', 'only in the newer'), ('gone', 'only in the older'), ('env', 'without a test result'))
                if any(not mod or owner.get(c) == mod for c in x[k])]
        side = lambda i: '<span class="sim nw">%s <span class="sub inl">%d / %d pass</span></span>' % (file_link(x['dirs'][i], x['t'][i], outdir), x['pass'][i][0], x['pass'][i][1])
        rows.append(['<b>%s</b> <span class="sub inl">%s</span>' % (e(x['target']), e(x['flow'])), side(1) + side(0), names('broke'), names('fixed'), names('still') + ''.join('<span class="sub">%s</span>' % e(t) for t in rest)])
    return rows


CMP_HEAD = ['Regression', 'Newer / older', 'New failures', 'Fixed', 'Still failing']


def differ_card(ms, outdir):
    rows = []
    for m in ms:
        for x in m['cases']:
            if not x.get('differs'):
                continue
            bad = next(i for i in (x['info']['oEDA'], x['info']['VCS']) if i['result'] != 'pass')
            old = [f for f in ('oEDA', 'VCS') if x['info'][f].get('stale')]
            rows.append([jump(m['name'], 'tests', '<code>%s</code>' % e(x['name']), x['name']), result_cell(x['oeda'], x['info']['oEDA'], outdir), result_cell(x['vcs'], x['info']['VCS'], outdir),
                         ('<b class="warn">%s</b> ' % e('rerun first: %s is older than the code.' % ' and '.join(old)) if old else '') +
                         ('<code>%s</code>' % e(bad['err']['sig']) if bad['err'] else '<span class="mute">no error line in the log</span>') +
                         command_row('Rerun %s' % bad['flow'], bad['rerun'], True)])
    return card('oEDA and VCS disagree', table(['Case', 'oEDA', 'VCS', 'First error of the failing side'], rows), 'latest result of each flow; the same seed gives another stimulus on the other simulator', 'c-differ')


def result_cell(state, info, outdir):
    if state == '-':
        return '<span class="mute">not run</span>'
    if not info or not info['log']:
        return chip(state)
    old = '<span class="sub" title="%s changed (or was checked out) after this run">older than the code</span>' % e(info['stale']) if info.get('stale') else ''
    return '<a class="lg" href="%s" target="_blank" rel="noopener" title="open %s">%s</a>%s' % (e(href(info['log'], outdir)), e(info['log']), chip(state), old)


def post_cell(x, outdir):
    """Post-sim results of a case: one line per level and corner"""
    flows = sorted(f for f in x['info'] if ' ' in f)
    out = ''.join('<span class="sim nw"><span class="sub inl">%s</span> %s</span>' % (e(f[4:]), result_cell(x['info'][f]['result'], x['info'][f], outdir)) for f in flows)
    rest = [k for k in ('gate', 'post') if x['gls'] and x[k] == '-']
    return out + ('<span class="mute">%s</span>' % e('not run' if len(rest) == 2 else rest[0] + ' not run') if rest else '' if out else '<span class="mute">-</span>')


def command_row(label, cmd, short=False):
    return '<div class="cmd%s"><span>%s</span><code>%s</code><button onclick="copy(this)">Copy</button></div>' % (
        ' short' if short else '', e(label), e('cd %s && %s' % (shlex.quote(SIM.replace('\\', '/')), cmd)))


def seq_cell(x, outdir):
    body = chip('done', 'filled') if x['body'] == 'filled' else chip('pending', {'stub': 'TODO stub', 'empty': 'empty', 'none': 'no test class'}[x['body']]) if x['body'] != '-' else ''
    links = [('sequence' if len(x.get('seqs') or []) == 1 else c, p, c) for p, c in x.get('seqs') or []] + ([('test',) + tuple(x['test'])] if x.get('test') else [])
    return (body or ('' if links else '<span class="mute">-</span>')) + ''.join('<span class="sub nw" title="%s">%s</span>' % (e(c), file_link(p, t, outdir)) for t, p, c in links)


def run_block(mod, case, info, outdir):
    """Expandable line of one case and flow: first error in its log context, waveform and rerun commands"""
    err, bad = info['err'], info['result'] != 'pass'
    head = e(err['sig']) if err else (e('%s - no error line in the log' % info['result'] if info['log'] else '%s - no log found' % info['result']) if bad
                                      else 'log, waveform, rerun')
    facts = [x for x in (('seed ' + info['seed']) if info['seed'] else '', 'first failed of %d iterations' % info['iters'] if bad and info['iters'] > 1 else '',
                         ('time ' + err['time']) if err and err['time'] else '', err['comp'] if err else '', err['src'] if err else '',
                         ('log line %d' % err['line']) if err else '') if x]
    at = info.get('at')
    links = ''.join('<a href="%s" target="_blank" rel="noopener">%s</a>' % (e(href(p, outdir)), e(t)) for p, t in
                    (('%s#L%d' % tuple(at) if at else '', 'source line' + (' (file changed after the run)' if info.get('stale') else '')), (info['log'], os.path.basename(info['log'])), (info['dir'], 'run directory')) if p)
    lines = err['text'] if err else info['tail']
    pre = '<pre>%s</pre>' % ''.join('<span%s><i>%s</i>%s</span>' % (' class="hit-line"' if err and n == err['line'] else '', n, e(t)) for n, t in lines) if lines else ''
    if info.get('open'):
        cmds = (command_row('Open at the error' if err and err['time'] else 'Open with the interface signals', info['view']) if info.get('view') else '') + \
            command_row('Open the waveform', info['open']) + (command_row('Rerun', info['rerun']) if bad else '')
    else:
        cmds = command_row('Rerun with waveform' if info['result'] not in ENV_STATUS else 'Rerun', info['rerun'])
    return '<details class="run" data-k="%s"><summary><b>%s</b> %s</summary><p class="sub">%s %s</p>%s%s</details>' % (
        e('/'.join(('run', mod, case, info['flow']))), e(info['flow']), '<code>%s</code>' % head if err else '<span class="mute">%s</span>' % head,
        e(' - '.join(facts)), links, pre, cmds)


def groups_block(c, outdir):
    """Covergroups below their goal in the newest VCS report, with their uncovered bins"""
    if not c.get('groups') and not c.get('groups_full'):
        return ''
    def points(g):
        low = sorted((p for p in g['points'] if p['missing']), key=lambda p: p['pct'])
        return ''.join('<span class="sim"><code>%s</code> <span class="sub inl">%s</span>%s</span>' % (
            e(p['name']), e('%s, %d of %d bins missing' % ('cross' if p['cross'] else 'coverpoint', p['missing'], p['bins'])),
            '<span class="sub"><code>%s</code>%s</span>' % (e(', '.join(p['holes'])), ' ...' if p['missing'] > p['named'] else '') if p['holes'] else '') for p in low[:6]) + (
                '<span class="sub">+ %d more</span>' % (len(low) - 6) if len(low) > 6 else '') or '<span class="mute">see the report</span>'
    rows = [[file_link('%s#L%d' % tuple(g['at']), g['name'].split('::', 1)[-1], outdir) if g.get('at') else '<code>%s</code>' % e(g['name']),
             '%s<span class="sub">goal %g%%</span>' % (meter(int(g['score'])), g['goal']), points(g)] for g in c.get('groups') or []]
    return '<h4>Covergroups below their goal (VCS)</h4>' + (table(['Covergroup', 'Score', 'Not covered'], rows) if rows else '<p class="mute">none</p>') + (
        '<p class="sub">%d covergroup(s) reach the goal</p>' % c['groups_full'] if c.get('groups_full') else '')


def detail(m, d, pics, outdir):
    a, c = m['agent'], m['coverage']

    def sec(k):
        return 's-%s-%s' % (m['name'], k)
    tags = [case_tags(x) for x in m['cases']]
    cmp_rows = compared_rows(d, m['name'], outdir)
    post = any(x['gls'] or any(' ' in f for f in x['info']) for x in m['cases'])
    flows = sorted(set(f for x in m['cases'] for f in x['info']), key=flow_order)
    rtl = lambda x, k, fl: result_cell(x[k], x['info'].get(fl), outdir) if x['pre'] or x[k] != '-' else '<span class="mute">post-sim only</span>'
    all_rows = {x['name']: (y['name'], x) for y in d['modules'] for x in y['cases']}
    out = ['<div class="mhead"><h2>%s <span>%s</span></h2>%s%s<p>%s <span class="sub inl">%s</span></p>%s</div>'
           % (e(m['name']), e(m['level']), agent_chip(a), '<p>task: %s</p>' % e(a['task']) if a.get('task') else '', e(M(a['activity'])), e(('agent since %s - source: %s' % (a['since'], M(a['source']))) if a['since'] != '-' else 'source: %s' % M(a['source'])), also_line(a))]
    out.append(card('Stage pipeline', stepper(m['stages'], m['name'], big=True)))
    out.append(module_structure(m, d, pics, outdir))
    fmap = {'done': 'done', 'partial': 'warning', 'in-dev': 'active'}
    out.append(card('Feature points', featbar(m['features'], legend=True) + table(
        ['ID', 'Feature point', 'Method', 'Status', 'Cases', 'Evidence / what is missing'],
        [[e(f['id']), e(f['desc']), e(f['method']), chip(fmap.get(f['status'], 'pending'), f['status']) + ''.join('<span class="sub%s">%s</span>' % ('' if lv == 'note' else ' warn', e(t)) for lv, t in f.get('against') or []),
          point_cases(f, all_rows if f.get('known') else {}, m['name']), e(f['evidence'])]
         for f in m['feature_list']]), 'status and evidence are self-reported, case results measured; partial is never counted as verified', sec('feat')))
    rm = m['ref_model']
    cstate = {'pending': 'untouched', 'active': 'being edited', 'done': 'changed', 'na': 'unknown'}
    out.append('<div class="two">%s%s</div>' % (
        card('UVC components', table(['File (opens source)', 'State', 'Lines vs generated', 'Last edit', 'Found in the file'],
                                     [['<code>%s</code>' % (file_link(x['page'], x['name'], outdir) if x.get('page') else e(x['name'])), chip(x['state'], cstate[x['state']]),
                                       e(x['changed']) + ('<span class="sub nw">%s</span>' % e('uncommitted +%d / -%d' % tuple(x['git'])) if isinstance(x.get('git'), list) and any(x['git']) else ''),
                                       '<span class="nw">%s</span>' % e(x['last']), e(', '.join(y for y in (x['note'], x['facts']) if y))]
                                      for x in m['components']]), 'measured from the files', sec('uvc')),
        card('Reference model', '<dl class="kv">%s</dl>' % ''.join('<dt>%s</dt><dd>%s</dd>' % kv for kv in (
            ('State', chip(rm['state'], {'na': 'no file', 'active': 'file exists, not used', 'done': 'in use', 'blocked': 'plan waits for approval',
                                         'pending': 'needed, not written'}.get(rm['state'], rm['state']))),
            ('File', '<code>%s</code>' % e(rm['file'])), ('Integration', e(M(rm['integrated']))), ('Last edit', e(rm['last'])),
            ('Assessment', e(rm.get('assessment', '-'))), ('Plan', e(rm.get('plan', '-'))), ('Status', e(rm.get('rstatus', '-'))),
            ('Last mention in the logs', e(rm['said'])))), 'file facts measured; assessment, plan and status are self-reported', sec('ref'))))
    out.append(card('Test cases / sequences', (case_filter(m['name'], tags) if tags else '') + ''.join(
        command_row('Rerun failed, %s (%d)' % (fl, len(bad)), rerun_all(bad), True) for fl, bad in ((fl, [x['info'][fl] for x in m['cases'] if x['info'].get(fl, {}).get('result', 'pass') != 'pass'])
                                                                                                 for fl in flows) if bad) + table(
        ['Case', 'Sequence body', 'oEDA', 'VCS'] + (['Post-sim'] if post else []) + ['Last results', 'First error, log and waveform of the last run'],
        [['<code>%s</code>%s' % (e(x['name']), '<span class="sub">%s</span>' % e(', '.join(x['points'][:8])) if x.get('points') else '') + ('<span class="sub">open bug %s</span>' % e(', '.join(x['bugs'])) if x.get('bugs') else ''),
          seq_cell(x, outdir),
          rtl(x, 'oeda', 'oEDA'), rtl(x, 'vcs', 'VCS')] + ([post_cell(x, outdir)] if post else []) + [
          strip(x, outdir), ''.join(run_block(m['name'], x['name'], x['info'][k], outdir) for k in flows if k in x['info']) + hist_block(m['name'], x, outdir)]
         for x in m['cases']], 'cases', tags), 'last results: newest on the right; click a result to open its log' + ('; %d disabled case(s) (# in the name) not listed' % m['disabled'] if m.get('disabled') else ''), sec('tests')))
    out.append('<div class="two">%s%s</div>' % (
        card('Simulation runs (newest first)', table(
            ['Started', 'Flow', 'Target', 'State', 'Result', 'Minutes'],
            [['<span class="nw">%s</span>' % e(r['when']), e(r['flow']), '<a href="%s" target="_blank" rel="noopener" title="open the result list of %s"><code>%s</code></a><span class="sub nw">%s</span>'
              % (e(href(r['dir'] + '/result.txt', outdir)), e(r['dir']), e(r['target']), file_link(r['dir'], 'directory', outdir)), chip(r['state']),
              '<span class="pf" title="%s">%s</span><span class="sub">%s</span>'
              % (e(r['dir']), ''.join('<span class="%s" style="flex:%d"></span>' % (k, n) for k, n in
                                      (('p', r['pass']), ('x', r['fail']), ('r', r['total'] - r['pass'] - r['fail'])) if n > 0),
                 e('%d pass / %d fail / %d' % (r['pass'], r['fail'], r['total']))), '%d' % r['min']] for r in m['runs']]), 'click a target to open its result list', sec('runs')),
        card('Bugs (debug log)', table(['ID', 'Date', 'State', 'Symptom', 'Cases'],
                                       [[e(b['id']), '<span class="nw">%s</span>' % e(b['date']),
                                         chip(b['state']) + ('<span class="sub nw">for %s</span>' % e('%d day%s' % (b['days'], '' if b['days'] == 1 else 's') if b['days'] else 'less than a day') if b.get('days') is not None else '') +
                                         ('<span class="sub warn">%s</span>' % e(b['note']) if b.get('note') else ''),
                                         e(b['title']) + ('<span class="sub">cause: %s</span>' % e(b['cause']) if b['cause'] != '-' else '') + ('<span class="sub warn">check changed: %s</span>' % e(b['check']) if b.get('check') else ''), point_cases(b, all_rows if b.get('known') else {}, m['name'])] for b in m['bugs']]),
             'self-reported, case results measured', sec('bugs'))))
    if cmp_rows:
        out.append(card('Regression comparison', table(CMP_HEAD, cmp_rows), 'the last finished regression against the one before; only the cases of this module are named', sec('cmp')))
    cov = '<dl class="kv"><dt>%s</dt><dd>%s</dd><dt>%s</dt><dd>%s</dd><dt>%s</dt><dd>%s</dd><dt>%s</dt><dd>%s</dd><dt>%s</dt><dd>%s</dd></dl>' % (
        'DUT line', meter(c['line'], 'no data'), 'DUT toggle', meter(c['toggle'], 'no data'), 'DUT branch', meter(c.get('branch'), 'no data'),
        'Functional', meter(c['func'], 'not collected on oEDA - see the VCS group coverage'), 'Run', '-' if c['src'] == '-' else file_link(c['src'], c['src'], outdir))
    if c.get('vcs'):
        v = c['vcs']
        cov += '<h4>VCS (urg report)</h4>%s<dl class="kv">%s<dt>Report pages</dt><dd class="links">%s</dd><dt>Run</dt><dd>%s</dd></dl>' % (
            '<p class="sub">%s</p>' % e(c['vcs_note']) if c.get('vcs_note') else '',
            ''.join('<dt>%s</dt><dd>%s</dd>' % (e(k), meter(v[k])) for k in ('score', 'line', 'cond', 'toggle', 'fsm', 'branch', 'group', 'assert') if k in v),
            ''.join(file_link(p, t, outdir) for t, p in c.get('vcs_html') or []) or '<span class="mute">text report only</span>', file_link(c['vcs_src'], c['vcs_src'], outdir))
    if len(c['trend']) > 1:
        cov += linechart(c['trend_t'], 'line cov', c['trend'], 'line coverage per run')
    for k, t in (('line', 'VCS line'), ('group', 'VCS functional')):
        v = (c.get('vcs_trend') or {}).get(k) or []
        if len(v) > 1:
            cov += '<h4>%s coverage per -cm regression</h4>' % t + linechart([x[0] for x in v], t, [x[1] for x in v], t + ' coverage per -cm regression')
    out.append('<div class="two">%s%s</div>' % (
        card('Coverage', cov, 'newest oEDA -covrpt run, DUT sources only', sec('cov')),
        card('Coverage holes', table(['Where', 'Kind', 'Not hit'], [['<code>%s</code>' % e(h[0]), e(M(h[1])), e(M(h[2]))] for h in c['holes']]) * bool(c['holes'] or not c.get('groups')) +
             ('<p class="sub">%s</p>' % e('%d holes in total - full list: cov_gaps.py -t %s' % (c['nholes'], m['name'])) if c['nholes'] else '') + groups_block(c, outdir), 'first entries', sec('holes'))))
    out.append('<div class="two">%s%s</div>' % (
        card('Open gaps', ('<ul class="plain">%s</ul>' % ''.join('<li>%s</li>' % e(g) for g in m['gaps'])) if m['gaps'] else '<p class="mute">%s</p>' % 'none recorded',
             'self-reported, from PROGRESS.md', sec('gaps')),
        card('Activity log', table(['Time', 'Who', 'Event'], [['<span class="nw">%s</span>' % e(x[0]), e(x[1]), e(x[2])] for x in m['events']]), 'checkpoints, log entries, runs')))
    out.append(card('Review / deliver', table(['Kind', 'File', 'Written'], [[e(x['kind']), file_link(x['file'], x['file'], outdir), '<span class="nw">%s</span>' % e(x['date'])]
                                                                          for x in m.get('papers') or []]), 'review reports and design-interface files that name the module', sec('review')))
    return ''.join(out)


CSS = """
:root{color-scheme:light;--page:#f9f9f9;--surface:#fff;--ink:#191919;--ink2:#666;--grid:#e7e7e7;--axis:#c2c2c2;--ring:rgba(11,11,11,.10);
--series-1:#257de0;--track:#cce3fd;--good:#0aac23;--warning:#fbb315;--serious:#f18a59;--critical:#dc3c3d;--neutral:#c2c2c2;--wash:#f1f1f1}
@media (prefers-color-scheme:dark){:root{color-scheme:dark;--page:#0b0b0b;--surface:#191919;--ink:#efefef;--ink2:#9c9c9c;--grid:#303030;--axis:#474747;
--ring:rgba(255,255,255,.10);--series-1:#338ced;--track:#0e3d7e;--neutral:#474747;--wash:#242424}}
*{box-sizing:border-box}body{margin:0;background:var(--page);color:var(--ink);font:14px/1.45 system-ui,-apple-system,"Segoe UI",sans-serif}
header{display:flex;flex-wrap:wrap;gap:8px 20px;align-items:baseline;padding:16px 20px 8px}
header h1{font-size:20px;margin:0}header span{color:var(--ink2)}
.demo{margin:0 20px 8px;padding:8px 12px;border:1px dashed var(--axis);border-radius:8px;color:var(--ink2)}
nav{position:sticky;top:0;z-index:3;display:flex;gap:10px;align-items:flex-start;padding:8px 20px;background:var(--page);border-bottom:1px solid var(--ring)}
nav button{font:inherit;color:var(--ink);background:var(--surface);border:1px solid var(--ring);border-radius:8px;padding:6px 12px;cursor:pointer}
nav button.on{border-color:var(--series-1);box-shadow:inset 0 -2px 0 var(--series-1);font-weight:600}
main{padding:14px 20px 40px;max-width:1500px;margin:0 auto}.view{display:none}.view.on{display:block}
.card{background:var(--surface);border:1px solid var(--ring);border-radius:10px;padding:14px 16px;margin:0 0 14px;min-width:0}
.card h3{margin:0 0 10px;font-size:14px;display:flex;gap:10px;align-items:baseline;flex-wrap:wrap}.card h3 span{font-weight:400;color:var(--ink2);font-size:12px}
.card h4{margin:6px 0 2px;font-size:12px;color:var(--ink2);font-weight:500}
.two{display:grid;grid-template-columns:repeat(auto-fit,minmax(380px,1fr));gap:14px}.two>.card,.two>div{margin-bottom:14px}.two>div>.card:last-child{margin-bottom:0}
.tiles{display:grid;grid-template-columns:repeat(auto-fit,minmax(170px,1fr));gap:14px;margin-bottom:14px}
.tile{background:var(--surface);border:1px solid var(--ring);border-radius:10px;padding:12px 16px}
a.jp{text-decoration:none}a.jp:hover{text-decoration:underline}.steps a{color:inherit;display:flex;align-items:center}.steps.big li:hover{border-color:var(--series-1)}.steps.big a{flex-direction:column;align-items:flex-start;gap:2px;width:100%;text-decoration:none}
.filter input{font:inherit;font-size:13px;color:var(--ink);background:var(--surface);border:1px solid var(--ring);border-radius:8px;padding:4px 10px;width:200px}.links a{margin-right:12px}tr[hidden]{display:none}
a.tile{text-decoration:none;display:block}a.tile:hover{border-color:var(--series-1)}.card{scroll-margin-top:var(--bars,64px)}#old{border-color:var(--warning);color:var(--ink)}#old[hidden]{display:none}.sim{display:block}.pf .s{background:var(--series-1)}.pf .b{background:var(--warning)}.pf .q{background:var(--axis)}.pf.wide{display:inline-flex;width:220px;vertical-align:middle;margin:0 8px}td .pf.wide{display:flex;margin:4px 0}
.inv{border-top:1px solid var(--grid);padding:10px 0 4px}.inv:first-of-type{border-top:0;padding-top:0}.inv>p{margin:0 0 4px}.warn{color:var(--ink);font-weight:600}table.live td:nth-child(4){min-width:300px}
.cmd.short code{white-space:nowrap;overflow:hidden;text-overflow:ellipsis;max-width:420px}
.tile span{color:var(--ink2);font-size:12px}.tile b{display:block;font-size:28px;line-height:1.2;margin:2px 0}.tile em{font-style:normal;color:var(--ink2);font-size:12px}
.scroll{overflow-x:auto}table{border-collapse:collapse;width:100%}th,td{text-align:left;padding:7px 10px;border-bottom:1px solid var(--grid);vertical-align:top}
th{color:var(--ink2);font-weight:500;font-size:12px;white-space:nowrap}tr:last-child td{border-bottom:0}.num{text-align:right;font-variant-numeric:tabular-nums}
table.mods td{min-width:92px}table.mods td:nth-child(2){min-width:230px}
.sub{display:block;color:var(--ink2);font-size:12px}.sub.inl{display:inline}.mute{color:var(--ink2)}.act{color:var(--ink)}
code{font:12px ui-monospace,Consolas,monospace}td:first-child,td:first-child code,.nw{white-space:nowrap}a{color:inherit}
.chip{display:inline-flex;align-items:center;gap:6px;border:1px solid var(--ring);border-radius:999px;padding:1px 9px 1px 3px;font-size:12px;white-space:nowrap;background:var(--surface)}
.chip i,.ic,.st,.steps li i{font-style:normal;display:inline-grid;place-items:center;width:18px;height:18px;border-radius:50%;font-size:10px;font-weight:700;color:#fff;background:var(--neutral);flex:none}
.s-done i,.s-pass i,.s-finished i,.s-fixed i,i.s-done{background:var(--good)}.s-active i,.s-running i,i.s-active{background:var(--series-1)}
.s-blocked i,.s-fail i,.s-critical i,.s-stalled i,.s-aborted i,.s-open i,i.s-blocked,i.s-critical{background:var(--critical)}
.s-warning i,.s-waiting i,i.s-warning,i.s-waiting{background:var(--warning);color:#0b0b0b}.s-serious i,i.s-serious{background:var(--serious)}
.s-pending i,.s-idle i,.s-na i,i.s-pending,i.s-na{background:var(--neutral);color:var(--ink)}
.steps{list-style:none;display:flex;gap:2px;margin:0;padding:0}.steps li{display:flex;align-items:center}
.steps li i{border-radius:4px;width:20px;height:20px}.steps li.s-done i{background:var(--good)}.steps li.s-active i{background:var(--series-1)}
.steps li.s-blocked i{background:var(--critical)}.steps li.s-pending i,.steps li.s-na i,.legend i.st.s-pending,.legend i.st.s-na{background:var(--wash);color:var(--ink2);box-shadow:inset 0 0 0 1px var(--axis)}
.steps.big{gap:8px;flex-wrap:wrap}.steps.big li{flex:1 1 130px;flex-direction:column;align-items:flex-start;gap:2px;border:1px solid var(--ring);border-radius:8px;padding:8px 10px}
.steps.big b{font-size:13px}.steps.big em{font-style:normal;font-size:12px;color:var(--ink2)}.steps.big li.s-active{border-color:var(--series-1)}.steps.big li.s-blocked{border-color:var(--critical)}
.meter{display:inline-flex;align-items:center;gap:8px;white-space:nowrap}.track{display:inline-block;width:78px;height:8px;border-radius:4px;background:var(--track);overflow:hidden}
.fill{display:block;height:100%;background:var(--series-1);border-radius:4px}.meter b{font-weight:600;font-variant-numeric:tabular-nums}
.fbar,.pf{display:flex;gap:2px;width:150px;height:10px}.fbar span,.pf span{border-radius:3px;min-width:3px}
.f-done{background:var(--good)}.f-partial{background:var(--warning)}.f-indev{background:var(--series-1)}.f-confirmed{background:var(--axis)}
.f-proposed{background:var(--surface);box-shadow:inset 0 0 0 1.5px var(--axis)}.pf .p{background:var(--good)}.pf .x{background:var(--critical)}.pf .r{background:var(--neutral)}
.legend{display:flex;flex-wrap:wrap;gap:4px 14px;color:var(--ink2);font-size:12px;margin:8px 0 2px;align-items:center}
.legend span{display:inline-flex;align-items:center;gap:5px}.legend i{width:10px;height:10px;border-radius:3px;display:inline-block}.legend i.st{width:18px;height:18px;border-radius:4px}
.msgs{list-style:none;margin:0;padding:0;display:grid;gap:10px}.msgs li{display:flex;gap:10px}.msgs p{margin:1px 0}.plain{margin:0;padding-left:18px}
.kv{display:grid;grid-template-columns:150px 1fr;gap:6px 12px;margin:0}.kv dt{color:var(--ink2)}.kv dd{margin:0;min-width:0;overflow-wrap:anywhere}
.mhead{margin:2px 0 12px}.mhead h2{margin:0 0 6px;font-size:20px}.mhead h2 span{font-weight:400;font-size:14px;color:var(--ink2)}.mhead p{margin:6px 0 0}
svg{width:100%;max-width:560px;height:auto;display:block}.grid{stroke:var(--grid);stroke-width:1}.tick{fill:var(--ink2);font-size:11px}
.ln{fill:none;stroke:var(--series-1);stroke-width:2;stroke-linejoin:round}.pt{fill:var(--series-1);stroke:var(--surface);stroke-width:2}.hit{fill:transparent}.endlab{fill:var(--ink);font-size:12px}
.tv{margin-top:6px;color:var(--ink2);font-size:12px}.tv table{width:auto}.tv td,.tv th{padding:3px 10px}

.seg{display:inline-flex;flex-wrap:wrap;gap:2px;background:var(--wash);border-radius:8px;padding:2px}.bar{display:flex;flex-wrap:wrap;gap:8px 14px;margin-bottom:10px;align-items:center}
.seg button,.zoom{font:inherit;font-size:13px;color:var(--ink2);background:none;border:0;border-radius:6px;padding:4px 10px;cursor:pointer}
.seg button.on{background:var(--surface);color:var(--ink);box-shadow:0 0 0 1px var(--ring);font-weight:600}.seg button:disabled{opacity:.4;cursor:default}
.zoom{margin-left:auto;box-shadow:0 0 0 1px var(--ring)}button:focus-visible{outline:2px solid var(--series-1);outline-offset:1px}
.canvas{background:#fff;border:1px solid var(--ring);border-radius:8px;overflow:auto;max-height:80vh;text-align:center}.canvas img{max-width:100%;height:auto;display:block;margin:0 auto}
.canvas.full img{max-width:none;margin:0}.canvas p{color:#666;padding:24px}
.srow{display:flex;flex-wrap:wrap;gap:6px 16px;align-items:center;margin-bottom:10px}.cnt{color:var(--ink2);font-size:12px}.cnt b{color:var(--ink);font-size:14px;margin-right:4px}.cnt.z b{color:var(--ink2);font-weight:400}
details{margin:8px 0 0}summary{cursor:pointer;font-size:13px}.facts{margin-top:4px}.facts li{margin:2px 0}.facts code{white-space:normal;overflow-wrap:anywhere}.two{grid-template-columns:repeat(auto-fit,minmax(min(380px,100%),1fr))}.two>.card{overflow-x:auto}
table.nums td:nth-child(n+3){font-variant-numeric:tabular-nums}
a.lg{text-decoration:none}a.lg:hover .chip{border-color:var(--series-1)}table.cases td:last-child{width:55%;min-width:320px}
.run{margin:0 0 4px}.run summary{overflow-wrap:anywhere}.run p a{margin-left:10px}
.run pre{margin:6px 0;padding:8px;background:var(--wash);border-radius:6px;font:12px/1.5 ui-monospace,Consolas,monospace;white-space:pre-wrap;overflow-wrap:anywhere}
.run pre span{display:block;padding-left:52px;text-indent:-52px}.run pre i{display:inline-block;width:44px;margin-right:8px;text-align:right;text-indent:0;color:var(--ink2);font-style:normal;user-select:none}
.run pre .hit-line{background:var(--surface);box-shadow:inset 3px 0 0 var(--critical)}
.cmd{display:flex;gap:8px;align-items:baseline;margin:4px 0;font-size:12px}.cmd span{color:var(--ink2);flex:none;width:130px}.cmd code{white-space:normal;overflow-wrap:anywhere;min-width:0}
.two{align-items:start}.card>h3{cursor:pointer}.card.shut>:not(h3){display:none}.card.shut>h3{margin:0}.card.shut{padding-top:10px;padding-bottom:10px}
.fold{font:inherit;color:var(--ink2);background:none;border:0;border-radius:6px;padding:0 6px;margin-left:-6px;cursor:pointer}
.card>h3 .n{font-weight:600;color:var(--ink);background:var(--wash);border-radius:999px;padding:0 8px}.card>h3 .n.hot{background:var(--critical);color:#fff}
.tabs{position:relative;display:flex;gap:6px;flex-wrap:wrap;flex:1;max-height:84px;overflow-y:auto}nav button[hidden]{display:none}nav input{font:inherit;width:130px;padding:6px 10px;color:var(--ink);background:var(--surface);border:1px solid var(--ring);border-radius:8px}
.dot{font-style:normal;font-size:10px;margin-left:6px;vertical-align:1px}.dot.red{color:var(--critical)}.dot.yellow{color:var(--warning)}
.secs{position:sticky;top:var(--nav,50px);z-index:2;display:flex;gap:2px;overflow-x:auto;scrollbar-width:none;margin:-14px 0 10px;padding:6px 0;background:var(--page);border-bottom:1px solid var(--grid)}
.secs::-webkit-scrollbar{display:none}.secs button{font:inherit;font-size:12px;white-space:nowrap;color:var(--ink2);background:none;border:0;border-radius:6px;padding:3px 8px;cursor:pointer}.secs button:hover{background:var(--wash)}.secs button.on{color:var(--ink);font-weight:600;background:var(--wash)}
table.agents td{vertical-align:top}table.agents td:nth-child(4){min-width:320px}table.agents details{margin-top:4px}
.hist{display:block;white-space:nowrap;line-height:18px}.hist i,.hm{font-style:normal}span.hist>i{display:inline-block;min-width:38px;padding-right:4px;font-size:11px;color:var(--ink2)}
span.hist a,.hm{display:inline-block;width:15px;height:15px;line-height:15px;margin-right:2px;border-radius:3px;text-align:center;font-size:10px;text-decoration:none;color:#fff;background:var(--critical)}
span.hist a.pass,.hm.pass{background:var(--good)}span.hist a.env,.hm.env,.hm.none{background:var(--neutral);color:var(--ink)}span.hist a.old{opacity:.45}details.hist{white-space:normal}table.mini th,table.mini td{padding:3px 8px;font-size:12px}
.foldbar{display:flex;gap:8px;justify-content:flex-end;margin:0 0 10px}.foldbar button{font:inherit;font-size:12px;color:var(--ink2);background:var(--surface);border:1px solid var(--ring);border-radius:6px;padding:3px 10px;cursor:pointer}
th{position:sticky;top:0;z-index:1;background:var(--surface);box-shadow:inset 0 -1px 0 var(--grid)}.box{overflow:auto}
.lim{margin-left:auto;display:inline-flex;align-items:center;gap:2px;font-weight:400;font-size:12px;color:var(--ink2)}.foldbar .lim{margin:0 6px 0 0}.lim button:first-of-type{margin-left:4px}
.card>h3 .lim button,.foldbar .lim button{font:inherit;font-size:12px;color:var(--ink2);background:none;border:0;border-radius:6px;padding:1px 7px;cursor:pointer}
.card>h3 .lim button:hover,.foldbar .lim button:hover{background:var(--wash)}.card>h3 .lim button.on,.foldbar .lim button.on{background:var(--wash);color:var(--ink);font-weight:600;box-shadow:0 0 0 1px var(--ring)}.card.shut .lim{display:none}
.cmd button{font:inherit;color:var(--ink);background:var(--surface);border:1px solid var(--axis);border-radius:6px;padding:1px 8px;cursor:pointer;flex:none}
@media (max-width:640px){header,nav,main{padding-left:16px;padding-right:16px}.demo{margin:0 16px 8px}}
"""

JS = """
// the page reloads by itself even when nobody runs progress.py any more: say so
(function old(){var s=Date.now()/1000-MADE,o=document.getElementById('old');o.hidden=!MADE||s<Math.max(180,EVERY*3);
o.textContent='This data is '+(s<7200?Math.round(s/60)+' min':s<172800?Math.round(s/3600)+' h':Math.round(s/86400)+' days')+' old: progress.py is not running. From verify/: python3 script/env_tools/progress.py --watch 60';setTimeout(old,20000)})();
// height of what sticks to the top: the tabs and, on a module page, its section links
function bars(){var n=document.querySelector('nav'),s=document.querySelector('.view.on .secs');return n.offsetHeight+(s?s.offsetHeight:0)}
function fit(){var r=document.documentElement.style;r.setProperty('--nav',document.querySelector('nav').offsetHeight+'px');r.setProperty('--bars',bars()+8+'px')}
window.addEventListener('resize',fit);
function go(id){var c=document.getElementById(id);if(c.classList.contains('shut'))c.querySelector('h3').click();c.scrollIntoView();return false}
// a stage, an alert or a decision -> module tab, section, and the lines of one case (or case/flow)
function jump(mod,sec,k){if(!document.getElementById('v-'+mod))return false;show(mod);if(!sec)return false;var id='s-'+mod+'-'+sec;if(!document.getElementById(id))return false;
var f=document.querySelector('#'+id+' .filter');if(k&&f)filter(f,'','');go(id);if(!k)return false;
var ds=document.querySelectorAll('#'+id+' details.run'),first,i;for(i=0;i<ds.length;i++)if((ds[i].getAttribute('data-k')+'/').indexOf('run/'+mod+'/'+k+'/')==0){ds[i].open=true;first=first||ds[i]}
if(first){var bx=first;while(bx&&!(bx.classList&&bx.classList.contains('box')))bx=bx.parentNode;if(bx)bx.scrollTop+=first.getBoundingClientRect().top-bx.getBoundingClientRect().top-44;
else{first.scrollIntoView();window.scrollBy(0,-12-bars())}}return false}
function filter(f,x,q){var rows=f.parentNode.querySelectorAll('table.cases tr[data-f]'),n=0,b=f.querySelectorAll('button'),i,on,t;
for(i=0;i<b.length;i++)b[i].className=b[i].getAttribute('data-x')==x?'on':'';f.querySelector('input').value=q;
for(i=0;i<rows.length;i++){t=rows[i];on=(!x||(' '+t.getAttribute('data-f')+' ').indexOf(' '+x+' ')>=0)&&t.cells[0].textContent.toLowerCase().indexOf(q.trim().toLowerCase())>=0;t.hidden=!on;n+=on?1:0}
f.querySelector('span').textContent=n<rows.length?n+' of '+rows.length+' cases shown':'';f.x=x;mem('pg-f-'+f.getAttribute('data-m'),JSON.stringify([x,q]));if(ROWS)ROWS()}
(function(){var fs=document.querySelectorAll('.filter'),i;for(i=0;i<fs.length;i++)(function(f){var st=['',''];try{st=JSON.parse(mem('pg-f-'+f.getAttribute('data-m')))||st}catch(x){}
f.addEventListener('click',function(ev){if(ev.target.tagName=='BUTTON')filter(f,ev.target.getAttribute('data-x'),f.querySelector('input').value)});
f.querySelector('input').addEventListener('input',function(){filter(f,f.x,this.value)});filter(f,st[0],st[1])})(fs[i])})();
function show(id){var v=document.querySelectorAll('.view'),b=document.querySelectorAll('nav button');
for(var i=0;i<v.length;i++)v[i].className='view'+(v[i].id=='v-'+id?' on':'');
for(i=0;i<b.length;i++)b[i].className=(b[i].getAttribute('data-v')==id?'on':'');
try{history.replaceState(null,'','#'+id)}catch(x){}mem('pg-tab',id);b=document.querySelector('nav button.on');if(b&&b.hidden)b.hidden=false;if(b){v=b.parentNode;if(b.offsetTop<v.scrollTop||b.offsetTop+b.offsetHeight>v.scrollTop+v.clientHeight)v.scrollTop=b.offsetTop-6}
fit();if(ROWS)ROWS(true);window.scrollTo(0,0);return false}
function key(o){var k=o.v+'/'+o.l+o.p;return PICS[k]?k:(PICS[o.v+'/'+o.l]?o.v+'/'+o.l:'')}
function mem(k,v){try{if(v===undefined)return sessionStorage.getItem(k);sessionStorage.setItem(k,v)}catch(x){return null}}
function draw(w){var o=w.st,k=key(o),s=PICS[k]||'',im=w.querySelector('img');if(s.charAt(0)=='@')s=PICS[s.slice(1)];
im.style.display=s?'':'none';w.querySelector('.canvas p').style.display=s?'none':'';if(s&&im.src!=s)im.src=s;im.alt=k;
var b=w.querySelectorAll('.seg button');for(var i=0;i<b.length;i++){var g=b[i].getAttribute('data-g'),x=b[i].getAttribute('data-x');
b[i].className=o[g]==x?'on':'';if(g=='p')b[i].disabled=!!x&&!PICS[o.v+'/'+o.l+x];if(g=='p'&&x&&b[i].disabled&&o.p==x){o.p='';draw(w);return}}
mem('pg-'+w.id,JSON.stringify(o))}
function pick(b){var w=document.getElementById('w-'+b.getAttribute('data-w'));w.st[b.getAttribute('data-g')]=b.getAttribute('data-x');draw(w)}
function zoom(b){var c=b.parentNode.parentNode.querySelector('.canvas'),f=c.className.indexOf('full')<0;c.className='canvas'+(f?' full':'');b.textContent=f?'Fit width':'Full size';mem('pg-z-'+b.parentNode.parentNode.id,f?'1':'')}
(function(){var w=document.querySelectorAll('.viewer');for(var i=0;i<w.length;i++){w[i].st=JSON.parse(w[i].getAttribute('data-first'));
try{var o=JSON.parse(mem('pg-'+w[i].id)||'null');if(o&&key(o))w[i].st=o}catch(x){}draw(w[i])}})();
function copy(b){var t=b.parentNode.querySelector('code').textContent;function ok(){b.textContent='Copied';setTimeout(function(){b.textContent='Copy'},1500)}
function old(){var a=document.createElement('textarea');a.value=t;b.parentNode.appendChild(a);a.select();try{if(document.execCommand('copy'))ok()}catch(x){}a.parentNode.removeChild(a)}
if(navigator.clipboard&&navigator.clipboard.writeText)navigator.clipboard.writeText(t).then(ok,old);else old()}
// collapse switch of every section, kept in localStorage per page; the module pages share it by section title.
// A collapsed section still shows how many entries it holds.
(function(){var K='pg-fold:'+location.pathname,st={},cs=document.querySelectorAll('main .card'),vs=document.querySelectorAll('.view'),i;
try{st=JSON.parse(localStorage.getItem(K)||'{}')||{}}catch(x){}
function save(){try{localStorage.setItem(K,JSON.stringify(st))}catch(x){}apply()}
function apply(){for(var i=0;i<cs.length;i++){var x=!!st[cs[i].fkey],b=cs[i].querySelector('.fold');cs[i].classList.toggle('shut',x);
b.textContent=x?'\\u25b8':'\\u25be';b.setAttribute('aria-expanded',x?'false':'true')}if(ROWS)ROWS(true)}
function init(v,c){var h=c.firstChild,title=h.firstChild.textContent,msgs=c.querySelectorAll('.msgs>li').length,
dn=c.querySelector('[data-n]'),n=msgs||(dn?+dn.getAttribute('data-n'):c.querySelector('svg,.viewer')?0:(c.querySelector('table')||{rows:[0]}).rows.length-1),b=document.createElement('button');
c.fkey=(v.id=='v-overview'||v.id=='v-structure'?v.id:'module')+'/'+title;b.className='fold';b.title='Collapse / expand';h.insertBefore(b,h.childNodes[1]||null);
if(n>0){var s=document.createElement('span');s.className='n'+(msgs?' hot':'');s.textContent=n;h.insertBefore(s,b.nextSibling)}
h.addEventListener('click',function(ev){if(ev.target.tagName!='A'){st[c.fkey]=c.classList.contains('shut')?0:1;save()}})}
for(i=0;i<vs.length;i++)(function(v){var c=v.querySelectorAll('.card'),d=document.createElement('div'),j;for(j=0;j<c.length;j++)init(v,c[j]);d.className='foldbar';
[['Collapse all',1],['Expand all',0]].forEach(function(o){var b=document.createElement('button');b.textContent=o[0];b.onclick=function(){for(var j=0;j<c.length;j++)st[c[j].fkey]=o[1];save()};d.appendChild(b)});
v.insertBefore(d,v.firstChild)})(vs[i]);apply()})();
// links to the sections of a module page; the one on screen is marked
(function(){var vs=document.querySelectorAll('.view'),i,tick=0;for(i=0;i<vs.length;i++)(function(v){if(v.id=='v-overview'||v.id=='v-structure')return;
var cs=v.querySelectorAll('.card'),d=document.createElement('div');d.className='secs';for(var j=0;j<cs.length;j++)(function(c){var b=document.createElement('button');
b.textContent=c.querySelector('h3').firstChild.textContent.replace(/ [(\\/].*/,'').replace('Regression c','C');b.onclick=function(){if(c.classList.contains('shut'))c.querySelector('h3').click();c.scrollIntoView()};b.card=c;d.appendChild(b)})(cs[j]);
v.insertBefore(d,v.firstChild)})(vs[i]);
function mark(){tick=0;var bs=document.querySelectorAll('.view.on .secs button'),top=bars()+20,on=0,i,y=-1e9;for(i=0;i<bs.length;i++){var t=bs[i].card.getBoundingClientRect().top;if(t<=top&&t>y){on=i;y=t}}
for(i=0;i<bs.length;i++)bs[i].className=i==on?'on':''
if(bs[on]){var p=bs[on].parentNode,l=bs[on].offsetLeft-p.offsetLeft;if(l<p.scrollLeft||l+bs[on].offsetWidth>p.scrollLeft+p.clientWidth)p.scrollLeft=l-20}}
window.addEventListener('scroll',function(){if(!tick){tick=1;setTimeout(mark,80)}});
var f=document.getElementById('find');if(!f)return;
function tabs(go){var q=f.value.trim().toLowerCase(),b=document.querySelectorAll('nav button[data-v]'),first='',i;mem('pg-find',f.value);for(i=0;i<b.length;i++){var k=b[i].getAttribute('data-v'),own=k=='overview'||k=='structure',hit=k.toLowerCase().indexOf(q)>=0;
b[i].hidden=!!q&&!own&&!hit&&b[i].className!='on';if(q&&!own&&hit&&!first)first=k}if(go&&first)show(first);fit()}
f.value=mem('pg-find')||'';f.addEventListener('input',function(){tabs()});f.addEventListener('keydown',function(ev){if(ev.key=='Enter')tabs(1);if(ev.key=='Escape'){f.value='';tabs()}});tabs()})();
// rows shown per section: a longer list scrolls inside its section, at most 70 % of the window high; every row stays in the
// page, so the case filter, the links and the browser search reach it. Kept in localStorage like the collapse switches.
var ROWS;
(function(){var K='pg-rows:'+location.pathname,OPT=[10,20,50,0],st={},pos={},bar=[],i;
try{st=JSON.parse(localStorage.getItem(K)||'{}')||{}}catch(x){}try{pos=JSON.parse(mem('pg-in')||'{}')||{}}catch(x){}
function items(l){return l.tagName=='UL'?l.children:l.querySelector('table').rows}
function limit(c){return c.fkey in st?st[c.fkey]:('*' in st?st['*']:OPT[0])}
function sw(text,pickd){var s=document.createElement('span');s.className='lim';s.title='rows shown before the section scrolls';s.appendChild(document.createTextNode(text));
OPT.forEach(function(n){var b=document.createElement('button');b.textContent=n||'All';b.v=n;b.onclick=function(ev){ev.stopPropagation();pickd(n);try{localStorage.setItem(K,JSON.stringify(st))}catch(x){}marks();ROWS()};s.appendChild(b)});
s.onclick=function(ev){ev.stopPropagation()};return s}
function on(s,v){for(var b=s.querySelectorAll('button'),i=0;i<b.length;i++){b[i].className=b[i].v===v?'on':'';b[i].setAttribute('aria-pressed',b[i].v===v)}}
function marks(){var own=0,k;for(k in st)if(k!='*')own=1;for(i=0;i<bar.length;i++)on(bar[i],own?-1:limit({}));for(i=0;i<cs.length;i++)on(cs[i].lim,limit(cs[i]))}
var all=document.querySelectorAll('main .card'),cs=[];
for(i=0;i<all.length;i++)(function(c){var ls=c.querySelectorAll('.scroll,ul.msgs,ul.plain'),j,v=c;c.lists=[];
for(j=0;j<ls.length;j++){var up=ls[j].parentNode;while(up!=c&&up.tagName!='TD'&&!/\\btv\\b/.test(up.className))up=up.parentNode;
if(up==c&&items(ls[j]).length-(ls[j].tagName!='UL')>OPT[0])c.lists.push(ls[j])}
if(!c.lists.length)return;while(v.className.indexOf('view'))v=v.parentNode;
c.lists.forEach(function(l,n){l.k=v.id+'/'+c.fkey+'/'+n;l.addEventListener('scroll',function(){if(l.offsetParent)pos[l.k]=[l.scrollTop,l.scrollLeft]})});
c.lim=sw('Rows ',function(n){st[c.fkey]=n});c.querySelector('h3').appendChild(c.lim);cs.push(c)})(all[i]);
var fb=document.querySelectorAll('.foldbar');for(i=0;i<fb.length;i++){var s=sw('Rows per section ',function(n){st={'*':n}});bar.push(s);fb[i].insertBefore(s,fb[i].firstChild)}
ROWS=function(back){for(var i=0;i<cs.length;i++)cs[i].lists.forEach(function(l){if(!l.offsetParent)return;
var n=limit(cs[i]),r=items(l),seen=0,last,more,j,at=back===true&&pos[l.k];for(j=l.tagName=='UL'?0:1;j<r.length;j++)if(!r[j].hidden){if(seen<n){last=r[j];seen++}else{more=1;break}}
var h=last?last.getBoundingClientRect().bottom-l.getBoundingClientRect().top+l.scrollTop+(l.offsetHeight-l.clientHeight)+10:0,cap=window.innerHeight*.7;
if(n&&(more||h>cap)){l.classList.add('box');l.style.maxHeight=Math.round(Math.min(h,cap))+'px'}else{l.style.maxHeight='';l.classList.remove('box')}
if(at&&at[0]!=l.scrollTop){l.scrollTop=at[0]}if(at&&at[1])l.scrollLeft=at[1]})};
marks();window.addEventListener('resize',ROWS);document.addEventListener('toggle',ROWS,true);
window.addEventListener('pagehide',function(){mem('pg-in',JSON.stringify(pos))})})();
// a reload comes back to the same place: tab (address, else storage), opened details, picture size, scroll position
var y=mem('pg-y'),h=location.hash.replace('#','');if(!document.getElementById('v-'+h))h=mem('pg-tab')||'';show(document.getElementById('v-'+h)?h:'overview');
(function(){var ds=document.querySelectorAll('details'),seen={},st={},i;try{st=JSON.parse(mem('pg-open')||'{}')||{}}catch(x){}
function near(n,c){while(n&&!(n.className&&(' '+n.className+' ').indexOf(' '+c+' ')>=0))n=n.parentNode;return n}
for(i=0;i<ds.length;i++){(function(d){var k=d.getAttribute('data-k');if(!k){var v=near(d,'view'),c=near(d,'card'),t=c&&c.querySelector('h3'),s=d.querySelector('summary');
k=[v?v.id:'',t&&t.firstChild?t.firstChild.textContent:'',s&&s.firstChild?s.firstChild.textContent:''].join('/')}
seen[k]=(seen[k]||0)+1;k+='#'+seen[k];if(k in st)d.open=!!st[k];d.addEventListener('toggle',function(){st[k]=d.open?1:0;mem('pg-open',JSON.stringify(st))})})(ds[i])}
var z=document.querySelectorAll('.viewer .zoom');for(i=0;i<z.length;i++)if(mem('pg-z-'+z[i].parentNode.parentNode.id))zoom(z[i])})();
try{history.scrollRestoration='manual'}catch(x){}
if(y){window.scrollTo(0,+y);window.addEventListener('load',function(){window.scrollTo(0,+y)})}
window.addEventListener('pagehide',function(){mem('pg-y',String(window.pageYOffset))});
// not a meta refresh: that one goes back to the address the page was opened with, and does nothing when it has a #part.
// Selected text (a command being copied) or a name being typed holds the reload back for up to a minute.
// Every REFRESH s stamp.js says whether the snapshot differs from the one shown: other content reloads at once, only older
// ages ("12 min ago") after 5 min; without a readable stamp.js the page reloads each time.
(function(){var born=Date.now();
function reload(held){if(held<6&&(String(window.getSelection?getSelection():'')||(document.activeElement||{}).tagName=='INPUT'))setTimeout(function(){reload(held+1)},10000);else location.reload()}
function look(){setTimeout(function(){var x=document.createElement('script'),done=0;function gone(){if(x.parentNode)x.parentNode.removeChild(x)}
window.STAMP=function(dg,made,every,when){done=1;gone();if(dg[0]!=DIGEST[0]||(dg[1]!=DIGEST[1]&&Date.now()-born>300000)){reload(0);return}
MADE=made;EVERY=every;document.getElementById('snap').textContent=when;look()};
x.onload=x.onerror=function(){if(!done){gone();reload(0)}};x.src='stamp.js?'+Date.now();document.body.appendChild(x)},REFRESH*1000)}look()})();
"""


def digests(d):
    """(digest of the content, digest that also sees the ages in it) of a snapshot"""
    full = json.dumps({k: v for k, v in d.items() if k not in ('t', 'generated', 'watch')}, sort_keys=True)
    calm = re.sub(r'\b\d+ (min|h|days?)\b|"(age|age_min|elapsed|busy_min)": \d+|"read": "[^"]*"', '', full)
    code = str(mtime(os.path.abspath(__file__)))
    return [hashlib.sha256((x + code).encode('utf-8')).hexdigest()[:16] for x in (calm, full)]


def page(d, outdir):
    pics = pictures(d)
    tabs = [('overview', 'Overview')] + ([('structure', 'Structure')] if d.get('structure') else []) + [(m['name'], m['name']) for m in d['modules']]
    flags = {m['name']: m.get('flag') for m in d['modules']}
    nav = '<div class="tabs">%s</div>' % ''.join('<button data-v="%s" onclick="show(\'%s\')"%s>%s%s</button>' % (
        k, k, ' title="%s"' % e(flags[k][1]) if flags.get(k) else '', e(l), '<i class="dot %s">%s</i>' % (flags[k][0], {'red': '\u25cf', 'yellow': '\u25b2'}[flags[k][0]]) if flags.get(k) else '') for k, l in tabs) + (
        '<input id="find" type="search" placeholder="find module" aria-label="show the tabs whose name contains this" title="show the tabs whose name contains this; Enter opens the first one">' if len(d['modules']) > 4 else '')
    views = '<div class="view" id="v-overview">%s</div>' % overview(d, outdir) + \
        ('<div class="view" id="v-structure">%s</div>' % structure_view(d, pics, outdir) if d.get('structure') else '') + \
        ''.join('<div class="view" id="v-%s">%s</div>' % (m['name'], detail(m, d, pics, outdir)) for m in d['modules'])
    note = '<p class="demo">%s</p>' % 'Sample data - this page shows the layout only; no value comes from a real run.' if d.get('demo') else ''
    return ('<!doctype html><html lang="%s"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">'
            '<noscript><meta http-equiv="refresh" content="%d"></noscript><title>%s</title><style>%s</style></head><body>'
            '<header><h1>%s - %s</h1><span>%s</span></header><p class="demo" id="old" hidden></p>%s<nav>%s</nav><main>%s</main>'
            '<script>%s</script></body></html>'
            % ('en', d['refresh_s'], 'Verification progress', CSS, 'Verification progress', e(d['project']),
               'snapshot <span id="snap">%s</span> - %s' % (e(d['generated']), e('the page looks every %d s and reloads when something changed; the data is as new as the last progress.py run - agent activity: %s'
                 % (d['refresh_s'], 'from the activity hook' if d.get('hook') else 'inferred from file times (activity hook not registered)'))),
               note, nav, views, 'var PICS=%s,REFRESH=%d,MADE=%d,EVERY=%d,DIGEST=%s;' % (json.dumps(pics), d['refresh_s'], d.get('t', 0), d.get('watch') or 0, json.dumps(digests(d))) + JS))


def write_all(d, outdir):
    write_atomic(os.path.join(outdir, 'status.json'), json.dumps(d, indent=1))
    write_atomic(os.path.join(outdir, 'index.html'), page(d, os.path.abspath(outdir)))
    write_atomic(os.path.join(outdir, 'stamp.js'), 'if(window.STAMP)STAMP(%s);\n' % json.dumps([digests(d), d.get('t', 0), d.get('watch') or 0, d['generated']])[1:-1])


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('--watch', type=int, metavar='SEC', help='collect again every SEC seconds until interrupted')
    ap.add_argument('--text', action='store_true', help='print the text summary only; write no page')
    ap.add_argument('--active', type=float, default=15, help='minutes without a write before a module is not "running" (default 15)')
    ap.add_argument('--check', nargs='*', metavar='MOD', help='format + rule check of the feature / PROGRESS / debug files, passes without a comparison, assertions that report no UVM error (all modules when none is named)')
    ap.add_argument('--demo', action='store_true', help='built-in sample data instead of the project (layout reference)')
    ap.add_argument('--root', help='repo root of another checkout')
    ap.add_argument('-o', '--out', help='output directory (default: sim/progress)')
    a = ap.parse_args()
    if a.root:
        set_root(a.root)
    if a.check is not None:
        names = a.check or [u['name'] for u in load_config()[1]]
        case_mod = {c: u['name'] for u in load_config()[1] for c, _, _ in load_cases(u['name'])}
        blind = blind_cases(scan_invocations(case_mod, time.time(), 1200, []), case_mod)
        found = [f for n in names for f in ['%s: %s' % (n, x) for x in lint(n, blind)]]
        print('\n'.join(found) if found else 'progress check: no finding in %d module(s)' % len(names))
        return 1 if found else 0
    out = a.out or os.path.join(SIM, 'progress')
    while True:
        d = demo() if a.demo else collect(a.active)
        d['watch'] = a.watch or 0
        if not a.text:
            write_all(d, out)
        txt = text_view(d)
        try:
            print(txt)
        except UnicodeEncodeError:
            sys.stdout.buffer.write((txt + '\n').encode('utf-8', 'replace'))
        if not a.text:
            print('written: ' + os.path.join(out, 'index.html') + ' (+ status.json)')
        if not a.watch or a.text:
            return 0
        sys.stdout.flush()
        try:
            time.sleep(max(5, a.watch))
        except KeyboardInterrupt:
            return 0


if __name__ == '__main__':
    sys.exit(main())
