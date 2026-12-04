"""0.4: overrides without xEdit (ack.plugin.edit), base-game records in plugin check, ack xbox, ack release.
Small plugins and archives built in memory or in a temp folder: no game files needed."""
import json
import struct
import tempfile
import unittest
from pathlib import Path

from ack import config, games, release, xbox
from ack.plugin.check import check
from ack.plugin.edit import EditError, add, new_record, override
from ack.plugin.records import Group, Plugin, Record, Subrecord

FO4 = games.GAMES['fo4']


def record(sig, formid, subs, flags=0):
    return Record(sig, flags, formid, 0, 131, 0, b''.join(s.to_bytes() for s in subs))


def make(name, masters, records):
    """A plugin whose HEDR count is right (records + groups), as the CK and xEdit write it."""
    by_sig = {}
    for r in records:
        by_sig.setdefault(r.sig, []).append(r)
    subs = [Subrecord('HEDR', struct.pack('<fiI', 1.0, len(records) + len(by_sig), 0x801))]
    for m in masters:
        subs += [Subrecord('MAST', m.encode() + b'\0'), Subrecord('DATA', bytes(8))]
    groups = [Group(sig.encode(), 0, bytes(8), rs) for sig, rs in by_sig.items()]
    return Plugin(record('TES4', 0, subs), groups, name)


def kywd(fid, edid, full=None):
    subs = [Subrecord('EDID', edid.encode() + b'\0')]
    if full:
        subs.append(Subrecord('FULL', full.encode() + b'\0'))
    return record('KYWD', fid, subs)


def hedr_count(p):
    return struct.unpack('<fiI', p.header.get('HEDR').data[:12])[1]


def counted(p):
    def groups(nodes):
        return sum(1 + groups(c.children) for c in nodes if isinstance(c, Group))
    return sum(1 for _ in p.records()) + groups(p.groups)


class EditTest(unittest.TestCase):
    def setUp(self):
        self.fo4 = make('Fallout4.esm', [], [
            record('GMST', 0x10, [Subrecord('EDID', b'fX\0')]),
            kywd(0x1E32C8, 'ap_Legendary', 'Legendary'),
            record('MOVT', 0xA02B9, [Subrecord('EDID', b'Player_Default_MT\0'), Subrecord('SPED', bytes(112))])])
        self.mod = make('Mod.esp', ['Fallout4.esm'], [kywd(0x01000800, 'MyKeyword')])

    def test_override_copies_and_counts(self):
        r = override(self.mod, self.fo4, 'Player_Default_MT')
        self.assertEqual(r.formid, 0xA02B9)
        self.assertEqual(r.data(), self.fo4.by_formid(0xA02B9).data())
        self.assertIsNot(r, self.fo4.by_formid(0xA02B9))
        self.assertEqual(hedr_count(self.mod), counted(self.mod))
        # the new MOVT group goes where the master has it: after KYWD (the mod has no GMST group)
        self.assertEqual([g.label_sig for g in self.mod.groups], ['KYWD', 'MOVT'])
        override(self.mod, self.fo4, 'ap_Legendary')
        self.assertEqual([g.label_sig for g in self.mod.groups], ['KYWD', 'MOVT'])
        self.assertEqual(hedr_count(self.mod), counted(self.mod))
        # survives a save and load
        with tempfile.TemporaryDirectory() as d:
            self.mod.save(Path(d) / 'Mod.esp')
            back = Plugin.load(Path(d) / 'Mod.esp')
        self.assertEqual(back.by_edid('Player_Default_MT').data(), r.data())

    def test_override_again_returns_the_existing_one(self):
        r = override(self.mod, self.fo4, 'ap_Legendary')
        r.set('FULL', b'Changed\0')
        self.assertIs(override(self.mod, self.fo4, 'ap_Legendary'), r)
        fresh = override(self.mod, self.fo4, 'ap_Legendary', replace=True)
        self.assertEqual(fresh.get('FULL').data, b'Legendary\0')
        self.assertEqual(hedr_count(self.mod), counted(self.mod))

    def test_refusals(self):
        coast = make('DLCCoast.esm', ['Fallout4.esm'], [kywd(0x01000800, 'DLC03Keyword')])
        # in the mod DLCCoast is file 02, in its own file 01: a byte copy would point at the wrong files
        mod = make('Mod.esp', ['Fallout4.esm', 'DLCRobot.esm', 'DLCCoast.esm'], [])
        with self.assertRaisesRegex(EditError, 'wrong'):
            override(mod, coast, 'DLC03Keyword')
        with self.assertRaisesRegex(EditError, 'not a master'):
            override(make('Other.esp', [], []), self.fo4, 'ap_Legendary')
        with self.assertRaisesRegex(EditError, 'no record'):
            override(self.mod, self.fo4, 'NoSuchThing')
        with self.assertRaises(EditError):
            add(self.mod, record('REFR', 0x01000900, []))

    def test_new_record(self):
        r = new_record(self.mod, 'GLOB', 'MyGlobal')
        self.assertEqual(r.formid, 0x01000801)
        self.assertEqual(struct.unpack('<fiI', self.mod.header.get('HEDR').data[:12])[2], 0x802)
        self.assertEqual(hedr_count(self.mod), counted(self.mod))
        with self.assertRaises(EditError):
            new_record(self.mod, 'GLOB', 'MyGlobal')


