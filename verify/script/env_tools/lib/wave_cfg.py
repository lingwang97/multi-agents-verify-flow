#!/usr/bin/env python3
"""wave_cfg - viewer set-up files that open a waveform at the error, with the interface signals.

Used by progress.py for failed runs; it writes only the file it is asked for:

  write_gtkw(fst, out, mods, time)   GTKWave save file (3.x and 4.x) for an oEDA wave.fst
  write_rc(fsdb, out, ifaces, time)  Verdi / nWave signal file for a VCS novas.fsdb

The interface instance of module <mod> is <mod>_pif in every generated top. For the
FST the signal names, widths and the time unit are read from the file itself
(hierarchy block); an FSDB is a closed format, so there the names come from the
interface source and the top is taken as tb_top with the precision of its `timescale.
Python 3.6+, standard library only.
"""
import os
import re
import struct
import zlib

UNITS = {'s': 0, 'ms': -3, 'us': -6, 'ns': -9, 'ps': -12, 'fs': -15}
FST_HEADER, FST_HIER_GZ, FST_HIER_LZ4, FST_HIER_LZ4DUO = 0, 4, 6, 7
FST_ATTR_BEGIN, FST_ATTR_END, FST_SCOPE, FST_UPSCOPE = 252, 253, 254, 255
FST_NOT_SHOWN = (2, 4, 18, 19, 21)         # parameter, real parameter, port, sparse array, string
MAX_HIER = 64 * 1024 * 1024
MAX_SIGNALS = 200
TB_SWITCHES = ('checks_enable', 'coverage_enable', 'report_id')     # of every generated interface
BEFORE_S, AFTER_S = 0.8e-6, 0.2e-6         # part of the time axis shown around the error


def ticks(text, exponent):
    """A time as UVM prints it ("18450.000ns", "18450" = already in units of the file) -> units of 10**exponent s"""
    m = re.match(r'^([\d.]+)\s*(s|ms|us|ns|ps|fs)?$', (text or '').strip())
    if not m:
        return None
    try:
        val = float(m.group(1))
    except ValueError:
        return None
    return int(round(val * 10.0 ** (UNITS[m.group(2)] - exponent) if m.group(2) else val))


# ------------------------------------------------------------------ FST
def lz4_block(src, size):
    """One raw LZ4 block"""
    out, i, n = bytearray(), 0, len(src)
    while i < n:
        token = src[i]
        i += 1
        count = token >> 4
        if count == 15:
            while True:
                b = src[i]
                i += 1
                count += b
                if b != 255:
                    break
        out += src[i:i + count]
        i += count
        if i >= n:
            break
        off = src[i] | src[i + 1] << 8
        i += 2
        count = token & 15
        if count == 15:
            while True:
                b = src[i]
                i += 1
                count += b
                if b != 255:
                    break
        count += 4
        pos = len(out) - off
        if off == 0 or pos < 0 or len(out) + count > size:
            raise ValueError('damaged LZ4 block')
        while count > 0:                    # the match may overlap its own output
            part = out[pos:pos + count]
            out += part
            pos += len(part)
            count -= len(part)
    if len(out) != size:
        raise ValueError('damaged LZ4 block')
    return bytes(out)


def fst_read(path):
    """(time unit exponent, end time, hierarchy bytes) of a closed FST file; ValueError otherwise"""
    exponent, end, hier = None, 0, None
    total = os.path.getsize(path)
    with open(path, 'rb') as f:
        pos = 0
        while pos + 9 <= total:
            f.seek(pos)
            kind, length = struct.unpack('>BQ', f.read(9))
            if length < 8 or pos + 1 + length > total:
                break                       # still being written, or damaged
            if kind == FST_HEADER:
                head = f.read(65)
                if len(head) == 65:
                    end, exponent = struct.unpack('>Q', head[8:16])[0], struct.unpack('b', head[64:65])[0]
            elif kind in (FST_HIER_GZ, FST_HIER_LZ4, FST_HIER_LZ4DUO):
                size = struct.unpack('>Q', f.read(8))[0]
                if size > MAX_HIER or length > MAX_HIER:
                    raise ValueError('hierarchy too large')
                if kind == FST_HIER_LZ4DUO:
                    once = struct.unpack('>Q', f.read(8))[0]
                    if once > MAX_HIER:
                        raise ValueError('hierarchy too large')
                    hier = lz4_block(lz4_block(f.read(length - 24), once), size)
                else:
                    data = f.read(length - 16)
                    hier = lz4_block(data, size) if kind == FST_HIER_LZ4 else zlib.decompressobj(47).decompress(data, MAX_HIER)
            pos += 1 + length
    if exponent is None or hier is None:
        raise ValueError('no closed FST file')
    return exponent, end, hier


