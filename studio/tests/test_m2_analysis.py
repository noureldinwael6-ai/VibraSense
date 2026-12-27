"""M2 numerical regressions. No real device or live database required."""
import csv
import hashlib
import json
from dataclasses import FrozenInstanceError,replace
from pathlib import Path

import numpy as np
import pytest

from app.m2.capture import Capture,load,EXAMPLE,WATER
from app.m2.processing import process,shape,fit_baseline
from app.m2.inverse import Context,observation,profile_loss
from app.m2.registry import compare,mechanics
from engines.mathlab import banks,direct,forward,methods,calibrate
from engines.v4 import final4

GOLD=Path(__file__).parent/'golden'


def synthetic(fault=None,omega=8.65,beta=.47):
    rng=np.random.default_rng(42)
    eq=np.array([500,2400,4400])
    d=np.array([700,1400,4500])
    t=np.arange(1701)*.01
    t[1:]+=rng.uniform(-.0006,.0006,len(t)-1)
    y=shape(np.maximum(0,t-t[100]),omega,beta)
    b=np.rint(eq+y[:,None]*d+rng.normal(0,2,(len(t),3))).astype(int)
    mask=np.ones(len(t),int)
    if fault=='spike':
        b[205,1]+=1600
        mask[540:542]=0
        b[540:542]=0
    if fault=='step':b[295:,2]+=1700
    if fault=='drift':b[:,2]+=np.rint(t*60).astype(int)
    if fault=='strong':b[302,2]=26000
    if fault=='clip':b[302,2]=32767
    if fault=='gap':mask[430:433]=0
    if fault=='timestamp':t[105]=t[104]
    if fault=='time_gap':t[500:]+=.08
    if fault=='rotation':b[115:340,0]+=1080
    if fault=='push':b[118:180]+=np.rint(1.5*d).astype(int)
    if fault=='unsteady':b[20:99,2]+=600
    if fault=='over':mask[200]=3
    ticks=[(i,round(time*1e6),*row.tolist(),1,int(v)) for i,(time,row,v) in enumerate(zip(t,b,mask))]
    meta=dict(eq=eq.tolist(),held=(eq+d).tolist(),eq_sd=[2]*3,reason='COMPLETE',
              stretch_mm=12.,onset=103,negative=(eq-d).tolist(),negative_mm=-12.)
    if fault=='rest':meta.update(references={'eq':[100,100,100]})
    if fault=='negative':meta['negative']=meta['held']
    return Capture('seeded','synthetic',ticks,json.dumps(meta),998,25)


@pytest.mark.parametrize('case',json.loads((GOLD/'native.json').read_bytes()),ids=lambda c:c['file'])
def test_native_final4(case):
    path=GOLD/case['file']
    assert hashlib.sha256(path.read_bytes()).hexdigest()==case['sha256']
    with path.open(newline='') as f:
        rows=[tuple(map(int,r)) for r in list(csv.reader(f))[1:]]
    result=final4.analyze(rows)
    for name,value in case['native'].items():
        if value is None or name in ('flags','model'):
            assert result[name]==value
        else:
            assert result[name]==pytest.approx(value,abs=2e-6)


def test_immutable_and_seeded_repair():
    c=synthetic('spike')
    digest=c.digest
    with pytest.raises(FrozenInstanceError):
        c.name='override'
    c.meta['held'][0]=0
    d=process(c)
    assert c.digest==digest and not d['flags']
    assert np.flatnonzero(d['interpolated']).tolist()==[540,541]
    assert np.argwhere(d['spike_axes']).tolist()==[[205,1]]
    assert d['e5_s']>0 and abs(d['onset_index']-100)<=4
    assert d['pca_fraction']>.999
    assert abs(d['sensitivity']['gain']-1)<.001
    assert abs(d['sensitivity']['phase_rad'])<1e-8
    assert abs(d['sensitivity']['decay_change_per_s'])<.03
    assert np.min(np.linalg.eigvalsh(d['covariance']))>0
    for method in ('extrema_hz','autocorrelation_hz','crossing_hz','spectrum_hz'):
        assert d['features'][method]==pytest.approx(1.375,abs=.05)


@pytest.mark.parametrize('fault,flag',[('clip','OVERFLOW_OR_CLIP'),('strong','FIELD_RANGE'),('over','OVERFLOW_OR_CLIP'),('gap','DATA_GAPS'),
    ('rotation','CROSS_AXIS'),('step','SUSTAINED_STEP'),('push','PUSH_OR_RELEASE_MISMATCH'),
    ('unsteady','INCONSISTENT_HOLD'),('timestamp','INVALID_SEQUENCE_OR_TIME'),('time_gap','TIMESTAMP_GAP'),
    ('drift','DRIFT_OR_OFFSET'),('rest','REPEATED_REST_MISMATCH'),('negative','NEGATIVE_ANCHOR')])
