"""Observed magnetic spectra, synthetic controls and archive evidence. No device."""
import io
import json
import math
from zipfile import ZipFile

import numpy as np
import pytest

from app import frequency_domain as frequency, preprocessing_review as review, selection
from test_m8_selection import signal
from test_m8_turn_timing import inspect


@pytest.mark.parametrize('hz,rate,jitter,bend',[(1.6,.22,0,0),(1.6,.22,140,.16),(1.72,.39,100,0),(1.6,.6,0,0)])
def test_original_rows_spectrum_and_magnetic_rate(hz,rate,jitter,bend):
    data=signal(hz=hz,rate=rate,jitter=jitter,bend=bend)
    data['us']+=2**32-120000
    result=inspect(data)
    r,s,_=result
    d=r['frequency_domain']
    assert d['status']=='diagnostic' and d['simulated'] and not d['qualified']
    assert d['coordinate']==('quadratic' if bend else 'weighted')
    g=d['runs'][0]
    assert g['status']=='diagnostic'
    timing=r['turn_timing']['runs'][g['timing_run']]
    a,b=g['start'],g['stop']
    assert [a,b]==[timing['start'],timing['stop']]
    assert g['turn_hz']==timing['peaks']['frequency_hz']
    assert g['crossing_hz']==timing['zero']['frequency_hz']
    ticks=data['us'][a:b]
    t=(ticks-ticks[0])*1e-6
    assert g['first_tick_us']==ticks[0]>2**32 and g['last_tick_us']==ticks[-1]
    assert g['elapsed_s']==pytest.approx(t[-1]) and g['observations']==len(t)
    assert g['sample_hz']==pytest.approx((len(t)-1)/t[-1])
    assert g['resolution_hz']==pytest.approx(g['sample_hz']/len(t))
    assert g['max_supported_hz']==pytest.approx(1/(8*np.diff(t).max()))
    assert g['frequency_hz']==pytest.approx(hz,abs=.004)
    assert g['sensitivity_hz']>=g['resolution_hz']/2
    y=s[d['coordinate']][a:b]
    w=np.hanning(len(y))
    power=abs(np.fft.rfft(w*(y-np.average(y,weights=w))))[1:]**2
    np.testing.assert_allclose(g['power_fraction'],power/power.sum(),atol=1e-14)
    loss=g['loss']
    assert loss['status']=='diagnostic' and loss['convergence']=='direct'
    assert loss['rate_per_s']==pytest.approx(rate,abs=.004)
    assert loss['sensitivity_per_s'][0]<rate<loss['sensitivity_per_s'][1]
    early,late=loss['halves']
    assert early['start']==a and late['stop']==b
    assert late['stop']-late['start']==early['stop']-early['start']==len(y)//2
    delta=late['center_s']-early['center_s']
    assert math.log(early['amplitude']/late['amplitude'])/delta==pytest.approx(loss['rate_per_s'])
    phase=2*np.pi*g['frequency_hz']*t
    prediction=loss['offset']+np.exp(-loss['rate_per_s']*t)*(
        loss['cosine']*np.cos(phase)+loss['sine']*np.sin(phase))
    assert np.sqrt(np.mean((prediction-y)**2))/np.ptp(y)==pytest.approx(loss['residual_rms_fraction'])
    assert r['recovery']['results']['mechanical_damping']['value'] is None
    assert r['recovery']['results']['dynamic_viscosity']['value'] is None
    assert review._encoded(r['selection'])==review._encoded(selection.quick(r,s))
    print('Synthetic targets Hz and 1/s, jitter (us), spectral Hz, magnetic rate, observed and steady widths (Hz)',
          hz,rate,jitter,float(g['frequency_hz']),float(loss['rate_per_s']),
          float(g['observed_band']['width_hz']),float(g['steady_band']['width_hz']))


def test_finite_window_broadens_a_steady_tone_without_loss():
    widths=[]
    for n in (600,1000):
        d=inspect(signal(n=n,rate=0))[0]['frequency_domain']
        g=d['runs'][0]
        assert g['loss']['status']=='withheld' and 'rate_per_s' not in g['loss']
        width=g['observed_band']['width_hz']
        assert width==pytest.approx(g['steady_band']['width_hz'],abs=.001)
        assert 1.4<width/g['resolution_hz']<1.5
        assert len(g['profile']['steady'])==len(g['profile']['observed'])==49
        widths.append(float(width))
    assert widths[0]>1.5*widths[1]
    print('Steady tone, widths (Hz) for short and long observations',widths,'loss withheld')


@pytest.mark.parametrize('fault',['clock','spike','stage','overflow','stale'])
def test_no_window_crosses_broken_support(fault):
    data=signal(rate=.15)
    if fault=='clock':data['us'][490:]+=140000
    if fault=='spike':data['xyz'][490,0]+=1200
    if fault=='stage':data['release']=490
    if fault=='overflow':data['flags'][490:500]=['OVERFLOW']*10
    if fault=='stale':data['flags'][490]='STALE'
    r,s,_=inspect(data)
    d=r['frequency_domain']
    assert d['split_support'] and len(d['runs'])==2
    for g in d['runs']:
        a,b=g['start'],g['stop']
        assert b<=490 or a>=490
        assert np.ptp(s['segment'][a:b])==0 and len(set(s['stage'][a:b]))==1
        assert s['retained'][a:b].all() and not s['reconstructed'][a:b].any()
        assert g['frequency_hz']==pytest.approx(1.6,abs=.01)


@pytest.mark.parametrize('params,reason',[(dict(n=240),'three cycles'),(dict(n=85),'96'),
    (dict(hz=14.,rate=.05),'eight samples'),(dict(noise=130),'above noise'),(dict(jitter=900),'jitter')])
