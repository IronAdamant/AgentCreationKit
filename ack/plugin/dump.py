"""Print one record of a plugin, its subrecords decoded where ack knows them (the rest as hex).

    python -m ack plugin dump "My Mod.esp" MyRef01          # by editor ID
    python -m ack plugin dump "My Mod.esp" 0x01000F2A       # or by form ID, as stored in the file

Form IDs print as stored (the top byte is the master's index in the record's file), with the owning file's name.
"""
from __future__ import annotations

import math
import struct

from .records import Plugin, Record, Subrecord

ZSTRINGS = {'EDID', 'FULL', 'DESC', 'MODL', 'MOD2', 'MOD3', 'MOD4', 'ICON', 'MICO',
            'TX00', 'TX01', 'TX02', 'TX03', 'TX04', 'TX05', 'TX06', 'TX07'}
# subrecords that are one form ID: in any record, and per record type
FORMIDS_ANY = {'XOWN', 'XEZN', 'XLCN', 'XLRL', 'XEMI', 'XMBR', 'LTMP', 'XCAS', 'XCIM', 'XCMO', 'XCWT'}
FORMIDS = {'ACHR': {'NAME'}, 'FLST': {'LNAM'}, 'REFR': {'NAME', 'XLRT'}, 'NPC_': {'CNAM', 'TPLT', 'VTCK', 'RNAM'}}
REFS = ('REFR', 'ACHR', 'PGRE', 'PMIS', 'PHZD', 'PARW', 'PBAR', 'PBEA', 'PCON', 'PFLA')


def find(plugin: Plugin, what: str) -> Record:
    """By editor ID (case-insensitive) or by form ID (hex, as stored)."""
    try:
        fid = int(what, 16)
    except ValueError:
        fid = None
    if fid is not None:
        r = plugin.by_formid(fid)
        if r:
            return r
    r = plugin.by_edid(what)
    if r is None:
        for rec in plugin.records():
            if rec.edid.lower() == what.lower():
                return rec
        raise KeyError(f'{plugin.name}: no record {what!r}')
    return r


def _fid(plugin: Plugin, fid: int) -> str:
    if fid == 0:
        return 'none (00000000)'
    return f'{fid:08X} ({plugin.owner_of(fid)})'


def _edid_of(plugin: Plugin, fid: int) -> str:
    r = plugin.by_formid(fid) if fid else None
    return f' {r.edid}' if r is not None and r.edid else ''


def _hex(b: bytes, limit: int = 48) -> str:
    h = b[:limit].hex(' ')
    return h + (f' ... ({len(b)} bytes)' if len(b) > limit else '')


def _vmad(b: bytes) -> str:
    """The scripts attached (names only: properties need the full VMAD decoder, which xEdit has)."""
    try:
        version, objfmt, count = struct.unpack_from('<hhH', b, 0)
        p, names = 6, []
        for _ in range(count):
            n, = struct.unpack_from('<H', b, p); p += 2
            names.append(b[p:p + n].decode('latin1')); p += n
            p += 1                                                    # status
            nprops, = struct.unpack_from('<H', b, p); p += 2
            names[-1] += f' ({nprops} properties)'
            for _ in range(nprops):                                   # skip each property
                n, = struct.unpack_from('<H', b, p); p += 2 + n
                ptype = b[p]; p += 2                                   # type, status
                p = _skip_value(b, p, ptype)
        return f'version {version}, {count} script(s): ' + ', '.join(names)
    except (struct.error, IndexError, ValueError):
        return f'{len(b)} bytes (scripts attached; decode it with xEdit)'


def _skip_value(b: bytes, p: int, t: int) -> int:
    sizes = {1: 8, 3: 4, 4: 4, 5: 1}
    if t in sizes:
        return p + sizes[t]
    if t == 2:
        n, = struct.unpack_from('<H', b, p)
        return p + 2 + n
    if t == 6:  # struct
        n, = struct.unpack_from('<I', b, p); p += 4
        for _ in range(n):
            k, = struct.unpack_from('<H', b, p); p += 2 + k
            ft = b[p]; p += 2
            p = _skip_value(b, p, ft)
        return p
    if t in (11, 12, 13, 14, 15, 17):  # arrays of object, string, int, float, bool, struct
        n, = struct.unpack_from('<I', b, p); p += 4
        for _ in range(n):
            p = _skip_value(b, p, t - 10 if t != 17 else 6)
        return p
    if t == 7:  # var: one value of a type given first
        return _skip_value(b, p + 1, b[p])
    if t == 0:
        return p
    raise ValueError(f'property type {t}')


