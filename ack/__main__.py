"""AgentCreationKit command line.

    python -m ack doctor                  check the setup (start here)
    python -m ack where <file> ...        where a Data file really is (the MO2 mod it comes from)
    python -m ack xedit run <script> <plugin> [--save] [--timeout S]
    python -m ack xedit scripts
    python -m ack plugin info <path>
    python -m ack plugin check <path> [--masters M ...] [--overrides] [--itm]
    python -m ack plugin override <path> <record> ... --from <master>
    python -m ack xbox stage|achlist|check|unstage ...   Xbox archives for Bethesda.net
    python -m ack release data|texts ...                  checks before a release
    python -m ack papyrus compile <source> --out DIR [script ...]
    python -m ack ba2 extract <archive> <pattern>... --out DIR
    python -m ack ba2 pack <root> <out.ba2> [folder ...] [--textures]
    python -m ack ba2 info <archive> [--files]
    python -m ack ck <command> ...        drive a running Creation Kit (python -m ack ck -h)
    python -m ack ck run <steps.txt>      several ck commands in one session that always ends closed
"""
from __future__ import annotations

import argparse
import shlex
import sys
import time
from collections import Counter
from pathlib import Path


def cmd_xedit_run(a):
    from .xedit.runner import Refused, run
    params = dict(kv.split('=', 1) for kv in a.param)
    try:
        report = run(a.script, a.plugin, save=a.save, timeout=a.timeout, params=params, also_load=a.also_load)
    except Refused as e:
        print(f'refused: {e}')
        return 2
    print(report.summary())
    return 0 if report.outcome == 'done' and not report.unknown_dialogs else 1


def cmd_navmesh(a):
    from .xedit import navmesh
    from .xedit.runner import run
    report = run('navmesh_dump', a.plugin, timeout=a.timeout)
    if report.outcome != 'done':
        print(report.summary())
        return 1
    meshes = navmesh.parse(Path(report.out_dir) / 'navmesh.tsv')
    print(navmesh.summary(meshes))
    code = 0
    for spec in a.island or []:
        axis, value = spec[0], float(spec[1:])
        crossing = [m.formid for m in meshes if m.spans(axis, value)]
        print(f'navmesh crossing {axis} = {value:g}: {", ".join(crossing) or "none"}')
        code |= bool(crossing)
    for rect in a.covered or []:
        x0, y0, x1, y1 = map(float, rect.split(','))
        hits = {m.formid: m.covers(x0, y0, x1, y1) for m in meshes}
        hits = {k: v for k, v in hits.items() if v}
        print(f'covering x {x0:g}..{x1:g} y {y0:g}..{y1:g}: ' +
              (', '.join(f'{k} ({v} verts)' for k, v in hits.items()) or 'NOTHING'))
        code |= not hits
    return code


def cmd_xedit_scripts(a):
    from .xedit.runner import SCRIPTS
    for p in sorted(SCRIPTS.glob('*.pas')):
        first = p.read_text(encoding='utf8').split('}', 1)[0].strip('{ \n').splitlines()
        print(f'{p.stem:18} {" ".join(s.strip() for s in first)}')
    return 0


def cmd_plugin_info(a):
    from .plugin import Plugin
    p = Plugin.load(_data_path(a.path))
    counts = Counter(r.sig for r in p.records())
    own = sum(1 for r in p.records() if p.is_own(r.formid))
    total = sum(counts.values())
    print(f'{p.name}: {total} records ({own} new, {total - own} overrides), localized={p.is_localized}')
    print('masters:', ', '.join(p.masters) or 'none')
    for sig, n in counts.most_common():
        print(f'  {sig} {n}')
    return 0


def cmd_plugin_dump(a):
    from .plugin import Plugin
    from .plugin.dump import dump, find
    p = Plugin.load(_data_path(a.path))
    code = 0
    for what in a.records:
        try:
            print(dump(p, find(p, what)))
        except KeyError as e:
            print(f'error: {e.args[0]}')
            code = 1
    return code


