#!/usr/bin/env python3
"""struct_links - the source line behind an entry of the structure check (envdiag.py facts and items).

Used by progress.py. An entry names instances, types and connections, not files, so the line is looked
up again in the sources: the class an instance path leads to, and in it the declaration, creation,
connection or config_db access. A part that is gone from the code leads to the class it was in; an entry
nothing is found for gets no link. Python 3.6+, standard library.
"""
import re

CLASS = re.compile(r'^[ \t]*(?:virtual\s+)?class\s+(\w+)', re.M)
CREATE = re.compile(r'\b(\w+)\s*(?:\[[^\]]*\])?\s*=\s*(\w+)\s*(?:#\([^)]*\))?::type_id::create\b')


class Sources:
    """files: {path below verify/: text}"""
    def __init__(self, files):
        self.files, self.classes, self.types = files, {}, {}
        for path, text in sorted(files.items()):
            hits = list(CLASS.finditer(text))
            for n, m in enumerate(hits):
                self.classes.setdefault(m.group(1), (path, m.start(1), hits[n + 1].start() if n + 1 < len(hits) else len(text)))
            for m in CREATE.finditer(text):
                self.types.setdefault(m.group(1), []).append(m.group(2))

    def at(self, path, pos):
        return path, self.files[path].count('\n', 0, pos) + 1

    def of_class(self, name):
        return self.at(*self.classes[name][:2]) if name in self.classes else None

    def class_of(self, inst_path):
        """Class of the last instance of a dotted path; when that part is gone from the code, of the part it was in"""
        for inst in reversed(inst_path.split('.')):
            for t in self.types.get(inst, []):
                if t in self.classes:
                    return t
        return None

    def find(self, cls, *patterns):
        """First match inside a class, else the class itself"""
        if cls not in self.classes:
            return None
        path, start, end = self.classes[cls]
        for p in patterns:
            m = re.compile(p).search(self.files[path], start, end)
            if m:
                return self.at(path, m.start())
        return self.of_class(cls)

    def anywhere(self, *patterns):
        for p in patterns:
            for path, text in sorted(self.files.items()):
                m = re.search(p, text)
                if m:
                    return self.at(path, m.start())
        return None


def locate(entry, src, mod):
    """(path below verify/, line) of an entry, or None"""
    q, body = re.escape, re.sub(r'(?:\s+\(active only\))?(?:\s+\[(?:planned|accepted)[^\]]*\])?\s*$', '', entry)
    m = re.match(r'^(?:uvc \w+|\w+): (comp|create) (?:(\S+)\.)?(\w+) : (\w+)$', body)
    if m:
        make = r'\b%s\s*(?:\[[^\]]*\])?\s*=\s*%s\b' % (q(m.group(3)), q(m.group(4)))
        return (src.find(src.class_of(m.group(2)), make) if m.group(2) else src.anywhere(make)) or src.of_class(m.group(4))
    m = re.match(r'^(?:uvc \w+|\w+): connect (\S+): (\S+) -> (\S+)', body)
    if m:
        this = r'(?:this\.)?'
        return src.find(src.class_of(m.group(1)), r'\b%s%s\s*\.\s*connect\s*\(\s*%s%s\s*\)' % (this, q(m.group(2)), this, q(m.group(3)))) or \
            src.anywhere(r'\b%s\s*\.\s*connect\s*\(\s*%s%s\s*\)' % (q(m.group(2)), this, q(m.group(3))))
    m = re.match(r'^(?:uvc \w+|\w+): cfg_get (\S+) (\w+)$', body)
    if m:
        return src.find(src.class_of(m.group(1)), r'config_db\s*#\s*\((?:[^()]|\([^()]*\))*\)\s*::\s*get\s*\([^)]*"%s"' % q(m.group(2)))
    m = re.match(r'^(?:uvc \w+|\w+): port (\S+)\.(\w+) (\w+)', body)
    if m:
        return src.find(src.class_of(m.group(1)), r'\b%s\b[^;]*\b%s\s*[;,=\[]' % (q(m.group(3)), q(m.group(2))), r'\b%s\s*[;,=]' % q(m.group(2)))
    m = re.match(r'^(?:uvc \w+|\w+): alias (\S+): (\S+) = (\S+)$', body)
    if m:
        return src.find(src.class_of(m.group(1)), r'\b%s\s*=\s*%s\b' % (q(m.group(2)), q(m.group(3))))
    m = re.match(r'^(?:uvc \w+|\w+): (?:adapter|vseqr) (\w+)$', body)
    if m:
        return src.of_class(m.group(1))
    m = re.match(r'^\w+: (\w+)(?: \w+)?: ', body)      # an item in words: "P2: driver: at least one idle cycle ..."
    if m:
        for name in ('%s_%s' % (mod, m.group(1)), 'top_' + m.group(1)):
            if name in src.classes:
                return src.of_class(name)
    return None
