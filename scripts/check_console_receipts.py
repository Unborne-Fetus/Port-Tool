"""Require the complete gameplay matrix before reporting a successful CI job."""
import json
import os
import sys
from pathlib import Path

NEW = {'nds', 'genesis', 'sega-cd', 'sega-32x', 'saturn', 'dreamcast',
       'ps1', 'ps2', 'psp', 'pce', 'neogeo'}
EXISTING = {'gb', 'gbc', 'gba', 'snes', 'sms', 'game-gear'}


def verify(folder, target):
    expected = NEW | (EXISTING if target == 'web' else set())
    if {p.name for p in folder.glob('*.json')} != {f'{target}-{p}.json' for p in expected}:
        raise ValueError('Missing or unexpected console receipts')
    rows = ['| System | Test | Audio | Input SHA-256 |', '|---|---|---|---|']
    for platform in sorted(expected):
        record = json.loads((folder / f'{target}-{platform}.json').read_text())
        if (record['platform'] != platform or record['target'] != target
                or record['general_console_compatibility'] is not False
                or record['cpu_interpreter'] is not False
                or not all(record[k] is True for k in
                           ('analyzed', 'recovered', 'compiled', 'launched', 'gameplay_tested'))):
            raise ValueError(f'Incomplete evidence for {platform}')
        checks = record['checks']
        if platform in EXISTING:
            required = ['actual_canvas_rendered', 'keyboard_changes_guest_behavior',
                        'guest_goal_or_directional_tile_outcome', 'no_external_requests']
        elif target == 'web':
            required = ['file_scheme_opened', 'no_rom_picker_or_external_requests',
                        'canvas_matches_guest_graphics', 'keyboard_moves_guest_player',
                        'guest_goal_changes_color', 'indexeddb_snapshot_survives_reload']
        else:
            required = ['native_exe_launched', 'keyboard_changes_guest_gameplay',
                        'gdi_client_contains_guest_pixels', 'file_snapshot_restores_frame']
        if platform == 'nds':
            required.append('ds_touch' if target == 'windows' else 'ds_touch_draws_from_arm7_adc')
        if not all(checks[k] for k in required):
            raise ValueError(f'Incomplete player check for {platform}')
        scope = record.get('classification', 'Existing browser demo')
        rows.append(f"| {platform} | {scope} | {record['audio']} | `{record['input_sha256']}` |")
    return '\n'.join(rows) + '\n'


if __name__ == '__main__':
    result = verify(Path(sys.argv[1]), sys.argv[2])
    print(result)
    if 'GITHUB_STEP_SUMMARY' in os.environ:
        with open(os.environ['GITHUB_STEP_SUMMARY'], 'a', encoding='utf-8') as stream:
            stream.write(result)