class OverrideReportTest(unittest.TestCase):
    def test_base_game_records_listed_and_itm(self):
        fo4 = make('Fallout4.esm', [], [kywd(0x1E32C8, 'ap_Legendary', 'Legendary'), kywd(0x1E32C9, 'ap_Other')])
        mod = make('Mod.esp', ['Fallout4.esm'], [kywd(0x1E32C8, 'ap_Legendary', 'Not Legendary'),
                                                kywd(0x1E32C9, 'ap_Other'), kywd(0x01000800, 'Mine')])
        with tempfile.TemporaryDirectory() as d:
            fo4.save(Path(d) / 'Fallout4.esm')
            mod.save(Path(d) / 'Mod.esp')
            rep = check(Path(d) / 'Mod.esp', FO4, itm_data=Path(d))
        texts = [f.text for f in rep.findings]
        self.assertIn('changes 2 base-game record(s): KYWD 2', texts)
        self.assertTrue(any('ap_Legendary 001E32C8' in t for t in texts))
        itm = [f.text for f in rep.findings if f.level == 'warning']
        self.assertEqual(len(itm), 1)
        self.assertIn('ap_Other', itm[0])
        self.assertTrue(rep.ok)      # information and warnings: the check itself passes


def ba2(path, kind, files, tile=13):
    """A minimal BA2 header, entry table and name table: what `ack ba2 info` and `xbox check` read."""
    entry = bytes(36) if kind == b'GNRL' else bytes(13) + b'\0' + bytes(9) + bytes([tile])
    names = b''.join(struct.pack('<H', len(f)) + f.encode() for f in files)
    names_at = 24 + len(entry) * len(files)
    path.write_bytes(struct.pack('<4sI4sIQ', b'BTDX', 8, kind, len(files), names_at) + entry * len(files) + names)


class XboxTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        t = Path(self.tmp.name)
        self.root, self.data, self.work = t / 'root', t / 'game' / 'Data', t / 'work'
        for rel in ('Scripts/My/A.pex', 'Scripts/Source/User/My/A.psc', 'Meshes/My/a.nif', 'Textures/My/a.dds'):
            (self.root / rel).parent.mkdir(parents=True, exist_ok=True)
            (self.root / rel).write_bytes(rel.encode())
        self.data.mkdir(parents=True)
        self.cfg = config.Config(game_dir=t / 'game', xedit_exe=t / 'FO4Edit.exe', work_dir=self.work)

    def tearDown(self):
        self.tmp.cleanup()

    def test_achlist_is_in_the_creation_kits_format(self):
        out = Path(self.tmp.name) / 'x.achlist'
        self.assertEqual(xbox.write_achlist(self.root, out), 3)     # the script source is left out
        raw = out.read_bytes()
        self.assertTrue(raw.startswith(b'[\r\n\t"Data\\\\'))
        self.assertEqual(json.loads(raw), ['Data\\Meshes\\My\\a.nif', 'Data\\Scripts\\My\\A.pex',
                                           'Data\\Textures\\My\\a.dds'])

    def test_stage_and_unstage_leave_data_as_it_was(self):
        (self.data / 'Scripts' / 'My').mkdir(parents=True)
        (self.data / 'Scripts' / 'My' / 'A.pex').write_bytes(b'Scripts/My/A.pex')   # already there, same
        xbox.stage(self.root, 'My.esp', self.cfg)
        self.assertTrue((self.data / 'Meshes' / 'My' / 'a.nif').exists())
        with self.assertRaises(SystemExit):
            xbox.stage(self.root, 'My.esp', self.cfg)                              # already staged
        (self.data / 'My - Main_xbox.ba2').write_bytes(b'x')
        xbox.unstage('My.esp', cfg=self.cfg)
        self.assertEqual(sorted(p.relative_to(self.data).as_posix() for p in self.data.rglob('*') if p.is_file()),
                         ['Scripts/My/A.pex'])
        self.assertTrue((self.work / 'xbox' / 'My' / 'My - Main_xbox.ba2').exists())

    def test_stage_refuses_a_different_file(self):
        (self.data / 'Scripts' / 'My').mkdir(parents=True)
        (self.data / 'Scripts' / 'My' / 'A.pex').write_bytes(b'a debug build')
        with self.assertRaises(SystemExit):
            xbox.stage(self.root, 'My.esp', self.cfg)
        self.assertFalse((self.data / 'Meshes').exists())                          # nothing copied

    def test_check(self):
        ba2(self.data / 'My - Main_xbox.ba2', b'GNRL', ['Scripts\\My\\A.pex', 'Meshes\\My\\a.nif',
                                                         'Scripts\\Source\\User\\My\\A.psc'])
        ba2(self.data / 'My - Textures_xbox.ba2', b'DX10', ['Textures\\My\\a.dds'])
        self.assertTrue(xbox.check(self.root, 'My.esp', cfg=self.cfg).ok)
        ba2(self.data / 'My - Main_xbox.ba2', b'GNRL', ['Scripts\\My\\A.pex', 'Meshes\\My\\a.nif',
                                                         'Scripts\\ScriptObject.pex'])
        ba2(self.data / 'My - Textures_xbox.ba2', b'DX10', ['Textures\\My\\a.dds'], tile=8)
        rep = xbox.check(self.root, 'My.esp', cfg=self.cfg)
        self.assertFalse(rep.ok)
        self.assertTrue(any('scriptobject.pex (a vanilla script' in p for p in rep.problems))
        self.assertTrue(any('PC layout' in p for p in rep.problems))


