"""Direct energy audit and RAW1 magnetic prerequisites. Synthetic software evidence only."""
import json
from pathlib import Path

import numpy as np
import pytest

from app import preprocessing_review as review
from app.m2 import direct_energy, registry, topology
from app.m2.capture import EXAMPLE, load
from app.m2.inverse import Context
from engines.mathlab import direct
from test_m8_knn import archived_raw, guided


def test_direct_energy_historical_cli_and_si_campaign():
    golden=json.loads((Path(__file__).resolve().parents[2]/'evidence/m2/golden.json').read_bytes())['synthetic_audit']
    expected=next(row for row in golden['methods'] if row['name']=='Direct energy')
    ctx=Context(load(EXAMPLE))
    assert ctx.c.origin=='synthetic' and ctx.c.digest==golden['input_sha256']
    w=ctx.wave
    p,_=ctx.mechanical
    _,z,v,hist,_,_,flags,_=direct.extract(w.b,w.mask,w.t,w.anchors,p)
    assert flags=='PASS'
    # Historical bug reproduced here alone. The original CLI passed mm to a meter argument.
    legacy=direct.physical_grid(z,v,hist,p,ctx.rho,ctx.mm)[2]
    assert legacy==pytest.approx(golden['archived']['energy_balance_cP'])
    slot=golden['order'].index('energy_cP')
    assert legacy==pytest.approx(golden['cli_reproduction'][slot])
    assert ctx.direct_data[0][-1]==pytest.approx(ctx.mm/1000)
    corrected=direct.physical_grid(z,v,hist,p,ctx.rho,ctx.mm/1000)[2]
    assert corrected==pytest.approx(golden['campaign_si'][slot])
    method=next(m for m in registry.REGISTRY if m.name=='Direct energy')
    result=method.run(ctx)
    assert result['grid_minimum_cP']==pytest.approx(corrected)
    assert result['candidate_cP']==pytest.approx(expected['candidate_cP'],rel=1e-7)
    assert result['range_cP']==pytest.approx(expected['range_cP'],rel=1e-7)
    assert result['range_cP'][1]/result['range_cP'][0]>1.5 and 'AMBIGUOUS' in expected['flags']
    assert golden['status']=='WITHHOLD_PHYSICAL_RESULT' and expected['status']=='research only'
    print('Synthetic',EXAMPLE,'legacy CLI, SI grid, refined, compatible range (cP)',
          legacy,corrected,result['candidate_cP'],result['range_cP'])


def check(data):
    r,s,_=data
    return direct_energy.raw_comparison(r,s,topology.raw_wave(r,s))


def test_exact_direct_input_on_archived_motion_without_physical_inversion(monkeypatch):
    ctx,data=archived_raw(.002)
    r,s,_=data
    before=review._encoded(r)
    w=ctx.wave
    p,_=ctx.mechanical
    native=direct.extract(w.b,w.mask,w.t,w.anchors,p)
    obs=ctx.direct_data[1]
    def forbidden(*args,**kwargs):
        pytest.fail('RAW1 cannot supply a calibrated mechanical profile')
    for name in ('extract','inverse_poly','physical_grid'):
        monkeypatch.setattr(direct,name,forbidden)
    advanced=review.refine(data,r['review_id'])[0]['selection']
    d=advanced['direct_energy']
    assert not d['input_issues'] and (d['start'],d['stop'])==(150,951)
    part=slice(d['start'],d['stop'])
    t=s['tick_us'][part]
    xyz=np.column_stack([s['clean_'+axis][part] for axis in 'xyz'])
    grid,jump=direct_energy.magnetic_grid((t-t[0])/1e6,xyz,*w.anchors[:2])
    np.testing.assert_allclose(grid,native[0],rtol=1e-11,atol=1e-13)
    assert d['grid_rows']==801 and d['grid_step_s']==.01
    assert advanced['mathlab_topology']['grid_rows']==161
    assert d['jump']==jump==pytest.approx(native[-1])
    assert d['tail_median']==pytest.approx(np.median(grid[-50:]))
    assert d['tail_sd']==pytest.approx(np.std(grid[-50:]))
    assert d['alpha']==pytest.approx(obs['alpha'])
    assert d['endpoint_excursion']==pytest.approx(obs['endpoint_excursion'])
    assert d['stroke_m']==pytest.approx(ctx.mm/1000) and d['density_kg_m3']==ctx.rho
    assert d['withhold'] and not d['qualified'] and d['weight']==0 and d['candidate_cP'] is None
    assert 'probe' in d['missing_evidence'][0] and 'calibration' in d['missing_evidence'][1]
    assert advanced['selected']==review.selection.refine(r,s)['selected'] and review._encoded(r)==before


