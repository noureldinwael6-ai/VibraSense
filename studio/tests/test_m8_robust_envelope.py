"""Deterministic magnetic envelope evidence, with no physical calibration."""
from itertools import combinations

import numpy as np
import pytest

from app import preprocessing_review as review, robust_envelope as envelope, selection
from test_m8_selection import candidate, signal
from test_m8_turn_timing import inspect


@pytest.mark.parametrize('jitter,sign,bend',[(0,1,0),(1450,1,0),(900,-1,0),(700,1,.16)])
def test_observed_clock_and_known_rate(jitter,sign,bend):
    data=signal(jitter=jitter,bend=bend)
    data['us']+=2**32-170000
    if sign<0:
        for key in ('xyz','hold'):
            data[key]=2*data['eq']-data[key]
    result=inspect(data,sign)
    r,s,_=result
    d=r['robust_envelope']
    assert d['status']=='diagnostic' and d['unit']=='1/s'
    assert d['simulated'] and not d['qualified']
    assert d['coordinate']==('quadratic' if bend else 'weighted')
    g=d['runs'][0]
    assert g['convergence']=='direct' and g['outliers']==0
    rows=r['turn_timing']['runs'][g['timing_run']]['turn_rows']
    assert g['start']==rows[0] and g['stop']==rows[-1]+1
    y=s[d['coordinate']][rows]
    ticks=data['us'][rows]
    mid=(ticks[1:]+ticks[:-1])/2
    t=(mid-mid[0])*1e-6
    a=abs(np.diff(y))/2
    assert g['swings']==len(a) and g['elapsed_s']==pytest.approx(t[-1])
    for k,p in enumerate(g['points']):
        assert p['rows']==rows[k:k+2] and p['ticks_us']==ticks[k:k+2].tolist()
        assert p['elapsed_s']==pytest.approx(t[k])
        assert p['amplitude']==pytest.approx(a[k])
        assert p['log_residual']==pytest.approx(np.log(a[k])-g['log_intercept']+g['rate_per_s']*t[k])
    residual=np.log(a)-g['log_intercept']+g['rate_per_s']*t
    assert g['log_rms']==pytest.approx(np.sqrt(np.mean(residual**2)))
    assert g['median_abs_log_residual']==pytest.approx(np.median(abs(residual)))
    assert g['slope_indices']==list(range(len(a)))
    assert g['pair_count']==len(a)*(len(a)-1)//2
    for shift,expected in zip((-d['noise_sigma'],0,d['noise_sigma']),
                              (g['sensitivity_per_s'][0],g['rate_per_s'],g['sensitivity_per_s'][1])):
        slopes=[np.log((a[i]+shift)/(a[j]-shift))/(t[j]-t[i]) for i,j in combinations(range(len(a)),2)]
        assert np.median(slopes)==pytest.approx(expected)
    assert g['sensitivity_per_s'][0]<.22<g['sensitivity_per_s'][1]
    assert g['rate_per_s']==pytest.approx(.22,abs=.002)
    assert g['ordinary']['rate_per_s']==pytest.approx(.22,abs=.003)
    assert r['log_decrement']['runs'][0]['peaks']['rate_per_s']==pytest.approx(.22,abs=.003)
    assert review._encoded(r['selection'])==review._encoded(selection.quick(r,s))
    before=review._encoded(r)
    refined=review.refine(result,r['review_id'])[0]
    assert refined['robust_envelope']==d and review._encoded(r)==before
    fit=candidate(refined['selection'],'Damped sinusoid')
    assert fit['rate_per_s']==pytest.approx(.22,abs=.005)
    assert r['recovery']['results']['mechanical_damping']['value'] is None
    assert r['recovery']['results']['dynamic_viscosity']['value'] is None
    print('Synthetic 0.22/s, jitter bound (us), coordinate, robust, ordinary and sinusoid rates (/s)',
          jitter,d['coordinate'],g['rate_per_s'],g['ordinary']['rate_per_s'],fit['rate_per_s'])


@pytest.mark.parametrize('bump',[.4,.8])
def test_disturbed_turn_preserves_directional_conflict(bump):
    data=signal()
    t=data['us']*1e-6
    data['xyz'][:,0]+=bump*1000*np.exp(-.22*t)*np.cos(2*np.pi*1.6*t)*np.exp(-((t-7.8125)/.1)**2)
    r,_,_=inspect(data)
    d=r['robust_envelope']
    g=d['runs'][0]
    assert d['status']==g['status']==r['log_decrement']['status']=='conflict'
    assert g['outliers']==sum(p['outlier'] for p in g['points'])==2
    assert g['rate_per_s']==pytest.approx(.22,abs=.002)
    plain=-np.polyfit([p['elapsed_s'] for p in g['points']],
                      np.log([p['amplitude'] for p in g['points']]),1)[0]
    assert abs(g['rate_per_s']-.22)<abs(plain-.22)
    if bump==.8:
        assert g['ordinary'] is None and 'grows' in g['ordinary_reason']
    else:
        assert g['ordinary']['rate_per_s']==pytest.approx(plain)
    print('Disturbed target 0.22/s, bump, robust, unscreened least squares (/s), decision',
          bump,g['rate_per_s'],plain,d['status'])


