"""V6 preparation only. Archived synthetic validation and disposable RAW1 fixtures."""
import json
from types import SimpleNamespace
from zipfile import ZipFile

import numpy as np
import pytest

from app.recording_workflow import _v5, _v6
from engines.v6 import analysis
from m1_port import ROOT, archived_release


FIELDS=('sample_rate_hz','period_s','frequency_hz','magnetic_decay_index_per_s','E5_signal_s',
        'stretch_snr','orthogonal_ratio','late_offset_normalized','tail_robust_peak_to_peak',
        'late_envelope_growth_fraction','settle5pct_s')


@pytest.fixture
def archived():
    meta,raw=archived_release()
    with ZipFile(ROOT/'archives/VibraSense6_Original_Unmodified.zip') as z:
        case=json.loads(z.read('VibraSense_6/validation/reference_learning/case0_A12/result.json'))
    assert case['source']=='synthetic_validation'
    return meta,raw,case['features']


def test_original_buffered_preparation_and_missing_probe_fields(archived):
    meta,rows,expected=archived
    native,wave=analysis.prepare(meta,rows)
    missing,other=analysis.prepare(dict(meta,temp_start=-999,temp_end=-999),rows)
    assert not native['fatal'] and not missing['fatal']
    assert native['model_version']==expected['model_version']=='6.0-ensemble-1'
    for key in FIELDS:
        assert native[key]==pytest.approx(expected[key],rel=1e-10,abs=1e-12)
        assert missing[key]==native[key]
    np.testing.assert_array_equal(wave,other)
    for key in ('temp_start','temp_end','stretch_mm','held_sd','eq_sd'):
        malformed={k:v for k,v in meta.items() if k!=key}
        rejected,obs=analysis.prepare(malformed,rows)
        assert rejected['fatal'] and obs is None


@pytest.fixture
def recording(archived):
    meta,rows,_=archived
    # The archive stores equilibrium statistics but no raw equilibrium ticks.
    # Add a synthetic prefix with the same mean and sample SD, leaving its 2,101
    # buffered observations unchanged. The hold scatter comes from actual rows.
    prefix=np.array(meta['eq'])+np.r_[np.tile([-1,1],40),0][:,None]*meta['eq_sd']
    ticks=np.asarray(rows)
    n=len(prefix)
    us=np.r_[np.arange(-n,0)*10000,ticks[:,1]]+2**32-123456
    x=np.vstack([prefix,ticks[:,2:5]])
    settings=dict(configuration_matches=True,temperature_c=21.5,temperature_read_us=42)
    trace=SimpleNamespace(meta=dict(session_complete=True,configuration=settings,
                          workflow=dict(planned_mm=23,sample=dict(temperature=27))),
                          x=x,us=us,status=np.r_[np.ones(n,dtype=int),ticks[:,5]],flags=['']*len(x))
    eq=dict(id='rest',status='estimated',used_start=0,used_stop=n,xyz=meta['eq'])
    held=dict(id='hold',equilibrium_id='rest',status='estimated',used_start=n,used_stop=n+80,
              xyz=meta['held'],distance_mm=meta['stretch_mm'])
    return trace,n+meta['onset'],dict(stop=len(us)),eq,held


