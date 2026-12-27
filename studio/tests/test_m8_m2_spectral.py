"""One M2 frequency comparison. Synthetic, diagnostic evidence only."""
import numpy as np
import pytest
from scipy.signal import savgol_filter

from app import preprocessing, preprocessing_review as review
from app.m2 import processing
from test_m8_selection import signal


def recording(sign=1):
    data=signal(jitter=450)
    if sign<0:
        data['xyz']=2*data['eq']-data['xyz']
        data['hold']=2*data['eq']-data['hold']
    r,s=preprocessing.process(**data,sign=sign)
    source=dict(kind='RAW1',session_complete=True,settings=dict(configuration_matches=True),
                equilibrium_id='rest',hold_id='stroke')
    return review._result(r,s,source,None)


@pytest.mark.parametrize('sign',[1,-1])
def test_original_m2_spectral_input_and_negative_hold_orientation(sign,monkeypatch):
    original=processing.spectral
    calls=[]
    def observe(grid,y):
        calls.append((grid.copy(),y.copy()))
        return original(grid,y)
    monkeypatch.setattr(processing,'spectral',observe)
    source=recording(sign)
    r,s,_=source
    before=review._encoded(r)
    assert not calls and 'm2_spectral' not in r['selection']
    refined=review.refine(source,r['review_id'])[0]
    assert len(calls)==1 and review._encoded(r)==before
    m=refined['selection']['m2_spectral']
    a,b=m['start'],m['stop']
    assert not m['qualified'] and m['hold_sign']==sign
    assert (a,b)==(r['selection']['start'],r['selection']['stop'])
    # Original M2.1 grid, projection in hold units and nine-point cubic filter.
    t=(s['tick_us'][a:b]-s['tick_us'][a])/1e6
    grid=np.linspace(0,t[-1],len(t))
    expected=savgol_filter(np.interp(grid,t,s['signal'][a:b]*sign),9,3)
    np.testing.assert_array_equal(calls[0][0],grid)
    np.testing.assert_allclose(calls[0][1],expected,rtol=0,atol=1e-13)
    native=original(grid,expected)
    assert len(m['estimates'])==4 and not m['disagree']
    for key,hz in m['estimates'].items():
        assert hz==pytest.approx(native[key],abs=1e-12)
        assert hz==pytest.approx(1.6,abs=.04)


@pytest.mark.parametrize('fault',['incomplete','reference','before','gap','repair','range','rate','projection'])
def test_incompatible_comparison_is_withheld(fault,monkeypatch):
    r,s,_=recording()
    a=r['selection']['start']
    if fault=='incomplete':r['source']['session_complete']=False
    if fault=='reference':r['source']['hold_id']=None
    if fault=='before':r['release_row']=a+1
    if fault=='gap':s['tick_us'][a+1:]+=7000
    if fault=='repair':s['retained'][a+4]=False
    if fault=='range':s['clean_x'][a]=18000
    if fault=='rate':s['tick_us'][:]=np.arange(len(s['tick_us']))*14000
    if fault=='projection':r['selection']['coordinate']='pca'
    monkeypatch.setattr(processing,'spectral',lambda *_:pytest.fail('Ineligible M2 dispatch'))
    m=review._raw_spectral(r,s)
    assert m['unavailable'] and not m['qualified'] and 'estimates' not in m


def test_disagreement_does_not_override_selection(monkeypatch):
    source=recording()
    r=source[0]
    baseline=review.refine(source,r['review_id'])[0]
    monkeypatch.setattr(processing,'spectral',lambda *_:dict(
        extrema_hz=1.6,crossing_hz=1.6,autocorrelation_hz=.8,spectrum_hz=1.6))
    changed=review.refine(source,r['review_id'])[0]
    assert changed['selection']['m2_spectral']['disagree']
    assert changed['selection']['selected']==baseline['selection']['selected']
    assert changed['selection']['candidates']==baseline['selection']['candidates']
    assert changed['review_id']!=baseline['review_id']