class ReleaseTest(unittest.TestCase):
    def test_data(self):
        with tempfile.TemporaryDirectory() as d:
            d = Path(d)
            root, data = d / 'root', d / 'game' / 'Data'
            (root / 'Scripts').mkdir(parents=True)
            (data / 'Scripts').mkdir(parents=True)
            (root / 'Scripts' / 'A.pex').write_bytes(b'release')
            (data / 'Scripts' / 'A.pex').write_bytes(b'debug')
            (d / 'My.esp').write_bytes(b'pc build')
            (data / 'My.esp').write_bytes(b'playstation build')
            (data / 'My - Test.esp').write_bytes(b'')
            (data / 'Other - Main_xbox.ba2').write_bytes(b'')
            cfg = config.Config(game_dir=d / 'game', xedit_exe=d / 'x.exe', work_dir=d / 'work')
            rep = release.check_data(root, [d / 'My.esp'], ['My - Test.esp'], cfg)
        errors = [f.text for f in rep.findings if f.level == 'error']
        self.assertEqual(len(errors), 3)
        self.assertTrue(any('Scripts/A.pex differs' in e for e in errors))
        self.assertTrue(any('not the release build' in e for e in errors))
        self.assertTrue(any('My - Test.esp is in Data' in e for e in errors))
        self.assertTrue(any('Other - Main_xbox.ba2' in f.text for f in rep.findings if f.level == 'warning'))

    def test_texts(self):
        mod = make('Mod.esp', [], [kywd(0x800 + i, f'Parry{i}', f"CLM: Parryin' ({i})") for i in range(13)])
        with tempfile.TemporaryDirectory() as d:
            d = Path(d)
            mod.save(d / 'Mod.esp')
            (d / 'bethesda_net_overview.txt').write_text('x' * 181, encoding='utf8')
            (d / 'tagline_100.txt').write_text('y' * 100 + '\r\n', encoding='utf8')
            (d / 'notes.txt').write_text("2.2: 52 new legendaries, Parryin' and fixes. Hurtin' (50%).\n"
                                         "Also 12 kinds of Parryin'. Parryin' (all 13).", encoding='utf8')
            rep = release.check_texts(sorted(d.glob('*.txt')), plugin=d / 'Mod.esp',
                                      rules=[release.CountRule.parse("Parryin'=KYWD:FULL:CLM: Parryin' (*")])
        errors = [f.text for f in rep.findings if f.level == 'error']
        self.assertEqual(errors, ['bethesda_net_overview.txt: 181 characters, 1 over the 180 limit'])
        warnings = [f.text for f in rep.findings if f.level == 'warning']
        self.assertEqual(len(warnings), 1)
        self.assertIn('12 near', warnings[0])
        self.assertIn('tagline_100.txt: 100 of 100 characters', [f.text for f in rep.findings])


if __name__ == '__main__':
    unittest.main()
