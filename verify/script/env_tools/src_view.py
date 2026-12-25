#!/usr/bin/env python3
"""src_view - source files as pages with their changes marked, linked from progress.py's page.

  Pages(verify, out).update({path: generated counterpart or None})   writes out/<path>.html

A page shows the file with line numbers (#L88 opens line 88) and marks what was added and
removed against the untouched generator output and against the last git commit; switches: plain
source, either comparison, changed parts only, previous / next change. Pages are made again only
when the file, its generated counterpart, its committed version or this script changed.
Only files below verify/ are shown. Python 3.6+, standard library only.
"""
import difflib
import html
import json
import os
import re
import subprocess

MAX_LINES = 20000
KEYWORDS = set('''module endmodule interface endinterface package endpackage class endclass function endfunction task endtask program endprogram
begin end if else case casez casex endcase for foreach while do repeat forever fork join join_any join_none return break continue initial always always_ff
always_comb always_latch assign extends virtual static local protected automatic pure extern import export typedef enum struct union packed parameter
localparam input output inout ref const logic bit byte int integer shortint longint real time string void event chandle reg wire signed unsigned rand randc
constraint solve before inside dist covergroup endgroup coverpoint cross bins illegal_bins ignore_bins sequence endsequence property endproperty assert assume
cover expect clocking endclocking modport generate endgenerate genvar posedge negedge edge iff disable wait new super this null default unique priority with'''.split())
TOKEN = re.compile(r'(?P<c>//.*|/\*.*?(?:\*/|$))|(?P<s>"(?:\\.|[^"\\])*"?)|(?P<m>`\w+)|(?P<w>[A-Za-z_$][\w$]*)')


def lines_of(text):
    return [l.rstrip().expandtabs(4) for l in text.splitlines()]


def paint(lines):
    """html of every line: comments, strings, macros and keywords marked"""
    out, inside = [], False

    def one(m):
        t = html.escape(m.group(0), quote=False)
        kind = m.lastgroup
        return t if kind == 'w' and m.group(0) not in KEYWORDS else '<u class="%s">%s</u>' % (kind, t)
    for line in lines:
        head = ''
        if inside:
            i = line.find('*/')
            if i < 0:
                out.append('<u class="c">%s</u>' % html.escape(line, quote=False))
                continue
            head, line, inside = '<u class="c">%s</u>' % html.escape(line[:i + 2], quote=False), line[i + 2:], False
        parts, pos = [], 0
        for m in TOKEN.finditer(line):
            parts += [html.escape(line[pos:m.start()], quote=False), one(m)]
            pos = m.end()
            if m.lastgroup == 'c' and m.group(0).startswith('/*') and not (m.group(0).endswith('*/') and len(m.group(0)) > 3):
                inside = True
        out.append(head + ''.join(parts) + html.escape(line[pos:], quote=False))
    return out


def compare(old, new):
    """(added line indexes of new, {index of new: old lines removed before it}, number removed)"""
    added, removed, count = set(), {}, 0
    for tag, i1, i2, j1, j2 in difflib.SequenceMatcher(None, old, new, autojunk=len(old) + len(new) > 8000).get_opcodes():
        if tag != 'equal':
            added.update(range(j1, j2))
            if i2 > i1:
                removed[j1] = old[i1:i2]
                count += i2 - i1
    return added, removed, count


