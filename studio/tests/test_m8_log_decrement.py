"""Synthetic evidence for the magnetic decrement comparison. No physical calibration."""
import math

import numpy as np
import pytest

from app import log_decrement, preprocessing_review as review, selection
from test_m8_selection import signal
from test_m8_turn_timing import inspect


@pytest.mark.parametrize('jitter,sign,bend',[(0,1,0),(1450,1,0),(900,-1,0),(700,1,.16)])
def test_known_decay_from_observed_same_side_turns(jitter,sign,bend):
    data=signal(jitter=jitter,bend=bend)
    data['us']+=2**32-170000
    if sign<0:
        for key in ('hold','xyz'):
            data[key]=2*data['eq']-data[key]
    result=inspect(data,sign)
    r,s,_=result
    d=r['log_decrement']
    assert d['unit']=='dimensionless' and d['status']=='diagnostic'
    assert d['simulated'] and not d['qualified']
    assert d['coordinate']==('quadratic' if bend else 'weighted')
    g=d['runs'][0]
    turns=r['turn_timing']['runs'][g['timing_run']]['turn_rows']
    y=s[d['coordinate']]
    noise=d['noise_sigma']
    for name,polarity in [('peaks',1),('troughs',-1)]:
        v=g[name]
        assert v['cycles']==len(v['pairs'])>=2
        assert v['decrement']==pytest.approx(.22/1.6,abs=.002)
        assert v['rate_per_s']==pytest.approx(.22,abs=.003)
        rows=[i for i in turns if y[i]*polarity>0]
        assert v['start']==rows[0] and v['stop']==rows[-1]+1
        deltas=[]
        for pair,i,j in zip(v['pairs'],rows[:-1],rows[1:],strict=True):
            assert pair['rows']==[i,j] and turns.index(j)-turns.index(i)==2
            assert pair['ticks_us']==data['us'][[i,j]].tolist()
            assert pair['amplitudes']==pytest.approx(abs(y[[i,j]]))
            dt=(data['us'][j]-data['us'][i])/1e6
            delta=math.log(abs(y[i])/abs(y[j]))
            assert pair['decrement']==pytest.approx(delta)
            assert pair['elapsed_s']==pytest.approx(dt)
            assert pair['rate_per_s']==pytest.approx(delta/dt)
            deltas.append(delta)
        assert v['decrement']==pytest.approx(np.mean(deltas))
        assert v['cycle_range']==pytest.approx([min(deltas),max(deltas)])
        duration=(data['us'][rows[-1]]-data['us'][rows[0]])/1e6
        assert v['elapsed_s']==pytest.approx(duration)
        assert v['rate_per_s']==pytest.approx(sum(deltas)/duration)
        assert v['sensitivity']==pytest.approx([
            math.log((abs(y[rows[0]])-e)/(abs(y[rows[-1]])+e))/len(deltas)
            for e in (noise,-noise)])
        lo,hi=v['sensitivity']
        assert lo<v['decrement']<hi
    before=review._encoded(r)
    assert review._encoded(r['selection'])==review._encoded(selection.quick(r,s))
    refined=review.refine(result,r['review_id'])[0]
    assert refined['log_decrement']==d and review._encoded(r)==before
    assert r['recovery']['results']['mechanical_damping']['value'] is None
    assert r['recovery']['results']['dynamic_viscosity']['value'] is None
    print('Synthetic target 0.1375, jitter bound (us), coordinate, peak and trough decrement',
          jitter,d['coordinate'],g['peaks']['decrement'],g['troughs']['decrement'])


@pytest.mark.parametrize('fault',['stale','spike','clock','overflow','stage'])
def test_never_cross_a_repair_break_or_stage(fault):
    data=signal()
    if fault=='stale':data['flags'][490]='STALE'
    if fault=='spike':data['xyz'][490,0]+=1200
    if fault=='clock':data['us'][490:]+=140000
    if fault=='overflow':data['flags'][486:495]=['OVERFLOW']*9
    if fault=='stage':data['release']=490
    r,s,_=inspect(data)
    d=r['log_decrement']
    assert d['split_support']
    usable=[g for g in d['runs'] if g['status']=='diagnostic']
    assert len(usable)==2
    for g in usable:
        assert g['stop']<=490 or g['start']>=490
        for name in ('peaks','troughs'):
            for pair in g[name]['pairs']:
                a,b=pair['rows']
                assert s['retained'][a:b+1].all() and not s['reconstructed'][a:b+1].any()
                assert len(set(s['stage'][a:b+1]))==1 and np.ptp(s['segment'][a:b+1])==0


