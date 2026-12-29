#!/usr/bin/env python3
"""agent_log - the sub-agents and what they do, from sim/progress/activity.jsonl.

Used by progress.py. The file is written by .claude/hooks/activity_log.py, one JSON line per
event: `begin` / `tool` (a call starts / ended, same `id`), `dispatch` (the leader's Agent call,
with the id of the sub-agent once it is known), `start` / `stop`.

A call is "running" from its `begin` until its `tool` line. A call that was refused or cancelled never
gets one: it counts as ended when the sub-agent begins something else, ends, or OPEN_S have passed.
The hook runs in the background, so lines may stand in the wrong order: calls are matched by id.
Python 3.6+, standard library.
"""
import json
import re

READ_BYTES = 1200000
KEEP_S = 48 * 3600
OPEN_S = 1800          # a call that runs longer has lost its end (a foreground Bash call stops after 10 min)
ENDED_S = 12 * 3600    # how long a finished sub-agent stays listed
EDITS = ('write', 'edit', 'multiedit', 'notebookedit')
SIM_CMD = re.compile(r'\b(wsim_oeda|wsim)\b')
SIM_TARGET = re.compile(r'(?:^|\s)-(?:[cm]\s+(\S+)|(smoke|stage1|stage2|full)\b)')


def read_events(path, now):
    try:
        with open(path, 'rb') as f:
            f.seek(0, 2)
            cut = max(0, f.tell() - READ_BYTES)
            f.seek(cut)
            raw = f.read().decode('utf-8', 'replace').splitlines()[1 if cut else 0:]
    except (OSError, IOError):
        return []
    out = []
    for line in raw:
        try:
            r = json.loads(line)
        except ValueError:
            continue
        if isinstance(r, dict) and isinstance(r.get('t'), (int, float)) and now - r['t'] <= KEEP_S:
            for k in ('aid', 'atype', 'ev', 'tool', 'what', 'id', 'agent'):
                r[k] = r[k] if isinstance(r.get(k), str) else ''
            r['ms'] = r['ms'] if isinstance(r.get('ms'), (int, float)) else None
            out.append(r)
    return out


def merged(events):
    """One record per call and per dispatch, oldest first. A call has `t0` (start), `t` (its last sign) and `open` while it runs"""
    out, calls, newest, stops = [], {}, {}, {}
    for r in events:
        key = (r['ev'] == 'dispatch', r['aid'], r['id'])
        old = calls.get(key) if r['id'] else None
        if r['ev'] in ('begin', 'tool'):
            end = r['ev'] == 'tool'
            t0 = r['t'] - r['ms'] / 1000.0 if end and r['ms'] is not None else r['t']
            if old is None:
                old = dict(r, ev='tool', t0=t0, open=not end)
                calls[key] = old
                out.append(old)
            elif end:
                old.update(t=max(old['t'], r['t']), open=False, ms=r['ms'], fail=r.get('fail'))
                old['t0'] = min(old['t0'], t0)
            else:
                old['t0'] = min(old['t0'], r['t'])
            newest[r['aid']] = max(newest.get(r['aid'], 0), old['t0'])
        elif r['ev'] == 'dispatch':
            if old is None:
                calls[key] = dict(r)
                out.append(calls[key])
            else:
                old['agent'] = old['agent'] or r['agent']
                old['t'] = min(old['t'], r['t'])
        else:
            if r['ev'] == 'stop':
                stops[r['aid']] = r['t']
            out.append(r)
    for r in out:                                   # calls started together run side by side, anything older is over
        if r.get('open') and (r['t0'] < newest[r['aid']] - 5 or stops.get(r['aid'], 0) > r['t0']):
            r['open'], r['lost'] = False, True
    return sorted(out, key=lambda r: r['t'])


def module_finder(names, case_mod):
    order, seen = sorted(names, key=len, reverse=True), {}
    pats = []
    for n in order:
        q = re.escape(n)
        pats.append((n, re.compile(r'(/uvc/%s/|features/%s/|/(dev|debug|deliver)/%s\.md|(^|/)%s[_.][^/]*$|\s(-m|-t|--module)\s+%s(\s|$)|uvm_scratch_(oeda_)?%s_|(^|[^\w])%s([^\w]|$))'
                                   % (q, q, q, q, q, q, q))))

    def find(what):
        if what not in seen:
            m = re.search(r'(?:^|\s)-c\s+(\S+)', what)
            seen[what] = case_mod[m.group(1)] if m and m.group(1) in case_mod else next((n for n, p in pats if p.search(what)), None)
        return seen[what]
    return find


