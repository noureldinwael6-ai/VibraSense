"""Offline handoff integrity. Use only the packaged files and temporary copies."""
import hashlib
from pathlib import Path
import posixpath
import re
from zipfile import ZipFile

import pytest

ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture
def packet(monkeypatch):
    monkeypatch.syspath_prepend(str(ROOT/'tools/m8'))
    import commissioning_packet
    return commissioning_packet


def test_published_packet_and_offline_links(packet):
    with ZipFile(packet.PACKET) as archive:
        assert archive.testzip() is None
        names = archive.namelist()
        assert 'Physical verification PENDING' in archive.read('START HERE.txt').decode()
        sums = archive.read('SHA256SUMS.txt').decode().splitlines()
        assert sums == [hashlib.sha256(archive.read(n)).hexdigest()+'  '+n
                        for n in names if n != 'SHA256SUMS.txt']
        for name in names:
            if name.endswith('.md'):
                for link in re.findall(r'\]\(([^)]+)\)', archive.read(name).decode()):
                    if not link.startswith(('https://', '#')):
                        target = posixpath.join(posixpath.dirname(name), link.split('#')[0])
                        assert posixpath.normpath(target) in names
    for launcher in ('Start VibraSense Dev.bat', 'Check VibraSense Dev.bat', 'New commissioning attempt.bat'):
        assert (ROOT/launcher).is_file()


def paired_sources(packet, tmp_path):
    # Packet drift has to start from the matching historical sketch. The
    # current capture firmware has a different manifest and additional headers.
    with ZipFile(packet.PACKET) as archive:
        for source in packet.FILES:
            dest = tmp_path/source
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_bytes(archive.read(source))
        (tmp_path/'studio/docs/M8_HANDOFF.txt').write_bytes(archive.read('START HERE.txt'))


@pytest.mark.parametrize('change', ['extra', 'missing', 'changed'])
def test_packet_rejects_drift_and_preserves_existing_file(packet, tmp_path, change):
    paired_sources(packet, tmp_path)
    expected = packet.contents(tmp_path)
    packet.verify(packet.PACKET, expected)
    edited = expected.copy()
    if change == 'extra':
        edited['unrelated.txt'] = b'unexpected'
    elif change == 'missing':
        del edited['START HERE.txt']
    else:
        edited['START HERE.txt'] = b'X'+edited['START HERE.txt'][1:]
    path = tmp_path/'test.zip'
    packet.build_packet(path, edited)
    with pytest.raises(ValueError):
        packet.verify(path, expected)
    before = path.read_bytes()
    with pytest.raises(FileExistsError):
        packet.build_packet(path, expected)
    assert path.read_bytes() == before


@pytest.mark.parametrize('name', ['studio/firmware/VibraSense7/raw1.h', 'evidence/m8/2d/preflight/windows.log'])
def test_inconsistent_firmware_evidence_blocks_assembly(packet, tmp_path, name):
    paired_sources(packet, tmp_path)
    (tmp_path/name).write_bytes(b'mismatch')
    with pytest.raises(ValueError, match='Sketch|Firmware'):
        packet.contents(tmp_path)
