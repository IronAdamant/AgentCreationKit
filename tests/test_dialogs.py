"""DialogWatcher safety: unknown dialogs are captured and never clicked; allowlisted ones are."""
import ctypes
import os
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path

from ack.xedit.dialogs import DialogWatcher, Rule

IDOK, IDCANCEL = 1, 2
MB_OKCANCEL = 0x1


def show_box(title, result):
    result['ret'] = ctypes.windll.user32.MessageBoxW(None, 'Save changed files?', title, MB_OKCANCEL)


@unittest.skipUnless(sys.platform == 'win32', 'Windows only')
class Watcher(unittest.TestCase):
    def _open(self, title):
        result = {}
        t = threading.Thread(target=show_box, args=(title, result), daemon=True)
        t.start()
        time.sleep(0.8)  # let the box appear
        return t, result

    def _dismiss(self, t, result):
        if t.is_alive():  # close it ourselves so the test never leaves a window behind
            from ack import win32
            for w in win32.process_windows(os.getpid()):
                if w.title.startswith('ACK test'):
                    win32.close(w.hwnd)
        t.join(5)

    def test_unknown_dialog_is_captured_not_clicked(self):
        t, result = self._open('ACK test unknown')
        with tempfile.TemporaryDirectory() as d:
            w = DialogWatcher(os.getpid(), Path(d), save=False, rules=[])
            for _ in range(3):
                w.poll()
                time.sleep(0.2)
            self.assertTrue(t.is_alive(), 'watcher must not dismiss an unknown dialog')
            self.assertTrue(any('ACK test unknown' == e.title for e in w.unknown))
            self.assertTrue(list(Path(d).glob('unknown_*.json')))
        self._dismiss(t, result)

    def test_allowlisted_dialog_is_clicked(self):
        t, result = self._open('ACK test known')
        rule = Rule(name='test', title='ACK test known', buttons=['OK', 'Cancel'], action='click:Cancel')
        with tempfile.TemporaryDirectory() as d:
            w = DialogWatcher(os.getpid(), Path(d), save=False, rules=[rule])
            w.poll()
            t.join(5)
        self.assertEqual(result.get('ret'), IDCANCEL)

    def test_save_only_rule_ignored_in_read_runs(self):
        t, result = self._open('ACK test saveonly')
        rule = Rule(name='test', title='ACK test saveonly', buttons=['OK'], action='click:OK', when='save')
        with tempfile.TemporaryDirectory() as d:
            w = DialogWatcher(os.getpid(), Path(d), save=False, rules=[rule])
            w.poll()
            time.sleep(0.3)
            self.assertTrue(t.is_alive(), 'save-only rule must not fire when save=False')
        self._dismiss(t, result)

    def test_fail_rule_stops_the_run_without_clicking(self):
        t, result = self._open('ACK test failure')
        rule = Rule(name='test', title='ACK test failure', text='Save changed', action='fail:save_error')
        with tempfile.TemporaryDirectory() as d:
            w = DialogWatcher(os.getpid(), Path(d), save=True, rules=[rule])
            w.poll()
            time.sleep(0.3)
            w.poll()
            self.assertTrue(t.is_alive(), 'a fail rule must leave the dialog alone')
            self.assertEqual(w.failure, 'save_error')
            self.assertIn('Save changed files?', w.failure_text)
            self.assertEqual(sum(e.kind == 'failure' for e in w.events), 1, 'recorded once, not on every poll')
        self._dismiss(t, result)

    def test_bundled_rules_know_the_failed_save(self):
        from ack import win32
        from ack.xedit.dialogs import load_rules
        text = r'Could not rename "D:\Data\Sandbox Room.esp" to "D:\Data\FO4Edit Backups\Sandbox Room.esp.backup.1".'
        box = win32.Window(hwnd=1, pid=0, cls='#32770', title='Error', owner=0,
                           controls=[win32.Control(2, 'Static', text, True, True), win32.Control(3, 'Button', 'OK', True, True)])
        rule = next(r for r in load_rules() if r.matches(box))
        self.assertEqual(rule.action, 'fail:save_error')


if __name__ == '__main__':
    unittest.main()