def load(path, now, names, case_mod):
    """-> ({module: [records]} oldest first, [{'aid', 'type', 'mod', 'task', 'recs'}] one per sub-agent)"""
    recs, find, votes, by_aid = merged(read_events(path, now)), module_finder(names, case_mod), {}, {}
    for r in recs:
        r['mod'] = find(r['what'])
        if r['aid']:
            by_aid.setdefault(r['aid'], []).append(r)
            if r['mod']:
                votes.setdefault(r['aid'], {}).setdefault(r['mod'], 0)
                votes[r['aid']][r['mod']] += 1
    sent = [r for r in recs if r['ev'] == 'dispatch']
    known = {r['agent']: r for r in sent if r['agent']}
    free, agents = [r for r in sent if not r['agent']], []
    for aid, rs in sorted(by_aid.items(), key=lambda x: x[1][0]['t']):
        typ = next((r['atype'] for r in reversed(rs) if r['atype']), 'agent')
        task = known.get(aid)
        if not task:                                # still in the foreground: its id comes with the end - the dispatch just before its first sign
            near = [r for r in free if r['atype'] == typ and -5 <= rs[0].get('t0', rs[0]['t']) - r['t'] <= 120]
            task = near[0] if near else None
            if task:
                free.remove(task)
        v = dict(votes.get(aid, {}))
        if task and task['mod']:                    # the task names the module: stronger than single files it looks at
            v[task['mod']] = v.get(task['mod'], 0) + 5
        mod = max(sorted(v), key=v.get) if v else None
        agents.append({'aid': aid, 'type': typ, 'mod': mod, 'task': task['what'] if task else '', 'recs': [dict(r, mod=mod) for r in rs]})
    owner, by_mod = {a['aid']: a['mod'] for a in agents}, {}
    for r in recs:
        mod = owner.get(r['aid']) if r['aid'] else r['mod'] or owner.get(r.get('agent'))
        if mod:
            by_mod.setdefault(mod, []).append(r)
    return by_mod, agents


def target_name(arg):
    """The target part of the invocation dir name for a -c / -m argument; a case list a,b,c as cases_name() of the flow scripts"""
    names = list(dict.fromkeys(x for x in arg.strip('\'"').split(',') if x))
    return '%s_and_%d_more' % (names[0], len(names) - 1) if len(names) > 1 else ''.join(names)


def sims_of(recs, invs, until):
    """Invocations started by the wsim / wsim_oeda commands of a sub-agent"""
    out = []
    for r in recs:
        m = SIM_CMD.search(r['what']) if r['ev'] == 'tool' and r['tool'] == 'Bash' else None
        t = SIM_TARGET.search(r['what']) if m else None
        if not t:
            continue
        flow, target = 'oEDA' if m.group(1) == 'wsim_oeda' else 'VCS', target_name(t.group(1) or t.group(2))
        end = until if r.get('open') else r['t']
        hit = [i for i in invs if i['flow'].split()[0] == flow and i['target'] == target and r['t0'] - 10 <= i['start'] <= end + 10 and i not in out]
        out += hit[:1]
    return out


def describe(a, invs, now):
    """What the page shows of one sub-agent, working or ended"""
    recs = a['recs']
    calls = [r for r in recs if r['ev'] == 'tool']
    files = []
    for r in reversed(calls):
        if r['tool'].lower() in EDITS and r['what'] and not r.get('fail') and not r.get('lost') and r['what'] not in files:
            files.append(r['what'])
    return {'aid': a['aid'], 'type': a['type'], 'mod': a['mod'] or '', 'task': a['task'], 't0': recs[0].get('t0', recs[0]['t']), 't': recs[-1]['t'],
            'calls': len(calls), 'files': files[:12], 'nfiles': len(files),
            'acts': [{'t': r['t0'], 'tool': r['tool'], 'what': r['what'], 'sec': None if r['ms'] is None else round(r['ms'] / 1000.0, 1),
                      'state': 'running' if r.get('open') else 'failed' if r.get('fail') else 'no result' if r.get('lost') else ''} for r in sorted(calls, key=lambda r: (bool(r.get('open')), r['t']))[:-11:-1]],
            'sims': [{'flow': i['flow'], 'target': i['target'], 'state': i['state'], 'dir': i['dir']} for i in sims_of(recs, invs, now)][-5:]}


def split(agents, invs, now, active_s):
    """(working, ended): newest sign first. A sub-agent that said nothing for a while still works while its call or a simulation
    of its module, started after it, runs. `ended` also holds the ones that fell silent without an end (session closed, killed)"""
    work, over = [], []
    for a in agents:
        recs, last = a['recs'], a['recs'][-1]
        d = describe(a, invs, now)
        stopped = last['ev'] == 'stop'
        busy = [r for r in recs if r.get('open') and now - r['t0'] <= OPEN_S]
        waits = [i for i in invs if i['state'] == 'running' and a['mod'] in i['mods'] and i['start'] >= recs[0]['t'] - 60]
        if not stopped and (now - last['t'] <= active_s or busy or waits):
            if busy:
                d['activity'], d['busy'] = ['%s %s', busy[-1]['tool'], busy[-1]['what']], busy[-1]['t0']
            elif now - last['t'] > active_s:
                d['activity'] = ['waiting for the simulation %s %s', waits[-1]['flow'], waits[-1]['target']]
            else:
                d['activity'] = ['%s %s', last['tool'] or 'started', last['what']]
            work.append(d)
        elif now - last['t'] <= ENDED_S:
            d['ended'] = 'ended' if stopped else 'no end recorded'
            over.append(d)
    return sorted(work, key=lambda d: -d['t']), sorted(over, key=lambda d: -d['t'])
