"""Offline commissioning checks must fail before reporting a partial setup as ready."""
import json
import os
from pathlib import Path

import pytest


@pytest.fixture
def checks(monkeypatch):
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[2]/'tools/m8'))
    import check_dev
    return check_dev


@pytest.mark.skipif(os.name != 'nt', reason='Windows launcher')
def test_build_mismatch_stops_before_launch(checks, monkeypatch, tmp_path):
    import verify_firmware
    manifest = tmp_path/'manifest.json'
    manifest.write_text(json.dumps({'fqbn': 'original'}), encoding='utf8')
    monkeypatch.setattr(checks, 'MANIFEST', manifest)
    monkeypatch.setattr(verify_firmware, 'inspect', lambda work: {'fqbn': 'changed'})
    monkeypatch.setattr(checks.subprocess, 'Popen', lambda *a, **kw: pytest.fail('Unexpected launch'))
    with pytest.raises(ValueError, match='differs'):
        checks.main(commissioning=True)


@pytest.mark.parametrize('image', [
    b'|M1|%lu|RAW1\n\x00EVID1', b'|M1|%lu|EVID1\n', b'|M1|%lu|RAW1|EVID10\n',
])
def test_require_both_capabilities_in_one_reply(checks, monkeypatch, tmp_path, image):
    import verify_firmware
    manifest = tmp_path/'manifest.json'
    manifest.write_text('{}', encoding='utf8')
    monkeypatch.setattr(verify_firmware, 'inspect', lambda work: {})
    (tmp_path/'build').mkdir()
    (tmp_path/'build'/(verify_firmware.NAME+'.bin')).write_bytes(image)
    with pytest.raises(ValueError, match='RAW1 or EVID1'):
        checks.check_firmware(tmp_path, manifest)


def test_wrong_method_for_guided_review(checks):
    paths = {'/api/raw/'+name: {'post': {}} for name in ('start','resume','mark','stop')}
    paths['/api/raw/archives'] = {'get': {}}
    run = '/api/raw/{boot_id}/{recording_id}/'
    paths[run+'release'] = paths[run+'references'] = {'get': {}, 'post': {}}
    paths[run+'workflow'] = {'post': {}}
    with pytest.raises(ValueError, match='Missing GET .*/workflow'):
        checks.check_routes({'paths': paths})
