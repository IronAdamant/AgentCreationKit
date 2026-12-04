"""Add records to a plugin without xEdit: overrides of a master's records, and new records.

    from ack.plugin import Plugin
    from ack.plugin.edit import override
    fo4 = Plugin.load(data / 'Fallout4.esm')
    mod = Plugin.load(data / 'MyMod.esp')
    r = override(mod, fo4, 'Player_Default_MT')     # a copy of the master's record, now in MyMod.esp
    ... change r's subrecords (r.set('SPED', ...)) ...
    mod.save(data / 'MyMod.esp')

What it keeps right, each from a hand-made override that got it wrong:
- The record goes into its top group, which is made if the plugin has none, in the master's group order.
- The file header's record count (HEDR) goes up by every record and group added. It is adjusted, not recounted:
  Bethesda's own masters do not equal their records plus groups (Fallout4.esm counts 80,196 more).
- Form IDs inside a record point at files by their position in the master list. A copy is only correct when the
  master's files sit at the same positions in the plugin's master list (Fallout4.esm first, then the DLC in the
  master's own order); otherwise every reference inside it would point at the wrong file, so override() refuses
  and says to use xEdit (build.pas `override`), which renumbers them.
- Only records that sit directly in a top group: not placed references, navmeshes, cells, worldspaces or
  dialogue (they live in nested groups; use xEdit).
"""
from __future__ import annotations

import struct

from . import dump
from .records import Group, Plugin, Record

NESTED = {'CELL', 'WRLD', 'DIAL', 'INFO', 'REFR', 'ACHR', 'PGRE', 'PMIS', 'PARW', 'PBAR', 'PBEA', 'PCON', 'PFLA',
          'PHZD', 'NAVM', 'LAND', 'NAVI'}


class EditError(Exception):
    pass


def find(p: Plugin, what: str | int) -> Record:
    """A record by editor ID (case-insensitive) or form ID (an int, or hex as stored in the file)."""
    try:
        return dump.find(p, f'{what:08X}' if isinstance(what, int) else what)
    except KeyError as e:
        raise EditError(e.args[0]) from None


def _count(p: Plugin, delta: int) -> None:
    hedr = p.header.get('HEDR')
    version, count, next_id = struct.unpack('<fiI', hedr.data[:12])
    p.header.set('HEDR', struct.pack('<fiI', version, count + delta, next_id) + hedr.data[12:])


def _top_group(p: Plugin, sig: str, order_from: Plugin | None = None) -> tuple[Group, int]:
    """The plugin's top group for sig, made if missing (placed by order_from's group order); and groups made."""
    g = p.top_group(sig)
    if g is not None:
        return g, 0
    tail = bytes(8)
    order = []
    if order_from is not None:
        order = [x.label_sig for x in order_from.groups]
        src = order_from.top_group(sig)
        if src is not None:
            tail = src.tail
    g = Group(sig.encode('latin1'), 0, tail, [])
    pos = len(p.groups)
    if sig in order:
        later = set(order[order.index(sig) + 1:])
        pos = next((i for i, x in enumerate(p.groups) if x.label_sig in later), len(p.groups))
    p.groups.insert(pos, g)
    return g, 1


def add(p: Plugin, record: Record, order_from: Plugin | None = None) -> Record:
    """Put a record into the plugin's top group for its type (made if missing) and count it in the header."""
    if record.sig in NESTED:
        raise EditError(f'{record.sig} records live in nested groups: use xEdit for them')
    if p.by_formid(record.formid) is not None:
        raise EditError(f'{p.name} already has {record.formid:08X}')
    g, made = _top_group(p, record.sig, order_from)
    g.children.append(record)
    _count(p, 1 + made)
    return record


def _direct(master: Plugin, rec: Record) -> bool:
    g = master.top_group(rec.sig)
    return g is not None and any(c is rec for c in g.children)


def override(p: Plugin, master: Plugin, what: str | int, replace: bool = False) -> Record:
    """Copy a master's record into p as an override and return the copy (p's existing override if it has one,
    unless replace). The master is the file the record comes from (Fallout4.esm, a DLC, another mod)."""
    rec = find(master, what)
    if rec.sig in NESTED or not _direct(master, rec):
        raise EditError(f'{rec!r} is not directly in a top group (placed references, cells, navmeshes, dialogue): '
                        'use xEdit (build.pas override)')
    files = master.masters + [master.name]
    owner = master.owner_of(rec.formid)
    if owner == p.name or p.name.lower() == master.name.lower():
        raise EditError(f'{rec!r} belongs to {p.name} itself')
    lower = [m.lower() for m in p.masters]
    if owner.lower() not in lower:
        raise EditError(f'{owner} is not a master of {p.name}: add it first (xEdit build.pas `master`, which '
                        'renumbers the plugin\'s own records)')
    if lower[:len(files)] != [f.lower() for f in files]:
        raise EditError(f'{p.name} lists its masters as {p.masters}; a byte copy from {master.name} needs '
                        f'{files} first, in that order, or the form IDs inside the record would point at the wrong '
                        'files. Use xEdit (build.pas override), which renumbers them')
    existing = p.by_formid(rec.formid)
    if existing is not None:
        if not replace:
            return existing
        _remove(p, existing)
    return add(p, rec.copy(), master)


def _remove(p: Plugin, rec: Record) -> None:
    g = p.top_group(rec.sig)
    g.children[:] = [c for c in g.children if c is not rec]
    _count(p, -1)


def new_record(p: Plugin, sig: str, edid: str, form_version: int | None = None) -> Record:
    """A new, empty record of the plugin's own (only an EDID), with the next free form ID from the header."""
    if p.by_edid(edid) is not None:
        raise EditError(f'{p.name} already has a record {edid!r}')
    hedr = p.header.get('HEDR')
    version, count, next_id = struct.unpack('<fiI', hedr.data[:12])
    own = len(p.masters) << 24
    used = {r.formid for r in p.records()}
    obj = max(next_id & 0xFFFFFF, 0x800)
    while own | obj in used:
        obj += 1
    if form_version is None:
        versions = [r.version for r in p.records()]
        form_version = max(set(versions), key=versions.count) if versions else 131
    r = Record(sig, 0, own | obj, 0, form_version, 0, b'')
    r.set('EDID', edid.encode('cp1252') + b'\0')
    hedr = p.header.get('HEDR')
    p.header.set('HEDR', hedr.data[:8] + struct.pack('<I', obj + 1) + hedr.data[12:])
    return add(p, r)
