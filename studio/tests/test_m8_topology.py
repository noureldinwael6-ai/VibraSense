"""MathLab finite H0 parity, eligibility and isolation. No physical accuracy claim."""
import numpy as np
import pytest

from app import preprocessing, preprocessing_review as review
from app.m2 import topology
from app.m2.capture import EXAMPLE, load
from app.m2.inverse import Context
from engines.mathlab import methods
from test_m8_selection import signal


def test_historical_mathlab_11001_topology():
    c=load(EXAMPLE)
    assert c.origin=='synthetic' and c.raw_sha256=='d53adb98a262eda929b1af87355234fe07be100ea9caf82d810902f1d67a201e'
    wave=Context(c).wave
    assert not wave.mask.any() and wave.t[-1]==8
    # Run the existing full feature extractor once as the reference only.
    native=methods.features(wave.y[None],np.array([wave.qa]))['topology'][0]
    data=topology.descriptor(wave.t,wave.b,wave.anchors)
    actual=[data['frequency_hz'],data['magnetic_loss_per_s'],data['log_amplitude_r2'],
            data['turns'],*data['largest_lifetimes'],data['persistence_sum'],data['persistence_count']]
    np.testing.assert_allclose(actual,native,rtol=1e-10,atol=1e-12)
    assert data['curvature']==pytest.approx(wave.qa)
    assert data['frequency_hz']==pytest.approx(1.379310345)
    assert data['turns']==12 and data['persistence_sum']==pytest.approx(8.89262131)


def recording(sign=1):
    data=signal(jitter=250)
    eq=data['eq']
    hold=eq+sign*(data['hold']-eq)
    xyz=np.vstack([np.tile(eq,(50,1)),np.tile(hold,(50,1)),eq+sign*(data['xyz']-eq)])
    us=np.r_[np.arange(100)*10000,1000000+data['us']-data['us'][0]]+2**32-1340000
    r,s=preprocessing.process(us,xyz,['']*len(us),release=100,eq=eq,hold=hold,sign=sign,
                              windows=[(0,50,'equilibrium'),(50,100,'hold')])
    refs=[dict(id='eq',status='estimated',used_start=0,used_stop=50),
          dict(id='hold',status='estimated',used_start=50,used_stop=100,equilibrium_id='eq')]
    source=dict(kind='RAW1',session_complete=True,settings=dict(configuration_matches=True),
                equilibrium_id='eq',hold_id='hold',reference_history=refs)
    return review._result(r,s,source,None)


@pytest.mark.parametrize('sign',[1,-1])
def test_refine_only_on_release_interval(sign,monkeypatch):
    monkeypatch.setattr(methods,'features',lambda *_:pytest.fail('Unexpected full MathLab run'))
    source=recording(sign)
    r,s,_=source
    before=review._encoded(r)
    assert 'mathlab_topology' not in r['selection']
    assert r['selection']['start']>100
    expected=review.selection.refine(r,s)
    advanced=review.refine(source,r['review_id'])[0]['selection']
    d=advanced['mathlab_topology']
    assert d['start']==100 and d['stop'] in (901,902)
    assert d['curvature'] is None and d['frequency_hz']==pytest.approx(1.6,abs=.08)
    assert d['magnetic_loss_per_s']==pytest.approx(.22,abs=.025)
    assert not d['qualified'] and d['persistence_count']>=d['turns']
    assert advanced['selected']==expected['selected'] and advanced['candidates']==expected['candidates']
    assert review._encoded(r)==before


@pytest.mark.parametrize('fault',['prefix','unknown','unverified','mismatch','short','reset','repair',
                                  'field','release','cross_axis','weak'])
def test_topology_requires_observed_support(fault,monkeypatch):
    r,s,_=recording()
    if fault=='prefix':r['source']['kind']='RAW1 prefix'
    if fault=='unknown':r['release_row']=None
    if fault=='unverified':r['source']['settings']=None
    if fault=='mismatch':r['source']['reference_history'][1]['equilibrium_id']='other'
    if fault=='short':s['tick_us']=s['tick_us'][:900]
    if fault=='reset':s['segment'][300:]+=1
    if fault=='repair':s['retained'][303]=False
    if fault=='field':s['clean_y'][333]=18000
    if fault=='release':s['clean_x'][100:110]-=300
    if fault=='cross_axis':s['clean_y'][120:800]+=100
    if fault=='weak':r['references']['hold']=r['references']['equilibrium']+[299,0,0]
    monkeypatch.setattr(methods,'peak_stats',lambda *_:pytest.fail('Invalid topology input'))
    d=topology.raw_comparison(r,s)
    assert d['unavailable'] and not d['qualified'] and 'frequency_hz' not in d
