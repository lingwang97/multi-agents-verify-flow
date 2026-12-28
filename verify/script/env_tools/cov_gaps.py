#!/usr/bin/env python3
"""cov_gaps - coverage holes of an oEDA (Verilator) run, read from coverage.dat.

Lists what a regression never exercised, so the next case batch can target it:
  * zero-hit code points (line / branch / expression / user points) per file
  * stuck bits: signal bits that never toggled during the whole run set - the
    field only ever held one value at that bit (both transitions 0), or toggled
    one way only (one transition 0)
  * covergroup bins with zero hits, when the Verilator build collected them
    (page v_covergroup*; absent on builds that only parse covergroups)

Input: the coverage.dat files of a wsim_oeda invocation run with -covrpt
(sim/uvm_scratch_oeda_<target>_<timestamp>/sim_<case>_iterN/coverage.dat).
Counts of all runs are summed - a point is a hole only when no run hit it. Builds with
different parameters name the same code point after their own module variant
(page v_line/<mod>__W8, v_line/<mod>__W10): it counts once, by source position, kind
and instance.

Usage (from verify/):
  python3 script/env_tools/cov_gaps.py -t <mod|case|group>     # newest -covrpt invocation of that target
  python3 script/env_tools/cov_gaps.py -d <invocation dir>     # a given invocation dir (e.g. a -nopostfix -tag run)
  python3 script/env_tools/cov_gaps.py --dat a.dat b.dat       # explicit coverage.dat files
  ... --all                                          # include TB/UVC/UVM sources (default: DUT only)
  ... --max 40                                       # entries listed per section (0 = all)
  ... -o gaps.txt                                    # also write the report to a file
  ... --merge-out m.dat                              # only write the summed points as one coverage.dat (wsim_oeda -covrpt)

DUT only (default): points whose source file is outside this repo's verify/ and the
UVM library - i.e. the design sources the filelists pulled in.
Exit 0 with a report (holes or not); 2 when no coverage data was found.
"""
import argparse
import glob
import os
import posixpath
import re
import sys
from collections import defaultdict

HERE = os.path.dirname(os.path.abspath(__file__))          # verify/script/env_tools
REPO = os.path.normpath(os.path.join(HERE, '..', '..', '..'))
SIM = os.path.join(REPO, 'sim')
OEDA_PREFIX = 'uvm_scratch_oeda_'
TS_RE = re.compile(r'_\d{4}(?:_\d{2}){5}(?:_|$)')          # wsim_oeda timestamp, then an optional -tag name

# VerilatedCov short keys -> long names (verilated_cov_key.h); long names pass through
SHORT_KEYS = {'f': 'filename', 'l': 'lineno', 'n': 'column', 'o': 'comment',
              'h': 'hier', 't': 'type', 'S': 'linescov', 'P': 'per_instance',
              's': 'thresh', 'w': 'weight', 'd': 'groupdesc', 'g': 'groupname'}
TOGGLE_DIR_RE = re.compile(r'^(?P<sig>.*?):(?P<dir>0->1|1->0)$')


def canon(fname):
    """One spelling per source file: relative to the repo root when inside it, else absolute.
    coverage.dat names a source as the filelist did, relative to the build dir
    sim/oeda_build/<tag>/ - the same file can appear as '../../../hdl/x.v' and as
    '../../../verify/<dir>/../../hdl/x.v'."""
    p = fname.replace('\\', '/')
    if not posixpath.isabs(p) and not re.match(r'[A-Za-z]:/', p):
        p = posixpath.normpath(posixpath.join('sim/oeda_build/x', p))
        if not p.startswith('../'):
            return p
        p = posixpath.join(REPO.replace('\\', '/'), p)
    p = posixpath.normpath(p)
    for root in {REPO, os.path.realpath(REPO)}:
        root = root.replace('\\', '/').rstrip('/') + '/'
        if p.startswith(root):
            return p[len(root):]
    # the run was made where the repo has another absolute path (WSL, a mount): match its name
    head, sep, tail = p.partition('/%s/verify/' % os.path.basename(os.path.normpath(REPO)))
    return 'verify/' + tail if sep else p