def test_unresolved_frequency_is_withheld(params,reason):
    d=inspect(signal(**params))[0]['frequency_domain']
    assert d['status']=='withheld' and d['runs']
    assert reason in d['runs'][0]['reason']
    assert all('frequency_hz' not in g and 'loss' not in g for g in d['runs'])


def test_clock_accumulation_rejected_even_at_low_jitter(monkeypatch):
    r,s,_=inspect(signal())
    s['tick_us'][1:]+=np.cumsum(np.r_[np.full(500,100),np.full(499,-100)])
    monkeypatch.setattr(frequency,'_power',lambda y:pytest.fail('FFT on an irregular clock'))
    d=frequency.compare(r,s)
    clock=d['runs'][0]['clock']
    assert clock['jitter']<.05 and clock['clock_error_ticks']>.25 and d['status']=='withheld'


@pytest.mark.parametrize('params',[dict(rate=-.1),dict(refs=False),dict(noise=50.)])
def test_keep_tone_but_withhold_unsupported_loss(params):
    d=inspect(signal(**params))[0]['frequency_domain']
    g=next(item for item in d['runs'] if item['status']=='diagnostic')
    assert g['frequency_hz']==pytest.approx(1.6,abs=.03)
    assert 'rate_per_s' not in g['loss'] and g['loss']['status']=='withheld'
    if params.get('noise'):assert g['reused_split'] and g['timing_run'] is None


def test_competing_tones_never_produce_a_single_peak():
    data=signal(rate=.12)
    t=data['us']*1.e-6
    data['xyz'][:,0]+=830*np.exp(-.12*t)*np.cos(2*np.pi*2.7*t)
    d=inspect(data)[0]['frequency_domain']
    g=d['runs'][0]
    assert d['status']==g['status']=='conflict'
    assert g['peak_hz']==pytest.approx(1.6,abs=.02)
    assert g['competitor_hz']==pytest.approx(2.7,abs=.02)
    assert g['relative_power']>.5 and 'frequency_hz' not in g and 'loss' not in g


def test_nyquist_endpoint_can_compete_with_a_supported_tone():
    r,s,_=inspect(signal())
    s['signal']+=.12*np.cos(np.pi*np.arange(len(s['signal'])))
    g=frequency.compare(r,s)['runs'][0]
    assert g['status']=='conflict' and g['competitor_hz']==pytest.approx(g['nyquist_hz'])
    assert 'loss' not in g


def test_harmonic_distortion_keeps_frequency_but_rejects_single_tone_loss():
    data=signal()
    t=data['us']*1e-6
    data['xyz'][:,0]+=170*np.exp(-.22*t)*np.cos(2*np.pi*3.2*t)
    d=inspect(data)[0]['frequency_domain']
    g=next(g for g in d['runs'] if g['status']=='diagnostic')
    assert g['frequency_hz']==pytest.approx(1.6,abs=.01)
    loss=g['loss']
    assert loss['residual_rms_fraction']>loss['residual_limit']
    assert loss['status']=='withheld' and 'rate_per_s' not in loss


@pytest.mark.parametrize('other_hz,other_rate',[(2.25,.15),(1.6,.45)])
def test_incompatible_intervals_stay_separate(other_hz,other_rate):
    data=signal(rate=.15)
    data['xyz'][500:]=signal(hz=other_hz,n=500,rate=other_rate)['xyz']
    data['flags'][490:500]=['OVERFLOW']*10
    d=inspect(data)[0]['frequency_domain']
    assert d['status']=='conflict' and 'frequency_hz' not in d
    assert [g['frequency_hz'] for g in d['runs']]==pytest.approx([1.6,other_hz],abs=.01)
    assert [g['loss']['rate_per_s'] for g in d['runs']]==pytest.approx([.15,other_rate],abs=.01)


def test_local_disagreement_or_projection_failure_preserves_timing(monkeypatch):
    r,s,_=inspect(signal())
    with monkeypatch.context() as patch:
        patch.setitem(r['turn_timing']['runs'][0]['zero'],'frequency_hz',2.)
        g=frequency.compare(r,s)['runs'][0]
        assert g['status']=='conflict' and g['crossing_hz']==2 and 'loss' not in g
    def fail(*args):
        raise np.linalg.LinAlgError()
    monkeypatch.setattr(frequency,'_project',fail)
    d=frequency.compare(r,s)
    assert d['status']=='withheld' and 'projections' in d['runs'][0]['reason']
    assert r['turn_timing']['status']=='diagnostic'


def test_archive_reuse_bounded_preview_hash_and_full_zip(monkeypatch):
    result=review.buffered('water_batch1_fault')
    r,s,path=result
    d=r['frequency_domain']
    g=d['runs'][0]
    assert g['reused_split'] and g['loss']['status']=='withheld'
    with monkeypatch.context() as patch:
        patch.setattr(selection,'_spectrum',lambda *args:pytest.fail('Repeated the existing split check'))
        assert frequency.compare(r,s)==d
    small=frequency.preview(dict(d,runs=d['runs']*18,run_count=18))
    assert len(small['runs'])==12 and small['run_count']==18
    assert 'power_fraction' not in small['runs'][0] and g['power_fraction']
    advanced=review.refine(result,r['review_id'])
    assert advanced[0]['frequency_domain']==d
    with ZipFile(io.BytesIO(review.bundle(advanced,advanced[0]['review_id']))) as z:
        assert json.loads(z.read('manifest.json'))['frequency_domain']==d
        assert z.read('raw.csv')==path.read_bytes()
    original=inspect(signal())[0]['review_id']
    monkeypatch.setattr(frequency,'VERSION','changed')
    assert inspect(signal())[0]['review_id']!=original
