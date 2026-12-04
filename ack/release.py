"""Checks before a release: is the game folder back to the release build, and do the upload texts fit and agree
with the plugin.

    python -m ack release data ROOT [--plugin dist/MyMod.esp ...] [--absent "MyMod - Test.esp" ...]
    python -m ack release texts docs/release/*.txt [--limit "*tagline*=180"] [--plugin MyMod.esp
                                 --count "Parryin'=OMOD:FULL:CLM: Parryin' (*"]

`data`, from the CLM 2.2 release: testing leaves the game's Data folder unlike what players get, and the Creation Kit
uploads from Data. A debug recorder had installed debug builds over 37 of the mod's scripts; a test plugin was still
there; the PlayStation plugin is swapped in for its upload and must be swapped back; Xbox archives left in Data can
crash the PC game. It compares every file of ROOT (the release's loose files, laid out like Data) that is loose in
Data, each --plugin (the release build) with its copy in Data, warns about any `_xbox` archive or Xbox staging left,
and fails if an --absent file (a test plugin) is there.

`texts`: Bethesda.net's description and changelog fields take 1,988 characters and its overview 180; Nexus's
summary 255 and its file description 350. A limit comes from --limit (a glob on the file name) or from the file's
name ending in _<N> (tagline_180.txt). --count checks numbers next to a phrase against the plugin: KEY=SIG:FIELD:GLOB
counts the plugin's records of type SIG (* = any) whose FIELD (EDID, or FULL in a plugin that is not localized)
matches GLOB, and warns about any number within a few words of KEY that is not that count. CLM 2.2's texts said
"12 kinds of Parryin'" for 13.
"""
from __future__ import annotations

import fnmatch
import re
from dataclasses import dataclass, field
from pathlib import Path

from . import config
from .plugin import Plugin
from .plugin.check import Finding

BETHESDA_NET = 1988
# Used after --limit: files named the way CLM and Sandbox Room name them
DEFAULT_LIMITS = {'*bethesda*overview*': 180, '*bethesda*tagline*': 180, '*bethesda*': BETHESDA_NET,
                  '*nexus*summary*': 255}


@dataclass
class Report:
    title: str
    findings: list[Finding] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return not any(f.level == 'error' for f in self.findings)

    def add(self, level: str, text: str) -> None:
        self.findings.append(Finding(level, text))

    def summary(self) -> str:
        errors = sum(f.level == 'error' for f in self.findings)
        warnings = sum(f.level == 'warning' for f in self.findings)
        head = 'OK' if self.ok else f'{errors} error(s)'
        lines = [f'{self.title}: {head}' + (f', {warnings} warning(s)' if warnings else '')]
        return '\n'.join(lines + [f'  {f.level.upper():7} {f.text}' for f in self.findings])


# --- the game folder ---------------------------------------------------------------------------------------------

def check_data(root: Path | None, plugins: list[Path] = (), absent: list[str] = (),
               cfg: config.Config | None = None) -> Report:
    cfg = cfg or config.load()
    data = cfg.data_dir
    rep = Report(f'Data folder ({data})')
    if root is not None:
        files = {f.relative_to(root).as_posix(): f for f in Path(root).rglob('*') if f.is_file()}
        loose = same = 0
        for rel, f in sorted(files.items()):
            d = data / rel
            if d.exists():
                loose += 1
                if d.read_bytes() == f.read_bytes():
                    same += 1
                else:
                    rep.add('error', f'{rel} differs from the release build (a debug build, a test copy?)')
        rep.add('info', f'{len(files)} release files: {loose} loose in Data ({same} identical), '
                        f'{len(files) - loose} not loose (packed in the archives, or not installed)')
    for p in plugins:
        p = Path(p)
        d = data / p.name
        if not d.exists():
            rep.add('error', f'{p.name} is not in Data')
        elif d.read_bytes() != p.read_bytes():
            rep.add('error', f'{p.name} in Data is not the release build {p} (another build swapped in for testing '
                             'or an upload?)')
        else:
            rep.add('info', f'{p.name} is the release build')
    for name in absent:
        if (data / name).exists():
            rep.add('error', f'{name} is in Data (a test file: remove it)')
    for x in sorted(data.glob('*_xbox.ba2')):
        rep.add('warning', f'{x.name}: an Xbox archive in a PC game can crash it (ack xbox unstage moves its own '
                           'out; move others by hand)')
    staged = sorted((cfg.work_dir / 'xbox').glob('*/staged.txt'))
    for s in staged:
        rep.add('warning', f'Xbox staging for {s.parent.name} is still in Data: ack xbox unstage --plugin '
                           f'"{s.parent.name}.esp"')
    return rep