def read_points(path):
    """(record text, attrs, count) of every point of one coverage.dat; attrs['filename'] is the canon()
    spelling, so one source file counts once however the filelists name it"""
    names = {}
    with open(path, encoding='utf-8', errors='replace') as f:
        for line in f:
            if not line.startswith('C '):
                continue
            q1 = line.find("'")
            q2 = line.rfind("'")
            if q1 < 0 or q2 <= q1:
                continue
            raw = line[q1 + 1:q2]
            try:
                count = int(line[q2 + 1:].strip())
            except ValueError:
                continue
            attrs = {}
            for field in raw.split('\x01'):
                if '\x02' in field:
                    k, v = field.split('\x02', 1)
                    attrs[SHORT_KEYS.get(k, k)] = v
            fname = attrs.get('filename')
            if fname is not None:
                if fname not in names:
                    names[fname] = canon(fname)
                attrs['filename'] = names[fname]
            yield raw, attrs, count


def point_key(attrs):
    """Identity of a point over all builds: a code point leaves out what follows the parameters of the build -
    the module variant in the page name and the list of covered lines. Covergroup bins keep every field"""
    page = attrs.get('page', '')
    if page.startswith('v_cover'):
        return tuple(sorted(attrs.items()))
    return tuple(sorted([(k, v) for k, v in attrs.items() if k not in ('page', 'linescov')] + [('page', page.split('/')[0])]))


def parse_dat(path, points):
    """Sum the points of one coverage.dat into points[point_key()] = [count, attrs]; returns their number"""
    n = 0
    for _, attrs, count in read_points(path):
        ent = points.setdefault(point_key(attrs), [0, attrs])
        ent[0] += count
        n += 1
    return n


def write_merged(dats, out):
    """One coverage.dat with the summed points of all files. verilator_coverage alone keeps the module variants
    apart and marks a line partial that every variant together covers"""
    points = {}
    for d in dats:
        for raw, attrs, count in read_points(d):
            ent = points.setdefault(point_key(attrs), [0, raw])
            ent[0] += count
    with open(out, 'w', encoding='utf-8', newline='\n') as f:
        f.write('# SystemC::Coverage-3\n')
        for count, raw in points.values():
            f.write("C '%s' %d\n" % (raw, count))
    return len(points)


def is_tb_source(p, uvm_home):
    """p: a source name as parse_dat() stores it (canon())"""
    if p.startswith('verify/'):
        return True
    if uvm_home and os.path.normpath(uvm_home).replace('\\', '/') in os.path.normpath(p).replace('\\', '/'):
        return True
    if os.path.basename(p).startswith('verilated_'):        # Verilator's own library (verilated_std.sv)
        return True
    return '/uvm_pkg.sv' in p or '/uvm-1.2/' in p or p.endswith('uvm_pkg.sv')


def find_invocation(target):
    """newest invocation dir of a target that holds coverage.dat files"""
    cands = []
    for d in glob.glob(os.path.join(SIM, OEDA_PREFIX + target + '*')):
        rest = os.path.basename(d)[len(OEDA_PREFIX):]
        if rest != target and not TS_RE.match(rest[len(target):]):
            continue
        dats = glob.glob(os.path.join(d, 'sim_*_iter*', 'coverage.dat'))
        if dats:
            cands.append((max(os.path.getmtime(x) for x in dats), d))
    return max(cands)[1] if cands else None