def cmd_plugin_override(a):
    import shutil
    from . import config
    from .plugin import Plugin
    from .plugin.edit import EditError, override
    cfg = config.load()
    path = _data_path(a.path)
    if path.name.lower() in (m.lower() for m in cfg.game.masters):
        print(f'refused: {path.name} is an official master; ack only writes your own mod')
        return 2
    p, master = Plugin.load(path), Plugin.load(_data_path(a.source))
    try:
        made = [override(p, master, what, replace=a.replace) for what in a.records]
    except EditError as e:
        print(f'error: {e}')
        return 1
    backup = cfg.work_dir / 'backups' / f'{time.strftime("%Y%m%d-%H%M%S")} {path.name}'
    backup.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(path, backup)
    p.save(path)
    for r in made:
        print(f'override {r.sig} {r.edid or "(no editor ID)"} {r.formid:08X}')
    print(f'{path} written (the previous version: {backup})')
    return 0


def cmd_nif_dump(a):
    from .nif import Nif, scene
    path = Path(a.path)
    if not path.exists():
        path = _data_path(a.path)
    nif = Nif(path.read_bytes())
    print(f'{path.name}: {nif.num_blocks} blocks, {len(nif.strings)} strings, BS version {nif.bs_version}')
    if a.blocks:
        print(scene.blocks_table(nif))
    print(scene.tree(nif))
    if a.strings:
        for i, typ, s in nif.sized_strings():
            print(f'  {i} {typ}: {s}')
    return 0


def cmd_recorder(a):
    from . import config, recorder
    print(recorder.new(a.master, a.namespace, Path(a.source), Path(a.out), config.load().game, a.log))
    return 0


def cmd_game(a):
    from . import config
    from .game import driver
    cfg = config.load()
    try:
        if a.cmd == 'launch':
            st = driver.launch(cfg, timeout=a.timeout)
            print('ready:', st.summary())
            if a.coc:
                driver.key(cfg, 'space')   # past the title screen's "press any key" (harmless in the menu)
                time.sleep(3)
                driver.console(cfg, [f'coc {a.coc}'])
                print(f'loading {a.coc}')
        elif a.cmd == 'status':
            print(driver.status(cfg).summary())
        elif a.cmd == 'focus':
            driver.focus(cfg)
            print('in front')
        elif a.cmd == 'console':
            driver.console(cfg, a.commands, shot=a.shot, pause=a.pause)
            print('ran', len(a.commands), 'command(s)' + (f'; console captured to {a.shot}' if a.shot else ''))
        elif a.cmd == 'key':
            driver.focus(cfg)
            for k in a.keys:
                driver.key(cfg, k, a.hold)
        elif a.cmd == 'shot':
            print(driver.screenshot(cfg, a.out))
        elif a.cmd == 'wait':
            time.sleep(a.seconds)
            st = driver.status(cfg)
            print(st.summary())
            return 1 if not st.running or st.hung else 0
        elif a.cmd == 'quit':
            gone = driver.quit_game(cfg, force=a.force)
            print('the game has quit' if gone else 'the game is still running')
            return 0 if gone else 1
    except driver.GameError as e:
        print(f'error: {e}')
        return 1
    return 0


def _data_path(name: str) -> Path:
    """A plugin path, or a bare file name in the game's Data folder (through MO2's mods when "mo2" is set)."""
    if Path(name).exists():
        return Path(name)
    from . import config
    return config.load().data_path(name)


def cmd_doctor(a):
    from . import doctor
    return doctor.main()


def cmd_where(a):
    from . import config
    cfg = config.load()
    code = 0
    for name in a.files:
        if cfg.mo2:
            found = cfg.mo2.origin(name)
            print(f'{name}: ' + (f'{found[1]} ({found[0]})' if found else 'not found'))
        else:
            path = cfg.data_path(name)
            print(f'{name}: ' + (str(path) if path.exists() else 'not found'))
            found = path.exists()
        code |= not found
    return code


def cmd_papyrus_compile(a):
    from . import config
    from .papyrus import compile_scripts, release_warnings
    if not a.debug:
        for w in release_warnings(Path(a.source), a.scripts or None, config.load()):
            print(w)
    results = compile_scripts(Path(a.source), Path(a.out), a.scripts or None, a.imports, a.debug, a.f4se)
    for c in results:
        print(f'compiled {c.script} -> {c.pex}' if c.pex else f'FAILED {c.script}:\n{c.output}')
    failed = sum(1 for c in results if not c.pex)
    print(f'{len(results) - failed} compiled, {failed} failed')
    return 1 if failed else 0