def test_v6_adapter_reproduces_archive_without_borrowing_temperatures(recording,archived,monkeypatch):
    trace,row,window,eq,hold=recording
    _,_,expected=archived
    original=analysis.prepare
    before=[x.copy() for x in (trace.x,trace.us,trace.status)]
    calls=[]
    def observe(meta,rows):
        calls.append(meta)
        assert len(rows)==meta['count']==2076 and meta['onset']==80
        assert meta['temp_start']==meta['temp_end']==-999 and meta['stretch_mm']==12
        np.testing.assert_array_equal(rows[:,1],trace.us[row-80:]-trace.us[row-80])
        np.testing.assert_array_equal(rows[:,2:5],trace.x[row-80:])
        np.testing.assert_array_equal(rows[:,5],trace.status[row-80:])
        return original(meta,rows)
    monkeypatch.setattr(analysis,'prepare',observe)
    for name in ('analyze','match','score_record'):
        monkeypatch.setattr(analysis,name,lambda *_args,**_kwargs:pytest.fail('Unexpected inverse'))
    v=_v6(*recording)
    assert len(calls)==1 and v['model_version']==expected['model_version']
    assert (v['start'],v['stop'],v['selected_row'],v['v6_release_row'])==(106,2182,186,183)
    assert (v['equilibrium_id'],v['hold_id'])==(eq['id'],hold['id'])
    assert v['eq_sd_counts']==[8,8,8]
    np.testing.assert_allclose(v['held_sd_counts'],trace.x[81:161].std(0,ddof=1))
    assert not v['qualified'] and not v['temperature_pair_available'] and not v['viscosity_available']
    assert '-999' not in json.dumps(v,allow_nan=False)
    assert any('skipped conversions' in w for w in v['warnings'])
    for key in FIELDS:
        assert v[key]==pytest.approx(expected[key],rel=1e-10,abs=1e-12)
    for old,new in zip(before,(trace.x,trace.us,trace.status)):
        np.testing.assert_array_equal(old,new)


def test_ten_second_boundary_preserves_exact_ticks_and_rejects_shorter(recording,monkeypatch):
    trace,row,window,_,_=recording
    window['stop']=row+1001
    original=analysis.prepare
    def inspect(meta,rows):
        assert meta['onset']==79
        assert rows[-1,1]-rows[meta['onset'],1]==10_000_000
        np.testing.assert_array_equal(rows[79:,2:5],trace.x[row:row+1001])
        return original(meta,rows)
    monkeypatch.setattr(analysis,'prepare',inspect)
    v=_v6(*recording)
    assert 'unavailable' not in v and v['context_trimmed_rows']==1
    trace.us[row+1000]-=1
    assert 'at least 10 seconds' in _v6(*recording)['unavailable']


@pytest.mark.parametrize('fault',['no_distance','unverified','mismatch','short','stale','clock',
                                  'hold_scatter','noisy','stuck','late_offset','reexcitation'])
def test_v6_withholds_bad_inputs_and_keeps_v5_independent(recording,fault):
    trace,row,window,_,hold=recording
    if fault=='no_distance':hold['distance_mm']=None
    if fault=='unverified':trace.meta['configuration']=None
    if fault=='mismatch':hold['equilibrium_id']='old'
    if fault=='short':window['stop']=row+1000
    if fault=='stale':trace.status[row+100]=0
    if fault=='clock':trace.us[row+200:]+=7000
    if fault=='hold_scatter':trace.x[81]=np.nan
    if fault=='noisy':trace.x[81:101:2,0]+=150
    if fault=='stuck':trace.x[row:]=np.rint(hold['xyz'])
    if fault=='late_offset':trace.x[-400:]=np.rint(.8*trace.x[0]+.2*np.asarray(hold['xyz']))
    if fault=='reexcitation':
        direction=np.asarray(hold['xyz'])-np.asarray(trace.x[80])
        trace.x[-650:-450]+=np.rint(.3*np.sin(np.arange(200)*np.pi/25)[:,None]*direction)
    v=_v6(*recording)
    assert v['unavailable'] and not v['qualified'] and not v['viscosity_available']
    assert 'E5_signal_s' not in v and 'period_s' not in v
    if fault=='no_distance':assert _v5(*recording)['period_s'] is not None
    if fault=='noisy':assert 'too noisy' in v['unavailable']
    if fault=='stuck':assert 'No substantial motion' in v['unavailable']
    if fault=='late_offset':assert 'Stationary final field' in v['unavailable']
    if fault=='reexcitation':assert 'grew again' in v['unavailable']