def fst_signals(hier):
    """[(scope path tuple, signal name with its range, width)] in declaration order"""
    out, scope, i, n = [], [], 0, len(hier)

    def text(i):
        j = hier.index(b'\0', i)
        return hier[i:j].decode('utf-8', 'replace'), j + 1

    def varint(i):
        val, shift = 0, 0
        while True:
            b = hier[i]
            i += 1
            val |= (b & 127) << shift
            if b < 128:
                return val, i
            shift += 7
    while i < n:
        tag = hier[i]
        i += 1
        if tag == FST_SCOPE:
            name, i = text(i + 1)
            _, i = text(i)
            scope.append(name)
        elif tag == FST_UPSCOPE:
            scope = scope[:-1]
        elif tag == FST_ATTR_BEGIN:
            _, i = text(i + 2)
            _, i = varint(i)
        elif tag != FST_ATTR_END:           # a variable; the tag is its type
            name, i = text(i + 1)
            width, i = varint(i)
            _, i = varint(i)
            if tag not in FST_NOT_SHOWN:
                out.append((tuple(scope), re.sub(r'\s+(?=\[)', '', name.strip()), width))
    return out


def clocks_first(signals, name):
    return sorted(signals, key=lambda s: 0 if re.match(r'^\w*(clk|clock)\w*$', name(s), re.I) else 1 if re.match(r'^\w*(rst|reset)\w*$', name(s), re.I) else 2)


def write_gtkw(fst, out, mods, time):
    """GTKWave save file: the signals of the <mod>_pif interfaces, marker at the error (else at the end). -> signals written"""
    exponent, end, hier = fst_read(fst)
    every = fst_signals(hier)
    at = ticks(time, exponent)
    at = end if at is None else min(at, end)
    unit = exponent // 3 * 3                # GTKWave counts in s, ms, us, ns, ps, fs: a 10ps file in ps
    at *= 10 ** (exponent - unit)
    body, count = [], 0
    for mod in mods:
        found = [s for s in every if s[0] and s[0][-1] == mod + '_pif' and s[1] not in TB_SWITCHES]
        if not found:
            continue
        body += ['@200', '-%s_pif' % mod]
        for scope, name, width in clocks_first(found, lambda s: s[1])[:MAX_SIGNALS]:
            body += ['@28' if width == 1 else '@22', '.'.join(scope + (name,))]
            count += 1
    if not count:
        return 0
    second = 10.0 ** -unit
    zoom, per_frame = 0.0, second * (BEFORE_S + AFTER_S) / 5
    while per_frame > 1:                    # GTKWave: a frame of 200 pixels = 2 ** -zoom units
        zoom, per_frame = zoom - 1, per_frame / 2
    head = ['[*] written by progress.py - rewritten when the waveform changes', '[dumpfile] "%s"' % os.path.abspath(fst).replace('\\', '/'),
            '[timestart] %d' % max(0, int(at - second * BEFORE_S)), '[size] 1500 800', '[pos] -1 -1',
            '*%f %d%s' % (zoom, at, ' -1' * 26)]
    save(out, head + body)
    return count


