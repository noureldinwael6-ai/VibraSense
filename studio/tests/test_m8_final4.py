"""Guided RAW1 against the original FINAL4 five-column input contract."""
from types import SimpleNamespace

import numpy as np
import pytest

from app.recording_workflow import _legacy
from engines.v4 import final4


@pytest.fixture
def recording():
    i = np.arange(900)
    # Wrap inside the selected span, with a nonzero fractional millisecond at its start.
    us = 2**32-1_357_411 + i*10000 + (i % 3)*219
    t = np.maximum(0, us-us[160])*1e-6
    x = np.zeros((len(i), 3))
    x[:,0] = 1200 + np.rint(900*np.exp(-.55*t)*np.cos(2*np.pi*1.5*t))
    x[:60,0] = 1200
    status = np.ones(len(i), dtype=int)
    status[221] = 5  # Fresh vector with skipped conversion advisory.
    trace = SimpleNamespace(meta=dict(session_complete=True,configuration=dict(configuration_matches=True)),
                            us=us,x=x,status=status,flags=['']*len(i))
    trace.flags[221] = 'SKIPPED_CONVERSION'
    eq = dict(id='rest',status='estimated',used_start=0,used_stop=60,xyz=[1200,0,0])
    hold = dict(id='held',equilibrium_id='rest',status='estimated',used_start=60,used_stop=160,xyz=[2100,0,0])
    return trace,160,dict(start=61,stop=865),eq,hold


def test_final4_matches_original_input_and_preserves_source(recording,monkeypatch):
    trace,row,window,eq,hold = recording
    original = [a.copy() for a in (trace.us,trace.x,trace.status)]
    rows = [(int((trace.us[i]-trace.us[61])//1000),*map(int,trace.x[i]),int(trace.status[i]))
            for i in range(61,865)]
    analyze = final4.analyze
    expected = analyze(rows,eq['xyz'])
    assert expected['period_s'] == pytest.approx(1/1.5,abs=.025)
    assert expected['observed_decay_index_per_s'] is not None
    def check_input(frame,reference):
        assert frame == rows and reference == eq['xyz']
        return analyze(frame,reference)
    monkeypatch.setattr(final4,'analyze',check_input)
    result = _legacy(*recording)
    assert (result['start'],result['stop'],result['selected_row']) == (61,865,row)
    assert result['hold_id']==hold['id'] and result['equilibrium_id']==eq['id']
    assert not result['qualified']
    for key in ('model','quality_flags','flags','frequency_screened','sample_rate_hz',
                'period_s','frequency_hz','observed_decay_index_per_s'):
        assert result[key] == expected[key]
    for before,after in zip(original,(trace.us,trace.x,trace.status)):
        np.testing.assert_array_equal(before,after)


@pytest.mark.parametrize('fault',['mismatch','stale','overflow','missing','plateau','collision','gap','range','short'])
def test_final4_rejects_unsupported_inputs_before_dispatch(recording,monkeypatch,fault):
    trace,row,window,eq,hold = recording
    if fault=='mismatch':hold['equilibrium_id']='previous'
    if fault=='stale':trace.status[220]=0
    if fault=='overflow':trace.status[220]=3
    if fault=='missing':trace.x[220]=np.nan
    if fault=='plateau':trace.flags[220]='POSSIBLE_NONLINEARITY'
    if fault=='collision':trace.us[62]=trace.us[61]+200
    if fault=='gap':
        # Exactly 15,001 us, which becomes 15 ms in the legacy frame.
        trace.us[220:]+=4782
        ms=(trace.us-trace.us[61])//1000
        assert trace.us[220]-trace.us[219]==15001 and ms[220]-ms[219]==15
    if fault=='range':trace.x[220,2]=18000
    if fault=='short':window['stop']=row+49
    monkeypatch.setattr(final4,'analyze',lambda *_:pytest.fail('Unsupported slice reached FINAL4'))
    result = _legacy(*recording)
    assert result['unavailable'] and 'period_s' not in result
