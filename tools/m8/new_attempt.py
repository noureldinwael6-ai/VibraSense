"""Create one independent commissioning sheet before connecting the instrument."""
import argparse
from datetime import datetime
from itertools import count
import os
from pathlib import Path
import subprocess

GUIDE = Path(__file__).resolve().parents[2]/'studio/docs/M8_COMMISSIONING.txt'


def create_sheet(local_app_data, when):
    if not local_app_data or not Path(local_app_data).is_absolute():
        raise ValueError('LOCALAPPDATA must identify the Windows user profile.')
    folder = Path(local_app_data)/'VibraSenseCodex-M8-Dev'/'commissioning'
    guide = GUIDE.read_text(encoding='utf-8')
    folder.mkdir(parents=True, exist_ok=True)
    for sequence in count(1):
        name = f'attempt-{when:%Y%m%d-%H%M%S}-{sequence:02d}'
        path = folder/(name+'.txt')
        try:
            stream = path.open('x', encoding='utf-8-sig')
        except FileExistsError:
            continue
        with stream:
            stream.write(f'{name}  |  Created {when.isoformat(timespec="seconds")}\n\n')
            stream.write(guide)
        return path


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--no-open', action='store_true', help='Create the file without opening Notepad.')
    args = parser.parse_args()
    try:
        sheet = create_sheet(os.environ.get('LOCALAPPDATA'), datetime.now().astimezone())
    except (OSError, ValueError) as exc:
        raise SystemExit(f'Could not create a commissioning sheet. {exc}') from exc
    print('Created', sheet, flush=True)
    if not args.no_open:
        try:
            subprocess.Popen(['notepad.exe', str(sheet)])
        except OSError as exc:
            raise SystemExit(f'Open the saved file above manually. {exc}') from exc


if __name__ == '__main__':
    main()