def cmd_ba2_pack(a):
    from .archive.pack import info, pack
    out = pack(Path(a.root), Path(a.out), a.folders or None, a.textures, a.keep_version)
    print(out)
    print(info(out).summary())
    return 0


def cmd_ba2_info(a):
    from .archive.pack import info
    print(info(Path(a.archive)).summary(a.files))
    return 0


def cmd_plugin_check(a):
    from . import games
    from .plugin.check import check
    itm = None
    if a.itm:
        from . import config
        itm = config.load().data_dir
    report = check(_data_path(a.path), games.get(a.game) if a.game else None, a.masters,
                   list_overrides=a.overrides, itm_data=itm)
    print(report.summary())
    return 0 if report.ok else 1


def cmd_ba2_extract(a):
    from .archive import extract_general, extract_textures
    got = extract_general(a.archive, a.patterns, a.out) if 'texture' not in Path(a.archive).name.lower() \
        else [g[0] for g in extract_textures(a.archive, a.patterns, a.out)]
    print('\n'.join(got) or 'no matches')
    return 0


def _axes(values):
    """['10', '_', '0'] -> (10.0, None, 0.0); '_' keeps that axis."""
    return None if values is None else tuple(None if v == '_' else float(v) for v in values)


def _print_save(result) -> int:
    for title, texts in result.events:
        print(f'dialog {title!r}: {" | ".join(texts)}')
    if result.report is None:
        print('written, NOT checked: ack cannot tell the active file (pass --plugin NAME)')
        return 1
    print(result.report.summary())
    return 0 if result.ok else 1


def cmd_ck(a, ck=None):
    from .ck import CreationKit
    c = a.cmd
    if c == 'launch':
        ck = CreationKit.launch()
        print(ck.title)
        return 0
    if c == 'run':
        return cmd_ck_run(a)
    if c == 'close':
        from .ck import lifecycle
        if not lifecycle.running():
            lifecycle.clear_state()
            print('the Creation Kit is not running')
            return 0
        result = (ck or CreationKit()).close(force=a.force)
        for title, texts, done in result.events:
            print(f'dialog {title!r}: {" | ".join(texts)} -> {done}')
        print(f'{result.outcome} without saving')
        return 0
    ck = ck or CreationKit()
    if c == 'status':
        st = ck.status()
        print(f'title:     {ck.title}\nselection: {st.selection}\ncamera:    {st.camera} in {st.cell}')
    elif c == 'arrange':
        ck.focus()
        ck.arrange(a.region)
    elif c == 'shot':
        print(ck.screenshot(a.out, 'main' if a.main else 'render'))
    elif c == 'load':
        for title, texts in ck.load(a.plugins, a.active):
            print(f'dialog {title!r}: {" | ".join(texts)}')
        print(ck.title)
    elif c == 'cell':
        ck.open_cell(a.editor_id)
        print(ck.status().cell)
    elif c == 'refs':
        for edid, fid, typ in ck.references():
            print(f'{fid}  {typ:14} {edid}')
    elif c == 'select':
        ck.focus()
        ck.select(a.editor_id)
        print(ck.status().selection)
    elif c == 'ref':
        if a.pos is None and a.rot is None and a.scale is None:
            d = ck.read_reference(a.editor_id)
        else:
            d = ck.edit_reference(a.editor_id, _axes(a.pos), _axes(a.rot), a.scale)
        print(f'{d.editor_id}: position {d.position} rotation {d.rotation} scale {d.scale}')
    elif c == 'menu':
        ck.menu(a.path)
        if a.list:
            print('\n'.join(ck.menu_items()))
    elif c == 'camera':
        ck.focus()
        if a.action == 'top':
            ck.top_view()
        elif a.action == 'bright':
            ck.bright_light()
        elif a.action == 'zoom':
            ck.zoom(int(a.values[0]))
        elif a.action == 'orbit':
            ck.orbit(float(a.values[0]), float(a.values[1]))
        elif a.action == 'pan':
            ck.pan(float(a.values[0]), float(a.values[1]))
        elif a.action == 'look':
            pivot = ck.look(*map(float, a.values[:3]))
            print('pivot', tuple(round(v) for v in pivot))
        print(ck.camera())
    elif c == 'save':
        return _print_save(ck.save(a.plugin, a.masters))
    elif c == 'place':
        d = ck.place(a.base, a.editor_id, _axes(a.pos), _axes(a.rot), a.scale)
        print(f'{d.editor_id or "(no editor ID)"}: position {d.position} rotation {d.rotation} scale {d.scale}')
    elif c == 'delete':
        ck.delete(a.editor_id)
        print('deleted', a.editor_id)
    elif c == 'compact':
        result = ck.compact_form_ids(a.plugin, a.masters)
        print(result.message)
        return _print_save(result)
    elif c == 'navmesh':
        for title, texts in ck.generate_navmesh():
            print(f'dialog {title!r}: {" | ".join(texts)}')
    return 0