def test_nonrecoverable(fault,flag):
    c=synthetic(fault)
    result=compare(c,'full')
    assert flag in result['processing']['flags']
    assert result['processing']['e5_s'] is None
    assert all(r['candidate_cP'] is None and r['status']!='error' for r in result['rows'])


@pytest.mark.parametrize('beta,regime',[(.45,'under'),(2.,'critical'),(4.,'over')])
def test_limiting_regimes(beta,regime):
    t=np.arange(1600)*.01
    fit=fit_baseline(t,shape(t,2.,beta),.31 if beta<2 else None)['best']
    assert fit['regime']==regime and fit['rms']<.00001
    assert fit['field_rate_per_s']==pytest.approx(beta,abs=.002)


def test_unfinished_relaxation_and_fault_replay():
    d=process(synthetic(omega=1.,beta=5))
    assert 'UNFINISHED_RELAXATION' in d['flags'] and d['e5_s'] is None
    d=process(load(WATER[1]))
    assert 'FINAL4_FIELD_FAULT' in d['flags'] and 'FIELD_RANGE' in d['flags']
    assert 'OVERFLOW_OR_CLIP' not in d['flags']
    assert not d.get('filtered') and d['e5_s'] is None


def test_history_kernel_and_grid_convergence():
    exact=2*np.sqrt(direct.T[1:]/np.pi)
    assert np.max(abs(np.cumsum(direct.H)-exact))<1e-12
    p=forward.params(.02,1050,amplitude_m=.012)
    def wave(steps):
        return forward.simulate(p,seconds=2,fs=100,substeps=steps,nmem=32)[1][0]
    a,b,c=map(wave,(1,4,8))
    assert np.linalg.norm(c-b)<.25*np.linalg.norm(c-a)
    assert np.max(abs(c-b))<.0001
    for alpha,gamma in ((.2,.1),(-.15,.05)):
        u=np.linspace(-1,1,100)
        assert observation(alpha,gamma)>0
        assert direct.inverse_poly(u+direct.a0(alpha,gamma,u),alpha,gamma)==pytest.approx(u)
    with pytest.raises(ValueError):
        observation(.29,-.18)


def test_11001_cli_versus_campaign():
    c=load(EXAMPLE)
    ctx=Context(c)
    w=ctx.wave
    p,_=ctx.mechanical
    y,z,v,hist,*_=direct.extract(w.b,w.mask,w.t,w.anchors,p)
    # Reproduce the CLI bug only in the historical audit. It supplied mm to a metre input.
    legacy=direct.physical_grid(z,v,hist,p,c.density,ctx.mm)
    archived=json.loads((banks.ROOT/'estimate_output.json').read_bytes())
    for i,key in enumerate(('weak_no_history_cP','weak_fractional_cP','energy_balance_cP','weak_residual')):
        assert legacy[i]==pytest.approx(archived[key])
    assert legacy[1]/archived['closest_mu_cP']>300 and archived['capture_flags']=='PASS'
    corrected=direct.physical_grid(z,v,hist,p,c.density,ctx.mm/1000)
    assert corrected[:3]==pytest.approx([6.574677101,5.035862320,7.185791667])
    report=compare(c,'research')
    assert report['status']=='WITHHOLD_PHYSICAL_RESULT' and report['physical_cP'] is None
    assert report['processing']['e5_s'] is None
    rows={r['name']:r for r in report['rows']}
    assert len(rows)==19 and all(r['weight']==0 and r['withhold'] and r['status']!='error' for r in rows.values())
    row=rows['Conditional projection']
    assert row['candidate_cP']==pytest.approx(archived['closest_mu_cP'])
    assert row['conditional_cSt']==pytest.approx(archived['conditional_kinematic_cSt'])
    assert row['range_cP']==pytest.approx([.35,28.4955878])
    assert 'SEARCH_BOUNDARY' in row['flags'] and 'AMBIGUOUS' in row['flags']
    assert rows['Water-informed bank']['status']=='unavailable'
    assert rows['Fractional weak form']['diagnostics']['grid_minimum_cP']==pytest.approx(corrected[1])
    assert rows['Fixed forward']['candidate_cP']==pytest.approx(4.4073095838)
    assert rows['Fixed forward']['range_cP']==pytest.approx([.681662645,11.20664434])
    assert rows['Fractional weak form']['diagnostics']['alternative_drag_grid_cP']>0
    assert 'MODEL_DISAGREEMENT' in report['reasons']
    assert rows['Fractional weak form']['diagnostics']['peak_speed_m_s']<1
    assert rows['Linear envelope']['candidate_cP'] is None
    assert rows['GP prior']['candidate_cP']>0
    assert rows['Classical, H0 and dynamics']['diagnostics']['descriptors']['koopman']
    json.dumps(report,allow_nan=False)


