"""plugin dump decoding, the release-build Debug call scan, and the recorder template."""
import struct
import tempfile
import unittest
from pathlib import Path

from ack import games, papyrus, recorder
from ack.plugin.dump import dump, find
from ack.plugin.records import Group, Plugin, Record, Subrecord


def _rec(sig, formid, subs):
    raw = b''.join(Subrecord(s, d).to_bytes() for s, d in subs)
    return Record(sig, 0, formid, 0, 131, 0, raw)


def _plugin():
    header = _rec('TES4', 0, [('HEDR', struct.pack('<fII', 1.0, 2, 0x801)), ('MAST', b'Fallout4.esm\0'),
                              ('DATA', bytes(8))])
    fact = _rec('FACT', 0x01000801, [('EDID', b'MyFaction\0'), ('XNAM', struct.pack('<IiI', 0x0001C21C, 0, 1))])
    ref = _rec('REFR', 0x01000802, [('EDID', b'MyRef\0'), ('NAME', struct.pack('<I', 0x0000003B)),
                                    ('XSCL', struct.pack('<f', 1.5)),
                                    ('DATA', struct.pack('<6f', 10, 20, 30, 0, 0, 1.5707963))])
    groups = [Group(b'FACT', 0, bytes(8), [fact]), Group(b'REFR', 0, bytes(8), [ref])]
    return Plugin(header, groups, 'My Mod.esp')


class PluginDump(unittest.TestCase):
    def test_decodes_relations_positions_and_scale(self):
        p = _plugin()
        fact = dump(p, find(p, 'myfaction'))
        self.assertIn('relation to 0001C21C (Fallout4.esm): enemy', fact)
        ref = dump(p, find(p, '01000802'))
        self.assertIn('position (10, 20, 30), rotation (0, 0, 90) degrees', ref)
        self.assertIn('scale 1.5', ref)
        self.assertIn('NAME 0000003B (Fallout4.esm)', ref)
        with self.assertRaises(KeyError):
            find(p, 'Nothing')


class ReleaseDebugCalls(unittest.TestCase):
    def test_finds_calls_but_not_in_comments_or_strings(self):
        with tempfile.TemporaryDirectory() as d:
            src = Path(d)
            (src / 'M').mkdir()
            (src / 'M' / 'S.psc').write_text('\n'.join([
                'Scriptname M:S extends Quest',
                '{ Debug.Notification("in a doc comment") }',
                'Event OnInit()',
                '\tDebug.Notification("shown")  ; Debug.Trace("comment")',
                '\tstring s = "Debug.MessageBox(x)"',
                '\tdebug.trace("lower case")',
                'EndEvent']), encoding='utf8')
            calls = papyrus.debug_calls(src)
        self.assertEqual(calls, {'M:S': [(4, 'Notification'), (6, 'trace')]})

    def test_player_facing_calls_warn_only_where_release_strips_them(self):
        with tempfile.TemporaryDirectory() as d:
            src = Path(d)
            (src / 'M').mkdir()
            (src / 'M' / 'S.psc').write_text('Scriptname M:S\nFunction F()\n\tDebug.MessageBox("x")\nEndFunction\n',
                                             encoding='utf8')

            class Cfg:
                game = games.GAMES['fo4']
            warn = papyrus.release_warnings(src, None, Cfg)
            self.assertTrue(warn and warn[0].startswith('WARNING M:S line 3: Debug.MessageBox'))
            Cfg.game = games.GAMES['sse']
            self.assertEqual(papyrus.release_warnings(src, None, Cfg), [])


class Recorder(unittest.TestCase):
    def test_new_writes_script_and_spec_and_keeps_edits(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            recorder.new('My Mod.esp', 'MyModDebug', root / 'src', root / 'work', games.GAMES['fo4'])
            psc = root / 'src' / 'MyModDebug' / 'RecorderScript.psc'
            text = psc.read_text(encoding='utf8')
            self.assertTrue(text.startswith('Scriptname MyModDebug:RecorderScript extends Quest'))
            self.assertNotIn('{{', text)
            spec = (root / 'work' / 'MyModDebug_spec.txt').read_text(encoding='utf8').splitlines()
            self.assertIn('file | My Mod - Debug.esp', spec)
            self.assertIn('master | My Mod.esp', spec)
            self.assertIn('script | MyModDebug_Recorder | MyModDebug:RecorderScript', spec)
            psc.write_text('edited', encoding='utf8')
            note = recorder.new('My Mod.esp', 'MyModDebug', root / 'src', root / 'work', games.GAMES['fo4'])
            self.assertEqual(psc.read_text(encoding='utf8'), 'edited')
            self.assertIn('kept', note)


if __name__ == '__main__':
    unittest.main()
