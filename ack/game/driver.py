"""Run the game to test a mod: launch it (through MO2 when configured), wait until it really draws, type console
commands, press keys, take screenshots, notice a hang, and quit.

    python -m ack game launch --coc MyTestCell     # start, wait for the main menu, load into a cell
    python -m ack game console "tgm" "player.moveto MyMarkerRef"
    python -m ack game shot runs/here.png
    python -m ack game status                      # running? drawing? hung?
    python -m ack game quit

What was learned driving Fallout 4 for Sandbox Room:
- Through MO2, "ModOrganizer.exe run <loader>" only returns when the game exits: launch starts it detached.
- The game reads keys as scan codes (DirectInput): virtual-key input is lost. Console text goes in as Unicode
  characters. Input goes to whatever is in front, so every key first checks the game is the foreground window
  and refuses otherwise (a stray Enter or tilde in another program does damage).
- A window is not a game: the window appears long before the main menu, and a hang can leave a black window that
  still answers Windows. So "ready" is the window drawing something other than black, twice in a row, and a hang
  is Windows' own hung flag or a black frame that stays black.
- Screen captures copy what is on screen: with the monitor off, or the game minimised, they come back black;
  shot() says so instead of saving a black picture as if it were the game.
"""
from __future__ import annotations

import ctypes
import subprocess
import time
from ctypes import wintypes as W
from dataclasses import dataclass
from pathlib import Path

from .. import config, win32
from ..ck import capture, inputs

user32 = inputs.user32
user32.FindWindowW.argtypes = [W.LPCWSTR, W.LPCWSTR]
user32.FindWindowW.restype = W.HWND
user32.IsHungAppWindow.argtypes = [W.HWND]
user32.IsIconic.argtypes = [W.HWND]

# DirectInput scan codes (set 1); 'up' etc. are extended keys
SCAN = {'esc': 0x01, '1': 0x02, '2': 0x03, '3': 0x04, '4': 0x05, '5': 0x06, '6': 0x07, '7': 0x08, '8': 0x09,
        '9': 0x0A, '0': 0x0B, 'back': 0x0E, 'tab': 0x0F, 'q': 0x10, 'w': 0x11, 'e': 0x12, 'r': 0x13, 't': 0x14,
        'y': 0x15, 'u': 0x16, 'i': 0x17, 'o': 0x18, 'p': 0x19, 'enter': 0x1C, 'ctrl': 0x1D, 'a': 0x1E, 's': 0x1F,
        'd': 0x20, 'f': 0x21, 'g': 0x22, 'h': 0x23, 'j': 0x24, 'k': 0x25, 'l': 0x26, 'tilde': 0x29, 'shift': 0x2A,
        'z': 0x2C, 'x': 0x2D, 'c': 0x2E, 'v': 0x2F, 'b': 0x30, 'n': 0x31, 'm': 0x32, 'alt': 0x38, 'space': 0x39,
        'f1': 0x3B, 'f2': 0x3C, 'f3': 0x3D, 'f4': 0x3E, 'f5': 0x3F, 'f6': 0x40, 'f7': 0x41, 'f8': 0x42, 'f9': 0x43,
        'f10': 0x44, 'f11': 0x57, 'f12': 0x58, 'up': 0x48, 'left': 0x4B, 'right': 0x4D, 'down': 0x50}
EXTENDED = {'up', 'down', 'left', 'right'}
KEYEVENTF_EXTENDED, KEYEVENTF_UP, KEYEVENTF_UNICODE, KEYEVENTF_SCANCODE = 0x1, 0x2, 0x4, 0x8
DETACHED = 0x00000008 | 0x00000200   # DETACHED_PROCESS | CREATE_NEW_PROCESS_GROUP


class GameError(RuntimeError):
    pass


@dataclass
class Status:
    running: bool
    pids: list[int]
    window: int
    foreground: bool
    minimised: bool
    hung: bool
    drawing: bool | None      # None: not checked (the window is not in front, so a capture would show something else)

    def summary(self) -> str:
        if not self.running:
            return 'not running'
        if not self.window:
            return f'running (pid {self.pids}), no game window yet'
        bits = [f'running (pid {self.pids})', 'in front' if self.foreground else 'behind other windows']
        if self.minimised:
            bits.append('minimised')
        if self.hung:
            bits.append('HUNG (Windows marks the window as not responding)')
        if self.drawing is False:
            bits.append('the window is black (loading, hung, or the screen is off)')
        elif self.drawing:
            bits.append('drawing')
        return ', '.join(bits)


def window(cfg: config.Config) -> int:
    if not cfg.game.window_class:
        return 0
    return user32.FindWindowW(cfg.game.window_class, None) or 0


def pids(cfg: config.Config) -> list[int]:
    return win32.pids_of(cfg.game.exe) if cfg.game.exe else []


def _client_rect(hwnd: int) -> tuple[int, int, int, int]:
    r = W.RECT()
    user32.GetClientRect(hwnd, ctypes.byref(r))
    pt = W.POINT(0, 0)
    user32.ClientToScreen(hwnd, ctypes.byref(pt))
    return pt.x, pt.y, r.right, r.bottom


