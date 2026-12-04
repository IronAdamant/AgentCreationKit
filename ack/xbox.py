"""Xbox archives for a Bethesda.net upload: staged for the Creation Kit's Generate, and checked before upload.

    python -m ack xbox stage   ROOT --plugin "My Mod.esp"   copy ROOT's files into Data (Generate packs from Data)
                                                            and write the file list to Import in Generate
    python -m ack xbox achlist ROOT --out "My Mod.achlist"  only the file list
    python -m ack xbox check   ROOT --plugin "My Mod.esp"   check "<plugin> - Main_xbox.ba2" / "- Textures_xbox.ba2"
    python -m ack xbox unstage      --plugin "My Mod.esp"   take the staged files out of Data again and move the
                                                            _xbox archives out of Data

ROOT is the mod's loose files laid out like Data (Scripts/, Meshes/, Materials/, Textures/ ...): the same files as
its PC archives. Script sources (Scripts/Source) are left out of the list and allowed in the archives.

Why each step, all from real uploads:
- Archive2's XBoxDDS format keeps textures in the PC layout (tile mode 8): Sandbox Room 1.0.0 shipped such archives
  and Xbox players got pink textures. Generate ("Upload Plugin and Archive to Bethesda.net", Xbox) tiles them for the
  console, but it packs loose files from Data, so they must be there: `stage`. It records what it added, so
  `unstage` removes exactly those, and it refuses to overwrite a different file already in Data.
- Generate's own file list can be wrong (it missed files only add-ons used); Import the list `stage` writes. It is in
  the CK's own format (JSON, tab-indented, CRLF): CLM's first list, written with LF, did not take.
- Generate adds the vanilla scripts the mod's scripts use (Form.pex, ObjectReference.pex, ScriptObject.pex: with
  F4SE installed, F4SE's loose copies). Shipped to a console they replace the game's own: remove them from
  Generate's list before generating. `check` refuses archives that have them, or anything else not in ROOT.
- `_xbox` archives left in a PC game's Data can crash it: `unstage` moves them to the work folder.
"""
from __future__ import annotations

import json
import shutil
from dataclasses import dataclass, field
from pathlib import Path

from . import config
from .archive.pack import PC_TILE_MODE, info

SOURCES = 'scripts/source/'


def loose_files(root: Path) -> dict[str, Path]:
    """Data-relative path (forward slashes, as found) -> file."""
    root = Path(root)
    if not root.is_dir():
        raise SystemExit(f'{root} is not a folder laid out like Data')
    return {f.relative_to(root).as_posix(): f for f in sorted(root.rglob('*')) if f.is_file()}


def stem(plugin: str) -> str:
    return Path(plugin).stem


def state_dir(cfg: config.Config, plugin: str) -> Path:
    return cfg.work_dir / 'xbox' / stem(plugin)


def write_achlist(root: Path, out: Path) -> int:
    """The file list for Generate's Import: every file of ROOT but the script sources."""
    rels = [rel for rel in loose_files(root) if not rel.lower().startswith(SOURCES)]
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_bytes(('[\r\n' + ',\r\n'.join('\t' + json.dumps('Data\\' + rel.replace('/', '\\')) for rel in rels) +
                     '\r\n]').encode('utf8'))
    return len(rels)


def stage(root: Path, plugin: str, cfg: config.Config | None = None) -> str:
    cfg = cfg or config.load()
    data, st = cfg.data_dir, state_dir(cfg, plugin)
    staged = st / 'staged.txt'
    if staged.exists():
        raise SystemExit(f'already staged ({staged}): run `ack xbox unstage --plugin "{plugin}"` first')
    files = loose_files(root)
    clash = [rel for rel, f in files.items() if (data / rel).exists() and (data / rel).read_bytes() != f.read_bytes()]
    if clash:
        raise SystemExit('Data already has different copies of these files (a debug build? another mod?); nothing '
                         'was copied:\n  ' + '\n  '.join(clash))
    added = []
    for rel, f in files.items():
        if not (data / rel).exists():
            (data / rel).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(f, data / rel)
            added.append(rel)
    st.mkdir(parents=True, exist_ok=True)
    staged.write_text('\n'.join(added) + '\n', encoding='utf8')
    lst = st / f'{stem(plugin)} Xbox.achlist'
    n = write_achlist(root, lst)
    return (f'{len(added)} files copied into Data ({len(files) - len(added)} were already there, unchanged).\n'
            f'In the Creation Kit: Upload Plugin and Archive to Bethesda.net > Xbox > Generate, Import\n  {lst}\n'
            f'({n} files). Remove Form.pex, ObjectReference.pex or ScriptObject.pex if Generate adds them, generate, '
            f'then: ack xbox check')


