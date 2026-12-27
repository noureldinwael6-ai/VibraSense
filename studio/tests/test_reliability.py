"""Offline regressions for slow setup, reference capture and guided recovery."""
from types import SimpleNamespace

import pytest

from app import adaptive, hold, raw_recording, recording_limits, storage
from test_adaptive import attach
from test_hold2 import sketch
from test_m1_acquisition import experiment, lab


def clock(monkeypatch):
    now = [100.]
    monkeypatch.setattr(recording_limits, 'time', SimpleNamespace(
        monotonic=lambda: now[0], time=lambda: 1700000000 + now[0]))
    return now


@pytest.mark.parametrize('enhanced', [True, False])
def test_start_and_resume_budget(lab, monkeypatch, enhanced):
    now = clock(monkeypatch)
    journal = raw_recording.Journal(12, 1, 'FAKE', 'TEST')
    limit = recording_limits.CaptureLimits(journal, recording_limits.validate(
        dict(duration_s=3, pre_s=0, post_s=1)), False)
    now[0] += 15
    limit.confirmed(journal)
    journal.configure({'test': True} if enhanced else None)
    assert limit.due(0) is None
    assert limit.due(recording_limits.MAX_ROWS) == 'ROW_LIMIT'
    journal.close()
    now[0] += 2
    journal = raw_recording.Journal(12, 1, 'FAKE', 'TEST')
    try:
        resumed = recording_limits.CaptureLimits(journal, None, True)
        journal.configure({'test': True} if enhanced else None)
        assert resumed.progress()['remaining_s'] == 1
        assert journal.db.execute("SELECT count(*) FROM events WHERE kind='capture_started'").fetchone()[0] == 1
        now[0] += 1
        assert resumed.due(0) == 'DURATION'
    finally:
        journal.close()


def test_delayed_start_stretch(sketch, monkeypatch):
    host, port = sketch
    now = clock(monkeypatch)
    event, configure = raw_recording.Journal.event, raw_recording.Journal.configure

    def delayed(self, kind, detail):
        if kind == 'start':
            now[0] += 16
        event(self, kind, detail)

    def sync(self, settings):
        now[0] += 5
        configure(self, settings)

    monkeypatch.setattr(raw_recording.Journal, 'event', delayed)
    monkeypatch.setattr(raw_recording.Journal, 'configure', sync)
    monkeypatch.setattr(hold, 'LIMIT', 0.)
    attach(port, host, 'STRETCH')
    eid = experiment(release_mm=30)
    host.capture_reference('EQ', 30, eid)
    result = host.capture_reference('STRETCH', 30, eid)
    assert result['raw_hold'] and result['fresh_samples'] >= adaptive.HOLD_ROWS
    assert result['diagnostic_hold'] and not result['window_verified']
    assert host.refs['positive_mm'] == 30 and host.next_reference == 'ARM'
    assert storage.get_experiment(eid)['metadata']['last_measured_mm'] == 30
    assert host._raw_limits.reason == 'WINDOW'

def test_distinct_plateau_with_small_side_motion():
    import numpy as np
    from app.bench.signal import stable
    eq = np.array([2018., 3700., 7000.])
    direction = np.array([0., 0., 2100.])
    data = np.tile(eq+direction,(60,1))
    data[:,0] = np.repeat([1955,2018,2081],20)
    assert not stable(data,eq,np.ones(3),direction)['ready']
    for saved in [direction,None]:
        cue = adaptive.cue_check(data,eq,np.ones(3),saved)
        assert cue['ready'] and cue['mode']=='projected_diagnostic'
        for invalid in (data+[0,0,-2100],data+np.linspace(0,1,60)[:,None]*[0,0,220],
                        data+np.linspace(0,1,60)[:,None]*[350,0,0]):
            assert not adaptive.cue_check(invalid,eq,np.ones(3),saved)['ready']
    wrong = np.tile(eq+direction*.6,(60,1))
    assert not adaptive.cue_check(wrong,eq,np.ones(3),direction)['ready']