# --- upload texts --------------------------------------------------------------------------------------------------

def text_length(path: Path) -> int:
    """Characters as the sites count them: line breaks as one, no trailing whitespace."""
    return len(path.read_text(encoding='utf8').replace('\r\n', '\n').rstrip())


def limit_for(path: Path, limits: dict[str, int], defaults: dict[str, int] | None = None) -> int | None:
    """--limit first, then a _<N> name ending, then the defaults."""
    for table in (limits, None, defaults or {}):
        if table is None:
            m = re.search(r'_(\d{2,5})$', path.stem)
            if m:
                return int(m.group(1))
            continue
        for pattern, n in table.items():
            if fnmatch.fnmatch(path.name.lower(), pattern.lower()):
                return n
    return None


@dataclass
class CountRule:
    key: str
    sig: str
    field: str
    glob: str

    @classmethod
    def parse(cls, text: str) -> 'CountRule':
        try:
            key, rest = text.split('=', 1)
            sig, fld, glob = rest.split(':', 2)
        except ValueError:
            raise SystemExit(f'--count {text!r}: expected KEY=SIG:FIELD:GLOB, e.g. "Parryin\'=OMOD:FULL:*Parryin\'*"')
        return cls(key, sig.upper(), fld.upper(), glob)

    def count(self, p: Plugin) -> int:
        if self.field == 'FULL' and p.is_localized:
            raise SystemExit(f'{p.name} is localized (its names are in string files): count by EDID')
        n = 0
        for r in p.records(None if self.sig == '*' else self.sig):
            s = r.get(self.field)
            if s and fnmatch.fnmatchcase(s.zstring.lower(), self.glob.lower()):
                n += 1
        return n


# a whole number on its own: not part of a version (2.2), a percentage (50%), a time (15s) or a word
_NUMBER = re.compile(r'(?<![\w.])(\d+)(?![\w.%])')
WINDOW = 16                 # "12 kinds of Parryin'" is 13 characters off; "52 new legendaries, Parryin'" 20


def numbers_near(text: str, key: str) -> list[tuple[int, str]]:
    """(number, snippet) for every whole number within WINDOW characters of each occurrence of key, same line."""
    out = []
    for line in text.splitlines():
        for m in re.finditer(re.escape(key), line, re.IGNORECASE):
            lo, hi = max(0, m.start() - WINDOW), min(len(line), m.end() + WINDOW)
            for n in _NUMBER.finditer(line, lo, hi):
                out.append((int(n.group(1)), line[lo:hi].strip()))
    return out


def check_texts(paths: list[Path], limits: dict[str, int] | None = None, plugin: Path | None = None,
                rules: list[CountRule] = ()) -> Report:
    rep = Report('release texts')
    counts = {}
    if rules:
        if plugin is None:
            raise SystemExit('--count needs --plugin')
        p = Plugin.load(plugin)
        counts = {r.key: r.count(p) for r in rules}
        for k, n in counts.items():
            rep.add('info', f'{p.name}: {n} {k}')
    for path in paths:
        path = Path(path)
        n, lim = text_length(path), limit_for(path, limits or {}, DEFAULT_LIMITS)
        if lim is None:
            rep.add('info', f'{path.name}: {n} characters (no limit set)')
        elif n > lim:
            rep.add('error', f'{path.name}: {n} characters, {n - lim} over the {lim} limit')
        else:
            rep.add('info', f'{path.name}: {n} of {lim} characters')
        text = path.read_text(encoding='utf8')
        for key, want in counts.items():
            for got, snippet in numbers_near(text, key):
                if got != want:
                    rep.add('warning', f'{path.name}: {got} near "{key}" (the plugin has {want}): ...{snippet}...')
    return rep