@pytest.mark.parametrize('case',['no_reference','short','relaxation','interrupted','steady','growing','weak'])
def test_withheld_cases_never_gain_a_loss_value(case):
    data=signal()
    if case=='no_reference':data=signal(refs=False)
    if case=='short':data=signal(n=180)
    if case=='relaxation':data=signal(fall=True,rate=1.3)
    if case=='interrupted':
        data=signal(n=300)
        data['flags'][150]='STALE'
    if case=='steady':data=signal(rate=0)
    if case=='growing':data=signal(rate=-.1)
    if case=='weak':data=signal(noise=1,rate=.2)
    r,s,_=inspect(data)
    if case=='weak':
        # Isolate the stricter ten-sigma amplitude floor after timing eligibility.
        assert r['turn_timing']['status']=='diagnostic'
        r['turn_timing']['noise_sigma']=.09
    d=log_decrement.compare(r,s)
    assert d['status']=='withheld' and d['reason']
    for g in d['runs']:
        assert g['status']=='withheld' and g['reason']
        for name in ('peaks','troughs'):
            assert 'decrement' not in g.get(name,{})
    if case=='weak':assert 'ten noise' in d['runs'][0]['reason']
    if case=='interrupted':assert d['split_support']
    if case=='no_reference':assert 'equilibrium' in d['reason']
    if case=='growing':assert 'grows' in d['runs'][0]['peaks']['reason']
    if case=='relaxation':assert r['selection']['selected']=='Observed drop'


def test_strong_prefix_and_no_restarting_after_noise():
    r,s,_=inspect(signal(rate=1.))
    d=r['log_decrement']
    g=d['runs'][0]
    assert g['status']=='diagnostic' and g['stop']<=g['first_weak_row']
    for side in ('peaks','troughs'):
        assert g[side]['rate_per_s']==pytest.approx(1.,abs=.03)
        assert all(p['rows'][-1]<g['first_weak_row'] for p in g[side]['pairs'])
    # An isolated weak turn shortens support even when later turns clear the floor.
    rows=r['turn_timing']['runs'][0]['turn_rows']
    y=s[d['coordinate']]
    y[rows[7]]=np.sign(y[rows[7]])*6*d['noise_sigma']
    shortened=log_decrement.compare(r,s)['runs'][0]
    assert shortened['status']=='diagnostic' and shortened['stop']==rows[6]+1
    assert shortened['first_weak_row']==rows[7]
    # A genuine recovery above the pre-weak swing also vetoes that prefix.
    y[rows[8]]=np.sign(y[rows[8]])*1.5*max(abs(y[rows[5:7]]))
    g=log_decrement.compare(r,s)['runs'][0]
    assert g['status']=='withheld' and 'resumes' in g['reason']


@pytest.mark.parametrize('positive_rate',[.035,.09])
def test_conflicting_directions_remain_separate(positive_rate):
    data=signal(hz=2,rate=.25,noise=0,n=400)
    x=data['xyz'][:,0]-data['eq'][0]
    t=data['us']/1e6
    data['xyz'][:,0]=data['eq'][0]+np.where(x>0,x*np.exp((.25-positive_rate)*t),x)
    r,_,_=inspect(data)
    d=r['log_decrement']
    assert d['status']=='conflict' and 'decrement' not in d
    g=d['runs'][0]
    assert g['status']=='conflict' and g['troughs']['decrement']==pytest.approx(.125,abs=.002)
    if positive_rate==.035:
        assert g['peaks']['status']=='withheld' and 'decrement' not in g['peaks']
    else:
        assert g['peaks']['decrement']==pytest.approx(.045,abs=.002)


def test_disagreement_across_stretches_without_pooled_result():
    data=signal(rate=.15)
    data['xyz'][500:]=signal(n=500,rate=.45)['xyz']
    data['flags'][490:500]=['OVERFLOW']*10
    r,_,_=inspect(data)
    d=r['log_decrement']
    assert d['status']=='conflict' and 'across stretches' in d['reason']
    assert 'decrement' not in d and 'rate_per_s' not in d
    assert [g['peaks']['rate_per_s'] for g in d['runs']]==pytest.approx([.15,.45],abs=.01)


def test_bound_preview_and_review_identity(monkeypatch):
    result=inspect(signal())
    r=result[0]
    d=r['log_decrement']
    sample=log_decrement.preview(dict(d,runs=d['runs']*20,run_count=20))
    assert len(sample['runs'])==12 and sample['run_count']==20
    assert 'pairs' not in sample['runs'][0]['peaks'] and d['runs'][0]['peaks']['pairs']
    monkeypatch.setattr(log_decrement,'VERSION','changed')
    changed=inspect(signal())
    assert changed[0]['review_id']!=r['review_id']
    with pytest.raises(ValueError,match='quick review'):
        review.refine(changed,r['review_id'])