def test_banks_boundaries_disconnected_and_missing_files(monkeypatch,tmp_path):
    b=banks.load(True)
    banks.support(b,700,15)
    with pytest.raises(ValueError):
        banks.support(b,699,15)
    with pytest.raises(ValueError):
        banks.support(b,1000,12)
    s=profile_loss(np.arange(1,8),np.array([0,.001,1,.001,1,1,0]))
    assert s['bands_cP']==[[1,2],[4,4],[7,7]] and s['boundary']
    monkeypatch.setenv('VIBRASENSE_RESEARCH_DIR',str(tmp_path))
    banks.load.cache_clear()
    with pytest.raises(ValueError,match='unavailable'):
        banks.load()


def test_h0_both_polarities():
    y=np.array([0.,1.,0.,.5,-1.,.5,0.])
    assert methods.persistence(y).max()>.4
    assert methods.persistence(-y).max()>.4


def test_v6_real_solver_and_domain_shift():
    ctx=synthetic()
    m=dict(ctx.meta,stretch_mm=16,negative_mm=-16)
    result=compare(replace(ctx,meta_json=json.dumps(m)),'research')
    rows={r['name']:r for r in result['rows']}
    assert not result['processing']['flags']
    assert rows['V6 adaptive']['status']!='error'
    assert rows['Water-informed bank']['candidate_cP']>0
    assert result['physical_cP'] is None
    denied=compare(replace(ctx,density=1650),'full')
    assert not any(r['candidate_cP'] for r in denied['rows'])


def test_reference_independence_and_legacy_two_anchor():
    c=synthetic()
    m=c.meta
    del m['negative']
    c=replace(c,meta_json=json.dumps(m))
    with pytest.raises(ValueError,match='−A'):
        Context(c).inverse(1)
    with pytest.raises(ValueError,match='Independent'):
        Context(c,refs=[(c,25)]).references
    with pytest.raises(ValueError):
        mechanics(Context(c))


def test_weak_balance_linear_limit_and_geometry():
    c=load(EXAMPLE)
    p,_=Context(c).mechanical
    p=dict(p,coulomb_N=0.,cubic_Nm3=0.,history_scale=0.,added_scale=0.,steady_scale=0.,
           rod_length_m=0.,c0_Nsm=.04)
    t=direct.T
    z=shape(t,np.sqrt(p['k_Nm']/p['mass_kg']),p['c0_Nsm']/(2*p['mass_kg']))
    v=np.gradient(z,direct.DT)
    a,b,loss=direct.physical_grid(z,v,np.zeros_like(z),p,998,.012,profiles=True)
    assert np.allclose(a,b) and b.max()<.004 and loss.max()<.01
    p.update(evidence='synthetic test',orientation='vertical',setup_id='one',calibration_id='test',
             fill_m=.24,wet_magnet_radius_m=.002,steady_scale=1.)
    physical=replace(synthetic(),origin='physical',meta_json=json.dumps(dict(synthetic().meta,
                     apparatus='one',condition={'apparatus':{'k':10}})))
    with pytest.raises(ValueError,match='differs'):
        Context(physical,p).mechanical


def test_fit_known_references_and_reference_weighting():
    from types import SimpleNamespace
    obs=dict(mass_kg=.082,k_Nm=6.3,radius_m=.008,vessel_radius_m=.053,rod_radius_m=.0008,rod_length_m=.026)
    p=calibrate.decode(calibrate.START,obs)
    refs=[SimpleNamespace(mu_cP=cp,rho=998.,stroke_mm=12.) for cp in (1.,40.,200.)]
    pp=[forward.profile_params(r.mu_cP/1000,r.rho,p,.012) for r in refs]
    x=forward.simulate(pp,seconds=8,fs=40,substeps=4,nmem=24)[1][:,::2]/.012
    fit,sol=calibrate.fit(obs,refs,x,0.)
    assert sol.success and sol.cost<1e-6
    assert fit['mass_kg']==pytest.approx(obs['mass_kg'],rel=1e-5)
    c=synthetic()
    def as_record(i):
        return replace(c,origin='physical',meta_json=json.dumps(dict(c.meta,
            experiment_id=str(i),condition={'apparatus':obs},kind='known' if i else 'unknown',apparatus='test')))
    ctx=Context(as_record(0),refs=[(as_record(i+1),r.mu_cP) for i,r in enumerate(refs)])
    assert len(ctx.references)==3
    assert ctx.bayes(True)['log_weights'].shape==(1,18)


def test_synthetic_domain_shift_audit():
    data=json.loads((GOLD.parents[2]/'evidence/m2/archive-audit.json').read_bytes())
    assert data['compound']['both_gates_passed']==444
    assert data['compound']['weak_direct_fractional']['median_error_pct']>1000
    assert data['below_3_cP']['weak_direct_fractional']['median_error_pct']>35
    assert data['V6']['compatible']==data['V6']['ambiguous']==31
