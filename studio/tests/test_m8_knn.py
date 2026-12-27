"""Frozen synthetic kNN regression and RAW1 feature comparisons, with no fluid estimates."""
import json
from pathlib import Path

import numpy as np
import pytest

from app import preprocessing, preprocessing_review as review
from app.m2 import knn, registry, topology
from app.m2.capture import EXAMPLE, load
from app.m2.inverse import Context
from engines.mathlab import banks, surrogate
from test_m8_topology import recording


def test_original_knn_and_distance_reconstruction():
    audit=Path(__file__).resolve().parents[2]/'evidence/m2'
    golden=json.loads((audit/'golden.json').read_bytes())['synthetic_audit']
    baseline=next(row for row in golden['methods'] if row['name']=='kNN prior')
    c=load(EXAMPLE)
    assert c.origin=='synthetic' and c.digest==golden['input_sha256']
    ctx=Context(c)
    model=next(m for m in registry.REGISTRY if m.name=='kNN prior')
    native=model.run(ctx)
    assert baseline['status']=='research only' and golden['status']=='WITHHOLD_PHYSICAL_RESULT'
    assert native['candidate_cP']==pytest.approx(baseline['candidate_cP'],rel=1e-8)
    d=knn.neighbours(ctx.wave.y,c.density,ctx.mm)
    # Only this synthetic replay reads targets, to reconstruct the original log-weighted mean.
    ids=d['training_indices']
    weights=1/np.maximum(d['distances'],1e-6)
    replay=np.exp(np.average(surrogate.weights()['target'][ids],weights=weights))
    assert replay==pytest.approx(native['candidate_cP'],rel=1e-10)
    audit_data=json.loads((audit/'surrogates.json').read_bytes())
    assert audit_data['production_weight']==0 and audit_data['methods'][0]=='kNN'
    assert audit_data['median_pct'][0]==pytest.approx(91.48449318)
    print('Synthetic',EXAMPLE,'original kNN and reconstructed cP',native['candidate_cP'],replay)


def guided(sign=1):
    report,series,path=recording(sign)
    source=report['source']
    source['sample_input']=dict(kind='unknown',density=983.5,density_unit='kg/m³',
                                density_source='independent entry')
    source['reference_history'][1]['distance_mm']=12.1
    # Bind the test review to the sample and measured hold as in the recording adapter.
    return review._result(report,series,source,path)


def archived_raw(scatter):
    c=load(EXAMPLE)
    ctx=Context(c)
    eq,pos,neg=ctx.wave.anchors
    ticks=np.asarray(c.ticks)
    # Only the static prelude is constructed from the archived anchor means.
    # All 801 post-release XYZ rows and times come from the synthetic recording.
    static=np.repeat([eq,neg,pos],50,axis=0)
    # The fixture has means only. Compare zero scatter with simulated isotropic
    # scatter, using the synthetic trainer's 0.002 scale relative to the chord.
    static+=np.random.default_rng(413).normal(0,scatter*np.linalg.norm(pos-eq),static.shape)
    xyz=np.vstack([static.round(),ticks[:,2:5]])
    us=np.r_[np.arange(150)*10000,1500000+ticks[:,1]]
    roles=['equilibrium','negative','positive']
    windows=[(50*i,50*i+50,role) for i,role in enumerate(roles)]
    report,s=preprocessing.process(us,xyz,['']*len(us),release=150,eq=eq,hold=pos,
                                   opposite=neg,windows=windows)
    refs=[dict(id=role,role=role,status='estimated',used_start=a,used_stop=b,
               equilibrium_id='equilibrium',distance_mm=ctx.mm if a else None)
          for a,b,role in windows]
    source=dict(kind='RAW1',session_complete=True,settings=dict(configuration_matches=True),
                sample_input=dict(kind='unknown',density=c.density,density_unit='kg/m³',
                                  density_source='independent entry'),
                reference_history=refs,equilibrium_id='equilibrium',hold_id='positive',
                opposite_id='negative')
    return ctx,review._result(report,s,source,None)


@pytest.mark.parametrize('scatter',[0.,.002])
def test_archived_waveform_through_raw1_with_opposite_hold(scatter):
    ctx,result=archived_raw(scatter)
    c=ctx.c
    report=result[0]
    if not scatter:
        assert report['selection']['regime']=='off-axis'
        with pytest.raises(ValueError,match='no eligible refinement'):
            review.refine(result,report['review_id'])
        return
    advanced=review.refine(result,report['review_id'])[0]['selection']
    d=advanced['mathlab_knn']
    assert d['opposite_id']=='negative' and (d['start'],d['stop'])==(150,951)
    assert abs(advanced['mathlab_topology']['curvature'])>.01
    native=knn.neighbours(ctx.wave.y,c.density,ctx.mm)
    assert d['training_indices']==native['training_indices']
    np.testing.assert_allclose(d['distances'],native['distances'],rtol=1e-9)
    assert d['candidate_cP'] is None