def main():
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    src = ap.add_mutually_exclusive_group(required=True)
    src.add_argument('-t', '--target', help='module, case or group name of a wsim_oeda -covrpt run')
    src.add_argument('-d', '--dir', help='wsim_oeda invocation dir')
    src.add_argument('--dat', nargs='+', help='explicit coverage.dat files')
    ap.add_argument('--all', action='store_true', help='include TB/UVC/UVM sources (default: DUT only)')
    ap.add_argument('--max', type=int, default=40, help='entries listed per section (0 = all; default 40)')
    ap.add_argument('-o', '--output', help='also write the report to this file')
    ap.add_argument('--merge-out', metavar='FILE', help='only write the summed points as one coverage.dat, no report')
    args = ap.parse_args()

    if args.dat:
        dats, where = args.dat, 'explicit files'
    else:
        inv = args.dir if args.dir else find_invocation(args.target)
        if not inv or not os.path.isdir(inv):
            sys.stderr.write('cov_gaps: no wsim_oeda -covrpt invocation found for %s - run '
                             './wsim_oeda %s -covrpt first\n' % (args.dir or args.target,
                                                                 '-m <mod>' if not args.dir else '...'))
            return 2
        dats, where = sorted(glob.glob(os.path.join(inv, 'sim_*_iter*', 'coverage.dat'))), inv
    dats = [d for d in dats if os.path.isfile(d)]
    if not dats:
        sys.stderr.write('cov_gaps: no coverage.dat under %s (was the run started with -covrpt, and is codecoverage true in the case JSON?)\n' % where)
        return 2

    if args.merge_out:
        print('cov_gaps: %d points of %d coverage.dat file(s) -> %s' % (write_merged(dats, args.merge_out), len(dats), args.merge_out))
        return 0

    points = {}
    for d in dats:
        parse_dat(d, points)
    uvm_home = os.environ.get('UVM_HOME', '')

    stats = defaultdict(lambda: [0, 0])          # page -> [hit, total]
    holes = defaultdict(list)                    # file -> [(line, page, comment)]
    toggles = defaultdict(lambda: defaultdict(int))   # (hier, signal) -> {dir: count}
    cg_holes = []
    for count, a in points.values():
        fname = a.get('filename', '?')
        if not args.all and is_tb_source(fname, uvm_home):
            continue
        page = a.get('page', 'v_?').split('/')[0]
        st = stats[page]
        st[1] += 1
        if count > 0:
            st[0] += 1
        if page.startswith('v_toggle'):
            comment = a.get('comment', '?')
            m = TOGGLE_DIR_RE.match(comment)
            sig, dr = (m.group('sig'), m.group('dir')) if m else (comment, 'any')
            toggles[(a.get('hier', ''), sig)][dr] += count
        elif page.startswith('v_covergroup') or page.startswith('v_cover'):
            if count == 0:
                cg_holes.append((a.get('hier', ''), a.get('comment', '?')))
        elif count == 0:
            holes[fname].append((int(a.get('lineno', 0) or 0), page, a.get('comment', '')))

    stuck, oneway = [], []
    for (hier, sig), dirs in sorted(toggles.items()):
        name = (hier + '.' if hier else '') + sig
        if 'any' in dirs:
            if dirs['any'] == 0:
                stuck.append(name)
        else:
            up, down = dirs.get('0->1', 0), dirs.get('1->0', 0)
            if up == 0 and down == 0:
                stuck.append(name)
            elif up == 0 or down == 0:
                oneway.append('%s (%s only)' % (name, '1->0' if up == 0 else '0->1'))

    lim = args.max if args.max > 0 else None
    out = []
    out.append('cov_gaps: %d coverage.dat file(s) from %s; scope: %s'
               % (len(dats), where, 'all sources' if args.all else 'DUT only (outside verify/ and UVM)'))
    if not stats:
        out.append('no coverage points in scope - DUT sources missing from the build (system top without the '
                   'DUT instance?) or use --all to see the TB points')
    out.append('')
    out.append('%-16s %8s %8s %7s' % ('kind', 'hit', 'total', 'pct'))
    for page in sorted(stats):
        h, t = stats[page]
        out.append('%-16s %8d %8d %6.1f%%' % (page, h, t, 100.0 * h / t if t else 0.0))

    out.append('')
    out.append('== stuck bits: never toggled in any run (%d) - the field only held one value there' % len(stuck))
    out.extend('  ' + s for s in stuck[:lim])
    if lim and len(stuck) > lim:
        out.append('  ... %d more (--max 0 lists all)' % (len(stuck) - lim))
    if oneway:
        out.append('== one-way bits: toggled in one direction only (%d)' % len(oneway))
        out.extend('  ' + s for s in oneway[:lim])
        if lim and len(oneway) > lim:
            out.append('  ... %d more' % (len(oneway) - lim))

    nholes = sum(len(v) for v in holes.values())
    out.append('== zero-hit code points (%d) by file' % nholes)
    shown = 0
    for fname in sorted(holes, key=lambda f: -len(holes[f])):
        entries = sorted(set(holes[fname]))
        out.append('  %s (%d)' % (fname, len(entries)))
        for ln, page, comment in entries:
            if lim and shown >= lim:
                break
            out.append('    line %-6d %-12s %s' % (ln, page, comment))
            shown += 1
        if lim and shown >= lim:
            out.append('  ... more in the annotated report (wsim_oeda -covrpt cov_report_<case>/)')
            break
    if cg_holes:
        out.append('== covergroup bins with zero hits (%d)' % len(cg_holes))
        out.extend('  %s %s' % (h, c) for h, c in sorted(cg_holes)[:lim])
    report = '\n'.join(out) + '\n'
    sys.stdout.write(report)
    if args.output:
        with open(args.output, 'w', encoding='utf-8') as f:
            f.write(report)
        print('written:', args.output)
    return 0


if __name__ == '__main__':
    sys.exit(main())