def unstage(plugin: str, keep: Path | None = None, cfg: config.Config | None = None) -> str:
    cfg = cfg or config.load()
    data, st = cfg.data_dir, state_dir(cfg, plugin)
    staged = st / 'staged.txt'
    lines = []
    if staged.exists():
        rels = [r for r in staged.read_text(encoding='utf8').splitlines() if r]
        for rel in rels:
            (data / rel).unlink(missing_ok=True)
        for rel in rels:                    # folders the staging made and left empty
            d = (data / rel).parent
            while d != data and d.exists() and not any(d.iterdir()):
                d.rmdir()
                d = d.parent
        staged.unlink()
        lines.append(f'{len(rels)} staged files removed from Data')
    else:
        lines.append('nothing staged')
    keep = keep or st
    for name in archive_names(plugin):
        if (data / name).exists():
            keep.mkdir(parents=True, exist_ok=True)
            try:
                shutil.copy2(data / name, keep / name)
                (data / name).unlink()
            except PermissionError:
                raise SystemExit(f'{name} is in use: close the Creation Kit, then run unstage again')
            lines.append(f'{name} moved to {keep}')
    return '\n'.join(lines)


def archive_names(plugin: str) -> tuple[str, str]:
    return f'{stem(plugin)} - Main_xbox.ba2', f'{stem(plugin)} - Textures_xbox.ba2'


@dataclass
class XboxReport:
    problems: list[str] = field(default_factory=list)
    main: int = 0
    textures: int = 0

    @property
    def ok(self) -> bool:
        return not self.problems

    def summary(self) -> str:
        if self.ok:
            return f'Xbox archives OK: {self.main} files in Main, {self.textures} textures, tiled for Xbox'
        return '\n'.join(self.problems + [f'{len(self.problems)} problem(s): do not upload these Xbox archives'])


VANILLA_HINT = {'scripts/form.pex', 'scripts/objectreference.pex', 'scripts/scriptobject.pex', 'scripts/actor.pex',
                'scripts/quest.pex', 'scripts/activemagiceffect.pex'}


def check(root: Path, plugin: str, folder: Path | None = None, cfg: config.Config | None = None) -> XboxReport:
    """The _xbox archives in folder (default: Data) against ROOT: every file there, nothing else, textures tiled."""
    folder = folder or (cfg or config.load()).data_dir
    files = {rel.lower() for rel in loose_files(root) if not rel.lower().startswith(SOURCES)}
    want_tex = {f for f in files if f.startswith('textures/')}
    want_main = files - want_tex
    rep = XboxReport(main=len(want_main), textures=len(want_tex))
    for name, want, kind in zip(archive_names(plugin), (want_main, want_tex), ('GNRL', 'DX10')):
        path = folder / name
        if not path.exists():
            if want:
                rep.problems.append(f'{name}: missing')
            continue
        a = info(path)
        if a.kind != kind:
            rep.problems.append(f'{name}: a {a.kind} archive, expected {kind}')
        got = {f.replace('\\', '/').lower(): t for f, t in zip(a.files, a.tile_modes or [None] * len(a.files))}
        rep.problems += [f'{name}: missing {f}' for f in sorted(want - got.keys())]
        for f in sorted(got.keys() - want):
            if f.startswith(SOURCES):
                continue
            hint = (' (a vanilla script Generate added: remove it from its list)' if f in VANILLA_HINT
                    else ' (not in ROOT)')
            rep.problems.append(f'{name}: not part of the mod: {f}{hint}')
        rep.problems += [f'{name}: PC layout (tile mode {PC_TILE_MODE}, pink on Xbox): {f}'
                         for f, t in sorted(got.items()) if t == PC_TILE_MODE]
    return rep