class Pages:
    def __init__(self, verify, out):
        self.verify, self.out, self.repo = verify, out, os.path.dirname(verify)
        self.state = os.path.join(out, 'pages.json')
        self.info = {}                       # path -> {'key', 'page', 'gen': [added, removed] or None, 'git': the same, 'new' or None}

    def git(self, args, data=None):
        try:
            r = subprocess.run(['git', '-C', self.repo] + args, input=data, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, timeout=20)
            return r.stdout if r.returncode == 0 else None
        except (OSError, subprocess.SubprocessError):
            return None

    def committed(self):
        """{path below verify/: blob id} of the last commit; None without git or a commit"""
        # run from the repo root of the project, which may itself lie below the top of the git work tree
        raw = self.git(['ls-tree', '-r', '-z', 'HEAD', '--', os.path.basename(self.verify) + '/'])
        if not raw:
            return None
        out = {}
        for rec in raw.decode('utf-8', 'replace').split('\0'):
            m = re.match(r'^\d+ blob (\w+)\t[^/]+/(.*)$', rec, re.S)
            if m:
                out[m.group(2)] = m.group(1)
        return out

    def blobs(self, ids):
        raw, out, pos = self.git(['cat-file', '--batch'], ''.join(i + '\n' for i in ids).encode()) if ids else None, {}, 0
        while raw and pos < len(raw):
            end = raw.index(b'\n', pos)
            head = raw[pos:end].split()
            if len(head) != 3:               # "<id> missing"
                pos = end + 1
                continue
            size = int(head[2])
            out[head[0].decode()] = raw[end + 1:end + 1 + size].decode('utf-8', 'replace')
            pos = end + 2 + size
        return out

    def update(self, files):
        """files: {path below verify/ with '/': path of the generated counterpart or None}. -> self.info"""
        try:
            with open(self.state, encoding='utf-8') as f:
                known = json.load(f)
        except (OSError, ValueError):
            known = {}
        ids, todo, self.info = self.committed(), [], {}
        me = int(os.path.getmtime(os.path.abspath(__file__)))
        for path, base in sorted(files.items()):
            try:
                st = os.stat(os.path.join(self.verify, path))
                bst = os.stat(base) if base and os.path.isfile(base) else None
            except OSError:
                continue
            key = '%d|%d|%d|%s|%s' % (me, st.st_mtime * 1000, st.st_size, '%d %d' % (bst.st_mtime * 1000, bst.st_size) if bst else '-',
                                      '-' if ids is None else ids.get(path, 'new'))
            old = known.get(path)
            if old and old['key'] == key and os.path.isfile(os.path.join(self.out, old['page'])):
                self.info[path] = old
            else:
                todo.append((path, base if bst else None, key))
        texts = self.blobs(sorted(set(ids[p] for p, _, _ in todo if p in ids))) if ids else {}
        for path, base, key in todo:
            try:
                self.info[path] = self.write(path, base, key, ids, texts)
            except OSError:
                continue
        for path in set(known) - set(self.info):
            try:
                os.remove(os.path.join(self.out, known[path]['page']))
            except OSError:
                pass
        if self.info != known:
            self.save(self.state, json.dumps(self.info, indent=0, sort_keys=True))
        return self.info

    def write(self, path, base, key, ids, texts):
        with open(os.path.join(self.verify, path), encoding='utf-8', errors='replace') as f:
            cur = lines_of(f.read())
        cut, cur = max(0, len(cur) - MAX_LINES), cur[:MAX_LINES]
        rec = {'key': key, 'page': path + '.html', 'gen': None, 'git': None}
        diffs = {}
        if base:
            with open(base, encoding='utf-8', errors='replace') as f:
                diffs['g'] = compare(lines_of(f.read())[:MAX_LINES], cur)
        if ids is not None:
            if path not in ids:
                rec['git'] = 'new'
            elif ids[path] in texts:
                diffs['h'] = compare(lines_of(texts[ids[path]])[:MAX_LINES], cur)
        for k, name in (('g', 'gen'), ('h', 'git')):
            if k in diffs:
                rec[name] = [len(diffs[k][0]), diffs[k][2]]
        rows, code = [], paint(cur)
        for n in range(len(cur) + 1):
            for k in 'gh':
                for t in diffs[k][1].get(n, []) if k in diffs else []:
                    rows.append('<p class="d%s"><i></i><b>-</b><span>%s</span></p>' % (k, html.escape(t, quote=False)))
            if n < len(cur):
                cls = ' '.join('a' + k for k in 'gh' if k in diffs and n in diffs[k][0])
                rows.append('<p id="L%d"%s><i>%d</i><b></b><span>%s</span></p>' % (n + 1, ' class="%s"' % cls if cls else '', n + 1, code[n]))
        notes = []
        if not base:
            notes.append('no generated counterpart to compare with')
        if rec['git'] == 'new':
            notes.append('not in the last commit')
        elif ids is None:
            notes.append('no git history to compare with')
        if cut:
            notes.append('%d more lines are not shown' % cut)
        first = 'g' if rec['gen'] and any(rec['gen']) else 'h' if isinstance(rec['git'], list) and any(rec['git']) else ''
        buttons = '<button data-m="">Source</button>'
        for k, name, label in (('g', 'gen', 'Against the generated file'), ('h', 'git', 'Against the last commit')):
            if isinstance(rec[name], list):
                buttons += '<button data-m="%s">%s <em>+%d / -%d</em></button>' % (k, label, rec[name][0], rec[name][1])
        self.save(os.path.join(self.out, path + '.html'), PAGE % {
            'name': html.escape(os.path.basename(path)), 'path': html.escape('verify/' + path), 'note': html.escape(' - '.join(notes)),
            'buttons': buttons, 'first': first, 'rows': ''.join(rows), 'css': CSS, 'js': JS})
        return rec

    def save(self, path, body):
        os.makedirs(os.path.dirname(path), exist_ok=True)
        tmp = '%s.%d.tmp' % (path, os.getpid())
        with open(tmp, 'w', encoding='utf-8', newline='\n') as f:
            f.write(body)
        os.replace(tmp, path)


