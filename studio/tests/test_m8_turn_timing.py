"""Synthetic magnetic timing and provenance. No mechanical interpretation."""
import numpy as np
import pytest

from app import preprocessing, preprocessing_review as review, selection, turn_timing
from test_m8_selection import signal


def inspect(data,sign=1):
    report,s=preprocessing.process(**data,sign=sign)
    return review._result(report,s,dict(kind='test',origin='synthetic'),None)


@pytest.mark.parametrize('jitter,bend,sign',[(0,0,1),(1450,0,1),(1100,0,-1),(720,.16,1)])
def test_original_clock_and_coordinate(jitter,bend,sign):
    data=signal(jitter=jitter,bend=bend)
    data['us']+=2**32-170000
    if sign<0:
        for key in ('xyz','hold'):
            data[key]=2*data['eq']-data[key]
    result=inspect(data,sign)
    r,s,_=result
    d=r['turn_timing']
    assert d['status']=='diagnostic' and not d['qualified'] and d['simulated']
    assert d['coordinate']==('quadratic' if bend else 'weighted')
    y=s[d['coordinate']]
    g=d['runs'][0]
    sections=r['selection']['curve_sections'] if bend else r['recovery']['sections']
    assert g['turn_rows']==sections[0]['turn_rows']
    assert g['turn_ticks_us']==data['us'][g['turn_rows']].tolist()
    assert g['peaks']['frequency_hz']==pytest.approx(sections[0]['frequency_hz'])
    assert g['zero']['frequency_hz']==pytest.approx(1.6,abs=.006)
    for name in ('peaks','zero'):
        estimate=g[name]
        assert estimate['period_s']==pytest.approx(1/estimate['frequency_hz'])
        lo,hi=estimate['sensitivity_hz']
        assert 0<lo<1.6<hi
    assert g['status']=='consistent' and g['relative_difference']<.03
    events=g['crossings']
    assert len(events)==len(g['turn_rows'])-1
    assert events[0]['direction']==('rising' if sign>0 else 'falling')
    for i,event in enumerate(events):
        a,b=event['rows']
        assert g['turn_rows'][i]<=a<b<=g['turn_rows'][i+1] and b==a+1
        assert event['direction']==('rising' if y[a]<0 else 'falling')
        ticks=data['us'][[a,b]]
        expected=ticks[0]+(ticks[1]-ticks[0])*abs(y[a])/(abs(y[a])+abs(y[b]))
        assert event['tick_us']==pytest.approx(expected,abs=1e-5,rel=0)
    dt=np.diff([x['tick_us'] for x in events],n=1)
    assert g['zero']['period_s']==pytest.approx(np.median(dt[:-1]+dt[1:])/1e6)
    assert g['zero']['cycles']==len(events)-2
    before=review._encoded(r)
    assert review._encoded(r['selection'])==review._encoded(selection.quick(r,s))
    assert review.refine(result,r['review_id'])[0]['turn_timing']==d
    assert review._encoded(r)==before
    print('Synthetic 1.6 Hz, jitter bound (us), coordinate, peak Hz, crossing Hz',
          jitter,d['coordinate'],g['peaks']['frequency_hz'],g['zero']['frequency_hz'])


def test_exact_zero_once_and_ambiguous_brackets():
    t=np.array([0,8800,19000,28400,39200])
    event=turn_timing._crossing(np.array([-1.,-.2,0,.1,1]),t,0,4,.02)
    assert event==dict(direction='rising',rows=[2,2],tick_us=19000,support_rows=[1,3])
    for y in ([-1.,0,0,.4,1],[-1.,.2,-.1,.4,1],[-1.,0,-.2,.4,1]):
        with pytest.raises(ValueError,match='ambiguous'):
            turn_timing._crossing(np.array(y),t,0,4,.02)


def test_quantized_tail_withholds_only_ambiguous_swings():
    data=signal(n=1050,hz=1/(2*np.pi*.12),rate=.5,noise=0)
    data['xyz']=np.round(data['eq']+.8*(data['xyz']-data['eq']))
    data['hold']=data['eq']+.8*(data['hold']-data['eq'])
    r,_,_=inspect(data)
    runs=r['turn_timing']['runs']
    assert runs[0]['zero']['frequency_hz']==pytest.approx(1/(2*np.pi*.12),abs=.005)
    assert runs[-1]['status']=='withheld' and 'plateau' in runs[-1]['reason']
    assert 'zero' not in runs[-1] and runs[0]['stop']-1<=runs[-1]['start']


