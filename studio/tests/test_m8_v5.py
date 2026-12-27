"""Original V5 replay on disposable, already decoded RAW1 observations."""
from types import SimpleNamespace

import numpy as np
import pytest

from app.recording_workflow import _v5
from engines.v6 import analysis_v5


@pytest.fixture
def recording():
    i = np.arange(1800)
    us = 2**32-45_000+i*10000+(i%2)*213
    t = np.maximum(0, us-us[100])*1e-6
    x = np.zeros((len(i),3))
    x[:,0] = np.rint(1100*np.exp(-.4*t)*np.cos(2*np.pi*1.6*t))
    x[:50,0] = np.tile([-5,5],25)
    x[280,2] = 450
    trace = SimpleNamespace(meta=dict(session_complete=True,configuration=dict(configuration_matches=True)),
                            us=us,x=x,status=np.ones(len(i),dtype=int),flags=['']*len(i))
    eq = dict(id='eq',status='estimated',used_start=0,used_stop=50,xyz=[0,0,0])
    hold = dict(id='hold',equilibrium_id='eq',status='estimated',used_start=50,used_stop=100,xyz=[1100,0,0])
    return trace,100,dict(start=100,stop=len(i)),eq,hold


def test_v5_reproduces_native_seven_column_capture(recording):
    trace,_,_,eq,hold = recording
    trace.status[300] = 5
    original = trace.x.copy()
    actual = _v5(*recording)
    assert (actual['start'],actual['stop']) == (50,1601)
    rows = [(j, int(trace.us[i]-trace.us[50]), *map(int,trace.x[i]), int(trace.status[i]), 1)
            for j,i in enumerate(range(50,1601))]
    native,_ = analysis_v5.prepare(dict(count=len(rows),onset=50,reason='COMPLETE',
        eq=eq['xyz'],held=hold['xyz'],eq_sd=[5*np.sqrt(50/49),0,0],temp_start=None,temp_end=None),rows)
    assert not native['fatal'] and not actual['qualified']
    for key in ('sample_rate_hz','period_s','frequency_hz','magnetic_decay_index_per_s','E5_signal_s'):
        assert native[key] is not None and actual[key] == pytest.approx(native[key],rel=1e-12)
    assert actual['repair_rows']['z']==[280] and native['repair_indices']['z']==[230]
    assert any('skipped conversions' in w for w in actual['warnings'])
    np.testing.assert_array_equal(trace.x,original)


@pytest.mark.parametrize('fault',['incomplete','settings','mismatch','short','missing','overflow','clock','plateau','unstable'])
def test_v5_withholds_bad_input(recording,fault):
    trace,_,window,_,hold = recording
    if fault=='incomplete':trace.meta['session_complete']=False
    if fault=='settings':trace.meta['configuration']=None
    if fault=='mismatch':hold['equilibrium_id']='another'
    if fault=='short':window['stop']=1100
    if fault=='missing':trace.x[250]=np.nan
    if fault=='overflow':trace.status[250]=3
    if fault=='clock':trace.us[75]-=20000
    if fault=='plateau':trace.flags[250]='POSSIBLE_NONLINEARITY'
    if fault=='unstable':trace.x[50:100,0]=880
    result = _v5(*recording)
    assert result['unavailable'] and not result['qualified']
    assert 'period_s' not in result and 'E5_signal_s' not in result
    if fault=='unstable':assert 'Held reference changed' in result['unavailable']