@pytest.mark.parametrize('sign,density,mm',[(1,700,3),(-1,1600,45)])
def test_raw_distances_use_original_grid_and_never_predict(monkeypatch,sign,density,mm):
    report,s,path=guided(sign)
    source=report['source']
    source['sample_input']['density']=density
    source['reference_history'][1]['distance_mm']=mm
    result=review._result(report,s,source,path)
    before=review._encoded(report)
    wave=topology.raw_wave(report,s)[1][0]
    x=surrogate.design(wave[None],np.array([density]),np.array([mm]))
    w=surrogate.weights()
    z=(x-w['mean'])/w['scale']
    distances=np.linalg.norm(w['train']-np.clip(z,-8,8),axis=1)
    def forbidden(*args):
        pytest.fail('RAW1 must not request the synthetic target bundle or run inference')
    monkeypatch.setattr(surrogate,'predict',forbidden)
    monkeypatch.setattr(surrogate,'weights',forbidden)
    advanced=review.refine(result,report['review_id'])[0]['selection']
    d=advanced['mathlab_knn']
    assert d['training_rows']==1080 and d['feature_count']==52
    assert d['training_indices']==np.argsort(distances)[:24].tolist()
    np.testing.assert_allclose(d['distances'],np.sort(distances)[:24],rtol=1e-12)
    assert d['clipped_count']==np.count_nonzero(abs(z)>8)
    assert d['outside_count']==np.count_nonzero((z<w['train'].min(0))|(z>w['train'].max(0)))
    assert d['start']==100 and d['stop']==advanced['mathlab_topology']['stop']
    assert d['training']=='synthetic' and d['weight']==0 and not d['qualified']
    assert d['withhold'] and d['candidate_cP'] is None and 'paired' in d['withhold_reason']
    assert review._encoded(report)==before


@pytest.mark.parametrize('fault,reason',[
    ('dry','Dry'),('no_sample','sample'),('source','density'),('unit','density'),
    ('low','density'),('high','density'),('missing_hold','hold distance'),('stroke','hold distance'),
    ('prefix','complete'),('settings','verified'),('repair','continuous'),('short','eight'),
    ('hold_id','equilibrium'),('field','field range')])
def test_unusable_raw_input_skips_neighbour_search(monkeypatch,fault,reason):
    r,s,_=guided()
    source=r['source']
    sample=source['sample_input']
    hold=source['reference_history'][1]
    if fault=='dry':sample['kind']='air'
    if fault=='no_sample':source.pop('sample_input')
    if fault=='source':sample['density_source']='assumed'
    if fault=='unit':sample['density_unit']='g/mL'
    if fault=='low':sample['density']=699.9
    if fault=='high':sample['density']=1601
    if fault=='missing_hold':hold.pop('distance_mm')
    if fault=='stroke':hold['distance_mm']=45.001
    if fault=='prefix':source['kind']='RAW1 prefix'
    if fault=='settings':source['settings']=None
    if fault=='repair':s['retained'][150]=False
    if fault=='short':s['tick_us']=s['tick_us'][:850]
    if fault=='hold_id':hold['equilibrium_id']='stale'
    if fault=='field':s['clean_x'][222]=18000
    monkeypatch.setattr(knn,'neighbours',lambda *_:pytest.fail('Unsupported waveform'))
    d=knn.raw_comparison(source,topology.raw_wave(r,s))
    assert reason in d['unavailable'] and d['withhold'] and not d['qualified']
    assert 'distances' not in d and d['candidate_cP'] is None


@pytest.mark.parametrize('corrupt',[False,True])
def test_missing_or_changed_model_preserves_other_comparisons(tmp_path,monkeypatch,corrupt):
    result=guided()
    r=result[0]
    monkeypatch.setattr(banks,'ROOT',tmp_path)
    if corrupt:
        (tmp_path/'synthetic_priors.npz').write_bytes(b'changed')
    d=review.refine(result,r['review_id'])[0]['selection']
    assert d['mathlab_knn']['unavailable'] and d['mathlab_topology']['turns']>0
    assert 'distances' not in d['mathlab_knn']
    assert d['selected']==review.selection.refine(r,result[1])['selected']