@pytest.mark.parametrize('fault',['stale','spike','clock','overflow','stage'])
def test_fits_never_bridge_a_repair_gap_or_stage(fault):
    data=signal()
    if fault=='stale':data['flags'][490]='STALE'
    if fault=='spike':data['xyz'][490,0]+=1200
    if fault=='clock':data['us'][490:]+=140000
    if fault=='overflow':data['flags'][486:495]=['OVERFLOW']*9
    if fault=='stage':data['release']=490
    r,s,_=inspect(data)
    d=r['robust_envelope']
    assert d['split_support']
    supported=[g for g in d['runs'] if 'rate_per_s' in g]
    assert len(supported)==2
    for g in supported:
        assert g['stop']<=490 or g['start']>=490
        block=slice(g['start'],g['stop'])
        assert s['retained'][block].all() and not s['reconstructed'][block].any()
        assert len(set(s['segment'][block]))==len(set(s['stage'][block]))==1
        assert g['rate_per_s']==pytest.approx(.22,abs=.01)


@pytest.mark.parametrize('params',[dict(rate=-.1),dict(rate=0),dict(n=180),dict(refs=False),dict(fall=True)])
def test_growth_flat_short_unknown_zero_and_relaxation(params):
    d=inspect(signal(**params))[0]['robust_envelope']
    assert d['status']=='withheld' and d['reason']
    assert all(g['status']=='withheld' and 'rate_per_s' not in g and g['reason'] for g in d['runs'])
    if params.get('rate')==-.1:assert 'Growth' in d['runs'][0]['reason']
    if params.get('refs') is False:assert 'equilibrium' in d['reason']


def test_stop_before_weak_tail_and_refuse_renewed_motion():
    r,s,_=inspect(signal(rate=1.))
    d=r['robust_envelope']
    g=d['runs'][0]
    assert g['status']=='diagnostic' and g['rate_per_s']==pytest.approx(1.,abs=.02)
    assert g['points'][-1]['rows'][1]==g['first_weak_rows'][0]==g['stop']-1
    turn=r['turn_timing']['runs'][0]['turn_rows'][-1]
    y=s[d['coordinate']]
    y[turn]=np.sign(y[turn])*.3
    # Replacing the only weak swing with a large rebound leaves an unsupported endpoint.
    edge=envelope.compare(r,s)['runs'][0]
    assert 'endpoint' in edge['reason'] and 'rate_per_s' not in edge
    # Leave an actual weak swing before the rebound to exercise the no-restart rule.
    r['turn_timing']['noise_sigma']=.0017
    renewed=envelope.compare(r,s)['runs'][0]
    assert 'resumes' in renewed['reason'] and 'rate_per_s' not in renewed
    r['turn_timing']['noise_sigma']=.09
    weak=envelope.compare(r,s)['runs'][0]
    assert 'five consecutive' in weak['reason'] and 'rate_per_s' not in weak


def test_persistent_deviation_and_noise_sensitive_loss_are_withheld():
    r,s,_=inspect(signal())
    span=r['turn_timing']['runs'][0]
    s['weighted'][span['turn_rows'][10:15]]*=1.8
    curved=envelope.compare(r,s)['runs'][0]
    assert 'residuals' in curved['reason'] and 'rate_per_s' not in curved
    r,s,_=inspect(signal(rate=.023))
    r['turn_timing']['noise_sigma']=.07
    weak=envelope.compare(r,s)['runs'][0]
    assert weak['sensitivity_per_s'][0]<=0 and 'rate_per_s' not in weak


def test_contradictory_stretches_never_pooled():
    data=signal(rate=.15)
    data['xyz'][500:]=signal(n=500,rate=.45)['xyz']
    data['flags'][490:500]=['OVERFLOW']*10
    d=inspect(data)[0]['robust_envelope']
    assert d['status']=='conflict' and 'across stretches' in d['reason']
    assert 'rate_per_s' not in d
    assert [g['rate_per_s'] for g in d['runs']]==pytest.approx([.15,.45],abs=.01)


def test_bound_pair_count_keep_residuals_and_bind_review(monkeypatch):
    t=np.arange(1000)*.05
    rate,residual,fit=envelope._line(t,np.exp(-.04*t),.001)
    assert rate==pytest.approx(.04) and len(residual)==1000
    assert fit['pair_count']==128*127//2
    assert fit['slope_indices'][0]==0 and fit['slope_indices'][-1]==999
    r=inspect(signal())[0]
    d=r['robust_envelope']
    small=envelope.preview(dict(d,runs=d['runs']*18,run_count=18))
    assert len(small['runs'])==12 and small['run_count']==18
    assert 'points' not in small['runs'][0] and d['runs'][0]['points']
    monkeypatch.setattr(envelope,'VERSION','changed')
    changed=inspect(signal())
    assert changed[0]['review_id']!=r['review_id']
    with pytest.raises(ValueError,match='quick review'):
        review.refine(changed,r['review_id'])
