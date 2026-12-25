#!/usr/bin/env python3
"""urg_groups - covergroups of a urg text report (`urg -format text|both`: grpinfo*.txt, groups.txt).

Used by progress.py for the covergroups below their goal and their uncovered bins. Read by headings and
column names, not by column positions; a report in another shape gives an empty list, never an error.
Python 3.6+, standard library.
"""
import glob
import os
import re

POINT = re.compile(r'^\s*(\S+)\s+(\d+)\s+(\d+)\s+(\d+)\s+(\d+(?:\.\d+)?)(?:\s|$)')
BIN = re.compile(r'^\s*(\S.*?)\s+(?:\d+|--)\s+(?:\d+|--)\s+(\d+)\s*$')
MAX_BINS = 6


def parse(lines):
    """-> [{'name', 'score', 'goal', 'points': [{'name', 'cross', 'bins', 'missing', 'pct', 'holes': [text, ...], 'named'}]}]"""
    out, cur, mode, point, head = [], None, '', None, []
    for raw in lines:
        line = raw.strip()
        m = re.match(r'^Group\s*(Instance)?\s*:\s*(\S.*)$', line)
        if m:                                       # per-instance numbers repeat the group
            cur = None if m.group(1) else {'name': m.group(2), 'score': None, 'goal': 100.0, 'points': []}
            if cur:
                out.append(cur)
            mode, point = '', None
            continue
        if cur is None or not line or re.match(r'^[-=]{5,}$', line):
            continue
        m = re.match(r'^Summary for (Variable|Cross)\s+(\S+)$', line)
        if m:
            point, mode = next((p for p in cur['points'] if p['name'] == m.group(2)), None), ''
        elif re.match(r'^(VARIABLE|CROSS)\s+EXPECTED\s+UNCOVERED\s+COVERED\s+PERCENT', line):
            mode = 'cross' if line.startswith('CROSS') else 'variable'
        elif line in ('Uncovered bins', 'Element holes'):
            mode = 'bins'                           # the next line holds the column names
        elif re.match(r'^(Covered bins|Bins|Excluded/Illegal bins|Summary|Variables for|Crosses for|\d+ Instances?:|CATEGORY|(Automatically|User) )', line):
            mode = ''
        elif line.startswith('SCORE') and cur['score'] is None:
            mode, head = 'score', line.split()
        elif mode == 'score':
            nums, mode = line.split(), ''
            try:
                cur['score'] = float(nums[0])
                cur['goal'] = float(nums[head.index('GOAL')])
            except (ValueError, IndexError):
                pass
        elif mode in ('variable', 'cross'):
            m = POINT.match(line)
            if m:
                cur['points'].append({'name': m.group(1), 'cross': mode == 'cross', 'bins': int(m.group(2)), 'missing': int(m.group(3)), 'pct': float(m.group(5)), 'holes': [], 'named': 0})
        elif mode == 'bins':
            mode = 'holes'
        elif mode == 'holes' and point is not None:
            m = BIN.match(line)
            if m and len(point['holes']) < MAX_BINS:
                point['holes'].append(re.sub(r'\s+', ' ', m.group(1)))
                point['named'] += int(m.group(2))          # one line can stand for several bins
    return [g for g in out if g['score'] is not None]


def files(report):
    return sorted(glob.glob(os.path.join(report, 'grpinfo*.txt'))) or [p for p in [os.path.join(report, 'groups.txt')] if os.path.isfile(p)]


def load(report):
    """Covergroups of a urgReport directory; from groups.txt only names and scores"""
    out = []
    for path in files(report):
        try:
            with open(path, encoding='utf-8', errors='replace') as f:
                if os.path.basename(path) == 'groups.txt':
                    for line in f:
                        m = re.match(r'^\s*(\d+(?:\.\d+)?)\s.*?(\S*\w::\w\S*)\s*$', line)
                        if m:
                            out.append({'name': m.group(2), 'score': float(m.group(1)), 'goal': 100.0, 'points': []})
                else:
                    out += parse(f)
        except (OSError, IOError):
            pass
    return out