def cmd_ck_run(a):
    """Run the steps file's ck commands in one session: launch if needed, then always close without saving at the
    end, even when a step fails. Save with a `save` step; a failed save check stops the run."""
    from .ck import CKError, CreationKit, lifecycle
    if lifecycle.running() and not lifecycle.read_state():
        print('refused: a Creation Kit that ack did not start is open (it may hold unsaved work): close it first')
        return 2
    lines = [l.strip() for l in Path(a.steps).read_text(encoding='utf8').splitlines()]
    steps = [l for l in lines if l and not l.startswith('#')]
    parser = build_parser()
    parsed = []
    for step in steps:  # parse everything first: a typo should fail before the CK is touched
        args = parser.parse_args(['ck'] + shlex.split(step))
        if args.cmd in ('run', 'launch', 'close'):
            raise SystemExit(f'step {step!r}: run/launch/close are handled by ck run itself')
        parsed.append((step, args))
    code = 0
    ck = CreationKit.launch()
    try:
        for step, args in parsed:
            print(f'> {step}')
            if cmd_ck(args, ck) != 0:
                print(f'step failed: {step}')
                code = 1
                break
    except (CKError, OSError) as e:
        print(f'step failed: {e}')
        code = 1
    finally:
        result = ck.close()
        print(f'Creation Kit {result.outcome} without saving')
    return code


def cmd_xbox(a):
    from . import xbox
    if a.cmd == 'stage':
        print(xbox.stage(Path(a.root), a.plugin))
    elif a.cmd == 'achlist':
        print(f'{a.out}: {xbox.write_achlist(Path(a.root), Path(a.out))} files')
    elif a.cmd == 'unstage':
        print(xbox.unstage(a.plugin, Path(a.keep) if a.keep else None))
    elif a.cmd == 'check':
        rep = xbox.check(Path(a.root), a.plugin, Path(a.dir) if a.dir else None)
        print(rep.summary())
        return 0 if rep.ok else 1
    return 0


def cmd_release(a):
    from . import release
    if a.cmd == 'data':
        rep = release.check_data(Path(a.root) if a.root else None, [Path(p) for p in a.plugin], a.absent)
    else:
        limits = {}
        for spec in a.limit:
            pattern, _, n = spec.rpartition('=')
            if not pattern or not n.isdigit():
                raise SystemExit(f'--limit {spec!r}: expected GLOB=N, e.g. "*tagline*=180"')
            limits[pattern] = int(n)
        rules = [release.CountRule.parse(c) for c in a.count]
        rep = release.check_texts([Path(f) for f in a.files], limits, _data_path(a.plugin) if a.plugin else None,
                                  rules)
    print(rep.summary())
    return 0 if rep.ok else 1


def cmd_papyrus_log(a):
    from ack.game import papyrus_log
    if a.state:
        papyrus_log.set_logging(a.state == 'on')
    print(f'Papyrus logging is {"on" if papyrus_log.is_on() else "off"} ({papyrus_log.ini_path()})')
    print(f'logs: {papyrus_log.logs_dir()}')
    return 0


