"""xEdit runner safety around saving: a failed save's leftover file, and no saving while the game runs."""
import os
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from ack import config, games
from ack.ck import lifecycle
from ack.xedit.runner import _move_unsaved


def _cfg(root: Path) -> config.Config:
    return config.Config(game_dir=root / 'game', xedit_exe=root / 'xedit' / 'FO4Edit.exe', work_dir=root / 'runs',
                         game=games.GAMES['fo4'])


class Unsaved(unittest.TestCase):
    def test_this_runs_leftover_is_moved_out_of_data(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            cfg = _cfg(root)
            cfg.data_dir.mkdir(parents=True)
            (cfg.data_dir / 'My Mod.esp').write_bytes(b'old')
            stale = cfg.data_dir / 'My Mod.esp.save.2020_01_01_00_00_00'
            stale.write_bytes(b'stale')
            os.utime(stale, (time.time() - 3600, time.time() - 3600))
            since = time.time()
            (cfg.data_dir / 'My Mod.esp.save.2026_12_03_19_41_48').write_bytes(b'new edit')
            out = root / 'run'
            out.mkdir()
            moved = _move_unsaved(['My Mod.esp'], cfg, since, out)
            self.assertEqual([m['name'] for m in moved], ['My Mod.esp.save.2026_12_03_19_41_48'])
            self.assertEqual((out / 'unsaved' / 'My Mod.esp.save.2026_12_03_19_41_48').read_bytes(), b'new edit')
            self.assertTrue(stale.exists(), 'an older leftover is not this run\'s: left alone')
            self.assertEqual((cfg.data_dir / 'My Mod.esp').read_bytes(), b'old')


class GameRunning(unittest.TestCase):
    def test_saving_is_refused_while_the_game_runs(self):
        with tempfile.TemporaryDirectory() as d:
            cfg = _cfg(Path(d))
            with mock.patch.object(lifecycle.win32, 'pids_of', side_effect=lambda exe: [42] if exe == 'Fallout4.exe' else []):
                why = lifecycle.save_blocker(['My Mod.esp'], cfg)
            self.assertIn('Fallout 4 is running', why)

    def test_nothing_running_nothing_refused(self):
        with tempfile.TemporaryDirectory() as d:
            cfg = _cfg(Path(d))
            with mock.patch.object(lifecycle.win32, 'pids_of', return_value=[]):
                self.assertIsNone(lifecycle.save_blocker(['My Mod.esp'], cfg))


if __name__ == '__main__':
    unittest.main()