# ------------------------------------------------------------------ Verdi
def interface_signals(source):
    """[(name, '[31:0]' or '')] declared in an interface body (outside blocks, tasks, functions, clocking)"""
    s = re.sub(r'/\*.*?\*/', ' ', source, flags=re.S)
    s = re.sub(r'//[^\n]*|^\s*`(?:include|ifn?def|else|endif|elsif|undef)\b[^\n]*', ' ', s, flags=re.M)
    consts = {m.group(1): m.group(2) for m in re.finditer(r'^\s*`define\s+(\w+)\s+(\d+)\s*$', s, re.M)}
    consts.update({m.group(1): m.group(2) for m in re.finditer(r'\b(?:parameter|localparam)\b[^;=]*?(\w+)\s*=\s*(\d+)', s)})
    s = re.sub(r'\bmodport\b[^;]*;', ' ', s)
    s = re.sub(r'[(,]\s*(?:input|output|inout|ref)\s+(?:var\s+)?(?=(\w+))', lambda m: '; ' if m.group(1) in ('logic', 'bit', 'wire', 'reg', 'tri') else '; logic ', s)
    s = re.sub(r'(?<!assert )(?<!assume )(?<!cover )\b(function|task|clocking|property|sequence|covergroup|class)\b.*?\bend(function|task|clocking|property|sequence|group|class)\b', ' ', s, flags=re.S)
    s = re.sub(r'\b(initial|always\w*)\b.*?(?=\b(?:initial|always\w*|endinterface|logic|bit|wire|reg|modport)\b)', ' ', s, flags=re.S)

    def bound(expr):
        expr = re.sub(r'`?([A-Za-z_]\w*)', lambda m: consts.get(m.group(1), '?'), expr).replace(' ', '')
        m = re.match(r'^(\d+)(?:([-+*])(\d+))?$', expr)
        if not m:
            return None
        a, b = int(m.group(1)), int(m.group(3) or 0)
        return {None: a, '-': a - b, '+': a + b, '*': a * b}[m.group(2)]
    out = []
    for m in re.finditer(r'\b(?:logic|bit|wire|reg|tri)\b\s*(?:logic\b|signed\b|unsigned\b)?\s*((?:\[[^\]]*\]\s*)*)([A-Za-z_][^;()]*)[;)]', s):
        dims = re.findall(r'\[([^\]:]*):([^\]]*)\]', m.group(1))
        rng = ''
        if len(dims) == 1:
            hi, lo = bound(dims[0][0]), bound(dims[0][1])
            rng = '[%d:%d]' % (hi, lo) if hi is not None and lo is not None else ''
        for name in m.group(2).split(','):
            name = name.split('=')[0].strip()
            if re.match(r'^\w+$', name) and name not in TB_SWITCHES:
                out.append((name, rng))
    return out


def precision(sources):
    """Finest `timescale precision of the sources (the time unit of the FSDB)"""
    found = re.findall(r'`timescale\s+1\d*\s*\w+\s*/\s*(1|10|100)\s*(s|ms|us|ns|ps|fs)\b', '\n'.join(sources))
    return min([UNITS[u] + len(n) - 1 for n, u in found] or [-12])


def write_rc(fsdb, out, ifaces, time, tops=()):
    """nWave signal file: signals of the interfaces {mod: source text}, cursor at the error. -> signals written"""
    exponent = precision(tops)
    at = ticks(time, exponent)
    body, count = [], 0
    for mod, source in ifaces:
        found = clocks_first(interface_signals(source), lambda s: s[0])[:MAX_SIGNALS]
        if found:
            body.append('addGroup "%s_pif"' % mod)
        for name, rng in found:
            body.append('addSignal -h 15 %s/tb_top/%s_pif/%s%s' % ('-UNSIGNED -HEX ' if rng else '', mod, name, rng))
            count += 1
    if not count:
        return 0
    path = os.path.abspath(fsdb).replace('\\', '/')
    second = 10.0 ** -exponent
    view = [] if at is None else ['zoom %f %f' % (max(0.0, at - second * BEFORE_S), at + second * AFTER_S), 'cursor %f' % at, 'marker 0.000000']
    save(out, ['Magic 271485', 'Revision 1.0', '', '; written by progress.py - rewritten when the waveform changes',
               'openDirFile -d / "" "%s"' % path, 'signalSpacing 5'] + view + ['activeDirFile "" "%s"' % path] + body)
    return count


def save(out, lines):
    os.makedirs(os.path.dirname(out), exist_ok=True)
    tmp = '%s.tmp%d' % (out, os.getpid())
    with open(tmp, 'w', encoding='utf-8', newline='\n') as f:
        f.write('\n'.join(lines) + '\n')
    os.replace(tmp, out)