PAGE = '''<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>%(name)s</title>
<style>%(css)s</style></head><body data-first="%(first)s"><header><h1>%(name)s</h1><span>%(path)s</span><span>%(note)s</span>
<nav><div class="seg" id="modes">%(buttons)s</div><label><input type="checkbox" id="only"> Changed parts only</label>
<button id="prev">Previous change</button><button id="next">Next change</button><span id="at"></span></nav></header><main>%(rows)s</main><script>%(js)s</script></body></html>
'''
CSS = '''
:root{color-scheme:light;--page:#fff;--ink:#191919;--ink2:#666;--ring:rgba(11,11,11,.12);--wash:#f1f1f1;--add:#dcf5e0;--del:#fbe0e0;--addb:#0a7d1c;--delb:#b32020;--hit:#fff1c4;--com:#5f6b5f;--str:#8a4b08;--key:#1f4fa8;--mac:#7a2e9a}
@media (prefers-color-scheme:dark){:root{color-scheme:dark;--page:#141414;--ink:#ececec;--ink2:#9c9c9c;--ring:rgba(255,255,255,.14);--wash:#262626;--add:#15391c;--del:#4a1c1c;--addb:#6fd281;--delb:#f08a8a;--hit:#54460f;--com:#93a393;--str:#e0a86a;--key:#8ab6f5;--mac:#cf9ae6}}
*{box-sizing:border-box}body{margin:0;background:var(--page);color:var(--ink);font:14px/1.45 system-ui,-apple-system,"Segoe UI",sans-serif}
header{position:sticky;top:0;left:0;background:var(--page);border-bottom:1px solid var(--ring);padding:10px 16px;display:flex;flex-wrap:wrap;gap:4px 14px;align-items:baseline;z-index:1}
h1{font-size:16px;margin:0}header span{color:var(--ink2);font-size:12px}nav{display:flex;flex-wrap:wrap;gap:6px 10px;align-items:center;width:100%}
button{font:inherit;font-size:13px;color:var(--ink);background:none;border:1px solid var(--ring);border-radius:6px;padding:3px 10px;cursor:pointer}button:disabled{opacity:.4;cursor:default}
.seg{display:inline-flex;flex-wrap:wrap;gap:2px;background:var(--wash);border-radius:8px;padding:2px}.seg button{border:0;color:var(--ink2)}.seg button.on{background:var(--page);color:var(--ink);box-shadow:0 0 0 1px var(--ring)}
em{font-style:normal;color:var(--ink2)}label{font-size:13px}main{font:12.5px/1.5 ui-monospace,Consolas,monospace;padding:6px 0 60vh;overflow-x:auto}
p{margin:0;display:flex;white-space:pre;min-width:max-content;scroll-margin-top:45vh}p i{flex:none;width:56px;padding-right:10px;text-align:right;color:var(--ink2);font-style:normal;user-select:none}p b{flex:none;width:16px;font-weight:400;user-select:none}
p span{padding-right:16px}u{text-decoration:none}u.c{color:var(--com)}u.s{color:var(--str)}u.w{color:var(--key)}u.m{color:var(--mac)}
.dg,.dh{display:none}.g .dg,.h .dh{display:flex;background:var(--del)}.g .dg b,.h .dh b{color:var(--delb)}.g .ag,.h .ah{background:var(--add)}.g .ag b::before,.h .ah b::before{content:"+";color:var(--addb)}
p:target,p.now{background:var(--hit)!important}p.far{display:none!important}p.gap{border-top:1px dashed var(--ink2)}
'''
JS = '''
(function(){var B=document.body,M=document.querySelector('main'),ps=M.children,mode='',at=-1,$=function(i){return document.getElementById(i)};
function cls(p,c){return p.classList.contains(c)}
function hit(p){return mode&&(cls(p,'a'+mode)||cls(p,'d'+mode))}
function shown(p){return !(cls(p,'dg')||cls(p,'dh'))||(mode&&cls(p,'d'+mode))}
function blocks(){var o=[],last=false,i,h;for(i=0;i<ps.length;i++){if(!shown(ps[i]))continue;h=hit(ps[i]);if(h&&!last)o.push(ps[i]);last=h}return o}
function draw(){B.className=mode;var b=$('modes').children,i,j,only=$('only').checked&&mode,keep=[],v=[],n;for(i=0;i<b.length;i++)b[i].classList.toggle('on',b[i].getAttribute('data-m')==mode);
for(i=0;i<ps.length;i++){ps[i].classList.remove('far','gap','now');if(shown(ps[i]))v.push(ps[i])}
if(only){for(i=0;i<v.length;i++)if(hit(v[i]))for(j=Math.max(0,i-3);j<=Math.min(v.length-1,i+3);j++)keep[j]=1;
for(i=0;i<v.length;i++){if(!keep[i])v[i].classList.add('far');else if(i&&!keep[i-1])v[i].classList.add('gap')}}
at=-1;n=blocks().length;$('at').textContent=mode?n+(n==1?' change':' changes'):'';$('prev').disabled=$('next').disabled=!n;$('only').disabled=!mode}
function move(d){var o=blocks(),n=M.querySelector('.now');if(!o.length)return;at=at<0?(d>0?0:o.length-1):(at+d+o.length)%o.length;if(n)n.classList.remove('now');
o[at].classList.add('now');o[at].scrollIntoView();$('at').textContent=(at+1)+' of '+o.length+' changes'}
$('modes').onclick=function(ev){var b=ev.target;while(b&&b.tagName!='BUTTON')b=b.parentElement;if(b&&b.hasAttribute('data-m')){mode=b.getAttribute('data-m');draw()}};
$('only').onchange=draw;$('prev').onclick=function(){move(-1)};$('next').onclick=function(){move(1)};mode=B.getAttribute('data-first');draw();
function go(){var t=location.hash&&$(location.hash.slice(1));if(!t)return;if(cls(t,'far')){$('only').checked=false;draw()}t.scrollIntoView()}go();window.addEventListener('hashchange',go)})();
'''