@pytest.mark.parametrize('sign,rho,mm',[(1,700,3),(-1,1600,45)])
def test_measured_limits_and_two_anchor_magnetic_only(sign,rho,mm):
    data=guided(sign)
    source=data[0]['source']
    source['sample_input']['density']=rho
    source['reference_history'][1]['distance_mm']=mm
    d=check(data)
    assert d['density_kg_m3']==rho and d['stroke_m']==pytest.approx(mm/1000)
    assert d['grid_rows']==801 and d['jump']<.032
    assert 'opposite' in d['input_issues'][0] and 'alpha' not in d and d['candidate_cP'] is None


@pytest.mark.parametrize('fault,reason',[
    ('dry','liquid'),('source','density'),('unit','density'),('low','density'),('high','density'),
    ('no_stroke','initial hold'),('stroke','initial hold'),('unequal','opposite'),
    ('overlap','opposite'),('stale','opposite'),('same_side','opposite'),('curvature','curvature'),
    ('spike','spike'),('tail','tail'),('bracket','bracket')])
def test_evidence_and_signal_issues_are_explained(fault,reason):
    _,data=archived_raw(.002)
    r,s,_=data
    sample=r['source']['sample_input']
    eq,neg,pos=r['source']['reference_history']
    if fault=='dry':sample['kind']='air'
    if fault=='source':sample['density_source']='assumed'
    if fault=='unit':sample['density_unit']='g/mL'
    if fault=='low':sample['density']=699
    if fault=='high':sample['density']=1601
    if fault=='no_stroke':pos.pop('distance_mm')
    if fault=='stroke':pos['distance_mm']=45.1
    if fault=='unequal':neg['distance_mm']+=.1
    if fault=='overlap':neg['used_start']=eq['used_stop']-1
    if fault=='stale':neg['equilibrium_id']='other'
    if fault=='same_side':neg['role']=pos['role']
    base=r['references']['equilibrium']
    chord=r['references']['hold']-base
    if fault=='curvature':r['references']['opposite']=base-.3*chord
    for i,axis in enumerate('xyz'):
        x=s['clean_'+axis]
        if fault=='spike':x[300]+=.06*chord[i]
        if fault=='tail':x[-60:]=base[i]+.08*chord[i]
        if fault=='bracket':x[150:153]=base[i]+1.02*chord[i]
    d=check(data)
    assert reason in ' '.join(d['input_issues']),d
    assert not d['qualified'] and d['candidate_cP'] is None
    if fault=='curvature':assert d['alpha']>.30 and 'endpoint_excursion' not in d


@pytest.mark.parametrize('fault',['settings','repair','reset','short','prefix'])
def test_no_direct_grid_without_shared_eight_second_support(fault,monkeypatch):
    r,s,path=guided()
    if fault=='settings':r['source']['settings']=None
    if fault=='repair':s['retained'][222]=False
    if fault=='reset':s['segment'][300:]+=1
    if fault=='short':s['tick_us']=s['tick_us'][:850]
    if fault=='prefix':r['source']['kind']='RAW1 prefix'
    monkeypatch.setattr(direct_energy,'magnetic_grid',lambda *_:pytest.fail('Unsupported source'))
    d=check((r,s,path))
    assert d['unavailable'] and 'grid_rows' not in d and d['withhold']