@pytest.mark.parametrize('fault',['stale','spike','clock','stage','overflow'])
def test_no_crossing_can_bridge_exclusions(fault):
    data=signal()
    if fault=='stale':data['flags'][490]='STALE'
    if fault=='spike':data['xyz'][490,0]+=1200
    if fault=='clock':data['us'][490:]+=140000
    if fault=='stage':data['release']=490
    if fault=='overflow':data['flags'][486:495]=['OVERFLOW']*9
    r,s,_=inspect(data)
    d=r['turn_timing']
    if fault in ('stale','spike'):assert s['reconstructed'][490]
    assert d['split_support']
    assert len([g for g in d['runs'] if 'zero' in g])>=2
    for g in d['runs']:
        a,b=g['start'],g['stop']
        assert b<=490 or a>=490
        assert s['retained'][a:b].all() and not s['reconstructed'][a:b].any()
        assert np.ptp(s['segment'][a:b])==0 and len(set(s['stage'][a:b]))==1


@pytest.mark.parametrize('case',['no_equilibrium','short','gap','offset','relaxation'])
def test_refusals_do_not_replace_the_quick_decision(case):
    data=signal()
    if case=='no_equilibrium':data=signal(refs=False)
    if case=='short':data=signal(n=180)
    if case=='gap':
        data=signal(n=300)
        data['flags'][150]='STALE'
    if case=='offset':data['xyz'][:,0]+=1200
    if case=='relaxation':data=signal(fall=True,rate=1.3)
    r,s,_=inspect(data)
    d=r['turn_timing']
    assert d['status']=='withheld' and d['reason']
    assert all('zero' not in g and g['reason'] for g in d['runs'])
    assert r['selection']['selected']==selection.quick(r,s)['selected']
    if case=='no_equilibrium':assert 'equilibrium' in d['reason']
    if case=='short':assert 'six' in d['runs'][0]['reason']
    if case=='gap':assert d['split_support']
    if case=='offset':assert 'opposite sides' in d['runs'][0]['reason']
    if case=='relaxation':
        assert r['selection']['selected']=='Observed drop'
        assert selection.refine(r,s)['selected']=='Exponential tail'


def test_no_pooled_result_for_conflicting_sections():
    data=signal()
    data['xyz'][500:]=signal(n=500,hz=2.5)['xyz']
    r,s,_=inspect(data)
    d=r['turn_timing']
    assert d['status']=='conflict' and 'frequency_hz' not in d
    assert [g['zero']['frequency_hz'] for g in d['runs']]==pytest.approx([1.6,2.5],abs=.01)
    assert r['selection']['selected'] is None and r['recovery']['results']['frequency']['value'] is None


def test_inconsistent_local_crossings_remain_visible_without_promotion():
    r,s,_=inspect(signal(n=470,noise=0))
    # Move only one zero in a half swing, retaining the measured turn schedule.
    turns=r['recovery']['sections'][0]['turn_rows']
    a,b=turns[2:4]
    s['weighted'][a:b+1]=np.interp(np.arange(a,b+1),[a,a+5,b],[-.9,0,.9])
    d=turn_timing.compare(r,s,r['source'])
    run=d['runs'][0]
    assert d['status']==run['status']=='conflict'
    assert run['zero']['max_relative_deviation']>.12 and run['peaks']['max_relative_deviation']<.12
    assert 'frequency_hz' not in d and not d['qualified']


def test_preview_is_bounded_and_review_id_binds_the_diagnostics(monkeypatch):
    data=signal()
    result=inspect(data)
    r=result[0]
    d=r['turn_timing']
    g=d['runs'][0]
    sample=turn_timing.preview(dict(d,runs=[g]*20,run_count=20))
    assert sample['run_count']==20 and len(sample['runs'])==12
    assert 'crossings' not in sample['runs'][0] and 'turn_rows' not in sample['runs'][0]
    assert sample['runs'][0]['first_crossing']==g['crossings'][0]
    monkeypatch.setattr(turn_timing,'VERSION','test-change')
    changed=inspect(data)
    assert changed[0]['review_id']!=r['review_id']
    with pytest.raises(ValueError,match='quick review'):
        review.refine(changed,r['review_id'])
