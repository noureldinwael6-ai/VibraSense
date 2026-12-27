"""Check commissioning sheets using only disposable directories and no instrument."""
from datetime import datetime
import os
from pathlib import Path
import subprocess
import sys

import pytest

ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture
def helper(monkeypatch):
    monkeypatch.syspath_prepend(str(ROOT/'tools/m8'))
    import new_attempt
    return new_attempt


def test_same_second_preserves_failed_attempt(helper, tmp_path):
    when = datetime.fromisoformat('2026-12-13T14:01:25+02:00')
    first = helper.create_sheet(tmp_path, when)
    with first.open('a', encoding='utf-8') as log:
        log.write('\nStopped before START. No recording ID.\n')
    original = first.read_bytes()
    second = helper.create_sheet(tmp_path, when)
    assert first != second and first.read_bytes() == original
    title, body = second.read_text(encoding='utf-8-sig').split('\n\n', 1)
    assert second.stem in title and when.isoformat() in title
    assert body == helper.GUIDE.read_text(encoding='utf-8')


@pytest.mark.parametrize('profile', [None, '', 'relative'])
def test_missing_or_relative_profile_fails_closed(helper, profile, tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    with pytest.raises(ValueError, match='LOCALAPPDATA'):
        helper.create_sheet(profile, datetime.now().astimezone())
    assert not list(tmp_path.iterdir())


def test_editor_failure_keeps_sheet(helper, tmp_path, monkeypatch, capsys):
    monkeypatch.setenv('LOCALAPPDATA', str(tmp_path))
    monkeypatch.setattr(sys, 'argv', ['new_attempt.py'])

    def unavailable(command):
        assert command[0] == 'notepad.exe' and Path(command[1]).is_file()
        raise OSError('editor unavailable')

    monkeypatch.setattr(subprocess, 'Popen', unavailable)
    with pytest.raises(SystemExit, match='editor unavailable'):
        helper.main()
    sheet, = tmp_path.rglob('*.txt')
    assert str(sheet) in capsys.readouterr().out
    assert 'Outcome (blocked / failed / partial / complete)' in sheet.read_text(encoding='utf-8-sig')


@pytest.mark.skipif(os.name != 'nt', reason='Windows batch shortcut')
def test_windows_shortcut_writes_only_to_dev_profile(tmp_path):
    profile = tmp_path/'Bench operator'
    subprocess.run(['cmd.exe', '/d', '/c', 'call', 'New commissioning attempt.bat', '--no-open'],
                   cwd=ROOT, env=dict(os.environ, LOCALAPPDATA=str(profile)),
                   stdin=subprocess.DEVNULL, check=True, timeout=10)
    sheet, = [f for f in profile.rglob('*') if f.is_file()]
    assert sheet.parent == profile/'VibraSenseCodex-M8-Dev'/'commissioning'
    content = sheet.read_text(encoding='utf-8-sig')
    interface = (ROOT/'studio/web/app.js').read_text(encoding='utf-8')
    for control in ('Start guided recording', 'Mark equilibrium', 'Mark − hold', 'Mark + hold',
                    'Mark release', 'Stop and save', 'Analyze and review', 'Review release',
                    'Resume transfer', 'Repeat recording'):
        assert control in content and control in interface