def build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(prog='ack', description='AgentCreationKit: tools for AI agents working on Bethesda mods')
    sub = ap.add_subparsers(dest='area', required=True)

    sub.add_parser('doctor', help='check the setup: config, game, xEdit, Creation Kit, MO2 (start here)'
                   ).set_defaults(func=cmd_doctor)
    w = sub.add_parser('where', help='where a Data file really is (with MO2: the mod it comes from, or overwrite)')
    w.add_argument('files', nargs='+', help='Data-relative paths, e.g. MyMod.esp or Scripts/MyMod/X.pex')
    w.set_defaults(func=cmd_where)

    x = sub.add_parser('xedit', help='run FO4Edit/xEdit scripts unattended').add_subparsers(dest='cmd', required=True)
    r = x.add_parser('run', help='run a script from ack/xedit/scripts against a plugin')
    r.add_argument('script', help='bundled script name, or path to a .pas template using {{TARGET}} and {{OUT}}')
    r.add_argument('plugin', help='plugin file name as it appears in the Data folder')
    r.add_argument('--save', action='store_true', help='let xEdit save changed plugins when it closes (without this flag nothing is ever written)')
    r.add_argument('--timeout', type=float, default=900)
    r.add_argument('--param', action='append', default=[], metavar='KEY=VALUE',
                   help='fill a {{KEY}} placeholder in the script, e.g. EDITS=path/to/edits.txt')
    r.add_argument('--also-load', action='append', default=[], metavar='PLUGIN',
                   help='also load this plugin after the target (e.g. an add-on that uses it as a master)')
    r.set_defaults(func=cmd_xedit_run)
    x.add_parser('scripts', help='list available scripts').set_defaults(func=cmd_xedit_scripts)

    n = sub.add_parser('navmesh', help="summarise a plugin's navmeshes (bounds, links) through xEdit, read-only")
    n.add_argument('plugin')
    n.add_argument('--island', action='append', metavar='AXISVALUE',
                   help='fail if a navmesh crosses this line, e.g. y-1536 (an area that must stay cut off)')
    n.add_argument('--covered', action='append', metavar='X0,Y0,X1,Y1',
                   help='fail if no navmesh has vertices in this rectangle (a room that must be walkable)')
    n.add_argument('--timeout', type=float, default=600)
    n.set_defaults(func=cmd_navmesh)

    p = sub.add_parser('plugin', help='inspect plugin files').add_subparsers(dest='cmd', required=True)
    i = p.add_parser('info')
    i.add_argument('path')
    i.set_defaults(func=cmd_plugin_info)
    du = p.add_parser('dump', help='one record, its subrecords decoded (positions, scale, faction relations, '
                                   'scripts, keywords, links); the rest as hex')
    du.add_argument('path', help='plugin path, or a file name in the Data folder')
    du.add_argument('records', nargs='+', help='editor IDs, or form IDs in hex as stored in the file')
    du.set_defaults(func=cmd_plugin_dump)
    ov = p.add_parser('override', help="copy a master's records into your plugin as overrides (no xEdit): "
                                       "then change them in Python, or with xEdit's build `set`")
    ov.add_argument('path', help='your plugin: a path, or a file name in the Data folder')
    ov.add_argument('records', nargs='+', help='editor IDs, or form IDs in hex as stored in the master')
    ov.add_argument('--from', dest='source', required=True, help='the file the records come from, e.g. Fallout4.esm')
    ov.add_argument('--replace', action='store_true', help='replace an override the plugin already has with a '
                                                           'fresh copy')
    ov.set_defaults(func=cmd_plugin_override)
    ch = p.add_parser('check', help='masters, navmesh index, light-plugin ID range (the things a CK save breaks), '
                                    'and the base-game records the plugin changes')
    ch.add_argument('path', help='plugin path, or a file name in the Data folder')
    ch.add_argument('--masters', nargs='+', metavar='MASTER', help='the exact master list it must have')
    ch.add_argument('--game', help='game profile (default: config.local.json)')
    ch.add_argument('--overrides', action='store_true', help='list every base-game record it changes (default: '
                                                             'a count per type and the first 10)')
    ch.add_argument('--itm', action='store_true', help="also load its masters from the game's Data folder and "
                                                       'warn about overrides identical to the master (slower)')
    ch.set_defaults(func=cmd_plugin_check)

    nf = sub.add_parser('nif', help='NIF models').add_subparsers(dest='cmd', required=True)
    nd = nf.add_parser('dump', help='the scene tree: nodes, positions, collision, controllers, shapes with vertex '
                                    'counts, layout and bounds')
    nd.add_argument('path', help='a .nif file, or a Data-relative path (loose files only)')
    nd.add_argument('--blocks', action='store_true', help='also list every block with its size')
    nd.add_argument('--strings', action='store_true', help='also list the paths inside blocks (textures, materials)')
    nd.set_defaults(func=cmd_nif_dump)

    gm = sub.add_parser('game', help='run the game to test a mod: launch, console, keys, screenshots, hang check '
                                     '(input goes to the game only when it is in front)'
                        ).add_subparsers(dest='cmd', required=True)
    gl = gm.add_parser('launch', help='start the game (config game_launch, else MO2 or the loader) and wait until '
                                      'it draws; a running game is used as it is')
    gl.add_argument('--coc', metavar='CELL', help='then load into this cell from the main menu')
    gl.add_argument('--timeout', type=float, default=240)
    gm.add_parser('status', help='running, in front, drawing or black, hung')
    gm.add_parser('focus', help='bring the game to the front')
    gc = gm.add_parser('console', help='open the console, run these commands, close it')
    gc.add_argument('commands', nargs='+')
    gc.add_argument('--shot', metavar='PNG', help='capture the console before closing it (to read the replies)')
    gc.add_argument('--pause', type=float, default=0.8, help='seconds after each command')
    gk = gm.add_parser('key', help='press keys (DirectInput scan codes): e, space, tab, esc, w, up, f5 ...')
    gk.add_argument('keys', nargs='+')
    gk.add_argument('--hold', type=float, default=0.08, help='seconds to hold each (e.g. 1.5 to walk)')
    gs = gm.add_parser('shot', help='save the game window as a PNG (refuses a black capture)')
    gs.add_argument('out')
    gw = gm.add_parser('wait', help='wait, then report status (exit 1 if the game hung or exited)')
    gw.add_argument('seconds', type=float)
    gq = gm.add_parser('quit', help='quit through the console (qqq), killing it if it hangs')
    gq.add_argument('--force', action='store_true', help='kill it straight away')
    for p_ in gm.choices.values():
        p_.set_defaults(func=cmd_game)

    b = sub.add_parser('ba2', help='BA2 archives').add_subparsers(dest='cmd', required=True)
    e = b.add_parser('extract')
    e.add_argument('archive')
    e.add_argument('patterns', nargs='+', help=r'glob(s) on archive paths, e.g. meshes\effects\laser*')
    e.add_argument('--out', required=True)
    e.set_defaults(func=cmd_ba2_extract)
    bp = b.add_parser('pack', help='make a PC archive with Archive2, stamped so every game version reads it')
    bp.add_argument('root', help='a folder laid out like Data (Scripts/, Meshes/, Textures/ ...)')
    bp.add_argument('out', help='the archive, e.g. "dist/MyMod - Main.ba2"')
    bp.add_argument('folders', nargs='*', help='folders of root to pack (default: all but Textures; '
                                               'with --textures: Textures)')
    bp.add_argument('--textures', action='store_true', help='a texture (DDS) archive: "MyMod - Textures.ba2"')
    bp.add_argument('--keep-version', action='store_true', help="leave Archive2's version number (8: next-gen only)")
    bp.set_defaults(func=cmd_ba2_pack)
    bi = b.add_parser('info', help='version, kind, file count and texture tile modes (8 = PC layout)')
    bi.add_argument('archive')
    bi.add_argument('--files', action='store_true', help='list every file')
    bi.set_defaults(func=cmd_ba2_info)

    pa = sub.add_parser('papyrus', help="compile Papyrus scripts with the Creation Kit's compiler"
                        ).add_subparsers(dest='cmd', required=True)
    pc = pa.add_parser('compile', help='compile scripts against the vanilla sources (never the script extender '
                                       "'s unless --f4se)")
    pc.add_argument('source', help='the source root whose subfolders are namespaces (e.g. source/User)')
    pc.add_argument('scripts', nargs='*', help='script names with ":" namespaces, e.g. MyMod:MyScript '
                                               '(default: every .psc under source)')
    pc.add_argument('--out', required=True, help='where the .pex files go, e.g. data/Scripts')
    pc.add_argument('--import', dest='imports', action='append', default=[], metavar='DIR',
                    help='more source folders to compile against (before the vanilla ones)')
    pc.add_argument('--debug', action='store_true', help='keep Debug calls (release builds strip them: in Fallout 4 all of them, Notification and MessageBox too)')
    pc.add_argument('--f4se', action='store_true', help="compile against F4SE's script sources (the mod will "
                                                        'need F4SE)')
    pc.set_defaults(func=cmd_papyrus_compile)

    k = sub.add_parser('ck', help='drive a running Creation Kit').add_subparsers(dest='cmd', required=True)
    k.add_parser('launch', help='start the Creation Kit (if needed) and wait until it is ready')
    cl = k.add_parser('close', help='close the Creation Kit WITHOUT saving (only one ack launched, unless --force)')
    cl.add_argument('--force', action='store_true', help="also close a CK ack did not start (loses its unsaved work)")
    rn = k.add_parser('run', help='run a file of ck commands (one per line) in one session, then always close it '
                                  'without saving, even if a step fails')
    rn.add_argument('steps')
    k.add_parser('status', help='active file, selection, camera position')
    ar = k.add_parser('arrange', help='bring to front; big render window, Cell View and Object Window on the left')
    ar.add_argument('--region', nargs=4, type=int, metavar=('X', 'Y', 'W', 'H'),
                    help='lay out in this screen rectangle (default: config ck_region, else maximised)')
    s_ = k.add_parser('shot', help='screenshot the render window (brings the CK to the front)')
    s_.add_argument('out')
    s_.add_argument('--main', action='store_true', help='the whole CK window instead')
    l_ = k.add_parser('load', help='File > Data: load exactly these plugins')
    l_.add_argument('plugins', nargs='+')
    l_.add_argument('--active')
    c_ = k.add_parser('cell', help='open an interior cell in the render window')
    c_.add_argument('editor_id')
    k.add_parser('refs', help='references in the loaded cell')
    se = k.add_parser('select', help='select a reference and move the camera to it')
    se.add_argument('editor_id')
    rf = k.add_parser('ref', help="read a reference, or set its position/rotation/scale ('_' keeps an axis)")
    rf.add_argument('editor_id')
    rf.add_argument('--pos', nargs=3, metavar=('X', 'Y', 'Z'))
    rf.add_argument('--rot', nargs=3, metavar=('X', 'Y', 'Z'))
    rf.add_argument('--scale', type=float)
    pl = k.add_parser('place', help='drag a base object from the Object Window into the cell, then set it up')
    pl.add_argument('base', help='base object editor ID')
    pl.add_argument('--editor-id')
    pl.add_argument('--pos', nargs=3, metavar=('X', 'Y', 'Z'))
    pl.add_argument('--rot', nargs=3, metavar=('X', 'Y', 'Z'))
    pl.add_argument('--scale', type=float)
    de = k.add_parser('delete', help='delete a reference from the loaded cell')
    de.add_argument('editor_id')
    m_ = k.add_parser('menu', help="run a menu command, e.g. 'View/Top' or 'Finalize Cell NavMeshes'")
    m_.add_argument('path')
    m_.add_argument('--list', action='store_true', help='also print every menu path')
    ca = k.add_parser('camera', help='top | bright | zoom N (positive = in) | pan DX DY | orbit DX DY (pixels; Shift+mouse around the selection) | look YAW PITCH [DISTANCE] (degrees: bearing from the selection, 0 = north; elevation, 90 = overhead)')
    ca.add_argument('action', choices=['top', 'bright', 'zoom', 'pan', 'orbit', 'look'])
    ca.add_argument('values', nargs='*')
    sv = k.add_parser('save', help='File > Save, then check the saved plugin (masters, navmesh index, light IDs)')
    k.add_parser('navmesh', help='Recast navmesh for the loaded cell, then finalize')
    co = k.add_parser('compact', help='Compact Active File Form IDs (renumbers a CK-edited ESL into its ID range). '
                                      'It writes the file itself, so it is checked like save')
    for p_ in (sv, co):
        p_.add_argument('--plugin', help='the active file, if ack cannot tell')
        p_.add_argument('--masters', nargs='+', metavar='MASTER', help='the exact master list it must have')
    for p_ in k.choices.values():
        p_.set_defaults(func=cmd_ck)

    rc = sub.add_parser('recorder', help='debug recorder: a test-only plugin whose quest script logs what happens in '
                                         'game').add_subparsers(dest='cmd', required=True)
    rn_ = rc.add_parser('new', help='write the recorder script (from the template) and its build spec, and print '
                                    'the steps to build it')
    rn_.add_argument('master', help="the mod's plugin, e.g. \"My Mod.esp\" (the recorder's master)")
    rn_.add_argument('--namespace', required=True, help='script namespace for the recorder, e.g. MyModDebug')
    rn_.add_argument('--source', required=True, help="the mod's Papyrus source root (e.g. source/User)")
    rn_.add_argument('--out', required=True, help='where the build spec goes (e.g. work)')
    rn_.add_argument('--log', help='user log name (default: the namespace)')
    rn_.set_defaults(func=cmd_recorder)

    xb = sub.add_parser('xbox', help="Xbox archives for Bethesda.net: stage files for the Creation Kit's Generate, "
                                     'its import list, check what it made, unstage').add_subparsers(dest='cmd',
                                                                                                   required=True)
    xs = xb.add_parser('stage', help='copy ROOT into Data for Generate (recorded, refuses to overwrite) and write '
                                     'the import list')
    xa = xb.add_parser('achlist', help="write Generate's import list (the CK's format) for ROOT")
    xa.add_argument('--out', required=True)
    xc = xb.add_parser('check', help='check the _xbox archives: every file of ROOT, nothing else (vanilla scripts '
                                     'Generate adds), textures tiled for Xbox')
    xc.add_argument('--dir', help="folder holding the archives (default: the game's Data)")
    xu = xb.add_parser('unstage', help='remove the staged files from Data and move the _xbox archives out')
    xu.add_argument('--keep', help='where the _xbox archives go (default: work_dir/xbox/<plugin>)')
    for p_ in (xs, xa, xc):
        p_.add_argument('root', help="the mod's loose files laid out like Data (as in its PC archives)")
    for p_ in (xs, xc, xu):
        p_.add_argument('--plugin', required=True, help='the plugin the archives belong to, e.g. "My Mod.esp"')
    for p_ in xb.choices.values():
        p_.set_defaults(func=cmd_xbox)

    rl = sub.add_parser('release', help='checks before a release: the game folder, the upload texts'
                        ).add_subparsers(dest='cmd', required=True)
    rd = rl.add_parser('data', help="is Data the release build: loose files, plugins, no test files, no Xbox "
                                    'archives or staging left')
    rd.add_argument('root', nargs='?', help="the release's loose files laid out like Data")
    rd.add_argument('--plugin', action='append', default=[], metavar='PATH',
                    help='a release plugin (e.g. dist/PC/MyMod.esp): its copy in Data must be identical')
    rd.add_argument('--absent', action='append', default=[], metavar='NAME',
                    help='a file that must not be in Data (a test plugin)')
    rt = rl.add_parser('texts', help='upload texts: length limits (Bethesda.net 1,988 and 180, Nexus 255), and '
                                     'numbers next to a phrase against the plugin')
    rt.add_argument('files', nargs='+')
    rt.add_argument('--limit', action='append', default=[], metavar='GLOB=N',
                    help='a limit for files whose name matches GLOB (also: a name ending in _N)')
    rt.add_argument('--plugin', help='the plugin to count in, for --count')
    rt.add_argument('--count', action='append', default=[], metavar='KEY=SIG:FIELD:GLOB',
                    help="e.g. \"Parryin'=OMOD:FULL:CLM: Parryin' (*\": numbers near KEY must be that count")
    for p_ in rl.choices.values():
        p_.set_defaults(func=cmd_release)

    pl = sub.add_parser('papyrus-log', help="switch the game's Papyrus script log on/off (its custom ini, e.g. Fallout4Custom.ini)")
    pl.add_argument('state', nargs='?', choices=['on', 'off'], help='omit to show the current state')
    pl.set_defaults(func=cmd_papyrus_log)
    return ap


def main(argv=None):
    a = build_parser().parse_args(argv)
    if a.area != 'ck':
        return a.func(a)
    from .ck import CKError
    try:
        return a.func(a)
    except CKError as e:
        print(f'error: {e}')
        return 1


if __name__ == '__main__':
    sys.exit(main())