def describe(plugin: Plugin, rec: Record, sub: Subrecord) -> str:
    sig, d = sub.sig, sub.data
    try:
        if sig == 'VMAD':
            return _vmad(d)
        if sig in ZSTRINGS or (sig in ('SNAM', 'CNAM', 'NNAM', 'MNAM') and rec.sig == 'TES4'):
            if plugin.is_localized and sig in ('FULL', 'DESC') and len(d) == 4:
                return f'localized string id {struct.unpack("<I", d)[0]}'
            return repr(sub.zstring)
        if rec.sig == 'TES4' and sig == 'HEDR':
            v, n, nxt = struct.unpack('<fII', d)
            return f'version {v:g}, {n} records, next object id {nxt:#x}'
        if rec.sig == 'TES4' and sig == 'MAST':
            return repr(sub.zstring)
        if sig == 'DATA' and rec.sig in REFS and len(d) == 24:
            x, y, z, rx, ry, rz = struct.unpack('<6f', d)
            return (f'position ({x:g}, {y:g}, {z:g}), rotation ({math.degrees(rx):g}, {math.degrees(ry):g}, '
                    f'{math.degrees(rz):g}) degrees')
        if sig == 'XSCL' and len(d) == 4:
            return f'scale {struct.unpack("<f", d)[0]:g}'
        if sig == 'OBND' and len(d) == 12:
            a = struct.unpack('<6h', d)
            return f'bounds ({a[0]}, {a[1]}, {a[2]})..({a[3]}, {a[4]}, {a[5]})'
        if rec.sig == 'FACT' and sig == 'XNAM' and len(d) == 12:
            fid, mod, combat = struct.unpack('<IiI', d)
            kind = {0: 'neutral', 1: 'enemy', 2: 'ally', 3: 'friend'}.get(combat, combat)
            return f'relation to {_fid(plugin, fid)}{_edid_of(plugin, fid)}: {kind} (modifier {mod})'
        if sig == 'XLKR' and len(d) == 8:
            kw, ref = struct.unpack('<II', d)
            return f'linked ref {_fid(plugin, ref)}{_edid_of(plugin, ref)}, keyword {_fid(plugin, kw)}'
        if sig == 'XESP' and len(d) >= 8:
            ref, flags = struct.unpack_from('<II', d)
            return f'enable parent {_fid(plugin, ref)}{_edid_of(plugin, ref)}' + (' (opposite)' if flags & 1 else '')
        if sig == 'KWDA' and len(d) % 4 == 0:
            fids = struct.unpack(f'<{len(d) // 4}I', d)
            return 'keywords ' + ', '.join(_fid(plugin, f) + _edid_of(plugin, f) for f in fids)
        if len(d) == 4 and (sig in FORMIDS_ANY or sig in FORMIDS.get(rec.sig, ())):
            fid, = struct.unpack('<I', d)
            return f'{_fid(plugin, fid)}{_edid_of(plugin, fid)}'
        if sig == 'XCLC' and len(d) >= 8:
            x, y = struct.unpack_from('<ii', d)
            return f'grid ({x}, {y})'
    except (struct.error, ValueError):
        pass
    return _hex(d)


def dump(plugin: Plugin, rec: Record) -> str:
    flags = f'{rec.flags:#x}'
    lines = [f'{rec.sig} {rec.formid:08X} {rec.edid!r} in {plugin.name} (owner {plugin.owner_of(rec.formid)}), '
             f'flags {flags}' + (' compressed' if rec.compressed else '')]
    for sub in rec.subrecords:
        lines.append(f'  {sub.sig} {describe(plugin, rec, sub)}')
    return '\n'.join(lines)
