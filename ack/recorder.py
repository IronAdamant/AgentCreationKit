"""A debug recorder for a mod: a separate, test-only plugin with one start-game-enabled quest whose script writes
what happens in game to its own log (Logs/Script/User/<name>.0.log). Kept out of the mod itself, so the release
never carries test code, and kept around after a release for the next round of testing.

    python -m ack recorder new "My Mod.esp" --namespace MyModDebug --source source/User --out work

writes source/User/MyModDebug/RecorderScript.psc (from ack/templates/recorder) and work/MyModDebug_spec.txt (the
plugin, for build.pas), and prints the steps to build and use it. It never overwrites a script you have edited.

The pattern comes from Sandbox Room, where a recorder logging each spawn's factions, combat target and the hits
between spawns found a race between two script events that no amount of watching the game would have shown.
"""
from __future__ import annotations

from pathlib import Path

from . import games

TEMPLATE = Path(__file__).parent / 'templates' / 'recorder' / 'RecorderScript.psc'


def plugin_name(master: str) -> str:
    stem = Path(master).stem
    return f'{stem} - Debug.esp'


def script_source(namespace: str, mod: str, plugin: str, log: str, game: games.Game) -> str:
    text = TEMPLATE.read_text(encoding='utf8')
    for k, v in {'NAMESPACE': namespace, 'MOD': mod, 'PLUGIN': plugin, 'LOG': log, 'MY_GAMES': game.my_games}.items():
        text = text.replace('{{' + k + '}}', v)
    return text


def spec(master: str, plugin: str, namespace: str, log: str, game: games.Game) -> list[str]:
    quest = f'{namespace}_Recorder'
    script = f'{namespace}:RecorderScript'
    lines = [f'# {plugin}: debug recorder for {master} (python -m ack recorder new); test only, never packaged',
             f'file | {plugin}']
    for m in list(game.masters) + [master]:
        lines.append(f'master | {m}')
    lines += [f'header | SNAM | Debug recorder for {master}: testing only, logs to Logs/Script/User/{log}.0.log',
              f'new | QUST | {quest}',
              f'set | {quest} | FULL | {Path(master).stem} Debug Recorder',
              f'set | {quest} | DNAM\\Flags | 1',
              f'script | {quest} | {script}',
              f'# add properties your Poll() needs, e.g.: prop | {quest} | {script} | Zones | Array of Object | @MyZone01',
              f'prunerecords | {namespace}_']
    return lines


def new(master: str, namespace: str, source: Path, out: Path, game: games.Game, log: str | None = None) -> str:
    """Write the script and the spec; returns the steps to take next."""
    log = log or namespace
    plugin = plugin_name(master)
    psc = source / namespace / 'RecorderScript.psc'
    notes = []
    if psc.exists():
        notes.append(f'kept {psc} (it exists; delete it to start again from the template)')
    else:
        psc.parent.mkdir(parents=True, exist_ok=True)
        psc.write_text(script_source(namespace, Path(master).stem, plugin, log, game), encoding='utf8')
        notes.append(f'wrote {psc}')
    out.mkdir(parents=True, exist_ok=True)
    spec_file = out / f'{namespace}_spec.txt'
    spec_file.write_text('\n'.join(spec(master, plugin, namespace, log, game)) + '\n', encoding='utf8')
    notes.append(f'wrote {spec_file}')
    scripts_out = '<your Data/Scripts or staging folder>'
    steps = [
        f'1. Edit Poll() in {psc.name} to watch what you are testing.',
        f'2. Compile it with traces kept: python -m ack papyrus compile "{source}" {namespace}:RecorderScript '
        f'--out {scripts_out} --debug',
        f'3. Build the plugin (game closed): python -m ack xedit run build "{plugin}" --save '
        f'--param SPEC="{spec_file.resolve()}" --also-load "{master}"',
        f'4. Enable {plugin} after {master} in your mod manager; python -m ack papyrus-log on',
        f'5. Play the test; read Documents/My Games/{game.my_games}/Logs/Script/User/{log}.0.log',
        f'Keep {plugin} and the {namespace} scripts out of your release archives.']
    return '\n'.join(notes + [''] + steps)