def drawing(hwnd: int) -> bool:
    """Whether the game window shows anything but black (sampled on a grid; the window must be in front)."""
    x, y, w, h = _client_rect(hwnd)
    if w < 8 or h < 8:
        return False
    _, _, px = capture.grab_screen(x, y, w, h)
    lit = 0
    for gy in range(1, 16):
        for gx in range(1, 16):
            o = 4 * ((h * gy // 16) * w + (w * gx // 16))
            if max(px[o], px[o + 1], px[o + 2]) > 24:
                lit += 1
    return lit >= 3


def status(cfg: config.Config | None = None) -> Status:
    cfg = cfg or config.load()
    ps = pids(cfg)
    h = window(cfg) if ps else 0
    fg = bool(h) and user32.GetForegroundWindow() == h
    hung = bool(h) and bool(user32.IsHungAppWindow(h))
    mini = bool(h) and bool(user32.IsIconic(h))
    return Status(bool(ps), ps, h, fg, mini, hung, drawing(h) if fg and not mini and not hung else None)


def launch_command(cfg: config.Config) -> list[str]:
    loader = cfg.game_dir / cfg.game.loader if cfg.game.loader else None
    exe = cfg.game_dir / cfg.game.exe
    program = loader if loader and loader.exists() else exe
    if cfg.game_launch:
        return [a.replace('{loader}', str(program)).replace('{exe}', str(exe)) for a in cfg.game_launch]
    return cfg.command(program, [], cfg.game_dir)


def focus(cfg: config.Config, hwnd: int | None = None) -> int:
    """Bring the game to the front (Windows only lets the process that sent the last input do that, so a harmless
    key goes first)."""
    h = hwnd or window(cfg)
    if not h:
        raise GameError('the game window is not open')
    if user32.GetForegroundWindow() != h:
        inputs.tap(inputs.VK['shift'])
        user32.ShowWindow(h, 9)   # SW_RESTORE
        user32.SetForegroundWindow(h)
        time.sleep(0.5)
    if user32.GetForegroundWindow() != h:
        raise GameError('could not bring the game to the front (is someone using the PC?)')
    return h


def wait_ready(cfg: config.Config, timeout: float = 240, poll: float = 2.0) -> Status:
    """Wait until the game window exists and draws (two non-black frames in a row); raise on hang or exit."""
    end = time.time() + timeout
    good = 0
    while time.time() < end:
        ps = pids(cfg)
        h = window(cfg) if ps else 0
        if h:
            if user32.IsHungAppWindow(h):
                good = 0
            else:
                try:
                    focus(cfg, h)
                    good = good + 1 if drawing(h) else 0
                except GameError:
                    good = 0
                if good >= 2:
                    return status(cfg)
        time.sleep(poll)
    st = status(cfg)
    raise GameError(f'the game was not ready after {timeout:g}s: {st.summary()}')


def launch(cfg: config.Config | None = None, timeout: float = 240) -> Status:
    """Start the game (through MO2 when configured, with the script extender's loader when present), detached, and
    wait until it draws its menu. A game already running is used as it is."""
    cfg = cfg or config.load()
    if not pids(cfg):
        subprocess.Popen(launch_command(cfg), cwd=str(cfg.game_dir), creationflags=DETACHED,
                         stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    return wait_ready(cfg, timeout)


# --- input ---

def _key_input(scan: int, flags: int) -> inputs.INPUT:
    i = inputs.INPUT()
    i.type = 1
    i.u.ki = inputs.KEYBDINPUT(0, scan, flags, 0, 0)
    return i


def _require_front(cfg: config.Config) -> None:
    h = window(cfg)
    if not h or user32.GetForegroundWindow() != h:
        raise GameError('the game is not the window in front: no input sent (ack game focus first)')


def key(cfg: config.Config, name: str, hold: float = 0.08) -> None:
    _require_front(cfg)
    name = name.lower()
    if name not in SCAN:
        raise GameError(f'unknown key {name!r}: one of {" ".join(SCAN)}')
    ext = KEYEVENTF_EXTENDED if name in EXTENDED else 0
    inputs._send(_key_input(SCAN[name], KEYEVENTF_SCANCODE | ext))
    time.sleep(hold)
    inputs._send(_key_input(SCAN[name], KEYEVENTF_SCANCODE | ext | KEYEVENTF_UP))
    time.sleep(0.15)


def type_text(cfg: config.Config, text: str) -> None:
    _require_front(cfg)
    for ch in text:
        inputs._send(_key_input(ord(ch), KEYEVENTF_UNICODE))
        inputs._send(_key_input(ord(ch), KEYEVENTF_UNICODE | KEYEVENTF_UP))
        time.sleep(0.02)


def console(cfg: config.Config, commands: list[str], shot: str | Path | None = None, pause: float = 0.8) -> None:
    """Open the console, run each command, optionally screenshot the console, close it."""
    focus(cfg)
    key(cfg, 'tilde')
    time.sleep(0.6)
    for c in commands:
        type_text(cfg, c)
        time.sleep(0.2)
        key(cfg, 'enter')
        time.sleep(pause)
    if shot:
        screenshot(cfg, shot)
    key(cfg, 'tilde')
    time.sleep(0.4)


def screenshot(cfg: config.Config, path: str | Path) -> Path:
    """Save the game window as a PNG. Refuses a black capture (screen off, minimised, or still loading)."""
    h = focus(cfg)
    if not drawing(h):
        raise GameError('the capture is black: the screen may be off, the game minimised or still loading')
    return capture.save_window(h, path)


def quit_game(cfg: config.Config | None = None, timeout: float = 30, force: bool = False) -> bool:
    """Quit through the console (qqq: no save prompt), and kill the game if it has not gone in time or is hung.
    force: kill straight away. Returns True when the game is gone."""
    cfg = cfg or config.load()
    ps = pids(cfg)
    if not ps:
        return True
    st = status(cfg)
    if not force and not st.hung and st.window:
        try:
            console(cfg, ['qqq'])
        except GameError:
            pass
        end = time.time() + timeout
        while time.time() < end and pids(cfg):
            time.sleep(1)
    for pid in pids(cfg):
        win32.kill(pid)
    time.sleep(1)
    return not pids(cfg)
